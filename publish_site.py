"""공개용 웹 페이지(site/index.html)를 만든다 — 깃허브 페이지로 배포된다.

공개 원칙(2026-12-01 알파 결정: 공개 저장소·공개 사이트):
- 매물 자체 정보(지역·가격·면적·층·구역 판정·특수물건 태그·원문 링크)만 싣는다.
- 개인 조건(예산·대출·통근·직장), 우리 입찰가·상한, Chatty 의견은 싣지 않는다 — 그건 아침 브리핑(로컬)에만 둔다.

실행: .venv\\Scripts\\python.exe publish_site.py
"""
from __future__ import annotations

import csv
import html
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SITE_DIR = PROJECT_ROOT / "site"
VILLA_CANDIDATES = PROJECT_ROOT / "data" / "villa" / "candidates_latest.csv"
AUCTION_DIR = PROJECT_ROOT / "data" / "auction"
MAX_ROWS = 300

VILLA_COLUMNS = (
    ("신규", "신규"), ("지역", "지역"), ("동", "동"), ("가격표기", "가격"), ("전용㎡", "전용㎡"), ("층", "층"),
    ("구역판정", "구역"), ("구역명", "구역명·단계"), ("같은동 초기구역", "같은 동 초기 구역"), ("1차판정", "1차"), ("링크", "원문"),
)
AUCTION_COLUMNS = (
    ("신규", "신규"), ("매각기일", "매각기일"), ("법원", "법원"), ("사건번호", "사건번호"), ("주소", "주소"),
    ("감정가", "감정가"), ("최저가", "최저가"), ("최저가율%", "%"), ("건물평", "건물평"), ("특수태그", "특수"),
    ("1차판정", "1차"), ("같은동 초기구역", "같은 동 초기 구역"),
)

PAGE_TEMPLATE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>재개발 빌라 후보 — {date}</title>
<style>
:root {{ --bg:#f7f7f5; --card:#fff; --ink:#1d1d1f; --mute:#6e6e73; --line:#e5e5ea; --accent:#3b6fd8; --new:#e8590c; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#111214; --card:#1b1c1f; --ink:#f2f2f2; --mute:#9a9aa0; --line:#2c2d31; --accent:#7aa2ff; --new:#ff8a4c; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family:-apple-system,'Pretendard','Apple SD Gothic Neo','Malgun Gothic',sans-serif; background:var(--bg); color:var(--ink); }}
header {{ padding:28px 20px 8px; max-width:1200px; margin:0 auto; }}
h1 {{ margin:0 0 6px; font-size:22px; }} .sub {{ color:var(--mute); font-size:13px; }}
section {{ max-width:1200px; margin:18px auto; padding:0 20px; }}
h2 {{ font-size:17px; margin:0 0 10px; }} .count {{ color:var(--mute); font-weight:400; font-size:13px; }}
.wrap {{ overflow-x:auto; background:var(--card); border:1px solid var(--line); border-radius:12px; }}
table {{ border-collapse:collapse; width:100%; font-size:13px; }}
th, td {{ padding:8px 10px; border-bottom:1px solid var(--line); text-align:left; white-space:nowrap; }}
th {{ position:sticky; top:0; background:var(--card); color:var(--mute); font-weight:600; }}
td.addr {{ white-space:normal; min-width:240px; }}
.badge {{ display:inline-block; padding:1px 7px; border-radius:999px; font-size:11px; font-weight:700; color:#fff; background:var(--new); }}
a {{ color:var(--accent); text-decoration:none; }}
.empty {{ padding:18px; color:var(--mute); }}
footer {{ max-width:1200px; margin:24px auto 40px; padding:0 20px; color:var(--mute); font-size:12px; line-height:1.6; }}
</style></head><body>
<header><h1>재개발 빌라 후보</h1><div class="sub">갱신 {updated} · 1차 자동 판정 결과(최종 구역 판정은 재개발닷컴·구청 고시로 확인)</div></header>
<section><h2>매매 <span class="count">{villa_count}건</span></h2>{villa_table}</section>
<section><h2>경매 <span class="count">{auction_count}건</span></h2>{auction_table}</section>
<footer>출처: 네이버부동산, 오늘의경매, 재개발닷컴, 서울시 도시계획사업 공간정보(OA-22712, 공공누리 4유형). 개인 열람용 요약이며 투자 권유가 아니다. 원문 링크로 최신 정보를 확인할 것.</footer>
</body></html>
"""


def read_csv(path: Path) -> list[dict[str, str]]:
    """CSV 를 읽는다. 없으면 빈 목록."""
    if not path or not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def latest_auction_candidates() -> Path | None:
    """가장 최근 경매 후보 파일."""
    files = sorted(AUCTION_DIR.glob("candidates_*.csv")) if AUCTION_DIR.exists() else []
    return files[-1] if files else None


def format_won(value: str) -> str:
    """'336000000' → '3억 3,600만'."""
    try:
        won = int(float(value))
    except (TypeError, ValueError):
        return value or ""
    eok, rest = divmod(won // 10_000, 10_000)
    return f"{eok}억 {rest:,}만" if eok and rest else (f"{eok}억" if eok else f"{rest:,}만")


def render_cell(key: str, value: str) -> str:
    """칸 하나를 HTML 로 (값은 전부 이스케이프)."""
    text = value or ""
    if key == "신규":
        return '<td><span class="badge">NEW</span></td>' if text == "Y" else "<td></td>"
    if key == "링크" and text.startswith("https://"):
        return f'<td><a href="{html.escape(text)}" target="_blank" rel="noopener">열기</a></td>'
    if key in ("감정가", "최저가"):
        return f"<td>{html.escape(format_won(text))}</td>"
    css = ' class="addr"' if key in ("주소", "같은동 초기구역", "구역명") else ""
    return f"<td{css}>{html.escape(text)}</td>"


def render_table(rows: list[dict[str, str]], columns: tuple[tuple[str, str], ...]) -> str:
    """표 HTML. 행이 없으면 안내 문구."""
    if not rows:
        return '<div class="wrap"><div class="empty">아직 데이터가 없다(수집 전이거나 후보 0건).</div></div>'
    head = "".join(f"<th>{html.escape(label)}</th>" for _, label in columns)
    body = "\n".join(
        "<tr>" + "".join(render_cell(key, row.get(key, "")) for key, _ in columns) + "</tr>" for row in rows[:MAX_ROWS]
    )
    return f'<div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def main() -> int:
    """site/index.html 을 쓴다."""
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    villa_rows = read_csv(VILLA_CANDIDATES)
    auction_rows = read_csv(latest_auction_candidates())
    now = datetime.now()
    page = PAGE_TEMPLATE.format(
        date=now.strftime("%Y-%m-%d"), updated=now.strftime("%Y-%m-%d %H:%M"),
        villa_count=len(villa_rows), auction_count=len(auction_rows),
        villa_table=render_table(villa_rows, VILLA_COLUMNS), auction_table=render_table(auction_rows, AUCTION_COLUMNS),
    )
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DIR / "index.html").write_text(page, encoding="utf-8")
    (SITE_DIR / ".nojekyll").write_text("", encoding="utf-8")
    print(f"[사이트] {SITE_DIR / 'index.html'} — 매매 {len(villa_rows)}건, 경매 {len(auction_rows)}건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
