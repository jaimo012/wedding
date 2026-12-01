"""네이버부동산 응답 값을 표 한 줄로 바꾸는 순수 함수 모음 (네트워크 없음 → 단위 테스트 대상)."""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

EOK_TO_MANWON = 10_000
SQUARE_METER_PER_PYEONG = 3.3058
BOX_MARGIN_DEG = 0.012        # 하위 동 중심점 묶음 바깥으로 두는 여유(약 1.3km)
SINGLE_POINT_HALF_DEG = 0.015  # 중심점이 1개뿐일 때 박스 반폭(약 1.6km)

_EOK_PATTERN = re.compile(r"^\s*([\d,]+)\s*억\s*([\d,]*)\s*$")
_MANWON_PATTERN = re.compile(r"^\s*([\d,]+)\s*$")

ARTICLE_COLUMNS: tuple[str, ...] = (
    "수집시각", "지역", "단지번호", "단지명", "주소", "세대수", "사용승인일",
    "매물번호", "거래유형", "가격(만원)", "가격표기", "공급㎡", "전용㎡", "전용평",
    "층", "동", "방향", "확인일자", "태그", "특징", "중개사", "동일매물수", "링크",
)


def parse_price_manwon(price_text: Any) -> int | None:
    """'23억 5,000' 같은 가격 표기를 만원 단위 정수로 바꾼다. 해석 못 하면 None."""
    if price_text is None:
        return None
    if isinstance(price_text, (int, float)):
        return int(price_text)
    text = str(price_text).strip()
    eok_match = _EOK_PATTERN.match(text)
    if eok_match:
        eok_part = int(eok_match.group(1).replace(",", ""))
        remainder = eok_match.group(2).replace(",", "")
        return eok_part * EOK_TO_MANWON + (int(remainder) if remainder else 0)
    manwon_match = _MANWON_PATTERN.match(text)
    if manwon_match:
        return int(manwon_match.group(1).replace(",", ""))
    return None


def region_code_prefix(cortar_no: str) -> str:
    """법정동코드의 단위(시도 2·시군구 5·읍면동 8·리 10자리)만큼 앞부분. 단지 소속 판정에 쓴다.

    뒤쪽 0을 그냥 떼면 안 된다: 성동구 1120000000 → '112' 가 되어 광진구(11215)까지 같은 구로 본다.
    """
    code = str(cortar_no or "").strip()
    if not (code.isdigit() and len(code) == 10):
        raise ValueError(f"법정동코드는 10자리 숫자여야 한다: {cortar_no!r}")
    if code[2:] == "00000000":
        return code[:2]
    if code[5:] == "00000":
        return code[:5]
    if code[8:] == "00":
        return code[:8]
    return code


def belongs_to_region(complex_cortar_no: Any, region_cortar_no: str) -> bool:
    """단지의 법정동코드가 검색 지역 코드 앞부분으로 시작하는지 본다. 코드가 없으면 False."""
    code = str(complex_cortar_no or "").strip()
    if not code:
        return False
    return code.startswith(region_code_prefix(region_cortar_no))


def build_region_box(centers: Iterable[tuple[float, float]]) -> dict[str, float] | None:
    """하위 지역 중심점(위도, 경도) 목록으로 지도 검색 박스를 만든다. 점이 없으면 None."""
    points = [(float(lat), float(lon)) for lat, lon in centers if lat and lon]
    if not points:
        return None
    lats = [lat for lat, _ in points]
    lons = [lon for _, lon in points]
    if len(points) == 1:
        lat, lon = points[0]
        return {
            "leftLon": round(lon - SINGLE_POINT_HALF_DEG, 5),
            "rightLon": round(lon + SINGLE_POINT_HALF_DEG, 5),
            "topLat": round(lat + SINGLE_POINT_HALF_DEG, 5),
            "bottomLat": round(lat - SINGLE_POINT_HALF_DEG, 5),
        }
    return {
        "leftLon": round(min(lons) - BOX_MARGIN_DEG, 5),
        "rightLon": round(max(lons) + BOX_MARGIN_DEG, 5),
        "topLat": round(max(lats) + BOX_MARGIN_DEG, 5),
        "bottomLat": round(min(lats) - BOX_MARGIN_DEG, 5),
    }


def to_float(value: Any) -> float | None:
    """숫자로 바꿀 수 있으면 float, 아니면 None."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def article_link(complex_no: str, article_no: str) -> str:
    """매물 상세를 여는 네이버부동산 주소."""
    return f"https://new.land.naver.com/complexes/{complex_no}?articleNo={article_no}"


def passes_article_filter(row: Mapping[str, Any], article_filter: Mapping[str, Any]) -> bool:
    """가격·전용면적 조건을 내 쪽에서 한 번 더 건다(서버 필터가 빠뜨린 것 방어). 값이 없으면 탈락."""
    price = row.get("가격(만원)")
    exclusive_area = row.get("전용㎡")
    price_min = article_filter.get("priceMinManwon")
    price_max = article_filter.get("priceMaxManwon")
    area_min = article_filter.get("exclusiveAreaMin")
    area_max = article_filter.get("exclusiveAreaMax")
    if (price_min or price_max) and price is None:
        return False
    if price_min and price < price_min:
        return False
    if price_max and price > price_max:
        return False
    if (area_min or area_max) and exclusive_area is None:
        return False
    if area_min and exclusive_area < area_min:
        return False
    if area_max and exclusive_area > area_max:
        return False
    return True


def build_article_row(
    article: Mapping[str, Any],
    complex_info: Mapping[str, Any],
    region_name: str,
    collected_at: str,
) -> dict[str, Any]:
    """매물 응답 1건 + 단지 정보로 CSV 한 줄을 만든다."""
    complex_no = str(complex_info.get("complexNo") or "")
    article_no = str(article.get("articleNo") or "")
    exclusive_area = to_float(article.get("area2"))
    floor_info = str(article.get("floorInfo") or "")
    address = " ".join(
        part for part in (complex_info.get("address"), complex_info.get("detailAddress")) if part
    )
    return {
        "수집시각": collected_at,
        "지역": region_name,
        "단지번호": complex_no,
        "단지명": complex_info.get("complexName") or article.get("articleName") or "",
        "주소": address,
        "세대수": complex_info.get("totalHouseholdCount") or "",
        "사용승인일": complex_info.get("useApproveYmd") or "",
        "매물번호": article_no,
        "거래유형": article.get("tradeTypeName") or "",
        "가격(만원)": parse_price_manwon(article.get("dealOrWarrantPrc")),
        "가격표기": article.get("dealOrWarrantPrc") or "",
        "공급㎡": to_float(article.get("area1")),
        "전용㎡": exclusive_area,
        "전용평": round(exclusive_area / SQUARE_METER_PER_PYEONG, 1) if exclusive_area else None,
        "층": floor_info,
        "동": article.get("buildingName") or "",
        "방향": article.get("direction") or "",
        "확인일자": article.get("articleConfirmYmd") or "",
        "태그": "|".join(str(tag) for tag in (article.get("tagList") or [])),
        "특징": article.get("articleFeatureDesc") or "",
        "중개사": article.get("realtorName") or "",
        "동일매물수": article.get("sameAddrCnt") or "",
        "링크": article_link(complex_no, article_no) if complex_no and article_no else "",
    }
