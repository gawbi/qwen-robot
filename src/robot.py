"""reBot 제어. 실물(LeRobot, poses.yaml 자세, 속도 상한)은 M4에서 붙인다. mock은 할 일을 기록만 한다."""
from src import config


def _need_mock():
    if config.ROBOT_MODE != "mock":
        raise NotImplementedError("실물 로봇은 M4에서 붙인다. ROBOT_MODE=mock으로 둔다")


def run(steps: list[dict]) -> list[str]:
    """검증을 통과한 계획의 move 단계를 순서대로 실행하고 기본 자세로 돌린다. 실행한 동작을 돌려준다."""
    _need_mock()
    return [f"move {s['object']} {s['from']}→{s['to']} {s['grasp']}" for s in steps] + ["home"]


def stop() -> str:
    _need_mock()
    return "stop"
