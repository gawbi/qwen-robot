# 큐웬 로봇

다시 학습하지 않고, 말 한마디로 규칙을 바꾸는 가정 돌봄 로봇팔.

## 설치와 환경 점검 (M0)

Ubuntu 24.04, x86_64 기준이다. 아래 순서대로 설치하고 마지막에 `python -m scripts.check_env` 하나로 확인한다. 대회 당일 키를 바꾼 뒤에도 같은 스크립트를 다시 돌린다.

### 1. Python 환경과 LeRobot

로봇 제어 코드가 LeRobot을 직접 불러야 하므로, 기체 설정에 쓰는 conda 환경 `lerobot`을 그대로 쓴다. LeRobot(0.6.2 편집 설치, 커밋 `8c920c42`), 팔로워 `rebot_b601_home_follower`, 리더 `so102_b601_leader` 설치와 보정은 [gawbi/single_rebot_lerobot](https://github.com/gawbi/single_rebot_lerobot) README를 따른다. LeRobot을 main 브랜치로 새로 설치하지 않는다. 그 저장소의 패치가 이 버전을 기준으로 만들어졌다.

```bash
conda activate lerobot
# AutoRAG용 Node 24 이상. 시스템 Node(v22)는 건드리지 않는다.
# 미리 확인해 보니 새 패키지 5개와 openssl 패치 업데이트만 생긴다.
conda install -y -c conda-forge "nodejs>=24"
```

ROS 2를 source한 셸에서는 pytest가 ROS 플러그인을 불러와 실패한다. pytest 앞에 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`을 붙인다.

### 2. 프로젝트 의존성

```bash
pip install -r requirements.txt
cp .env.example .env   # Qwen 키, base URL, 모델 이름을 채운다
```

모델 이름을 모르면 `.env`에 키와 base URL만 넣고 4번 점검을 먼저 돌린다. 설치 뒤에도 LeRobot이 그대로인지 4번 점검의 마지막 항목으로 확인한다. "Qwen 모델 목록" 항목이 쓸 수 있는 모델 후보를 보여 준다.

### 3. AutoRAG Agent

```bash
npm install -g @autorag/librarian    # lerobot 환경의 Node로 설치된다 (2.16.4 확인)
autorag --version
mkdir -p ~/.autorag                  # 없으면 setup이 setup.lock을 못 만들고 멈춘다
autorag init --config ./autorag.json --search-paths ./docs --workspace .
```

**MinSync는 직접 빌드한다.** AutoRAG는 색인·검색 엔진 MinSync 없이는 돌지 않는다(설정으로 끌 수 없다). 그런데 자동 설치가 받는 공식 파일은 GLIBC 2.43을 요구해서 Ubuntu 24.04(GLIBC 2.39)에서는 `write EPIPE`로 실패한다. lerobot 환경과 분리된 conda 환경에서 AutoRAG가 요구하는 버전(0.7.9)을 빌드해 작업 폴더의 `.autorag/bin/`에 넣는다. 코어 4개로 약 13분 걸렸다.

```bash
conda create -y -n autorag-build -c conda-forge rust libprotobuf
E=~/miniforge3/envs/autorag-build
PATH=$E/bin:/usr/bin:/bin PROTOC=$E/bin/protoc CARGO_BUILD_JOBS=4 \
  taskset -c 0,2,4,6 $E/bin/cargo install minsync --version 0.7.9 --locked --root $E
mkdir -p .autorag/bin && install -m 755 $E/bin/minsync .autorag/bin/minsync
.autorag/bin/minsync --version       # minsync 0.7.9
```

`autorag.json`에 아래 항목을 넣는다. base URL과 모델 ID는 `.env` 값을 그대로 쓰고, 키는 환경변수 이름(`QWEN_API_KEY`)만 적는다. 환경마다 값이 다르므로 이 파일은 커밋하지 않는다(`.gitignore`).

```json
{
  "model": {
    "provider": "qwen",
    "id": "QWEN_FLASH_MODEL 값",
    "api": "openai-completions",
    "baseUrl": "QWEN_BASE_URL 값",
    "apiKeyEnv": "QWEN_API_KEY"
  },
  "jev": {
    "backend": "sllm",
    "sllm": { "model": { "provider": "qwen", "id": "QWEN_FLASH_MODEL 값", "api": "openai-completions", "baseUrl": "QWEN_BASE_URL 값", "apiKeyEnv": "QWEN_API_KEY" } }
  },
  "queryDecomposition": false,
  "minSync": { "enabled": true, "autoInstall": true },
  "jikji": { "enabled": false }
}
```

- `jikji`: 문서 탐색 준비 도구인데 설치에 Rust 빌드가 또 필요하고, 검색에는 쓰이지 않아서 끈다.
- `jev`: AutoRAG는 판단 모델(Jev)을 끌 수 없다. `backend: "sllm"`으로 두면 Jev 서버 대신 위 Qwen 모델이 판단까지 맡는다.
- `queryDecomposition: false`: 질문 나누기도 검색 모델(Qwen)이 하게 한다. 기본값은 OpenRouter 모델이다.

```bash
set -a; source .env; set +a      # autorag가 QWEN_API_KEY를 읽게 한다
autorag setup                    # MinSync와 임베딩 준비 상태. 막힌 항목은 안내대로 조치
autorag refresh                  # docs/ 색인. 모델 없이 돈다
autorag health --json            # Qwen 연결과 실제 응답 확인
autorag search "잡기 방식은 몇 가지인가요?" --json
autorag lite retrieve "잡기 방식은 몇 가지인가요?" --top-k 5 --json   # 모델 없이 검색만 (Lite)
```

- 지금 색인은 단어 기반(sparse)만 쓴다. 의미 기반(dense) 임베딩은 `inl serve` 데몬이 따로 있어야 해서 켜지 않았다. 2026-12-07에 질문 5개("잡기 방식은 몇 가지인가요?", "A는 아침에 무슨 약을 받나요?", "해담은 어느 칸에 있어?", "흰 통에 파란 뚜껑 약통", "B한테 점심약 줘")로 시험했을 때 모두 정답 문서가 1위였다. 평가(M3)에서 검색 적중률이 낮으면 그때 dense를 켠다.
- `fsearch: binary-missing`은 파일 이름 검색 도구가 없다는 뜻이다. 검색 결과에는 영향이 없다.
- `autorag health`가 Qwen 연결에서 계속 실패하면 `.env`의 `AUTORAG_MODE`를 `lite`로 두고, 검색은 Lite로 하고 판단은 우리 서버의 Qwen이 한다.

### 4. 점검 순서

```bash
python -m scripts.check_env            # Qwen VL은 단색 그림으로 확인
python -m scripts.check_env --camera   # 카메라 사진으로 확인
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest tests -q
```

`check_env`는 아래 순서로 확인하고, 실패한 항목은 이유를 보여 준다.

| 순서 | 항목 | 실패하면 |
|---|---|---|
| 1 | `.env` 값 | 비어 있으면 Qwen 점검은 건너뛴다. |
| 2 | Qwen 모델 목록 | 모델 ID가 목록에 없으면 후보를 보여 준다. 그중에서 골라 `.env`를 고친다. |
| 3 | Qwen 대화 (FLASH) | 키, base URL, 리전이 맞는지 본다. |
| 4 | Qwen 계획 스키마 (PLAN) | `docs/actions.md` 스키마로 JSON Schema 모드를 실제로 호출한다. 400 오류면 모델이 Schema 모드를 지원하는지 확인하고, 안 되면 `QWEN_JSON_MODE=json_object`로 바꾼다. |
| 5 | Qwen-VL | VL 모델 ID와 이미지 입력 확인. |
| 6 | Node.js | 24 이상인지 확인한다. 아니면 1번의 conda 설치를 다시 확인한다. |
| 7 | AutoRAG | `AUTORAG_MODE`가 `agent`면 `autorag health`, `lite`면 `autorag lite status`까지 확인한다. |
| 8 | LeRobot reBot | `lerobot`, `motorbridge`, `lerobot_robot_dual_rebot`, `lerobot_robot_rebot_home` 설치 확인. |

Qwen을 먼저 보는 이유가 있다. 키의 리전에 따라 JSON Schema 모드를 쓸 수 있는지가 갈리고, 그 결과에 따라 계획기 구현이 달라진다. 2026-11 문서 기준으로 JSON Schema 모드는 qwen4-max, Qwen3.7-Plus, Qwen3.7/3.8-Flash 계열 등 일부 모델만 지원하고, 싱가포르 리전은 아직 지원하지 않는다.

### 5. 로봇 연결 확인 (기체를 연결했을 때)

포트 확인, 보정(`calib_web.py`), 텔레옵은 [gawbi/single_rebot_lerobot](https://github.com/gawbi/single_rebot_lerobot) README 순서대로 한다. 이 프로젝트에서 따로 챙길 것은 아래와 같다.

- `ls /dev/serial/by-id/`로 찾은 경로를 `.env`의 `ROBOT_PORT`, `LEADER_PORT`에 넣는다.
- `--robot.max_relative_target`은 쓰지 않는다. MIT 모드에서 힘까지 묶여 wrist_flex가 내려가지 않는다. 이동 속도 상한은 `robot.py`가 자세 사이를 `ROBOT_MAX_SPEED_DEG_S` 이하로 나눠 보내는 방식으로 건다(M4).
- 손목 카메라(RealSense D435)는 USB 일련번호를 `.env`의 `CAMERA_SERIAL`에 넣는다. 일련번호는 `ls /dev/v4l/by-id/`에 나온 이름 끝의 숫자다. D435는 영상 장치가 여러 개로 잡히고 `/dev/video` 번호가 꽂을 때마다 바뀌어서, 코드가 일련번호로 컬러 영상 장치를 찾는다(`src/vision.py`의 `camera_source`). USB 3 포트에 꽂는다. 마운트는 `hardware/d435_wrist_mount/`에 있다.

## 텍스트로 전체 흐름 돌려 보기 (M2)

로봇, 카메라, 음성 없이 문장 하나로 의도 → 칸 확인 → 검색 → 계획 → 검증 → 실행을 돌린다. 단계마다 `logs/날짜.jsonl`에 한 줄씩 남는다.

```bash
conda activate lerobot && cd ~/큐웬로봇
QWEN_MODE=mock AUTORAG_MODE=lite python -m src.cli --once "A인데 아침약 줘"
python -m src.cli          # 대화형. .env의 모드 값을 그대로 쓴다
```

- `QWEN_MODE=mock`은 규칙 표에서 바로 정답 계획을 만든다. Qwen 없이 흐름과 평가 정답을 확인할 때 쓴다.
- 검색어는 말 그대로가 아니라 "A 아침 받는 약"처럼 다시 만들고, 규칙에 나온 물체의 카드가 결과에 없으면 물체 ID로 한 번 더 찾는다(`src/retrieval.py`).
- 검증기(`src/validator.py`)가 `docs/actions.md`의 제약 8개를 검사한다. 어기면 위반 문장을 붙여 Qwen에게 한 번 더 계획하게 하고, 그래도 어기면 실행하지 않는다.
- Qwen 토큰은 `logs/`에 기록된 합이 `.env`의 `QWEN_TOKEN_BUDGET`을 넘으면 더 부르지 않는다.

## 로봇과 카메라 붙이기 (M4)

집기와 놓기는 학습한 정책이 아니라, 리더 암으로 기록한 자세 사이를 관절 보간으로 움직이는 방식이다(`src/robot.py`). 팔 관절 최고 속도는 `.env`의 `ROBOT_MAX_SPEED_DEG_S`(기본 18°/s)를 넘지 않는다. 실물에는 `ROBOT_MODE=real`, `CAMERA_MODE=real`일 때만 연결한다.

### 0. 시작 전에: 그리퍼 영점 확인

그리퍼 모터 영점이 가끔 풀린다(닫힌 그리퍼가 0이 아니라 +359도쯤으로 읽히고, 닫으라고 해도 닫히지 않는다). 원인은 아직 모르고, 전원을 껐다 켜도 유지되는 것은 확인했다. 연결할 때 이 값을 검사해서 풀려 있으면 움직이기 전에 멈춘다. 팔이 앉은 자세이고 자세 화면이 꺼진 상태에서:

```bash
python -m scripts.grip_zero          # 닫힌 그리퍼가 0 근처로 읽히는지 본다
python -m scripts.grip_zero --zero   # 아니면 그리퍼를 손으로 끝까지 닫아 두고 실행한다. 그 자리를 0으로 저장한다
```

### 1. 자세 기록 (팔로워와 리더를 연결하고)

```bash
conda activate lerobot && cd ~/큐웬로봇
ROBOT_MODE=real python -m scripts.record_poses
```

- 시작하면 팔로워가 리더의 지금 자세로 천천히 간다. 그동안 리더를 움직이지 않는다. 그 뒤로는 리더를 그대로 따라 움직인다.
- 팔을 원하는 자세에 두고 이름을 친 뒤 Enter를 누르면 `data/poses.yaml`에 저장된다. 같은 이름을 다시 치면 덮어쓴다.
- 자세는 13개다: `home`, `S1_above`, `S1_grasp`, `S2_above`, `S2_grasp`, `S3_above`, `S3_grasp`, 바구니마다 `basket_xxx_S1_above`, `basket_xxx_S2_above`, `basket_xxx_S3_above`.
  - `home`은 손목 카메라로 트레이 3칸이 한 화면에 들어오는 관찰 자세다.
  - `Sn_grasp`는 그리퍼를 벌린 채 손가락이 약통 양옆에 온 자세, `Sn_above`는 거기서 손목 방향을 그대로 두고 약통 높이보다 위로 올린 자세다.
  - `basket_xxx_Sn_above`는 Sn 칸에서 꺼낸 약통을 놓는 바구니 안 자리 위 자세다. 약통마다 자리가 달라서 한 사람이 여러 통을 받아도 겹치지 않는다. 자리끼리 중심을 7cm쯤 띄운다.
- 잡기 방식은 물체 카드에 적힌 것만 기록한다(지금은 `grasp_medium` 하나). 그 약통을 잡기 직전만큼 그리퍼를 벌린 채로 이름을 친다. 닫는 값은 기록하지 않는다. 닫을 때는 끝까지 닫으라고 명령하고, 쥐는 힘은 드라이버가 제한한다.
- `q`를 치면 끝난다. 팔이 앉은 자세로 천천히 돌아간 뒤 토크가 꺼진다.

### 2. 약통 없이 천천히 가 보기

```bash
ROBOT_MODE=real python -m scripts.record_poses --replay home S1_above S1_grasp S1_above basket_yellow_S1_above home
```

Enter를 누를 때마다 한 자세씩 간다. Ctrl+C를 누르면 그만두고 앉은 자세로 돌아간다. 처음에는 아래 세 가지를 본다.

1. Enter를 기다리는 동안(명령을 보내지 않는 동안) 팔이 자세를 그대로 유지하는가. 처음 볼 때는 팔 아래에 손을 받치고 본다.
2. 자세 사이를 지나는 길이 트레이나 바구니에 닿지 않는가. 닿으면 `_above` 자세를 더 높게 다시 기록한다.
3. 전원을 껐다 켠 뒤에도 같은 자세가 같은 자리로 가는가.

### 3. 실제로 집어 보기 (카메라 없이)

```bash
ROBOT_MODE=real CAMERA_MODE=mock QWEN_MODE=mock AUTORAG_MODE=mock python -m src.cli --once "A인데 아침약 줘"
```

카메라가 mock이면 모든 칸이 차 있다고 보고, 성공 확인은 하지 않는다. 움직이는 순서는 `docs/actions.md`의 "move 한 번" 순서와 같다.

### 4. 손목 카메라로 칸 확인 (마운트를 단 뒤)

1. 카메라 화면을 보면서 관찰 자세를 다시 잡는다. 이 환경의 OpenCV는 창을 띄우지 못하므로 미리보기는 `ffplay`로 본다. 카메라는 한 번에 한 프로그램만 쓸 수 있으니 다 보면 닫는다.

   ```bash
   ffplay -f v4l2 -video_size 1280x720 "$(CAMERA_MODE=real python -c 'from src import vision; print(vision.camera_source())')"
   ```

   그 상태에서 `python -m scripts.record_poses`로 `home`을 다시 기록한다. 카메라를 달면 손목 둘레가 달라지므로 다른 자세가 여전히 안 닿는지도 2번처럼 다시 본다.
2. 트레이를 비우고 기준 사진을 찍는다. 뜨는 창에서 S1, S2, S3 순서로 칸을 마우스로 끌어 고른다.

   ```bash
   ROBOT_MODE=real CAMERA_MODE=real python -m scripts.capture_empty
   ```

3. 칸이 비었을 때와 약통이 있을 때, 조명을 바꿔 가며 차이 값을 여러 번 본다.

   ```bash
   ROBOT_MODE=real CAMERA_MODE=real python -m scripts.capture_empty --check
   ```

   본 값으로 `data/empty_slots/rois.yaml`의 기준값 두 개를 정해 넣는다. 차이가 `empty_below` 이하면 빈 칸, `full_above` 이상이면 찬 칸이고, 그 사이는 Qwen-VL에 빈 칸 사진과 나란히 보여 주고 묻는다. 기준값이 비어 있으면 칸을 읽지 않고 오류를 낸다.
4. `.env`에서 `ROBOT_MODE=real`, `CAMERA_MODE=real`로 두고 `python -m src.cli`로 전체를 돌린다. 실행한 뒤 꺼낸 칸이 아직 차 있으면 그 단계만 한 번 다시 하고, 그래도 차 있으면 못 꺼낸 약 이름을 말한다.
