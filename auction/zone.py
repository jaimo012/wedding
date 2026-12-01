"""경매 물건의 정비구역 판정 — 공공 지도 1차 → 남은 것만 재개발닷컴 지번 검색(2026-12-01 알파 결정).

순서(재개발닷컴 봇 검사 위험 최소):
1. 1차 탈락·내 판단 탈락은 보지 않는다.
2. 공공 지도(서울시 공식 지도·국토부 지도, auction.zone_map)로 '안'이면 확정 — 재개발닷컴 생략.
3. 남은 물건 중 임차인 문제 없는 것만 재개발닷컴에 묻는다(auction.zone_gate):
   특수태그 없는 물건 먼저, 그다음 법원 문서로 임차인 문제 없음이 확인된 물건. 각각 매각기일 빠른 순.
   경매는 매매보다 먼저 하루 공용 한도(naver_land.jaegebal_budget)를 쓴다.
4. 아직 차례가 아닌 물건(임차인 확인 전)은 저장된 결과만 쓰고, 없으면 '재개발닷컴 확인' + 미룬 이유.
재개발닷컴 결과: 구역 안이면 이름·유형·단계, 밖이면 같은 동에 초기 구역이 있으면 '초기구역 같은 동', 없으면 '밖'.
today77 수집 끝·법원 문서 뒤(2차)·낮 재시도에서 돌고, 따로도 돌릴 수 있다:
  .venv\\Scripts\\python.exe -m auction.zone --input data\\auction\\candidates_20261201.csv
"""
from __future__ import annotations

import argparse
import csv
import logging
import sys
from pathlib import Path
from typing import Any, Callable

from auction.zone_gate import load_analysis, tenant_cleared, waiting_reason
from naver_land.jaegebal_lookup import VERDICT_IN, VERDICT_OUT, lot_key, open_lookup
from naver_land.zone_tag import (
    STAGE_EARLY, VERDICT_CHECK_SITE, VERDICT_EARLY_SAME_DONG, VERDICT_INSIDE, VERDICT_OUTSIDE, classify_stage, load_early_zones,
)

AUCTION_ZONE_COLUMNS = ("지번", "구역판정", "구역명", "구역유형", "구역단계", "단계구분", "매수주의", "재개발닷컴링크", "구역근거", "토지이용계획", "발표후보지",
                        "가까운역", "역거리m", "역보다높이m", "접근판정", "접근사유")
NO_SIGNAL = "재개발 관련 지정 없음"
WEAK_MARK = "(존치구역일 수 있음)"
SOURCE_LANDUSE = "토지이용계획(브이월드 공식)"
SOURCE_JAEGEBAL = "재개발닷컴 지번 확인"

log = logging.getLogger("auction.zone")


def zone_fields(result: dict[str, Any], zone_info: dict[str, str] | None, early: list[str]) -> dict[str, str]:
    """재개발닷컴 조회 결과 → 경매 행의 구역 칸."""
    fields = {"지번": result.get("지번", ""), "구역명": "", "구역유형": "", "구역단계": "", "단계구분": "", "매수주의": "",
              "재개발닷컴링크": "", "구역근거": ""}
    if result.get("주소번호"):
        zone_id = result.get("구역번호")
        fields["재개발닷컴링크"] = (f"https://jaegebal.com/develops/{zone_id}/addresses/{result['주소번호']}" if zone_id
                                else f"https://jaegebal.com/addresses/{result['주소번호']}")
    if result.get("판정") == VERDICT_IN:
        info = zone_info or {}
        fields.update({"구역판정": VERDICT_INSIDE, "구역명": info.get("이름") or result.get("구역이름", ""),
                       "구역유형": info.get("유형", ""), "구역단계": info.get("단계", ""), "구역근거": SOURCE_JAEGEBAL})
        fields["단계구분"], fields["매수주의"] = classify_stage(fields["구역유형"], fields["구역단계"])
    elif result.get("판정") == VERDICT_OUT:
        fields["구역판정"] = VERDICT_EARLY_SAME_DONG if early else VERDICT_OUTSIDE
        fields["단계구분"] = STAGE_EARLY if early else ""
        fields["구역근거"] = SOURCE_JAEGEBAL
    else:
        fields["구역판정"] = VERDICT_CHECK_SITE
    return fields


def strong_landuse(row: dict[str, Any]) -> list[str]:
    """토지이용계획 칸에서 '안'의 근거가 되는 지정만(재정비촉진지구처럼 존치를 덮는 약한 신호는 뺀다)."""
    text = str(row.get("토지이용계획") or "")
    if not text or text == NO_SIGNAL:
        return []
    return [part for part in text.split(" · ") if part and WEAK_MARK not in part]


def lookup_order(row: dict[str, Any]) -> tuple[int, int, str]:
    """재개발닷컴 조회 순서 — 특수태그 없는 물건 먼저(0), 임차인 태그 물건 뒤(1).
    같은 묶음 안에서는 2026-12-01 알파 규칙('공공 데이터나 재개발닷컴 중 하나라도 안이면 살림')에 맞춰
    살지 죽을지 재개발닷컴에 달린 물건 먼저: 발표 후보지 근처(0) → 나머지(1) → 토지이용계획으로 이미 살아 있는 물건(2).
    그다음 매각기일 빠른 순."""
    if strong_landuse(row):
        tier = 2
    elif row.get("발표후보지"):
        tier = 0
    else:
        tier = 1
    return (1 if row.get("1차판정") == "권리확인" else 0, tier, str(row.get("매각기일") or "9999"))


def apply_public_data(fields: dict[str, str], row: dict[str, Any]) -> dict[str, str]:
    """재개발닷컴 결과가 '밖'이거나 아직 없어도 토지이용계획에 재개발 지정이 있으면 '안'으로 살린다(하나라도 안이면 살림)."""
    strong = strong_landuse(row)
    if not strong or fields.get("구역판정") == VERDICT_INSIDE:
        return fields
    jaegebal_out = fields.get("구역판정") in (VERDICT_OUTSIDE, VERDICT_EARLY_SAME_DONG)
    fields.update({
        "구역판정": VERDICT_INSIDE, "구역명": fields.get("구역명", ""), "구역유형": "",
        "구역단계": " · ".join(strong), "단계구분": "", "매수주의": "",
        "구역근거": SOURCE_LANDUSE + (" — 재개발닷컴엔 없음" if jaegebal_out else " — 재개발닷컴 미확인"),
    })
    return fields


def apply_access(targets: list[dict[str, Any]], map_zoner: Any, access_judge: Any, counts: dict[str, int]) -> list[dict[str, Any]]:
    """역 접근성·언덕 기준(naver_land.access, 2026-12-02 알파 피드백) — 탈락이면 1차판정을 '탈락'으로 바꾸고 조회 대상에서 뺀다."""
    geocoder = getattr(map_zoner, "geocoder", None)
    if access_judge is None or geocoder is None:
        return targets
    if access_judge == "auto":
        from naver_land.access import AccessJudge

        access_judge = AccessJudge()
    probes = []
    for row in targets:
        point = geocoder.geocode(str(row.get("주소") or "")) or {}
        probes.append({"지역": row.get("지역", ""), "위도": point.get("lat", ""), "경도": point.get("lng", "")})
    results = access_judge.judge_rows(probes)
    access_judge.save()
    kept = []
    for row, result in zip(targets, results):
        row.update({k: v for k, v in result.items() if k != "입주권확인"})
        if result["접근판정"] == "탈락":
            row["1차판정"] = "탈락"
            row["판정사유"] = " · ".join(x for x in (row.get("판정사유", ""), result["접근사유"]) if x)
            counts["탈락(역·언덕)"] = counts.get("탈락(역·언덕)", 0) + 1
        else:
            kept.append(row)
    return kept


def tag_auction_rows(
    rows: list[dict[str, Any]],
    map_zoner: Any | None = None,
    analysis_of: Callable[[str], dict[str, Any] | None] = load_analysis,
    dropped: set[str] | None = None,
    lookup_factory: Callable[[], Any] = open_lookup,
    access_judge: Any = "auto",
) -> dict[str, int]:
    """탈락이 아닌 물건에 구역 칸을 채운다(행을 그대로 고친다). 판정별 개수를 돌려준다."""
    if dropped is None:
        from funnel import user_dropped_ids

        dropped = user_dropped_ids()
    if map_zoner is None:
        from auction.zone_map import MapZoner

        map_zoner = MapZoner()
    early_by_dong = load_early_zones()
    counts: dict[str, int] = {}
    targets = [r for r in rows if r.get("1차판정") != "탈락" and f"a:{r.get('사건키')}" not in dropped]
    targets = apply_access(targets, map_zoner, access_judge, counts)
    rest: list[dict[str, Any]] = []
    landuse_text = getattr(map_zoner, "landuse_text", None)
    early_text = getattr(map_zoner, "early_text", None)
    for row in targets:
        if landuse_text:
            row["토지이용계획"] = landuse_text(row)  # 공식 필지 지정(브이월드) — 표시·조회 순서용
        if early_text:
            row["발표후보지"] = early_text(row)  # 서울 신통 후보지·경기 예정구역 발표 목록 근처
        fields = map_zoner.inside_fields(row)
        if fields:
            row.update(fields)
            counts["안(공공 지도)"] = counts.get("안(공공 지도)", 0) + 1
        else:
            rest.append(row)
    map_zoner.save()
    if not rest:
        return counts
    rest.sort(key=lookup_order)
    with lookup_factory() as lookup:
        for row in rest:
            analysis = analysis_of(str(row.get("사건키", ""))) if row.get("1차판정") == "권리확인" else None
            allowed = tenant_cleared(row, analysis)
            address = str(row.get("주소") or "")
            if not lot_key(address):  # 도로명뿐인 주소 → 카카오가 준 지번 주소로 찾는다
                address = getattr(map_zoner, "lot_address", lambda _row: "")(row) or address
            result = lookup.search(address, network=allowed)
            info = lookup.zone(result["구역번호"], network=allowed) if result.get("구역번호") else None
            fields = zone_fields(result, info, early_by_dong.get(row.get("동", ""), []))
            if fields["구역판정"] == VERDICT_CHECK_SITE and not allowed:
                fields["구역단계"] = waiting_reason(row, analysis)
            row.update(apply_public_data(fields, row))
            label = fields["구역판정"] if allowed or fields["구역근거"] else "조회 미룸(임차인 확인 전)"
            counts[label] = counts.get(label, 0) + 1
        log.info("[경매 구역] %s (재개발닷컴 접속 %d회%s)", counts, lookup.requests,
                 " — 봇 검사로 중단" if lookup.blocked else " — 하루 한도 소진" if lookup.exhausted else "")
    return counts


def retag_file(path: Path) -> dict[str, int]:
    """후보 파일을 읽어 구역 칸을 다시 채우고 같은 파일에 쓴다(법원 문서 뒤 2차·낮 재시도)."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        fields = [f for f in (reader.fieldnames or []) if f not in ("위도", "경도", "지번주소", "경계거리m")]
        rows = list(reader)
    counts = tag_auction_rows(rows)
    out_fields = fields + [c for c in AUCTION_ZONE_COLUMNS if c not in fields]
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=out_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return counts


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="경매 후보 파일에 구역 판정 붙이기(공공 지도 → 재개발닷컴)")
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args(argv)
    counts = retag_file(args.input)
    print(f"[경매 구역] {counts} → {args.input}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
