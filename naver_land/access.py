"""역 접근성·언덕 기준 — 알파 피드백(2026-12-02 탈락 30건: 역·교통 22, 언덕 14)에서 뽑은 기준으로 후보를 거른다.

기준(숫자는 config/access_rules.json):
  ① 서울: 가장 가까운 지하철역 직선거리 800m 초과 → 탈락 / 경기: 감점만
  ② 가장 가까운 역보다 30m 이상 높은 곳 → 탈락(언덕)
  ③ 구별 허용 역: 은평구는 연신내·불광역, 노원구는 노원·중계·하계·광운대역 반경 800m 안만
  ④ 사용승인 2019년 이후 신축 → 탈락 아님, '입주권 확인 필수' 경고(사이트·브리핑)
자료: 카카오 로컬 '지하철역' 분류 검색(좌표만 보냄), Open-Meteo 지형 고도(무료, 90m 격자, 좌표만 보냄). 둘 다 캐시한다.
실행: .venv\\Scripts\\python.exe -m naver_land.access   (매매 후보 파일에서 탈락분을 빼서 따로 저장)
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from naver_land.early_list import distance_m
from naver_land.kakao import load_key

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = PROJECT_ROOT / "config" / "access_rules.json"
STATION_CACHE = PROJECT_ROOT / "data" / "geo" / "station_cache.json"
ELEV_CACHE = PROJECT_ROOT / "data" / "geo" / "elevation_cache.json"
CANDIDATES = PROJECT_ROOT / "data" / "villa" / "candidates_latest.csv"
DROPPED_OUT = PROJECT_ROOT / "data" / "villa" / "candidates_access_dropped.csv"
CATEGORY_URL = "https://dapi.kakao.com/v2/local/search/category.json"
KEYWORD_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
ELEV_URL = "https://api.open-meteo.com/v1/elevation"
ELEV_BATCH = 100
ELEV_PAUSE_SEC = 12.0  # 100점 묶음마다 12초 — 분당 500점(한도 600)
ELEV_MAX_POINTS_PER_RUN = 4000  # 시간당 한도 5,000점 아래
ACCESS_COLUMNS = ("가까운역", "역거리m", "역보다높이m", "접근판정", "접근사유", "입주권확인")
VERDICT_PASS, VERDICT_MINUS, VERDICT_DROP, VERDICT_UNKNOWN = "통과", "감점", "탈락", "모름"

log = logging.getLogger("access")


def load_rules(path: Path = RULES_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def gu_of(region: str) -> str:
    """'서울시 은평구' → '은평구', '경기도 성남시 중원구' → '중원구'."""
    parts = str(region or "").split()
    return next((p for p in reversed(parts) if p.endswith("구")), "")


def evaluate(region: str, station: str, dist: float | None, climb: float | None,
             allowed_dists: dict[str, float] | None, built_year: Any, rules: dict[str, Any]) -> dict[str, str]:
    """한 매물의 접근성 판정(순수 함수). allowed_dists = {허용역 이름: 직선거리m} — 그 구에 허용역 규칙이 없으면 None."""
    reasons: list[str] = []
    verdict = VERDICT_PASS
    seoul = str(region).startswith("서울")
    if dist is None:
        verdict = VERDICT_UNKNOWN
        reasons.append("좌표·역 정보 없음")
    else:
        if seoul and dist > rules["서울_역최대m"]:
            verdict = VERDICT_DROP
            reasons.append(f"역 직선 {dist:.0f}m(>{rules['서울_역최대m']}m)")
        elif not seoul and dist > rules["경기_역감점m"]:
            verdict = VERDICT_MINUS
            reasons.append(f"역 직선 {dist:.0f}m(감점)")
    if climb is not None and climb >= rules["언덕_역보다높이m"]:
        verdict = VERDICT_DROP
        reasons.append(f"{station or '역'}보다 {climb:.0f}m 높음(언덕)")
    if allowed_dists is not None:
        near = [name for name, d in allowed_dists.items() if d <= rules["허용역반경m"]]
        if not near:
            verdict = VERDICT_DROP
            names = "·".join(n.replace("역", "") for n in allowed_dists)
            reasons.append(f"{gu_of(region)}는 {names}역 {rules['허용역반경m']}m 안만")
    warning = ""
    try:
        if built_year and int(float(built_year)) >= rules["신축경고_사용승인연도"]:
            warning = f"{int(float(built_year))}년 신축 — 권리산정기준일 확인 필수(현금청산 위험)"
    except (TypeError, ValueError):
        pass
    return {"접근판정": verdict, "접근사유": " · ".join(reasons), "입주권확인": warning}


class AccessJudge:
    """카카오 역 검색 + Open-Meteo 고도. 캐시를 쓰고 save() 로 저장한다. 키는 로그에 남기지 않는다."""

    def __init__(self, rules: dict[str, Any] | None = None, key: str | None = None) -> None:
        self.rules = rules or load_rules()
        self.key = key if key is not None else load_key()
        self.stations: dict[str, Any] = _read(STATION_CACHE)
        self.elev: dict[str, float] = _read(ELEV_CACHE)
        self.calls = 0

    @staticmethod
    def _pt(lat: Any, lng: Any) -> str:
        return f"{float(lat):.4f},{float(lng):.4f}"

    def _kakao(self, url: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.key:
            return []
        request = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}", headers={"Authorization": f"KakaoAK {self.key}"})
        try:
            self.calls += 1
            with urllib.request.urlopen(request, timeout=15) as response:
                return json.loads(response.read().decode("utf-8")).get("documents") or []
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                log.error("카카오 키 거부(%s) — 역 검색 중단", error.code)
                self.key = ""
            return []
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            log.warning("카카오 역 검색 실패: %s", type(error).__name__)
            return []

    def nearest(self, lat: Any, lng: Any) -> dict[str, Any] | None:
        point = self._pt(lat, lng)
        if point not in self.stations:
            docs = self._kakao(CATEGORY_URL, {"category_group_code": "SW8", "x": lng, "y": lat, "radius": 3000, "sort": "distance", "size": 1})
            if not docs and not self.key:
                return None
            entry: dict[str, Any] = {}
            if docs:
                y, x = float(docs[0]["y"]), float(docs[0]["x"])
                raw = str(docs[0].get("distance") or "")
                # 카카오가 거리 칸을 비워 줄 때가 있다(2026-12-02) — 그땐 좌표로 직선거리를 잰다
                meters = int(raw) if raw.isdigit() else round(distance_m(float(lat), float(lng), y, x))
                entry = {"역": docs[0]["place_name"], "거리m": meters, "위도": y, "경도": x}
            self.stations[point] = entry
            if self.calls % 200 == 0:
                self.save()  # 중간 저장 — 중간에 멈춰도 다시 묻지 않게
            time.sleep(0.05)
        return self.stations[point] or None

    def station_point(self, name: str) -> tuple[float, float] | None:
        key = f"역:{name}"
        if key not in self.stations:
            docs = [d for d in self._kakao(KEYWORD_URL, {"query": name, "category_group_code": "SW8", "size": 5})
                    if str(d.get("place_name", "")).startswith(name)]
            self.stations[key] = {"위도": float(docs[0]["y"]), "경도": float(docs[0]["x"])} if docs else {}
        entry = self.stations[key]
        return (entry["위도"], entry["경도"]) if entry else None

    def fill_elevations(self, points: list[tuple[float, float]], max_points: int = ELEV_MAX_POINTS_PER_RUN) -> None:
        """고도를 묶어서 받는다. Open-Meteo 무료 한도(분당 600점·시간당 5,000점)를 넘지 않게 천천히,
        한 번에 max_points 까지만. 429(한도 초과)면 멈추고 나머지는 다음 실행에서 이어 받는다(캐시)."""
        todo = list(dict.fromkeys(self._pt(a, b) for a, b in points if self._pt(a, b) not in self.elev))[:max_points]
        for start in range(0, len(todo), ELEV_BATCH):
            chunk = todo[start:start + ELEV_BATCH]
            lats, lngs = zip(*(p.split(",") for p in chunk))
            query = urllib.parse.urlencode({"latitude": ",".join(lats), "longitude": ",".join(lngs)})
            try:
                with urllib.request.urlopen(f"{ELEV_URL}?{query}", timeout=30) as response:
                    values = json.loads(response.read().decode("utf-8")).get("elevation") or []
            except urllib.error.HTTPError as error:
                if error.code == 429:
                    log.warning("고도 무료 한도 초과 — 남은 %d점은 다음 실행에서", len(todo) - start)
                    return
                log.warning("고도 조회 실패(%d점): HTTP %s", len(chunk), error.code)
                continue
            except (urllib.error.URLError, TimeoutError, ValueError) as error:
                log.warning("고도 조회 실패(%d점): %s", len(chunk), type(error).__name__)
                continue
            self.elev.update({p: float(v) for p, v in zip(chunk, values) if v is not None})
            self.save()
            time.sleep(ELEV_PAUSE_SEC)

    def judge_rows(self, rows: list[dict[str, Any]], lat_key: str = "위도", lng_key: str = "경도",
                   built_years: dict[str, Any] | None = None, id_key: str = "매물번호") -> list[dict[str, str]]:
        """여러 행을 한꺼번에 판정(고도는 묶어서 조회). 각 행의 접근 칸 사전 목록을 돌려준다."""
        allowed_points = {gu: {n: self.station_point(n) for n in names} for gu, names in self.rules["구별허용역"].items()}
        found = []
        for row in rows:
            try:
                lat, lng = float(row.get(lat_key) or ""), float(row.get(lng_key) or "")
            except ValueError:
                found.append((row, None, None, None))
                continue
            found.append((row, lat, lng, self.nearest(lat, lng)))
        # 역 고도 먼저(몇백 곳) — 역 고도가 있어야 매물마다 '역보다 몇 m 높은지'를 잰다
        self.fill_elevations([(s["위도"], s["경도"]) for _, a, _, s in found if s] +
                             [(a, b) for _, a, b, s in found if a is not None])
        out = []
        for row, lat, lng, station in found:
            dist = float(station["거리m"]) if station else None
            climb = None
            if station:
                here, there = self.elev.get(self._pt(lat, lng)), self.elev.get(self._pt(station["위도"], station["경도"]))
                climb = here - there if here is not None and there is not None else None
            gu = gu_of(row.get("지역", ""))
            allowed = None
            if gu in allowed_points and lat is not None:
                allowed = {n: distance_m(lat, lng, *p) for n, p in allowed_points[gu].items() if p}
            year = (built_years or {}).get(str(row.get(id_key) or ""))
            result = evaluate(row.get("지역", ""), station["역"] if station else "", dist, climb, allowed, year, self.rules)
            result.update({"가까운역": station["역"] if station else "", "역거리m": f"{dist:.0f}" if dist is not None else "",
                           "역보다높이m": f"{climb:.0f}" if climb is not None else ""})
            out.append(result)
        return out

    def save(self) -> None:
        for path, data in ((STATION_CACHE, self.stations), (ELEV_CACHE, self.elev)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _read(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def apply_villa(judge: AccessJudge | None = None) -> dict[str, int]:
    """매매 후보 파일에 접근 칸을 붙이고, '탈락'은 후보에서 빼서 candidates_access_dropped.csv 에 둔다."""
    judge = judge or AccessJudge()
    with CANDIDATES.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    details = _read(PROJECT_ROOT / "data" / "villa" / "details.json")
    years = {no: (d or {}).get("사용승인연도") for no, d in details.items()}
    results = judge.judge_rows(rows, built_years=years)
    judge.save()
    out_fields = fields + [c for c in ACCESS_COLUMNS if c not in fields]
    keep, drop, counts = [], [], {}
    for row, result in zip(rows, results):
        row.update(result)
        counts[result["접근판정"]] = counts.get(result["접근판정"], 0) + 1
        (drop if result["접근판정"] == VERDICT_DROP else keep).append(row)
    for path, data in ((CANDIDATES, keep), (DROPPED_OUT, drop)):
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=out_fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(data)
    counts["남은후보"] = len(keep)
    return counts


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    argparse.ArgumentParser(description="매매 후보 역 접근성·언덕 기준 적용").parse_args(argv)
    if not CANDIDATES.exists():
        log.error("후보 파일 없음: %s", CANDIDATES)
        return 1
    counts = apply_villa()
    print(f"[접근성] {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
