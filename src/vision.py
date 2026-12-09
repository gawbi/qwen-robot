"""손목 카메라로 칸 상태를 읽는다. 팔이 기본 자세(관찰 자세)에 있을 때만 부른다.
real은 빈 칸 기준 사진(data/empty_slots/)과 칸별로 비교하고, 애매한 칸만 Qwen-VL에 묻는다. 깊이는 쓰지 않는다."""
import base64
import time
from pathlib import Path

import cv2
import numpy as np
import yaml

from src import config
from src.config import ROOT
from src.knowledge import load_cards

SLOTS = ("S1", "S2", "S3")
EMPTY_DIR = ROOT / "data" / "empty_slots"  # empty.jpg(빈 트레이 사진), rois.yaml(칸 영역과 판정 기준값)
FRAME_W, FRAME_H = 1280, 720
shared_frame = None  # 다른 프로그램(자세 화면)이 카메라를 이미 열어 두었으면 그 최신 장면을 주는 함수. 카메라 장치는 한 곳에서만 열 수 있다
UNKNOWN = "모르는 물체"  # 칸은 찼는데 그 칸의 원래 약통이 아닐 때. 물체 카드가 없으니 옮기지 않는다
VL_QUESTION = ("두 사진은 약통 트레이의 같은 칸을 위에서 찍은 것이다. 첫째 사진은 칸이 비어 있을 때다. "
               "둘째 사진의 칸에 물체가 놓여 있으면 yes, 첫째 사진처럼 비어 있으면 no. 한 단어로만 답하라.")
SAME_QUESTION = ("두 사진은 약통 트레이의 같은 칸을 위에서 찍은 것이다. 첫째 사진은 원래 약통이 놓였을 때다. "
                 "둘째 사진의 약통이 첫째와 같은 약통(뚜껑 색, 병 색, 모양이 같음)이면 yes, 다른 약통이면 no. 한 단어로만 답하라.")


def camera_source() -> int | str:
    """CAMERA_SERIAL이 있으면 그 일련번호 카메라의 컬러 영상 장치를 찾는다. /dev/video 번호는 꽂을 때마다 바뀌기 때문이다.
    shortcut: 인터페이스 이름에 RGB가 든 장치를 고른다(RealSense 방식). 다른 카메라는 CAMERA_INDEX를 쓴다."""
    if not config.CAMERA_SERIAL:
        return config.CAMERA_INDEX
    for v in sorted(Path("/sys/class/video4linux").glob("video*")):
        usb = (v / "device").resolve()
        try:
            if ((usb.parent / "serial").read_text().strip() == config.CAMERA_SERIAL and "RGB" in (usb / "interface").read_text()
                    and (v / "index").read_text().strip() == "0"):  # index 1은 영상이 아니라 메타데이터다
                return f"/dev/{v.name}"
        except FileNotFoundError:  # USB가 아닌 영상 장치
            continue
    raise RuntimeError(f"일련번호 {config.CAMERA_SERIAL}인 카메라의 컬러 영상 장치가 없다. USB 연결을 확인한다")


def capture() -> np.ndarray:
    """컬러 사진 한 장(BGR, 1280×720)."""
    if config.CAMERA_MODE != "real":
        raise RuntimeError("CAMERA_MODE=real일 때만 카메라를 연다")
    if shared_frame is not None:
        return latest()
    source = camera_source()
    cap = cv2.VideoCapture(source)
    try:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        for _ in range(15):  # 자동 노출이 자리 잡을 때까지 앞 장면은 버린다
            ok, frame = cap.read()
    finally:
        cap.release()
    if not ok:
        raise RuntimeError(f"카메라 {source}에서 영상을 읽지 못했다. .env의 CAMERA_SERIAL이나 CAMERA_INDEX를 확인한다")
    return frame


def latest() -> np.ndarray:
    """자세 화면이 열어 둔 카메라의 최신 장면. 팔이 멈춘 뒤의 장면을 받으려고 조금 기다린다."""
    time.sleep(0.3)
    frame = shared_frame() if shared_frame else None
    if frame is None:
        raise RuntimeError("카메라 장면이 아직 없다. 카메라 연결을 확인한다")
    return frame.copy()


def load_settings() -> dict:
    """data/empty_slots/rois.yaml: {"rois": {칸: [x, y, w, h]}, 칸이 찼는지 기준 "empty_below", "full_above",
    원래 약통인지 기준 "same_below", "other_above"}. 없으면 빈 dict."""
    f = EMPTY_DIR / "rois.yaml"
    return (yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else None) or {}


def update_settings(**changes):
    """rois.yaml의 일부 값만 바꾼다. 다시 찍거나 칸을 다시 그려도 사람이 정한 기준값은 지우지 않는다."""
    EMPTY_DIR.mkdir(parents=True, exist_ok=True)
    data = {"rois": None, "empty_below": None, "full_above": None, "same_below": None, "other_above": None, **load_settings(), **changes}
    (EMPTY_DIR / "rois.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def slot_diffs(frame: np.ndarray, empty: np.ndarray, rois: dict) -> dict[str, float]:
    """칸마다 빈 칸 기준 사진과 다른 정도(0~255). 방 밝기가 달라진 것은 빼려고 칸 평균을 0으로 맞춘 뒤 비교한다."""
    def prep(img, roi):
        x, y, w, h = roi
        g = cv2.GaussianBlur(cv2.cvtColor(img[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY), (9, 9), 0).astype(np.float32)
        return g - g.mean()
    return {s: round(float(np.abs(prep(frame, r) - prep(empty, r)).mean()), 2) for s, r in rois.items()}


def load_full_reference() -> np.ndarray:
    """원래 약통 3개가 제자리에 놓인 기준 사진. 칸의 약통이 원래 약통인지 볼 때 쓴다."""
    f = EMPTY_DIR / "full.jpg"
    if not f.exists():
        raise RuntimeError("원래 약통 기준 사진이 없다. 자세 화면의 [칸 판정 맞추기] 6단계에서 찍는다")
    return cv2.imread(str(f))


def load_reference() -> tuple[np.ndarray, dict]:
    """(빈 트레이 사진, {"rois": {칸: [x, y, w, h]}, "empty_below": 값, "full_above": 값})"""
    if not (EMPTY_DIR / "rois.yaml").exists():
        raise RuntimeError("빈 칸 기준이 없다. 자세 화면(python -m scripts.pose_gui)의 [칸 판정 기준]에서 빈 트레이를 찍고 칸을 그린다")
    return cv2.imread(str(EMPTY_DIR / "empty.jpg")), yaml.safe_load((EMPTY_DIR / "rois.yaml").read_text(encoding="utf-8"))


def read_slots() -> tuple[dict[str, str | None], dict]:
    """({칸: 놓인 물체 ID, UNKNOWN 또는 None}, 로그에 남길 정보). mock은 모든 칸에 원래 약통이 있다고 본다.
    1) 빈 트레이 사진과 비교해 칸이 찼는지 본다. 2) 찬 칸은 원래 약통 사진과 비교해 그 칸의 원래 약통인지 본다
    (다 먹은 약통은 사람이 기본 자리에 돌려놓는다). 둘 다 애매할 때만 Qwen-VL에 묻는다."""
    home = {c["기본 자리"]: obj for obj, c in load_cards().items()}
    if config.CAMERA_MODE == "mock":
        return {s: home.get(s) for s in SLOTS}, {}
    empty, ref = load_reference()
    lo, hi = ref.get("empty_below"), ref.get("full_above")
    if lo is None or hi is None:
        raise RuntimeError("칸 판정 기준값이 없다. 자세 화면의 [칸 판정 기준]에서 빈 칸과 찬 칸의 차이 값을 보고 기준 두 개를 정한다")
    same_lo, same_hi = ref.get("same_below"), ref.get("other_above")
    if same_lo is None or same_hi is None:
        raise RuntimeError("같은 약통 판정 기준값이 없다. 자세 화면의 [칸 판정 맞추기] 6~8단계에서 정한다")
    known = load_full_reference()
    frame = capture()
    crop = lambda img, s: img[ref["rois"][s][1]:ref["rois"][s][1] + ref["rois"][s][3], ref["rois"][s][0]:ref["rois"][s][0] + ref["rois"][s][2]]
    diffs, same = slot_diffs(frame, empty, ref["rois"]), slot_diffs(frame, known, ref["rois"])
    out, asked, asked_same, tokens = {}, [], [], 0
    for s in SLOTS:
        d = diffs[s]
        if lo < d < hi:  # 애매한 칸만 Qwen-VL에 묻는다. 못 알아들으면 찼다고 본다
            full, used = _ask_vl(crop(empty, s), crop(frame, s), VL_QUESTION, lean_yes=True)
            asked.append(s)
            tokens += used
        else:
            full = d >= hi
        if not full:
            out[s] = None
            continue
        if same_lo < same[s] < same_hi:  # 원래 약통인지 애매하면 묻는다. 확실히 같다고 하지 않으면 모르는 물체로 본다
            ok, used = _ask_vl(crop(known, s), crop(frame, s), SAME_QUESTION, lean_yes=False)
            asked_same.append(s)
            tokens += used
        else:
            ok = same[s] <= same_lo
        out[s] = home.get(s) if ok else UNKNOWN
    return out, {"diffs": diffs, "same_diffs": same, "asked_vl": asked, "asked_same": asked_same, "tokens": tokens}


def _ask_vl(ref: np.ndarray, now: np.ndarray, question: str, lean_yes: bool) -> tuple[bool, int]:
    """애매한 칸을 기준 사진(빈 칸 또는 원래 약통)과 나란히 보여 주고 묻는다. (답이 yes인가, 쓴 토큰 수)
    위에서 보면 약통은 그냥 원이라서 한 장만 주면 알아보지 못한다. 그래서 기준 사진과 비교하게 한다.
    답이 분명하지 않거나 Qwen을 못 쓰면 lean_yes 쪽으로 본다. 칸이 찼는지는 yes(못 꺼냈는데 성공이라고 말하지 않게),
    원래 약통인지는 no(다른 약을 주지 않게)."""
    if config.QWEN_MODE == "mock":
        return lean_yes, 0
    from src import planner
    images = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(
        cv2.imencode(".jpg", img)[1].tobytes()).decode()}} for img in (ref, now)]
    r = planner._client().chat.completions.create(
        model=config.QWEN_VL_MODEL, temperature=0, extra_body=config.QWEN_EXTRA_BODY,
        messages=[{"role": "user", "content": images + [{"type": "text", "text": question}]}])
    answer = r.choices[0].message.content.strip().lower()
    return (not answer.startswith("no")) if lean_yes else answer.startswith("yes"), r.usage.total_tokens
