# 실행 절차: 텍스트, 실물 로봇, 화면과 음성

[README](../README.md)에서 옮겨 온 문서다. 본문의 경로는 저장소 루트 기준이다. 설치는 [setup.md](setup.md)에 있다.

## 텍스트로 전체 흐름 돌려 보기 (M2)

로봇, 카메라, 음성 없이 문장 하나로 의도, 칸 확인, 검색, 계획, 검증, 실행을 돌린다. 단계마다 `logs/날짜.jsonl`에 한 줄씩 남는다.

```bash
conda activate lerobot && cd ~/큐웬로봇
QWEN_MODE=mock AUTORAG_MODE=lite python -m src.cli --once "A인데 아침약 줘"
python -m src.cli          # 대화형. .env의 모드 값을 그대로 쓴다
```

- 명령마다 `[AutoRAG]`, `[Qwen]` 호출 줄이 찍힌다. 어떤 검색어로 무엇을 찾았고, 어느 모델이 몇 초, 몇 토큰으로 계획했는지 보인다. 모의 검색일 때는 `[검색 모의]`로 찍힌다.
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

## 화면과 음성으로 돌리기 (M4~M6)

자세 기록, 칸 보정, 전체 흐름 실행, 음성 대화를 브라우저 화면 하나에서 한다. 로봇은 한 번에 한 프로그램만 잡을 수 있으므로 다른 로봇 프로그램은 끄고 켠다.

```bash
conda activate lerobot && cd ~/큐웬로봇
ROBOT_MODE=real CAMERA_MODE=real AGORA_MODE=real python -m scripts.pose_gui
```

- 브라우저에 자세와 보정 화면(`http://127.0.0.1:8765`)이 열린다. 켜면 팔은 지금 자세를 유지한다. [리더 따라가기]를 누르면 팔로워가 리더 자세로 천천히 간 뒤 리더를 따라 움직인다.
- 칸 판정 맞추기 패널을 위에서부터 차례로 한다. 조명이나 자리가 바뀌면 다시 한다.

  | 단계 | 하는 일 |
  |---|---|
  | 1 | 트레이를 비우고 빈 트레이 사진 찍기 |
  | 2 | 카메라 화면에서 칸 위치 그리기 |
  | 3, 4 | 빈 칸일 때와 약통을 놓았을 때 숫자 기록 |
  | 5 | 빈 칸과 찬 칸을 가르는 판정 기준 정하기 |
  | 6 | 원래 약통 3개를 놓고 견본 사진 찍기 |
  | 7 | 약통을 바꿔 놓으며 Qwen 사진 확인 시험. 보낸 사진과 답은 `logs/identity/`에 남는다 |
  | 8 | 원래 약통 확인 켜기 |

- 음성 대화: 화면 위의 [음성 대화 →]로 들어가 [음성 시작]을 누른다. 왼쪽에 카메라와 칸 상태, 오른쪽에 지금 하는 단계와 계획과 근거 문서가 보인다. `.env`에 `AGORA_APP_ID`, `AGORA_APP_CERTIFICATE`, `LLM_SERVER_API_KEY`가 있어야 하고, Agora 클라우드가 우리 서버를 부를 수 있게 `ngrok`이 설치되어 있어야 한다(`PUBLIC_BASE_URL`을 비워 두면 음성을 켤 때 ngrok을 띄운다).
- 공개 주소로는 `/chat/completions` 하나만 열리고 `LLM_SERVER_API_KEY`가 있어야 불린다. 자세와 보정 화면은 이 컴퓨터에서만 열린다.
- 명령마다 터미널에 `[Qwen-VL]`, `[AutoRAG]`, `[Qwen]` 호출 줄이 찍힌다. 어떤 검색어로 무엇을 찾았고, 어느 모델이 몇 초, 몇 토큰으로 계획했는지 한 줄씩 보인다.
- 리더 암이 연결되지 않아도 켜진다. 이때는 [리더 따라가기]만 쓸 수 없다.
- 끝낼 때는 화면의 [끝내기]를 누른다. 팔이 앉은 자세로 천천히 돌아간 뒤 토크가 꺼진다.
- 앉은 자세인데 관절 값이 0° 근처가 아니면 영점이 풀린 것이다. 그 관절을 앉은 자세 방향으로 맞춰 두고 `python -m scripts.grip_zero --zero --joint 관절이름`을 실행한다.
