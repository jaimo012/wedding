"""네이버부동산 매물 수집 실행 파일.

사용법 (wedding 폴더에서):
  .venv\\Scripts\\python.exe -m naver_land.collect                 # config/naver_search.json 대로 수집
  .venv\\Scripts\\python.exe -m naver_land.collect --limit 3       # 지역마다 단지 3개만 (시험용)
  .venv\\Scripts\\python.exe -m naver_land.collect --find 성동구   # 지역 법정동코드 찾기
  .venv\\Scripts\\python.exe -m naver_land.collect --find 성동구 성수동

결과: data/naver/listings_YYYYMMDD_HHMM.csv (+ latest.csv 덮어쓰기), logs/naver_YYYYMMDD.log
종료 코드: 0 = 매물 1건 이상 수집, 2 = 매물 0건(차단·조건 과다 의심 — 로그 확인), 1 = 설정 오류
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import random
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from naver_land.client import NAVER_ORIGIN, NaverLandSession, RateLimitedError, open_session
from naver_land.parse import (
    ARTICLE_COLUMNS,
    belongs_to_region,
    build_article_row,
    build_region_box,
    passes_article_filter,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "naver_search.json"
OUTPUT_DIR = PROJECT_ROOT / "data" / "naver"
COMPLEX_CACHE_PATH = OUTPUT_DIR / "complex_cache.json"
LOG_DIR = PROJECT_ROOT / "logs"

DELAY_BETWEEN_COMPLEX_SEC = 1.5
DELAY_JITTER_SEC = 1.0
DELAY_BETWEEN_PAGES_SEC = 0.5
DEFAULT_MAX_PAGES = 10
ROOT_REGION_CODE = "0000000000"
FIND_TARGET_SIDO_KEYWORDS = ("서울", "경기", "인천")
UNLIMITED_PRICE_MANWON = 900_000_000
MARKER_RESPONSE_CAP = 500   # 단지 목록 API 가 한 번에 주는 최대 개수(2026-12-01 실측: 큰 박스에서 정확히 500)
MAX_BOX_SPLIT_DEPTH = 2     # 4조각 → 16조각까지만 나눈다

EXIT_OK = 0
EXIT_CONFIG_ERROR = 1
EXIT_NO_ARTICLES = 2

log = logging.getLogger("naver_land")


# ---------------------------------------------------------------------------
# 설정·로그
# ---------------------------------------------------------------------------
def setup_logging() -> Path:
    """화면과 날짜별 로그 파일에 같이 남긴다."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"naver_{datetime.now():%Y%m%d}.log"
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in (logging.StreamHandler(sys.stdout), logging.FileHandler(log_path, encoding="utf-8")):
        handler.setFormatter(formatter)
        root.addHandler(handler)
    return log_path


def load_config(config_path: Path) -> dict[str, Any]:
    """검색 조건 파일을 읽고 필수 항목을 확인한다. 틀리면 ValueError."""
    config = json.loads(config_path.read_text(encoding="utf-8"))
    regions = config.get("regions")
    if not isinstance(regions, list) or not regions:
        raise ValueError("regions 에 지역을 1개 이상 넣어야 한다")
    for region in regions:
        code = str(region.get("cortarNo") or "")
        if not (code.isdigit() and len(code) == 10) or not region.get("name"):
            raise ValueError(f"지역 항목에는 name 과 10자리 cortarNo 가 필요하다: {region}")
    if not isinstance(config.get("filter"), dict):
        raise ValueError("filter 항목이 없다")
    return config


def load_complex_cache() -> dict[str, dict[str, Any]]:
    """단지 기본정보 캐시(주소·세대수·사용승인일). 파일이 깨졌으면 빈 캐시로 시작한다."""
    if not COMPLEX_CACHE_PATH.exists():
        return {}
    try:
        return json.loads(COMPLEX_CACHE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as error:
        log.warning("단지 캐시 읽기 실패 — 새로 만든다: %s", error)
        return {}


def save_complex_cache(cache: dict[str, dict[str, Any]]) -> None:
    """단지 캐시를 저장한다."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    COMPLEX_CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------------
# 네이버 API 호출
# ---------------------------------------------------------------------------
def search_page_url(cortar_no: str, article_filter: dict[str, Any]) -> str:
    """지역 검색 페이지 주소. 이 페이지에 들어가 있어야 API 가 응답한다."""
    params = {
        "cortarNo": cortar_no,
        "a": article_filter.get("realEstateType", "APT:JGC"),
        "b": article_filter.get("tradeType", "A1"),
        "e": "RETAIL",
    }
    return f"{NAVER_ORIGIN}/complexes?{urlencode(params, safe=':')}"


def fetch_region_list(session: NaverLandSession, cortar_no: str) -> list[dict[str, Any]]:
    """하위 지역 목록(법정동코드·이름·중심 좌표)."""
    data = session.get_json(f"/api/regions/list?cortarNo={cortar_no}")
    if isinstance(data, dict) and isinstance(data.get("regionList"), list):
        return data["regionList"]
    return []


def resolve_region_box(session: NaverLandSession, cortar_no: str) -> dict[str, float] | None:
    """지역의 지도 검색 박스. 하위 동 중심점으로 만들고, 하위가 없으면(동 단위) 상위 목록에서 자기 중심점을 쓴다."""
    children = fetch_region_list(session, cortar_no)
    box = build_region_box((item.get("centerLat"), item.get("centerLon")) for item in children)
    if box:
        return box
    parent_code = cortar_no[:5] + "00000"
    siblings = fetch_region_list(session, parent_code)
    own = [item for item in siblings if str(item.get("cortarNo")) == cortar_no]
    return build_region_box((item.get("centerLat"), item.get("centerLon")) for item in own)


def fetch_complex_markers(
    session: NaverLandSession, cortar_no: str, box: dict[str, float], article_filter: dict[str, Any]
) -> list[dict[str, Any]]:
    """지역 박스 안의 단지 목록(단지번호·이름·세대수·매물 수)."""
    params = {
        "cortarNo": cortar_no, "zoom": 15, "priceType": "RETAIL", "markerId": "",
        "markerType": "COMPLEX", "selectedComplexNo": "", "selectedComplexBuildingNo": "",
        "fakeComplexMarker": "",
        "realEstateType": article_filter.get("realEstateType", "APT:JGC"),
        "tradeType": article_filter.get("tradeType", "A1"),
        "tag": "", "rentPriceMin": 0, "rentPriceMax": 900000000,
        "priceMin": article_filter.get("priceMinManwon") or 0,
        "priceMax": article_filter.get("priceMaxManwon") or UNLIMITED_PRICE_MANWON,
        "areaMin": 0, "areaMax": 900000000, "oldBuildYears": "", "recentlyBuildYears": "",
        "minHouseHoldCount": article_filter.get("householdMin") or "", "maxHouseHoldCount": "",
        "showArticle": "false", "sameAddressGroup": "false",
        "minMaintenanceCost": "", "maxMaintenanceCost": "", "directions": "",
        **box,
    }
    data = session.get_json(f"/api/complexes/single-markers/2.0?{urlencode(params, safe=':')}")
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    log.warning("[%s] 단지 목록 응답 형식이 예상과 다르다: %s", cortar_no, type(data).__name__)
    return []


def split_box(box: dict[str, float]) -> list[dict[str, float]]:
    """박스를 가로세로 반씩 4조각으로 나눈다."""
    mid_lon = round((box["leftLon"] + box["rightLon"]) / 2, 5)
    mid_lat = round((box["topLat"] + box["bottomLat"]) / 2, 5)
    return [
        {"leftLon": box["leftLon"], "rightLon": mid_lon, "topLat": box["topLat"], "bottomLat": mid_lat},
        {"leftLon": mid_lon, "rightLon": box["rightLon"], "topLat": box["topLat"], "bottomLat": mid_lat},
        {"leftLon": box["leftLon"], "rightLon": mid_lon, "topLat": mid_lat, "bottomLat": box["bottomLat"]},
        {"leftLon": mid_lon, "rightLon": box["rightLon"], "topLat": mid_lat, "bottomLat": box["bottomLat"]},
    ]


def fetch_markers_covering(
    session: NaverLandSession,
    cortar_no: str,
    box: dict[str, float],
    article_filter: dict[str, Any],
    depth: int = 0,
) -> dict[str, dict[str, Any]]:
    """박스 안 단지를 빠짐없이 모은다. 응답이 상한(500개)에 닿으면 박스를 4조각 내서 다시 모은다."""
    markers = fetch_complex_markers(session, cortar_no, box, article_filter)
    if len(markers) >= MARKER_RESPONSE_CAP:
        if depth < MAX_BOX_SPLIT_DEPTH:
            log.info("[%s] 단지 응답이 상한 %d개에 닿음 — 박스를 4조각으로 나눠 다시 모은다", cortar_no, MARKER_RESPONSE_CAP)
            merged: dict[str, dict[str, Any]] = {}
            for sub_box in split_box(box):
                merged.update(fetch_markers_covering(session, cortar_no, sub_box, article_filter, depth + 1))
            return merged
        log.warning("[%s] 박스를 나눠도 단지가 상한 %d개 — 일부 단지가 빠졌을 수 있다", cortar_no, MARKER_RESPONSE_CAP)
    return {
        str(m.get("markerId") or m.get("complexNo")): m
        for m in markers
        if m.get("markerId") or m.get("complexNo")
    }


def fetch_complex_info(
    session: NaverLandSession, complex_no: str, cache: dict[str, dict[str, Any]]
) -> dict[str, Any] | None:
    """단지 기본정보. 캐시에 있으면 그걸 쓰고, 없으면 /api/complexes/{번호} 를 부른다."""
    if complex_no in cache:
        return cache[complex_no]
    data = session.get_json(f"/api/complexes/{complex_no}")
    detail = data.get("complexDetail") if isinstance(data, dict) else None
    if not isinstance(detail, dict):
        return None
    info = {
        key: detail.get(key)
        for key in (
            "complexNo", "complexName", "cortarNo", "address", "detailAddress", "roadAddress",
            "totalHouseholdCount", "totalDongCount", "useApproveYmd", "highFloor", "lowFloor",
            "parkingCountByHousehold", "constructionCompanyName", "latitude", "longitude",
        )
    }
    info["complexNo"] = str(info.get("complexNo") or complex_no)
    cache[complex_no] = info
    return info


def fetch_complex_articles(
    session: NaverLandSession, complex_no: str, article_filter: dict[str, Any], max_pages: int
) -> list[dict[str, Any]]:
    """단지의 매물 목록을 페이지를 넘기며 모은다. 같은 매물번호는 한 번만 담는다."""
    params = {"tradeType": article_filter.get("tradeType", "A1")}
    if article_filter.get("priceMinManwon"):
        params["priceMin"] = article_filter["priceMinManwon"]
    if article_filter.get("priceMaxManwon"):
        params["priceMax"] = article_filter["priceMaxManwon"]
    collected: list[dict[str, Any]] = []
    seen_article_nos: set[str] = set()
    for page_no in range(1, max_pages + 1):
        query = urlencode({**params, "page": page_no}, safe=":")
        data = session.get_json(f"/api/articles/complex/{complex_no}?{query}")
        if not isinstance(data, dict):
            log.warning("단지 %s 매물 %d쪽 응답 실패 — 여기까지만 담는다", complex_no, page_no)
            break
        new_count = 0
        for article in data.get("articleList") or []:
            article_no = str(article.get("articleNo") or "")
            if not article_no or article_no in seen_article_nos:
                continue
            seen_article_nos.add(article_no)
            collected.append(article)
            new_count += 1
        if not data.get("isMoreData") or new_count == 0:
            break
        time.sleep(DELAY_BETWEEN_PAGES_SEC + random.uniform(0, 0.3))
    else:
        log.warning("단지 %s 매물이 %d쪽을 넘는다 — 뒷부분은 못 담았다", complex_no, max_pages)
    return collected


# ---------------------------------------------------------------------------
# 지역 단위 수집
# ---------------------------------------------------------------------------
TRADE_TYPE_COUNT_KEYS = {"A1": "dealCount", "B1": "leaseCount", "B2": "rentCount"}


def marker_article_count(marker: dict[str, Any], article_filter: dict[str, Any]) -> int:
    """단지 목록 항목에서 찾는 거래유형(매매·전세·월세)의 매물 수. 여러 유형이면 합친다."""
    trade_types = str(article_filter.get("tradeType", "A1")).split(":")
    keys = [TRADE_TYPE_COUNT_KEYS[t] for t in trade_types if t in TRADE_TYPE_COUNT_KEYS]
    if not keys:
        return int(marker.get("totalArticleCount") or 0)
    return sum(int(marker.get(key) or 0) for key in keys)


def collect_region(
    session: NaverLandSession,
    region: dict[str, Any],
    article_filter: dict[str, Any],
    complex_cache: dict[str, dict[str, Any]],
    max_complexes: int | None,
    max_pages: int,
    collected_at: str,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """한 지역의 매물 행 목록과 집계(단지 수·건너뜀·실패)를 돌려준다."""
    name, cortar_no = region["name"], region["cortarNo"]
    stats = {"단지발견": 0, "타지역제외": 0, "세대수미달": 0, "단지실패": 0, "매물": 0, "조건탈락": 0}
    search_url = search_page_url(cortar_no, article_filter)
    session.open(search_url)

    box = region.get("box") or resolve_region_box(session, cortar_no)
    if not box:
        log.error("[%s] 지도 박스를 못 만들었다 — 지역 건너뜀", name)
        session.save_diagnostics(f"box_{cortar_no}")
        return [], stats

    complexes = fetch_markers_covering(session, cortar_no, box, article_filter)
    stats["단지발견"] = len(complexes)
    log.info("[%s] 단지 %d개 발견", name, len(complexes))
    if not complexes:
        session.save_diagnostics(f"markers_{cortar_no}")
        return [], stats

    household_min = article_filter.get("householdMin") or 0
    ordered = sorted(complexes.items(), key=lambda pair: -marker_article_count(pair[1], article_filter))
    rows: list[dict[str, Any]] = []
    entered = 0
    for complex_no, marker in ordered:
        if max_complexes is not None and entered >= max_complexes:
            break
        if household_min and (marker.get("totalHouseholdCount") or 0) < household_min:
            stats["세대수미달"] += 1
            continue
        if marker_article_count(marker, article_filter) == 0:
            continue
        cached = complex_cache.get(complex_no)
        if cached and not belongs_to_region(cached.get("cortarNo"), cortar_no):
            stats["타지역제외"] += 1  # 지난 실행에서 다른 지역으로 확인된 단지 — 접속 없이 건너뜀
            continue
        entered += 1
        try:
            complex_url = f"{NAVER_ORIGIN}/complexes/{complex_no}?{search_url.split('?', 1)[1]}"
            session.open(complex_url)
            info = fetch_complex_info(session, complex_no, complex_cache)
            if info is None:
                stats["단지실패"] += 1
                continue
            if not belongs_to_region(info.get("cortarNo"), cortar_no):
                stats["타지역제외"] += 1
                log.info("[%s] %s(%s) 은 다른 지역(%s) — 제외", name, info.get("complexName"), complex_no, info.get("cortarNo"))
                continue
            articles = fetch_complex_articles(session, complex_no, article_filter, max_pages)
            kept = 0
            for article in articles:
                row = build_article_row(article, info, name, collected_at)
                if not passes_article_filter(row, article_filter):
                    stats["조건탈락"] += 1
                    continue
                rows.append(row)
                kept += 1
            stats["매물"] += kept
            log.info("[%s] %s: 매물 %d건 중 %d건 담음", name, info.get("complexName"), len(articles), kept)
        except RateLimitedError:
            log.error("[%s] 네이버 429 차단 — 남은 단지를 멈춘다", name)
            raise
        except Exception as error:  # noqa: BLE001 — 단지 단위 격리
            stats["단지실패"] += 1
            log.exception("[%s] 단지 %s 처리 중 오류: %s", name, complex_no, error)
        time.sleep(DELAY_BETWEEN_COMPLEX_SEC + random.uniform(0, DELAY_JITTER_SEC))
    return rows, stats


def write_outputs(rows: list[dict[str, Any]], run_stamp: str) -> Path:
    """CSV(엑셀에서 바로 열리게 BOM 포함)로 저장하고 latest.csv 도 덮어쓴다."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"listings_{run_stamp}.csv"
    for path in (output_path, OUTPUT_DIR / "latest.csv"):
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(ARTICLE_COLUMNS))
            writer.writeheader()
            writer.writerows(rows)
    return output_path


# ---------------------------------------------------------------------------
# 지역 코드 찾기
# ---------------------------------------------------------------------------
def find_region_codes(session: NaverLandSession, query_words: list[str]) -> None:
    """'성동구' 또는 '성동구 성수동' 처럼 이름으로 법정동코드를 찾아 출력한다(서울·경기·인천)."""
    session.open(search_page_url("1100000000", {}))
    normalized = [word.replace(" ", "") for word in query_words]
    sido_list = [
        item for item in fetch_region_list(session, ROOT_REGION_CODE)
        if any(keyword in str(item.get("cortarName")) for keyword in FIND_TARGET_SIDO_KEYWORDS)
    ]
    found = 0
    for sido in sido_list:
        for sigungu in fetch_region_list(session, str(sido["cortarNo"])):
            sigungu_name = str(sigungu.get("cortarName") or "").replace(" ", "")
            if normalized[0] not in sigungu_name:
                continue
            if len(normalized) == 1:
                print(f"{sido['cortarName']} {sigungu['cortarName']}\t{sigungu['cortarNo']}")
                found += 1
                continue
            for dong in fetch_region_list(session, str(sigungu["cortarNo"])):
                if normalized[1] in str(dong.get("cortarName") or ""):
                    print(f"{sido['cortarName']} {sigungu['cortarName']} {dong['cortarName']}\t{dong['cortarNo']}")
                    found += 1
    if not found:
        print("찾은 지역이 없다 — 이름을 줄여서 다시 찾아봐(예: '분당')")


# ---------------------------------------------------------------------------
# 진입점
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    """설정대로 수집하고 결과 파일 경로와 집계를 출력한다."""
    parser = argparse.ArgumentParser(description="네이버부동산 매물 수집")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--limit", type=int, default=None, help="지역마다 들어갈 단지 수 상한(시험용)")
    parser.add_argument("--region", default=None, help="설정 중 이 이름의 지역만 수집")
    parser.add_argument("--find", nargs="+", default=None, help="지역 이름으로 법정동코드 찾기")
    parser.add_argument("--headed", action="store_true", help="브라우저 창을 띄워서 실행")
    args = parser.parse_args(argv)

    log_path = setup_logging()
    if args.find:
        with open_session(LOG_DIR, headless=not args.headed) as session:
            find_region_codes(session, args.find)
        return EXIT_OK

    try:
        config = load_config(args.config)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        log.error("설정 파일 오류 (%s): %s", args.config, error)
        return EXIT_CONFIG_ERROR

    regions = [r for r in config["regions"] if args.region in (None, r["name"])]
    if not regions:
        log.error("설정에 '%s' 지역이 없다", args.region)
        return EXIT_CONFIG_ERROR
    article_filter = config["filter"]
    max_complexes = args.limit if args.limit is not None else config.get("maxComplexesPerRegion")
    max_pages = int(config.get("maxPagesPerComplex") or DEFAULT_MAX_PAGES)
    now = datetime.now()
    collected_at, run_stamp = now.strftime("%Y-%m-%d %H:%M"), now.strftime("%Y%m%d_%H%M")

    complex_cache = load_complex_cache()
    all_rows: list[dict[str, Any]] = []
    summary: dict[str, dict[str, int]] = {}
    with open_session(LOG_DIR, headless=not args.headed) as session:
        for region in regions:
            try:
                rows, stats = collect_region(
                    session, region, article_filter, complex_cache, max_complexes, max_pages, collected_at
                )
            except RateLimitedError:
                summary[region["name"]] = {"429차단": 1}
                break
            finally:
                save_complex_cache(complex_cache)
            all_rows.extend(rows)
            summary[region["name"]] = stats

    output_path = write_outputs(all_rows, run_stamp)
    for region_name, stats in summary.items():
        log.info("[요약] %s: %s", region_name, ", ".join(f"{k} {v}" for k, v in stats.items()))
    log.info("[요약] 전체 매물 %d건 → %s (로그: %s)", len(all_rows), output_path, log_path)
    if not all_rows:
        log.error("매물 0건 — 차단됐거나 조건이 너무 좁다. logs 폴더의 진단 이미지를 확인할 것")
        return EXIT_NO_ARTICLES
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
