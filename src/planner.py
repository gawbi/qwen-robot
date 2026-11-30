"""Qwen 계획 (JSON Schema 모드). 계획 호출은 M2에서 채운다."""
import json
import re

from src.config import ROOT


def load_plan_schema() -> dict:
    """docs/actions.md의 '계획 JSON 스키마' 절에 있는 JSON을 읽는다. 문서와 코드가 같은 스키마를 쓰게 하려고 복사하지 않는다."""
    text = (ROOT / "docs" / "actions.md").read_text(encoding="utf-8")
    m = re.search(r"^## 계획 JSON 스키마$.*?^```json\n(.*?)^```", text, re.S | re.M)
    if not m:
        raise ValueError("docs/actions.md에서 '## 계획 JSON 스키마' 절의 json 블록을 찾지 못했다")
    return json.loads(m.group(1))
