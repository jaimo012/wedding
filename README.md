# wedding — 재개발 빌라 매물·경매 탐색 도구

초기 단계 재개발 구역의 빌라(다세대·연립)를 매매·경매로 찾기 위한 개인용 수집·판정 도구.

## 구성
| 폴더·파일 | 역할 |
|---|---|
| `naver_land/villa.py` | 네이버부동산 빌라 매물 수집(동 단위, 가격·면적 조건) + 1차 판정(층·면적·가격) |
| `naver_land/zone_tag.py` | 정비구역 판정 — 서울시 공식 구역 지도(좌표) + 재개발닷컴 초기 구역 목록(연번부여·대상지선정) |
| `naver_land/jaegebal_catalog.py` | 재개발닷컴 단계별 구역 목록(공개 화면)을 표로 저장 |
| `naver_land/fetch_zones.py` | 서울 열린데이터광장 OA-22712 구역 지도 내려받기(재배포 금지 — 저장소에 넣지 않음) |
| `auction/today77.py` | 오늘의경매 다세대 목록 수집 + 특수물건(지분·법정지상권·유치권 등) 제외 판정 |
| `daily.py` | 매일 실행 묶음 — 수집 → 판정 → 신규·변동 요약 |
| `publish_site.py` | 공개용 웹 페이지(`site/`) 생성 — 매물 정보만, 개인 조건·가격 판단은 넣지 않음 |
| `.github/workflows/pages.yml` | `site/` 가 바뀌면 깃허브 페이지로 배포 |

수집은 이 PC 에서만 돈다(네이버가 데이터센터 접속을 막는다). 깃허브 액션은 이미 만들어진 `site/` 를 배포만 한다.

## 실행
```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe playwright httpx shapely pyproj
.venv\Scripts\python.exe -m naver_land.fetch_zones
.venv\Scripts\python.exe daily.py
.venv\Scripts\python.exe -m unittest discover -s tests
```

## 데이터 출처·주의
- 네이버부동산·오늘의경매·재개발닷컴은 개인 열람 범위에서 낮은 빈도로 조회한다. 원본 데이터는 저장소에 올리지 않는다.
- 서울시 구역 지도(OA-22712)는 공공누리 4유형(출처표시·상업적이용금지·변경금지)이라 저장소에 넣지 않는다.
- 수집 방식 일부는 같은 작성자의 `naver-land-monitor` 저장소에서 옮겼다.
