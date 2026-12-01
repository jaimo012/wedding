"""네이버부동산 브라우저 세션. 페이지 안에서 fetch 를 불러 API 응답(JSON)을 받는다.

naver-land-monitor(v5 패턴)에서 가져온 방식:
1. land.naver.com 으로 먼저 들어가 세션을 연다.
2. new.land.naver.com 페이지에 들어가 있는 상태에서 page.evaluate(fetch) 로 API 를 부른다.
   (페이지 주소를 referrer 로 붙여야 응답이 온다.)
3. 페이지가 보내는 요청에서 Authorization 토큰을 받아 같이 붙인다.
PC에 설치된 크롬(channel="chrome")을 쓴다 → 플레이라이트 전용 브라우저를 따로 받지 않는다.
"""
from __future__ import annotations

import json
import logging
import random
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from playwright.sync_api import Page, Request, sync_playwright

log = logging.getLogger(__name__)

NAVER_ORIGIN = "https://new.land.naver.com"
WARM_UP_URL = "https://land.naver.com/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
VIEWPORT = {"width": 1440, "height": 900}
LAUNCH_ARGS = ["--disable-blink-features=AutomationControlled"]
GOTO_TIMEOUT_MS = 30_000
AFTER_GOTO_WAIT_MS = 2_500
FETCH_MAX_ATTEMPTS = 3
FETCH_BACKOFF_BASE_SEC = 2.0
RETRYABLE_STATUSES = {0, 500, 502, 503, 504}
HTTP_TOO_MANY_REQUESTS = 429


class RateLimitedError(RuntimeError):
    """네이버가 429(요청 과다)를 줬다. 재시도하지 않고 전체 수집을 멈춘다.

    기존 저장소 실측: 429 뒤에 계속 두드리면 차단이 40분 넘게 길어졌다.
    """

_FETCH_JS = """
async ({url, referer, authToken}) => {
  try {
    const headers = {'Accept': 'application/json'};
    if (authToken) headers['Authorization'] = authToken;
    const response = await fetch(url, {headers, referrer: referer, referrerPolicy: 'unsafe-url'});
    return {status: response.status, body: await response.text()};
  } catch (error) {
    return {status: 0, body: String(error)};
  }
}
"""


class NaverLandSession:
    """한 브라우저 탭으로 네이버부동산 페이지 이동과 API 호출을 맡는다."""

    def __init__(self, page: Page, diagnostics_dir: Path) -> None:
        self.page = page
        self.auth_token = ""
        self.diagnostics_dir = diagnostics_dir
        self.current_referer = NAVER_ORIGIN + "/"
        page.on("request", self._capture_auth_token)

    def _capture_auth_token(self, request: Request) -> None:
        """페이지가 보내는 API 요청에서 Authorization 토큰을 받아 둔다(값은 로그에 남기지 않는다)."""
        if "new.land.naver.com/api" not in request.url:
            return
        token = request.headers.get("authorization", "")
        if token:
            self.auth_token = token

    def open(self, url: str) -> bool:
        """페이지로 이동한다. 실패하면 False (호출 측이 그 단위만 건너뛴다)."""
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=GOTO_TIMEOUT_MS)
            self.page.wait_for_timeout(AFTER_GOTO_WAIT_MS)
        except Exception as error:  # noqa: BLE001 — 페이지 단위 격리
            log.warning("페이지 이동 실패 %s: %s", url[:120], error)
            return False
        if url.startswith(NAVER_ORIGIN):
            self.current_referer = url
        return True

    def get_json(self, api_path: str, referer: str | None = None) -> Any | None:
        """new.land.naver.com/api 를 페이지 안 fetch 로 부른다. 실패하면 None."""
        referer_url = referer or self.current_referer
        for attempt in range(1, FETCH_MAX_ATTEMPTS + 1):
            try:
                result = self.page.evaluate(
                    _FETCH_JS,
                    {"url": api_path, "referer": referer_url, "authToken": self.auth_token},
                )
            except Exception as error:  # noqa: BLE001 — 호출 단위 격리
                log.warning("API 호출 실패(%d/%d) %s: %s", attempt, FETCH_MAX_ATTEMPTS, api_path[:100], error)
                result = {"status": 0, "body": ""}
            status = int(result.get("status") or 0)
            if status == HTTP_TOO_MANY_REQUESTS:
                raise RateLimitedError(f"429 요청 과다 — {api_path[:100]}")
            if status == 200:
                try:
                    return json.loads(result.get("body") or "")
                except json.JSONDecodeError:
                    log.warning("JSON 해석 실패 %s: %s", api_path[:100], (result.get("body") or "")[:120])
                    return None
            if status not in RETRYABLE_STATUSES or attempt == FETCH_MAX_ATTEMPTS:
                log.warning("API 응답 %d %s", status, api_path[:100])
                return None
            wait_sec = FETCH_BACKOFF_BASE_SEC * (2 ** (attempt - 1)) + random.uniform(0, 1)
            log.info("API 응답 %d — %.1f초 뒤 재시도 %s", status, wait_sec, api_path[:80])
            time.sleep(wait_sec)
        return None

    def save_diagnostics(self, label: str) -> None:
        """수집이 0건일 때 원인을 보려고 현재 화면과 주소를 남긴다(절대 예외를 던지지 않는다)."""
        try:
            self.diagnostics_dir.mkdir(parents=True, exist_ok=True)
            shot_path = self.diagnostics_dir / f"diag_{label}_{int(time.time())}.png"
            self.page.screenshot(path=str(shot_path))
            log.warning("진단 저장: url=%s title=%s shot=%s", self.page.url, self.page.title(), shot_path)
        except Exception as error:  # noqa: BLE001 — 진단 실패는 무시
            log.warning("진단 저장 실패: %s", error)


@contextmanager
def open_session(diagnostics_dir: Path, headless: bool = True) -> Iterator[NaverLandSession]:
    """크롬을 띄우고 land.naver.com 으로 세션을 연 뒤 NaverLandSession 을 돌려준다."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=headless, args=LAUNCH_ARGS)
        try:
            context = browser.new_context(user_agent=USER_AGENT, viewport=VIEWPORT, locale="ko-KR")
            session = NaverLandSession(context.new_page(), diagnostics_dir)
            if not session.open(WARM_UP_URL):
                log.warning("land.naver.com 첫 진입 실패 — 계속 진행")
            yield session
        finally:
            browser.close()
