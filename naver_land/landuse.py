"""브이월드 토지이용계획 속성조회 — 필지(PNU)마다 지정된 지역·지구에서 재개발 관련 지정을 찾는다.

2026-12-01 시험(재개발닷컴으로 확인된 매물 50건):
- 재개발닷컴 '안' 29건 중 26건에 아래 SIGNAL_CODES 중 하나 이상이 있었다(없던 3건: 상도22 2건, 지역주택조합 1건).
- 재개발닷컴 '밖' 21건에는 하나도 없었다. '초기구역 같은 동' 표본 120건에도 없었다.
쓰는 법: 신호가 있으면 '구역 안일 가능성 높음' → 재개발닷컴 조회 1순위(구역 이름·단계를 받으려고).
신호가 없다고 '밖'으로 확정하지는 않는다(연번부여 단계 가로주택·후보지는 아직 지정이 없을 수 있다).
'토지거래계약에관한허가구역'은 서울 전역에 걸려 있어 신호로 쓰지 않는다.
키: .env 의 VWORLD_API_KEY(알파가 브이월드에서 발급, 2026-12-01). 화면 표시상 하루 한도 없음.
캐시: data/geo/landuse_cache.json — 같은 필지는 30일 동안 다시 묻지 않는다.
실행: .venv\\Scripts\\python.exe -m naver_land.landuse [--limit 3000]
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
CACHE_PATH = PROJECT_ROOT / "data" / "geo" / "landuse_cache.json"
CANDIDATES = PROJECT_ROOT / "data" / "villa" / "candidates_latest.csv"
DETAILS = PROJECT_ROOT / "data" / "villa" / "details.json"
API_URL = "https://api.vworld.kr/ned/data/getLandUseAttr"
DOMAIN = "http://localhost"  # 인증키에 등록한 서비스 URL
REFRESH_DAYS = 30
PAUSE_SEC = 0.25
TIMEOUT_SEC = 20
MAX_ATTEMPTS = 3
DEFAULT_LIMIT = 3000

# 재개발 관련 지정(신호). 관계가 '접함'(경계에 닿기만 함)이면 세지 않는다.
SIGNAL_CODES: dict[str, str] = {
    "UDT100": "정비구역",
    "UDT999": "정비구역(기타)",
    "UDR100": "재개발구역",
    "UDK200": "소규모주택정비 관리지역(모아타운)",
    "UDK300": "소규모주택정비 사업시행구역",
    "UDL200": "도심 공공주택 복합지구",
    "UDX100": "건축허가·착공제한지역",  # 신통 후보지·추진 초기에 거는 제한 — 초기 단계 신호
    "UQQ900": "개발행위허가제한지역",
}
# 약한 신호: 지구 전체 경계라 존치구역도 덮는다(길음동 1238 사례) — 1순위로 올리지 않고 표시만.
WEAK_CODES: dict[str, str] = {"UDA100": "재정비촉진지구"}
RELATION_TOUCH = "접함"

log = logging.getLogger("landuse")


def load_key(env_path: Path = ENV_PATH) -> str:
    match = re.search(r"^VWORLD_API_KEY=(.*)$", env_path.read_text(encoding="utf-8"), re.M) if env_path.exists() else None
    return match.group(1).strip().strip('"').strip("'") if match else ""


def pnu_of(detail: dict[str, Any] | None) -> str:
    """네이버 상세 원본의 필지번호(19자리). 없으면 빈 문자열."""
    pnu = (((detail or {}).get("원본") or {}).get("articleDetail") or {}).get("pnu") or ""
    return str(pnu) if re.fullmatch(r"\d{19}", str(pnu)) else ""


def signals(entries: list[list[str]] | None) -> list[str]:
    """재개발 관련 지정 이름(중복 없이). entries = [[코드, 이름, 관계], ...]."""
    found = [SIGNAL_CODES[code] for code, _, relation in (entries or []) if code in SIGNAL_CODES and relation != RELATION_TOUCH]
    return list(dict.fromkeys(found))


# 제한 고시(건축허가·착공 제한, 개발행위허가 제한)만으로는 '구역 안'이라 하지 않는다 — 어느 사업인지 모른다.
# 2026-12-02 알파: 구역 이름 없이 제한만 걸린 북가좌·구의 매물을 둘 다 내림 → '확인 대기'로 둔다.
RESTRICTION_ONLY = frozenset({"건축허가·착공제한지역", "개발행위허가제한지역"})


def zone_evidence(found: list[str] | None) -> list[str]:
    """'구역 안' 근거로 쓰는 지정만(정비구역·관리지역·사업시행구역 등). 제한 고시만 있으면 빈 목록."""
    return [name for name in (found or []) if name not in RESTRICTION_ONLY]


def weak_signals(entries: list[list[str]] | None) -> list[str]:
    found = [WEAK_CODES[code] for code, _, relation in (entries or []) if code in WEAK_CODES and relation != RELATION_TOUCH]
    return list(dict.fromkeys(found))


class LandUseClient:
    """PNU → [[코드, 이름, 관계], ...]. 캐시를 쓰고 save() 로 저장한다. 키는 로그에 남기지 않는다."""

    def __init__(self, key: str | None = None, cache_path: Path = CACHE_PATH, today: date | None = None) -> None:
        self.key = key if key is not None else load_key()
        self.cache_path = cache_path
        self.today = today or date.today()
        self.cache: dict[str, Any] = {}
        if cache_path.exists():
            try:
                self.cache = json.loads(cache_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                log.warning("토지이용계획 캐시를 못 읽음 — 새로 만든다")
        self.calls = 0

    @property
    def ready(self) -> bool:
        return bool(self.key)

    def is_fresh(self, pnu: str) -> bool:
        entry = self.cache.get(pnu) or {}
        try:
            return (self.today - date.fromisoformat(entry.get("확인일", ""))).days < REFRESH_DAYS
        except ValueError:
            return False

    def cached(self, pnu: str) -> list[list[str]] | None:
        entry = self.cache.get(pnu)
        return entry.get("지정") if entry else None

    def fetch(self, pnu: str) -> list[list[str]] | None:
        """캐시가 새것이면 캐시, 아니면 조회. 실패하면 캐시(있으면) 또는 None."""
        if self.is_fresh(pnu):
            return self.cached(pnu)
        if not self.key:
            return self.cached(pnu)
        query = urllib.parse.urlencode({"pnu": pnu, "key": self.key, "domain": DOMAIN, "format": "json", "numOfRows": 100})
        wait = 1.0
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                self.calls += 1
                with urllib.request.urlopen(f"{API_URL}?{query}", timeout=TIMEOUT_SEC) as response:
                    body = json.loads(response.read().decode("utf-8"))
                fields = (body.get("landUses") or {}).get("field") or []
                entries = [[str(f.get("prposAreaDstrcCode") or ""), str(f.get("prposAreaDstrcCodeNm") or ""),
                            str(f.get("cnflcAtNm") or "")] for f in fields]
                self.cache[pnu] = {"확인일": self.today.isoformat(), "지정": entries}
                return entries
            except urllib.error.HTTPError as error:
                log.warning("토지이용계획 HTTP %s (%d/%d) pnu=%s", error.code, attempt, MAX_ATTEMPTS, pnu)
                if error.code in (401, 403):
                    self.key = ""
                    log.error("브이월드 키 거부 — .env 의 VWORLD_API_KEY·등록 서비스 URL 확인")
                    break
            except (urllib.error.URLError, TimeoutError, ValueError) as error:
                log.warning("토지이용계획 조회 실패 (%d/%d) pnu=%s: %s", attempt, MAX_ATTEMPTS, pnu, type(error).__name__)
            time.sleep(wait)
            wait *= 2
        return self.cached(pnu)

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")


def villa_pnus(rows: list[dict[str, str]], details: dict[str, Any]) -> list[str]:
    """조회 대상 필지: 상세 통과·확인이고 PNU 가 있는 후보(중복 없이, 후보 순서대로)."""
    pnus = []
    for row in rows:
        detail = details.get(str(row.get("매물번호") or "")) or {}
        if detail.get("상세판정") in ("통과", "확인") and pnu_of(detail):
            pnus.append(pnu_of(detail))
    return list(dict.fromkeys(pnus))


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="매매 후보 필지 토지이용계획(브이월드) 조회")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    args = parser.parse_args(argv)
    client = LandUseClient()
    if not client.ready:
        log.error("VWORLD_API_KEY 가 .env 에 없다 — 건너뛴다")
        return 0
    with CANDIDATES.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    details = json.loads(DETAILS.read_text(encoding="utf-8")) if DETAILS.exists() else {}
    todo = [p for p in villa_pnus(rows, details) if not client.is_fresh(p)][: args.limit]
    log.info("[토지이용계획] 대상 필지 %d건 중 이번에 %d건", len(villa_pnus(rows, details)), len(todo))
    hits = 0
    for index, pnu in enumerate(todo, start=1):
        if not client.ready:
            break
        if signals(client.fetch(pnu)):
            hits += 1
        if index % 100 == 0:
            client.save()
            log.info("[토지이용계획] %d/%d (재개발 신호 %d)", index, len(todo), hits)
        time.sleep(PAUSE_SEC)
    client.save()
    print(f"[토지이용계획] 조회 {client.calls}회, 새로 본 필지 {len(todo)}건 중 재개발 신호 {hits}건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
