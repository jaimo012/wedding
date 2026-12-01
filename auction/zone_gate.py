"""경매 물건을 재개발닷컴에 물어볼 차례인지 정한다 — 2026-12-01 알파 결정.

- 특수태그가 없는 물건(1차 '통과'·'보류'): 바로 조회 대상.
- 임차인 태그가 있는 물건(1차 '권리확인' — 대항력임차인·임차권등기·선순위임차권·HUG 인수조건변경):
  법원 문서(매각물건명세서)로 임차인 문제가 없다는 게 확인된 뒤에만 조회한다.
  '문제 없음' = 명세서 열람됨 + 문서 분석 탈락 아님 + 선순위 임차인 숙제가 없음(보증금 포기 확약서가 있으면 문제 없음으로 본다).
- 명세서가 아직 안 열렸으면(보통 매각 1주 전에 열림) 기다린다. 법원 문서는 3일마다 다시 받는다(auction.court_docs).
"""
from __future__ import annotations

import json
import logging
from typing import Any

from auction.doc_analysis import STATUS_DROP, analyze

VERDICT_RIGHTS_CHECK = "권리확인"
SPEC_OPEN = "열람"

log = logging.getLogger("auction.zone_gate")


def load_analysis(case_key: str) -> dict[str, Any] | None:
    """저장된 법원 문서를 분석한 결과. 문서가 없거나 못 읽으면 None."""
    from auction.court_docs import doc_path  # 플레이라이트를 쓰는 모듈이라 필요할 때만 불러온다

    path = doc_path(case_key)
    if not path.exists():
        return None
    try:
        return analyze(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, KeyError, ValueError) as error:
        log.warning("법원 문서 분석 실패 %s: %s", case_key, error)
        return None


def tenant_cleared(row: dict[str, Any], analysis: dict[str, Any] | None) -> bool:
    """재개발닷컴에 물어도 되는지(임차인 문제 없음)."""
    if row.get("1차판정") != VERDICT_RIGHTS_CHECK:
        return True
    if not analysis or analysis.get("specState") != SPEC_OPEN:
        return False
    if analysis.get("status") == STATUS_DROP:
        return False
    return not any("선순위" in check and "확약서" not in check for check in analysis.get("checks", []))


def waiting_reason(row: dict[str, Any], analysis: dict[str, Any] | None) -> str:
    """조회를 미룬 이유(사이트·브리핑에 보인다)."""
    if not analysis or analysis.get("specState") != SPEC_OPEN:
        return "임차인 확인 뒤 조회 — 매각물건명세서 공개 대기(보통 매각 1주 전)"
    if analysis.get("status") == STATUS_DROP:
        return "법원 문서 탈락 — 재개발닷컴 조회 안 함"
    return "임차인 확인 뒤 조회 — 선순위 임차인 보증금 인수 여부 확인 필요"
