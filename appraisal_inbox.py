"""감정평가서 inbox — 알파·유진이 법원경매에서 내려받은 PDF 를 사건에 붙인다.

흐름:
1. 사람이 D:\\Project\\wedding\\inbox\\감정평가서\\ 에 PDF 를 넣는다(파일 이름 자유).
2. 아침 브리핑 Chatty 가 `--list` 로 새 PDF 를 보고, 파일 이름이나 PDF 첫 쪽(사건번호)으로 사건키를 찾는다.
3. Chatty 가 PDF 를 읽고 data/auction/appraisal/{사건키 '#'→'_'}.json 에 분석을 쓴다(아래 SCHEMA).
4. `--attach 파일 --case 사건키` 로 PDF 를 비공개 자료함 폴더(data/media/a_{사건키}/감정평가서.pdf)로 옮긴다
   → 다음 evidence.py 실행 때 구글 드라이브 자료함으로 올라간다.
공개 사이트에는 분석 요약만(publish_site.py), PDF 원본은 자료함에만.

실행 예:
  .venv\\Scripts\\python.exe appraisal_inbox.py --list
  .venv\\Scripts\\python.exe appraisal_inbox.py --attach "inbox\\감정평가서\\xxx.pdf" --case "2025-2620#1"
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
INBOX = PROJECT_ROOT / "inbox" / "감정평가서"
DONE = INBOX / "처리됨"
ANALYSIS_DIR = PROJECT_ROOT / "data" / "auction" / "appraisal"
MEDIA_DIR = PROJECT_ROOT / "data" / "media"
SCHEMA = {
    "사건키": "2025-2620#1",
    "읽은날": "YYYY-MM-DD",
    "감정기준시점": "YYYY-MM-DD",
    "감정가": "295,000,000원",
    "토지건물": "토지 ○○원 / 건물 ○○원",
    "건물상태": "구조·연식·관리 상태 한 줄",
    "비교사례": "인근 거래·평가 사례 요약 한 줄",
    "주의": ["위반건축물·불법 증축·제시외 건물·누수 등 문서에 적힌 위험"],
    "좋은점": ["문서에 적힌 장점"],
    "한줄평": "Chatty 한 줄 평",
}


def known_case_keys() -> list[str]:
    files = sorted((PROJECT_ROOT / "data" / "auction").glob("candidates_2*.csv"))
    if not files:
        return []
    with files[-1].open(encoding="utf-8-sig", newline="") as file:
        return [row["사건키"] for row in csv.DictReader(file) if row.get("사건키")]


def guess_case(filename: str, keys: list[str]) -> str:
    """파일 이름에서 사건키를 추측한다: '2025타경2620', '2025-2620', 감정평가사협회 번호 '20250130002620'."""
    name = filename.replace(" ", "")
    for pattern in (r"(20\d\d)타경(\d+)", r"(20\d\d)[-_](\d{2,6})", r"(20\d\d)0130(\d{6})"):
        match = re.search(pattern, name)
        if match:
            year, number = match.group(1), str(int(match.group(2)))
            hits = [k for k in keys if k.startswith(f"{year}-{number}#") or k == f"{year}-{number}"]
            if hits:
                return hits[0]
    return ""


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(description="감정평가서 inbox 정리")
    parser.add_argument("--list", action="store_true", help="새 PDF 목록과 추측한 사건키")
    parser.add_argument("--attach", type=Path, help="자료함으로 옮길 PDF")
    parser.add_argument("--case", help="사건키(예: 2025-2620#1)")
    parser.add_argument("--schema", action="store_true", help="분석 JSON 모양 보기")
    args = parser.parse_args(argv)
    INBOX.mkdir(parents=True, exist_ok=True)
    if args.schema:
        print(json.dumps(SCHEMA, ensure_ascii=False, indent=1))
        return 0
    if args.list:
        keys = known_case_keys()
        pdfs = sorted(p for p in INBOX.glob("*.pdf"))
        print(f"[감정평가서 inbox] 새 PDF {len(pdfs)}개")
        for pdf in pdfs:
            print(f"- {pdf.name} | 크기 {pdf.stat().st_size // 1024}KB | 추측 사건키: {guess_case(pdf.name, keys) or '모름(첫 쪽 사건번호로 찾기)'}")
        return 0
    if args.attach and args.case:
        source = args.attach if args.attach.is_absolute() else PROJECT_ROOT / args.attach
        if not source.exists():
            print(f"[실패] 파일 없음: {source}")
            return 1
        folder = MEDIA_DIR / re.sub(r'[\\/:*?"<>|]', "_", f"a:{args.case}")
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, folder / "감정평가서.pdf")
        DONE.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(DONE / source.name))
        analysis = ANALYSIS_DIR / f"{args.case.replace('#', '_')}.json"
        print(f"[붙임] {source.name} → {folder.name}\\감정평가서.pdf (원본은 처리됨 폴더로)")
        print(f"[분석 파일] {'있음' if analysis.exists() else '아직 없음 — Chatty 가 PDF 를 읽고 써야 함'}: {analysis}")
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
