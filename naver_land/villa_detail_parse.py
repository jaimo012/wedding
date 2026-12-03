"""네이버 매물 상세(/api/articles/{번호}) 응답 → 상세 분석 요약. 네트워크 없음(테스트 대상).

상세 판정 규칙(실거주 + 생애최초 대출 기준, 2026-12-01 알파 조건):
- 탈락: 대출이 막히는 매물(위반건축물·근생·'대출 불가' 언급), 2028년 이후 입주, 세입자 안고 사는 매물(입주일이 2028년 이후이거나 '세안고' 류 표현).
- 확인: 엘리베이터 없는 4층 이상, 언덕·오르막 언급, 반지하 언급, 세입자 관련 표현(날짜 불명), 2027년 입주(일정 맞는지), 연식 정보 없음.
- 나머지: 통과.
판정은 1차 자동 판정이다. 최종 판단은 알파·유진이 상세 패널에서 '내 판단'으로 남긴다.
"""
from __future__ import annotations

import re
from typing import Any

STATUS_DROP = "탈락"
STATUS_CHECK = "확인"
STATUS_PASS = "통과"

# 대출 막힘은 단어가 아니라 '표현'으로 찾는다(2026-12-01 첫 1,200건 오탐: '대출 불가 시 계약금 반환' 홍보 문구 122건,
# '위반건축물 : 비해당', '편의점·마트 등 근린생활시설', '등기부·위반건축물 서류 확인' 같은 문장).
LOAN_BLOCK_PATTERNS = (
    (re.compile(r"(?<!비)위반\s?건축물?\s*(여부)?\s*[:：]?\s*(해당(?!\s*없)|있음|표기|등재|O\b)"), "위반건축물"),
    (re.compile(r"위반\s?건축물?\s?(로|으로|이라|입니다|이며|이고|이어서|표기|등재)"), "위반건축물"),
    (re.compile(r"(?<!비)대출[은이]?\s?(불가|안\s?됨|안\s?돼|안\s?나|제한)(?!\s?(시|능을|할|일|하면|되면|이면|경우|여부))"), "대출 불가 언급"),
    (re.compile(r"근생\s?(빌라|건물|주택|인데|이지만|형|용도|시설\s?주택)|용도\s*[은는이가:：]?\s*(제?\s?\d\s?종\s?)?근린생활"), "근생(주택 아님)"),
)
TENANT_LOCK_WORDS = ("세안고", "세 안고", "전세안고", "전세 안고", "월세안고", "월세 안고", "임대중", "임대 중", "세입자 거주중",
                     "세입자 거주 중", "전세 끼고", "전세끼고")
# '갭투자' 는 중개사 홍보 문구(…갭투자 상담)에도 흔해서 탈락이 아니라 확인으로 둔다(2026-12-01 오탐 4건).
TENANT_HINT_WORDS = ("세입자", "임차인", "승계", "전세 만기", "만기", "갭투자", "갭 투자")
# 바로 뒤에 이런 말이 오면 부정('위반건축물 아님', '근생 아님')으로 보고 세지 않는다.
NEGATION_AFTER = re.compile(r"^.{0,6}?(아님|아닙니다|아니고|아니며|없음|없습니다|없고|없는|무관|해당\s?없|x\b|X\b|해결|해소|양성화)")
HILL_WORDS = ("오르막", "언덕", "경사")
SEMI_BASEMENT_WORDS = ("반지하",)
# 임대차 만기·입주 연도: '27년 8월 만료', '2028.10.23 만기', '만기2028년11월', '28년 2월 입주가능'
EXPIRY = re.compile(r"(?:(20)?(\d{2})\s*[년.\-/]\s*\d{1,2}\s*(?:[.\-/]\s*\d{1,2})?\s*월?\s*(?:중순|초|말|하순|상순)?\s*(?:만기|만료|입주|이후))"
                    r"|(?:(?:만기|만료)\s*[:：]?\s*(20)?(\d{2})\s*[년.\-/])")
MOVE_IN_TALK = ("입주협의", "입주 협의", "세만기입주", "만기 입주", "만기입주", "명도 협의", "명도협의")
NOT_HOUSING_PURPOSE = re.compile(r"근린생활|업무시설|숙박|판매")
PHONE = re.compile(r"(?:\+?82[-.\s]?)?0\d{1,2}[-.\s)]{0,2}\d{3,4}[-.\s]?\d{4}")  # '031) 422-0083'(괄호+띄어쓰기)도 가린다(2026-12-03)
YEAR = re.compile(r"(20\d{2})\s*년")
MOVE_IN_YEAR_LIMIT = 2027  # 입주는 2027년 안(알파 조건)
NO_ELEVATOR_FLOOR = 4


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _int(value: Any) -> int | None:
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return number


def jibun_from_pnu(pnu: str, dong_name: str) -> str:
    """필지고유번호(19자리) → '봉천동 1533-25'. 형식이 다르면 빈 문자열.

    19자리 = 법정동코드 10 + 산 여부 1(1 일반, 2 산) + 본번 4 + 부번 4.
    """
    pnu = _text(pnu)
    if not re.fullmatch(r"\d{19}", pnu) or not dong_name:
        return ""
    mountain = "산 " if pnu[10] == "2" else ""
    main, sub = int(pnu[11:15]), int(pnu[15:19])
    if main == 0:
        return ""
    return f"{dong_name} {mountain}{main}" + (f"-{sub}" if sub else "")


def mask_phone(text: str) -> str:
    """설명 속 전화번호를 지운다(공개 사이트에 싣기 전)."""
    return PHONE.sub("(전화번호 생략)", text or "")


def built_year(detail: dict[str, Any]) -> int | None:
    """사용승인 연도. 건축물대장 → 시설 정보 순으로 찾는다."""
    register = detail.get("articleBuildingRegister") or {}
    facility = detail.get("articleFacility") or {}
    for value in (register.get("useAprDay"), facility.get("buildingUseAprvYmd")):
        match = re.match(r"(19|20)\d{2}", _text(value))
        if match:
            return int(match.group(0))
    return None


def found_words(text: str, words: tuple[str, ...]) -> list[str]:
    """text 에 나온 단어 중 바로 뒤가 부정 표현이 아닌 것만 돌려준다."""
    hits: list[str] = []
    for word in words:
        start = 0
        while (index := text.find(word, start)) >= 0:
            if not NEGATION_AFTER.match(text[index + len(word): index + len(word) + 12]):
                hits.append(word)
                break
            start = index + len(word)
    return hits


def lease_end_year(text: str) -> int | None:
    """설명에 나온 임대차 만기·입주 연도 중 가장 늦은 해. 없으면 None."""
    years = []
    for match in EXPIRY.finditer(text or ""):
        two = match.group(2) or match.group(4)
        if two:
            year = 2000 + int(two)
            if 2024 <= year <= 2040:
                years.append(year)
    return max(years) if years else None


def move_in_year(type_name: str, possible_ymd: str) -> int | None:
    """입주 가능 연도. '즉시입주'·'NOW' 는 None(바로 가능)."""
    if "즉시" in _text(type_name):
        return None
    ymd = _text(possible_ymd)
    if re.fullmatch(r"\d{8}", ymd):
        return int(ymd[:4])
    match = YEAR.search(_text(type_name))
    return int(match.group(1)) if match else None


RAW_KEEP = {  # 다시 판정(규칙을 바꾼 뒤)할 때 쓰려고 남기는 원본 칸 — 중개사 정보·사진은 빼고 남긴다
    "articleDetail": ("pnu", "exposureAddress", "walkingTimeToNearSubway", "roomCount", "bathroomCount", "moveInTypeName",
                      "moveInPossibleYmd", "moveInDiscussionPossibleYN", "parkingPossibleYN", "lawUsage", "buildingTypeName",
                      "articleFeatureDescription", "detailDescription", "tagList"),
    "articleBuildingRegister": ("useAprDay", "strctCdNm", "mainPurpsCdNm", "hhldCnt", "grndFlrCnt", "totalElvtCnt",
                                "totalParkingCnt", "vlRat", "bcRat"),
    "articleFacility": ("buildingUseAprvYmd", "directionTypeName", "heatMethodTypeName"),
    "articleFloor": ("totalFloorCount", "correspondingFloorCount", "undergroundFloorCount"),
    "articleSpace": ("groundShareSpace", "exclusiveSpace", "supplySpace"),
    # 중개사: 네이버에 공개된 사업자 정보만. 전화는 네이버가 '노출'로 둔 번호만 쓴다(summarize_detail).
    "articleRealtor": ("realtorName", "representativeName", "address", "representativeTelNo", "cellPhoneNo",
                       "isRepresentativeTelExposure", "isCellPhoneExposure", "establishRegistrationNo", "dealCount"),
}


def realtor_info(detail: dict[str, Any]) -> dict[str, Any]:
    """중개사무소 이름·대표·주소·전화. 네이버가 노출하지 않은 번호는 빼고, 등록번호는 그대로."""
    realtor = detail.get("articleRealtor") or {}
    phones = []
    if realtor.get("isRepresentativeTelExposure") is not False and _text(realtor.get("representativeTelNo")):
        phones.append(_text(realtor.get("representativeTelNo")))
    if realtor.get("isCellPhoneExposure") and _text(realtor.get("cellPhoneNo")):
        phones.append(_text(realtor.get("cellPhoneNo")))
    return {
        "중개사": _text(realtor.get("realtorName")),
        "중개사대표": _text(realtor.get("representativeName")),
        "중개사주소": _text(realtor.get("address")),
        "중개사전화": " / ".join(dict.fromkeys(phones)),
        "중개사등록번호": _text(realtor.get("establishRegistrationNo")),
        "중개사매매매물수": _int(realtor.get("dealCount")),
    }


def slim_raw(detail: dict[str, Any]) -> dict[str, Any]:
    """상세 응답에서 다시 판정에 필요한 칸만 남긴다."""
    return {section: {key: (detail.get(section) or {}).get(key) for key in keys} for section, keys in RAW_KEEP.items()}


def summarize_detail(detail: dict[str, Any], dong_name: str = "", floor_no: int | None = None) -> dict[str, Any]:
    """상세 응답을 요약하고 상세 판정을 붙인다."""
    article = detail.get("articleDetail") or {}
    register = detail.get("articleBuildingRegister") or {}
    floor = detail.get("articleFloor") or {}
    space = detail.get("articleSpace") or {}
    description = " ".join(_text(article.get(key)) for key in ("articleFeatureDescription", "detailDescription"))
    words = description.replace("\n", " ")

    elevators = _int(register.get("totalElvtCnt"))
    current_floor = floor_no if floor_no is not None else _int(floor.get("correspondingFloorCount"))
    move_type = _text(article.get("moveInTypeName"))
    move_year = move_in_year(move_type, article.get("moveInPossibleYmd"))
    purpose = _text(register.get("mainPurpsCdNm")) or _text(article.get("lawUsage"))
    year = built_year(detail)
    exposure = _text(article.get("exposureAddress"))
    jibun = jibun_from_pnu(article.get("pnu"), dong_name)
    if not jibun and re.search(r"\d", exposure.split(" ")[-1] if exposure else ""):
        jibun = " ".join(exposure.split(" ")[-2:])

    drops: list[str] = []
    checks: list[str] = []
    loan_hits = list(dict.fromkeys(label for pattern, label in LOAN_BLOCK_PATTERNS if pattern.search(words)))
    if loan_hits:
        drops.append(f"대출 막힘({', '.join(loan_hits)})")
    if NOT_HOUSING_PURPOSE.search(purpose):  # 근생뿐 아니라 업무시설(오피스텔)·숙박·판매도(2026-12-03 하남 신장동 오피스텔이 '통과'로 보였다)
        drops.append(f"건축물 용도 {purpose} — 주택 아님(주담대 불가)")
    if move_year and move_year > MOVE_IN_YEAR_LIMIT:
        drops.append(f"입주 {move_type or move_year} — 2027년 안 입주 불가")
    tenant_lock = found_words(words, TENANT_LOCK_WORDS)
    lease_end = lease_end_year(words)
    if tenant_lock:
        # 만기가 2027년 안이거나 '입주 협의'가 있으면 일정만 맞으면 들어갈 수 있다 → 확인. 아니면 탈락.
        if lease_end and lease_end <= MOVE_IN_YEAR_LIMIT:
            checks.append(f"세입자 있음 — {lease_end}년 만기, 입주 일정 확인({', '.join(tenant_lock[:2])})")
        elif lease_end is None and found_words(words, MOVE_IN_TALK):
            checks.append(f"세입자 있음 — 입주 협의 가능하다고 함, 만기 확인({', '.join(tenant_lock[:2])})")
        else:
            when = f", {lease_end}년 만기" if lease_end else ""
            drops.append(f"세입자 안고 사는 매물({', '.join(tenant_lock[:2])}{when})")
    if move_year == MOVE_IN_YEAR_LIMIT:
        checks.append(f"입주 {move_type} — 계약·전입 일정 맞는지")
    tenant_hint = found_words(words, TENANT_HINT_WORDS)
    if tenant_hint and not tenant_lock:
        checks.append(f"세입자 관련 언급({', '.join(tenant_hint[:2])}) — 입주 시점 확인")
    if elevators == 0 and current_floor is not None and current_floor >= NO_ELEVATOR_FLOOR:
        checks.append(f"엘리베이터 없음 · {current_floor}층")
    hill = found_words(words, HILL_WORDS)
    if hill:
        checks.append(f"언덕·경사 언급({', '.join(hill)}) — 로드뷰로 확인")
    if found_words(words, SEMI_BASEMENT_WORDS):
        checks.append("반지하 언급")

    status = STATUS_DROP if drops else STATUS_CHECK if checks else STATUS_PASS
    return {
        "상세판정": status,
        "탈락사유": drops,
        "확인할것": checks,
        "지번": jibun,
        "사용승인연도": year,
        "구조": _text(register.get("strctCdNm")),
        "주용도": purpose,
        "세대수": _int(register.get("hhldCnt")),
        "지상층수": _int(register.get("grndFlrCnt")) or _int(floor.get("totalFloorCount")),
        "엘리베이터": elevators,
        "주차대수": _int(register.get("totalParkingCnt")),
        "주차가능": _text(article.get("parkingPossibleYN")),
        "방": _int(article.get("roomCount")),
        "욕실": _int(article.get("bathroomCount")),
        "역도보분": _int(article.get("walkingTimeToNearSubway")),
        "입주": move_type,
        "입주협의": _text(article.get("moveInDiscussionPossibleYN")),
        "대지지분㎡": _float(space.get("groundShareSpace")) or None,
        "설명": mask_phone(_text(article.get("detailDescription")))[:400],
        "한줄특징": mask_phone(_text(article.get("articleFeatureDescription")))[:120],
        **realtor_info(detail),
    }
