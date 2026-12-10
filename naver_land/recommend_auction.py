"""경매 추천 — '매물 추천해줘'에 경매도 같이 넣는다(2026-12-07 알파 "경매도 당연 포함이야").

후보: data/auction/candidates_YYYYMMDD.csv 의 가장 최근 파일. 매매 카드와 같은 모양의 게시판 카드(공개용)를 만든다.
거르는 순서(하나라도 걸리면 뺀다): 내 판단 탈락·1차 탈락 → 이미 판단(--skip-decided) → 구역 '안' 아님
  → 구역 제외(철회·보존형·작은 단독 사업) → 사업 규모 작음 → 인수 위험 특수물건(대항력·HUG·선순위)
  → 역·언덕 탈락 → 매각기일 지남 → 1층 → 최저가가 매수가 상한 초과 → 매수 제한 '불가' → 현금 부족
경매 주소는 법원 공개라 카드에 그대로 싣는다. 예산 숫자는 싣지 않는다('여유'·'빠듯'만).
"""
from __future__ import annotations

import csv
import logging
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

from naver_land.feedback_rules import load_candidates, stale_item
from naver_land.recommend_post import ROADVIEW_URL, TIGHT_CASH_MANWON
from naver_land.recommend_rules import SALE_NO, cash_needed, cautions, sale_rule, zone_flags
from naver_land.zone_size import find_size, general_sale_item, load_sizes, size_verdict

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
AUCTION_DIR = PROJECT_ROOT / "data" / "auction"
COURT_SEARCH = "https://www.courtauction.go.kr/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ159M00.xml"
ZONE_IN = "안"
RISKY_TAG = re.compile(r"대항력|HUG|선순위|인수")  # 낙찰자가 보증금을 떠안을 수 있는 표시 — 실거주 일정과 충돌
LEASE_REGISTERED = "임차권등기"
LEASE_CAUTION = "임차권등기 — 매각물건명세서로 대항력·배당요구를 확인하기 전엔 들어가지 마"
WON_PER_MANWON = 10_000
SQM_PER_PYEONG = 3.3058
TierOf = Callable[[str, Optional[float], Optional[float]], int]
ZONE_SIZES = load_sizes()  # config/zone_size.json
EARLY_CANDIDATES = load_candidates()  # 후보지 선정일(장기 미진 기준)


def latest_candidates(directory: Path = AUCTION_DIR) -> Optional[Path]:
    """가장 최근 경매 후보 파일. 없으면 None."""
    files = sorted(directory.glob("candidates_2*.csv")) if directory.exists() else []
    return files[-1] if files else None


def load_rows(path: Optional[Path]) -> list[dict[str, str]]:
    """후보 파일을 읽는다. 없거나 못 읽으면 빈 목록(경고)."""
    if path is None:
        log.warning("경매 후보 파일 없음 — 경매는 이번 추천에서 빠짐")
        return []
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))
    except OSError as error:
        log.warning("경매 후보 파일을 못 읽음 %s: %s", path, error)
        return []


def card_no(case_key: str) -> str:
    """게시판 주소(#/글/번호)에 쓸 번호 — '#' 은 주소에서 깨져서 '_' 로 바꾼다."""
    return case_key.replace("#", "_")


def _number(value: Any) -> Optional[float]:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _tags(row: dict[str, str]) -> list[str]:
    return [tag for tag in str(row.get("특수태그") or "").split("|") if tag]


def _zone_text(row: dict[str, str]) -> str:
    return " ".join(str(row.get(k) or "") for k in ("지역", "동", "구역명", "구역유형", "구역단계"))


def drop_reason(row: dict[str, str], rules: dict[str, Any], today: date) -> str:
    """추천에서 뺄 이유(없으면 빈 글). 내 판단·이미 판단은 pick_auctions 가 먼저 본다."""
    if row.get("구역판정") != ZONE_IN:
        return "구역 '안' 아님(확인 대기 포함)"
    zone_drop, _ = zone_flags(_zone_text(row), row.get("구역명", ""), row.get("구역유형", ""))
    if zone_drop:
        return "구역 제외(철회·보존형·작은 단독 사업)"
    if size_verdict(find_size(_zone_text(row), ZONE_SIZES), rules).drop:
        return "사업 규모 작음(세대수 기준)"
    if any(RISKY_TAG.search(tag) for tag in _tags(row)):
        return "인수 위험 특수물건(대항력·HUG·선순위)"
    if row.get("접근판정") == "탈락":
        return "역·언덕 탈락"
    if str(row.get("매각기일") or "") < today.isoformat():
        return "매각기일 지남"
    if rules.get("1층제외") and str(row.get("층") or "") == "1":
        return "1층"
    lowest = (_number(row.get("최저가")) or 0) / WON_PER_MANWON
    if lowest > rules["매수가상한만원"]["구축"]:
        return "최저가가 매수가 상한 초과"
    if sale_rule(row.get("구역유형", ""), row.get("구역단계", ""), [], row.get("구역명", ""))[0] == SALE_NO:
        return "매수 제한 불가"
    if cash_needed(lowest, None, rules)["남는현금"] < 0:
        return "현금 부족"
    return ""


def public_card(row: dict[str, str], rules: dict[str, Any], tier: int, today: date,
                point: Optional[tuple[float, float]] = None) -> dict[str, Any]:
    """경매 후보 한 줄 → 게시판 카드(매매 카드와 같은 칸 + kind·auction 칸)."""
    key = row["사건키"]
    lowest = int((_number(row.get("최저가")) or 0) // WON_PER_MANWON)
    name, kind, stage = row.get("구역명", ""), row.get("구역유형", ""), row.get("구역단계", "")
    sale, sale_reasons = sale_rule(kind, stage, [], name) if row.get("구역판정") == ZONE_IN else ("해당 없음", ["구역 밖"])
    size_entry = find_size(_zone_text(row), ZONE_SIZES)
    size = size_verdict(size_entry, rules)
    general = general_sale_item(size_entry, rules)
    stale = stale_item(name, stage, today, EARLY_CANDIDATES, rules)
    items = [item for item in (size.item, general, stale) if item]
    fails = int(_number(row.get("유찰횟수")) or 0)
    station = f"{row.get('가까운역', '')} {row.get('역거리m', '?')}m".strip()
    pros = [f"{station}, 역보다 {row.get('역보다높이m', '?')}m"] + [text for points, text in items if points > 0]
    if fails:
        pros.append(f"유찰 {fails}회 — 최저가가 감정가의 {row.get('최저가율%', '?')}%")
    tags = _tags(row)
    caution_list = cautions(name, kind, stage) + zone_flags(_zone_text(row), name, kind)[1]
    if LEASE_REGISTERED in tags:
        caution_list.append(LEASE_CAUTION)
    if general:
        caution_list.append(general[1])
    left = cash_needed(lowest, None, rules)["남는현금"]
    land = _number(row.get("토지평"))
    return {
        "id": f"a:{key}", "no": card_no(key), "kind": "auction", "rank": 0, "tier": tier, "score": sum(p for p, _ in items),
        "title": f"{str(row.get('지역', '')).split(' ')[-1]} {row.get('동', '')}", "region": row.get("지역", ""),
        "price": lowest, "link": COURT_SEARCH,
        "roadview": ROADVIEW_URL.format(lat=point[0], lng=point[1]) if point else "",
        "auction": {"court": row.get("법원", ""), "case": row.get("사건번호", ""),
                    "item": row.get("물건번호") or key.partition("#")[2], "saleDate": row.get("매각기일", ""),
                    "appraisal": int((_number(row.get("감정가")) or 0) // WON_PER_MANWON),
                    "status": f"{row.get('상태', '')} · 유찰 {fails}회 · 감정가의 {row.get('최저가율%', '?')}%",
                    "address": row.get("주소", "")},
        "home": {"area": row.get("건물㎡"), "rooms": None, "baths": None, "dir": "", "floor": row.get("층"), "elevator": None},
        "building": {"year": None, "structure": "", "households": None, "parking": "",
                     "share": round(land * SQM_PER_PYEONG, 1) if land else None},
        "place": {"station": row.get("가까운역", ""), "dist": row.get("역거리m", ""), "climb": row.get("역보다높이m", ""),
                  "access": row.get("접근판정", ""), "accessNote": row.get("접근사유", "")},
        "zone": {"name": name or "구역 밖", "type": kind, "stage": stage,
                 "basis": row.get("구역근거") or "재개발닷컴 지번 조회"},
        "zoneVerdict": row.get("구역판정", ""),
        "sale": {"verdict": sale, "reasons": sale_reasons},
        "moveIn": {"tenant": "권리 확인" if tags else "확인 필요", "when": "잔금·인도 뒤", "verdict": "확인 필요",
                   "basis": " / ".join(tags) or "매각물건명세서로 점유자 확인"},
        "budget": "빠듯" if left < TIGHT_CASH_MANWON else "여유",
        "pros": pros, "cons": [text for points, text in items if points <= 0], "checks": ["엘리베이터·연식(감정평가서)", "점유자·임차인(매각물건명세서)"],
        "value": {}, "cautions": caution_list, "sameZone": [],
        "verdict": "", "line": "", "memo": "", "answers": [], "_lot": "",
    }


def pick_auctions(rules: dict[str, Any], today: date, quotas: dict[int, int], tier_of: TierOf,
                  rows: list[dict[str, str]], dropped: set[str], decisions: dict[str, str],
                  skip_decided: bool = False, only: Optional[set[str]] = None,
                  geocode: Optional[Callable[[str], Optional[tuple[float, float]]]] = None) -> tuple[list[dict[str, Any]], Counter]:
    """경매 추천 카드(군 순서 → 매각기일 순, 군마다 quotas 개수) + 뺀 이유별 개수.
    only 를 주면 그 사건키(또는 '#'→'_' 번호)만 보고, 기준에서 빠지는 이유는 경고로 붙인다."""
    counts: Counter = Counter()
    kept: list[tuple[dict[str, str], str]] = []
    for row in rows:
        key = str(row.get("사건키") or "")
        if only is not None and key not in only and card_no(key) not in only:
            continue
        if f"a:{key}" in dropped or row.get("1차판정") == "탈락":
            counts["내 판단·1차 탈락"] += 1
            continue
        if skip_decided and decisions.get(f"a:{key}"):
            counts["이미 판단한 매물(검토·보류)"] += 1
            continue
        reason = drop_reason(row, rules, today)
        if reason and only is None:
            counts[reason] += 1
            continue
        kept.append((row, reason))
    cards = []
    for row, reason in kept:
        point = geocode(row.get("주소", "")) if geocode else None
        tier = tier_of(row.get("지역", ""), *(point or (None, None)))
        card = public_card(row, rules, tier, today, point)
        if reason:
            card["cautions"] = [f"추천 기준에선 빠지는 물건 — {reason}"] + card["cautions"]
        cards.append(card)
    counts["추천 후보"] = len(cards)
    cards.sort(key=lambda c: (c["tier"], c["auction"]["saleDate"]))
    taken: Counter = Counter()
    picked = []
    for card in cards:
        if only is not None or taken[card["tier"]] < quotas.get(card["tier"], 0):
            taken[card["tier"]] += 1
            picked.append(card)
    return picked, counts
