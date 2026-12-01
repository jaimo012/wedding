"""카카오 로컬 API — 주소 → 좌표·지번(경매 주소를 구역 지도 판정에 쓰려고).

키: 프로젝트 .env 의 KAKAO_REST_API_KEY (깃에 올리지 않는다).
캐시: data/geo/kakao_cache.json — 같은 주소는 다시 묻지 않는다(무료 한도 하루 10만 건이지만 아껴 쓴다).
실패(키 없음·네트워크·결과 없음)는 None 을 돌려주고 로그에 남긴다. 호출 측은 '재개발닷컴 확인'으로 넘긴다.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
CACHE_PATH = PROJECT_ROOT / "data" / "geo" / "kakao_cache.json"
ADDRESS_URL = "https://dapi.kakao.com/v2/local/search/address.json"
MAX_ATTEMPTS = 3
LOT = re.compile(r"^(산\s?)?\d+(-\d+)?$")
PLACE_SUFFIX = ("동", "가", "리", "로", "길")

log = logging.getLogger("kakao")


def load_key(env_path: Path = ENV_PATH) -> str:
    """환경변수 → .env 순으로 카카오 REST 키를 찾는다. 없으면 빈 문자열."""
    key = os.environ.get("KAKAO_REST_API_KEY", "").strip()
    if key or not env_path.exists():
        return key
    for line in env_path.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "KAKAO_REST_API_KEY":
            return value.strip().strip('"').strip("'")
    return ""


def clean_address(text: str) -> str:
    """경매 주소에서 건물명·층·호를 떼고 '…동 1603-71' 또는 '…길 33' 까지만 남긴다."""
    head = str(text or "").split(",")[0]
    head = re.sub(r"\(.*?\)", " ", head)
    tokens = head.split()
    for index in range(1, len(tokens)):
        token = tokens[index]
        if token == "산" and index + 1 < len(tokens) and LOT.match(tokens[index + 1]):
            return " ".join(tokens[: index + 2])
        if LOT.match(token) and tokens[index - 1].endswith(PLACE_SUFFIX):
            return " ".join(tokens[: index + 1])
    return head.strip()


def pnu_from_address(address: dict[str, Any]) -> str:
    """카카오 지번 주소 → 필지번호 19자리(법정동코드 10 + 산 1/2 + 본번 4 + 부번 4). 모르면 빈 문자열."""
    code = str(address.get("b_code") or "")
    main = str(address.get("main_address_no") or "")
    if not re.fullmatch(r"\d{10}", code) or not main.isdigit():
        return ""
    sub = str(address.get("sub_address_no") or "0")
    return f"{code}{'2' if address.get('mountain_yn') == 'Y' else '1'}{main.zfill(4)}{(sub if sub.isdigit() else '0').zfill(4)}"


class KakaoGeocoder:
    """주소 → {'lat','lng','jibun','road'}. 캐시를 쓰고, 끝나면 save() 로 저장한다."""

    def __init__(self, key: str | None = None, cache_path: Path = CACHE_PATH) -> None:
        self.key = key if key is not None else load_key()
        self.cache_path = cache_path
        self.cache: dict[str, Any] = {}
        if cache_path.exists():
            try:
                self.cache = json.loads(cache_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self.cache = {}
        self.calls = 0

    @property
    def ready(self) -> bool:
        return bool(self.key)

    def geocode(self, address: str) -> dict[str, Any] | None:
        query = clean_address(address)
        if not query:
            return None
        cached = self.cache.get(query)
        if query in self.cache and (not cached or "pnu" in cached or not self.key):
            return cached or None  # 필지번호(pnu)가 없는 옛 캐시는 키가 있으면 한 번 다시 받는다
        if not self.key:
            return None
        result = self._request(query)
        if result is not False:  # False = 일시 오류(캐시하지 않는다)
            self.cache[query] = result
        return result or None

    def _request(self, query: str) -> dict[str, Any] | None | bool:
        url = f"{ADDRESS_URL}?{urllib.parse.urlencode({'query': query, 'size': 1})}"
        request = urllib.request.Request(url, headers={"Authorization": f"KakaoAK {self.key}"})
        wait = 1.0
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                self.calls += 1
                with urllib.request.urlopen(request, timeout=10) as response:
                    body = json.loads(response.read().decode("utf-8"))
                documents = body.get("documents") or []
                if not documents:
                    log.info("카카오 주소 결과 없음: %s", query)
                    return None
                doc = documents[0]
                return {
                    "lat": float(doc["y"]), "lng": float(doc["x"]),
                    "jibun": ((doc.get("address") or {}).get("address_name") or ""),
                    "road": ((doc.get("road_address") or {}).get("address_name") or ""),
                    "pnu": pnu_from_address(doc.get("address") or {}),
                }
            except urllib.error.HTTPError as error:
                if error.code in (401, 403):
                    log.error("카카오 키 거부(%s) — .env 의 KAKAO_REST_API_KEY 확인", error.code)
                    self.key = ""
                    return False
                log.warning("카카오 HTTP %s (%d/%d): %s", error.code, attempt, MAX_ATTEMPTS, query)
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as error:
                log.warning("카카오 호출 실패 (%d/%d): %s — %s", attempt, MAX_ATTEMPTS, query, error)
            time.sleep(wait)
            wait *= 2
        return False

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=0), encoding="utf-8")
