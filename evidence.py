"""매물별 증거 자료를 모아 비공개 자료함(구글 드라이브)에 올린다. 사이트 상세에서 '시트 연결'한 사람만 본다.

모으는 것(data/media/{매물ID 의 ':' → '_'}/):
- 매매: 로드뷰.jpg(data/roadview PNG 를 작은 JPEG 로), 재개발닷컴_필지.jpg(재개발닷컴 지번 페이지 화면).
- 경매: 사건화면.txt · 현황조사서.txt · 매각물건명세서.txt(원문, 실명 포함), private.json(임차인 실명·전입일·보증금),
        재개발닷컴_필지.jpg.
올리기: 앱스 스크립트 웹 앱 action=upload (비밀 문구). 이미 올린 파일은 내용 해시로 건너뛴다(data/media/uploaded.json).
공개 사이트·깃에는 올리지 않는다(data/ 는 .gitignore). 재개발닷컴은 화면만 연다(/api 안 씀), 요청 사이 2~4초.

실행: .venv\\Scripts\\python.exe evidence.py [--villa-only FILE] [--auction-only FILE] [--no-upload]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
import random
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent
DATA = PROJECT_ROOT / "data"
MEDIA_DIR = DATA / "media"
UPLOADED_PATH = MEDIA_DIR / "uploaded.json"
WEB_APP_URL = "https://script.google.com/macros/s/AKfycbykqad3GBN7p0WYdmVQBMWB_G_tcAqiB03GzulpMRhbpfekLQxhEfZMJ5U9SfmDIp9x/exec"
MIME = {".jpg": "image/jpeg", ".png": "image/png", ".txt": "text/plain", ".json": "application/json", ".pdf": "application/pdf"}

log = logging.getLogger("evidence")


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def item_dir(item_id: str) -> Path:
    path = MEDIA_DIR / re.sub(r'[\\/:*?"<>|]', "_", item_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def secret() -> str:
    env = (PROJECT_ROOT / ".env").read_text(encoding="utf-8")
    match = re.search(r"^FEEDBACK_SECRET=(.*)$", env, re.M)
    if not match:
        raise RuntimeError(".env 에 FEEDBACK_SECRET 이 없다")
    return match.group(1).strip()


def tenants_with_names(survey: str) -> list[dict[str, str]]:
    """현황조사서 원문에서 임차인 실명·전입일·보증금·확정일자(비공개 자료함 전용)."""
    out = []
    for block in survey.split("\n점유인\n")[1:]:
        def field(label: str) -> str:
            match = re.search(rf"(?:^|\n){re.escape(label)}[ \t]*\n\t?([^\n]*)", "\n" + block)
            return match.group(1).strip() if match else ""
        name = block.split("\n", 1)[0].strip().strip("\t")
        out.append({"이름": name, "구분": field("당사자구분"), "보증금": field("보증(전세)금"), "차임": field("차임"),
                    "전입일": field("전입일자"), "확정일자": field("확정일자")})
    return out


def write_auction_texts(candidates: list[dict[str, str]]) -> int:
    """경매 문서 원문 → 매물 폴더의 txt·private.json."""
    from auction.court_docs import doc_path

    count = 0
    for row in candidates:
        doc = load_json(doc_path(row["사건키"]))
        if not doc or doc.get("오류"):
            continue
        folder = item_dir(f"a:{row['사건키']}")
        for key in ("사건화면", "현황조사서", "매각물건명세서"):
            if doc.get(key):
                (folder / f"{key}.txt").write_text(doc[key], encoding="utf-8")
        private = {"임차인": tenants_with_names(doc.get("현황조사서", "")), "받은날": doc.get("받은날", "")}
        (folder / "private.json").write_text(json.dumps(private, ensure_ascii=False, indent=1), encoding="utf-8")
        count += 1
    return count


def capture_images(villa_ids: list[str], auction_rows: list[dict[str, str]]) -> int:
    """로드뷰 PNG → JPEG, 재개발닷컴 필지 화면 캡처."""
    roadview = load_json(DATA / "roadview" / "index.json")
    jz = load_json(DATA / "villa" / "jaegebal_zone.json")
    made = 0
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_context(locale="ko-KR", viewport={"width": 1280, "height": 800}).new_page()
        for no in villa_ids:
            folder = item_dir(f"v:{no}")
            rv = roadview.get(no)
            png = DATA / "roadview" / f"{no}.png"
            target = folder / f"로드뷰_{(rv or {}).get('촬영') or '촬영미상'}.jpg"
            if rv and png.exists() and not target.exists():
                page.goto(png.as_uri())
                page.screenshot(path=str(target), type="jpeg", quality=70, clip={"x": 0, "y": 0, "width": 1280, "height": 800})
                made += 1
            result = jz.get(no) or {}
            made += shoot_jaegebal(page, folder, result.get("구역번호", ""), result.get("주소번호", ""))
        for row in auction_rows:
            link = row.get("재개발닷컴링크", "")
            match = re.search(r"/(?:develops/(\d+)/)?addresses/(\d+)", link)
            if match:
                made += shoot_jaegebal(page, item_dir(f"a:{row['사건키']}"), match.group(1) or "", match.group(2))
        browser.close()
    return made


def shoot_jaegebal(page, folder: Path, zone_id: str, address_id: str) -> int:
    if not address_id:
        return 0
    target = folder / "재개발닷컴_필지.jpg"
    if target.exists():
        return 0
    url = (f"https://jaegebal.com/develops/{zone_id}/addresses/{address_id}" if zone_id
           else f"https://jaegebal.com/addresses/{address_id}")
    try:
        time.sleep(random.uniform(2, 4))
        page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        page.wait_for_timeout(6000)
        page.screenshot(path=str(target), type="jpeg", quality=70)
        return 1
    except Exception as error:  # noqa: BLE001
        log.warning("재개발닷컴 화면 실패 %s: %s", url, error)
        return 0


def upload_all() -> dict[str, int]:
    """data/media 아래 새 파일·바뀐 파일만 올린다."""
    uploaded = load_json(UPLOADED_PATH)
    key = secret()
    counts = {"올림": 0, "건너뜀": 0, "실패": 0}
    for folder in sorted(p for p in MEDIA_DIR.iterdir() if p.is_dir()):
        item_id = folder.name.replace("_", ":", 1)
        for file in sorted(folder.iterdir()):
            if file.suffix.lower() not in MIME:
                continue
            digest = hashlib.sha1(file.read_bytes()).hexdigest()
            mark = f"{folder.name}/{file.name}"
            if uploaded.get(mark) == digest:
                counts["건너뜀"] += 1
                continue
            body = {"secret": key, "action": "upload", "id": item_id, "name": file.name, "mime": MIME[file.suffix.lower()],
                    "data": base64.b64encode(file.read_bytes()).decode()}
            try:
                request = urllib.request.Request(WEB_APP_URL, data=json.dumps(body).encode(),
                                                 headers={"Content-Type": "text/plain;charset=utf-8"})
                result = json.loads(urllib.request.urlopen(request, timeout=120).read())
                if not result.get("ok"):
                    raise RuntimeError(result.get("error"))
                uploaded[mark] = digest
                counts["올림"] += 1
            except Exception as error:  # noqa: BLE001 — 다음 실행 때 다시 올린다
                log.warning("올리기 실패 %s: %s", mark, error)
                counts["실패"] += 1
            if counts["올림"] % 20 == 0:
                UPLOADED_PATH.write_text(json.dumps(uploaded, ensure_ascii=False, indent=0), encoding="utf-8")
    UPLOADED_PATH.write_text(json.dumps(uploaded, ensure_ascii=False, indent=0), encoding="utf-8")
    return counts


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="매물별 증거 자료 모으기·비공개 자료함 올리기")
    parser.add_argument("--villa-only", type=Path, default=None)
    parser.add_argument("--auction-only", type=Path, default=None)
    parser.add_argument("--no-upload", action="store_true")
    args = parser.parse_args(argv)
    import csv

    sys.path.insert(0, str(PROJECT_ROOT))
    from funnel import auction_ready_for_docs, latest_auction_rows, user_dropped_ids, villa_ready_for_field_work

    dropped = user_dropped_ids()
    if args.villa_only:
        villa_ids = args.villa_only.read_text(encoding="utf-8").split()
    else:
        # 깔때기: 로드뷰를 찍은 것 중 지금도 상세 통과·구역 안·내 판단 탈락 아님인 것만
        with (DATA / "villa" / "candidates_latest.csv").open(encoding="utf-8-sig", newline="") as file:
            villa_rows = {r["매물번호"]: r for r in csv.DictReader(file) if r.get("매물번호")}
        details, jz = load_json(DATA / "villa" / "details.json"), load_json(DATA / "villa" / "jaegebal_zone.json")
        villa_ids = [no for no in load_json(DATA / "roadview" / "index.json")
                     if no in villa_rows and villa_ready_for_field_work(no, villa_rows[no], details, jz, dropped)]
    auction_rows = [r for r in latest_auction_rows() if auction_ready_for_docs(r, dropped)]
    if args.auction_only:
        wanted = set(args.auction_only.read_text(encoding="utf-8").split())
        auction_rows = [r for r in auction_rows if r.get("사건키") in wanted]
    texts = write_auction_texts(auction_rows)
    images = capture_images(villa_ids, auction_rows)
    log.info("[자료 모으기] 경매 원문 %d건, 사진·화면 %d장", texts, images)
    if not args.no_upload:
        log.info("[자료함 올리기] %s", upload_all())
    return 0


if __name__ == "__main__":
    sys.exit(main())
