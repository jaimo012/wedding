"""번지를 숨긴 매물의 번지 채우기(2026-12-03 알파: "로그인해도 주소 복사가 막혀").

원인: 중개사가 네이버에 번지를 안 올린 매물(후보의 약 30%)은 풀 주소가 없다.
방법(정확한 것부터):
  1) 같은 집의 다른 매물 — 같은 동·전용·층·가격이고 30m 안인 매물이 번지를 공개했으면 그 번지.
  2) 매물 좌표 → 카카오 '좌표로 주소 찾기'(coord2address)의 지번 → 화면에 '(추정)' 표시.
시험(2026-12-03): 번지 아는 40건 중 번지 일치 35건, 본번 일치 40건.
번지 숨긴 매물의 좌표도 정확했다(같은 집 짝 692쌍 중 682쌍이 30m 안).

캐시: data/geo/lot_guess_cache.json (좌표 → 지번). 카카오 키는 로그에 남기지 않는다.
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from math import cos, radians, sqrt
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_PATH = PROJECT_ROOT / "data" / "geo" / "lot_guess_cache.json"
ENV_PATH = PROJECT_ROOT / ".env"
COORD2ADDRESS_URL = "https://dapi.kakao.com/v2/local/geo/coord2address.json"
TWIN_MAX_M = 30
MAX_CALLS_PER_RUN = 1500
CALL_GAP_SEC = 0.05
TIMEOUT_SEC = 10
GUESS_MARK = " (추정)"

log = logging.getLogger("lot_guess")
Fetch = Callable[[float, float], str]


def _distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    dy = (a[0] - b[0]) * 111_000
    dx = (a[1] - b[1]) * 111_000 * cos(radians(a[0]))
    return sqrt(dx * dx + dy * dy)


def _point(item: dict[str, Any]) -> tuple[float, float] | None:
    try:
        return float(item["lat"]), float(item["lng"])
    except (KeyError, TypeError, ValueError):
        return None


def _twin_key(item: dict[str, Any]) -> tuple[Any, ...]:
    return item.get("dong"), item.get("areaSqm"), item.get("floor"), item.get("priceManwon")


def twin_lots(items: list[dict[str, Any]], lots: dict[str, str]) -> dict[str, str]:
    """번지 숨긴 매물 → 같은 집 다른 매물이 공개한 번지. lots = {매물ID: 번지}(공개된 것만)."""
    known: dict[tuple[Any, ...], list[tuple[tuple[float, float], str]]] = {}
    for item in items:
        point, lot = _point(item), lots.get(item["id"])
        if point and lot:
            known.setdefault(_twin_key(item), []).append((point, lot))
    found = {}
    for item in items:
        point = _point(item)
        if item["id"] in lots or not point:
            continue
        near = [lot for other, lot in known.get(_twin_key(item), []) if _distance_m(point, other) <= TWIN_MAX_M]
        if near:
            found[item["id"]] = near[0]
    return found


def _kakao_key() -> str:
    if not ENV_PATH.exists():
        return ""
    match = re.search(r"^KAKAO_REST_API_KEY=(.*)$", ENV_PATH.read_text(encoding="utf-8-sig"), re.M)
    return match.group(1).strip() if match else ""


def kakao_fetch(key: str) -> Fetch:
    """좌표 → '동 본번-부번'(카카오 지번 주소). 못 찾으면 ''."""
    def fetch(lat: float, lng: float) -> str:
        query = urllib.parse.urlencode({"x": lng, "y": lat})
        request = urllib.request.Request(f"{COORD2ADDRESS_URL}?{query}", headers={"Authorization": f"KakaoAK {key}"})
        documents = json.loads(urllib.request.urlopen(request, timeout=TIMEOUT_SEC).read()).get("documents") or []
        address = (documents[0].get("address") or {}) if documents else {}
        if not address.get("main_address_no"):
            return ""
        mountain = "산 " if address.get("mountain_yn") == "Y" else ""
        sub = f"-{address['sub_address_no']}" if address.get("sub_address_no") else ""
        return f"{address.get('region_3depth_name', '')} {mountain}{address['main_address_no']}{sub}".strip()
    return fetch


def coord_lots(items: list[dict[str, Any]], skip: set[str], fetch: Fetch | None = None,
               cache_path: Path = CACHE_PATH, max_calls: int = MAX_CALLS_PER_RUN) -> dict[str, str]:
    """skip 에 없는 매물 → 좌표로 찾은 번지. 캐시를 먼저 보고, 없으면 카카오에 묻는다(키가 없으면 캐시만)."""
    try:
        cache: dict[str, str] = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    except (OSError, json.JSONDecodeError):
        cache = {}
    if fetch is None:
        key = _kakao_key()
        fetch = kakao_fetch(key) if key else None
    found, calls, failed = {}, 0, 0
    for item in items:
        point = _point(item)
        if item["id"] in skip or not point:
            continue
        cache_key = f"{point[0]:.6f},{point[1]:.6f}"
        if cache_key not in cache and fetch and calls < max_calls:
            try:
                cache[cache_key] = fetch(*point)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as error:
                failed += 1
                log.warning("좌표 번지 조회 실패: %s", type(error).__name__)
            calls += 1
            time.sleep(CALL_GAP_SEC)
        if cache.get(cache_key):
            found[item["id"]] = cache[cache_key]
    if calls:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        log.info("좌표 번지 조회 %d건(실패 %d)", calls, failed)
    return found
