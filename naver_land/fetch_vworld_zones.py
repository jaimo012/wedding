"""브이월드(국토교통부 연속주제) 정비 구역 지도를 내려받는다 — 재개발닷컴 조회 건수를 줄이려는 공공 자료.

- dsId 30335: (연속주제) 도시및주거환경정비 / 정비구역 — 전국(서울·경기 사용)
- dsId 30410: (연속주제) 정비예정구역 / 정비계획을수립중인지역 — 아주 초기 단계(공식 서울 지도에 없던 것)
좌표계는 기존 서울 지도와 같은 EPSG:5174 판(파일 이름에 _5174_)을 받는다. 공공누리 4유형(출처표시·비상업·변경금지).
결과: data/geo/vworld/{dsId}_{파일이름}.zip

실행: .venv\\Scripts\\python.exe -m naver_land.fetch_vworld_zones [--headed]
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = PROJECT_ROOT / "data" / "geo" / "vworld"
DATASETS = {"30335": "정비구역", "30410": "정비예정구역"}
REGIONS = ("서울", "경기")
PAGE = "https://www.vworld.kr/dtmk/dtmk_ntads_s002.do?svcCde=MK&dsId={ds}"

log = logging.getLogger("fetch_vworld_zones")


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="브이월드 정비 구역 지도 내려받기")
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args(argv)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    saved = 0
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=not args.headed)
        context = browser.new_context(locale="ko-KR", accept_downloads=True)
        page = context.new_page()
        for ds, label in DATASETS.items():
            page.goto(PAGE.format(ds=ds), wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(3000)
            for region in REGIONS:
                name = f"_5174_{region}.zip"
                # 파일 한 줄 = <li> 안에 파일 이름과 <button onclick="listFnc.download(...)">다운로드</button>
                row = page.locator("li").filter(has_text=name).first
                button = row.locator("button", has_text="다운로드").first
                try:
                    with page.expect_download(timeout=30_000) as info:
                        button.click()
                    download = info.value
                    target = OUT_DIR / f"{ds}_{download.suggested_filename}"
                    download.save_as(str(target))
                    log.info("[%s %s] %s (%d바이트)", label, region, target.name, target.stat().st_size)
                    saved += 1
                except Exception as error:  # noqa: BLE001
                    body = page.inner_text("body")[:300].replace("\n", " ")
                    log.error("[%s %s] 내려받기 실패: %s / 화면: %s", label, region, str(error)[:120], body)
        browser.close()
    log.info("[요약] %d/%d개 받음 → %s", saved, len(DATASETS) * len(REGIONS), OUT_DIR)
    return 0 if saved else 1


if __name__ == "__main__":
    sys.exit(main())
