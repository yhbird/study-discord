from datetime import date
from typing import Tuple, Dict

from common_exceptions.base import BotBaseException
from common.image import ImageBaseConfig
from config import NEXON_CHARACTER_IMAGE_URL, NEXON_API_RPS_LIMIT # Nexon Open API Rate Limit 방지용 시간 간격

NEXON_API_RPS_LIMIT = NEXON_API_RPS_LIMIT

class MapleStoryVars:
    DIFFICULT_MAP = {
        "easy"   : "이지",
        "normal" : "노말",
        "hard"   : "하드",
        "chaos"  : "카오스",
        "extreme": "익스트림",
    }
    QUEST_STATE_MAP = {
        "0" : "미진행",
        "1" : "퀘스트 진행중",
        "2" : "퀘스트 완료",
    }
    CONTENT_COUNT_UNIT = {
        "tower"  : "층",
        "score"  : "점",
        "point" : "pt",
        "stage" : "스테이지"
    }
    CONTENT_CYCLE_MAP = {
        "bossDaily"  : "[일일]",
        "bossWeekly" : "[주간]",
        "bossMonthly": "[월간]",

    }
    CONTENT_CYCLE_ORDER = {
        "bossDaily": 0,
        "bossWeekly": 1,
        "bossMonthly": 2,
    }
    # 인게임 보스 진행 순서 (등록된 보스 출력 정렬용)
    BOSS_ORDER = (
        "자쿰", "매그너스", "힐라", "파풀라투스",
        "피에르", "반반", "블러디 퀸", "벨룸",
        "핑크빈", "시그너스",
        "스우", "데미안", "가디언 엔젤 슬라임", "루시드", "윌",
        "더스크", "진 힐라", "듄켈",
        "선택받은 세렌", "감시자 칼로스", "최초의 대적자", "카링",
        "찬란한 흉성", "벨로나", "림보", "발드릭스",
        "검은 마법사",
    )
    # 외형에 영향을 주는 장착 부위 (코디 표시 순서) (2026-11-23, Opus 5.5)
    LOOK_SLOT_ORDER = (
        "모자", "얼굴장식", "눈장식", "귀고리", "상의", "하의",
        "신발", "장갑", "망토", "보조무기", "무기",
    )
    # 장비 외형이 보이는 보조무기 종류 (방패만 캐릭터 외형에 표시됨) (2026-11-23, Opus 5.5)
    LOOK_VISIBLE_SUB_WEAPON_PARTS = ("방패",)
    # 장착 장비 외형을 보여주는 캐시 아이템 키워드 (예: 반투명 모자) (2026-11-23, Opus 5.5)
    SEMI_TRANSPARENT_KEYWORD = "반투명"
    # 외형 모드가 2개인 직업: {직업: (look_mode "0" 이름, look_mode "1" 이름)} (2026-11-23, Opus 5.5)
    DUAL_LOOK_CLASSES = {
        "제로": ("알파", "베타"),
        "엔젤릭버스터": ("일반", "드레스업"),
    }
    # 다른 외형 모드 이미지를 찾을 과거 기록 일수 (하루 API 1~2회 호출) (2026-11-24, Opus 5.5)
    LOOK_MODE_IMAGE_SEARCH_DAYS = 7
    # 스타포스 최근 시도 조회 기본 설정 (2026-12-13, Gemini 4 Hydrogen)
    # live/test 토큰별 제한, 최소 조회 시작일, 기간 옵션 추가 (2026-12-15, Gemini 4 Hydrogen)
    STARFORCE_DEFAULT_LIMIT = 100
    STARFORCE_TEST_LIMIT = 10
    STARFORCE_API_PAGE_SIZE = 1000
    STARFORCE_SEARCH_DAYS = 30
    STARFORCE_MIN_DATE = date(2023, 12, 27)
    STARFORCE_LIVE_BATCH_SIZE = 40
    STARFORCE_TEST_BATCH_SIZE = 5
    STARFORCE_LIVE_RPS_LIMIT = 500
    STARFORCE_TEST_RPS_LIMIT = 5
    STARFORCE_PERIOD_OPTIONS: Dict[str, int | None] = {
        "3개월": 90,
        "6개월": 180,
        "1년": 365,
        "전체": None,
    }

class MaplestoryUrls:
    OCID = "/maplestory/v1/id"
    POP = "/maplestory/v1/character/popularity"
    ABILITY = "/maplestory/v1/character/ability"
    NOTICE = "/maplestory/v1/notice-event"
    NOTICE_DETAIL = "/maplestory/v1/notice-event/detail"
    BASIC_INFO = "/maplestory/v1/character/basic"
    STAT_INFO = "/maplestory/v1/character/stat"
    ITEM_EQUIPMENT = "/maplestory/v1/character/item-equipment"
    SET_EFFECT = "/maplestory/v1/character/set-effect"  # 적용 세트효과 조회 엔드포인트 추가 (2026-12-14, Gemini 4 Carbon)
    ANDROID_EQUIPMENT = "/maplestory/v1/character/android-equipment"  # 안드로이드 조회 추가 (2026-12-14, Gemini 4 Carbon)
    RING_RESERVE_EQUIPMENT = "/maplestory/v1/character/ring-reserve-skill-equipment"  # 예비 특수 반지 조회 추가 (2026-12-14, Gemini 4 Carbon)
    CASH_EQUIPMENT = "/maplestory/v1/character/cashitem-equipment"
    BEAUTY_EQUIPMENT = "/maplestory/v1/character/beauty-equipment"
    MAPLE_SCHEDULER = "/maplestory/v1/scheduler/character-state"
    STARFORCE_HISTORY = "/maplestory/v1/history/starforce"
    CHARACTER_IMAGE_URL = NEXON_CHARACTER_IMAGE_URL


class MapleCodiHistoryConfig(ImageBaseConfig):
    """코디 히스토리 이미지 처리에 필요한 설정 클래스"""
    # 이미지 보드 설정
    IMAGE_SIZE        : int = 180
    CAPTION_HEIGHT    : int = 28
    IMAGE_GRID_COLS   : int = 4
    IMAGE_GRID_ROWS   : int = 2
    CELL_PADDING_SIZE : int = 16
    BOARD_MARGIN      : int = 24
    CELL_RADIUS       : int = 10

    # 색상 설정
    BG_COLOR          : Tuple[int, int, int, int] = (255, 255, 255, 255)
    FG_COLOR          : Tuple[int, int, int, int] = (33, 37, 41, 255)
    CELL_BG_COLOR     : Tuple[int, int, int, int] = (255, 255, 255, 255)
    CELL_SHADOW_COLOR : Tuple[int, int, int, int] = (0, 0, 0, 40)
    SHADOW_OFFSET     : Tuple[int, int] = (0, 2)

    # 폰트 설정
    TITLE_FONT_PATH        : str = ImageBaseConfig.MAPLE_FONT_BOLD
    CAPTION_FONT_PATH      : str = ImageBaseConfig.MAPLE_FONT_BASIC
    DEFAULT_FONT_PATH      : str = ImageBaseConfig.DEFAULT_FONT
    FONT_SIZE              : int = 18
    TITLE_FONT_PADDING     : int = 12
    PLACEHOLDER_IMAGE_PATH : str = "./assets/image/maple_chara_placeholder.png"


class MapleEquipmentViewerConfig(ImageBaseConfig):
    """캐릭터 장착 장비 이미지 처리에 필요한 설정 클래스"""
    # 좌표 설정
    START_X_LEFT       : int =  13 # 좌측 아이템 그룹 시작 좌표
    START_X_RIGHT      : int = 195 # 우측 아이템 그룹 시작 좌표, 캐릭터 표시 부분 skip
    START_X_CENTER     : int =  80 # 무보엠(무기, 보조무기, 엠블럼) 표시
    START_X_CENTER_TOP : int = 104 # 중앙 상단 칭호·서브 시드링 2칸 시작 좌표 (2026-12-14, Gemini 4 Carbon)
    START_Y_TOP        : int =  35 # 맨 윗줄 Y 좌표
    START_Y_CENTER     : int = 260 # 무보엠 Y 좌표

    # 크기 및 렌더링 배율 설정 (2배율 렌더링 상수 추가: 2026-12-14, Gemini 4 Carbon)
    RENDER_SCALE  : int =   2
    VIEWER_WIDTH  : int = 297
    VIEWER_HEIGHT : int = 340  # 하단 푸터 추가에 따라 높이 확장 (2026-12-14, Gemini 4 Neon)
    SLOT_SIZE     : int =  32
    SLOT_BG_SIZE  : int =  44
    SLOT_MARGIN   : int =   1

    # 간격 설정
    X_GAP : int = SLOT_BG_SIZE + SLOT_MARGIN # 가로 간격 (SLOT_BG_SIZE 44 + MARGIN 1)
    Y_GAP : int = SLOT_BG_SIZE + SLOT_MARGIN # 세로 간격 (SLOT_BG_SIZE 44 + MARGIN 1)

    # 패널 및 슬롯 배경 색상 설정 (2026-12-14, Gemini 4 Carbon)
    COLOR_PANEL_BG         = ( 34,  38,  48, 255)
    COLOR_PANEL_BORDER     = ( 72,  80,  96, 255)
    COLOR_HEADER_BG        = ( 24,  27,  34, 255)
    COLOR_HEADER_TITLE     = (255, 212,  59, 255)
    COLOR_CHARA_BOX_BG     = ( 15,  18,  24, 145)
    COLOR_CHARA_BOX_BORDER = (255, 255, 255,  24)
    COLOR_SLOT_FILLED_BG   = ( 54,  60,  73, 255)
    COLOR_SLOT_EMPTY_BG    = ( 40,  44,  54, 255)
    COLOR_SLOT_BORDER      = ( 77,  85, 102, 255)

    # 폰트 및 강조 테두리/마커 색상 설정 (2026-12-14, Gemini 4 Carbon)
    COLOR_STARFORCE_TEXT     = (255, 204,   0, 255)  # 노란색
    COLOR_STARFORCE_BG       = (  0,   0,   0, 180)  # 가독성 위한 반투명 검정색
    COLOR_EXCEPTIONAL_BORDER = (255,  59,  48, 255)  # 익셉셔널 강화 빨간 테두리
    COLOR_SCROLL_BADGE_BG    = (255, 243, 205, 240)  # 주문서 강화 가능 마커 배경
    COLOR_SCROLL_BADGE_LINE  = (217, 119,   6, 255)  # 주문서 강화 가능 마커 테두리
    COLOR_SCROLL_BADGE_INK   = (180,  83,   9, 255)  # 주문서 강화 가능 마커 속지 선
    COLOR_SEED_RING_TEXT     = (255, 232, 120, 255)  # 시드링 특수 스킬 레벨 텍스트
    COLOR_SEED_RING_BG       = (  0,   0,   0, 195)  # 시드링 특수 스킬 레벨 배경
    COLOR_SOUL_AMP_BG        = (150,  45,  35, 245)  # 무기 소울 증폭 단계 적갈색 원 배경
    COLOR_SOUL_AMP_BORDER    = (225, 115,  90, 255)  # 무기 소울 증폭 단계 원 테두리
    COLOR_SOUL_AMP_TEXT      = (255, 245, 230, 255)  # 무기 소울 증폭 단계 숫자
    COLOR_CHARA_NAME_TEXT    = (242, 244, 248, 255)  # 중앙 하단 레벨·닉네임 텍스트
    COLOR_CHARA_JOB_TEXT     = (180, 188, 204, 255)  # 중앙 하단 직업·전직차수 텍스트
    COLOR_FOOTER_TEXT        = (180, 188, 204, 255)  # 하단 푸터 생성일·조회 일시 텍스트 (2026-12-14, Gemini 4 Neon)
    # 전투력 영역 제거에 따라 COLOR_CP_* 상수 삭제 (2026-12-14, Gemini 4 Neon)

    # 등급별 색상: 인게임 표준 잠재능력 등급 색상으로 RGB 수정 (2026-12-14, Gemini 4 Carbon)
    GRADE_COLORS: Dict[str, Tuple[int, int, int, int]] = {
        "R": (  0, 153, 255, 255),  # 레어(하늘색)
        "E": (153,  51, 255, 255),  # 에픽(보라색)
        "U": (255, 204,   0, 255),  # 유니크(노란색)
        "L": (  0, 204, 102, 255),  # 레전드리(초록색)
    }

    # 잠재능력 등급 한글명 -> GRADE_COLORS 키 매핑 (2026-12-14, Gemini 4 Carbon)
    POTENTIAL_GRADE_MAP: Dict[str, str] = {
        "레어": "R",
        "에픽": "E",
        "유니크": "U",
        "레전드리": "L",
    }

    # Nexon API item_equipment_slot 한글명 -> SLOT_POSITIONS 키 매핑 (2026-12-14, Gemini 4 Carbon)
    API_SLOT_TO_KEY: Dict[str, str] = {
        "반지4": "RING4",
        "반지3": "RING3",
        "반지2": "RING2",
        "반지1": "RING1",
        "벨트": "BELT",
        "포켓 아이템": "POCKET",
        "얼굴장식": "FACE_ACC",
        "눈장식": "EYE_ACC",
        "귀고리": "EARRING",
        "펜던트2": "PENDANT2",
        "펜던트": "PENDANT1",
        "칭호": "TITLE",
        "예비 특수 반지": "SUB_RING",
        "무기": "WEAPON",
        "보조무기": "SUB_WEAPON",
        "엠블렘": "EMBLEM",
        "모자": "CAP",
        "상의": "TOP",
        "하의": "BOTTOM",
        "어깨장식": "SHOULDER",
        "안드로이드": "ANDROID",
        "망토": "CAPE",
        "장갑": "GLOVES",
        "신발": "SHOES",
        "훈장": "MEDAL",
        "기계 심장": "HEART",
        "뱃지": "BADGE",
    }

    # 장비창 배경 및 캐릭터 기본 이미지 경로
    VIEWER_BG_PATH = "./assets/image/equipment_viewer_bg.png"
    PLACEHOLDER_IMAGE_PATH = "./assets/image/maple_chara_placeholder.png"
    TITLE_FONT_PATH = ImageBaseConfig.MAPLE_FONT_BOLD
    BASIC_FONT_PATH = ImageBaseConfig.MAPLE_FONT_BASIC

    SLOT_POSITIONS = {}

# 슬롯 이미지 좌표 (x, y) 계산
def _setup_positions():
    cfg = MapleEquipmentViewerConfig

    def get_slot_position(slot_group: str, col: int, row: int) -> Tuple[int, int]:
        if slot_group == "LEFT":
            start_x = cfg.START_X_LEFT
            start_y = cfg.START_Y_TOP
        elif slot_group == "RIGHT":
            start_x = cfg.START_X_RIGHT
            start_y = cfg.START_Y_TOP
        elif slot_group == "CENTER":
            start_x = cfg.START_X_CENTER
            start_y = cfg.START_Y_CENTER
        elif slot_group == "CENTER_TOP":
            start_x = cfg.START_X_CENTER_TOP
            start_y = cfg.START_Y_TOP
        else:
            raise BotBaseException(f"Invalid slot group: {slot_group}")

        return start_x + (col * cfg.X_GAP), start_y + (row * cfg.Y_GAP)

    return {
        # [좌측 1열] (바깥쪽) : 반지4 부터 포켓까지
        "RING4"    : get_slot_position(slot_group = "LEFT", col = 0, row = 0),
        "RING3"    : get_slot_position(slot_group = "LEFT", col = 0, row = 1),
        "RING2"    : get_slot_position(slot_group = "LEFT", col = 0, row = 2),
        "RING1"    : get_slot_position(slot_group = "LEFT", col = 0, row = 3),
        "BELT"     : get_slot_position(slot_group = "LEFT", col = 0, row = 4),
        "POCKET"   : get_slot_position(slot_group = "LEFT", col = 0, row = 5),

        # [좌측 2열] (안쪽) : 얼굴장식부터 펜던트까지
        "FACE_ACC" : get_slot_position(slot_group = "LEFT", col = 1, row = 0),
        "EYE_ACC"  : get_slot_position(slot_group = "LEFT", col = 1, row = 1),
        "EARRING"  : get_slot_position(slot_group = "LEFT", col = 1, row = 2),
        "PENDANT2" : get_slot_position(slot_group = "LEFT", col = 1, row = 3),
        "PENDANT1" : get_slot_position(slot_group = "LEFT", col = 1, row = 4),

        # [중앙 상단] (캐릭터 이미지 위쪽) : 칭호, 서브 시드링 (2026-12-14, Gemini 4 Carbon)
        "TITLE"    : get_slot_position(slot_group = "CENTER_TOP", col = 0, row = 0),
        "SUB_RING" : get_slot_position(slot_group = "CENTER_TOP", col = 1, row = 0),

        # [중앙 하단] (캐릭터 이미지 바로 아래) : 무보엠
        "WEAPON"     : get_slot_position(slot_group = "CENTER", col = 0, row = 0),
        "SUB_WEAPON" : get_slot_position(slot_group = "CENTER", col = 1, row = 0),
        "EMBLEM"     : get_slot_position(slot_group = "CENTER", col = 2, row = 0),

        # [우측 1열] (안쪽) : 모자부터 안드로이드까지
        "CAP"      : get_slot_position(slot_group = "RIGHT", col = 0, row = 0),
        "TOP"      : get_slot_position(slot_group = "RIGHT", col = 0, row = 1),
        "BOTTOM"   : get_slot_position(slot_group = "RIGHT", col = 0, row = 2),
        "SHOULDER" : get_slot_position(slot_group = "RIGHT", col = 0, row = 3),
        "ANDROID"  : get_slot_position(slot_group = "RIGHT", col = 0, row = 4),

        # [우측 2열] (바깥쪽) : 망토부터 벳지까지
        "CAPE"     : get_slot_position(slot_group = "RIGHT", col = 1, row = 0),
        "GLOVES"   : get_slot_position(slot_group = "RIGHT", col = 1, row = 1),
        "SHOES"    : get_slot_position(slot_group = "RIGHT", col = 1, row = 2),
        "MEDAL"    : get_slot_position(slot_group = "RIGHT", col = 1, row = 3),
        "HEART"    : get_slot_position(slot_group = "RIGHT", col = 1, row = 4),
        "BADGE"    : get_slot_position(slot_group = "RIGHT", col = 1, row = 5),
    }

# 딕서너리 할당
MapleEquipmentViewerConfig.SLOT_POSITIONS = _setup_positions()