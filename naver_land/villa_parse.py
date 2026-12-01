"""빌라 목록 응답을 표 한 줄로 바꾸고 1차 표시(층·예산·면적)를 붙이는 순수 함수 (네트워크 없음)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from naver_land.parse import SQUARE_METER_PER_PYEONG, parse_price_manwon, to_float

VILLA_ARTICLE_URL = "https://fin.land.naver.com/articles/{article_no}"
NO_ELEVATOR_FLOOR_LIMIT = 4  # 엘리베이터가 없으면 이 층부터 '지양'(알파 조건)

_FLOOR_PATTERN = re.compile(r"^\s*(B?)(\d+|저|중|고)\s*/\s*(\d+)\s*$")

VILLA_COLUMNS: tuple[str, ...] = (
    "수집시각", "우선순위", "지역", "동", "매물번호", "유형", "가격(만원)", "가격표기",
    "공급㎡", "전용㎡", "전용평", "층", "해당층", "총층", "층표시", "방향", "건물명",
    "확인일자", "태그", "특징", "중개사", "위도", "경도", "1차판정", "탈락사유", "링크",
)


def parse_floor(floor_info: Any) -> tuple[str, int | None, int | None]:
    """'3/5'·'B1/4'·'저/4' 를 (층표시, 해당층, 총층) 으로 바꾼다.

    층표시: '지하' / '1층' / '저층' / '중층' / '고층' / '' (일반) / '알수없음'.
    해당층은 숫자로 알 때만 채운다(지하는 음수).
    """
    text = str(floor_info or "").strip()
    match = _FLOOR_PATTERN.match(text)
    if not match:
        return ("알수없음", None, None)
    basement, floor_text, total_text = match.groups()
    total = int(total_text)
    if basement:
        return ("지하", -int(floor_text) if floor_text.isdigit() else None, total)
    if not floor_text.isdigit():
        return ({"저": "저층", "중": "중층", "고": "고층"}[floor_text], None, total)
    floor = int(floor_text)
    return ("1층" if floor == 1 else "", floor, total)


def screen_villa(row: Mapping[str, Any], villa_filter: Mapping[str, Any]) -> tuple[str, str]:
    """1차 판정. ('통과'|'탈락'|'보류', 사유). 정비구역 판정은 여기서 하지 않는다.

    - 탈락: 가격 초과, 전용 미달, 지하
    - 보류: 1층(가급적 제외), 총층 4층 이상 건물의 4층 이상(엘리베이터 확인 필요), 값 없음
    """
    reasons_drop: list[str] = []
    reasons_hold: list[str] = []
    price = row.get("가격(만원)")
    area = row.get("전용㎡")
    price_max = villa_filter.get("priceMaxManwon")
    area_min = villa_filter.get("exclusiveAreaMin")
    if price is None:
        reasons_hold.append("가격 확인 필요")
    elif price_max and price > price_max:
        reasons_drop.append(f"가격 {price}만원 > 상한 {price_max}")
    if area is None:
        reasons_hold.append("전용면적 확인 필요")
    elif area_min and area < area_min:
        reasons_drop.append(f"전용 {area}㎡ < {area_min}㎡")
    floor_mark = row.get("층표시")
    floor = row.get("해당층")
    if floor_mark == "지하":
        reasons_drop.append("지하")
    elif floor_mark == "1층":
        reasons_hold.append("1층(가급적 제외)")
    if floor is not None and floor >= NO_ELEVATOR_FLOOR_LIMIT:
        reasons_hold.append(f"{floor}층 — 엘리베이터 확인 필요")
    if reasons_drop:
        return ("탈락", "; ".join(reasons_drop))
    if reasons_hold:
        return ("보류", "; ".join(reasons_hold))
    return ("통과", "")


def build_villa_row(
    article: Mapping[str, Any],
    area_name: str,
    dong_name: str,
    priority: int,
    collected_at: str,
    villa_filter: Mapping[str, Any],
) -> dict[str, Any]:
    """빌라 목록 응답 1건으로 CSV 한 줄을 만들고 1차 판정을 붙인다."""
    article_no = str(article.get("articleNo") or "")
    exclusive_area = to_float(article.get("area2"))
    floor_mark, floor, total_floor = parse_floor(article.get("floorInfo"))
    row: dict[str, Any] = {
        "수집시각": collected_at,
        "우선순위": priority,
        "지역": area_name,
        "동": dong_name,
        "매물번호": article_no,
        "유형": article.get("realEstateTypeName") or article.get("realEstateTypeCode") or "",
        "가격(만원)": parse_price_manwon(article.get("dealOrWarrantPrc")),
        "가격표기": article.get("dealOrWarrantPrc") or "",
        "공급㎡": to_float(article.get("area1")),
        "전용㎡": exclusive_area,
        "전용평": round(exclusive_area / SQUARE_METER_PER_PYEONG, 1) if exclusive_area else None,
        "층": article.get("floorInfo") or "",
        "해당층": floor,
        "총층": total_floor,
        "층표시": floor_mark,
        "방향": article.get("direction") or "",
        "건물명": article.get("buildingName") or article.get("articleName") or "",
        "확인일자": article.get("articleConfirmYmd") or "",
        "태그": "|".join(str(tag) for tag in (article.get("tagList") or [])),
        "특징": article.get("articleFeatureDesc") or "",
        "중개사": article.get("realtorName") or "",
        "위도": to_float(article.get("latitude")),
        "경도": to_float(article.get("longitude")),
        "링크": VILLA_ARTICLE_URL.format(article_no=article_no) if article_no else "",
    }
    verdict, reason = screen_villa(row, villa_filter)
    row["1차판정"] = verdict
    row["탈락사유"] = reason
    return row
