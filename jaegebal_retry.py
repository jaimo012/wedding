"""재개발닷컴 '쉬었다가 다시 조회' — 새벽에 봇 검사로 못 본 지번을 낮에 다시 본다.

2026-12-01 알파 결정: 검사 화면이 떠도 그날 접속을 아예 끊지 않는다. 우회는 하지 않고, 시간을 두고 다시 시도한다.
윈도우 작업 스케줄러가 11시·15시·19시에 돌린다(wedding-jaegebal-retry). 할 일이 없거나 또 막히면 바로 끝난다.
1. 경매: 오늘 후보 중 구역판정이 '재개발닷컴 확인'이고 지번을 뽑을 수 있는 물건만 다시 본다.
2. 매매: naver_land.villa_jaegebal 을 상한 150건으로 돌린다(이미 본 지번은 저장본을 쓴다).
3. 바뀐 게 있으면 사이트를 다시 만들어 올린다(daily.publish_site).
"""
from __future__ import annotations

import csv
import logging
import subprocess
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
PYTHON = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"

log = logging.getLogger("jaegebal_retry")


def retry_auctions() -> int:
    """'재개발닷컴 확인'인 경매 중 지번이 있는 것만 다시 본다. 고친 건수를 돌려준다."""
    from auction.zone import zone_fields
    from naver_land.jaegebal_lookup import lot_key, open_lookup
    from naver_land.zone_tag import load_early_zones

    files = sorted((PROJECT_ROOT / "data" / "auction").glob("candidates_2*.csv"))
    if not files:
        return 0
    path = files[-1]
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    todo = [r for r in rows if r.get("구역판정") == "재개발닷컴 확인" and r.get("1차판정") != "탈락" and lot_key(r.get("주소", ""))]
    if not todo:
        return 0
    early = load_early_zones()
    fixed = 0
    with open_lookup() as lookup:
        for row in todo:
            if lookup.blocked:
                break
            result = lookup.search(row.get("주소", ""))
            if result.get("판정") not in ("안", "밖"):
                continue
            info = lookup.zone(result["구역번호"]) if result.get("구역번호") else None
            row.update(zone_fields(result, info, early.get(row.get("동", ""), [])))
            fixed += 1
    if fixed:
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
    log.info("[경매 다시 조회] 대상 %d건 중 %d건 판정%s", len(todo), fixed, " — 또 막힘" if lookup.blocked else "")
    return fixed


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    fixed = retry_auctions()
    villa = subprocess.run([str(PYTHON), "-m", "naver_land.villa_jaegebal", "--limit", "150"], cwd=PROJECT_ROOT,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = (villa.stdout + villa.stderr).strip().splitlines()[-2:]
    log.info("[매매 다시 조회] 종료코드 %s / %s", villa.returncode, " | ".join(tail))
    villa_done = "요약" in " ".join(tail) and "{}" not in " ".join(tail)
    if fixed or villa_done:
        from daily import publish_site

        step = publish_site(date.today())
        log.info("[사이트] %s", step.get("끝출력", [])[-1:] if isinstance(step, dict) else step)
    return 0


if __name__ == "__main__":
    sys.exit(main())
