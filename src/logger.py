"""모든 단계를 logs/에 JSONL로 남긴다. 명령 하나가 run_id 하나다. 평가와 실패 분석에 쓴다."""
import json
import time
import uuid
from datetime import datetime

from src.config import ROOT

LOG_DIR = ROOT / "logs"
listeners = []  # 단계 기록을 받아 보는 함수들(근거 표시 화면). 화면 오류가 기록을 막지 않는다


class RunLog:
    def __init__(self, text: str):
        self.run_id = uuid.uuid4().hex[:8]
        self.t0 = time.perf_counter()
        self.step("input", text=text)

    def step(self, name: str, **data):
        """한 단계를 한 줄로 쓴다. t_ms는 명령을 받은 뒤 지난 시간이다."""
        rec = {"ts": datetime.now().isoformat(timespec="milliseconds"), "run_id": self.run_id, "step": name,
               "t_ms": round((time.perf_counter() - self.t0) * 1000), **data}
        LOG_DIR.mkdir(exist_ok=True)
        with (LOG_DIR / f"{datetime.now():%Y-%m-%d}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        for listen in listeners:
            try:
                listen(rec)
            except Exception as e:
                print(f"단계 표시 오류: {e!r}", flush=True)


def used_tokens() -> int:
    """logs/에 남은 Qwen 토큰 합.
    shortcut: 로그를 지우면 0부터 다시 센다. 실제 청구액은 콘솔의 Budgets로 본다."""
    return sum(json.loads(line).get("tokens", 0)
               for p in LOG_DIR.glob("*.jsonl") for line in p.open(encoding="utf-8"))
