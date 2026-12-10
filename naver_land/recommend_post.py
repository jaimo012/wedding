"""추천 게시판 글 — 추천 카드를 공개해도 되는 자료로 바꿔 날짜별 글로 쌓는다(2026-12-02 알파 요청).

글 파일: data/recommend/YYYY-MM-DD.json (data/ 는 공개 저장소에 안 올라간다). 사이트는 publish_site.py 가
site_posts() 로 모든 글을 모아 site/recommend.json 으로 낸다 — 사이트는 공개라서 아래는 절대 안 싣는다:
  예산·대출·남는 현금 숫자(→ '예산 여유/빠듯'만), 매물 지번, 전화번호, 중개사 이름.
Chatty 가 쓰는 칸(결론·한 줄·조사 메모·공지)은 fill 명령으로 넣는다. 넣을 때 public_problems 로 검사한다.
실행: .venv\\Scripts\\python.exe -m naver_land.recommend_post fill --date 2026-12-02 --notice "…"
      .venv\\Scripts\\python.exe -m naver_land.recommend_post fill --date 2026-12-02 --card 2662172238 --verdict 추천 --line "…" --memo "…"
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

from naver_land.recommend_card import checks

PROJECT_ROOT = Path(__file__).resolve().parent.parent
POSTS_DIR = PROJECT_ROOT / "data" / "recommend"
VERDICTS = ("추천", "조건부", "보류", "확인 필요")
TIGHT_CASH_MANWON = 10000  # 남는 현금이 이보다 적으면 '빠듯'(숫자는 공개하지 않는다)
PHONE = re.compile(r"\d{2,4}[-\s.]?\d{3,4}[-\s.]\d{4}")
MONEY_PRIVATE = re.compile(r"자기자본|연소득|소득|DSR|대출\s*한도|대출\s*\d|남는\s*현금|필요\s*현금|현금\s*여유")
ROADVIEW_URL = "https://map.kakao.com/link/roadview/{lat},{lng}"

log = logging.getLogger("recommend_post")


def public_problems(text: str, private_lots: list[str]) -> list[str]:
    """공개 글에 들어가면 안 되는 것(지번·전화·예산). 빈 목록이면 통과."""
    problems = []
    if PHONE.search(text):
        problems.append("전화번호")
    found = MONEY_PRIVATE.search(text)
    if found:
        problems.append(f"예산·대출 표현('{found.group(0)}')")
    problems += [f"매물 지번('{lot}')" for lot in private_lots if lot and lot in text]
    return problems


def _clean(text: str) -> str:
    """공개 글의 전화번호 가리기 — 𝟬𝟭𝟬 같은 꾸민 숫자도 보통 숫자로 바꿔서 잡는다."""
    return PHONE.sub("[번호]", unicodedata.normalize("NFKC", str(text or "")))


def card_to_public(card: dict[str, Any], rank: int) -> dict[str, Any]:
    """추천 카드(naver_land.recommend.build_card) → 공개 글 카드. 예산 숫자·지번·중개사는 뺀다."""
    row, detail, zone, move, money = card["row"], card["detail"], card["구역"], card["입주"], card["돈"]
    no = str(row.get("매물번호") or "")

    def item_text(text: str) -> bool:
        return not MONEY_PRIVATE.search(text)

    return {
        "id": f"v:{no}", "no": no, "rank": rank, "tier": card.get("군"), "score": card["점수"],
        "title": f"{str(row.get('지역', '')).split(' ')[-1]} {row.get('동', '')}", "region": row.get("지역", ""),
        "price": card["가격"], "link": row.get("링크", ""),
        "roadview": ROADVIEW_URL.format(lat=row.get("위도"), lng=row.get("경도")) if row.get("위도") else "",
        "home": {"area": row.get("전용㎡"), "rooms": detail.get("방"), "baths": detail.get("욕실"), "dir": row.get("방향"),
                 "floor": row.get("층"), "elevator": detail.get("엘리베이터")},
        "building": {"year": card["연식"], "structure": detail.get("구조"), "households": detail.get("세대수"),
                     "parking": detail.get("주차가능"), "share": detail.get("대지지분㎡")},
        "place": {"station": row.get("가까운역"), "dist": row.get("역거리m"), "climb": row.get("역보다높이m"),
                  "access": row.get("접근판정"), "accessNote": row.get("접근사유", "")},
        "zone": {"name": zone["이름"], "type": zone["유형"], "stage": zone["단계"], "basis": zone["근거"]},
        "sale": {"verdict": card["매수제한"], "reasons": card["매수제한사유"]},
        "moveIn": {"tenant": move["세입자"], "when": move["입주가능"], "verdict": move["입주판정"], "basis": _clean(move["입주근거"])},
        "budget": "빠듯" if money["남는현금"] < TIGHT_CASH_MANWON else "여유",
        "pros": [_clean(t) for p, t in card["점수항목"] if p > 0 and item_text(t)],
        "cons": [_clean(t) for p, t in card["점수항목"] if p <= 0 and item_text(t)],
        "checks": [_clean(t) for t in checks(card)],
        "sameZone": [{"id": f"v:{o['row'].get('매물번호')}", "link": o["row"].get("링크", ""), "price": o["가격"],
                      "area": o["row"].get("전용㎡"), "floor": o["row"].get("층"), "when": o["입주"]["입주가능"],
                      "landPer": (o.get("가격분석") or {}).get("land"), "_lot": (o["detail"] or {}).get("지번") or ""}
                     for o in card.get("같은구역", [])[:5]],
        "value": card.get("가격분석") or {},
        "cautions": card.get("경고", []),
        "verdict": "", "line": "", "memo": "",
        "_lot": detail.get("지번") or "",  # 검사용 — 사이트로 낼 때 지운다
    }


def post_path(day: str) -> Path:
    return POSTS_DIR / f"{day}.json"


def load_post(day: str) -> dict[str, Any] | None:
    path = post_path(day)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except (OSError, json.JSONDecodeError) as error:
        log.warning("글 파일을 못 읽음 %s: %s", path.name, error)
        return None


def next_post_id(today: date) -> str:
    """같은 날 새 글 ID — 첫 글은 날짜(2026-12-02), 그다음은 2026-12-02-2, -3 …"""
    day = today.isoformat()
    if not post_path(day).exists():
        return day
    number = 2
    while post_path(f"{day}-{number}").exists():
        number += 1
    return f"{day}-{number}"


def save_post(cards: list[dict[str, Any]], counts: dict[str, int], today: date, tier_names: dict[int, str],
              post_id: str | None = None, title: str | None = None,
              extra: list[dict[str, Any]] | None = None) -> Path:
    """글을 쓴다(post_id 없으면 그날 날짜). 같은 글을 다시 돌리면 Chatty 가 채운 칸(결론·한 줄·메모·공지)은
    같은 매물에 한해 그대로 둔다. extra = 이미 공개용인 카드(경매 — naver_land.recommend_auction)."""
    day = post_id or today.isoformat()
    previous = load_post(day) or {}
    filled = {c["id"]: c for c in previous.get("cards", [])}
    public = [card_to_public(card, rank) for rank, card in enumerate(cards, start=1)]
    public = sorted(public + list(extra or []), key=lambda c: c.get("tier") or 99)  # 군 순서 유지(같은 군은 매매 → 경매)
    for rank, card in enumerate(public, start=1):
        card["rank"] = rank
    for card in public:
        old = filled.get(card["id"]) or {}
        card.update({k: old.get(k, "") for k in ("verdict", "line", "memo")})
        card["answers"] = old.get("answers", [])
    post = {"id": day, "date": today.isoformat(), "title": title or previous.get("title") or f"{day} 매물 추천",
            "notice": previous.get("notice", ""),
            "tiers": {str(k): v for k, v in tier_names.items()}, "counts": dict(counts), "cards": public}
    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    path = post_path(day)
    path.write_text(json.dumps(post, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def fill(day: str, notice: str | None = None, no: str | None = None, verdict: str | None = None,
         line: str | None = None, memo: str | None = None, answer: str | None = None,
         ask: str | None = None) -> list[str]:
    """Chatty 칸 채우기. answer 는 알파 질문·피드백에 대한 답(쌓인다). ask 를 주면 그 답이 어떤 질문에 대한 것인지
    같이 남긴다 — 대화에서 이 매물을 두고 나눈 논의도 카드에 계속 쌓는다(2026-12-02 알파). 공개 검사에 걸리면 저장 안 함."""
    post = load_post(day)
    if post is None:
        return [f"{day} 글이 없음 — 먼저 naver_land.recommend 를 돌려"]
    lots = [c.get("_lot", "") for c in post["cards"]]
    texts = [t for t in (notice, line, memo, answer, ask) if t]
    problems = [p for text in texts for p in public_problems(text, lots)]
    if verdict and verdict not in VERDICTS:
        problems.append(f"결론은 {VERDICTS} 중 하나")
    if problems:
        return problems
    if notice is not None:
        post["notice"] = notice
    if no:
        card = next((c for c in post["cards"] if c["no"] == str(no)), None)
        if card is None:
            return [f"{day} 글에 매물 {no} 없음"]
        for key, value in (("verdict", verdict), ("line", line), ("memo", memo)):
            if value is not None:
                card[key] = value
        if answer:
            entry = {"at": date.today().isoformat(), "text": answer}
            if ask:
                entry["q"] = ask
            card.setdefault("answers", []).append(entry)
    post_path(day).write_text(json.dumps(post, ensure_ascii=False, indent=1), encoding="utf-8")
    return []


def _post_order(path: Path) -> tuple[str, int]:
    """글 순서: 날짜, 그다음 같은 날 번호(-2, -3 …)."""
    stem = path.stem
    return (stem[:10], int(stem[11:]) if len(stem) > 11 and stem[11:].isdigit() else 1)


def site_posts(posts_dir: Path = POSTS_DIR, addresses: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """사이트용 글 목록(최신 글 먼저). 검사용 칸(_lot)을 지우고, 공개 검사에 걸린 글자는 가린다.
    같은 매물이 이전 글에도 나왔으면 'again'(몇 번째 추천인지)을 붙인다.
    addresses 를 주면 {매물ID: 전체 주소}를 채운다 — 사이트는 이걸 잠가서(naver_land.site_vault) 싣는다."""
    from naver_land.site_vault import full_address

    posts = []
    for path in sorted(posts_dir.glob("????-??-??*.json"), key=_post_order):
        try:
            posts.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as error:
            log.warning("글 파일 건너뜀 %s: %s", path.name, error)
    seen: dict[str, int] = {}
    for post in posts:  # 오래된 글부터 — 몇 번째 추천인지 센다
        lots = [c.get("_lot", "") for c in post.get("cards", [])]
        if post.get("notice") and public_problems(post["notice"], lots):
            log.warning("공지에 공개 불가 내용 — 가림: %s", post["date"])
            post["notice"] = "(공개할 수 없는 내용이 있어 가렸어)"
        for card in post.get("cards", []):
            for key in ("line", "memo"):
                if card.get(key) and public_problems(card[key], lots):
                    log.warning("%s %s 의 %s 에 공개 불가 내용 — 가림", post["date"], card["no"], key)
                    card[key] = "(공개할 수 없는 내용이 있어 가렸어)"
            card["answers"] = [a for a in card.get("answers", [])
                               if not public_problems(a.get("text", "") + " " + a.get("q", ""), lots)]
            if addresses is not None:
                addresses[card["id"]] = full_address(card.get("region", ""), card.get("_lot", ""))
                for other in card.get("sameZone", []):
                    addresses[other["id"]] = full_address(card.get("region", ""), other.get("_lot", ""))
            card.pop("_lot", None)
            for other in card.get("sameZone", []):
                other.pop("_lot", None)
            seen[card["id"]] = seen.get(card["id"], 0) + 1
            card["again"] = seen[card["id"]]
    return list(reversed(posts))


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="추천 게시판 글에 Chatty 칸 채우기")
    sub = parser.add_subparsers(dest="command", required=True)
    filler = sub.add_parser("fill")
    filler.add_argument("--date", default=date.today().isoformat(), help="글 ID(날짜, 같은 날 두 번째 글은 2026-12-02-2)")
    filler.add_argument("--notice")
    filler.add_argument("--card")
    filler.add_argument("--verdict", choices=VERDICTS)
    filler.add_argument("--line")
    filler.add_argument("--memo")
    filler.add_argument("--answer", help="알파 피드백·질문에 대한 Chatty 답(카드에 쌓인다)")
    filler.add_argument("--ask", help="그 답이 어떤 질문에 대한 것인지(대화 논의를 카드에 남길 때)")
    args = parser.parse_args(argv)
    problems = fill(args.date, args.notice, args.card, args.verdict, args.line, args.memo, args.answer, args.ask)
    if problems:
        log.error("[게시판] 저장 안 함: %s", " / ".join(problems))
        return 2
    log.info("[게시판] %s 글 저장", args.date)
    return 0


if __name__ == "__main__":
    sys.exit(main())
