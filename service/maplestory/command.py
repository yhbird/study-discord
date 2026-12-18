import discord
from discord.ext import commands
from bot import BumKkiBot

import pandas as pd
import numpy as np

from matplotlib import pyplot as plt
from bs4 import BeautifulSoup

from service.maplestory.utils import *
from service.maplestory.consts import MapleStoryVars
from service.maplestory.resolver import AsyncCharacterOCIDResolver

from bot_logger  import log_command, with_timeout
from common.dbconnector import AsyncDBConnector
from common.image import convert_image_url_into_bytes
from common.text  import preprocess_int_with_korean
from common.time  import kst_format_now
from common.plot  import fp_maplestory_light, fp_maplestory_bold
from config import COMMAND_TIMEOUT, BOT_VERSION
from service.nexon_token.utils import (
    get_decrypted_user_tokens, is_token_feature_available, record_token_usage)

from common_exceptions.client_exceptions import *
from common_exceptions.command_exceptions import *
# 예외 안내 메시지 맵과 공통 처리 함수 (2026-10-08, Opus 5.5)
from common_exceptions.error_message import handle_command_error
from service.maplestory.exceptions import (
    MapleErrorMessage, NEXON_API_ERROR_MESSAGES, SCHEDULER_ERROR_MESSAGES,
    STARFORCE_ERROR_MESSAGES, SUNDAY_NOTICE_ERROR_MESSAGES)

ocid_resolver = AsyncCharacterOCIDResolver(get_ocid, ttl_sec=3600, negative_ttl_sec=60)


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 기본정보")
async def maple_basic_info(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """메이플스토리 캐릭터의 기본 정보(basic_info) 를 가져오는 명령어

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 캐릭터 이름 -> OCID 변환

    Returns:
        discord.ui.View: 캐릭터의 기본 정보를 보여주는 View 객체

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=14

    Raises:
        Reference에 있는 URL 참조
    """
    if ctx.message.author.bot:
        return 
    
    try:
        character_ocid: str = await ocid_resolver.resolve(character_name)
        basic_info, character_popularity = await asyncio.gather(
            get_basic_info(character_ocid),
            get_popularity(character_ocid) 
        )
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.BASIC_INFO_NOT_FOUND,
            expected=(NexonAPICharacterNotFound,),
            character_name=character_name)
        return

    # 캐릭터 기본 정보 1 - 캐릭터 이름
    character_name: str | None = basic_info.get('character_name')
    if not character_name:
        await ctx.send(f"캐릭터 이름이 '{character_name}'인 캐릭터가 없어양!")
        return
    
    # 캐릭터 기본 정보 2 - 캐릭터 레벨
    character_level: int = basic_info.get('character_level')

    # 캐릭터 기본 정보 3 - 캐릭터 소속월드
    character_world: str | Literal["알수없음"] = basic_info.get('character_world')

    # 캐릭터 기본 정보 4 - 캐릭터 성별
    character_gender: str | Literal["제로"] = basic_info.get('character_gender')

    # 캐릭터 기본 정보 5 - 캐릭터 직업(차수)
    character_job: str | Literal["알수없음"] = basic_info.get('character_job')

    # 캐릭터 기본 정보 6 - 경험치
    character_exp: int = basic_info.get('character_exp')
    character_exp_rate: str | Literal["0.000%"] = basic_info.get('character_exp_rate')

    # 캐릭터 기본 정보 7 - 소속길드
    character_guild_name: str | Literal["길드가 없어양!"] = basic_info.get('character_guild_name')

    # 캐릭터 기본 정보 8 - 캐릭터 외형 이미지 (기본값에 기본 이미지가 들어가도록 수정예정)
    character_image: str | Literal[""] = basic_info.get('character_image')
    if character_image != "":
        character_image_url: str = get_character_image_url(character_image)
    else:
        character_image_url: str = ""

    # 캐릭터 기본 정보 9 - 캐릭터 생성일 "2023-12-21T00:00+09:00"
    character_date_create: str | Literal["알수없음"] = basic_info.get('character_date_create')
    
    # 캐릭터 기본 정보 10 - 캐릭터 최근 접속 여부 (7일 이내 접속 여부)
    character_access_flag: bool | Literal["알수없음"] = basic_info.get('character_access_flag')

    # 캐릭터 기본 정보 11 - 캐릭터 해방 퀘스트 완료 여부
    character_liberation_quest_clear: str | Literal["알수없음"] = basic_info.get('liberation_quest_clear')

    # Basic Info 데이터 전처리
    if character_date_create != '알수없음':
        character_date_create = character_date_create.split("T")[0]  # "2023-12-21" 형태로 변환
        character_date_create_ymd = character_date_create.split("-")
        character_date_create_str: str = (
            f"{int(character_date_create_ymd[0])}년 "
            f"{int(character_date_create_ymd[1])}월 "
            f"{int(character_date_create_ymd[2])}일"
        )
    else:
        character_date_create_str: str = "몰라양"

    if character_exp >= 1000:
        character_exp_str: str = f"{character_exp:,}"
    else:
        character_exp_str: str = str(character_exp)
    
    character_name_quote: str = quote(character_name)

    if character_access_flag:
        character_access_flag_str = "최근 7일 이내 접속함"
    else:
        character_access_flag_str = "최근 7일 이내 접속하지 않음"
    
    if character_liberation_quest_clear == "0":
        liberation_quest_clear_str = "제네시스 해방 퀘스트 미완료"
    elif character_liberation_quest_clear == "1":
        liberation_quest_clear_str = "제네시스 해방 퀘스트 완료"
    elif character_liberation_quest_clear == "2":
        liberation_quest_clear_str = "데스티니 1차 해방 퀘스트 완료"
    else:
        liberation_quest_clear_str = "해방 퀘스트 진행 여부 알 수 없음"


    # Embed 메시지 생성
    maple_scouter_url: str = f"https://maplescouter.com/info?name={character_name_quote}"
    
    embed_title: str = f"{character_world}월드 '{character_name}' 용사님의 기본 정보에양!!"
    embed_description: str = (
        f"[🔗 환산 사이트 이동]({maple_scouter_url})\n"
        f"**월드:** {character_world}\n"
        f"**이름:** {character_name}\n"
        f"**레벨:** {character_level} ({character_exp_rate}%)\n"
        f"**인기도:** {character_popularity:,}\n"
        f"**직업:** {character_job}\n"
        f"**길드:** {character_guild_name}\n"
        f"**경험치:** {character_exp_str}\n"
    )
    embed_footer: str = (
        f"생성일: {character_date_create_str}\n"
        f"{liberation_quest_clear_str}\n"
        f"({character_access_flag_str})\n"
        f"Data Based on Nexon Open API"
    )
    embed = discord.Embed(title=embed_title, description=embed_description)
    if character_image_url:
        embed.set_image(url=character_image_url)
    embed.set_footer(text=embed_footer)
    if character_gender in ["남성", "남"]:
        embed.colour = discord.Colour.from_rgb(0, 128, 255)
    elif character_gender in ["여성", "여"]:
        embed.colour = discord.Colour.from_rgb(239, 111, 148)
    else:
        embed.colour = discord.Colour.from_rgb(128, 128, 128)
    await ctx.send(embed=embed)


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 피씨방")
async def maple_pcbang_notice(ctx: commands.Context[BumKkiBot]) -> None:
    """메이플스토리 PC방 이벤트 공지사항을 가져오는 명령어

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트

    Raises:
        Exception: 요청 오류에 대한 예외를 발생시킴

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=24
    """
    try:
        notice_data: dict = await get_notice(target_event="pcbang")
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.PCBANG_NOTICE_NOT_FOUND)
        
    # 공지사항 데이터 전처리
    if notice_data:
        # 공지사항 제목, 링크, 내용(HTML)
        notice_title: str = notice_data.get("notice_title")
        notice_url: str = notice_data.get("notice_url")
        notice_id: str = notice_data.get("notice_id")

        # 공지사항 날짜 정보 예시 "2025-07-17T10:00+09:00" -> "2025년 7월 17일 10:00 (KST)"
        notice_date: str = notice_data.get("notice_date")
        notice_start_date: str = notice_data.get("notice_start_date")
        notice_end_date: str = notice_data.get("notice_end_date")

        footer_notice_text: str = (
            f"공지사항 날짜: {notice_date}\n"
        )

        # 공지사항 이미지 URL 추출
        notice_detail_data: dict = await get_notice_details(notice_id)
        notice_contents: str = (
            str(notice_detail_data.get('contents', '알 수 없음'))
            if notice_detail_data.get('contents') is not None
            else '알 수 없음'
        )
        if notice_contents != '알 수 없음':
            bs4_contents = BeautifulSoup(notice_contents, 'html.parser')
            image_src = bs4_contents.find('img')['src'] if bs4_contents.find('img') else '알 수 없음'
            image_url = f"{image_src}" if image_src != '알 수 없음' else '알 수 없음'
        else:
            image_url = '알 수 없음'

        # 메시지 생성
        content_text: str = (
            f"**이벤트 시작일:** {notice_start_date}\n"
            f"**이벤트 종료일:** {notice_end_date}\n"
        )
        notice_image_name: str = f"{notice_id}.png"
        if image_url != '알 수 없음':
            notice_image_bytes: io.BytesIO | None = convert_image_url_into_bytes(image_url)
            notice_image_file = discord.File(fp=notice_image_bytes, filename=notice_image_name)
        else:
            notice_image_bytes = None
            notice_image_file = None
        notice_embed = discord.Embed(
            url=notice_url,
            color=discord.Colour.from_rgb(239, 111, 148)
        )
        notice_embed.title = notice_title
        notice_embed.set_footer(text=footer_notice_text)
        await ctx.send(
            embed=notice_embed,
            file=notice_image_file,
            content=content_text
        )
        if notice_image_bytes is not None:
            notice_image_bytes.close()

    # 공지사항이 없을 때
    else:
        await ctx.send("PC방 이벤트 공지사항이 없어양!")


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 썬데이")
async def maple_sunday_notice(ctx: commands.Context[BumKkiBot]) -> None:
    """메이플스토리 썬데이 이벤트 공지사항을 가져오는 명령어

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트

    Raises:
        Exception: 요청 오류에 대한 예외를 발생시킴

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=24
    """
    try:
        notice_data: dict = await get_notice(target_event="sunday")
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, SUNDAY_NOTICE_ERROR_MESSAGES,
            default=MapleErrorMessage.SUNDAY_NOTICE_NOT_FOUND,
            expected=(NexonAPISundayEventNotFound,))
        return

    # 공지사항 데이터 전처리
    if notice_data:
        # 공지사항 제목, 링크, 내용(HTML)
        notice_title: str = notice_data.get("notice_title")
        notice_url: str = notice_data.get("notice_url")
        notice_id: str = notice_data.get("notice_id")

        # 공지사항 날짜 정보 예시 "2025-07-17T10:00+09:00" -> "2025년 7월 17일 10:00 (KST)"
        notice_date: str = notice_data.get("notice_date")
        notice_start_date: str = notice_data.get("notice_start_date")
        notice_end_date: str = notice_data.get("notice_end_date")

        footer_notice_text: str = (
            f"공지사항 날짜: {notice_date}\n"
        )
        # 공지사항 이미지 URL 추출
        notice_detail_data: dict = await get_notice_details(notice_id)
        notice_contents: str = (
            str(notice_detail_data.get('contents')).strip()
            if notice_detail_data.get('contents') is not None
            else '알 수 없음'
        )
        if notice_contents != '알 수 없음':
            bs4_contents = BeautifulSoup(notice_contents, 'html.parser')
            image_src = bs4_contents.find('img')['src'] if bs4_contents.find('img') else '알 수 없음'
            image_url = f"{image_src}" if image_src != '알 수 없음' else '알 수 없음'
        else:
            image_url = '알 수 없음'

        # 메시지 생성
        content_text: str = (
            f"**이벤트 시작일:** {notice_start_date}\n"
            f"**이벤트 종료일:** {notice_end_date}\n"
        )
        notice_image_name: str = f"{notice_id}.png"
        if image_url != '알 수 없음':
            notice_image_bytes: io.BytesIO | None = convert_image_url_into_bytes(image_url)
            notice_image_file = discord.File(fp=notice_image_bytes, filename=notice_image_name)
        else:
            notice_image_bytes = None
            notice_image_file = None
        notice_embed = discord.Embed(
            url=notice_url,
            color=discord.Colour.from_rgb(239, 111, 148)
        )
        notice_embed.title = notice_title
        notice_embed.set_footer(text=footer_notice_text)
        await ctx.send(
            embed=notice_embed,
            file=notice_image_file,
            content=content_text
        )
        if notice_image_bytes is not None:
            notice_image_bytes.close()

    # 공지사항이 없을 때
    else:
        await ctx.send("썬데이 이벤트 공지사항이 아직 없어양!!\n매주 금요일 오전 10시에 업데이트 되니 참고해양!!")


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 상세정보")
async def maple_detail_info(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """메이플스토리 캐릭터의 상세 정보(detail_info)를 가져오는 명령어

    <수집 항목>
        - 캐릭터 레벨
        - 캐릭터 이름
        - 캐릭터 월드
        - 캐릭터 성별
        - 캐릭터 직업(차수)
        - 캐릭터 경험치 (비율)
        - 캐릭터 인기도
        - 캐릭터 소속 길드
        - 캐릭터 외형 이미지
        - 캐릭터 생성일
        - 캐릭터 최근 접속 여부 (7일 이내 접속 여부)
        - 캐릭터 능력치: 스탯수치
        - 캐릭터 능력치: 전투 능력치(보공, 크뎀, 방무, 쿨감)
        - 캐릭터 능력치: 전투력

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 캐릭터 이름 -> OCID 변환

    Returns:
        discord.ui.View: 캐릭터의 상세 정보를 보여주는 View 객체

    Raises:
        Exception: 요청 오류에 대한 예외를 발생시킴

    Reference:
        https://openapi.nexon.com/ko/game/maplestory/?id=14
    """
    try:
        character_ocid = await ocid_resolver.resolve(character_name)
        basic_info, stat_info, character_popularity = await asyncio.gather(
            get_basic_info(character_ocid),
            get_stat_info(character_ocid),
            get_popularity(character_ocid)
        )
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.CHARACTER_INFO_NOT_FOUND,
            expected=(NexonAPICharacterNotFound,),
            character_name=character_name)
        return

    # 캐릭터 기본 정보 0 - 캐릭터 OCID (추가 데이터 조회용)
    character_ocid: str = basic_info.get('character_ocid')
    if not character_ocid:
        await ctx.send(f"캐릭터 이름이 '{character_name}'인 캐릭터가 없어양!")
        raise NexonAPIOCIDNotFound("Character OCID not found")

    # 캐릭터 기본 정보 1 - 캐릭터 이름
    character_name: str = basic_info.get('character_name')
    if not character_name:
        await ctx.send(f"캐릭터 이름이 '{character_name}'인 캐릭터가 없어양!")
        raise CommandFailure(f"Character name '{character_name}' not found")
    
    # 캐릭터 기본 정보 2 - 캐릭터 레벨
    character_level: int = basic_info.get('character_level')

    # 캐릭터 기본 정보 3 - 캐릭터 소속월드
    character_world: str | Literal["알수없음"] = basic_info.get('character_world')

    # 캐릭터 기본 정보 4 - 캐릭터 성별
    character_gender: str | Literal["제로"] = basic_info.get('character_gender')

    # 캐릭터 기본 정보 5 - 캐릭터 직업(차수)
    character_job: str | Literal["알수없음"] = basic_info.get('character_job')

    # 캐릭터 기본 정보 6 - 경험치
    # character_exp: int = basic_info.get('character_exp')
    character_exp_rate: str | Literal["0.000%"] = basic_info.get('character_exp_rate')

    # 캐릭터 기본 정보 7 - 소속길드
    character_guild_name: str | Literal["길드가 없어양!"] = basic_info.get('character_guild_name')

    # 캐릭터 기본 정보 8 - 캐릭터 외형 이미지 (기본값에 기본 이미지가 들어가도록 수정예정)
    character_image: str | Literal[""] = basic_info.get('character_image')
    if character_image != '알 수 없음':
        character_image_url: str | None = get_character_image_url(character_image)
    else:
        character_image_url: str | None = None

    # 캐릭터 기본 정보 9 - 캐릭터 생성일 "2023-12-21T00:00+09:00"
    character_date_create: str | Literal["알수없음"] = basic_info.get('character_date_create')
    
    # 캐릭터 기본 정보 10 - 캐릭터 최근 접속 여부 (7일 이내 접속 여부)
    character_access_flag: bool | Literal["알수없음"] = basic_info.get('character_access_flag')

    # 캐릭터 기본 정보 11 - 캐릭터 해방 퀘스트 완료 여부
    character_liberation_quest_clear: str | Literal["알수없음"] = basic_info.get('liberation_quest_clear')

    # Basic Info 데이터 전처리
    if character_date_create != '알수없음':
        character_date_create = character_date_create.split("T")[0]  # "2023-12-21" 형태로 변환
        character_date_create_ymd = character_date_create.split("-")
        character_date_create_str: str = (
            f"{int(character_date_create_ymd[0])}년 "
            f"{int(character_date_create_ymd[1])}월 "
            f"{int(character_date_create_ymd[2])}일"
        )
    else:
        character_date_create_str: str = "몰라양"

    # if character_exp >= 1000:
    #     character_exp_str: str = f"{character_exp:,}"
    # else:
    #     character_exp_str: str = str(character_exp)
    #
    # character_name_quote: str = quote(character_name)

    if character_access_flag:
        character_access_flag_str = "최근 7일 이내 접속함"
    else:
        character_access_flag_str = "최근 7일 이내 접속하지 않음"
    
    if character_liberation_quest_clear == "0":
        liberation_quest_clear_str = "제네시스 해방 퀘스트 미완료"
    elif character_liberation_quest_clear == "1":
        liberation_quest_clear_str = "제네시스 해방 퀘스트 완료"
    elif character_liberation_quest_clear == "2":
        liberation_quest_clear_str = "데스티니 1차 해방 퀘스트 완료"
    else:
        liberation_quest_clear_str = "해방 퀘스트 진행 여부 알 수 없음"

    
    # 캐릭터 상세 정보 12 - 캐릭터 능력치: 데미지(%) "175.00" -> "175.00%"
    character_stat_damage: str | Literal["알수없음"] = stat_info.get("stat_damage")
    if character_stat_damage != "알수없음":
        character_stat_damage_str: str = f"{character_stat_damage}%"
    else:
        character_stat_damage_str: str = "몰라양"

    # 캐릭터 상세 정보 13 - 캐릭터 능력치: 보스 공격력(%) "50.00" -> "50.00%"
    character_stat_boss_damage: str | Literal["알수없음"] = stat_info.get("stat_boss_damage")
    if character_stat_boss_damage != "알수없음":
        character_stat_boss_damage_str: str = f"{character_stat_boss_damage}%"
    else:
        character_stat_boss_damage_str: str = "몰라양"

    # 최종 데미지 항목 추가 (2025.10.04)
    character_final_damage: str | Literal["알수없음"] = stat_info.get("stat_final_damage")
    if character_final_damage != "알수없음":
        character_final_damage_str: str = f"{character_final_damage}%"
    else:
        character_final_damage_str: str = "몰라양"

    # 캐릭터 상세 정보 14 - 캐릭터 능력치: 크리티컬 데미지(%) "50.00" -> "50.00%"
    character_stat_critical_damage: str | Literal["알수없음"] = stat_info.get("stat_crit_damage")
    if character_stat_critical_damage != "알수없음":
        character_stat_critical_damage_str: str = f"{character_stat_critical_damage}%"
    else:
        character_stat_critical_damage_str: str = "몰라양"

    # 캐릭터 상세 정보 15 - 캐릭터 능력치: 방어율 무시(%) "50.00" -> "50.00%"
    character_stat_ignore_defense: str | Literal["알수없음"] = stat_info.get("stat_ignore_def")
    if character_stat_ignore_defense != "알수없음":
        character_stat_ignore_defense_str: str = f"{character_stat_ignore_defense}%"
    else:
        character_stat_ignore_defense_str: str = "몰라양"

    # 캐릭터 상세 정보 16 - 캐릭터 능력치: 스타포스
    character_stat_starforce: str | Literal["알수없음"] = stat_info.get("stat_starforce")
    if character_stat_starforce != "알수없음":
        character_stat_starforce_str: str = f"총합 {character_stat_starforce}성"
    else:
        character_stat_starforce_str: str = "몰라양"

    # 캐릭터 상세 정보 17 - 캐릭터 능력치: 아케인포스
    character_stat_arcane_force: str | Literal["알수없음"] = stat_info.get("stat_arcane_force")
    if character_stat_arcane_force != "알수없음":
        character_stat_arcane_force_str: str = f"{character_stat_arcane_force}"
    else:
        character_stat_arcane_force_str: str = "몰라양"

    # 캐릭터 상세 정보 18 - 캐릭터 능력치: 어센틱포스
    character_stat_authentic_force: str | Literal["알수없음"] = stat_info.get("stat_authentic_force")
    if character_stat_authentic_force != "알수없음":
        character_stat_authentic_force_str: str = f"{character_stat_authentic_force}"
    else:
        character_stat_authentic_force_str: str = "몰라양"

    # 캐릭터 상세 정보 19 - 캐릭터 능력치: 스탯(힘, 덱, 인트, 럭) "1000" -> "1,000"
    stat_str: int = stat_info.get("stat_str")
    stat_dex: int = stat_info.get("stat_dex")
    stat_int: int = stat_info.get("stat_int")
    stat_luk: int = stat_info.get("stat_luk")
    stat_hp: int = stat_info.get("stat_hp")
    stat_mp: int = stat_info.get("stat_mp")
    stat_str_ap: int = stat_info.get("stat_str_ap")
    stat_dex_ap: int = stat_info.get("stat_dex_ap")
    stat_int_ap: int = stat_info.get("stat_int_ap")
    stat_luk_ap: int = stat_info.get("stat_luk_ap")
    stat_hp_ap: int = stat_info.get("stat_hp_ap")
    stat_mp_ap: int = stat_info.get("stat_mp_ap")

    if stat_hp_ap < 0:
        stat_hp_ap = 0

    if stat_mp_ap < 0:
        stat_mp_ap = 0

    character_stat_str: str = f"{stat_str:,}"
    character_stat_dex: str = f"{stat_dex:,}"
    character_stat_int: str = f"{stat_int:,}"
    character_stat_luk: str = f"{stat_luk:,}"
    character_stat_hp: str = f"{stat_hp:,}"
    character_stat_mp: str = (
        f"{stat_mp:,}"
        if stat_mp > 0
        else "MP를 사용하지 않는 캐릭터에양"
    )
    character_stat_str_ap: str = f"{stat_str_ap:,}"
    character_stat_dex_ap: str = f"{stat_dex_ap:,}"
    character_stat_int_ap: str = f"{stat_int_ap:,}"
    character_stat_luk_ap: str = f"{stat_luk_ap:,}"
    character_stat_hp_ap: str = f"{stat_hp_ap:,}"
    character_stat_mp_ap: str = (
        f"{stat_mp_ap:,}"
        if stat_mp > 0
        else "X"
    )

    # 캐릭터 상세 정보 20 - 캐릭터 능력치: 드메
    character_stat_drop: str | Literal["알수없음"] = stat_info.get('stat_item_drop')
    if character_stat_drop != "알수없음":
        character_stat_drop_str: str = f"{character_stat_drop}%"
    else:
        character_stat_drop_str: str = "몰라양"
    character_stat_meso: str | Literal["알수없음"] = stat_info.get('stat_mesos')
    if character_stat_meso != "알수없음":
        character_stat_meso_str: str = f"{character_stat_meso}%"
    else:
        character_stat_meso_str: str = "몰라양"

    # 캐릭터 상세 정보 21 - 캐릭터 능력치: 쿨감
    character_stat_cooldown_pct: str | Literal["알수없음"] = stat_info.get('stat_cooltime_reduction_per')
    if character_stat_cooldown_pct != "알수없음":
        character_stat_cooldown_pct_str: str = f"{character_stat_cooldown_pct}%"
    else:
        character_stat_cooldown_pct_str: str = "몰라양"
    character_stat_cooldown_sec: str | Literal["알수없음"] = stat_info.get('stat_cooltime_reduction_sec')
    if character_stat_cooldown_sec != "알수없음":
        character_stat_cooldown_sec_str: str = f"{character_stat_cooldown_sec}초"
    else:
        character_stat_cooldown_sec_str = "몰라양"
    character_stat_cooldown: str = f"{character_stat_cooldown_pct_str} | {character_stat_cooldown_sec_str}"

    # 캐릭터 상세 정보 22 - 캐릭터 능력치: 공격력/마력
    character_stat_attack_power: str = f"{int(stat_info.get('stat_attack', '0')):,}"
    character_stat_magic_power: str = f"{int(stat_info.get('stat_magic', '0')):,}"

    # 캐릭터 상세 정보 23 - 캐릭터 능력치: 전투력 "억 만 단위 변환"
    character_stat_battle_power: str = stat_info.get('stat_battle_power', '0')
    character_stat_battle_power = preprocess_int_with_korean(character_stat_battle_power)

    # Embed 메시지 생성
    maple_scouter_url: str = f"https://maplescouter.com/info?name={quote(character_name)}"

    embed_title: str = f"{character_world}월드 '{character_name}' 용사님의 상세 정보에양!!"
    embed_description: str = (
        f"[🔗 환산 사이트 이동]({maple_scouter_url})\n"
        f"**월드:** {character_world}\n"
        f"**이름:** {character_name}\n"
        f"**레벨:** {character_level} ({character_exp_rate}%)\n"
        f"**인기도:** {character_popularity:,}\n"
        f"**직업:** {character_job}\n"
        f"**길드:** {character_guild_name}\n"
        f"\n**\-\-\- 상세 정보 \-\-\-**\n"
        f"**전투력**: {character_stat_battle_power}\n"
        f"**공격력/마력**: {character_stat_attack_power} / {character_stat_magic_power}\n"
        f"**데미지**: {character_stat_damage_str}\n"
        f"**최종 데미지**: {character_final_damage_str}\n"
        f"**보스 공격력**: {character_stat_boss_damage_str}\n"
        f"**크리티컬 데미지**: {character_stat_critical_damage_str}\n"
        f"**방어율 무시**: {character_stat_ignore_defense_str}\n"
        f"**드랍/메획 증가**: {character_stat_drop_str} / {character_stat_meso_str}\n"
        f"\n**\-\-\- 능력치 \-\-\-**\n"
        f"**STR**: {character_stat_str} ({character_stat_str_ap})\n"
        f"**DEX**: {character_stat_dex} ({character_stat_dex_ap})\n"
        f"**INT**: {character_stat_int} ({character_stat_int_ap})\n"
        f"**LUK**: {character_stat_luk} ({character_stat_luk_ap})\n"
        f"**HP**: {character_stat_hp} ({character_stat_hp_ap})\n"
        f"**MP**: {character_stat_mp} ({character_stat_mp_ap})\n"
        f"**재사용 대기시간 감소**: {character_stat_cooldown}\n"
        f"\n**\-\-\- 포스정보 \-\-\-**\n"
        f"**스타포스**: {character_stat_starforce_str}\n"
        f"**아케인포스**: {character_stat_arcane_force_str}\n"
        f"**어센틱포스**: {character_stat_authentic_force_str}\n"
    )
    embed_footer: str = (
        f"생성일: {character_date_create_str}\n"
        f"{liberation_quest_clear_str}\n"
        f"({character_access_flag_str})\n"
        f"Data Based on Nexon Open API"
    )
    embed = discord.Embed(title=embed_title, description=embed_description)
    if character_image_url != '알 수 없음':
        embed.set_image(url=character_image_url)

    embed.set_footer(text=embed_footer)
    if character_gender in ["남성", "남"]:
        embed.colour = discord.Colour.from_rgb(0, 128, 255)
    elif character_gender in ["여성", "여"]:
        embed.colour = discord.Colour.from_rgb(255, 105, 180)
    else:
        embed.colour = discord.Colour.from_rgb(128, 128, 128) # 제로일 경우 회색
    await ctx.send(embed=embed)


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 어빌리티")
async def maple_ability_info(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """캐릭터의 어빌리티 정보 조회

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 메이플스토리 캐릭터 이름

    Returns:
        discord.ui.Embed: 캐릭터 어빌리티 정보를 담은 Embed 객체 (add_field 사용)

    Raises:
        Exception: 캐릭터 정보 조회 실패 시 발생
    """
    if ctx.message.author.bot:
        return
    
    try:
        character_ocid = await ocid_resolver.resolve(character_name)
        
        # 동기 함수 병렬 실행
        ability_info, basic_info = await asyncio.gather(
            get_ability_info(character_ocid),
            get_basic_info(character_ocid)
        )

        character_name: str = basic_info.get('character_name', character_name)
        character_world: str = (
            str(basic_info.get('character_world')).strip()
            if basic_info.get('character_world') is not None else '모르는'
        )

    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.ABILITY_NOT_FOUND,
            expected=(NexonAPICharacterNotFound,),
            character_name=character_name)
        return

    # 캐릭터의 남은 명성 조회
    ability_fame: int = (
        int(ability_info.get('remain_fame'))
        if ability_info.get('remain_fame') is not None else 0
    )

    # 캐릭터가 현재 사용중인 어빌리티 정보 조회
    current_ability_info: list[dict] = ability_info.get("ability_info")
    if current_ability_info is None or len(current_ability_info) == 0:
        await ctx.send(f"아직 어빌리티를 획득하지 않았거나 정보를 조회할 수 없어양!")
        return
    else:
        # 어빌리티 전체 등급
        current_ability_grade: str = (
            str(ability_info.get('ability_grade')).strip()
            if ability_info.get('ability_grade') is not None else "몰라양"
        )
        current_ability_grade_symbol: str = maple_convert_grade_text(current_ability_grade)
        current_ability_preset_no: int = (
            int(ability_info.get('preset_no'))
            if ability_info.get('preset_no') is not None else 0
        )
        current_ability_text = ability_info_parse(ability_info=current_ability_info)

        # embed 객체 생성
        if current_ability_grade == "레전드리":
            embed_color: discord.Color = discord.Color.green()
        elif current_ability_grade == "유니크":
            embed_color: discord.Color = discord.Color.orange()
        elif current_ability_grade == "에픽":
            embed_color: discord.Color = discord.Color.purple()
        elif current_ability_grade == "레어":
            embed_color: discord.Color = discord.Color.blue()
        else:
            embed_color: discord.Color = discord.Color.dark_teal()

        embed = discord.Embed(
            title=f"{character_world}월드 '{character_name}' 어빌리티 정보에양",
            description=f"현재 보유 명성: {ability_fame:,} \n",
            color=embed_color
        )

        # embed에 현재 사용중인 어빌리티 정보 추가
        current_embed_value: str = f"{current_ability_text}"
        embed.add_field(
            name=(
                f"현재 사용중인 어빌리티에양\n"
                f"({current_ability_grade_symbol} {current_ability_preset_no}번 프리셋 사용중)"
            ),
            value=current_embed_value
        )
        # # 캐릭터 이미지 썸네일 추출
        # if character_img_url != '몰라양':
        #     character_image_url: str = f"{character_img_url}?action=A00.2&emotion=E00&wmotion=W00"
        #     embed.set_image(url=character_image_url)

        # current_ability_preset_no번 프리셋를 제외한 다른 프리셋 호출
        preset_idx_list = [1, 2, 3]
        preset_idx_list.remove(current_ability_preset_no)
        for preset_idx in preset_idx_list:
            preset_ability: dict = ability_info.get(f'ability_preset_{preset_idx}')
            preset_ability_grade: str = (
                str(preset_ability.get('ability_preset_grade')).strip()
                if preset_ability.get('ability_preset_grade') is not None else "몰라양"
            )
            preset_ability_grade_symbol: str = maple_convert_grade_text(preset_ability_grade)
            preset_ability_info: list[dict] = preset_ability.get('ability_info')
            preset_ability_text: str = ability_info_parse(ability_info=preset_ability_info)
            preset_embed_name = f"\[{preset_ability_grade_symbol} 프리셋 {preset_idx}번 어빌리티 정보\]"
            preset_embed_value = preset_ability_text
            embed.add_field(name=preset_embed_name, value=preset_embed_value, inline=False)

        embed.set_footer(text=f"어빌리티 최대값은 숫자 뒤 괄호안에 표시되어 있어양")
        await ctx.send(embed=embed)


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 운세")
async def maple_fortune_today(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """MapleStory 오늘의 운세 기능

    Args:
        ctx (commands.Context): Discord context
        character_name (str): 캐릭터 이름 -> OCID 변환

    Note:
        - today + OCID 조합으로 랜덤 고정 시드를 생성합니다
    """
    # 캐릭터 OCID 조회
    try:
        character_ocid: str = await ocid_resolver.resolve(character_name)

    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.CHARACTER_NOT_FOUND,
            character_name=character_name)
    
    # OCID 데이터값 검증
    if not character_ocid:
        await ctx.send(f"캐릭터 '{character_name}'의 OCID를 찾을 수 없어양!")
        raise CommandFailure(f"OCID not found for character: {character_name}")
    
    # 캐릭터 월드/생성일 확인
    try:
        basic_info: dict = await get_basic_info(character_ocid)
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.BASIC_INFO_NOT_FOUND,
            character_name=character_name)
    character_world: str = (
        str(basic_info.get('character_world')).strip()
        if basic_info.get('character_world') is not None
        else '알 수 없음'
    )
    character_date_create: str = (
        str(basic_info.get('character_date_create')).strip()
        if basic_info.get('character_date_create') is not None
        else '알 수 없음'
    )
    if character_date_create != '알 수 없음':
        character_date_create = character_date_create.split("T")[0]  # "2023-12-21" 형태로 변환
        character_date_create_ymd = character_date_create.split("-")
        character_date_create_str: str = (
            f"{int(character_date_create_ymd[0])}년 "
            f"{int(character_date_create_ymd[1])}월 "
            f"{int(character_date_create_ymd[2])}일생"
        )
    else:
        character_date_create_str: str = "몰라양"

    # 시드 생성
    base_today_text: str = f"{datetime.now().strftime('%Y-%m-%d')}"
    base_ocid: str = character_ocid
    base_seed: bytes = f"{base_today_text}-{base_ocid}".encode('utf-8')
    h = hashlib.md5(base_seed).hexdigest()
    seed = int(h, 16) # 128-bit 정수형 변환

    embed_title: str = f"{character_world}월드 '{character_name}' 용사님의 오늘의 운세에양!"
    fortune_text: str = maple_pick_fortune(seed=seed)
    embed_description: str = (
        f"캐릭터 생년월일: {character_date_create_str}\n"
        f"오늘의 날짜: {datetime.now().strftime('%Y년 %m월 %d일')}\n"
        f"\n{fortune_text}"
    )
    embed_footer: str = (
        f"주의: 운세는 재미로만 확인해주세양!\n"
        f"Data Based on Nexon Open API"
    )

    embed = discord.Embed(
        title=embed_title,
        description=embed_description,
        color=discord.Colour.from_rgb(255, 215, 0)  # gold
    )
    embed.set_footer(text=embed_footer)
    await ctx.send(embed=embed)


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 경험치v1")
async def maple_xp_history(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """MapleStory 캐릭터 경험치 히스토리 조회

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 메이플스토리 캐릭터 이름

    Returns:
        ctx.send: matplotlib로 생성한 경험치 히스토리 그래프 이미지 첨부

    Raises:
        Exception: 캐릭터 정보 조회 실패 시 발생
    """
    # 캐릭터 OCID 조회
    try:
        character_ocid: str = await ocid_resolver.resolve(character_name)
        character_basic_info = await get_basic_info(character_ocid)
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.BASIC_INFO_NOT_FOUND,
            character_name=character_name)

    xp_history_data: List[Tuple[str, int, str]] = []

    # 오전 6시 이전에는 2일전 날짜부터 조회
    kst_now = kst_format_now()
    if kst_now.hour < 6:
        time_offset: int = 2
    else:
        time_offset: int = 1

    try:
        xp_history_data: List[Tuple[str, int, str]] = await get_weekly_xp_history(character_ocid, time_offset)
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.BASIC_INFO_NOT_FOUND,
            character_name=character_name)

    # 캐릭터의 이름, 월드, 생성일 추출
    character_world: str = (
        str(character_basic_info.get('character_world')).strip()
        if character_basic_info.get('character_world') is not None
        else '알 수 없음'
    )
    character_date_create: str = (
        str(character_basic_info.get('character_date_create')).strip()
        if character_basic_info.get('character_date_create') is not None
        else '알 수 없음'
    )
    if character_date_create != '알 수 없음':
        character_date_create = character_date_create.split("T")[0]
        character_date_create_ymd = character_date_create.split("-")
        character_date_create_str: str = (
            f"{int(character_date_create_ymd[0])}년 "
            f"{int(character_date_create_ymd[1])}월 "
            f"{int(character_date_create_ymd[2])}일"
        )
    else:
        character_date_create_str = "알 수 없음"

    if not xp_history_data or len(xp_history_data) == 0:
        await ctx.send(f"캐릭터 '{character_name}'의 경험치 히스토리 정보를 찾을 수 없어양!")
        return
    
    else:
        # 경험치 히스토리 그래프 제목 생성
        plot_title: str = f"{character_world}월드 '{character_name}' 용사님의 1주간 경험치 추세"

        # 경험치 히스토리 데이터 전처리
        plot_data = []
        for date, lvl, exp in xp_history_data:
            exp_rate = float(exp.replace("%", ""))
            plot_data.append({"date": date, "level": lvl, "exp_rate": exp_rate})

        df = pd.DataFrame(plot_data)
        df["date"] = pd.to_datetime(df["date"]).dt.date
        df = df.sort_values("date")

        # label 설정
        labels = [f"{d.month}월 {d.day}일" for d in df["date"]]
        x = np.arange(len(df))
        y = df["exp_rate"].astype(float).to_numpy()
        lv = df["level"].astype(int).to_numpy()

        fig = plt.figure(figsize=(8, 3), dpi=160)
        ax = plt.gca()
        ylim_btm: float = 12.5  # 최소 높이 보정용 픽셀값

        for xi, yi, lvl in zip(x, y, lv):
            bar_h = yi + ylim_btm

            # bar 생성
            ax.bar(xi, bar_h, width=0.6, linewidth=0, zorder=2, alpha=0.7, color='#8FD19E',)

            # 경험치 퍼센트 라벨 (실제 값 표시)
            ax.annotate(f"{yi:.3f}%", xy=(xi, bar_h), xytext=(0, 5),
                        textcoords="offset points",
                        ha="center", va="bottom",
                        fontsize=8, weight='bold', zorder=3)
            
            # 레벨 라벨
            ax.annotate(f"Lv.{lvl}", xy=(xi, bar_h), xytext=(0, -11),
                        textcoords="offset points",
                        ha="center", va="bottom",
                        fontsize=6, zorder=3)
            
        # 축/격자 스타일 설정
        ax.set_xticks(x, labels, fontproperties=fp_maplestory_light, fontsize=8)
        ylim_top = max(75.0, float(y.max())) * 1.35 + ylim_btm
        ax.set_ylim(0, ylim_top)
        ax.set_yticks([])
        ax.grid(axis="y", which="major", linewidth=0.6, alpha= 0.15, zorder=1)
        ax.axhline(0, linewidth=0.8, color="#666666", alpha=0.4)

        # 프레임 스타일 설정
        for spine in ["top", "right", "left"]:
            ax.spines[spine].set_visible(False)
        ax.spines["bottom"].set_alpha(0.4)

        # 제목 설정
        ax.set_title(plot_title, fontproperties=fp_maplestory_bold, fontsize=16, pad=8)

        buffer = io.BytesIO()
        plt.savefig(buffer, format="png", bbox_inches="tight")
        plt.close(fig)
        buffer.seek(0)

        # Discord Embed 메시지 생성
        now_kst: str = datetime.now(tz=timezone("Asia/Seoul")).strftime("%Y%m%d")
        file = discord.File(buffer, filename=f"{character_ocid}_{now_kst}.png")
        await ctx.send(content=f"캐릭터 생성일: {character_date_create_str}", file=file)
        buffer.close()


def _format_beauty_description(current_beauty_info: Dict[str, Dict[str, str] | None]) -> str:
    """뷰티(헤어/얼굴/스킨) 정보를 Embed 문자열로 변환 (2026-11-23, Opus 5.5)

    기존 maple_cash_equipment_info 내부 코드를 외형 모드별로 재사용하기 위해 분리

    Args:
        current_beauty_info (Dict[str, Dict[str, str] | None]): get_current_beauty_equipment_info 반환값

    Returns:
        str: 뷰티 정보 Embed 문자열
    """
    current_hair = current_beauty_info.get("hair") or {}
    current_face = current_beauty_info.get("face") or {}
    current_skin = current_beauty_info.get("skin") or {}

    # 헤어 정보 조회
    current_hair_name: str = current_hair.get("hair_name") or "알수없음"
    current_hair_base_color: str = current_hair.get("base_color")
    current_hair_mix_color: str = current_hair.get("mix_color")
    current_hair_mix_rate: str = current_hair.get("mix_rate")
    if current_hair_mix_color is None:
        current_hair_name_str: str = current_hair_name
    else:
        current_hair_base_rate: int = 100 - int(current_hair_mix_rate)
        # 앞에 "OO색 " 문자열 제거
        hair_name: str = " ".join(current_hair_name.split(" ")[1:])
        color_mix_str: str = (
            f"({current_hair_base_color} {current_hair_base_rate}% + "
            f"{current_hair_mix_color} {current_hair_mix_rate}%)"
        )
        current_hair_name_str: str = f"믹스 {hair_name} {color_mix_str}"

    # 얼굴 정보 조회
    current_face_name: str = current_face.get("face_name") or "알수없음"
    current_face_base_color: str = current_face.get("base_color")
    current_face_mix_color: str = current_face.get("mix_color")
    current_face_mix_rate: str = current_face.get("mix_rate")
    if current_face_mix_color is None:
        current_face_name_str: str = (
            f"{current_face_base_color} {current_face_name}"
            if current_face_base_color else current_face_name
        )
    else:
        current_face_base_rate: int = 100 - int(current_face_mix_rate)
        color_mix_str: str = (
            f"({current_face_base_color} {current_face_base_rate}% + "
            f"{current_face_mix_color} {current_face_mix_rate}%)"
        )
        current_face_name_str: str = f"믹스 {current_face_name} {color_mix_str}"

    # 스킨 정보 조회
    current_skin_name: str = current_skin.get("skin_name") or "알수없음"
    current_skin_color_style: str = current_skin.get("color_style")
    if current_skin_color_style is None:
        current_skin_name_str: str = current_skin_name
    else:
        current_skin_hue = current_skin.get("hue")
        current_skin_saturation = current_skin.get("saturation")
        current_skin_brightness = current_skin.get("brightness")
        current_skin_name_str: str = (
            f"{current_skin_name}\n({current_skin_color_style})"
            f" 색조: {current_skin_hue} | 채도: {current_skin_saturation} | 명도: {current_skin_brightness}"
        )

    return (
        f"- 헤어: {current_hair_name_str}\n"
        f"- 얼굴: {current_face_name_str}\n"
        f"- 스킨: {current_skin_name_str}"
    )


def _format_equipment_look(item_info: Dict[str, Any]) -> str:
    """장착 장비의 외형 문자열 생성 (2026-11-23, Opus 5.5)

    - 신비의 모루로 외형이 바뀐 경우: "[장비 외형] 데빌스 혼 (하이네스 던위치햇)"
    - 외형이 바뀌지 않은 경우: "[장비] 아케인셰이드 메이지슈즈"
    - 장착 장비가 없는 경우: "(장착 장비 없음)"
    """
    equip_name: str | None = item_info.get("equip_name")
    equip_shape_name: str | None = item_info.get("equip_shape_name")
    if not equip_name:
        return "(장착 장비 없음)"
    if equip_shape_name and equip_shape_name != equip_name:
        return f"[장비 외형] {equip_shape_name} ({equip_name})"
    return f"[장비] {equip_name}"


def _format_cordinate_description(look_info: Dict[str, Dict[str, Any]]) -> str:
    """부위별 코디/장비 외형 정보를 Embed 문자열로 변환 (2026-11-23, Opus 5.5)

    Args:
        look_info (Dict[str, Dict[str, Any]]): get_cash_look_info_with_equipment 반환값

    Returns:
        str: 코디 정보 Embed 문자열
    """
    current_cordinate_descriptions: List[str] = []
    for item_slot, item_info in look_info.items():
        part_name: str = item_info.get("part_name")

        # 캐시 아이템이 없는 부위: 장착 장비 외형 표시
        if item_info.get("source") == "equipment":
            current_cordinate_descriptions.append(
                f"- {item_slot}({part_name}): {_format_equipment_look(item_info)}"
            )
            continue

        item_name: str = item_info.get("item_name")
        item_label: str = item_info.get("item_label")
        item_gender: str = item_info.get("item_gender")
        item_coloring: Dict[str, str] | str = item_info.get("item_coloring_prism")
        freestyle_flag: str = item_info.get("freestyle_flag")
        if item_coloring != "없음":
            color_range: str = item_coloring.get("color_range")
            item_hue: str = item_coloring.get("hue")
            item_saturation: str = item_coloring.get("saturation")
            item_brightness: str = item_coloring.get("value")
            item_coloring_str: str = (
                f"\n[{color_range}] 색조:{item_hue} | 채도:{item_saturation} | 명도:{item_brightness}\n"
            )
        else:
            item_coloring_str: str = ""
        if item_label == "없음":
            item_label_str: str = ""
        else:
            item_label_str: str = f"[{item_label}] "
        if item_gender == "공용":
            item_gender_str: str = ""
        else:
            item_gender_str: str = f"({item_gender})"
        if freestyle_flag == "0":
            freestyle_str: str = ""
        else:
            freestyle_str: str = " (프리스타일 쿠폰 적용중)"
        # 반투명 아이템: 실제로 보이는 장착 장비 외형을 함께 표시
        if item_info.get("semi_transparent"):
            semi_str: str = f" → {_format_equipment_look(item_info)}"
        else:
            semi_str: str = ""
        item_name_str: str = (
            f"- {item_slot}({part_name}): {item_label_str}{item_gender_str}"
            f"{item_name}{freestyle_str}{semi_str}{item_coloring_str}"
        )
        current_cordinate_descriptions.append(item_name_str)

    return "\n".join(current_cordinate_descriptions)


def _get_look_embed_colour(character_gender: str, character_class: str, look_mode: str) -> discord.Colour:
    """Embed 색상 결정 (제로는 알파=남색 계열, 베타=분홍 계열) (2026-11-23, Opus 5.5)"""
    if character_class == "제로":
        character_gender = "남" if look_mode == "0" else "여"
    if character_gender in ["남성", "남"]:
        return discord.Colour.from_rgb(0, 128, 255)
    if character_gender in ["여성", "여"]:
        return discord.Colour.from_rgb(239, 111, 148)
    return discord.Colour.from_rgb(128, 128, 128)


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 코디")
async def maple_cash_equipment_info(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """캐릭터의 장착중인 장착효과 및 외형 캐시 아이템 조회

    - 반투명 코디 아이템, 코디 미착용 부위는 장착 장비의 외형 이름을 함께 표시 (2026-11-23, Opus 5.5)
    - 제로(알파/베타), 엔젤릭버스터(일반/드레스업)는 두 외형을 Embed 2개로 표시 (2026-11-23, Opus 5.5)
    - Embed 2개 대신 버튼으로 외형을 전환하는 10분 뷰어로 변경 (2026-11-24, Opus 5.5)
      다른 외형 이미지는 넥슨 API가 제공하지 않아 최근 7일 기록에서 조회

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 캐릭터 이름
    """
    if ctx.message.author.bot:
        return

    # 캐릭터 basic 정보 조회 (OCID 포함)
    # 장비 외형 표시를 위해 장착 장비 정보 조회 추가 (2026-11-23, Opus 5.5)
    try:
        character_ocid: str = await ocid_resolver.resolve(character_name)
        basic_info, cash_equipment_info, beauty_equipment_info, item_equipment_info = await asyncio.gather(
            get_basic_info(character_ocid),
            get_cash_equipment_info(character_ocid),
            get_beauty_equipment_info(character_ocid),
            get_item_equipment_info(character_ocid),
        )
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.CASH_EQUIPMENT_NOT_FOUND,
            expected=(NexonAPICharacterNotFound,),
            character_name=character_name)
        return

    character_name: str = basic_info.get('character_name', character_name)
    character_world: str = (
        str(basic_info.get('character_world')).strip()
        if basic_info.get('character_world') is not None else '알수없음'
    )
    character_gender: str | Literal["제로"] = basic_info.get('character_gender')
    character_class: str = cash_equipment_info.get('character_class')

    character_image: str | Literal[""] = basic_info.get('character_image')
    if character_image != '알 수 없음':
        character_image_url: str | None = get_character_image_url(character_image)
    else:
        character_image_url: str | None = None

    current_look_mode: str = cash_equipment_info.get('character_look_mode') or "0"

    # 외형 모드가 2개인 직업(제로, 엔젤릭버스터)은 두 모드 모두 표시 (2026-11-23, Opus 5.5)
    look_mode_names: Tuple[str, str] | None = get_look_mode_names(character_class)
    if look_mode_names is None:
        target_look_modes: List[str] = [current_look_mode]
    else:
        target_look_modes: List[str] = ["0", "1"]

    embeds: Dict[str, discord.Embed] = {}
    for look_mode in target_look_modes:
        current_beauty_info: Dict[str, Dict[str, str]] = get_current_beauty_equipment_info(
            current_beauty_equipment_data=beauty_equipment_info,
            look_mode=look_mode,
        )
        look_info: Dict[str, Dict[str, Any]] = get_cash_look_info_with_equipment(
            cash_equipment_data=cash_equipment_info,
            item_equipment_data=item_equipment_info,
            look_mode=look_mode,
        )
        embed_description_beauty: str = _format_beauty_description(current_beauty_info)
        embed_description_cordinate: str = _format_cordinate_description(look_info) or "- 착용중인 코디가 없어양"

        embed_title: str = f"{character_world}월드 '{character_name}' 용사님의 현재 코디 정보에양!!"
        if look_mode_names is not None:
            mode_name: str = look_mode_names[int(look_mode)]
            current_mark: str = " · 현재 외형" if look_mode == current_look_mode else ""
            embed_title = f"{embed_title} [{mode_name}{current_mark}]"

        embed: discord.Embed = discord.Embed(
            title=embed_title,
            description=(
                f"<뷰티 정보>\n{embed_description_beauty}\n\n"
                f"<코디 정보>\n{embed_description_cordinate}"
            ),
            colour=_get_look_embed_colour(character_gender, character_class, look_mode),
        )
        # 캐릭터 이미지는 현재 외형 모드만 제공되므로 현재 모드 Embed에만 표시
        if look_mode == current_look_mode and character_image_url:
            embed.set_image(url=character_image_url)
        embeds[look_mode] = embed

    if look_mode_names is None:
        await ctx.send(embed=embeds[current_look_mode])
        return

    # 제로/엔버: 현재 외형을 먼저 보여주고 버튼으로 다른 외형 전환 (10분 유지) (2026-11-24, Opus 5.5)
    current_embed: discord.Embed = embeds[current_look_mode]
    current_embed.set_footer(text="아래 버튼으로 다른 외형을 볼 수 있어양! (10분 동안 사용 가능)")

    async def _load_look_mode_image(look_mode: str) -> Tuple[Optional[str], Optional[str]]:
        return await find_look_mode_image(character_ocid, look_mode)

    view = LookModeViewer(
        embeds=embeds,
        mode_names={"0": look_mode_names[0], "1": look_mode_names[1]},
        current_look_mode=current_look_mode,
        requester=ctx.author,
        image_loader=_load_look_mode_image,
        timeout=600,
    )
    view.message = await ctx.send(embed=current_embed, view=view)


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 경험치v2")
async def maple_xp_history_v2(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """MapleStory 캐릭터 경험치 히스토리 조회v2

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 메이플스토리 캐릭터 이름

    Returns:
        ctx.send: matplotlib로 생성한 경험치 히스토리 그래프 이미지 첨부

    Raises:
        Exception: 캐릭터 정보 조회 실패 시 발생
    """
    # 캐릭터 OCID 조회
    try:
        character_ocid: str = await ocid_resolver.resolve(character_name)
        character_basic_info = await get_basic_info(character_ocid)
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.BASIC_INFO_NOT_FOUND,
            character_name=character_name)

    xp_history_data: List[Tuple[str, int, str]] = []

    # 캐릭터 생성일
    character_date_create_str: str | Literal["알 수 없음"] = (
        str(character_basic_info.get('character_date_create')).strip()
        if character_basic_info.get('character_date_create') is not None
        else '알 수 없음'
    )

    if character_date_create_str != '알 수 없음':
        character_date_create: datetime | None = datetime.strptime(
            character_date_create_str.split("T")[0], "%Y-%m-%d"
        )
    else:
        character_date_create: datetime | None = None

    try:
        xp_history_data: List[Tuple[str, int, str]] = await get_weekly_xp_history_v2(
            character_ocid=character_ocid, search_end=character_date_create
        )

    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.BASIC_INFO_NOT_FOUND,
            character_name=character_name)
    
     # 캐릭터의 이름, 월드, 생성일 추출
    character_world: str = (
        str(character_basic_info.get('character_world')).strip()
        if character_basic_info.get('character_world') is not None
        else '알 수 없음'
    )

    if isinstance(character_date_create_str, str):
        character_date_create_out : str = character_date_create_str.split("T")[0]
        character_date_create_ymd = character_date_create_out.split("-")
        character_date_create_str: str = (
            f"{int(character_date_create_ymd[0])}년 "
            f"{int(character_date_create_ymd[1])}월 "
            f"{int(character_date_create_ymd[2])}일"
        )
    else:
        character_date_create_str = "알 수 없음"

    if not xp_history_data or len(xp_history_data) == 0:
        await ctx.send(f"캐릭터 '{character_name}'의 경험치 히스토리 정보를 찾을 수 없어양!")
        return
    
    else:
        # 경험치 히스토리 그래프 제목 생성
        plot_title: str = f"{character_world}월드 '{character_name}' 용사님의 1주간 경험치 추세"

        # 경험치 히스토리 데이터 전처리
        plot_data = []
        for date, lvl, exp in xp_history_data:
            exp_rate = float(exp.replace("%", ""))
            plot_data.append({"date": date, "level": lvl, "exp_rate": exp_rate})

        df = pd.DataFrame(plot_data)
        df["date"] = pd.to_datetime(df["date"]).dt.date
        df = df.sort_values("date")

        # label 설정
        labels: List[str] = []
        for d in df["date"]:
            if d.year == kst_format_now().year:
                # 올해 데이터일 경우 년도 생략
                labels.append(f"{d.month}월 {d.day}일")
            else:
                labels.append(f"{d.year}년 {d.month}월 {d.day}일")
        x = np.arange(len(df))
        y = df["exp_rate"].astype(float).to_numpy()
        lv = df["level"].astype(int).to_numpy()

        fig = plt.figure(figsize=(8, 3), dpi=160)
        ax = plt.gca()
        ylim_btm: float = 12.5  # 최소 높이 보정용 픽셀값

        for xi, yi, lvl in zip(x, y, lv):
            bar_h = yi + ylim_btm

            # bar 생성
            ax.bar(xi, bar_h, width=0.6, linewidth=0, zorder=2, alpha=0.7, color='#8FD19E',)

            # 경험치 퍼센트 라벨 (실제 값 표시)
            ax.annotate(f"{yi:.3f}%", xy=(xi, bar_h), xytext=(0, 5),
                        textcoords="offset points",
                        ha="center", va="bottom",
                        fontsize=8, weight='bold', zorder=3)
            
            # 레벨 라벨
            ax.annotate(f"Lv.{lvl}", xy=(xi, bar_h), xytext=(0, -11),
                        textcoords="offset points",
                        ha="center", va="bottom",
                        fontsize=6, zorder=3)
            
        # 축/격자 스타일 설정
        ax.set_xticks(x, labels, fontproperties=fp_maplestory_light, fontsize=8)
        ylim_top = max(75.0, float(y.max())) * 1.35 + ylim_btm
        ax.set_ylim(0, ylim_top)
        ax.set_yticks([])
        ax.grid(axis="y", which="major", linewidth=0.6, alpha= 0.15, zorder=1)
        ax.axhline(0, linewidth=0.8, color="#666666", alpha=0.4)

        # 프레임 스타일 설정
        for spine in ["top", "right", "left"]:
            ax.spines[spine].set_visible(False)
        ax.spines["bottom"].set_alpha(0.4)

        # 제목 설정
        ax.set_title(plot_title, fontproperties=fp_maplestory_bold, fontsize=16, pad=8)

        buffer = io.BytesIO()
        plt.savefig(buffer, format="png", bbox_inches="tight")
        plt.close(fig)
        buffer.seek(0)

        # Discord Embed 메시지 생성
        now_kst: str = datetime.now(tz=timezone("Asia/Seoul")).strftime("%Y%m%d")
        file = discord.File(buffer, filename=f"{character_ocid}_{now_kst}.png")
        await ctx.send(content=f"캐릭터 생성일: {character_date_create_str}", file=file)
        buffer.close()


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 경험치v3")
async def maple_xp_history_v3(
    ctx: commands.Context[BumKkiBot],
    character_name: str,
    mode: Optional[str] = None,
) -> None:
    """MapleStory 캐릭터 경험치 히스토리 조회v3 (2026-12-18, Gemini 4 Neon)

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 메이플스토리 캐릭터 이름
        mode (Optional[str]): A/B 테스트용 표시 모드 ('text'/'b'면 B안 텍스트 출력, 기본 A안 이미지 내장)

    Returns:
        ctx.send: matplotlib로 생성한 경험치 히스토리 그래프 이미지 첨부
    """
    if ctx.message.author.bot:
        return

    # 캐릭터 OCID 및 기본 정보 조회
    try:
        character_ocid: str = await ocid_resolver.resolve(character_name)
        character_basic_info = await get_basic_info(character_ocid)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.BASIC_INFO_NOT_FOUND,
            expected=(NexonAPICharacterNotFound,),
            character_name=character_name)
        return

    if not character_basic_info:
        await ctx.send(f"캐릭터 이름이 '{character_name}'인 캐릭터가 없어양!")
        return

    character_name = character_basic_info.get('character_name', character_name)
    character_world: str = (
        str(character_basic_info.get('character_world')).strip()
        if character_basic_info.get('character_world') is not None
        else '알 수 없음'
    )

    # 캐릭터 생성일 및 조회 일시 (븜 장비 이미지 하단 푸터와 동일 포맷)
    character_date_create_raw: str = str(character_basic_info.get('character_date_create') or '알 수 없음').strip()
    if character_date_create_raw not in ('알 수 없음', '알수없음', ''):
        create_ymd = character_date_create_raw.split("T")[0].split("-")
        character_date_create: datetime | None = datetime.strptime(
            character_date_create_raw.split("T")[0], "%Y-%m-%d"
        )
        created_date_text: str = (
            f"생성일 {int(create_ymd[0]):04d}.{int(create_ymd[1]):02d}.{int(create_ymd[2]):02d}"
        )
    else:
        character_date_create = None
        created_date_text = "생성일 -"

    try:
        xp_history_data: List[Tuple[str, int, int, str]] = await get_weekly_xp_history_v3(
            character_ocid=character_ocid, search_end=character_date_create
        )
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.BASIC_INFO_NOT_FOUND,
            expected=(NexonAPICharacterNotFound,),
            character_name=character_name)
        return

    if not xp_history_data:
        await ctx.send(f"캐릭터 '{character_name}'의 경험치 히스토리 정보를 찾을 수 없어양!")
        return

    now_kst_dt = kst_format_now()
    queried_at_text: str = f"조회 {now_kst_dt.strftime('%Y.%m.%d %H:%M')}"

    # DB 레벨별 필요 경험치 테이블 로드 (미연결/미적재 시 역산 Fallback) 및 레벨업 예측
    level_exp_map = await load_maple_level_exp_map(getattr(ctx.bot, "db", None))
    prediction = predict_maple_level_up(xp_history_data, level_exp_map=level_exp_map)

    use_text_mode = (mode or "").strip().lower() in ("text", "b")
    plot_title: str = f"{character_world}월드 '{character_name}' 용사님의 경험치 추세"

    buffer = await generate_xp_history_chart(
        xp_history_data=xp_history_data,
        plot_title=plot_title,
        created_date_text=created_date_text,
        queried_at_text=queried_at_text,
        prediction=prediction,
        theme="auto",
        show_summary_in_image=not use_text_mode,
    )

    now_kst: str = now_kst_dt.strftime("%Y%m%d")
    file = discord.File(buffer, filename=f"{character_ocid}_{now_kst}.png")
    content_text = format_xp_prediction_text(prediction) if use_text_mode else None
    await ctx.send(content=content_text, file=file)
    buffer.close()


@with_timeout(COMMAND_TIMEOUT*2)
@log_command(alt_func_name="븜 컬렉션")
async def maple_cordinate_history(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """메이플스토리 캐릭터 코디 컬렉션 조회

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 캐릭터 이름

    Note:
        - 캐릭터의 장착중인 장착효과 및 외형 캐시 아이템 조회
        - 메코디 사이트의 코디 컬렉션, 룩복 기능 참고
    """
    if ctx.message.author.bot:
        return
    
    # 캐릭터 basic 정보 조회 (OCID 포함)
    try:
        character_ocid: str = await ocid_resolver.resolve(character_name)
        basic_info, cash_equipment_info = await asyncio.gather(
            get_basic_info(character_ocid),
            get_cash_equipment_info(character_ocid)
        )
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.CASH_EQUIPMENT_NOT_FOUND,
            expected=(NexonAPICharacterNotFound,),
            character_name=character_name)
        return
    
    character_name: str = basic_info.get('character_name', character_name)
    character_world: str = (
        str(basic_info.get('character_world')).strip()
        if basic_info.get('character_world') is not None else '알수없음'
    )
    character_date_create_str: str = (
        str(basic_info.get('character_date_create')).strip()
        if basic_info.get('character_date_create') is not None else '알수없음'
    )
    if character_date_create_str != '알 수 없음':
        character_date_create: datetime = datetime.strptime(
            character_date_create_str.split("T")[0], "%Y-%m-%d"
        ).replace(tzinfo=timezone("Asia/Seoul"))
    else:
        character_date_create: None = None

    if character_date_create_str != '알수없음':
        create_date = character_date_create_str.split("T")[0]  # "2023-12-21" 형태로 변환
        create_date_ymd = create_date.split("-")
        content_create_date: str = (
            f"{int(create_date_ymd[0])}년 "
            f"{int(create_date_ymd[1])}월 "
            f"{int(create_date_ymd[2])}일"
        )
    else:
        content_create_date: str = "몰라양"

    cordinate_collections: List[Tuple[str, str]] = await get_cordinate_collections(
        ocid = character_ocid,
        search_end = character_date_create
    )
    if not cordinate_collections or len(cordinate_collections) == 0:
        await ctx.reply(f"캐릭터 '{character_name}'의 코디 컬렉션 정보를 찾을 수 없어양!")
        return
    
    collection_title: str = f"{character_world}월드 '{character_name}' 용사님의 코디 컬렉션"
    cordinate_collections_image: io.BytesIO = await generate_cordinate_collection_image(cordinate_collections, collection_title)

    if cordinate_collections_image is None:
        await ctx.reply(f"캐릭터 '{character_name}'의 코디 컬렉션 이미지 생성에 실패했어양!")
        return
    else:
        now_kst: str = datetime.now(tz=timezone("Asia/Seoul")).strftime("%Y%m%d")
        file = discord.File(cordinate_collections_image, filename=f"{character_ocid}_cordinate_{now_kst}.png")
        await ctx.reply(content=f"캐릭터 생성일: {content_create_date}", file=file)
        cordinate_collections_image.close()


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 장비")
async def maple_equipment_info(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """메이플스토리 캐릭터의 장착 장비 이미지 및 적용 세트효과 조회 명령어 (2026-12-14, Gemini 4 Carbon)

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 캐릭터 이름

    Notes:
        - 텍스트 메세지: 길드, 적용 중인 세트효과(디스코드 기본 불릿), 잔여 주문서 강화 가능 여부 안내
        - 2배율 장비창 이미지: 칭호·서브 시드링·안드로이드 포함 27슬롯, 스타포스, 주문서 마커, 익셉셔널/소울잠재 테두리,
          시드링 특수 스킬 레벨(Lv1~Lv6), 무기 소울 증폭 단계 원형 배지, 중앙 레벨·닉네임·직업, 하단 푸터(생성일·조회 일시) 렌더링 (2026-12-14, Gemini 4 Neon)
        - 하단 버튼으로 1~3번 장비 프리셋 전환 지원 (10분 유지)
    """
    if ctx.message.author.bot:
        return

    # 캐릭터 기본/장비(프리셋·칭호)/세트효과/안드로이드/예비 특수 반지 병렬 조회 (2026-12-14, Gemini 4 Neon)
    try:
        character_ocid: str = await ocid_resolver.resolve(character_name)
        (
            basic_info,
            presets_info,
            set_effect_info,
            android_presets,
            ring_reserve_slot,
        ) = await asyncio.gather(
            get_basic_info(character_ocid),
            get_item_equipment_presets_info(character_ocid),
            get_set_effect_info(character_ocid),
            get_android_equipment_presets_info(character_ocid),
            get_ring_reserve_equipment_info(character_ocid),
        )
    # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
    except NexonAPIError as e:
        await handle_command_error(
            ctx, e, NEXON_API_ERROR_MESSAGES,
            default=MapleErrorMessage.ITEM_EQUIPMENT_NOT_FOUND,
            expected=(NexonAPICharacterNotFound,),
            character_name=character_name)
        return

    if not basic_info:
        await ctx.send(f"캐릭터 이름이 '{character_name}'인 캐릭터가 없어양!")
        return

    character_name = basic_info.get("character_name", character_name)
    character_world: str = (
        str(basic_info.get("character_world")).strip()
        if basic_info.get("character_world") is not None
        else "알수없음"
    )
    character_level = basic_info.get("character_level", "몰라양")
    character_job: str = basic_info.get("character_job", "알수없음")
    character_gender: str = basic_info.get("character_gender", "기타")
    character_guild_name: str = basic_info.get("character_guild_name") or "길드가 없어양!"

    # 캐릭터 생성일 및 조회 일시는 이미지 하단 푸터에 표시 (2026-12-14, Gemini 4 Neon)
    character_date_create: str = basic_info.get("character_date_create") or "알수없음"
    if character_date_create not in ("알수없음", "알 수 없음", ""):
        create_ymd = character_date_create.split("T")[0].split("-")
        created_date_text: str = (
            f"생성일 {int(create_ymd[0]):04d}.{int(create_ymd[1]):02d}.{int(create_ymd[2]):02d}"
        )
    else:
        created_date_text = "생성일 -"

    now_kst_dt = kst_format_now()
    now_kst: str = now_kst_dt.strftime("%Y%m%d%H%M")
    queried_at_text: str = f"조회 {now_kst_dt.strftime('%Y.%m.%d %H:%M')}"

    available_presets: Dict[str, bool] = presets_info.get("available_presets", {})
    if not any(available_presets.values()):
        await ctx.send(f"캐릭터 '{character_name}'이(가) 장착 중인 장비가 없어양!")
        return

    current_preset_no: str = str(presets_info.get("current_preset_no") or "1")
    presets_slots: Dict[str, Dict[str, Any]] = presets_info.get("presets", {})

    # 활성 프리셋에 안드로이드 및 예비 특수 반지(서브 시드링) 슬롯 병합
    for p_no in ("1", "2", "3"):
        if not available_presets.get(p_no, False):
            continue
        p_slots_ref = presets_slots[p_no]
        if android_presets.get(p_no) is not None:
            p_slots_ref["안드로이드"] = android_presets[p_no]
        if ring_reserve_slot is not None:
            p_slots_ref["예비 특수 반지"] = ring_reserve_slot

    # 장비 보드에서 전투력 영역 제거 및 하단 푸터 메타데이터 추가 (2026-12-14, Gemini 4 Neon)
    character_meta: Dict[str, str] = {
        "level_name_text": f"Lv. {character_level} {character_name}",
        "job_text": character_job,
        "created_date_text": created_date_text,
        "queried_at_text": queried_at_text,
    }

    character_image: str = basic_info.get("character_image") or ""
    character_image_url: Optional[str] = (
        get_character_image_url(character_image)
        if character_image not in ("", "알 수 없음")
        else None
    )
    character_image_bytes: Optional[bytes] = await fetch_static_image_bytes(
        character_image_url,
        use_cache=False,
    )

    if character_gender in ["남성", "남"]:
        embed_colour = discord.Colour.from_rgb(0, 128, 255)
    elif character_gender in ["여성", "여"]:
        embed_colour = discord.Colour.from_rgb(239, 111, 148)
    else:
        embed_colour = discord.Colour.from_rgb(128, 128, 128)

    maple_scouter_url: str = f"https://maplescouter.com/info?name={quote(character_name)}"
    set_bullets_text: str = format_set_effect_bullets(set_effect_info)
    embed_footer: str = (
        "빨간 테두리: 익셉셔널 강화 여부\n"
        "무기 테두리 · 원형 숫자: 소울 잠재 · 증폭 단계\n"
        "우상단 두루마리: 주문서 강화 가능\n"
        "아래 버튼으로 다른 프리셋을 볼 수 있어양! (10분 동안 사용 가능)\n"
        "Data Based on Nexon Open API"
    )

    embeds: Dict[str, discord.Embed] = {}
    for p_no in ("1", "2", "3"):
        p_slots: Dict[str, Any] = presets_slots.get(p_no, {})
        current_mark: str = " · 현재 장착" if p_no == current_preset_no else ""
        embed_title: str = (
            f"{character_world}월드 '{character_name}' 용사님의 장착 장비 정보에양!! "
            f"[{p_no}번 프리셋{current_mark}]"
        )
        set_header: str = (
            "<적용 중인 세트효과>"
            if p_no == current_preset_no
            else "<적용 중인 세트효과 (현재 장착 프리셋 기준)>"
        )
        scroll_notice: str = (
            "\n\n📜 주문서 강화가 가능한 장비가 남아 있어양!"
            if has_any_scroll_upgrade_available(p_slots)
            else ""
        )
        embed_description: str = (
            f"[🔗 환산 사이트 이동]({maple_scouter_url})\n"
            f"**길드:** {character_guild_name}\n\n"
            f"**{set_header}**\n"
            f"{set_bullets_text}"
            f"{scroll_notice}"
        )
        embed = discord.Embed(
            title=embed_title,
            description=embed_description,
            colour=embed_colour,
        )
        embed.set_footer(text=embed_footer)
        embeds[p_no] = embed

    filename_prefix: str = f"{character_ocid}_equip_{now_kst}"
    initial_filename: str = f"{filename_prefix}_p{current_preset_no}.png"

    initial_buf: io.BytesIO = await generate_item_equipment_image(
        equipment_slots=presets_slots[current_preset_no],
        preset_no=current_preset_no,
        character_image_bytes=character_image_bytes,
        character_meta=character_meta,
    )
    initial_bytes: bytes = initial_buf.getvalue()
    initial_buf.close()

    initial_embed: discord.Embed = embeds[current_preset_no]
    # 이미지를 다시 Embed 내부로 복귀 (2026-12-15, Gemini 4 Neon)
    initial_embed.set_image(url=f"attachment://{initial_filename}")
    initial_file = discord.File(io.BytesIO(initial_bytes), filename=initial_filename)

    view = EquipmentPresetViewer(
        presets_slots=presets_slots,
        available_presets=available_presets,
        current_preset_no=current_preset_no,
        embeds=embeds,
        initial_image_bytes=initial_bytes,
        image_filename_prefix=filename_prefix,
        character_image_bytes=character_image_bytes,
        character_meta=character_meta,
        requester=ctx.author,
        timeout=600,
    )
    view.message = await ctx.send(embed=initial_embed, file=initial_file, view=view)

@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 분배금")
async def maple_party_reward(ctx:commands.Context, reward:str) -> None:
    """
    메이플스토리 보스파티 보상 분배금 계산 기능
    2~6인까지의 정확하고 공정한 파티 분배금 계산

    Args:
        ctx (Context): 디스코드 명령어 컨텍스트
        reward  (str): 메이플 옥션, 교환창에 등록한 판매금액

    Returns:
        None: 2~6인까지의 최종 분배금액 (수수료 포함)

    Raises:
        CommandFailure: 올바르지 않은 입력값 또는 내부 처리 오류 발생 시

    References:
        https://mapleroad.kr/utils/boss

    Notes:
        - 메이플스토리의 거래 수수료는 일반적으로 5%, MVP실버 이상은 메이플 옥션을 통해 3%도 가능
        - https://mapleroad.kr/utils/boss 에서 제공하는 분배금 계산 공식 참고
        - 2,3,4,5,6인 분배금을 각각 구분선이나 value, inline 등을 통해 분리
        - "N인 분배금 복사" 버튼을 생성하여 버튼을 누르면 해당 나머지 사람들 분배금 클립보드 복사기능 계획
        - 분배금이 최대 소지 가능 메소*6 을 초과할 경우 오류 메시지 출력
    """
    # 0. 최대 소지 메소
    MAX_MESO = 1_999_999_999_999  # 2조 - 1 메소

    # reward validation: 숫자 포함 여부, 이모티콘 사용 여부 체크
    if not re.search(r'\d', reward):
        await ctx.reply(
            "🚫 **올바르지 않은 입력이에양!**\n"
            "tip. 숫자가 포함된 정확한 분배금을 입력해주세양!\n"
            "예시: `120억`, `33.5억`, `1,200,000`"
        )
        raise CommandFailure("No numeric value found in reward input")

    if reward.strip().startswith(":") and ":" in reward[1:]:
        await ctx.reply(
            "🚫 **이모티콘 빼고 입력해주세양!**\n"
            "tip. 숫자가 포함된 정확한 분배금을 입력해주세양!\n"
            "예시: `120억(메소)`, `33.5억`, `1,200,000`"
        )
        raise CommandFailure("Emoji format not supported in reward input")
    
    try:
        total_price: int = parse_distribution_meso(reward)
    except ValueError:
        await ctx.reply(
            "금액 형식이 올바르지 않아양! 올바른 입력예시 참고해주세양!!\n"
            "- 1,200,000메소, 1200000메소 (O)\n"
            "- 33억, 33.6억 메소 (O)\n"
        )
        raise CommandFailure("Invalid distribution price format")

    if total_price > MAX_MESO * 6:
        await ctx.reply(
            f"🚫 **분배금이 너무 많아양!**\n"
            f"메이플스토리에서 최대 소지 가능한 메소는 {MAX_MESO:,}메소 이에양!\n"
        )
        raise CommandFailure("Distribution price exceeds maximum meso limit")
    
    if total_price <= 0:
        await ctx.reply(
            "🚫 **분배금은 0메소보다 커야해양!**\n"
            "올바른 금액을 입력해주세양!"
        )
        raise CommandFailure("Distribution price must be greater than zero")

    # 수수료 계산
    basic_fee_rate = 0.05 # 메이플 옥션/직접 교환 기본 수수료
    mvp_fee_rate   = 0.03 # MVP 실버 이상 메이플 옥션 수수료 우대

    # 메이플 옥션/직접 교환 수령 예상 금액
    net_income_r5  = int(total_price * (1 - basic_fee_rate))
    net_income_r3  = int(total_price * (1 -   mvp_fee_rate))
    kor_total_price:   str = preprocess_int_with_korean(total_price)
    kor_net_income_r5: str = preprocess_int_with_korean(net_income_r5)
    kor_net_income_r3: str = preprocess_int_with_korean(net_income_r3)

    embed = discord.Embed(
        title="🍁 파티 분배금 계산기",
        description=(
            f"**수수료 적용 전 판매금액 :** {total_price:,} 메소 ({kor_total_price})\n"
            f"───────────────\n"
            f"기본수수료 적용 **(5%)**: {net_income_r5:,} 메소 ({kor_net_income_r5})\n"
            f"MVP수수료 적용 **(3%)**: {net_income_r3:,} 메소 ({kor_net_income_r3})\n\n"
        ),
        color=0xffd700
    )
    embed.set_footer(text=(
        f"입력 금액: {reward} | 분배금 기준: 실수령액에서 1/N인 분배\n"
        f"현재 날짜: {datetime.now(tz=timezone('Asia/Seoul')).strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"버전: {BOT_VERSION}\n"
        f"주의! 5분 뒤에 버튼이 비활성화 되니 그 전에 눌러주세양!"
    ))

    embed.add_field(
        name="📊 몇명이서 분배하세양?",
        value=(
            "아래 버튼을 누르면 분배금(교환창에 올려야 하는 금액)을 확인할 수 있어양!\n"
        ),
        inline=False
    )

    dist_map = {}
    for person in range(2, 7):
        # 1. 5% 수수료 기준 (r5)
        # 공식: 최종 수령액 / 인원
        share_r5 = net_income_r5 // person
        # 100메소 단위 내림 (절삭) -> 파티원 분배금
        receiver_share_r5 = math.floor(share_r5 / 100) * 100
        # 파티장 몫 (단순 합계 검증용 잔액)
        # seller_share_r5 = total_price - (receiver_share_r5 * (person - 1))

        # 2. 3% 수수료 (MVP)
        # 공식: 최종 수령액 / 인원
        share_r3 = net_income_r3 // person
        # 100메소 단위 내림 (절삭) -> 파티원 분배금
        receiver_share_r3 = math.floor(share_r3 / 100) * 100
        # seller_share_r3 = total_price - (receiver_share_r3 * (person - 1))

        dist_map[str(person)] = {
            "r5": receiver_share_r5,
            "r3": receiver_share_r3
        }

    dist_view = DistributeView(distribution_data=dist_map)
    await ctx.send(embed=embed, view=dist_view)


async def _fetch_scheduler_with_fallback(
    db: AsyncDBConnector,
    user_id: int,
    character_ocid: str,
    user_tokens: dict[str, str],
) -> Dict[str, Any]:
    """main → sub → 봇 기본 API 키 순서로 스케줄러 정보를 조회"""
    candidates: list[tuple[str | None, str | None]] = [("main", user_tokens["main"])]
    if "sub" in user_tokens:
        candidates.append(("sub", user_tokens["sub"]))
    candidates.append((None, None))

    last_error: NexonAPIError | None = None
    for key_index, api_key in candidates:
        try:
            result = await get_maple_scheduler_info(character_ocid, api_key=api_key)
            if key_index is not None:
                await record_token_usage(db, user_id, key_index, success=True)
            return result
        except MapleSchedulerNotRegistered:
            if key_index is not None:
                await record_token_usage(db, user_id, key_index, success=True)
            raise
        except (NexonAPIMaintenance, NexonAPIServiceUnavailable):
            if key_index is not None:
                await record_token_usage(db, user_id, key_index, success=False)
            raise
        except NexonAPIError as e:
            if key_index is not None:
                await record_token_usage(
                    db, user_id, key_index, success=False,
                    rate_limited=isinstance(e, NexonAPITooManyRequests),
                )
            last_error = e

    assert last_error is not None
    raise last_error


@with_timeout(COMMAND_TIMEOUT)
@log_command(alt_func_name="븜 메할일")
async def maple_scheduler(ctx: commands.Context[BumKkiBot], character_name: str) -> None:
    """
    메이플스토리 캐릭터의 메이플 할 일(메할일) 조회 기능

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 메이플스토리 캐릭터 이름
    """
    if ctx.message.author.bot:
        return

    available, reason = is_token_feature_available(ctx.bot.db)
    if not available:
        if reason == "db":
            await ctx.reply("지금은 데이터베이스에 연결되어 있지 않아서 사용할 수 없어양...")
        else:
            await ctx.reply("토큰 암호화 설정이 되어 있지 않아서 사용할 수 없어양... 봇 관리자에게 문의해주세양")
        raise CommandFailure(f"Nexon token feature unavailable: {reason}")

    db: AsyncDBConnector = ctx.bot.db
    user_tokens = await get_decrypted_user_tokens(db, ctx.author.id)
    if "main" not in user_tokens:
        await ctx.reply(
            "븜 메할일 기능은 본인 명의의 넥슨 계정에만 조회 가능한 API를 사용해서 개인 API 키가 필요해양!\n"
            "먼저 `븜 넥슨토큰` 명령어로 넥슨 API 토큰을 등록해주세양!"
        )
        return

    async with ctx.typing():
        # 캐릭터 OCID 조회
        try:
            character_ocid: str = await ocid_resolver.resolve(character_name)
        # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
        except NexonAPIError as e:
            await handle_command_error(
                ctx, e, NEXON_API_ERROR_MESSAGES,
                default=MapleErrorMessage.BASIC_INFO_NOT_FOUND,
                expected=(NexonAPICharacterNotFound,),
                character_name=character_name)
            return

        # 캐릭터 Scheduler 조회 (main -> sub -> 봇 기본 API 키)
        try:
            maple_schedule: Dict[str, Any] = await _fetch_scheduler_with_fallback(
                db, ctx.author.id, character_ocid, user_tokens
            )
        # 안내 메시지는 exceptions.py 맵 사용 (2026-10-08, Opus 5.5)
        except NexonAPIError as e:
            await handle_command_error(
                ctx, e, SCHEDULER_ERROR_MESSAGES,
                default=MapleErrorMessage.SCHEDULER_NOT_FOUND,
                reply=True,
                character_name=character_name)
            return

        embed_title: str = (f"{maple_schedule.get('character_world')} 월드 "
                            f"{maple_schedule.get('character_name')} 용사님의 메할일")
        embed_description: str = (f"레벨: {maple_schedule.get('character_level')} | "
                                  f"직업: {maple_schedule.get('character_class')}\n"
                                  f"주의사항: 오늘 접속하지 않은 캐릭터는 일일퀘스트, 일일보스가 보이지 않아양.\n"
                                  f"(참고로, 스케줄러에 등록한 컨텐츠만 보여줘양!)")
        embed_msg = discord.Embed(
            title=embed_title,
            description=embed_description
        )

        # 일일퀘스트 필드
        daily_schedule: Dict[str, dict] = maple_schedule.get('daily_contents') or {}
        daily_schedule_msg: str = ""
        for content_name, content_info in daily_schedule.items():
            # 몬스터파크
            if content_info.get('type') == 'contents':
                content_limit: int = int(content_info.get('limit'))
                content_limit_msg: str = f" / {content_limit}" if content_limit else ""
                daily_schedule_msg += (
                    f"**• {content_name}**: {int(content_info.get('count'))}{content_limit_msg}\n"
                )
            # 일일 퀘스트
            else:
                quest_state: int = int(content_info.get('quest_state'))
                if quest_state == 0:
                    quest_state_text = "퀘스트 미진행"
                elif quest_state == 1:
                    quest_state_text = f"퀘스트 진행중 {content_info.get('count')} / {content_info.get('limit')}"
                elif quest_state == 2:
                    quest_state_text = "퀘스트 완료"
                else:
                    quest_state_text = "몰라양"
                daily_schedule_msg += f"**• {content_name}**: {quest_state_text}\n"
        if daily_schedule_msg != "":
            embed_msg.add_field(
                name="🍁 일일 퀘스트 및 컨텐츠 현황",
                value=daily_schedule_msg,
                inline=False
            )

        # 주간컨텐츠 필드
        weekly_schedule: Dict[str, dict] = maple_schedule.get('weekly_contents') or {}
        weekly_schedule_msg: str = ""
        for content_name, content_info in weekly_schedule.items():
            # 무릉도장
            if content_name == "무릉도장":
                count_unit: str = MapleStoryVars.CONTENT_COUNT_UNIT.get("tower", "")
            # 주간 길드 컨텐츠
            elif content_name ==  "[길드] 주간 미션 포인트":
                count_unit: str = MapleStoryVars.CONTENT_COUNT_UNIT.get("point", "")
            elif content_name in ["[길드] 지하 수로", "[길드] 플래그 레이스"]:
                count_unit: str = MapleStoryVars.CONTENT_COUNT_UNIT.get("score", "")
            elif "에픽 던전" in content_name:
                count_unit: str = MapleStoryVars.CONTENT_COUNT_UNIT.get("stage", "")
            else:
                count_unit = ""
            if content_info.get('type') == 'contents':
                content_limit: int = int(content_info.get('limit'))
                content_limit_msg: str = f" / {content_limit}{count_unit}" if content_limit else ""
                weekly_schedule_msg += (f"**• {content_name}**: {int(content_info.get('count'))}{count_unit}"
                                        f"{content_limit_msg}\n")

            # 주간 퀘스트
            else:
                weekly_schedule_msg += (
                    f"**• {content_name}**: "
                    f"{MapleStoryVars.QUEST_STATE_MAP.get(content_info.get('quest_state')) or '몰라양'}\n")
        if weekly_schedule_msg != "":
            embed_msg.add_field(
                name="🍁 주간 퀘스트 및 컨텐츠 현황",
                value=weekly_schedule_msg,
                inline=False
            )

        # 주간보스 현황 (미처치 보스만 출력; 다른 난이도로 처치한 보스도 제외)
        boss_schedule: Dict[str, dict] = maple_schedule.get('boss_contents') or {}
        boos_schedule_msg: str = ""
        has_weekly = False
        has_monthly = False
        uncleared_weekly = False
        uncleared_monthly = False

        for boss_name, content_info in boss_schedule.items():
            cycle = content_info.get('cycle')
            if cycle == "bossDaily":
                continue
            if cycle == "bossWeekly":
                has_weekly = True
            elif cycle == "bossMonthly":
                has_monthly = True

            is_cleared = (
                str(content_info.get('complete_flag')).strip().lower() == "true"
                or bool(content_info.get('cleared_other_difficulty'))
            )
            if is_cleared:
                continue

            if cycle == "bossWeekly":
                uncleared_weekly = True
            elif cycle == "bossMonthly":
                uncleared_monthly = True

            boss_cycle: str = MapleStoryVars.CONTENT_CYCLE_MAP.get(cycle, "")
            boos_schedule_msg += (
                f"**{boss_cycle}** {boss_name}: 미처치\n"
            )

        if has_weekly or has_monthly:
            if has_weekly and has_monthly and not uncleared_weekly and not uncleared_monthly and boos_schedule_msg == "":
                boos_schedule_msg = "월간 + 주간 보스를 모두 처치했어양!"
            elif has_weekly and not uncleared_weekly:
                if boos_schedule_msg == "":
                    boos_schedule_msg = "주간 보스를 모두 처치했어양!"
                else:
                    boos_schedule_msg = f"주간 보스를 모두 처치했어양!\n{boos_schedule_msg}"
            elif boos_schedule_msg == "":
                boos_schedule_msg = "등록된 보스를 모두 처치했어양!"

        if boos_schedule_msg != "":
            weekly_boss_count = maple_schedule.get('weekly_boss_clear_count')
            weekly_boss_limit = maple_schedule.get('weekly_boss_clear_limit')
            embed_msg.add_field(
                name=f"🍁 주간 보스 미처치 현황 (주간 제한: {weekly_boss_count}/{weekly_boss_limit})",
                value=boos_schedule_msg,
                inline=False
            )

        embed_msg.colour = discord.Colour.from_rgb(239, 111, 148)
        embed_msg.set_footer(text=(
            f"현재 날짜: {datetime.now(tz=timezone('Asia/Seoul')).strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"버전: {BOT_VERSION}\n"
            f"주의! 자신의 넥슨 API키를 통해서 자신의 캐릭터만 조회할 수 있어양!"
        ))

        await ctx.reply(embed=embed_msg)
        return


async def _fetch_starforce_with_fallback(
    db: AsyncDBConnector,
    user_id: int,
    character_name: str,
    candidates: list[tuple[str, str]],
    period: Optional[str] = None,
) -> Dict[str, Any]:
    """등록된 live_* 키 후보 순서로 스타포스 강화 기록을 조회 (2026-12-15, Gemini 4 Hydrogen)"""
    last_error: NexonAPIError | None = None
    for key_index, api_key in candidates:
        try:
            result = await get_maple_starforce_history(
                character_name,
                api_key=api_key,
                period=period,
            )
            await record_token_usage(db, user_id, key_index, success=True)
            return result
        except MapleStarforceNotFound:
            await record_token_usage(db, user_id, key_index, success=True)
            raise
        except (NexonAPIMaintenance, NexonAPIServiceUnavailable):
            await record_token_usage(db, user_id, key_index, success=False)
            raise
        except NexonAPIError as e:
            await record_token_usage(
                db, user_id, key_index, success=False,
                rate_limited=isinstance(e, NexonAPITooManyRequests),
            )
            last_error = e

    assert last_error is not None
    raise last_error


def _truncate_field_lines(lines: list[str], max_len: int = 950) -> str:
    """Discord Embed 필드 길이 제한(1024자)에 맞춰 줄 목록을 자름 (2026-12-13, Gemini 4 Hydrogen)"""
    result_lines: list[str] = []
    current_len = 0
    for idx, line in enumerate(lines):
        added_len = len(line) + (1 if result_lines else 0)
        if current_len + added_len > max_len:
            remaining = len(lines) - idx
            result_lines.append(f"... 외 {remaining}개 항목")
            break
        result_lines.append(line)
        current_len += added_len
    return "\n".join(result_lines)


@with_timeout(COMMAND_TIMEOUT * 2)
@log_command(alt_func_name="븜 스타포스")
async def maple_starforce_history(
    ctx: commands.Context[BumKkiBot],
    character_name: str,
    period: Optional[str] = None,
) -> None:
    """
    메이플스토리 캐릭터의 스타포스 강화 기록을 조회 및 집계 (2026-12-15, Gemini 4 Hydrogen)

    Args:
        ctx (commands.Context): Discord 명령어 컨텍스트
        character_name (str): 메이플스토리 캐릭터 이름
        period (Optional[str]): 조회 기간 ('3개월', '6개월', '1년', '전체' / 미입력 시 최근 100회)
    """
    if ctx.message.author.bot:
        return

    normalized_period: Optional[str] = period.strip() if period is not None else None
    if normalized_period is not None and normalized_period not in MapleStoryVars.STARFORCE_PERIOD_OPTIONS:
        valid_periods = ", ".join(MapleStoryVars.STARFORCE_PERIOD_OPTIONS.keys())
        await ctx.reply(
            f"조회 기간은 `{valid_periods}` 중 하나로 입력해주세양!\n"
            "기간을 생략하면 최근 100회 기록을 조회해양. 예: `븜 스타포스 마법사악` 또는 `븜 스타포스 마법사악 3개월`"
        )
        return

    available, reason = is_token_feature_available(ctx.bot.db)
    if not available:
        if reason == "db":
            await ctx.reply("지금은 데이터베이스에 연결되어 있지 않아서 사용할 수 없어양...")
        else:
            await ctx.reply("토큰 암호화 설정이 되어 있지 않아서 사용할 수 없어양... 봇 관리자에게 문의해주세양")
        raise CommandFailure(f"Nexon token feature unavailable: {reason}")

    db: AsyncDBConnector = ctx.bot.db
    user_tokens = await get_decrypted_user_tokens(db, ctx.author.id)
    if "main" not in user_tokens:
        await ctx.reply(
            "븜 스타포스 기능은 본인 명의의 넥슨 계정에만 조회 가능한 API를 사용해서 개인 API 키가 필요해양!\n"
            "먼저 `븜 넥슨토큰` 명령어로 넥슨 API 토큰을 등록해주세양!"
        )
        return

    raw_candidates: list[tuple[str, str]] = [("main", user_tokens["main"])]
    if "sub" in user_tokens:
        raw_candidates.append(("sub", user_tokens["sub"]))
    candidates = [
        (key_idx, key_val)
        for key_idx, key_val in raw_candidates
        if not is_test_nexon_token(key_val)
    ]
    if not candidates:
        await ctx.reply(
            "등록된 넥슨 API 키가 개발용(`test_*`) 키에양! "
            "스타포스 기록 조회는 호출 한도 때문에 서비스용(`live_*`) API 키가 필요해양.\n"
            "`븜 넥슨토큰`에서 `live_*` 키를 등록해주세양!"
        )
        return

    if normalized_period == "전체":
        scope_label = "전체 기간"
    elif normalized_period is not None:
        scope_label = f"최근 {normalized_period}"
    else:
        scope_label = f"최근 {MapleStoryVars.STARFORCE_DEFAULT_LIMIT}회"

    async with ctx.typing():
        try:
            summary: Dict[str, Any] = await _fetch_starforce_with_fallback(
                db, ctx.author.id, character_name, candidates,
                period=normalized_period,
            )
        except NexonAPIError as e:
            await handle_command_error(
                ctx, e, STARFORCE_ERROR_MESSAGES,
                default=MapleErrorMessage.STARFORCE_NOT_FOUND,
                expected=(MapleStarforceNotFound,),
                reply=True,
                character_name=character_name,
                scope_label=scope_label,
            )
            return

        total = summary["total_count"]
        success_cnt = summary["success_count"]
        fail_cnt = summary["fail_count"]
        destroy_cnt = summary["destroy_count"]
        destroy_defence_cnt = summary["destroy_defence_count"]
        event_applied_cnt = summary["event_applied_count"]

        success_rate = (success_cnt / total * 100) if total else 0.0
        fail_rate = (fail_cnt / total * 100) if total else 0.0
        destroy_rate = (destroy_cnt / total * 100) if total else 0.0
        destroy_defence_rate = (destroy_defence_cnt / total * 100) if total else 0.0

        desc_lines = [f"{summary['scope_label']} 기준 (총 **{total}회** 조회)"]
        if summary.get("earliest_date") and summary.get("latest_date"):
            desc_lines.append(
                f"기록 기간: `{summary['earliest_date']} ~ {summary['latest_date']}`"
            )

        embed_msg = discord.Embed(
            title=f"{summary['world_name']} 월드 {summary['character_name']} 용사님의 스타포스 기록",
            description="\n".join(desc_lines),
            colour=discord.Colour.from_rgb(239, 111, 148),
        )

        # 상단: 성공 / 실패 / 파괴 / 파괴방지 적용 횟수 및 비율
        result_text = (
            f"• **성공**: {success_cnt}회 ({success_rate:.1f}%)\n"
            f"• **실패**: {fail_cnt}회 ({fail_rate:.1f}%)\n"
            f"• **파괴**: {destroy_cnt}회 ({destroy_rate:.1f}%)\n"
            f"• **파괴 방지 적용**: {destroy_defence_cnt}회 ({destroy_defence_rate:.1f}%)"
        )
        embed_msg.add_field(
            name="⭐ 강화 결과 요약",
            value=result_text,
            inline=False,
        )

        # 중단: 적용 이벤트 현황
        event_lines = [
            f"• **이벤트 적용 시도**: 총 {event_applied_cnt}회 ({event_applied_cnt / total * 100:.1f}%)"
            if total else "• **이벤트 적용 시도**: 총 0회 (0.0%)"
        ]
        event_lines.extend(
            f"• **{label}**: {cnt}회 ({cnt / total * 100:.1f}%)"
            for label, cnt in summary["event_counts"]
        )
        embed_msg.add_field(
            name="🎉 적용 이벤트 현황",
            value=_truncate_field_lines(event_lines) if event_lines else "조회된 이벤트 정보가 없어양.",
            inline=False,
        )

        # 하단: 아이템별 시도 횟수 내림차순 & 현재(최근) 강화 상태
        item_lines = [
            (
                f"• **{item['item_name']}** (⭐{item['latest_star']}성) — "
                f"{item['attempts']}회 "
                f"(성공 {item['success']} / 실패 {item['fail']} / 파괴 {item['destroy']})"
            )
            for item in summary["items"]
        ]
        embed_msg.add_field(
            name="🔨 강화 시도 아이템 목록 (시도 횟수 순)",
            value=_truncate_field_lines(item_lines) if item_lines else "강화한 아이템 정보가 없어양.",
            inline=False,
        )

        embed_msg.set_footer(text=(
            f"현재 날짜: {datetime.now(tz=timezone('Asia/Seoul')).strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"버전: {BOT_VERSION}\n"
            f"주의! 자신의 넥슨 API키를 통해서 자신의 캐릭터만 조회할 수 있어양!"
        ))

        await ctx.reply(embed=embed_msg)