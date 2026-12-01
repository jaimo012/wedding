"""매매 매물의 재개발닷컴 조회 순번 — 2026-12-01 알파 결정.

1. 공공 지도(서울시 공식 지도·국토부 지도)로 '안'이면 조회하지 않는다(villa_jaegebal.pick_targets).
2. 남은 매물 중 설명·특징에 재개발 관련 말이 있으면 먼저 본다(1순위).
3. 그 밖은 매력도 점수가 높은 순으로 하루 한도 안에서 천천히 계속 본다(2순위).

매력도 점수(높을수록 먼저) — 재개발 가능성과 실거주 조건을 같이 본다:
- 구역 경계와 가까움: '경계' +3, 경계거리 100m 이내 +2 / 300m 이내 +1, '초기구역 같은 동' +1
- 노후도(재개발 요건): 사용승인 1995년 이전 +2, 2005년 이전 +1
- 대지지분 33㎡(10평) 이상 +1
- 역 도보 10분 이내 +1
- 실거주: 엘리베이터 있음 또는 3층 이하 +1
- 상세 분석 '통과' +1('확인'은 0)
"""
from __future__ import annotations

import re
from typing import Any

# 매물 설명에 이 말이 있으면 1순위. '투자'처럼 너무 넓은 말은 넣지 않는다(갭투자 상담 같은 중개 문구가 걸린다).
REDEVELOPMENT_KEYWORDS: tuple[str, ...] = (
    "재개발", "재건축", "신속통합", "신통", "모아타운", "모아주택", "정비구역", "정비예정", "후보지", "공모",
    "조합설립", "추진위", "입주권", "분양권", "가로주택", "소규모주택정비", "도시정비", "공공재개발", "도심복합",
    "개발예정", "구역지정",
)
NEAR_STRONG_M = 100.0
NEAR_WEAK_M = 300.0
OLD_STRONG_YEAR = 1995
OLD_WEAK_YEAR = 2005
LAND_SHARE_MIN_M2 = 33.0
STATION_WALK_MAX_MIN = 10
LOW_FLOOR_MAX = 3


def _float(value: Any) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def keyword_hits(row: dict[str, Any], detail: dict[str, Any] | None) -> list[str]:
    """설명·한줄특징·목록 특징·태그에서 찾은 재개발 관련 말(중복 없이, 찾은 순서)."""
    detail = detail or {}
    text = " ".join(str(part or "") for part in (detail.get("설명"), detail.get("한줄특징"), row.get("특징"), row.get("태그")))
    text = re.sub(r"\s+", "", text)
    return [word for word in REDEVELOPMENT_KEYWORDS if word in text]


def attractiveness(row: dict[str, Any], detail: dict[str, Any] | None) -> int:
    """매력도 점수(정수). 모르는 값은 0점으로 본다."""
    detail = detail or {}
    score = 0
    verdict = row.get("구역판정", "")
    if verdict == "경계":
        score += 3
    elif verdict == "초기구역 같은 동":
        score += 1
    distance = _float(row.get("경계거리m"))
    if distance is not None:
        score += 2 if distance <= NEAR_STRONG_M else 1 if distance <= NEAR_WEAK_M else 0
    year = _float(detail.get("사용승인연도"))
    if year:
        score += 2 if year <= OLD_STRONG_YEAR else 1 if year <= OLD_WEAK_YEAR else 0
    land = _float(detail.get("대지지분㎡"))
    if land is not None and land >= LAND_SHARE_MIN_M2:
        score += 1
    walk = _float(detail.get("역도보분"))
    if walk and walk <= STATION_WALK_MAX_MIN:  # 0 은 '모름'(네이버가 비워 둔 값)
        score += 1
    floor = _float(detail.get("해당층") or row.get("해당층"))
    elevators = _float(detail.get("엘리베이터"))  # 엘리베이터 대수(건축물대장)
    if (elevators or 0) >= 1 or (floor is not None and 0 < floor <= LOW_FLOOR_MAX):
        score += 1
    if detail.get("상세판정") == "통과":
        score += 1
    return score


def priority_key(row: dict[str, Any], detail: dict[str, Any] | None, landuse_signals: list[str] | None = None,
                 near_signals: list[str] | None = None) -> tuple[int, int, str]:
    """정렬 키(작을수록 먼저): (단계, -매력도, 매물번호).
    2026-12-01 알파 규칙 '공공 데이터나 재개발닷컴 중 하나라도 안이면 살림' — 살지 죽을지 재개발닷컴에 달린 매물부터 묻는다.
    단계 0 = 발표 후보지 근처(공공 데이터로는 아직 '안' 아님), 1 = 설명에 재개발 관련 말, 2 = 나머지,
    단계 3 = 토지이용계획에 재개발 지정이 있어 이미 살아 있는 매물(구역 이름·단계만 받으려고 마지막)."""
    if landuse_signals:
        tier = 3
    elif near_signals:
        tier = 0
    else:
        tier = 1 if keyword_hits(row, detail) else 2
    return (tier, -attractiveness(row, detail), str(row.get("매물번호", "")))
