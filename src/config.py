""".env를 읽어 설정값을 모듈 전역으로 둔다. 키, base URL, 모델 이름은 코드에 쓰지 않는다."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

QWEN_API_KEY = os.getenv("QWEN_API_KEY", "")
QWEN_BASE_URL = os.getenv("QWEN_BASE_URL", "")
QWEN_PLAN_MODEL = os.getenv("QWEN_PLAN_MODEL", "")
QWEN_FLASH_MODEL = os.getenv("QWEN_FLASH_MODEL", "")
QWEN_VL_MODEL = os.getenv("QWEN_VL_MODEL", "")
QWEN_JSON_MODE = os.getenv("QWEN_JSON_MODE", "json_schema")
# logs/에 기록된 Qwen 토큰 합이 이 값을 넘으면 Qwen을 더 부르지 않는다 (비용 상한)
QWEN_TOKEN_BUDGET = int(os.getenv("QWEN_TOKEN_BUDGET", "2000000"))
AUTORAG_CONFIG = os.getenv("AUTORAG_CONFIG", "./autorag.json")

# 실물 연결은 real을 명시했을 때만 한다.
ROBOT_MODE = os.getenv("ROBOT_MODE", "mock")
CAMERA_MODE = os.getenv("CAMERA_MODE", "mock")
QWEN_MODE = os.getenv("QWEN_MODE", "real")
AGORA_MODE = os.getenv("AGORA_MODE", "mock")
AUTORAG_MODE = os.getenv("AUTORAG_MODE", "mock")

CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", "0"))
