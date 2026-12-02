"""공개 사이트의 잠긴 칸 — 매물 주소(지번)를 비밀 문구를 아는 브라우저에서만 풀리게 암호화한다(2026-12-02 알파 요청).

왜: 알파는 주소를 복사해 재개발닷컴에서 바로 검색하고 싶다. 하지만 사이트는 공개라 매물 지번을 그대로 실을 수 없다
(2026-12-02 전체 공개 시도가 '지번 대량 공개'로 막힘). 그래서 피드백 시트의 비밀 문구(FEEDBACK_SECRET)로 잠근다.
'시트 연결'을 한 브라우저(비밀 문구가 저장돼 있음)만 주소가 보인다. 경매 주소는 법원 공개 자료라 잠그지 않는다.

방식(파이썬 표준 라이브러리만 — 브라우저 WebCrypto 로 똑같이 푼다, web/vault.js):
  키 = PBKDF2-HMAC-SHA256(비밀 문구, salt, ITERATIONS) 32바이트
  암호 = 평문 XOR 키흐름, 키흐름 블록 i = HMAC-SHA256(키, b"ks" + nonce + i(4바이트 빅엔디언))
  검사값 = HMAC-SHA256(키, b"tag" + nonce + 암호)[:16]
  저장 = base64(nonce 16바이트 + 암호 + 검사값)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from typing import Any

ITERATIONS = 150_000
NONCE_BYTES = 16
TAG_BYTES = 16
KEY_BYTES = 32


def derive_key(secret: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    if not secret:
        raise ValueError("비밀 문구가 비어 있다")
    return hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, iterations, KEY_BYTES)


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    blocks = []
    for index in range((length + 31) // 32):
        blocks.append(hmac.new(key, b"ks" + nonce + index.to_bytes(4, "big"), hashlib.sha256).digest())
    return b"".join(blocks)[:length]


def seal(text: str, key: bytes, nonce: bytes | None = None) -> str:
    nonce = nonce or os.urandom(NONCE_BYTES)
    plain = text.encode("utf-8")
    cipher = bytes(a ^ b for a, b in zip(plain, _keystream(key, nonce, len(plain))))
    tag = hmac.new(key, b"tag" + nonce + cipher, hashlib.sha256).digest()[:TAG_BYTES]
    return base64.b64encode(nonce + cipher + tag).decode("ascii")


def open_sealed(token: str, key: bytes) -> str:
    """seal 의 반대(테스트·확인용). 검사값이 틀리면 ValueError."""
    raw = base64.b64decode(token)
    nonce, cipher, tag = raw[:NONCE_BYTES], raw[NONCE_BYTES:-TAG_BYTES], raw[-TAG_BYTES:]
    expected = hmac.new(key, b"tag" + nonce + cipher, hashlib.sha256).digest()[:TAG_BYTES]
    if not hmac.compare_digest(tag, expected):
        raise ValueError("비밀 문구가 다르거나 자료가 깨졌다")
    return bytes(a ^ b for a, b in zip(cipher, _keystream(key, nonce, len(cipher)))).decode("utf-8")


class Sealer:
    """한 번 만든 키로 여러 칸을 잠근다(사이트 한 번 만들 때 하나 — 브라우저도 키를 한 번만 만든다)."""

    def __init__(self, secret: str) -> None:
        self.salt = os.urandom(16)
        self.key = derive_key(secret, self.salt)

    def meta(self) -> dict[str, Any]:
        return {"v": 1, "salt": base64.b64encode(self.salt).decode("ascii"), "iter": ITERATIONS}

    def seal(self, text: str) -> str:
        return seal(text, self.key)


def build_vault(entries: dict[str, str], secret: str, sealer: Sealer | None = None) -> dict[str, Any] | None:
    """{매물ID: 주소} → 사이트에 싣는 잠긴 칸. 비밀 문구가 없으면 None(주소를 아예 안 싣는다)."""
    if not secret or not entries:
        return None
    sealer = sealer or Sealer(secret)
    return {**sealer.meta(), "items": {item_id: sealer.seal(text) for item_id, text in entries.items() if text}}


def full_address(region: str, lot: str) -> str:
    """'서울시 관악구' + '봉천동 635-124' → '서울특별시 관악구 봉천동 635-124'(재개발닷컴 검색에 그대로 붙인다)."""
    region = str(region or "").replace("서울시", "서울특별시", 1)
    return f"{region} {lot}".strip() if lot else ""


# ---------- 비밀번호 로그인(2026-12-02 알파: '시트 연결'에 긴 비밀 문구를 매번 붙이기 불편) ----------
# 알파가 정한 비밀번호로 FEEDBACK_SECRET 을 한 번 더 잠가 사이트(login.json)에 싣는다.
# 브라우저는 비밀번호로 이걸 풀어 비밀 문구를 얻고, 그다음은 예전과 같다(시트·잠긴 칸).
# 비밀번호는 어디에도 저장하지 않는다. 잠긴 값은 공개라 짧은 비밀번호는 오프라인 대입에 약하다 → 반복 횟수를 크게.
LOGIN_ITERATIONS = 600_000
LOGIN_MIN_LENGTH = 8


def wrap_login(secret: str, password: str, salt: bytes | None = None) -> dict[str, Any]:
    """비밀 문구를 비밀번호로 잠근 login.json 내용 {v, salt, iter, token}. 비밀번호가 짧으면 ValueError."""
    if not secret:
        raise ValueError("비밀 문구(FEEDBACK_SECRET)가 비어 있다")
    if len(password or "") < LOGIN_MIN_LENGTH:
        raise ValueError(f"비밀번호는 {LOGIN_MIN_LENGTH}자 이상")
    salt = salt or os.urandom(16)
    key = derive_key(password, salt, LOGIN_ITERATIONS)
    return {"v": 1, "salt": base64.b64encode(salt).decode("ascii"), "iter": LOGIN_ITERATIONS, "token": seal(secret, key)}


def unwrap_login(login: dict[str, Any], password: str) -> str:
    """wrap_login 의 반대(확인용). 비밀번호가 틀리면 ValueError."""
    key = derive_key(password, base64.b64decode(login["salt"]), int(login["iter"]))
    return open_sealed(login["token"], key)
