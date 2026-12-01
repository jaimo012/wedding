"""법원경매정보(courtauction.go.kr)에서 경매 사건 문서를 모은다 — 사건 화면·현황조사서·매각물건명세서.

- 사건 화면: 물건 상태(대금미납 등)·기일·최근 입찰·당사자(임차인·근저당·압류)·청구금액·배당요구종기.
- 현황조사서: 점유관계·임대차(점유인·보증금·전입일자·확정일자)·조사 메모(폐문부재 등). 화면 안 창의 글자로 읽는다.
- 매각물건명세서: 법원이 매각기일 약 1주 전부터 공개 → 버튼이 켜져 있을 때만 읽는다(최선순위 설정·인수 권리·비고).
- 감정평가서: 감정평가사협회 뷰어가 자동 조회를 막는다(2026-12-01 '비정상적인 접근 감지'). 우회하지 않는다 →
  필요한 물건만 사람이(또는 Chatty 가 알파 크롬으로 한 건씩) 연다.
보안문자는 없다(2026-12-01 확인). 사건 사이 6~9초 쉬어 법원 서버에 부담을 주지 않는다.
결과: data/auction/docs/{사건키 '#'→'_'}.json — 원문(개인 이름 포함, 깃·사이트에 올리지 않는다) + 추출값.

실행: .venv\\Scripts\\python.exe -m auction.court_docs --input data\\auction\\candidates_20261201.csv [--only data\\sample\\auction_keys.txt]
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

from playwright.sync_api import Page, sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = PROJECT_ROOT / "data" / "auction" / "docs"
CASE_URL = "https://www.courtauction.go.kr/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ159M00.xml"
SEL = {
    "court": "#mf_wfm_mainFrame_sbx_auctnCsSrchCortOfc",
    "year": "#mf_wfm_mainFrame_sbx_auctnCsSrchCsYear",
    "number": "#mf_wfm_mainFrame_ibx_auctnCsSrchCsNo",
    "search": "#mf_wfm_mainFrame_btn_auctnCsSrchBtn",
    "survey_btn": "#mf_wfm_mainFrame_btn_curstExmndc",
    "survey_pop": "#mf_wfm_mainFrame_curstExmndcPopUp",
    "spec_btn": "[id^=mf_wfm_mainFrame_gen_gdsDts_][id$=_btn_gdsSpcfc]",
}
REFRESH_DAYS = 3  # 기일이 가까우면 명세서가 새로 열리니 며칠마다 다시 본다

log = logging.getLogger("court_docs")


def doc_path(case_key: str) -> Path:
    return DOCS_DIR / f"{case_key.replace('#', '_').replace('/', '-')}.json"


def split_case_no(case_no: str) -> tuple[str, str] | None:
    """'2025-2620' 또는 '2025타경2620' → ('2025', '2620')."""
    match = re.match(r"(\d{4})\D+(\d+)", str(case_no or ""))
    return (match.group(1), match.group(2)) if match else None


def close_popups(page: Page) -> None:
    """화면 안 창(공지·문서)을 닫는다."""
    page.evaluate("""() => document.querySelectorAll('.w2window .w2window_close, .w2popup_window [class*=close]').forEach(b => { try { b.click(); } catch (e) {} })""")


def open_case(page: Page, court: str, year: str, number: str) -> str:
    """사건을 검색하고 사건 화면 글자를 돌려준다. 못 찾으면 빈 문자열."""
    page.goto(CASE_URL, wait_until="domcontentloaded", timeout=60_000)
    page.wait_for_selector(SEL["court"], timeout=30_000)
    page.wait_for_timeout(1500)
    close_popups(page)
    page.select_option(SEL["court"], label=court)
    page.select_option(SEL["year"], label=year)
    page.fill(SEL["number"], number)
    page.click(SEL["search"], force=True)
    for _ in range(20):
        page.wait_for_timeout(500)
        text = page.inner_text("body")
        if "사건기본내역" in text and number in text:
            return text
        if "검색결과가 없습니다" in text and "사건기본내역" not in text:
            break
    return ""


def read_survey(page: Page) -> str:
    """현황조사서 화면 안 창 글자."""
    if not page.query_selector(SEL["survey_btn"]):
        return ""
    page.click(SEL["survey_btn"], force=True)
    try:
        page.wait_for_selector(SEL["survey_pop"], timeout=10_000)
        page.wait_for_timeout(2500)
        text = page.inner_text(SEL["survey_pop"])
    except Exception:  # noqa: BLE001 — 현황조사서가 없는 사건도 있다
        text = ""
    close_popups(page)
    page.wait_for_timeout(500)
    return text


def read_spec(page: Page, item_no: str) -> tuple[str, str]:
    """매각물건명세서. (상태, 글자). 상태: '열람'/'미공개'(버튼 꺼짐)/'없음'."""
    buttons = page.query_selector_all(SEL["spec_btn"])
    if not buttons:
        return "없음", ""
    index = max(0, int(item_no) - 1) if str(item_no).isdigit() else 0
    button = buttons[min(index, len(buttons) - 1)]
    if "disabl" in (button.get_attribute("class") or ""):
        return "미공개", ""
    # 명세서는 새 창(대법원 전자문서 ecfs.scourt.go.kr) 안의 문서 뷰어(pvo.scourt.go.kr/streamdocs)로 열린다(2026-12-01 확인)
    try:
        with page.context.expect_page(timeout=15_000) as info:
            button.click(force=True)
        pop = info.value
    except Exception:  # noqa: BLE001
        return "읽기 실패", ""
    text = ""
    try:
        for _ in range(30):
            pop.wait_for_timeout(1000)
            viewer = next((f for f in pop.frames if "streamdocs" in f.url), None)
            if viewer:
                text = viewer.evaluate("() => document.body ? document.body.innerText : ''") or ""
                if "최선순위" in text or "매각물건명세서" in text and len(text) > 500:
                    break
    finally:
        pop.close()
    return ("열람" if text else "읽기 실패"), text


def collect_one(page: Page, row: dict[str, str]) -> dict[str, Any]:
    parts = split_case_no(row.get("사건번호", ""))
    if not parts:
        return {"오류": "사건번호 형식"}
    year, number = parts
    case_text = open_case(page, row.get("법원", ""), year, number)
    if not case_text:
        return {"오류": "사건을 찾지 못함"}
    survey = read_survey(page)
    spec_state, spec = read_spec(page, row.get("물건번호", "") or "1")
    start = case_text.find("사건기본내역")
    end = case_text.find("유의사항", start)
    return {
        "받은날": date.today().isoformat(),
        "사건화면": case_text[start:end if end > 0 else None][:12000],
        "현황조사서": survey[:12000],
        "명세서상태": spec_state,
        "매각물건명세서": spec[:12000],
        "감정평가서": "자동 조회 차단(감정평가사협회) — 필요하면 사람이 열람",
    }


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="법원경매 사건 문서 수집")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--only", type=Path, default=None, help="이 파일에 적힌 사건키만(샘플)")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args(argv)
    from funnel import auction_ready_for_docs, user_dropped_ids

    dropped = user_dropped_ids()
    with args.input.open(encoding="utf-8-sig", newline="") as file:
        all_rows = list(csv.DictReader(file))
    # 깔때기: 재개발닷컴 '안'·미확인만(밖·같은 동 초기구역은 구역 밖이라 법원 문서를 안 받는다), 내 판단 탈락 제외
    rows = [r for r in all_rows if auction_ready_for_docs(r, dropped)]
    log.info("[깔때기] 경매 %d건 중 법원 문서 대상 %d건", len(all_rows), len(rows))
    if args.only:
        wanted = set(args.only.read_text(encoding="utf-8").split())
        rows = [r for r in rows if r.get("사건키") in wanted]
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today()
    todo = []
    for row in rows:
        path = doc_path(row["사건키"])
        if path.exists():
            old = json.loads(path.read_text(encoding="utf-8"))
            fresh = (today - date.fromisoformat(old.get("받은날", "2000-01-01"))).days < REFRESH_DAYS
            if fresh and (old.get("명세서상태") == "열람" or not old.get("오류")):
                continue
        todo.append(row)
    todo = todo[: args.limit]
    log.info("[법원 문서] 대상 %d건 중 이번에 %d건", len(rows), len(todo))
    counts: dict[str, int] = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=not args.headed)
        page = browser.new_context(locale="ko-KR", viewport={"width": 1400, "height": 1100}).new_page()
        for index, row in enumerate(todo, start=1):
            try:
                result = collect_one(page, row)
            except Exception as error:  # noqa: BLE001 — 한 건 실패가 전체를 멈추지 않게
                log.warning("[%s] 실패: %s", row["사건키"], error)
                result = {"오류": str(error)[:200], "받은날": today.isoformat()}
            result.update({"사건키": row["사건키"], "법원": row.get("법원", ""), "사건번호": row.get("사건번호", ""),
                           "물건번호": row.get("물건번호", ""), "주소": row.get("주소", "")})
            doc_path(row["사건키"]).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
            state = "오류" if result.get("오류") else f"명세서 {result.get('명세서상태')}"
            counts[state] = counts.get(state, 0) + 1
            log.info("[%d/%d] %s %s — %s", index, len(todo), row.get("사건번호"), row.get("법원"), state)
            if index < len(todo):
                time.sleep(random.uniform(6, 9))
        browser.close()
    log.info("[요약] %s", counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
