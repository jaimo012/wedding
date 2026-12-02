"""가격 분석 — 대지지분 평당가·전용 평당가, 같은 구역 매물과 비교(2026-12-02 알파 요청).

재개발 빌라는 땅 지분이 곧 권리 가치라서 '대지지분 평당가'(매매가 ÷ 대지지분 평)를 먼저 본다.
같은 구역 매물들의 대지 평당가 중앙값과 비교해 싸다/비싸다를 붙인다(호가 기준 — 실거래 아님).
"""
from __future__ import annotations

import statistics
from typing import Any, Iterable

SQM_PER_PYEONG = 3.3058
MIN_ZONE_SAMPLES = 3  # 같은 구역 매물이 이보다 적으면 비교하지 않는다
CHEAP_RATIO, PRICEY_RATIO = 0.9, 1.1  # 중앙값 대비 이 비율 밖이면 '싼 편/비싼 편'


def _number(value: Any) -> float | None:
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def per_pyeong(price_manwon: Any, sqm: Any) -> float | None:
    """평당가(만원). 값이 없거나 0이면 None."""
    price, area = _number(price_manwon), _number(sqm)
    if not price or not area:
        return None
    return price / (area / SQM_PER_PYEONG)


def zone_land_medians(items: Iterable[tuple[str, Any, Any]]) -> dict[str, tuple[float, int]]:
    """(구역 이름, 가격 만원, 대지지분㎡) 목록 → {구역: (대지 평당가 중앙값, 매물 수)}. 표본이 적은 구역은 뺀다."""
    by_zone: dict[str, list[float]] = {}
    for zone, price, share in items:
        value = per_pyeong(price, share)
        if zone and value:
            by_zone.setdefault(zone, []).append(value)
    return {zone: (statistics.median(values), len(values)) for zone, values in by_zone.items() if len(values) >= MIN_ZONE_SAMPLES}


def analyze(price_manwon: Any, area_sqm: Any, share_sqm: Any, zone_median: tuple[float, int] | None = None) -> dict[str, Any]:
    """{land, area, zoneMedian, zoneCount, compare, text} — land/area 는 평당 만원(반올림). text 는 카드에 쓰는 한 줄."""
    land, area = per_pyeong(price_manwon, share_sqm), per_pyeong(price_manwon, area_sqm)
    out: dict[str, Any] = {"land": round(land) if land else None, "area": round(area) if area else None,
                           "zoneMedian": None, "zoneCount": 0, "compare": ""}
    parts = []
    if land:
        parts.append(f"대지지분 평당 {land:,.0f}만")
    if area:
        parts.append(f"전용 평당 {area:,.0f}만")
    if land and zone_median:
        median, count = zone_median
        ratio = land / median
        out.update({"zoneMedian": round(median), "zoneCount": count,
                    "compare": "싼 편" if ratio < CHEAP_RATIO else "비싼 편" if ratio > PRICEY_RATIO else "비슷"})
        parts.append(f"같은 구역 매물 {count}건 중앙값 {median:,.0f}만 대비 {ratio - 1:+.0%}({out['compare']})")
    out["text"] = " · ".join(parts) if parts else "대지지분 정보 없음"
    return out
