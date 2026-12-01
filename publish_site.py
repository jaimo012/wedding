"""공개용 웹 페이지(site/)를 만든다 — 깃허브 페이지로 배포된다.

구성: web/ 의 화면 파일(index.html·style.css·app.js)을 site/ 로 복사하고, 후보 데이터를 site/data.json 으로 쓴다.
화면은 브라우저에서 data.json 을 읽어 검색·필터·정렬·관심 등록을 한다(관심·메모는 각자 브라우저에 저장).

공개 원칙(2026-12-01 알파 결정: 공개 저장소·공개 사이트):
- 매물 자체 정보(지역·가격·면적·층·구역 판정·특수물건 태그·원문 링크)만 싣는다.
- 개인 조건(예산·대출·통근·직장), 우리 입찰가·상한, Chatty 의견, 우선순위(통근 군)는 싣지 않는다.

실행: .venv\\Scripts\\python.exe publish_site.py
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent
WEB_DIR = PROJECT_ROOT / "web"
SITE_DIR = PROJECT_ROOT / "site"
VILLA_CANDIDATES = PROJECT_ROOT / "data" / "villa" / "candidates_latest.csv"
AUCTION_DIR = PROJECT_ROOT / "data" / "auction"
WEB_FILES = ("index.html", "style.css", "app.js")
SAFE_LINK = re.compile(r"^https://[\w.-]+/")


def read_csv(path: Path | None) -> list[dict[str, str]]:
    """CSV 를 읽는다. 없으면 빈 목록."""
    if not path or not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def latest_auction_candidates() -> Path | None:
    """가장 최근 경매 후보 파일(candidates_YYYYMMDD.csv)."""
    files = sorted(AUCTION_DIR.glob("candidates_2*.csv")) if AUCTION_DIR.exists() else []
    return files[-1] if files else None


def to_number(value: Any) -> float | None:
    """숫자로 바꿀 수 있으면 숫자, 아니면 None."""
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def safe_link(value: str) -> str:
    """https 로 시작하는 링크만 남긴다(외부 자료에서 온 값이라 걸러서 싣는다)."""
    return value if value and SAFE_LINK.match(value) else ""


def villa_item(row: dict[str, str]) -> dict[str, Any]:
    """매매 후보 1건 → 공개용 항목."""
    return {
        "id": f"v:{row.get('매물번호', '')}",
        "kind": "villa",
        "isNew": row.get("신규") == "Y",
        "change": row.get("변동", ""),
        "firstSeen": row.get("처음본날", ""),
        "region": row.get("지역", ""),
        "dong": row.get("동", ""),
        "title": f"{row.get('동', '')} {row.get('건물명', '')}".strip(),
        "type": row.get("유형", ""),
        "priceManwon": to_number(row.get("가격(만원)")),
        "priceLabel": row.get("가격표기", ""),
        "supplySqm": to_number(row.get("공급㎡")),
        "areaSqm": to_number(row.get("전용㎡")),
        "areaPyeong": to_number(row.get("전용평")),
        "floor": row.get("층", ""),
        "floorNo": to_number(row.get("해당층")),
        "floorMark": row.get("층표시", ""),
        "direction": row.get("방향", ""),
        "confirmed": row.get("확인일자", ""),
        "tags": [t for t in (row.get("태그") or "").split("|") if t],
        "feature": (row.get("특징", "") or "")[:80],
        "lat": to_number(row.get("위도")),
        "lng": to_number(row.get("경도")),
        "verdict": row.get("1차판정", ""),
        "reason": row.get("탈락사유", ""),
        "zone": row.get("구역판정", ""),
        "zoneName": row.get("구역명", ""),
        "zoneType": row.get("구역유형", ""),
        "zoneStage": row.get("구역단계", ""),
        "stageClass": row.get("단계구분", ""),
        "buyWarning": row.get("매수주의", ""),
        "early": row.get("같은동 초기구역", ""),
        "link": safe_link(row.get("링크", "")),
    }


def auction_item(row: dict[str, str]) -> dict[str, Any]:
    """경매 후보 1건 → 공개용 항목."""
    return {
        "id": f"a:{row.get('사건키', '')}",
        "kind": "auction",
        "isNew": row.get("신규") == "Y",
        "change": row.get("변동", ""),
        "firstSeen": row.get("처음본날", ""),
        "region": row.get("지역", ""),
        "dong": row.get("동", ""),
        "title": row.get("주소", ""),
        "saleDate": row.get("매각기일", ""),
        "court": row.get("법원", ""),
        "caseNo": row.get("사건번호", ""),
        "itemNo": row.get("물건번호", ""),
        "appraisal": to_number(row.get("감정가")),
        "lowest": to_number(row.get("최저가")),
        "priceManwon": (to_number(row.get("최저가")) or 0) // 10_000 or None,
        "ratio": to_number(row.get("최저가율%")),
        "status": row.get("상태", ""),
        "failCount": to_number(row.get("유찰횟수")),
        "landPyeong": to_number(row.get("토지평")),
        "areaPyeong": to_number(row.get("건물평")),
        "areaSqm": to_number(row.get("건물㎡")),
        "floorNo": to_number(row.get("층")),
        "floorMark": row.get("층표시", ""),
        "specialTags": [t for t in (row.get("특수태그") or "").split("|") if t],
        "verdict": row.get("1차판정", ""),
        "reason": row.get("판정사유", ""),
        "early": row.get("같은동 초기구역", ""),
    }


def main() -> int:
    """site/ 를 만든다. web/ 화면 파일이 없으면 1."""
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    missing = [name for name in WEB_FILES if not (WEB_DIR / name).exists()]
    if missing:
        print(f"[실패] web/ 화면 파일 없음: {missing}")
        return 1
    villa = [villa_item(r) for r in read_csv(VILLA_CANDIDATES)]
    auction = [auction_item(r) for r in read_csv(latest_auction_candidates())]
    data = {
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "today": date.today().isoformat(),
        "villa": villa,
        "auction": auction,
    }
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    for name in WEB_FILES:
        shutil.copyfile(WEB_DIR / name, SITE_DIR / name)
    (SITE_DIR / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (SITE_DIR / ".nojekyll").write_text("", encoding="utf-8")
    print(f"[사이트] {SITE_DIR} — 매매 {len(villa)}건, 경매 {len(auction)}건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
