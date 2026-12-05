# discord-bot (븜끼봇)

Python(`py-cord`) 기반의 다목적 Discord 봇 프로젝트입니다.  
메이플스토리·던전앤파이터 게임 정보 조회, 주식/환율 및 날씨 조회, 이미지 검색·마인크래프트 서버 상태 확인 등 다양한 기능을 제공하며, PostgreSQL(Flyway)과 Apache Kafka를 연동해 명령어 통계·개인화 토큰 관리·로그 수집을 수행합니다.

---

## 주요 기능

명령어 접두사(Prefix)는 `븜 ` 입니다. (전체 안내: `븜 명령어`)

- **메이플스토리 (Nexon Open API)**
  - 캐릭터 기본/상세 정보(`븜 기본정보`, `븜 상세정보`), 어빌리티(`븜 어빌리티`), 오늘 운세(`븜 운세`)
  - 1주간 경험치 히스토리 그래프(`븜 경험치`, `븜 경험치v1`)
  - 코디 이미지 및 코디 컬렉션(`븜 코디`, `븜 컬렉션` — 제로/엔젤릭버스터 모드 전환 지원)
  - PC방/썬데이 메이플 공지(`븜 피씨방`, `븜 썬데이`), 보스 분배금 계산(`븜 분배금`), 메할일 스케줄(`븜 메할일`)
- **개인 넥슨 API 토큰 관리**
  - `븜 넥슨토큰`: 비공개 스레드에서 개인 Nexon Open API 토큰을 Fernet 암호화하여 PostgreSQL에 저장/관리 (개인정보 동의 및 사용 기록 연동)
- **던전앤파이터 (Neople Open API)**
  - 캐릭터 정보(`븜 던파정보`), 주간 던파 기록(`븜 주간던파`), 장비 정보(`븜 던파장비`)
- **금융 (주식 / 환율)**
  - 미국·한국 주식 시세 및 캔들 차트(`븜 미국주식`, `븜 미국차트`, `븜 한국주식`, `븜 한국차트`)
  - 환율 계산 및 조회(`븜 환율`)
- **날씨**
  - 지역별 날씨 조회(`븜 날씨`)
- **기본 / 유틸리티**
  - 이미지 검색(`븜 이미지`), 따라 말하기(`븜 따라해`), 마인크래프트 서버 상태 조회(`븜 마크서버`)
  - 커스텀 이모지 크게 출력 토글(`븜 이모지출력`, 관리자 전용)
- **관리자 / 통계**
  - 서버/사용자별 명령어 사용 통계(`븜 명령어통계`, `븜 사용자통계`), 디버그 명령어(`븜 디버그`)

---

## 기술 스택

- **Language / Runtime**: Python `3.11` (`.python-version`: `3.11.14`, Docker: `python:3.11-slim`)
- **Discord**: `py-cord==2.6.1`
- **Database / Migration**: PostgreSQL 15 (`asyncpg`, `SQLAlchemy`, `psycopg2-binary`), Flyway 10
- **Message Queue**: Apache Kafka 3.7.0 (`aiokafka`, `prd` 환경에서 명령어 로그 수집)
- **Data / Visualization / Crypto**: `yfinance`, `mplfinance`, `matplotlib`, `pandas`, `numpy`, `ddgs`, `mctools`, `cryptography`

---

## 환경 설정

### 1. Python 가상환경 (로컬 실행 시)
```bash
python3.11 -m venv dev.venv
source dev.venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 2. 환경변수 파일 준비
프로젝트의 환경변수는 용도별로 분리되어 있습니다.

1. **봇 애플리케이션 환경변수 (`env/app.env`)**
   ```bash
   cp env/app.env.example env/app.env
   ```
   Discord 봇 토큰(`BOT_TOKEN_PRD`, `BOT_TOKEN_DEV`), DB 접속 정보(`DB_*`), Nexon/Neople/Weather/Stock API 키, `NEXON_TOKEN_ENC_KEY`(Fernet 키), 관리자/마인크래프트 설정 등을 입력합니다.
   - `NEXON_TOKEN_ENC_KEY` 생성 예시:
     ```bash
     python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
     ```

2. **DB 컨테이너 전용 비밀번호 (`env/db.env`)**
   ```bash
   cp env/db.env.example env/db.env
   ```
   `POSTGRES_PASSWORD` 및 초기 계정 비밀번호(`DB_PASSWORD_*`)를 작은따옴표(`''`)로 감싸서 입력합니다.

3. **Docker Compose 루트 `.env`**
   `docker-compose.yml`에서 사용하는 `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PASSWORD`, `FLYWAY_SCHEMAS`, `APP_ENV`(`prd` 또는 `dev`)를 루트 `.env`에 설정합니다.

---

## 실행 및 배포

### 로컬 직접 실행
```bash
# 기본 실행 (PYTHON_RUN_ENV 미지정 시 prd)
python main.py

# 개발 환경으로 실행
PYTHON_RUN_ENV=dev python main.py
```

### Docker Compose 실행 (Kafka + PostgreSQL + Flyway + Bot)
```bash
docker compose up -d --build
```
봇 컨테이너만 빠르게 재빌드/재기동할 때는 제공된 스크립트를 사용할 수 있습니다.
```bash
./restart-bot
```

### 단일 컨테이너 빌드/실행 스크립트
```bash
# 운영(prd) 컨테이너 실행
bash deploy.sh

# 개발(dev) 컨테이너 실행
bash deploy-dev.sh

# 운영 이미지 tar 백업 (./temp/ 내 저장)
bash save-images.sh
```

---

## 프로젝트 구조

```text
discord-bot/
├─ main.py                      # 엔트리포인트 (봇 초기화, 명령어 등록, 이벤트 핸들러)
├─ bot.py                       # BumKkiBot 커스텀 Bot 클래스 (asyncpg DB 커넥터 보유)
├─ bot_helper.py                # 도움말/명령어 힌트 생성, 메모리 정리, 상태 갱신, 이모지 확대
├─ bot_logger.py                # 로깅 초기화 및 포맷 설정
├─ config.py                    # env/app.env 로드 및 전역 설정(API, DB, Kafka, 캐시/레이트리밋)
├─ requirements.txt             # Python 의존성 목록
├─ Dockerfile                   # python:3.11-slim 기반 이미지 정의
├─ docker-compose.yml           # kafka, db(postgres:15), flyway, discord-bot 서비스 구성
├─ deploy.sh / deploy-dev.sh    # 단일 Docker 컨테이너 빌드 및 실행 스크립트
├─ restart-bot / restart-test   # Docker Compose 재기동 스크립트
├─ save-images.sh               # 운영 Docker 이미지 tar 저장 스크립트
│
├─ env/                         # 환경변수 디렉토리
│  ├─ app.env.example           # 봇 통합 환경변수 템플릿
│  └─ db.env.example            # DB 컨테이너 비밀번호 템플릿
│
├─ service/                     # 도메인별 명령어 및 비즈니스 로직 (가이드: service/readme.md)
│  ├─ readme.md                 # Service 디렉토리 코딩 규칙 및 구조 설명
│  ├─ basic_command.py          # 기본/유틸리티 명령어 (따라해, 이미지, 마크서버, 이모지출력)
│  ├─ basic_utils.py            # 기본 명령어 유틸리티
│  ├─ maplestory/               # 메이플스토리 (command, utils, consts, exceptions, resolver)
│  ├─ nexon_token/              # 넥슨 개인 토큰 관리 (command, utils, consts, exceptions, session)
│  ├─ neoplednf/                # 던전앤파이터 (command, utils, exceptions)
│  ├─ finance/                  # 주식/환율 (command, utils, consts, exceptions, resolver)
│  ├─ weather/                  # 날씨 (command, utils, exceptions)
│  └─ debug/                    # 관리자/디버그/통계 (command, utils)
│
├─ common/                      # 범용 유틸리티
│  ├─ dbconnector.py            # asyncpg 기반 비동기 PostgreSQL 커넥터 및 쿼리 메서드
│  ├─ image.py                  # 이미지 처리 유틸리티
│  ├─ plot.py                   # matplotlib/한글 폰트 설정 및 차트 생성
│  ├─ text.py                   # 텍스트/숫자/임베드 포맷팅
│  ├─ time.py                   # KST 기준 날짜/시간 계산
│  └─ webhook.py                # Discord 웹후크 전송 (이모지 확대 출력 등)
│
├─ common_exceptions/           # 공통 예외 및 에러 메시지 매핑
│  ├─ base.py                   # 기본/초기화 예외 및 CommandFailure
│  ├─ client_exceptions.py      # 외부 API / 웹후크 예외
│  ├─ command_exceptions.py     # 명령어 실행 예외
│  └─ error_message.py          # MRO 기반 서비스별 예외 → 사용자 안내 메시지 통합 처리
│
├─ db/                          # 데이터베이스 초기화 및 마이그레이션
│  ├─ init/                     # 초기 DB 계정 생성 스크립트 (001_app_user.sh)
│  └─ migrations/               # Flyway SQL 마이그레이션 파일 (V*__*.sql)
│
├─ kafka/                       # Apache Kafka 연동 (prd 환경 명령어 로그 수집)
│  ├─ producer.py               # aiokafka 프로듀서
│  ├─ consumer.py               # 로그 컨슈머 (DB 적재)
│  └─ helper.py                 # Kafka 메시지 헬퍼
│
├─ assets/                      # 정적 리소스
│  ├─ font/                     # matplotlib/이미지 렌더링용 폰트 (NanumGothic, Maplestory)
│  ├─ icon/                     # 장비 등급 등 아이콘
│  └─ image/                    # 플레이스홀더/샘플 이미지
│
├─ data/                        # 런타임 데이터 및 정적 테이블
│  ├─ hidden/hidden_command.py  # 히든 명령어
│  ├─ img/                      # 명령어 응답용 이미지
│  ├─ json/                     # 운세 메시지 테이블 등
│  └─ logs/                     # 컨테이너 로그 파일 (bot.log)
│
└─ tests/                       # 테스트 스크립트
   ├─ test_image_search.py      # 이미지 검색 엔진별 동작 테스트
   ├─ test_maple_scheduler.py   # 메할일 스케줄러/파싱 테스트
   └─ test_nexon_token.py       # 넥슨 토큰 암호화/관리 테스트
```

---

## 테스트

```bash
python -m unittest discover -s tests
```
또는 개별 테스트 스크립트를 실행할 수 있습니다.
```bash
python tests/test_image_search.py
```
