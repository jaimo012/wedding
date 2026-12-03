"""매물 입주 가능 시점 — 세입자가 있으면 언제 들어갈 수 있는지 본다(2026-12-02 알파 요청).

네이버 '입주' 칸은 믿기 어렵다: 세입자가 사는데도 '즉시입주'로 적힌 매물이 많다(상세 2,784건 중 설명에
세입자·만기 언급 320건). 그래서 설명 글에서 세입자 언급과 만기 날짜를 뽑아 입주 칸보다 우선한다.

판정(일정은 notes/recommend_rules.json — 개인 일정이라 공개 저장소에 안 올린다):
  - 일정 안: 입주 가능 시점이 '입주 마감' 이전
  - 일정 밖: 입주 가능 시점이 '입주 마감' 이후 → 추천에서 뺀다
  - 확인 필요: 세입자는 있는데 만기를 못 찾음
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

# '전세가격 2억'·'전세가 2억'·'전세금 2억'도 세입자(2026-12-03 구리 수택 2659652967 을 '없음'으로 봤다)
TENANT_WORDS = re.compile(r"세입자|임차인|임차|임대중|임대 중|전세\s*(?:가격|금|가)?\s*[:：]?\s*\d|보증금|안고|끼고|승계|거주\s*중|거주중|만기")
# 매도인이 전세로 남는 조건·주인이 사는 집 — 지금 세입자가 아니다
OWNER_RENT_BACK = re.compile(r"(현\s*)?(소유자|주인|집주인|매도인)\s*(가\s*)?(직접\s*)?(전세|거주)")
VACANT_WORDS = re.compile(r"공실|비어\s*있|빈\s*집")
# 등록임대사업자 지위를 넘겨받는 조건 — 의무임대 기간 동안 들어가 살 수 없다('등록 후 매매 가능'처럼 선택이면 아님)
RENTAL_BUSINESS = re.compile(r"임대\s*사업자[^.\n]{0,8}(승계|인수)")
EXPIRY_WORDS = re.compile(r"만기|만료|계약\s*기간|입주\s*가능|입주")  # 날짜를 고를 때 가까운 쪽을 고르는 기준 낱말
WINDOW = 40  # 만기 낱말 앞뒤 몇 글자 안에서 날짜를 찾는다
# 날짜 모양(면적 '26.5평'·가격을 날짜로 읽지 않게 엄격하게):
#   2027년 5월 · 27년 5월 · 2027.04.05 · 2027-04 · 27.09.15(일까지 있어야) · 271230(만기 바로 옆 6자리)
YEAR_MONTH = re.compile(
    r"(?<!\d)(?:20(2[6-9]|3[0-2])\s*[년.\-/]\s*(\d{1,2})(?!\d)"
    r"|(2[6-9]|3[0-2])\s*년\s*(\d{1,2})\s*월"
    r"|(2[6-9]|3[0-2])[.\-/](\d{1,2})[.\-/]\d{1,2}(?!\d)"
    r"|(2[6-9]|3[0-2])(0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d))")
YEARS_LEFT = re.compile(r"만기[^.\n]{0,6}?(\d)\s*년\s*(?:가량|정도|쯤)?\s*남")
FIELD_DATE = re.compile(r"(20\d{2})년\s*(\d{1,2})월\s*(초순|중순|하순)?")
PART_DAY = {"초순": 5, "중순": 15, "하순": 25, None: 1}
# 중개사 광고 정형 문구 '입주가능일 :20270415' — 네이버 입주 칸이 '즉시입주'여도 이 날짜가 맞는 경우가 있다(2026-12-03 하남 신장동)
AD_MOVE_IN = re.compile(r"입주\s*가능\s*일\s*[:：]?\s*(20\d{2})[.\-/]?(\d{2})[.\-/]?(\d{2})")


def _parse(match: re.Match[str]) -> date | None:
    groups = match.groups()
    for year_index in (0, 2, 4, 6):
        if groups[year_index]:
            month = int(groups[year_index + 1])
            return date(2000 + int(groups[year_index]), month, 1) if 1 <= month <= 12 else None
    return None


def expiry_date(text: str, today: date) -> tuple[date | None, str]:
    """만기·입주 낱말에 가장 가까운 날짜와 그 근처 글(근거). '만기 1년가량 남음'은 오늘+1년. 없으면 (None, '')."""
    best: tuple[int, date, int] | None = None
    for word in EXPIRY_WORDS.finditer(text):
        start = max(0, word.start() - WINDOW)
        for match in YEAR_MONTH.finditer(text[start: word.end() + WINDOW]):
            when = _parse(match)
            if not when:
                continue
            gap = abs(start + match.start() - word.start())
            if best is None or gap < best[0]:
                best = (gap, when, word.start())
    if best:
        return best[1], _snippet(text, best[2])
    left = YEARS_LEFT.search(text)
    if left:
        return date(today.year + int(left.group(1)), today.month, 1), _snippet(text, left.start()) + " (오늘 기준 추정)"
    return None, ""


def _snippet(text: str, at: int) -> str:
    line = text[max(0, at - 25): at + 35].replace("\r", " ").replace("\n", " ").strip()
    return re.sub(r"\d{3,4}[-\s]?\d{3,4}[-\s]?\d{4}", "[번호]", re.sub(r"\s+", " ", line))[:60]


def field_date(value: str) -> date | None:
    """네이버 입주 칸 '2027년 03월 중순' → 2027-03-15. '즉시입주'·빈칸은 None."""
    match = FIELD_DATE.search(str(value or ""))
    if not match:
        return None
    return date(int(match.group(1)), int(match.group(2)), PART_DAY[match.group(3)])


def tenant_snippet(text: str) -> str:
    """근거로 보여 줄 세입자 언급 한 줄(최대 60자). 전화번호처럼 긴 숫자열은 가린다."""
    match = TENANT_WORDS.search(text)
    if not match:
        return ""
    line = text[max(0, match.start() - 20): match.end() + 40].replace("\r", " ").replace("\n", " ").strip()
    return re.sub(r"\d{3,4}[-\s]?\d{3,4}[-\s]?\d{4}", "[번호]", line)[:60]


def move_in(detail: dict[str, Any] | None, deadline: date, today: date | None = None) -> dict[str, str]:
    """입주 가능 시점과 일정 판정. 반환: 세입자(있음·없음·모름), 입주가능(YYYY-MM 또는 '즉시'), 판정, 근거.
    세입자 만기가 이미 지났으면(묵시적 갱신·연장 가능성) '확인 필요'."""
    detail = detail or {}
    today = today or date.today()
    # 한 줄 특징('28년3월입주가능')도 같이 본다(2026-12-03 구리 수택 2659928481 을 '만기 모름'으로 봤다)
    text = " ".join(x for x in (str(detail.get("한줄특징") or ""), str(detail.get("설명") or "")) if x)
    field = str(detail.get("입주") or "")
    tenant_text = OWNER_RENT_BACK.sub("", text)
    has_tenant = bool(TENANT_WORDS.search(tenant_text)) and not VACANT_WORDS.search(text)
    if RENTAL_BUSINESS.search(text):
        return {"세입자": "있음", "입주가능": "의무임대 끝날 때까지 불가", "입주판정": "일정 밖",
                "입주근거": _snippet(text, RENTAL_BUSINESS.search(text).start()) + " — 임대사업자 승계면 실거주 못 함(추정)"}
    expiry, expiry_text = expiry_date(tenant_text, today) if has_tenant else (None, "")
    listed = field_date(field)
    ad = AD_MOVE_IN.search(text)
    ad_date = date(int(ad.group(1)), int(ad.group(2)), 1) if ad and 1 <= int(ad.group(2)) <= 12 else None
    if ad_date and ad_date <= date(today.year, today.month, 1):
        ad_date = None  # 이미 지난 날짜면 '즉시'와 같은 뜻
    when = expiry or ad_date or listed
    if has_tenant and not when:
        return {"세입자": "있음", "입주가능": "만기 모름", "입주판정": "확인 필요",
                "입주근거": tenant_snippet(tenant_text) or "설명에 세입자 언급"}
    if not when:
        return {"세입자": "없음(추정)" if field.startswith("즉시") else "모름", "입주가능": "즉시" if field.startswith("즉시") else "모름",
                "입주판정": "일정 안" if field.startswith("즉시") else "확인 필요", "입주근거": field or "입주 칸 비어 있음"}
    if expiry and expiry < date(today.year, today.month, 1):
        return {"세입자": "있음", "입주가능": f"만기 {expiry.year}-{expiry.month:02d} 지남", "입주판정": "확인 필요",
                "입주근거": expiry_text + " — 연장·묵시적 갱신 여부 확인"}
    verdict = "일정 안" if when <= deadline else "일정 밖"
    source = expiry_text if expiry else (f"설명의 '{ad.group(0).strip()}'(입주 칸은 '{field}')" if ad_date and when == ad_date else f"입주 칸 '{field}'")
    return {"세입자": "있음" if has_tenant else "모름", "입주가능": f"{when.year}-{when.month:02d}",
            "입주판정": verdict, "입주근거": source}
