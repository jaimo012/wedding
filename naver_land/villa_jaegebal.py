"""매매 후보를 재개발닷컴 지번 검색으로 최종 확인한다(알파 원칙: 구역 안/밖 최종 확인은 재개발닷컴).

대상: 상세 분석(details.json)에서 지번을 얻은 후보. 네이버가 지번을 가린 매물은 대상이 아니다(중개사 문의).
결과: data/villa/jaegebal_zone.json — 매물번호 → {판정, 구역번호, 주소번호, 구역이름, 유형, 단계, 지번, 확인일}.
같은 지번·같은 구역은 naver_land.jaegebal_lookup 캐시를 써서 다시 묻지 않는다. 요청 사이 2~4초.

실행: .venv\\Scripts\\python.exe -m naver_land.villa_jaegebal [--limit 1500]
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from datetime import date
from pathlib import Path
from typing import Any

from funnel import official_inside
from naver_land.jaegebal_lookup import VERDICT_UNKNOWN, open_lookup
from naver_land.landuse import CACHE_PATH as LANDUSE_CACHE
from naver_land.landuse import pnu_of, signals
from naver_land.villa_priority import priority_key

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VILLA_DIR = PROJECT_ROOT / "data" / "villa"
CANDIDATES = VILLA_DIR / "candidates_latest.csv"
DETAILS_PATH = VILLA_DIR / "details.json"
RESULT_PATH = VILLA_DIR / "jaegebal_zone.json"
DEFAULT_LIMIT = 1500
RECHECK_DAYS = 30  # 같은 매물이라도 한 달에 한 번은 다시 본다(구역 지정이 바뀔 수 있다)

log = logging.getLogger("villa_jaegebal")


def load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def pick_targets(rows: list[dict[str, str]], details: dict[str, Any], done: dict[str, Any], today: date,
                 limit: int, dropped: set[str] | None = None, landuse: dict[str, Any] | None = None,
                 extra_signals: dict[str, list[str]] | None = None) -> list[tuple[str, str]]:
    """(매물번호, 지번) 목록. 깔때기: 상세 통과·확인이고 지번이 있고 내 판단 탈락이 아닌 것만.
    공공 지도(서울시 공식 지도·국토부 지도)가 '안'이면 묻지 않는다(2026-12-01 알파 결정 — 서울·경기 모두).
    순서: 설명에 재개발 관련 말이 있는 매물 → 매력도 점수 높은 순(naver_land.villa_priority)."""
    dropped = dropped or set()
    todo = []
    for row in rows:
        no = str(row.get("매물번호") or "")
        detail = details.get(no) or {}
        jibun = detail.get("지번") or ""
        if not no or not jibun or f"v:{no}" in dropped:
            continue
        if detail.get("상세판정") not in ("통과", "확인"):
            continue  # 상세에서 떨어진 매물은 재개발닷컴을 안 본다
        if official_inside(row):
            continue  # 공공 지도로 이미 '안' — 서울 샘플 29건 100% 일치(2026-12-01)
        previous = done.get(no)
        if previous and previous.get("지번") == jibun:
            try:
                if (today - date.fromisoformat(previous.get("확인일", ""))).days < RECHECK_DAYS:
                    continue
            except ValueError:
                pass
        found = signals(((landuse or {}).get(pnu_of(detail)) or {}).get("지정")) + (extra_signals or {}).get(no, [])
        todo.append((priority_key(row, detail, found), no, jibun))
    todo.sort()
    return [(no, jibun) for _, no, jibun in todo[:limit]]


def early_signals(rows: list[dict[str, str]]) -> dict[str, list[str]]:
    """발표 후보지·예정구역 목록(data/early) 근처 매물 → {매물번호: ['신통 재개발 후보지 근처: …']}. 목록이 없으면 빈 사전."""
    from naver_land.early_list import EarlyList
    from naver_land.kakao import KakaoGeocoder

    geocoder = KakaoGeocoder()
    early = EarlyList.load(geocoder)
    geocoder.save()
    if not early.sites:
        return {}
    found = {str(r.get("매물번호")): [early.signal(r.get("위도"), r.get("경도"))] for r in rows}
    return {no: sig for no, sig in found.items() if sig[0]}


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="매매 후보 재개발닷컴 지번 확인")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--only", type=Path, default=None, help="이 파일에 적힌 매물번호만(샘플 개발용)")
    args = parser.parse_args(argv)
    if not CANDIDATES.exists():
        log.error("후보 파일 없음: %s", CANDIDATES)
        return 1
    with CANDIDATES.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    if args.only:
        wanted = set(args.only.read_text(encoding="utf-8").split())
        rows = [r for r in rows if str(r.get("매물번호")) in wanted]
    details = load_json(DETAILS_PATH)
    done = load_json(RESULT_PATH)
    today = date.today()
    from funnel import user_dropped_ids

    landuse = load_json(LANDUSE_CACHE)
    early = early_signals(rows)
    targets = pick_targets(rows, details, done, today, args.limit, user_dropped_ids(), landuse, early)
    log.info("[재개발닷컴 확인] 지번 있는 후보 중 이번에 볼 것 %d건(상한 %d) / 이미 본 것 %d건", len(targets), args.limit, len(done))
    if not targets:
        return 0
    counts: dict[str, int] = {}
    with open_lookup() as lookup:
        for index, (no, jibun) in enumerate(targets, start=1):
            if lookup.stopped:
                why = "봇 검사" if lookup.blocked else "하루 공용 한도"
                log.warning("[재개발닷컴 확인] %s로 %d/%d 에서 멈춤 — 남은 건 낮 재시도·다음 날 이어서", why, index - 1, len(targets))
                break
            result = lookup.search(jibun)
            if result["판정"] == VERDICT_UNKNOWN and result.get("오류"):
                continue  # 일시 오류는 저장하지 않고 다음에 다시 본다
            info = lookup.zone(result["구역번호"]) if result.get("구역번호") else {}
            done[no] = {**{k: result.get(k, "") for k in ("판정", "구역번호", "주소번호", "구역이름", "지번")},
                        "유형": info.get("유형", ""), "단계": info.get("단계", ""),
                        "구역명": info.get("이름") or result.get("구역이름", ""), "확인일": today.isoformat()}
            counts[result["판정"]] = counts.get(result["판정"], 0) + 1
            if index % 50 == 0:
                RESULT_PATH.write_text(json.dumps(done, ensure_ascii=False, indent=0), encoding="utf-8")
                lookup.save()
                log.info("[재개발닷컴 확인] %d/%d %s", index, len(targets), counts)
    RESULT_PATH.write_text(json.dumps(done, ensure_ascii=False, indent=0), encoding="utf-8")
    log.info("[요약] %s (화면 요청 %d회, 누적 %d건)%s", counts, lookup.requests, len(done), " — 봇 검사로 중단" if lookup.blocked else "")
    return 3 if lookup.blocked else 0


if __name__ == "__main__":
    sys.exit(main())
