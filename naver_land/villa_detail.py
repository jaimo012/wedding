"""매매 후보의 네이버 상세를 받아 상세 분석(엘베·연식·입주·세입자·대출 막힘·언덕 언급)을 붙인다.

흐름: candidates_latest.csv → 상세가 없거나 가격이 바뀌었거나 오래된 매물만 고른다 → /api/articles/{번호}
     → villa_detail_parse.summarize_detail → data/villa/details.json(매물번호 → 요약) 갱신.
순서: 추천 글·관심(검토·보류) 매물 먼저, 그다음 신규·변동, 그다음 구역 안·경계·초기 단계. 하루 상한(--limit)이 있어 처음 수천 건은 며칠에 나눠 받는다.
차단 대응: 요청 사이 2.5~4초, 100건마다 20초 쉼, 429 면 즉시 전체 중단(받은 것까지는 저장).

실행: .venv\\Scripts\\python.exe -m naver_land.villa_detail [--limit 1200] [--headed]
종료 코드: 0 정상 / 1 입력 없음 / 3 429 중단(받은 것까지는 저장)
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import random
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

from naver_land.client import NAVER_ORIGIN, RateLimitedError, open_session
from naver_land.villa_detail_parse import slim_raw, summarize_detail

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VILLA_DIR = PROJECT_ROOT / "data" / "villa"
CANDIDATES = VILLA_DIR / "candidates_latest.csv"
DETAILS_PATH = VILLA_DIR / "details.json"
LOG_DIR = PROJECT_ROOT / "logs"
DEFAULT_LIMIT = 1200
REFRESH_DAYS = 14  # 가격이 그대로여도 이 날수가 지나면 다시 받는다(입주일·설명이 바뀔 수 있다)
REST_EVERY = 100
REST_SEC = 20
EXIT_OK, EXIT_NO_INPUT, EXIT_RATE_LIMITED = 0, 1, 3
STAGE_PRIORITY = {"초기": 0, "": 1, "중기": 2, "후기": 3}
ZONE_PRIORITY = {"안": 0, "경계": 1, "초기구역 같은 동": 2, "재개발닷컴 확인": 3}
WATCH_DECISIONS = frozenset({"검토", "보류"})

log = logging.getLogger("villa_detail")


def load_details(path: Path = DETAILS_PATH) -> dict[str, Any]:
    """저장된 상세 요약. 없거나 깨졌으면 빈 사전."""
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        log.warning("details.json 을 못 읽음 — 새로 만든다: %s", error)
        return {}


def save_details(details: dict[str, Any], path: Path = DETAILS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(details, ensure_ascii=False, indent=0), encoding="utf-8")
    temp.replace(path)


def age_days(cached: dict[str, Any], today: date) -> int:
    """상세를 받은 지 며칠. 날짜가 이상하면 아주 큰 값."""
    try:
        return (today - date.fromisoformat(str(cached.get("받은날", ""))[:10])).days
    except ValueError:
        return 10_000


def needs_fetch(row: dict[str, str], cached: dict[str, Any] | None, today: date, refresh_days: int = REFRESH_DAYS) -> bool:
    """상세를 (다시) 받아야 하는지. 없음 / 가격 바뀜 / 오래됨."""
    if not cached or "원본" not in cached:  # 원본이 없으면 규칙을 바꿔도 다시 판정할 수 없어서 다시 받는다
        return True
    if "articleRealtor" not in cached["원본"]:  # 중개사 정보 추가(2026-12-01 알파 요청) 전에 받은 것
        return True
    if str(cached.get("가격")) != str(row.get("가격(만원)")):
        return True
    return age_days(cached, today) >= refresh_days


def watched_ids(project_root: Path = PROJECT_ROOT) -> set[str]:
    """추천 글에 실린 매물 + 알파가 '검토'·'보류'로 둔 매물 — 중개사 연락처가 바로 필요한 것들.
    파일이 없거나 깨졌으면 빈 집합(순서만 바뀌는 보조 정보라 실패해도 수집은 계속한다)."""
    ids: set[str] = set()
    for path in (project_root / "data" / "recommend").glob("*.json"):
        try:
            cards = json.loads(path.read_text(encoding="utf-8")).get("cards", [])
        except (OSError, json.JSONDecodeError, AttributeError) as error:
            log.warning("추천 글을 못 읽음(%s): %s", path.name, error)
            continue
        ids |= {str(card.get("id", "")).removeprefix("v:") for card in cards}
    try:
        rows = json.loads((project_root / "data" / "feedback_cache.json").read_text(encoding="utf-8")).get("rows", [])
    except (OSError, json.JSONDecodeError, AttributeError):
        rows = []
    ids |= {str(r.get("id", ""))[2:] for r in rows if str(r.get("id", "")).startswith("v:") and r.get("decision") in WATCH_DECISIONS}
    ids.discard("")
    return ids


def pick_targets(rows: list[dict[str, str]], details: dict[str, Any], today: date, limit: int,
                 watched: set[str] | None = None) -> list[dict[str, str]]:
    """받을 매물을 고른다. 추천·관심 매물 → 신규·변동 → 구역 단계·판정 순.
    추천·관심 매물을 맨 앞에 두는 이유: 중개사 정보 없이 받은 옛 상세(2026-12-01 초기 1,018건)가 새 매물에 밀려
    대조 89 같은 임장 후보의 문자·연락처 칸이 비었다(2026-12-03 알파 '여긴 왜 문자랑 중개사 정보가 없지')."""
    watched = watched or set()
    todo = [r for r in rows if r.get("매물번호") and needs_fetch(r, details.get(str(r["매물번호"])), today)]
    todo.sort(key=lambda r: (
        0 if str(r["매물번호"]) in watched else 1,
        0 if (r.get("신규") == "Y" or r.get("변동")) else 1,
        0 if str(r["매물번호"]) not in details else 1,  # 처음 받는 것 먼저
        STAGE_PRIORITY.get(r.get("단계구분", ""), 1),
        ZONE_PRIORITY.get(r.get("구역판정", ""), 9),
    ))
    return todo[:limit]


def rescore(details: dict[str, Any]) -> dict[str, int]:
    """저장된 원본으로 판정만 다시 한다(네이버를 다시 부르지 않는다). 규칙을 고친 뒤나 피드백 반영 뒤에 쓴다."""
    counts: dict[str, int] = {}
    for entry in details.values():
        raw = entry.get("원본")
        if not raw:
            continue
        entry.update(summarize_detail(raw, entry.get("동", ""), entry.get("해당층")))
        counts[entry["상세판정"]] = counts.get(entry["상세판정"], 0) + 1
    return counts


def floor_number(row: dict[str, str]) -> int | None:
    try:
        return int(float(row.get("해당층") or ""))
    except ValueError:
        return None


def setup_logging() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"villa_detail_{date.today():%Y%m%d}.log"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(log_path, encoding="utf-8"), logging.StreamHandler(sys.stdout)])
    return log_path


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(description="매매 후보 상세 분석")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="이번에 받을 최대 건수")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--rescore", action="store_true", help="네이버를 부르지 않고 저장된 원본으로 판정만 다시")
    parser.add_argument("--only", type=Path, default=None, help="이 파일에 적힌 매물번호만(한 줄에 하나, 샘플 개발용)")
    args = parser.parse_args(argv)
    log_path = setup_logging()
    if args.rescore:
        details = load_details()
        counts = rescore(details)
        save_details(details)
        log.info("[다시 판정] %s (원본 없는 %d건은 그대로)", counts, len(details) - sum(counts.values()))
        return EXIT_OK
    if not CANDIDATES.exists():
        log.error("후보 파일 없음: %s — zone_tag 먼저", CANDIDATES)
        return EXIT_NO_INPUT
    with CANDIDATES.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    if args.only:
        wanted = set(args.only.read_text(encoding="utf-8").split())
        rows = [r for r in rows if str(r.get("매물번호")) in wanted]
    details = load_details()
    today = date.today()
    targets = pick_targets(rows, details, today, args.limit, watched_ids())
    log.info("[상세] 후보 %d건 중 받을 것 %d건(상한 %d) / 이미 있는 것 %d건", len(rows), len(targets), args.limit, len(details))
    if not targets:
        return EXIT_OK

    fetched = failed = 0
    counts: dict[str, int] = {}
    rate_limited = False
    with open_session(LOG_DIR, headless=not args.headed) as session:
        session.open(f"{NAVER_ORIGIN}/houses?a=VL:DSD:YR&b=A1&e=RETAIL")
        for index, row in enumerate(targets, start=1):
            no = str(row["매물번호"])
            try:
                body = session.get_json(f"/api/articles/{no}", f"{NAVER_ORIGIN}/houses?articleNo={no}")
            except RateLimitedError as error:
                log.error("네이버 429 차단 — 중단 (%s). 받은 %d건은 저장한다", error, fetched)
                rate_limited = True
                break
            if not isinstance(body, dict) or "articleDetail" not in body:
                failed += 1
                log.warning("[%s] 상세 응답 없음 — 내려갔거나 일시 오류", no)
            else:
                summary = summarize_detail(body, row.get("동", ""), floor_number(row))
                details[no] = {"받은날": today.isoformat(), "가격": row.get("가격(만원)"), "동": row.get("동", ""),
                               "해당층": floor_number(row), **summary, "원본": slim_raw(body)}
                counts[summary["상세판정"]] = counts.get(summary["상세판정"], 0) + 1
                fetched += 1
            if index % 50 == 0:
                save_details(details)
                log.info("[상세] %d/%d (받음 %d, 실패 %d) %s", index, len(targets), fetched, failed, counts)
            if index < len(targets):
                time.sleep(REST_SEC if index % REST_EVERY == 0 else random.uniform(2.5, 4.0))
    # 후보에서 빠진 지 오래된 상세는 지운다(파일이 끝없이 커지지 않게)
    if not args.only:  # 샘플로 돌릴 땐 다른 매물 상세를 지우지 않는다
        live = {str(r.get("매물번호")) for r in rows}
        for no in [n for n, v in details.items() if n not in live and age_days(v, today) > 30]:
            del details[no]
    save_details(details)
    log.info("[요약] 받음 %d / 실패 %d / 판정 %s / 전체 상세 %d건 (로그 %s)", fetched, failed, counts, len(details), log_path)
    return EXIT_RATE_LIMITED if rate_limited else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
