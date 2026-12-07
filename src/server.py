"""명령 하나를 처리하는 흐름: 의도 → 칸 확인 → 검색 → 계획 → 검증(실패하면 재계획 1회) → 실행.
cli.py와 Agora용 OpenAI 호환 /chat/completions(M6)가 같은 handle()을 쓴다."""
from src import planner, retrieval, robot, validator, vision
from src.knowledge import load_rules
from src.logger import RunLog

ASK_PERSON = "누구 약인지 이름을 같이 말씀해 주세요. 예: A인데 아침약 줘"
ASK_TIME = "아침, 점심, 저녁 중 언제 약인지 말씀해 주세요."
REFUSE = "계획이 집안 규칙과 맞지 않아서 이번에는 드리지 않을게요. 다시 말씀해 주세요."


def handle(text: str, slots: dict | None = None) -> dict:
    """{"message": 들려줄 말, "plan", "violations", "executed", "sources"}. slots를 주면 카메라 대신 쓴다(평가용)."""
    log = RunLog(text)
    try:
        return _handle(text, slots, log)
    except Exception as e:
        log.step("error", error=repr(e))
        raise


def _handle(text: str, slots: dict | None, log: RunLog) -> dict:
    cmd = planner.parse_command(text)
    log.step("parse", **cmd)
    if cmd["intent"] == "stop":  # 정지는 검색과 계획을 건너뛴다
        log.step("execute", done=[robot.stop()])
        return {"message": "멈췄어요."}
    if not cmd["person"] or not cmd["time"]:
        msg = ASK_TIME if cmd["person"] else ASK_PERSON
        log.step("clarify", message=msg)
        return {"message": msg}

    slots = slots or vision.read_slots()
    log.step("slots", slots=slots)
    queries, docs = retrieval.search_for(load_rules()[cmd["person"]]["name"], cmd["time"])
    sources = {d["source"] for d in docs}
    log.step("retrieval", queries=queries, hits=[[d["source"], d["score"]] for d in docs])

    retry = None
    for attempt in (1, 2):
        plan, meta = planner.plan(text, cmd, slots, docs, retry)
        violations = validator.check(plan, person=cmd["person"], time=cmd["time"], slots=slots, sources=sources)
        log.step("plan", attempt=attempt, plan=plan, violations=violations, **meta)
        if not violations:
            break
        retry = (plan, violations)
    else:
        log.step("refuse", message=REFUSE)
        return {"message": REFUSE, "plan": plan, "violations": violations, "sources": sorted(sources)}

    done = robot.run(plan["steps"])
    log.step("execute", done=done)
    return {"message": plan["message"], "plan": plan, "violations": [], "executed": done, "sources": sorted(sources)}
