"""서울시 도시계획사업 구역 지도(OA-22712)를 내려받고 읽히는지 확인한다.

출처: 서울 열린데이터광장 OA-22712 «서울시 도시계획사업 현황(서울플랜+) 공간정보»
      공공누리 4유형(출처표시·상업적이용금지·변경금지) — 이 PC 안에서만 쓰고 재배포하지 않는다.
원본: naver-land-monitor/scripts/nonapt/fetch_zone_shapefile.py

실행: .venv\\Scripts\\python.exe -m naver_land.fetch_zones [--force]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GEO_DIR = PROJECT_ROOT / "data" / "geo"
TARGET_NAME = "UQ120_도시계획사업_서울플랜플러스.zip"
DOWNLOAD_URL = "https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?useCache=false"
DOWNLOAD_FORM = {"infId": "OA-22712", "seq": "4", "seqNo": "4", "infSeq": "1"}
MIN_SIZE_BYTES = 500_000  # 정상 약 2.2MB. 오류 페이지면 훨씬 작다.
TIMEOUT_SEC = 120
MANUAL_URL = "https://data.seoul.go.kr/dataList/OA-22712/F/1/datasetView.do"


def existing_zip() -> Path | None:
    """이미 받아 둔 지도 zip (크기가 정상인 것)."""
    if not GEO_DIR.exists():
        return None
    for path in sorted(GEO_DIR.glob("*.zip"), reverse=True):
        if path.stat().st_size >= MIN_SIZE_BYTES:
            return path
    return None


def download() -> Path:
    """지도 zip 을 받는다. 응답이 비정상이면 RuntimeError."""
    GEO_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=TIMEOUT_SEC, follow_redirects=True) as client:
        response = client.post(DOWNLOAD_URL, data=DOWNLOAD_FORM)
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code} — 다운로드 실패")
    if len(response.content) < MIN_SIZE_BYTES:
        raise RuntimeError(f"파일이 너무 작다({len(response.content):,} bytes) — 오류 페이지로 보인다. 수동: {MANUAL_URL}")
    if response.content[:2] != b"PK":
        raise RuntimeError("zip 형식이 아니다 — 오류 페이지로 보인다")
    target = GEO_DIR / TARGET_NAME
    target.write_bytes(response.content)
    return target


def main() -> int:
    """지도를 확보하고 폴리곤 수를 출력한다. 0 정상 / 1 실패."""
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(description="서울 정비구역 지도 확보")
    parser.add_argument("--force", action="store_true", help="이미 있어도 다시 받는다")
    args = parser.parse_args()
    found = existing_zip()
    if not found or args.force:
        try:
            found = download()
        except Exception as error:  # noqa: BLE001 — 사유를 그대로 보여 준다
            print(f"[실패] {error}\n수동 다운로드: {MANUAL_URL} → 받은 zip 을 {GEO_DIR} 에 둔다")
            return 1
    from naver_land.zone_judge import REDEV_ZONE_CODES
    from naver_land.geodata import load_zones

    zones = load_zones(found, target_codes=REDEV_ZONE_CODES)
    print(f"[OK] {found.name} ({found.stat().st_size / 1024 / 1024:.1f} MB) — 판정 대상 폴리곤 {len(zones):,}개")
    return 0 if zones else 1


if __name__ == "__main__":
    sys.exit(main())
