"""구역 사업 규모(세대수) 기준 — 2026-12-07 알파 결정.

계획(TO-BE) 세대수를 알면 그것만 본다: 1,000 이상 가점, 500 미만 제외, 그 사이 감점.
계획을 모르고 기존(AS-IS) 세대수만 알면: 300 미만 제외, 300~499 감점.
세대수 자료는 config/zone_size.json 에 사람이 조사해서 넣는다('포함' 낱말이 매물 글에 모두 있으면 그 구역).
모아타운 전체 숫자밖에 없으면(범위 '모아타운 전체') 가점은 주지 않는다 — 실제로 들어가는 소구역은 그보다 작다.
일반분양 비율(공급 세대 대비 %, '일반분양%' 칸)이 20% 미만이면 감점 + 경고(2026-12-07 알파 "해줘").
  근거: 면목역세권 18%·은천2 2-3 17% 제외, 신림5 19.6% 보류 — 큰 사업은 남기려고 제외가 아니라 감점.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ZONE_SIZE_PATH = PROJECT_ROOT / "config" / "zone_size.json"

PLAN_BONUS_MIN: int = 1000   # 계획 이 이상이면 가점
PLAN_DROP_BELOW: int = 500   # 계획 이 미만이면 제외
NOW_PENALTY_BELOW: int = 500  # 기존 이 미만이면 감점
NOW_DROP_BELOW: int = 300    # 기존 이 미만이면 제외
BONUS_POINTS: int = 2
PENALTY_POINTS: int = -2
WHOLE_TOWN = "모아타운 전체"
GENERAL_SALE_PENALTY_BELOW: float = 20.0  # 일반분양이 공급 세대의 이 % 미만이면 감점
GENERAL_SALE_PENALTY_POINTS: int = -2


@dataclass(frozen=True)
class SizeVerdict:
    """세대수 판정 결과. drop 이 있으면 추천에서 뺀다. item 은 점수 항목 (점수, 설명) — 없으면 None."""
    drop: str = ""
    item: Optional[tuple[int, str]] = None
    known: bool = False


def load_sizes(path: Path = ZONE_SIZE_PATH) -> list[dict[str, Any]]:
    """config/zone_size.json 의 '구역' 목록. 파일이 없거나 깨지면 빈 목록(규칙이 아무것도 안 함)."""
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("구역", [])
    except FileNotFoundError:
        return []
    except json.JSONDecodeError as error:
        log.warning("구역 세대수 파일이 깨짐 — 세대수 기준을 건너뜀: %s", error)
        return []


def _count(value: Any) -> Optional[int]:
    try:
        number = int(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def find_size(text: str, sizes: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """매물 글에 '포함' 낱말이 모두 들어 있는 구역 중 가장 구체적인 것(사업 단위 > 모아타운 전체, 낱말이 긴 것)."""
    hits = [entry for entry in sizes if entry.get("포함") and all(word in text for word in entry["포함"])]
    if not hits:
        return None
    return max(hits, key=lambda entry: (entry.get("범위") != WHOLE_TOWN, sum(len(word) for word in entry["포함"])))


def _thresholds(rules: Optional[dict[str, Any]]) -> dict[str, int]:
    custom = (rules or {}).get("세대수기준") or {}
    return {
        "계획가점": int(custom.get("계획가점이상", PLAN_BONUS_MIN)),
        "계획제외": int(custom.get("계획제외미만", PLAN_DROP_BELOW)),
        "기존감점": int(custom.get("기존감점미만", NOW_PENALTY_BELOW)),
        "기존제외": int(custom.get("기존제외미만", NOW_DROP_BELOW)),
        "가점": int(custom.get("가점", BONUS_POINTS)),
        "감점": int(custom.get("감점", PENALTY_POINTS)),
    }


def size_verdict(entry: Optional[dict[str, Any]], rules: Optional[dict[str, Any]] = None) -> SizeVerdict:
    """구역 세대수 → 제외 이유·점수 항목. 자료가 없으면 아무것도 안 한다(known=False)."""
    if not entry:
        return SizeVerdict()
    limits = _thresholds(rules)
    plan, now = _count(entry.get("계획")), _count(entry.get("기존"))
    name = entry.get("이름") or " ".join(entry.get("포함", []))
    whole = entry.get("범위") == WHOLE_TOWN
    scope = " (모아타운 전체 숫자 — 소구역은 더 작아)" if whole else ""
    if plan is not None:
        label = f"{name} 계획 {plan:,}세대{scope}"
        if plan < limits["계획제외"]:
            return SizeVerdict(drop=f"사업 규모 작음 — {label}(계획 {limits['계획제외']:,} 미만 제외, 알파 기준)", known=True)
        if plan < limits["계획가점"]:
            return SizeVerdict(item=(limits["감점"], f"사업 규모 작은 편 — {label}(알파 기준 1,000 미만 감점)"), known=True)
        if whole:
            return SizeVerdict(item=(0, f"{label} — 이 집이 들어가는 소구역 세대수 확인"), known=True)
        return SizeVerdict(item=(limits["가점"], f"큰 사업 — {label}"), known=True)
    if now is not None:
        label = f"{name} 기존 {now:,}세대{scope}"
        if now < limits["기존제외"]:
            return SizeVerdict(drop=f"사업 규모 작음 — {label}(기존 {limits['기존제외']:,} 미만 제외, 알파 기준)", known=True)
        if now < limits["기존감점"]:
            return SizeVerdict(item=(limits["감점"], f"사업 규모 작은 편 — {label}(알파 기준 기존 500 미만 감점)"), known=True)
        return SizeVerdict(item=(0, f"{label} — 계획 세대수는 아직 모름"), known=True)
    return SizeVerdict()


def general_sale_item(entry: Optional[dict[str, Any]], rules: Optional[dict[str, Any]] = None) -> Optional[tuple[int, str]]:
    """일반분양 비율(공급 대비 %)이 기준 미만이면 감점 항목 (점수, 설명). 숫자를 모르거나 기준 이상이면 None."""
    if not entry:
        return None
    try:
        ratio = float(str(entry.get("일반분양%")).replace("%", ""))
    except (TypeError, ValueError):
        return None
    custom = (rules or {}).get("일반분양기준") or {}
    limit = float(custom.get("감점미만%", GENERAL_SALE_PENALTY_BELOW))
    if ratio <= 0 or ratio >= limit:
        return None
    name = entry.get("이름") or " ".join(entry.get("포함", []))
    points = int(custom.get("감점", GENERAL_SALE_PENALTY_POINTS))
    return points, f"일반분양 적음 — {name} 일반분양이 공급의 {ratio:.0f}%(알파 기준 {limit:.0f}% 미만 감점): 분담금 완충이 적어"
