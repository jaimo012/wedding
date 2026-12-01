"""구역 상태 감시 — 탈락시킨 매물·구역 밖 매물이 나중에 지정되는 걸 놓치지 않는다(2026-12-02 알파 요청).

감시 대상:
  A. 알파·유진이 피드백 시트에서 '탈락'시킨 매매·경매
  B. 재개발닷컴이 '밖'이라고 한 매매 후보
  C. 공식 지도 '밖'으로 후보에서 빠진 매물(1차 조건 통과) — 하루 limit 건씩 돌아가며(30일이면 한 바퀴)
매일 지금 상태를 계산해 data/watch/zone_status.json 과 비교한다.
  - '없음' → '있음'(공식 지도 안·토지이용계획 재개발 지정·재개발닷컴 안·발표 후보지 근처)으로 바뀐 것을
    data/watch/changes_YYYY-MM-DD.json 에 적는다 — 아침 브리핑이 '다시 볼 매물'로 알린다. 탈락 표시는 자동으로 풀지 않는다.
  - C 중 토지이용계획에 재개발 지정이 새로 생긴 매물은 data/watch/revived.json 에 적는다 → 다음 구역 판정(zone_tag)이 '안'으로 살린다.
서울시 공식 지도(OA-22712, 반기 갱신)는 받은 지 30일이 지나면 다시 받는다(refresh_seoul_map).
실행: .venv\\Scripts\\python.exe -m naver_land.zone_watch [--limit 300] [--no-map-refresh]
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA = PROJECT_ROOT / "data"
WATCH_DIR = DATA / "watch"
STATUS_PATH = WATCH_DIR / "zone_status.json"
REVIVED_PATH = WATCH_DIR / "revived.json"
PNU_CACHE_PATH = DATA / "geo" / "pnu_by_point.json"
SEOUL_MAP_PATH = DATA / "geo" / "UQ120_도시계획사업_서울플랜플러스.zip"
SEOUL_MAP_URL = "https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?useCache=false"
SEOUL_MAP_BODY = {"infId": "OA-22712", "seq": "4", "seqNo": "4", "infSeq": "1"}
MAP_MAX_AGE_DAYS = 30
VWORLD_DATA_URL = "https://api.vworld.kr/req/data"
DEFAULT_LIMIT = 300
PAUSE_SEC = 0.2

log = logging.getLogger("zone_watch")


# ---------- 순수 판단(테스트 대상) ----------

def alive_reasons(status: dict[str, Any]) -> list[str]:
    """살아 있는 근거 목록(하나라도 있으면 '구역 안' 쪽). 발표 후보지 근처는 근거가 아니라 신호라 따로 본다."""
    reasons = []
    if status.get("공식지도") == "안":
        reasons.append("공식 지도 '안'")
    if status.get("토지이용"):
        reasons.append("토지이용계획: " + " · ".join(status["토지이용"]))
    if status.get("재개발닷컴") == "안":
        reasons.append("재개발닷컴 '안'")
    return reasons


def diff_status(previous: dict[str, Any] | None, current: dict[str, Any]) -> list[str]:
    """이전 상태와 비교해 새로 생긴 신호(사람이 다시 볼 이유). 이전 기록이 없으면 비교하지 않는다(첫 실행 알림 폭탄 방지)."""
    if not previous:
        return []
    found = []
    before = set(alive_reasons(previous))
    found += [reason for reason in alive_reasons(current) if reason not in before]
    if current.get("발표근처") and not previous.get("발표근처"):
        found.append(current["발표근처"])
    return found


# ---------- 자료 읽기 ----------

def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        log.warning("못 읽음: %s", path)
        return {}


def _csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def refresh_seoul_map(path: Path = SEOUL_MAP_PATH, max_age_days: int = MAP_MAX_AGE_DAYS) -> str:
    """서울시 공식 지도 zip 이 max_age_days 보다 오래됐으면 다시 받는다. 받은 파일이 zip·shp 가 아니면 옛 파일을 지킨다."""
    if path.exists() and (time.time() - path.stat().st_mtime) / 86400 < max_age_days:
        return "최신"
    tmp = path.with_suffix(".new")
    try:
        body = urllib.parse.urlencode(SEOUL_MAP_BODY).encode()
        with urllib.request.urlopen(urllib.request.Request(SEOUL_MAP_URL, data=body), timeout=120) as response:
            tmp.write_bytes(response.read())
        if not zipfile.is_zipfile(tmp) or not any(n.lower().endswith(".shp") for n in zipfile.ZipFile(tmp).namelist()):
            raise ValueError("zip·shp 아님")
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as error:
        log.warning("서울시 공식 지도 갱신 실패 — 옛 파일 유지: %s", error)
        tmp.unlink(missing_ok=True)
        return "실패"
    if path.exists():
        shutil.copy2(path, path.with_suffix(".bak"))
    tmp.replace(path)
    log.info("서울시 공식 지도 새로 받음(%d바이트)", path.stat().st_size)
    return "갱신"


class PointPnu:
    """좌표 → 필지번호(브이월드 연속지적도). 소수 5자리로 묶어 캐시한다. 키는 로그에 남기지 않는다."""

    def __init__(self, key: str, cache_path: Path = PNU_CACHE_PATH) -> None:
        self.key = key
        self.cache_path = cache_path
        self.cache: dict[str, str] = _json(cache_path) or {}
        self.calls = 0

    def get(self, lat: Any, lng: Any) -> str:
        try:
            point = f"{float(lat):.5f},{float(lng):.5f}"
        except (TypeError, ValueError):
            return ""
        if point in self.cache:
            return self.cache[point]
        if not self.key:
            return ""
        lat_s, lng_s = point.split(",")
        query = urllib.parse.urlencode({"service": "data", "request": "GetFeature", "data": "LP_PA_CBND_BUBUN", "key": self.key,
                                        "domain": "http://localhost", "geomFilter": f"POINT({lng_s} {lat_s})", "format": "json",
                                        "crs": "EPSG:4326", "geometry": "false", "size": 1})
        try:
            self.calls += 1
            with urllib.request.urlopen(f"{VWORLD_DATA_URL}?{query}", timeout=20) as response:
                body = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            log.warning("필지 찾기 실패 %s: %s", point, type(error).__name__)
            return ""
        features = (((body.get("response") or {}).get("result") or {}).get("featureCollection") or {}).get("features") or []
        pnu = str((features[0].get("properties") or {}).get("pnu") or "") if features else ""
        self.cache[point] = pnu
        return pnu

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")


# ---------- 실행 ----------

def outside_rotation(rows: list[dict[str, str]], status: dict[str, Any], limit: int) -> list[dict[str, str]]:
    """공식 지도 '밖' 매물 중 오래 안 본 것부터 limit 건(처음 보는 것 먼저)."""
    outside = [r for r in rows if r.get("구역판정") == "밖" and r.get("1차판정") != "탈락" and r.get("위도")]
    outside.sort(key=lambda r: (status.get(f"v:{r.get('매물번호')}") or {}).get("확인일", ""))
    return outside[:limit]


def run(limit: int = DEFAULT_LIMIT, map_refresh: bool = True, today: date | None = None) -> dict[str, Any]:
    from funnel import user_dropped_ids
    from naver_land.early_list import EarlyList
    from naver_land.kakao import KakaoGeocoder
    from naver_land.landuse import LandUseClient, load_key, pnu_of, signals

    today = today or date.today()
    summary: dict[str, Any] = {"지도갱신": refresh_seoul_map() if map_refresh else "건너뜀"}
    status: dict[str, Any] = _json(STATUS_PATH) or {}
    revived: dict[str, Any] = _json(REVIVED_PATH) or {}
    tagged = _csv(DATA / "villa" / "tagged_latest.csv")
    by_no = {r.get("매물번호", ""): r for r in tagged}
    candidates = {r.get("매물번호", "") for r in _csv(DATA / "villa" / "candidates_latest.csv")}
    details = _json(DATA / "villa" / "details.json") or {}
    jaegebal = _json(DATA / "villa" / "jaegebal_zone.json") or {}
    dropped = user_dropped_ids()
    geocoder = KakaoGeocoder()
    early = EarlyList.load(geocoder)
    landuse = LandUseClient()
    points = PointPnu(load_key())

    targets: dict[str, dict[str, str]] = {}
    for key in dropped:
        if key.startswith("v:") and key[2:] in by_no:
            targets[key] = by_no[key[2:]]
    for no, result in jaegebal.items():
        if result.get("판정") == "밖" and no in by_no:
            targets[f"v:{no}"] = by_no[no]
    for row in outside_rotation(tagged, status, limit):
        targets.setdefault(f"v:{row.get('매물번호')}", row)

    changes = []
    for key, row in targets.items():
        no = key[2:]
        pnu = pnu_of(details.get(no)) or points.get(row.get("위도"), row.get("경도"))
        entries = landuse.fetch(pnu) if pnu else None
        current = {
            "공식지도": row.get("구역판정", ""), "토지이용": signals(entries), "재개발닷컴": (jaegebal.get(no) or {}).get("판정", ""),
            "발표근처": early.signal(row.get("위도"), row.get("경도")) if early.sites else "", "확인일": today.isoformat(),
        }
        new = diff_status(status.get(key), current)
        if new:
            changes.append({"id": key, "탈락했던매물": key in dropped, "지역": row.get("지역", ""), "동": row.get("동", ""),
                            "가격(만원)": row.get("가격(만원)", ""), "새신호": new, "링크": row.get("링크", "")})
        if current["토지이용"] and row.get("구역판정") in ("밖", "초기구역 같은 동") and no not in candidates:
            revived[no] = {"지정": current["토지이용"], "확인일": today.isoformat()}
        status[key] = current
        time.sleep(PAUSE_SEC if pnu and not landuse.is_fresh(pnu) else 0)

    for key in [k for k in dropped if k.startswith("a:")]:  # 경매 탈락: 후보 파일의 구역 칸으로만 본다(조회 없음)
        rows = _csv(sorted((DATA / "auction").glob("candidates_2*.csv"))[-1]) if list((DATA / "auction").glob("candidates_2*.csv")) else []
        row = next((r for r in rows if f"a:{r.get('사건키')}" == key), None)
        if not row:
            continue
        land = [s for s in str(row.get("토지이용계획") or "").split(" · ") if s and s != "재개발 관련 지정 없음" and "존치" not in s]
        current = {"공식지도": row.get("구역판정", "") if "지도" in str(row.get("구역근거", "")) else "", "토지이용": land,
                   "재개발닷컴": row.get("구역판정", "") if "재개발닷컴" in str(row.get("구역근거", "")) else "",
                   "발표근처": row.get("발표후보지", ""), "확인일": today.isoformat()}
        new = diff_status(status.get(key), current)
        if new:
            changes.append({"id": key, "탈락했던매물": True, "지역": row.get("지역", ""), "주소": row.get("주소", ""),
                            "매각기일": row.get("매각기일", ""), "새신호": new})
        status[key] = current

    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    STATUS_PATH.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
    REVIVED_PATH.write_text(json.dumps(revived, ensure_ascii=False, indent=0), encoding="utf-8")
    (WATCH_DIR / f"changes_{today.isoformat()}.json").write_text(
        json.dumps({"만든시각": datetime.now().strftime("%Y-%m-%d %H:%M"), "변화": changes}, ensure_ascii=False, indent=1), encoding="utf-8")
    landuse.save(); points.save(); geocoder.save()
    summary.update({"감시": len(targets), "변화": len(changes), "되살림누적": len(revived),
                    "필지찾기": points.calls, "토지이용조회": landuse.calls})
    return summary


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="탈락·구역 밖 매물이 새로 지정되는지 감시")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="공식 지도 '밖' 매물을 하루 몇 건씩 돌아가며 볼지")
    parser.add_argument("--no-map-refresh", action="store_true")
    args = parser.parse_args(argv)
    summary = run(args.limit, not args.no_map_refresh)
    print(f"[구역 감시] {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
