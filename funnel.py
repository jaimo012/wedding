"""단계별 거르기(깔때기) — 앞 단계에서 떨어진 매물은 뒤의 비싼 작업(로드뷰·법원 문서·증거 자료)을 하지 않는다.

순서(2026-12-01 알파 결정): 1차 규칙 → 공식 구역 지도 → 네이버 상세(매매, 지번 얻기) → 재개발닷컴 지번 확인 → 내 판단
→ 로드뷰 / 법원 문서 → 증거 자료.
- 재개발닷컴 지번 확인이 '밖'이면 끝(최종 판정 — 알파 원칙).
- 알파·유진 중 누구라도 피드백 시트에 '탈락'을 남긴 매물은 끝.
- 지번이 없어 재개발닷컴을 못 본 매물은 공식 지도 '안'만 계속 간다.
피드백 시트는 하루 한 번 읽어 data/feedback_cache.json 에 둔다(시트가 안 열려도 캐시로 계속 돈다).
"""
from __future__ import annotations

import csv
import json
import logging
import re
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent
DATA = PROJECT_ROOT / "data"
FEEDBACK_CACHE = DATA / "feedback_cache.json"
WEB_APP_URL = "https://script.google.com/macros/s/AKfycbykqad3GBN7p0WYdmVQBMWB_G_tcAqiB03GzulpMRhbpfekLQxhEfZMJ5U9SfmDIp9x/exec"

log = logging.getLogger("funnel")


def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _secret() -> str:
    env = PROJECT_ROOT / ".env"
    match = re.search(r"^FEEDBACK_SECRET=(.*)$", env.read_text(encoding="utf-8-sig"), re.M) if env.exists() else None
    return match.group(1).strip() if match else ""


_FEEDBACK_READ_THIS_RUN = False


# 내 판단 3단계(2026-12-02 알파): 검토 / 보류 / 제외. 예전 시트 행의 '탈락'도 제외로 본다.
DROP_DECISIONS = frozenset({"제외", "탈락"})
_STRICTNESS: dict[str, int] = {"제외": 3, "탈락": 3, "보류": 2, "검토": 1}


def latest_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """매물ID → 가장 마지막 피드백 행. 'at'(받은 시각) 순서를 따른다."""
    latest: dict[str, dict[str, Any]] = {}
    # 시트 'at' 은 날짜까지만 남는다. 같은 날이면 더 엄격한 판단(제외 > 보류 > 검토)이 이기고, 그것도 같으면 사람 판단이 Chatty 대리 입력보다 우선한다.
    # 2026-12-04: 50769 알파 '제외'가 Chatty '검토'에 덮임 / 50248 Chatty '최종 탈락'이 알파 '검토'에 덮임.
    for row in sorted(rows, key=lambda r: (str(r.get("at") or ""), _STRICTNESS.get(str(r.get("decision") or ""), 0),
                                           not str(r.get("who") or "").startswith("Chatty"))):
        latest[str(row.get("id"))] = row
    return latest


def latest_decisions(rows: list[dict[str, Any]]) -> dict[str, str]:
    """매물ID → 가장 마지막 판단(같은 매물에 '탈락' 뒤 '검토'를 남기면 '검토')."""
    return {key: str(row.get("decision") or "") for key, row in latest_rows(rows).items()}


def dropped_rows() -> list[dict[str, Any]]:
    """마지막 판단이 '제외'(예전 '탈락')인 피드백 행(이유 포함) — user_dropped_ids 가 갱신한 저장본에서 읽는다."""
    rows = _load(FEEDBACK_CACHE).get("rows", [])
    return [row for row in latest_rows(rows).values() if str(row.get("decision") or "") in DROP_DECISIONS]


def user_dropped_ids(refresh: bool = True) -> set[str]:
    """피드백 시트에서 마지막 판단이 '제외'(예전 '탈락')인 매물ID('v:번호'·'a:사건키').
    실행마다 한 번 새로 읽는다(2026-12-02: 하루 한 번만 읽어서 아침 이후 남긴 탈락이 하루 종일 빠졌다). 시트가 안 열리면 저장본."""
    global _FEEDBACK_READ_THIS_RUN
    cache = _load(FEEDBACK_CACHE)
    if refresh and not _FEEDBACK_READ_THIS_RUN and _secret():
        try:
            body = json.dumps({"secret": _secret(), "action": "list"}).encode()
            request = urllib.request.Request(WEB_APP_URL, data=body, headers={"Content-Type": "text/plain;charset=utf-8"})
            rows = json.loads(urllib.request.urlopen(request, timeout=60).read()).get("rows", [])
            cache = {"읽은날": date.today().isoformat(), "rows": rows}
            FEEDBACK_CACHE.parent.mkdir(parents=True, exist_ok=True)
            FEEDBACK_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            _FEEDBACK_READ_THIS_RUN = True
        except Exception as error:  # noqa: BLE001 — 시트가 안 열려도 수집은 계속
            log.warning("피드백 시트를 못 읽음 — 저장본으로: %s", error)
    return {key for key, decision in latest_decisions(cache.get("rows", [])).items() if decision in DROP_DECISIONS}


def official_inside(row: dict[str, str]) -> bool:
    """공공 지도(서울시 공식 지도·국토부 정비예정구역/정비구역)가 '안'인 매물 — 재개발닷컴 확인 없이 '안'으로 본다.
    2026-12-01 알파 결정으로 서울·경기 모두. 대신 경기는 단계가 '정비구역 지정' 정도로 거칠다.
    '안'이 아닌 것(밖·경계·같은 동·확인)은 지도만으로 '밖'을 확정하지 않는다 — 최종은 재개발닷컴."""
    return row.get("구역판정") == "안"


def landuse_signals_for(no: str, details: dict[str, Any], landuse: dict[str, Any] | None = None) -> list[str]:
    """매물 필지의 토지이용계획 재개발 관련 지정(브이월드). landuse 를 안 주면 저장본을 읽는다."""
    from naver_land.landuse import pnu_of, signals

    cache = landuse if landuse is not None else _landuse_cache()
    return signals((cache.get(pnu_of(details.get(str(no)))) or {}).get("지정"))


def _landuse_cache() -> dict[str, Any]:
    global _LANDUSE
    if _LANDUSE is None:
        _LANDUSE = _load(DATA / "geo" / "landuse_cache.json")
    return _LANDUSE


_LANDUSE: dict[str, Any] | None = None


def villa_zone(no: str, row: dict[str, str], jaegebal: dict[str, Any], landuse_signals: list[str] | None = None) -> str:
    """매매 최종 구역 판정 — 2026-12-01 알파 규칙: 공공 데이터(공식 지도 '안'·토지이용계획 재개발 지정)나
    재개발닷컴 중 하나라도 '안'이면 '안'. 재개발닷컴이 '밖'이고 공공 데이터도 없을 때만 '밖'.
    재개발닷컴을 아직 못 봤으면 공식 지도 판정 그대로(확인 대기 — 지우지 않는다)."""
    from naver_land.landuse import zone_evidence

    result = jaegebal.get(str(no)) or {}
    if row.get("구역판정") == "안" or zone_evidence(landuse_signals) or result.get("판정") == "안":
        return "안"
    if landuse_signals and result.get("판정") != "밖":
        return "재개발닷컴 확인"  # 제한 고시만 있음 — 어느 사업인지 확인 대기(2026-12-02 알파)
    if result.get("판정") == "밖":
        return "밖"
    return row.get("구역판정") or ""


def villa_passes_detail(no: str, details: dict[str, Any]) -> bool:
    """상세 분석 통과·확인(탈락·분석 전은 다음 단계로 안 간다)."""
    return (details.get(str(no)) or {}).get("상세판정") in ("통과", "확인")


def villa_ready_for_field_work(no: str, row: dict[str, str], details: dict[str, Any], jaegebal: dict[str, Any],
                               dropped: set[str], landuse: dict[str, Any] | None = None) -> bool:
    """로드뷰·증거 자료 대상: 상세 통과·확인 + 최종 구역 '안'(하나라도 '안' 규칙) + 내 판단 탈락 아님."""
    return (f"v:{no}" not in dropped and villa_passes_detail(no, details)
            and villa_zone(no, row, jaegebal, landuse_signals_for(no, details, landuse)) == "안")


def auction_ready_for_docs(row: dict[str, str], dropped: set[str]) -> bool:
    """법원 문서·증거 자료 대상: 1차 탈락 아님 + 재개발닷컴 '안' 또는 미확인 + 내 판단 탈락 아님.
    경매의 '초기구역 같은 동'은 재개발닷컴 지번 확인상 '밖'이라 제외한다."""
    if row.get("1차판정") == "탈락" or f"a:{row.get('사건키')}" in dropped:
        return False
    return row.get("구역판정") in ("안", "재개발닷컴 확인", "")


def latest_auction_rows() -> list[dict[str, str]]:
    files = sorted((DATA / "auction").glob("candidates_2*.csv"))
    if not files:
        return []
    with files[-1].open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))
