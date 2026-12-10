"""매물 추천 — 알파가 '추천해줘' 할 때 같은 양식(추천 카드)으로 답하기 위한 사실 정리기(2026-12-02 알파 요청).

거르는 순서(하나라도 걸리면 뺀다. 뺀 이유별 개수는 보고서 맨 아래):
  내 판단 탈락 → 1차 탈락 → 내가 제외한 곳(같은 건물·구역·바로 옆, naver_land.excluded_places) → 최종 구역 '안' 아님(공공 데이터·재개발닷컴 하나라도 '안' 규칙) → 상세 탈락·미수집
  → 역·언덕 탈락 → 매수가 상한 초과 → 1층 → 매수 제한 '불가'(도공복·조합설립 뒤 모아·가로 등) → 입주 '일정 밖' → 매도인이 세입자로 남는 조건
남은 매물은 지역 군(서울 1군 → 은평·노원·성북·관악 2군 → 경기 3군) 먼저, 같은 군 안에서 점수(naver_land.recommend_rules.score_items) 순.
판단(한 줄 결론·구역 조사)은 Chatty 가 카드를 보고 덧붙인다 — 여기서는 사실과 규칙 결과만 낸다.
실행: .venv\\Scripts\\python.exe -m naver_land.recommend [--per-tier 3]  → reports/recommend_YYYY-MM-DD.md
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from naver_land.excluded_places import dropped_places, place_reason
from naver_land.move_in import move_in
from naver_land.price_analysis import analyze, zone_land_medians
from naver_land.recommend_card import TIER_NAMES, render_report
from naver_land.recommend_post import next_post_id, save_post
from naver_land.recommend_rules import (SALE_NO, SELLER_STAYS_CAUTION, SELLER_STAYS_REASON, cash_needed, cautions, hill_caution, small_land_caution,
                                        housing_problem, load_rules, region_tier, sale_rule, score_items, seller_stays, zone_flags)
from naver_land.feedback_rules import load_candidates, old_building_item, stale_item
from naver_land.zone_size import find_size, general_sale_item, load_sizes, size_verdict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VILLA = PROJECT_ROOT / "data" / "villa"
REPORT_DIR = PROJECT_ROOT / "reports"

log = logging.getLogger("recommend")
UNCONFIRMED_CAUTION = ("구역 미확인 — 같은 동에 신통 후보지가 있을 뿐 이 집이 구역 안인지는 아직 몰라. "
                       "'주소 복사'로 재개발닷컴에서 확인해 줘(안/밖을 피드백 의견에 남기면 반영할게).")
ZONE_SIZES = load_sizes()  # config/zone_size.json — 구역별 기존·계획 세대수(사람이 조사해 넣음)
OLD_BUILDING_CAUTION = "1992년 이전 건물 — 실거주가 어려울 만큼 낡았을 수 있어. 현장에서 내부 노후부터 확인해(알파 기준)."
EARLY_CANDIDATES = load_candidates()  # data/early/seoul_candidates.csv — 후보지 선정일(장기 미진 기준)


def _json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, json.JSONDecodeError) as error:
        log.warning("못 읽음 %s: %s", path.name, error)
        return {}


def _year(detail: dict[str, Any]) -> int | None:
    try:
        return int(float(str(detail.get("사용승인연도"))))
    except (TypeError, ValueError):
        return None


def zone_info(row: dict[str, Any], jaegebal: dict[str, Any], signals: list[str]) -> dict[str, str]:
    """구역 이름·유형·단계와 '안'이라고 본 근거. 후보 칸이 비면 재개발닷컴 결과로 채운다."""
    basis = []
    if row.get("구역판정") == "안":
        basis.append("공공 지도(서울시·국토부)")
    if signals:
        basis.append("토지이용계획(" + ", ".join(signals) + ")")
    if jaegebal.get("판정") == "안":
        basis.append("재개발닷컴")
    return {"이름": row.get("구역명") or jaegebal.get("구역명", ""), "유형": row.get("구역유형") or jaegebal.get("유형", ""),
            "단계": row.get("구역단계") or jaegebal.get("단계", ""), "근거": " + ".join(basis) or "근거 없음"}


def tier_station_points(rules: dict[str, Any]) -> dict[str, tuple[float, float]]:
    """'1군역' 좌표(역 저장본 → 없으면 카카오 검색 후 저장). 못 찾은 역은 빠진다(로그)."""
    tiers = rules.get("지역군") or {}
    names = (tiers.get("역예외") or {}).get("역") or tiers.get("1군역", [])
    if not names:
        return {}
    from naver_land.access import AccessJudge

    judge = AccessJudge()
    points = {name: judge.station_point(name) for name in names}
    judge.save()
    for name in [n for n, point in points.items() if not point]:
        log.warning("1군역 좌표 못 찾음: %s — 이 역 인근 1군 예외는 이번에 빠진다", name)
    return {name: point for name, point in points.items() if point}


def station_distances(row: dict[str, Any], points: dict[str, tuple[float, float]]) -> dict[str, float]:
    from naver_land.early_list import distance_m

    try:
        lat, lng = float(row.get("위도") or ""), float(row.get("경도") or "")
    except ValueError:
        return {}
    return {name: distance_m(lat, lng, *point) for name, point in points.items()}


def build_card(row: dict[str, Any], detail: dict[str, Any], jaegebal: dict[str, Any], signals: list[str],
               roadview: dict[str, Any], feedback: str, rules: dict[str, Any], today: date,
               tier_points: dict[str, tuple[float, float]] | None = None,
               zone_medians: dict[str, tuple[float, int]] | None = None) -> dict[str, Any]:
    """한 매물의 카드 자료(거르기 전). 거르기는 drop_reason 이 한다."""
    year = _year(detail)
    price = float(row.get("가격(만원)") or 0)
    zone = zone_info(row, jaegebal, signals)
    sale, sale_reasons = sale_rule(zone["유형"], zone["단계"], signals, zone["이름"])
    card = {"row": row, "detail": detail, "구역": zone, "매수제한": sale, "매수제한사유": sale_reasons, "기준일": today.isoformat(),
            "군": region_tier(row.get("지역", ""), rules, station_distances(row, tier_points or {})), "연식": year, "최근연식기준": rules["최근연식_사용승인연도"], "가격": price,
            "돈": cash_needed(price, year, rules), "입주": move_in(detail, date.fromisoformat(rules["입주마감"]), today),
            "비선호역": rules.get("비선호역", []), "로드뷰등급": roadview.get("등급", ""), "로드뷰평": roadview.get("평", ""), "피드백": feedback}
    card["경고"] = cautions(zone["이름"], zone["유형"], zone["단계"]) + small_land_caution(detail.get("대지지분㎡"), rules)
    card["경고"] += hill_caution(row.get("역보다높이m"))  # 2026-12-10 알파 기준 ②
    card["매도인잔류"] = seller_stays(detail)  # 2026-12-10 알파 기준 ①: '조건'은 drop_reason 이 뺀다
    if card["매도인잔류"] == "선택":
        card["경고"].append(SELLER_STAYS_CAUTION)
    text = " ".join(str(v or "") for v in (row.get("지역"), row.get("동"), zone["이름"], zone["유형"], zone["단계"], row.get("구역명"), row.get("구역단계"), row.get("같은동 초기구역")))
    card["구역제외"], zone_warnings = zone_flags(text, zone["이름"], zone["유형"])
    card["경고"] += zone_warnings  # 지주택·신탁 시행자 지정 등(config/zone_notes.json)
    card["가격분석"] = analyze(price, row.get("전용㎡"), detail.get("대지지분㎡"), (zone_medians or {}).get(zone["이름"]))
    card["점수항목"] = score_items(row, detail, card)
    # 세대수는 이 집의 구역 글에서만 찾는다 — '같은 동 초기구역'만으로 남의 구역 숫자를 받으면 안 된다
    zone_text = " ".join(str(v or "") for v in (row.get("지역"), row.get("동"), zone["이름"], zone["유형"], zone["단계"], row.get("구역명")))
    size_entry = find_size(zone_text, ZONE_SIZES)
    size = size_verdict(size_entry, rules)  # 2026-12-07 알파: 계획·기존 세대수 기준
    card["규모제외"], card["세대수앎"] = size.drop, size.known
    if size.item:
        card["점수항목"].append(size.item)
    general = general_sale_item(size_entry, rules)  # 2026-12-07 알파: 일반분양 20% 미만 감점 + 경고
    if general:
        card["점수항목"].append(general)
        card["경고"].append(general[1])
    # 2026-12-07 알파 '2번 3번 반영': ② 선정 뒤 24개월+ 초기 단계 감점 ③ 1992년 이전 건물 감점(카드 위 경고도 짧게)
    stale = stale_item(zone["이름"], zone["단계"], today, EARLY_CANDIDATES, rules)
    old = old_building_item(year, detail.get("구조", ""), rules)
    card["점수항목"] += [item for item in (stale, old) if item]
    if old:
        card["경고"].append(OLD_BUILDING_CAUTION)
    card["점수"] = sum(points for points, _ in card["점수항목"])
    return card


TENANT_OK_MONTHS: int = 4  # 세입자가 있어도 오늘부터 이 개월 안에 입주 가능하면 살린다(2026-12-03 알파 "내년 4월 이전")


def move_in_soon(card: dict[str, Any], rules: dict[str, Any]) -> bool:
    """세입자 있는 매물이 '오늘 + N개월' 안에 입주 가능한지. 입주가능이 'YYYY-MM' 이 아니면(만기 모름 등) False."""
    when = str(card["입주"].get("입주가능") or "")
    try:
        year, month = int(when[:4]), int(when[5:7])
    except ValueError:
        return False
    today = date.fromisoformat(str(card.get("기준일") or date.today().isoformat()))
    months = int(rules.get("세입자_입주허용개월", TENANT_OK_MONTHS))
    limit = today.year * 12 + today.month - 1 + months  # 오늘 달 + N개월(그 달까지 포함)
    return year * 12 + month - 1 <= limit


def decided_zone(no: str, row: dict[str, Any], zone: str, places: list[Any]) -> bool:
    """이 매물이 알파가 이미 검토·보류한 매물과 같은 구역(공통 이름·2km 넘는 곳 제외)이거나 같은 건물(20m 안)인지."""
    from naver_land.excluded_places import SAME_BUILDING_M, _float, distance_m, same_zone
    lat, lng = _float(row.get("위도")), _float(row.get("경도"))
    for place in places:
        if place.no == no:
            continue
        gap = distance_m(lat, lng, place.lat, place.lng)
        if same_zone(zone, place.zone, gap) or (gap is not None and gap <= SAME_BUILDING_M):
            return True
    return False


def drop_reason(card: dict[str, Any], rules: dict[str, Any]) -> str:
    """추천에서 뺄 이유(없으면 빈 글). 1차 거르기(구역·상세·탈락)는 pick 이 먼저 한다."""
    row = card["row"]
    if card.get("구역제외"):
        return "구역 제외(철회·보존형·작은 단독 사업)"
    if card.get("규모제외"):
        return "사업 규모 작음(세대수 기준)"
    if housing_problem(card["detail"]):
        return "주택 아님(근생·오피스텔)"
    if row.get("접근판정") == "탈락":
        return "역·언덕 탈락"
    cap = rules["매수가상한만원"]["최근연식" if card["돈"]["최근연식"] else "구축"]
    if card["가격"] > cap:
        return "매수가 상한 초과"
    if rules.get("1층제외") and (row.get("해당층") == "1" or str(row.get("층", "")).startswith("1/")):
        return "1층"
    if card["매수제한"] == SALE_NO:
        return "매수 제한 불가"
    if card["입주"]["입주판정"] == "일정 밖":
        return "입주 일정 밖"
    if rules.get("매도인잔류제외", True) and card.get("매도인잔류") == "조건":
        return SELLER_STAYS_REASON
    if rules.get("세입자제외", True) and card["입주"].get("세입자") == "있음" and not move_in_soon(card, rules):
        return "세입자 있음"  # 2026-12-03 알파: 세입자 있으면 빼되, 4개월 안에 들어갈 수 있으면 살린다
    if card["돈"]["남는현금"] < 0:
        return "현금 부족"
    return ""


def pick(rules: dict[str, Any], today: date, quotas: dict[int, int],
         skip_decided: bool = False, only: set[str] | None = None,
         allow_unconfirmed: bool = False) -> tuple[list[dict[str, Any]], Counter]:
    """후보 파일에서 추천 카드를 뽑는다 → (군마다 quotas 개수만큼, 군 순서·점수 순 카드, 뺀 이유별 개수)."""
    from funnel import dropped_rows, latest_decisions, user_dropped_ids, villa_zone
    from naver_land.landuse import pnu_of, signals

    with (VILLA / "candidates_latest.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    details, jaegebal = _json(VILLA / "details.json"), _json(VILLA / "jaegebal_zone.json")
    landuse = _json(PROJECT_ROOT / "data" / "geo" / "landuse_cache.json")
    roadview = _json(PROJECT_ROOT / "data" / "roadview" / "notes.json")
    decisions = latest_decisions(_json(PROJECT_ROOT / "data" / "feedback_cache.json").get("rows", []))
    dropped = user_dropped_ids()
    zone_names = {str(r.get("매물번호")): r.get("구역명") or (jaegebal.get(str(r.get("매물번호"))) or {}).get("구역명", "") for r in rows}
    places = dropped_places(dropped_rows(), {str(r.get("매물번호")): r for r in rows}, details, zone_names)
    # 알파가 이미 검토·보류한 매물이 있는 구역 — 새 추천(--skip-decided)에선 그 구역 전체를 건너뛴다(2026-12-04 '구역 단위로 보자')
    decided_rows = [{"id": key, "reasons": []} for key, value in decisions.items() if value in ("검토", "보류")]
    decided_places = dropped_places(decided_rows, {str(r.get("매물번호")): r for r in rows}, details, zone_names) if skip_decided else []
    tier_points = tier_station_points(rules)
    # 같은 구역 대지 평당가 중앙값(호가) — 구역 이름은 후보 칸, 없으면 재개발닷컴 결과
    zone_medians = zone_land_medians(
        (r.get("구역명") or (jaegebal.get(str(r.get("매물번호"))) or {}).get("구역명", ""), r.get("가격(만원)"),
         (details.get(str(r.get("매물번호"))) or {}).get("대지지분㎡")) for r in rows)
    counts: Counter = Counter()
    cards = []
    for row in rows:
        no = str(row.get("매물번호") or "")
        if only is not None and no not in only:
            continue  # Chatty 가 조사 뒤 직접 고른 매물만 글로 낼 때(--only)
        detail = details.get(no) or {}
        found = signals((landuse.get(pnu_of(detail)) or {}).get("지정"))
        if f"v:{no}" in dropped or row.get("1차판정") == "탈락":
            counts["내 판단·1차 탈락"] += 1
            continue
        same_place = place_reason(no, row, str(detail.get("지번") or ""), zone_names.get(no, ""), places)
        if same_place and only is None:
            counts["내가 제외한 곳(같은 건물·구역·바로 옆)"] += 1
            continue
        if skip_decided and decisions.get(f"v:{no}"):
            counts["이미 판단한 매물(검토·보류)"] += 1
            continue
        if skip_decided and decided_zone(no, row, zone_names.get(no, ""), decided_places):
            counts["이미 판단한 구역(검토·보류 매물이 있는 구역)"] += 1
            continue
        unconfirmed = villa_zone(no, row, jaegebal, found) != "안"
        if unconfirmed and not (allow_unconfirmed and (jaegebal.get(no) or {}).get("판정") != "밖"):
            counts["구역 '안' 아님(확인 대기 포함)"] += 1
            continue
        if detail.get("상세판정") not in ("통과", "확인"):
            counts["상세 탈락·미수집"] += 1
            continue
        card = build_card(row, detail, jaegebal.get(no) or {}, found, roadview.get(no) or {}, decisions.get(f"v:{no}", ""), rules, today, tier_points, zone_medians)
        if same_place:  # --only 로 Chatty 가 직접 고른 매물이면 빼지 않고 경고로 보여 준다
            card["경고"] = [same_place] + card["경고"]
        if unconfirmed:  # --unconfirmed: 구역이 아직 확인 안 된 매물(재개발닷컴 확인 부탁용 글)
            card["경고"] = [UNCONFIRMED_CAUTION] + card["경고"]
        reason = drop_reason(card, rules)
        if reason and only is not None:
            # Chatty 가 직접 고른 매물(피드백 답변 글 등)은 빼지 않고 이유를 경고로 보여 준다(2026-12-02)
            card["경고"] = [f"추천 기준에선 빠지는 매물 — {reason}"] + card["경고"]
        elif reason:
            counts[reason] += 1
            continue
        cards.append(card)
    counts["추천 후보"] = len(cards)
    cards.sort(key=lambda c: (c["군"], -c["점수"], c["가격"]))  # 군 순서 먼저(알파 2026-12-02), 같은 군은 점수 순
    return by_tier(one_per_zone(cards, keep_all=only is not None), quotas), counts


def by_tier(cards: list[dict[str, Any]], quotas: dict[int, int]) -> list[dict[str, Any]]:
    """정렬된 카드에서 군마다 정해진 개수만 남긴다(군 순서 유지)."""
    taken: Counter = Counter()
    out = []
    for card in cards:
        if taken[card["군"]] < quotas.get(card["군"], 0):
            taken[card["군"]] += 1
            out.append(card)
    return out


def one_per_zone(cards: list[dict[str, Any]], keep_all: bool = False) -> list[dict[str, Any]]:
    """같은 구역 매물은 점수 가장 높은 1건만 카드로 — 나머지는 그 카드의 '같은구역'(매물번호·가격·점수)에 붙인다.
    keep_all: Chatty 가 직접 고른 목록(--only)이면 묶지 않는다 — 같은 구역 매물 여럿을 각자 카드(중개사 문자 칸 포함)로
    비교하려고 고른 것이라서(2026-12-03 알파 '대조 89 다른 곳 찾아보자')."""
    if keep_all:
        for card in cards:
            card["같은구역"] = []
        return cards
    best: dict[str, dict[str, Any]] = {}
    out = []
    for card in cards:
        key = card["구역"]["이름"] or f"이름 없음:{card['row'].get('매물번호')}"  # 구역 이름이 없으면 묶지 않는다(같은 구역인지 모름)
        if key in best:
            best[key]["같은구역"].append(card)
            continue
        card["같은구역"] = []
        best[key] = card
        out.append(card)
    return out


def auction_picks(rules: dict[str, Any], today: date, quotas: dict[int, int], skip_decided: bool,
                  only: set[str] | None) -> tuple[list[dict[str, Any]], Counter]:
    """경매 추천 카드(2026-12-07 알파 '경매도 당연 포함') — 내 판단·군 기준은 매매와 같다."""
    from funnel import latest_decisions, user_dropped_ids
    from naver_land.kakao import KakaoGeocoder
    from naver_land.recommend_auction import latest_candidates, load_rows, pick_auctions

    tier_points = tier_station_points(rules)
    geocoder = KakaoGeocoder()

    def tier_of(region: str, lat: float | None, lng: float | None) -> int:
        return region_tier(region, rules, station_distances({"위도": lat, "경도": lng}, tier_points))

    def geocode(address: str) -> tuple[float, float] | None:
        found = geocoder.geocode(address) if geocoder.ready else None
        return (found["lat"], found["lng"]) if found else None

    decisions = latest_decisions(_json(PROJECT_ROOT / "data" / "feedback_cache.json").get("rows", []))
    try:
        return pick_auctions(rules, today, quotas, tier_of, load_rows(latest_candidates()), user_dropped_ids(), decisions,
                             skip_decided, only, geocode)
    finally:
        geocoder.save()


def auction_report(cards: list[dict[str, Any]]) -> str:
    """비공개 전체판 맨 아래 경매 절."""
    lines = ["", "## 경매", ""]
    if not cards:
        return "\n".join(lines + ["- 이번 기준을 통과한 경매 없음(뺀 이유는 위 개수의 '경매:' 줄)", ""])
    for card in cards:
        info = card["auction"]
        lines.append(f"- {card['tier']}군 {card['title']} · {info['court']} {info['case']}({info['item']}) · 매각기일 {info['saleDate']}"
                     f" · 최저 {card['price']:,}만 · 감정 {info['appraisal']:,}만 · {card['zone']['name']} {card['zone']['stage']} · 예산 {card['budget']}")
    return "\n".join(lines + [""])


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rules = load_rules()
    parser = argparse.ArgumentParser(description="매물 추천 카드 만들기")
    parser.add_argument("--per-tier", type=int, default=None, help="군마다 이 개수로(안 주면 notes 기준)")
    parser.add_argument("--quotas", default=None, help="군별 개수 '1군,2군,3군,4군' (예: 3,2,1,0)")
    parser.add_argument("--new-post", action="store_true", help="같은 날이라도 새 글로(2026-12-02-2 …)")
    parser.add_argument("--skip-decided", action="store_true", help="알파가 이미 판단(검토·보류)한 매물은 빼고 새 후보만")
    parser.add_argument("--title", default=None)
    parser.add_argument("--unconfirmed", action="store_true", help="--only 와 함께: 구역 미확인 매물도 글에 넣는다(확인 부탁용)")
    parser.add_argument("--only", default=None, help="이 매물번호들만(쉼표) — Chatty 가 조사 뒤 고른 목록으로 글을 낼 때")
    args = parser.parse_args(argv)
    today = date.today()
    quotas = {int(k): int(v) for k, v in (rules.get("군별추천개수") or {"1": 3, "2": 2, "3": 1, "4": 1}).items()}
    if args.per_tier is not None:
        quotas = {tier: args.per_tier for tier in (1, 2, 3, 4)}
    if args.quotas:
        quotas = {tier: int(n) for tier, n in zip((1, 2, 3, 4), args.quotas.split(","))}
    only = set(args.only.split(",")) if args.only else None
    if only:
        quotas = {1: 99, 2: 99, 3: 99, 4: 99}
    cards, counts = pick(rules, today, quotas, args.skip_decided, only, args.unconfirmed)
    auctions, auction_counts = auction_picks(rules, today, quotas, args.skip_decided, only)
    counts.update({f"경매: {reason}": n for reason, n in auction_counts.items()})
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"recommend_{today.isoformat()}.md"
    out.write_text(render_report(cards, counts, rules, today) + auction_report(auctions), encoding="utf-8")
    post = save_post(cards, counts, today, TIER_NAMES, next_post_id(today) if args.new_post else None, args.title, auctions)
    log.info("[추천] 매매 %d건 · 경매 %d건 → %s (비공개 전체판) · %s (게시판 글) / %s", len(cards), len(auctions), out, post, dict(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
