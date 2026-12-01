"""재개발닷컴 지번 검색으로 구역 안/밖을 판정한다 — 알파가 눈으로 하던 방식(검색창에 지번 → 결과 확인)을 자동으로.

원리(2026-12-01 확인):
- 검색창에 '봉천동 1533-25' 를 치면 자동완성에 결과가 뜬다.
  - 구역 안 필지: 링크가 /develops/{구역번호}/addresses/{주소번호}, 옆에 구역 이름('청룡동 1535').
  - 구역 밖 필지: 링크가 /addresses/{주소번호}, 옆에 시·구 이름만.
- 구역 페이지(/develops/{번호}) 제목에 '이름 + 사업 유형', 왼쪽 패널 첫 줄에 진행 단계('조합설립인가').
재개발닷컴 내부 데이터 주소(/api)는 직접 부르지 않는다(403·막아 둔 것). 화면 검색창만 쓴다.
요청 사이 2~4초 쉬고, 결과는 캐시해서 같은 지번은 다시 묻지 않는다.

실행(시험): .venv\\Scripts\\python.exe -m naver_land.jaegebal_lookup "봉천동 1533-25" "천호동 29-13"
"""
from __future__ import annotations

import json
import logging
import random
import re
import sys
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, Iterator

from playwright.sync_api import Page, sync_playwright

from naver_land.jaegebal_budget import DailyBudget

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_PATH = PROJECT_ROOT / "data" / "jaegebal" / "lookup_cache.json"
HOME = "https://jaegebal.com/"
SEARCH_INPUT = 'input[placeholder*="검색"]'
RESULT_ITEM = "a.search-result-item"
ZONE_ADDRESS = re.compile(r"^/develops/(\d+)/addresses/(\d+)")
PLAIN_ADDRESS = re.compile(r"^/addresses/(\d+)")
ZONE_ONLY = re.compile(r"^/develops/(\d+)$")
TYPE_WORDS = ("재개발", "재건축", "모아타운", "가로주택", "신속통합", "신통기획", "도시개발", "소규모", "자율주택", "도공복", "민도복",
              "역세권", "공공재개발", "재정비촉진", "지역주택")
VERDICT_IN = "안"
VERDICT_OUT = "밖"
VERDICT_UNKNOWN = "검색 결과 없음"

log = logging.getLogger("jaegebal_lookup")

# 재개발닷컴 앞단의 봇 검사 화면(2026-12-01 실제로 뜸 — 필지 페이지 캡처가 몰린 뒤). 보이면 그날은 더 접속하지 않는다(우회 금지).
BLOCK_MARKERS = ("confirm you are human", "complete the security check", "보안 검사", "로봇이 아닙니다")


def is_block_page(text: str) -> bool:
    lowered = (text or "").lower()
    return any(marker in lowered for marker in BLOCK_MARKERS)


def lot_key(text: str) -> str:
    """'서울 서초구 서초동 1603-71' / '서초동 1603-71 ○○빌라' → '서초동 1603-71'. 못 찾으면 빈 문자열."""
    match = re.search(r"([가-힣0-9]+(?:동|가|리))\s*(산\s?)?(\d+(?:-\d+)?)", str(text or ""))
    if not match:
        return ""
    return f"{match.group(1)} {'산 ' if match.group(2) else ''}{match.group(3)}"


def parse_results(query: str, items: list[tuple[str, str]]) -> dict[str, Any]:
    """자동완성 결과(링크, 글자) → 판정. 같은 지번으로 시작하는 결과만 본다."""
    wanted = query.replace(" ", "")
    for href, text in items:
        compact = text.replace(" ", "")
        # 지번이 정확히 같아야 한다: '봉천동 635' 를 찾는데 '봉천동 635-1' 이 걸리면 안 된다
        if not compact.startswith(wanted) or compact[len(wanted): len(wanted) + 1] in tuple("0123456789-"):
            continue
        tail = text.split(" ", 2)[-1] if text.count(" ") >= 2 else ""
        zone = ZONE_ADDRESS.match(href or "")
        if zone:
            zone_name = re.sub(r"\s*›\s*$", "", text[len(query):] if text.startswith(query) else tail).strip()
            return {"판정": VERDICT_IN, "구역번호": zone.group(1), "주소번호": zone.group(2), "구역이름": zone_name}
        plain = PLAIN_ADDRESS.match(href or "")
        if plain:
            return {"판정": VERDICT_OUT, "구역번호": "", "주소번호": plain.group(1), "구역이름": ""}
    return {"판정": VERDICT_UNKNOWN, "구역번호": "", "주소번호": "", "구역이름": ""}


def parse_zone_title(title: str) -> dict[str, str]:
    """'청룡동 1535 모아타운 | 실거래가, …' → {'이름': '청룡동 1535', '유형': '모아타운'}."""
    head = str(title or "").split("|")[0].strip()
    kind = next((w for w in TYPE_WORDS if head.endswith(w) or f" {w}" in head), "")
    name = head[: head.rfind(kind)].strip() if kind and head.endswith(kind) else head
    return {"이름": name, "유형": kind}


LOT_RECHECK_DAYS = 30


def _fresh(checked: str, days: int) -> bool:
    try:
        return (date.today() - date.fromisoformat(checked)).days < days
    except ValueError:
        return False


class JaegebalLookup:
    """화면 검색창으로 지번을 조회한다. 같은 지번·구역은 캐시."""

    def __init__(self, page: Page | None, cache_path: Path = CACHE_PATH, budget: DailyBudget | None = None) -> None:
        self.page = page
        self.budget = budget
        self.cache_path = cache_path
        self.cache: dict[str, Any] = {"지번": {}, "구역": {}}
        if cache_path.exists():
            try:
                self.cache.update(json.loads(cache_path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                pass
        self.requests = 0
        self.blocked = False
        self.exhausted = page is None  # 하루 공용 한도를 다 쓰면 True(그날은 캐시만)

    @property
    def stopped(self) -> bool:
        """더 접속하지 않는 상태(봇 검사 막힘 또는 하루 한도 소진)."""
        return self.blocked or self.exhausted

    def _spend(self) -> bool:
        """접속 1회를 하루 한도에서 뺀다. 한도가 없으면 False(이후 접속 안 함)."""
        if self.stopped:
            return False
        if self.budget is not None and not self.budget.take():
            log.info("재개발닷컴 하루 공용 한도(%d회)를 다 씀 — 오늘은 저장된 결과만 쓴다", self.budget.cap)
            self.exhausted = True
            return False
        self.requests += 1
        return True

    def _pause(self) -> None:
        time.sleep(random.uniform(4.0, 8.0))  # 2026-12-01 봇 검사 뒤 2~4초 → 4~8초로 늦춤

    def _check_block(self) -> bool:
        """지금 화면이 봇 검사면 막힘으로 표시하고 True. 이후 이 실행에서는 접속하지 않는다."""
        try:
            text = self.page.inner_text("body")[:600]
        except Exception:  # noqa: BLE001
            return False
        if is_block_page(text):
            if not self.blocked:
                log.error("재개발닷컴 봇 검사 화면 — 이번 실행은 여기서 멈춘다(우회하지 않음). 저장된 결과만 쓰고, 낮 11·15·19시에 다시 본다")
            self.blocked = True
        return self.blocked

    def search(self, query: str, network: bool = True) -> dict[str, Any]:
        """지번 검색. network=False 면 캐시만 본다(아직 조회 차례가 아닌 물건)."""
        key = lot_key(query)
        if not key:
            return {"판정": VERDICT_UNKNOWN, "구역번호": "", "주소번호": "", "구역이름": "", "지번": ""}
        cached = self.cache["지번"].get(key)
        # 저장 결과는 LOT_RECHECK_DAYS 동안 쓴다. 넘으면 다시 본다 — 새 후보지 발표(예: 2026-11-13 대조동 212 일대)를
        # 재개발닷컴이 늦게 반영할 수 있어서. 다시 못 보면(차례 아님·막힘·한도) 옛 결과를 그대로 쓴다.
        if cached and (not network or _fresh(cached.get("확인일", ""), LOT_RECHECK_DAYS)):
            return {**cached, "지번": key}
        if not network:
            return {"판정": VERDICT_UNKNOWN, "구역번호": "", "주소번호": "", "구역이름": "", "지번": key, "오류": "조회 미룸"}
        if not self._spend():
            if cached:
                return {**cached, "지번": key}
            reason = "봇 검사로 중단" if self.blocked else "하루 한도 소진"
            return {"판정": VERDICT_UNKNOWN, "구역번호": "", "주소번호": "", "구역이름": "", "지번": key, "오류": reason}
        self._pause()
        try:
            if not self.page.url.startswith(HOME):
                self.page.goto(HOME, wait_until="domcontentloaded", timeout=45_000)
            if self._check_block():
                return {"판정": VERDICT_UNKNOWN, "구역번호": "", "주소번호": "", "구역이름": "", "지번": key, "오류": "봇 검사로 중단"}
            box = self.page.locator(SEARCH_INPUT).first
            box.click()
            box.fill("")
            box.type(key, delay=60)
            try:
                self.page.wait_for_selector(RESULT_ITEM, timeout=6_000)
            except Exception:  # noqa: BLE001 — 결과가 없을 수도 있다
                pass
            self.page.wait_for_timeout(600)
            items = self.page.eval_on_selector_all(
                RESULT_ITEM, "els => els.map(a => [a.getAttribute('href'), a.innerText.replace(/\\s+/g, ' ').trim()])")
        except Exception as error:  # noqa: BLE001 — 한 건 실패가 전체를 멈추지 않게
            log.warning("재개발닷컴 검색 실패 %s: %s", key, error)
            return {"판정": VERDICT_UNKNOWN, "구역번호": "", "주소번호": "", "구역이름": "", "지번": key, "오류": str(error)[:120]}
        result = parse_results(key, items)
        result["확인일"] = date.today().isoformat()
        if result["판정"] != VERDICT_UNKNOWN:
            self.cache["지번"][key] = result
        return {**result, "지번": key}

    def zone(self, zone_id: str, network: bool = True) -> dict[str, str]:
        """구역 이름·유형·진행 단계. 7일 캐시. network=False 면 캐시만(오래된 것도) 쓴다."""
        cached = self.cache["구역"].get(zone_id)
        if cached and cached.get("확인일", "") >= date.fromordinal(date.today().toordinal() - 7).isoformat():
            return cached
        if not network or not self._spend():
            return cached or {"이름": "", "유형": "", "단계": ""}
        self._pause()
        info: dict[str, str] = {"이름": "", "유형": "", "단계": ""}
        try:
            self.page.goto(f"{HOME}develops/{zone_id}", wait_until="domcontentloaded", timeout=45_000)
            if self._check_block():
                return cached or {"이름": "", "유형": "", "단계": ""}
            # 구역 패널은 늦게 뜰 때가 있다(신림10구역: 2.5초로는 부족) → 단계 글자가 보일 때까지 최대 10초 기다린다
            stage = ""
            for _ in range(20):
                self.page.wait_for_timeout(500)
                # 왼쪽 패널 머리: '신통기획 신림10 / 추진위승인 (2026.07.23) / 소유자 …' 또는 '… / 조합설립인가 / 35개월째 진행중'
                found = self.page.evaluate("""() => {
                  const words = /(연번부여|대상지선정|대상지 선정|후보지|추진준비|추진위|구역지정|정비구역지정|정비계획|조합설립|사업시행|관리처분|착공|준공|입주|이주|철거|건축심의|통합심의)/;
                  let n = document.elementFromPoint(150, 300);
                  for (let i = 0; i < 8 && n && n.parentElement; i++) n = n.parentElement;
                  const lines = ((n && n.innerText) || '').split('\\n').map(s => s.trim()).filter(Boolean).slice(0, 14);
                  const at = lines.findIndex(s => s.length < 40 && words.test(s) && !/^매물|^경매/.test(s));
                  if (at >= 0) return { stage: lines[at].replace(/\\s*\\(.*?\\)\\s*$/, '').trim(), head: at > 0 ? lines[at - 1] : '' };
                  // 두 번째 모양(모아타운 등): 왼쪽 칸 어딘가의 '조합설립인가 / 35개월째 진행중'
                  const box = [...document.querySelectorAll('div')].find(d => {
                    const r = d.getBoundingClientRect(); const t = d.innerText || '';
                    return r.left < 360 && r.width < 380 && t.length < 200 && words.test(t) && /진행중|개월|일째|년째/.test(t);
                  });
                  return box ? { stage: box.innerText.split('\\n')[0].trim(), head: '' } : null;
                }""")
                if found and found.get("stage"):
                    stage = found["stage"]
                    info["세부유형"] = (found.get("head") or "").split(" ")[0] if found.get("head") else ""
                    break
            info.update(parse_zone_title(self.page.title()))
            info["단계"] = stage
            if info.get("세부유형") and info["세부유형"] not in info.get("유형", ""):
                info["유형"] = f"{info['유형']} · {info['세부유형']}".strip(" ·")
        except Exception as error:  # noqa: BLE001
            log.warning("재개발닷컴 구역 %s 읽기 실패: %s", zone_id, error)
        info["확인일"] = date.today().isoformat()
        if info.get("단계") or info.get("유형"):  # 빈 결과(막힘·오류)는 저장하지 않는다
            self.cache["구역"][zone_id] = info
        self.page.goto(HOME, wait_until="domcontentloaded", timeout=45_000)
        return info

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=0), encoding="utf-8")


@contextmanager
def open_lookup(headless: bool = True, budget: DailyBudget | None = None) -> Iterator[JaegebalLookup]:
    """조회기를 연다. 하루 공용 한도를 이미 다 썼으면 브라우저를 띄우지 않고 캐시만 쓰는 조회기를 준다."""
    budget = budget or DailyBudget()
    if budget.remaining() <= 0:
        log.info("재개발닷컴 하루 공용 한도(%d회) 소진 — 접속하지 않고 저장된 결과만 쓴다", budget.cap)
        lookup = JaegebalLookup(None, budget=budget)
        try:
            yield lookup
        finally:
            lookup.save()
        return
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=headless)
        try:
            page = browser.new_context(locale="ko-KR", viewport={"width": 1280, "height": 900}).new_page()
            page.goto(HOME, wait_until="domcontentloaded", timeout=45_000)
            lookup = JaegebalLookup(page, budget=budget)
            try:
                yield lookup
            finally:
                lookup.save()
        finally:
            browser.close()


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    queries = argv if argv is not None else sys.argv[1:]
    with open_lookup() as lookup:
        for query in queries:
            result = lookup.search(query)
            if result.get("구역번호"):
                result["구역정보"] = lookup.zone(result["구역번호"])
            print(query, "→", json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
