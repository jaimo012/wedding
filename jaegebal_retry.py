"""재개발닷컴 '쉬었다가 다시 조회' — 새벽에 봇 검사로 못 본 지번을 낮에 다시 본다.

2026-12-01 알파 결정: 검사 화면이 떠도 그날 접속을 아예 끊지 않는다. 우회는 하지 않고, 시간을 두고 다시 시도한다.
윈도우 작업 스케줄러가 11시·15시·19시에 돌린다(wedding-jaegebal-retry). 할 일이 없거나 또 막히면 바로 끝난다.
1. 경매 먼저: 오늘 후보 파일 구역 판정을 다시 돌린다(auction.zone — 임차인 문제 없는 것만 재개발닷컴).
2. 매매: naver_land.villa_jaegebal 을 상한 150건으로 돌린다(키워드 → 매력도 순, 이미 본 지번은 저장본).
3. 바뀐 게 있으면 사이트를 다시 만들어 올린다(daily.publish_site).
경매·매매·새벽 실행이 하루 공용 한도(naver_land.jaegebal_budget, 300회)를 같이 쓴다 — 새벽에 다 썼으면 바로 끝난다.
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
    """오늘 경매 후보 파일의 구역 판정을 다시 돌린다(공공 지도 → 임차인 문제 없는 것만 재개발닷컴, 저장된 결과 재사용).
    재개발닷컴 판정이 새로 붙은 건수를 돌려준다."""
    from auction.zone import retag_file

    files = sorted((PROJECT_ROOT / "data" / "auction").glob("candidates_2*.csv"))
    if not files:
        return 0
    path = files[-1]
    with path.open(encoding="utf-8-sig", newline="") as file:
        before = sum(1 for r in csv.DictReader(file) if r.get("구역판정") == "재개발닷컴 확인")
    counts = retag_file(path)
    with path.open(encoding="utf-8-sig", newline="") as file:
        after = sum(1 for r in csv.DictReader(file) if r.get("구역판정") == "재개발닷컴 확인")
    log.info("[경매 다시 조회] %s — 미확인 %d → %d건", counts, before, after)
    return max(before - after, 0)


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
