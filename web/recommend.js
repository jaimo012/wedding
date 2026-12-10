/* 추천 게시판 — recommend.json(날짜별 추천 글)을 게시판으로 보여 주고, 매물마다 판단·이유·의견을 남긴다.
   판단·의견은 후보 보드와 같은 저장소(localStorage wd.review.v1 / wd.notes.v1)와 같은 구글 시트에 쌓인다.
   외부 자료 글자는 모두 textContent 로 넣는다(innerHTML 안 씀). */
(() => {
  "use strict";

  const STORE = { review: "wd.review.v1", notes: "wd.notes.v1", sync: "wd.sync.v1" };
  const FEEDBACK_URL = "https://script.google.com/macros/s/AKfycbykqad3GBN7p0WYdmVQBMWB_G_tcAqiB03GzulpMRhbpfekLQxhEfZMJ5U9SfmDIp9x/exec";
  // 내 판단 3단계(2026-12-02 알파) — 후보 보드(app.js)와 같은 값. 이미 고른 걸 다시 누르면 지운다. 예전 "탈락"은 "제외".
  const PICK = "검토", HOLD = "보류", DROP = "제외";
  const DECISIONS = [[PICK, `${PICK} 대상`], [HOLD, HOLD], [DROP, DROP]];
  const LEGACY_STATE = { "탈락": DROP };
  const DEC_CLASS = { [PICK]: "pick", [HOLD]: "hold", [DROP]: "drop" }; // 내 판단 색(검토 초록·보류 주황·제외 빨강)
  const FAV_KEY = "wd.fav.v1"; // 후보 보드의 ★관심과 같은 저장소 — '검토'를 고르면 관심에도 넣는다(2026-12-02 알파)
  const REASONS = ["가격", "면적·구조", "층·엘베", "1층 용도(상가·식당)", "언덕·경사", "노후·하자", "구역·단계", "역·교통", "세입자·입주일", "권리관계", "주변 환경", "기타"];
  const VERDICT_CLASS = { "추천": "good", "조건부": "warn", "보류": "bad", "확인 필요": "mute" };

  const $ = (sel) => document.querySelector(sel);
  const load = (key, fallback) => { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } };
  const save = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* 저장 공간 없음 */ } };
  // 한국 시간 기준 날짜(toISOString 은 세계 표준시라 오전 9시 전엔 하루 전으로 나왔다 — 2026-12-03 발견)
  const todayText = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  const review = load(STORE.review, {});
  for (const entry of Object.values(review)) if (LEGACY_STATE[entry.state]) entry.state = LEGACY_STATE[entry.state];
  const notes = load(STORE.notes, {});
  const sync = load(STORE.sync, { who: "", secret: "", pending: [] });
  sync.pending = sync.pending || [];
  let posts = [];
  let vault = null;
  let addresses = {}; // 매물ID → 전체 주소(잠긴 칸을 비밀 문구로 푼 것 — '시트 연결'한 브라우저만)
  let others = {}; // 매물ID → [{who, decision, reasons, note}]
  const cardIndex = {}; // 매물ID·글ID → 시트에 보낼 기본 정보

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "text") node.textContent = value;
      else if (key === "class") node.className = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    }
    for (const child of [].concat(children)) if (child) node.append(child);
    return node;
  }
  const eok = (manwon) => (manwon ? `${(manwon / 10000).toFixed(2).replace(/\.?0+$/, "")}억` : "?");
  const safeUrl = (url) => (/^https:\/\/[\w.-]+\//.test(String(url || "")) ? url : "");
  function toast(text) {
    const box = $("#toast");
    box.textContent = text;
    box.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { box.hidden = true; }, 2200);
  }

  /* ---------- 구글 시트(후보 보드와 같은 웹 앱) ---------- */
  const syncReady = () => Boolean(sync.who && sync.secret);
  // 저장본과 합쳐 저장(다른 탭의 로그인을 안 지움) — vault.js
  const saveSync = (sent = []) => (window.WDVault ? window.WDVault.saveSync(sync, sent) : save(STORE.sync, sync));
  async function callSheet(body) {
    const response = await fetch(FEEDBACK_URL, { method: "POST", body: JSON.stringify({ secret: sync.secret, ...body }) });
    const result = await response.json();
    if (!result.ok) throw new Error(result.error || "실패");
    return result;
  }
  function feedbackRow(id) {
    const base = cardIndex[id] || {};
    const entry = review[id] || {};
    return { ...base, id, decision: entry.state || "", reasons: entry.reasons || [], note: notes[id] || "", at: entry.at || todayText() };
  }
  function queueSync(id) {
    if (!sync.pending.includes(id)) sync.pending.push(id);
    saveSync();
    setState(syncReady() ? "저장 대기…" : "이 휴대폰에 저장됨 — 로그인하면 Chatty 가 봐");
    if (!syncReady()) return;
    clearTimeout(queueSync.timer);
    queueSync.timer = setTimeout(flushSync, 1000);
  }
  async function flushSync() {
    if (!syncReady() || !sync.pending.length) return;
    const ids = [...sync.pending];
    try {
      await callSheet({ action: "save", who: sync.who, rows: ids.map(feedbackRow) });
      saveSync(ids);
      setState(`시트 저장됨 · ${sync.who}`);
    } catch {
      setState("시트 저장 실패 — 다음에 다시 보낼게");
    }
  }
  async function loadOthers() {
    if (!syncReady()) return;
    try {
      const { rows } = await callSheet({ action: "list" });
      others = {};
      for (const row of rows || []) if (row.who !== sync.who) (others[row.id] = others[row.id] || []).push(row);
      setState(`로그인됨 · ${sync.who}`);
      route();
    } catch {
      setState("시트 연결 실패 — 다시 로그인해 줘");
    }
  }
  async function setupSync() {
    // 비밀번호 로그인(2026-12-02 알파) — 비밀번호로 비밀 문구를 풀고, 시트가 받아 주는지 확인한다(vault.js)
    const answer = window.WDVault ? await window.WDVault.login(sync.who || "", FEEDBACK_URL) : null;
    if (!answer) return;
    Object.assign(sync, answer);
    saveSync();
    try {
      await callSheet({ action: "list" });
      await flushSync();
      // 새로 불러와야 번지·다른 사람 판단이 글 전체에 다 풀린다(2026-12-02 알파: 로그인해도 주소 복사가 막힘)
      location.reload();
    } catch {
      toast("로그인 실패 — 비밀번호를 다시 확인해");
      setState("로그인 실패");
    }
  }
  function setState(text) { $("#syncState").textContent = text; }
  async function unlockAddresses() {
    addresses = syncReady() && window.WDVault ? await window.WDVault.openVault(vault, sync.secret) : {};
  }

  /* ---------- 글 목록 ---------- */
  function decidedCount(post) {
    return post.cards.filter((c) => review[c.id]?.state || notes[c.id]).length;
  }
  function renderList() {
    $("#pageTitle").textContent = "추천 게시판";
    $("#back").hidden = true;
    const main = $("#main");
    main.replaceChildren();
    if (!posts.length) { main.append(el("p", { class: "empty", text: "아직 올라온 추천 글이 없어." })); return; }
    const list = el("ul", { class: "post-list" });
    for (const post of posts) {
      const done = decidedCount(post);
      const good = post.cards.filter((c) => c.verdict === "추천").length;
      list.append(el("li", {}, el("a", { class: "post-item", href: `#/${post.id || post.date}` }, [
        el("div", { class: "post-head" }, [
          el("strong", { text: post.title }),
          el("span", { class: `progress ${done >= post.cards.length ? "done" : ""}`, text: `피드백 ${done}/${post.cards.length}` }),
        ]),
        post.notice ? el("p", { class: "post-notice", text: post.notice.replace(/^\s*- /gm, "· ").replace(/\s*\n\s*/g, " ") }) : null,
        el("p", { class: "post-meta", text: `매물 ${post.cards.length}건 · 추천 ${good}건${post.cards[0] ? ` · 1순위 ${post.cards[0].title}` : ""}` }),
      ])));
    }
    main.append(list);
  }

  /* ---------- 글 보기 ---------- */
  function row(label, value) {
    return value ? el("div", { class: "kv" }, [el("dt", { text: label }), el("dd", { text: value })]) : null;
  }
  function section(title, items, open = false) {
    if (!items.length) return null;
    return el("details", { class: "sec", open }, [el("summary", { text: `${title} (${items.length})` }), el("ul", {}, items.map((t) => el("li", { text: t })))]);
  }
  function feedbackBox(card) {
    const entry = review[card.id] || { state: "", reasons: [] };
    const box = el("div", { class: "fb" });
    const decisionRow = el("div", { class: "seg", role: "group", "aria-label": "내 판단" });
    for (const [value, label] of DECISIONS) {
      decisionRow.append(el("button", {
        type: "button", class: `seg-btn ${value === DROP ? "bad" : value === HOLD ? "hold" : "good"}`, "aria-pressed": String((entry.state || "") === value), text: label,
        onclick: () => {
          const next = { ...(review[card.id] || { reasons: [] }), state: entry.state === value ? "" : value, at: todayText() };
          if (!next.state && !(next.reasons || []).length) delete review[card.id]; else review[card.id] = next;
          save(STORE.review, review);
          if (next.state === PICK) {
            const fav = load(FAV_KEY, {});
            if (!fav[card.id]) { fav[card.id] = { at: todayText(), title: card.title }; save(FAV_KEY, fav); toast("검토 대상 — ★관심에도 넣었어"); }
          }
          queueSync(card.id);
          box.replaceWith(feedbackBox(card));
        },
      }));
    }
    const chips = el("div", { class: "chips" }, REASONS.map((reason) => el("button", {
      type: "button", class: "chip", "aria-pressed": String((entry.reasons || []).includes(reason)), text: reason,
      onclick: () => {
        const next = { ...(review[card.id] || { state: "" }), at: todayText() };
        const reasons = new Set(next.reasons || []);
        if (reasons.has(reason)) reasons.delete(reason); else reasons.add(reason);
        next.reasons = [...reasons];
        if (!next.state && !next.reasons.length) delete review[card.id]; else review[card.id] = next;
        save(STORE.review, review);
        queueSync(card.id);
        box.replaceWith(feedbackBox(card));
      },
    })));
    const note = el("textarea", { rows: "3", placeholder: "의견·질문 (질문은 ?로 끝내면 Chatty 가 조사해서 답해)", "aria-label": "의견" });
    note.value = notes[card.id] || "";
    note.addEventListener("change", () => {
      const text = note.value.trim();
      if (text) notes[card.id] = text; else delete notes[card.id];
      save(STORE.notes, notes);
      queueSync(card.id);
      toast("의견 저장");
    });
    const otherLines = (others[card.id] || []).filter((o) => o.decision || o.note).map((o) =>
      el("p", { class: "other", text: `${o.who}: ${[o.decision, o.reasons, o.note].filter(Boolean).join(" · ")}` }));
    box.append(el("p", { class: "fb-title", text: "내 피드백" }), decisionRow, el("p", { class: "fb-sub", text: "이유 (여러 개)" }), chips, note, ...otherLines);
    return box;
  }
  const GUESS_MARK = " (추정)"; // 좌표로 찾은 번지 표시(publish_site.fill_hidden_lots)
  /** {text, full, guess} — 좌표 추정 번지는 끝 표시를 떼고 guess 로 알려 준다. */
  const publicAddresses = {}; // 경매 주소는 법원 공개라 로그인 없이 그대로 보여 준다(2026-12-07 알파)
  function addressInfo(id, fallback) {
    const raw = addresses[id] || publicAddresses[id] || "";
    const guess = raw.endsWith(GUESS_MARK);
    return { text: raw ? (guess ? raw.slice(0, -GUESS_MARK.length) : raw) : fallback, full: Boolean(raw), guess };
  }
  function addressLine(id, fallback) {
    const { text, full, guess } = addressInfo(id, fallback);
    return el("div", { class: "addr" }, [
      el("span", { class: "addr-text", text: full ? `${text}${guess ? " (좌표로 추정한 번지)" : ""}` : `${fallback} (${syncReady() ? "번지를 못 찾은 매물 — 중개사 문의" : "번지는 로그인하면 보여"})` }),
      el("button", { type: "button", class: "btn small ghost", text: "주소 복사", onclick: async () => {
        const ok = window.WDVault ? await window.WDVault.copyText(text) : false;
        toast(ok ? `'${text}' 복사했어 — 재개발닷컴 검색창에 붙여 넣어` : `복사 실패 — 직접 길게 눌러 복사해`);
      } }),
    ]);
  }
  /** 논의 기록 — 가장 최근 답 1건만 펼치고, 이전 기록은 접어 둔다(카드 한 장이 화면 4장 넘게 길어지던 것, 2026-12-03 알파). */
  function answerThread(answers) {
    if (!answers.length) return [];
    const one = (a) => el("div", { class: "memo answer" }, [
      el("p", { class: "memo-title", text: `${a.q ? "알파 질문 → Chatty 답" : "Chatty 답변"} · ${a.at}` }),
      a.q ? el("p", { class: "ask", text: `Q. ${a.q}` }) : null,
      richText(a.text)]);
    const latest = answers[answers.length - 1], older = answers.slice(0, -1);
    return [
      el("p", { class: "memo-title thread-title", text: `논의 기록 ${answers.length}건 — 가장 최근 답` }),
      one(latest),
      older.length ? el("details", { class: "sec older-thread" }, [
        el("summary", { text: `이전 논의 ${older.length}건 펼치기` }),
        ...older.slice().reverse().map((a) => el("details", { class: "thread-item" }, [
          el("summary", { text: `${a.at} · ${(a.q || "Chatty 답변").slice(0, 40)}${(a.q || "").length > 40 ? "…" : ""}` }),
          one(a)])),
      ]) : null,
    ];
  }
  /** Chatty 글을 개조식으로 — 줄마다 나눠 '- ' 줄은 글머리표, '  - ' 는 한 단계 들여쓴 글머리표, 그 밖의 줄은 굵은 소제목. */
  function richText(text) {
    const lines = String(text || "").split(/\n/).map((line) => line.replace(/\s+$/, "")).filter((line) => line.trim());
    if (lines.length <= 1 && !/^\s*- /.test(lines[0] || "")) return el("p", { text: (lines[0] || "").trim() });
    const box = el("div", { class: "rich" });
    let list = null, sub = null;
    for (const line of lines) {
      const deep = /^\s{2,}- /.test(line), item = /^\s*- /.test(line);
      const body = line.replace(/^\s*- /, "").trim();
      if (deep && list) {
        if (!sub) { sub = el("ul"); list.lastElementChild?.append(sub); }
        sub.append(el("li", { text: body }));
      } else if (item) {
        if (!list) { list = el("ul"); box.append(list); }
        sub = null;
        list.append(el("li", { text: body }));
      } else {
        list = null; sub = null;
        box.append(el("p", { class: "rich-head", text: body }));
      }
    }
    return box;
  }
  const won = (manwon) => (manwon ? `${Math.round(manwon).toLocaleString("ko-KR")}만` : "—");

  /* ---------- JSON 복사(2026-12-02 알파) — 조사 자료 + 내 판단·의견 + 다른 사람 판단 + Chatty 메모·답변을 한 번에 ---------- */
  function feedbackOf(id) {
    const entry = review[id] || {};
    return { 내판단: entry.state || "", 이유: entry.reasons || [], 의견: notes[id] || "", 판단일: entry.at || "", 남긴사람: sync.who || "" };
  }
  function cardJson(card, post) {
    return {
      글: { 날짜: post.date, 제목: post.title },
      주소: addresses[card.id] || null,
      매물: card,
      Chatty: { 결론: card.verdict, 한줄: card.line, 조사메모: card.memo, 답변: card.answers || [], 경고: card.cautions || [] },
      내피드백: feedbackOf(card.id),
      다른사람피드백: others[card.id] || [],
      같은구역주소: Object.fromEntries((card.sameZone || []).map((o) => [o.id, addresses[o.id] || null])),
    };
  }
  function postJson(post) {
    return { 날짜: post.date, 제목: post.title, 공지: post.notice, 군: post.tiers, 걸러진매물: post.counts,
      전체의견: { 내의견: notes[`r:${post.id || post.date}`] || "", 다른사람: others[`r:${post.id || post.date}`] || [] },
      카드: post.cards.map((card) => cardJson(card, post)), 복사한때: new Date().toISOString() };
  }
  function copyJsonButton(label, build) {
    return el("button", { type: "button", class: "btn small ghost json-copy", text: label, onclick: async () => {
      const text = JSON.stringify(build(), null, 2);
      const ok = window.WDVault ? await window.WDVault.copyText(text) : false;
      toast(ok ? `JSON 복사했어 (${Math.round(text.length / 1000)}천 자)${syncReady() ? "" : " — 로그인 전이라 번지·다른 사람 판단은 빠짐"}` : "복사 실패 — 다시 눌러 줘");
    } });
  }

  /* ---------- 카톡 복사(2026-12-03 알파): 기본정보 → 구역정보 → 추천사유 → 검토필요 ---------- */
  function cardKakao(card) {
    const h = card.home, b = card.building, p = card.place;
    const elevator = h.elevator === 0 || h.elevator === "0" ? "없음" : h.elevator ? "있음" : "?";
    const parking = b.parking === "Y" ? "가능" : b.parking === "N" ? "불가" : "?";
    const pyeong = Number(h.area) ? ` (${(Number(h.area) / 3.3058).toFixed(1)}평)` : "";
    const info = addressInfo(card.id, `${card.region} ${card.title.split(" ").pop()}`.replace("서울시", "서울특별시"));
    const address = `${info.text}${info.full ? (info.guess ? " (추정 번지)" : "") : syncReady() ? " (번지 미공개)" : " (번지는 로그인하면 보여)"}`;
    const memo = window.WDVault.splitMemo(card.memo);
    return window.WDVault.kakaoText(
      [`[${card.verdict || "결론 전"}] ${card.title} · ${eok(card.price)}`, card.line],
      [
        ["기본정보", [
          `주소: ${address}`,
          `가격: ${eok(card.price)}${card.value?.text ? ` (${card.value.text})` : ""}`,
          `면적: 전용 ${h.area}㎡${pyeong} · 방 ${h.rooms ?? "?"} · 욕실 ${h.baths ?? "?"}`,
          `층: ${h.floor}층 · 엘베 ${elevator} · 주차 ${parking}`,
          b.year || b.share ? `건물: ${b.year ? `${b.year}년` : "연식 ?"}${b.share ? ` · 대지지분 ${b.share}㎡` : ""}` : "",
          `역: ${p.station || "?"} ${p.dist || "?"}m · 역보다 ${p.climb || "?"}m`,
          `입주: ${card.moveIn.when} (세입자 ${card.moveIn.tenant})`,
          safeUrl(card.link) ? `매물: ${card.link}` : "",
        ]],
        ["구역정보", [
          [...new Set([card.zone.name, card.zone.type, card.zone.stage].filter(Boolean))].join(" · "),
          `매수 제한: ${card.sale.verdict} — ${card.sale.reasons.join(" / ")}`,
          card.zone.basis ? `근거: ${card.zone.basis}` : "",
        ]],
        ["추천사유", memo.good.length ? memo.good : card.pros || []],
        ["검토필요", [...(card.cautions || []).map((t) => `⚠ ${t}`), ...(memo.check.length ? memo.check : card.cons || []), ...(card.checks || [])]],
      ]);
  }
  function kakaoButton(card) {
    return el("button", { type: "button", class: "btn small kakao-copy", text: "카톡 복사", onclick: async () => {
      const ok = await window.WDVault.copyText(cardKakao(card));
      toast(ok ? `카톡용으로 복사했어${addresses[card.id] ? "" : " — 번지는 로그인해야 들어가"}` : "복사 실패 — 다시 눌러 줘");
    } });
  }

  /* ---------- 중개사 칸(2026-12-03 알파): 연락처 저장 + 문자 초안 ----------
     중개사 이름·전화·주소는 잠긴 조각 파일(private/NN.json)에 있다 — 후보 보드와 같은 열쇠(같은 salt)로 푼다. */
  const shardCache = {};
  const shardOf = (id) => (String(id).replace(/\D/g, "").slice(-2) || "00").padStart(2, "0");
  async function privateOf(id) {
    if (!syncReady() || !vault || !window.WDVault) return null;
    const name = shardOf(id);
    try {
      shardCache[name] = shardCache[name] || fetch(`private/${name}.json`, { cache: "no-cache" }).then((r) => (r.ok ? r.json() : {}));
      const token = (await shardCache[name])[id];
      const text = token ? await window.WDVault.openToken(vault, sync.secret, token) : null;
      return text ? JSON.parse(text) : null;
    } catch {
      return null;
    }
  }
  /** 중개사에게 보낼 문자 초안 — 이 매물에서 아직 모르는 것만 묻는다. 보내기는 알파가 직접. */
  function smsDraft(card, realtor) {
    const h = card.home, b = card.building, address = addressInfo(card.id, "");
    const asks = [card.moveIn.tenant === "있음"
      ? `세입자 만기(${card.moveIn.when}경)와 실제로 비워 주실 수 있는 날짜`
      : "지금 거주 상태와 입주(잔금) 가능한 날짜"];
    if (!address.full || address.guess) asks.push("정확한 번지(재개발 구역 포함 여부 확인용)");
    if (!b.year) asks.push("사용승인 연도");
    if (!b.share) asks.push("대지지분");
    asks.push("위반건축물 여부와 관리비", "가격 조정 여지");
    return [
      realtor.realtorCeo ? `안녕하세요 ${realtor.realtorCeo} 대표님,` : "안녕하세요,",
      `네이버 부동산에서 ${card.title} 매물(전용 ${h.area}㎡ · ${h.floor}층 · ${eok(card.price)}, 매물번호 ${card.no}) 보고 연락드립니다.`,
      "실거주 목적으로 알아보고 있어서 몇 가지 여쭤봐도 될까요?",
      ...asks.map((ask, i) => `${i + 1}. ${ask}`),
      "가능하면 이번 주에 집을 보고 싶습니다. 편하신 시간 알려 주시면 맞추겠습니다.",
      "감사합니다.",
    ].join("\n");
  }
  /** 연락처 메모(2026-12-03 알파): 이 중개사의 어떤 매물로 저장했는지 몇 줄. */
  function contactNote(card, post) {
    const h = card.home, b = card.building;
    const info = addressInfo(card.id, `${card.region} ${card.title.split(" ").pop()}`.replace("서울시", "서울특별시"));
    return [
      `[매물] ${card.title} · ${eok(card.price)}${card.verdict ? ` · Chatty ${card.verdict}` : ""}`,
      `전용 ${h.area}㎡ · ${h.floor}층 · 방${h.rooms ?? "?"}/욕${h.baths ?? "?"}${b.year ? ` · ${b.year}년` : ""}`,
      `주소: ${info.text}${info.full ? (info.guess ? " (추정)" : "") : " (번지 미공개)"}`,
      `구역: ${[...new Set([card.zone.name, card.zone.type, card.zone.stage].filter(Boolean))].join(" · ")}`,
      `입주: ${card.moveIn.when} (세입자 ${card.moveIn.tenant})`,
      card.line ? `한 줄: ${card.line}` : "",
      safeUrl(card.link) ? `네이버: ${card.link}` : "",
      `저장: ${todayText()} 추천 글 ${post.id || post.date}`,
    ].filter(Boolean).join("\n");
  }
  function realtorBox(card, post) {
    const box = el("div", { class: "realtor" }, [el("p", { class: "memo-title", text: "중개사" }),
      el("p", { class: "hint", text: syncReady() ? "불러오는 중…" : "중개사 연락처·문자 초안은 로그인하면 보여" })]);
    if (!syncReady()) return box;
    privateOf(card.id).then((realtor) => {
      if (!realtor || !realtor.realtorPhone) {
        box.replaceChildren(el("p", { class: "memo-title", text: "중개사" }), el("p", { class: "hint", text: "중개사 정보를 아직 못 받았어 — '매물 보기'(네이버)에서 확인해. 다음 아침 갱신 때 채워져." }));
        return;
      }
      const W = window.WDVault, draft = smsDraft(card, realtor), sms = W.smsLink(realtor, draft);
      box.replaceChildren(
        el("p", { class: "memo-title", text: "중개사" }),
        el("p", { class: "realtor-name", text: W.contactName(realtor) }),
        el("p", { class: "realtor-line" }, W.phonesOf(realtor.realtorPhone).flatMap((phone, i) => [i ? " · " : null,
          el("a", { href: `tel:${phone.replace(/[^0-9+]/g, "")}`, text: phone })]).filter(Boolean)),
        realtor.realtorAddress ? el("p", { class: "realtor-line", text: realtor.realtorAddress }) : null,
        el("div", { class: "json-row" }, [
          el("button", { type: "button", class: "btn small ghost", text: "주소록에 추가", onclick: () => {
            toast(W.CONTACT_TOAST[W.openContact(realtor, contactNote(card, post))]);
          } }),
          el("button", { type: "button", class: "btn small kakao-copy", text: "문자 초안 복사", onclick: async () => {
            toast(await W.copyText(draft) ? "문자 초안 복사했어 — 문자 앱에 붙여 넣어" : "복사 실패 — 아래 초안을 길게 눌러 복사해");
          } }),
          sms ? el("a", { class: "btn small ghost", href: sms, text: "문자 앱으로" }) : null,
        ]),
        el("details", { class: "sms-draft" }, [el("summary", { text: "문자 초안 보기" }), el("pre", { text: draft })]),
      );
    });
    return box;
  }

  /* ---------- 추천 종합 표(글 맨 위) — 줄을 누르면 그 카드로 ---------- */
  function summaryTable(post) {
    const head = ["#", "군", "매물", "가격", "전용", "대지 평당", "역", "구역·단계", "입주", "결론", "내 판단"];
    const rows = post.cards.map((card) => {
      const go = () => document.getElementById(`c-${card.no}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
      const mine = review[card.id]?.state || "";
      return el("tr", { tabindex: "0", onclick: go, onkeydown: (e) => { if (e.key === "Enter") go(); } }, [
        el("td", { text: String(card.rank) }), el("td", { text: `${card.tier}` }),
        el("th", { scope: "row", text: card.title }), el("td", { class: "num", text: eok(card.price) }),
        el("td", { class: "num", text: `${Number(card.home.area) || "?"}㎡` }),
        el("td", { class: "num", text: card.value?.land ? `${won(card.value.land)}${card.value.compare ? ` (${card.value.compare})` : ""}` : "—" }),
        el("td", { text: `${(card.place.station || "").replace(/역.*/, "역")} ${card.place.dist || "?"}m` }),
        el("td", { text: [card.zone.type.split(" / ")[0], card.zone.stage.split(" / ").pop()].filter(Boolean).join(" · ") }),
        el("td", { text: card.moveIn.when }),
        // 사전검토 같은 경고가 있으면 결론 옆에 '신중' 표시
        el("td", {}, [card.verdict ? el("span", { class: `badge ${VERDICT_CLASS[card.verdict] || "mute"}`, text: card.verdict }) : "—",
          (card.cautions || []).length ? el("span", { class: "badge bad", text: "⚠ 신중" }) : null]),
        el("td", {}, mine ? el("span", { class: `dec ${DEC_CLASS[mine] || ""}`, text: mine }) : "—"),
      ]);
    });
    return el("div", { class: "summary" }, [
      el("p", { class: "memo-title", text: "추천 종합 — 줄을 누르면 카드로 가" }),
      el("div", { class: "table-wrap" }, el("table", {}, [
        el("thead", {}, el("tr", {}, head.map((h) => el("th", { scope: "col", text: h })))),
        el("tbody", {}, rows),
      ])),
    ]);
  }

  function renderCard(card, post) {
    const isAuction = card.kind === "auction"; // 경매 카드(2026-12-07 알파 '경매도 게시판에') — 주소는 법원 공개
    if (isAuction && card.auction?.address) publicAddresses[card.id] = card.auction.address;
    cardIndex[card.id] = { kind: isAuction ? "auction" : "villa", title: card.title, region: card.region, price: card.price, areaSqm: Number(card.home.area) || "",
      floor: card.home.floor, zone: card.zoneVerdict || "안", zoneName: card.zone.name, stageClass: card.zone.stage,
      autoVerdict: `추천 ${post.id || post.date} ${card.tier}군 · ${card.verdict || "결론 전"}`, link: card.link, stillListed: true };
    const h = card.home, b = card.building, p = card.place;
    const elevator = h.elevator === 0 || h.elevator === "0" ? "없음" : h.elevator ? "있음" : "?";
    const parking = b.parking === "Y" ? "가능" : b.parking === "N" ? "불가" : "?";
    const decided = review[card.id]?.state;
    return el("article", { class: "rcard", id: `c-${card.no}` }, [
      el("div", { class: "rc-head" }, [
        el("span", { class: "rank", text: String(card.rank) }),
        el("span", { class: "tier", text: `${card.tier}군` }),
        card.verdict ? el("span", { class: `badge ${VERDICT_CLASS[card.verdict] || "mute"}`, text: card.verdict }) : el("span", { class: "badge mute", text: "결론 전" }),
        card.again > 1 ? el("span", { class: "badge mute", text: `${card.again}번째 추천` }) : null,
        decided ? el("span", { class: `dec ${DEC_CLASS[decided] || ""}`, text: `내 판단: ${decided}` }) : null,
      ]),
      ...(card.cautions || []).map((text) => el("p", { class: "caution", role: "note", text: `⚠ ${text}` })),
      el("h2", { class: "rc-title", text: `${card.title} · ${eok(card.price)}` }),
      addressLine(card.id, `${card.region} ${card.title.split(" ").pop()}`.replace("서울시", "서울특별시")),
      card.line ? el("p", { class: "rc-line", text: card.line }) : null,
      el("div", { class: "links" }, [
        safeUrl(card.link) ? el("a", { class: "btn", href: card.link, target: "_blank", rel: "noopener", text: isAuction ? "법원 경매 검색" : "매물 보기" }) : null,
        safeUrl(card.roadview) ? el("a", { class: "btn ghost", href: card.roadview, target: "_blank", rel: "noopener", text: "로드뷰" }) : null,
      ]),
      el("div", { class: "json-row" }, [kakaoButton(card), copyJsonButton("이 매물 JSON 복사", () => cardJson(card, post))]),
      isAuction ? null : realtorBox(card, post),
      el("dl", { class: "facts" }, [
        isAuction ? row("경매", `${card.auction.court} ${card.auction.case} (물건 ${card.auction.item}) · 매각기일 ${card.auction.saleDate} · 감정 ${eok(card.auction.appraisal)} · ${card.auction.status}`) : null,
        row("집", `전용 ${h.area}㎡ · 방 ${h.rooms ?? "?"} · 욕실 ${h.baths ?? "?"} · ${h.dir || "향 ?"} · ${h.floor}층 · 엘베 ${elevator}`),
        row("건물", `${b.year || "?"}년 · ${b.structure || "구조 ?"} · ${b.households ?? "?"}세대 · 주차 ${parking} · 지분 ${b.share ?? "?"}㎡`),
        row("위치", `${p.station || "역 ?"} ${p.dist || "?"}m · 역보다 ${p.climb || "?"}m${p.accessNote ? ` · ${p.accessNote}` : ""}`),
        row("구역", `${card.zone.name || "이름 ?"} · ${card.zone.type || "유형 ?"} · ${card.zone.stage || "단계 ?"}`),
        row("근거", card.zone.basis),
        row("매수 제한", `${card.sale.verdict} — ${card.sale.reasons.join(" / ")}`),
        row("입주", `세입자 ${card.moveIn.tenant} · 입주 가능 ${card.moveIn.when} · ${card.moveIn.verdict}`),
        row("입주 근거", card.moveIn.basis),
        row("가격 분석", card.value?.text),
        row("예산", card.budget === "빠듯" ? "빠듯 — 예산 상한 근처" : card.budget === "여유" ? "여유" : card.budget || "?"),
      ]),
      card.memo ? el("div", { class: "memo" }, [el("p", { class: "memo-title", text: "Chatty 조사 메모" }), richText(card.memo)]) : null,
      ...answerThread(card.answers || []),
      section("추천 이유", card.pros),
      section("걸리는 점", card.cons, true),
      section("확인할 것", card.checks),
      card.sameZone.length ? el("details", { class: "sec" }, [
        el("summary", { text: `같은 구역 다른 매물 (${card.sameZone.length})` }),
        el("ul", {}, card.sameZone.map((o) => el("li", {}, safeUrl(o.link)
          ? el("a", { href: o.link, target: "_blank", rel: "noopener", text: `${eok(o.price)} · 전용 ${o.area}㎡ · ${o.floor}층${o.landPer ? ` · 대지 평당 ${won(o.landPer)}` : ""} · 입주 ${o.when}${addresses[o.id] ? ` · ${addresses[o.id]}` : ""}` })
          : el("span", { text: `${eok(o.price)} · 전용 ${o.area}㎡` })))),
      ]) : null,
      feedbackBox(card),
    ]);
  }
  function renderPost(date, focusNo) {
    const post = posts.find((p) => (p.id || p.date) === date);
    if (!post) { renderList(); return; }
    $("#pageTitle").textContent = post.title;
    $("#back").hidden = false;
    const main = $("#main");
    main.replaceChildren();
    if (post.notice) main.append(el("div", { class: "notice" }, [el("p", { class: "memo-title", text: "꼭 알아야 할 것" }), richText(post.notice)]));
    main.append(el("div", { class: "json-row" }, copyJsonButton("이 글 전체 JSON 복사", () => postJson(post))));
    main.append(summaryTable(post));
    const grid = el("div", { class: "cards" });
    let tier = null;
    for (const card of post.cards) {
      if (card.tier !== tier) {
        tier = card.tier;
        grid.append(el("h3", { class: "tier-head", text: `${tier}군 — ${(post.tiers || {})[tier] || ""}` }));
      }
      grid.append(renderCard(card, post));
    }
    main.append(grid);
    const postId = `r:${post.id || post.date}`;
    cardIndex[postId] = { kind: "recommend", title: post.title, stillListed: false };
    const overall = el("textarea", { rows: "3", placeholder: "이번 추천 전체에 대한 의견 (기준·순서·빠진 지역 등) — 다음 추천에 반영해", "aria-label": "추천 전체 의견" });
    overall.value = notes[postId] || "";
    overall.addEventListener("change", () => {
      const text = overall.value.trim();
      if (text) notes[postId] = text; else delete notes[postId];
      save(STORE.notes, notes);
      queueSync(postId);
      toast("전체 의견 저장");
    });
    main.append(el("section", { class: "overall" }, [el("h3", { text: "이번 추천 전체 의견" }), overall]));
    if (focusNo) requestAnimationFrame(() => document.getElementById(`c-${focusNo}`)?.scrollIntoView({ block: "start" }));
    else window.scrollTo(0, 0);
  }

  function route() {
    const [, date, no] = (location.hash || "#/").split("/");
    if (date) renderPost(date, no); else renderList();
  }

  async function start() {
    $("#syncSetup").addEventListener("click", setupSync);
    window.WDVault?.watchLogin(sync); // 다른 탭(후보 보드)에서 로그인하면 이 탭도 새로 불러온다
    if (syncReady()) setState(`로그인됨 · ${sync.who}`);
    window.addEventListener("hashchange", route);
    try {
      const response = await fetch("recommend.json", { cache: "no-cache" });
      const body = await response.json();
      posts = body.posts || [];
      vault = body.vault || null;
      await unlockAddresses();
    } catch {
      $("#main").replaceChildren(el("p", { class: "empty", text: "추천 글을 못 불러왔어. 잠시 뒤 새로고침해 줘." }));
      return;
    }
    route();
    flushSync();
    loadOthers();
  }
  start();
})();
