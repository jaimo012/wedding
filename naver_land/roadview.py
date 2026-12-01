"""매매 후보 로드뷰를 미리 찍어 둔다(알파 절차 7: 로드뷰 현황 — 1층 용도·노후·골목 경사·주변 혐오시설).

카카오맵 로드뷰 링크 `map.kakao.com/link/roadview/위도,경도` 를 PC 자동 브라우저로 열고 12초 기다린 뒤 찍는다
(처음 몇 초는 검은 화면 — DEVLOG 함정). 화면 왼쪽 위의 촬영 연월('2026년 08월')도 읽는다.
사진은 카카오 저작물이라 PC(data/roadview/)에만 둔다 — 깃·공개 사이트에 올리지 않는다. 사이트에는 Chatty 의 한 줄 평만.
결과: data/roadview/{매물번호}.png + data/roadview/index.json(매물번호 → 파일·촬영·찍은날).

실행: .venv\\Scripts\\python.exe -m naver_land.roadview [--only data\\sample\\villa_ids.txt] [--limit 200]
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import random
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VILLA_DIR = PROJECT_ROOT / "data" / "villa"
OUT_DIR = PROJECT_ROOT / "data" / "roadview"
INDEX_PATH = OUT_DIR / "index.json"
WAIT_MS = 12_000
RECAPTURE_DAYS = 90  # 로드뷰 사진은 자주 안 바뀐다

log = logging.getLogger("roadview")


def load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def pick_targets(rows: list[dict[str, str]], details: dict[str, Any], jaegebal: dict[str, Any], done: dict[str, Any],
                 today: date, limit: int, only: set[str] | None, dropped: set[str] | None = None) -> list[dict[str, str]]:
    """좌표가 있고 아직 안 찍은 후보. 깔때기: 상세 통과·확인 + 최종 구역 '안'(재개발닷컴 우선) + 내 판단 탈락 아님."""
    from funnel import villa_ready_for_field_work

    dropped = dropped or set()
    picked = []
    for row in rows:
        no = str(row.get("매물번호") or "")
        if not no or not row.get("위도") or not row.get("경도"):
            continue
        if only is not None:
            if no not in only:
                continue
        elif not villa_ready_for_field_work(no, row, details, jaegebal, dropped):
            continue
        previous = done.get(no)
        if previous:
            try:
                if (today - date.fromisoformat(previous.get("찍은날", ""))).days < RECAPTURE_DAYS:
                    continue
            except ValueError:
                pass
        picked.append(row)
    return picked[:limit]


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="매매 후보 로드뷰 미리 찍기")
    parser.add_argument("--only", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=200)
    args = parser.parse_args(argv)
    with (VILLA_DIR / "candidates_latest.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    only = set(args.only.read_text(encoding="utf-8").split()) if args.only else None
    done = load_json(INDEX_PATH)
    today = date.today()
    from funnel import user_dropped_ids

    targets = pick_targets(rows, load_json(VILLA_DIR / "details.json"), load_json(VILLA_DIR / "jaegebal_zone.json"),
                           done, today, args.limit, only, user_dropped_ids())
    log.info("[로드뷰] 이번에 찍을 것 %d건", len(targets))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        # 로드뷰는 WebGL 로 그린다 — 화면 없는 크롬에서도 그려지게 소프트웨어 그리기를 켠다(2026-12-01 시험 통과)
        browser = playwright.chromium.launch(channel="chrome", headless=True,
                                             args=["--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"])
        page = browser.new_context(locale="ko-KR", viewport={"width": 1280, "height": 800}).new_page()
        for index, row in enumerate(targets, start=1):
            no = str(row["매물번호"])
            try:
                page.goto(f"https://map.kakao.com/link/roadview/{row['위도']},{row['경도']}", wait_until="domcontentloaded",
                          timeout=60_000)
                page.wait_for_timeout(WAIT_MS)
                path = OUT_DIR / f"{no}.png"
                page.screenshot(path=str(path))
                text = page.inner_text("body")
                when = re.search(r"(20\d\d)년\s*(\d{1,2})월", text)
                done[no] = {"파일": path.name, "촬영": f"{when.group(1)}-{int(when.group(2)):02d}" if when else "",
                            "찍은날": today.isoformat(), "위도": row["위도"], "경도": row["경도"]}
                log.info("[%d/%d] %s 촬영 %s", index, len(targets), no, done[no]["촬영"] or "미상")
            except Exception as error:  # noqa: BLE001 — 한 건 실패가 전체를 멈추지 않게
                log.warning("[%s] 로드뷰 실패: %s", no, error)
            if index % 10 == 0:
                INDEX_PATH.write_text(json.dumps(done, ensure_ascii=False, indent=0), encoding="utf-8")
            time.sleep(random.uniform(2, 4))
        browser.close()
    INDEX_PATH.write_text(json.dumps(done, ensure_ascii=False, indent=0), encoding="utf-8")
    log.info("[요약] 누적 %d건", len(done))
    return 0


if __name__ == "__main__":
    sys.exit(main())
