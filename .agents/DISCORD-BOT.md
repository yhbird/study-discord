# DISCORD-BOT 개발 노트
<!-- 작성 방법: .agents/디스코드개발협약.md "DISCORD-BOT.md 작성 요령" 참고 -->

## Category별 DISCORD-BOT 개발 및 변경사항

### A: 기능추가
- [A001] `븜 메할일`에 `app_service.nexon_api_tokens` 개인 API 키 연동(`main` 미등록 시 `븜 넥슨토큰` 안내, `main`→`sub`→봇 기본 키 폴백, 사용 기록 갱신) 및 주간/월간 보스 전체 처치 완료 메시지 추가 (2026-12-06)
- [A002] `븜 넥슨토큰` 개인정보 수집 동의 시 동의 일시(KST)가 포함된 DM 고지 추가 (2026-12-06)
- [A003] `main.py`에 `@bot.after_invoke`(`warn_alias_command`)를 추가해 `aliases`로 명령어 호출 시(`SECRET_COMMANDS` 제외) 대표 명령어 사용 안내 메시지 발송 (2026-12-06)
- [A004] `븜 장비` 명령어 추가: 2배율 27슬롯 장비창 이미지(칭호·서브 시드링·안드로이드 연동, 스타포스·익셉셔널 빨간 테두리·잠재/에디 하단 줄무늬·주문서 강화 가능 마커·시드링 `Lv` 표시·무기 소울 잠재 등급 테두리 및 증폭 단계 원형 배지·중앙 레벨/이름/직업/전투력 표시), `/set-effect` 세트효과 요약, `EquipmentPresetViewer` 프리셋 전환 및 도움말 등록 (2026-12-14)

### B: 버그 발생 및 해결
- [B001] `ADMIN_CMD_4`가 `app.env`에 없어 `deb_log` 명령어 값이 `None` → 미해결 (2026-10-04)
- [B002] `븜 이미지` 결과 없음 반복 → 덕덕고 `i.js`가 403 차단, ddgs 9.2.3이 숨기고 빈 결과 반환 → ddgs 9.16.0 업그레이드로 해결 (2026-10-04)
- [B003] 던파 명령어에서 `DNFCIDNotFound`·`DNFCharacterNotFound` 안내가 안 나감 → `except NeopleAPIError`가 먼저 잡음 → MRO 기반 메시지 맵으로 해결 (2026-10-08)
- [B004] 넥슨 점검 중 메이플 명령어가 "기본 정보를 찾을 수 없어양" 안내 → 점검 응답(400 `OPENAPI00010`)을 일반 400으로 처리 → `NexonAPIMaintenance` 예외와 점검 안내 메시지 추가로 해결 (2026-10-22)
- [B005] `븜 메할일`에서 등록 보스와 다른 난이도로 처치 시 미처치로 표시되던 문제 → `_parse_scheduler_info`에서 `(content_name, cycle)` 기준 실제 처치 난이도(`cleared_other_difficulty`)를 수집해 미처치 목록에서 제외하도록 해결 (2026-12-06)
- [B006] `TokenManageView.refresh()`가 `discord.ui.View.refresh(components)`를 가려 메시지 갱신 시 `TypeError`로 봇이 재시작되던 문제 → `refresh_panel()`로 변경해 해결 (2026-12-06)

### C: 에러 대처 메뉴얼
- [C001] 시작 시 `Failed loading environment file` → `env/app.env` 없음 → `app.env.example` 복사 후 값 입력 (2026-10-04)
- [C002] 시작 시 `BOT_TOKEN_DEV` 관련 `AssertionError` → `app.env`에 옛 소문자 키가 남음 → 대문자로 변경 (2026-10-04)
- [C003] `븜 이미지` 결과 없음이 자주 뜸 → `python tests/test_image_search.py` 실행해 엔진별 실패 여부 확인 (2026-10-04)
- [C004] 넥슨 점검 확인 → 응답 `error.name`이 `OPENAPI00010`(게임 점검, 400)·`OPENAPI00011`(API 점검, 503), 게임 점검 중에도 OCID 조회(`/id`)는 200 정상 (2026-10-22)

### D: 봇의 특징과 정책 변경
- [D001] `븜 이미지`는 bing 엔진으로 검색되어 safesearch가 무시됨, 일반 채널은 `check_ban` 금칙어 필터에 의존 (2026-10-04)

### E: 기능 수정, 코드 수정
- [E001] env 파일 6개를 `env/app.env`로 통합, `config.py`·`basic_utils.py` 수정, 기존 파일은 `env/_old/` 백업 (2026-10-04)
- [E002] env 변수명 대문자 변경 `bot_token_*`→`BOT_TOKEN_*`, `kko_*`·`wth_*`·`stk_*`도 동일, 토큰 조회에 `.upper()` 사용 (2026-10-04)
- [E003] `ddgs` 9.2.3→9.16.0, `primp` 0.15.0→2.0.1 교체, `num_results`→`max_results`, `"No results found."` 예외 처리 추가 (2026-10-04)
- [E004] `븜 이미지`의 `time.sleep`·동기 DDGS 호출을 `asyncio.sleep`·`asyncio.to_thread`로 변경 (2026-10-04)
- [E005] 메이플·던파·날씨·넥슨토큰의 except 블록을 `common_exceptions/error_message.py`의 `handle_command_error`로 통합, 실패 시 `CommandFailure` 발생 (2026-10-08)
- [E006] `client_exceptions.py`의 미사용 YFinance·STK 중복 예외 삭제, finance는 `service/finance/exceptions.py` 사용 (2026-10-08)
- [E007] `nexon_api_error_handler`가 HTTP 상태보다 `error.name`을 먼저 확인, OCID resolver는 `NexonAPICharacterNotFound`만 부정 캐시 (2026-10-22)
- [E008] `븜 메할일` 보스 출력을 `(주기 순서, BOSS_ORDER, list_order_no)` 기준으로 정렬하고, `common/dbconnector.py`에 `record_nexon_api_token_usage`·`service/nexon_token/utils.py`에 `get_decrypted_user_tokens`·`record_token_usage` 추가 (2026-12-06)
- [E009] `븜 help`·`븜 도움말` 개별 리다이렉트 커맨드를 `@bot.command(name="명령어", aliases=["help", "도움말"])`로 통합하고 `븜 썬데이`에 `aliases=["선데이"]` 추가, `bot_helper.py` `build_command_hint()`에서 `c.aliases` 제외 (2026-12-06)
- [E010] `docker-compose.yml`에 `flyway` 서비스(`flyway/flyway:10`, `-baselineOnMigrate=true`) 추가, `discord-bot`은 flyway 완료 후 기동, `restart-bot`에 `set -e`·작업 디렉터리 고정·flyway 컨테이너 정리 추가 (2026-12-04)
- [E011] `NEXON_API_RPS_LIMIT`를 `config.py`로 이동(dev 5 / prd 500), 엔젤릭버스터 외형 모드명을 `일반`/`드레스업`으로 변경 (2026-12-04)
- [E012] `븜 메할일` 스케줄 조회 실패 메시지(400/403, `SCHEDULER_NOT_FOUND`)를 개인 API 키 확인 안내로 변경, 캐릭터 없음(`NexonAPICharacterNotFound`)은 `expected`로 실패 집계 제외 (2026-12-06)
- [E013] `븜 메할일` 보스 현황에서 일일 보스(`bossDaily`) 제외, 별칭 통합으로 미사용된 `deb_help_redirection` 삭제 (2026-12-06)
- [E014] `MapleEquipmentViewerConfig.GRADE_COLORS` RGB 값을 인게임 표준 잠재능력 색상으로 수정하고 정적 아이콘/아바타 다운로드 전용 `httpx.AsyncClient` 및 LRU 캐시 추가 (2026-12-14)

### F: 개발 및 설정 규칙
- [F001] 환경변수는 `env/app.env` 한 파일로 관리하고, 추가할 때 `app.env.example`도 같이 수정 (2026-10-04)
- [F002] 환경변수명은 대문자만 쓰고 값은 항상 `""`로 감싼다 (2026-10-04)
- [F003] 환경변수는 Python에서 `str`로 받고 필요할 때만 형변환 `int(os.getenv('X', '0'))` (2026-10-04)
- [F004] 변수명은 서비스 접두어를 붙이고(`BOT_TOKEN_*`, `DB_*`, `NEXON_*`, `KKO_*` 등) 추가 전 중복 확인 (2026-10-04)
- [F005] `load_dotenv`는 `config.py`에서 한 번만 호출, 다른 모듈은 `config.py` 상수를 import (2026-10-04)
- [F006] F001 예외: DB 컨테이너 비밀번호는 `env/db.env`로 분리, 값은 작은따옴표로 감싼다 (compose가 큰따옴표 안 `$`를 변수로 해석) (2026-10-05)
- [F007] 명령어 안내 메시지는 서비스 `exceptions.py`에 `{예외: 메시지}` 맵으로 정의, `command.py`는 `handle_command_error`로 처리 (2026-10-08)
- [F008] F006 보완: DB 접속 정보(`POSTGRES_USER`·`POSTGRES_DB`·`POSTGRES_PASSWORD`·`FLYWAY_SCHEMAS`)는 루트 `.env`(커밋 제외)에서 읽고, 앱 계정 비밀번호 `DB_PASSWORD_*`는 `env/db.env`에 둔다 (2026-12-04)

### 기타: 문서 작성 요령 및 규칙 변경
- [001] DISCORD-BOT 이력 작성 규칙, 범주화 및 index 추가, 범주별 줄바꿈을 통해 가독성 확보
- [002] AI 작업 지침 폴더를 `.claude/`에서 `.agents/`로 이동 (2026-12-04)
