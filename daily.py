"""매일 새벽 실행 — 매매(네이버)·경매(오늘의경매) 수집 → 판정 → 신규·변동 요약을 만든다.

실행: .venv\\Scripts\\python.exe daily.py            (전체)
      .venv\\Scripts\\python.exe daily.py --skip-villa (경매만, 시험용)
결과: reports/daily/YYYY-MM-DD.json — 아침 브리핑 재료(신규·변동 후보, 단계별 성공 여부)
      각 단계 원본 CSV 는 data/villa, data/auction 에 남는다.

한 단계가 실패해도 나머지는 돈다. 실패는 요약 파일의 steps 에 그대로 남겨 브리핑에서 보이게 한다
(조용히 0건이 되지 않게 — PITFALLS '센서 없는 FAIL-SOFT 는 장애 은폐').
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

PROJECT_ROOT = Path(__file__).resolve().parent
PYTHON = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
REPORT_DIR = PROJECT_ROOT / "reports" / "daily"
EARLY_ZONES_PATH = PROJECT_ROOT / "data" / "jaegebal" / "early_zones.csv"
EARLY_ZONES_MAX_AGE_DAYS = 7
STEP_TIMEOUT_SEC = 3 * 60 * 60


def run_step(name: str, args: list[str]) -> dict[str, Any]:
    """하위 명령 1개를 돌리고 결과(종료 코드·걸린 시간·마지막 출력)를 돌려준다. 예외를 밖으로 던지지 않는다."""
    started = time.time()
    try:
        completed = subprocess.run(
            [str(PYTHON), *args], cwd=PROJECT_ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=STEP_TIMEOUT_SEC,
            env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"},
        )
        tail = (completed.stdout + completed.stderr).strip().splitlines()[-6:]
        return {"단계": name, "종료코드": completed.returncode, "분": round((time.time() - started) / 60, 1), "끝출력": tail}
    except Exception as error:  # noqa: BLE001 — 한 단계 실패가 전체를 멈추지 않게
        return {"단계": name, "종료코드": -1, "분": round((time.time() - started) / 60, 1), "끝출력": [repr(error)]}


def run_git(args: list[str]) -> tuple[int, str]:
    """git 명령 1개. (종료코드, 마지막 출력). 예외를 밖으로 던지지 않는다."""
    try:
        completed = subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=300)
        return completed.returncode, (completed.stdout + completed.stderr).strip()[-300:]
    except Exception as error:  # noqa: BLE001
        return -1, repr(error)


def publish_site(today: date) -> dict[str, Any]:
    """공개 페이지를 만들고 site/ 만 커밋·푸시한다(깃허브 액션이 배포). 다른 파일은 건드리지 않는다."""
    step = run_step("공개 페이지 생성", ["publish_site.py"])
    if step["종료코드"] != 0:
        return step
    code, out = run_git(["add", "--", "site"])
    if code != 0:
        return {**step, "단계": "공개 페이지 배포", "종료코드": code, "끝출력": [out]}
    staged_code, _ = run_git(["diff", "--cached", "--quiet", "--", "site"])
    if staged_code == 0:
        return {**step, "단계": "공개 페이지 배포", "끝출력": ["바뀐 내용 없음 — 푸시 생략"]}
    code, out = run_git(["commit", "-m", f"사이트 갱신 {today.isoformat()}", "--", "site"])
    if code != 0:
        return {**step, "단계": "공개 페이지 배포", "종료코드": code, "끝출력": [out]}
    code, out = run_git(["push", "origin", "main"])
    return {**step, "단계": "공개 페이지 배포", "종료코드": code, "끝출력": [out]}


def read_csv(path: Path) -> list[dict[str, str]]:
    """CSV 를 읽는다. 없으면 빈 목록."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def early_zones_stale() -> bool:
    """초기 구역 사전이 없거나 7일 넘었으면 True."""
    if not EARLY_ZONES_PATH.exists():
        return True
    age_days = (time.time() - EARLY_ZONES_PATH.stat().st_mtime) / 86400
    return age_days > EARLY_ZONES_MAX_AGE_DAYS


def gone_villa_today(today: date) -> list[dict[str, Any]]:
    """오늘 목록에서 사라진(내려간) 후보 매물 — 상태 파일의 '내려간날'이 오늘인 것."""
    state_path = PROJECT_ROOT / "data" / "villa" / "state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return []
    return [{"매물번호": key, **{k: entry.get(k, "") for k in ("지역", "동", "건물명", "가격", "처음가격", "처음본날")}}
            for key, entry in state.items() if entry.get("후보") and entry.get("내려간날") == today.isoformat()]


def main() -> int:
    """전체 흐름을 돌리고 요약 JSON 을 쓴다. 항상 0 을 돌려준다(실패는 요약에 기록)."""
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(description="매일 새벽 수집·판정")
    parser.add_argument("--skip-villa", action="store_true")
    parser.add_argument("--skip-auction", action="store_true")
    parser.add_argument("--skip-publish", action="store_true", help="공개 페이지 생성·푸시를 건너뛴다")
    args = parser.parse_args()
    today = date.today()
    steps: list[dict[str, Any]] = []

    if early_zones_stale():
        steps.append(run_step("재개발닷컴 초기구역 사전", ["-m", "naver_land.jaegebal_catalog"]))
    # 깔때기 순서(2026-12-01 알파 결정): 싸고 많이 거르는 단계 먼저, 비싼 단계는 살아남은 것만(funnel.py).
    # 아침 7시 브리핑에 꼭 필요한 것(목록·구역·경매 문서)을 먼저 끝내고, 밀린 물량을 채우는 단계는 뒤로 둔다.
    villa_candidates: list[dict[str, str]] = []
    auction_candidates: list[dict[str, str]] = []
    if not args.skip_villa:
        steps.append(run_step("네이버 빌라 수집", ["-m", "naver_land.villa"]))
        steps.append(run_step("빌라 구역 판정", ["-m", "naver_land.zone_tag", "--track-state"]))
        # 역 접근성·언덕(2026-12-02 알파 피드백 기준): 서울 역 800m 초과·역보다 30m 높음·구별 허용 역 밖 → 후보에서 뺌
        steps.append(run_step("빌라 역·언덕 기준", ["-m", "naver_land.access"]))
        villa_candidates = read_csv(PROJECT_ROOT / "data" / "villa" / "candidates_latest.csv")
    if not args.skip_auction:
        # 경매가 재개발닷컴 하루 공용 한도(300회)를 매매보다 먼저 쓴다(2026-12-01 알파 결정).
        # 수집 끝에 1차 구역 판정: 공공 지도 '안' 확정 → 특수태그 없는 물건만 재개발닷컴.
        steps.append(run_step("오늘의경매 수집", ["-m", "auction.today77"]))
        candidates_path = PROJECT_ROOT / "data" / "auction" / f"candidates_{today:%Y%m%d}.csv"
        # 법원 문서: 구역 '안'·미확인만(구역 밖은 안 받음). 임차인 태그 물건은 여기서 임차인 문제를 먼저 본다.
        steps.append(run_step("경매 법원 문서", ["-m", "auction.court_docs", "--input", str(candidates_path), "--limit", "60"]))
        # 2차: 법원 문서로 임차인 문제 없음이 확인된 물건을 재개발닷컴에(저장된 결과는 다시 묻지 않는다)
        steps.append(run_step("경매 구역 2차(임차인 확인 뒤)", ["-m", "auction.zone", "--input", str(candidates_path)]))
        auction_candidates = read_csv(candidates_path)
    if not args.skip_villa:
        # 상세(지번 얻기·대출 막힘 등) → 재개발닷컴 지번 확인(상세 통과·확인만) → 로드뷰(구역 안만). 밀린 물량은 상한으로 나눠 처리.
        steps.append(run_step("빌라 상세 분석", ["-m", "naver_land.villa_detail", "--limit", "800"]))
        # 토지이용계획(브이월드 공식, 하루 한도 없음): 정비구역·건축허가제한 등 지정이 있으면 재개발닷컴 조회 1순위
        steps.append(run_step("빌라 토지이용계획", ["-m", "naver_land.landuse", "--limit", "3000"]))
        # 구역 감시(2026-12-02 알파 요청): 탈락·재개발닷컴 밖·공식 지도 밖 매물이 새로 지정되는지 — 서울시 공식 지도는 30일마다 새로 받음
        steps.append(run_step("구역 감시", ["-m", "naver_land.zone_watch", "--limit", "300"]))
        # 재개발닷컴은 2026-12-01 봇 검사를 띄웠다 → 하루 공용 한도 300회(경매가 쓰고 남은 만큼)·4~8초 간격,
        # 검사 화면이 보이면 그 실행 중단(우회 금지). 순서: 설명에 재개발 키워드 → 매력도 순(naver_land.villa_priority)
        steps.append(run_step("빌라 재개발닷컴 확인", ["-m", "naver_land.villa_jaegebal", "--limit", "300"]))
        steps.append(run_step("빌라 로드뷰 미리 찍기", ["-m", "naver_land.roadview", "--limit", "80"]))
    # 매물별 증거 자료(로드뷰·재개발닷컴 화면·법원 원문·임차인 실명) → 비공개 자료함(구글 드라이브)
    steps.append(run_step("증거 자료 모으기·올리기", ["evidence.py"]))
    if not args.skip_publish:
        steps.append(publish_site(today))

    summary = {
        "날짜": today.isoformat(),
        "만든시각": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "단계": steps,
        "매매": {
            "후보수": len(villa_candidates),
            "신규": [r for r in villa_candidates if r.get("신규") == "Y"],
            "가격변동": [r for r in villa_candidates if r.get("변동")],
            "오늘내려간후보": gone_villa_today(today),
        },
        "경매": {
            "후보수": len(auction_candidates),
            "신규": [r for r in auction_candidates if r.get("신규") == "Y"],
            "변동": [r for r in auction_candidates if r.get("변동")],
        },
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = REPORT_DIR / f"{today.isoformat()}.json"
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    failed = [s["단계"] for s in steps if s["종료코드"] not in (0,)]
    print(f"[요약] {out_path} — 매매 신규 {len(summary['매매']['신규'])} / 변동 {len(summary['매매']['가격변동'])}, "
          f"경매 신규 {len(summary['경매']['신규'])} / 변동 {len(summary['경매']['변동'])}, 실패 단계 {failed or '없음'}")
    return 0


LOCK_PATH = PROJECT_ROOT / "data" / "daily.lock"
LOCK_MAX_AGE_SEC = 8 * 3600  # 예약 작업 실행 한도(PT7H)보다 길게 — 이보다 오래된 잠금은 죽은 실행이 남긴 것으로 본다


@contextmanager
def run_lock() -> Iterator[bool]:
    """같은 수집이 두 번 겹쳐 돌지 않게 한다(손으로 돌린 실행과 새벽 3시 실행). 이미 돌고 있으면 False."""
    if LOCK_PATH.exists() and time.time() - LOCK_PATH.stat().st_mtime < LOCK_MAX_AGE_SEC:
        yield False
        return
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCK_PATH.write_text(f"{os.getpid()} {datetime.now():%Y-%m-%d %H:%M}", encoding="utf-8")
    try:
        yield True
    finally:
        LOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    with run_lock() as acquired:
        if not acquired:
            print(f"[건너뜀] 다른 수집이 이미 돌고 있다: {LOCK_PATH.read_text(encoding='utf-8')}")
            sys.exit(0)
        sys.exit(main())
