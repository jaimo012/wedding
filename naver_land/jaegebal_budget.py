"""재개발닷컴 하루 공용 조회 한도 — 새벽 실행·낮 재시도·경매·매매가 한 통을 같이 쓴다.

2026-12-01 알파 결정: 봇 검사(막힘) 위험을 최소로 유지한다. 실행마다 따로 세면 하루 합계가 750회까지 늘어서
하루 전체를 한 숫자로 묶는다. 한도를 다 쓰면 그날은 저장된 결과(캐시)만 쓰고 접속하지 않는다.
쓰는 순서: 경매(임차인 문제 없는 것) → 매매(설명에 재개발 키워드) → 매매(매력도 순).
기록: data/jaegebal/budget.json {"날짜": "YYYY-MM-DD", "사용": n}
"""
from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUDGET_PATH = PROJECT_ROOT / "data" / "jaegebal" / "budget.json"
DAILY_REQUEST_CAP = 300  # 지번 검색 1회 = 1, 구역 화면 1회 = 1

log = logging.getLogger("jaegebal_budget")


class DailyBudget:
    """하루 공용 한도. take() 할 때마다 파일을 다시 읽어 다른 실행이 쓴 양도 반영한다."""

    def __init__(self, path: Path = BUDGET_PATH, cap: int = DAILY_REQUEST_CAP, today: date | None = None) -> None:
        self.path = path
        self.cap = cap
        self.today = (today or date.today()).isoformat()

    def used(self) -> int:
        try:
            record = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        except (OSError, json.JSONDecodeError):
            log.warning("한도 기록을 못 읽음 — 0부터 센다: %s", self.path)
            record = {}
        return int(record.get("사용", 0)) if record.get("날짜") == self.today else 0

    def remaining(self) -> int:
        return max(self.cap - self.used(), 0)

    def take(self) -> bool:
        """1회 쓸 수 있으면 기록하고 True, 한도를 다 썼으면 False."""
        used = self.used()
        if used >= self.cap:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"날짜": self.today, "사용": used + 1}, ensure_ascii=False), encoding="utf-8")
        return True
