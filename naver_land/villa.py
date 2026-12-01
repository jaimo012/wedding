"""재개발 빌라(다세대·연립) 매물 수집 실행 파일 — 동 단위 목록 수집 + 1차 판정.

사용법 (wedding 폴더에서):
  .venv\\Scripts\\python.exe -m naver_land.villa                              # config/villa_search.json 전체
  .venv\\Scripts\\python.exe -m naver_land.villa --area "서울시 영등포구"       # 한 지역만
  .venv\\Scripts\\python.exe -m naver_land.villa --area "서울시 서대문구" --dong 북아현동
  .venv\\Scripts\\python.exe -m naver_land.villa --max-pages 2                # 시험용(동마다 2쪽)

결과: data/villa/villa_YYYYMMDD_HHMM.csv (+ latest.csv), logs/villa_YYYYMMDD.log
종료 코드: 0 정상 / 1 설정 오류 / 2 매물 0건 / 3 네이버 429 차단으로 중단(받은 것까지는 저장)

기존 naver-land-monitor(src/nonapt) 에서 가져온 규칙:
- 목록 API: /api/articles?cortarNo=<동>&order=rank&realEstateType=VL:DSD:YR&tradeType=A1&page=N
- 동 코드는 손으로 적지 않고 네이버 /api/regions/list 응답에서 매번 받는다(오등록 0건 사고 방지).
- 종료: isMoreData=False(완전) / 신규 0건 2회 연속(불완전) / 쪽 상한(불완전) / 429(전체 중단).
- 요청 간격: 쪽 2.5~4.0초, 동 사이 8초, 지역 사이 30초.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import random
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from naver_land.client import NAVER_ORIGIN, NaverLandSession, RateLimitedError, open_session
from naver_land.villa_parse import VILLA_COLUMNS, build_villa_row

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "villa_search.json"
OUTPUT_DIR = PROJECT_ROOT / "data" / "villa"
LOG_DIR = PROJECT_ROOT / "logs"
ROOT_REGION_CODE = "0000000000"

PAGE_SLEEP_MIN_SEC = 2.5
PAGE_SLEEP_MAX_SEC = 4.0
DONG_REST_SEC = 8.0
AREA_REST_SEC = 30.0
NO_NEW_BREAK_THRESHOLD = 2
DEFAULT_MAX_PAGES = 150

EXIT_OK = 0
EXIT_CONFIG_ERROR = 1
EXIT_NO_ARTICLES = 2
EXIT_RATE_LIMITED = 3

log = logging.getLogger("naver_land.villa")


@dataclass
class DongResult:
    """동 1곳 수집 결과. complete=False 면 그 동은 덜 받은 것이다."""

    area_name: str
    dong_name: str
    cortar_no: str
    articles: list[dict[str, Any]] = field(default_factory=list)
    pages: int = 0
    complete: bool = False
    stop_reason: str = ""


# ---------------------------------------------------------------------------
# 설정·로그
# ---------------------------------------------------------------------------
def setup_logging() -> Path:
    """화면과 날짜별 로그 파일에 같이 남긴다."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"villa_{datetime.now():%Y%m%d}.log"
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in (logging.StreamHandler(sys.stdout), logging.FileHandler(log_path, encoding="utf-8")):
        handler.setFormatter(formatter)
        root.addHandler(handler)
    return log_path


def load_config(config_path: Path) -> dict[str, Any]:
    """수집 조건 파일을 읽고 필수 항목을 확인한다. 틀리면 ValueError."""
    config = json.loads(config_path.read_text(encoding="utf-8"))
    areas = config.get("areas")
    if not isinstance(areas, list) or not areas:
        raise ValueError("areas 에 지역을 1개 이상 넣어야 한다")
    for item in areas:
        if len(str(item.get("area") or "").split()) < 2:
            raise ValueError(f"area 는 '시도 시군구' 형식이어야 한다: {item}")
    villa_filter = config.get("filter")
    if not isinstance(villa_filter, dict) or not villa_filter.get("realEstateTypes"):
        raise ValueError("filter.realEstateTypes 가 없다")
    return config


# ---------------------------------------------------------------------------
# 지역 코드 (네이버 응답에서 매번 받는다)
# ---------------------------------------------------------------------------
def fetch_region_list(session: NaverLandSession, cortar_no: str) -> list[dict[str, Any]]:
    """하위 지역 목록. 응답이 이상하면 빈 목록."""
    data = session.get_json(f"/api/regions/list?cortarNo={cortar_no}")
    if isinstance(data, dict) and isinstance(data.get("regionList"), list):
        return data["regionList"]
    return []


def normalize_name(name: str) -> str:
    """지역 이름 비교용 — 공백을 없앤다."""
    return str(name or "").replace(" ", "")


def resolve_area(session: NaverLandSession, area_name: str) -> tuple[str, list[dict[str, Any]]]:
    """'서울시 서대문구' → (시군구 코드, 동 목록). 못 찾으면 ValueError(조용히 0건이 되지 않게)."""
    sido_name, sigungu_name = area_name.split(maxsplit=1)
    sido = next(
        (item for item in fetch_region_list(session, ROOT_REGION_CODE)
         if normalize_name(item.get("cortarName")) == normalize_name(sido_name)),
        None,
    )
    if sido is None:
        raise ValueError(f"시도 '{sido_name}' 를 네이버 지역 목록에서 못 찾았다")
    sigungu = next(
        (item for item in fetch_region_list(session, str(sido["cortarNo"]))
         if normalize_name(item.get("cortarName")) == normalize_name(sigungu_name)),
        None,
    )
    if sigungu is None:
        raise ValueError(f"시군구 '{sigungu_name}' 를 '{sido_name}' 아래에서 못 찾았다")
    dongs = fetch_region_list(session, str(sigungu["cortarNo"]))
    if not dongs:
        raise ValueError(f"'{area_name}' 의 동 목록이 비었다")
    return str(sigungu["cortarNo"]), dongs


def select_dongs(dongs: list[dict[str, Any]], wanted: list[str] | None) -> list[dict[str, Any]]:
    """dongs 지정이 있으면 그 동만. 지정한 동이 하나라도 없으면 ValueError."""
    if not wanted:
        return dongs
    by_name = {normalize_name(d.get("cortarName")): d for d in dongs}
    missing = [name for name in wanted if normalize_name(name) not in by_name]
    if missing:
        available = ", ".join(sorted(str(d.get("cortarName")) for d in dongs))
        raise ValueError(f"동 이름을 못 찾았다: {missing} (있는 동: {available})")
    return [by_name[normalize_name(name)] for name in wanted]


# ---------------------------------------------------------------------------
# 목록 수집
# ---------------------------------------------------------------------------
def build_list_query(cortar_no: str, page_no: int, villa_filter: dict[str, Any]) -> str:
    """동 단위 빌라 목록 쿼리. 가격·공급면적 서버 필터를 걸고, 전용 컷은 코드에서 한다."""
    if not (cortar_no.isdigit() and len(cortar_no) == 10):
        raise ValueError(f"동 코드는 10자리 숫자여야 한다: {cortar_no!r}")
    if page_no < 1:
        raise ValueError(f"쪽 번호는 1 이상이어야 한다: {page_no}")
    parts = [
        f"cortarNo={cortar_no}",
        "order=rank",
        f"realEstateType={quote(villa_filter['realEstateTypes'], safe='')}",
        "tradeType=A1",
    ]
    if villa_filter.get("priceMaxManwon"):
        parts += ["priceMin=0", f"priceMax={int(villa_filter['priceMaxManwon'])}"]
    if villa_filter.get("serverSupplyAreaMin"):
        parts.append(f"areaMin={int(villa_filter['serverSupplyAreaMin'])}")
    if villa_filter.get("serverSupplyAreaMax"):
        parts.append(f"areaMax={int(villa_filter['serverSupplyAreaMax'])}")
    parts.append(f"page={page_no}")
    return "&".join(parts)


def collect_dong(
    session: NaverLandSession,
    area_name: str,
    dong: dict[str, Any],
    villa_filter: dict[str, Any],
    max_pages: int,
) -> DongResult:
    """동 1곳을 쪽 단위로 끝까지 받는다. 429 는 위로 올린다(전체 중단)."""
    cortar_no = str(dong["cortarNo"])
    result = DongResult(area_name=area_name, dong_name=str(dong.get("cortarName")), cortar_no=cortar_no)
    referer = f"{NAVER_ORIGIN}/houses?cortarNo={cortar_no}"
    seen: set[str] = set()
    consecutive_no_new = 0
    for page_no in range(1, max_pages + 1):
        result.pages = page_no
        body = session.get_json(f"/api/articles?{build_list_query(cortar_no, page_no, villa_filter)}", referer)
        if not isinstance(body, dict):
            result.stop_reason = "응답 실패"
            log.warning("[%s %s] %d쪽 응답 실패 — 이 동은 불완전", area_name, result.dong_name, page_no)
            return result
        if isinstance(body.get("error"), dict):
            result.stop_reason = f"응답 오류 {body['error'].get('code')}"
            log.warning("[%s %s] 응답 오류: %s", area_name, result.dong_name, body["error"])
            return result
        new_count = 0
        for article in body.get("articleList") or []:
            article_no = str(article.get("articleNo") or "")
            if not article_no or article_no in seen:
                continue
            seen.add(article_no)
            result.articles.append(article)
            new_count += 1
        if not body.get("isMoreData"):
            result.complete = True
            result.stop_reason = "끝"
            break
        consecutive_no_new = consecutive_no_new + 1 if new_count == 0 else 0
        if consecutive_no_new >= NO_NEW_BREAK_THRESHOLD:
            result.stop_reason = "같은 응답 반복(불완전)"
            log.warning("[%s %s] 신규 0건 %d회 연속 — 중단", area_name, result.dong_name, consecutive_no_new)
            break
        time.sleep(random.uniform(PAGE_SLEEP_MIN_SEC, PAGE_SLEEP_MAX_SEC))
    else:
        result.stop_reason = f"{max_pages}쪽 상한(불완전)"
        log.warning("[%s %s] %d쪽 상한 도달 — 남은 매물 있음", area_name, result.dong_name, max_pages)
    log.info("[%s %s] %d건 / %d쪽 / %s", area_name, result.dong_name, len(result.articles), result.pages, result.stop_reason)
    return result


# ---------------------------------------------------------------------------
# 저장
# ---------------------------------------------------------------------------
CARRY_MAX_DAYS = 7  # 이 날수보다 오래 다시 확인 못 한 매물은 이어 붙이지 않는다


def read_previous_latest(path: Path) -> list[dict[str, Any]]:
    """지난번 latest.csv 를 읽는다. 없거나 깨졌으면 빈 목록."""
    if not path.exists():
        return []
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))
    except (OSError, csv.Error) as error:
        log.warning("이전 latest.csv 를 못 읽음 — 이어 붙이기 생략: %s", error)
        return []


def carry_over_rows(
    rows: list[dict[str, Any]],
    dong_results: list[DongResult],
    previous_rows: list[dict[str, Any]],
    today: date,
    max_age_days: int = CARRY_MAX_DAYS,
) -> tuple[list[dict[str, Any]], int]:
    """오늘 끝까지 받은 동은 오늘 결과만 쓴다. 못 받은 동(429·쪽 상한·미도달)은 이전 매물을 이어 붙인다.

    이렇게 해야 수집이 중간에 끊긴 날 그 동 매물이 '내려간 것'으로 잘못 잡히지 않는다.
    이어 붙인 행은 수집시각이 예전 값 그대로라 화면에서 '며칠 전 확인'으로 보인다.
    """
    complete = {(r.area_name, r.dong_name) for r in dong_results if r.complete}
    today_ids = {str(r.get("매물번호")) for r in rows}
    kept: list[dict[str, Any]] = []
    for row in previous_rows:
        if (row.get("지역"), row.get("동")) in complete or str(row.get("매물번호")) in today_ids:
            continue
        try:
            age = (today - date.fromisoformat(str(row.get("수집시각") or "")[:10])).days
        except ValueError:
            continue
        if age <= max_age_days:
            kept.append(row)
    return rows + kept, len(kept)


def write_outputs(
    rows: list[dict[str, Any]],
    dong_results: list[DongResult],
    run_stamp: str,
    latest_rows: list[dict[str, Any]] | None = None,
) -> Path:
    """이번 수집 CSV, latest.csv(못 받은 동은 이전 매물 이어 붙임), 동별 수집 현황 CSV 를 남긴다."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"villa_{run_stamp}.csv"
    for path, data in ((output_path, rows), (OUTPUT_DIR / "latest.csv", rows if latest_rows is None else latest_rows)):
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(VILLA_COLUMNS), extrasaction="ignore")
            writer.writeheader()
            writer.writerows(data)
    with (OUTPUT_DIR / f"coverage_{run_stamp}.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["지역", "동", "동코드", "매물수", "쪽수", "완전수집", "종료사유"])
        for result in dong_results:
            writer.writerow([result.area_name, result.dong_name, result.cortar_no, len(result.articles),
                             result.pages, "Y" if result.complete else "N", result.stop_reason])
    return output_path


# ---------------------------------------------------------------------------
# 진입점
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    """설정대로 빌라 매물을 모으고 1차 판정 집계를 출력한다."""
    parser = argparse.ArgumentParser(description="재개발 빌라 매물 수집")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--area", default=None, help="설정 중 이 지역만 (예: '서울시 서대문구')")
    parser.add_argument("--dong", nargs="+", default=None, help="이 동만 (--area 와 함께)")
    parser.add_argument("--max-pages", type=int, default=None, help="동마다 쪽 상한(시험용)")
    parser.add_argument("--headed", action="store_true", help="브라우저 창을 띄워서 실행")
    args = parser.parse_args(argv)

    log_path = setup_logging()
    try:
        config = load_config(args.config)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        log.error("설정 파일 오류 (%s): %s", args.config, error)
        return EXIT_CONFIG_ERROR
    targets = [a for a in config["areas"] if args.area in (None, a["area"])]
    if not targets:
        log.error("설정에 '%s' 지역이 없다", args.area)
        return EXIT_CONFIG_ERROR
    villa_filter = config["filter"]
    max_pages = args.max_pages or int(config.get("maxPagesPerDong") or DEFAULT_MAX_PAGES)
    now = datetime.now()
    collected_at, run_stamp = now.strftime("%Y-%m-%d %H:%M"), now.strftime("%Y%m%d_%H%M")

    rows: list[dict[str, Any]] = []
    dong_results: list[DongResult] = []
    rate_limited = False
    with open_session(LOG_DIR, headless=not args.headed) as session:
        session.open(f"{NAVER_ORIGIN}/houses?a={villa_filter['realEstateTypes']}&b=A1&e=RETAIL")
        for area_index, target in enumerate(targets):
            area_name = target["area"]
            try:
                _, dongs = resolve_area(session, area_name)
                chosen = select_dongs(dongs, args.dong or target.get("dongs"))
            except ValueError as error:
                log.error("[%s] 지역 확인 실패 — 건너뜀: %s", area_name, error)
                continue
            except RateLimitedError:
                rate_limited = True
                break
            log.info("[%s] 동 %d곳 수집 시작", area_name, len(chosen))
            for dong_index, dong in enumerate(chosen):
                try:
                    result = collect_dong(session, area_name, dong, villa_filter, max_pages)
                except RateLimitedError as error:
                    log.error("네이버 429 차단 — 전체 중단 (%s)", error)
                    rate_limited = True
                    break
                dong_results.append(result)
                rows.extend(
                    build_villa_row(article, area_name, result.dong_name, int(target.get("priority") or 9),
                                    collected_at, villa_filter)
                    for article in result.articles
                )
                if dong_index < len(chosen) - 1:
                    time.sleep(DONG_REST_SEC)
            if rate_limited:
                break
            if area_index < len(targets) - 1:
                time.sleep(AREA_REST_SEC)

    previous_rows = read_previous_latest(OUTPUT_DIR / "latest.csv")
    latest_rows, carried = carry_over_rows(rows, dong_results, previous_rows, now.date())
    if carried:
        log.warning("[이어 붙임] 끝까지 못 받은 동의 이전 매물 %d건을 latest 에 남김(최대 %d일)", carried, CARRY_MAX_DAYS)
    output_path = write_outputs(rows, dong_results, run_stamp, latest_rows)
    verdict_counts: dict[str, int] = {}
    for row in rows:
        verdict_counts[row["1차판정"]] = verdict_counts.get(row["1차판정"], 0) + 1
    incomplete = [f"{r.area_name} {r.dong_name}({r.stop_reason})" for r in dong_results if not r.complete]
    log.info("[요약] 동 %d곳 (불완전 %d곳) / 매물 %d건 / 1차판정 %s",
             len(dong_results), len(incomplete), len(rows), verdict_counts)
    if incomplete:
        log.warning("[요약] 불완전 수집 동: %s", ", ".join(incomplete[:20]))
    log.info("[요약] 결과 %s (로그 %s)", output_path, log_path)
    if rate_limited:
        return EXIT_RATE_LIMITED
    if not rows:
        log.error("매물 0건 — 차단됐거나 조건이 너무 좁다")
        return EXIT_NO_ARTICLES
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
