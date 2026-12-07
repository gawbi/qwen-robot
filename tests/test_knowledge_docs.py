"""docs/의 물체 카드와 집안 규칙이 서로 모순되지 않는지 검사한다 (M1 모순 검수)."""
import re

from src.config import ROOT

DOCS = ROOT / "docs"


def _cards():
    cards = {}
    for p in sorted((DOCS / "objects").glob("obj_*.md")):
        fields = re.findall(r"^- ([^:\n]+): (.+)$", p.read_text(encoding="utf-8"), re.M)
        cards[p.stem] = {k: v.strip("` ") for k, v in fields}
    return cards


def test_cards_are_complete_and_homes_unique():
    cards = _cards()
    assert cards
    for stem, f in cards.items():
        assert f["ID"] == stem, f"{stem}: 파일 이름과 ID가 다르다"
        assert f["잡기 방식"] in {"grasp_small", "grasp_medium", "grasp_large"}, stem
        assert f["기본 자리"] in {"S1", "S2", "S3"}, stem
    homes = [f["기본 자리"] for f in cards.values()]
    assert len(homes) == len(set(homes)), f"기본 자리가 겹친다: {homes}"


def test_rules_use_known_objects_and_one_owner_each():
    cards = _cards()
    rules = list((DOCS / "rules").glob("house_*.md"))
    assert rules
    for p in rules:
        table = p.read_text(encoding="utf-8").split("\n## 시간대별로 받는 약\n", 1)[1].split("\n## ", 1)[0]
        owner = {}
        # 머리 줄(| 사람 |)과 구분 줄(|---|)을 뺀 표의 각 행
        for row in re.findall(r"^\| (?!사람 )(.+)\|$", table, re.M):
            person, *cells = [c.strip() for c in row.split("|")]
            for obj in re.findall(r"obj_[a-z0-9_]+", " ".join(cells)):
                assert obj in cards, f"{p.name}: 카드가 없는 물체 {obj}"
                assert owner.setdefault(obj, person) == person, f"{p.name}: {obj}를 두 사람이 받는다"
        assert owner, f"{p.name}: 시간대 표를 읽지 못했다"
