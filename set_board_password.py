r"""보드 로그인 비밀번호 정하기(2026-12-02 알파 요청) — 알파가 직접 터미널에서 실행한다.

입력한 비밀번호는 화면에 안 보이고 어디에도 저장되지 않는다.
비밀 문구(.env FEEDBACK_SECRET)를 이 비밀번호로 잠근 값만 notes/board_login.json 에 쓴다.
그다음 publish_site.py 가 그 값을 site/login.json 으로 싣는다.

실행: .venv\Scripts\python.exe set_board_password.py
"""
from __future__ import annotations

import getpass
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

from naver_land.site_vault import LOGIN_MIN_LENGTH, unwrap_login, wrap_login
from publish_site import feedback_secret

LOGIN_PATH = Path(__file__).resolve().parent / "notes" / "board_login.json"
RECOMMENDED_LENGTH = 10
logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("set_board_password")


def main() -> int:
    """비밀번호 두 번 입력 → 잠근 값 저장. 성공 0, 실패 1."""
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    secret = feedback_secret()
    if not secret:
        log.error("[실패] .env 에 FEEDBACK_SECRET 이 없어 — 시트 비밀 문구부터 있어야 해")
        return 1
    log.info("보드 로그인 비밀번호를 정해 줘(%d자 이상, %d자 이상 권장, 다른 사이트와 다른 것). 입력해도 화면엔 안 보여.",
             LOGIN_MIN_LENGTH, RECOMMENDED_LENGTH)
    first = getpass.getpass("비밀번호: ")
    second = getpass.getpass("한 번 더: ")
    if first != second:
        log.error("[실패] 두 번 입력한 게 달라 — 다시 실행해")
        return 1
    try:
        login = wrap_login(secret, first)
    except ValueError as error:
        log.error("[실패] %s", error)
        return 1
    if unwrap_login(login, first) != secret:
        log.error("[실패] 잠근 값을 다시 풀어 봤는데 안 맞아 — Chatty 에게 알려 줘")
        return 1
    if len(first) < RECOMMENDED_LENGTH:
        log.warning("[주의] %d자 — 쓸 수는 있지만 %d자 이상이면 더 안전해", len(first), RECOMMENDED_LENGTH)
    LOGIN_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOGIN_PATH.write_text(json.dumps({**login, "set_at": datetime.now().strftime("%Y-%m-%d %H:%M")}, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    log.info("[완료] 비밀번호 등록됨 → %s (비밀번호 자체는 저장 안 함). 이제 Chatty 가 사이트에 올리면 돼.", LOGIN_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
