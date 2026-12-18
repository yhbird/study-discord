import logging
import math
from typing import Dict, Optional
from dateutil import parser

from pytz import timezone
from datetime import date, datetime, time, timedelta

KST = timezone("Asia/Seoul")
SEOUL_LATITUDE: float = 37.5665
SEOUL_LONGITUDE: float = 126.9780


class KstFormatter(logging.Formatter):
    """logging.Formatter이 KST 포맷을 사용하도록 커스텀

    Args:
        logging (Formatter): 기본 logging.Formatter 클래스
        dtformat (str): 날짜 포맷 문자열, 기본값은 '%Y-%md-%d %H:%M:%S'

    Returns:
        str: KST로 포맷된 날짜 문자열
    """
    def format_time(self, record, dtformat=None):
        kst = timezone('Asia/Seoul')
        dt = datetime.fromtimestamp(record.created, tz=kst)
        if dtformat:
            return dt.strftime(dtformat)
        else:
            return dt.strftime('%Y-%m-%d %H:%M:%S')


def kst_format_now() -> datetime:
    """현재 시각을 KST로 포맷팅하여 datetime 객체로 반환

    Returns:
        datetime: KST로 포맷된 현재 시각의 datetime 객체
    """
    kst = timezone('Asia/Seoul')
    now_kst = datetime.now(tz=kst)
    return now_kst


def parse_iso_string(iso_string: str) -> str:
    """국제기준(ISO) 날짜 문자열을 KST로 변환

    Args:
        date_str (str): 변환할 날짜 문자열

    Returns:
        str: KST로 변환된 날짜 문자열

    Example:
        ```python
        date_str = "2025-07-21T17:30+09:00"
        kst_date = date_to_kst(date_str)
        print(kst_date)  # "2025-07-21 17:30:00"
        ```"
    """
    dt = parser.isoparse(iso_string)
    kst = timezone('Asia/Seoul')
    return_string = f"{dt.year}년 {dt.month}월 {dt.day}일 {dt.hour}:{dt.minute:02d} (KST)"
    return return_string


def calculate_sun_times_kst(
    target_date: Optional[date] = None,
    latitude: float = SEOUL_LATITUDE,
    longitude: float = SEOUL_LONGITUDE,
) -> Dict[str, datetime]:
    """NOAA 태양 고도 공식을 이용해 KST 기준 일출/일몰 시각을 계산합니다. (2026-12-18, Gemini 4 Neon)

    Args:
        target_date (Optional[date]): 계산 기준 날짜 (None이면 오늘 KST 날짜)
        latitude (float): 위도 (기본값: 서울 37.5665)
        longitude (float): 경도 (기본값: 서울 126.9780)

    Returns:
        Dict[str, datetime]: {"sunrise": datetime(KST), "sunset": datetime(KST)}
    """
    base_date = target_date or kst_format_now().date()
    day_of_year = base_date.timetuple().tm_yday
    days_in_year = 366 if (base_date.year % 4 == 0 and (base_date.year % 100 != 0 or base_date.year % 400 == 0)) else 365

    # NOAA Solar Calculation: 정오(12:00) 기준 분수 연도(gamma)
    gamma = (2.0 * math.pi / days_in_year) * (day_of_year - 1)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
        - 0.002697 * math.cos(3.0 * gamma)
        + 0.001480 * math.sin(3.0 * gamma)
    )

    lat_rad = math.radians(latitude)
    zenith_rad = math.radians(90.833)
    cos_ha = (
        math.cos(zenith_rad) / (math.cos(lat_rad) * math.cos(decl))
        - math.tan(lat_rad) * math.tan(decl)
    )
    cos_ha = max(-1.0, min(1.0, cos_ha))
    ha_deg = math.degrees(math.acos(cos_ha))

    sunrise_utc_min = 720.0 - 4.0 * (longitude + ha_deg) - eqtime
    sunset_utc_min = 720.0 - 4.0 * (longitude - ha_deg) - eqtime

    day_start = KST.localize(datetime.combine(base_date, time(0, 0)))
    sunrise_dt = day_start + timedelta(minutes=sunrise_utc_min + 540.0)
    sunset_dt = day_start + timedelta(minutes=sunset_utc_min + 540.0)
    return {"sunrise": sunrise_dt, "sunset": sunset_dt}


# 모듈 로드 시 KST 기준 오늘 일출/일몰 시각으로 초기화 (2026-12-18, Gemini 4 Neon)
SUN_TIMES: Dict[str, datetime] = calculate_sun_times_kst()


def refresh_sun_times(target_date: Optional[date] = None) -> Dict[str, datetime]:
    """전역 SUN_TIMES를 최신 KST 일출/일몰 시각으로 in-place 갱신합니다. (2026-12-18, Gemini 4 Neon)"""
    SUN_TIMES.update(calculate_sun_times_kst(target_date=target_date))
    return SUN_TIMES


def is_daytime_kst(now: Optional[datetime] = None) -> bool:
    """현재 KST 시각이 일출~일몰 사이(라이트 모드)인지 여부를 반환합니다. (2026-12-18, Gemini 4 Neon)"""
    if now is None:
        current_dt = kst_format_now()
    elif now.tzinfo is None:
        current_dt = KST.localize(now)
    else:
        current_dt = now.astimezone(KST)

    if SUN_TIMES["sunrise"].date() != current_dt.date():
        refresh_sun_times(target_date=current_dt.date())

    return SUN_TIMES["sunrise"] <= current_dt < SUN_TIMES["sunset"]