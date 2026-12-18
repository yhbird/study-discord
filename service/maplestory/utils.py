from __future__ import annotations

import os
import io
import asyncio
import hashlib
import random
import math
import time
import json
import re
import httpx

from urllib.parse import quote
from collections import deque, OrderedDict
from datetime import datetime, timedelta
import discord
from discord import Interaction, ButtonStyle
from discord.ui import View, Button
from pytz import timezone
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, UnidentifiedImageError

from service.maplestory.consts import (
    MapleEquipmentViewerConfig, MapleCodiHistoryConfig, NEXON_API_RPS_LIMIT,
    MapleStoryVars, MaplestoryUrls)

from config import NEXON_API_KEY, NEXON_API_HOME # Nexon Open API
from config import BOT_DEVELOPER_ID # 코디 뷰어 삭제 권한 확인 (2026-11-24, Opus 5.5)

from data.json.fortune_message_table import fortune_message_table_raw

# exception
from common_exceptions.client_exceptions import *
from service.maplestory.exceptions import (
    MapleSchedulerNotRegistered, MapleStarforceNotFound)
from common.image import ImageTools, ImageBaseConfig
from common.time import parse_iso_string, is_daytime_kst, kst_format_now
from common.image import convert_image_url_into_bytes
from common.plot import fp_maplestory_light, fp_maplestory_bold
from common.text import preprocess_int_with_korean
from common.dbconnector import AsyncDBConnector
from bot_logger import logger

from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.patches import FancyBboxPatch

from typing import Literal, Optional, Dict, List, Tuple, Any, Callable, Awaitable

API_MAX_DATE_SEARCH_END: datetime = datetime(year=2023, month=12, day=21) # Nexon API 제공 시작일
API_MAX_CORDINATE_HISTORY: datetime = datetime.now(tz=timezone("Asia/Seoul")) - timedelta(days=90) # 코디 컬렉션 최대 조회

class CordinateVars:
    # 이미지 크기 및 설정
    IMAGE_SIZE : Literal[180] = 180
    CAPTION_HEIGHT : Literal[28] = 28
    IMAGES_GRID_COLS : Literal[4] = 4
    IMAGES_GRID_ROWS : Literal[2] = 2
    CELL_PADDING_SIZE : Literal[16] = 16
    BOARD_MARGIN : Literal[24] = 24
    CELL_RADIUS : Literal[10] = 10
    BG_COLOR = (255, 255, 255, 255)
    FG_COLOR = (33, 37, 41, 255)
    CELL_BG_COLOR = (255, 255, 255, 255)
    CELL_SHADOW = (0, 0, 0, 40)
    SHADOW_OFFSET = (0, 2)
    TITLE_FONT_PATH = "./assets/font/Maplestory_Bold.ttf"
    CAPTION_FONT_PATH = "./assets/font/Maplestory_Light.ttf"
    DEFAULT_FONT_PATH = "./assets/font/NanumGothic.ttf"
    FONT_SIZE : Literal[18] = 18
    TITLE_FONT_PADDING : Literal[12] = 12
    PLACE_HOLDER_IMAGE_PATH = "./assets/image/maple_chara_placeholder.png"


class APIRateLimiter:
    def __init__(self, max_calls: int = NEXON_API_RPS_LIMIT, period: float = 1.0):
        self.max_calls = max_calls
        self.period = period
        self.calls = deque()
        self._lock = asyncio.Lock()

    async def acquire(self):
        while True:
            async with self._lock:
                now = time.monotonic()
                while self.calls and (now - self.calls[0]) >= self.period:
                    self.calls.popleft()

                if len(self.calls) < self.max_calls:
                    self.calls.append(now)
                    return

                wait = self.period - (now - self.calls[0])
                await asyncio.sleep(wait)


# 보스 분배금 계산을 위한 Viewer 정의
class DistributeView(View):
    def __init__(self, distribution_data):
        super().__init__(timeout=60 * 5) # 5분뒤 버튼 비활성화
        self.distribution_data = distribution_data
        self.add_copy_button()

    # button 동적생성
    def add_copy_button(self):
        for party_size, amounts in self.distribution_data.items():
            button = Button(
                label=f"{party_size}인",
                style=ButtonStyle.primary,
                custom_id=f"party_{party_size}"
            )

            # 콜백 함수 (클로저 문제 방지를 위해 기본값 인자 사용)
            async def callback(interaction: Interaction, p_size=party_size, val=amounts):
                # 가독성을 위해 천 단위 콤마 포맷팅
                r5_str = f"{val['r5']:,}"
                r3_str = f"{val['r3']:,}"

                # 복사하기 쉽게 코드 블록(``)으로 감싸서 출력
                msg = (
                    f"**[{p_size}인 파티]** 파티원에게 줄 금액이에양!\n"
                    f"숫자 우측에 클립보드 복사 버튼을 눌러서 복사할 수 있어양!\n\n"
                    f"🔹 **일반 (수수료 5% 적용시)**\n"
                    f"```\n{val['r5']}\n```\n"
                    f"🔸 **MVP (수수료 3% 적용시)**\n"
                    f"```\n{val['r3']}\n```\n"
                    f"💡 상황에 맞는 금액을 복사해서 거래해양!"
                )

                await interaction.response.send_message(msg, ephemeral=True)

            button.callback = callback
            self.add_item(button)

def is_live_nexon_token(api_key: str) -> bool:
    """서비스용(live_*) 넥슨 API 토큰 여부 확인 (2026-12-15, Gemini 4 Hydrogen)"""
    return str(api_key or "").strip().startswith("live_")


def is_test_nexon_token(api_key: str) -> bool:
    """개발용(test_*) 넥슨 API 토큰 여부 확인 (2026-12-15, Gemini 4 Hydrogen)"""
    return str(api_key or "").strip().startswith("test_")


def _get_token_rps_limit(api_key: Optional[str]) -> int:
    """토큰 접두어(live_ / test_)에 따른 초당 호출 제한(RPS) 반환 (2026-12-15, Gemini 4 Hydrogen)"""
    if api_key and is_live_nexon_token(api_key):
        return MapleStoryVars.STARFORCE_LIVE_RPS_LIMIT
    if api_key and is_test_nexon_token(api_key):
        return MapleStoryVars.STARFORCE_TEST_RPS_LIMIT
    return NEXON_API_RPS_LIMIT


_httpx_client: Optional[httpx.AsyncClient] = None
_api_rate_limiter: Dict[str, APIRateLimiter] = {
    NEXON_API_KEY: APIRateLimiter(max_calls=_get_token_rps_limit(NEXON_API_KEY), period=1.0)
}


async def _rate_limit_request(request: httpx.Request):
    """요청 헤더의 API 키별로 Rate Limiter를 캐싱해 적용 (2026-12-15, Gemini 4 Hydrogen)"""
    api_key = request.headers.get("x-nxopen-api-key") or NEXON_API_KEY
    limiter = _api_rate_limiter.get(api_key)
    if limiter is None:
        limiter = APIRateLimiter(max_calls=_get_token_rps_limit(api_key), period=1.0)
        _api_rate_limiter[api_key] = limiter
    await limiter.acquire()


def get_httpx_client() -> httpx.AsyncClient:
    """Nexon Open API용 공용 httpx.AsyncClient 반환 (2026-12-15, Gemini 4 Hydrogen)"""
    global _httpx_client
    if _httpx_client is None:
        _httpx_client = httpx.AsyncClient(
            base_url=f"{NEXON_API_HOME}",
            timeout=httpx.Timeout(10.0, connect=5.0),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=50),
            event_hooks={"request": [_rate_limit_request]},
            headers={"x-nxopen-api-key": NEXON_API_KEY}
        )
    return _httpx_client


# 정적 아이콘/아바타 CDN 전용 클라이언트 및 인메모리 LRU 캐시 (2026-12-14, Gemini 4 Carbon)
_static_asset_client: Optional[httpx.AsyncClient] = None
_icon_bytes_cache: OrderedDict[str, bytes] = OrderedDict()
_ICON_CACHE_MAX_SIZE: int = 256


def get_static_asset_client() -> httpx.AsyncClient:
    """Nexon API RPS 제한을 소모하지 않는 정적 이미지 다운로드 전용 클라이언트 반환 (2026-12-14, Gemini 4 Carbon)"""
    global _static_asset_client
    if _static_asset_client is None:
        _static_asset_client = httpx.AsyncClient(
            timeout=httpx.Timeout(8.0, connect=4.0),
            follow_redirects=True,
        )
    return _static_asset_client


async def fetch_static_image_bytes(
        url: Optional[str],
        use_cache: bool = True,
    ) -> Optional[bytes]:
    """정적 이미지(장비 아이콘, 캐릭터 이미지)를 비동기로 조회하고 캐싱합니다. (2026-12-14, Gemini 4 Carbon)"""
    if not url:
        return None
    if use_cache and url in _icon_bytes_cache:
        _icon_bytes_cache.move_to_end(url)
        return _icon_bytes_cache[url]

    client = get_static_asset_client()
    try:
        response = await client.get(url)
        response.raise_for_status()
        data: bytes = response.content
    except httpx.HTTPError:
        return None

    if use_cache and data:
        _icon_bytes_cache[url] = data
        _icon_bytes_cache.move_to_end(url)
        while len(_icon_bytes_cache) > _ICON_CACHE_MAX_SIZE:
            _icon_bytes_cache.popitem(last=False)
    return data


def get_character_image_url(character_image: str) -> str | None:
    """캐릭터 이미지 URL 생성 함수
    캐릭터 정보로 얻은 이미지 URL을 avatar.maplestory.nexon.com 도메인으로 변경


    Args:
        character_image (str): 캐릭터 이미지 파일명

    Returns:
        str | None: 캐릭터 이미지 URL 또는 None
    """
    if character_image == "" or character_image is None:
        return None
    look_value = character_image.split("/character/look/")[-1].split("?")[0]
    return f"{MaplestoryUrls.CHARACTER_IMAGE_URL}{look_value}.png"


async def general_request_handler_nexon(request_path: str, headers: Optional[dict] = None) -> dict | None:
    """Nexon Open API의 일반적인 요청을 처리하는 비동기 함수(v2)  

    API 초당 호출 횟수 제한 (RPS)에 걸리지 않도록 Rate Limiter 적용

    Args:
        request_path (str): 요청할 경로
        headers (Optional[dict], optional): 요청 헤더. Defaults to None.

    Returns:
        dict: 응답 데이터
    """
    client = get_httpx_client()

    request_headers = dict(client.headers)
    if headers:
        request_headers.update(headers)

    response = await client.get(request_path, headers=request_headers)
    retry_times = 0
    retry_times_limit = 5

    while retry_times < retry_times_limit and response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        try:
            wait_time = int(retry_after) if retry_after else 1
        except ValueError:
            wait_time = 1
        await asyncio.sleep(wait_time)
        response = await client.get(request_path, headers=request_headers)
        retry_times += 1

        if retry_times == retry_times_limit:
            raise NexonAPITooManyRequests("Nexon API 요청 초과로 실패했어양...")

    if response.status_code == 200:
        try:
            return response.json()
        except json.JSONDecodeError:
            return {"raw": response.text, "status": response.status_code}

    nexon_api_error_handler(response)
    return None


async def get_ocid(character_name: str) -> str:
    """character_name의 OCID를 비동기적으로 검색

    Args:
        character_name (str): 캐릭터 이름

    Returns:
        str: OCID (string)

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=14

    Raises:
        Reference에 있는 URL 참조
        (예외처리는 함수 밖에서 처리)
    """
    service_url = MaplestoryUrls.OCID
    url_encode_name: str = quote(character_name)
    request_url = f"{NEXON_API_HOME}{service_url}?character_name={url_encode_name}"
    # 점검 오류는 NexonAPIMaintenance로 따로 올라감 (2026-10-22, Opus 5.5)
    try:
        response_data: dict = await general_request_handler_nexon(request_url)
    except NexonAPIBadRequest as e:
        raise NexonAPICharacterNotFound("Character not found") from e

    # 정상적으로 OCID를 찾았을 때
    ocid: str = str(response_data.get('ocid'))
    if ocid:
        return ocid
    else:
        raise NexonAPICharacterNotFound("OCID not found in response")


async def get_popularity(ocid: str) -> int | str:
    """OCID에 해당하는 캐릭터의 인기도를 가져오는 함수

    Args:
        ocid (str): 캐릭터 OCID

    Returns:
        str: 캐릭터의 인기도

    Raises:
        Exception: 요청 오류에 대한 예외를 발생시킴
    """
    service_url = MaplestoryUrls.POP
    request_url = f"{NEXON_API_HOME}{service_url}?ocid={ocid}"
    try:
        response_data: dict = await general_request_handler_nexon(request_url)
        popularity: int | str = response_data.get('popularity', "몰라양")
        return popularity
    except NexonAPIError:
        return "몰라양"  # 예외 발생 시 기본값으로 "몰라양" 반환
    

async def get_ability_info(ocid: str) -> dict:
    """OCID에 해당하는 캐릭터의 어빌리티 정보를 비동기적으로 가져오는 함수

    Args:
        ocid (str): 캐릭터 OCID

    Returns:
        dict: 캐릭터의 어빌리티 정보
    """
    service_url = MaplestoryUrls.ABILITY
    request_url = f"{NEXON_API_HOME}{service_url}?ocid={ocid}"
    response_data: dict = await general_request_handler_nexon(request_url)
    return response_data


def _compile_patterns():
    compiled = []
    for pat, grade_map in ABILITY_MAX_TABLE.items():
        rx = pat.replace("{n}", r"(?P<value>\d+(?:\,\d+)?)")
        rx = rf"^\s*(?P<head>{rx})\s*$"
        compiled.append((re.compile(rx), grade_map))
    return compiled


# 어빌리티 최대값 테이블 작성
# 등장하지 않는 등급의 경우 -1으로 입력
ABILITY_MAX_TABLE: Dict[str, Dict[str, int]] = {
    r"STR\s{n}\s증가": {"레전드리": 40, "유니크": 30, "에픽": 20, "레어": 10},
    r"DEX\s{n}\s증가": {"레전드리": 40, "유니크": 30, "에픽": 20, "레어": 10},
    r"INT\s{n}\s증가": {"레전드리": 40, "유니크": 30, "에픽": 20, "레어": 10},
    r"LUK\s{n}\s증가": {"레전드리": 40, "유니크": 30, "에픽": 20, "레어": 10},
    r"모든\s능력치\s{n}\s증가": {"레전드리": 40, "유니크": 30, "에픽": 20, "레어": 10},
    r"AP를\s직접\s투자한\sSTR의\s{n}%\s만큼\sDEX\s증가": {"레전드리": 10, "유니크": 8, "에픽": 5, "레어": 3},
    r"AP를\s직접\s투자한\sDEX의\s{n}%\s만큼\sSTR\s증가": {"레전드리": 10, "유니크": 8, "에픽": 5, "레어": 3},
    r"AP를\s직접\s투자한\sINT의\s{n}%\s만큼\sLUK\s증가": {"레전드리": 10, "유니크": 8, "에픽": 5, "레어": 3},
    r"AP를\s직접\s투자한\sLUK의\s{n}%\s만큼\sDEX\s증가": {"레전드리": 10, "유니크": 8, "에픽": 5, "레어": 3},
    r"최대\sHP\s{n}\s증가": {"레전드리": 600, "유니크": 450, "에픽": 300, "레어": 150},
    r"최대\sMP\s{n}\s증가": {"레전드리": 600, "유니크": 450, "에픽": 300, "레어": 150},
    r"방어력\s{n}\s증가": {"레전드리": 400, "유니크": 300, "에픽": 200, "레어": 100},
    r"버프\s스킬의\s지속\s시간\s{n}%\s증가": {"레전드리": 50, "유니크": 38, "에픽": 25, "레어": -1},
    r"일반\s몬스터\s공격\s시\s데미지\s{n}%\s증가": {"레전드리": 10, "유니크": 8, "에픽": 5, "레어": 3},
    r"상태\s이상에\s걸린\s대상\s공격\s시\s데미지\s{n}%\s증가": {"레전드리": 10, "유니크": 8, "에픽": 5, "레어": -1},
    r"메소\s획득량\s{n}%\s증가": {"레전드리": 20, "유니크": 15, "에픽": 10, "레어": 5},
    r"아이템\s드롭률\s{n}%\s증가": {"레전드리": 20, "유니크": 15, "에픽": 10, "레어": 5},
    r"이동속도\s{n}\s증가": {"레전드리": -1, "유니크": 20, "에픽": 14, "레어": 8},
    r"점프력\s{n}\s증가": {"레전드리": -1, "유니크": 20, "에픽": 14, "레어": 8},
    r"공격력\s{n}\s증가": {"레전드리": 30, "유니크": 21, "에픽": 12, "레어": -1},
    r"마력\s{n}\s증가": {"레전드리": 30, "유니크": 21, "에픽": 12, "레어": -1},
    r"크리티컬\s확률\s{n}%\s증가": {"레전드리": 30, "유니크": 20, "에픽": 10, "레어": -1},
    r"보스\s몬스터\s공격\s시\s데미지\s{n}%\s증가": {"레전드리": 20, "유니크": 10, "에픽": -1, "레어": -1},
    r"스킬\s사용\s시\s{n}%\s확률로\s재사용\s대기시간이\s미적용": {"레전드리": 20, "유니크": 10, "에픽": -1, "레어": -1},
    r"최대\sHP\s{n}%\s증가": {"레전드리": 20, "유니크": 10, "에픽": -1, "레어": -1},
    r"최대\sMP\s{n}%\s증가": {"레전드리": 20, "유니크": 10, "에픽": -1, "레어": -1},
    r"방어력의\s{n}%\s만큼\s데미지\s고정값\s증가": {"레전드리": 50, "유니크": 25, "에픽": -1, "레어": -1},
    r"{n}레벨마다\s공격력\s1\s증가": {"레전드리": 10, "유니크": -1, "에픽": -1, "레어": -1},
    r"{n}레벨마다\s마력\s1\s증가": {"레전드리": 10, "유니크": -1, "에픽": -1, "레어": -1}
}

_COMPILED_PATTERNS = _compile_patterns()

DUAL_ABILITY_MAX_N = {"레전드리": 40, "유니크": 30, "에픽": 20, "레어": 10}
_DUAL_NUM_RX = re.compile(
    r"^\s*\S+?\s*(\d{1,3}(?:,\d{3})*|\d+)\s*증가\s*,\s*\S+?\s*(\d{1,3}(?:,\d{3})*|\d+)\s*증가\s*$"
)


def ability_max_value(
        ability_grade: str,
        ability_value: str,
        *,
        already_max: bool = False
    ) -> str:
    """어빌리티의 최대 값을 반환하는 함수

    Args:
        ability_grade (str): 어빌리티 등급 (ability_grade)
        ability_value (str): 어빌리티 값 (ability_value)
        already_max (bool): 이미 최대값이면 최대값 출력 여부

    Returns:
        str: 어빌리티의 최대 값  
        (예: 레전드리 등급에서 STR N 증가의 경우, N의 최대값 = 40)
    
    Exception:
        일부 어빌리티 경우에는 최대값이 없음  
        (예: "공격 속도 N단계 상승"의 경우, 최대값이 없음)

    입력 예:
      - 등급='레전더리', 값='메소 획득량 18% 증가'  → '메소 획득량 18(20)% 증가'
      - 등급='레전더리', 값='STR 37 증가, DEX 19 증가' → 'STR 37(40) 증가, DEX 19(20) 증가'
    """
    ability_grade = ability_grade.strip()
    ability_text = ability_value.strip()

    # 듀얼 어빌리티인 경우
    m2 = _DUAL_NUM_RX.match(ability_text)
    if m2 and ability_grade in DUAL_ABILITY_MAX_N:
        try:
            cur_value1 = int(m2.group(1).replace(",", ""))
            cur_value2 = int(m2.group(2).replace(",", ""))
        except ValueError:
            cur_value1 = cur_value2 = None  # 숫자가 아닌 경우
        
        if cur_value1 is not None:
            max_value1 = DUAL_ABILITY_MAX_N[ability_grade]
            max_value2 = math.ceil(max_value1 / 2)

            def need(cur, max):
                return (cur < max) or (cur == max and not already_max)

            s, e = m2.span(2)
            out = ability_text
            if need(cur_value2, max_value2):
                out = f"{out[:s]}{cur_value2}({max_value2}){out[e:]}"

            m1 = re.search(r"(\d{1,3}(?:,\d{3})*|\d+)", out)
            if m1 and need(cur_value1, max_value1):
                s, e = m1.span(1)
                out = f"{out[:s]}{cur_value1}({max_value1}){out[e:]}"

            return out

    # 듀얼 어빌리티가 아닌 경우
    for rx, grade_max in _COMPILED_PATTERNS:
        m = rx.match(ability_text)
        if not m:
            continue

        # 현재수치
        cur_value = m.group("value").replace(",","")
        try:
            cur_value = int(cur_value)
        except ValueError:
            return ability_text  # 숫자가 아닌 경우 그대로 반환
        
        # 최대수치
        max_value: Optional[int] = grade_max.get(ability_grade)
        max_value_str: str = str(max_value) if max_value is not None else "오류"
        if max_value is None:
            return ability_text

        if (cur_value < max_value) or (cur_value == max_value and not already_max):
            start, end = m.span("value")
            return f"{ability_text[:start]}{cur_value}({max_value_str}){ability_text[end:]}"
        else:
            return ability_text
        
    return ability_text  # 매칭되는 패턴이 없는 경우 그대로 반환


def ability_info_parse(ability_info: List[Dict]) -> str:
    """어빌리티 정보를 문자열로 변환하는 함수

    Args:
        ability_info (dict): 어빌리티 정보 딕셔너리

    Returns:
        str: 변환된 어빌리티 정보 문자열
    """
    result_ability_text = ""
    for idx in ability_info:
        ability_grade: str = (
            str(idx.get("ability_grade")).strip()
            if idx.get("ability_grade") is not None else "몰라양"
        )
        ability_value: str = (
            str(idx.get("ability_value")).strip()
            if idx.get("ability_value") is not None else "몰라양"
        )
        ability_text: str = ability_max_value(
            ability_grade=ability_grade,
            ability_value=ability_value
        )
        ability_grade_symbol: str = maple_convert_grade_text(ability_grade)
        result_ability_text += f"{ability_grade_symbol} {ability_text}\n"

    return result_ability_text.strip() if result_ability_text else "몰라양"


def maple_convert_grade_text(grade_text: str) -> str:
    """메이플 스토리 등급 텍스트를 이모티콘으로 변환하는 함수

    Args:
        grade_text (str): 변환할 등급 텍스트

    Returns:
        str: 변환된 등급 이모티콘
    """
    lgnd_grade_symbol: str = "🟩"
    uniq_grade_symbol: str = "🟨"
    epic_grade_symbol: str = "🟪"
    rare_grade_symbol: str = "🟦"
    grade_mapping = {
        "레전드리": lgnd_grade_symbol,
        "유니크": uniq_grade_symbol,
        "에픽": epic_grade_symbol,
        "레어": rare_grade_symbol,
    }
    return grade_mapping.get(grade_text, "몰라양")


async def get_notice(target_event: str = None,
                     recent_notice: bool = True) -> List[dict] | Dict[str, str | Literal["알수없음"]]:
    """Nexon Open API를 통해 메이플스토리 공지사항을 가져오는 함수

    Args:
        target_event (str, optional): 특정 이벤트에 대한 공지사항을 필터링할 수 있음. 기본값은 None.
        recent_notice(bool): True인 경우, 최신 공지사항부터 반환 (list index 0, default: True)

    Returns:
        Dict[str, str | Literal["알수없음"]]: 가장 최근 공지사항 데이터 (recent_notice가 True인 경우)
        list[Dict[str, str | Literal["알수없음"]]]: 공지사항 데이터 목록 (recent_notice가 False인 경우)

    Raises:
        Exception: 요청 오류에 대한 예외를 발생시킴

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=24
    """
    service_url = MaplestoryUrls.NOTICE
    request_url = f"{NEXON_API_HOME}{service_url}"
    response_data: dict = await general_request_handler_nexon(request_url)
    notices: list = response_data.get('event_notice', [])
    if target_event is None:
        notice_filter = None
    elif target_event == "pcbang":
        notice_filter = "PC방"
    elif target_event == "sunday":
        notice_filter = "썬데이"
    else:
        notice_filter = target_event

    # 특정 이벤트에 대한 공지사항 필터링
    if target_event:
        notices = [notice for notice in notices if notice_filter in notice.get('title', '')]

    if not notices:
        if target_event == "sunday":
            raise NexonAPISundayEventNotFound("No sunday notices found")
        else:
            raise NexonAPINoticeNotFound("No notices found")

    if recent_notice:
        notice_data: dict = notices[0]

        return_data: Dict[str, str | Literal["알수없음"]] = {
            "notice_title" : (
                str(notice_data.get("title")).strip()
                if notice_data.get("title") is not None else "알수없음"
            ),
            "notice_url" : (
                str(notice_data.get("url")).strip()
                if notice_data.get("url") is not None else "알수없음"
            ),
            "notice_id" : (
                str(notice_data.get("notice_id")).strip()
                if notice_data.get("notice_id") is not None else "알수없음"
            ),
            "notice_date" : (
                parse_iso_string(str(notice_data.get("date")).strip())
                if notice_data.get("date") is not None else "알수없음"
            ),
            "notice_start_date" : (
                parse_iso_string(str(notice_data.get("date_event_start")).strip())
                if notice_data.get("date_event_start") is not None else "알수없음"
            ),
            "notice_end_date" : (
                parse_iso_string(str(notice_data.get("date_event_end")).strip())
                if notice_data.get("date_event_end") is not None else "알수없음"
            )
        }

        return return_data
    else:
        return_data: List[Dict[str, str | Literal["알수없음"]]] = []

        for notice_data in notices:
            notice_dict: Dict[str, str | Literal["알수없음"]] = {
                "notice_title" : (
                    str(notice_data.get("title")).strip()
                    if notice_data.get("title") is not None else "알수없음"
                ),
                "notice_url" : (
                    str(notice_data.get("url")).strip()
                    if notice_data.get("url") is not None else "알수없음"
                ),
                "notice_id" : (
                    str(notice_data.get("notice_id")).strip()
                    if notice_data.get("notice_id") is not None else "알수없음"
                ),
                "notice_date" : (
                    parse_iso_string(str(notice_data.get("date")).strip())
                    if notice_data.get("date") is not None else "알수없음"
                ),
                "notice_start_date" : (
                    parse_iso_string(str(notice_data.get("date_event_start")).strip())
                    if notice_data.get("date_event_start") is not None else "알수없음"
                ),
                "notice_end_date" : (
                    parse_iso_string(str(notice_data.get("date_event_end")).strip())
                    if notice_data.get("date_event_end") is not None else "알수없음"
                )
            }
            return_data.append(notice_dict)

        return return_data


async def get_notice_details(notice_id: str) -> dict:
    """Nexon Open API를 통해 특정 공지사항의 상세 정보를 가져오는 함수

    Args:
        notice_id (str): 공지사항 ID

    Returns:
        dict: 공지사항 상세 정보

    Raises:
        Exception: 요청 오류에 대한 예외를 발생시킴
    """
    service_url = MaplestoryUrls.NOTICE_DETAIL
    request_url = f"{NEXON_API_HOME}{service_url}?notice_id={notice_id}"
    response_data: dict = await general_request_handler_nexon(request_url)
    return response_data


# 랜덤 시드 기반 메이플스토리 운세 생성 및 경험치 추세 데이터 수집
def generate_fortune_seed(base_seed: int, f_cate: str, salt: str) -> int:
    h = hashlib.md5(f"{base_seed}|{f_cate}|{salt}".encode('utf-8')).hexdigest()
    return int(h, 16)


def fortune_pick_grade(rng: random.Random, grade_table: List[Tuple[int, int]]) -> int:
    roll = rng.randint(1, 100)
    acc = 0
    for g, w in grade_table:
        acc += w
        if roll <= acc:
            return g
    return -1
    

# 운세 메세지 list 생성 (가중치 반영)
def generate_fortune_messages(
        table_name: str,
        msg_table: Dict[str, List[Tuple[str, int]]]
    ) -> List[str]:
    """운세 메세지 list 생성 (가중치 반영)

    Args:
        table_name (str): 운세 메세지 테이블 Key 이름 (예: "StarForce_lv5")
        msg_table (Dict[str, List[Tuple[str, int]]]): 운세 메세지 테이블

    Returns:
        List[str]: 가중치가 반영된 운세 메세지 리스트
    """
    fortune_msg_table = msg_table.get(table_name, {})
    return_msgs = []
    if not fortune_msg_table:
        return []
    else:
        for msg, weight in fortune_msg_table:
            return_msgs.extend([msg] * weight)
    return return_msgs
    

def maple_pick_fortune(seed: int) -> str:
    """메이플스토리 운세를 생성하는 함수

    Args:
        seed (int): 랜덤 시드 값

    Returns:
        str: 운세 결과
    """
    fortune_grade_table: Dict[int, Tuple[str, str]] = {
        5: ("★★★★★", "대박❤️"),
        4: ("★★★★☆", "행운"),
        3: ("★★★☆☆", "평온"),
        2: ("★★☆☆☆", "주의"),
        1: ("★☆☆☆☆", "폭망💥"),
    }
    fortune_grade_weights: List[Tuple[int, int]] = [
        (5, 5),
        (4, 20),
        (3, 30),
        (2, 40),
        (1, 5),
    ]
    fortune_category: Dict[str, str] = {
        "StarForce": "오늘의 스타포스 운세",
        "Cube": "오늘의 큐브 운세",
        "Boss": "오늘의 보스 운세",
        "Cash": "오늘의 캐시 아이템 운세",
        "Hunter": "오늘의 사냥 운세",
    }

    fortune_message_table: Dict[str, List[Tuple[str, int]]] = fortune_message_table_raw

    # 운세 메세지 list 생성 (가중치 반영)
    def _generate_fortune_messages(table_name: str) -> List[str]:
        msg_table = fortune_message_table.get(table_name, {})
        return_msgs = []
        if not msg_table:
            return []
        else:
            for msg, weight in msg_table:
                return_msgs.extend([msg] * weight)
        return return_msgs


    fortune_message : Dict[str, Dict[int, List[str]]] = {
        "StarForce": {
            5: _generate_fortune_messages("StarForce_lv5"),
            4: _generate_fortune_messages("StarForce_lv4"),
            3: _generate_fortune_messages("StarForce_lv3"),
            2: _generate_fortune_messages("StarForce_lv2"),
            1: _generate_fortune_messages("StarForce_lv1"),
        },
        "Cube": {
            5: _generate_fortune_messages("Cube_lv5"),
            4: _generate_fortune_messages("Cube_lv4"),
            3: _generate_fortune_messages("Cube_lv3"),
            2: _generate_fortune_messages("Cube_lv2"),
            1: _generate_fortune_messages("Cube_lv1"),
        },
        "Boss": {
            5: _generate_fortune_messages("Boss_lv5"),
            4: _generate_fortune_messages("Boss_lv4"),
            3: _generate_fortune_messages("Boss_lv3"),
            2: _generate_fortune_messages("Boss_lv2"),
            1: _generate_fortune_messages("Boss_lv1"),
        },
        "Cash": {
            5: _generate_fortune_messages("Cash_lv5"),
            4: _generate_fortune_messages("Cash_lv4"),
            3: _generate_fortune_messages("Cash_lv3"),
            2: _generate_fortune_messages("Cash_lv2"),
            1: _generate_fortune_messages("Cash_lv1"),
        },
        "Hunter": {
            5: _generate_fortune_messages("Hunter_lv5"),
            4: _generate_fortune_messages("Hunter_lv4"),
            3: _generate_fortune_messages("Hunter_lv3"),
            2: _generate_fortune_messages("Hunter_lv2"),
            1: _generate_fortune_messages("Hunter_lv1"),
        }
    }
    
    fortune_result: List[str] = []
    for f_cate, f_name in fortune_category.items():
        # 행운 등급 결정
        grade_seed: int = generate_fortune_seed(seed, f_cate, "grade")
        random_grade: random.Random = random.Random(grade_seed)
        f_grade = fortune_pick_grade(random_grade, fortune_grade_weights)

        if f_grade != -1:
            # 행운 메세지 결정
            message_seed: int = generate_fortune_seed(seed, f_cate, "message")
            random_message: random.Random = random.Random(message_seed)
            f_result_star, f_result_name = fortune_grade_table[f_grade]
            f_message_dict: Dict[int, List[str]] = fortune_message.get(f_cate)
            f_message: str = random_message.choice(f_message_dict.get(f_grade, []))
            f_text = (
                f"{f_name}\n"
                f"{f_result_star} ({f_result_name}): {f_message}\n"
            )
        else:
            f_text = f"{f_name}\n오늘의 운세를 알 수 없어양...\n"
        fortune_result.append(f_text)

    return "\n".join(fortune_result)


async def get_weekly_xp_history(character_ocid: str, time_delta: int = 2) -> List[Tuple[str, int, str]]:
    """메이플 스토리 캐릭터의 1주일 간 경험치 추세 데이터 수집
    
    Args:
        character_ocid (str): 캐릭터 고유 ID
        time_delta (int): N일전 날짜부터 조회

    Returns:
        List[Tuple[str, int, float]]: 날짜, 레벨, 경험치 퍼센트 데이터 (1주일치)
        (예: ("2023-10-01", 250, "75.321%"))

    Raises:
        1일전 데이터 호출 실패한 경우: 2일전 데이터 호출
        NexonAPIError: API 호출 오류

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=14
    """

    start_date = datetime.now(tz=timezone("Asia/Seoul")).date()
    date_list: List[str] = [
        (start_date - timedelta(days=time_delta + i)).strftime("%Y-%m-%d") for i in range(7)
    ]
    return_data: List[Tuple[str, int, str]] = []

    for param_date in date_list:
        request_service_url: str = MaplestoryUrls.BASIC_INFO
        request_url: str = f"{NEXON_API_HOME}{request_service_url}?ocid={character_ocid}&date={param_date}"
        response_data: dict = await general_request_handler_nexon(request_url)
        character_level: int = (
            int(response_data.get("character_level", -1))
            if response_data.get("character_level") is not None
            else -1
        )
        character_exp_rate: str = (
            str(response_data.get("character_exp_rate")).strip()
            if response_data.get("character_exp_rate") is not None
            else "0.000%"
        )
        return_data.append((param_date, character_level, character_exp_rate))

    return return_data


async def get_weekly_xp_history_v2(character_ocid: str, search_end: datetime | None) -> List[Tuple[str, int, str]]:
    """메이플 스토리 캐릭터의 1주일 간 경험치 추세 데이터 수집_v2
    
    Args:
        character_ocid (str): 캐릭터 고유 ID
        search_end (Optional[datetime]): 검색 중단 위치


    Returns:
        List[Tuple[str, int, float]]: 날짜, 레벨, 경험치 퍼센트 데이터 (1주일치)
        (예: ("2023-10-01", 250, "75.321%"))

    Raises:
        1일전 데이터 호출 실패한 경우: 2일전 데이터 호출
        NexonAPIError: API 호출 오류

    Notes:
        search_end는 자동으로 캐릭터의 생성날짜 or API 서비스 오픈날짜로 설정

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=14
    """

    kst_now: datetime = datetime.now(tz=timezone("Asia/Seoul"))
    start_date = kst_now.date()

    if search_end < API_MAX_DATE_SEARCH_END or search_end is None:
        search_end = API_MAX_DATE_SEARCH_END

    search_index_date = start_date
    search_end_date = search_end.date()
    return_data: List[Tuple[str, int, str]] = []
    search_flag_exp = 0

    # 경험치 변동이 있는 최근 7일치 데이터 수집
    while len(return_data) < 7 and search_index_date >= search_end_date:
        index_date_offset: int = 1
        index_date: Optional[str] = None if search_index_date == start_date else search_index_date.strftime("%Y-%m-%d")

        # 리프한 캐릭터는 OCID가 변경되어 더이상 조회 불가
        basic_info_data: dict = await get_basic_info(ocid=character_ocid, date_param=None or index_date)
        if not basic_info_data:
            break

        character_level: int = (
            int(basic_info_data.get("character_level", -1))
            if basic_info_data.get("character_level") is not None
            else -1
        )
        character_exp_rate: str = (
            str(basic_info_data.get("character_exp_rate")).strip()
            if basic_info_data.get("character_exp_rate") is not None
            else "0.000%"
        )
        character_exp: int = (
            int(basic_info_data.get("character_exp", -1))
            if basic_info_data.get("character_exp") is not None
            else -1
        )

        # 경험치가 변동된 경우에만 데이터 추가
        if kst_now.hour < 3 and index_date is None:
            index_date = (search_index_date - timedelta(days=1)).strftime("%Y-%m-%d")
            index_date_offset: int = 2

        if index_date is None:
            index_date = search_index_date.strftime("%Y-%m-%d")
        if character_exp != search_flag_exp:
            return_data.append((index_date, character_level, character_exp_rate))
            search_flag_exp = character_exp

        # 7일치 데이터 수집 완료 시 종료
        if len(return_data) >= 7:
            break

        # 검색 종료일 도달 시 종료
        if search_index_date == search_end_date:
            break
        
        # 랭킹집계 시간이면, 2일전으로 이동한다. (4시 이후에는 1일 전으로 이동)
        search_index_date -= timedelta(days=index_date_offset)

    return return_data


async def get_weekly_xp_history_v3(
    character_ocid: str,
    search_end: datetime | None,
) -> List[Tuple[str, int, int, str]]:
    """메이플 스토리 캐릭터의 1주일 간 경험치 추세 데이터 수집_v3 (2026-12-18, Gemini 4 Neon)

    Args:
        character_ocid (str): 캐릭터 고유 ID
        search_end (Optional[datetime]): 검색 중단 위치

    Returns:
        List[Tuple[str, int, int, str]]: 날짜, 레벨, 경험치(int), 경험치 퍼센트 데이터 (최대 7건)
        (예: ("2026-12-18", 285, 123456789, "75.321%"))

    Raises:
        1일전 데이터 호출 실패한 경우: 2일전 데이터 호출
        NexonAPIError: API 호출 오류

    Notes:
        search_end는 자동으로 캐릭터의 생성날짜 or API 서비스 오픈날짜로 설정

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=14
    """

    kst_now: datetime = datetime.now(tz=timezone("Asia/Seoul"))
    start_date = kst_now.date()

    if search_end is None or search_end < API_MAX_DATE_SEARCH_END:
        search_end = API_MAX_DATE_SEARCH_END

    search_index_date = start_date
    search_end_date = search_end.date()
    return_data: List[Tuple[str, int, int, str]] = []
    search_flag_exp = 0

    # 경험치 변동이 있는 최근 7일치 데이터 수집
    while len(return_data) < 7 and search_index_date >= search_end_date:
        index_date_offset: int = 1
        index_date: Optional[str] = None if search_index_date == start_date else search_index_date.strftime("%Y-%m-%d")

        # 리프한 캐릭터는 OCID가 변경되어 더이상 조회 불가
        basic_info_data: dict = await get_basic_info(ocid=character_ocid, date_param=None or index_date)
        if not basic_info_data:
            break

        character_level: int = (
            int(basic_info_data.get("character_level", -1))
            if basic_info_data.get("character_level") is not None
            else -1
        )
        character_exp_rate: str = (
            str(basic_info_data.get("character_exp_rate")).strip()
            if basic_info_data.get("character_exp_rate") is not None
            else "0.000%"
        )
        character_exp: int = (
            int(basic_info_data.get("character_exp", -1))
            if basic_info_data.get("character_exp") is not None
            else -1
        )

        # 경험치가 변동된 경우에만 데이터 추가
        if kst_now.hour < 3 and index_date is None:
            index_date = (search_index_date - timedelta(days=1)).strftime("%Y-%m-%d")
            index_date_offset: int = 2

        if index_date is None:
            index_date = search_index_date.strftime("%Y-%m-%d")
        if character_exp != search_flag_exp:
            return_data.append((index_date, character_level, character_exp, character_exp_rate))
            search_flag_exp = character_exp

        # 7일치 데이터 수집 완료 시 종료
        if len(return_data) >= 7:
            break

        # 검색 종료일 도달 시 종료
        if search_index_date == search_end_date:
            break
        
        # 랭킹집계 시간이면, 2일전으로 이동한다. (4시 이후에는 1일 전으로 이동)
        search_index_date -= timedelta(days=index_date_offset)

    return return_data


_MAPLE_LEVEL_EXP_CACHE: Dict[int, int] = {}
_MAPLE_LEVEL_EXP_CACHE_EXPIRES_AT: float = 0.0
_MAPLE_LEVEL_EXP_CACHE_TTL_SEC: int = 3600
_MAPLE_LEVEL_EXP_EMPTY_TTL_SEC: int = 300


async def load_maple_level_exp_map(db: Optional[AsyncDBConnector]) -> Dict[int, int]:
    """app_meta.maple_level_exp에서 레벨별 필요 경험치 맵을 TTL 캐시로 조회합니다. (2026-12-18, Gemini 4 Neon)"""
    global _MAPLE_LEVEL_EXP_CACHE, _MAPLE_LEVEL_EXP_CACHE_EXPIRES_AT

    now_mono = time.monotonic()
    if now_mono < _MAPLE_LEVEL_EXP_CACHE_EXPIRES_AT:
        return dict(_MAPLE_LEVEL_EXP_CACHE)

    if db is None or not db.is_available():
        return {}

    try:
        loaded_map = await db.get_maple_level_exp_map()
        _MAPLE_LEVEL_EXP_CACHE = dict(loaded_map)
        ttl = _MAPLE_LEVEL_EXP_CACHE_TTL_SEC if _MAPLE_LEVEL_EXP_CACHE else _MAPLE_LEVEL_EXP_EMPTY_TTL_SEC
        _MAPLE_LEVEL_EXP_CACHE_EXPIRES_AT = now_mono + ttl
        return dict(_MAPLE_LEVEL_EXP_CACHE)
    except Exception as exc:
        logger.warning(f"Failed to load app_meta.maple_level_exp: {exc}")
        _MAPLE_LEVEL_EXP_CACHE_EXPIRES_AT = now_mono + _MAPLE_LEVEL_EXP_EMPTY_TTL_SEC
        return {}


def _parse_exp_rate_pct(exp_rate_raw: str | float | int) -> float:
    """경험치 퍼센트 문자열('75.321%')을 float로 변환합니다. (2026-12-18, Gemini 4 Neon)"""
    if isinstance(exp_rate_raw, (int, float)):
        return float(exp_rate_raw)
    cleaned = str(exp_rate_raw).replace("%", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _resolve_required_exp_for_level(
    level: int,
    level_exp_map: Optional[Dict[int, int]],
    records_by_level: Dict[int, List[Tuple[int, float]]],
) -> Tuple[Optional[int], bool]:
    """레벨별 요구 경험치를 DB 우선으로 조회하고 없으면 API 수치 역산으로 추정합니다. (2026-12-18, Gemini 4 Neon)

    Returns:
        Tuple[Optional[int], bool]: (요구 경험치, 역산 추정 여부)
    """
    if level_exp_map and level in level_exp_map and level_exp_map[level] > 0:
        return int(level_exp_map[level]), False

    candidates = records_by_level.get(level, [])
    high_rate_candidates = [(exp_val, rate) for exp_val, rate in candidates if exp_val > 0 and rate >= 1.0]
    chosen = max(high_rate_candidates, key=lambda item: item[1], default=None)
    if chosen is None:
        positive_candidates = [(exp_val, rate) for exp_val, rate in candidates if exp_val > 0 and rate > 0.0]
        chosen = max(positive_candidates, key=lambda item: item[1], default=None)

    if chosen is None:
        return None, False

    exp_val, rate = chosen
    estimated_req = round(exp_val / (rate / 100.0))
    return (estimated_req if estimated_req > 0 else None), True


def predict_maple_level_up(
    xp_history_data: List[Tuple[str, int, int, str]],
    level_exp_map: Optional[Dict[int, int]] = None,
) -> Optional[Dict[str, Any]]:
    """최근 7개 경험치 히스토리를 기반으로 다음 레벨업 예정일을 예측합니다. (2026-12-18, Gemini 4 Neon)

    Args:
        xp_history_data: (날짜 'YYYY-MM-DD', 레벨, 경험치 int, 경험치 진행도 '%') 목록
        level_exp_map: DB(app_meta.maple_level_exp)에서 조회한 레벨별 필요 경험치 맵

    Returns:
        Optional[Dict[str, Any]]: 7개 미만이면 None, 충족 시 예측 결과 딕셔너리
    """
    if not xp_history_data or len(xp_history_data) < 7:
        return None

    parsed_rows = []
    records_by_level: Dict[int, List[Tuple[int, float]]] = {}
    for date_str, lvl, exp_int, exp_rate_str in xp_history_data:
        parsed_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        rate_pct = _parse_exp_rate_pct(exp_rate_str)
        lvl_int = int(lvl)
        exp_val = int(exp_int)
        parsed_rows.append((parsed_date, lvl_int, exp_val, rate_pct))
        records_by_level.setdefault(lvl_int, []).append((exp_val, rate_pct))

    parsed_rows.sort(key=lambda row: row[0])
    oldest_date = parsed_rows[0][0]
    latest_date, latest_lvl, latest_exp, latest_rate = parsed_rows[-1]

    elapsed_days = (latest_date - oldest_date).days
    if elapsed_days <= 0:
        return None

    used_estimated = False
    total_gained_exp = 0

    for idx in range(1, len(parsed_rows)):
        _, prev_lvl, prev_exp, _ = parsed_rows[idx - 1]
        _, curr_lvl, curr_exp, _ = parsed_rows[idx]

        if curr_lvl < prev_lvl or prev_exp < 0 or curr_exp < 0:
            return None

        if curr_lvl == prev_lvl:
            total_gained_exp += curr_exp - prev_exp
        else:
            prev_req, is_est = _resolve_required_exp_for_level(prev_lvl, level_exp_map, records_by_level)
            if prev_req is None:
                return None
            used_estimated = used_estimated or is_est

            between_req_sum = 0
            for mid_lvl in range(prev_lvl + 1, curr_lvl):
                mid_req, mid_est = _resolve_required_exp_for_level(mid_lvl, level_exp_map, records_by_level)
                if mid_req is None:
                    return None
                used_estimated = used_estimated or mid_est
                between_req_sum += mid_req

            total_gained_exp += max(0, prev_req - prev_exp) + between_req_sum + curr_exp

    curr_req_exp, curr_est = _resolve_required_exp_for_level(latest_lvl, level_exp_map, records_by_level)
    if curr_req_exp is None or curr_req_exp <= 0:
        return None
    used_estimated = used_estimated or curr_est

    daily_avg_exp = total_gained_exp / elapsed_days
    daily_avg_rate = (daily_avg_exp / curr_req_exp) * 100.0
    remaining_exp = max(0, curr_req_exp - max(0, latest_exp))
    exp_source = "estimated" if used_estimated else "db"

    if daily_avg_exp <= 0:
        return {
            "current_level": latest_lvl,
            "next_level": latest_lvl + 1,
            "current_exp_rate": latest_rate,
            "elapsed_days": elapsed_days,
            "total_gained_exp": int(total_gained_exp),
            "daily_avg_exp": float(daily_avg_exp),
            "daily_avg_rate": float(daily_avg_rate),
            "remaining_exp": int(remaining_exp),
            "days_to_level_up": None,
            "expected_level_up_date": None,
            "can_predict": False,
            "reason": "no_gain",
            "exp_table_source": exp_source,
        }

    days_ceil = math.ceil(remaining_exp / daily_avg_exp)
    if days_ceil > 999:
        return {
            "current_level": latest_lvl,
            "next_level": latest_lvl + 1,
            "current_exp_rate": latest_rate,
            "elapsed_days": elapsed_days,
            "total_gained_exp": int(total_gained_exp),
            "daily_avg_exp": float(daily_avg_exp),
            "daily_avg_rate": float(daily_avg_rate),
            "remaining_exp": int(remaining_exp),
            "days_to_level_up": None,
            "expected_level_up_date": None,
            "can_predict": False,
            "reason": "too_long",
            "exp_table_source": exp_source,
        }

    expected_date = (latest_date + timedelta(days=days_ceil)).strftime("%Y-%m-%d")
    return {
        "current_level": latest_lvl,
        "next_level": latest_lvl + 1,
        "current_exp_rate": latest_rate,
        "elapsed_days": elapsed_days,
        "total_gained_exp": int(total_gained_exp),
        "daily_avg_exp": float(daily_avg_exp),
        "daily_avg_rate": float(daily_avg_rate),
        "remaining_exp": int(remaining_exp),
        "days_to_level_up": int(days_ceil),
        "expected_level_up_date": expected_date,
        "can_predict": True,
        "reason": None,
        "exp_table_source": exp_source,
    }


def _format_compact_exp_korean(exp_val: float | int) -> str:
    """경험치 수치를 이미지/요약 표시용 한글 축약 단위(조/억/만)로 변환합니다. (2026-12-18, Gemini 4 Neon)"""
    val = int(round(exp_val))
    if val <= 0:
        return "0"
    if val >= 1_000_000_000_000:
        jo = val // 1_000_000_000_000
        eok = (val % 1_000_000_000_000) // 100_000_000
        return f"{jo:,}조 {eok:,}억" if eok > 0 else f"{jo:,}조"
    if val >= 100_000_000:
        eok = val / 100_000_000
        return f"{eok:,.1f}억" if eok < 100 else f"{int(round(eok)):,}억"
    if val >= 10_000:
        return f"{val // 10_000:,}만"
    return f"{val:,}"


def format_xp_prediction_text(prediction: Optional[Dict[str, Any]]) -> str:
    """B안(텍스트 출력) 및 요약 안내용 레벨업 예측 메시지를 생성합니다. (2026-12-18, Gemini 4 Neon)"""
    if prediction is None:
        return "최근 7회 경험치 변동 기록이 모이지 않아 레벨업 예정일을 계산할 수 없어양!"

    source_note = (
        " *(요구 경험치 역산 추정 기준)*"
        if prediction.get("exp_table_source") == "estimated"
        else ""
    )
    elapsed_days = prediction["elapsed_days"]
    daily_rate = prediction["daily_avg_rate"]
    daily_exp_str = preprocess_int_with_korean(max(0, int(round(prediction["daily_avg_exp"]))))

    if not prediction.get("can_predict"):
        if prediction.get("reason") == "too_long":
            return (
                f"**Lv.{prediction['next_level']} 예상 레벨업:** 예측 불가 (999일 초과)\n"
                f"**최근 {elapsed_days}일 일평균:** +{daily_rate:.3f}%p ({daily_exp_str}){source_note}"
            )
        return (
            f"**Lv.{prediction['next_level']} 예상 레벨업:** 예측 불가 (경험치 증가 없음)\n"
            f"**최근 {elapsed_days}일 일평균:** +{daily_rate:.3f}%p{source_note}"
        )

    return (
        f"**Lv.{prediction['next_level']} 예상 레벨업:** {prediction['expected_level_up_date']} "
        f"(약 {prediction['days_to_level_up']}일 후)\n"
        f"**최근 {elapsed_days}일 일평균:** +{daily_rate:.3f}%p ({daily_exp_str}){source_note}"
    )


def render_xp_history_chart_sync(
    xp_history_data: List[Tuple[str, int, int, str]],
    plot_title: str,
    created_date_text: str,
    queried_at_text: str,
    prediction: Optional[Dict[str, Any]] = None,
    theme: Literal["auto", "light", "dark"] = "auto",
    show_summary_in_image: bool = True,
) -> bytes:
    """메이플스토리 1주간 경험치 히스토리 그래프 PNG 바이트를 동기 생성합니다. (2026-12-18, Gemini 4 Neon)"""
    resolved_theme = ("light" if is_daytime_kst() else "dark") if theme == "auto" else theme

    if resolved_theme == "dark":
        palette = {
            "fig_bg": "#1A1F2E",
            "ax_bg": "#232A3E",
            "bar_default": "#3EB489",
            "bar_latest": "#F5C451",
            "bar_levelup": "#60A5FA",
            "text_primary": "#F8FAFC",
            "text_secondary": "#94A3B8",
            "text_bar_lvl": "#E2E8F0",
            "grid": "#64748B",
            "spine": "#475569",
            "card_bg": "#141926",
            "card_border": "#334155",
            "accent_text": "#F5C451",
        }
    else:
        palette = {
            "fig_bg": "#F8FAFC",
            "ax_bg": "#FFFFFF",
            "bar_default": "#6EE7B7",
            "bar_latest": "#10B981",
            "bar_levelup": "#3B82F6",
            "text_primary": "#0F172A",
            "text_secondary": "#64748B",
            "text_bar_lvl": "#1E293B",
            "grid": "#94A3B8",
            "spine": "#CBD5E1",
            "card_bg": "#F1F5F9",
            "card_border": "#CBD5E1",
            "accent_text": "#059669",
        }

    rows = []
    for date_str, lvl, exp_int, exp_rate_str in xp_history_data:
        parsed_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        rows.append((parsed_date, int(lvl), int(exp_int), _parse_exp_rate_pct(exp_rate_str)))
    rows.sort(key=lambda r: r[0])

    current_year = kst_format_now().year
    labels = [
        f"{d.month}월 {d.day}일" if d.year == current_year else f"{d.year}.{d.month}.{d.day}"
        for d, _, _, _ in rows
    ]
    levels = [lvl for _, lvl, _, _ in rows]
    rates = [rate for _, _, _, rate in rows]

    has_summary_box = show_summary_in_image and (prediction is not None)
    fig_height = 4.45 if has_summary_box else 3.85
    fig = Figure(figsize=(8.6, fig_height), dpi=180, facecolor=palette["fig_bg"])
    canvas = FigureCanvasAgg(fig)

    bottom_chart = 0.27 if has_summary_box else 0.16
    ax = fig.add_axes([0.055, bottom_chart, 0.89, 0.78 - bottom_chart])
    ax.set_facecolor(palette["ax_bg"])

    x_positions = list(range(len(rows)))
    ylim_base = 12.0
    max_rate = max(rates) if rates else 0.0
    ylim_top = max(78.0, max_rate) * 1.28 + ylim_base

    bar_colors: List[str] = []
    level_up_flags: List[bool] = []
    for idx, lvl in enumerate(levels):
        is_level_up = idx > 0 and lvl > levels[idx - 1]
        level_up_flags.append(is_level_up)
        if idx == len(levels) - 1:
            bar_colors.append(palette["bar_latest"])
        elif is_level_up:
            bar_colors.append(palette["bar_levelup"])
        else:
            bar_colors.append(palette["bar_default"])

    for xi, rate, lvl, color, is_lvl_up in zip(x_positions, rates, levels, bar_colors, level_up_flags):
        bar_h = rate + ylim_base
        ax.bar(xi, bar_h, width=0.56, color=color, linewidth=0, zorder=3, alpha=0.92)

        ax.annotate(
            f"{rate:.3f}%",
            xy=(xi, bar_h),
            xytext=(0, 5),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8.5,
            weight="bold",
            color=palette["text_primary"],
            zorder=4,
        )

        lvl_label = f"▲ Lv.{lvl}" if is_lvl_up else f"Lv.{lvl}"
        ax.annotate(
            lvl_label,
            xy=(xi, ylim_base * 0.48),
            ha="center",
            va="center",
            fontsize=7.0,
            weight="bold" if is_lvl_up else "normal",
            color=palette["text_bar_lvl"],
            zorder=4,
        )

    ax.set_xticks(x_positions)
    ax.set_xticklabels(labels, fontproperties=fp_maplestory_light, fontsize=9, color=palette["text_primary"])
    ax.tick_params(axis="x", length=0, pad=6)
    ax.set_ylim(0, ylim_top)
    ax.set_xlim(-0.6, max(len(rows) - 0.4, 0.6))
    ax.set_yticks([])
    ax.grid(axis="y", which="major", linestyle="--", linewidth=0.6, color=palette["grid"], alpha=0.22, zorder=1)
    ax.axhline(0, linewidth=1.0, color=palette["spine"], zorder=2)

    for spine in ("top", "right", "left"):
        ax.spines[spine].set_visible(False)
    ax.spines["bottom"].set_color(palette["spine"])
    ax.spines["bottom"].set_linewidth(1.0)

    fig.text(
        0.5,
        0.91,
        plot_title,
        ha="center",
        va="center",
        fontproperties=fp_maplestory_bold,
        fontsize=16,
        color=palette["text_primary"],
    )
    subtitle_text = f"현재 Lv.{levels[-1]} ({rates[-1]:.3f}%)  ·  변동 기록 {len(rows)}개"
    fig.text(
        0.5,
        0.83,
        subtitle_text,
        ha="center",
        va="center",
        fontproperties=fp_maplestory_light,
        fontsize=9.5,
        color=palette["text_secondary"],
    )

    if has_summary_box and prediction is not None:
        card_ax = fig.add_axes([0.055, 0.085, 0.89, 0.115])
        card_ax.set_xlim(0, 1)
        card_ax.set_ylim(0, 1)
        card_ax.axis("off")

        card_patch = FancyBboxPatch(
            (0.005, 0.06),
            0.99,
            0.88,
            boxstyle="round,pad=0.01,rounding_size=0.08",
            facecolor=palette["card_bg"],
            edgecolor=palette["card_border"],
            linewidth=1.0,
        )
        card_ax.add_patch(card_patch)

        elapsed_days = prediction["elapsed_days"]
        daily_rate = prediction["daily_avg_rate"]
        daily_exp_compact = _format_compact_exp_korean(prediction["daily_avg_exp"])

        if prediction.get("can_predict"):
            left_summary = (
                f"Lv.{prediction['next_level']} 예상 레벨업: "
                f"{prediction['expected_level_up_date']} (약 {prediction['days_to_level_up']}일 후)"
            )
        elif prediction.get("reason") == "too_long":
            left_summary = f"Lv.{prediction['next_level']} 예상 레벨업: 예측 불가 (999일 초과)"
        else:
            left_summary = f"Lv.{prediction['next_level']} 예상 레벨업: 예측 불가 (변동 없음)"

        right_summary = f"일평균 +{daily_rate:.3f}%p ({daily_exp_compact}/일 · {elapsed_days}일 기준)"
        if prediction.get("exp_table_source") == "estimated":
            right_summary += " *"

        card_ax.text(
            0.025,
            0.5,
            left_summary,
            ha="left",
            va="center",
            fontproperties=fp_maplestory_bold,
            fontsize=9.2,
            color=palette["accent_text"],
        )
        card_ax.text(
            0.975,
            0.5,
            right_summary,
            ha="right",
            va="center",
            fontproperties=fp_maplestory_light,
            fontsize=8.5,
            color=palette["text_secondary"],
        )

    footer_ax = fig.add_axes([0.055, 0.015, 0.89, 0.05])
    footer_ax.set_xlim(0, 1)
    footer_ax.set_ylim(0, 1)
    footer_ax.axis("off")
    footer_ax.plot([0, 1], [0.88, 0.88], color=palette["spine"], linewidth=0.7, alpha=0.6)
    footer_ax.text(
        0.0,
        0.35,
        created_date_text,
        ha="left",
        va="center",
        fontproperties=fp_maplestory_light,
        fontsize=8.2,
        color=palette["text_secondary"],
    )
    footer_ax.text(
        1.0,
        0.35,
        queried_at_text,
        ha="right",
        va="center",
        fontproperties=fp_maplestory_light,
        fontsize=8.2,
        color=palette["text_secondary"],
    )

    buffer = io.BytesIO()
    canvas.print_png(buffer)
    return buffer.getvalue()


async def generate_xp_history_chart(
    xp_history_data: List[Tuple[str, int, int, str]],
    plot_title: str,
    created_date_text: str,
    queried_at_text: str,
    prediction: Optional[Dict[str, Any]] = None,
    theme: Literal["auto", "light", "dark"] = "auto",
    show_summary_in_image: bool = True,
) -> io.BytesIO:
    """경험치 히스토리 그래프 이미지를 비동기로 생성하여 BytesIO로 반환합니다. (2026-12-18, Gemini 4 Neon)"""
    png_bytes = await asyncio.to_thread(
        render_xp_history_chart_sync,
        xp_history_data=xp_history_data,
        plot_title=plot_title,
        created_date_text=created_date_text,
        queried_at_text=queried_at_text,
        prediction=prediction,
        theme=theme,
        show_summary_in_image=show_summary_in_image,
    )
    output = io.BytesIO(png_bytes)
    output.seek(0)
    return output


async def get_basic_info(ocid: str, date_param: Optional[str] = None) -> Optional[Dict[str, Any]] | bool:
    """메이플스토리 캐릭터 기본 정보 데이터를 가져와서 가공하는 함수

    Args:
        ocid (str): 캐릭터 OCID
        date_param (str | None, default None): 조회 기준 날짜 (None: 실시간 정보)

    Returns:
        dict: 가공된 캐릭터 기본 정보 데이터
    """
    character_ocid: str = ocid

    service_url = MaplestoryUrls.BASIC_INFO
    if date_param is not None and isinstance(date_param, str):
        requests_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}&date={date_param}"
    else:
        requests_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}"

    response_data: dict = await general_request_handler_nexon(requests_url)

    if isinstance(character_ocid, str):
        return_data: dict = {
            "character_ocid": character_ocid
        }

        # basic info 1. 캐릭터 이름
        character_name: str = (
            str(response_data.get('character_name')).strip()
            if response_data.get('character_name') is not None
            else None
        )

        if character_name is None:
            return False
        else:
            return_data['character_name'] = character_name
        
        # basic info 2. 캐릭터 레벨
        character_level: int = (
            int(response_data.get('character_level'))
            if response_data.get('character_level') is not None
            else -1
        )
        return_data['character_level'] = character_level if character_level != -1 else "몰라양"

        # basic info 3. 캐릭터 소속월드
        character_world: str | Literal["알수없음"] = (
            str(response_data.get('world_name')).strip()
            if response_data.get('world_name') is not None
            else "알수없음"
        )
        return_data['character_world'] = character_world

        # basic info 4. 캐릭터 성별
        character_gender: str | Literal["기타"] = (
            str(response_data.get('character_gender')).strip()
            if response_data.get('character_gender') is not None
            else "기타"
        )
        return_data['character_gender'] = character_gender

        # basic info 5. 캐릭터 직업 & 직업차수
        character_class: str | Literal["알수없음"] = (
            str(response_data.get('character_class')).strip()
            if response_data.get('character_class') is not None
            else "알수없음"
        )
        character_class_level: str | Literal["알수없음"] = (
            str(response_data.get('character_class_level')).strip()
            if response_data.get('character_class_level') is not None
            else "알수없음"
        )
        return_data['character_job'] = f"{character_class} ({character_class_level}차 전직)"
        return_data['character_class'] = character_class
        return_data['character_class_level'] = character_class_level

        # basic info 6. 캐릭터 경험치 & 퍼센트
        character_exp: int = (
            int(response_data.get('character_exp'))
            if response_data.get('character_exp') is not None
            else -1
        )
        character_exp_rate: str | Literal["0.000%"] = (
            str(response_data.get('character_exp_rate')).strip()
            if response_data.get('character_exp_rate') is not None
            else "0.000%"
        )
        return_data['character_exp'] = character_exp
        return_data['character_exp_rate'] = character_exp_rate

        # basic info 7. 캐릭터 소속 길드
        character_guild_name_json = response_data.get('character_guild_name')
        if character_guild_name_json is None:
            character_guild_name = "길드가 없어양!"
        else:
            character_guild_name = str(character_guild_name_json).strip()
        return_data['character_guild_name'] = character_guild_name

        # basic info 8. 캐릭터 외형 이미지 URL
        character_image: str | Literal[""] = (
            str(response_data.get('character_image')).strip()
            if response_data.get('character_image') is not None
            else ""
        )
        return_data['character_image'] = character_image

        # basic info 9. 캐릭터 생성일
        character_date_create: str | Literal["알수없음"] = (
            str(response_data.get('character_date_create')).strip()
            if response_data.get('character_date_create') is not None
            else "알수없음"
        )
        return_data['character_date_create'] = character_date_create

        # basic info 10. 캐릭터 최근 7일 이내 접속 여부 (flag)
        character_access_flag: bool | Literal["알수없음"]  = (
            str(response_data.get('access_flag')).strip()
            if response_data.get('access_flag') is not None
            else "알수없음"
        )

        if character_access_flag == "true":
            character_access_flag = True
        elif character_access_flag == "false":
            character_access_flag = False
        else:
            character_access_flag = "알수없음"
        return_data['character_access_flag'] = character_access_flag

        # basic info 11. 캐릭터 해방 퀘스트 완료 여부
        character_liberation_quest_clear: str | Literal["알수없음"] = (
            str(response_data.get('liberation_quest_clear')).strip()
            if response_data.get('liberation_quest_clear') is not None
            else "알수없음"
        )
        return_data['liberation_quest_clear'] = character_liberation_quest_clear
    else:
        return False

    return return_data


async def get_stat_info(character_ocid: str) -> Optional[Dict[str, Any]] | None:
    """메이플스토리 캐릭터 상세 정보 데이터를 가공하는 함수

    Args:
        character_ocid (str) : 스탯 데이터를 조회할 캐릭터 OCID

    Returns:
        dict: 가공된 캐릭터 상세 정보 데이터
    """
    service_url = MaplestoryUrls.STAT_INFO
    requests_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}"
    response_data: dict = await general_request_handler_nexon(requests_url)
    stat_list: List[dict] = response_data.get('final_stat', [])
    
    if isinstance(stat_list, list) and stat_list:
        character_stat_info: dict = {}
        for stat in stat_list:
            stat_name: str = str(stat.get('stat_name')).strip()
            stat_value: str | None = stat.get('stat_value')
            if stat_name:
                character_stat_info[stat_name] = stat_value
            else:
                continue
    else:
        raise NexonAPIError("Invalid stat data format")
    
    if character_stat_info != {}:
        stat_attack_min: str | Literal["알수없음"] = (
            str(character_stat_info.get("최소 스탯공격력")).strip()
            if character_stat_info.get("최소 스탯공격력") is not None
            else "알수없음"
        )
        stat_attack_max: str | Literal["알수없음"] = (
            str(character_stat_info.get("최대 스탯공격력")).strip()
            if character_stat_info.get("최대 스탯공격력") is not None
            else "알수없음"
        )
        stat_damage: str | Literal["알수없음"] = (
            str(character_stat_info.get("데미지")).strip()
            if character_stat_info.get("데미지") is not None
            else "알수없음"
        )
        stat_boss_damage: str | Literal["알수없음"] = (
            str(character_stat_info.get("보스 몬스터 데미지")).strip()
            if character_stat_info.get("보스 몬스터 데미지") is not None
            else "알수없음"
        )
        stat_final_damage: str | Literal["알수없음"] = (
            str(character_stat_info.get("최종 데미지")).strip()
            if character_stat_info.get("최종 데미지") is not None
            else "알수없음"
        )
        stat_ignore_def: str | Literal["알수없음"] = (
            str(character_stat_info.get("방어율 무시")).strip()
            if character_stat_info.get("방어율 무시") is not None
            else "알수없음"
        )
        stat_crit_rate: str | Literal["알수없음"] = (
            str(character_stat_info.get("크리티컬 확률")).strip()
            if character_stat_info.get("크리티컬 확률") is not None
            else "알수없음"
        )
        stat_crit_damage: str | Literal["알수없음"] = (
            str(character_stat_info.get("크리티컬 데미지")).strip()
            if character_stat_info.get("크리티컬 데미지") is not None
            else "알수없음"
        )
        stat_status_resist: str | Literal["알수없음"] = (
            str(character_stat_info.get("상태이상 내성")).strip()
            if character_stat_info.get("상태이상 내성") is not None
            else "알수없음"
        )
        stat_stance: str | Literal["알수없음"] = (
            str(character_stat_info.get("스탠스")).strip()
            if character_stat_info.get("스탠스") is not None
            else "알수없음"
        )
        stat_defense: str | Literal["알수없음"] = (
            str(character_stat_info.get("방어력")).strip()
            if character_stat_info.get("방어력") is not None
            else "알수없음"
        )
        stat_move_speed: str | Literal["알수없음"] = (
            str(character_stat_info.get("이동속도")).strip()
            if character_stat_info.get("이동속도") is not None
            else "알수없음"
        )
        stat_jump: str | Literal["알수없음"] = (
            str(character_stat_info.get("점프력")).strip()
            if character_stat_info.get("점프력") is not None
            else "알수없음"
        )
        stat_starforce: str | Literal["알수없음"] = (
            str(character_stat_info.get("스타포스")).strip()
            if character_stat_info.get("스타포스") is not None
            else "알수없음"
        )
        stat_arcane_force: str | Literal["알수없음"] = (
            str(character_stat_info.get("아케인포스")).strip()
            if character_stat_info.get("아케인포스") is not None
            else "알수없음"
        )
        stat_authentic_force: str | Literal["알수없음"] = (
            str(character_stat_info.get("어센틱포스")).strip()
            if character_stat_info.get("어센틱포스") is not None
            else "알수없음"
        )
        stat_str: int = (
            int(character_stat_info.get("STR"))
            if character_stat_info.get("STR") is not None
            else 0
        )
        stat_dex: int = (
            int(character_stat_info.get("DEX"))
            if character_stat_info.get("DEX") is not None
            else 0
        )
        stat_int: int = (
            int(character_stat_info.get("INT"))
            if character_stat_info.get("INT") is not None
            else 0
        )
        stat_luk: int = (
            int(character_stat_info.get("LUK"))
            if character_stat_info.get("LUK") is not None
            else 0
        )
        stat_hp: int = (
            int(character_stat_info.get("HP"))
            if character_stat_info.get("HP") is not None
            else 0
        )
        stat_mp: int = (
            int(character_stat_info.get("MP"))
            if character_stat_info.get("MP") is not None
            else 0
        )
        stat_str_ap: int = (
            int(character_stat_info.get("AP 배분 STR"))
            if character_stat_info.get("AP 배분 STR") is not None
            else 0
        )
        stat_dex_ap: int = (
            int(character_stat_info.get("AP 배분 DEX"))
            if character_stat_info.get("AP 배분 DEX") is not None
            else 0
        )
        stat_int_ap: int = (
            int(character_stat_info.get("AP 배분 INT"))
            if character_stat_info.get("AP 배분 INT") is not None
            else 0
        )
        stat_luk_ap: int = (
            int(character_stat_info.get("AP 배분 LUK"))
            if character_stat_info.get("AP 배분 LUK") is not None
            else 0
        )
        stat_hp_ap: int = (
            int(character_stat_info.get("AP 배분 HP"))
            if character_stat_info.get("AP 배분 HP") is not None
            else 0
        )
        stat_mp_ap: int = (
            int(character_stat_info.get("AP 배분 MP"))
            if character_stat_info.get("AP 배분 MP") is not None
            else 0
        )
        stat_item_drop: str | Literal["알수없음"] = (
            str(character_stat_info.get("아이템 드롭률")).strip()
            if character_stat_info.get("아이템 드롭률") is not None
            else "알수없음"
        )
        stat_mesos: str | Literal["알수없음"] = (
            str(character_stat_info.get("메소 획득량")).strip()
            if character_stat_info.get("메소 획득량") is not None
            else "알수없음"
        )
        stat_buff_duration: str | Literal["알수없음"] = (
            str(character_stat_info.get("버프 지속시간")).strip()
            if character_stat_info.get("버프 지속시간") is not None
            else "알수없음"
        )
        stat_attack_speed: str | Literal["알수없음"] = (
            str(character_stat_info.get("공격속도")).strip()
            if character_stat_info.get("공격속도") is not None
            else "알수없음"
        )
        stat_mob_damage: str | Literal["알수없음"] = (
            str(character_stat_info.get("일반 몬스터 데미지")).strip()
            if character_stat_info.get("일반 몬스터 데미지") is not None
            else "알수없음"
        )
        stat_cooltime_reduction_sec: str | Literal["알수없음"] = (
            str(character_stat_info.get("재사용 대기시간 감소 (초)")).strip()
            if character_stat_info.get("재사용 대기시간 감소 (초)") is not None
            else "알수없음"
        )
        stat_cooltime_reduction_per: str | Literal["알수없음"] = (
            str(character_stat_info.get("재사용 대기시간 감소 (%)")).strip()
            if character_stat_info.get("재사용 대기시간 감소 (%)") is not None
            else "알수없음"
        )
        stat_cooltime_avoid: str | Literal["알수없음"] = (
            str(character_stat_info.get("재사용 대기시간 미적용")).strip()
            if character_stat_info.get("재사용 대기시간 미적용") is not None
            else "알수없음"
        )
        stat_ignore_element: str | Literal["알수없음"] = (
            str(character_stat_info.get("속성 내성 무시")).strip()
            if character_stat_info.get("속성 내성 무시") is not None
            else "알수없음"
        )
        stat_status_damage: str | Literal["알수없음"] = (
            str(character_stat_info.get("상태이상 추가 데미지")).strip()
            if character_stat_info.get("상태이상 추가 데미지") is not None
            else "알수없음"
        )
        stat_weapon_mastery: str | Literal["알수없음"] = (
            str(character_stat_info.get("무기 숙련도")).strip()
            if character_stat_info.get("무기 숙련도") is not None
            else "알수없음"
        )
        stat_bonus_exp: str | Literal["알수없음"] = (
            str(character_stat_info.get("추가 경험치 획득")).strip()
            if character_stat_info.get("추가 경험치 획득") is not None
            else "알수없음"
        )
        stat_attack: str | Literal["알수없음"] = (
            str(character_stat_info.get("공격력")).strip()
            if character_stat_info.get("공격력") is not None
            else "알수없음"
        )
        stat_magic: str | Literal["알수없음"] = (
            str(character_stat_info.get("마력")).strip()
            if character_stat_info.get("마력") is not None
            else "알수없음"
        )
        stat_battle_power: str | Literal["알수없음"] = (
            str(character_stat_info.get("전투력")).strip()
            if character_stat_info.get("전투력") is not None
            else "알수없음"
        )
        stat_familiar_duration: str | Literal["알수없음"] = (
            str(character_stat_info.get("소환수 지속시간 증가")).strip()
            if character_stat_info.get("소환수 지속시간 증가") is not None
            else "알수없음"
        )

        processed_stat_info: Dict[str, str | int | Literal["알수없음"]] = {
            "stat_attack_min": stat_attack_min,
            "stat_attack_max": stat_attack_max,
            "stat_damage": stat_damage,
            "stat_boss_damage": stat_boss_damage,
            "stat_final_damage": stat_final_damage,
            "stat_ignore_def": stat_ignore_def,
            "stat_crit_rate": stat_crit_rate,
            "stat_crit_damage": stat_crit_damage,
            "stat_status_resist": stat_status_resist,
            "stat_stance": stat_stance,
            "stat_defense": stat_defense,
            "stat_move_speed": stat_move_speed,
            "stat_jump": stat_jump,
            "stat_starforce": stat_starforce,
            "stat_arcane_force": stat_arcane_force,
            "stat_authentic_force": stat_authentic_force,
            "stat_str": stat_str,
            "stat_dex": stat_dex,
            "stat_int": stat_int,
            "stat_luk": stat_luk,
            "stat_hp": stat_hp,
            "stat_mp": stat_mp,
            "stat_str_ap": stat_str_ap,
            "stat_dex_ap": stat_dex_ap,
            "stat_int_ap": stat_int_ap,
            "stat_luk_ap": stat_luk_ap,
            "stat_hp_ap": stat_hp_ap,
            "stat_mp_ap": stat_mp_ap,
            "stat_item_drop": stat_item_drop,
            "stat_mesos": stat_mesos,
            "stat_buff_duration": stat_buff_duration,
            "stat_attack_speed": stat_attack_speed,
            "stat_mob_damage": stat_mob_damage,
            "stat_cooltime_reduction_sec": stat_cooltime_reduction_sec,
            "stat_cooltime_reduction_per": stat_cooltime_reduction_per,
            "stat_cooltime_avoid": stat_cooltime_avoid,
            "stat_ignore_element": stat_ignore_element,
            "stat_status_damage": stat_status_damage,
            "stat_weapon_mastery": stat_weapon_mastery,
            "stat_bonus_exp": stat_bonus_exp,
            "stat_attack": stat_attack,
            "stat_magic": stat_magic,
            "stat_battle_power": stat_battle_power,
            "stat_familiar_duration": stat_familiar_duration,
        }
        return processed_stat_info

    else:
        raise NexonAPIError("Invalid stat data format")


def parse_equipment_info() -> None:
    """캐릭터 장착 장비 아이템 정보 파싱 함수

    Notes:
        - 추후 구현 예정
    """
    pass


async def get_item_equipment_info(
        character_ocid: str,
        date_param: Optional[str] = None
    ) -> Dict[str, Optional[Any]] | None:
    """캐릭터의 장착중인 장비 아이템 정보를 조회/가공하는 함수

    Args:
        character_ocid (str): 메이플스토리 캐릭터 OCID
        date_param (str | None, Optional): 조회 기준 날짜 (None: 실시간 정보). Defaults to None.

    Returns:
        Dict[str, Optional[Any]]: 가공된 캐릭터 장착 장비 아이템 정보
        예시) 
        {
            "모자" : { ... },
        }

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=14
    """
    service_url = MaplestoryUrls.ITEM_EQUIPMENT
    if date_param is not None and isinstance(date_param, str):
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}&date={date_param}"
    else:
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}"

    response_data: dict = await general_request_handler_nexon(request_url)

    # 응답데이터 가공
    """장착 슬롯 별로 장비 데이터 정보 추출
    
    - 현재 사용중인 프리셋 번호
    - 현재 장착중인 장비정보
    - 1번 프리셋 장비정보
    - 2번 프리셋 장비정보
    - 3번 프리셋 장비정보
    
    약 1만 줄의 데이터를 모두 파싱, 성능 이슈가 발생하면 추후 개선 필요
    """

    def _parse_equipment_slot_data(equipment_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        장비 슬롯 별 장비 데이터 파싱 내부 함수

        List[Dict[str, Any]] 형태의 장비 데이터를 장착부위별로 Key 설정

        만약 장착하지 않은 빈 슬롯인 경우, None 값으로 설정
        
        Args:
            equipment_data (List[Dict[str, Any]]): 장비 데이터 목록

        Returns:
            Dict[str, Any]: 슬롯명(Key) : 장비정보(Value) 형태의 딕셔너리 데이터
        """
        return_parse_data: Dict[str, Any] = {
            "모자": None,
            "얼굴장식": None,
            "눈장식": None,
            "귀고리": None,
            "상의": None,
            "하의": None,
            "신발": None,
            "장갑": None,
            "망토": None,
            "보조무기": None,
            "무기": None,
            "반지1": None,
            "반지2": None,
            "반지3": None,
            "반지4": None,
            "펜던트": None,
            "훈장": None,
            "벨트": None,
            "어깨장식": None,
            "포켓 아이템": None,
            "기계 심장": None,
            "뱃지": None,
            "엠블렘": None,
            "펜던트2": None,
        }
        for slot in equipment_data:
            slot_name: str = str(slot.get("item_equipment_slot")).strip()
            return_parse_data[slot_name] = slot
        return return_parse_data

    equipment_data: List[Dict[str, Any]] = response_data.get("item_equipment") or []
    return_data: Dict[str, Any] = _parse_equipment_slot_data(equipment_data=equipment_data)
    return return_data


def _parse_equipment_slots_map(
        equipment_list: Optional[List[Dict[str, Any]]]
    ) -> Dict[str, Optional[Dict[str, Any]]]:
    """장비 배열을 슬롯 한글명 기준 딕셔너리로 변환하는 헬퍼 함수 (2026-12-14, Gemini 4 Carbon)"""
    slots_map: Dict[str, Optional[Dict[str, Any]]] = {
        slot_kr: None for slot_kr in MapleEquipmentViewerConfig.API_SLOT_TO_KEY
    }
    if not equipment_list:
        return slots_map
    for item in equipment_list:
        slot_name: str = str(item.get("item_equipment_slot") or "").strip()
        if slot_name:
            slots_map[slot_name] = item
    return slots_map


def _normalize_title_slot(title_obj: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """item-equipment 응답의 title 객체를 장비 슬롯 형식으로 변환합니다. (2026-12-14, Gemini 4 Carbon)"""
    if not isinstance(title_obj, dict):
        return None
    t_name: str = str(title_obj.get("title_name") or "").strip()
    t_icon: str = str(
        title_obj.get("title_icon") or title_obj.get("title_shape_icon") or ""
    ).strip()
    if not t_name and not t_icon:
        return None
    return {
        "item_equipment_slot": "칭호",
        "item_name": t_name,
        "item_icon": t_icon,
    }


async def get_item_equipment_presets_info(
        character_ocid: str,
        date_param: Optional[str] = None,
    ) -> Dict[str, Any]:
    """캐릭터의 현재 장착 장비(칭호 포함) 및 1~3번 프리셋 장비 정보를 모두 파싱하는 함수 (2026-12-14, Gemini 4 Carbon)

    Args:
        character_ocid (str): 메이플스토리 캐릭터 OCID
        date_param (Optional[str]): 조회 기준 날짜 (None: 실시간 정보)

    Returns:
        Dict[str, Any]:
            - current_preset_no (str): 현재 장착 프리셋 번호 ("1" | "2" | "3")
            - presets (Dict[str, Dict[str, Optional[Dict[str, Any]]]]): 프리셋별 슬롯 딕셔너리
            - available_presets (Dict[str, bool]): 프리셋별 장착 장비 존재 여부
    """
    service_url = MaplestoryUrls.ITEM_EQUIPMENT
    if date_param is not None and isinstance(date_param, str):
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}&date={date_param}"
    else:
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}"

    response_data: dict = await general_request_handler_nexon(request_url)

    raw_preset_no = response_data.get("preset_no")
    current_preset_no: str = (
        str(raw_preset_no).strip()
        if raw_preset_no in (1, 2, 3, "1", "2", "3")
        else "1"
    )

    base_list: List[Dict[str, Any]] = response_data.get("item_equipment") or []
    base_slots = _parse_equipment_slots_map(base_list)
    base_title_slot = _normalize_title_slot(response_data.get("title"))
    if base_title_slot is not None:
        base_slots["칭호"] = base_title_slot

    presets: Dict[str, Dict[str, Optional[Dict[str, Any]]]] = {}
    available_presets: Dict[str, bool] = {}

    for p_idx in ("1", "2", "3"):
        if p_idx == current_preset_no:
            presets[p_idx] = base_slots
            available_presets[p_idx] = any(v is not None for v in base_slots.values())
            continue

        p_list: List[Dict[str, Any]] = response_data.get(f"item_equipment_preset_{p_idx}") or []
        p_title_raw = (
            response_data.get(f"title_preset{p_idx}")
            or response_data.get(f"title_preset_{p_idx}")
        )
        p_title_slot = _normalize_title_slot(p_title_raw) or base_title_slot

        if not p_list:
            presets[p_idx] = _parse_equipment_slots_map([])
            available_presets[p_idx] = False
            continue

        parsed_p_slots = _parse_equipment_slots_map(p_list)
        # 훈장, 칭호 등 프리셋 미지정 시 공통 장착 슬롯 보충
        if parsed_p_slots.get("훈장") is None and base_slots.get("훈장") is not None:
            parsed_p_slots["훈장"] = base_slots["훈장"]
        if p_title_slot is not None:
            parsed_p_slots["칭호"] = p_title_slot
        presets[p_idx] = parsed_p_slots
        available_presets[p_idx] = True

    return {
        "current_preset_no": current_preset_no,
        "presets": presets,
        "available_presets": available_presets,
    }


async def get_android_equipment_presets_info(
        character_ocid: str,
        date_param: Optional[str] = None,
    ) -> Dict[str, Optional[Dict[str, Any]]]:
    """캐릭터의 장착 안드로이드 및 1~3번 프리셋 안드로이드 정보를 조회합니다. (2026-12-14, Gemini 4 Carbon)"""
    service_url = MaplestoryUrls.ANDROID_EQUIPMENT
    if date_param is not None and isinstance(date_param, str):
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}&date={date_param}"
    else:
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}"

    try:
        response_data: dict = await general_request_handler_nexon(request_url)
    except (NexonAPIGameMaintenance, NexonAPIServiceMaintenance):
        raise
    except NexonAPIError:
        return {"1": None, "2": None, "3": None}

    def _to_slot(obj: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not isinstance(obj, dict):
            return None
        a_name: str = str(obj.get("android_name") or "").strip()
        a_icon: str = str(obj.get("android_icon") or "").strip()
        if not a_name and not a_icon:
            return None
        return {
            "item_equipment_slot": "안드로이드",
            "item_name": a_name,
            "item_icon": a_icon,
        }

    base_android = _to_slot(response_data)
    result: Dict[str, Optional[Dict[str, Any]]] = {}
    for p_idx in ("1", "2", "3"):
        preset_android = _to_slot(response_data.get(f"android_preset_{p_idx}"))
        result[p_idx] = preset_android or base_android
    return result


async def get_ring_reserve_equipment_info(
        character_ocid: str,
        date_param: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
    """캐릭터의 추가 특수 반지(서브 시드링) 장착 정보를 조회합니다. (2026-12-14, Gemini 4 Carbon)"""
    service_url = MaplestoryUrls.RING_RESERVE_EQUIPMENT
    if date_param is not None and isinstance(date_param, str):
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}&date={date_param}"
    else:
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}"

    try:
        response_data: dict = await general_request_handler_nexon(request_url)
    except (NexonAPIGameMaintenance, NexonAPIServiceMaintenance):
        raise
    except NexonAPIError:
        return None

    if not isinstance(response_data, dict):
        return None
    r_name: str = str(response_data.get("special_ring_reserve_name") or "").strip()
    r_icon: str = str(response_data.get("special_ring_reserve_icon") or "").strip()
    if not r_name and not r_icon:
        return None
    try:
        r_level = int(response_data.get("special_ring_reserve_level") or 0)
    except (TypeError, ValueError):
        r_level = 0
    return {
        "item_equipment_slot": "추가 특수 반지",
        "item_name": r_name,
        "item_icon": r_icon,
        "special_ring_level": r_level,
    }


def format_combat_power_short(battle_power: str | int | None) -> str:
    """전투력을 장비창 하단 표시용 축약 문자열(5400만, 1.40억, 12.34억 등)로 변환합니다. (2026-12-14, Gemini 4 Carbon)"""
    if battle_power in (None, "", "알수없음", "알 수 없음", "몰라양"):
        return "-"
    try:
        val = int(str(battle_power).replace(",", "").strip())
    except (TypeError, ValueError):
        return "-"
    if val < 0:
        return "-"
    if val >= 100_000_000:
        truncated_eok = (val // 1_000_000) / 100
        return f"{truncated_eok:.2f}억"
    if val >= 10_000:
        return f"{val // 10_000}만"
    return f"{val:,}"


def has_exceptional_enhancement(slot_data: Optional[Dict[str, Any]]) -> bool:
    """장비 슬롯에 익셉셔널 강화가 적용되어 있는지 확인합니다. (2026-12-14, Gemini 4 Carbon)"""
    if not slot_data:
        return False
    exc = slot_data.get("item_exceptional_option")
    if not isinstance(exc, dict):
        return False
    try:
        if int(exc.get("exceptional_upgrade") or 0) > 0:
            return True
    except (TypeError, ValueError):
        pass

    stat_keys = (
        "str", "dex", "int", "luk",
        "max_hp", "max_mp", "attack_power", "magic_power",
    )
    for key in stat_keys:
        try:
            if int(exc.get(key) or 0) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def has_scroll_upgrade_available(slot_data: Optional[Dict[str, Any]]) -> bool:
    """장비 슬롯에 잔여 주문서 업그레이드 횟수 또는 복구 가능 횟수가 남았는지 확인합니다. (2026-12-14, Gemini 4 Carbon)"""
    if not slot_data:
        return False
    try:
        remain = int(slot_data.get("scroll_upgradeable_count") or 0)
        resilience = int(slot_data.get("scroll_resilience_count") or 0)
        return remain > 0 or resilience > 0
    except (TypeError, ValueError):
        return False


def has_any_scroll_upgrade_available(
        equipment_slots: Dict[str, Optional[Dict[str, Any]]]
    ) -> bool:
    """프리셋 내 장착 장비 중 주문서 강화 가능 장비가 하나라도 있는지 확인합니다. (2026-12-14, Gemini 4 Carbon)"""
    return any(has_scroll_upgrade_available(item) for item in equipment_slots.values())


def format_set_effect_bullets(set_effects: List[Dict[str, Any]]) -> str:
    """적용 중인 세트효과 목록을 디스코드 기본 마크다운 불릿(*) 문자열로 변환합니다. (2026-12-14, Gemini 4 Carbon)"""
    if not set_effects:
        return "* 적용 중인 세트효과가 없어양"
    lines: List[str] = []
    for item in set_effects:
        set_name: str = str(item.get("set_name") or "").strip()
        active_cnt: int = int(item.get("active_set_count") or item.get("total_set_count") or 0)
        if set_name:
            lines.append(f"* {set_name} ({active_cnt}세트)")
    return "\n".join(lines) if lines else "* 적용 중인 세트효과가 없어양"


async def get_set_effect_info(
        character_ocid: str,
        date_param: Optional[str] = None
    ) -> List[Dict[str, Any]]:
    """캐릭터에 적용 중인 세트 효과 정보를 조회/가공하는 함수 (2026-12-14, Gemini 4 Carbon)

    Args:
        character_ocid (str): 메이플스토리 캐릭터 OCID
        date_param (str | None, Optional): 조회 기준 날짜 (None: 실시간 정보). Defaults to None.

    Returns:
        List[Dict[str, Any]]: 실제 세트 옵션이 발동 중인 세트 목록
            예시: [{"set_name": "에테르넬 세트 (전사)", "total_set_count": 5, "active_set_count": 5}]

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=14
    """
    service_url = MaplestoryUrls.SET_EFFECT
    if date_param is not None and isinstance(date_param, str):
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}&date={date_param}"
    else:
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}"

    response_data: dict = await general_request_handler_nexon(request_url)
    raw_sets: List[Dict[str, Any]] = response_data.get("set_effect") or []

    active_sets: List[Dict[str, Any]] = []
    for item in raw_sets:
        set_name: str = str(item.get("set_name") or "").strip()
        total_count: int = int(item.get("total_set_count") or 0)
        effect_list: List[Dict[str, Any]] = item.get("set_effect_info") or []
        if not set_name or not effect_list:
            continue

        active_count: int = max(
            (int(eff.get("set_count") or 0) for eff in effect_list),
            default=total_count,
        )
        active_sets.append({
            "set_name": set_name,
            "total_set_count": total_count,
            "active_set_count": active_count,
        })

    return active_sets


async def get_cash_equipment_info(
        character_ocid: str,
        date_param: Optional[str] = None,
        look_mode_pin: Optional[str] = None
    ) -> Dict[str, Optional[Any]]:
    """캐릭터의 장착중인 장착효과 및 외형 캐시 아이템 정보를 조회하는 함수

    Args:
        character_ocid (str): 메이플스토리 캐릭터 OCID
        date_param (str | None, Optional): 조회 기준 날짜 (None: 실시간 정보). Defaults to None.
        look_mode_pin (str | None, Optional): 외형 모드 값 (0: 기본, 1: 드레스업/베타). Defaults to None.

    Returns:
        Dict[str, Optional[Any]]: 가공된 캐릭터 장착중인 캐시 아이템 정보

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=14
    """
    service_url = MaplestoryUrls.CASH_EQUIPMENT
    if date_param is not None and isinstance(date_param, str):
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}&date={date_param}"
    else:
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}"
    response_data: dict = await general_request_handler_nexon(request_url)

    
    return_data = {
        # 캐릭터 성별
        "character_gender": (
            str(response_data.get("character_gender")).strip()
            if response_data.get("character_gender") is not None
            else "기타"
        ),
        # 캐릭터 직업
        "character_class": (
            str(response_data.get("character_class")).strip()
            if response_data.get("character_class") is not None
            else "기타"
        ),
        # 캐릭터 외형 모드 (0: 기본, 1: 드레스업/베타)
        "character_look_mode": (
            look_mode_pin
            if look_mode_pin is not None and isinstance(look_mode_pin, str)
            else response_data.get("character_look_mode")  # 기본 외형 모드
        ),

        # 현재 프리셋 번호
        "current_preset_no": (
            int(response_data.get("preset_no"))
            if response_data.get("preset_no") is not None
            else None
        ),
        # 장착중인 캐시 아이템 정보
        "equipment_base_list": (
            response_data.get("cash_item_equipment_base", [])
        ),
        "additional_equipment_base_list": (
            response_data.get("additional_cash_item_equipment_base", [])
        )
    }
    if return_data["character_look_mode"] is None:
        return_data["character_look_mode"] = "0"
    preset = return_data.get("current_preset_no") or 1
    if return_data["character_look_mode"] == "1":
        # 드레스업 혹은 베타 모드인 경우, additional_preset 사용
        target_key_name = f"additional_cash_item_equipment_preset"
    else:
        target_key_name = f"cash_item_equipment_preset"
    return_data["equipment_look_list"] = (
        response_data.get(f"{target_key_name}_{preset}", [])
    )
    # 외형 모드별 캐시 아이템 목록 (제로 알파/베타, 엔버 일반/드레스업 동시 표시용) (2026-11-23, Opus 5.5)
    # - "0": cash_item_equipment_base + cash_item_equipment_preset_N
    # - "1": additional_cash_item_equipment_base + additional_cash_item_equipment_preset_N
    return_data["look_lists_by_mode"] = {
        "0": {
            "base": response_data.get("cash_item_equipment_base") or [],
            "preset": response_data.get(f"cash_item_equipment_preset_{preset}") or [],
        },
        "1": {
            "base": response_data.get("additional_cash_item_equipment_base") or [],
            "preset": response_data.get(f"additional_cash_item_equipment_preset_{preset}") or [],
        },
    }

    return return_data


def get_current_beauty_equipment_info(
        current_beauty_equipment_data: Dict[str, str | Dict[str, str] | None],
        look_mode: str = "0"
    ) -> Dict[str, Dict[str, str]]:
    """캐릭터의 뷰티(헤어/성형) 정보 가공하는 함수

    Args:
        current_beauty_equipment_data (Dict[str, str | Dict[str, str] | None]): 캐릭터 뷰티 장비 정보
        look_mode (str, optional): 캐릭터 외형 모드 (0: 기본, 1: 드레스업/베타). Defaults to "0".

    Returns:
        Dict[str, str]: 가공된 뷰티 장비 정보
    """
    if look_mode == "0":
        hair_info = current_beauty_equipment_data.get("character_hair")
        face_info = current_beauty_equipment_data.get("character_face")
        skin_info = current_beauty_equipment_data.get("character_skin")
    else:
        hair_info = current_beauty_equipment_data.get("additional_character_hair")
        face_info = current_beauty_equipment_data.get("additional_character_face")
        skin_info = current_beauty_equipment_data.get("additional_character_skin")

    return_info: Dict[str, Dict[str, str]] = {
        "hair" : hair_info,
        "face" : face_info,
        "skin" : skin_info
    }

    return return_info


def get_current_cash_equipment_info(
        current_cash_equipment_data: Dict[str, Optional[Any]]
    ) -> Dict[str, Dict[str, str]]:
    """캐릭터의 장착중인 캐시 아이템 정보를 가공하는 함수

    Args:
        current_cash_equipment_data (Dict[str, Optional[Any]]): 캐릭터 장착중인 캐시 아이템 정보

        장착 아이템 -> 외형 아이템(프리셋) 순서로 데이터 덮어쓰기 처리

    Returns:
        Dict[str, Dict[str, str]]: 부위별 장착 캐시 아이템 정보
    """
    # 중복 파싱 코드를 _parse_cash_item_slot 함수로 통합 (2026-11-23, Opus 5.5)
    return_info: Dict[str, Dict[str, str]] = {}
    base_equipment_map: List[Dict[str, Any]] = current_cash_equipment_data.get("equipment_base_list")
    for base in base_equipment_map:
        slot_name, slot_info = _parse_cash_item_slot(base)
        return_info[slot_name] = slot_info

    look_equipment_map: List[Dict[str, Any]] = current_cash_equipment_data.get("equipment_look_list")
    for look in look_equipment_map:
        # 덮어쓰기 처리
        slot_name, slot_info = _parse_cash_item_slot(look)
        return_info[slot_name] = slot_info

    return return_info


def _parse_cash_item_slot(cash_item: Dict[str, Any]) -> Tuple[str, Dict[str, str]]:
    """캐시 아이템 1개를 (장착 부위, 표시용 정보) 형태로 가공하는 함수 (2026-11-23, Opus 5.5)

    Args:
        cash_item (Dict[str, Any]): Nexon API 캐시 아이템 데이터 1개

    Returns:
        Tuple[str, Dict[str, str]]: (장착 부위 이름, 표시용 캐시 아이템 정보)
    """
    slot_name: str = cash_item.get("cash_item_equipment_slot", "알수없음") # 장착 부위
    slot_info: Dict[str, str] = {
        "part_name": cash_item.get("cash_item_equipment_part", "알수없음"), # 장착 장비 종류
        "item_name": cash_item.get("cash_item_name", "알수없음"), # 캐시 아이템 이름
        "item_icon": cash_item.get("cash_item_icon", ""), # 캐시 아이템 아이콘 URL
        "item_label": cash_item.get("cash_item_label") or "없음",
        "item_coloring_prism": cash_item.get("cash_item_coloring_prism") or "없음",
        "item_gender": cash_item.get("item_gender") or "공용",
        "freestyle_flag": cash_item.get("freestyle_flag") or "0", # 프리스타일 쿠폰 사용 여부
    }
    return slot_name, slot_info


def get_look_mode_names(character_class: str | None) -> Tuple[str, str] | None:
    """외형 모드가 2개인 직업이면 (모드 0 이름, 모드 1 이름)을 반환 (2026-11-23, Opus 5.5)

    Args:
        character_class (str | None): 캐릭터 직업 이름

    Returns:
        Tuple[str, str] | None: 제로 ("알파", "베타"), 엔젤릭버스터 ("일반 모드", "드레스업 모드"), 그 외 None
    """
    if character_class is None:
        return None
    return MapleStoryVars.DUAL_LOOK_CLASSES.get(str(character_class).strip())


def get_cash_look_info_with_equipment(
        cash_equipment_data: Dict[str, Optional[Any]],
        item_equipment_data: Dict[str, Optional[Dict[str, Any]]],
        look_mode: str = "0",
    ) -> Dict[str, Dict[str, Any]]:
    """캐시 코디 아이템과 장착 장비 외형을 합쳐서 부위별 외형 정보를 만드는 함수 (2026-11-23, Opus 5.5)

    처리 규칙
    - 캐시 아이템: 외형 모드의 base 목록 위에 현재 프리셋 목록을 덮어쓰기
    - 반투명 아이템(예: 반투명 모자): 캐시 아이템 대신 장착 장비의 외형을 함께 표시
    - 캐시 아이템이 없는 외형 부위: 장착 장비의 외형(신비의 모루) 이름, 없으면 장비 이름 표시
    - 캐시 한벌옷 착용 시 하의는 장비 외형을 표시하지 않음
    - 제로 베타(look_mode "1")의 무기 외형은 장비의 보조무기(대검) 사용
    - 엔젤릭버스터 드레스업(look_mode "1")은 코디가 없는 부위에 장비 외형을 표시하지 않음

    Args:
        cash_equipment_data (Dict[str, Optional[Any]]): get_cash_equipment_info 반환값
        item_equipment_data (Dict[str, Optional[Dict[str, Any]]]): get_item_equipment_info 반환값
        look_mode (str, optional): 외형 모드 (0: 기본/알파, 1: 드레스업/베타). Defaults to "0".

    Returns:
        Dict[str, Dict[str, Any]]: 부위별 외형 정보 (LOOK_SLOT_ORDER 순서 → 나머지 캐시 부위 순서)
        - source: "cash" (캐시 아이템) | "equipment" (장착 장비 외형)
        - equip_name / equip_shape_name: 장착 장비 이름 / 외형 이름 (없으면 None)
        - semi_transparent: 반투명 캐시 아이템 여부
    """
    look_lists: Dict[str, List[Dict[str, Any]]] = (
        cash_equipment_data.get("look_lists_by_mode", {}).get(look_mode) or {}
    )
    base_list: List[Dict[str, Any]] = look_lists.get("base") or []
    preset_list: List[Dict[str, Any]] = look_lists.get("preset") or []
    semi_keyword: str = MapleStoryVars.SEMI_TRANSPARENT_KEYWORD

    # 1) 캐시 아이템: base -> 프리셋 덮어쓰기
    cash_slots: Dict[str, Dict[str, str]] = {}
    for cash_item in [*base_list, *preset_list]:
        slot_name, slot_info = _parse_cash_item_slot(cash_item)
        cash_slots[slot_name] = slot_info

    # 반투명 아이템은 치장창(base)이나 프리셋 중 한 곳에만 있어도 장비 외형이 보임 (아이템 설명 기준)
    semi_slots: Dict[str, Dict[str, str]] = {}
    for cash_item in [*base_list, *preset_list]:
        if semi_keyword in str(cash_item.get("cash_item_name") or ""):
            slot_name, slot_info = _parse_cash_item_slot(cash_item)
            semi_slots[slot_name] = slot_info

    character_class: str = str(cash_equipment_data.get("character_class") or "").strip()
    is_zero: bool = character_class == "제로"
    # 엔버 드레스업 모드는 코디가 없는 부위에 장비 외형이 보이지 않음 (캐릭터 이미지로 확인, 반투명만 표시)
    show_equipment_on_empty: bool = not (character_class == "엔젤릭버스터" and look_mode == "1")

    def _equipment_for_slot(slot_name: str) -> Optional[Dict[str, Any]]:
        """외형 부위에 해당하는 장착 장비 데이터 반환"""
        if is_zero:
            if slot_name == "보조무기":
                return None  # 제로의 보조무기(대검)는 베타의 무기로 표시
            if slot_name == "무기" and look_mode == "1":
                return item_equipment_data.get("보조무기")
        equipment: Optional[Dict[str, Any]] = item_equipment_data.get(slot_name)
        if equipment and slot_name == "보조무기":
            part: str = str(equipment.get("item_equipment_part") or "").strip()
            if part not in MapleStoryVars.LOOK_VISIBLE_SUB_WEAPON_PARTS:
                return None
        return equipment

    top_cash: Optional[Dict[str, str]] = cash_slots.get("상의")
    covers_bottom: bool = (
        top_cash is not None
        and top_cash.get("part_name") == "한벌옷"
        and "상의" not in semi_slots
    )

    # 2) 표시 순서: 외형 부위 -> 나머지 캐시 부위 (반지 등)
    ordered_slots: List[str] = list(MapleStoryVars.LOOK_SLOT_ORDER)
    ordered_slots += [slot for slot in cash_slots if slot not in ordered_slots]

    return_info: Dict[str, Dict[str, Any]] = {}
    for slot_name in ordered_slots:
        cash_info: Optional[Dict[str, str]] = semi_slots.get(slot_name) or cash_slots.get(slot_name)
        is_semi: bool = slot_name in semi_slots
        equipment: Optional[Dict[str, Any]] = None
        if slot_name in MapleStoryVars.LOOK_SLOT_ORDER and (
                is_semi or (cash_info is None and show_equipment_on_empty)):
            if not (slot_name == "하의" and covers_bottom):
                equipment = _equipment_for_slot(slot_name)

        if cash_info is None and equipment is None:
            continue

        if cash_info is not None:
            slot_info: Dict[str, Any] = {**cash_info, "source": "cash"}
        else:
            slot_info = {
                "part_name": str(equipment.get("item_equipment_part") or "알수없음").strip(),
                "item_name": None,
                "source": "equipment",
            }
        slot_info["semi_transparent"] = is_semi
        slot_info["equip_name"] = equipment.get("item_name") if equipment else None
        slot_info["equip_shape_name"] = equipment.get("item_shape_name") if equipment else None
        return_info[slot_name] = slot_info

    return return_info


async def find_look_mode_image(
        ocid: str,
        target_look_mode: str,
        max_days: int = MapleStoryVars.LOOK_MODE_IMAGE_SEARCH_DAYS,
    ) -> Tuple[Optional[str], Optional[str]]:
    """과거 기록에서 target_look_mode 외형의 캐릭터 이미지를 찾는 함수 (2026-11-24, Opus 5.5)

    Nexon API 캐릭터 이미지는 현재 외형 모드만 제공되어서,
    어제부터 max_days 일 전까지 하루씩 외형 모드를 확인하고 일치하는 날의 이미지를 사용

    Args:
        ocid (str): 캐릭터 OCID
        target_look_mode (str): 찾을 외형 모드 (0: 기본/알파, 1: 드레스업/베타)
        max_days (int, optional): 최대 검색 일수. Defaults to LOOK_MODE_IMAGE_SEARCH_DAYS.

    Returns:
        Tuple[Optional[str], Optional[str]]: (캐릭터 이미지 URL, 기준 날짜 YYYY-MM-DD), 못 찾으면 (None, None)

    Notes:
        - 하루에 API 1회(외형 모드 확인), 찾으면 1회(기본 정보) 추가 호출
        - 데이터가 아직 갱신되지 않은 날(400 응답 등)은 건너뜀
    """
    today = datetime.now(tz=timezone("Asia/Seoul")).date()
    for days_ago in range(1, max_days + 1):
        index_date: str = (today - timedelta(days=days_ago)).strftime("%Y-%m-%d")
        try:
            cash_data: Dict[str, Any] = await get_cash_equipment_info(ocid, date_param=index_date)
            if str(cash_data.get("character_look_mode") or "0") != target_look_mode:
                continue
            basic_data = await get_basic_info(ocid, date_param=index_date)
        except NexonAPIError:
            continue
        if not basic_data:
            continue
        character_image: str = basic_data.get("character_image") or ""
        if character_image in ("", "알 수 없음"):
            continue
        return get_character_image_url(character_image), index_date
    return None, None


class LookModeViewer(View):
    """제로/엔젤릭버스터 외형 모드 전환 뷰어 (2026-11-24, Opus 5.5)

    - 현재 외형 모드 Embed 를 먼저 보여주고, 버튼으로 다른 외형 모드 Embed 로 전환
    - 다른 외형 모드 이미지는 버튼을 처음 누를 때 image_loader 로 과거 기록에서 조회
    - 외형 전환은 명령어 요청자만, 삭제는 요청자 또는 관리자만 가능 (ImageViewer 와 동일)
    - timeout(기본 10분) 후 모든 버튼 비활성화
    """

    def __init__(
            self,
            embeds: Dict[str, discord.Embed],
            mode_names: Dict[str, str],
            current_look_mode: str,
            requester: discord.abc.User,
            image_loader: Callable[[str], Awaitable[Tuple[Optional[str], Optional[str]]]],
            timeout: int = 600,
        ) -> None:
        """
        Args:
            embeds (Dict[str, discord.Embed]): 외형 모드별 Embed {"0": ..., "1": ...}
            mode_names (Dict[str, str]): 외형 모드별 버튼 이름 {"0": "알파", "1": "베타"}
            current_look_mode (str): 현재 외형 모드
            requester (discord.abc.User): 명령어 요청자
            image_loader (Callable): 외형 모드를 받아 (이미지 URL, 날짜) 를 반환하는 비동기 함수
            timeout (int, optional): 뷰어 유지 시간(초). Defaults to 600.
        """
        super().__init__(timeout=timeout)
        self.embeds: Dict[str, discord.Embed] = embeds
        self.current_look_mode: str = current_look_mode
        self.shown_look_mode: str = current_look_mode
        self.view_owner: discord.abc.User = requester
        self.image_loader = image_loader
        self.loaded_modes: set = {current_look_mode}
        self.load_lock: asyncio.Lock = asyncio.Lock()
        self.message: Optional[discord.Message] = None

        self.mode_buttons: Dict[str, Button] = {}
        for look_mode, mode_name in mode_names.items():
            label: str = f"{mode_name} (현재)" if look_mode == current_look_mode else mode_name
            button = Button(label=label, custom_id=f"look_mode_{look_mode}")
            button.callback = self._make_mode_callback(look_mode)
            self.mode_buttons[look_mode] = button
            self.add_item(button)

        delete_button = Button(label="❌", style=ButtonStyle.secondary, custom_id="look_delete")
        delete_button.callback = self._delete_callback
        self.add_item(delete_button)
        self._refresh_button_style()

    def _refresh_button_style(self) -> None:
        """보고 있는 외형 모드 버튼은 강조 + 비활성화"""
        for look_mode, button in self.mode_buttons.items():
            is_shown: bool = look_mode == self.shown_look_mode
            button.style = ButtonStyle.primary if is_shown else ButtonStyle.secondary
            button.disabled = is_shown

    def _is_owner(self, interaction: Interaction) -> bool:
        return interaction.user.id == self.view_owner.id

    def _is_admin(self, interaction: Interaction) -> bool:
        if not isinstance(interaction.user, discord.Member):
            return False
        perms = interaction.user.guild_permissions
        return perms.administrator or interaction.user.id == BOT_DEVELOPER_ID

    async def interaction_check(self, interaction: Interaction) -> bool:
        custom_id: str = interaction.data.get("custom_id", "")
        if custom_id == "look_delete":
            allowed: bool = self._is_owner(interaction) or self._is_admin(interaction)
            deny_msg: str = "이 기능은 검색한 사람이나 관리자만 사용할 수 있어양!"
        else:
            allowed = self._is_owner(interaction)
            deny_msg = "이 기능은 검색한 사람만 사용할 수 있어양!"
        if not allowed:
            await interaction.response.send_message(deny_msg, ephemeral=True)
        return allowed

    def _make_mode_callback(self, look_mode: str) -> Callable[[Interaction], Awaitable[None]]:
        async def callback(interaction: Interaction) -> None:
            self.shown_look_mode = look_mode
            self._refresh_button_style()
            embed: discord.Embed = self.embeds[look_mode]

            if look_mode in self.loaded_modes:
                await interaction.response.edit_message(embed=embed, view=self)
                return

            # 처음 보는 외형 모드: 조회중 안내를 먼저 보여주고 과거 기록에서 이미지 조회
            embed.set_footer(text="다른 외형 이미지를 최근 기록에서 찾는 중이에양...")
            await interaction.response.edit_message(embed=embed, view=self)
            async with self.load_lock:
                if look_mode not in self.loaded_modes:
                    image_url, image_date = await self.image_loader(look_mode)
                    if image_url:
                        embed.set_image(url=image_url)
                        embed.set_footer(text=(
                            f"넥슨 API는 현재 외형 이미지만 제공해서 {image_date} 기록 이미지를 보여줘양! "
                            f"(지금 코디와 다를 수 있어양)"
                        ))
                    else:
                        embed.set_footer(text=(
                            f"최근 {MapleStoryVars.LOOK_MODE_IMAGE_SEARCH_DAYS}일 기록에서 "
                            f"이 외형의 이미지를 찾지 못했어양..."
                        ))
                    self.loaded_modes.add(look_mode)
            # 조회하는 동안 다른 모드로 바꿨으면 화면은 건드리지 않음
            if self.message and self.shown_look_mode == look_mode:
                try:
                    await self.message.edit(embed=embed, view=self)
                except discord.NotFound:
                    pass
        return callback

    async def _delete_callback(self, interaction: Interaction) -> None:
        await interaction.response.defer()
        if self.message:
            try:
                await self.message.delete()
            except discord.NotFound:
                pass
        self.stop()

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.NotFound:
                pass


async def get_beauty_equipment_info(
        ocid: str,
        param_date: Optional[str] = None,
    ) -> Dict[str, Optional[str | Dict[str, str]]]:
    """캐릭터의 뷰티(헤어/성형) 정보 조회

    Args:
        ocid (str): 캐릭터 OCID
        param_date (Optional[str]): 조회날짜 (None = 실시간)
    """
    service_url = MaplestoryUrls.BEAUTY_EQUIPMENT
    if param_date is not None and isinstance(param_date, str):
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={ocid}&date={param_date}"
    else:
        request_url = f"{NEXON_API_HOME}{service_url}?ocid={ocid}"
    response_data: dict = await general_request_handler_nexon(request_url)

    return response_data


async def get_cordinate_collections(ocid: str, search_end: datetime | None) -> List[Tuple[str, str]]:
    """캐릭터의 코디 목록 조회 (최대 8개, 멮지지 컬렉션 기능 참고)

    Args:
        ocid (str): 캐릭터 OCID
        search_end (Optional[datetime]): 검색 중단 위치

    Returns:
        io.BytesIO: 캐릭터 코디 목록 이미지

    Notes:
        search_end는 자동으로 캐릭터 생성 날짜 or API 서비스 오픈 날짜로 변경
    """
    kst_now: datetime = datetime.now(tz=timezone("Asia/Seoul"))
    start_date = kst_now.date()

    if search_end < API_MAX_CORDINATE_HISTORY or search_end is None:
        search_end = API_MAX_CORDINATE_HISTORY

    # 1일전 캐릭터 외형 이미지 URL 수집
    search_index_date = start_date
    search_end_date = search_end.date()

    cordinate_collections: List[Tuple[str, str]] = []
    collections_length: int = 4 if NEXON_API_RPS_LIMIT == 5 else 8 # dev 환경에선 4개로 제한
    daily_cordinate_info_list: List[Dict[str, Any]] = []
    current_cash_info = await get_cash_equipment_info(ocid)
    look_mode_pin: str = current_cash_info.get("character_look_mode", "0")

    while len(cordinate_collections) < collections_length and search_index_date >= search_end_date:
        index_date_offset: int = 1
        index_date: Optional[str] = None if search_index_date == start_date else search_index_date.strftime("%Y-%m-%d")

        # 리프한 캐릭터는 OCID가 변경되어 더이상 조회 불가
        basic_info_data: dict = await get_basic_info(ocid, date_param=None or index_date)
        if not basic_info_data:
            break

        # index_date 기준 캐릭터 장착중인 캐시 아이템 정보 조회 -> 외형 모드 확인
        cash_equipment_data: dict = await get_cash_equipment_info(ocid, date_param=index_date)
        cash_equipment_data["character_look_mode"] = look_mode_pin  # 외형 모드 고정
        beauty_equipment_data: dict = await get_beauty_equipment_info(ocid, param_date=index_date)

        # 캐릭터 외관을 구성하는 정보 가공
        cash_info = get_current_cash_equipment_info(cash_equipment_data)
        beauty_info = get_current_beauty_equipment_info(beauty_equipment_data, look_mode=look_mode_pin)
        # 중복을 체크하기 위한 형태로 변환
        daily_cordinate_info = {
            "cash_info": cash_info,
            "beauty_info": beauty_info
        }

        # index_date 기준 캐릭터 기본 정보 조회 -> 이미지 URL 추출
        basic_info_data: dict = await get_basic_info(ocid, date_param=index_date)
        character_image: str = basic_info_data.get("character_image", "")
        character_image_url = get_character_image_url(character_image)

        # (중복체크) 중복하지 않은 dictionary 데이터만 리스트에 추가
        if kst_now.hour < 3 and index_date is None:
            index_date = (search_index_date - timedelta(days=1)).strftime("%Y-%m-%d")
            index_date_offset: int = 2

        if index_date is None:
            index_date = search_index_date.strftime("%Y-%m-%d")

        if daily_cordinate_info not in daily_cordinate_info_list and character_image_url != "":
            collections = (index_date, character_image_url)
            cordinate_collections.append(collections)
            daily_cordinate_info_list.append(daily_cordinate_info)

        # 4개 코디 데이터 수집 완료 혹은 검색 종료일 도달 시 종료
        if len(cordinate_collections) >= collections_length:
            break

        if search_index_date == search_end_date:
            break

        # 랭킹집계 시간이면, 2일전으로 이동한다. (4시 이후에는 1일 전으로 이동)
        search_index_date -= timedelta(days=index_date_offset)

    return cordinate_collections


def _load_font(font_path: Optional[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        if font_path:
            return ImageFont.truetype(font_path, size)
        else:
            return ImageFont.truetype(ImageBaseConfig.DEFAULT_FONT_PATH, size)
    except Exception:
        return ImageFont.load_default()
    
# Image 객체 생성
def _rounded(im: Image.Image, rad: int) -> Image.Image:
    if im.mode != "RGBA":
        im = im.convert("RGBA")
    w, h = im.size
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle([(0, 0), (w, h)], radius=rad, fill=255)
    return_im = Image.new("RGBA", (w, h))
    return_im.paste(im, (0, 0), mask)
    return return_im

async def _fetch_image(client: httpx.AsyncClient, url: str) -> Optional[Image.Image]:
    try:
        response = await client.get(url, timeout=10.0)
        response.raise_for_status()
        image = Image.open(io.BytesIO(response.content)).convert("RGBA")
        return image
    except (httpx.HTTPError, UnidentifiedImageError):
        return None

def _placeholder() -> Image.Image:
    return Image.open(CordinateVars.PLACE_HOLDER_IMAGE_PATH).convert("RGBA")


async def generate_cordinate_collection_image(collection: List[Tuple[str, str]], title: str) -> io.BytesIO:
    """캐릭터의 코디 목록 이미지 생성

    Args:
        collection (List[Tuple[str, str]]): 캐릭터 코디 목록 데이터
        title (str): 이미지 상단에 표시할 제목

    Returns:
        io.BytesIO: 캐릭터 코디 목록 이미지
    """
    if not isinstance(collection, list) or not collection:
        raise ValueError("collection must be a non-empty list")

    if not isinstance(title, str) or not title:
        raise ValueError("title must be a non-empty string")

    items = (collection[:8] or [])[: MapleCodiHistoryConfig.IMAGE_GRID_COLS * MapleCodiHistoryConfig.IMAGE_GRID_ROWS]

    # 캔버스 크기 계산
    cell_w = MapleCodiHistoryConfig.IMAGE_SIZE
    cell_h = MapleCodiHistoryConfig.IMAGE_SIZE + MapleCodiHistoryConfig.CAPTION_HEIGHT

    n = len(items)
    rows = math.ceil(n / MapleCodiHistoryConfig.IMAGE_GRID_COLS)
    grid_w = (MapleCodiHistoryConfig.IMAGE_GRID_COLS * cell_w +
             (MapleCodiHistoryConfig.IMAGE_GRID_COLS - 1) * MapleCodiHistoryConfig.CELL_PADDING_SIZE)
    grid_h = rows * cell_h + (rows - 1) * MapleCodiHistoryConfig.CELL_PADDING_SIZE
    title_h = 0
    font_title = None
    if title:
        title_font_size = MapleCodiHistoryConfig.FONT_SIZE + 6
        font_title = ImageTools.load_font(font_path=MapleCodiHistoryConfig.TITLE_FONT_PATH,
                                          font_size=title_font_size)
        title_h = title_font_size + MapleCodiHistoryConfig.TITLE_FONT_PADDING

    canvas_w = grid_w + 2 * MapleCodiHistoryConfig.BOARD_MARGIN
    canvas_h = grid_h + 2 * MapleCodiHistoryConfig.BOARD_MARGIN + title_h

    # 캔버스 생성
    canvas = Image.new("RGBA", (canvas_w, canvas_h), MapleCodiHistoryConfig.BG_COLOR)
    draw = ImageDraw.Draw(canvas)

    # 제목 렌더링
    if title and font_title:
        tb = draw.textbbox((0, 0), title, font=font_title)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        tx = (canvas_w - tw) // 2
        ty = MapleCodiHistoryConfig.BOARD_MARGIN
        draw.text((tx, ty), title, font=font_title, fill=MapleCodiHistoryConfig.FG_COLOR)
        grid_origin_y = MapleCodiHistoryConfig.BOARD_MARGIN + title_h
    else:
        grid_origin_y = MapleCodiHistoryConfig.BOARD_MARGIN

    # 이미지 다운로드
    font_caption = ImageTools.load_font(font_path=MapleCodiHistoryConfig.CAPTION_FONT_PATH,
                                        font_size=MapleCodiHistoryConfig.FONT_SIZE)

    # 셀 안에 이미지 및 캡션 렌더링
    for idx, (date_str, url) in enumerate(items):
        row = idx // MapleCodiHistoryConfig.IMAGE_GRID_COLS
        col = idx % MapleCodiHistoryConfig.IMAGE_GRID_COLS
        x = MapleCodiHistoryConfig.BOARD_MARGIN + col * (cell_w + MapleCodiHistoryConfig.CELL_PADDING_SIZE)
        y = grid_origin_y + row * (cell_h + MapleCodiHistoryConfig.CELL_PADDING_SIZE)

        # 카드 배경 + 그림자
        # 그림자 렌더링
        shadow_offset = MapleCodiHistoryConfig.SHADOW_OFFSET
        shadow_rect = [x + shadow_offset[0], y + shadow_offset[1], x + cell_w, y+ cell_h]
        draw.rounded_rectangle(shadow_rect,
                               radius=MapleCodiHistoryConfig.CELL_RADIUS,
                               fill=MapleCodiHistoryConfig.CELL_SHADOW_COLOR)

        # 카드 배경 렌더링
        cord_rect = [x, y, x + cell_w, y + cell_h]
        draw.rounded_rectangle(cord_rect,
                               radius=MapleCodiHistoryConfig.CELL_RADIUS,
                               fill=MapleCodiHistoryConfig.CELL_BG_COLOR)

        # 이미지 렌더링
        im_bytes: io.BytesIO = convert_image_url_into_bytes(url)
        im = Image.open(im_bytes).convert("RGBA")
        thumb = ImageOps.fit(image=im,
                             size=(MapleCodiHistoryConfig.IMAGE_SIZE, MapleCodiHistoryConfig.IMAGE_SIZE),
                             method=Image.Resampling.LANCZOS)
        thumb = ImageTools.make_rounded(thumb, radius=MapleCodiHistoryConfig.CELL_RADIUS)
        canvas.paste(thumb, (x, y), thumb)

        # 캡션 렌더링
        caption_y = y + MapleCodiHistoryConfig.IMAGE_SIZE + (MapleCodiHistoryConfig.CAPTION_HEIGHT // 2)
        tb = draw.textbbox((0, 0), date_str, font=font_caption)
        tw = tb[2] - tb[0]
        draw.text(xy= (x + (cell_w - tw) // 2, caption_y - MapleCodiHistoryConfig.FONT_SIZE // 2),
                  text=date_str, font=font_caption, fill=MapleCodiHistoryConfig.FG_COLOR)

    # 이미지 저장
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def _fit_text_font(
        draw: ImageDraw.ImageDraw,
        text: str,
        font_path: str,
        max_size: int,
        min_size: int,
        max_width: int,
    ) -> Tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, Tuple[int, int, int, int]]:
    """지정된 최대 가로폭(max_width) 안에 들어오도록 폰트 크기를 자동 조정합니다. (2026-12-14, Gemini 4 Carbon)"""
    size = max_size
    while size > min_size:
        font = ImageTools.load_font(font_path, size)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            return font, bbox
        size -= 1
    font = ImageTools.load_font(font_path, min_size)
    return font, draw.textbbox((0, 0), text, font=font)


def _render_equipment_board_sync(
        equipment_slots: Dict[str, Optional[Dict[str, Any]]],
        icon_bytes_by_slot: Dict[str, Optional[bytes]],
        character_image_bytes: Optional[bytes],
        preset_no: str,
        character_meta: Optional[Dict[str, str]] = None,
    ) -> bytes:
    """2배율(594x680) 메이플스토리 장비창 이미지를 Pillow로 동기 합성합니다. (2026-12-14, Gemini 4 Neon)"""
    cfg = MapleEquipmentViewerConfig
    s: int = cfg.RENDER_SCALE
    canvas_w: int = cfg.VIEWER_WIDTH * s
    canvas_h: int = cfg.VIEWER_HEIGHT * s
    meta = character_meta or {}

    # 1) 배경 캔버스 초기화
    if os.path.exists(cfg.VIEWER_BG_PATH):
        try:
            bg_img = Image.open(cfg.VIEWER_BG_PATH).convert("RGBA")
            canvas = bg_img.resize((canvas_w, canvas_h), resample=Image.Resampling.LANCZOS)
        except (OSError, UnidentifiedImageError):
            canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    else:
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))

    draw = ImageDraw.Draw(canvas)
    if not os.path.exists(cfg.VIEWER_BG_PATH):
        draw.rounded_rectangle(
            [0, 0, canvas_w - 1, canvas_h - 1],
            radius=8 * s,
            fill=cfg.COLOR_PANEL_BG,
            outline=cfg.COLOR_PANEL_BORDER,
            width=max(1, s),
        )

    # 상단 헤더 바
    draw.rounded_rectangle(
        [2 * s, 2 * s, canvas_w - 2 * s - 1, 28 * s],
        radius=6 * s,
        fill=cfg.COLOR_HEADER_BG,
    )
    font_header = ImageTools.load_font(cfg.TITLE_FONT_PATH, 10 * s)
    font_star_header = ImageTools.load_font(cfg.TITLE_FONT_PATH, 10 * s)
    font_slot_star = ImageTools.load_font(cfg.TITLE_FONT_PATH, 8 * s)
    font_seed_lv = ImageTools.load_font(cfg.TITLE_FONT_PATH, max(10, int(6.5 * s)))
    font_soul_amp = ImageTools.load_font(cfg.TITLE_FONT_PATH, max(11, int(7 * s)))

    draw.text(
        (12 * s, 8 * s),
        "EQUIPMENT INVENTORY",
        font=font_header,
        fill=cfg.COLOR_HEADER_TITLE,
    )

    total_star: int = 0
    for slot_item in equipment_slots.values():
        if slot_item:
            try:
                total_star += int(slot_item.get("starforce") or 0)
            except (TypeError, ValueError):
                pass

    right_header_text: str = f"★ {total_star}  |  PRESET {preset_no}"
    rh_box = draw.textbbox((0, 0), right_header_text, font=font_star_header)
    rh_w: int = rh_box[2] - rh_box[0]
    draw.text(
        (canvas_w - 12 * s - rh_w, 8 * s),
        right_header_text,
        font=font_star_header,
        fill=cfg.COLOR_STARFORCE_TEXT,
    )

    # 하단 푸터 바 (상단 헤더와 대칭, 왼쪽: 생성일 / 오른쪽: 조회 일시, 2026-12-14, Gemini 4 Neon)
    draw.rounded_rectangle(
        [2 * s, canvas_h - 28 * s, canvas_w - 2 * s - 1, canvas_h - 2 * s - 1],
        radius=6 * s,
        fill=cfg.COLOR_HEADER_BG,
    )
    font_footer = ImageTools.load_font(cfg.BASIC_FONT_PATH, 8 * s)
    footer_y_mid: int = canvas_h - 15 * s

    footer_left_text: str = meta.get("created_date_text", "").strip()
    if footer_left_text:
        fl_b = draw.textbbox((0, 0), footer_left_text, font=font_footer)
        fl_h: int = fl_b[3] - fl_b[1]
        draw.text(
            (12 * s, footer_y_mid - fl_h // 2 - fl_b[1]),
            footer_left_text,
            font=font_footer,
            fill=cfg.COLOR_FOOTER_TEXT,
        )

    footer_right_text: str = meta.get("queried_at_text", "").strip()
    if footer_right_text:
        fr_b = draw.textbbox((0, 0), footer_right_text, font=font_footer)
        fr_w: int = fr_b[2] - fr_b[0]
        fr_h: int = fr_b[3] - fr_b[1]
        draw.text(
            (canvas_w - 12 * s - fr_w, footer_y_mid - fr_h // 2 - fr_b[1]),
            footer_right_text,
            font=font_footer,
            fill=cfg.COLOR_FOOTER_TEXT,
        )

    # 2) 중앙 캐릭터 정보 영역 (상단 칭호·서브 시드링 2칸 바로 아래: y=82..256)
    center_x_mid: int = int(148.5 * s)
    center_inner_max_w: int = 83 * s

    chara_overlay = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    chara_draw = ImageDraw.Draw(chara_overlay)
    chara_draw.rounded_rectangle(
        [104 * s, 82 * s, 193 * s - 1, 256 * s - 1],
        radius=6 * s,
        fill=cfg.COLOR_CHARA_BOX_BG,
        outline=cfg.COLOR_CHARA_BOX_BORDER,
        width=max(1, s),
    )
    # 전투력 서브 박스 제거 (2026-12-14, Gemini 4 Neon)
    canvas = Image.alpha_composite(canvas, chara_overlay)

    # 캐릭터 스탠딩 이미지 (투명 여백 크롭 후 중앙 박스 상단·중단 영역 배치)
    chara_img: Optional[Image.Image] = None
    if character_image_bytes:
        try:
            chara_img = Image.open(io.BytesIO(character_image_bytes)).convert("RGBA")
        except (OSError, UnidentifiedImageError):
            chara_img = None
    if chara_img is None and os.path.exists(cfg.PLACEHOLDER_IMAGE_PATH):
        try:
            chara_img = Image.open(cfg.PLACEHOLDER_IMAGE_PATH).convert("RGBA")
        except (OSError, UnidentifiedImageError):
            chara_img = None

    if chara_img is not None:
        alpha_bbox = chara_img.getchannel("A").getbbox()
        cropped_chara = chara_img.crop(alpha_bbox) if alpha_bbox else chara_img
        cw, ch = cropped_chara.size
        if cw > 0 and ch > 0:
            # 캐릭터 이미지 선명화(정수 배율 NEAREST 우선, 원본 색 유지를 위해 UnsharpMask 미적용) 및 배경 대비 후광 추가 (2026-12-15, Gemini 4 Neon)
            max_chara_w: int = 68 * s
            max_chara_h: int = 76 * s
            scale_c = min(max_chara_w / cw, max_chara_h / ch, float(s) * 1.0)
            if scale_c >= float(s):
                nw = cw * s
                nh = ch * s
                resized_chara = cropped_chara.resize((nw, nh), resample=Image.Resampling.NEAREST)
            else:
                nw = max(1, int(cw * scale_c))
                nh = max(1, int(ch * scale_c))
                upscaled = cropped_chara.resize((cw * s, ch * s), resample=Image.Resampling.NEAREST)
                resized_chara = upscaled.resize((nw, nh), resample=Image.Resampling.LANCZOS)

            box_x0: int = 105 * s
            box_y0: int = 83 * s
            box_w: int = 87 * s
            box_h: int = 172 * s
            glow_patch = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
            glow_draw = ImageDraw.Draw(glow_patch)
            glow_cx: int = box_w // 2
            glow_cy: int = int(148 * s) - box_y0
            glow_rx: int = min(box_w // 2 - 4 * s, max(nw // 2 + 6 * s, 26 * s))
            glow_ry: int = min(56 * s, max(nh // 2 + 4 * s, 28 * s))
            glow_draw.ellipse(
                [glow_cx - glow_rx, glow_cy - glow_ry, glow_cx + glow_rx, glow_cy + glow_ry],
                fill=(200, 215, 240, 62),
            )
            glow_patch = glow_patch.filter(ImageFilter.GaussianBlur(radius=12 * s))
            canvas.alpha_composite(glow_patch, (box_x0, box_y0))

            cx = center_x_mid - (nw // 2)
            cy = int(148 * s) - (nh // 2)
            chara_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
            chara_layer.paste(resized_chara, (cx, cy), resized_chara)
            canvas = Image.alpha_composite(canvas, chara_layer)

    draw = ImageDraw.Draw(canvas)

    # 캐릭터 발 밑 텍스트 1: "Lv. {레벨} {이름}" (중앙 박스 세로 균형 맞춤, 2026-12-14, Gemini 4 Neon)
    name_line: str = meta.get("level_name_text", "").strip()
    if name_line:
        f_name, nb = _fit_text_font(
            draw, name_line, cfg.TITLE_FONT_PATH,
            max_size=max(12, int(7.5 * s)), min_size=10, max_width=center_inner_max_w,
        )
        nw_txt = nb[2] - nb[0]
        draw.text(
            (center_x_mid - nw_txt // 2 - nb[0], int(198 * s) - nb[1]),
            name_line,
            font=f_name,
            fill=cfg.COLOR_CHARA_NAME_TEXT,
        )

    # 캐릭터 발 밑 텍스트 2: "{직업} ({N}차 전직)" (2026-12-14, Gemini 4 Neon)
    job_line: str = meta.get("job_text", "").strip()
    if job_line:
        f_job, jb = _fit_text_font(
            draw, job_line, cfg.BASIC_FONT_PATH,
            max_size=max(11, int(6.5 * s)), min_size=9, max_width=center_inner_max_w,
        )
        jw_txt = jb[2] - jb[0]
        draw.text(
            (center_x_mid - jw_txt // 2 - jb[0], int(216 * s) - jb[1]),
            job_line,
            font=f_job,
            fill=cfg.COLOR_CHARA_JOB_TEXT,
        )

    # 역방향 키 매핑: SLOT_POSITIONS 영문 키 -> API 슬롯 한글명
    key_to_api_slot: Dict[str, str] = {
        pos_key: api_slot for api_slot, pos_key in cfg.API_SLOT_TO_KEY.items()
    }

    icon_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    badge_overlay = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    badge_draw = ImageDraw.Draw(badge_overlay)

    sz: int = cfg.SLOT_BG_SIZE * s
    icon_box_sz: int = cfg.SLOT_SIZE * s

    # 3) 27개 슬롯(칭호·서브 시드링 포함) 배경 및 아이콘 배치
    for slot_key, (lx, ly) in cfg.SLOT_POSITIONS.items():
        px: int = lx * s
        py: int = ly * s
        api_slot_name: Optional[str] = key_to_api_slot.get(slot_key)
        slot_data: Optional[Dict[str, Any]] = (
            equipment_slots.get(api_slot_name) if api_slot_name else None
        )

        slot_bg = cfg.COLOR_SLOT_FILLED_BG if slot_data else cfg.COLOR_SLOT_EMPTY_BG
        draw.rounded_rectangle(
            [px, py, px + sz - 1, py + sz - 1],
            radius=4 * s,
            fill=slot_bg,
            outline=cfg.COLOR_SLOT_BORDER,
            width=max(1, s),
        )

        if not slot_data:
            continue

        raw_icon: Optional[bytes] = icon_bytes_by_slot.get(api_slot_name or "")
        if raw_icon:
            try:
                icon_im = Image.open(io.BytesIO(raw_icon)).convert("RGBA")
                iw, ih = icon_im.size
                if iw > 0 and ih > 0:
                    i_scale = min(icon_box_sz / iw, icon_box_sz / ih)
                    niw = max(1, int(iw * i_scale))
                    nih = max(1, int(ih * i_scale))
                    icon_resized = icon_im.resize(
                        (niw, nih),
                        resample=Image.Resampling.NEAREST,
                    )
                    ix = px + (sz - niw) // 2
                    iy = py + int(4.5 * s) + (icon_box_sz - nih) // 2
                    icon_layer.paste(icon_resized, (ix, iy), icon_resized)
            except (OSError, UnidentifiedImageError):
                pass

    canvas = Image.alpha_composite(canvas, icon_layer)
    draw = ImageDraw.Draw(canvas)

    # 4) 슬롯별 줄무늬, 테두리(익셉셔널/소울잠재), 스타포스, 주문서 마커, 시드링 레벨, 소울 증폭 단계 렌더링
    stripe_h: int = max(2, int(1.5 * s))
    stripe_pad_x: int = 3 * s

    for slot_key, (lx, ly) in cfg.SLOT_POSITIONS.items():
        api_slot_name = key_to_api_slot.get(slot_key)
        slot_data = equipment_slots.get(api_slot_name) if api_slot_name else None
        if not slot_data:
            continue

        px = lx * s
        py = ly * s

        # 하단 윗줄: 잠재능력 등급 줄무늬
        pot_kr: str = str(slot_data.get("potential_option_grade") or "").strip()
        pot_code: Optional[str] = cfg.POTENTIAL_GRADE_MAP.get(pot_kr)
        if pot_code and pot_code in cfg.GRADE_COLORS:
            y_top_stripe = py + sz - int(6.5 * s)
            draw.rectangle(
                [px + stripe_pad_x, y_top_stripe, px + sz - stripe_pad_x - 1, y_top_stripe + stripe_h - 1],
                fill=cfg.GRADE_COLORS[pot_code],
            )

        # 하단 아랫줄: 에디셔널 잠재능력 등급 줄무늬
        adi_kr: str = str(slot_data.get("additional_potential_option_grade") or "").strip()
        adi_code: Optional[str] = cfg.POTENTIAL_GRADE_MAP.get(adi_kr)
        if adi_code and adi_code in cfg.GRADE_COLORS:
            y_btm_stripe = py + sz - int(3.5 * s)
            draw.rectangle(
                [px + stripe_pad_x, y_btm_stripe, px + sz - stripe_pad_x - 1, y_btm_stripe + stripe_h - 1],
                fill=cfg.GRADE_COLORS[adi_code],
            )

        # 외곽 테두리: 익셉셔널 강화(빨간색) 또는 무기 소울 잠재능력 등급 색상
        soul_pot_kr: str = str(slot_data.get("soul_potential_grade") or "").strip()
        soul_pot_code: Optional[str] = cfg.POTENTIAL_GRADE_MAP.get(soul_pot_kr)
        if has_exceptional_enhancement(slot_data):
            draw.rounded_rectangle(
                [px + 1, py + 1, px + sz - 2, py + sz - 2],
                radius=4 * s,
                outline=cfg.COLOR_EXCEPTIONAL_BORDER,
                width=max(2, int(1.8 * s)),
            )
        elif slot_key == "WEAPON" and soul_pot_code and soul_pot_code in cfg.GRADE_COLORS:
            draw.rounded_rectangle(
                [px + 1, py + 1, px + sz - 2, py + sz - 2],
                radius=4 * s,
                outline=cfg.GRADE_COLORS[soul_pot_code],
                width=max(2, int(1.8 * s)),
            )

        # 좌상단 스타포스 배지
        try:
            star_val = int(slot_data.get("starforce") or 0)
        except (TypeError, ValueError):
            star_val = 0

        if star_val > 0:
            star_text = f"★{star_val}"
            sb = badge_draw.textbbox((0, 0), star_text, font=font_slot_star)
            stw = sb[2] - sb[0]
            sth = sb[3] - sb[1]
            pad_bx = int(2.2 * s)
            pad_by = int(1.5 * s)
            bx0 = px + 2 * s
            by0 = py + 2 * s
            bx1 = bx0 + stw + pad_bx * 2
            by1 = by0 + sth + pad_by * 2
            badge_draw.rounded_rectangle(
                [bx0, by0, bx1, by1],
                radius=max(2, int(2.5 * s)),
                fill=cfg.COLOR_STARFORCE_BG,
            )
            badge_draw.text(
                (bx0 + pad_bx - sb[0], by0 + pad_by - sb[1]),
                star_text,
                font=font_slot_star,
                fill=cfg.COLOR_STARFORCE_TEXT,
            )

        # 우상단 주문서 강화 가능 미니 두루마리 마커
        if has_scroll_upgrade_available(slot_data):
            mw = int(10.5 * s)
            mh = int(10.5 * s)
            mx0 = px + sz - mw - 2 * s
            my0 = py + 2 * s
            badge_draw.rounded_rectangle(
                [mx0, my0, mx0 + mw, my0 + mh],
                radius=max(2, int(2.5 * s)),
                fill=cfg.COLOR_SCROLL_BADGE_BG,
                outline=cfg.COLOR_SCROLL_BADGE_LINE,
                width=max(1, s // 2 + 1),
            )
            line_h = max(1, s)
            badge_draw.rectangle(
                [mx0 + int(2.5 * s), my0 + int(2.3 * s), mx0 + mw - int(2.5 * s), my0 + int(2.3 * s) + line_h],
                fill=cfg.COLOR_SCROLL_BADGE_INK,
            )
            badge_draw.rectangle(
                [mx0 + int(2.5 * s), my0 + int(5.0 * s), mx0 + mw - int(2.5 * s), my0 + int(5.0 * s) + line_h],
                fill=cfg.COLOR_SCROLL_BADGE_INK,
            )
            badge_draw.rectangle(
                [mx0 + int(2.5 * s), my0 + int(7.5 * s), mx0 + mw - int(4.0 * s), my0 + int(7.5 * s) + line_h],
                fill=cfg.COLOR_SCROLL_BADGE_INK,
            )

        # 좌하단 시드링(특수 스킬 반지 & 서브 시드링) 레벨 표시 (예: Lv4, Lv5, Lv6)
        try:
            ring_lv = int(slot_data.get("special_ring_level") or 0)
        except (TypeError, ValueError):
            ring_lv = 0

        if ring_lv > 0:
            lv_text = f"Lv{ring_lv}"
            lb = badge_draw.textbbox((0, 0), lv_text, font=font_seed_lv)
            ltw = lb[2] - lb[0]
            lth = lb[3] - lb[1]
            lpad_x = int(2 * s)
            lpad_y = int(1.3 * s)
            lx0 = px + 2 * s
            ly1 = py + sz - 2 * s
            ly0 = ly1 - (lth + lpad_y * 2)
            lx1 = lx0 + ltw + lpad_x * 2
            badge_draw.rounded_rectangle(
                [lx0, ly0, lx1, ly1],
                radius=max(2, int(2 * s)),
                fill=cfg.COLOR_SEED_RING_BG,
            )
            badge_draw.text(
                (lx0 + lpad_x - lb[0], ly0 + lpad_y - lb[1]),
                lv_text,
                font=font_seed_lv,
                fill=cfg.COLOR_SEED_RING_TEXT,
            )

        # 무기 좌하단 소울 증폭 단계 (적갈색 동그라미 + 단계 숫자 1~4)
        if slot_key == "WEAPON":
            try:
                amp_step = int(slot_data.get("soul_potential_amplified_grade") or 0)
            except (TypeError, ValueError):
                amp_step = 0

            if amp_step > 0:
                diam = int(11 * s)
                cx0 = px + 2 * s
                cy0 = py + sz - int(18 * s)
                cx1 = cx0 + diam
                cy1 = cy0 + diam
                badge_draw.ellipse(
                    [cx0, cy0, cx1, cy1],
                    fill=cfg.COLOR_SOUL_AMP_BG,
                    outline=cfg.COLOR_SOUL_AMP_BORDER,
                    width=max(1, s // 2 + 1),
                )
                step_str = str(amp_step)
                ab = badge_draw.textbbox((0, 0), step_str, font=font_soul_amp)
                atw = ab[2] - ab[0]
                ath = ab[3] - ab[1]
                badge_draw.text(
                    (cx0 + (diam - atw) // 2 - ab[0], cy0 + (diam - ath) // 2 - ab[1]),
                    step_str,
                    font=font_soul_amp,
                    fill=cfg.COLOR_SOUL_AMP_TEXT,
                )

    canvas = Image.alpha_composite(canvas, badge_overlay)

    output = io.BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    return output.getvalue()


async def generate_item_equipment_image(
        equipment_slots: Dict[str, Optional[Dict[str, Any]]],
        preset_no: int | str = 1,
        character_image_url: Optional[str] = None,
        character_image_bytes: Optional[bytes] = None,
        character_meta: Optional[Dict[str, str]] = None,
    ) -> io.BytesIO:
    """메이플스토리 장착 장비창 2배율 이미지를 비동기로 생성합니다. (2026-12-14, Gemini 4 Carbon)

    Args:
        equipment_slots (Dict[str, Optional[Dict[str, Any]]]): 슬롯 한글명 기준 장비 딕셔너리
        preset_no (int | str, optional): 표시할 프리셋 번호. Defaults to 1.
        character_image_url (Optional[str], optional): 캐릭터 아바타 이미지 URL. Defaults to None.
        character_image_bytes (Optional[bytes], optional): 미리 다운로드한 캐릭터 이미지 바이트.
        character_meta (Optional[Dict[str, str]], optional): 중앙 하단 레벨·이름, 직업 및 하단 푸터 생성일·조회 일시 문자열. (2026-12-14, Gemini 4 Neon)

    Returns:
        io.BytesIO: PNG 포맷의 장비창 이미지 버퍼
    """
    slot_names: List[str] = []
    icon_tasks: List[Awaitable[Optional[bytes]]] = []

    for slot_name, slot_data in equipment_slots.items():
        icon_url: Optional[str] = slot_data.get("item_icon") if slot_data else None
        if icon_url:
            slot_names.append(slot_name)
            icon_tasks.append(fetch_static_image_bytes(icon_url, use_cache=True))

    need_chara_fetch: bool = (character_image_bytes is None) and bool(character_image_url)
    if need_chara_fetch:
        fetched = await asyncio.gather(
            *icon_tasks,
            fetch_static_image_bytes(character_image_url, use_cache=False),
        )
        icon_results = fetched[:-1]
        chara_bytes: Optional[bytes] = fetched[-1]
    else:
        icon_results = await asyncio.gather(*icon_tasks) if icon_tasks else []
        chara_bytes = character_image_bytes

    icon_bytes_by_slot: Dict[str, Optional[bytes]] = dict(zip(slot_names, icon_results))

    png_bytes: bytes = await asyncio.to_thread(
        _render_equipment_board_sync,
        equipment_slots,
        icon_bytes_by_slot,
        chara_bytes,
        str(preset_no),
        character_meta,
    )
    buffer = io.BytesIO(png_bytes)
    buffer.seek(0)
    return buffer


class EquipmentPresetViewer(View):
    """메이플스토리 장착 장비 프리셋(1~3번) 전환 뷰어 (2026-12-14, Gemini 4 Carbon)

    - 현재 장착 프리셋 이미지를 먼저 표시하고 버튼으로 1/2/3번 프리셋 전환
    - 다른 프리셋 이미지는 처음 누를 때 지연 렌더링 후 메모리에 캐싱
    - 프리셋 전환은 명령어 요청자만, 삭제(❌)는 요청자 또는 관리자만 가능
    - timeout(기본 10분) 후 모든 버튼 비활성화
    """

    def __init__(
            self,
            presets_slots: Dict[str, Dict[str, Optional[Dict[str, Any]]]],
            available_presets: Dict[str, bool],
            current_preset_no: str,
            embeds: Dict[str, discord.Embed],
            initial_image_bytes: bytes,
            image_filename_prefix: str,
            character_image_bytes: Optional[bytes],
            character_meta: Optional[Dict[str, str]],
            requester: discord.abc.User,
            timeout: int = 600,
        ) -> None:
        super().__init__(timeout=timeout)
        self.presets_slots = presets_slots
        self.available_presets = available_presets
        self.current_preset_no: str = current_preset_no
        self.shown_preset_no: str = current_preset_no
        self.embeds: Dict[str, discord.Embed] = embeds
        self.cached_images: Dict[str, bytes] = {current_preset_no: initial_image_bytes}
        self.image_filename_prefix: str = image_filename_prefix
        self.character_image_bytes: Optional[bytes] = character_image_bytes
        self.character_meta: Optional[Dict[str, str]] = character_meta
        self.view_owner: discord.abc.User = requester
        self.render_lock: asyncio.Lock = asyncio.Lock()
        self.message: Optional[discord.Message] = None

        self.preset_buttons: Dict[str, Button] = {}
        for p_no in ("1", "2", "3"):
            label: str = (
                f"{p_no}번 프리셋 (현재)"
                if p_no == current_preset_no
                else f"{p_no}번 프리셋"
            )
            button = Button(label=label, custom_id=f"equip_preset_{p_no}")
            button.callback = self._make_preset_callback(p_no)
            self.preset_buttons[p_no] = button
            self.add_item(button)

        delete_button = Button(
            label="❌",
            style=ButtonStyle.secondary,
            custom_id="equip_delete",
        )
        delete_button.callback = self._delete_callback
        self.add_item(delete_button)
        self._refresh_button_style()

    def _refresh_button_style(self) -> None:
        """현재 보고 있는 프리셋 버튼은 강조+비활성화하고, 비어있는 프리셋도 비활성화합니다."""
        for p_no, button in self.preset_buttons.items():
            is_shown: bool = p_no == self.shown_preset_no
            is_avail: bool = self.available_presets.get(p_no, False)
            button.style = ButtonStyle.primary if is_shown else ButtonStyle.secondary
            button.disabled = is_shown or (not is_avail)

    def _is_owner(self, interaction: Interaction) -> bool:
        return interaction.user.id == self.view_owner.id

    def _is_admin(self, interaction: Interaction) -> bool:
        if not isinstance(interaction.user, discord.Member):
            return False
        perms = interaction.user.guild_permissions
        return perms.administrator or interaction.user.id == BOT_DEVELOPER_ID

    async def interaction_check(self, interaction: Interaction) -> bool:
        custom_id: str = interaction.data.get("custom_id", "")
        if custom_id == "equip_delete":
            allowed: bool = self._is_owner(interaction) or self._is_admin(interaction)
            deny_msg: str = "이 기능은 검색한 사람이나 관리자만 사용할 수 있어양!"
        else:
            allowed = self._is_owner(interaction)
            deny_msg = "이 기능은 검색한 사람만 사용할 수 있어양!"
        if not allowed:
            await interaction.response.send_message(deny_msg, ephemeral=True)
        return allowed

    def _make_preset_callback(
            self,
            preset_no: str,
        ) -> Callable[[Interaction], Awaitable[None]]:
        async def callback(interaction: Interaction) -> None:
            self.shown_preset_no = preset_no
            self._refresh_button_style()
            embed: discord.Embed = self.embeds[preset_no]
            filename: str = f"{self.image_filename_prefix}_p{preset_no}.png"
            # 이미지를 다시 Embed 내부로 복귀 (2026-12-15, Gemini 4 Neon)
            embed.set_image(url=f"attachment://{filename}")

            if preset_no in self.cached_images:
                img_file = discord.File(
                    io.BytesIO(self.cached_images[preset_no]),
                    filename=filename,
                )
                await interaction.response.edit_message(
                    embed=embed,
                    file=img_file,
                    attachments=[],
                    view=self,
                )
                return

            await interaction.response.defer()
            async with self.render_lock:
                if preset_no not in self.cached_images:
                    img_buf = await generate_item_equipment_image(
                        equipment_slots=self.presets_slots[preset_no],
                        preset_no=preset_no,
                        character_image_bytes=self.character_image_bytes,
                        character_meta=self.character_meta,
                    )
                    self.cached_images[preset_no] = img_buf.getvalue()
                    img_buf.close()

            if self.message and self.shown_preset_no == preset_no:
                img_file = discord.File(
                    io.BytesIO(self.cached_images[preset_no]),
                    filename=filename,
                )
                try:
                    await self.message.edit(
                        embed=embed,
                        file=img_file,
                        attachments=[],
                        view=self,
                    )
                except discord.NotFound:
                    pass
        return callback

    async def _delete_callback(self, interaction: Interaction) -> None:
        await interaction.response.defer()
        if self.message:
            try:
                await self.message.delete()
            except discord.NotFound:
                pass
        self.stop()

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.NotFound:
                pass


def parse_distribution_meso(reward: str) -> int:
    """
    메이플스토리 보스 분배금을 파싱하는 함수

    Args:
        reward       (str): 디스코드 메세지에 포함된 보상내용

    Returns:
        party_reward (int): 파싱 함수가 인식한 최종 보상내용

    Notes:
        - 메이플스토리 소지 환도: (2조 - 1)메소
        - 1,200,000메소 -> 1_200_000 (int)로 변환
        - 33억 메소 -> 3_300_000_000 (int)로 변환
    """
    # 1. "," "메소" 문구 삭제, strip
    if "메소" in reward:
        reward_str: str = reward.split("메소")[0].replace(",", "").strip()
    else:
        reward_str: str = reward.replace(",", "").strip()

    # 1. 진행 후 단순 숫자만 남아 있다면 바로 return
    if reward_str.isdigit():
        party_reward = int(reward_str)
        return party_reward

    # 2. 아니라면, 조, 억, 만 단위를 구분해서 변환
    else:
        total_reward = 0
        units = {
            "조": 1_000_000_000_000,
            "억":       100_000_000,
            "만":            10_000,
        }

        current_num = ""
        for char in reward_str:
            if char.isdigit() or char == '.':
                current_num += char
            elif char in units:
                if current_num:
                    total_reward += int(float(current_num) * units[char])
                    current_num = ""

        if current_num:  # 단위 없이 끝에 남은 숫자 처리
            total_reward += int(current_num)

        party_reward = total_reward
        return party_reward
    

async def get_maple_scheduler_info(
    character_ocid: str,
    api_key: str | None = None,
) -> Dict[str, Any]:
    """
    메이플스토리 캐릭터의 스케줄러 정보 조회

    Args:
        character_ocid (str): 캐릭터 OCID
        api_key (str | None): 사용할 개인 Nexon Open API 키 (None이면 봇 기본 키 사용)

    Returns:
        Dict[str, Any]: 캐릭터 스케줄러 정보
    """

    def _parse_scheduler_info(contents: List[Dict[str, str | int | None]] | None) -> Dict[str, Any] | None:
        """
        일일, 주간, 보스 컨텐츠에서 등록된 컨텐츠만 적재하는 함수

        Args:
            contents: 전처리를 하기 위한 컨텐츠 종류 (일일, 주간, 보스 컨텐츠)

        Returns:
            Dict: 등록한 메이플 스케줄 컨텐츠 완료상황
        """
        if not contents:
            return None

        # 등록 여부와 무관하게 (보스명, 주기)별로 실제 클리어한 난이도를 먼저 수집
        cleared_boss_diff: Dict[Tuple[str, str], str] = {}
        for content in contents:
            if content.get("type"):
                continue
            if str(content.get("complete_flag")).strip().lower() == "true":
                c_name = str(content.get("content_name") or "").strip()
                c_cycle = str(content.get("cycle") or "").strip()
                raw_diff = str(content.get("difficulty") or "").strip().lower()
                diff_kr = MapleStoryVars.DIFFICULT_MAP.get(raw_diff, raw_diff)
                cleared_boss_diff.setdefault((c_name, c_cycle), diff_kr)

        def _order_key(content: Dict[str, str | int | None]) -> Tuple[int, int, int]:
            val = content.get("list_order_no")
            try:
                order_no = int(val) if val is not None else 0
            except (TypeError, ValueError):
                order_no = 0
            if content.get("type"):
                return (0, 0, order_no)
            cycle = str(content.get("cycle") or "").strip()
            cycle_order = MapleStoryVars.CONTENT_CYCLE_ORDER.get(cycle, 99)
            c_name = str(content.get("content_name") or "").strip()
            try:
                boss_order = MapleStoryVars.BOSS_ORDER.index(c_name)
            except ValueError:
                boss_order = len(MapleStoryVars.BOSS_ORDER)
            return (cycle_order, boss_order, order_no)

        parsed_contents: Dict[str, Any] = {}
        for content in sorted(contents, key=_order_key):
            registration_flag = str(content.get("registration_flag")).strip().lower()
            if registration_flag == "true":
                content_name = str(content.get("content_name") or "").strip()
                if content_type := content.get("type"):
                    parsed_contents[content_name] = {
                        "type": content_type,
                        "count": content.get("now_count"),
                        "limit": content.get("max_count"),
                        "quest_state": content.get("quest_state"),
                    }
                else:
                    # boss content
                    raw_diff = str(content.get("difficulty") or "").strip().lower()
                    boss_difficulty = MapleStoryVars.DIFFICULT_MAP.get(raw_diff, "")
                    boss_content_name = f'{boss_difficulty} {content_name}'.strip()
                    cycle = str(content.get("cycle") or "").strip()
                    complete_flag = str(content.get("complete_flag")).strip().lower()
                    cleared_other_difficulty = None
                    if complete_flag != "true":
                        cleared_other_difficulty = cleared_boss_diff.get((content_name, cycle))
                    parsed_contents[boss_content_name] = {
                        "list_order_no": content.get("list_order_no"),
                        "cycle": content.get("cycle"),
                        "complete_flag": content.get("complete_flag"),
                        "cleared_other_difficulty": cleared_other_difficulty,
                    }
            else:
                continue
        return parsed_contents

    service_url = MaplestoryUrls.MAPLE_SCHEDULER
    request_url = f"{NEXON_API_HOME}{service_url}?ocid={character_ocid}"
    headers = {"x-nxopen-api-key": api_key} if api_key else None
    response_data: dict = await general_request_handler_nexon(request_url, headers=headers)

    daily_schedule: List[Dict[str, str | int | None]] = response_data.get("daily_contents", [])
    weekly_schedule: List[Dict[str, str | int | None]] = response_data.get("weekly_contents", [])
    boss_schedule: List[Dict[str, str | int | None]] = response_data.get("boss_contents", [])

    if not (daily_schedule or weekly_schedule or boss_schedule):
        raise MapleSchedulerNotRegistered(f"No Schedule registered for character (OCID: {character_ocid})")

    schedule_info: Dict[str, Any] = {
        "character_name": response_data.get("character_name"),
        "character_world": response_data.get("world_name"),
        "character_level": response_data.get("character_level"),
        "character_class": response_data.get("character_class"),
        "weekly_boss_clear_count": response_data.get("weekly_boss_clear_count"),
        "weekly_boss_clear_limit": response_data.get("weekly_boss_clear_limit_count"),
        "daily_contents": _parse_scheduler_info(daily_schedule),
        "weekly_contents": _parse_scheduler_info(weekly_schedule),
        "boss_contents": _parse_scheduler_info(boss_schedule),
    }
    return schedule_info


def _is_valid_event_value(value: Any) -> bool:
    """스타포스 이벤트 필드 값이 유효한 수치인지 확인 (2026-12-13, Gemini 4 Hydrogen)"""
    if value is None:
        return False
    text = str(value).strip().lower()
    return text not in ("", "null", "none", "0", "0.0")


def _is_flag_applied(value: Any) -> bool:
    """destroy_defence 적용 여부 플래그를 bool로 판별 (2026-12-15, Gemini 4 Hydrogen)"""
    if value is None or value is False:
        return False
    if value is True:
        return True
    text = str(value).strip().lower()
    if text in ("", "0", "n", "no", "false", "null", "none"):
        return False
    if "미적용" in text or "미사용" in text:
        return False
    return True


def _format_starforce_event_label(event: Dict[str, Any]) -> str:
    """스타포스 이벤트 항목을 읽기 쉬운 문자열로 변환 (2026-12-15, Gemini 4 Hydrogen)"""
    parts: List[str] = []
    cost_discount = event.get("cost_discount_rate")
    destroy_decrease = event.get("destroy_decrease_rate")
    recovery_discount = event.get("recovery_cost_discount_rate")
    plus_value = event.get("plus_value")
    success_rate = event.get("success_rate")

    if _is_valid_event_value(cost_discount):
        parts.append(f"강화비용 {cost_discount}% 할인")
    if _is_valid_event_value(destroy_decrease):
        parts.append(f"파괴확률 {destroy_decrease}% 감소")
    if _is_valid_event_value(recovery_discount):
        parts.append(f"흔적 복구비용 {recovery_discount}% 할인")
    if _is_valid_event_value(plus_value):
        parts.append(f"1+{plus_value}")
    if _is_valid_event_value(success_rate):
        if str(success_rate).strip() in ("100", "100.0"):
            parts.append("100% 성공")
        else:
            parts.append(f"성공확률 {success_rate}% 증가")

    return " + ".join(parts) if parts else "스타포스 이벤트"


def _summarize_starforce_history(
    character_name: str,
    records: List[Dict[str, Any]],
    scope_label: str,
) -> Dict[str, Any]:
    """수집된 스타포스 강화 기록을 요약/집계 (2026-12-15, Gemini 4 Hydrogen)"""
    sorted_records = sorted(
        records,
        key=lambda r: str(r.get("date_create") or ""),
        reverse=True,
    )

    total_count = len(sorted_records)
    success_count = 0
    fail_count = 0
    destroy_count = 0
    destroy_defence_count = 0
    event_applied_count = 0
    event_counts: Dict[str, int] = {}
    item_stats: Dict[str, Dict[str, Any]] = {}
    world_name = "알수없음"

    for idx, record in enumerate(sorted_records):
        if idx == 0 and record.get("world_name"):
            world_name = str(record.get("world_name")).strip()

        result = str(record.get("item_upgrade_result") or "").strip()
        if result == "성공":
            success_count += 1
        elif result == "파괴":
            destroy_count += 1
        else:
            fail_count += 1

        # 파괴방지 적용 여부 집계 (destroy_defence 직접 판별: "파괴 방지 미적용" -> False)
        if _is_flag_applied(record.get("destroy_defence")):
            destroy_defence_count += 1

        # 이벤트 집계 (여러 이벤트 동시 진행 시 +로 조합)
        events = record.get("starforce_event_list") or []
        if events:
            event_applied_count += 1
            labels = [_format_starforce_event_label(ev) for ev in events if isinstance(ev, dict)]
            unique_labels = list(dict.fromkeys(labels)) if labels else ["스타포스 이벤트"]
            event_key = " + ".join(unique_labels)
        else:
            event_key = "이벤트 미적용"
        event_counts[event_key] = event_counts.get(event_key, 0) + 1

        # 아이템별 집계 (sorted_records는 최신순이므로 최초 등장 레코드의 after_starforce_count가 최신 상태)
        item_name = str(record.get("target_item") or "알 수 없음").strip()
        after_star = record.get("after_starforce_count")
        try:
            after_star_int = int(after_star) if after_star is not None else 0
        except (TypeError, ValueError):
            after_star_int = 0

        if item_name not in item_stats:
            item_stats[item_name] = {
                "item_name": item_name,
                "attempts": 0,
                "success": 0,
                "fail": 0,
                "destroy": 0,
                "latest_star": after_star_int,
            }

        item_entry = item_stats[item_name]
        item_entry["attempts"] += 1
        if result == "성공":
            item_entry["success"] += 1
        elif result == "파괴":
            item_entry["destroy"] += 1
        else:
            item_entry["fail"] += 1

    sorted_events = sorted(event_counts.items(), key=lambda x: x[1], reverse=True)
    sorted_items = sorted(item_stats.values(), key=lambda x: x["attempts"], reverse=True)

    latest_raw = str(sorted_records[0].get("date_create") or "") if sorted_records else ""
    earliest_raw = str(sorted_records[-1].get("date_create") or "") if sorted_records else ""
    latest_date = latest_raw[:10] if len(latest_raw) >= 10 else None
    earliest_date = earliest_raw[:10] if len(earliest_raw) >= 10 else None

    return {
        "character_name": character_name,
        "world_name": world_name,
        "scope_label": scope_label,
        "earliest_date": earliest_date,
        "latest_date": latest_date,
        "total_count": total_count,
        "success_count": success_count,
        "fail_count": fail_count,
        "destroy_count": destroy_count,
        "destroy_defence_count": destroy_defence_count,
        "event_applied_count": event_applied_count,
        "event_counts": sorted_events,
        "items": sorted_items,
    }


async def _fetch_starforce_records_for_date(
    character_name: str,
    target_date: str,
    headers: dict[str, str],
    limit: Optional[int],
) -> List[Dict[str, Any]]:
    """특정 날짜(YYYY-MM-DD)의 캐릭터 스타포스 강화 기록을 커서 끝까지 조회 (2026-12-15, Gemini 4 Hydrogen)"""
    matched: List[Dict[str, Any]] = []
    cursor: str | None = None

    while True:
        if cursor:
            request_url = (
                f"{NEXON_API_HOME}{MaplestoryUrls.STARFORCE_HISTORY}"
                f"?count={MapleStoryVars.STARFORCE_API_PAGE_SIZE}&cursor={cursor}"
            )
        else:
            request_url = (
                f"{NEXON_API_HOME}{MaplestoryUrls.STARFORCE_HISTORY}"
                f"?count={MapleStoryVars.STARFORCE_API_PAGE_SIZE}&date={target_date}"
            )

        response_data: dict = await general_request_handler_nexon(request_url, headers=headers)
        histories: list = response_data.get("starforce_history") or []

        for record in histories:
            if str(record.get("character_name") or "").strip() == character_name:
                matched.append(record)
                if limit is not None and len(matched) >= limit:
                    return matched

        next_cursor = response_data.get("next_cursor")
        if not next_cursor:
            break
        cursor = str(next_cursor)

    return matched


async def get_maple_starforce_history(
    character_name: str,
    api_key: str,
    limit: Optional[int] = None,
    search_days: Optional[int] = None,
    period: Optional[str] = None,
) -> Dict[str, Any]:
    """
    메이플스토리 캐릭터의 스타포스 강화 기록을 조회하고 집계 (2026-12-15, Gemini 4 Hydrogen)

    - test_* 토큰: 최근 10회(최대 30일, 배치 5)만 수집
    - live_* 토큰(기간 미입력): 2023-12-27까지 역순 탐색해 최근 100회 수집
    - live_* 토큰(기간 지정): 3개월/6개월/1년/전체 범위 전체 기록 수집

    Args:
        character_name (str): 조회할 캐릭터 이름
        api_key (str): 개인 Nexon Open API 키
        limit (Optional[int]): 최대 수집 시도 횟수
        search_days (Optional[int]): 오늘 기준 과거 최대 조회 일수
        period (Optional[str]): 조회 기간 ('3개월', '6개월', '1년', '전체' 또는 None)

    Returns:
        Dict[str, Any]: 집계된 스타포스 강화 요약 데이터
    """
    if period is not None and period not in MapleStoryVars.STARFORCE_PERIOD_OPTIONS:
        raise ValueError(f"Unsupported starforce period: {period}")

    headers = {"x-nxopen-api-key": api_key}
    today_kst = datetime.now(tz=timezone("Asia/Seoul")).date()
    max_possible_days = max(1, (today_kst - MapleStoryVars.STARFORCE_MIN_DATE).days + 1)

    if is_test_nexon_token(api_key):
        effective_limit: Optional[int] = (
            limit if limit is not None else MapleStoryVars.STARFORCE_TEST_LIMIT
        )
        effective_days: int = min(
            search_days if search_days is not None else MapleStoryVars.STARFORCE_SEARCH_DAYS,
            max_possible_days,
        )
        batch_size = MapleStoryVars.STARFORCE_TEST_BATCH_SIZE
        scope_label = f"테스트 키 최근 {effective_limit}회"
    elif period is not None:
        period_days = MapleStoryVars.STARFORCE_PERIOD_OPTIONS[period]
        effective_days = (
            max_possible_days if period_days is None else min(period_days, max_possible_days)
        )
        effective_limit = limit
        batch_size = MapleStoryVars.STARFORCE_LIVE_BATCH_SIZE
        if period == "전체":
            scope_label = f"전체 기간 ({MapleStoryVars.STARFORCE_MIN_DATE.strftime('%Y-%m-%d')}~)"
        else:
            scope_label = f"최근 {period}"
    else:
        effective_limit = limit if limit is not None else MapleStoryVars.STARFORCE_DEFAULT_LIMIT
        effective_days = (
            min(search_days, max_possible_days)
            if search_days is not None
            else max_possible_days
        )
        batch_size = MapleStoryVars.STARFORCE_LIVE_BATCH_SIZE
        scope_label = f"최근 {effective_limit}회"

    collected_records: List[Dict[str, Any]] = []

    for start_day in range(0, effective_days, batch_size):
        end_day = min(start_day + batch_size, effective_days)
        target_dates = [
            (today_kst - timedelta(days=day_offset)).strftime("%Y-%m-%d")
            for day_offset in range(start_day, end_day)
        ]

        batch_results = await asyncio.gather(
            *(
                _fetch_starforce_records_for_date(
                    character_name, target_date, headers, effective_limit
                )
                for target_date in target_dates
            )
        )

        for day_records in batch_results:
            collected_records.extend(day_records)
            if effective_limit is not None and len(collected_records) >= effective_limit:
                break

        if effective_limit is not None and len(collected_records) >= effective_limit:
            break

    if not collected_records:
        raise MapleStarforceNotFound(
            f"No starforce history found for {character_name} in {scope_label}"
        )

    collected_records.sort(key=lambda r: str(r.get("date_create") or ""), reverse=True)
    if effective_limit is not None:
        collected_records = collected_records[:effective_limit]

    return _summarize_starforce_history(
        character_name=character_name,
        records=collected_records,
        scope_label=scope_label,
    )


# 테스트 코드 실행
def main():
    import os
    test_api_key: str = os.environ.get("NEXON_API_TOKEN_LIVE")
    test_ocid: str = os.environ.get("NEXON_API_DEBUG_OCID")

    scheduler = get_maple_scheduler_info(test_ocid)
    print(test_api_key, test_ocid)

if __name__ == "__main__":
    main()