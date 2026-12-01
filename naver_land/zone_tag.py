"""빌라 수집 결과 CSV 에 정비구역 판정을 붙이고 후보 목록을 뽑는다.

사용법 (wedding 폴더에서):
  .venv\\Scripts\\python.exe -m naver_land.zone_tag                       # data/villa/latest.csv
  .venv\\Scripts\\python.exe -m naver_land.zone_tag --input data\\villa\\villa_20261201_0850.csv

결과:
  data/villa/tagged_<원본이름>.csv    — 전 행 + 구역 칸
  data/villa/candidates_<원본이름>.csv — 1차판정이 탈락이 아니고, 구역 판정이 '안'·'경계'·'재개발닷컴 확인' 인 행

구역 판정 값:
  안            — 서울시 공식 구역 지도의 정비구역 안
  경계          — 밖이지만 구역 경계에서 30m 안(좌표 오차 범위라 눈 확인 필요)
  밖            — 서울 지도 기준 구역 밖. 단, 연번부여 같은 아주 초기 구역은 지도에 없을 수 있다
  재개발닷컴 확인 — 경기도 매물(서울 지도 범위 밖) 또는 좌표 없음
※ 최종 판정은 알파 방식대로 재개발닷컴 지번 검색 + 눈 확인으로 한다. 이 단계는 후보를 줄이는 1차 판정이다.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from naver_land.vworld_zones import apply_vworld
from naver_land.zone_judge import ZONE_INSIDE, ZONE_JOIN as ZONE_JOIN_SEP, ZONE_NO_MAP, ZoneJudge, build_zone_judge

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VILLA_DIR = PROJECT_ROOT / "data" / "villa"
GEO_DIR = PROJECT_ROOT / "data" / "geo"
BOUNDARY_NEAR_M = 30.0
SEOUL_AREA_PREFIX = "서울"

VERDICT_INSIDE = "안"
VERDICT_NEAR = "경계"
VERDICT_OUTSIDE = "밖"
VERDICT_CHECK_SITE = "재개발닷컴 확인"
VERDICT_EARLY_SAME_DONG = "초기구역 같은 동"
CANDIDATE_VERDICTS = {VERDICT_INSIDE, VERDICT_NEAR, VERDICT_CHECK_SITE, VERDICT_EARLY_SAME_DONG}
VERDICT_ORDER = {VERDICT_INSIDE: 0, VERDICT_NEAR: 1, VERDICT_EARLY_SAME_DONG: 2, VERDICT_CHECK_SITE: 3, VERDICT_OUTSIDE: 4}
ZONE_COLUMNS = ("구역판정", "구역명", "구역유형", "구역단계", "단계구분", "매수주의", "경계거리m", "같은동 초기구역")
EARLY_ZONES_PATH = PROJECT_ROOT / "data" / "jaegebal" / "early_zones.csv"


def load_early_zones(path: Path = EARLY_ZONES_PATH) -> dict[str, list[str]]:
    """재개발닷컴 초기 단계 구역 사전 → {동: ['구역명(단계)', ...]}. 파일이 없으면 빈 사전."""
    if not path.exists():
        return {}
    by_dong: dict[str, list[str]] = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            dong = str(row.get("동") or "").rstrip("*")
            if dong:
                by_dong.setdefault(dong, []).append(f"{row.get('구역명')}({row.get('단계')})")
    return by_dong


def apply_early_zones(zone_fields: dict[str, Any], dong_name: str, early_by_dong: dict[str, list[str]]) -> dict[str, Any]:
    """같은 동에 재개발닷컴 초기 구역이 있으면 적고, 지도 판정이 '밖'이면 '초기구역 같은 동'으로 올린다.

    공식 지도에는 연번부여 같은 초기 구역이 없어서 '밖'이 거짓일 수 있다 → 재개발닷컴 눈 확인 대상으로 남긴다.
    """
    early = early_by_dong.get(str(dong_name or ""), [])
    zone_fields["같은동 초기구역"] = " / ".join(early)
    if early and zone_fields["구역판정"] == VERDICT_OUTSIDE:
        zone_fields["구역판정"] = VERDICT_EARLY_SAME_DONG
    return zone_fields


def judge_row(judge: ZoneJudge, row: dict[str, Any]) -> dict[str, Any]:
    """한 행의 좌표로 구역 칸을 만든다. 경기도·좌표 없음은 재개발닷컴 확인으로 넘긴다."""
    if not str(row.get("지역") or "").startswith(SEOUL_AREA_PREFIX):
        return {"구역판정": VERDICT_CHECK_SITE, "구역명": "", "구역유형": "", "구역단계": "", "경계거리m": ""}
    result = judge.judge(row.get("위도"), row.get("경도"))
    if result.verdict == ZONE_NO_MAP:
        return {"구역판정": VERDICT_CHECK_SITE, "구역명": "", "구역유형": "", "구역단계": "", "경계거리m": ""}
    distance = judge.boundary_distance_m(row.get("위도"), row.get("경도"), BOUNDARY_NEAR_M)
    if result.verdict == ZONE_INSIDE:
        verdict = VERDICT_INSIDE
    elif distance is not None:
        verdict = VERDICT_NEAR
    else:
        verdict = VERDICT_OUTSIDE
    return {
        "구역판정": verdict,
        "구역명": result.names,
        "구역유형": result.types,
        "구역단계": result.stages,
        "경계거리m": round(distance, 1) if distance is not None else "",
    }


STAGE_EARLY = "초기"
STAGE_MIDDLE = "중기"
STAGE_LATE = "후기"
LATE_STAGE_WORDS = ("관리처분", "착공", "준공", "입주")
MIDDLE_STAGE_WORDS = ("조합설립인가", "건축심의", "사업시행", "사업계획승인", "통합심의", "지구계획승인")
SMALL_SCALE_TYPE_WORDS = ("가로주택", "모아타운", "자율주택", "소규모")
STAGE_ORDER = {STAGE_EARLY: 0, "": 1, STAGE_MIDDLE: 2, STAGE_LATE: 3}


def classify_stage(zone_types: str, zone_stages: str) -> tuple[str, str]:
    """구역 단계를 초기·중기·후기로 나누고 매수 주의 문구를 만든다(11월 핸드오프 '유형별 매도 제한' 기준).

    - 후기(관리처분·착공·준공): 초기 재개발 전략과 맞지 않는다.
    - 가로·모아·자율·소규모 사업은 조합설립인가 뒤 취득하면 조합원이 못 될 수 있다(예외 있음).
    - 재건축은 조합설립인가 뒤 지위양도가 막힌다.
    여러 구역에 걸리면 가장 이른 단계를 쓴다(한 곳이라도 초기면 기회가 있다).
    """
    if not zone_stages:
        return "", ""
    stages = [s.strip() for s in zone_stages.split(ZONE_JOIN_SEP)]
    types = [t.strip() for t in (zone_types or "").split(ZONE_JOIN_SEP)]
    classes: list[str] = []
    warnings: list[str] = []
    for index, stage in enumerate(stages):
        zone_type = types[index] if index < len(types) else ""
        if any(word in stage for word in LATE_STAGE_WORDS):
            classes.append(STAGE_LATE)
            warnings.append(f"{zone_type} {stage} — 후기 단계")
        elif any(word in stage for word in MIDDLE_STAGE_WORDS):
            classes.append(STAGE_MIDDLE)
            if any(word in zone_type for word in SMALL_SCALE_TYPE_WORDS):
                warnings.append(f"{zone_type} {stage} — 조합설립 뒤 취득은 조합원 불가 가능성")
            elif "재건축" in zone_type:
                warnings.append(f"{zone_type} {stage} — 조합설립 뒤 지위양도 제한")
        else:
            classes.append(STAGE_EARLY)
    best = min(classes, key=lambda c: STAGE_ORDER[c]) if classes else ""
    return best, "; ".join(warnings) if best != STAGE_EARLY else ""


STATE_PATH = VILLA_DIR / "state.json"
STATE_COLUMNS = ("신규", "변동", "처음본날", "처음가격", "가격이력", "마지막확인")
GONE_KEEP_DAYS = 30  # 내려간 매물 기록을 이 날수만큼 남긴다(관심 매물이 내려갔는지 보여 주려고)


def _days_between(start: str, end: str) -> int | None:
    from datetime import date

    try:
        return (date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days
    except ValueError:
        return None


def apply_villa_state(
    rows: list[dict[str, Any]],
    today: str,
    state_path: Path = STATE_PATH,
    candidate_keys: set[str] | None = None,
) -> list[str]:
    """매물번호 기준으로 살아 있는지·가격이 바뀌었는지 상태 파일과 대조한다. 오늘 내려간 후보 매물번호 목록을 돌려준다.

    - 처음 본 매물: 신규 = Y.
    - 가격이 바뀐 매물: 그날 '변동'을 적고, 가격이력에 [날짜, 가격]을 쌓는다(처음가격·이력은 계속 남는다).
    - rows(latest — 못 받은 동은 이전 매물을 이어 붙인 것)에 없는 매물: '내려간날'을 적는다. 다시 올라오면 지운다.
    - 내려간 지 GONE_KEEP_DAYS 를 넘긴 기록은 지운다.
    - candidate_keys 가 오면 한 번이라도 후보였던 매물에 '후보' 표시를 남긴다(사이트에서 내려간 관심 매물을 보여 주려고).
    """
    import json

    state: dict[str, Any] = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    seen: set[str] = set()
    for row in rows:
        key = str(row.get("매물번호") or "")
        if not key:
            continue
        seen.add(key)
        price = row.get("가격(만원)")
        fresh = str(row.get("수집시각") or "")[:10] == today
        entry = state.get(key)
        if entry is None:
            row.update({"신규": "Y", "변동": "", "처음본날": today})
            entry = state[key] = {"처음본날": today, "처음가격": price, "가격": price,
                                  "가격이력": [[today, price]], "마지막본날": today}
        else:
            entry.setdefault("처음가격", entry.get("가격"))
            entry.setdefault("가격이력", [[entry.get("처음본날", ""), entry.get("가격")]])
            changed = str(entry.get("가격")) != str(price)
            notes = [f"가격 {entry.get('가격')}→{price}"] if changed else []
            if entry.pop("내려간날", None):
                notes.append("다시 올라옴")
            row.update({"신규": "", "변동": " · ".join(notes), "처음본날": entry.get("처음본날", "")})
            if changed:
                entry["가격이력"].append([today, price])
                entry["가격"] = price
            if fresh:
                entry["마지막본날"] = today
        entry.update({"지역": row.get("지역", ""), "동": row.get("동", ""), "건물명": row.get("건물명", ""),
                      "전용㎡": row.get("전용㎡", "")})
        if candidate_keys is not None and key in candidate_keys:
            entry["후보"] = True
        row["처음가격"] = entry.get("처음가격", "")
        row["가격이력"] = "|".join(f"{d}:{p}" for d, p in entry["가격이력"])
        row["마지막확인"] = entry.get("마지막본날", "")
    gone_today: list[str] = []
    for key in list(state):
        if key in seen:
            continue
        entry = state[key]
        if "내려간날" not in entry:
            entry["내려간날"] = today
            if entry.get("후보"):
                gone_today.append(key)
        age = _days_between(entry["내려간날"], today)
        if age is not None and age > GONE_KEEP_DAYS:
            del state[key]
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    return gone_today


REVIVED_PATH = PROJECT_ROOT / "data" / "watch" / "revived.json"


def load_revived(path: Path = REVIVED_PATH) -> dict[str, Any]:
    """구역 감시(naver_land.zone_watch)가 찾은 '공식 지도 밖인데 토지이용계획에 재개발 지정이 새로 생긴' 매물."""
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def apply_revived(row: dict[str, Any], revived: dict[str, Any]) -> dict[str, Any]:
    """공식 지도가 '밖'이어도 토지이용계획에 재개발 지정이 있으면 '안'으로 살린다(하나라도 안이면 살림 — 2026-12-01 알파 규칙)."""
    entry = revived.get(str(row.get("매물번호") or ""))
    if not entry or row.get("구역판정") not in (VERDICT_OUTSIDE, VERDICT_EARLY_SAME_DONG):
        return {}
    return {"구역판정": VERDICT_INSIDE, "구역명": "", "구역유형": "토지이용계획(브이월드)",
            "구역단계": " · ".join(entry.get("지정") or []) + f" (감시 {entry.get('확인일', '')})", "경계거리m": ""}


def tag_file(
    input_path: Path,
    judge: ZoneJudge,
    early_by_dong: dict[str, list[str]] | None = None,
    track_state: bool = False,
) -> tuple[Path, Path, dict[str, int]]:
    """CSV 를 읽어 구역 칸을 붙여 두 파일로 쓴다. (전체 파일, 후보 파일, 판정 집계)."""
    early_by_dong = early_by_dong or {}
    with input_path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    if not rows:
        raise ValueError(f"행이 없다: {input_path}")
    out_fields = [c for c in STATE_COLUMNS] + fieldnames + [c for c in ZONE_COLUMNS if c not in fieldnames]
    counts: dict[str, Any] = {}
    tagged: list[dict[str, Any]] = []
    revived = load_revived()
    for row in rows:
        fields = apply_early_zones(judge_row(judge, row), row.get("동", ""), early_by_dong)
        # 브이월드(국토부) 정비예정구역·정비구역: 서울 공식 지도에 없는 아주 초기 구역·경기도를 지도로 '안' 판정
        row.update(apply_vworld(fields, row))
        row.update(apply_revived(row, revived))
        if row["구역판정"] in (VERDICT_INSIDE, VERDICT_NEAR):
            row["단계구분"], row["매수주의"] = classify_stage(row.get("구역유형", ""), row.get("구역단계", ""))
        elif row["구역판정"] == VERDICT_EARLY_SAME_DONG:
            row["단계구분"], row["매수주의"] = STAGE_EARLY, ""
        else:
            row["단계구분"], row["매수주의"] = "", ""
        counts[row["구역판정"]] = counts.get(row["구역판정"], 0) + 1
        tagged.append(row)
    candidates = [
        r for r in tagged if r.get("1차판정") != "탈락" and r["구역판정"] in CANDIDATE_VERDICTS
    ]
    if track_state:
        # 오늘 날짜 = 가장 최근 수집시각(이어 붙인 이전 매물은 수집시각이 예전 값이다)
        today = max(str(r.get("수집시각") or "")[:10] for r in rows)
        gone = apply_villa_state(tagged, today, candidate_keys={str(r.get("매물번호")) for r in candidates})
        counts["내려간후보"] = len(gone)
    candidates.sort(key=lambda r: (r.get("신규") != "Y" and not r.get("변동"), STAGE_ORDER.get(r.get("단계구분", ""), 1),
                                   VERDICT_ORDER[r["구역판정"]], str(r.get("우선순위")), str(r.get("지역"))))
    counts["단계"] = {k or "미상": sum(1 for r in candidates if r.get("단계구분", "") == k) for k in STAGE_ORDER}
    counts["신규후보"] = sum(1 for r in candidates if r.get("신규") == "Y")
    counts["변동후보"] = sum(1 for r in candidates if r.get("변동"))
    stem = input_path.stem
    tagged_path = input_path.with_name(f"tagged_{stem}.csv")
    candidates_path = input_path.with_name(f"candidates_{stem}.csv")
    for path, data in ((tagged_path, tagged), (candidates_path, candidates)):
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=out_fields)
            writer.writeheader()
            writer.writerows(data)
    counts["후보"] = len(candidates)
    return tagged_path, candidates_path, counts


def main(argv: list[str] | None = None) -> int:
    """판정을 붙이고 집계를 출력한다. 0 정상 / 1 입력·지도 오류."""
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(description="빌라 수집 결과에 정비구역 판정 붙이기")
    parser.add_argument("--input", type=Path, default=VILLA_DIR / "latest.csv")
    parser.add_argument("--track-state", action="store_true", help="신규·가격변동을 상태 파일과 대조해 표시(매일 실행용)")
    args = parser.parse_args(argv)
    judge = build_zone_judge(GEO_DIR)
    if len(judge) == 0:
        print("[실패] 정비구역 지도가 없다 — `python -m naver_land.fetch_zones` 먼저")
        return 1
    early_by_dong = load_early_zones()
    if not early_by_dong:
        print("[주의] 재개발닷컴 초기 구역 사전이 없다 — 연번부여 구역이 '밖'으로 남을 수 있다 (`python -m naver_land.jaegebal_catalog`)")
    try:
        tagged_path, candidates_path, counts = tag_file(args.input, judge, early_by_dong, args.track_state)
    except (OSError, ValueError) as error:
        print(f"[실패] {error}")
        return 1
    print(f"[판정] {counts}")
    print(f"[전체] {tagged_path}\n[후보] {candidates_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
