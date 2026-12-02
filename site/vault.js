/* 잠긴 칸 풀기 — 사이트에 암호로 실린 매물 주소를 '시트 연결'한 브라우저(비밀 문구 저장)에서만 푼다.
   만드는 쪽: naver_land/site_vault.py (같은 방식: PBKDF2 → HMAC 키흐름 XOR, HMAC 검사값). */
(() => {
  "use strict";
  const enc = new TextEncoder();
  const b64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  const concat = (...parts) => {
    const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let at = 0;
    for (const part of parts) { out.set(part, at); at += part.length; }
    return out;
  };
  // 키 만들기(PBKDF2, 15만 번)만 브라우저 암호 기능으로 한 번 한다. 칸마다 쓰는 HMAC 은 아래 SHA-256 을 직접 돌린다 —
  // 브라우저 기능을 칸·블록마다 부르면 1,585건에 100초 가까이 걸렸다(2026-12-02 실측).
  async function hmacKey(secret, salt, iterations) {
    const base = await crypto.subtle.importKey("raw", enc.encode(secret), "PBKDF2", false, ["deriveBits"]);
    const bits = new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, base, 256));
    const pad = (byte) => { const out = new Uint8Array(64); out.set(bits); return out.map((b) => b ^ byte); };
    return { inner: pad(0x36), outer: pad(0x5c) };
  }
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
  /** SHA-256(표준 FIPS 180-4) — 짧은 입력을 아주 많이 해시할 때 쓴다. */
  function sha256(bytes) {
    const bitLen = bytes.length * 8;
    const total = ((bytes.length + 9 + 63) >> 6) << 6;
    const msg = new Uint8Array(total);
    msg.set(bytes);
    msg[bytes.length] = 0x80;
    const view = new DataView(msg.buffer);
    view.setUint32(total - 4, bitLen >>> 0);
    view.setUint32(total - 8, Math.floor(bitLen / 0x100000000));
    const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
    const w = new Uint32Array(64);
    const rotr = (x, n) => (x >>> n) | (x << (32 - n));
    for (let off = 0; off < total; off += 64) {
      for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + i * 4);
      for (let i = 16; i < 64; i++) {
        const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
        const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let [a, b, c, d, e, f, g, hh] = h;
      for (let i = 0; i < 64; i++) {
        const t1 = (hh + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) >>> 0;
        const t2 = ((rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
        hh = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    const out = new Uint8Array(32);
    const outView = new DataView(out.buffer);
    for (let i = 0; i < 8; i++) outView.setUint32(i * 4, h[i]);
    return out;
  }
  const mac = (key, data) => sha256(concat(key.outer, sha256(concat(key.inner, data))));
  async function openOne(token, key) {
    const raw = b64(token);
    const nonce = raw.slice(0, 16), cipher = raw.slice(16, raw.length - 16), tag = raw.slice(raw.length - 16);
    const expected = mac(key, concat(enc.encode("tag"), nonce, cipher)).slice(0, 16);
    if (expected.some((byte, i) => byte !== tag[i])) throw new Error("비밀 문구 불일치");
    const plain = new Uint8Array(cipher.length);
    const ks = enc.encode("ks");
    for (let block = 0; block * 32 < cipher.length; block++) {
      const counter = new Uint8Array([(block >>> 24) & 255, (block >>> 16) & 255, (block >>> 8) & 255, block & 255]);
      const stream = mac(key, concat(ks, nonce, counter));
      for (let i = 0; i < 32 && block * 32 + i < cipher.length; i++) plain[block * 32 + i] = cipher[block * 32 + i] ^ stream[i];
    }
    return new TextDecoder().decode(plain);
  }
  const keyCache = new Map(); // salt → 키(같은 사이트 버전이면 키를 한 번만 만든다)
  async function keyFor(meta, secret) {
    const cacheKey = `${meta.salt}|${meta.iter}|${secret}`; // 문구가 다르면 다른 키(같은 salt 라도) — 메모리에만 둔다
    if (!keyCache.has(cacheKey)) keyCache.set(cacheKey, hmacKey(secret, b64(meta.salt), meta.iter));
    return keyCache.get(cacheKey);
  }
  /** 잠긴 칸 하나 풀기(상세를 열 때). 실패하면 null. */
  async function openToken(meta, secret, token) {
    if (!meta || !secret || !token || !crypto?.subtle) return null;
    try { return await openOne(token, await keyFor(meta, secret)); } catch { return null; }
  }
  /** vault = {salt, iter, items:{id: token}} → {id: 주소}. 비밀 문구가 없거나 틀리면 빈 사전. */
  async function openVault(vault, secret) {
    if (!vault || !secret || !crypto?.subtle) return {};
    try {
      const key = await keyFor(vault, secret);
      const out = {};
      for (const [id, token] of Object.entries(vault.items || {})) out[id] = await openOne(token, key);
      return out;
    } catch {
      return {};
    }
  }
  /** 클립보드 복사(https·localhost). 안 되면 false. */
  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // 대체 방식: 아이폰·카톡 안 브라우저는 readonly 칸을 선택하지 못해서 편집 가능한 칸 + 범위 선택으로 복사한다
      const area = document.createElement("textarea");
      area.value = text;
      area.contentEditable = "true";
      area.style.position = "fixed";
      area.style.top = "0";
      area.style.left = "0";
      area.style.opacity = "0";
      area.style.fontSize = "16px"; // 아이폰이 확대하지 않게
      document.body.append(area);
      area.focus();
      area.select();
      area.setSelectionRange(0, text.length);
      let ok = false;
      try { ok = document.execCommand("copy"); } catch { ok = false; }
      area.remove();
      return ok;
    }
  }
  /* ---------- 비밀번호 로그인(2026-12-02 알파) ----------
     login.json = 비밀 문구를 알파가 정한 비밀번호로 잠근 값(publish_site.write_login). 비밀번호로 풀면 비밀 문구가 나온다. */
  let loginMeta;
  async function loadLogin() {
    if (loginMeta === undefined) {
      try {
        const response = await fetch(`login.json?ts=${Date.now()}`, { cache: "no-store" });
        loginMeta = response.ok ? await response.json() : null;
      } catch { loginMeta = null; }
    }
    return loginMeta;
  }
  /** 비밀번호 → 비밀 문구. 로그인 파일이 없거나 비밀번호가 틀리면 null. */
  async function secretFromPassword(password) {
    const meta = await loadLogin();
    return meta ? openToken(meta, password, meta.token) : null;
  }
  const LOGIN_STYLE = `
    .wd-login { border: 1px solid var(--line, #e3e6ee); border-radius: 16px; padding: 20px; width: min(360px, 92vw);
      background: var(--card, #fff); color: var(--ink, #161a24); }
    .wd-login::backdrop { background: rgba(10, 14, 25, .45); }
    .wd-login h2 { margin: 0 0 4px; font-size: 18px; }
    .wd-login p { margin: 0 0 14px; font-size: 13px; color: var(--mute, #687085); }
    .wd-login label { display: grid; gap: 4px; font-size: 13px; font-weight: 700; margin-bottom: 10px; }
    .wd-login input { font: inherit; font-size: 16px; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--line, #e3e6ee);
      background: var(--bg, #f5f6fa); color: inherit; }
    .wd-login .err { color: var(--bad, #e5484d); font-weight: 700; min-height: 1em; margin: 0 0 10px; }
    .wd-login .row { display: flex; gap: 8px; justify-content: flex-end; }
    .wd-login button { font: inherit; font-weight: 700; padding: 9px 16px; border-radius: 10px; cursor: pointer;
      border: 1px solid var(--accent, #4f6bff); background: var(--accent, #4f6bff); color: #fff; }
    .wd-login button.ghost { background: transparent; color: inherit; border-color: var(--line, #e3e6ee); }`;
  /** 로그인 창. {who, password} 또는 null(취소). error 가 있으면 빨간 글로 보여 준다. */
  function askLogin(defaultWho = "", error = "") {
    if (!document.getElementById("wd-login-style")) {
      const style = document.createElement("style");
      style.id = "wd-login-style";
      style.textContent = LOGIN_STYLE;
      document.head.append(style);
    }
    return new Promise((resolve) => {
      const dialog = document.createElement("dialog");
      dialog.className = "wd-login";
      // 이름은 username 칸이라 브라우저 비밀번호 저장(자동 채우기)이 된다
      dialog.innerHTML = `
        <form method="dialog">
          <h2>로그인</h2>
          <p>한 번 로그인하면 이 브라우저에 남아. 판단·의견이 시트에 저장되고 번지·중개사가 보여.</p>
          <label>이름<input name="who" autocomplete="username" list="wd-login-names" required maxlength="20"></label>
          <datalist id="wd-login-names"><option value="알파"></option><option value="유진"></option></datalist>
          <label>비밀번호<input name="password" type="password" autocomplete="current-password" required></label>
          <p class="err"></p>
          <div class="row"><button type="button" class="ghost" value="cancel">취소</button><button type="submit" value="ok">로그인</button></div>
        </form>`;
      const form = dialog.querySelector("form");
      form.who.value = defaultWho;
      dialog.querySelector(".err").textContent = error;
      const finish = (value) => { dialog.close(); dialog.remove(); resolve(value); };
      dialog.querySelector("button.ghost").addEventListener("click", () => finish(null));
      dialog.addEventListener("cancel", (event) => { event.preventDefault(); finish(null); });
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        finish({ who: form.who.value.trim().slice(0, 20), password: form.password.value });
      });
      document.body.append(dialog);
      dialog.showModal();
      (defaultWho ? form.password : form.who).focus();
    });
  }
  /** 시트(구글 스크립트)가 이 비밀 문구를 받아 주는지. true / false(틀림) / null(인터넷·시트 오류). */
  async function sheetAccepts(feedbackUrl, secret) {
    try {
      const response = await fetch(feedbackUrl, { method: "POST", body: JSON.stringify({ secret, action: "list" }) });
      const result = await response.json();
      return Boolean(result.ok);
    } catch {
      return null;
    }
  }
  /**
   * 로그인 창 → 비밀 문구. 비밀번호가 틀리면 창을 다시 띄운다.
   * 예전 긴 비밀 문구를 그대로 넣어도 받는다(시트가 받아 주면 통과).
   * 반환: {who, secret} 또는 null(취소).
   */
  async function login(defaultWho, feedbackUrl) {
    let error = "";
    for (;;) {
      const answer = await askLogin(defaultWho, error);
      if (!answer || !answer.who || !answer.password) return null;
      defaultWho = answer.who;
      const secret = (await secretFromPassword(answer.password)) || answer.password;
      const accepted = await sheetAccepts(feedbackUrl, secret);
      if (accepted) return { who: answer.who, secret };
      error = accepted === null ? "시트에 연결이 안 돼 — 인터넷을 확인하고 다시 눌러 줘" : "비밀번호가 틀렸어 — 다시 넣어 줘";
    }
  }
  /* ---------- 로그인 상태 저장(보드·게시판 같이 씀, 2026-12-02 알파: "로그인 유지시켜줘") ----------
     로그인 전에 열어 둔 다른 탭이 '로그인 안 됨' 상태로 저장해 로그인을 지우던 문제를 막는다:
     저장할 때마다 저장본과 합치고, 다른 탭에서 로그인하면 이 탭도 새로 불러온다. */
  const SYNC_KEY = "wd.sync.v1";
  const readSync = () => { try { return JSON.parse(localStorage.getItem(SYNC_KEY)) || {}; } catch { return {}; } };
  /** sync = {who, secret, pending}. sent = 방금 시트에 보낸 매물ID(대기 목록에서 뺀다). */
  function saveSync(sync, sent = []) {
    const stored = readSync();
    if (!sync.secret && stored.secret) Object.assign(sync, { who: stored.who, secret: stored.secret });
    sync.pending = [...new Set([...(stored.pending || []), ...(sync.pending || [])])].filter((id) => !sent.includes(id));
    try { localStorage.setItem(SYNC_KEY, JSON.stringify(sync)); } catch { /* 저장 공간 없음 */ }
  }
  function watchLogin(sync) {
    window.addEventListener("storage", (event) => {
      if (event.key !== SYNC_KEY) return;
      const next = readSync();
      if (next.secret && next.secret !== sync.secret) location.reload();
    });
  }
  /* ---------- 카톡 복사 글(2026-12-03 알파: 기본정보 → 구역정보 → 추천사유 → 검토필요 순) ----------
     head = 맨 위 줄들, sections = [[제목, 줄들], ...]. 빈 줄·빈 칸은 뺀다. */
  function kakaoText(head, sections) {
    const clean = (lines) => (lines || []).map((line) => String(line ?? "").trim()).filter((line) => line && !/undefined|null/.test(line));
    const blocks = [clean(head).join("\n")];
    for (const [title, lines] of sections) {
      const body = clean(lines);
      if (body.length) blocks.push([`■ ${title}`, ...body.map((line) => (line.startsWith("·") ? line : `· ${line}`))].join("\n"));
    }
    return blocks.filter(Boolean).join("\n\n");
  }
  /** Chatty 메모(소제목 줄 + '- ' 줄)를 좋은 쪽 / 걸리는 쪽으로 나눈다. 소제목에 '좋은·왜·이유'면 좋은 쪽, '걸리·위험·확인·할 일·판단'이면 걸리는 쪽. */
  function splitMemo(memo) {
    const good = [], check = [];
    let bucket = null;
    for (const raw of String(memo || "").split("\n")) {
      const line = raw.trim();
      if (!line || line.startsWith("출처")) continue;
      if (!line.startsWith("-")) {
        bucket = /좋은|왜|이유|장점/.test(line) ? good : /걸리|위험|확인|할 일|판단|주의/.test(line) ? check : null;
        continue;
      }
      if (bucket) bucket.push(line.replace(/^-\s*/, ""));
    }
    return { good, check };
  }
  /* ---------- 중개사 연락처 저장(2026-12-03 알파) ----------
     이름 = "대표이름 중개사 (중개소명)", 전화(여러 개면 다), 주소. 휴대폰 연락처 앱이 읽는 vCard(.vcf) 파일로 받는다. */
  const phonesOf = (text) => String(text || "").split(/\s*[\/,]\s*/).map((p) => p.trim()).filter((p) => /\d{3,}/.test(p));
  const vcardEscape = (text) => String(text || "").replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r?\n/g, "\\n");
  function contactName(realtor) {
    const office = String(realtor.realtor || "").trim(), ceo = String(realtor.realtorCeo || "").trim();
    return ceo ? `${ceo} 중개사${office ? ` (${office})` : ""}` : office || "중개사";
  }
  function vcard(realtor, note = "") {
    const name = contactName(realtor);
    const lines = ["BEGIN:VCARD", "VERSION:3.0", `FN:${vcardEscape(name)}`, `N:${vcardEscape(name)};;;;`];
    if (realtor.realtor) lines.push(`ORG:${vcardEscape(realtor.realtor)}`);
    for (const phone of phonesOf(realtor.realtorPhone)) lines.push(`TEL;TYPE=${phone.startsWith("01") ? "CELL" : "WORK"},VOICE:${phone}`);
    if (realtor.realtorAddress) lines.push(`ADR;TYPE=WORK:;;${vcardEscape(realtor.realtorAddress)};;;;`);
    if (note) lines.push(`NOTE:${vcardEscape(note)}`);
    lines.push("END:VCARD");
    return lines.join("\r\n");
  }
  /** 안드로이드 주소록 '새 연락처' 화면을 칸을 채운 채로 여는 주소(Intent ACTION_INSERT, ContactsContract.Intents.Insert 칸 이름). */
  function androidContactUrl(realtor, note = "") {
    const phones = phonesOf(realtor.realtorPhone);
    const first = phones.find((p) => p.startsWith("01")) || phones[0] || "";
    const second = phones.find((p) => p !== first) || "";
    const typeOf = (phone) => (phone.startsWith("01") ? 2 : 3); // 2 = 휴대폰, 3 = 직장
    const text = (key, value) => (value ? `S.${key}=${encodeURIComponent(value)};` : "");
    return "intent:#Intent;action=android.intent.action.INSERT;type=vnd.android.cursor.dir/raw_contact;"
      + text("name", contactName(realtor))
      + text("phone", first) + (first ? `i.phone_type=${typeOf(first)};` : "")
      + text("secondary_phone", second) + (second ? `i.secondary_phone_type=${typeOf(second)};` : "")
      + text("company", realtor.realtor) + text("postal", realtor.realtorAddress) + text("notes", note) + "end";
  }
  /**
   * 주소록에 추가(2026-12-03 알파: "파일 말고 주소록을 열어서 내용을 넣어 줘").
   * 안드로이드 = 주소록 앱의 새 연락처 화면을 채워서 연다 / 아이폰 = 사파리가 연락처 카드를 띄운다('새로운 연락처 생성' 한 번)
   * / PC = 연락처 파일로 받는다. 돌려주는 값: "android" | "ios" | "file".
   */
  function openContact(realtor, note = "") {
    const agent = navigator.userAgent;
    if (/Android/i.test(agent)) {
      location.href = androidContactUrl(realtor, note);
      return "android";
    }
    const url = URL.createObjectURL(new Blob([vcard(realtor, note)], { type: "text/vcard;charset=utf-8" }));
    if (/iPhone|iPad|iPod/i.test(agent)) {
      location.href = url;
      return "ios";
    }
    const link = document.createElement("a");
    link.href = url;
    link.download = `${contactName(realtor).replace(/[\\/:*?"<>|]/g, "")}.vcf`;
    document.body.append(link);
    link.click();
    setTimeout(() => { URL.revokeObjectURL(url); link.remove(); }, 1500);
    return "file";
  }
  const CONTACT_TOAST = {
    android: "주소록을 열었어 — 내용 확인하고 저장만 눌러",
    ios: "연락처 카드가 열려 — '새로운 연락처 생성'을 눌러",
    file: "PC라 연락처 파일로 받았어 — 휴대폰에서 누르면 주소록에 바로 넣을 수 있어",
  };
  /** 문자 앱 열기 주소 — 휴대폰 번호(01…)가 있을 때만(유선 번호는 문자를 못 받는다). 보내기는 알파가 직접 누른다. */
  function smsLink(realtor, body) {
    const phone = phonesOf(realtor.realtorPhone).find((p) => p.startsWith("01")) || "";
    return phone ? `sms:${phone.replace(/[^0-9+]/g, "")}${/iPhone|iPad/.test(navigator.userAgent) ? "&" : "?"}body=${encodeURIComponent(body)}` : "";
  }
  if (typeof window !== "undefined") window.WDVault = { openVault, openToken, copyText, login, saveSync, watchLogin, kakaoText, splitMemo,
    contactName, phonesOf, vcard, openContact, androidContactUrl, CONTACT_TOAST, smsLink };
  if (typeof module !== "undefined") module.exports = { openVault, openToken, secretFromPassword, androidContactUrl, vcard, contactName };
})();
