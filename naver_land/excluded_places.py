"""내가 제외한 곳 — 알파·유진이 '제외'한 매물과 같은 곳은 다시 추천하지 않는다(2026-12-03 알파 "내가 제외한 곳을 다시 추천하지는 말자").

'같은 곳'은 제외 이유에 따라 넓이가 다르다.
- 같은 건물(같은 지번, 지번이 없으면 20m 안): 이유와 상관없이 뺀다.
- 같은 구역: 이유에 '구역·단계'가 있을 때만 뺀다(구역 자체가 싫다는 뜻).
- 바로 옆(150m 안): 이유에 '언덕·경사'·'역·교통'·'주변 환경'이 있을 때만 뺀다(그 골목의 사정이라 옆집도 같다).
가격·층·세입자처럼 그 집만의 이유는 옆집에 번지지 않는다.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable

SAME_BUILDING_M: float = 20.0
NEAR_M: float = 150.0
METERS_PER_DEGREE: float = 111_000.0
ZONE_REASONS: frozenset[str] = frozenset({"구역·단계"})
NEAR_REASONS: frozenset[str] = frozenset({"언덕·경사", "역·교통", "주변 환경"})
VILLA_PREFIX: str = "v:"
# 여러 구역이 같이 쓰는 이름 — 이 이름이 같다고 같은 구역이 아니다(2026-12-03 아현1 제외가 구리 수택 등 39건을 잘못 뺀 일)
GENERIC_ZONE_NAMES: frozenset[str] = frozenset({"정비구역(국토부)", "정비구역", "정비예정구역"})
SAME_ZONE_MAX_M: float = 2000.0  # 이름이 같아도 이보다 멀면 다른 구역으로 본다


@dataclass(frozen=True)
class DroppedPlace:
    """제외한 매물 한 건의 위치와 이유."""
    no: str
    lot: str
    zone: str
    lat: float | None
    lng: float | None
    reasons: frozenset[str]


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def distance_m(lat1: float | None, lng1: float | None, lat2: float | None, lng2: float | None) -> float | None:
    """두 좌표 사이 거리(m, 짧은 거리용 근사). 좌표가 하나라도 없으면 None."""
    if None in (lat1, lng1, lat2, lng2):
        return None
    dy = (lat1 - lat2) * METERS_PER_DEGREE  # type: ignore[operator]
    dx = (lng1 - lng2) * METERS_PER_DEGREE * math.cos(math.radians(lat1))  # type: ignore[operator, arg-type]
    return math.hypot(dx, dy)


def dropped_places(drop_rows: Iterable[dict[str, Any]], rows_by_no: dict[str, dict[str, Any]],
                   details: dict[str, Any], zone_names: dict[str, str]) -> list[DroppedPlace]:
    """피드백 시트의 '제외' 행(매물ID·이유) → 위치를 붙인 목록. 경매(a:)와 위치를 모르는 매물은 건너뛴다."""
    places = []
    for feedback in drop_rows:
        key = str(feedback.get("id") or "")
        if not key.startswith(VILLA_PREFIX):
            continue
        no = key[len(VILLA_PREFIX):]
        row = rows_by_no.get(no) or {}
        lot = str((details.get(no) or {}).get("지번") or "")
        lat, lng = _float(row.get("위도")), _float(row.get("경도"))
        if not lot and lat is None:
            continue
        places.append(DroppedPlace(no, lot, zone_names.get(no, ""), lat, lng, frozenset(feedback.get("reasons") or [])))
    return places


def same_zone(zone: str, other: str, gap: float | None) -> bool:
    """두 매물이 같은 구역인지. 공통 이름(정비구역(국토부) 등)은 같은 구역으로 치지 않고, 2km 넘게 떨어지면 다른 구역이다."""
    if not zone or zone != other or zone in GENERIC_ZONE_NAMES:
        return False
    return gap is None or gap <= SAME_ZONE_MAX_M


def place_reason(no: str, row: dict[str, Any], lot: str, zone: str, places: Iterable[DroppedPlace]) -> str:
    """이 매물이 제외한 곳과 같은 곳이면 그 이유 글, 아니면 빈 글. 자기 자신은 비교하지 않는다."""
    lat, lng = _float(row.get("위도")), _float(row.get("경도"))
    for place in places:
        if place.no == no:
            continue
        gap = distance_m(lat, lng, place.lat, place.lng)
        why = "·".join(sorted(place.reasons)) or "이유 없음"
        if (lot and lot == place.lot) or (not (lot and place.lot) and gap is not None and gap <= SAME_BUILDING_M):
            return f"내가 제외한 곳 — 같은 건물({place.no} 제외: {why})"
        if same_zone(zone, place.zone, gap) and place.reasons & ZONE_REASONS:
            return f"내가 제외한 곳 — 같은 구역 {zone}({place.no} 제외: {why})"
        if gap is not None and gap <= NEAR_M and place.reasons & NEAR_REASONS:
            return f"내가 제외한 곳 — {round(gap)}m 옆({place.no} 제외: {why})"
    return ""
