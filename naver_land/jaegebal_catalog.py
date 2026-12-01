"""재개발닷컴 단계별 구역 목록(공개 화면)을 표로 저장한다 — 초기 단계 구역 사전.

왜: 서울시 공식 구역 지도는 반기 갱신이라 연번부여·후보지 같은 아주 초기 구역이 빠진다.
    재개발닷컴 '연번부여 구역'·'대상지선정 구역' 화면에는 최근 것까지 있다.
방식: 사람이 보는 공개 화면(/curations/stage_<단계>)을 PC 크롬으로 열어 목록 글자만 읽는다.
      내부 데이터 주소(/api/...)는 사이트가 막아 두었으므로 쓰지 않는다. 화면 1장당 1회만 연다.

실행: .venv\\Scripts\\python.exe -m naver_land.jaegebal_catalog
결과: data/jaegebal/early_zones.csv (단계, 구역명, 등록일, 구역번호, 링크, 동)
"""
from __future__ import annotations

import csv
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = PROJECT_ROOT / "data" / "jaegebal" / "early_zones.csv"
SITE = "https://jaegebal.com"
STAGES = ("연번부여", "대상지선정")
PAGE_WAIT_MS = 5_000
GOTO_TIMEOUT_MS = 45_000
MIN_EXPECTED_ROWS = 5  # 화면이 바뀌어 글자를 못 읽으면 0건이 된다 — 조용히 넘어가지 않게 멈춘다

_DONG_PATTERN = re.compile(r"([가-힣]+(?:\d+가|\d*동))")

_EXTRACT_JS = """
() => Array.from(document.querySelectorAll('a[href^="/develops/"]')).map(a => {
  const heading = a.querySelector('h1,h2,h3,h4,h5,h6');
  const lines = (a.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
  return {href: a.getAttribute('href'), name: heading ? heading.innerText.trim() : (lines[0] || ''), lines};
})
"""


def guess_dong(zone_name: str) -> str:
    """구역명에서 법정동 이름을 추정한다. '자양4동B' → '자양동', '금호동3가 1198' → '금호동3가'. 못 찾으면 ''."""
    cleaned = re.sub(r"^(신통|모아|가로|장기전세|역세권|공공|도심복합)\s*", "", zone_name)
    cleaned = cleaned.replace("(가)", "")
    match = _DONG_PATTERN.search(cleaned)
    if not match:
        # '사당23'·'흑석12'·'신길16-1' 처럼 동 이름 + 번호만 쓴 구역명 → '사당동'(추정, 끝에 * 표시)
        short = re.match(r"\s*([가-힣]{2,4})\d", cleaned)
        return f"{short.group(1)}동*" if short else ""
    dong = match.group(1)
    if dong.endswith("가"):
        return dong
    return re.sub(r"\d+동$", "동", dong)


def parse_items(stage: str, items: list[dict]) -> list[dict[str, str]]:
    """화면에서 읽은 링크 목록을 표 행으로 바꾼다. 해당 단계 표시가 없는 링크(지도 등)는 버린다."""
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        href = str(item.get("href") or "")
        status_line = next((line for line in item.get("lines") or [] if line.startswith(stage)), "")
        if not href or not status_line or href in seen:
            continue
        seen.add(href)
        date_text = status_line.split("·")[-1].strip() if "·" in status_line else ""
        name = str(item.get("name") or "").strip()
        rows.append({
            "단계": stage,
            "구역명": name,
            "등록일": date_text,
            "구역번호": href.rsplit("/", 1)[-1],
            "링크": SITE + href,
            "동": guess_dong(name),
        })
    return rows


def main() -> int:
    """단계별 화면을 읽어 CSV 로 쓴다. 0 정상 / 1 실패(읽은 행이 너무 적음)."""
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    all_rows: list[dict[str, str]] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(locale="ko-KR", viewport={"width": 1440, "height": 900})
            for stage in STAGES:
                url = f"{SITE}/curations/{quote('stage_' + stage)}"
                page.goto(url, wait_until="domcontentloaded", timeout=GOTO_TIMEOUT_MS)
                page.wait_for_timeout(PAGE_WAIT_MS)
                rows = parse_items(stage, page.evaluate(_EXTRACT_JS))
                print(f"[{stage}] {len(rows)}개 구역")
                if len(rows) < MIN_EXPECTED_ROWS:
                    print(f"[실패] {stage} 목록이 {len(rows)}건 — 화면 구조가 바뀌었을 수 있다: {url}")
                    return 1
                all_rows.extend(rows)
        finally:
            browser.close()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_PATH.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=["단계", "구역명", "등록일", "구역번호", "링크", "동", "수집일"])
        writer.writeheader()
        today = datetime.now().strftime("%Y-%m-%d")
        writer.writerows({**row, "수집일": today} for row in all_rows)
    no_dong = sum(1 for row in all_rows if not row["동"])
    print(f"[저장] {OUTPUT_PATH} — {len(all_rows)}건 (동 이름 못 뽑은 구역 {no_dong}건은 이름으로 직접 확인)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
