"""공개용 웹 페이지(site/)를 만든다 — 깃허브 페이지로 배포된다.

구성: web/ 의 화면 파일(index.html·style.css·app.js)을 site/ 로 복사하고, 후보 데이터를 site/data.json 으로 쓴다.
화면은 브라우저에서 data.json 을 읽어 검색·필터·정렬·관심 등록을 한다(관심·메모는 각자 브라우저에 저장).

공개 원칙(2026-12-01 알파 결정: 공개 저장소·공개 사이트):
- 매물 자체 정보(지역·가격·면적·층·구역 판정·특수물건 태그·원문 링크)만 싣는다.
- 개인 조건(예산·대출·통근·직장), 우리 입찰가·상한, Chatty 의견은 싣지 않는다.
- 지역 군(1~4군)은 2026-12-02 알파 결정으로 싣는다(추천 게시판에 이미 공개, 보드의 군 버튼용).

실행: .venv\\Scripts\\python.exe publish_site.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Any

from auction.court_docs import doc_path
from auction.doc_analysis import analyze
from naver_land.duplicates import mark_duplicates
from naver_land.price_analysis import analyze as price_value
from naver_land.price_analysis import zone_land_medians
from naver_land.site_vault import Sealer, build_vault, full_address
from naver_land.zone_tag import classify_stage

PROJECT_ROOT = Path(__file__).resolve().parent
WEB_DIR = PROJECT_ROOT / "web"
SITE_DIR = PROJECT_ROOT / "site"
VILLA_CANDIDATES = PROJECT_ROOT / "data" / "villa" / "candidates_latest.csv"
VILLA_STATE = PROJECT_ROOT / "data" / "villa" / "state.json"
VILLA_DETAILS = PROJECT_ROOT / "data" / "villa" / "details.json"
VILLA_JAEGEBAL = PROJECT_ROOT / "data" / "villa" / "jaegebal_zone.json"
GONE_KEEP_DAYS = 30
AUCTION_DIR = PROJECT_ROOT / "data" / "auction"
WEB_FILES = ("index.html", "style.css", "app.js", "recommend.html", "recommend.css", "recommend.js", "vault.js")
SAFE_LINK = re.compile(r"^https://[\w.-]+/")


PRIVATE_DETAIL_KEYS = ("realtor", "realtorCeo", "realtorAddress", "realtorPhone", "realtorRegNo", "description")
PRIVATE_DIR_NAME = "private"
PHONE_LIKE = re.compile(r"(?<!\d)0\d{1,2}[-\s.)]*\d{3,4}[-\s.]*\d{4}(?!\d)")


def mask_contacts(text: str) -> str:
    """공개 칸의 전화번호를 가린다. 𝟬𝟭𝟬 같은 꾸민 숫자도 보통 숫자로 바꿔서 잡는다."""
    return PHONE_LIKE.sub("[번호]", unicodedata.normalize("NFKC", str(text or "")))


def shard_of(item_id: str) -> str:
    """잠긴 조각 파일 이름 — 매물번호 끝 두 자리(00~99). 브라우저도 같은 규칙으로 고른다."""
    digits = "".join(ch for ch in item_id if ch.isdigit())
    return (digits[-2:] or "00").rjust(2, "0")


def write_private_shards(shards: dict[str, dict[str, str]]) -> None:
    """site/private/NN.json 을 새로 쓴다(지난번 조각은 지운다)."""
    folder = SITE_DIR / PRIVATE_DIR_NAME
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, items in shards.items():
        (folder / f"{name}.json").write_text(json.dumps(items, separators=(",", ":")), encoding="utf-8")


LOGIN_SOURCE = PROJECT_ROOT / "notes" / "board_login.json"
LOGIN_KEYS = ("v", "salt", "iter", "token")


ENV_PATH = PROJECT_ROOT / ".env"
LOGIN_ENV_KEY = "BOARD_PASSWORD"


def board_password() -> str:
    """보드 로그인 비밀번호(.env BOARD_PASSWORD, 알파가 직접 넣는다). 없으면 빈 글. 메모장 BOM·따옴표도 견딘다."""
    if not ENV_PATH.exists():
        return ""
    match = re.search(rf"^{LOGIN_ENV_KEY}=(.*)$", ENV_PATH.read_text(encoding="utf-8-sig"), re.M)
    return match.group(1).strip().strip('"').strip("'") if match else ""


def _login_matches(login: dict[str, Any], password: str, secret: str) -> bool:
    """저장된 잠긴 값이 지금 비밀번호·비밀 문구와 맞는지(맞으면 다시 안 잠가서 사이트 파일이 매번 안 바뀐다)."""
    from naver_land.site_vault import unwrap_login

    try:
        return unwrap_login(login, password) == secret
    except (KeyError, ValueError, TypeError):
        return False


def write_login() -> None:
    """비밀번호 로그인용 잠긴 값을 site/login.json 으로 싣는다(2026-12-02 알파).

    .env 에 BOARD_PASSWORD 가 있으면 그걸로 비밀 문구를 잠가 notes/board_login.json 에 두고 쓴다(비밀번호가 바뀌면 새로 잠금).
    둘 다 없으면 login.json 을 지운다 — 화면은 예전처럼 비밀 문구를 직접 받는다. 비밀번호 자체는 사이트에 없다.
    """
    from naver_land.site_vault import wrap_login

    target = SITE_DIR / "login.json"
    login = load_json(LOGIN_SOURCE)
    password, secret = board_password(), feedback_secret()
    if password and secret and not _login_matches(login, password, secret):
        try:
            login = wrap_login(secret, password)
            LOGIN_SOURCE.parent.mkdir(parents=True, exist_ok=True)
            LOGIN_SOURCE.write_text(json.dumps(login, ensure_ascii=False), encoding="utf-8")
            print("[알림] 보드 로그인 비밀번호를 새로 잠갔어(.env BOARD_PASSWORD)")
        except ValueError as error:
            print(f"[주의] 보드 로그인 비밀번호를 못 씀: {error} — 예전 값으로 둔다")
    if not all(login.get(key) for key in LOGIN_KEYS):
        target.unlink(missing_ok=True)
        return
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({key: login[key] for key in LOGIN_KEYS}, ensure_ascii=False), encoding="utf-8")


def feedback_secret() -> str:
    """피드백 시트 비밀 문구(.env FEEDBACK_SECRET). 없으면 빈 글 — 그러면 매물 주소를 아예 안 싣는다."""
    from funnel import _secret

    return _secret()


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


from naver_land.landuse import CACHE_PATH as LANDUSE_CACHE  # noqa: E402
from naver_land.landuse import pnu_of, weak_signals, zone_evidence  # noqa: E402
from naver_land.landuse import signals as landuse_signals  # noqa: E402


def early_list_for_site() -> Any:
    """발표 후보지·예정구역 목록(data/early). 목록이 없으면 None. 좌표는 카카오 캐시를 쓴다."""
    from naver_land.early_list import EarlyList
    from naver_land.kakao import KakaoGeocoder

    geocoder = KakaoGeocoder()
    early = EarlyList.load(geocoder)
    geocoder.save()
    return early if early.sites else None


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
        "firstPrice": to_number(row.get("처음가격")),
        "priceHistory": parse_price_history(row.get("가격이력", "")),
        "lastSeen": row.get("마지막확인", "") or str(row.get("수집시각", ""))[:10],
        "station": " · ".join(x for x in (row.get("가까운역", ""), f"{row.get('역거리m')}m" if row.get("역거리m") else "",
                                          f"역보다 {row.get('역보다높이m')}m" if row.get("역보다높이m") else "") if x),
        "accessNote": row.get("접근사유", ""),
        "rightsWarning": row.get("입주권확인", ""),
    }


DETAIL_FIELDS = {  # details.json(한글 칸) → 사이트 칸
    "상세판정": "status", "탈락사유": "drops", "확인할것": "checks", "지번": "jibun", "사용승인연도": "builtYear",
    "구조": "structure", "주용도": "purpose", "세대수": "households", "지상층수": "floors", "엘리베이터": "elevators",
    "주차대수": "parkingCount", "주차가능": "parking", "방": "rooms", "욕실": "baths", "역도보분": "subwayMin",
    "입주": "moveIn", "입주협의": "moveInTalk", "대지지분㎡": "landShareSqm", "설명": "description", "한줄특징": "headline",
    "받은날": "fetched", "중개사": "realtor", "중개사대표": "realtorCeo", "중개사주소": "realtorAddress",
    "중개사전화": "realtorPhone", "중개사등록번호": "realtorRegNo",
}


def map_source(item: dict[str, Any]) -> str:
    """공식 지도 '안'의 출처 이름."""
    if "정비예정" in str(item.get("zoneType", "")) or "국토부" in str(item.get("zoneType", "")):
        return "국토부 정비예정구역·정비구역 지도(브이월드)"
    if str(item.get("region", "")).startswith("서울"):
        # 서울시 공식 지도에 신속통합기획·모아타운 경계까지 있다 — 샘플에서 재개발닷컴과 29/29 일치
        return "서울시 공식 지도(신통·모아타운 포함)"
    return "공식 지도"


def apply_jaegebal(item: dict[str, Any], result: dict[str, Any] | None, landuse: list[str] | None = None) -> None:
    """최종 구역 판정 — 2026-12-01 알파 규칙: 공공 데이터(공식 지도·토지이용계획)나 재개발닷컴 중 하나라도 '안'이면 '안'.
    둘 다 없을 때만 '밖'. 재개발닷컴을 아직 못 봤으면 공식 지도 판정 그대로(확인 대기)."""
    restriction_only = bool(landuse) and not zone_evidence(landuse)
    landuse = zone_evidence(landuse)  # 제한 고시만으로는 '안'이라 하지 않는다(2026-12-02 알파)
    map_in = item.get("zone") == "안"
    verdict = (result or {}).get("판정")
    if verdict not in ("안", "밖"):
        if map_in:
            item["zoneSource"] = map_source(item)
        elif landuse:
            item.update({"zone": "안", "zoneStage": " · ".join(landuse)})
            item["zoneSource"] = "토지이용계획(브이월드 공식) — 재개발닷컴 미확인"
        elif restriction_only:
            item["zoneSource"] = "제한 고시만 있음(어느 사업인지 미확인) — 재개발닷컴·구청 확인 대기"
        else:
            item["zoneSource"] = "공식 지도(재개발닷컴 미확인)"
        return
    item["mapZone"] = item.get("zone", "")
    item["zoneSource"] = f"재개발닷컴 지번 확인({result.get('확인일', '')})"
    zone_id, address_id = result.get("구역번호"), result.get("주소번호")
    if address_id:
        item["jaegebalLink"] = (f"https://jaegebal.com/develops/{zone_id}/addresses/{address_id}" if zone_id
                                else f"https://jaegebal.com/addresses/{address_id}")
    if result["판정"] == "안":
        item.update({"zone": "안", "zoneName": result.get("구역명") or result.get("구역이름", ""),
                     "zoneType": result.get("유형", ""), "zoneStage": result.get("단계", "")})
        item["stageClass"], item["buyWarning"] = classify_stage(item["zoneType"], item["zoneStage"])
    elif map_in:  # 재개발닷컴엔 없지만 공식 지도가 '안' — 살린다
        item["zoneSource"] = f"{map_source(item)} — 재개발닷컴엔 없음({result.get('확인일', '')})"
    elif landuse:  # 재개발닷컴엔 없지만 토지이용계획에 재개발 지정 — 살린다
        item.update({"zone": "안", "zoneName": "", "zoneType": "", "zoneStage": " · ".join(landuse), "stageClass": "",
                     "buyWarning": ""})
        item["zoneSource"] = f"토지이용계획(브이월드 공식) — 재개발닷컴엔 없음({result.get('확인일', '')})"
    else:
        item.update({"zone": "밖", "zoneName": "", "zoneType": "", "zoneStage": "", "stageClass": "", "buyWarning": ""})


def villa_detail(details: dict[str, Any], article_no: str) -> dict[str, Any] | None:
    """매물 상세 분석 요약(없으면 None — 아직 상세를 못 받은 매물)."""
    entry = details.get(str(article_no))
    if not entry:
        return None
    return {site_key: entry.get(key) for key, site_key in DETAIL_FIELDS.items() if entry.get(key) not in (None, "", [])}


def appraisal_summary(case_key: str) -> dict[str, Any] | None:
    """data/auction/appraisal/{사건키}.json(Chatty 가 감정평가서 PDF 를 읽고 쓴 것) → 사이트용 요약."""
    if not case_key:
        return None
    entry = load_json(PROJECT_ROOT / "data" / "auction" / "appraisal" / f"{case_key.replace('#', '_')}.json")
    if not entry:
        return None
    return {"read": entry.get("읽은날", ""), "baseDate": entry.get("감정기준시점", ""), "value": entry.get("감정가", ""),
            "split": entry.get("토지건물", ""), "building": entry.get("건물상태", ""), "comparables": entry.get("비교사례", ""),
            "risks": entry.get("주의", []), "goods": entry.get("좋은점", []), "summary": entry.get("한줄평", ""),
            "hasMoney": bool(entry.get("자금"))}  # 자금(대출·현금) 숫자는 잠긴 조각으로만 — appraisal_money


def appraisal_money(case_key: str) -> list[str]:
    """감정 분석 JSON 의 '자금'(대출·현금 계획). 공개 data.json 에 넣지 않고 잠긴 조각 파일로만 싣는다(2026-12-04 알파 '다 넣어줘')."""
    if not case_key:
        return []
    entry = load_json(PROJECT_ROOT / "data" / "auction" / "appraisal" / f"{case_key.replace('#', '_')}.json")
    money = entry.get("자금", []) if entry else []
    return [str(line) for line in money] if isinstance(money, list) else [str(money)]


def read_lines(path: Path) -> list[str]:
    """한 줄에 하나씩 적힌 목록(BOM·빈 줄 무시). 없으면 빈 목록."""
    if not path.exists():
        return []
    return [line.strip().lstrip("﻿") for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_json(path: Path) -> dict[str, Any]:
    """JSON 파일을 읽는다. 없거나 깨졌으면 빈 사전. 윈도우에서 만든 파일의 BOM 도 받아 준다(2026-12-01 시험에서 조용히 빈 값)."""
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def parse_price_history(text: str) -> list[list[Any]]:
    """'2026-12-01:58000|2026-12-05:56000' → [["2026-12-01", 58000], ["2026-12-05", 56000]]."""
    history: list[list[Any]] = []
    for part in (text or "").split("|"):
        day, _, price = part.partition(":")
        if day and to_number(price) is not None:
            history.append([day, to_number(price)])
    return history


def gone_villa_items(state_path: Path, today: date, keep_days: int = GONE_KEEP_DAYS) -> list[dict[str, Any]]:
    """한 번이라도 후보였다가 최근 keep_days 안에 목록에서 사라진 매물(관심 탭에서 '내려감'으로 보여 준다)."""
    if not state_path.exists():
        return []
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items: list[dict[str, Any]] = []
    for key, entry in state.items():
        gone = str(entry.get("내려간날") or "")
        if not entry.get("후보") or not gone:
            continue
        try:
            if (today - date.fromisoformat(gone)).days > keep_days:
                continue
        except ValueError:
            continue
        items.append({
            "id": f"v:{key}",
            "kind": "villa",
            "gone": gone,
            "region": entry.get("지역", ""),
            "dong": entry.get("동", ""),
            "title": f"{entry.get('동', '')} {entry.get('건물명', '')}".strip(),
            "priceManwon": to_number(entry.get("가격")),
            "firstPrice": to_number(entry.get("처음가격")),
            "areaSqm": to_number(entry.get("전용㎡")),
            "firstSeen": entry.get("처음본날", ""),
            "lastSeen": entry.get("마지막본날", ""),
            "priceHistory": [[d, to_number(p)] for d, p in entry.get("가격이력", []) if to_number(p) is not None],
            "link": f"https://fin.land.naver.com/articles/{key}" if str(key).isdigit() else "",
        })
    return items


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
        "jibun": row.get("지번", ""),
        "jaegebalLink": safe_link(row.get("재개발닷컴링크", "")),
        # 경매는 재개발닷컴에서 지번으로 직접 본 결과라 '초기구역 같은 동'은 곧 '밖'이다(같은 동 초기구역은 early 칸에 따로 있다)
        "zone": "밖" if row.get("구역판정") == "초기구역 같은 동" else row.get("구역판정", ""),
        "zoneSource": row.get("구역근거") or ("재개발닷컴 지번 확인" if row.get("구역판정") in ("안", "밖", "초기구역 같은 동") else ""),
        "zoneWait": row.get("구역단계", "") if row.get("구역판정") == "재개발닷컴 확인" else "",
        "earlyNear": row.get("발표후보지", ""),
        "landUse": ({"signals": [] if row.get("토지이용계획") == "재개발 관련 지정 없음"
                                 else [s for s in row.get("토지이용계획", "").split(" · ") if s], "weak": []}
                    if row.get("토지이용계획") else None),
        "zoneName": row.get("구역명", ""),
        "zoneType": row.get("구역유형", ""),
        "zoneStage": row.get("구역단계", ""),
        "stageClass": row.get("단계구분", ""),
        "buyWarning": row.get("매수주의", ""),
    }


def fill_hidden_lots(villa: list[dict[str, Any]], lots: dict[str, str], addresses: dict[str, str]) -> None:
    """번지 숨긴 매물의 주소를 채운다(2026-12-03 알파: 로그인해도 주소 복사가 막힘).
    같은 집 다른 매물이 공개한 번지 → 그대로, 없으면 좌표로 찾은 번지 + ' (추정)'. 둘 다 잠긴 칸에만 들어간다."""
    from naver_land.lot_guess import GUESS_MARK, coord_lots, twin_lots

    region_of = {item["id"]: item.get("region", "") for item in villa}
    twins = twin_lots(villa, lots)
    for item_id, lot in twins.items():
        addresses[item_id] = full_address(region_of[item_id], lot)
    guessed = coord_lots(villa, skip=set(lots) | set(twins))
    for item_id, lot in guessed.items():
        addresses[item_id] = full_address(region_of[item_id], lot) + GUESS_MARK
    print(f"[번지] 공개 {len(lots)} · 같은 집 번지 {len(twins)} · 좌표 추정 {len(guessed)} · 못 채움 {len(villa) - len(lots) - len(twins) - len(guessed)}")


def apply_zone_flags(item: dict[str, Any]) -> None:
    """구역 메모·보존형 사업(2026-12-02 알파 기준 ②③④⑤) → outReason(보드 '빠진 것' 이유)·zoneWarnings(카드 경고)."""
    from naver_land.recommend_rules import zone_flags

    text = " ".join(str(item.get(key) or "") for key in ("region", "dong", "title", "zoneName", "zoneType", "zoneStage", "early"))
    out, warnings = zone_flags(text, item.get("zoneName", ""), item.get("zoneType", ""))
    if out:
        item["outReason"] = out
    if warnings:
        item["zoneWarnings"] = warnings


def assign_tiers(items: list[dict[str, Any]]) -> None:
    """매물마다 지역 군(1~4군)을 붙인다 — 보드 맨 위 군 버튼용(2026-12-02 알파).

    군 기준(구 목록·역 예외)은 notes/recommend_rules.json 에 있다. 파일이 없으면 군 없이 둔다(버튼이 숨는다).
    """
    from naver_land.recommend_rules import load_rules, region_tier

    try:
        rules = load_rules()
    except (FileNotFoundError, json.JSONDecodeError) as error:
        print(f"[알림] 군 기준을 못 읽음({error}) — 군 버튼 없이 만든다")
        return
    from naver_land.early_list import distance_m
    from naver_land.recommend import tier_station_points

    points = tier_station_points(rules)
    for item in items:
        lat, lng = item.get("lat"), item.get("lng")
        dists = {name: distance_m(lat, lng, *point) for name, point in points.items()} if lat and lng else {}
        item["tier"] = region_tier(item.get("region", ""), rules, dists)


def main() -> int:
    """site/ 를 만든다. web/ 화면 파일이 없으면 1."""
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    missing = [name for name in WEB_FILES if not (WEB_DIR / name).exists()]
    if missing:
        print(f"[실패] web/ 화면 파일 없음: {missing}")
        return 1
    details = load_json(VILLA_DETAILS)
    jaegebal = load_json(VILLA_JAEGEBAL)
    roadview_notes = load_json(PROJECT_ROOT / "data" / "roadview" / "notes.json")
    landuse = load_json(LANDUSE_CACHE)
    early = early_list_for_site()
    villa = []
    for row in read_csv(VILLA_CANDIDATES):
        item = villa_item(row)
        item["detail"] = villa_detail(details, row.get("매물번호", ""))
        entries = (landuse.get(pnu_of(details.get(str(row.get("매물번호", ""))))) or {}).get("지정")
        apply_jaegebal(item, jaegebal.get(str(row.get("매물번호", ""))), landuse_signals(entries) if entries else [])
        if early:
            item["earlyNear"] = early.signal(row.get("위도"), row.get("경도"))
        if entries is not None:  # 브이월드 토지이용계획: 재개발 관련 지정(공식) — 조회한 필지만
            item["landUse"] = {"signals": landuse_signals(entries), "weak": weak_signals(entries)}
        rv = roadview_notes.get(str(row.get("매물번호", "")))
        if rv:  # 사진은 올리지 않고 Chatty 한 줄 평·등급·촬영 연월만
            item["roadview"] = {k_site: rv.get(k) for k, k_site in (("등급", "grade"), ("평", "note"), ("촬영", "shot"), ("본날", "seen"))}
        villa.append(item)
    auction = []
    for row in read_csv(latest_auction_candidates()):
        item = auction_item(row)
        doc = load_json(doc_path(row.get("사건키", ""))) if row.get("사건키") else {}
        item["analysis"] = analyze(doc) if doc else None  # 법원 문서 분석(이름 없는 요약만)
        # 감정평가서 Chatty 분석(사람이 PDF 를 넣은 물건만) — 감정가 숫자 칸(appraisal)과 이름이 겹쳐 감정가가 지워지던 것(2026-12-04)
        item["appraisalDoc"] = appraisal_summary(row.get("사건키", ""))
        auction.append(item)
    # 가격 분석(2026-12-02 알파): 대지지분·전용 평당가, 같은 구역 매물 대지 평당가 중앙값과 비교
    zone_medians = zone_land_medians((item.get("zoneName", ""), item.get("priceManwon"), (item["detail"] or {}).get("landShareSqm"))
                                     for item in villa)
    for item in villa:
        item["value"] = price_value(item.get("priceManwon"), item.get("areaSqm"), (item["detail"] or {}).get("landShareSqm"),
                                zone_medians.get(item.get("zoneName", "")))
    mode = load_json(PROJECT_ROOT / "config" / "site.json").get("mode", "all")
    if mode == "sample":
        villa_ids = set(read_lines(PROJECT_ROOT / "data" / "sample" / "villa_ids.txt"))
        auction_keys = set(read_lines(PROJECT_ROOT / "data" / "sample" / "auction_keys.txt"))
        villa = [item for item in villa if item["id"].split(":", 1)[1] in villa_ids]
        auction = [item for item in auction if item["id"].split(":", 1)[1] in auction_keys]
    live_ids = {item["id"] for item in villa}
    gone = [g for g in gone_villa_items(VILLA_STATE, date.today()) if g["id"] not in live_ids]
    if mode == "sample":
        gone = [g for g in gone if g["id"].split(":", 1)[1] in villa_ids]
    assign_tiers([*villa, *auction, *gone])
    for item in [*villa, *auction, *gone]:
        apply_zone_flags(item)
    # 같은 집을 여러 중개사가 올린 매물을 묶는다(2026-12-09 알파). 지번을 잠그기 전에 해야 지번으로 비교할 수 있다.
    mark_duplicates(villa)
    # 매물 지번은 공개로 싣지 않는다 — '시트 연결'한 브라우저만 풀리게 잠근다(naver_land.site_vault, 경매 주소는 법원 공개라 그대로)
    secret = feedback_secret()
    sealer = Sealer(secret) if secret else None
    addresses = {}
    lots: dict[str, str] = {}
    shards: dict[str, dict[str, str]] = {}
    for item in villa:
        lot = (item["detail"] or {}).pop("jibun", "") if item["detail"] else ""
        if lot:
            lots[item["id"]] = lot
            addresses[item["id"]] = full_address(item.get("region", ""), lot)
        # 중개사 연락처·설명 글(이름·전화가 섞여 있다)은 잠가서 조각 파일로 — 상세를 열 때 그 조각만 받아 푼다(2026-12-02 알파)
        private = {key: item["detail"].pop(key) for key in PRIVATE_DETAIL_KEYS if item["detail"] and item["detail"].get(key)}
        if private and sealer:
            shards.setdefault(shard_of(item["id"]), {})[item["id"]] = sealer.seal(json.dumps(private, ensure_ascii=False))
        if item["detail"] and item["detail"].get("headline"):
            item["detail"]["headline"] = mask_contacts(item["detail"]["headline"])
        item["feature"] = mask_contacts(item.get("feature", ""))
    for item in auction:  # 경매 자금 계획(대출·현금)은 로그인한 브라우저만 — 상세를 열 때 조각에서 푼다
        money = appraisal_money(item.get("caseKey", "") or item["id"].split(":", 1)[-1])
        if money and sealer:
            shards.setdefault(shard_of(item["id"]), {})[item["id"]] = sealer.seal(json.dumps({"money": money}, ensure_ascii=False))
    fill_hidden_lots(villa, lots, addresses)
    write_private_shards(shards)
    write_login()
    data = {
        "vault": build_vault(addresses, secret, sealer),
        "privateShards": bool(shards),
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "today": date.today().isoformat(),
        "mode": mode,
        "villa": villa,
        "auction": auction,
        "gone": gone,
    }
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    for name in WEB_FILES:
        shutil.copyfile(WEB_DIR / name, SITE_DIR / name)
    # 브라우저·깃허브 캐시 때문에 '새 화면 + 옛 스타일'이 섞이지 않게 파일 내용 해시를 주소에 붙인다(2026-12-01 실제로 섞임)
    for page, assets in (("index.html", ("style.css", "vault.js", "app.js")), ("recommend.html", ("recommend.css", "vault.js", "recommend.js"))):
        html = (SITE_DIR / page).read_text(encoding="utf-8")
        for name in assets:
            digest = hashlib.md5((SITE_DIR / name).read_bytes()).hexdigest()[:8]
            html = html.replace(f'"{name}"', f'"{name}?v={digest}"')
        (SITE_DIR / page).write_text(html, encoding="utf-8")
    # 추천 게시판(2026-12-02 알파): 날짜별 추천 글 — 예산 숫자·지번은 recommend_post 가 이미 뺐고, 여기서 한 번 더 검사한다
    from naver_land.recommend_post import site_posts

    post_addresses: dict[str, str] = {}
    posts = site_posts(addresses=post_addresses)
    for item_id, text in addresses.items():  # 게시판 카드도 번지 숨긴 매물은 같은 집 번지·좌표 추정 번지로 채운다
        if item_id in post_addresses and not post_addresses[item_id]:
            post_addresses[item_id] = text
    (SITE_DIR / "recommend.json").write_text(json.dumps({"updated": data["updated"], "posts": posts,
                                                         "vault": build_vault(post_addresses, secret, sealer)},
                                                        ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (SITE_DIR / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (SITE_DIR / ".nojekyll").write_text("", encoding="utf-8")
    analyzed = sum(1 for item in villa if item["detail"])
    print(f"[사이트] {SITE_DIR} — 표시 범위 {mode}, 매매 {len(villa)}건(상세 분석 {analyzed}건), 경매 {len(auction)}건, "
          f"최근 내려간 매매 {len(gone)}건, 추천 글 {len(posts)}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
