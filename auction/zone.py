"""경매 물건의 정비구역 판정 — 재개발닷컴 지번 검색(알파가 눈으로 하던 방식)을 자동으로 한다.

경매 주소에는 지번이 있으니 좌표 변환(카카오 등) 없이 재개발닷컴 검색창에 지번을 넣어 본다(naver_land.jaegebal_lookup).
- 구역 안: 구역 이름·사업 유형·진행 단계까지 읽고, 단계로 초기·중기·후기와 매수 주의를 붙인다.
- 구역 밖: 같은 동에 초기 구역(연번부여 등)이 있으면 '초기구역 같은 동', 없으면 '밖'.
- 지번을 못 뽑은 주소(도로명만)·검색 실패: '재개발닷컴 확인'(사람이 확인).
today77 수집 끝에 자동으로 돌고, 이미 만든 후보 파일에도 따로 돌릴 수 있다:
  .venv\\Scripts\\python.exe -m auction.zone --input data\\auction\\candidates_20261201.csv
"""
from __future__ import annotations

import argparse
import csv
import logging
import sys
from pathlib import Path
from typing import Any

from naver_land.jaegebal_lookup import VERDICT_IN, VERDICT_OUT, open_lookup
from naver_land.zone_tag import (
    STAGE_EARLY, VERDICT_CHECK_SITE, VERDICT_EARLY_SAME_DONG, VERDICT_INSIDE, VERDICT_OUTSIDE, classify_stage, load_early_zones,
)

AUCTION_ZONE_COLUMNS = ("지번", "구역판정", "구역명", "구역유형", "구역단계", "단계구분", "매수주의", "재개발닷컴링크")

log = logging.getLogger("auction.zone")


def zone_fields(result: dict[str, Any], zone_info: dict[str, str] | None, early: list[str]) -> dict[str, str]:
    """재개발닷컴 조회 결과 → 경매 행의 구역 칸."""
    fields = {"지번": result.get("지번", ""), "구역명": "", "구역유형": "", "구역단계": "", "단계구분": "", "매수주의": "",
              "재개발닷컴링크": ""}
    if result.get("주소번호"):
        zone_id = result.get("구역번호")
        fields["재개발닷컴링크"] = (f"https://jaegebal.com/develops/{zone_id}/addresses/{result['주소번호']}" if zone_id
                                else f"https://jaegebal.com/addresses/{result['주소번호']}")
    if result.get("판정") == VERDICT_IN:
        info = zone_info or {}
        fields.update({"구역판정": VERDICT_INSIDE, "구역명": info.get("이름") or result.get("구역이름", ""),
                       "구역유형": info.get("유형", ""), "구역단계": info.get("단계", "")})
        fields["단계구분"], fields["매수주의"] = classify_stage(fields["구역유형"], fields["구역단계"])
    elif result.get("판정") == VERDICT_OUT:
        fields["구역판정"] = VERDICT_EARLY_SAME_DONG if early else VERDICT_OUTSIDE
        fields["단계구분"] = STAGE_EARLY if early else ""
    else:
        fields["구역판정"] = VERDICT_CHECK_SITE
    return fields


def tag_auction_rows(rows: list[dict[str, Any]]) -> dict[str, int]:
    """탈락이 아닌 물건에 구역 칸을 채운다. 판정별 개수를 돌려준다."""
    early_by_dong = load_early_zones()
    counts: dict[str, int] = {}
    targets = [r for r in rows if r.get("1차판정") != "탈락"]
    if not targets:
        return counts
    with open_lookup() as lookup:
        for row in targets:
            result = lookup.search(row.get("주소", ""))
            info = lookup.zone(result["구역번호"]) if result.get("구역번호") else None
            row.update(zone_fields(result, info, early_by_dong.get(row.get("동", ""), [])))
            counts[row["구역판정"]] = counts.get(row["구역판정"], 0) + 1
        log.info("[경매 구역] %s (재개발닷컴 화면 요청 %d회)", counts, lookup.requests)
    return counts


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="경매 후보 파일에 재개발닷컴 구역 판정 붙이기")
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args(argv)
    with args.input.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        fields = [f for f in (reader.fieldnames or []) if f not in ("위도", "경도", "지번주소", "경계거리m")]
        rows = list(reader)
    counts = tag_auction_rows(rows)
    out_fields = fields + [c for c in AUCTION_ZONE_COLUMNS if c not in fields]
    with args.input.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=out_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"[경매 구역] {counts} → {args.input}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
