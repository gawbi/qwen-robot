"""M4를 실물 없이 확인한다: 속도 상한, 정지, 집기 순서, 빠진 자세, 칸 판정, 성공 확인과 재시도 1회."""
import json
import os

import cv2
import numpy as np
import pytest
import yaml

from src import config, logger, planner, robot, server, vision

JOINTS = [f"{j}.pos" for j in ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_yaw", "wrist_roll")]
STEP = {"action": "move", "object": "obj_bp_solbit", "from": "S1", "reason": "A의 아침 약이다.",
        "to": "basket_yellow", "grasp": "grasp_medium", "sources": ["rules/house_demo.md"]}
FULL = {"S1": "obj_bp_solbit", "S2": "obj_vitamin_haedam", "S3": "obj_eyedrop_malgeum"}
ROIS = {"S1": [20, 50, 160, 200], "S2": [220, 50, 160, 200], "S3": [420, 50, 160, 200]}


def pose(v: float) -> dict:
    return dict.fromkeys(JOINTS, float(v))


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """.env 값과 상관없이 모두 mock으로 두고, 로그·자세·기준 사진은 임시 폴더를 쓴다. 기다리는 시간은 없앤다."""
    for k in ("QWEN_MODE", "AUTORAG_MODE", "ROBOT_MODE", "CAMERA_MODE"):
        monkeypatch.setattr(config, k, "mock")
    monkeypatch.setattr(config, "ROBOT_MAX_SPEED_DEG_S", 18.0)
    monkeypatch.setattr(logger, "LOG_DIR", tmp_path)
    monkeypatch.setattr(robot, "POSES_FILE", tmp_path / "poses.yaml")
    monkeypatch.setattr(vision, "EMPTY_DIR", tmp_path)
    monkeypatch.setattr(robot.time, "sleep", lambda s: None)
    robot.resume()


class FakeArm:
    def __init__(self):
        self.sent = []

    def send_action(self, action):
        self.sent.append(dict(action))
        return dict(action)


@pytest.fixture
def arm(monkeypatch):
    """연결된 척하는 팔. 궤적 계산은 실제 드라이버 함수를 쓴다."""
    pytest.importorskip("lerobot_robot_dual_rebot")
    fake = FakeArm()
    monkeypatch.setattr(config, "ROBOT_MODE", "real")
    monkeypatch.setattr(robot, "_arm", fake)
    monkeypatch.setattr(robot, "_last", {**pose(0), robot.GRIPPER: 0.0})
    return fake


def write_poses(skip=()):
    poses = {n: pose(i) for i, n in enumerate(robot.required()[0]) if n not in skip}
    robot.POSES_FILE.write_text(yaml.safe_dump({"poses": poses, "grasps": {"grasp_medium": -120.0}}), encoding="utf-8")
    return poses


# ── 로봇 ──────────────────────────────────────────────

def test_required_names_come_from_docs():
    assert robot.required() == (
        ["home", "S1_above", "S1_grasp", "S2_above", "S2_grasp", "S3_above", "S3_grasp", "basket_gray_above", "basket_yellow_above"],
        ["grasp_large", "grasp_medium", "grasp_small"])


def test_move_stays_under_speed_cap_and_reaches_target(arm):
    start = dict(robot._last)
    target = {**pose(0), "shoulder_pan.pos": 90.0, "elbow_flex.pos": -40.0}
    assert robot.move_to(target)
    path = [start] + arm.sent
    fastest = max(abs(b[k] - a[k]) for a, b in zip(path, path[1:]) for k in JOINTS) * robot.HZ
    assert 17 < fastest <= 18.0 * 1.001
    assert all(arm.sent[-1][k] == v for k, v in target.items())
    assert all(len(a) == 7 for a in arm.sent)  # 움직이지 않는 관절과 그리퍼도 매번 다시 보낸다


def test_stop_halts_mid_move_and_blocks_the_next_run(arm):
    def send_then_stop(action):
        arm.sent.append(action)
        if len(arm.sent) == 5:
            robot.stop()
        return dict(action)
    arm.send_action = send_then_stop
    assert robot.move_to({"shoulder_pan.pos": 90.0}) is False
    assert robot.run([STEP]) == ["stop"]
    assert len(arm.sent) == 5 and arm.sent[-1]["shoulder_pan.pos"] < 1  # 멈춘 뒤로는 아무것도 보내지 않았다


def test_run_follows_documented_pick_sequence(monkeypatch):
    poses, g, went = write_poses(), robot.GRIPPER, []
    monkeypatch.setattr(config, "ROBOT_MODE", "real")
    monkeypatch.setattr(robot, "move_to", lambda t: went.append(t) or True)
    assert robot.run([STEP]) == ["move obj_bp_solbit S1→basket_yellow grasp_medium", "home"]
    assert went == [poses["S1_above"], {g: -120.0}, poses["S1_grasp"], {g: 0.0}, poses["S1_above"],
                    poses["basket_yellow_above"], {g: -120.0}, poses["home"]]


def test_missing_pose_is_reported_before_any_motion(monkeypatch):
    write_poses(skip=["basket_yellow_above"])
    went = []
    monkeypatch.setattr(config, "ROBOT_MODE", "real")
    monkeypatch.setattr(robot, "move_to", lambda t: went.append(t) or True)
    with pytest.raises(RuntimeError, match="basket_yellow_above"):
        robot.run([STEP])
    assert went == []


def test_no_hardware_connection_in_mock_mode():
    with pytest.raises(RuntimeError, match="ROBOT_MODE=real"):
        robot.send({})
    with pytest.raises(RuntimeError, match="CAMERA_MODE=real"):
        vision.capture()


# ── 카메라 ────────────────────────────────────────────

def tray(bottles: dict | None = None, brightness: int = 0, seed: int = 0) -> np.ndarray:
    """회색 트레이 사진. bottles는 {칸: 밝은 원의 반지름}."""
    img = 120 + np.random.default_rng(seed).integers(0, 6, (300, 600, 3))
    img = np.clip(img + brightness, 0, 255).astype(np.uint8)
    for s, r in (bottles or {}).items():
        x, y, w, h = ROIS[s]
        cv2.circle(img, (x + w // 2, y + h // 2), r, (240, 240, 240), -1)
    return img


def test_slot_diff_sees_a_bottle_but_not_a_brightness_change():
    d = vision.slot_diffs(tray({"S2": 50}, brightness=40, seed=1), tray(), ROIS)
    assert d["S2"] > 20 and max(d["S1"], d["S3"]) < 2


def test_read_slots_asks_vl_only_for_the_unsure_slot(monkeypatch, tmp_path):
    cv2.imwrite(str(tmp_path / "empty.jpg"), tray())
    (tmp_path / "rois.yaml").write_text(yaml.safe_dump({"rois": ROIS, "empty_below": 2.0, "full_above": 20.0}))
    monkeypatch.setattr(config, "CAMERA_MODE", "real")
    monkeypatch.setattr(vision, "capture", lambda: tray({"S2": 50, "S3": 18}, seed=1))
    asked = []
    monkeypatch.setattr(vision, "_ask_vl", lambda empty, now: (asked.append(now.shape[:2]) or False, 7))
    slots, detail = vision.read_slots()
    assert slots == {"S1": None, "S2": "obj_vitamin_haedam", "S3": None}
    assert detail["asked_vl"] == ["S3"] and detail["tokens"] == 7 and asked == [(200, 160)]


def test_read_slots_needs_thresholds_chosen_by_a_person(monkeypatch, tmp_path):
    cv2.imwrite(str(tmp_path / "empty.jpg"), tray())
    (tmp_path / "rois.yaml").write_text(yaml.safe_dump({"rois": ROIS, "empty_below": None, "full_above": None}))
    monkeypatch.setattr(config, "CAMERA_MODE", "real")
    with pytest.raises(RuntimeError, match="기준값"):
        vision.read_slots()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="화면이 있어야 한다")
def test_pick_rois_takes_three_drags_in_slot_order(monkeypatch):
    import tkinter as tk

    from scripts import capture_empty

    class HiddenTk(tk.Tk):
        """창을 화면 밖에 띄우고, 마우스로 끈 것처럼 이벤트를 보낸다. (숨긴 창은 마우스 이벤트를 받지 못한다)"""
        def __init__(self):
            super().__init__()
            self.overrideredirect(True)
            self.geometry("+30000+30000")
            self.after(200, self.drag)
            self.after(5000, self.destroy)  # 이벤트가 안 먹어도 테스트가 멈춰 있지 않게 한다

        def drag(self):
            canvas = self.winfo_children()[0]
            for x0, y0, x1, y1 in ([180, 250, 20, 50], [220, 50, 380, 250], [300, 100, 303, 102], [420, 50, 580, 250]):
                canvas.event_generate("<ButtonPress-1>", x=x0, y=y0)
                canvas.event_generate("<ButtonRelease-1>", x=x1, y=y1)

    monkeypatch.setattr(tk, "Tk", HiddenTk)
    assert capture_empty.pick_rois(tray()) == ROIS  # 거꾸로 끌어도 같고, 잘못 누른 작은 상자는 버린다


# ── 성공 확인 ─────────────────────────────────────────

def camera_sees(monkeypatch, *after_each_run):
    """실행 전에는 모든 칸이 차 있고, 실행할 때마다 after_each_run을 차례로 본다. 실행한 물체 목록을 돌려준다."""
    reads = iter([FULL, *after_each_run])
    runs = []
    monkeypatch.setattr(config, "CAMERA_MODE", "real")
    monkeypatch.setattr(vision, "read_slots", lambda: (next(reads), {}))
    monkeypatch.setattr(robot, "run", lambda steps: runs.append([s["object"] for s in steps]) or ["home"])
    return runs


def logged(tmp_path, step):
    return [r for r in map(json.loads, next(tmp_path.glob("*.jsonl")).open(encoding="utf-8")) if r["step"] == step]


def test_retries_only_the_step_whose_slot_is_still_full(monkeypatch, tmp_path):
    runs = camera_sees(monkeypatch, {**FULL, "S2": None}, {**FULL, "S1": None, "S2": None})
    r = server.handle("A 저녁약 좀 줄래?")
    assert sorted(runs[0]) == ["obj_bp_solbit", "obj_vitamin_haedam"] and runs[1] == ["obj_bp_solbit"]
    assert r["message"] == r["plan"]["message"]
    assert [v["failed"] for v in logged(tmp_path, "verify")] == [["obj_bp_solbit"], []]


def test_says_what_failed_after_one_retry(monkeypatch):
    runs = camera_sees(monkeypatch, FULL, FULL)
    r = server.handle("A인데 아침약 줘")
    assert len(runs) == 2 and r["message"].startswith("꺼내지 못한 약이 있어요")


def test_stop_during_planning_blocks_the_run_until_next_command(monkeypatch):
    plan = planner.plan
    monkeypatch.setattr(planner, "plan", lambda *a, **k: (robot.stop(), plan(*a, **k))[1])
    r = server.handle("A인데 아침약 줘")
    assert r["message"] == "멈췄어요." and r["executed"] == ["stop"]
    monkeypatch.setattr(planner, "plan", plan)
    assert server.handle("A인데 아침약 줘")["executed"][-1] == "home"
