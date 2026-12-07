"""알파 피드백에서 나온 추천 점수 기준(2026-12-07 알파 "2번 3번 반영").

② 장기 미진: 후보지 선정 뒤 24개월이 넘었는데 단계가 아직 초기(후보지·대상지 선정·기획 중·연번)면 −1 + 경고.
   근거: 휘경 295 '연번 부여 뒤 27개월째 미진'(2026-12-07 제외). 선정일은 data/early/seoul_candidates.csv.
③ 노후: 사용승인 1992년 이전(1993년 미만) 건물이면 −1 + '현장에서 노후 확인' 경고.
   근거: 성내 1991년 벽돌조 '가 봤는데 노후가 너무 심해 실거주 불가'(2026-12-07), 중화6·정릉 1980년 '노후' 제외.
"""
from __future__ import annotations

import csv
import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CANDIDATES_PATH = PROJECT_ROOT / "data" / "early" / "seoul_candidates.csv"

STALE_MONTHS: int = 24
STALE_POINTS: int = -1
OLD_BEFORE_YEAR: int = 1993  # 이 해 미만 사용승인 = 1992년 이전
OLD_POINTS: int = -1
# 아직 초기 단계라고 볼 단계 글 / 이미 다음 단계로 간 단계 글(둘 다 있으면 다음 단계로 본다)
EARLY_STAGE = re.compile(r"후보지|대상지\s*선정|기획\s*중|연번|추진\s*중|사전\s*검토|사전\s*자문|수립\s*범위")
ADVANCED_STAGE = re.compile(r"구역\s*지정|기획\s*완료|조합설립인가(?!\s*추진)|사업시행|관리처분|착공|관리계획|관리지역\s*고시|심의|입안")


@dataclass(frozen=True)
class Candidate:
    """초기 구역 사전 한 줄 — 동·대표지번·구역이름·선정일."""
    dong: str
    lot: str
    name: str
    selected: date


def load_candidates(path: Path = CANDIDATES_PATH) -> list[Candidate]:
    """선정일이 있는 후보지 목록. 파일이 없거나 날짜가 깨진 줄은 건너뛴다."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
    except FileNotFoundError:
        log.warning("초기 구역 사전 없음 — 장기 미진 기준을 건너뜀: %s", path)
        return []
    found = []
    for row in rows:
        try:
            selected = date.fromisoformat((row.get("선정일") or "").strip())
        except ValueError:
            continue
        found.append(Candidate(row.get("동", "").strip(), row.get("대표지번", "").strip(), row.get("구역이름", "").strip(), selected))
    return found


def months_between(start: date, end: date) -> int:
    """두 날짜 사이 꽉 찬 개월 수."""
    months = (end.year - start.year) * 12 + end.month - start.month
    return months - 1 if end.day < start.day else months


def match_candidate(zone_name: str, candidates: list[Candidate]) -> Optional[Candidate]:
    """구역 이름에 '동 대표지번'(예: '정릉동 898-16')이나 후보지 구역이름이 들어 있으면 그 후보지."""
    if not zone_name:
        return None
    for candidate in candidates:
        key = f"{candidate.dong} {candidate.lot}" if candidate.dong and candidate.lot else ""
        if (key and re.search(re.escape(key) + r"(?![\d-])", zone_name)) or (candidate.name and candidate.name in zone_name):
            return candidate
    return None


def stale_item(zone_name: str, stage: str, today: date, candidates: list[Candidate],
               rules: Optional[dict[str, Any]] = None) -> Optional[tuple[int, str]]:
    """② 선정 뒤 오래(기본 24개월) 지났는데 단계가 아직 초기면 (점수, 설명). 단계를 모르거나 진척됐으면 None."""
    limit = int((rules or {}).get("장기미진_개월", STALE_MONTHS))
    if not stage or ADVANCED_STAGE.search(stage) or not EARLY_STAGE.search(stage):
        return None
    candidate = match_candidate(zone_name, candidates)
    if candidate is None:
        return None
    months = months_between(candidate.selected, today)
    if months <= limit:
        return None
    return (STALE_POINTS, f"후보지 선정({candidate.selected.isoformat()}) 뒤 {months}개월째 초기 단계 — 진척이 느린 곳(알파 기준 {limit}개월 넘으면 감점)")


def old_building_item(year: Optional[int], structure: str = "", rules: Optional[dict[str, Any]] = None) -> Optional[tuple[int, str]]:
    """③ 사용승인이 기준 해(기본 1993년) 미만이면 (점수, 설명). 연식을 모르면 None."""
    limit = int((rules or {}).get("노후기준_사용승인연도미만", OLD_BEFORE_YEAR))
    if not year or year >= limit:
        return None
    brick = " 벽돌조라 더 낡았을 수 있어." if "벽돌" in str(structure or "") else ""
    return (OLD_POINTS, f"{year}년 건물(1992년 이전) — 실거주가 어려울 만큼 낡았을 수 있어, 현장에서 내부 확인(알파 기준).{brick}")
