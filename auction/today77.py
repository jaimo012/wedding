"""오늘의경매 다세대(빌라) 목록 수집 → 1차 판정 → 신규·변동 표시.

사용법 (wedding 폴더에서):
  .venv\\Scripts\\python.exe -m auction.today77                         # config/auction_search.json 전체
  .venv\\Scripts\\python.exe -m auction.today77 --area "서울시 광진구"   # 한 지역만

결과: data/auction/auction_YYYYMMDD.csv (전체), data/auction/candidates_YYYYMMDD.csv (탈락 제외, 신규 먼저),
      data/auction/state.json (사건별 처음 본 날·최저가 이력), logs/auction_YYYYMMDD.log
종료 코드: 0 정상 / 1 설정·지역코드 오류 / 2 0건(화면 구조 변경·차단 의심)

- 목록은 로그인 없이 보인다(2026-12-01 확인). 매각물건명세서 등 상세는 사람이 본다.
- 지역 코드는 매번 화면의 선택 상자와 이름을 대조한다(틀린 코드가 조용히 0건이 되지 않게).
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import random
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from playwright.sync_api import Page, sync_playwright

from auction.parse import build_auction_row

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config" / "auction_search.json"
OUTPUT_DIR = PROJECT_ROOT / "data" / "auction"
STATE_PATH = OUTPUT_DIR / "state.json"
LOG_DIR = PROJECT_ROOT / "logs"
SEARCH_URL = "https://www.today77.com/search/search_list.php"
ROWS_PER_PAGE = 50
MAX_PAGES_PER_AREA = 40
PAGE_SLEEP_MIN_SEC = 1.5
PAGE_SLEEP_MAX_SEC = 3.0
GOTO_TIMEOUT_MS = 45_000

EXIT_OK = 0
EXIT_CONFIG_ERROR = 1
EXIT_NO_ROWS = 2

VERDICT_ORDER = {"통과": 0, "권리확인": 1, "보류": 2, "탈락": 9}
COLUMNS = (
    "신규", "변동", "수집일", "지역", "매각기일", "법원", "사건번호", "물건번호", "주소", "동", "특수태그",
    "토지평", "건물평", "건물㎡", "감정가", "최저가", "상태", "유찰횟수", "최저가율%", "층표시", "층",
    "1차판정", "판정사유", "같은동 초기구역", "처음본날", "사건키",
    "지번", "구역판정", "구역명", "구역유형", "구역단계", "단계구분", "매수주의", "재개발닷컴링크", "구역근거", "토지이용계획", "발표후보지",
    "가까운역", "역거리m", "역보다높이m", "접근판정", "접근사유",
)

_ROWS_JS = """() => Array.from(document.querySelectorAll('tr'))
  .filter(tr => tr.querySelector('input[type=checkbox]') && /\\d{4}-\\d+/.test(tr.innerText))
  .map(tr => Array.from(tr.querySelectorAll('td')).map(td => td.innerText.replace(/\\s+/g, ' ').trim()))"""
_OPTIONS_JS = """(name) => { const s = document.querySelector(`select[name=${name}]`);
  return s ? Array.from(s.options).map(o => [o.value, o.text.trim()]) : []; }"""

log = logging.getLogger("auction")


def setup_logging() -> Path:
    """화면과 날짜별 로그 파일에 같이 남긴다."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"auction_{datetime.now():%Y%m%d}.log"
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in (logging.StreamHandler(sys.stdout), logging.FileHandler(log_path, encoding="utf-8")):
        handler.setFormatter(formatter)
        root.addHandler(handler)
    return log_path


def build_url(config: dict[str, Any], area: dict[str, Any], start: date, page_no: int) -> str:
    """검색 목록 주소."""
    params = {
        "address1_01": area["sido"], "address1_02": area["sigungu"],
        "ipdate1": start.isoformat(), "ipdate2": (start + timedelta(days=int(config["daysAhead"]))).isoformat(),
        "mprice1": 0, "mprice2": int(config["lowestPriceMaxWon"]),
        "usage_codes": config["usageCode"], "rows": ROWS_PER_PAGE, "page": page_no,
    }
    return f"{SEARCH_URL}?{urlencode(params)}"


def verify_area_code(page: Page, area: dict[str, Any]) -> None:
    """화면의 시군구 선택 상자에서 코드와 이름이 맞는지 본다. 틀리면 ValueError."""
    options = dict(page.evaluate(_OPTIONS_JS, "address1_02"))
    label = options.get(area["sigungu"], "")
    expected_tail = area["area"].split(maxsplit=1)[1]
    if not label or label.replace(" ", "") != expected_tail.replace(" ", ""):
        raise ValueError(f"[{area['area']}] 시군구 코드 {area['sigungu']} 가 화면에서는 '{label or '없음'}' — 설정을 고쳐야 한다")


def collect_area(page: Page, config: dict[str, Any], area: dict[str, Any], start: date, collected_on: str) -> list[dict[str, Any]]:
    """한 지역의 목록을 끝 쪽까지 읽어 판정된 행으로 돌려준다."""
    rows: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    wanted_dongs = set(area.get("dongs") or [])
    for page_no in range(1, MAX_PAGES_PER_AREA + 1):
        page.goto(build_url(config, area, start, page_no), wait_until="domcontentloaded", timeout=GOTO_TIMEOUT_MS)
        page.wait_for_timeout(1_500)
        if page_no == 1:
            verify_area_code(page, area)
        cells_list = page.evaluate(_ROWS_JS)
        new_on_page = 0
        for cells in cells_list:
            row = build_auction_row(cells, area["area"], collected_on)
            if row is None or row["사건키"] in seen_keys:
                continue
            seen_keys.add(row["사건키"])
            new_on_page += 1
            if wanted_dongs and row["동"] not in wanted_dongs:
                continue
            rows.append(row)
        if len(cells_list) < ROWS_PER_PAGE or new_on_page == 0:
            break
        time.sleep(random.uniform(PAGE_SLEEP_MIN_SEC, PAGE_SLEEP_MAX_SEC))
    else:
        log.warning("[%s] %d쪽 상한 — 뒤쪽 물건을 못 읽었다", area["area"], MAX_PAGES_PER_AREA)
    log.info("[%s] %d건", area["area"], len(rows))
    return rows


def apply_state(rows: list[dict[str, Any]], today: str) -> dict[str, Any]:
    """처음 본 사건이면 '신규', 최저가·기일이 바뀌었으면 '변동'을 붙이고 상태 파일을 갱신한다."""
    state: dict[str, Any] = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
    for row in rows:
        previous = state.get(row["사건키"])
        if previous is None:
            row["신규"] = "Y"
            row["변동"] = ""
            row["처음본날"] = today
            state[row["사건키"]] = {"처음본날": today, "최저가": row["최저가"], "매각기일": row["매각기일"], "마지막본날": today}
            continue
        row["신규"] = ""
        changes = []
        if previous.get("최저가") != row["최저가"]:
            changes.append(f"최저가 {previous.get('최저가')}→{row['최저가']}")
        if previous.get("매각기일") != row["매각기일"]:
            changes.append(f"기일 {previous.get('매각기일')}→{row['매각기일']}")
        row["변동"] = "; ".join(changes)
        row["처음본날"] = previous.get("처음본날", "")
        previous.update({"최저가": row["최저가"], "매각기일": row["매각기일"], "마지막본날": today})
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    return state


def write_outputs(rows: list[dict[str, Any]], stamp: str) -> tuple[Path, Path]:
    """전체 표와 후보 표(탈락 제외, 신규·판정순)를 쓴다."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    all_path = OUTPUT_DIR / f"auction_{stamp}.csv"
    candidates_path = OUTPUT_DIR / f"candidates_{stamp}.csv"
    candidates = [r for r in rows if r["1차판정"] != "탈락"]
    candidates.sort(key=lambda r: (r["신규"] != "Y", VERDICT_ORDER.get(r["1차판정"], 5), r["매각기일"]))
    for path, data in ((all_path, rows), (candidates_path, candidates)):
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(COLUMNS), extrasaction="ignore")
            writer.writeheader()
            writer.writerows(data)
    return all_path, candidates_path


def main(argv: list[str] | None = None) -> int:
    """설정대로 수집하고 집계를 출력한다."""
    parser = argparse.ArgumentParser(description="오늘의경매 다세대 수집")
    parser.add_argument("--area", default=None, help="설정 중 이 지역만")
    args = parser.parse_args(argv)
    log_path = setup_logging()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    areas = [a for a in config["areas"] if args.area in (None, a["area"])]
    if not areas:
        log.error("설정에 '%s' 지역이 없다", args.area)
        return EXIT_CONFIG_ERROR
    today = date.today()
    collected_on = today.isoformat()
    rows: list[dict[str, Any]] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(locale="ko-KR")
            for area in areas:
                try:
                    rows.extend(collect_area(page, config, area, today, collected_on))
                except ValueError as error:
                    log.error("%s", error)
                    return EXIT_CONFIG_ERROR
                time.sleep(random.uniform(PAGE_SLEEP_MIN_SEC, PAGE_SLEEP_MAX_SEC))
        finally:
            browser.close()
    if not rows:
        log.error("0건 — 화면 구조가 바뀌었거나 막혔을 수 있다")
        return EXIT_NO_ROWS
    apply_state(rows, collected_on)
    from naver_land.zone_tag import load_early_zones

    early_by_dong = load_early_zones()
    for row in rows:
        row["같은동 초기구역"] = " / ".join(early_by_dong.get(row["동"], []))
    try:
        from auction.zone import tag_auction_rows

        tag_auction_rows(rows)  # 공공 지도 '안' → 남은 것 중 임차인 문제 없는 것만 재개발닷컴(auction.zone)
    except Exception as error:  # noqa: BLE001 — 구역 판정 실패가 수집 결과 저장을 막지 않게
        log.error("경매 구역 판정 실패 — 같은 동 초기 구역까지만 남긴다: %s", error)
    all_path, candidates_path = write_outputs(rows, today.strftime("%Y%m%d"))
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["1차판정"]] = counts.get(row["1차판정"], 0) + 1
    new_candidates = sum(1 for r in rows if r["신규"] == "Y" and r["1차판정"] != "탈락")
    log.info("[요약] %d건 / 판정 %s / 신규 후보 %d건", len(rows), counts, new_candidates)
    log.info("[요약] 전체 %s / 후보 %s (로그 %s)", all_path, candidates_path, log_path)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
