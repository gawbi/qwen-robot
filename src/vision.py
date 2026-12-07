"""손목 카메라로 칸 상태를 읽는다. 팔이 기본 자세(관찰 자세)에 있을 때만 부른다. 실제 카메라(빈 칸 사진과 비교, 애매하면 Qwen-VL)는 M4에서 붙인다."""
from src import config
from src.knowledge import load_cards

SLOTS = ("S1", "S2", "S3")


def read_slots() -> dict[str, str | None]:
    """{칸: 놓인 물체 ID 또는 None}. mock은 모든 물체가 카드의 기본 자리에 있다고 본다."""
    if config.CAMERA_MODE != "mock":
        raise NotImplementedError("실제 카메라는 M4에서 붙인다. CAMERA_MODE=mock으로 둔다")
    home = {c["기본 자리"]: obj for obj, c in load_cards().items()}
    return {s: home.get(s) for s in SLOTS}
