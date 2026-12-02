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
  async function hmacKey(secret, salt, iterations) {
    const base = await crypto.subtle.importKey("raw", enc.encode(secret), "PBKDF2", false, ["deriveBits"]);
    const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, base, 256);
    return crypto.subtle.importKey("raw", bits, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  }
  const mac = async (key, data) => new Uint8Array(await crypto.subtle.sign("HMAC", key, data));
  async function openOne(token, key) {
    const raw = b64(token);
    const nonce = raw.slice(0, 16), cipher = raw.slice(16, raw.length - 16), tag = raw.slice(raw.length - 16);
    const expected = (await mac(key, concat(enc.encode("tag"), nonce, cipher))).slice(0, 16);
    if (expected.some((byte, i) => byte !== tag[i])) throw new Error("비밀 문구 불일치");
    const plain = new Uint8Array(cipher.length);
    for (let block = 0; block * 32 < cipher.length; block++) {
      const counter = new Uint8Array([(block >>> 24) & 255, (block >>> 16) & 255, (block >>> 8) & 255, block & 255]);
      const stream = await mac(key, concat(enc.encode("ks"), nonce, counter));
      for (let i = 0; i < 32 && block * 32 + i < cipher.length; i++) plain[block * 32 + i] = cipher[block * 32 + i] ^ stream[i];
    }
    return new TextDecoder().decode(plain);
  }
  /** vault = {salt, iter, items:{id: token}} → {id: 주소}. 비밀 문구가 없거나 틀리면 빈 사전. */
  async function openVault(vault, secret) {
    if (!vault || !secret || !crypto?.subtle) return {};
    try {
      const key = await hmacKey(secret, b64(vault.salt), vault.iter);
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
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.append(area);
      area.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch { ok = false; }
      area.remove();
      return ok;
    }
  }
  if (typeof window !== "undefined") window.WDVault = { openVault, copyText };
  if (typeof module !== "undefined") module.exports = { openVault };
})();
