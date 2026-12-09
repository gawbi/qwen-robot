"""손목 카메라로 칸 상태를 읽는다. 팔이 기본 자세(관찰 자세)에 있을 때만 부른다.
real은 빈 칸 기준 사진(data/empty_slots/)과 칸별로 비교하고, 애매한 칸만 Qwen-VL에 묻는다. 깊이는 쓰지 않는다."""
import base64
from pathlib import Path

import cv2
import numpy as np
import yaml

from src import config
from src.config import ROOT
from src.knowledge import load_cards

SLOTS = ("S1", "S2", "S3")
EMPTY_DIR = ROOT / "data" / "empty_slots"  # empty.jpg(빈 트레이 사진), rois.yaml(칸 영역과 판정 기준값)
VL_QUESTION = ("두 사진은 약통 트레이의 같은 칸을 위에서 찍은 것이다. 첫째 사진은 칸이 비어 있을 때다. "
               "둘째 사진의 칸에 물체가 놓여 있으면 yes, 첫째 사진처럼 비어 있으면 no. 한 단어로만 답하라.")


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


def slot_diffs(frame: np.ndarray, empty: np.ndarray, rois: dict) -> dict[str, float]:
    """칸마다 빈 칸 기준 사진과 다른 정도(0~255). 방 밝기가 달라진 것은 빼려고 칸 평균을 0으로 맞춘 뒤 비교한다."""
    def prep(img, roi):
        x, y, w, h = roi
        g = cv2.GaussianBlur(cv2.cvtColor(img[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY), (9, 9), 0).astype(np.float32)
        return g - g.mean()
    return {s: round(float(np.abs(prep(frame, r) - prep(empty, r)).mean()), 2) for s, r in rois.items()}


def load_reference() -> tuple[np.ndarray, dict]:
    """(빈 트레이 사진, {"rois": {칸: [x, y, w, h]}, "empty_below": 값, "full_above": 값})"""
    if not (EMPTY_DIR / "rois.yaml").exists():
        raise RuntimeError("빈 칸 기준이 없다. 트레이를 비우고 python -m scripts.capture_empty를 먼저 돌린다")
    return cv2.imread(str(EMPTY_DIR / "empty.jpg")), yaml.safe_load((EMPTY_DIR / "rois.yaml").read_text(encoding="utf-8"))


def read_slots() -> tuple[dict[str, str | None], dict]:
    """({칸: 놓인 물체 ID 또는 None}, 로그에 남길 정보). 찬 칸에는 그 칸이 기본 자리인 물체가 있다고 본다
    (다 먹은 약통은 사람이 기본 자리에 돌려놓는다). mock은 모든 칸이 차 있다고 본다."""
    home = {c["기본 자리"]: obj for obj, c in load_cards().items()}
    if config.CAMERA_MODE == "mock":
        return {s: home.get(s) for s in SLOTS}, {}
    empty, ref = load_reference()
    lo, hi = ref.get("empty_below"), ref.get("full_above")
    if lo is None or hi is None:
        raise RuntimeError("칸 판정 기준값이 없다. python -m scripts.capture_empty --check로 값을 보고 "
                           "data/empty_slots/rois.yaml의 empty_below, full_above를 채운다")
    frame = capture()
    diffs = slot_diffs(frame, empty, ref["rois"])
    full, asked, tokens = {}, [], 0
    for s, d in diffs.items():
        if lo < d < hi:  # 애매한 칸만 Qwen-VL에 묻는다
            x, y, w, h = ref["rois"][s]
            full[s], used = _ask_vl(empty[y:y + h, x:x + w], frame[y:y + h, x:x + w])
            asked.append(s)
            tokens += used
        else:
            full[s] = d >= hi
    return {s: home.get(s) if full[s] else None for s in SLOTS}, {"diffs": diffs, "asked_vl": asked, "tokens": tokens}


def _ask_vl(empty: np.ndarray, now: np.ndarray) -> tuple[bool, int]:
    """애매한 칸을 빈 칸 사진과 나란히 보여 주고 묻는다. (칸에 물체가 있는가, 쓴 토큰 수)
    위에서 보면 약통은 그냥 원이라서 한 장만 주면 알아보지 못한다. 그래서 빈 칸과 비교하게 한다.
    Qwen을 못 쓰거나 답이 no가 아니면 차 있다고 본다. 못 꺼냈는데 성공이라고 말하는 쪽이 더 나쁘다."""
    if config.QWEN_MODE == "mock":
        return True, 0
    from src import planner
    images = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(
        cv2.imencode(".jpg", img)[1].tobytes()).decode()}} for img in (empty, now)]
    r = planner._client().chat.completions.create(
        model=config.QWEN_VL_MODEL, temperature=0, extra_body=config.QWEN_EXTRA_BODY,
        messages=[{"role": "user", "content": images + [{"type": "text", "text": VL_QUESTION}]}])
    return not r.choices[0].message.content.strip().lower().startswith("no"), r.usage.total_tokens
