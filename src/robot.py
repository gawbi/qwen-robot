"""reBot 제어. real은 data/poses.yaml에 기록한 자세 사이를 속도 상한 아래에서 관절 보간으로 움직인다. mock은 할 일을 기록만 한다."""
import atexit
import threading
import time

import yaml

from src import config
from src.config import ROOT
from src.knowledge import load_cards, load_rules
from src.vision import SLOTS

POSES_FILE = ROOT / "data" / "poses.yaml"
GRIPPER = "gripper.pos"
CLOSED = 0.0  # 닫는 명령은 모두 같다. 쥐는 힘은 드라이버가 제한한다 (FORCE_POS, 최대 토크의 7%)
HZ = 50
SETTLE_S = 0.5  # 목표에 닿은 뒤 같은 명령을 더 보내는 시간. 그리퍼가 다 닫히고 팔 흔들림이 잦아들게 한다

_stop = threading.Event()
_arm = None   # 연결된 팔로워
_last = None  # 마지막으로 보낸 명령. 다음 이동의 시작점이다


def required() -> tuple[list[str], list[str]]:
    """문서에서 뽑은 (기록해야 할 자세 이름, 잡기 방식 ID). 이름을 코드에 따로 적어 두지 않으려고 문서에서 만든다."""
    baskets = sorted({p["basket"] for p in load_rules().values()})
    poses = ["home"] + [f"{s}_{k}" for s in SLOTS for k in ("above", "grasp")] + [f"{b}_above" for b in baskets]
    return poses, sorted({c["잡기 방식"] for c in load_cards().values()})


def load_poses() -> dict:
    """{"poses": {이름: {"shoulder_pan.pos": 도, ...}}, "grasps": {잡기 방식 ID: 벌릴 때의 그리퍼 값}}"""
    data = yaml.safe_load(POSES_FILE.read_text(encoding="utf-8")) or {}
    return {"poses": data.get("poses") or {}, "grasps": data.get("grasps") or {}}


def _connect():
    global _arm, _last
    if _arm is None:
        if config.ROBOT_MODE != "real":
            raise RuntimeError("ROBOT_MODE=real일 때만 실물 로봇에 연결한다")
        from lerobot_robot_rebot_home import RebotB601HomeFollower, RebotB601HomeFollowerConfig
        arm = RebotB601HomeFollower(RebotB601HomeFollowerConfig(port=config.ROBOT_PORT, motor_family="dm", id=config.ROBOT_ID))
        arm.connect()
        atexit.register(arm.disconnect)  # 프로그램이 끝나면 앉은 자세로 천천히 돌아간 뒤 토크를 끈다
        _last = {k: v for k, v in arm.get_observation().items() if k.endswith(".pos")}
        _arm = arm
    return _arm


def send(action: dict) -> dict:
    """명령 하나를 바로 보낸다(텔레옵용). 관절 한계에 맞춰 실제로 보낸 값을 돌려준다. 빠진 관절은 마지막 값을 다시 보낸다."""
    global _last
    arm = _connect()
    _last = arm.send_action({**_last, **action})
    return _last


def move_to(target: dict) -> bool:
    """마지막 명령에서 target까지 팔 관절 최고 속도 ROBOT_MAX_SPEED_DEG_S 아래로 움직인다.
    정지가 들어오면 보내기를 멈추고 False를 돌려준다. 토크는 끄지 않으므로 팔은 그 자리에 선다."""
    from lerobot_robot_dual_rebot.robots.bi_rebot_b601_home_follower.bi_rebot_b601_home_follower import plan_home_trajectory
    _connect()
    if all(_last[k] == v for k, v in target.items()):
        return not _stop.is_set()
    for step in plan_home_trajectory(_last, target, config.ROBOT_MAX_SPEED_DEG_S, HZ) + [target] * round(SETTLE_S * HZ):
        if _stop.is_set():
            return False
        t = time.perf_counter()
        send(step)
        time.sleep(max(0.0, 1 / HZ - (time.perf_counter() - t)))
    return True


def home() -> bool:
    """기본 자세(관찰 자세)로 간다. 손목 카메라 사진은 이 자세에서만 찍는다. mock은 아무것도 하지 않는다."""
    if config.ROBOT_MODE == "mock":
        return True
    return move_to(_pose(load_poses()["poses"], "home"))


def _pose(table: dict, name: str):
    if name not in table:
        raise RuntimeError(f"data/poses.yaml에 {name}이(가) 없다. python -m scripts.record_poses로 기록한다")
    return table[name]


def run(steps: list[dict]) -> list[str]:
    """검증을 통과한 계획의 move 단계를 순서대로 실행하고 기본 자세로 돌린다. 실행한 동작을 돌려준다.
    정지가 들어오면 그 자리에서 멈추고 목록 끝에 "stop"을 붙인다."""
    names = [f"move {s['object']} {s['from']}→{s['to']} {s['grasp']}" for s in steps]
    if _stop.is_set():
        return ["stop"]
    if config.ROBOT_MODE == "mock":
        return names + ["home"]
    p = load_poses()
    # 움직이기 전에 자세를 모두 찾아 둔다. 빠진 자세 때문에 약통을 든 채 멈추지 않게 한다
    plans = [[_pose(p["poses"], f"{s['from']}_above"), {GRIPPER: _pose(p["grasps"], s["grasp"])},
              _pose(p["poses"], f"{s['from']}_grasp"), {GRIPPER: CLOSED}, _pose(p["poses"], f"{s['from']}_above"),
              _pose(p["poses"], f"{s['to']}_above"), {GRIPPER: _pose(p["grasps"], s["grasp"])}] for s in steps]
    _pose(p["poses"], "home")
    done = []
    for name, targets in zip(names, plans):
        if not all(move_to(t) for t in targets):
            return done + ["stop"]
        done.append(name)
    return done + ["home" if home() else "stop"]


def stop() -> str:
    """지금 하던 이동을 다음 주기(20ms)에 멈춘다. 새 명령이 올 때까지(resume) 움직이지 않는다."""
    _stop.set()
    return "stop"


def resume():
    _stop.clear()
