"""같은 집을 여러 중개사가 올린 매매 매물(중복 매물)을 한 묶음으로 표시한다.

2026-12-09 알파 피드백: "중복매물은 전반적으로 통합하는 로직 필요". 보드에서 '중복'으로 제외한 매물이 7건이었다.
- 묶는 조건(둘 다 지번을 알 때): 지번이 같고, 전용㎡ 차이가 AREA_TOLERANCE_SQM 이하이고,
  층이 같거나 한쪽 층을 모르고, 가격 차이가 PRICE_TOLERANCE_RATIO 이하.
- 지번을 모르는 매물: 같은 동이고 전용㎡·층·가격이 모두 같을 때만 묶는다(층을 모르면 묶지 않는다).
  유형(빌라·연립·다세대)은 중개사마다 다르게 적어서 비교하지 않는다(성산동 141-1 '연립'·'빌라' 사례).
- 신축 분양처럼 같은 층·면적·가격 호실을 수십 번 올린 매물도 한 묶음이 된다(호가 달라도 같은 상품으로 본다).
- 같은 건물의 다른 호(층이 다름)는 묶지 않는다.
결과: 묶음의 매물마다 dupGroup(묶음 이름)·dupRank(대표 후보 순서)를 붙인다. 대표는 보드(web/app.js)가
'내가 제외'하지 않은 매물 중 dupRank 가 가장 작은 것으로 고른다 — 제외 판단은 브라우저에만 있기 때문이다.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

LOT_NUMBER = re.compile(r"\d+(-\d+)?\s*$")
AREA_TOLERANCE_SQM: float = 1.0
PRICE_TOLERANCE_RATIO: float = 0.05
GROUP_PREFIX: str = "d:"

Item = dict[str, Any]


def _number(value: Any) -> Optional[float]:
    """숫자로 바꾼다. 못 바꾸면 None."""
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _lot(item: Item) -> str:
    """매물의 지번(상세 칸). 번지 숫자가 없으면(예: '성동구 금호동3가') 지번이 없는 것으로 본다."""
    detail = item.get("detail") or {}
    lot = str(detail.get("jibun") or "").strip()
    return lot if LOT_NUMBER.search(lot) else ""


def _close(a: Optional[float], b: Optional[float], tolerance: float) -> bool:
    """두 값이 tolerance 이하로 가깝다. 하나라도 모르면 False."""
    return a is not None and b is not None and abs(a - b) <= tolerance


def _price_close(a: Optional[float], b: Optional[float]) -> bool:
    """가격 차이가 PRICE_TOLERANCE_RATIO 이하."""
    if a is None or b is None or max(a, b) <= 0:
        return False
    return abs(a - b) / max(a, b) <= PRICE_TOLERANCE_RATIO


def same_listing(a: Item, b: Item) -> bool:
    """두 매물이 같은 집인지 판단한다."""
    floor_a, floor_b = _number(a.get("floorNo")), _number(b.get("floorNo"))
    area_a, area_b = _number(a.get("areaSqm")), _number(b.get("areaSqm"))
    price_a, price_b = _number(a.get("priceManwon")), _number(b.get("priceManwon"))
    lot_a, lot_b = _lot(a), _lot(b)
    if lot_a and lot_b:
        if lot_a != lot_b or not _close(area_a, area_b, AREA_TOLERANCE_SQM):
            return False
        floors_ok = floor_a is None or floor_b is None or floor_a == floor_b
        return floors_ok and _price_close(price_a, price_b)
    if floor_a is None or floor_b is None:
        return False
    return (a.get("dong") == b.get("dong") and floor_a == floor_b
            and area_a is not None and area_a == area_b and price_a is not None and price_a == price_b)


def _rank_key(item: Item) -> tuple[float, int, str, str]:
    """대표 후보 순서: 싼 것 → 지번 있는 것 → 먼저 본 것 → 매물번호."""
    price = _number(item.get("priceManwon"))
    return (price if price is not None else float("inf"), 0 if _lot(item) else 1,
            str(item.get("firstSeen") or "9999"), str(item.get("id") or ""))


def _find(parent: dict[str, str], key: str) -> str:
    """묶음의 뿌리(유니온-파인드)."""
    while parent[key] != key:
        parent[key] = parent[parent[key]]
        key = parent[key]
    return key


def mark_duplicates(items: list[Item]) -> int:
    """매매 매물 목록에 dupGroup·dupRank 를 붙인다. 붙인 묶음 수를 돌려준다.

    Args:
        items: publish_site 의 villa 항목(id·dong·type·floorNo·areaSqm·priceManwon·detail.jibun).

    Returns:
        2건 이상인 묶음 수.
    """
    by_dong: dict[str, list[Item]] = {}
    for item in items:
        if item.get("id"):
            by_dong.setdefault(str(item.get("dong") or ""), []).append(item)
    parent = {item["id"]: item["id"] for item in items if item.get("id")}
    # 묶음마다 아는 지번. 지번 없는 매물을 사이에 두고 지번이 다른 두 집이 이어지는 것을 막는다(사당동 300-65·316-290 사례).
    lots = {item["id"]: _lot(item) for item in items if item.get("id")}
    for members in by_dong.values():
        for index, first in enumerate(members):
            for second in members[index + 1:]:
                if not same_listing(first, second):
                    continue
                root_a, root_b = _find(parent, first["id"]), _find(parent, second["id"])
                if root_a == root_b or (lots[root_a] and lots[root_b] and lots[root_a] != lots[root_b]):
                    continue
                parent[root_b] = root_a
                lots[root_a] = lots[root_a] or lots[root_b]
    groups: dict[str, list[Item]] = {}
    for item in items:
        if item.get("id"):
            groups.setdefault(_find(parent, item["id"]), []).append(item)
    count = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=_rank_key)
        name = GROUP_PREFIX + str(members[0]["id"]).split(":", 1)[-1]
        for rank, member in enumerate(members):
            member["dupGroup"] = name
            member["dupRank"] = rank
        count += 1
    logger.info("중복 매물 묶음 %d개", count)
    return count
