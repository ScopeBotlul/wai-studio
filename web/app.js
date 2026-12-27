/* WAI Studio – Hauptlogik der Oberfläche */
'use strict';

// ============================================================ Hilfen
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtNum = n => n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? (n / 1e3).toFixed(1) + 'k' : String(n ?? 0);

async function api(path, opts = {}) {
  // Etwas an LoRAs geändert (löschen, Aktivierung, Familie, Vorschau, Import, Download …) → gemerkte Liste verwerfen
  if (opts.method && opts.method !== 'GET' && /^\/api\/(loras(?!\/fav)|import|models|downloads|civitai\/download)/.test(path)) LORAS.clear();
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch { /* leer */ }
  if (!r.ok) {
    let d = data && data.detail;
    // FastAPI-Prüffehler (422): Liste von { loc, msg } → lesbarer Text
    if (Array.isArray(d)) d = d.map(x => x && x.msg ? (Array.isArray(x.loc) && x.loc.length ? x.loc[x.loc.length - 1] + ': ' : '') + x.msg : String(x)).join(' · ');
    else if (d && typeof d === 'object') d = d.message || d.msg || JSON.stringify(d);
    // 405 = der laufende Server kennt die Funktion noch nicht: Update installiert, aber WAI Studio noch nicht neu gestartet
    // 404 „Not Found“ (wörtlich, ohne eigene Meldung) = Adresse gibt es auf dem laufenden Server noch nicht – ebenso
    if (r.status === 405 || (r.status === 404 && d === 'Not Found')) d ='Diese Funktion ist neu – bitte WAI Studio einmal schließen und neu starten, damit das Update vollständig aktiv ist.';
    const err = new Error(d || `HTTP ${r.status}`);
    err.status = r.status;
    throw err;
  }
  return data;
}
const post = (p, body) => api(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) });
const del = p => api(p, { method: 'DELETE' });
// Server neu starten; läuft noch etwas (409), vorher fragen und ggf. erzwingen. false = abgebrochen
async function restartServer() {
  try { await post('/api/restart', {}); } catch (e) {
    if (e.status === 409) {
      if (!await ask(e.message + '\n\nTrotzdem neu starten?', { ok: 'Neu starten', danger: true })) return false;
      try { await post('/api/restart?force=1', {}); } catch { /* Server beendet sich */ }
    } /* sonst: Server beendet sich gerade */
  }
  return true;
}

function toast(msg, type = '') {
  msg = String(msg ?? '');
  // dieselbe Fehlermeldung nicht doppelt stapeln
  if (type === 'err' && $$('#toasts .toast.err').some(x => x.textContent === msg)) return;
  const t = document.createElement('div');
  t.className = 'toast ' + type;
  t.textContent = msg;
  $('#toasts').appendChild(t);
  setTimeout(() => t.remove(), type === 'err' ? 7000 : 3500);
}

function modal(html) {
  $('#modal-body').innerHTML = html;
  $('#modal').classList.remove('hidden');
  return $('#modal-body');
}
let MODAL_GEN = 0;  // zählt jedes Schließen – verspätete Antworten öffnen den Dialog dann nicht wieder
function closeModal() { MODAL_GEN++; $('#modal').classList.add('hidden'); $('#modal-body').innerHTML = ''; }
const modalOpen = () => !$('#modal').classList.contains('hidden');
/* Felder in einem [data-guard]-Bereich geändert? Dann vor dem Schließen per Esc / Klick daneben nachfragen. */
function modalDirty() {
  return $$('#modal-body [data-guard] input, #modal-body [data-guard] textarea, #modal-body input[data-guard], #modal-body textarea[data-guard]')
    .some(el => el.type !== 'checkbox' && el.type !== 'file' && el.value !== el.defaultValue);
}
async function softCloseModal() {
  if (!modalOpen()) return;
  if (modalDirty() && !await ask('Änderungen verwerfen?', { ok: 'Verwerfen', danger: true })) return;
  closeModal();
}
$('#modal-x').onclick = closeModal;
$('#modal').addEventListener('mousedown', e => { if (e.target.id === 'modal') softCloseModal(); });
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  if (modalOpen()) softCloseModal(); else MODAL_GEN++;  // auch ein gerade erst ladender Dialog soll nicht mehr aufgehen
});
// Nicht abgefangene Fehler (z. B. Server-Antwort in einem Klick-Handler) sichtbar machen statt still zu schlucken
window.addEventListener('unhandledrejection', e => {
  const r = e.reason;
  if (!r || r.name === 'AbortError') return;
  toast(r.message || String(r), 'err');
});

/* Eigene Rückfrage statt Browser-confirm()/prompt() (die zeigen „127.0.0.1 meldet …“).
   ask('Bild löschen?', { ok: 'Löschen', danger: true }) → Promise<boolean>
   ask('Name?', { input: 'Vorschlag' })                → Promise<string|null>
   Liegt über einem offenen Dialog; Enter = OK, Esc = Abbrechen. */
function ask(text, { title = '', ok = 'OK', cancel = 'Abbrechen', danger = false, input = null, placeholder = '' } = {}) {
  return new Promise(res => {
    const box = document.createElement('div');
    box.className = 'ask';
    box.innerHTML = `<div class="ask-box" role="dialog">
      ${title ? `<h3>${esc(title)}</h3>` : ''}<div class="ask-text">${esc(text).replace(/\n/g, '<br>')}</div>
      ${input != null ? `<input class="ask-in" value="${esc(input)}" placeholder="${esc(placeholder)}" data-noac>` : ''}
      <div class="ask-btns"><button class="btn" data-r="0">${esc(cancel)}</button>
        <button class="btn ${danger ? 'danger solid' : 'primary'}" data-r="1">${esc(ok)}</button></div></div>`;
    document.body.appendChild(box);
    const inp = $('.ask-in', box);
    const done = v => {
      window.removeEventListener('keydown', key, true); box.remove();
      res(input != null ? (v ? inp.value.trim() || null : null) : v);
    };
    const key = e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(false); }
      else if (e.key === 'Enter') {  // Enter folgt dem fokussierten Knopf („Abbrechen“ bricht ab), sonst OK
        e.preventDefault(); e.stopPropagation();
        const a = document.activeElement;
        done(a && box.contains(a) && a.dataset.r != null ? a.dataset.r === '1' : true);
      }
      else if (e.target !== inp) e.stopPropagation();  // nichts anderes auslösen, solange die Frage offen ist
    };
    window.addEventListener('keydown', key, true);
    box.addEventListener('mousedown', e => { if (e.target === box) done(false); });
    $$('[data-r]', box).forEach(b => b.onclick = () => done(b.dataset.r === '1'));
    (inp || $('[data-r="1"]', box)).focus();
    if (inp) inp.select();
  });
}

function fileToDataURL(file) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });
}
async function urlToDataURL(url) { return fileToDataURL(await (await fetch(url)).blob()); }
function loadImage(src) {
  return new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = src; });
}
async function shrinkDataURL(src, max = 768) {
  const img = await loadImage(src);
  const s = Math.min(1, max / Math.max(img.width, img.height));
  const c = document.createElement('canvas');
  c.width = Math.round(img.width * s); c.height = Math.round(img.height * s);
  c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL('image/jpeg', 0.92);
}
function sanitizeHTML(html) {
  const doc = new DOMParser().parseFromString(html || '', 'text/html');
  const ok = new Set(['P', 'BR', 'STRONG', 'B', 'EM', 'I', 'U', 'UL', 'OL', 'LI', 'H1', 'H2', 'H3', 'H4', 'A', 'SPAN', 'CODE', 'PRE', 'BLOCKQUOTE', 'HR']);
  const walk = node => {
    [...node.children].forEach(el => {
      walk(el);
      if (!ok.has(el.tagName)) { el.replaceWith(...el.childNodes); return; }
      const href = el.getAttribute('href');
      [...el.attributes].forEach(a => el.removeAttribute(a.name));
      if (el.tagName === 'A' && href && /^https?:/i.test(href)) { el.setAttribute('href', href); el.setAttribute('target', '_blank'); el.setAttribute('rel', 'noopener'); }
    });
  };
  walk(doc.body);
  return doc.body.innerHTML;
}

let OPTIONS = null, CONFIG = null;
const SIZES = [
  ['1:1', 1024, 1024], ['Hoch 832×1216', 832, 1216], ['Quer 1216×832', 1216, 832], ['Hoch 896×1152', 896, 1152],
  ['Quer 1152×896', 1152, 896], ['Hoch 768×1344', 768, 1344], ['Quer 1344×768', 1344, 768], ['Kino 1536×640', 1536, 640],
];

// SDXL kennt nur ca. 1 Megapixel – darüber verdoppelt es Figuren, Arme und Beine. Hinweis + Umrechnung auf
// Grundgröße mit Hires-Fix (gleiches Seitenverhältnis, fast dieselbe Endgröße).
const SIZE_WARN_PX = 1.3e6;
function sizeWarn(id) {
  const el = $('#' + id + '-sizewarn'), hires = $('#' + id + '-hires');
  if (!el || !hires) return;  // nur Text → Bild: bei Bild → Bild gibt das Eingabebild den Aufbau vor
  const w = +$('#' + id + '-width').value, h = +$('#' + id + '-height').value;
  if (!(w > 0 && h > 0) || w * h <= SIZE_WARN_PX) { el.hidden = true; return; }
  const r = w / h, s64 = v => Math.max(512, Math.round(v / 64) * 64);
  const bw = s64(Math.sqrt(1.05e6 * r)), bh = s64(bw / r);
  const f = Math.min(2.5, Math.max(1.1, Math.round(Math.max(w / bw, h / bh) * 20) / 20));
  el.hidden = false;
  el.innerHTML = `⚠ ${w}×${h} ist zu groß für SDXL (${(w * h / 1e6).toFixed(1)} MP, trainiert auf ca. 1 MP) – ` +
    `Figuren, Arme und Beine werden dabei oft doppelt gemalt. <button class="btn small" type="button">Auf ${bw}×${bh} + ` +
    `Hires-Fix ×${f} umstellen</button><span class="hint">Ergebnis ca. ${Math.round(bw * f / 8) * 8}×${Math.round(bh * f / 8) * 8}</span>`;
  el.querySelector('button').onclick = () => {
    $('#' + id + '-width').value = bw; $('#' + id + '-height').value = bh;
    hires.checked = true; hires.dispatchEvent(new Event('change', { bubbles: true }));
    setNum(id + '-hscale', f); $('#' + id + '-hscale').dispatchEvent(new Event('input', { bubbles: true }));
    const d = hires.closest('details'); if (d) d.open = true;
    $('#' + id + '-width').oninput();
    toast(`Grundgröße ${bw}×${bh}, Hires-Fix ×${f} aktiviert`, 'ok');
  };
}

// ============================================================ Tabs
/* Scroll-Stelle im Hauptbereich merken: alle Bereiche teilen sich <main> als Scroll-Fläche – ohne Merken landet man
   nach einem Abstecher (z. B. LoRA-Browser → „→ Prompt“ → zurück) irgendwo, meist ganz oben. */
function mainAnchor(within, sel = null) {
  const m = $('main'); if (!m) return null;
  const r = m.getBoundingClientRect();
  let el = document.elementFromPoint(r.left + Math.min(r.width / 2, 400), r.top + 40);
  if (el && sel) el = el.closest(sel);
  if (!el || (within && !within.contains(el))) el = null;
  return { top: m.scrollTop, el, off: el ? el.getBoundingClientRect().top - r.top : 0 };
}
function mainRestore(a) {
  const m = $('main'); if (!m || !a) return;
  m.scrollTop = a.top;
  if (!a.el?.isConnected) return;
  let want = m.scrollTop;
  const fix = () => {
    if (Math.abs(m.scrollTop - want) > 2 || !a.el.isConnected) return;  // inzwischen woanders hingescrollt → nicht dazwischenfunken
    m.scrollTop += a.el.getBoundingClientRect().top - m.getBoundingClientRect().top - a.off;
    want = m.scrollTop;
  };
  fix();
  requestAnimationFrame(() => { fix(); requestAnimationFrame(fix); });  // Kartenhöhen stehen erst nach dem Zeichnen fest
}
const TAB_POS = {};

function showTab(name) {
  if (!document.getElementById('tab-' + name)) return;
  if (location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
  const prev = $('.tab.active')?.id.replace('tab-', '');
  if (prev && prev !== name) TAB_POS[prev] = mainAnchor($('#tab-' + prev));
  $$('#nav button').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  $$('.tab').forEach(t => t.classList.toggle('active', t.id === 'tab-' + name));
  if (prev !== name) mainRestore(TAB_POS[name] || { top: 0 });
  if (name === 'gallery' && !GAL.loaded) GAL.load(true);
  if (name === 'updates') UPD.refresh();
  if (name === 'chat') CHAT.open();
  if (name === 'browser') { if (BR.loaded) BR.syncMarks(); else BR.search(true); }
  if (name === 'booru' && window.BB) BB.ensure();
  if (name === 'comic') window.Comic && Comic.render();
}
$$('#nav button').forEach(b => {
  b.onclick = () => showTab(b.dataset.tab);
  // Tooltip mit dem Namen – im schmalen Fenster zeigt die Leiste nur die Symbole
  if (!b.title) b.title = [...b.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
});
window.addEventListener('hashchange', () => { const t = location.hash.slice(1); if (t && t !== activeTab()) showTab(t); });
const activeTab = () => $('.tab.active').id.replace('tab-', '');

// ============================================================ Generierungs-Panel
const GEN = {}; // pro Panel: { loras: [], ip: [], cn: null }
window.GEN = GEN;  // für prompt.js (LoRA-Trigger beim Sortieren und Hervorheben) – const landet nicht auf window

function slider(id, label, min, max, step, val) {
  return `<div class="slider"><span>${label}</span>
    <input type="range" id="${id}" min="${min}" max="${max}" step="${step}" value="${val}">
    <input type="number" id="${id}-n" min="${min}" max="${max}" step="${step}" value="${val}"></div>`;
}
function bindSliders(root) {
  $$('.slider', root).forEach(s => {
    const [r, n] = $$('input', s);
    r.oninput = () => n.value = r.value;
    n.oninput = () => r.value = n.value;
  });
}
const num = id => parseFloat($('#' + id + '-n')?.value ?? $('#' + id).value);
const setNum = (id, v) => { if ($('#' + id)) $('#' + id).value = v; if ($('#' + id + '-n')) $('#' + id + '-n').value = v; };

function genPanelHTML(id, i2i = false) {
  const styles = (OPTIONS.styles || []).map((s, i) => `<option value="${i}">${esc(s.name)}</option>`).join('');
  const samplers = OPTIONS.samplers.map(s => `<option>${s}</option>`).join('');
  const sizes = SIZES.map(([l, w, h]) => `<button data-w="${w}" data-h="${h}">${l}</button>`).join('');
  const ips = Object.entries(OPTIONS.ip_adapters).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
  const cns = Object.entries(OPTIONS.controlnets).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
  return `
  <div class="card">
    ${PromptUI.panelHTML(id)}
    <div class="row wrap">
      <label class="chk"><input type="checkbox" id="${id}-quality" checked> Qualitäts-Tags</label>
      <select id="${id}-style"><option value="">Kein Stil-Preset</option>${styles}</select>
    </div>
    <label>Negativ-Prompt <textarea id="${id}-negative" rows="3"></textarea></label>
  </div>
  <div class="card">
    <h4>LoRAs <button class="btn small" id="${id}-lora-add">+ LoRA hinzufügen</button></h4>
    <div class="lora-chips" id="${id}-loras"></div>
  </div>
  ${i2i ? '' : Regions.html(id)}
  <!-- Größe, Anzahl, Seed: wandern beim Start nach rechts unter den Generieren-Knopf (initOutput) -->
  <div class="quickset" id="${id}-quickset">
    <div class="sizes" id="${id}-sizes">${sizes}</div>
    <div class="row wrap qs-row">
      <label>Breite <input type="number" id="${id}-width" value="832" step="64" min="512" max="2048"></label>
      <button class="btn small" id="${id}-swap" title="Hoch ↔ Quer tauschen">⇄</button>
      <label>Höhe <input type="number" id="${id}-height" value="1216" step="64" min="512" max="2048"></label>
      <label>Anzahl <input type="number" id="${id}-batch" value="1" min="1" max="16" style="width:58px"></label>
      <label>Seed <input type="number" id="${id}-seed" value="-1" style="width:120px" title="-1 = jedes Mal zufällig"></label>
      <button class="btn small" id="${id}-dice" title="Seed auf Zufall (-1) stellen">🎲 Zufall</button>
      <button class="btn small" id="${id}-recycle" title="Seed des letzten Bildes wiederverwenden">♻ Letzter</button>
    </div>
    <div class="size-warn" id="${id}-sizewarn" hidden></div>
  </div>
  <details data-sum="sampler"><summary>Sampler & Schritte <span class="sum-state" id="${id}-sum-sampler"></span></summary>
    <label>Sampler <select id="${id}-sampler">${samplers}</select></label>
    ${slider(id + '-steps', 'Schritte', 5, 80, 1, 28)}
    ${slider(id + '-cfg', 'CFG-Skala', 1, 15, 0.5, 6)}
  </details>
  ${i2i ? '' : `
  <details data-sum="hires"><summary>Hires-Fix (Hochskalieren + Details) <span class="sum-state" id="${id}-sum-hires"></span></summary>
    <label class="chk"><input type="checkbox" id="${id}-hires"> Aktivieren</label>
    ${slider(id + '-hscale', 'Faktor', 1.1, 2.5, 0.05, 1.5)}
    ${slider(id + '-hden', 'Denoise', 0.1, 0.8, 0.05, 0.4)}
    ${slider(id + '-hsteps', 'Schritte', 5, 50, 1, 15)}
  </details>`}
  <details data-sum="face"><summary>Gesichts-Fix (wie ADetailer) <span class="sum-state" id="${id}-sum-face"></span></summary>
    <label class="chk"><input type="checkbox" id="${id}-face"> Aktivieren <span class="info" title="Findet nach dem Generieren alle Gesichter, malt jedes in hoher Auflösung neu und setzt es nahtlos ein – schärfere Augen und Gesichter, besonders bei kleinen Figuren. Mit Bereichen bekommt jedes Gesicht den Prompt und die LoRAs seines Bereichs.">ⓘ Was ist das?</span></label>
    ${slider(id + '-fden', 'Denoise', 0.1, 0.8, 0.05, 0.4)}
    ${slider(id + '-fconf', 'Erkennung ab', 0.1, 0.9, 0.05, 0.3)}
    ${slider(id + '-fpad', 'Rand (px)', 0, 128, 8, 32)}
    <label>Zusatz-Prompt fürs Gesicht <input type="text" id="${id}-fprompt" placeholder="optional, z. B. detailed eyes, smile"></label>
  </details>
  <details data-sum="ip"><summary>IP-Adapter (Referenzbild für Stil/Charakter) <span class="sum-state" id="${id}-sum-ip"></span></summary>
    <div class="row wrap"><input type="file" id="${id}-ip-file" accept="image/*" multiple hidden>
      <button class="btn small" id="${id}-ip-add">+ Referenzbild</button>
      <select id="${id}-ip-variant">${ips}</select></div>
    <div class="out-thumbs" id="${id}-ip-list"></div>
    ${slider(id + '-ip-scale', 'Stärke', 0, 1, 0.05, 0.35)}
    <div class="hint">Empfohlen 0,3–0,45 – höhere Werte übersättigen bei Anime-Modellen. Erster Einsatz lädt ~3,5 GB.</div>
  </details>
  ${i2i ? '' : `
  <details data-sum="cn"><summary>ControlNet (Pose, Skizze, Kanten, Tiefe) <span class="sum-state" id="${id}-sum-cn"></span></summary>
    <div class="row wrap">
      <select id="${id}-cn-type"><option value="">Aus</option>${cns}</select>
      <button class="btn small" id="${id}-cn-pose0" title="Pose als Strichmännchen zusammenstellen – schaltet ControlNet „Pose“ ein">🕺 Pose-Editor</button></div>
    <div class="cn-body" id="${id}-cn-body">
    <div class="row wrap"><select id="${id}-cn-pre">
        <option value="none">Bild direkt verwenden</option><option value="canny">Kanten erkennen (Canny)</option>
        <option value="invert">Invertieren (schwarze Linien → weiß)</option><option value="depth">Tiefenkarte berechnen</option>
      </select></div>
    <div class="row wrap"><input type="file" id="${id}-cn-file" accept="image/*" hidden>
      <button class="btn small" id="${id}-cn-add">Steuerbild wählen</button>
      <button class="btn small" id="${id}-cn-pose" title="Pose als Strichmännchen zusammenstellen – Gelenke ziehen, mehrere Figuren">🕺 Pose-Editor</button>
      <button class="btn small" id="${id}-cn-prev">Vorschau</button>
      <button class="btn small" id="${id}-cn-clear">Entfernen</button></div>
    <div class="out-thumbs" id="${id}-cn-img"></div>
    ${slider(id + '-cn-scale', 'Stärke', 0, 1.5, 0.05, 0.7)}
    ${slider(id + '-cn-start', 'Start', 0, 1, 0.05, 0)}
    ${slider(id + '-cn-end', 'Ende', 0, 1, 0.05, 1)}
    <div class="hint">Skizze: Lineart (weiß auf schwarz) · Pose: OpenPose-Strichmännchen – am einfachsten mit dem 🕺 Pose-Editor · erster Einsatz lädt ~2,5–5 GB.</div>
    </div>
  </details>`}`;
}

/* Rückgängig/Wiederholen (Strg+Z / Strg+Y bzw. Strg+Umschalt+Z) für Prompt → Bild und Bild → Bild:
   Prompt-Felder, Negativ-Prompt, LoRAs (inkl. Gewicht, Bereiche) und alle Einstellungen des Panels.
   Der Zustand wird regelmäßig verglichen; ist er nach einer Änderung kurz stabil, kommt er in den Verlauf –
   so zählt eine LoRA entfernen, „Einstellungen übernehmen“ oder ein Schwung Tippen als je ein Schritt. */
const UNDO = {
  h: {},  // id → { list: [JSON], i, pending, busy }
  TABS: { txt2img: 't2i', img2img: 'i2i', photochar: 'pc' },
  snap(id) {
    const root = GEN[id]?.root; if (!root) return null;
    const vals = {};
    $$('textarea[id], select[id], input[id]', root).forEach(el => {
      if (!el.id.startsWith(id + '-') || el.type === 'file') return;
      vals[el.id] = el.type === 'checkbox' || el.type === 'radio' ? el.checked : el.value;
    });
    const g = GEN[id];
    return JSON.stringify({ mode: PromptUI.mode(id), vals, loras: g.loras.map(({ loading, ...l }) => l), regions: g.regions || null, regOn: !!g.regOn });
  },
  apply(id, s) {
    const st = JSON.parse(s), g = GEN[id], root = g.root;
    this.h[id].busy = true;
    try {
      PromptUI.setMode(id, st.mode);
      Object.entries(st.vals).forEach(([k, v]) => {
        const el = $('#' + k, root); if (!el) return;
        if (el.type === 'checkbox' || el.type === 'radio') el.checked = v; else el.value = v;
      });
      PromptUI.write(id, PromptUI.read(id));  // Feldhöhen anpassen
      g.loras = st.loras; g.regions = st.regions || g.regions; g.regOn = st.regOn;
      renderLoraChips(id);
      try { Regions.render(id); } catch { /* ohne Bereiche */ }
      $('#' + id + '-width')?.oninput?.();
    } finally { this.h[id].busy = false; }
  },
  init(id) {
    this.h[id] = { list: [this.snap(id)], i: 0, pending: null };
    setInterval(() => this.tick(id), 400);
  },
  commit(id, s) {
    const h = this.h[id];
    if (s === h.list[h.i]) return;
    h.list = h.list.slice(0, h.i + 1); h.list.push(s);
    if (h.list.length > 100) h.list.shift();
    h.i = h.list.length - 1;
  },
  tick(id) {
    const h = this.h[id]; if (!h || h.busy) return;
    const s = this.snap(id);
    if (s === h.list[h.i]) { h.pending = null; return; }
    if (s === h.pending) this.commit(id, s);  // seit dem letzten Blick unverändert → als Schritt merken
    else h.pending = s;
  },
  step(id, dir) {
    const h = this.h[id]; if (!h) return;
    this.commit(id, this.snap(id));  // noch nicht übernommene Änderung zuerst sichern
    const j = h.i + dir;
    if (j < 0 || j >= h.list.length) return toast(dir < 0 ? 'Nichts mehr rückgängig zu machen' : 'Nichts zum Wiederholen');
    h.i = j; h.pending = null;
    this.apply(id, h.list[j]);
  },
  key(e) {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    const k = e.key.toLowerCase();
    const redo = k === 'y' || (k === 'z' && e.shiftKey);
    if (k !== 'z' && !redo) return;
    const id = this.TABS[activeTab()];
    if (!id || !GEN[id] || !$('#modal')?.classList.contains('hidden')) return;
    const t = e.target;  // in fremden Eingabefeldern (z. B. Suche) die normale Rückgängig-Funktion lassen
    if (t !== document.body && !GEN[id].root.contains(t) && !t.closest?.('#tab-' + activeTab())) return;
    e.preventDefault();
    this.step(id, redo ? 1 : -1);
  },
};
document.addEventListener('keydown', e => UNDO.key(e), true);
// Strg+A in Galerie und LoRA-Browser (Installiert): alles auswählen. In Textfeldern markiert es weiter den Text.
document.addEventListener('keydown', e => {
  if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== 'a' || !$('#modal').classList.contains('hidden')) return;
  if (document.activeElement?.matches('textarea, [contenteditable=true], input:not([type=range]):not([type=checkbox])')) return;
  const t = activeTab();
  if (t === 'gallery') { e.preventDefault(); GAL.selAll(); }
  else if (t === 'browser' && BR.selAll()) e.preventDefault();
});
// Neu laden: Im App-Fenster (pywebview) sind die Browser-Tasten abgeschaltet – F5 / Strg+R selbst umsetzen
document.addEventListener('keydown', e => {
  if (e.key === 'F5' || ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'r')) { e.preventDefault(); location.reload(); }
}, true);

/* ⓘ-Hilfen: Klick zeigt den Text als Blase (vorher nur Tooltip beim Warten mit der Maus). Steht das ⓘ in einem
   <label>, darf der Klick das Häkchen nicht umschalten. Klick daneben oder Esc schließt. */
const InfoTip = {
  el: null, cur: null,
  show(t) {
    if (this.cur === t) return this.hide();
    this.hide();
    const text = t.dataset.help || t.title; if (!text) return;
    if (t.title) { t.dataset.help = t.title; t.removeAttribute('title'); }  // sonst erscheint zusätzlich der Tooltip
    const b = this.el = document.createElement('div');
    b.className = 'info-pop'; b.textContent = text;
    document.body.appendChild(b);
    const r = t.getBoundingClientRect(), w = b.offsetWidth, h = b.offsetHeight;
    b.style.left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8)) + 'px';
    b.style.top = (r.bottom + 6 + h > innerHeight - 8 ? Math.max(8, r.top - h - 6) : r.bottom + 6) + 'px';
    this.cur = t; t.classList.add('open');
  },
  hide() { this.el?.remove(); this.el = null; this.cur?.classList.remove('open'); this.cur = null; },
};
document.addEventListener('click', e => {
  const t = e.target.closest('.info');
  if (t && (t.title || t.dataset.help)) { e.preventDefault(); e.stopPropagation(); return InfoTip.show(t); }
  if (InfoTip.el && !e.target.closest('.info-pop')) InfoTip.hide();
}, true);
document.addEventListener('keydown', e => { if (e.key === 'Escape' && InfoTip.el) { InfoTip.hide(); e.stopPropagation(); } }, true);
addEventListener('scroll', () => InfoTip.hide(), true);

function initGenPanel(id, container, i2i = false) {
  GEN[id] = { loras: [], ip: [], cn: null, lastSeed: -1, root: container };
  container.innerHTML = genPanelHTML(id, i2i);
  setTimeout(() => UNDO.init(id), 2500);  // erst nach dem Wiederherstellen der letzten Sitzung mitschreiben
  bindSliders(container);
  PromptUI.bindPanel(id);
  $('#' + id + '-negative').value = OPTIONS.default_negative || '';
  const markSize = () => {
    $$('#' + id + '-sizes button').forEach(b =>
      b.classList.toggle('active', +b.dataset.w === +$('#' + id + '-width').value && +b.dataset.h === +$('#' + id + '-height').value));
    sizeWarn(id);
  };
  $$('#' + id + '-sizes button').forEach(b => b.onclick = () => {
    $('#' + id + '-width').value = b.dataset.w; $('#' + id + '-height').value = b.dataset.h; markSize();
  });
  $('#' + id + '-width').oninput = $('#' + id + '-height').oninput = markSize;
  $('#' + id + '-swap').onclick = () => {
    const w = $('#' + id + '-width'), h = $('#' + id + '-height'); [w.value, h.value] = [h.value, w.value]; markSize();
  };
  markSize();
  $('#' + id + '-dice').onclick = () => $('#' + id + '-seed').value = -1;
  $('#' + id + '-recycle').onclick = () => $('#' + id + '-seed').value = GEN[id].lastSeed;
  $('#' + id + '-lora-add').onclick = () => openLoraPicker(l => addLora(id, l));
  renderLoraChips(id);
  container.addEventListener('input', () => updateSums(id));
  container.addEventListener('change', () => updateSums(id));

  // IP-Adapter
  $('#' + id + '-ip-add').onclick = () => $('#' + id + '-ip-file').click();
  $('#' + id + '-ip-file').onchange = async e => {
    for (const f of e.target.files) GEN[id].ip.push(await shrinkDataURL(await fileToDataURL(f), 768));
    GEN[id].ip = GEN[id].ip.slice(-4); e.target.value = ''; renderIP(id);
  };
  // ControlNet
  if (!i2i) {
    $('#' + id + '-cn-add').onclick = () => $('#' + id + '-cn-file').click();
    $('#' + id + '-cn-file').onchange = async e => {
      if (e.target.files[0]) {
        GEN[id].cn = await shrinkDataURL(await fileToDataURL(e.target.files[0]), 1536); GEN[id].pose = null;
        if (!$('#' + id + '-cn-type').value) $('#' + id + '-cn-type').value = 'canny';
        renderCN(id);
      }
      e.target.value = '';
    };
    Regions.init(id);
    $('#' + id + '-cn-clear').onclick = () => { GEN[id].cn = null; GEN[id].pose = null; renderCN(id); };
    $('#' + id + '-cn-pose').onclick = $('#' + id + '-cn-pose0').onclick = () => PoseEditor.open(id);
    $('#' + id + '-cn-type').addEventListener('change', () => renderCN(id));
    $('#' + id + '-cn-prev').onclick = async () => {
      if (!GEN[id].cn) return toast('Erst ein Steuerbild wählen.', 'err');
      try {
        const r = await post('/api/control-preview', { image: GEN[id].cn, preprocess: $('#' + id + '-cn-pre').value });
        modal(`<h3>ControlNet-Vorschau</h3><img src="${r.image}" style="max-width:100%">`);
      } catch (e) { toast(e.message, 'err'); }
    };
    renderCN(id);
  }
  keepHires(id);
  updateSums(id);
}

/* Hires-Fix (an/aus, Faktor, Denoise, Schritte) über einen Neustart hinweg merken */
function keepHires(id) {
  const box = $('#' + id + '-hires');
  if (!box) return;
  const keys = ['hscale', 'hden', 'hsteps'], k = 'wai-hires-' + id;
  try {
    const v = JSON.parse(localStorage.getItem(k) || 'null');
    if (v) { box.checked = !!v.on; keys.forEach(n => { if (v[n] != null) setNum(id + '-' + n, v[n]); }); }
  } catch { /* kaputter Eintrag: Standard */ }
  const save = () => localStorage.setItem(k, JSON.stringify({ on: box.checked, ...Object.fromEntries(keys.map(n => [n, num(id + '-' + n)])) }));
  box.addEventListener('change', save);
  keys.forEach(n => [$('#' + id + '-' + n), $('#' + id + '-' + n + '-n')].forEach(el => el && el.addEventListener('change', save)));
}

function renderIP(id) {
  $('#' + id + '-ip-list').innerHTML = GEN[id].ip.map((s, i) => `<img src="${s}" title="Klicken zum Entfernen" data-i="${i}">`).join('');
  $$('#' + id + '-ip-list img').forEach(im => im.onclick = () => { GEN[id].ip.splice(+im.dataset.i, 1); renderIP(id); });
  document.dispatchEvent(new CustomEvent('ip-changed', { detail: id }));
  updateSums(id);
}
function renderCN(id) {
  $('#' + id + '-cn-img').innerHTML = GEN[id].cn ? `<img src="${GEN[id].cn}" ${GEN[id].pose ? 'title="Klicken: Pose bearbeiten" style="cursor:pointer"' : ''}>` : '';
  const im = $('#' + id + '-cn-img img'); if (im && GEN[id].pose) im.onclick = () => PoseEditor.open(id);
  // Einstellungen erst zeigen, wenn ControlNet an ist oder ein Steuerbild da ist
  const body = $('#' + id + '-cn-body');
  if (body) body.classList.toggle('hidden', !$('#' + id + '-cn-type').value && !GEN[id].cn);
  updateSums(id);
}

/* Zugeklappte Abschnitte zeigen in der Überschrift, was darin aktiv ist. */
function updateSums(id) {
  const set = (k, text, on = !!text) => { const el = $(`#${id}-sum-${k}`); if (el) { el.textContent = text ? '· ' + text : ''; el.classList.toggle('on', on); } };
  if ($(`#${id}-sampler`)) set('sampler', `${$(`#${id}-sampler`).value} · ${num(id + '-steps')} Schritte · CFG ${num(id + '-cfg')}`, false);
  if ($(`#${id}-hires`)) set('hires', $(`#${id}-hires`).checked ? `aktiv · ×${num(id + '-hscale')}` : '');
  if ($(`#${id}-face`)) set('face', $(`#${id}-face`).checked ? `aktiv · Denoise ${num(id + '-fden')}` : '');
  if (GEN[id]) set('ip', GEN[id].ip.length ? `${GEN[id].ip.length} Bild${GEN[id].ip.length > 1 ? 'er' : ''} · Stärke ${num(id + '-ip-scale')}` : '');
  const ct = $(`#${id}-cn-type`);
  if (ct) set('cn', ct.value ? `${ct.selectedOptions[0].textContent.split(/[(–-]/)[0].trim()} · ${GEN[id].cn ? 'Bild ✓' : 'Steuerbild fehlt'}` : '');
}

/* Passt eine LoRA zum aktiven Checkpoint? WAI und NoobAI basieren beide auf Illustrious –
   LoRAs funktionieren meist in beide Richtungen, am besten aber auf dem Modell, für das sie trainiert wurden. */
const FAM_NAME = { wai: 'WAI', noobai: 'NoobAI', beide: 'WAI + NoobAI', pony: 'Pony', sdxl: 'SDXL', unbekannt: '?' };
function loraCompat(l) {
  if (l.foreign) {  // andere Bauart oder kaputte Datei – mit WAI gar nicht nutzbar
    const label = { 'SD1.x': 'SD 1.5', defekt: 'defekt', andere: 'kein SDXL' }[l.arch] || l.arch;
    const tip = l.arch === 'defekt' ? 'Datei ist beschädigt oder unvollständig' : `Andere Bauart (${label}, z. B. Flux) – funktioniert mit WAI nicht`;
    return { cls: 'bad', tip, label, html: `<span class="fam bad" title="${esc(tip)}">✗ ${esc(label)}</span>` };
  }
  const eff = l.compat || l.family || 'unbekannt';
  const ck = MODELS.fam || null;
  const label = FAM_NAME[eff] || eff;
  let cls = 'unk', tip = `Trainiert für: ${label}${l.compat ? ' (manuell markiert)' : ''}`;
  if (!ck) cls = 'unk';
  else if (eff === 'beide' || eff === ck) { cls = 'ok'; tip += ' – passt zum aktiven Modell'; }
  else if (['wai', 'noobai'].includes(ck) && ['wai', 'noobai'].includes(eff)) {
    cls = 'mid'; tip += ` – auf ${FAM_NAME[ck]} meist kompatibel (beide basieren auf Illustrious)`;
  } else if (['wai', 'noobai'].includes(ck) && ['pony', 'sdxl'].includes(eff)) { cls = 'bad'; tip += ` – passt nicht gut zu ${FAM_NAME[ck]}`; }
  else if (ck === 'andere' && ['wai', 'noobai', 'pony'].includes(eff)) { cls = 'bad'; tip += ' – aktives Modell ist kein WAI/NoobAI'; }
  else tip += ' – Kompatibilität unbekannt';
  const sym = { ok: '✓', mid: '≈', bad: '✗', unk: '' }[cls];
  return { cls, tip, label, html: `<span class="fam ${cls}" title="${esc(tip)}">${sym ? sym + ' ' : ''}${esc(label)}</span>` };
}

function renderLoraChips(id) {
  queueMicrotask(() => PromptUI.paintAll(id));  // LoRA-Tags in den Prompt-Feldern neu hervorheben
  const el = $('#' + id + '-loras');
  if (!GEN[id].loras.length) { el.innerHTML = '<span class="hint">Keine LoRAs aktiv – füge welche aus deiner Sammlung hinzu.</span>'; return; }
  el.innerHTML = GEN[id].loras.map((l, i) => {
    const a = l.act, vars = a?.variants || [];
    const tr = [...new Map((l.trigger || []).map(t => [PromptUI.norm(t), t])).values()];
    const regs = GEN[id].regOn && GEN[id].regions?.length ? GEN[id].regions : null;
    const m = LORAS.data?.find(x => x.name === l.name);  // Favorit steht in der installierten Liste
    const fav = m ? (m.external || m.foreign ? null : !!m.fav) : (l.fav ?? false);
    const lt = a ? activationTags(lookFlags(l)) : { body: [], outfit: [] };
    return `
    <div class="lora-chip${l.off ? ' off' : ''}" data-i="${i}" style="--lc:${PromptUI.loraColor(i)}">
      ${LPREV.url(l) ? `<img src="${LPREV.url(l)}">` : '<div class="noimg"></div>'}
      <div class="nm" title="${esc(l.name)}">${fav == null ? '' : `<button data-a="fav" class="cfav${fav ? ' on' : ''}" title="${fav ? 'Favorit entfernen' : 'Als Favorit markieren – steht dann in „LoRA hinzufügen“ und im Browser vorne'}">${fav ? '★' : '☆'}</button>`}${esc(l.title || l.name)} ${loraCompat(l).html}</div>
      <input type="range" min="-1" max="2" step="0.05" value="${l.weight}">
      <input type="number" min="-2" max="3" step="0.05" value="${l.weight}">
      <button data-a="off" class="pw${l.off ? '' : ' on'}" title="${l.off ? 'Aus – wird beim Generieren nicht verwendet. Klick: wieder einschalten' : 'An – Klick: für die Generierung ausschalten, ohne sie zu entfernen (Trigger und Tags kommen solange aus dem Prompt)'}" ${l.loading ? 'disabled' : ''}><i></i></button>
      <button data-a="del" title="Entfernen (eingefügte Tags werden mit entfernt)">✕</button>
      <div class="act">${l.loading ? '⏳ ermittle Aktivierungs-Prompt …' : `
        ${regs ? `<label class="who" style="--rc:${l.region != null && regs[l.region] ? Regions.COLORS[l.region] : 'var(--muted)'}" title="Für wen gilt diese LoRA? Bei einer Person wirkt sie nur in deren Bereich – so vermischen sich die Figuren nicht.">👤 <select data-a="reg">
          <option value="">Ganzes Bild</option>${regs.map((r, k) => `<option value="${k}" ${l.region === k ? 'selected' : ''}>Person ${k + 1}${Regions.label(id, k) ? ' · ' + esc(Regions.label(id, k)) : ''}</option>`).join('')}</select></label>` : ''}
        <span class="trg">${tr.length ? tr.map(t => `<span class="tg" title="Trigger-Wort – aktiviert die LoRA">${esc(t)}</span>`).join('') : '<i title="Diese LoRA wirkt ohne Trigger-Wort">ohne Trigger</i>'}</span>
        ${vars.length ? `<label class="opt" title="Outfit / Variante der LoRA">Outfit <select data-a="var">${['<option value="-1">keins</option>', ...vars.map((v, k) =>
          `<option value="${k}" ${k === l.variant ? 'selected' : ''} title="${esc(v.trigger.join(', '))}">${esc(v.name)}</option>`)].join('')}</select></label>` : ''}
        ${lt.body.length ? `<button class="tog${l.withBody ? ' on' : ''}" data-a="body" title="Aussehen mit einfügen: ${esc(lt.body.join(', '))}">${l.withBody ? '✓ ' : '+ '}Aussehen</button>` : ''}
        ${lt.outfit.length ? `<button class="tog${l.withOutfit ? ' on' : ''}" data-a="outfit" title="Kleidung mit einfügen: ${esc(lt.outfit.join(', '))}">${l.withOutfit ? '✓ ' : '+ '}Kleidung</button>` : ''}
        <span class="sp"></span>
        ${l.hints?.note ? `<span class="ic" title="${esc(`Hinweis des Erstellers${l.hints.weight != null ? ` (empfohlenes Gewicht ${l.hints.weight})` : ''}${l.hints.no_quality ? ' – ohne Qualitäts-Tags' : ''}:\n${l.hints.note}`)}">ⓘ</span>` : ''}
        <button class="ic" data-a="edit" title="Aktivierungs-Prompt ansehen/bearbeiten">✎</button>`}
      </div>
    </div>`;
  }).join('');
  $$('.lora-chip', el).forEach(c => {
    const i = +c.dataset.i, l = GEN[id].loras[i], r = $('input[type=range]', c), n = $('input[type=number]', c);
    r.oninput = () => { n.value = r.value; l.weight = +r.value; };
    n.oninput = () => { r.value = n.value; l.weight = +n.value; };
    $('[data-a=del]', c).onclick = () => {
      PromptUI.removeTags(id, l.inserted || []); restoreQuality(id, l);
      const reg = l.regTags?.length && GEN[id].regions?.[l.region];  // ihre Tags auch aus dem Bereich nehmen
      if (reg) { const rm = new Set(l.regTags.map(PromptUI.norm)); reg.prompt = PromptUI.split(reg.prompt).filter(t => !rm.has(PromptUI.norm(t))).join(', '); }
      GEN[id].loras.splice(i, 1);
      if (GEN[id].regOn) { Regions.fixCount(id); Regions.render(id); }
      renderLoraChips(id); promptChanged(id);
    };
    $('[data-a=off]', c).onclick = () => toggleLora(id, l);
    const fv = $('[data-a=fav]', c); if (fv) fv.onclick = async e => { e.stopPropagation(); await loraFav(l, !fv.classList.contains('on')); renderLoraChips(id); };
    const v = $('[data-a=var]', c); if (v) v.onchange = () => { l.variant = +v.value; if (l.off) toggleLora(id, l); applyActivation(id, l); };
    const rg = $('[data-a=reg]', c); if (rg) rg.onchange = () => Regions.moveLora(id, l, rg.value === '' ? null : +rg.value);
    const lb = $('[data-a=body]', c); if (lb) lb.onclick = () => { l.withBody = !l.withBody; applyActivation(id, l); };
    const lo = $('[data-a=outfit]', c); if (lo) lo.onclick = () => { l.withOutfit = !l.withOutfit; applyActivation(id, l); };
    const ed = $('[data-a=edit]', c); if (ed) ed.onclick = () => editActivation(l.name, act => { l.act = act; applyActivation(id, l); });
  });
  if (typeof Regions !== 'undefined') Regions.paintLoras(id);
}

/* LoRA für die Generierung aus-/einschalten, ohne sie zu entfernen: ihre Tags (Hauptprompt und Bereich der Person)
   kommen solange heraus und beim Einschalten wieder hinein. */
function toggleLora(id, l) {
  const g = GEN[id], N = PromptUI.norm, reg = l.region != null ? g.regions?.[l.region] : null;
  if (!l.off) {
    l.offIns = [...(l.inserted || [])];
    PromptUI.removeTags(id, l.offIns); l.inserted = [];
    l.offReg = reg && l.regTags?.length ? l.regTags.filter(t => !/^1(girl|boy)$/.test(N(t))) : null;
    if (l.offReg) { const rm = new Set(l.offReg.map(N)); reg.prompt = PromptUI.split(reg.prompt).filter(t => !rm.has(N(t))).join(', '); }
    l.off = true;
  } else {
    l.off = false;
    if (l.offIns?.length) l.inserted = PromptUI.addTags(id, l.offIns, { triggers: l.trigger || [] });
    if (l.offReg?.length && reg) {
      const old = PromptUI.split(reg.prompt), seen = new Set(), out = [];
      const sex = old.filter(t => /^1(girl|boy)$/.test(N(t)));
      [...sex, ...l.offReg, ...old].forEach(t => { if (!seen.has(N(t))) { seen.add(N(t)); out.push(t); } });
      reg.prompt = out.join(', ');
    }
    l.offIns = l.offReg = null;
  }
  if (g.regOn && typeof Regions !== 'undefined') { Regions._chips[id] = null; Regions.render(id); }
  renderLoraChips(id); promptChanged(id);
  toast(`${l.title || l.name}: ${l.off ? 'ausgeschaltet – wird nicht mitgeneriert' : 'wieder an'}`);
}

const promptChanged = id => document.dispatchEvent(new CustomEvent('prompt-changed', { detail: id }));

async function fetchActivation(name, refresh = false) {
  return (await api(`/api/loras/activation?name=${encodeURIComponent(name)}${refresh ? '&refresh=true' : ''}`)).activation;
}

/* LoRA-Eintrag aus gespeicherten Bild-Einstellungen („Einstellungen übernehmen“). inserted = die Tags, die beim
   Entfernen der LoRA wieder aus dem Prompt sollen: neuere Bilder speichern sie; bei älteren die Trigger-/Aussehen-Tags
   der LoRA, die im übernommenen Prompt stehen. */
function restoredLora(id, m, l, region = null) {
  const a = m.activation || { trigger: [], core: [], variants: [] };
  const inPrompt = new Set(PromptUI.split(PromptUI.get(id)).map(PromptUI.norm));
  const known = [...(a.trigger || []), ...(a.core || []), ...(a.variants || []).flatMap(v => [...v.trigger, ...v.tags]),
    ...(m.activation ? [] : (m.trainedWords || []).flatMap(w => PromptUI.split(w)))].map(escapeTagParens);  // ohne Aktivierung: Civitai-Trigger
  const inserted = (l.inserted?.length ? l.inserted : known).filter(t => inPrompt.has(PromptUI.norm(t)));
  return { name: m.name, title: m.title, preview: m.preview, weight: l.weight, act: m.activation,
    variant: l.variant ?? -1, withBody: !!l.withBody, withOutfit: !!l.withOutfit, withLook: !!(l.withBody || l.withOutfit),
    inserted: [...new Set(inserted)], trigger: (a.trigger || []).map(escapeTagParens), region };
}
/* Fügt Trigger (+ optional Aussehen) der LoRA in den Prompt ein; vorher von ihr eingefügte Tags werden ersetzt. */
function applyActivation(id, l) {
  if (l.inserted?.length) PromptUI.removeTags(id, l.inserted);
  const { trigger, body, outfit } = activationTags(l);
  lookFlags(l);
  l.trigger = trigger.map(escapeTagParens);
  const kind = l.act?.kind;
  const key = ['stil', 'pose', 'kleidung', 'ort'].includes(kind) ? kind : 'charakter';
  const added = PromptUI.addTags(id, trigger, { forceKey: key });
  const look = [...(l.withBody ? body : []), ...(l.withOutfit ? outfit : [])];
  const added2 = look.length ? PromptUI.addTags(id, look, { triggers: trigger }) : [];
  l.inserted = [...added, ...added2];
  renderLoraChips(id);
  promptChanged(id);
  // Bereiche schon an: neue/geänderte Charakter-LoRA gleich in ihren Bereich legen
  if (GEN[id].regOn && kind === 'charakter' && typeof Regions !== 'undefined') { l._redo = true; Regions.distribute(id, true); Regions.render(id); }
}

/* Manche Stil-LoRAs (z. B. Pixel-Art) vertragen keine Qualitäts-Tags: "masterpiece/best quality" und
   "lowres/low quality" im Negativ arbeiten direkt gegen den Stil. Auf Wunsch des Erstellers abschalten. */
const LOWQ_NEG = /^(lowres|low quality|bad quality|worst quality|worst detail|jpeg artifacts|low res|blurry|pixelated|pixel art|sketch)$/i;
function dropQuality(id, l) {
  const q = $('#' + id + '-quality'), n = $('#' + id + '-negative');
  const undo = { quality: null, neg: [] };
  if (q && q.checked) { q.checked = false; undo.quality = true; q.dispatchEvent(new Event("change", { bubbles: true })); }
  if (n) {
    const parts = n.value.split(',').map(t => t.trim()).filter(Boolean);
    undo.neg = parts.filter(t => LOWQ_NEG.test(t.replace(/[()]/g, '').replace(/:[\d.]+$/, '')));
    if (undo.neg.length) n.value = parts.filter(t => !undo.neg.includes(t)).join(", "); n.dispatchEvent(new Event("input", { bubbles: true }));
  }
  l.undoQuality = undo;
  return undo;
}
function restoreQuality(id, l) {
  const u = l.undoQuality;
  if (!u || GEN[id].loras.some(x => x !== l && x.undoQuality)) return;
  const q = $('#' + id + '-quality'), n = $('#' + id + '-negative');
  if (u.quality && q) { q.checked = true; q.dispatchEvent(new Event("change", { bubbles: true })); }
  if (u.neg.length && n) n.value = [n.value.trim(), ...u.neg].filter(Boolean).join(", "); n && n.dispatchEvent(new Event("input", { bubbles: true }));
  if (u.quality || u.neg.length) toast('Qualitäts-Tags wiederhergestellt');
}

async function addLora(id, l, weight = null, opts = {}) {
  if (GEN[id].loras.some(x => x.name === l.name)) return toast('LoRA ist bereits aktiv.');
  const entry = { name: l.name, title: l.title, preview: l.preview, weight: weight ?? 0.8, act: null, variant: -1, inserted: [], loading: true,
    family: l.family, compat: l.compat, region: opts.region ?? null };  // region: über „+ LoRA“ einer Person hinzugefügt
  const cp = loraCompat(entry);
  if (cp.cls === 'bad' || cp.cls === 'mid') toast(cp.tip);
  GEN[id].loras.push(entry);
  renderLoraChips(id);
  try {
    const r = await api(`/api/loras/activation?name=${encodeURIComponent(l.name)}`);
    entry.act = cleanAct(r.activation); entry.hints = r.hints || {}; entry.trainedWords = r.trainedWords || [];
    if (weight == null && entry.hints.weight != null) entry.weight = entry.hints.weight;  // Empfehlung des Erstellers
  }
  catch (e) {
    entry.act = { trigger: (l.trainedWords || []).flatMap(w => PromptUI.split(w)).slice(0, 1), core: [], variants: [], kind: 'sonstiges', sources: [] };
    toast('Aktivierung konnte nicht ermittelt werden: ' + e.message, 'err');
  }
  entry.loading = false;
  entry.variant = entry.act.variants?.length ? 0 : -1;
  entry.withLook = entry.withBody = entry.withOutfit = ['charakter', 'kleidung'].includes(entry.act.kind) && !!(entry.act.core?.length || entry.act.variants?.length);
  if (!GEN[id].loras.includes(entry)) return; // inzwischen entfernt
  if (entry.hints?.no_quality) {
    const u = dropQuality(id, entry);
    if (u.quality || u.neg.length) toast(`${entry.title}: Laut Ersteller ohne Qualitäts-Tags verwenden – ${[u.quality ? 'Qualitäts-Tags aus' : '', u.neg.length ? 'aus Negativ entfernt: ' + u.neg.join(', ') : ''].filter(Boolean).join(' · ')}`, 'ok');
  }
  applyActivation(id, entry);
  // bei einer Person hinzugefügt: Tags in ihren Bereich, LoRA wirkt nur dort
  const k = opts.region, g = GEN[id];
  if (k != null && g.regOn && g.regions[k] && !(entry.region === k && entry.regTags?.length)) {
    if (!entry.regTags?.length) entry.region = null;
    Regions.moveLora(id, entry, k);
  }
  const n = (entry.trigger || []).length;
  toast(n ? `Aktivierung eingefügt: ${entry.trigger.join(', ')}` : `${entry.title}: kein Trigger-Wort nötig${entry.withLook ? ' – Aussehen eingefügt' : ''}`, 'ok');
}

async function editActivation(name, onSaved) {
  let r;
  try { r = await api(`/api/loras/activation?name=${encodeURIComponent(name)}`); } catch (e) { return toast(e.message, 'err'); }
  const draw = a => {
    const body = modal(`<h3>Aktivierungs-Prompt · ${esc(r.title)}</h3>
      <div class="hint">Ermittelt aus: ${esc((a.sources || []).join(' · ') || 'keine Quelle gefunden')}${a.edited ? ' · <b>manuell bearbeitet</b>' : ''}</div><br>
      <div class="act-edit" data-guard>
        <label>Trigger-Wort(e) – aktivieren die LoRA <textarea id="ae-trig" rows="2">${esc(a.trigger.join(', '))}</textarea></label>
        <label>Typisches Aussehen / Outfit <textarea id="ae-core" rows="4">${esc((a.core || []).join(', '))}</textarea></label>
        ${a.variants?.length ? `<h4>Varianten (Outfits)</h4>${a.variants.map(v => `<div class="folder"><span class="chip act">${esc(v.name)}</span><b>${esc(v.trigger.join(', '))}</b><span class="hint">${esc(v.tags.join(', '))}</span></div>`).join('')}` : ''}
        ${r.trainedWords?.length ? `<h4>Original-Trigger auf Civitai</h4><div class="params">${esc(r.trainedWords.join('\n'))}</div>` : ''}
      </div><br>
      <div class="row"><button class="btn primary" id="ae-save">Speichern</button><button class="btn" id="ae-refresh">⟳ Neu ermitteln</button></div>`);
    $('#ae-save', body).onclick = async () => {
      let res;
      try { res = await post('/api/loras/activation', { name, trigger: PromptUI.split($('#ae-trig').value), core: PromptUI.split($('#ae-core').value) }); }
      catch (e) { return toast(e.message, 'err'); }
      closeModal(); toast('Aktivierung gespeichert', 'ok'); onSaved && onSaved(res.activation);
    };
    $('#ae-refresh', body).onclick = async () => {
      $('#ae-refresh').disabled = true; $('#ae-refresh').textContent = 'Ermittle …';
      try { r = await api(`/api/loras/activation?name=${encodeURIComponent(name)}&refresh=true`); draw(r.activation); }
      catch (e) { toast(e.message, 'err'); }
    };
  };
  draw(r.activation);
}

/* Suche in installierten LoRAs: Titel, Dateiname, Trigger, Aussehen, Outfit-Varianten, Art, Familie.
   Mehrere Wörter = alle müssen vorkommen („fox ears“, „frieren winter“, „stil pixel“). */
function loraMatches(l, q) {
  const words = String(q || '').toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const a = l.activation || {};
  const hay = [l.title, l.name, l.version, a.kind, l.compat || l.family, FAM_NAME[l.compat || l.family], ...(a.trigger || []), ...(a.core || []),
    ...(a.variants || []).flatMap(v => [v.name, ...v.trigger, ...v.tags]), ...(l.trainedWords || [])].filter(Boolean).join(' ').toLowerCase().replace(/_/g, ' ');
  return words.every(w => hay.includes(w));
}

/* Rechtsklick auf eine installierte LoRA (LoRA-Auswahl und LoRA-Browser → Installiert).
   top: Einträge ganz oben (z. B. Einfügen), afterEdit: nach „Aktivierung bearbeiten“, onDeleted: nach dem Löschen. */
/* LoRA-Favoriten: Stern auf der Karte, im Rechtsklick-Menü; Favoriten stehen in allen Listen vorne. */
const favStar = l => l.external || l.foreign ? '' : `<button class="lfav${l.fav ? ' on' : ''}" data-fav title="${l.fav ? 'Favorit entfernen' : 'Als Favorit markieren'}">${l.fav ? '★' : '☆'}</button>`;
async function loraFavSet(l, on, card = null) {  // speichern und auf allen Karten zeigen; ein Fehler geht an den Aufrufer
  await post('/api/loras/fav', { name: l.name, on });
  l.fav = on;
  [LORAS.data, BR.lpool].forEach(a => { const m = a?.find(x => x.name === l.name); if (m) m.fav = on; });  // gemerkte Listen gleich mitziehen
  $$(`.lcard[data-n="${CSS.escape(l.name)}"]`).concat(card ? [card] : []).forEach(c => {
    c.classList.toggle('fav', on);
    const b = $('[data-fav]', c); if (b) { b.classList.toggle('on', on); b.textContent = on ? '★' : '☆'; b.title = on ? 'Favorit entfernen' : 'Als Favorit markieren'; }
  });
}
async function loraFav(l, on, card = null) {
  try { await loraFavSet(l, on, card); } catch (e) { return toast(e.message, 'err'); }
  BR.selPaint();
  toast(on ? `„${l.title}“ ist jetzt Favorit` : `„${l.title}“ ist kein Favorit mehr`, 'ok');
}
function bindFav(c, l) {
  const b = $('[data-fav]', c);
  if (b) b.onclick = e => { e.stopPropagation(); e.preventDefault(); loraFav(l, !l.fav, c); };
}

/* Lange Kartenlisten stückweise aufbauen: bei Tausenden LoRAs würde alles auf einmal den Browser sekundenlang einfrieren.
   Erst die ersten Karten, der Rest kommt beim Scrollen nach. */
function chunkGrid(grid, items, html, bind, head = '', step = 120, first = 0) {
  grid._io?.disconnect();
  grid.innerHTML = head;
  let i = 0;
  const sent = document.createElement('div'); sent.className = 'grid-more';
  const more = (n = step) => {
    const part = items.slice(i, i + n); i += part.length;
    const t = document.createElement('template'); t.innerHTML = part.map(html).join('');
    const cards = [...t.content.children];
    grid.insertBefore(t.content, sent.isConnected ? sent : null);
    cards.forEach(bind);
    if (i >= items.length) { grid._io?.disconnect(); grid._io = null; sent.remove(); }
  };
  more(Math.max(step, first));  // first: so viele gleich bauen (z. B. um an die alte Stelle zurückzuspringen)
  if (i >= items.length) return;
  grid.append(sent);
  const io = grid._io = new IntersectionObserver(es => {
    if (!es.some(x => x.isIntersecting) || !sent.isConnected) return;
    more();
    if (sent.isConnected) { io.unobserve(sent); io.observe(sent); }  // ist noch Platz frei, gleich weitere Karten
  }, { rootMargin: '900px' });
  io.observe(sent);
}

function loraMenu(l, e, { top = [], extra = [], afterEdit = null, onDeleted = null } = {}) {
  const trig = [...(l.activation?.trigger || []), ...(l.activation?.core || [])].filter(Boolean);
  CtxMenu.open(e.clientX, e.clientY, [
    ...top,
    !l.external && !l.foreign && { label: l.fav ? '☆ Kein Favorit mehr' : '★ Als Favorit markieren', act: () => loraFav(l, !l.fav) },
    '-',
    { label: '✎ Aktivierung bearbeiten', act: () => editActivation(l.name, afterEdit) },
    { label: LPREV.url(l) ? '🖼 Neue Vorschau erzeugen' : '🖼 Vorschau erzeugen', off: LPREV.busy(l.name), act: async () => {
      if (LPREV.url(l) && !await ask('Ein neues Testbild als Vorschau erzeugen? Das bisherige Vorschaubild wird ersetzt.', { ok: 'Vorschau erzeugen' })) return;
      LPREV.one(l.name);
    } },
    trig.length && { label: '⧉ Trigger-Wörter kopieren', act: () => GAL.copyText(trig.join(', '), 'Trigger-Wörter kopiert') },
    l.modelId && { label: 'ℹ Civitai-Info', act: async () => {
      try { BR.blur = CONFIG.blur_nsfw; BR.detail(await api('/api/civitai/model/' + l.modelId)); } catch (er) { toast(er.message, 'err'); }
    } },
    ...extra,
    !l.external && '-',
    !l.external && { label: '🗑 Löschen', danger: true, act: async () => {
      if (!await ask(`LoRA „${l.title}“ löschen?`, { ok: 'Löschen', danger: true })) return;
      try { await del('/api/loras/' + encodeURIComponent(l.name)); } catch (er) { return toast(er.message, 'err'); }
      toast(`„${l.title}“ gelöscht`, 'ok');
      onDeleted && onDeleted();
    } },
  ]);
}

/* LoRA-Arten: [Wert, Bezeichnung, Civitai-Tag, erkannte Art bei installierten LoRAs, Vorsilbe für „… LoRAs“] */
const LORA_CATS = [
  ['', 'Alle Arten', null, null, ''], ['charakter', '👤 Charaktere', 'character', 'charakter', 'Charakter-'],
  ['stil', '🎨 Stil', 'style', 'stil', 'Stil-'], ['kleidung', '👗 Kleidung', 'clothing', 'kleidung', 'Kleidungs-'],
  ['pose', '🧍 Posen', 'poses', 'pose', 'Posen-'], ['konzept', '💡 Konzept & Sonstiges', 'concept', 'sonstiges', 'Konzept-'],
  ['ort', '🏞 Hintergrund', 'background', 'ort', 'Hintergrund-'],
];
const loraCat = {
  get() {
    let v = localStorage.getItem('wai-lora-cat');
    if (v == null) v = localStorage.getItem('wai-only-chars') === '1' ? 'charakter' : '';  // alter Schalter „Nur Charaktere“
    return LORA_CATS.some(c => c[0] === v) ? v : '';
  },
  set(v) { localStorage.setItem('wai-lora-cat', v); },
  def(v = this.get()) { return LORA_CATS.find(c => c[0] === v) || LORA_CATS[0]; },
  options(v = this.get()) { return LORA_CATS.map(([k, t]) => `<option value="${k}" ${k === v ? 'selected' : ''}>${t}</option>`).join(''); },
  ok(l, v = this.get()) { const k = this.def(v)[3]; return !k || (l.activation?.kind || 'sonstiges') === k; },
};

/* Installierte LoRAs (auch fremde Bauarten). Bei vielen LoRAs dauert das Laden spürbar – daher wird die zuletzt
   geladene Liste sofort gezeigt und im Hintergrund die frische geholt; nur wenn sie sich unterscheidet, wird neu
   gezeichnet. Nach Änderungen über api() ist die gemerkte Liste verworfen, dann wird direkt frisch geladen. */
const LORAS = {
  data: null, text: null, etag: null, p: null, gen: 0,
  clear() { this.data = this.text = this.etag = null; this.gen++; },
  usable: l => ['SDXL', 'unbekannt'].includes(l.arch),
  /* lädt frisch; Ergebnis: true, wenn sich etwas geändert hat */
  fetch() {
    if (this.p) return this.p;
    const gen = this.gen;
    return this.p = (async () => {
      try {
        // mit ETag: unveränderte Liste → 304 ohne Inhalt (bei Tausenden LoRAs sonst jedes Mal mehrere MB)
        const r = await fetch('/api/loras?all=true', { cache: 'no-store', headers: this.etag && this.data ? { 'If-None-Match': this.etag } : {} });
        if (r.status === 304) return false;
        if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail || 'HTTP ' + r.status);
        const t = await r.text();
        if (gen !== this.gen) return true;  // inzwischen geändert – diese Antwort ist evtl. schon veraltet
        const changed = t !== this.text;
        if (changed) { this.text = t; this.data = JSON.parse(t); }
        this.etag = r.headers.get('ETag');
        return changed;
      } finally { this.p = null; }
    })();
  },
  /* { list, cached } – cached: aus dem Speicher, frische Liste kommt per refresh() */
  async get() {
    if (this.data) return { list: this.data, cached: true };
    await this.fetch();
    if (!this.data) await this.fetch();  // Änderung während des Ladens → noch einmal
    return { list: this.data || [], cached: false };
  },
};

/* Stelle in „LoRA hinzufügen“ merken: Suche, gebaute Karten, Karte oben im Bild – beim nächsten Öffnen geht es dort weiter. */
const LP_POS = { filter: '', n: 0, top: 0, anchor: null, off: 0 };
function lpSavePos() {
  const box = $('#lp-grid');  // die Kartenliste scrollt selbst
  if (!box) return;
  const r = box.getBoundingClientRect();
  LP_POS.top = box.scrollTop; LP_POS.n = box.querySelectorAll('.lcard').length; LP_POS.anchor = null;
  if (box.scrollTop > 0) {  // oberste sichtbare Karte als Anker (genauer als nur die Pixelposition)
    const c = document.elementFromPoint(r.left + 40, r.top + 30)?.closest('#lp-grid .lcard');
    if (c) { LP_POS.anchor = c.dataset.n; LP_POS.off = c.getBoundingClientRect().top - r.top; }
  }
}
function lpRestorePos() {
  const box = $('#lp-grid');
  if (!box) return;
  box.scrollTop = LP_POS.top;
  const c = LP_POS.anchor && box.querySelector(`.lcard[data-n="${CSS.escape(LP_POS.anchor)}"]`);
  if (!c) return;
  const fix = () => { box.scrollTop += c.getBoundingClientRect().top - box.getBoundingClientRect().top - LP_POS.off; };
  fix();
  requestAnimationFrame(() => { fix(); requestAnimationFrame(fix); });  // Kartenhöhen stehen erst nach dem Zeichnen ganz fest
}

async function openLoraPicker(onPick) {
  let list = [], got;
  try { got = await LORAS.get(); } catch (e) { return toast(e.message, 'err'); }
  list = got.list.filter(LORAS.usable);
  const picked = new Set();  // per Strg+Klick schon hinzugefügt (Fenster bleibt offen)
  const body = modal(`<h3>LoRA aus Sammlung wählen</h3>
    <div class="row"><input id="lp-filter" placeholder="Suchen: Name, Trigger, Aussehen (z. B. fox ears), Outfit, Stil …" style="flex:1" data-noac>
    <select id="lp-cat" class="cat-sel" title="Nach Art der LoRA filtern">${loraCat.options()}</select>
    <select id="lp-sort" title="Reihenfolge">${[['fit', 'Passende zuerst'], ['new', 'Neueste zuerst'], ['old', 'Älteste zuerst'], ['az', 'A – Z'], ['za', 'Z – A']]
      .map(([k, t]) => `<option value="${k}" ${k === (localStorage.getItem('wai-lp-sort') || 'fit') ? 'selected' : ''}>${t}</option>`).join('')}</select>
    <button class="btn small${localStorage.getItem('wai-lp-fav') === '1' ? ' on' : ''}" id="lp-fav" title="Nur als Favorit markierte LoRAs zeigen (★ auf der Karte)">★ Favoriten</button>
    <button class="btn small" id="lp-file" title="LoRA-Datei (.safetensors) vom PC installieren">📂 Datei importieren</button>
    <button class="btn small" id="lp-browse">Neue LoRAs im Browser suchen</button></div>
    <div class="hint">Der Aktivierungs-Prompt (Trigger-Wörter, Outfit-Varianten, typisches Aussehen) wird automatisch ermittelt und in die passenden Prompt-Felder einsortiert. Neue LoRA-Dateien kannst du auch einfach aus dem Explorer ins Fenster ziehen. <b>Strg + Klick</b>: hinzufügen, ohne das Fenster zu schließen – so wählst du mehrere nacheinander.</div><br>
    <div class="picker-grid" id="lp-grid"></div>`);
  const draw = (first = 0) => {
    const f = $('#lp-filter').value.toLowerCase();
    const rank = { ok: 0, mid: 1, unk: 2, bad: 3 };
    const cat = $('#lp-cat').value;
    const favOnly = $('#lp-fav').classList.contains('on');
    const sv = $('#lp-sort').value, hits = list.filter(l => (!favOnly || l.fav) && loraMatches(l, f) && loraCat.ok(l, cat));
    const items = sv === 'fit' ? BR.sorted(hits, 'new').sort((a, b) => (b.fav ? 1 : 0) - (a.fav ? 1 : 0) || rank[loraCompat(a).cls] - rank[loraCompat(b).cls]) : BR.sorted(hits, sv);  // gleich passend: neueste zuerst
    const grid = $('#lp-grid'), byN = new Map(list.map(l => [l.name, l]));
    if (!items.length) {
      grid._io?.disconnect();
      grid.innerHTML = `<span class="hint">${!list.length ? 'Noch keine LoRAs installiert. Im LoRA-Browser kannst du welche herunterladen.'
        : favOnly && !list.some(l => l.fav) ? 'Noch keine Favoriten – markiere LoRAs mit ☆ auf der Karte oder per Rechtsklick.' : 'Keine passende LoRA gefunden.'}</span>`;
      return;
    }
    chunkGrid(grid, items, l => `
      <div class="lcard${l.fav ? ' fav' : ''}${picked.has(l.name) ? ' picked' : ''}" data-n="${esc(l.name)}">
        <div class="thumb">${LPREV.url(l) ? `<img src="${LPREV.url(l)}" loading="lazy">` : ''}${favStar(l)}</div>
        <div class="meta"><div class="title">${esc(l.title)}</div><div class="sub">${loraCompat(l).html} ${esc(l.version || '')} · ${l.size_mb} MB</div></div>
      </div>`, c => {
      const l = byN.get(c.dataset.n);
      c.onclick = e => {
        if (e.ctrlKey || e.metaKey) {  // Strg (Mac: ⌘) + Klick: hinzufügen, Fenster bleibt offen
          if (picked.has(l.name)) return toast('LoRA ist bereits hinzugefügt.');
          picked.add(l.name); c.classList.add('picked'); onPick(l); return;
        }
        if (!picked.has(l.name)) onPick(l);
        closeModal();
      };
      c.oncontextmenu = e => { e.preventDefault(); menu(l, e); };
      bindFav(c, l);
      LPREV.attach(c.dataset.n, $('.thumb', c));
    }, '', 120, first);
  };
  const menu = (l, e) => l && loraMenu(l, e, {
    top: [{ label: '＋ Einfügen', act: () => { onPick(l); closeModal(); } }],
    afterEdit: () => openLoraPicker(onPick),
    onDeleted: () => { list = list.filter(x => x !== l); draw(); if (BR.src === 'local') BR.local?.(); },
  });
  let ft; $('#lp-filter', body).oninput = e => { LP_POS.filter = e.target.value; clearTimeout(ft); ft = setTimeout(() => draw(), list.length > 600 ? 150 : 0); };
  $('#lp-fav', body).onclick = e => { const on = e.target.classList.toggle('on'); localStorage.setItem('wai-lp-fav', on ? '1' : '0'); draw(); };
  $('#lp-sort', body).onchange = e => { localStorage.setItem('wai-lp-sort', e.target.value); draw(); };
  $('#lp-cat', body).onchange = e => { loraCat.set(e.target.value); const c = $('#br-cat'); if (c) c.value = e.target.value; draw(); };
  $('#lp-browse', body).onclick = () => { closeModal(); showTab('browser'); };
  $('#lp-file', body).onclick = () => { closeModal(); ModelDrop.pick(); };  // installiert und fügt die LoRA gleich ein
  // wieder dort weitermachen, wo man beim letzten Mal war (gleiche Suche, gleiche Stelle)
  $('#lp-filter', body).value = LP_POS.filter;
  draw(LP_POS.n);
  lpRestorePos();
  const grid = $('#lp-grid'), box = grid;
  let raf = 0;
  const onScroll = () => {
    if (!grid.isConnected) return box.removeEventListener('scroll', onScroll);
    if (!raf) raf = requestAnimationFrame(() => { raf = 0; if (grid.isConnected) lpSavePos(); });
  };
  box.addEventListener('scroll', onScroll, { passive: true });
  if (got.cached) LORAS.fetch().then(changed => {
    if (changed && LORAS.data && grid.isConnected) { lpSavePos(); list = LORAS.data.filter(LORAS.usable); draw(LP_POS.n); lpRestorePos(); }
  }).catch(() => { /* gemerkte Liste bleibt */ });
}

function collectParams(id) {
  const style = OPTIONS.styles[$('#' + id + '-style').value];
  const user = PromptUI.get(id);
  const parts = [];
  if ($('#' + id + '-quality').checked && OPTIONS.default_positive) parts.push(OPTIONS.default_positive);
  if (style?.positive) parts.push(style.positive);
  if (user) parts.push(user);
  const negParts = [$('#' + id + '-negative').value.trim()];
  if (style?.negative) negParts.push(style.negative);
  const p = {
    prompt: parts.join(', '), negative: negParts.filter(Boolean).join(', '),
    sampler: $('#' + id + '-sampler').value, steps: num(id + '-steps'), cfg: num(id + '-cfg'),
    width: +$('#' + id + '-width').value, height: +$('#' + id + '-height').value,
    seed: parseInt($('#' + id + '-seed').value || '-1'), batch: +$('#' + id + '-batch').value || 1,
    // inserted/variant/Aussehen-Schalter: damit „Einstellungen übernehmen“ später weiß, welche Tags die LoRA eingefügt hat
    loras: GEN[id].loras.map(l => ({ name: l.name, weight: l.weight, inserted: l.inserted?.length ? l.inserted : undefined,
      variant: l.variant >= 0 ? l.variant : undefined, withBody: l.withBody || undefined, withOutfit: l.withOutfit || undefined })),  // Bereich (Regional LoRA) ergänzt Regions.collect
    ui: { prompt: user, pstate: PromptUI.state(id), negative: $('#' + id + '-negative').value, quality: $('#' + id + '-quality').checked, style: $('#' + id + '-style').value },
  };
  if (GEN[id].ip.length) p.ip = { images: GEN[id].ip, variant: $('#' + id + '-ip-variant').value, scale: num(id + '-ip-scale') };
  if ($('#' + id + '-hires')?.checked) p.hires = { scale: num(id + '-hscale'), denoise: num(id + '-hden'), steps: num(id + '-hsteps') };
  if ($('#' + id + '-face')?.checked) p.facefix = { on: true, strength: num(id + '-fden'), conf: num(id + '-fconf'),
    padding: num(id + '-fpad'), blur: 4, dilate: 4, prompt: $('#' + id + '-fprompt').value.trim() };
  const cnType = $('#' + id + '-cn-type')?.value;
  if (cnType) {
    if (!GEN[id].cn) throw new Error('ControlNet ist aktiv, aber kein Steuerbild gewählt.');
    p.controlnet = { type: cnType, image: GEN[id].cn, preprocess: $('#' + id + '-cn-pre').value,
      scale: num(id + '-cn-scale'), start: num(id + '-cn-start'), end: num(id + '-cn-end') };
  }
  Regions.collect(id, p);
  p.loras = p.loras.filter((_, k) => !GEN[id].loras[k]?.off);  // ausgeschaltete LoRAs nicht mitgenerieren (nach collect: Index = GEN-Index)
  return p;
}

/* Bild-Infos aus A1111/Forge (vom Server übersetzt) zeigen und per Klick in „Prompt → Bild“ übernehmen. */
function importA1111(a, raw) {
  const P = a.params;
  const ck = P.checkpoint && P.checkpoint.split('/').pop().replace('.safetensors', '') !== MODELS.current ? P.checkpoint : null;
  const sum = [P.width && `${P.width}×${P.height}`, P.sampler, P.steps && `${P.steps} Schritte`, P.cfg && `CFG ${P.cfg}`,
    P.seed != null && `Seed ${P.seed}`, P.loras.length && `${P.loras.length} LoRA${P.loras.length > 1 ? 's' : ''}`,
    P.hires && `Hires ×${P.hires.scale}`, P.facefix?.on && 'Gesichts-Fix'].filter(Boolean).join(' · ');
  const b = modal(`<h3>Bild-Infos aus ${esc(a.source)}</h3><p><b>${esc(sum)}</b></p>
    ${a.notes.length ? `<ul class="hint">${a.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
    <div class="params">${esc(raw)}</div><br><div class="row wrap">
    <button class="btn primary" id="pi-t2i">In Prompt → Bild übernehmen</button>
    ${ck ? `<label class="chk"><input type="checkbox" id="pi-ck" checked> Modell „${esc(ck.split('/').pop().replace('.safetensors', ''))}“ aktivieren</label>` : ''}
    ${(a.missing_loras || []).map(n => `<button class="btn small" data-find="${esc(n)}" title="Fehlende LoRA auf Civitai suchen">🔍 ${esc(n)} suchen</button>`).join('')}</div>`);
  $$('[data-find]', b).forEach(x => x.onclick = () => { closeModal(); BR.findOnline(x.dataset.find); });
  $('#pi-t2i', b).onclick = async () => {
    try {
      if (ck && $('#pi-ck', b).checked) { await post('/api/checkpoints/select', { name: ck }); await MODELS.refresh(); MODELS.changed(); }
      await applyParams('t2i', P);
    } catch (e) { return toast(e.message, 'err'); }
    closeModal(); showTab('txt2img'); toast('Einstellungen übernommen', 'ok');
  };
}

async function applyParams(id, p, { size = true, seed = true } = {}) {
  if (!p) return;
  if (p.ui) {
    if (p.ui.pstate) PromptUI.restore(id, p.ui.pstate); else PromptUI.setText(id, p.ui.prompt ?? '');
    $('#' + id + '-negative').value = p.ui.negative ?? '';
    $('#' + id + '-quality').checked = !!p.ui.quality;
    $('#' + id + '-style').value = p.ui.style ?? '';
  } else {
    PromptUI.setText(id, p.prompt ?? '');
    $('#' + id + '-negative').value = p.negative ?? '';
    $('#' + id + '-quality').checked = false; $('#' + id + '-style').value = '';
  }
  if (p.sampler) $('#' + id + '-sampler').value = p.sampler;
  if (p.steps) setNum(id + '-steps', p.steps);
  if (p.cfg) setNum(id + '-cfg', p.cfg);
  if (size && p.width) { $('#' + id + '-width').value = p.width; $('#' + id + '-height').value = p.height; $('#' + id + '-width').oninput(); }
  if (seed && p.seed != null) $('#' + id + '-seed').value = p.seed;
  if (p.loras) {
    const local = await api('/api/loras').catch(() => []);
    GEN[id].loras = [];
    const missing = [];
    p.loras.forEach(l => {
      const m = local.find(x => x.name === l.name);
      if (m) GEN[id].loras.push(restoredLora(id, m, l, l.region ?? null));
      else missing.push(l.name);
    });
    renderLoraChips(id);
    if (missing.length) toast('Nicht installierte LoRAs: ' + missing.join(', '), 'err');
  }
  Regions.restore(id, p);
  if (p.hires && $('#' + id + '-hires')) {
    $('#' + id + '-hires').checked = true;
    setNum(id + '-hscale', p.hires.scale); setNum(id + '-hden', p.hires.denoise); setNum(id + '-hsteps', p.hires.steps);
  } else if ($('#' + id + '-hires')) $('#' + id + '-hires').checked = false;  // Bild ohne Hires → nicht vom vorigen übrig lassen
  const ct = $('#' + id + '-cn-type');
  if (ct) {  // ControlNet nur mit gespeichertem Steuerbild wiederherstellen, sonst aus
    const c = p.controlnet;
    if (c?.type && c.image) {
      ct.value = c.type; GEN[id].cn = c.image; GEN[id].pose = null;
      if (c.preprocess) $('#' + id + '-cn-pre').value = c.preprocess;
      ['scale', 'start', 'end'].forEach(k => { if (c[k] != null) setNum(`${id}-cn-${k}`, c[k]); });
    } else ct.value = '';
    renderCN(id);
  }
  if ($('#' + id + '-face')) {
    const f = p.facefix || {};
    $('#' + id + '-face').checked = !!f.on;
    if (f.on) {
      if (f.strength != null) setNum(id + '-fden', f.strength);
      if (f.conf != null) setNum(id + '-fconf', f.conf);
      if (f.padding != null) setNum(id + '-fpad', f.padding);
      $('#' + id + '-fprompt').value = f.prompt || '';
    }
  }
  updateSums(id);
}

// ============================================================ Ausgabe & Jobs
const OUT = {};

function outputHTML(id) {
  return `<div class="out-card">
    <div class="go-row"><button class="btn primary big" id="${id}-go">Generieren <span style="opacity:.6;font-weight:400">· Strg+Enter</span></button>
      <button class="btn big stop" id="${id}-stop" disabled title="Laufende Generierung abbrechen">■ Abbrechen</button></div>
    <div id="${id}-qs-slot"></div>
    <div class="row"><label class="chk small-chk" title="Nach jedem Bild sofort das nächste generieren, bis „Abbrechen“"><input type="checkbox" id="${id}-loop"> Endlos</label>
      <span class="hint" id="${id}-msg" style="margin-left:auto"></span></div>
    <div class="progress"><div id="${id}-bar"></div></div>
    <div class="out-main" id="${id}-main"><span class="empty">Hier erscheinen deine Bilder</span></div>
    <div class="out-actions" id="${id}-actions"></div>
    <div class="out-thumbs" id="${id}-thumbs"></div>
  </div>`;
}

function initOutput(id, container, collect) {
  OUT[id] = { history: [], sel: null, jobs: new Set(), collect };
  container.innerHTML = outputHTML(id);
  const qs = $('#' + id + '-quickset');  // Größe/Anzahl/Seed aus der linken Spalte hierher
  if (qs) $('#' + id + '-qs-slot').replaceWith(qs);
  $('#' + id + '-go').onclick = () => generate(id);
  $('#' + id + '-stop').onclick = () => {
    $('#' + id + '-loop').checked = false;
    OUT[id].cancelReq = true;  // greift auch, wenn der Auftrag gerade erst abgeschickt wird
    OUT[id].jobs.forEach(j => post(`/api/jobs/${j}/cancel`));
    $('#' + id + '-msg').textContent = 'Wird abgebrochen …';
    stopLock($('#' + id + '-stop'), true);
  };
}

/* „Abbrechen“ wirkt erst nach dem laufenden Schritt: Knopf bis zum Ende sperren und das anzeigen. */
function stopLock(btn, on) {
  if (!btn) return;
  btn.classList.toggle('stopping', on);
  btn.textContent = on ? 'Wird abgebrochen …' : '■ Abbrechen';
  if (on) btn.disabled = true;
}

/* Während einer Generierung: „Generieren“ gesperrt (kein versehentlicher Doppelklick), „Abbrechen“ aktiv. */
function setBusy(id, busy) {
  OUT[id].busy = busy;
  const go = $('#' + id + '-go'), stop = $('#' + id + '-stop');
  if (go) { go.disabled = busy; go.classList.toggle('busy', busy); const L = OUT[id].goLabel || 'Generieren'; go.firstChild.textContent = busy ? (L === 'Generieren' ? 'Generiert … ' : 'Läuft … ') : L + ' '; }
  if (stop && !(busy && stop.classList.contains('stopping'))) { stopLock(stop, false); stop.disabled = !busy; }
}

/* Fragt den Auftrag ab, bis er fertig ist. Kennt der Server ihn nicht mehr (404, z. B. nach einem Neustart)
   oder ist er ~10× hintereinander nicht erreichbar, endet die Abfrage als Fehler statt ewig weiterzulaufen. */
async function pollJob(jobId, onUpdate) {
  let fails = 0;
  for (;;) {
    await sleep(450);
    let j;
    try { j = await api('/api/jobs/' + jobId); fails = 0; }
    catch (e) {
      if (e.status === 404 || ++fails >= 10)
        return { id: jobId, status: 'fehler', error: 'Auftrag nicht mehr vorhanden (Server neu gestartet?)', images: [], message: '', step: 0, total: 1 };
      continue;
    }
    onUpdate && onUpdate(j);
    if (['fertig', 'fehler', 'abgebrochen'].includes(j.status)) return j;
  }
}

async function generate(id, again = false, override = null) {
  const o = OUT[id];
  if (o.busy && !again) return;  // läuft schon
  if (!again) o.cancelReq = false;
  setBusy(id, true);
  const stopped = () => { setBusy(id, false); $('#' + id + '-msg').textContent = 'Abgebrochen'; };
  let params;
  try { params = override || await o.collect(); } catch (e) { setBusy(id, false); return toast(e.message, 'err'); }
  if (o.cancelReq) return stopped();
  let jobId;
  try { jobId = (await post('/api/generate', params)).job_id; } catch (e) { setBusy(id, false); return toast(e.message, 'err'); }
  o.jobs.add(jobId);
  if (o.cancelReq) post(`/api/jobs/${jobId}/cancel`).catch(() => {});  // „Abbrechen“ kam, bevor die Auftragsnummer da war
  const j = await pollJob(jobId, j => {
    $('#' + id + '-bar').style.width = (100 * j.step / Math.max(1, j.total)) + '%';
    // Warteschlangen-Platz / Restzeit, falls der Server sie mitschickt
    const qp = j.queue_pos ?? j.position, eta = j.eta;
    $('#' + id + '-msg').textContent = (j.message || '') + (j.status === 'wartet' && qp ? ` · Platz ${qp}` : '') + (eta > 0 ? ` · noch ~${Math.round(eta)} s` : '');
    if (j.preview) $('#' + id + '-main').innerHTML = `<img src="${j.preview}" style="image-rendering:auto;filter:blur(1px)">`;
  });
  OUT[id].jobs.delete(jobId);
  $('#' + id + '-bar').style.width = '0%';
  if (j.status === 'fehler') { toast(j.error, 'err'); $('#' + id + '-msg').textContent = 'Fehler'; }
  j.images.forEach(im => addResult(id, im, params));
  if (j.images.length) { GEN[id] && (GEN[id].lastSeed = j.images[0].seed); showResult(id, OUT[id].history[0]); }
  // Endlos nur für normale Läufe – „✨ Mehr davon“ (override) läuft einmal
  if (j.status === 'fertig' && !override && !o.cancelReq && $('#' + id + '-loop').checked) return generate(id, true);
  setBusy(id, false);
  if (j.status === 'abgebrochen') $('#' + id + '-msg').textContent = 'Abgebrochen';
}

function addResult(id, im, params) {
  // Eingabebild/Maske (je mehrere MB) nicht im Verlauf behalten – „Einstellungen übernehmen“ braucht sie nicht
  const { init_image, mask, image, ...keep } = params || {};
  OUT[id].history.unshift({ ...im, params: { ...keep, seed: im.seed } });
  OUT[id].history = OUT[id].history.slice(0, 60);
  renderThumbs(id);
}
function renderThumbs(id) {
  $('#' + id + '-thumbs').innerHTML = OUT[id].history.map((h, i) => {
    const u = h.url.includes('/_unsaved/');
    return `<span class="othumb ${u ? '' : 'saved'}" title="${u ? 'Nicht gespeichert' : 'In der Galerie gespeichert'}"><img src="${h.kind === 'video' ? (h.thumb || '') : h.url}" data-i="${i}" loading="lazy" class="${OUT[id].sel === h ? 'sel' : ''}"></span>`;
  }).join('');
  $$('#' + id + '-thumbs img').forEach(t => t.onclick = () => showResult(id, OUT[id].history[+t.dataset.i]));
}

/* „✨ Mehr davon“: 4 Varianten mit demselben Ausgangsrauschen (leicht gemischt). */
let MORE_SHIFT = false;
document.addEventListener('mousedown', e => { MORE_SHIFT = e.shiftKey; }, true);
function moreLikeThis(id, r, strong = false) {
  const src = r.params?.variation ? r.params.variation.seed : r.seed;  // Variante einer Variante → vom Original aus
  const params = { ...r.params, batch: 4, seed: Math.floor(Math.random() * 4294967295), variation: { seed: src, strength: strong ? 0.35 : 0.2 } };
  toast(`✨ 4 Varianten von Seed ${src}${strong ? ' (stärker abweichend)' : ''}`);
  return generate(id, false, params);
}

/* „💾 Speichern“: erst jetzt kommt das Bild in die Galerie. */
async function saveResult(id, r) {
  if (!r || !r.url.includes('/_unsaved/')) return toast('Schon in der Galerie gespeichert.');
  try {
    const res = await post('/api/images/keep', { url: r.url });
    r.url = res.url;
    GAL.loaded = false;
    toast('In der Galerie gespeichert', 'ok');
    if (OUT[id].sel === r) showResult(id, r); else renderThumbs(id);
  } catch (e) { toast(e.message, 'err'); }
}

function showResult(id, r) {
  if (!r) return;
  OUT[id].sel = r;
  if (r.kind === 'video' || r.kind === 'anim') return showMediaResult(id, r);
  $('#' + id + '-main').innerHTML = `<img src="${r.url}" title="Klicken für Vollbild">`;
  $('#' + id + '-main img').onclick = () => {  // Vollbild über alle Ergebnisse dieser Sitzung
    const h = OUT[id].history, i = Math.max(0, h.indexOf(r));
    FS.open(h.map(x => ({ url: x.url })), i, { onClose: j => { if (j !== i && h[j]) showResult(id, h[j]); } });
  };
  $$('#' + id + '-thumbs img').forEach(t => t.classList.toggle('sel', OUT[id].history[+t.dataset.i] === r));
  $('#' + id + '-msg').textContent = `Seed ${r.seed} · ${r.width}×${r.height}`;
  $('#' + id + '-actions').innerHTML = `
    <button class="btn small" data-a="i2i">→ Variation</button>
    <button class="btn small" data-a="inpaint">→ Inpainting</button>
    <button class="btn small" data-a="upscale">→ Hochskalieren</button>
    <button class="btn small" data-a="video" title="Aus diesem Bild ein Video machen (Bild → Video)">🎬 Video</button>
    ${id === 'pc' ? (r.params?.mode === 'photochar'
      ? '<button class="btn small primary" data-a="pcphoto" title="Dieses Bild als neues Foto nehmen (z. B. für eine weitere Figur)">📷 Als Foto weiterbearbeiten</button>'
      : '<button class="btn small primary" data-a="pcadd" title="Figur ausschneiden und ins Foto setzen">➕ Ins Foto setzen</button>') : ''}
    ${(r.params?.mode || 'txt2img') === 'txt2img' ? '<button class="btn small" data-a="more" title="4 Varianten dieses Bildes: gleiche Komposition, leicht andere Details (Shift-Klick: stärker abweichend)">✨ Mehr davon</button>' : ''}
    <button class="btn small" data-a="seed">Seed übernehmen</button>
    <button class="btn small" data-a="comic">→ Comic-Panel</button>
    <button class="btn small" data-a="ref" title="Ausschnitt als IP-Adapter-Referenz (gleichbleibende Figur)">👤 Als Referenz</button>
    <a class="btn small" href="${r.url}" download title="Als Datei herunterladen">⬇ Download</a>`;
  const unsaved = r.url.includes('/_unsaved/');
  $('#' + id + '-actions').insertAdjacentHTML('afterbegin', unsaved
    ? '<button class="btn small primary" data-a="save" title="In der Galerie speichern (Strg+S)">💾 Speichern</button>'
    : '<span class="saved-ok">✓ In der Galerie</span>');
  renderThumbs(id);
  $$('#' + id + '-actions button').forEach(b => b.onclick = () => resultAction(id, r, b.dataset.a));
}

/* Hochskaliertes GIF/WebP/Video: abspielen, speichern, herunterladen */
function showMediaResult(id, r) {
  $('#' + id + '-main').innerHTML = r.kind === 'video'
    ? `<video src="${r.url}" controls autoplay loop muted playsinline></video>` : `<img src="${r.url}">`;
  $$('#' + id + '-thumbs img').forEach(t => t.classList.toggle('sel', OUT[id].history[+t.dataset.i] === r));
  $('#' + id + '-msg').textContent = `${r.width}×${r.height}${r.frames ? ` · ${r.frames} Bilder` : ''}`;
  const unsaved = r.url.includes('/_unsaved/');
  $('#' + id + '-actions').innerHTML = (unsaved
    ? '<button class="btn small primary" data-a="save" title="In der Galerie speichern (Strg+S)">💾 Speichern</button>'
    : '<span class="saved-ok">✓ In der Galerie</span>')
    + `<a class="btn small" href="${r.url}" download title="Als Datei herunterladen">⬇ Download</a>`;
  renderThumbs(id);
  $$('#' + id + '-actions button').forEach(b => b.onclick = () => resultAction(id, r, b.dataset.a));
}

async function resultAction(id, r, a) {
  if (a === 'save') return saveResult(id, r);
  if (a === 'more') return moreLikeThis(id, r, MORE_SHIFT);
  if (a === 'seed') { if (GEN[id]) $('#' + id + '-seed').value = r.seed; return toast('Seed ' + r.seed + ' übernommen'); }
  if (a === 'comic') return Comic.receiveImage(r.url, r.seed);
  if (a === 'pcadd') return PhotoChar.addCharacterFromURL(r.url);
  if (a === 'pcphoto') return PhotoChar.setPhotoFromURL(r.url);
  if (a === 'ref') return RefCrop.open(r.url, id === 'i2i' || id === 'pc' ? id : 't2i');
  if (a === 'video') return toVideo(r.url);
  if (a === 'upscale') return UPS.fromURL(r.url, r.params);
  await I2I.fromURL(r.url, { i2i: 'img2img', inpaint: 'inpaint', upscale: 'upscale' }[a], r.params);
}

// Strg+Enter
document.addEventListener('keydown', e => {
  if (e.defaultPrevented || modalOpen() || $('.ask')) return;  // offene Dialoge haben eigene Tasten (z. B. Deutsch → Tags)
  if (e.ctrlKey && (e.key === 's' || e.key === 'S')) {
    const t = activeTab(), id = t === 'txt2img' ? 't2i' : t === 'img2img' ? 'i2i' : t === 'photochar' ? 'pc' : t === 'upscale' ? 'up' : null;
    if (id && OUT[id]?.sel) { e.preventDefault(); saveResult(id, OUT[id].sel); }
  }
  if (e.ctrlKey && e.key === 'Enter') {
    const t = activeTab();
    if (t === 'txt2img') generate('t2i'); else if (t === 'img2img') generate('i2i'); else if (t === 'photochar' && OUT.pc) generate('pc');
    else if (t === 'upscale' && OUT.up) generate('up');
  }
});

// ============================================================ Bild → Bild
const I2I = {
  mode: 'img2img', src: null, erase: false, hasImage: false,
  init() {
    initGenPanel('i2i', $('#i2i-controls'), true);
    $('#i2i-strength-wrap').innerHTML = slider('i2i-strength', 'Stärke (Denoise)', 0.05, 1, 0.01, 0.55)
      + slider('i2i-blur', 'Masken-Weichzeichnung', 0, 64, 1, 8);
    bindSliders($('#i2i-strength-wrap'));
    initOutput('i2i', $('#i2i-output'), () => this.collect());

    const drop = $('#i2i-drop'), file = $('#i2i-file');
    drop.onclick = () => { if (this.mode !== 'inpaint' || !this.hasImage) file.click(); };
    file.onchange = async () => { if (file.files[0]) this.setImage(await fileToDataURL(file.files[0])); file.value = ''; };
    drop.ondragover = e => { e.preventDefault(); drop.classList.add('drag'); };
    drop.ondragleave = () => drop.classList.remove('drag');
    drop.ondrop = async e => {
      e.preventDefault(); drop.classList.remove('drag');
      const f = e.dataTransfer.files[0];
      if (f) this.setImage(await fileToDataURL(f));
    };
    document.addEventListener('paste', async e => {
      if (activeTab() !== 'img2img') return;
      const it = [...e.clipboardData.items].find(i => i.type.startsWith('image'));
      if (it) this.setImage(await fileToDataURL(it.getAsFile()));
    });
    $$('#i2i-mode button').forEach(b => b.onclick = () => this.setMode(b.dataset.mode));
    $('#i2i-eraser').onclick = () => { this.erase = !this.erase; $('#i2i-eraser').classList.toggle('primary', this.erase); };
    $('#i2i-clear').onclick = () => { const m = $('#i2i-mask'); m.getContext('2d').clearRect(0, 0, m.width, m.height); };
    $('#i2i-invert').onclick = () => this.invertMask();
    $('#i2i-fit').onclick = () => this.fitSize();
    $('#i2i-tag').onclick = () => this.tag();
    $('#i2i-pnginfo').onclick = () => this.pngInfo();
    this.initMask();
    this.setMode('img2img');
  },
  setMode(m) {
    this.mode = m;
    $$('#i2i-mode button').forEach(b => b.classList.toggle('active', b.dataset.mode === m));
    $('#i2i-mask-tools').classList.toggle('hidden', m !== 'inpaint');
    $('#i2i-mask').classList.toggle('hidden', m !== 'inpaint');
    $('#i2i-outpaint-tools').classList.toggle('hidden', m !== 'outpaint');
    // Weichzeichnung gilt nur für Masken (Inpainting / Outpainting)
    $('#i2i-blur')?.closest('.slider')?.classList.toggle('hidden', !['inpaint', 'outpaint'].includes(m));
    setNum('i2i-strength', { img2img: 0.55, inpaint: 0.75, outpaint: 1 }[m]);
  },
  async setImage(dataURL) {
    this.src = dataURL;
    const img = await loadImage(dataURL);
    const c = $('#i2i-img'), m = $('#i2i-mask');
    c.width = m.width = img.width; c.height = m.height = img.height;
    c.getContext('2d').drawImage(img, 0, 0);
    $('#i2i-canvas-wrap').classList.remove('hidden');
    $('.drop-hint', $('#i2i-drop')).classList.add('hidden');
    this.hasImage = true;
    this.fitSize();
  },
  async fromURL(url, mode, params) {
    if (mode === 'upscale') return UPS.fromURL(url, params);  // eigener Bereich „Hochskalieren“
    try { await this.setImage(await urlToDataURL(url)); }
    catch (e) { return toast('Bild konnte nicht geladen werden' + (e?.message ? ': ' + e.message : ''), 'err'); }
    if (mode) this.setMode(mode);
    if (params) await applyParams('i2i', params, { size: false, seed: false });
    this.fitSize();
    showTab('img2img');
  },
  fitSize() {
    const c = $('#i2i-img');
    if (!c.width) return;
    const s = Math.sqrt((1024 * 1024) / (c.width * c.height));
    const snap = v => Math.max(512, Math.round(v / 64) * 64);
    $('#i2i-width').value = snap(c.width * Math.min(s, 1.5)); $('#i2i-height').value = snap(c.height * Math.min(s, 1.5));
    $('#i2i-width').oninput();
  },
  initMask() {
    const m = $('#i2i-mask'), ctx = m.getContext('2d');
    let drawing = false, last = null;
    const pos = e => { const r = m.getBoundingClientRect(); return [(e.clientX - r.left) * m.width / r.width, (e.clientY - r.top) * m.height / r.height]; };
    const line = (a, b) => {
      const r = m.getBoundingClientRect();
      ctx.globalCompositeOperation = this.erase ? 'destination-out' : 'source-over';
      ctx.strokeStyle = '#ff3d6e'; ctx.lineCap = ctx.lineJoin = 'round';
      ctx.lineWidth = +$('#i2i-brush').value * m.width / r.width;
      ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.stroke();
    };
    m.onpointerdown = e => { e.stopPropagation(); drawing = true; last = pos(e); line(last, last); m.setPointerCapture(e.pointerId); };
    m.onpointermove = e => { if (!drawing) return; const p = pos(e); line(last, p); last = p; };
    m.onpointerup = () => drawing = false;
    m.onclick = e => e.stopPropagation();
  },
  invertMask() {
    const m = $('#i2i-mask'), ctx = m.getContext('2d');
    const d = ctx.getImageData(0, 0, m.width, m.height);
    for (let i = 0; i < d.data.length; i += 4) {
      const on = d.data[i + 3] > 20;
      d.data[i] = 255; d.data[i + 1] = 61; d.data[i + 2] = 110; d.data[i + 3] = on ? 0 : 255;
    }
    ctx.putImageData(d, 0, 0);
  },
  maskDataURL() {
    const m = $('#i2i-mask');
    const d = m.getContext('2d').getImageData(0, 0, m.width, m.height);
    let any = false;
    const out = document.createElement('canvas'); out.width = m.width; out.height = m.height;
    const octx = out.getContext('2d'), od = octx.createImageData(m.width, m.height);
    for (let i = 0; i < d.data.length; i += 4) {
      const v = d.data[i + 3] > 20 ? 255 : 0; if (v) any = true;
      od.data[i] = od.data[i + 1] = od.data[i + 2] = v; od.data[i + 3] = 255;
    }
    octx.putImageData(od, 0, 0);
    return any ? out.toDataURL('image/png') : null;
  },
  collect() {
    if (!this.hasImage) throw new Error('Bitte zuerst ein Bild laden.');
    const p = collectParams('i2i');
    p.mode = this.mode;
    p.init_image = $('#i2i-img').toDataURL('image/png');
    p.strength = num('i2i-strength');
    p.mask_blur = num('i2i-blur');
    if (this.mode === 'inpaint') {
      p.mask = this.maskDataURL();
      if (!p.mask) throw new Error('Bitte den zu ändernden Bereich auf dem Bild übermalen.');
      p.inpaint_only_masked = $('#i2i-onlymasked').checked;
    }
    if (this.mode === 'outpaint') p.outpaint = { left: +$('#op-left').value, right: +$('#op-right').value, top: +$('#op-top').value, bottom: +$('#op-bottom').value };
    return p;
  },
  async tag() {
    if (!this.hasImage) return toast('Erst ein Bild laden.', 'err');
    Tagger.open(this.src, { target: 'i2i' });
  },
  async pngInfo() {
    if (!this.src) return toast('Erst ein Bild laden.', 'err');
    try {
      const r = await post('/api/pnginfo', { image: this.src });
      if (r.params) {
        await applyParams('i2i', r.params, { size: false });
        const b = modal(`<h3>Parameter im Bild gefunden</h3><div class="params">${esc(r.parameters)}</div><br>
          <button class="btn primary" id="pi-t2i">In Prompt → Bild übernehmen</button>`);
        $('#pi-t2i', b).onclick = () => { applyParams('t2i', r.params); closeModal(); showTab('txt2img'); };
        toast('Parameter übernommen', 'ok');
      } else if (r.a1111) {
        await applyParams('i2i', r.a1111.params, { size: false });
        importA1111(r.a1111, r.parameters);
        toast('Parameter übernommen', 'ok');
      } else if (r.parameters) {
        modal(`<h3>Bild-Infos</h3><div class="params">${esc(r.parameters)}</div>`);
        const [pos, rest] = r.parameters.split('\nNegative prompt:');
        PromptUI.setText('i2i', pos.trim()); $('#i2i-quality').checked = false;
        if (rest) $('#i2i-negative').value = rest.split('\n')[0].trim();
      } else toast('Keine Generierungsdaten im Bild gefunden.');
    } catch (e) { toast(e.message, 'err'); }
  },
};

// ============================================================ LoRA-Browser
// ============================================================ PC nach LoRAs durchsuchen
const SCAN = {
  timer: null, sel: new Set(), seen: new Set(),
  key: f => `${f.kind || 'lora'}|${f.folder}`,
  async open() {
    modal(`<h3>💻 PC nach LoRAs und Modellen durchsuchen</h3>
      <div class="hint">Durchsucht alle Laufwerke nach LoRAs und Modellen (Checkpoints wie WAI, NoobAI) und prüft, ob sie mit SDXL/WAI/NoobAI funktionieren.
        Gelesen wird nur der Dateikopf – das dauert meist unter einer Minute. Systemordner und bereits eingebundene Ordner werden übersprungen.
        Eingebundene Dateien werden <b>direkt aus ihrem Ordner geladen</b> – nichts wird verschoben oder doppelt gespeichert.</div>
      <div class="row" style="margin:10px 0"><button class="btn primary" id="sc-go">Suche starten</button>
        <button class="btn" id="sc-stop" disabled>Abbrechen</button><span class="hint" id="sc-state"></span></div>
      <div id="sc-list" class="sc-list"></div>
      <div class="row wrap" id="sc-act" style="margin-top:10px;display:none">
        <button class="btn primary" id="sc-link" title="Ordner bleibt, wo er ist – WAI Studio lädt LoRAs und Modelle direkt von dort (kein zusätzlicher Speicher)">Ausgewählte Ordner einbinden</button>
        <button class="btn" id="sc-copy" title="Nur LoRAs: nach models/loras kopieren (Modelle werden immer eingebunden)">LoRAs stattdessen kopieren</button>
        <span class="hint">Einbinden belegt keinen zusätzlichen Platz; Unterordner werden mit eingebunden.</span></div>`);
    $('#sc-go').onclick = async () => { this.sel.clear(); this.seen.clear(); await post('/api/loras/scan', {}); this.poll(); };
    $('#sc-stop').onclick = () => post('/api/loras/scan', { cancel: true });
    $('#sc-link').onclick = () => this.add('link');
    $('#sc-copy').onclick = () => this.add('copy');
    const s = await api('/api/loras/scan');
    if (s.running || s.folders?.length) { (s.folders || []).forEach(f => this.seen.add(this.key(f))); this.draw(s); if (s.running) this.poll(); }
  },
  async poll() {
    clearTimeout(this.timer);
    if (!$('#sc-list')) return;
    let s; try { s = await api('/api/loras/scan'); } catch (e) { return toast(e.message, 'err'); }
    this.draw(s);
    if (s.running) this.timer = setTimeout(() => this.poll(), 700);
    else if (!s.error) {
      const n = k => (s.folders || []).filter(f => (f.kind || 'lora') === k).reduce((a, f) => a + f.ok, 0);
      toast(`Suche fertig: ${n('ckpt')} Modelle, ${n('lora')} LoRAs gefunden`, 'ok');
    }
  },
  famLabel(x) {
    if (x.kind === 'ckpt') return x.family === 'andere' ? 'SDXL (anderer Stil, nicht WAI/NoobAI)' : esc(FAM_NAME[x.family] || x.family) + (x.vpred ? ' · V-Pred' : '');
    return x.family === 'unbekannt' ? 'SDXL – Basismodell nicht angegeben, meist passend' : esc(FAM_NAME[x.family] || x.family);
  },
  draw(s) {
    if (!$('#sc-list')) return;
    $('#sc-go').disabled = !!s.running; $('#sc-stop').disabled = !s.running;
    $('#sc-state').textContent = s.error ? 'Fehler: ' + s.error
      : `${s.running ? '⏳ ' : '✓ '}${s.dirs || 0} Ordner, ${s.files || 0} Dateien geprüft · ${s.seconds || 0} s`
        + (s.running && s.current ? ` · ${s.current.slice(-60)}` : '');
    const folders = s.folders || [];
    folders.forEach(f => { const k = this.key(f); if (!this.seen.has(k)) { this.seen.add(k); if (f.ok && (f.kind !== 'ckpt' || f.files.some(x => x.ok && x.family !== 'andere'))) this.sel.add(k); } });
    const famCount = f => Object.entries(f.files.filter(x => x.ok).reduce((a, x) => (a[x.family] = (a[x.family] || 0) + 1, a), {}))
      .map(([k, n]) => `<span class="fam ${k === 'unbekannt' || k === 'andere' ? 'unk' : k === 'wai' || k === 'beide' ? 'ok' : k === 'noobai' && MODELS.fam !== 'noobai' ? 'mid' : 'unk'}">${n}× ${k === 'unbekannt' || k === 'andere' ? 'SDXL' : esc(FAM_NAME[k] || k)}</span>`).join(' ');
    const block = (kind, title) => {
      const fs = folders.filter(f => (f.kind || 'lora') === kind);
      if (!fs.length) return '';
      return `<h4 class="sc-h">${title}</h4>` + fs.map(f => `
      <details class="sc-f ${f.ok ? '' : 'off'}"><summary>
        <input type="checkbox" data-k="${esc(this.key(f))}" ${this.sel.has(this.key(f)) ? 'checked' : ''} ${f.ok ? '' : 'disabled'}>
        <b>${esc(f.folder)}</b> <span class="hint">${f.ok} passend${f.dups ? ` · ${f.dups} schon vorhanden` : ''}${f.other ? ` · ${f.other} für andere Modelle` : ''}</span> ${famCount(f)}</summary>
        <div class="sc-files">${f.files.map(x => `<div class="${x.ok ? '' : 'off'}">${esc(x.name)} <span class="hint">${x.size_mb >= 1000 ? (x.size_mb / 1000).toFixed(1) + ' GB' : x.size_mb + ' MB'} · ${x.dup ? 'schon in deiner Sammlung' : x.ok ? this.famLabel(x) : 'anderes Modell (z. B. SD 1.5, Flux, Wan, Anima) – passt nicht'}</span></div>`).join('')}</div>
      </details>`).join('');
    };
    $('#sc-list').innerHTML = folders.length ? block('ckpt', '🧠 Modelle (Checkpoints)') + block('lora', '🧩 LoRAs')
      : (s.running ? '<span class="hint">Noch nichts gefunden …</span>' : s.dirs ? '<span class="hint">Nichts Neues gefunden – alles schon eingebunden.</span>' : '');
    $$('#sc-list [data-k]').forEach(c => {
      c.onclick = e => e.stopPropagation();
      c.onchange = () => { c.checked ? this.sel.add(c.dataset.k) : this.sel.delete(c.dataset.k); };
    });
    $('#sc-act').style.display = folders.some(f => f.ok) ? '' : 'none';
  },
  async add(mode) {
    const by = { lora: [], ckpt: [] };
    [...this.sel].forEach(k => { const [kind, ...rest] = k.split('|'); by[kind].push(rest.join('|')); });
    if (!by.lora.length && !by.ckpt.length) return toast('Keinen Ordner ausgewählt.', 'err');
    const msg = [];
    try {
      if (by.ckpt.length) { const r = await post('/api/loras/scan/add', { folders: by.ckpt, mode: 'link', kind: 'ckpt' }); msg.push(`${r.linked.length} Modell-Ordner eingebunden`); }
      if (by.lora.length) {
        const r = await post('/api/loras/scan/add', { folders: by.lora, mode, kind: 'lora' });
        msg.push(mode === 'copy' ? `${r.copied} LoRAs kopiert` : `${r.linked.length} LoRA-Ordner eingebunden`);
      }
      toast(msg.join(' · '), 'ok');
      closeModal(); BR.local(); MODELS.refresh();
    } catch (e) { toast(e.message, 'err'); }
  },
};

const BR = {
  src: ['online', 'local', 'marks'].includes(localStorage.getItem('wai-br-src')) ? localStorage.getItem('wai-br-src') : 'online',
  cursor: null, loaded: false, busy: false, items: [],
  creator: '', favs: [],
  // ---------- Merkliste (gemerkte LoRAs, noch nicht unbedingt installiert) – liegt beim Server, gemeinsam mit dem Handy
  markIds: new Set(),
  isMarked(id) { return this.markIds.has(id); },
  paintMarks() {
    $$('[data-mark]').forEach(b => { const on = this.isMarked(+b.dataset.mark); b.classList.toggle('on', on); b.textContent = b.dataset.long ? (on ? '🔖 Gemerkt' : '🔖 Merken') : '🔖'; });
  },
  /* Stand vom Server holen: am Handy kann inzwischen etwas dazugekommen sein */
  async syncMarks() {
    let ids;
    try {
      const old = localStorage.getItem('wai-br-marks');  // bis 1.6.4 lag die Liste hier im Browser: einmal übernehmen
      if (old) {
        let items = [];
        try { items = JSON.parse(old); } catch { /* unlesbar */ }
        await post('/api/marks/import', { items });
        localStorage.removeItem('wai-br-marks');
      }
      ids = await api('/api/marks/ids');
    } catch { return; }  // beim nächsten Mal
    const changed = ids.length !== this.markIds.size || ids.some(i => !this.markIds.has(i));
    if (!changed) return;
    this.markIds = new Set(ids);
    this.paintMarks();
    if (this.src === 'marks' && this.loaded && activeTab() === 'browser') this.search(true);
  },
  async toggleMark(m) {
    const on = !this.isMarked(m.id);
    try { await post('/api/marks', on ? { on, model: m, video: !!this.video } : { on, id: m.id }); } catch (e) { return toast(e.message, 'err'); }
    this.markIds[on ? 'add' : 'delete'](m.id);
    this.paintMarks();
    toast(on ? `🔖 ${m.name} gemerkt – unter „🔖 Gemerkt“` : `${m.name} aus der Merkliste entfernt`, 'ok');
    if (!on && this.src === 'marks') this.search(true);
  },
  async marks() {
    const req = this.req;
    await this._sync;  // erst die Liste von früher übernehmen
    const all = await api('/api/marks'), list = all.filter(x => !!x._video === !!this.video);
    this.markIds = new Set(all.map(x => x.id));
    let ids = null;
    try { ids = await api('/api/civitai/installed_ids'); } catch { /* Stand von damals anzeigen */ }
    if (req !== this.req || this.src !== 'marks') return;  // inzwischen andere Ansicht angefordert
    if (ids) {
      const inst = new Set(this.video ? ids.video : ids.image);
      list.forEach(m => m.versions.forEach(v => v.installed = inst.has(v.id)));
    }
    $('#br-info').textContent = list.length ? `${list.length} gemerkte ${this.video ? 'Video-' : ''}LoRAs` : '';
    $('#br-grid').innerHTML = list.length ? '' : '<span class="hint">Noch nichts gemerkt – auf einer Karte oder in der Detailansicht auf 🔖 klicken.</span>';
    this.items = list;
    list.forEach(m => $('#br-grid').appendChild(this.card(m)));
    this.loadPrices(list);
    $('#br-more').classList.add('hidden');
  },
  addHistory(q) {
    q = q.trim(); if (!q) return;
    const h = [q, ...this.history().filter(x => x.toLowerCase() !== q.toLowerCase())].slice(0, 15);
    localStorage.setItem('wai-br-hist', JSON.stringify(h));
    this.drawHistory();
  },
  history() { try { return JSON.parse(localStorage.getItem('wai-br-hist') || '[]'); } catch { return []; } },
  drawHistory() { $('#br-hist').innerHTML = this.history().map(q => `<option value="${esc(q)}"></option>`).join(''); },
  isFav(name) { return !!name && this.favs.some(f => f.name.toLowerCase() === name.toLowerCase()); },
  async loadFavs() { try { this.favs = await api('/api/creators/favs'); } catch { this.favs = []; } },
  async toggleFav(name, on = !this.isFav(name)) {
    if (!name) return;
    try { this.favs = await post('/api/creators/favs', { name, on }); } catch (e) { return toast(e.message, 'err'); }
    toast(on ? `★ ${name} gemerkt – unter „★ Ersteller“` : `${name} aus den Lieblings-Erstellern entfernt`, 'ok');
    $$(`[data-fav-c]`).forEach(b => { if (b.dataset.favC.toLowerCase() === name.toLowerCase()) { b.classList.toggle('on', on); b.textContent = on ? '★' : '☆'; } });
  },
  // ---------- Buzz: Preis auf den Karten, Guthaben, Freischalten. Gekauft wird immer auf Civitai selbst (Programmen ist das gesperrt).
  pay: '', prices: {}, buzz: null, buzzT: 0, buying: null,
  BOLT: '<svg class="bolt" viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 2 4 13.6h6.6L9.8 22 20 10h-7.3z"/></svg>',
  num: n => Number(n).toLocaleString('de-DE'),
  /* Kostet die Version etwas? { until, price, was, blue, owned } oder null. Der Preis kommt mit loadPrices() nach. */
  offer(m, v) {
    const p = this.prices[m.id], o = p && v.id in p ? p[v.id] : v.paid;
    return o && !(o.until && Date.parse(o.until) < Date.now()) ? o : null;
  },
  day: (t, long) => new Date(t).toLocaleString('de-DE', long ? { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' } : { day: 'numeric', month: 'numeric' }),
  buzzTag(m) {
    const v = m.versions[0], o = v.installed ? null : this.offer(m, v);
    if (!o) return '';
    if (o.owned) return '<span class="tagb buzz own" title="Auf Civitai schon freigeschaltet">✓ freigeschaltet</span>';
    return `<span class="tagb buzz" title="${o.price ? `Kostet auf Civitai ${this.num(o.price)} Buzz` : 'Kostet auf Civitai Buzz'}${o.until ? `, ab ${this.day(o.until, true)} Uhr kostenlos` : ' (dauerhaft)'}">${this.BOLT}${o.price ? this.num(o.price) : 'Buzz'}${o.until ? ` · frei ab ${this.day(o.until)}` : ''}</span>`;
  },
  async loadPrices(list, fresh = false) {
    // paid fehlt (undefined) bei LoRAs, die vor 1.9 gemerkt wurden
    const ids = list.filter(m => fresh || m.versions.some(v => v.paid !== null)).map(m => m.id);
    for (let i = 0; i < ids.length; i += 100) {
      const part = ids.slice(i, i + 100);
      try { Object.assign(this.prices, await api(`/api/civitai/prices?ids=${part}${fresh ? '&fresh=true' : ''}`)); } catch (e) { if (fresh) throw e; return; }  // dann ohne Preis
      part.forEach(id => {
        const m = list.find(x => x.id === id);
        $$(`#br-grid .lcard[data-mid="${id}"] .thumb`).forEach(t => { $('.buzz', t)?.remove(); t.insertAdjacentHTML('beforeend', this.buzzTag(m)); });
        if (this.shown?.m.id === id) { this.paintVersions(); this.renderActions(this.shown.m, this.shown.v); }
      });
    }
  },
  verName(m, v) {
    const o = v.installed ? null : this.offer(m, v);
    return `${v.name} (${v.baseModel})${v.installed ? ' ✓' : o && !o.owned ? ` ⚡ ${o.price ? this.num(o.price) : 'Buzz'}` : ''}`;
  },
  paintVersions() { const { m } = this.shown; $$('#ld-ver option').forEach(x => { x.textContent = this.verName(m, m.versions[+x.value]); }); },
  /* Guthaben oben neben der Suche, höchstens einmal pro Minute frisch */
  async loadBuzz(fresh = false) {
    if (!fresh && Date.now() - this.buzzT < 60000) return;
    this.buzzT = Date.now();
    const b = $('#br-buzz');
    try { this.buzz = await api('/api/civitai/buzz'); }
    catch (e) { this.buzz = null; b.classList.toggle('hidden', !b.textContent); b.title = 'Buzz-Guthaben: ' + e.message; return; }
    b.classList.toggle('hidden', !this.buzz.login);
    if (!this.buzz.login) { b.textContent = ''; return; }
    const cols = [['yellow', 'Gelb'], ['green', 'Grün'], ['blue', 'Blau']], show = cols.filter(([c]) => this.buzz[c] || c === this.buzz.pays);
    b.innerHTML = show.map(([c]) => `<span class="bz-${c}">${this.BOLT}${this.num(this.buzz[c])}</span>`).join('');
    b.title = `Dein Buzz auf Civitai: ${cols.map(([c, n]) => `${n} ${this.num(this.buzz[c])}`).join(' · ')}. Anklicken: Buzz auf Civitai aufladen.`;
    b.href = `${this.site()}/purchase/buzz`;
    if (this.shown) this.renderActions(this.shown.m, this.shown.v);
  },
  site: () => CONFIG?.civitai_base_url || 'https://civitai.red',
  /* Statt „Herunterladen“: Preis, eigenes Guthaben und der Weg zum Freischalten */
  renderBuy(el, m, v, o) {
    const b = this.buzz, name = { yellow: 'gelbe', green: 'grüne' }[b?.pays];
    let own = '';
    if (b && !b.login) own = 'Preis und Guthaben siehst du, wenn du bei Civitai angemeldet bist (Einstellungen → Civitai-Login).';
    else if (b && o.price) {
      const best = Math.max(b[b.pays], o.blue ? b.blue : 0);
      own = `Du hast ${this.num(b[b.pays])} ${name}${o.blue ? ` und ${this.num(b.blue)} blaue` : ''} Buzz${best >= o.price ? ', das reicht.' : `, es fehlen ${this.num(o.price - best)}.`}`
        + (o.blue ? ' Bezahlen geht mit einer der beiden Farben.' : b.blue ? ' Blaue Buzz nimmt der Ersteller hier nicht an.' : '');
    }
    el.innerHTML = `<div class="buy">
      <div class="buy-p">${this.BOLT}<b>${o.price ? `${this.num(o.price)} Buzz` : 'Kostet Buzz'}</b>${o.was > o.price ? `<s>${this.num(o.was)}</s>` : ''}<span>${o.until ? `Ab ${this.day(o.until, true)} Uhr kostenlos` : 'Dauerhaft kostenpflichtig'}</span></div>
      ${own ? `<div class="hint">${own}</div>` : ''}
      <div class="row wrap"><a class="btn primary" id="ld-buy" target="_blank" href="${this.site()}/models/${m.id}?modelVersionId=${v.id}">Auf Civitai freischalten ↗</a>
        <button class="btn" id="ld-chk">Schon freigeschaltet?</button></div>
      <div class="hint">Bezahlt wird auf Civitai, aus anderen Programmen heraus ist das dort gesperrt. Komm danach hierher zurück, dann kannst du die LoRA herunterladen.</div></div>`;
    $('#ld-buy').onclick = () => { this.buying = v.id; };
    $('#ld-chk').onclick = async e => {
      const x = e.target; x.disabled = true; x.textContent = 'Prüfe …';
      try { if (!await this.recheck(m, v)) toast(b && !b.login ? 'Dafür bitte zuerst bei Civitai anmelden (Einstellungen).' : 'Auf Civitai noch nicht freigeschaltet.'); } catch (er) { toast(er.message, 'err'); }
      if (x.isConnected) { x.disabled = false; x.textContent = 'Schon freigeschaltet?'; }
    };
  },
  /* Inzwischen gekauft? */
  async recheck(m, v) {
    await this.loadPrices([m], true);
    const o = this.offer(m, v);
    if (o && !o.owned) return false;
    this.buying = null;
    toast(`„${m.name}“ ist freigeschaltet und kann jetzt geladen werden`, 'ok');
    this.loadBuzz(true);
    return true;
  },
  /* Nur LoRAs eines Erstellers (online) zeigen. */
  showCreator(name) {
    this.creator = name || '';
    if (this.src !== 'online') {
      this.src = 'online';
      $$('#br-source button').forEach(x => x.classList.toggle('active', x.dataset.src === 'online'));
    }
    if (name) { $('#br-query').value = ''; $('#br-sort').value = 'Newest'; }
    showTab('browser');
    this.search(true);
  },
  /* Fehlende LoRA (z. B. aus fremden Bild-Infos) online suchen: Dateiname → Suchbegriff. */
  findOnline(file) {
    let words = file.replace(/\.safetensors$/i, '').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/([a-zA-Z])(\d)/g, '$1 $2')
      .replace(/(\d)([a-zA-Z])/g, '$1 $2').replace(/[_\-.()\[\]]+/g, ' ')
      .replace(/\b(illustrious|ilxl|il|xl|sdxl|pony|noob(ai)?|lora|v?\d+)\b/gi, ' ').split(/\s+/).filter(Boolean);
    const plain = words.filter(w => !/^[A-Z0-9]{3,}$/.test(w));
    if (plain.length >= 2) words = plain;
    this.creator = ''; this.pay = $('#br-pay').value = '';
    if (this.src !== 'online') {
      this.src = 'online';
      $$('#br-source button').forEach(x => x.classList.toggle('active', x.dataset.src === 'online'));
    }
    $('#br-query').value = words.join(' ') || file;
    showTab('browser');
    this.search(true);
  },
  async favsDialog() {
    await this.loadFavs();
    const body = modal(`<h3>★ Lieblings-Ersteller</h3>
      <div class="hint">Anklicken zeigt nur die LoRAs dieses Erstellers. Merken kannst du Ersteller über den ☆ neben ihrem Namen (auf den Karten und in der Detailansicht).</div>
      <div class="row" style="margin:10px 0"><input id="fv-new" placeholder="Civitai-Benutzername hinzufügen …" style="flex:1" data-noac><button class="btn" id="fv-add">＋ Merken</button></div>
      <div class="fav-list" id="fv-list"></div>`);
    const draw = () => {
      $('#fv-list').innerHTML = this.favs.length ? this.favs.map(f => `
        <div class="fav-row ${f.name === this.creator ? 'cur' : ''}" data-n="${esc(f.name)}">
          <span class="fav-av">${f.avatar ? `<img src="${esc(f.avatar)}">` : esc(f.name[0].toUpperCase())}</span>
          <b>${esc(f.name)}</b><span class="hint">seit ${esc(f.added || '')}</span>
          <button class="btn small" data-show="${esc(f.name)}">Ihre LoRAs zeigen</button>
          <button class="btn small danger" data-rm="${esc(f.name)}" title="Aus den Favoriten entfernen">✕</button></div>`).join('')
        : '<span class="hint">Noch keine Ersteller gemerkt.</span>';
      $$('#fv-list .fav-row').forEach(r => r.onclick = e => { if (e.target.closest('[data-rm]')) return; closeModal(); this.showCreator(r.dataset.n); });
      $$('#fv-list [data-rm]').forEach(b => b.onclick = async e => { e.stopPropagation(); await this.toggleFav(b.dataset.rm, false); draw(); });
    };
    $('#fv-add', body).onclick = async () => { const n = $('#fv-new').value.trim(); if (n) { await this.toggleFav(n, true); $('#fv-new').value = ''; draw(); } };
    $('#fv-new', body).onkeydown = e => { if (e.key === 'Enter') $('#fv-add').click(); };
    draw();
  },
  init() {
    this.loadFavs();
    this._sync = this.syncMarks();
    window.addEventListener('focus', () => {
      if (activeTab() !== 'browser') return;
      this.syncMarks();
      if (this.src !== 'local') this.loadBuzz();
      const s = this.shown;  // zurück von Civitai: freigeschaltet?
      if (s && this.buying === s.v.id && $('#ld-buy')) this.recheck(s.m, s.v).catch(() => {});
    });
    this.drawHistory();
    $('#br-favs').onclick = () => this.favsDialog();
    $('#br-search').onclick = () => this.search(true);
    $('#br-query').onkeydown = e => { if (e.key === 'Enter') this.search(true); };
    // „Installiert“: schon beim Tippen filtern
    $('#br-query').oninput = () => { if (this.src === 'local') { clearTimeout(this._qt); this._qt = setTimeout(() => this.local(), 200); } };
    $('#br-sort').onchange = $('#br-period').onchange = () => this.search(true);
    try { this.pay = localStorage.getItem('wai-br-pay') || ''; } catch { /* egal */ }
    $('#br-pay').value = this.pay;
    $('#br-pay').onchange = e => {
      this.pay = e.target.value;
      try { localStorage.setItem('wai-br-pay', this.pay); } catch { /* egal */ }
      this.search(true);
    };
    $('#br-cat').innerHTML = loraCat.options();
    $('#br-cat').onchange = e => { loraCat.set(e.target.value); this.search(true); };
    // Normal / 18+: dieselbe Einstellung wie „NSFW-Inhalte im LoRA-Browser anzeigen“
    this.nsfwSeg();
    $$('#br-nsfw button').forEach(b => b.onclick = async () => {
      const on = b.dataset.v === '1';
      if (on === !!CONFIG.show_nsfw) return;
      try { CONFIG = await post('/api/config', { show_nsfw: on }); } catch (e) { return toast('Nicht gespeichert: ' + e.message, 'err'); }
      if ($('#set-nsfw')) $('#set-nsfw').checked = on;
      SET.dim?.(); this.nsfwSeg(); this.search(true);
    });
    $('#br-more').onclick = () => this.search(false);
    $$('#br-source button').forEach(b => b.onclick = () => {
      // Stelle unter „Installiert“ merken – nach einem Abstecher zu Civitai/Merkliste geht es dort weiter
      if (this.src === 'local' && !this.video && b.dataset.src !== 'local') {
        const a = mainAnchor($('#br-grid'), '.lcard[data-n]');
        this._restore = a && { top: a.top, name: a.el?.dataset.n, off: a.off, n: $$('#br-grid .lcard[data-n]').length, key: this._lkey };
        this._lkey = null;  // Raster zeigt gleich andere Karten
      }
      this.src = b.dataset.src;
      try { localStorage.setItem('wai-br-src', this.src); } catch { /* egal */ }
      $$('#br-source button').forEach(x => x.classList.toggle('active', x === b));
      this.search(true);
    });
    // beim Öffnen gleich die zuletzt benutzte Ansicht (z. B. „Installiert“ – ohne erst Civitai zu fragen)
    $$('#br-source button').forEach(x => x.classList.toggle('active', x.dataset.src === this.src));
    $$('#br-kind button').forEach(b => b.onclick = () => this.setVideo(b.dataset.kind === 'video' ? 'all' : ''));
  },
  nsfwSeg() { $$('#br-nsfw button').forEach(b => b.classList.toggle('active', (b.dataset.v === '1') === !!CONFIG.show_nsfw)); },
  /* Bild-LoRAs (WAI/SDXL) oder Video-LoRAs (Wan 2.2, landen in models/video_loras). */
  setVideo(v) {
    this.video = v || '';
    $$('#br-kind button').forEach(x => x.classList.toggle('active', (x.dataset.kind === 'video') === !!this.video));
    $('#br-cat').classList.toggle('hidden', !!this.video);
    $('#tab-browser').classList.toggle('video-mode', !!this.video);
    this.search(true);
  },
  videoMode(model) {
    showTab('browser');
    if (this.src !== 'online') { this.src = 'online'; $$('#br-source button').forEach(x => x.classList.toggle('active', x.dataset.src === 'online')); }
    this.setVideo(model || 'all');
  },
  async localVideo() {
    this.selPaint();
    const req = this.req;
    const list = await api('/api/video/loras').catch(() => []);
    if (req !== this.req || this.src !== 'local' || !this.video) return;
    const f = $('#br-query').value.toLowerCase();
    const items = this.sorted(list.filter(l => !f || (l.title + ' ' + l.name + ' ' + l.trainedWords.join(' ')).toLowerCase().includes(f)));
    $('#br-info').innerHTML = this.sortSel() + `${items.length} installierte Video-LoRAs (models/video_loras)`;
    this.bindSort(() => this.localVideo());
    $('#br-grid').innerHTML = items.length ? '' : '<span class="hint">Noch keine Video-LoRAs – unter „Civitai durchsuchen“ welche herunterladen.</span>';
    items.forEach(l => {
      const el = document.createElement('div');
      el.className = 'lcard';
      const pair = 'high' in l.files && 'low' in l.files;
      el.innerHTML = `<div class="thumb">${l.preview ? `<img src="${l.preview}" loading="lazy">` : '<div class="noimg big">🎬</div>'}
          <span class="tagb">${esc(l.base || 'Wan 2.2')}</span><span class="tagb r">${pair ? 'High + Low' : '1 Datei'}</span></div>
        <div class="meta"><div class="title" title="${esc(l.name)}">${esc(l.title)}</div>
        <div class="sub" style="display:block;margin:2px 0 4px">${l.trainedWords?.length ? `Aktivierung: <b>${esc(l.trainedWords.slice(0, 5).join(', '))}${l.trainedWords.length > 5 ? ' …' : ''}</b>` : '<span class="hint">keine Aktivierungswörter</span>'}</div>
        <div class="sub"><button class="btn small primary" data-a="use">🎬 Im Video verwenden</button>
          <button class="btn small danger" data-a="del">✕</button></div></div>`;
      $('[data-a=use]', el).onclick = e => {
        e.stopPropagation();
        VID.addLora(l);
        VID.renderLoras(); showTab('video'); toast(`${l.title} → Bild → Video`, 'ok');
      };
      $('[data-a=del]', el).onclick = async e => {
        e.stopPropagation();
        if (!await ask(`Video-LoRA „${l.title}“ löschen?`, { ok: 'Löschen', danger: true })) return;
        try { await del('/api/video/loras/' + encodeURIComponent(l.name)); } catch (er) { return toast(er.message, 'err'); }
        this.localVideo();
      };
      $('#br-grid').appendChild(el);
    });
    $('#br-more').classList.add('hidden');
  },
  async search(reset) {
    if (this.busy && !reset) return;
    const req = this.req = (this.req || 0) + 1; // nur die zuletzt angeforderte Ansicht zählt
    this.busy = true; this.loaded = true;
    this.selPaint();  // Auswahl-Leiste gehört nur zu „Installiert“
    $('#br-pay').classList.toggle('hidden', this.src !== 'online');
    if (this.src !== 'local') this.loadBuzz();
    if (reset) {
      this.cursor = null; this.items = [];
      if (this.src !== 'local' && activeTab() === 'browser') $('main').scrollTop = 0;  // neue Suche beginnt oben
      const txt = this.src === 'local' ? 'Lade installierte LoRAs …' : this.src === 'marks' ? 'Lade Merkliste …' : 'Suche auf Civitai …';
      // „Installiert“ aus dem Zwischenspeicher kommt sofort – dann keinen Ladekreis aufblitzen lassen
      if (!(this.src === 'local' && LORAS.data && !this.video)) $('#br-grid').innerHTML = `<div class="br-loading"><span class="ldspin"></span> ${txt}</div>`;
    }
    const more = $('#br-more');
    if (!reset) { more.disabled = true; more.classList.add('loading'); more.innerHTML = '<span class="ldspin"></span> Lade weitere …'; }
    $('#br-info').textContent = 'Lade …';
    try {
      if (this.src === 'local') return await (this.video ? this.localVideo() : this.local());
      if (this.src === 'marks') return await this.marks();
      const query = $('#br-query').value.trim();
      if (reset && query) this.addHistory(query);
      // Relevanz mit Suchbegriff: ohne Zeitraum (Civitai sortiert dann selbst nach Treffergüte)
      const rel = query && $('#br-sort').value === 'Relevance';
      $('#br-period').disabled = rel; $('#br-period').title = rel ? 'Bei „Relevanz“ wird der ganze Zeitraum durchsucht' : '';
      const qs = new URLSearchParams({ query, sort: $('#br-sort').value, period: $('#br-period').value });
      if (this.cursor) qs.set('cursor', this.cursor);
      if (this.creator) qs.set('username', this.creator);
      const ctag = loraCat.def($('#br-cat').value)[2];
      if (ctag && !this.video) qs.set('tag', ctag);
      if (this.video) qs.set('video', this.video);
      if (this.pay) qs.set('pay', this.pay);
      const r = await api('/api/civitai/loras?' + qs);
      if (req !== this.req || this.src !== 'online') return;
      this.cursor = r.nextCursor; this.blur = r.blur;
      this.items.push(...r.items);
      $('#br-grid .br-loading')?.remove();
      r.items.forEach(m => $('#br-grid').appendChild(this.card(m)));
      this.loadPrices(r.items);
      if (this.pay && r.items[0] && !('paid' in r.items[0].versions[0])) toast('Der Preis-Filter ist neu. Bitte WAI Studio einmal neu starten.', 'err');
      const kind = { free: 'kostenlose ', paid: 'kostenpflichtige ' }[this.pay] || '';
      if (!this.items.length) $('#br-grid').innerHTML = `<span class="hint">Keine ${kind}LoRA gefunden.${this.cursor ? ' „Mehr laden“ sucht weiter.' : ''}</span>`;
      else $('#br-grid > .hint')?.remove();
      $('#br-info').innerHTML = (this.creator ? `<span class="creator-filter">${this.isFav(this.creator) ? '★' : '👤'} Nur von <b>${esc(this.creator)}</b> <button class="btn small" id="br-cr-x" title="Filter aufheben">✕</button></span> ` : '')
        + (this.video ? `${this.items.length} ${kind}Video-LoRAs für Bild → Video (Basis: ${esc(r.bases.join(', '))}) – High/Low-Paare werden zusammen geladen`
          : `${this.items.length} ${kind}${loraCat.def($('#br-cat').value)[4]}LoRAs · nur kompatibel mit WAI (Basis: ${esc(r.bases.join(', '))})`);
      if ($('#br-cr-x')) $('#br-cr-x').onclick = () => this.showCreator('');
      $('#br-more').classList.toggle('hidden', !this.cursor);
    } catch (e) { if (req === this.req) { $('#br-info').textContent = ''; $('#br-grid .br-loading')?.remove(); toast(e.message, 'err'); } }
    finally {
      if (req === this.req) this.busy = false;
      if (!reset) { more.disabled = false; more.classList.remove('loading'); more.textContent = 'Mehr laden'; }
    }
  },
  media(img, cls = '') {
    const blur = this.blur && img.nsfwLevel > 1;
    const m = img.type === 'video'
      ? `<video src="${esc(img.url)}" muted loop autoplay playsinline class="${blur ? 'blur' : ''} ${cls}"></video>`
      : `<img src="${esc(img.url)}" loading="lazy" class="${blur ? 'blur' : ''} ${cls}">`;
    return m + (blur ? '<div class="nsfw-cover">NSFW</div>' : '');
  },
  card(m) {
    const v = m.versions[0];
    const imgs = m.versions.flatMap(x => x.images);
    const img = imgs[0];
    const el = document.createElement('div');
    el.className = 'lcard'; el.dataset.mid = m.id;
    el.innerHTML = `<div class="thumb ring-host" data-files="${esc(JSON.stringify(m.versions.map(x => x.file.name)))}">${img ? this.media(img) : ''}
        <span class="tagb">${esc(v.baseModel)}</span>${m.versions.some(x => x.installed) ? '<span class="tagb r">✓ installiert</span>' : ''}
        <button class="mark-b ${this.isMarked(m.id) ? 'on' : ''}" data-mark="${m.id}" title="Merken (unter „🔖 Gemerkt“)">🔖</button>${this.buzzTag(m)}</div>
      <div class="meta"><div class="title" title="${esc(m.name)}">${esc(m.name)}</div>
      <div class="sub"><span>⬇ ${fmtNum(m.stats.downloadCount)}</span><span>👍 ${fmtNum(m.stats.thumbsUpCount)}</span>${m.creator ? `<span class="cr-link" data-cr="${esc(m.creator)}" title="Nur LoRAs von ${esc(m.creator)} zeigen">${esc(m.creator)}</span><button class="fav-c ${this.isFav(m.creator) ? 'on' : ''}" data-fav-c="${esc(m.creator)}" title="Ersteller merken">${this.isFav(m.creator) ? '★' : '☆'}</button>` : ''}</div></div>`;
    const crl = $('.cr-link', el); if (crl) crl.onclick = e => { e.stopPropagation(); this.showCreator(m.creator); };
    const fvb = $('.fav-c', el); if (fvb) fvb.onclick = e => { e.stopPropagation(); this.toggleFav(m.creator); };
    $('.mark-b', el).onclick = e => { e.stopPropagation(); this.toggleMark(m); };
    const second = imgs[1];
    if (second && second.type !== 'video') {
      const t = $('.thumb img', el);
      if (t) { el.onmouseenter = () => t.src = second.url; el.onmouseleave = () => t.src = img.url; }
    }
    el.onclick = () => this.detail(m);
    return el;
  },
  detail(m, vIndex = 0) {
    const v = m.versions[vIndex];
    this.shown = { m, v };  // was gerade im Detailfenster steht (Download-Rückmeldungen nur dorthin)
    const opts = m.versions.map((x, i) => `<option value="${i}" ${i === vIndex ? 'selected' : ''}>${esc(this.verName(m, x))}</option>`).join('');
    const base = (CONFIG?.civitai_base_url || 'https://civitai.red');
    const body = modal(`
      <div class="detail">
        <div>
          <div class="ring-host big" data-files="${esc(JSON.stringify([v.file.name]))}">
          ${v.images[0] ? (v.images[0].type === 'video' ? `<video class="detail-big" id="ld-big" src="${esc(v.images[0].full)}" controls autoplay muted loop></video>` : `<img class="detail-big" id="ld-big" src="${esc(v.images[0].full)}">`) : '<div class="detail-big" style="height:300px"></div>'}
          </div>
          <div class="detail-imgs">${v.images.map((im, i) => `<div style="position:relative" data-i="${i}">${this.media(im)}</div>`).join('')}</div>
        </div>
        <div>
          <h2 style="margin-top:0">${esc(m.name)}</h2>
          <div class="hint">von <span class="cr-link" data-cr="${esc(m.creator || '')}">${esc(m.creator)}</span> <button class="fav-c ${this.isFav(m.creator) ? 'on' : ''}" data-fav-c="${esc(m.creator || '')}" title="Ersteller merken">${this.isFav(m.creator) ? '★' : '☆'}</button> · ⬇ ${fmtNum(m.stats.downloadCount)} · 👍 ${fmtNum(m.stats.thumbsUpCount)} · ${esc(m.type)}</div>
          <br><label>Version <select id="ld-ver">${opts}</select></label>
          <div class="hint">Basis: <b>${esc(v.baseModel)}</b> · Datei: ${esc(v.file.name)} · ${(v.file.sizeKB / 1024).toFixed(0)} MB</div><br>
          ${v.trainedWords.length ? `<h4>Trigger-Wörter <span class="hint">(klicken = kopieren)</span></h4><div class="words">${v.trainedWords.map(w => `<span class="word">${esc(w)}</span>`).join('')}</div><br>` : '<div class="hint">Keine Trigger-Wörter nötig.</div><br>'}
          <div class="row wrap" id="ld-actions"></div>
          <div class="hint" id="ld-dl"></div>
          <div class="row"><button class="btn small mark-l ${this.isMarked(m.id) ? 'on' : ''}" data-mark="${m.id}" data-long="1">${this.isMarked(m.id) ? '🔖 Gemerkt' : '🔖 Merken'}</button>
            <a href="${base}/models/${m.id}?modelVersionId=${v.id}" target="_blank">Auf Civitai öffnen ↗</a></div>
          <h4>Beschreibung</h4><div class="desc">${sanitizeHTML(v.description || m.description) || '<span class="hint">–</span>'}</div>
          <div class="words" style="margin-top:8px">${m.tags.map(t => `<span class="chip">${esc(t)}</span>`).join('')}</div>
        </div>
      </div>`);
    $$('[data-fav-c]', body).forEach(b => b.onclick = e => { e.stopPropagation(); this.toggleFav(b.dataset.favC); });
    $$('.cr-link', body).forEach(c => c.onclick = () => { closeModal(); this.showCreator(c.dataset.cr); });
    $('#ld-ver', body).onchange = e => this.detail(m, +e.target.value);
    $('.mark-l', body).onclick = () => this.toggleMark(m);
    $$('.word', body).forEach(w => w.onclick = () => { navigator.clipboard.writeText(w.textContent); toast('Kopiert: ' + w.textContent); });
    $$('.detail-imgs > div', body).forEach(d => d.onclick = () => {
      const im = v.images[+d.dataset.i]; const b = $('#ld-big', body);
      if (b && im.type !== 'video' && b.tagName === 'IMG') b.src = im.full;
      $('.blur', d)?.classList.remove('blur'); $('.nsfw-cover', d)?.remove();
    });
    // Rechtsklick auf ein Beispielbild → als Vorschau der installierten LoRA übernehmen
    const prevMenu = (e, im) => {
      if (!im || this.video) return;
      e.preventDefault();
      CtxMenu.open(e.clientX, e.clientY, [v.installed
        ? { label: '🖼 Als Vorschau festlegen', act: () => this.setPreview(v, im) }
        : { label: '🖼 Als Vorschau festlegen (erst installieren)', off: true, act: () => {} }]);
    };
    $$('.detail-imgs > div', body).forEach(d => d.oncontextmenu = e => prevMenu(e, v.images[+d.dataset.i]));
    const big = $('#ld-big', body);
    if (big) big.oncontextmenu = e => prevMenu(e, v.images.find(im => im.full === big.getAttribute('src')) || v.images[0]);
    this.renderActions(m, v);
    if (!this.prices[m.id]) this.loadPrices([m]);
    if (this.offer(m, v)) this.loadBuzz();
    DL.paint();
  },
  async setPreview(v, im) {
    try {
      const r = await post('/api/loras/set-preview', { name: v.file.name, url: im.full || im.url });
      toast('Vorschau festgelegt');
      $$(`#br-grid .lcard[data-n="${CSS.escape(v.file.name)}"] .thumb img`).forEach(i => i.src = r.preview);
    } catch (e) { toast('Vorschau: ' + e.message, 'err'); }
  },
  /* Knöpfe nur neu zeichnen, wenn genau diese LoRA-Version noch offen ist – ein Download kann fertig werden,
     während längst eine andere LoRA angezeigt wird. */
  renderActions(m, v) {
    const el = $('#ld-actions'); if (!el) return;
    if (this.shown?.m !== m || this.shown?.v !== v || $('#modal')?.classList.contains('hidden')) return;
    const local = { name: v.file.name, title: m.name, trainedWords: v.trainedWords, preview: v.images[0]?.url };
    const o = v.installed || (v.files || [v.file]).some(f => DL.active(f.name)) ? null : this.offer(m, v);
    if (o && !o.owned) return this.renderBuy(el, m, v, o);
    if (this.video) {
      const files = v.files || [v.file];
      const mb = files.reduce((a, f) => a + f.sizeKB, 0) / 1024;
      if (v.installed) {
        el.innerHTML = `<span class="chip ok">✓ Installiert</span> <button class="btn small primary" id="ld-vuse">🎬 Im Video verwenden</button>`;
        $('#ld-vuse').onclick = async () => {
          const list = await api('/api/video/loras').catch(() => []);
          const g = list.find(x => files.some(f => Object.values(x.files).includes(f.name)));
          VID.addLora(g);
          VID.renderLoras(); closeModal(); showTab('video');
        };
      } else if (files.some(f => DL.active(f.name))) {
        el.innerHTML = '<span class="chip">⬇ wird heruntergeladen …</span>';
      } else {
        el.innerHTML = `<button class="btn primary" id="ld-dl-btn">⬇ Herunterladen (${files.length > 1 ? files.length + ' Dateien, ' : ''}${mb.toFixed(0)} MB)</button>`;
        $('#ld-dl-btn').onclick = () => this.download(m, v);
      }
      return;
    }
    if (v.installed) {
      el.innerHTML = `<span class="chip ok">✓ Installiert</span>
        <button class="btn small primary" id="ld-use">In Prompt → Bild verwenden</button>
        <button class="btn small" id="ld-use-comic">Im Comic verwenden</button>`;
      $('#ld-use').onclick = () => { addLora('t2i', local); closeModal(); showTab('txt2img'); };
      $('#ld-use-comic').onclick = () => { Comic.addLora(local); closeModal(); showTab('comic'); };
    } else if (DL.active(v.file.name)) {
      el.innerHTML = '<span class="chip">⬇ wird heruntergeladen …</span>';
    } else {
      el.innerHTML = `<button class="btn primary" id="ld-dl-btn">⬇ Herunterladen (${(v.file.sizeKB / 1024).toFixed(0)} MB)</button>`;
      $('#ld-dl-btn').onclick = () => this.download(m, v);
    }
  },
  /* Doppelklick darf keinen zweiten Download starten: Version bis zur Antwort des Servers sperren. */
  async download(m, v) {
    this.dlPending = this.dlPending || new Set();
    if (this.dlPending.has(v.id)) return;
    this.dlPending.add(v.id);
    const btn = $('#ld-dl-btn'); if (btn) { btn.disabled = true; btn.textContent = '⬇ Starte …'; }
    try { await this._download(m, v); } finally { this.dlPending.delete(v.id); this.renderActions(m, v); }
  },
  async _download(m, v) {
    const sfw = v.images.find(i => i.nsfwLevel <= 1 && i.type !== 'video') || v.images.find(i => i.type !== 'video');
    if (this.video) {  // Video-LoRA: alle Dateien der Version (High + Low Noise) nach models/video_loras
      const files = v.files || [v.file];
      try {
        for (const f of files) {
          if (DL.active(f.name)) continue;
          const r = await post('/api/download', { url: f.downloadUrl, filename: f.name, kind: 'video_lora',
            meta: { modelId: m.id, modelName: m.name, versionId: v.id, versionName: v.name, baseModel: v.baseModel,
                    trainedWords: v.trainedWords, preview: (sfw || v.images[0])?.url, creator: m.creator } });
          DL.track({ id: r.id, name: f.name, kind: 'video_lora', status: 'startet', done: 0, total: 0, speed: 0 });
          DL.watch(r.id, d => {
            if (d.status === 'fertig' && files.every(x => !DL.active(x.name) || x.name === f.name)) {
              v.installed = true; this.renderActions(m, v); toast(`Video-LoRA installiert: ${m.name}`, 'ok');
            }
            if (d.status === 'fehler') { toast(d.error, 'err'); this.renderActions(m, v); }
          });
        }
        toast(`Download gestartet: ${m.name}${files.length > 1 ? ` (${files.length} Dateien)` : ''}`);
        this.renderActions(m, v); DL.paint(); DL.poll();
      } catch (e) { toast(e.message, 'err'); }
      return;
    }
    try {
      const r = await post('/api/download', {
        url: v.file.downloadUrl, filename: v.file.name, kind: 'lora',
        meta: { modelId: m.id, modelName: m.name, versionId: v.id, versionName: v.name, baseModel: v.baseModel, modelTags: m.tags,
                trainedWords: v.trainedWords, preview: sfw?.url, creator: m.creator },
      });
      toast(`Download gestartet: ${v.file.name}`);
      DL.track({ id: r.id, name: v.file.name, kind: 'lora', status: 'startet', done: 0, total: 0, speed: 0 });
      this.renderActions(m, v); DL.paint(); DL.poll();
      DL.watch(r.id, d => {
        if (d.status === 'fertig') {
          v.installed = true;
          this.renderActions(m, v);  // zeichnet nur, wenn diese LoRA noch offen ist
          toast(`LoRA installiert: ${m.name}`, 'ok');
        }
        if (d.status === 'fehler') { toast(d.error, 'err'); this.renderActions(m, v); }
      });
    } catch (e) { toast(e.message, 'err'); }
  },
  /* Sortierung für „Installiert“ (Bild- und Video-LoRAs), wird gemerkt */
  sortSel() {
    const v = localStorage.getItem('wai-lora-sort') || 'new';
    return `<select id="br-lsort" title="Installierte LoRAs sortieren">${[['new', 'Neueste zuerst'], ['old', 'Älteste zuerst'], ['az', 'A – Z'], ['za', 'Z – A']]
      .map(([k, t]) => `<option value="${k}" ${k === v ? 'selected' : ''}>${t}</option>`).join('')}</select> `;
  },
  bindSort(redraw) { $('#br-lsort').onchange = e => { localStorage.setItem('wai-lora-sort', e.target.value); redraw(); }; },
  sorted(items, v = localStorage.getItem('wai-lora-sort') || 'new') {
    // Klammern, Unterstriche usw. am Anfang nicht mitzählen („[Arknights] Rossi“ steht bei A, nicht ganz vorne)
    const name = l => { const t = String(l.title || l.name || '').toLowerCase(); return t.replace(/^[^\p{L}\p{N}]+/u, '') || t; };
    const by = { new: (a, b) => (b.added || 0) - (a.added || 0), old: (a, b) => (a.added || 0) - (b.added || 0),
      az: (a, b) => name(a).localeCompare(name(b), 'de'), za: (a, b) => name(b).localeCompare(name(a), 'de') }[v] || (() => 0);
    return [...items].sort((a, b) => (b.fav ? 1 : 0) - (a.fav ? 1 : 0) || by(a, b));  // Favoriten immer zuerst
  },
  /* Mehrfachauswahl unter „Installiert“ (Favorit setzen/entfernen, Löschen). Eingebundene LoRAs (fremde Ordner) sind nicht wählbar. */
  favOnly: localStorage.getItem('wai-br-fav') === '1',
  lsel: new Set(), lselOn: false, lselLast: null, lpool: [], favBusy: false,
  selMode(on) {
    this.lselOn = on;
    if (!on) { this.lsel.clear(); this.lselLast = null; }
    this.selPaint();
  },
  selPaint() {
    const show = this.lselOn && this.src === 'local' && !this.video;
    $('#br-selbar').classList.toggle('hidden', !show);
    $('#br-grid').classList.toggle('selmode', show);
    $$('#br-grid .lcard[data-n]').forEach(c => c.classList.toggle('sel', this.lsel.has(c.dataset.n)));
    $('#br-seln').textContent = `${this.lsel.size} ausgewählt`;
    $('#br-sel-del').disabled = !this.lsel.size;
    const { pick, on } = this.favPick(), f = $('#br-sel-fav');
    f.disabled = !pick.length || this.favBusy;
    f.textContent = on ? '★ Favorit setzen' : '☆ Favorit entfernen';
  },
  /* Ausgewählte, die Favorit sein können. on: setzen (mindestens eine ist noch keiner) oder bei allen entfernen */
  favPick() {
    const pick = this.lpool.filter(l => this.lsel.has(l.name) && !l.external && !l.foreign);
    return { pick, on: !pick.length || pick.some(l => !l.fav) };
  },
  async selFav() {
    const { pick, on } = this.favPick(), todo = pick.filter(l => !!l.fav !== on);
    if (!todo.length || this.favBusy) return;
    this.favBusy = true; this.selPaint();
    let ok = 0; const bad = [];
    for (const l of todo) {
      try { await loraFavSet(l, on); ok++; } catch (er) { bad.push(`${l.title}: ${er.message}`); }
    }
    this.favBusy = false;
    toast((on ? `${ok} LoRA${ok === 1 ? '' : 's'} als Favorit markiert` : `Favorit bei ${ok} LoRA${ok === 1 ? '' : 's'} entfernt`)
      + (bad.length ? ` · ${bad.length} fehlgeschlagen` : ''), bad.length ? 'err' : 'ok');
    if (bad.length) console.warn(bad.join('\n'));
    this.selPaint();
    if (this.src === 'local' && !this.video) this.local();  // Favoriten stehen vorne
  },
  /* Strg+A: genau die angezeigten LoRAs (Filter, Art, Suche) */
  selAll() {
    if (this.src !== 'local' || this.video) return false;
    this.lsel.clear(); this.lselOn = true;
    $('#br-sel-all').click();
    return true;
  },
  selClick(c, l, e) {
    if (l.external) return toast('LoRAs aus eingebundenen Ordnern lassen sich hier nicht auswählen.', 'err');
    const cards = $$('#br-grid .lcard[data-n]').filter(x => !x.classList.contains('ext'));
    const i = cards.indexOf(c), j = cards.findIndex(x => x.dataset.n === this.lselLast);
    if (e.shiftKey && j >= 0) cards.slice(Math.min(i, j), Math.max(i, j) + 1).forEach(x => this.lsel.add(x.dataset.n));
    else this.lsel.has(l.name) ? this.lsel.delete(l.name) : this.lsel.add(l.name);
    this.lselLast = l.name;
    if (!this.lselOn) this.lselOn = true;
    this.selPaint();
  },
  async selDelete(list) {
    const pick = this.sorted(list.filter(l => this.lsel.has(l.name)));
    if (!pick.length) return;
    const names = pick.slice(0, 6).map(l => '• ' + l.title).join('\n') + (pick.length > 6 ? `\n… und ${pick.length - 6} weitere` : '');
    if (!await ask(`${pick.length} LoRA${pick.length > 1 ? 's' : ''} löschen?\n\n${names}`, { ok: 'Löschen', danger: true })) return;
    let ok = 0; const bad = [];
    for (const l of pick) {
      try { await del('/api/loras/' + encodeURIComponent(l.name)); ok++; this.lsel.delete(l.name); }
      catch (er) { bad.push(`${l.title}: ${er.message}`); }
    }
    toast(`${ok} LoRA${ok === 1 ? '' : 's'} gelöscht${bad.length ? ` · ${bad.length} fehlgeschlagen` : ''}`, bad.length ? 'err' : 'ok');
    if (bad.length) console.warn(bad.join('\n'));
    if (!this.lsel.size) this.selMode(false);
    this.local();
  },
  /* „Installiert“ neu zeichnen – im Video-Modus die Video-LoRAs (alle Aufrufer landen hier). */
  async local(revalidate = true) {
    if (this.video) return this.localVideo();
    const req = this.req;
    try {
      // auch fremde Bauarten (SD 1.5, Flux …) und defekte Dateien holen – sie erscheinen nur unter „Unpassend“
      const got = await LORAS.get(), every = got.list;
      if (got.cached && revalidate) LORAS.fetch().then(changed => {
        if (changed && this.src === 'local' && !this.video && req === this.req) this.local(false);
      }).catch(() => { /* gemerkte Liste bleibt */ });
      const usable = LORAS.usable;
      const list = every.filter(usable), foreign = every.filter(l => !usable(l)).map(l => ({ ...l, foreign: true }));
      const pool = [...list, ...foreign];
      const unfit = [...foreign, ...list.filter(l => ['pony', 'sdxl'].includes(l.compat || l.family))];
      const unfitDel = unfit.filter(l => !l.external);
      if (this.src !== 'local' || this.video || req !== this.req) return;
      const f = $('#br-query').value.toLowerCase();
      const ff = this.famFilter || '';
      const famOk = l => !ff || ff === 'unpassend' || (ff === 'passend' ? loraCompat(l).cls !== 'bad'
        : (l.compat || l.family) === ff || (l.compat === 'beide' && ['wai', 'noobai'].includes(ff)));
      const cat = $('#br-cat').value;
      const favs = list.filter(l => l.fav).length, favOnly = this.favOnly && ff !== 'unpassend';
      const items = this.sorted((ff === 'unpassend' ? unfit : list).filter(l => (!favOnly || l.fav) && loraMatches(l, f) && famOk(l) && (ff === 'unpassend' || loraCat.ok(l, cat))));
      const missing = list.filter(l => !l.activation).length;
      const noPrev = list.filter(l => !LPREV.url(l) && !LPREV.busy(l.name));
      const upd = list.filter(l => l.update);
      const famSel = `<select id="br-fam" title="Nach Modellfamilie filtern">${[['', 'Alle Familien'], ['passend', `Passend zu ${FAM_NAME[MODELS.fam] || 'aktivem Modell'}`], ['wai', 'WAI'], ['noobai', 'NoobAI'], ['beide', 'WAI + NoobAI'], ['unbekannt', 'unbekannt'], ['unpassend', `Unpassend (Pony, SDXL, andere)${unfit.length ? ' · ' + unfit.length : ''}`]]
        .map(([v, t]) => `<option value="${v}" ${v === ff ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select> `;
      const favBtn = `<button class="btn small${this.favOnly ? ' on' : ''}" id="br-favonly" title="Nur als Favorit markierte LoRAs zeigen (★ auf der Karte)">★ Favoriten${favs ? ' · ' + favs : ''}</button> `;
      $('#br-info').innerHTML = this.sortSel() + famSel + favBtn + (ff === 'unpassend' ? `${items.length} unpassende LoRAs (eingebundene lassen sich hier nicht löschen)` : `${items.length} installierte ${loraCat.def(cat)[4]}LoRAs`) + (missing
        ? ` · <b>${missing}</b> ohne ermittelte Aktivierung <button class="btn small primary" id="br-analyze">Aktivierung für alle ermitteln</button>` : ' · Aktivierung für alle ermittelt ✓')
        + (noPrev.length && !LPREV.run?.all ? ` · <b>${noPrev.length}</b> ohne Vorschau <button class="btn small" id="br-prev-all">🖼 Vorschau für alle erzeugen</button>` : '')
        + ` <span id="br-prev-run" class="prev-run hidden"> · <span></span> <button class="btn small" id="br-prev-stop" title="Wartende Vorschaubilder verwerfen und das gerade laufende abbrechen">■ Stopp</button></span>`
        + (upd.length ? ` · <b class="upd-txt">${upd.length} Update${upd.length > 1 ? 's' : ''} verfügbar</b>` : '')
        + ' <button class="btn small" id="br-upd-check" title="Auf Civitai nach neueren Versionen suchen">⬆ Nach Updates suchen</button>'
        + ' <button class="btn small" id="br-file" title="LoRA-Datei (.safetensors) vom PC installieren – oder die Datei einfach ins Fenster ziehen">📂 Datei importieren</button>'
        + ' <button class="btn small" id="br-scan" title="Alle Laufwerke nach LoRAs durchsuchen, die mit WAI/NoobAI funktionieren – z. B. aus ComfyUI, Forge, Downloads">💻 PC durchsuchen</button>'
        + ' <button class="btn small" id="br-select" title="Mehrere LoRAs auswählen: als Favorit markieren oder löschen (auch Strg/Shift+Klick auf eine Karte)">☑ Auswählen</button>'
        + (unfitDel.length ? ` <button class="btn small danger" id="br-unfit" title="LoRAs, die nicht zu WAI passen: für Pony oder reines SDXL trainiert, andere Bauart (SD 1.5, Flux …) oder defekt – zeigen und zum Löschen auswählen">🧹 ${unfitDel.length} unpassende</button>` : '');
      $('#br-scan').onclick = () => SCAN.open();
      $('#br-select').onclick = () => this.selMode(!this.lselOn);
      if ($('#br-unfit')) $('#br-unfit').onclick = () => {
        this.famFilter = 'unpassend'; $('#br-query').value = '';
        this.lsel = new Set(unfitDel.map(l => l.name)); this.lselOn = true;
        toast(`${unfitDel.length} unpassende LoRA${unfitDel.length > 1 ? 's' : ''} ausgewählt – prüfen und dann „🗑 Löschen“`);
        this.local();
      };
      $('#br-sel-all').onclick = () => { items.filter(l => !l.external).forEach(l => this.lsel.add(l.name)); this.selPaint(); };
      $('#br-sel-none').onclick = () => { this.lsel.clear(); this.selPaint(); };
      $('#br-sel-x').onclick = () => this.selMode(false);
      $('#br-sel-del').onclick = () => this.selDelete(pool);
      this.lpool = pool;
      $('#br-sel-fav').onclick = () => this.selFav();
      const known = new Set(pool.filter(l => !l.external).map(l => l.name));
      [...this.lsel].forEach(n => { if (!known.has(n)) this.lsel.delete(n); });  // gelöschte / verschwundene LoRAs
      $('#br-file').onclick = () => ModelDrop.pick();
      $('#br-fam').onchange = e => { this.famFilter = e.target.value; this.local(); };
      $('#br-favonly').onclick = () => { this.favOnly = !this.favOnly; localStorage.setItem('wai-br-fav', this.favOnly ? '1' : '0'); this.local(); };
      this.bindSort(() => this.local());
      if ($('#br-analyze')) $('#br-analyze').onclick = () => this.analyzeAll();
      if ($('#br-prev-all')) $('#br-prev-all').onclick = () => {
        LPREV.all(noPrev.map(l => l.name));
        toast(`${noPrev.length} Vorschaubilder werden nacheinander erzeugt – eigene Bilder kommen zwischendurch dran`);
        $('#br-prev-all').remove();
      };
      $('#br-prev-stop').onclick = () => { LPREV.stop(); toast('Vorschau-Erzeugung gestoppt'); };
      LPREV.status();
      $('#br-upd-check').onclick = () => UPD.checkLoras(true);
      $('#br-more').classList.add('hidden');
      const actText = a => {
        if (!a) return '<span class="hint">Aktivierung noch nicht ermittelt</span>';
        const t = [...a.trigger, ...(a.variants || []).flatMap(v => v.trigger)];
        return t.length ? `Trigger: <b>${esc(t.slice(0, 4).join(', '))}${t.length > 4 ? ' …' : ''}</b>` : '<span class="hint">kein Trigger nötig</span>';
      };
      const have = new Set(list.map(l => l.name.split('/').pop()));
      const loading = DL.list.filter(d => d.kind === 'lora' && !['fertig', 'fehler', 'abgebrochen'].includes(d.status) && !have.has(d.name));
      const head = loading.map(d => `
        <div class="lcard dl-card"><div class="thumb ring-host" data-files="${esc(JSON.stringify([d.name]))}">${d.preview ? `<img src="${esc(d.preview)}">` : ''}<span class="tagb">wird geladen</span></div>
          <div class="meta"><div class="title">${esc(d.title || d.name)}</div><div class="sub">${esc(d.name)}</div></div></div>`).join('');
      const byN = new Map(pool.map(l => [l.name, l]));
      const card = l => `
        <div class="lcard${l.external ? ' ext' : ''}${l.fav ? ' fav' : ''}" data-n="${esc(l.name)}">
          <div class="thumb ring-host" data-files="${esc(JSON.stringify(l.update?.file ? [l.update.file] : []))}">${LPREV.url(l) ? `<img src="${LPREV.url(l)}" loading="lazy">`
            : l.foreign ? '' : `<button class="btn small mkprev" data-a="prev">🖼 Vorschau erzeugen</button>`}<span class="tagb">${esc(l.baseModel || '?')}</span>${l.external ? '<span class="tagb r" style="background:#555">eingebunden</span>' : ''}
            ${l.update ? `<span class="tagb upd" title="Neue Version auf Civitai: ${esc(l.update.versionName)}">⬆ Update</span>` : ''}${favStar(l)}</div>
          <div class="meta"><div class="title">${esc(l.title)}</div><div class="sub">${esc(l.version || '')} · ${l.size_mb} MB</div>
          <div class="sub famrow">${loraCompat(l).html}
            <select data-a="compat" title="Für welches Modell ist die LoRA geeignet? (eigene Markierung)">
              <option value="">Auto (${esc(FAM_NAME[l.family] || l.family)})</option>
              ${['wai', 'noobai', 'beide'].map(v => `<option value="${v}" ${l.compat === v ? 'selected' : ''}>${FAM_NAME[v]}</option>`).join('')}
            </select></div>
          <div class="sub" style="display:block;margin-top:4px">${actText(l.activation)}</div>
          ${l.update ? `<div class="sub upd-txt" style="display:block">Neu: <b>${esc(l.update.versionName)}</b> · ${(l.update.sizeKB / 1024).toFixed(0)} MB</div>` : ''}
          <div class="row wrap"><button class="btn small" data-a="t2i">→ Prompt</button><button class="btn small" data-a="comic">→ Comic</button>
          <button class="btn small" data-a="act" title="Aktivierungs-Prompt ansehen/bearbeiten">✎ Aktivierung</button>
          ${l.update ? `<button class="btn small primary" data-a="upd">⬆ ${esc(l.update.versionName)} laden</button>` : ''}
          ${l.preview ? `<button class="btn small" data-a="prev" title="Neues Testbild als Vorschau erzeugen">🖼</button>` : ''}
          ${l.modelId ? '<button class="btn small" data-a="info">Info</button>' : ''}${l.external ? '' : '<button class="btn small danger" data-a="del">Löschen</button>'}</div></div>
        </div>`;
      const bind = c => {
        const l = byN.get(c.dataset.n);
        if (!l) return;
        c.classList.toggle('sel', this.lsel.has(l.name));
        bindFav(c, l);
        LPREV.attach(l.name, $('.thumb', c));
        // Auswahlmodus bzw. Strg/Shift+Klick: Karte an-/abwählen statt die Knöpfe auszulösen
        c.addEventListener('click', e => {
          if (!(this.lselOn || e.ctrlKey || e.metaKey || e.shiftKey) || e.target.closest('select')) return;
          e.preventDefault(); e.stopPropagation();
          this.selClick(c, l, e);
        }, true);
        c.oncontextmenu = e => {
          if (e.target.closest('select, input')) return;
          e.preventDefault();
          if (this.lsel.size > 1 && this.lsel.has(l.name)) {  // Rechtsklick in eine Auswahl → Menü für alle
            const { pick, on } = this.favPick(), n = pick.length;
            return CtxMenu.open(e.clientX, e.clientY, [
              n && { label: on ? `★ ${n} LoRA${n > 1 ? 's' : ''} als Favorit markieren` : `☆ ${n} LoRA${n > 1 ? 's' : ''}: Favorit entfernen`, off: this.favBusy, act: () => this.selFav() },
              { label: `🗑 ${this.lsel.size} LoRAs löschen`, danger: true, act: () => this.selDelete(pool) },
              { label: 'Auswahl aufheben', act: () => this.selMode(false) }]);
          }
          loraMenu(l, e, {
            top: [{ label: '→ Prompt → Bild', act: () => { addLora('t2i', l); showTab('txt2img'); } },
              { label: '→ Comic', act: () => { Comic.addLora(l); showTab('comic'); } },
              ...(l.external ? [] : [{ label: '☑ Auswählen', act: () => this.selClick(c, l, {}) }])],
            extra: l.update ? [{ label: `⬆ ${esc(l.update.versionName)} laden`, act: () => UPD.updateLora(l) }] : [],
            afterEdit: () => this.local(),
            onDeleted: () => this.local(),
          });
        };
        $('[data-a=compat]', c).onclick = e => e.stopPropagation();
        $('[data-a=compat]', c).onchange = async e => {
          try { await post('/api/loras/compat', { name: l.name, compat: e.target.value }); toast('Markierung gespeichert', 'ok'); this.local(); }
          catch (er) { toast(er.message, 'err'); }
        };
        $$('button:not([data-fav])', c).forEach(b => b.onclick = async e => {
          e.stopPropagation();
          if (b.dataset.a === 't2i') { addLora('t2i', l); showTab('txt2img'); }
          if (b.dataset.a === 'comic') { Comic.addLora(l); showTab('comic'); }
          if (b.dataset.a === 'act') { b.textContent = 'Ermittle …'; await editActivation(l.name, () => this.local()); b.textContent = '✎ Aktivierung'; }
          if (b.dataset.a === 'info') { try { this.blur = CONFIG.blur_nsfw; this.detail(await api('/api/civitai/model/' + l.modelId)); } catch (er) { toast(er.message, 'err'); } }
          if (b.dataset.a === 'prev' && (!l.preview || await ask('Ein neues Testbild als Vorschau erzeugen? Das bisherige Vorschaubild wird ersetzt.', { ok: 'Vorschau erzeugen' }))) LPREV.one(l.name);
          if (b.dataset.a === 'upd') { b.disabled = true; await UPD.updateLora(l); b.disabled = false; }
          if (b.dataset.a === 'del' && await ask(`LoRA „${l.title}“ löschen?`, { ok: 'Löschen', danger: true })) {
            try { await del('/api/loras/' + encodeURIComponent(l.name)); } catch (er) { return toast(er.message, 'err'); }
            this.local();
          }
        });
      };
      const grid = $('#br-grid');
      // gleiche Ansicht nur neu gezeichnet (Aktivierung bearbeitet, Download fertig, Liste aktualisiert …) → an derselben Karte bleiben
      const key = JSON.stringify([f, ff, cat, favOnly, localStorage.getItem('wai-lora-sort') || 'new']);
      const same = key === this._lkey && grid.querySelector('.lcard[data-n]');
      this._lkey = key;
      let keep = same ? grid.querySelectorAll('.lcard[data-n]').length : 0;
      let anc = null;
      if (same && activeTab() === 'browser') { const a = mainAnchor(grid, '.lcard[data-n]'); anc = a && { top: a.top, name: a.el?.dataset.n, off: a.off }; }
      const back = this._restore; this._restore = null;
      if (back && !same && key === back.key) { keep = Math.max(keep, back.n); anc = back; }  // zurück von Civitai/Merkliste
      if (items.length) chunkGrid(grid, items, card, bind, head, 120, keep);
      else {
        grid._io?.disconnect();
        grid.innerHTML = head || `<span class="hint">${favOnly && list.length ? (favs ? 'Keine passende Favoriten-LoRA gefunden.' : 'Noch keine Favoriten – markiere LoRAs mit ☆ auf der Karte oder per Rechtsklick.')
          : list.length || unfit.length ? 'Keine passende LoRA gefunden.' : 'Noch keine LoRAs installiert.'}</span>`;
      }
      if (anc) mainRestore({ top: anc.top, off: anc.off, el: anc.name && grid.querySelector(`.lcard[data-n="${CSS.escape(anc.name)}"]`) });
      this.selPaint();
      DL.paint();
    } finally { this.busy = false; }
  },
  async analyzeAll() {
    try {
      await post('/api/loras/analyze_all');
      for (let fails = 0; ;) {
        let s;
        try { s = await api('/api/loras/analyze_all'); fails = 0; }
        catch (e) { if (++fails >= 5) throw e; await sleep(1500); continue; }
        if (this.src === 'local' && !this.video) $('#br-info').textContent = s.running ? `Ermittle Aktivierung … ${s.done}/${s.total} · ${s.current || ''}` : 'Fertig';
        if (!s.running) break;
        await sleep(800);
      }
      toast('Aktivierung für alle LoRAs ermittelt', 'ok');
    } catch (e) { toast(e.message, 'err'); }
    this.local();
  },
};

// ============================================================ Downloads
const DONE = ['fertig', 'fehler', 'abgebrochen'];
const DL = {
  watchers: {}, list: [], doneAt: {}, timer: null, first: true,
  watch(id, cb) { this.watchers[id] = cb; },
  // Server liefert bei einem schon laufenden Download dieselbe ID zurück → nicht doppelt eintragen
  track(d) { if (!this.list.some(x => x.id === d.id)) this.list.push(d); },
  active(name) { return this.list.some(d => d.name === name && !DONE.includes(d.status)); },
  async poll() {
    clearTimeout(this.timer);
    let list = [];
    try { list = await api('/api/downloads'); } catch { this.timer = setTimeout(() => this.poll(), 3000); return; }
    this.list = list;
    list.forEach(d => {
      const cb = this.watchers[d.id];
      if (cb) { cb(d); if (DONE.includes(d.status)) delete this.watchers[d.id]; }
      if (DONE.includes(d.status) && !(d.id in this.doneAt)) {
        this.doneAt[d.id] = this.first ? 0 : Date.now();
        if (!this.first && (d.kind === 'lora' || d.kind === 'video_lora') && d.status === 'fertig') this.loraDone(d);
      }
    });
    this.first = false;
    this.paint();
    this.timer = setTimeout(() => this.poll(), list.some(d => !DONE.includes(d.status)) ? 600 : 2000);
    const el = $('#upd-downloads');
    // Laufende immer, erledigte nur die letzten 3 (Rest über „Erledigte entfernen“ / aufklappen)
    const running = list.filter(d => !DONE.includes(d.status)), done = list.filter(d => DONE.includes(d.status)).reverse();
    const dlHTML = d => `<div class="dl">
        <div class="row"><b style="flex:1">${esc(d.name)}</b><span class="hint">${esc(d.status)}${d.error ? ': ' + esc(d.error) : ''}</span>
        ${d.status === 'lädt' ? `<button class="btn small" data-c="${d.id}">✕</button>` : ''}</div>
        <div class="progress"><div style="width:${d.total ? 100 * d.done / d.total : (d.status === 'fertig' ? 100 : 0)}%"></div></div>
        <div class="hint">${(d.done / 1e9).toFixed(2)} / ${(d.total / 1e9).toFixed(2)} GB ${d.speed ? '· ' + (d.speed / 1e6).toFixed(1) + ' MB/s' : ''}</div></div>`;
    const wasOpen = $('details.older', el)?.open;
    el.innerHTML = (running.length ? running.map(dlHTML).join('') : '<span class="hint">Keine aktiven Downloads.</span>')
      + (done.length ? `<div class="hint" style="margin-top:8px">Zuletzt fertig:</div>${done.slice(0, 3).map(dlHTML).join('')}` : '')
      + (done.length > 3 ? `<details class="older" ${wasOpen ? 'open' : ''}><summary>${done.length - 3} weitere erledigte</summary>${done.slice(3).map(dlHTML).join('')}</details>` : '');
    $$('[data-c]', el).forEach(b => b.onclick = () => post(`/api/downloads/${b.dataset.c}/cancel`).catch(e => toast(e.message, 'err')));
    UPD.nav();
  },
  /* Ladekreis mit Fortschritt auf allen Vorschauen, deren Datei gerade geladen wird */
  paint() {
    const now = Date.now();
    $$('.ring-host[data-files]').forEach(h => {
      if (h.dataset.busy) return; // dort läuft gerade eine Vorschau-Erzeugung
      let files = [];
      try { files = JSON.parse(h.dataset.files); } catch { /* leer */ }
      const d = [...this.list].reverse().find(x => x.kind === 'lora' && files.includes(x.name));
      let s = d ? dlRingState(d) : null;
      if (d && this.doneAt[d.id] != null && now - this.doneAt[d.id] > (d.status === 'fehler' ? 8000 : 3500)) s = null;
      setRing(h, s);
    });
  },
  loraDone(d) {
    LORAS.clear();  // neue LoRA → beim nächsten Öffnen frische Liste
    $$('#br-grid .ring-host[data-files]').forEach(h => {
      if (JSON.parse(h.dataset.files).includes(d.name) && !$('.tagb.r', h)) h.insertAdjacentHTML('beforeend', '<span class="tagb r">✓ installiert</span>');
    });
    if (BR.src === 'local' && activeTab() === 'browser') setTimeout(() => BR.local(), 3700);
    UPD.lorasLoaded && UPD.renderLoras();
    setTimeout(() => this.paint(), 3600);
  },
};

// ============================================================ LoRA-Vorschau erzeugen (Testbild)
/* „Vorschau für alle“ schickt die LoRAs nicht alle auf einmal an den Server (Hunderte Aufträge, die alle
   gleichzeitig abgefragt werden, legen Browser und Server lahm und blockieren eigene Bilder), sondern
   nacheinander: immer nur ein Vorschau-Auftrag in der Warteschlange, eigene Generierungen kommen dazwischen dran. */
const LPREV = {
  jobs: {},   // name -> letzter Job-Status
  ids: {},    // name -> Job-Nummer (zum Abbrechen)
  fresh: {},  // name -> URL des gerade erzeugten Vorschaubilds (bis die LoRA-Liste neu geladen wird)
  queue: [],  // LoRAs, die noch drankommen: vorne die einzeln angeklickten (first Stück), dahinter „Vorschau für alle“
  first: 0,
  run: null,  // { total, done, failed, streak, all } – laufende Reihe (all: „Vorschau für alle“ ist dabei)
  busy(name) { return name in this.jobs || this.queue.includes(name); },
  /* Eine LoRA einzeln angeklickt: kommt vor „Vorschau für alle“ dran, sonst der Reihe nach. Der Server nimmt nur wenige
     Aufträge auf einmal an, deshalb wartet sie hier. */
  one(name) {
    const i = this.queue.indexOf(name);
    if (i < 0) return this.all([name], true);
    if (i >= this.first) this.queue.splice(this.first++, 0, ...this.queue.splice(i, 1));
  },
  all(names, first = false) {
    names = names.filter(n => !this.busy(n));
    if (!names.length) return;
    if (!this.run) this.run = { total: 0, done: 0, failed: 0, streak: 0 };
    this.run.total += names.length;
    if (first) { this.queue.splice(this.first, 0, ...names); this.first += names.length; }
    else { this.queue.push(...names); this.run.all = true; }
    names.forEach(n => this.paint(n));
    this.status();
    if (!this.pumping) this.pump();
  },
  async pump() {
    this.pumping = true;
    while (this.queue.length) {
      if (this.run.done) await sleep(1500);  // kurze Pause: Grafikkarte und andere Programme (Discord, Browser) kommen zu Luft
      if (!this.queue.length) break;  // während der Pause gestoppt
      const name = this.queue.shift(), r = this.run;
      if (this.first) this.first--;
      const ok = await this.make(name);
      if (!this.run) break;  // gestoppt
      if (this.run !== r) continue;  // gestoppt und gleich neu gestartet – zählt zur alten Reihe
      this.run.done++;
      if (ok) this.run.streak = 0;
      else if (++this.run.failed && ++this.run.streak >= 3) {
        toast('Vorschau-Erzeugung angehalten: drei Fehler hintereinander.', 'err');
        this.stop(false);
        break;
      }
      this.status();
    }
    this.pumping = false;
    if (this.run) {
      const r = this.run; this.run = null;
      if (r.total > 1) toast(`Vorschaubilder fertig: ${r.done - r.failed} erzeugt${r.failed ? `, ${r.failed} fehlgeschlagen` : ''}`, r.failed ? 'err' : '');
    }
    this.status();
    if (BR.src === 'local' && activeTab() === 'browser') BR.local();
  },
  /* Reihe anhalten: Wartende fallen weg, der gerade laufende Auftrag wird abgebrochen. */
  stop(cancelRunning = true) {
    const rest = this.queue.splice(0);
    this.first = 0;
    rest.forEach(n => this.release(n));
    if (cancelRunning) Object.values(this.ids).forEach(id => post(`/api/jobs/${id}/cancel`).catch(() => {}));
    this.run = null;
    this.status();
  },
  /* Fortschritt in der Kopfzeile des LoRA-Browsers („Installiert“), ohne die ganze Liste neu zu zeichnen */
  status() {
    const el = $('#br-prev-run');
    if (!el) return;
    const r = this.run;
    el.classList.toggle('hidden', !r);
    if (!r) return;
    $('span', el).textContent = `🖼 Vorschau ${Math.min(r.done + 1, r.total)} von ${r.total}${r.failed ? ` · ${r.failed} Fehler` : ''}`;
  },
  // Karten im LoRA-Browser („Installiert“) und in der LoRA-Auswahl
  hosts(name) { return $$(`#br-grid .lcard[data-n="${CSS.escape(name)}"] .thumb, #lp-grid .lcard[data-n="${CSS.escape(name)}"] .thumb`); },
  url(l) { return this.fresh[l.name] || l.preview; },
  attach(name, host) {
    if (!this.busy(name) || !host) return;
    host.dataset.busy = '1';
    setRing(host, name in this.jobs ? jobRingState(this.jobs[name]) : { label: '⏳', sub: 'in der Reihe' });
  },
  paint(name) { this.hosts(name).forEach(h => this.attach(name, h)); },
  async make(name) {
    this.jobs[name] = null;
    this.paint(name);
    let jobId;
    for (const r = this.run; !jobId;) {
      try { jobId = (await post('/api/loras/preview', { name })).job_id; }
      catch (e) {
        if (e.status === 429 && this.run === r) await sleep(4000);  // ein anderes Fenster erzeugt auch Vorschaubilder: warten statt aufgeben
        if (e.status === 429 && this.run === r) continue;
        delete this.jobs[name];
        if (this.run === r) toast(`Vorschau für ${name}: ${e.message}`, 'err');
        this.release(name);
        return false;
      }
    }
    this.ids[name] = jobId;
    const j = await pollJob(jobId, j => { this.jobs[name] = j; this.paint(name); });
    delete this.jobs[name]; delete this.ids[name];
    if (j.status === 'fehler') toast(`Vorschau für ${name}: ${j.error}`, 'err');
    const hs = this.release(name);
    if (j.images?.length) {
      const url = j.images[0].url;
      this.fresh[name] = url;
      hs.forEach(h => {
        const old = $('img', h);
        if (old) old.src = url; else { $('.mkprev', h)?.remove(); h.insertAdjacentHTML('afterbegin', `<img src="${url}">`); }
      });
      // aktive LoRA-Chips im Prompt (Prompt → Bild, Bild → Bild, Comic) mit neuem Bild
      Object.keys(GEN).forEach(id => { if (GEN[id].loras?.some(l => l.name === name) && $('#' + id + '-loras')) renderLoraChips(id); });
    }
    return j.status === 'fertig' && !!j.images?.length;
  },
  release(name) {
    const hs = this.hosts(name);
    hs.forEach(h => { delete h.dataset.busy; setRing(h, null); });
    return hs;
  },
};

// ============================================================ Rechtsklick-Menü
/* items: [{ label, act, danger?, off? } | '-' (Trennlinie) | 'Überschrift']. Schließt bei Klick daneben, Esc, Scrollen. */
const CtxMenu = {
  el: null,
  open(x, y, items) {
    this.close();
    const list = items.filter(Boolean);
    const m = this.el = document.createElement('div');
    m.className = 'ctx-menu';
    m.innerHTML = list.map((it, i) => it === '-' ? '<hr>' : typeof it === 'string' ? `<small>${esc(it)}</small>`
      : `<button data-i="${i}" class="${it.danger ? 'danger' : ''}" ${it.off ? 'disabled' : ''}>${it.label}</button>`).join('');
    document.body.appendChild(m);
    $$('button', m).forEach(b => b.onclick = () => { this.close(); list[+b.dataset.i].act(); });
    const r = m.getBoundingClientRect();
    m.style.left = Math.min(x, innerWidth - r.width - 6) + 'px';
    m.style.top = (y + r.height > innerHeight - 6 ? Math.max(6, y - r.height) : y) + 'px';
  },
  close() { if (this.el) this.el.remove(); this.el = null; },
};
document.addEventListener('pointerdown', e => { if (CtxMenu.el && !e.target.closest('.ctx-menu')) CtxMenu.close(); }, true);
document.addEventListener('keydown', e => { if (e.key === 'Escape' && CtxMenu.el) { CtxMenu.close(); e.stopPropagation(); } }, true);
addEventListener('scroll', e => { if (e.target?.id !== 'ch-log' || !CtxMenu.el?.classList.contains('stay')) CtxMenu.close(); }, true);  // „stay“: Das Menü hängt nicht am Verlauf, und der rollt von selbst weiter, wenn etwas Neues kommt
addEventListener('blur', () => CtxMenu.close());

// ============================================================ Galerie
const GAL = {
  offset: 0, loaded: false, folder: '', items: [], total: 0, selecting: false, sel: new Set(), compareA: null, cur: -1, collections: [],
  init() {
    $('#gal-refresh').onclick = () => this.load(true);
    $('#gal-more').onclick = () => this.load(false);
    $$('#gal-src button').forEach(b => b.onclick = () => {
      this.folder = b.dataset.src; $$('#gal-src button').forEach(x => x.classList.toggle('active', x === b)); this.load(true);
    });
    let t;
    $('#gal-q').oninput = () => { clearTimeout(t); t = setTimeout(() => this.load(true), 300); };
    ['gal-lora', 'gal-col', 'gal-from', 'gal-to', 'gal-sort', 'gal-mode'].forEach(i => $('#' + i).onchange = () => this.load(true));
    $('#gal-filt').onclick = () => $('#gal-filters').classList.toggle('hidden');
    // Unscharf: aus / nur 18+ / alle (alter Ein/Aus-Wert „1“ = alle)
    const blur = v => {
      ['#gal-grid', '#gal-albums'].forEach(s => { $(s).classList.toggle('blur-all', v === 'all'); $(s).classList.toggle('blur-nsfw', v === 'nsfw'); });
      $('#gal-blur').value = v; $('#gal-blur').classList.toggle('active', !!v); localStorage.setItem('wai-gal-blur', v);
    };
    const bv = localStorage.getItem('wai-gal-blur');
    blur(bv === '1' ? 'all' : ['nsfw', 'all'].includes(bv) ? bv : '');
    $('#gal-blur').onchange = e => { blur(e.target.value); this.checkNsfw(); };
    const size = v => { $('#gal-grid').style.setProperty('--rowh', v + 'px'); localStorage.setItem('wai-gal-size', v); };
    $('#gal-size').value = localStorage.getItem('wai-gal-size') || 220; size($('#gal-size').value);
    $('#gal-size').oninput = e => size(e.target.value);
    // Beim Scrollen automatisch nachladen
    new IntersectionObserver(es => { if (es[0].isIntersecting && this.loaded && !this.busy && this.offset < this.total) this.load(false); },
      { rootMargin: '600px' }).observe($('#gal-end'));
    $('#gal-reset').onclick = () => {
      ['gal-q', 'gal-lora', 'gal-col', 'gal-from', 'gal-to', 'gal-mode'].forEach(i => $('#' + i).value = '');
      $('#gal-sort').value = 'new'; this.load(true);
    };
    // Viele Alben: Beim Ziehen an den linken/rechten Rand der Leiste scrollt sie von selbst (je näher, desto schneller);
    // das Mausrad scrollt sie seitwärts, falls das Fenster beim Ziehen Rad-Ereignisse liefert
    const bar = $('#gal-albums');
    bar.addEventListener('dragover', e => {
      if (bar.scrollWidth <= bar.clientWidth) return;
      const r = bar.getBoundingClientRect(), zone = Math.min(90, r.width / 5);
      const dl = e.clientX - r.left, dr = r.right - e.clientX;
      const v = dl < zone ? -(1 - dl / zone) : dr < zone ? 1 - dr / zone : 0;
      if (v) bar.scrollLeft += Math.round(v * 28);
    });
    bar.addEventListener('wheel', e => {
      if (!bar.classList.contains('dragging') || bar.scrollWidth <= bar.clientWidth) return;
      e.preventDefault(); bar.scrollLeft += e.deltaY || e.deltaX;
    }, { passive: false });
    $('#gal-select').onclick = () => this.setSelecting(!this.selecting);
    $('#gal-colmenu').onclick = () => this.manageCollection();
    $('#gal-sel-all').onclick = () => this.selAll();
    $('#gal-sel-fav').onclick = () => this.favorite([...this.sel], true);
    $('#gal-sel-col').onclick = async () => {
      const name = await this.pickCollection(`${this.sel.size} Bild(er) zum Album hinzufügen`);
      if (!name) return;
      try { await post('/api/gallery/collection', { name, add: [...this.sel] }); } catch (e) { return toast(e.message, 'err'); }
      toast(`${this.sel.size} Bild(er) in „${this.label(name)}“`, 'ok'); this.setSelecting(false); this.load(true);
    };
    $('#gal-sel-uncol').onclick = async () => {
      try { await post('/api/gallery/collection', { name: this.colName(), remove: [...this.sel] }); } catch (e) { return toast(e.message, 'err'); }
      this.setSelecting(false); this.load(true);
    };
    $('#gal-sel-cmp').onclick = () => { const [a, b] = [...this.sel].map(p => this.items.find(i => i.path === p)); this.compare(a, b); };
    $('#gal-sel-del').onclick = async () => {
      if (!await ask(`${this.sel.size} Bild${this.sel.size > 1 ? 'er' : ''} endgültig löschen?`, { ok: 'Löschen', danger: true })) return;
      let n = 0, bad = 0, err = '';
      const list = [...this.sel], more = this.unloaded(list);
      for (const p of list) {
        if (list.length > 20) $('#gal-seln').textContent = `Lösche ${n + bad + 1} von ${list.length} …`;
        try { await del('/api/gallery?path=' + encodeURIComponent(p)); n++; }
        catch (e) { bad++; err = e.message; continue; }  // weitermachen, am Ende zusammengefasst melden
        const it = this.items.find(i => i.path === p);
        if (it) this.drop(it);  // an Ort und Stelle entfernen – Scroll-Position bleibt
      }
      this.setSelecting(false);
      if (more) this.load(true); else this.refreshAlbums();
      if (n) toast(`${n} Bild${n > 1 ? 'er' : ''} gelöscht`, 'ok');
      if (bad) toast(`${bad} Bild${bad > 1 ? 'er' : ''} nicht gelöscht: ${err}`, 'err');
    };
    $('#gal-sel-x').onclick = () => this.setSelecting(false);
    document.addEventListener('keydown', e => {
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) return;
      const v = $('#modal-body .gal-view');
      // Raster (kein Dialog offen): Entf löscht die ausgewählten Bilder, Esc beendet die Auswahl
      if (!v && $('#modal').classList.contains('hidden') && $('#tab-gallery').classList.contains('active')) {
        if (e.key === 'Delete' && this.sel.size) { e.preventDefault(); $('#gal-sel-del').click(); }
        else if (e.key === 'Escape' && this.selecting) this.setSelecting(false);
        return;
      }
      if (!v) return;
      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { e.preventDefault(); this.step(e.key === 'ArrowRight' ? 1 : -1); }
      else if (e.key.toLowerCase() === 'f') $('[data-a=fav]', v)?.click();
      else if (e.key === 'Delete') $('[data-a=del]', v)?.click();
    });
  },
  // c:Name = Album samt Unteralben · o:Name = nur „unsortierte“ Bilder des Hauptalbums (in keinem Unteralbum)
  colName() { const c = $('#gal-col').value; return /^[co]:/.test(c) ? c.slice(2) : ''; },
  // Ebene der Album-Leiste: im Unteralbum bleibt die Leiste des Hauptalbums stehen
  level() { const C = this.barLevel ?? this.colName(); return this.isSub(C) ? this.parentOf(C) : C; },
  // Alben können ineinander liegen: „Anime/Frieren“ = Unteralbum „Frieren“ im Album „Anime“
  leaf: n => n.split('/').pop(),
  parentOf: n => n.includes('/') ? n.slice(0, n.lastIndexOf('/')) : '',
  label: n => n.split('/').join(' › '),
  isSub: n => n.includes('/'),  // nur zwei Ebenen: Hauptalbum → Unteralbum
  sortedCols() { return [...this.collections].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase(), 'de')); },
  query() {
    const c = $('#gal-col').value;
    return new URLSearchParams({ folder: this.folder, q: $('#gal-q').value.trim(), lora: $('#gal-lora').value, fav: c === '__fav',
      collection: c === '__none' ? '__none' : c.startsWith('o:') ? '__own:' + c.slice(2) : this.colName(), date_from: $('#gal-from').value, date_to: $('#gal-to').value, sort: $('#gal-sort').value,
      mode: $('#gal-mode').value });
  },
  /* „18+ unscharf“: Der Bild-Tagger bewertet jedes Bild einmal (im Hintergrund); solange er arbeitet, nachfragen. */
  async checkNsfw() {
    clearTimeout(this._nt);
    if ($('#gal-blur').value !== 'nsfw' || !$('#tab-gallery').classList.contains('active')) return;
    let r;
    try { r = await api('/api/gallery/nsfw?folder=' + encodeURIComponent(this.folder)); } catch { return; }
    const set = new Set(r.nsfw);
    this.items.forEach(i => { i.nsfw = set.has(i.path); i._el?.classList.toggle('nsfw', i.nsfw); });
    $('#gal-nsfw-msg')?.remove();
    if (r.error) toast(r.error, 'err');
    else if (r.pending) {
      $('#gal-count').insertAdjacentHTML('afterend', `<span class="hint" id="gal-nsfw-msg">· prüfe ${r.pending} Bilder auf 18+ …</span>`);
      this._nt = setTimeout(() => this.checkNsfw(), 2500);
    }
  },
  dayLabel(day) {
    const d = new Date(day + 'T12:00'), now = new Date(), diff = Math.round((new Date(now.toDateString()) - new Date(d.toDateString())) / 864e5);
    if (diff === 0) return 'Heute';
    if (diff === 1) return 'Gestern';
    return d.toLocaleDateString('de-DE', { weekday: 'long', day: 'numeric', month: 'long', ...(d.getFullYear() !== now.getFullYear() ? { year: 'numeric' } : {}) });
  },
  /* Bilder nach Tag gruppiert; innerhalb eines Tages Zeilen im echten Seitenverhältnis (nichts wird abgeschnitten). */
  group(day) {
    let g = this.days[day];
    if (!g) {
      const sec = document.createElement('section');
      sec.className = 'gday';
      sec.innerHTML = `<h4><span>${esc(this.dayLabel(day))}</span> <span class="hint gday-n"></span>
        <button class="btn small ghost gday-sel" title="Alle Bilder dieses Tages auswählen">☑ Tag auswählen</button></h4><div class="grow"></div>`;
      $('#gal-grid').appendChild(sec);
      g = this.days[day] = { sec, row: $('.grow', sec), n: 0 };
      $('.gday-sel', sec).onclick = () => {
        if (!this.selecting) this.setSelecting(true);
        this.items.filter(i => i.day === day).forEach(i => { this.sel.add(i.path); i._el?.classList.add('sel'); });
        this.selbar();
      };
    }
    return g;
  },
  async load(reset) {
    if (reset) { this.offset = 0; this.items = []; this.days = {}; $('#gal-grid').innerHTML = ''; }
    this.loaded = true; this.busy = true;
    // Von wo aus wurde ein Album geöffnet? „zurück“ führt wieder dorthin (Alle Bilder, Favoriten oder Ohne Album)
    const cv = $('#gal-col').value;
    if (!/^[co]:/.test(cv)) this.origin = cv;
    const req = this.req = (this.req || 0) + 1;  // nur die zuletzt angeforderte Ansicht zählt
    const qs = this.query(); qs.set('offset', this.offset); qs.set('limit', 80);
    let r;
    try { r = await api('/api/gallery?' + qs); } catch (e) { this.busy = false; return toast(e.message, 'err'); }
    if (req !== this.req) return;
    this.busy = false;
    this.offset += r.items.length; this.total = r.total;
    this.items.push(...r.items);
    // Album/Favoriten zeigt die Album-Leiste – zählt hier nicht als Filter
    const filtered = [...this.query().entries()].some(([k, v]) => !['folder', 'sort', 'fav', 'collection'].includes(k) && v);
    $('#gal-count').textContent = `${r.total} Bilder${filtered ? ' gefunden' : ''}`;
    $('#gal-reset').classList.toggle('hidden', !filtered);
    // Zahl aktiver Zusatzfilter am „Filter“-Knopf, damit man sie auch zugeklappt sieht
    const nf = [$('#gal-lora').value, $('#gal-mode').value, $('#gal-from').value, $('#gal-to').value, $('#gal-sort').value !== 'new'].filter(Boolean).length;
    $('#gal-fn').textContent = nf; $('#gal-fn').classList.toggle('hidden', !nf);
    this.facets(r);
    r.items.forEach(it => { const g = this.group(it.day || ''); g.row.appendChild(this.tile(it)); g.n++; $('.gday-n', g.sec).textContent = g.n; });
    if (!r.total) $('#gal-grid').innerHTML = `<span class="hint">${filtered ? 'Keine Bilder passend zum Filter.'
      : $('#gal-col').value.startsWith('o:') && this._albums?.albums?.find(a => a.name === this.colName())?.subs ? 'Keine unsortierten Bilder – alle Bilder dieses Albums liegen in seinen Unteralben (oben anklicken).'
      : this.colName() ? 'Das Album ist leer – unter „Alle Bilder“ Bilder auswählen und auf das Album ziehen oder „▣ Zum Album“ nutzen.'
      : $('#gal-col').value === '__fav' ? 'Noch keine Favoriten – ★ an einem Bild setzen.' : 'Noch keine Bilder.'}</span>`;
    $('#gal-more').classList.toggle('hidden', this.offset >= r.total);
    this.selbar();
    if (reset) this.checkNsfw();
    // Ende noch sichtbar (großer Bildschirm, kleine Vorschau)? Dann gleich weiterladen
    if (this.offset < this.total && $('#gal-end').getBoundingClientRect().top < innerHeight + 600 && $('#tab-gallery').classList.contains('active'))
      setTimeout(() => !this.busy && this.load(false), 50);
  },
  facets(r) {
    const ls = $('#gal-lora'), lv = ls.value;
    ls.innerHTML = '<option value="">Alle LoRAs</option>' + r.loras.map(l => `<option value="${esc(l)}">${esc(l.split('/').pop().replace(/\.safetensors$/, ''))}</option>`).join('');
    ls.value = r.loras.includes(lv) ? lv : '';
    const cs = $('#gal-col'), cv = cs.value;
    this.collections = Object.keys(r.collections);
    cs.innerHTML = `<option value="">Alle Bilder</option><option value="__fav">★ Favoriten</option><option value="__none">Ohne Album</option>`
      + this.sortedCols().map(k => `<option value="c:${esc(k)}">${'\u00a0\u00a0'.repeat(k.split('/').length - 1)}${esc(this.leaf(k))}</option>`).join('')
      + this.collections.filter(k => !this.isSub(k)).map(k => `<option value="o:${esc(k)}">${esc(k)} (unsortiert)</option>`).join('');
    cs.value = [...cs.options].some(o => o.value === cv) ? cv : '';
    this.albums(r);
  },
  /* Album-Leiste: Alle · Favoriten · Ohne Album · eigene Alben (mit Titelbild) · Neues Album.
     Bilder lassen sich auf ein Album ziehen (ausgewählte gleich mit). */
  albums(r) {
    this._albums = r;
    const all = r.albums || [], C = this.level();  // beim Ziehen: gerade aufgeklapptes Album, sonst das geöffnete
    let cur = $('#gal-col').value;
    if (cur === 'c:' + C) cur = 'o:' + C;
    const card = (v, name, n, cover, icon, cls = '', subs = 0, title = name, pre = '') => `<div class="galb ${cls} ${cur === v ? 'on' : ''}" data-v="${esc(v)}" title="${esc(title)}">
      <div class="galb-img">${cover ? `<img src="${cover}" loading="lazy" alt="">` : `<span>${icon}</span>`}</div>
      <div class="galb-t"><b>${esc(name)}</b><span class="hint">${pre ? pre + ' · ' : ''}${n} Bild${n === 1 ? '' : 'er'}${subs ? ` · ${subs} Unteralb${subs === 1 ? 'um' : 'en'}` : ''}</span></div>
      ${/^[co]:/.test(v) && cur === v ? '<button class="galb-set" title="Album umbenennen, verschieben, Titelbild, löschen">⚙</button>' : ''}</div>`;
    const alb = (a, kid, peek) => card('c:' + a.name, this.leaf(a.name), a.n, a.cover, '▣', 'alb' + (kid ? ' kid' : '') + (peek ? ' peek' : '') + (a.cover_nsfw ? ' nsfw' : ''), a.subs, this.label(a.name));
    // Beim Ziehen über ein Hauptalbum: seine Unteralben erscheinen rechts daneben – die Karte unter dem Mauszeiger bleibt, wo sie ist
    const kids = all.filter(a => this.parentOf(a.name) === C).map(a => alb(a, true)
      + (this.expanded === a.name ? all.filter(s => this.parentOf(s.name) === a.name).map(s => alb(s, false, true)).join('') : '')).join('');
    const newCard = C && this.isSub(C) ? '' : `<div class="galb new" data-new title="${C ? `Unteralbum in „${esc(this.label(C))}“ anlegen` : 'Neues Album anlegen'} – ausgewählte Bilder kommen gleich hinein">
          <div class="galb-img"><span>＋</span></div><div class="galb-t"><b>${C ? 'Neues Unteralbum' : 'Neues Album'}</b><span class="hint">${all.length ? 'oder Bilder hierher ziehen' : 'Bilder hierher ziehen'}</span></div></div>`;
    let head;
    if (C) {  // in einem Album (oder einem seiner Unteralben): zurück · Unsortiert · alle Unteralben
      const up = this.parentOf(C), me = all.find(a => a.name === C) || { name: C, n: 0, own: 0, subs: 0 };
      const back = ['', '__fav', '__none'].includes(this.origin) ? this.origin : '';
      const backName = { '': 'Alle Bilder', __fav: '★ Favoriten', __none: 'Ohne Album' }[back];
      head = `<div class="galb up ${up ? 'alb' : ''}" data-v="${up ? 'c:' + esc(up) : back}" data-up="${esc(up)}" title="Eine Ebene zurück – Album hierher ziehen legt es eine Ebene höher">
          <div class="galb-img"><span>↩</span></div><div class="galb-t"><b>${up ? esc(this.leaf(up)) : backName}</b><span class="hint">zurück</span></div></div>`
        + card('o:' + C, me.subs ? 'Unsortiert' : this.leaf(C), me.subs ? (me.own ?? me.n) : me.n, me.subs ? me.own_cover : me.cover, '▣',
          'alb own' + ((me.subs ? me.own_cover_nsfw : me.cover_nsfw) ? ' nsfw' : ''), 0,
          me.subs ? `${this.label(C)} – Bilder, die in keinem Unteralbum liegen` : this.label(C), me.subs ? this.leaf(C) : '');
    } else {
      // oberste Ebene: Alle · Favoriten · Neues Album · Ohne Album · eigene Alben
      head = card('', 'Alle Bilder', r.all ?? r.total, null, '▦')
        + card('__fav', 'Favoriten', r.favorites, null, '★', 'fav')
        + newCard
        + (all.length ? card('__none', 'Ohne Album', r.no_album ?? 0, null, '◌') : '');
    }
    $('#gal-albums').innerHTML = head + kids + (C ? newCard : '');
    const isAlb = e => e.dataTransfer?.types?.includes('text/wai-album');
    // Beim Ziehen kurz über einem Hauptalbum halten → seine Unteralben kommen rechts dazu (nichts verrutscht)
    const spring = (el, name) => {
      el.dataset.spring = name;  // auch für das eigene Ziehen der Bilder (dragMove)
      el.addEventListener('dragenter', () => this.springLater(name));
      el.addEventListener('dragleave', () => clearTimeout(this._spr));
    };
    $$('#gal-albums .galb').forEach(el => {
      if (/^[co]:/.test(el.dataset.v || '') && !el.classList.contains('up'))
        el.addEventListener('contextmenu', e => { e.preventDefault(); this.albumMenu(e, el.dataset.v.slice(2)); });
      if (el.classList.contains('kid')) {  // Album ziehen: auf ein anderes Album (hinein) oder auf ↩ (eine Ebene höher)
        el.draggable = true;
        $$('img', el).forEach(i => i.draggable = false);  // wie bei den Bildern: die Karte ziehen, nicht das Titelbild
        el.ondragstart = e => {
          e.dataTransfer.setData('text/wai-album', el.dataset.v.slice(2)); e.dataTransfer.effectAllowed = 'move';
          this.startDrag(true);
        };
        el.ondragend = () => this.endDrag();
      }
      if (el.classList.contains('kid') && !C && all.find(a => a.name === el.dataset.v.slice(2))?.subs) spring(el, el.dataset.v.slice(2));
      if (el.classList.contains('up')) {
        el.ondragover = e => { e.preventDefault(); el.classList.add('drop'); };
        el.ondragleave = () => el.classList.remove('drop');
        el.ondrop = async e => {
          e.preventDefault(); el.classList.remove('drop');
          if (isAlb(e)) return this.moveAlbum(e.dataTransfer.getData('text/wai-album'), el.dataset.up || '');
          const paths = this.dragPaths(e);
          if (paths.length && el.dataset.up) this.addTo(el.dataset.up, paths);
        };
        el.onclick = () => { this.barLevel = null; $('#gal-col').value = el.dataset.v; this.load(true); };
        return;
      }
      if (el.dataset.new != null) {
        el.onclick = () => this.newAlbum([...this.sel]);
        el.ondragover = e => { e.preventDefault(); el.classList.add('drop'); };
        el.ondragleave = () => el.classList.remove('drop');
        el.ondrop = e => { e.preventDefault(); el.classList.remove('drop'); this.newAlbum(this.dragPaths(e)); };
        return;
      }
      const v = el.dataset.v;
      el.onclick = e => {
        if (e.target.closest('.galb-set')) return this.manageCollection();
        // Hauptalbum öffnen → zuerst seine unsortierten Bilder, dahinter die Unteralben
        $('#gal-col').value = v.startsWith('c:') && !this.isSub(v.slice(2)) ? 'o:' + v.slice(2) : v; this.load(true);
      };
      if (/^[co]:/.test(v) || v === '__fav') {
        el.ondragover = e => { e.preventDefault(); el.classList.add('drop'); };
        el.ondragleave = () => el.classList.remove('drop');
        el.ondrop = async e => {
          e.preventDefault(); el.classList.remove('drop');
          if (isAlb(e)) return /^[co]:/.test(v) && this.moveAlbum(e.dataTransfer.getData('text/wai-album'), v.slice(2));
          const paths = this.dragPaths(e); if (!paths.length) return;
          if (v === '__fav') return this.favorite(paths, true);
          this.addTo(v.slice(2), paths);
        };
      }
    });
  },
  /* Bild aus der Ansicht nehmen (nach Löschen / Entfernen aus dem Album). */
  drop(it) {
    const i = this.items.indexOf(it);
    if (i < 0) return;
    it._el?.remove(); this.items.splice(i, 1); this.total--; this.offset--; this.sel.delete(it.path);
    $('#gal-count').textContent = `${this.total} Bilder`;
    const g = this.days?.[it.day];
    if (g) { g.n--; $('.gday-n', g.sec).textContent = g.n; if (!g.n) { g.sec.remove(); delete this.days[it.day]; } }
  },
  /* Bilder auf ein Album gezogen. Innerhalb desselben Hauptalbums wird verschoben (aus dem bisherigen Unteralbum
     heraus), in ein anderes Album nur hinzugefügt – ein Bild darf in mehreren Alben sein. */
  async addTo(name, paths) {
    const cur = $('#gal-col').value, curName = this.colName(), L = this.level();
    const inside = L && (name === L || this.parentOf(name) === L);
    const from = inside && cur.startsWith('c:') && this.isSub(curName) && curName !== name ? curName : null;
    if (inside && !from && name === L && cur === 'o:' + L) return this.endDrag();  // auf sich selbst
    try {
      await post('/api/gallery/collection', { name, add: paths });
      if (from) await post('/api/gallery/collection', { name: from, remove: paths });
    } catch (er) { return toast(er.message, 'err'); }
    const n = `${paths.length} Bild${paths.length > 1 ? 'er' : ''}`;
    toast(from || (cur === 'o:' + L && inside) ? `${n} verschoben → „${this.leaf(name) === this.leaf(L) && name === L ? 'Unsortiert' : this.label(name)}“` : `${n} → „${this.label(name)}“`, 'ok');
    // Ansicht gleich anpassen: Bilder, die nicht mehr hierher gehören, verschwinden sofort
    // … auch aus „Ohne Album“: dort gehört ein Bild nicht mehr hin, sobald es in irgendeinem Album liegt
    const gone = from || (cur === 'o:' + L && this.parentOf(name) === L) || cur === '__none';
    const more = gone && this.unloaded(paths);
    this.items.filter(i => paths.includes(i.path)).forEach(i => {
      if (!i.cols.includes(name)) i.cols.push(name);
      if (from) i.cols = i.cols.filter(c => c !== from);
      if (gone) this.drop(i);
    });
    // Verschobene Bilder sind erledigt: aus der Auswahl nehmen – sonst landen sie z. B. beim nächsten „＋ Neues Album“ mit drin
    paths.forEach(p => this.sel.delete(p));
    this.items.filter(i => paths.includes(i.path)).forEach(i => i._el?.classList.remove('sel'));
    if (!this.sel.size) this.setSelecting(false); else this.selbar();
    this.endDrag();
    if (more) this.load(true); else this.refreshAlbums();
  },
  /* Album samt Unteralben in ein anderes Album legen ('' = oberste Ebene) */
  async moveAlbum(src, target) {
    this.endDrag();
    if (!src || src === target || this.parentOf(src) === target) return;
    if (target.startsWith(src + '/')) return toast('Ein Album kann nicht in sein eigenes Unteralbum.', 'err');
    if (target && this.isSub(target)) return toast('Unteralben können keine weiteren Unteralben enthalten – nur Hauptalben.', 'err');
    if (target && this.collections.some(k => k.startsWith(src + '/'))) return toast(`„${this.leaf(src)}“ hat selbst Unteralben und bleibt deshalb ein Hauptalbum.`, 'err');
    const nn = (target ? target + '/' : '') + this.leaf(src);
    try { await post('/api/gallery/collection', { name: src, rename: nn }); } catch (er) { return toast(er.message, 'err'); }
    toast(`„${this.leaf(src)}“ → ${target ? `„${this.label(target)}“` : 'oberste Ebene'}`, 'ok');
    const c = this.colName(), pre = $('#gal-col').value.slice(0, 2);  // war man in dem verschobenen Album, mitwandern
    if (c === src || c.startsWith(src + '/')) { $('#gal-col').value = (this.isSub(nn) ? 'c:' : pre) + nn + c.slice(src.length); this.load(true); }
    else this.refreshAlbums();
  },
  /* Beim Ziehen kurz über einem Hauptalbum: seine Unteralben rechts daneben einblenden (nichts verrutscht) */
  springLater(name) {
    clearTimeout(this._spr);
    if (this.expanded === name) return;
    this._spr = setTimeout(() => {
      const bar = $('#gal-albums');
      if (!bar.classList.contains('dragging')) return;
      const keep = bar.className, sl = bar.scrollLeft;
      this.expanded = name; this.albums(this._albums); bar.className = keep; bar.scrollLeft = sl;
    }, 500);
  },
  /* ---- Eigenes Ziehen der Bilder (Zeiger-Ereignisse statt HTML-Drag&Drop) ---- */
  dragDown(e, it) {
    if (e.button !== 0 || e.target.closest('.gstar, .gcheck')) return;
    const x0 = e.clientX, y0 = e.clientY;
    const move = ev => {
      if (!this._drag) {
        if (Math.hypot(ev.clientX - x0, ev.clientY - y0) < 7) return;
        this.dragBegin(it, ev);
      }
      this.dragMove(ev);
    };
    const up = ev => {
      removeEventListener('pointermove', move); removeEventListener('pointerup', up); removeEventListener('pointercancel', up);
      if (this._drag) this.dragEnd(ev.type === 'pointerup' ? ev : null);
    };
    addEventListener('pointermove', move); addEventListener('pointerup', up); addEventListener('pointercancel', up);
  },
  dragBegin(it, ev) {
    const paths = this.sel.has(it.path) ? [...this.sel] : [it.path];
    const g = document.createElement('div');
    g.className = 'gal-ghost';
    g.innerHTML = `<img src="${it.thumb}" alt="">${paths.length > 1 ? `<b>${paths.length}</b>` : ''}`;
    document.body.appendChild(g);
    this._drag = { paths, ghost: g, x: ev.clientX, y: ev.clientY, over: null };
    document.body.classList.add('gal-dragging');
    this.startDrag();
    const bar = $('#gal-albums');
    // Rand-Scrollen läuft weiter, auch wenn die Maus stillsteht
    this._drag.timer = setInterval(() => {
      const d = this._drag; if (!d || bar.scrollWidth <= bar.clientWidth) return;
      const r = bar.getBoundingClientRect();
      if (d.y < r.top || d.y > r.bottom) return;
      const zone = Math.min(90, r.width / 5), dl = d.x - r.left, dr = r.right - d.x;
      const v = dl < zone ? -(1 - dl / zone) : dr < zone ? 1 - dr / zone : 0;
      if (v) { bar.scrollLeft += Math.round(v * 24); this.dragHover(); }
    }, 30);
    // Mausrad: über der Album-Leiste seitwärts scrollen, sonst wie gewohnt die Seite
    this._drag.wheel = e => {
      const r = bar.getBoundingClientRect();
      if (e.clientY >= r.top && e.clientY <= r.bottom && bar.scrollWidth > bar.clientWidth) {
        e.preventDefault(); bar.scrollLeft += e.deltaY || e.deltaX; this.dragHover();
      } else requestAnimationFrame(() => this.dragHover());
    };
    addEventListener('wheel', this._drag.wheel, { passive: false });
  },
  dragMove(ev) {
    const d = this._drag; if (!d) return;
    d.x = ev.clientX; d.y = ev.clientY;
    d.ghost.style.transform = `translate(${d.x + 14}px, ${d.y + 14}px)`;
    this.dragHover();
  },
  /* Welche Album-Karte liegt unter dem Zeiger? Hervorheben und ggf. Unteralben einblenden */
  dragHover() {
    const d = this._drag; if (!d) return;
    const el = document.elementFromPoint(d.x, d.y)?.closest('#gal-albums .galb');
    const ok = el && this.dropTarget(el) ? el : null;
    if (ok !== d.over) {
      d.over?.classList.remove('drop'); ok?.classList.add('drop'); d.over = ok;
      if (ok?.dataset.spring) this.springLater(ok.dataset.spring); else clearTimeout(this._spr);
    }
  },
  /* Ziel einer Karte: Album-Name, '__fav', '__new' – oder null, wenn dort nichts abgelegt werden kann */
  dropTarget(el) {
    const v = el.dataset.v;
    if (el.dataset.new != null) return '__new';
    if (el.classList.contains('up')) return el.dataset.up ? 'c:' + el.dataset.up : null;
    if (v === '__fav' || /^[co]:/.test(v || '')) return v;
    return null;
  },
  dragEnd(ev) {
    const d = this._drag; this._drag = null;
    clearInterval(d.timer); removeEventListener('wheel', d.wheel);
    d.ghost.remove(); document.body.classList.remove('gal-dragging');
    d.over?.classList.remove('drop');
    this._justDragged = true; setTimeout(() => { this._justDragged = false; }, 0);  // kein Klick → Detailansicht
    let el = d.over;
    if (ev) { d.x = ev.clientX; d.y = ev.clientY; el = document.elementFromPoint(d.x, d.y)?.closest('#gal-albums .galb'); }
    const t = el && this.dropTarget(el);
    if (!t) return this.endDrag();
    if (t === '__new') { this.endDrag(); return this.newAlbum(d.paths); }
    if (t === '__fav') { this.endDrag(); return this.favorite(d.paths, true); }
    this.addTo(t.slice(2), d.paths);
  },
  startDrag(album = false) {
    const bar = $('#gal-albums');
    bar.classList.add('dragging');
    bar.classList.toggle('drag-album', album);
    bar.classList.toggle('scrollable', bar.scrollWidth > bar.clientWidth);
  },
  endDrag() {
    clearTimeout(this._spr);
    $('#gal-albums').classList.remove('dragging', 'drag-album', 'scrollable');
    if (this.expanded) { this.expanded = null; if (this._albums) this.albums(this._albums); }
  },
  dragPaths(e) { try { return JSON.parse(e.dataTransfer.getData('text/wai-paths') || '[]'); } catch { return []; } },
  async refreshAlbums() {
    const qs = this.query(); qs.set('offset', 0); qs.set('limit', 0);
    try { this.facets(await api('/api/gallery?' + qs)); } catch { /* egal */ }
  },
  async newAlbum(paths = []) {
    const C = this.level();
    const leaf = await new Promise(res => {
      const body = modal(`<h3>${C ? `Neues Unteralbum in „${esc(this.label(C))}“` : 'Neues Album'}</h3>
        <div class="row"><input id="na-name" data-guard placeholder="${C ? 'Name, z. B. „Frieren“' : 'Name, z. B. „Frieren“, „Wallpaper“ oder „Anime/Frieren“'}" style="flex:1"><button class="btn primary" id="na-ok">Anlegen</button></div>
        ${paths.length ? `<div class="hint" style="margin-top:8px">${paths.length} Bild${paths.length > 1 ? 'er kommen' : ' kommt'} gleich hinein.</div>` : '<div class="hint" style="margin-top:8px">Bilder kommen per Drag & Drop auf das Album oder über „▣ Zum Album“ hinein. Ein Bild kann in mehreren Alben sein. Ein Album kann weitere Alben enthalten, z. B. Anime → Charakter.</div>'}`);
      const ok = () => { const v = $('#na-name').value.trim(); if (v) { closeModal(); res(v); } };
      $('#na-ok', body).onclick = ok;
      $('#na-name', body).onkeydown = e => { if (e.key === 'Enter') ok(); };
      $('#na-name', body).focus();
    });
    const parts = leaf.split('/').map(x => x.trim()).filter(Boolean);
    if ((C ? 1 : 0) + parts.length > 2) return toast('Unteralben können keine weiteren Unteralben enthalten – nur Hauptalben.', 'err');
    const name = (C ? C + '/' : '') + parts.join('/');
    if (this.collections.includes(name)) toast(`Album „${this.label(name)}“ gibt es schon – Bilder werden ergänzt.`);
    try { await post('/api/gallery/collection', { name, add: paths }); } catch (e) { return toast(e.message, 'err'); }
    if (paths.length) { toast(`Album „${this.label(name)}“ mit ${paths.length} Bild${paths.length > 1 ? 'ern' : ''} angelegt`, 'ok'); this.setSelecting(false); }
    const nv = (this.isSub(name) ? 'c:' : 'o:') + name;
    $('#gal-col').value = nv;
    await this.refreshAlbums(); $('#gal-col').value = nv; this.load(true);
  },
  tile(it) {
    const d = document.createElement('div');
    d.className = 'gitem' + (this.sel.has(it.path) ? ' sel' : '') + (it.nsfw ? ' nsfw' : '');
    const ar = it.w && it.h ? it.w / it.h : 1;  // Breite folgt dem Seitenverhältnis, Zeilen füllen sich bündig
    d.style.setProperty('--ar', ar.toFixed(3));
    const MODE = { img2img: 'Variation', inpaint: 'Inpaint', outpaint: 'Outpaint', upscale: 'Hochskaliert', photochar: 'Foto + Figur' };
    d.innerHTML = `<img src="${it.thumb}" loading="lazy" alt="">
      <button class="gstar ${it.fav ? 'on' : ''}" title="Favorit">★</button><span class="gcheck" title="Auswählen">✓</span>
      ${it.cols.length ? `<span class="gcol" title="In: ${esc(it.cols.join(', '))}">▣</span>` : ''}
      ${MODE[it.mode] ? `<span class="gmode">${MODE[it.mode]}</span>` : ''}
      <div class="ginfo"><span>${esc(it.time.split(' ')[1] || it.time)}${it.w ? ` · ${it.w}×${it.h}` : ''}</span>
        ${it.loras?.length ? `<span class="gl" title="${esc(it.loras.join(', '))}">${esc(it.loras[0])}${it.loras.length > 1 ? ` +${it.loras.length - 1}` : ''}</span>` : ''}</div>`;
    // Auf ein Album ziehen (ausgewählte Bilder gleich mit) – eigenes Ziehen statt Windows-Drag&Drop, damit das
    // Mausrad dabei funktioniert und das App-Fenster (pywebview) nichts blockiert
    d.draggable = false; $('img', d).draggable = false;
    d.addEventListener('pointerdown', e => this.dragDown(e, it));
    d.addEventListener('contextmenu', e => { e.preventDefault(); this.tileMenu(e, it); });
    $('img', d).onclick = e => {
      if (this._justDragged) return;
      if (this.selecting || e.shiftKey || e.ctrlKey || e.metaKey) this.pick(it, d, e); else this.view(it);
    };
    $('.gstar', d).onclick = e => { e.stopPropagation(); this.favorite([it.path], !it.fav); };
    $('.gcheck', d).onclick = e => { e.stopPropagation(); this.pick(it, d, e); };
    it._el = d;
    return d;
  },
  async favorite(paths, on) {
    try { await post('/api/gallery/favorite', { paths, on }); } catch (e) { toast(e.message, 'err'); return false; }
    this.items.filter(i => paths.includes(i.path)).forEach(i => { i.fav = on; $('.gstar', i._el)?.classList.toggle('on', on); });
    if ($('#gal-col').value === '__fav' && !on) this.load(true);
    else if (paths.length > 1) toast(`${paths.length} Bilder als Favorit markiert`, 'ok');
  },
  /* ---- Rechtsklick auf ein Bild (bzw. auf die Auswahl, wenn das Bild dazugehört) ---- */
  async infoOf(it) { return api('/api/gallery/info?path=' + encodeURIComponent(it.path)).catch(() => ({})); },
  async copyText(text, msg) {
    try { await navigator.clipboard.writeText(text); }
    catch {
      const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select();
      document.execCommand('copy'); document.body.removeChild(t);
    }
    toast(msg, 'ok');
  },
  tileMenu(e, it) {
    const col = this.colName(), multi = this.sel.has(it.path) && this.sel.size > 1;
    if (multi) {
      const ps = [...this.sel], n = ps.length;
      return CtxMenu.open(e.clientX, e.clientY, [
        { label: `★ ${n} Bilder als Favorit`, act: () => this.favorite(ps, true) },
        { label: '☆ Favorit entfernen', act: () => this.favorite(ps, false) },
        { label: '▣ Zum Album …', act: () => $('#gal-sel-col').click() },
        col && { label: `Aus „${esc(this.label(col))}“ entfernen`, act: () => $('#gal-sel-uncol').click() },
        n === 2 && { label: '⇆ Vergleichen', act: () => $('#gal-sel-cmp').click() },
        '-',
        { label: 'Auswahl aufheben', act: () => this.setSelecting(false) },
        { label: `🗑 ${n} Bilder löschen`, danger: true, act: () => $('#gal-sel-del').click() },
      ]);
    }
    const withInfo = fn => async () => { const info = await this.infoOf(it); fn(info, info.params, info.params || info.a1111?.params); };
    CtxMenu.open(e.clientX, e.clientY, [
      { label: '🔍 Öffnen', act: () => this.view(it) },
      { label: it.fav ? '☆ Favorit entfernen' : '★ Als Favorit', act: () => this.favorite([it.path], !it.fav) },
      { label: '☑ Auswählen', act: () => { this._last = it.path; this.toggle(it, it._el); } },
      '-',
      { label: '⤴ Einstellungen übernehmen', act: withInfo(async (info, p) => {
        if (info.comic) { closeModal(); return Comic.open(info.comic.project, info.comic.page); }
        if (p) { await applyParams('t2i', p); showTab('txt2img'); }
        else if (info.a1111 || info.parameters) importA1111(info.a1111, info.parameters);
        else toast('Keine Generierungsdaten im Bild.', 'err');
      }) },
      { label: '⧉ Prompt kopieren', act: withInfo((info, p, P) => P?.prompt ? this.copyText(P.prompt, 'Prompt kopiert') : toast('Kein Prompt im Bild.', 'err')) },
      { label: '⧉ Seed kopieren', act: withInfo((info, p, P) => P?.seed != null ? this.copyText(String(P.seed), `Seed ${P.seed} kopiert`) : toast('Kein Seed im Bild.', 'err')) },
      { label: '🏷 Tags erkennen', act: withInfo((info, p, P) => Tagger.open(it.url, { prompt: P?.prompt || null })) },
      { label: 'ℹ Bild-Info', act: () => ImgInfo.fromGallery(it) },
      '-',
      { label: 'Variation', act: withInfo((info, p) => I2I.fromURL(it.url, 'img2img', p)) },
      { label: 'Hochskalieren', act: withInfo((info, p) => I2I.fromURL(it.url, 'upscale', p)) },
      { label: '🎬 Video', act: () => toVideo(it.url) },
      '-',
      { label: '▣ Zum Album …', act: async () => {
        const name = await this.pickCollection('Zum Album hinzufügen'); if (name) this.addTo(name, [it.path]);
      } },
      col && { label: `Aus „${esc(this.label(col))}“ entfernen`, act: async () => {
        try { await post('/api/gallery/collection', { name: col, remove: [it.path] }); } catch (er) { return toast(er.message, 'err'); }
        this.drop(it); this.refreshAlbums();
      } },
      col && { label: '🖼 Als Titelbild', act: async () => {
        try { await post('/api/gallery/collection', { name: col, cover: it.path }); } catch (er) { return toast(er.message, 'err'); }
        toast(`Titelbild von „${this.label(col)}“ gesetzt`, 'ok'); this.refreshAlbums();
      } },
      { label: '📁 Im Ordner zeigen', act: () => post('/api/gallery/reveal', { path: it.path }).catch(er => toast(er.message, 'err')) },
      '-',
      { label: '🗑 Löschen', danger: true, act: async () => {
        if (!await ask('Bild löschen?', { ok: 'Löschen', danger: true })) return;
        try { await del('/api/gallery?path=' + encodeURIComponent(it.path)); } catch (er) { return toast(er.message, 'err'); }
        this.drop(it); this.refreshAlbums();
      } },
    ]);
  },
  /* ---- Rechtsklick auf ein Album ---- */
  albumMenu(e, name) {
    const sub = this.isSub(name), open = async () => { $('#gal-col').value = (sub ? 'c:' : 'o:') + name; await this.load(true); };
    const n = this.collections.filter(k => k.startsWith(name + '/')).length;
    CtxMenu.open(e.clientX, e.clientY, [
      { label: '📂 Öffnen', act: open },
      !sub && { label: '＋ Unteralbum anlegen', act: async () => { await open(); this.newAlbum(); } },
      { label: '✎ Umbenennen / verschieben …', act: async () => { await open(); this.manageCollection(); } },
      { label: '🖼 Titelbild automatisch', act: async () => {
        try { await post('/api/gallery/collection', { name, cover: '' }); } catch (er) { return toast(er.message, 'err'); }
        this.refreshAlbums();
      } },
      sub && { label: '⤴ Zum Hauptalbum machen', act: () => this.moveAlbum(name, '') },
      '-',
      { label: '🗑 Album löschen', danger: true, act: async () => {
        if (!await ask(`Album „${this.label(name)}“${n ? ` samt ${n} Unteralb${n === 1 ? 'um' : 'en'}` : ''} löschen? Die Bilder bleiben erhalten.`, { ok: 'Album löschen', danger: true })) return;
        try { await post('/api/gallery/collection', { name, delete: true }); } catch (er) { return toast(er.message, 'err'); }
        const c = this.colName();
        if (c === name || c.startsWith(name + '/')) { $('#gal-col').value = sub ? 'o:' + this.parentOf(name) : (this.origin || ''); this.load(true); }
        else this.refreshAlbums();
      } },
    ]);
  },
  /* Umschalt+Klick: alles zwischen dem zuletzt angeklickten und diesem Bild auswählen; sonst einzeln umschalten */
  pick(it, d, e) {
    const a = this.items.findIndex(i => i.path === this._last), b = this.items.indexOf(it);
    if (e.shiftKey && a >= 0 && b >= 0 && a !== b && !this.compareA) {
      if (!this.selecting) this.setSelecting(true);
      this.items.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(i => { this.sel.add(i.path); i._el?.classList.add('sel'); });
      this._last = it.path;
      return this.selbar();
    }
    this._last = it.path;
    this.toggle(it, d);
  },
  toggle(it, d) {
    if (!this.selecting) this.setSelecting(true);
    if (this.sel.has(it.path)) this.sel.delete(it.path); else this.sel.add(it.path);
    d.classList.toggle('sel', this.sel.has(it.path));
    if (this.compareA && this.sel.size === 2) {
      const b = this.items.find(i => i.path !== this.compareA.path && this.sel.has(i.path));
      const a = this.compareA;
      this.setSelecting(false);
      return this.compare(a, b);
    }
    this.selbar();
  },
  /* Alle Bilder der aktuellen Ansicht (Album, Filter, Suche) – auch die, die erst beim Scrollen geladen werden */
  async selAll() {
    const qs = this.query(), key = qs.toString();
    qs.set('offset', 0); qs.set('limit', 1000000);
    let r;
    try { r = await api('/api/gallery?' + qs); } catch (e) { return toast(e.message, 'err'); }
    if (this.query().toString() !== key || activeTab() !== 'gallery') return;  // inzwischen woanders
    if (!r.items.length) return;
    this.compareA = null;
    this.sel.clear(); r.items.forEach(i => this.sel.add(i.path));
    this.items.forEach(i => i._el?.classList.toggle('sel', this.sel.has(i.path)));
    if (this.selecting) this.selbar(); else this.setSelecting(true);
  },
  unloaded(paths) { const have = new Set(this.items.map(i => i.path)); return paths.some(p => !have.has(p)); },
  setSelecting(on) {
    this.selecting = on;
    if (!on) { this.sel.clear(); this.compareA = null; this._last = null; $$('.gitem.sel').forEach(x => x.classList.remove('sel')); }
    $('#gal-grid').classList.toggle('selecting', on);
    $('#gal-select').classList.toggle('primary', on);
    this.selbar();
  },
  selbar() {
    const n = this.sel.size;
    $('#gal-selbar').classList.toggle('hidden', !this.selecting);
    $('#gal-seln').textContent = this.compareA ? 'Zweites Bild zum Vergleichen anklicken' : `${n} ausgewählt`;
    ['gal-sel-fav', 'gal-sel-col', 'gal-sel-del'].forEach(i => $('#' + i).disabled = !n);
    $('#gal-sel-cmp').disabled = n !== 2;
    $('#gal-sel-uncol').classList.toggle('hidden', !this.colName());
    $('#gal-sel-uncol').disabled = !n;
  },
  pickCollection(title) {
    return new Promise(res => {
      const body = modal(`<h3>${esc(title)}</h3>
        <div class="col-pick">${this.sortedCols().map(k => this._albums?.albums?.find(a => a.name === k) || { name: k }).map(a => `<button class="btn alb-pick" data-c="${esc(a.name)}" title="${esc(this.label(a.name))}">
          ${a.cover ? `<img src="${a.cover}" alt="">` : '<span>▣</span>'} ${esc(this.label(a.name))}${a.n != null ? ` <span class="hint">${a.n}</span>` : ''}</button>`).join('') || '<span class="hint">Noch keine Alben.</span>'}</div><br>
        <div class="row"><input id="cp-new" placeholder="Neues Album, z. B. „Frieren“ – oder „Anime/Frieren“ als Unteralbum" style="flex:1"><button class="btn primary" id="cp-ok">Anlegen</button></div>`);
      const done = v => { closeModal(); res(v); };
      $$('[data-c]', body).forEach(b => b.onclick = () => done(b.dataset.c));
      $('#cp-ok', body).onclick = () => { const v = $('#cp-new').value.trim(); if (v) done(v); };
      $('#cp-new', body).onkeydown = e => { if (e.key === 'Enter') $('#cp-ok').click(); };
      $('#cp-new', body).focus();
    });
  },
  manageCollection() {
    const name = this.colName(), parent = this.parentOf(name);
    const subs = this.collections.filter(k => k.startsWith(name + '/')).length;
    // als neues Oberalbum taugt alles außer dem Album selbst und seinen Unteralben
    // nur Hauptalben als Ziel; ein Album mit eigenen Unteralben bleibt selbst Hauptalbum
    const targets = subs ? [] : this.sortedCols().filter(k => k !== name && !this.isSub(k));
    const body = modal(`<h3>Album „${esc(this.label(name))}“</h3>
      <div class="row"><label style="min-width:70px">Name</label><input id="gc-rename" data-guard value="${esc(this.leaf(name))}" style="flex:1"></div>
      <div class="row" style="margin-top:6px"><label style="min-width:70px">Liegt in</label><select id="gc-parent" style="flex:1">
        <option value="">– oberste Ebene –</option>${targets.map(k => `<option value="${esc(k)}" ${k === parent ? 'selected' : ''}>${'\u00a0\u00a0'.repeat(k.split('/').length - 1)}${esc(this.leaf(k))}</option>`).join('')}</select>
        <button class="btn" id="gc-rn">Übernehmen</button></div>
      <div class="hint" style="margin-top:4px">${subs ? 'Dieses Album hat Unteralben und bleibt deshalb auf der obersten Ebene.' : 'So sortierst du z. B. das Album „Frieren“ in „Anime“ ein. Unteralben können keine weiteren Unteralben enthalten.'}</div><br>
      <div class="hint">Titelbild: In der Detailansicht eines Bildes „🖼 Als Titelbild“ wählen. <button class="btn small ghost" id="gc-cov0">Automatisch (neuestes Bild)</button></div><br>
      <button class="btn danger" id="gc-delcol">Album löschen</button> <span class="hint">${subs ? `Samt ${subs} Unteralb${subs === 1 ? 'um' : 'en'}. ` : ''}Die Bilder selbst bleiben erhalten.</span>`);
    $('#gc-rn', body).onclick = async () => {
      const leaf = $('#gc-rename').value.replace(/\//g, ' ').trim(), par = $('#gc-parent').value;
      const nn = (par ? par + '/' : '') + leaf;
      if (!leaf || nn === name) return closeModal();
      try { await post('/api/gallery/collection', { name, rename: nn }); } catch (e) { return toast(e.message, 'err'); }
      closeModal(); await this.refreshAlbums(); $('#gal-col').value = (this.isSub(nn) ? 'c:' : 'o:') + nn; this.load(true);
    };
    $('#gc-cov0', body).onclick = async () => {
      try { await post('/api/gallery/collection', { name, cover: '' }); } catch (e) { return toast(e.message, 'err'); }
      closeModal(); this.refreshAlbums();
    };
    $('#gc-delcol', body).onclick = async () => {
      if (!await ask(`Album „${this.label(name)}“${subs ? ` samt ${subs} Unteralb${subs === 1 ? 'um' : 'en'}` : ''} löschen? Die Bilder bleiben erhalten.`, { ok: 'Album löschen', danger: true })) return;
      try { await post('/api/gallery/collection', { name, delete: true }); } catch (e) { return toast(e.message, 'err'); }
      closeModal(); $('#gal-col').value = parent ? 'o:' + parent : (this.origin || ''); this.load(true);
    };
  },
  step(d) {
    const i = this.cur + d;
    if (i < 0) return;
    if (i >= this.items.length) {
      if (this.offset < this.total) this.load(false).then(() => this.items[i] && this.view(this.items[i]));
      return;
    }
    this.view(this.items[i]);
  },
  async view(it) {
    // Nur die zuletzt angeforderte Ansicht zeichnen (Pfeiltaste gedrückt halten) und nicht wieder öffnen,
    // wenn der Dialog inzwischen geschlossen wurde (Esc während des Ladens)
    const tok = this._vt = (this._vt || 0) + 1, gen = MODAL_GEN;
    const info = await api('/api/gallery/info?path=' + encodeURIComponent(it.path)).catch(() => ({}));
    if (tok !== this._vt || gen !== MODAL_GEN || !this.items.includes(it)) return;
    this.cur = this.items.indexOf(it);
    const p = info.params, P = p || info.a1111?.params || null;
    const name = s => String(s || '').split('/').pop().replace(/\.safetensors$/, '');
    const MODE = { txt2img: 'Prompt → Bild', img2img: 'Variation', inpaint: 'Inpainting', outpaint: 'Outpainting', upscale: 'Hochskaliert', photochar: 'Foto + Charakter' };
    const chips = P ? [MODE[P.mode], P.width && `${P.width}×${P.height}`, P.seed != null && `Seed ${P.seed}`, P.sampler,
      P.steps && `${P.steps} Schritte`, P.cfg && `CFG ${P.cfg}`, P.hires && `Hires ×${P.hires.scale}`, P.facefix?.on && 'Gesichts-Fix',
      P.regions?.length && `${P.regions.length} Bereiche`].filter(Boolean) : [];
    const model = name(P?.checkpoint);
    const body = modal(`<div class="gal-view"><div class="gv-img"><img src="${it.url}" title="Klicken für Vollbild">
        <button class="gv-full" data-a="full" title="Vollbild (Klick aufs Bild)">⛶</button>
        ${this.cur > 0 ? '<button class="gv-nav l" data-a="prev" title="Vorheriges (←)">‹</button>' : ''}
        ${this.cur < this.total - 1 ? '<button class="gv-nav r" data-a="next" title="Nächstes (→)">›</button>' : ''}</div>
      <div class="gv-side"><h3>${esc(it.time)} <button class="gstar big ${it.fav ? 'on' : ''}" data-a="fav" title="Favorit (F)">★</button>
          <span class="hint gv-pos">${this.cur + 1} / ${this.total}</span></h3>
        ${it.cols.length ? `<div class="hint">In Alben: ${it.cols.map(esc).join(', ')}</div>` : ''}
        ${P ? `<div class="gv-chips">${chips.map(c => c === `Seed ${P.seed}`
          ? `<button class="chip gv-seed" data-copy-seed title="Seed kopieren">${esc(c)} ⧉</button>`
          : `<span class="chip">${esc(c)}</span>`).join('')}</div>
          ${model ? `<div class="hint">Modell: ${esc(model)}</div>` : ''}
          ${P.loras?.length ? `<div class="gv-chips">${P.loras.map(l => `<span class="chip act" title="${esc(l.name)}">${esc(name(l.name))} · ${l.weight}</span>`).join('')}</div>` : ''}
          <div class="gv-lab">Prompt <button class="btn small ghost" data-copy="prompt">⧉ Kopieren</button></div>
          <div class="params gv-prompt">${esc(P.prompt || '')}</div>
          ${P.regions?.length ? P.regions.map((r, k) => `<div class="gv-lab">Bereich ${k + 1}</div><div class="params">${esc(r.prompt || '')}</div>`).join('') : ''}
          ${P.negative ? `<details><summary>Negativ-Prompt</summary><div class="params">${esc(P.negative)}</div></details>` : ''}
          <details><summary>Alle Daten (A1111-Format)</summary><div class="params">${esc(info.parameters || '')}</div></details>`
        : `<div class="params">${esc(info.parameters || (info.comic ? `Comic-Seite ${info.comic.page} von „${info.comic.project}“ – zusammengesetzt aus mehreren Panels. Prompt und Seed jedes Panels findest du im Comic Studio (Panel anklicken → „↺ Einstellungen wiederherstellen“).` : 'Keine Generierungsdaten im Bild.'))}</div>`}
        <div class="gv-acts">
          ${P ? '<button class="btn primary" data-a="apply">⤴ Einstellungen übernehmen</button>' : ''}
          ${info.comic ? `<button class="btn primary" data-a="opencomic" title="Die Einstellungen stecken in den einzelnen Panels">📖 Im Comic Studio öffnen</button>` : ''}
          <div class="gv-group"><span class="hint">Weiter bearbeiten</span>
            <button class="btn small" data-a="img2img">Variation</button>
            <button class="btn small" data-a="inpaint">Inpainting</button>
            <button class="btn small" data-a="upscale">Hochskalieren</button>
            <button class="btn small" data-a="comic">Comic-Panel</button>
            <button class="btn small" data-a="video" title="Aus diesem Bild ein Video machen">🎬 Video</button>
            <button class="btn small" data-a="ref" title="Ausschnitt als IP-Adapter-Referenz (gleichbleibende Figur)">👤 Als Referenz</button>
            <button class="btn small" data-a="tags" title="Tags im Bild erkennen (lokaler Tagger) – zeigt auch, welche Prompt-Tags im Bild fehlen">🏷 Tags erkennen</button></div>
          <div class="gv-group"><span class="hint">Verwalten</span>
            <button class="btn small" data-a="col">▣ Zum Album</button>${this.colName() ? `<button class="btn small" data-a="cover" title="Dieses Bild als Titelbild des Albums">🖼 Als Titelbild</button><button class="btn small" data-a="uncol">Aus Album entfernen</button>` : ''}
            <button class="btn small" data-a="cmp">⇆ Vergleichen …</button>
            <a class="btn small" href="${it.url}" download>⬇ Speichern</a>
            <button class="btn small" data-a="reveal" title="Datei im Explorer zeigen">📂 Im Ordner</button>
            <button class="btn small danger" data-a="del" title="Löschen (Entf)">Löschen</button></div>
        </div>
        <div class="hint gv-keys">← → blättern · Klick aufs Bild Vollbild · F Favorit · Entf löschen · Esc schließen</div></div></div>`);
    $('.gv-img img', body).onclick = () => this.full();
    const copy = async (text, msg) => {
      try { await navigator.clipboard.writeText(text); }
      catch { const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove(); }
      toast(msg, 'ok');
    };
    const cp = $('[data-copy]', body);
    if (cp) cp.onclick = () => copy(P.prompt || '', 'Prompt kopiert');
    const cs = $('[data-copy-seed]', body);
    if (cs) cs.onclick = () => copy(String(P.seed), `Seed ${P.seed} kopiert`);
    $$('[data-a]', body).forEach(b => b.onclick = async () => {
      const a = b.dataset.a;
      if (a === 'prev' || a === 'next') return this.step(a === 'next' ? 1 : -1);
      if (a === 'full') return this.full();
      if (a === 'fav') { await this.favorite([it.path], !it.fav); b.classList.toggle('on', it.fav); return; }
      if (a === 'ref') return RefCrop.open(it.url, 't2i');
      if (a === 'tags') return Tagger.open(it.url, { prompt: P?.prompt || null });
      if (a === 'opencomic') { closeModal(); return Comic.open(info.comic.project, info.comic.page); }
      if (a === 'reveal') return post('/api/gallery/reveal', { path: it.path }).catch(e => toast(e.message, 'err'));
      if (a === 'cover') {
        try { await post('/api/gallery/collection', { name: this.colName(), cover: it.path }); } catch (e) { return toast(e.message, 'err'); }
        toast(`Titelbild von „${this.label(this.colName())}“ gesetzt`, 'ok'); return this.refreshAlbums();
      }
      const out = a === 'uncol';
      if (a === 'del' || out) {  // löschen bzw. aus dem Album nehmen – und gleich das nächste Bild zeigen
        try {
          if (out) await post('/api/gallery/collection', { name: this.colName(), remove: [it.path] });
          else {
            if (!await ask('Bild löschen?', { ok: 'Löschen', danger: true })) return;
            await del('/api/gallery?path=' + encodeURIComponent(it.path));
          }
        } catch (e) { return toast(e.message, 'err'); }
        const i = this.items.indexOf(it);
        this.drop(it); this.refreshAlbums();
        const next = this.items[i] || this.items[i - 1];
        return next ? this.view(next) : closeModal();
      }
      closeModal();
      if (a === 'apply') { if (p) { await applyParams('t2i', p); showTab('txt2img'); } else importA1111(info.a1111, info.parameters); }
      else if (a === 'comic') Comic.receiveImage(it.url, p?.seed);
      else if (a === 'video') toVideo(it.url);
      else if (a === 'col') {
        const name = await this.pickCollection('Zum Album hinzufügen');
        if (name) {
          try { await post('/api/gallery/collection', { name, add: [it.path] }); } catch (e) { return toast(e.message, 'err'); }
          toast(`Im Album „${this.label(name)}“`, 'ok');
          if (!it.cols.includes(name)) it.cols.push(name);
          this.refreshAlbums();
        }
      } else if (a === 'cmp') {
        this.setSelecting(true); this.compareA = it; this.sel.add(it.path); it._el?.classList.add('sel'); this.selbar();
        toast('Jetzt das zweite Bild anklicken');
      } else await I2I.fromURL(it.url, a, p);
    });
  },
  /* Vollbild über alle geladenen Bilder; beim Schließen zeigt die Detailansicht das zuletzt gesehene */
  full() {
    const start = this.cur;
    FS.open(this.items.map(x => ({ url: x.url })), start, { onClose: i => { if (i !== start && this.items[i]) this.view(this.items[i]); } });
  },
  async compare(a, b) {
    if (!a || !b) return;
    const [ia, ib] = await Promise.all([a, b].map(x => api('/api/gallery/info?path=' + encodeURIComponent(x.path)).catch(() => ({}))));
    const pa = ia.params || {}, pb = ib.params || {};
    const ta = PromptUI.split(pa.prompt || (ia.parameters || '').split('\nNegative prompt:')[0]);
    const tb = PromptUI.split(pb.prompt || (ib.parameters || '').split('\nNegative prompt:')[0]);
    const na = new Set(ta.map(PromptUI.norm)), nb = new Set(tb.map(PromptUI.norm));
    const fmt = (tags, other) => tags.map(t => other.has(PromptUI.norm(t)) ? esc(t) : `<mark>${esc(t)}</mark>`).join(', ');
    const facts = p => [p.seed != null && `Seed ${p.seed}`, p.width && `${p.width}×${p.height}`, p.sampler, p.steps && `${p.steps} Schritte`, p.cfg && `CFG ${p.cfg}`,
      (p.loras || []).map(l => `${l.name.split('/').pop().replace('.safetensors', '')}:${l.weight}`).join(', ')].filter(Boolean).map(esc).join(' · ');
    const w = a.w || 1, h = a.h || 1;
    const body = modal(`<h3>Vergleich <span class="hint">Maus über das Bild bewegen oder Regler ziehen</span></h3>
      <div class="cmp" id="cmp" style="width:min(100%, calc(68vh * ${w / h}));aspect-ratio:${w}/${h}">
        <img src="${b.url}"><img src="${a.url}" class="top" id="cmp-top"><div class="cmp-line" id="cmp-line"></div>
        <span class="cmp-lab l">A</span><span class="cmp-lab r">B</span></div>
      <input type="range" id="cmp-r" min="0" max="100" step="0.1" value="50" style="width:100%">
      <div class="cmp-info"><div><b>A</b> · ${esc(a.time)}<div class="hint">${facts(pa)}</div><div class="params">${fmt(ta, nb)}</div></div>
        <div><b>B</b> · ${esc(b.time)}<div class="hint">${facts(pb)}</div><div class="params">${fmt(tb, na)}</div></div></div>
      <div class="hint">Markiert = Tags, die nur in diesem Bild vorkommen.</div>`);
    const set = v => { $('#cmp-top').style.clipPath = `inset(0 ${100 - v}% 0 0)`; $('#cmp-line').style.left = v + '%'; $('#cmp-r').value = v; };
    $('#cmp-r', body).oninput = e => set(+e.target.value);
    $('#cmp', body).onpointermove = e => { const r = e.currentTarget.getBoundingClientRect(); set(Math.max(0, Math.min(100, 100 * (e.clientX - r.left) / r.width))); };
    set(50);
  },
};

// ============================================================ Update-Center
const UPD = {
  flags: { ckpt: false, noob: false, lora: 0, app: false }, famDone: 0, appInfo: null, py: null, video: null, chat: null, loraState: null, lorasLoaded: false, checking: false, updPending: new Set(),
  init() {
    $$('#upd-nav button').forEach(b => b.onclick = () => this.show(b.dataset.s));
    this.show(localStorage.getItem('wai-upd-page') || 'overview');
    $('#upd-clear').onclick = async () => { try { await post('/api/downloads/clear'); } catch (e) { return toast(e.message, 'err'); } DL.poll(); };
    $('#upd-unload').onclick = async () => { try { await post('/api/unload'); toast('Modell wird entladen'); } catch (e) { toast(e.message, 'err'); } };
    $('#upd-pkg-check').onclick = () => this.packages();
    $('#upd-lora-check').onclick = () => this.checkLoras(true);
    $('#upd-lora-all').onclick = async () => {
      const b = $('#upd-lora-all'); b.disabled = true;  // Doppelklick: nicht alles zweimal starten
      try { await Promise.all((this.loraState?.updates || []).filter(l => !DL.active(l.update.file)).map(l => this.updateLora(l))); }
      finally { b.disabled = false; }
    };
  },
  /* Beim Start einmal leise nach einem Programm-Update fragen – damit das Badge auch ohne Öffnen des Update-Centers stimmt */
  async checkApp() {
    try { const r = await api('/api/updates/app'); this.flags.app = !!r.update_available; this.badge(); } catch { /* egal */ }
  },
  async refresh() { this.checkpoint(); this.local(); this.app(); this.renderLoras(); this.python(); if (typeof VIDUPD !== 'undefined') VIDUPD.render(); CHATUPD.render(); if (typeof PCHELP !== 'undefined') PCHELP.render(); },
  /* Python-Version + fehlende/zu alte Pakete (aus requirements.txt) – mit einem Knopf alles reparieren */
  async python() {
    const el = $('#upd-python'); if (!el) return;
    let r; try { r = await api('/api/updates/python'); } catch (e) { el.innerHTML = `<div class="hint">${esc(e.message)}</div>`; return; }
    this.py = r; this.nav();
    const bad = r.problems.length;
    el.innerHTML = `<div class="py-info">
        <span class="chip ${r.python_ok ? 'ok' : 'bad'}">Python ${esc(r.python)}</span>
        ${r.torch ? `<span class="chip ok">PyTorch ${esc(r.torch.split('+')[0])}${r.cuda ? ' · CUDA ' + esc(r.cuda) : r.mps ? ' · Apple-Chip (MPS)' : ' · ohne CUDA'}</span>` : '<span class="chip bad">PyTorch fehlt</span>'}
        <span class="chip ${bad ? 'bad' : 'ok'}">${bad ? `${bad} Paket${bad > 1 ? 'e' : ''} fehlen / zu alt` : '✓ Alle Pakete vorhanden'}</span></div>
      ${r.mac ? (r.python_ok ? '' : `<div class="py-warn">⚠ WAI Studio braucht Python ${esc(r.python_range)}, installiert ist ${esc(r.python)}.
          Bitte Python 3.12 von python.org installieren, den Ordner <code>.venv</code> löschen und <code>start.command</code> neu starten.</div>`)
      : !r.python_ok || !r.python_video_ok ? `<div class="py-warn">${r.python_ok
          ? `ℹ Mit Python ${esc(r.python)} funktionieren alle Bild-Funktionen, aber <b>Bild → Video</b> braucht Python 3.11 oder 3.12
             (die nötige diffusers-Version gibt es für 3.10 nicht).`
          : `⚠ WAI Studio braucht Python ${esc(r.python_range)}, installiert ist ${esc(r.python)}.`}
          Das Programm kann das selbst umstellen: Python 3.12 wird installiert und eine neue Umgebung daneben aufgebaut (ca. 10 GB,
          10–20 Min.). Bis zum Umstellen läuft alles normal weiter. Modelle, Bilder und Einstellungen bleiben erhalten.
          <div id="upd-pysw" style="margin-top:8px"></div></div>` : ''}
      ${bad ? `<ul class="py-bad">${r.problems.map(p => `<li><b>${esc(p.name)}</b> ${p.have ? `${esc(p.have)} → nötig ${esc(p.need)}+` : 'fehlt'}</li>`).join('')}</ul>` : ''}
      <div class="row" style="gap:8px;align-items:center;margin:8px 0">
        <button class="btn ${bad ? 'primary' : ''}" id="upd-py-fix">🔧 Pakete reparieren / aktualisieren</button>
        <span class="hint">Installiert Fehlendes und bringt zu alte Pakete auf den nötigen Stand (wie nach einem Update). Danach neu starten.</span></div>`;
    $('#upd-py-fix').onclick = async () => {
      try { await post('/api/updates/requirements', {}); } catch (e) { return toast(e.message, 'err'); }
      $('#upd-py-fix').disabled = true; this.pipLog();
    };
    if ($('#upd-pysw')) this.pySwitch();
  },
  /* Python-Wechsel (z. B. 3.10 → 3.12): vorbereiten im Hintergrund, dann Ordner tauschen + Neustart */
  async pySwitch(poll) {
    const box = $('#upd-pysw'); if (!box) return;
    let s; try { s = await api('/api/pyswitch'); } catch (e) { box.innerHTML = `<span class="hint">${esc(e.message)}</span>`; return; }
    const STEP = { suche: 'Suche Python …', python: 'Installiere Python 3.12 …', venv: 'Erstelle Umgebung …', pakete: 'Installiere Pakete …', test: 'Teste …' };
    const logHtml = s.log ? `<pre class="log" id="upd-pysw-log" style="max-height:240px;overflow:auto;white-space:pre-wrap;margin-top:8px">${esc(s.log)}</pre>` : '';
    if (s.running) box.innerHTML = `<div class="hint">⏳ ${esc(STEP[s.step] || 'Läuft …')} (Fenster darf offen bleiben)</div>${logHtml}`;
    else if (s.ready) box.innerHTML = `<div class="row" style="gap:8px;align-items:center">
        <button class="btn primary" id="upd-pysw-go">⟳ Umstellen &amp; neu starten</button>
        <span class="hint">WAI Studio schließt sich, ein kleines Fenster tauscht die Umgebung und startet das Programm neu.</span></div>${logHtml}`;
    else box.innerHTML = `<div class="row" style="gap:8px;align-items:center">
        <button class="btn primary" id="upd-pysw-start">🐍 ${s.error ? 'Erneut versuchen' : s.found ? 'Auf Python ' + esc(s.found) + ' umstellen' : 'Python 3.12 automatisch einrichten'}</button>
        <span class="hint">${s.found ? `Python ${esc(s.found)} ist schon installiert – wird verwendet.` : 'Python 3.12 wird heruntergeladen und nur für diesen Benutzer installiert (ohne Admin).'}</span></div>
        ${s.error ? `<div class="hint" style="color:var(--bad,#f66)">✘ ${esc(s.error)}</div>` : ''}${logHtml}`;
    const log = $('#upd-pysw-log'); if (log) log.scrollTop = log.scrollHeight;
    $('#upd-pysw-start') && ($('#upd-pysw-start').onclick = async () => {
      try { await post('/api/pyswitch/start', {}); } catch (e) { return toast(e.message, 'err'); }
      this.pySwitch(true);
    });
    $('#upd-pysw-go') && ($('#upd-pysw-go').onclick = async () => {
      if (!await ask('WAI Studio jetzt beenden und auf das neue Python umstellen? Das Programm startet danach von selbst wieder.', { ok: 'Umstellen' })) return;
      try { await post('/api/pyswitch/switch', {}); } catch (e) { return toast(e.message, 'err'); }
      document.body.innerHTML = '<div style="padding:40px;font:16px sans-serif;color:#ccc">Python wird umgestellt – WAI Studio startet gleich in einem neuen Fenster.</div>';
    });
    if (s.running && !this._pyswT) this._pyswT = setTimeout(() => { this._pyswT = null; this.pySwitch(true); }, 1500);
  },
  badge() {
    const n = (this.flags.ckpt ? 1 : 0) + (this.flags.noob ? 1 : 0) + (this.flags.app ? 1 : 0) + this.flags.lora;
    $('#upd-badge').textContent = n > 1 ? n : '!';
    $('#upd-badge').classList.toggle('hidden', !n);
    this.nav();
  },
  /* Bereich im Update-Center öffnen (auch von außen, z. B. „Video-Modelle laden“) */
  show(k) {
    if (!$(`#tab-updates .set-page[data-s="${k}"]`)) k = 'overview';
    $$('#upd-nav button').forEach(b => b.classList.toggle('active', b.dataset.s === k));
    $$('#tab-updates .set-page').forEach(p => p.classList.toggle('active', p.dataset.s === k));
    localStorage.setItem('wai-upd-page', k);
    if (k === 'video' && typeof VIDUPD !== 'undefined') VIDUPD.render();
    if (k === 'chat' && typeof CHATUPD !== 'undefined') CHATUPD.render();
    this.nav();
  },
  /* Zähler in der Bereichsleiste + Kacheln der Übersicht */
  nav() {
    const dl = DL.list.filter(d => !DONE.includes(d.status)).length;
    const py = this.py, pyBad = py ? py.problems.length + (py.python_ok ? 0 : 1) : 0;
    const counts = { app: this.flags.app ? 1 : 0, models: (this.flags.ckpt ? 1 : 0) + (this.flags.noob ? 1 : 0), loras: this.flags.lora, downloads: dl, system: pyBad };
    $$('#upd-nav [data-nb]').forEach(el => {
      const n = counts[el.dataset.nb] || 0;
      el.textContent = n; el.classList.toggle('hidden', !n);
      el.classList.toggle('busy', el.dataset.nb === 'downloads');
    });
    const box = $('#upd-tiles'); if (!box || !box.offsetParent) return;
    const a = this.appInfo, ls = this.loraState, v = this.video;
    const last = ls?.last ? new Date(ls.last * 1000).toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'short' }) : null;
    const tiles = [
      ['app', '⬆', 'Programm', !a ? ['', 'Prüfe …'] : a.update_available ? ['warn', `Update ${a.latest} verfügbar`] : a.error ? ['', 'Prüfung fehlgeschlagen'] : ['ok', '✓ Aktuell'],
        a ? `Installiert: Version ${a.current}` : ''],
      ['models', '🧠', 'Modelle', this.famDone < 2 ? ['', 'Prüfe …'] : counts.models ? ['warn', 'Neue Version verfügbar'] : ['ok', '✓ Aktuell'],
        MODELS.current ? `Aktiv: ${MODELS.current}` : 'Kein Modell aktiv'],
      ['loras', '🧩', 'LoRA-Updates', !ls ? ['', this.checking ? 'Prüfe …' : 'Noch nicht geprüft'] : ls.updates.length ? ['warn', `${ls.updates.length} Update${ls.updates.length > 1 ? 's' : ''} verfügbar`] : ['ok', '✓ Alle aktuell'],
        last ? `Zuletzt geprüft: ${last}` : 'Automatisch einmal täglich'],
      ['video', '🎬', 'Video-Modelle', !v ? ['', '–'] : v.installed ? ['ok', `✓ ${v.installed} von ${v.total} installiert`] : ['', 'Nicht installiert'],
        'Wan 2.2 für Bild → Video'],
      ['chat', '💬', 'Chat', CHATUPD.tile(this.chat), 'Figuren, Geschichten und ihre Bilder'],
      ['downloads', '⬇', 'Downloads', dl ? ['busy', dl > 1 ? `${dl} Downloads laufen` : '1 Download läuft'] : ['', 'Keine aktiven Downloads'], ''],
      ['system', '🐍', 'Python & Pakete', !py ? ['', 'Prüfe …'] : pyBad ? ['warn', py.python_ok ? `${py.problems.length} Paket${py.problems.length > 1 ? 'e' : ''} fehlen / zu alt` : `Python ${py.python} passt nicht`] : ['ok', '✓ Alles vorhanden'],
        py ? `Python ${py.python}${py.torch ? ' · PyTorch ' + py.torch.split('+')[0] : ''}` : ''],
    ];
    box.innerHTML = tiles.map(([k, ic, t, [cls, st], sub]) => `<button class="upd-tile ${cls}" data-go="${k}">
        <span class="ic">${ic}</span><span class="tx"><b>${esc(t)}</b><span class="st">${esc(st)}</span>${sub ? `<span class="hint">${esc(sub)}</span>` : ''}</span></button>`).join('');
    $$('[data-go]', box).forEach(b => b.onclick = () => this.show(b.dataset.go));
  },
  /* LoRA-Updates: force = jetzt bei Civitai prüfen, sonst höchstens 1× pro Tag automatisch */
  async checkLoras(force) {
    if (this.checking) return;
    this.checking = true;
    try {
      let s = force ? await post('/api/loras/updates') : await api('/api/loras/updates?auto=true');
      while (s.running) {
        $('#upd-loras').innerHTML = `<span class="hint">Prüfe LoRAs auf Civitai … ${s.done}/${s.total}${s.current ? ' · ' + esc(s.current) : ''}</span>`;
        if (BR.src === 'local' && $('#br-upd-check')) $('#br-upd-check').textContent = `Prüfe … ${s.done}/${s.total}`;
        await sleep(900);
        s = await api('/api/loras/updates');
      }
      this.loraState = s; this.lorasLoaded = true;
      this.flags.lora = s.updates.length; this.badge();
      this.renderLoras(false);
      if (force) toast(s.updates.length ? `${s.updates.length} LoRA-Update(s) verfügbar` : 'Alle LoRAs sind aktuell ✓', 'ok');
      if (BR.src === 'local' && activeTab() === 'browser') BR.local();
    } catch (e) { if (force) toast(e.message, 'err'); }
    finally { this.checking = false; }
  },
  async renderLoras(reload = true) {
    if (reload && this.lorasLoaded && !this.checking) {
      try { this.loraState = await api('/api/loras/updates'); this.flags.lora = this.loraState.updates.length; this.badge(); } catch { /* egal */ }
    }
    const s = this.loraState, el = $('#upd-loras');
    if (!s) return;
    const last = s.last ? new Date(s.last * 1000).toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'short' }) : 'noch nie';
    $('#upd-lora-all').classList.toggle('hidden', s.updates.length < 2);
    el.innerHTML = (s.updates.length ? s.updates.map(l => `<div class="ver">
        <div class="ring-host mini" data-files="${esc(JSON.stringify([l.update.file]))}">${l.update.preview || l.preview ? `<img src="${esc(l.update.preview || l.preview)}">` : '<img>'}</div>
        <div><div class="t">${esc(l.title)}</div>
          <div class="hint">installiert: ${esc(l.version || '?')} → <b style="color:var(--text)">${esc(l.update.versionName)}</b> · ${esc(l.update.baseModel || '')} · ${(l.update.sizeKB / 1024).toFixed(0)} MB${l.update.published ? ' · ' + new Date(l.update.published).toLocaleDateString('de-DE') : ''}</div></div>
        <div>${DL.active(l.update.file) ? '<span class="chip">lädt …</span>' : `<button class="btn small primary" data-u="${esc(l.name)}">⬆ Laden</button>`}</div></div>`).join('')
      : '<div class="hint">✓ Alle LoRAs mit Civitai-Herkunft sind aktuell.</div>')
      + `<div class="hint" style="margin-top:6px">Zuletzt geprüft: ${last} · automatisch einmal täglich. Die alte Version bleibt erhalten.</div>`;
    $$('[data-u]', el).forEach(b => b.onclick = () => { b.disabled = true; this.updateLora(s.updates.find(l => l.name === b.dataset.u)); });
    DL.paint();
  },
  async updateLora(l) {
    if (!l || this.updPending.has(l.name)) return;  // Doppelklick / „Alle aktualisieren“ während es schon startet
    this.updPending.add(l.name);
    try {
      const r = await post('/api/loras/update', { name: l.name });
      DL.track({ id: r.id, name: r.file, kind: 'lora', status: 'startet', done: 0, total: 0, speed: 0 });
      toast(`Update wird geladen: ${l.title} ${l.update.versionName}`);
      this.renderLoras(false); DL.poll();
      DL.watch(r.id, d => {
        if (d.status === 'fertig') { toast(`Update installiert: ${l.title} ${l.update.versionName}`, 'ok'); this.renderLoras(); }
        if (d.status === 'fehler') toast(d.error, 'err');
      });
    } catch (e) { toast(e.message, 'err'); this.renderLoras(false); }
    finally { this.updPending.delete(l.name); }
  },
  async checkpoint() { this.famDone = 0; const r = await Promise.all([this.family('wai'), this.family('noobai')]); this.famDone = 2; this.nav(); return r; },
  async family(fam) {
    const el = $(fam === 'wai' ? '#upd-ckpt' : '#upd-noob');
    const BR_NAME = { eps: 'Epsilon', vpred: 'V-Pred', main: '' };
    try {
      const r = await api('/api/updates/checkpoint?family=' + fam);
      this.flags[fam === 'wai' ? 'ckpt' : 'noob'] = !!r.update_available; this.badge();
      const newest = new Set(Object.values(r.branches || {}));
      const upd = r.versions.filter(v => (r.updates || []).includes(v.id));
      const anyInst = r.versions.some(v => v.installed);
      let head;
      if (upd.length) head = upd.map(v => `<div class="card" style="border-color:var(--accent2);margin-bottom:8px">🎉 Neue Version <b>${esc(v.name)}</b> verfügbar!</div>`).join('');
      else if (anyInst) head = `<div class="hint" style="margin-bottom:8px">✓ Neueste Version${fam === 'noobai' ? ' deines Zweigs' : ''} ist installiert.</div>`;
      else head = `<div class="hint" style="margin-bottom:8px">Noch keine ${fam === 'wai' ? 'WAI' : 'NoobAI'}-Version installiert.</div>`;
      if (fam === 'noobai') head += `<div class="hint" style="margin-bottom:8px"><b>Epsilon</b> = normales Modell, nimmt fast alle WAI-LoRAs. <b>V-Pred</b> = andere Rausch-Vorhersage: kräftigere Farben und echtes Schwarz, wird automatisch erkannt (Sampler Euler / Euler a, CFG 3–5).</div>`;
      // Nur das Wichtige zeigen: neueste je Zweig, installierte und Updates – ältere Versionen aufklappbar
      const key = v => newest.has(v.id) || v.installed || (r.updates || []).includes(v.id);
      const main = r.versions.filter(key), older = r.versions.filter(v => !key(v));
      const verHTML = v => `<div class="ver">
          ${v.image ? `<img src="${esc(v.image)}">` : '<img>'}
          <div><div class="t">${esc(v.name.replace(/-Version$| Version$/, ''))} ${BR_NAME[v.branch] ? `<span class="chip">${BR_NAME[v.branch]}</span>` : ''}${newest.has(v.id) ? '<span class="chip new">Neueste</span>' : ''}${v.installed ? '<span class="chip ok">Installiert</span>' : ''}${v.active ? '<span class="chip act">Aktiv</span>' : ''}</div>
          <div class="hint">${esc(v.local_name || v.file)} · ${(v.sizeKB / 1024 / 1024).toFixed(1)} GB · ${v.published ? new Date(v.published).toLocaleDateString('de-DE') : ''}</div></div>
          <div>${v.installed ? (v.active ? '' : `<button class="btn small" data-act="${esc(v.local_name)}">Aktivieren</button>`)
            : `<button class="btn small ${(r.updates || []).includes(v.id) ? 'primary' : ''}" data-dl="${v.id}">Herunterladen</button>`}</div></div>`;
      el.innerHTML = head + main.map(verHTML).join('')
        + (older.length ? `<details class="older"><summary>Ältere Versionen (${older.length})</summary>${older.map(verHTML).join('')}</details>` : '');
      $$('[data-dl]', el).forEach(b => b.onclick = async () => {
        const v = r.versions.find(x => x.id === +b.dataset.dl);
        if (!await ask(`${v.name} herunterladen (${(v.sizeKB / 1024 / 1024).toFixed(1)} GB)?`, { ok: 'Herunterladen' })) return;
        b.disabled = true;  // vor dem Abschicken sperren – kein zweiter Download per Doppelklick
        try {
          const d = await post('/api/updates/checkpoint/download', { versionId: v.id, family: fam });
          toast(`Checkpoint-Download gestartet (~${(v.sizeKB / 1024 / 1024).toFixed(1)} GB)`);
          DL.watch(d.id, s => {
            if (s.status === 'fertig') {
              toast('Checkpoint heruntergeladen', 'ok');
              (r.current ? ask(`${v.name} jetzt als aktives Modell verwenden?`, { ok: 'Verwenden' }) : Promise.resolve(true)).then(use => {
                if (!use) return this.refresh();
                post('/api/checkpoints/select', { name: v.file }).then(() => { this.refresh(); MODELS.refresh().then(() => MODELS.changed()); });
              });
            }
            if (s.status === 'fehler') toast(s.error, 'err');
          });
        } catch (e) { b.disabled = false; toast(e.message, 'err'); }
      });
      $$('[data-act]', el).forEach(b => b.onclick = async () => {
        try { await post('/api/checkpoints/select', { name: b.dataset.act }); } catch (e) { return toast(e.message, 'err'); }
        toast('Aktiviert – wird beim nächsten Generieren geladen', 'ok');
        this.refresh(); MODELS.refresh().then(() => MODELS.changed());
      });
      return r;
    } catch (e) { el.innerHTML = `<span class="hint">Konnte Civitai nicht abfragen: ${esc(e.message)}</span>`; }
  },
  async local() {
    const list = await api('/api/checkpoints');
    const el = $('#upd-local');
    el.innerHTML = list.length ? list.map(c => `<div class="row"><span style="flex:1" title="${esc(c.path)}">${esc(c.name)} <span class="hint">${c.size_gb} GB</span>
        ${c.external ? '<span class="chip">eingebunden</span>' : ''}${c.arch !== 'SDXL' ? `<span class="chip">${esc(c.arch)}</span>` : ''}${c.family === 'wai' ? '<span class="chip">WAI</span>' : c.family === 'noobai' ? `<span class="chip">NoobAI${c.vpred ? ' V-Pred' : ''}</span>` : ''}${c.active ? '<span class="chip act">Aktiv</span>' : ''}</span>
      ${c.active ? '' : `<button class="btn small" data-a="${esc(c.name)}">Aktivieren</button>`}${c.active || c.external ? '' : `<button class="btn small danger" data-d="${esc(c.name)}">Löschen</button>`}</div>`).join('')
      : '<span class="hint">Noch kein Checkpoint vorhanden – lade oben die neueste WAI-Version herunter oder binde unter <b>Einstellungen</b> einen vorhandenen Modell-Ordner (z. B. ComfyUI) ein.</span>';
    $$('[data-a]', el).forEach(b => b.onclick = async () => { await post('/api/checkpoints/select', { name: b.dataset.a }); this.refresh(); MODELS.refresh().then(() => MODELS.changed()); });
    $$('[data-d]', el).forEach(b => b.onclick = async () => {
      if (!await ask(`${b.dataset.d} löschen?`, { ok: 'Löschen', danger: true })) return;
      try { await del('/api/checkpoints/' + encodeURIComponent(b.dataset.d)); this.refresh(); } catch (e) { toast(e.message, 'err'); }
    });
    return list;
  },
  async app() {
    const el = $('#upd-app');
    el.innerHTML = '<span class="hint">Prüfe …</span>';
    let r; try { r = await api('/api/updates/app'); } catch (e) { el.innerHTML = `<div class="hint">${esc(e.message)}</div>`; return; }
    this.appInfo = r;
    const src = r.repo ? `<div class="hint">Quelle: <a href="https://github.com/${esc(r.repo)}" target="_blank">github.com/${esc(r.repo)}</a></div>` : '';
    let state;
    if (!r.repo && !r.url) state = '<div class="hint">Keine Update-Quelle eingetragen (Einstellungen → GitHub-Repository).</div>';
    else if (r.error) state = `<div class="hint">Prüfung fehlgeschlagen: ${esc(r.error)}</div>`;
    else if (r.update_available) state = `<div class="chip new">Update ${esc(r.latest)} verfügbar${r.published ? ' · ' + esc(r.published) : ''}</div>
        ${r.notes ? `<details class="upd-notes" open><summary>Neu in ${esc(r.latest)}</summary><pre>${esc(r.notes)}</pre></details>` : ''}
        ${r.repo ? '<button class="btn primary" id="upd-app-go">⬇ Update installieren</button>' : ''}`;
    else state = `<div class="row" style="margin-top:6px"><span class="chip ok">✓ Aktuell</span>${r.latest ? `<span class="hint">neueste Version: ${esc(r.latest)}</span>` : ''}</div>`;
    el.innerHTML = `<div>Installierte Version: <b>${esc(r.current)}</b></div>${src}${state}
      <button class="btn small" id="upd-app-check" style="margin-top:8px">Erneut prüfen</button>
      <pre class="upd-log hidden" id="upd-app-log"></pre>`;
    $('#upd-app-check').onclick = () => this.app();
    if ($('#upd-app-go')) $('#upd-app-go').onclick = () => this.appInstall(r);
    this.flags.app = !!r.update_available; this.badge();
  },
  async appInstall(r) {
    if (!await ask(`WAI Studio auf Version ${r.latest} aktualisieren?\n\nDeine Einstellungen, Modelle, LoRAs und Bilder bleiben erhalten; der alte Stand wird unter backup/ gesichert.`, { title: 'Programm-Update', ok: 'Aktualisieren' })) return;
    try { await post('/api/updates/app/install', {}); } catch (e) { return toast(e.message, 'err'); }
    $('#upd-app-go').disabled = true;
    const log = $('#upd-app-log'); log.classList.remove('hidden');
    for (;;) {
      await sleep(800);
      const s = await api('/api/updates/app/state');
      log.textContent = s.log.join('\n');
      if (s.done) {
        if (s.error) { toast('Update fehlgeschlagen: ' + s.error, 'err'); $('#upd-app-go').disabled = false; return; }
        log.insertAdjacentHTML('afterend', '<button class="btn primary" id="upd-restart">⟳ Jetzt neu starten</button>');
        $('#upd-restart').onclick = async () => {
          if (!await restartServer()) return;
          document.body.innerHTML = '<div style="padding:40px;font:16px sans-serif;color:#ccc">WAI Studio startet neu … diese Seite lädt gleich von selbst.</div>';
          for (let i = 0; i < 60; i++) { await sleep(1000); try { await fetch('/api/updates/app'); location.reload(); return; } catch { /* noch nicht da */ } }
        };
        toast('Update installiert – bitte neu starten', 'ok');
        return;
      }
    }
  },
  async packages() {
    const el = $('#upd-packages');
    el.innerHTML = '<span class="hint">Prüfe …</span>';
    const list = await api('/api/updates/packages');
    el.innerHTML = `<table class="pk"><tr><th>Paket</th><th>Installiert</th><th>Neueste</th><th></th></tr>
      ${list.map(p => `<tr><td>${esc(p.name)}</td><td>${esc(p.installed || '–')}</td><td>${esc(p.latest || '?')}</td>
        <td>${p.outdated ? (p.auto ? `<button class="btn small" data-p="${esc(p.name)}">Aktualisieren</button>` : '<span class="hint">manuell (CUDA)</span>') : (p.installed ? '<span class="chip ok">aktuell</span>' : '')}</td></tr>`).join('')}</table>`;
    $$('[data-p]', el).forEach(b => b.onclick = async () => {
      try { await post('/api/updates/pip', { package: b.dataset.p }); this.pipLog(); } catch (e) { toast(e.message, 'err'); }
    });
  },
  async pipLog() {
    const log = $('#upd-pip-log'); log.classList.remove('hidden');
    let s;
    for (;;) {
      s = await api('/api/updates/pip');
      log.textContent = s.log; log.scrollTop = log.scrollHeight;
      if (!s.running) break;
      await sleep(1000);
    }
    $('#upd-py-fix') && ($('#upd-py-fix').disabled = false);
    if (s.log.includes('✔') && !$('#upd-pip-restart')) {  // erfolgreich → Neustart anbieten
      log.insertAdjacentHTML('afterend', '<button class="btn primary" id="upd-pip-restart">⟳ Jetzt neu starten</button>');
      $('#upd-pip-restart').onclick = () => this.restart();
    }
    this.python();
  },
  async restart() {
    if (!await restartServer()) return;
    document.body.innerHTML = '<div style="padding:40px;font:16px sans-serif;color:#ccc">WAI Studio startet neu … diese Seite lädt gleich von selbst.</div>';
    for (let i = 0; i < 60; i++) { await sleep(1000); try { await fetch('/api/updates/app'); location.reload(); return; } catch { /* noch nicht da */ } }
  },
};

// ============================================================ Einstellungen
const SET = {
  async init() {
    $('#set-login').onclick = () => this.login();
    $('#set-logout').onclick = async () => { await post('/api/civitai/logout'); toast('Abgemeldet'); this.load(); };
    // Unternavigation: Bereich merken
    const show = k => {
      if (!$(`#tab-settings .set-page[data-s="${k}"]`)) k = 'account';
      $$('#set-nav button').forEach(b => b.classList.toggle('active', b.dataset.s === k));
      $$('#tab-settings .set-page').forEach(p => p.classList.toggle('active', p.dataset.s === k));
      localStorage.setItem('wai-set-page', k);
    };
    $$('#set-nav button').forEach(b => b.onclick = () => show(b.dataset.s));
    show(localStorage.getItem('wai-set-page') || 'account');
    // Alles speichert automatisch: Schalter sofort, Textfelder kurz nach dem Tippen bzw. beim Verlassen
    ['set-nsfw', 'set-blur', 'set-noobai', 'set-lowvram'].forEach(i => $('#' + i).onchange = () => { this.dim(); this.save(true); });
    ['set-pos', 'set-neg'].forEach(i => {
      $('#' + i).oninput = () => { clearTimeout(this._st); this._st = setTimeout(() => this.save(true), 700); };
      $('#' + i).onchange = () => { clearTimeout(this._st); this.save(true); };
    });
    ['set-repo', 'set-appurl'].forEach(i => $('#' + i).onchange = () => this.save(true));
    $('#set-macsave').onchange = async () => {
      const v = $('#set-macsave').value;
      try { CONFIG = await post('/api/config', { mac_save: v === 'on' ? true : v === 'off' ? false : null }); }
      catch (e) { return toast('Nicht gespeichert: ' + e.message, 'err'); }
      toast('Mac-Sparmodus: ' + $('#set-macsave').selectedOptions[0].textContent + ' – gilt ab dem nächsten Bild', 'ok'); this.flash();
    };
    $('#set-vae').onchange = async () => {
      const v = $('#set-vae').value;
      try { CONFIG = await post('/api/config', { vae: v, vae_fp16_fix: v === 'fp16fix' }); }
      catch (e) { toast(e.message, 'err'); return this.vaes(); }  // Auswahl auf den gespeicherten Stand zurück
      toast(`VAE: ${$('#set-vae').selectedOptions[0].textContent} – gilt ab dem nächsten Bild`, 'ok'); this.flash();
      this.vaes();
    };
    // Schließen → neben die Uhr (app/tray.py)
    $('#set-tray').onchange = async e => {
      try { await post('/api/config', { close_to_tray: e.target.checked }); this.flash(); } catch (x) { toast('Nicht gespeichert: ' + x.message, 'err'); this.tray(); }
    };
    // Fehlersuche: Konsole sofort ein-/ausblenden (gespeichert für den nächsten Start)
    $('#set-console').onchange = async e => {
      CONFIG = await post('/api/config', { show_console: e.target.checked });
      toast(e.target.checked ? 'Konsole eingeblendet' : 'Konsole ausgeblendet', 'ok'); this.flash();
    };
    this.notify();
    this.mobile();
    $('#set-openlog').onclick = () => post('/api/console/openlog', {}).catch(e => toast(e.message, 'err'));
    api('/api/console').then(c => { $('#set-console').checked = c.visible; if (c.log) $('#set-logpath').textContent = c.log; }).catch(() => {});
    $('#set-base').oninput = () => $('#key-link').href = $('#set-base').value.replace(/\/$/, '') + '/user/account';
    $('#fold-add').onclick = () => this.addFolder($('#fold-path').value, $('#fold-kind').value);
    $('#fold-detect').onclick = () => this.detect();
    await this.load();
    this.folders();
  },
  /* Frage beim ersten Schließen des App-Fensters, aufgerufen von app/tray.py. true = die Frage steht da.
     <dialog> liegt über allem (auch über Vollbild) und hält den Tastatur-Fokus. */
  askClose() {
    if ($('#close-ask')) return true;
    const d = document.createElement('dialog');
    d.id = 'close-ask'; d.setAttribute('aria-labelledby', 'close-t');
    d.innerHTML = `<div><img src="icon.png" alt=""><h3 id="close-t">WAI Studio schließen?</h3>
      <button class="close-opt" data-k="1"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 7.5v5.5M9.5 10.8 12 13.3l2.5-2.5"/></svg>
        <span><b>Im Hintergrund weiterlaufen</b><small>Das Symbol bleibt unten rechts neben der Uhr, manchmal hinter dem Pfeil ^. Bilder, Downloads und der Handy-Zugang laufen weiter.</small></span></button>
      <button class="close-opt" data-k="0"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v9M6.3 6.8a8 8 0 1 0 11.4 0"/></svg>
        <span><b>Beenden</b><small>WAI Studio wird ganz geschlossen.</small></span></button>
      <div class="close-foot"><span class="hint">Wird nur einmal gefragt. Ändern: Einstellungen → Aussehen.</span><button class="btn" data-x autofocus>Abbrechen</button></div></div>`;
    d.onclose = () => d.remove();  // auch Esc
    d.onkeydown = e => { if (e.key !== 'Escape') e.stopPropagation(); };  // keine Tastenkürzel der Seite dahinter
    d.onclick = async e => {
      if (e.target === d || e.target.closest('[data-x]')) return d.close();  // daneben oder Abbrechen: offen bleiben
      const b = e.target.closest('[data-k]');
      if (!b) return;
      d.close();
      try { await window.pywebview.api.close_answer(b.dataset.k === '1'); this.tray(); } catch (x) { toast('Schließen: ' + (x.message || x), 'err'); }
    };
    document.body.appendChild(d);
    d.showModal();
    return true;
  },
  tray(c) {
    if (!c) return api('/api/config').then(x => this.tray(x)).catch(() => {});
    $('#set-win').hidden = c.platform !== 'win';
    $('#set-tray').checked = c.close_to_tray === true;
    $('#set-tray-late').hidden = c.tray;
  },
  async load() {
    CONFIG = await api('/api/config');
    this.tray(CONFIG);
    $('#set-base').value = CONFIG.civitai_base_url; $('#set-base').oninput();
    $('#set-nsfw').checked = CONFIG.show_nsfw; $('#set-blur').checked = CONFIG.blur_nsfw;
    $('#set-noobai').checked = CONFIG.include_noobai; $('#set-lowvram').checked = CONFIG.low_vram;
    // Mac: „Wenig VRAM“ (nur NVIDIA) aus, dafür der Mac-Sparmodus
    const mac = CONFIG.platform === 'mac';
    $('#set-macsave-row').hidden = !mac; $('#set-lowvram-row').hidden = mac;
    $('#set-macsave').value = CONFIG.mac_save === true ? 'on' : CONFIG.mac_save === false ? 'off' : 'auto';
    this.dim();
    this.vaes();
    $('#set-pos').value = CONFIG.default_positive; $('#set-neg').value = CONFIG.default_negative;
    $('#set-appurl').value = CONFIG.app_update_url || '';
    $('#set-repo').value = CONFIG.github_repo || '';
    $('#login-state').innerHTML = CONFIG.has_api_key
      ? `<div class="chip ok" style="display:inline-block;margin-bottom:8px">✓ Angemeldet als ${esc(CONFIG.civitai_username)}</div>`
      : '<div class="chip" style="display:inline-block;margin-bottom:8px">Nicht angemeldet</div>';
    // Der Key wird aus Sicherheitsgründen nicht angezeigt – das leere Feld soll nicht wie „kein Key“ aussehen
    $('#set-key').placeholder = CONFIG.has_api_key ? '✓ Key gespeichert – nur zum Ändern neu eingeben' : 'Civitai API-Key';
    $('#set-login').textContent = CONFIG.has_api_key ? 'Key ändern' : 'Anmelden';
  },
  /* Benachrichtigungen: Feld ntf-<Name> ↔ Einstellung <Name> (app/notify.py) */
  async notify() {
    const els = $$('[id^="ntf-"]').filter(e => e.matches('input, select'));
    const draw = s => {
      els.forEach(e => {
        const k = e.id.slice(4);
        if (e.type === 'checkbox') { e.checked = s[k]; return; }
        // von Hand in config.json eingetragene Dauer auch anzeigen
        if (k === 'min_seconds' && ![...e.options].some(o => +o.value === s[k])) e.add(new Option(s[k] + ' Sekunden', s[k]));
        e.value = s[k];
      });
      $('#ntf-vol-n').textContent = s.volume + ' %';
      $('#ntf-vol-row').hidden = s.sound === 'off';
      $$('.ntf-opt').forEach(c => c.classList.toggle('dim', !s.on));
    };
    const load = () => api('/api/notify').then(draw).catch(e => toast(e.message, 'err'));
    els.forEach(e => e.onchange = async () => {
      const v = e.type === 'checkbox' ? e.checked : e.id === 'ntf-sound' ? e.value : +e.value;
      try { draw(await post('/api/notify', { [e.id.slice(4)]: v })); this.flash(); }
      catch (x) { toast('Nicht gespeichert: ' + x.message, 'err'); load(); }
    });
    $('#ntf-volume').oninput = e => { $('#ntf-vol-n').textContent = e.target.value + ' %'; };
    $('#ntf-test').onclick = () => post('/api/notify/test').catch(e => toast(e.message, 'err'));
    await load();
  },
  /* Handy-Zugang (app/mobile.py) */
  async mobile() {
    const draw = m => {
      $('#mob-on').checked = m.on; $('#mob-lan').checked = m.lan; $('#mob-https').checked = m.https;
      $$('.mob-allow').forEach(e => { e.checked = m.allow[e.value]; });
      const wait = m.https && m.running && m.tailscale === 'ok' && !m.https_url && !m.https_error, hs = $('#mob-https-state');
      hs.textContent = !m.https || !m.on ? '' : m.https_error || (m.https_url ? '✓ Eingerichtet. Am Handy unter „Mehr“ einschalten.' : wait ? 'Wird eingerichtet, das dauert beim ersten Mal bis zu einer Minute …' : 'Wartet auf Tailscale.');
      hs.style.color = m.https_error ? 'var(--err)' : m.https_url ? 'var(--ok)' : '';
      clearTimeout(this._mt);
      if (wait) this._mt = setTimeout(load, 2000);
      $('#mob-state').textContent = m.error ? m.error : !m.on ? (m.has_password ? 'Ausgeschaltet.' : 'Zuerst unten ein Passwort festlegen.')
        : m.running ? 'Läuft.' : 'Startet nicht – Details in der Log-Datei.';
      $('#mob-state').style.color = m.error ? 'var(--err)' : '';
      $('#mob-pw-hint').textContent = `Fragt das Handy einmal ab. Mindestens ${m.min_password} Zeichen.` + (m.has_password ? ' Ein neues Passwort meldet alle Geräte ab.' : '');
      $('#mob-pw').placeholder = m.has_password ? '✓ Passwort gespeichert – nur zum Ändern neu eingeben' : 'Passwort festlegen';
      $('#mob-dev').textContent = m.devices === 1 ? '1 Gerät' : `${m.devices} Geräte`;
      const code = (k, url, title) => `<div class="mob-link"><button class="mob-qr" title="Anklicken zum Vergrößern"><img src="/api/mobile/qr/${k}?u=${encodeURIComponent(url)}" alt="QR-Code"></button><div><b>${title}</b><code>${esc(url)}</code></div></div>`;
      const ts = m.tailscale === 'ok' ? '' : m.tailscale === 'missing'
        ? '<p>Für unterwegs braucht es <b>Tailscale</b> (kostenlos): auf diesem PC und am Handy installieren und mit demselben Konto anmelden. <a href="https://tailscale.com/download" target="_blank" rel="noopener">tailscale.com/download</a></p>'
        : '<p><b>Tailscale ist nicht verbunden.</b> Am PC das Tailscale-Symbol unten rechts anklicken und verbinden.</p>';
      $('#mob-links').hidden = !m.on || !m.running;
      $('#mob-links').innerHTML = `<h3>Aufs Handy bringen</h3>${ts}
        ${m.https_url ? code('https', m.https_url, 'Überall (mit Tailscale)') : m.ts_url && !wait ? code('ts', m.ts_url, 'Überall (mit Tailscale)') : ''}
        ${m.https_url ? '<p class="hint">Schon eine App von vorher auf dem Handy? Dann die alte löschen und über diesen Code neu hinzufügen. Nur die neue kann Meldungen empfangen.</p>' : ''}${m.lan_url ? code('lan', m.lan_url, 'Nur zu Hause im WLAN') : ''}
        ${m.ts_url || m.lan_url ? `<ol class="mob-steps">${m.ts_url ? '<li>Am Handy die App „Tailscale“ öffnen und verbinden.</li>' : ''}
          <li>Mit der Kamera den QR-Code scannen und die Seite öffnen.</li>
          <li>Die Seite zeigt dir dort, wie du sie als App hinzufügst (iPhone: Teilen, dann „Zum Home-Bildschirm“${m.https_url ? ', Android: Knopf „App installieren“' : ''}).</li>
          <li>WAI Studio über das neue Symbol öffnen und mit dem Passwort anmelden.</li></ol>` : ''}`;
    };
    const send = async (path, body) => {
      try { draw(await post(path, body)); this.flash(); return true; }
      catch (e) { toast(e.message, 'err'); await load(); return false; }
    };
    const load = () => api('/api/mobile').then(draw).catch(e => { $('#mob-state').textContent = e.message; });
    $('#mob-on').onchange = e => send('/api/mobile', { on: e.target.checked });
    $('#mob-https').onchange = e => send('/api/mobile', { https: e.target.checked });
    $('#mob-lan').onchange = e => send('/api/mobile', { lan: e.target.checked });
    $$('.mob-allow').forEach(b => { b.onchange = () => send('/api/mobile', { allow: { [b.value]: b.checked } }); });
    $('#mob-pw-save').onclick = async () => {
      if (await send('/api/mobile', { password: $('#mob-pw').value })) { $('#mob-pw').value = ''; toast('Passwort gespeichert', 'ok'); }
    };
    $('#mob-pw').onkeydown = e => { if (e.key === 'Enter') $('#mob-pw-save').click(); };
    $('#mob-out').onclick = () => send('/api/mobile/logout_all');
    $('#mob-links').onclick = e => {  // QR-Code groß zeigen, ein weiterer Klick schließt ihn
      const q = e.target.closest('.mob-qr');
      if (q) $('img', modal(`<div class="qr-big"><img src="${esc($('img', q).src)}" alt="QR-Code"><code>${esc($('code', q.parentNode).textContent)}</code></div>`)).onclick = closeModal;
    };
    $('#set-nav [data-s="mobile"]').addEventListener('click', load);  // Zustand auffrischen (Tailscale an/aus, neue Geräte)
    await load();
  },
  async folders() {
    const f = await api('/api/folders');
    const row = (p, kind) => `<div class="folder"><span class="chip">${kind}</span><code title="${esc(p)}">${esc(p)}</code><button class="btn small" data-rm="${esc(p)}">Entfernen</button></div>`;
    $('#fold-list').innerHTML = `<h4 style="margin:12px 0 4px">Eingebunden</h4>
      <div class="folder"><span class="chip act">eigen</span><code>${esc(f.own.checkpoints)}</code></div>
      <div class="folder"><span class="chip act">eigen</span><code>${esc(f.own.loras)}</code></div>
      ${f.checkpoints.map(p => row(p, 'Checkpoints')).join('')}${f.loras.map(p => row(p, 'LoRAs')).join('')}`;
    $$('[data-rm]', $('#fold-list')).forEach(b => b.onclick = async () => {
      await post('/api/folders/remove', { path: b.dataset.rm }); this.folders(); MODELS.refresh();
    });
  },
  async addFolder(path, kind = 'auto') {
    if (!path.trim()) return toast('Bitte einen Ordnerpfad eingeben.', 'err');
    try {
      const r = await post('/api/folders/add', { path, kind });
      toast(r.added.length ? 'Eingebunden: ' + r.added.join(', ') : 'Ordner war bereits eingebunden.', 'ok');
      $('#fold-path').value = '';
      this.folders(); MODELS.refresh(); UPD.refresh(); BR.loaded = false;
    } catch (e) { toast(e.message, 'err'); }
  },
  async detect() {
    const el = $('#fold-detected');
    el.innerHTML = '<div class="hint">Durchsuche Laufwerke … (kann etwas dauern)</div>';
    try {
      const hits = await post('/api/folders/detect');
      const f = await api('/api/folders');
      const have = new Set([...f.checkpoints, ...f.loras]);
      el.innerHTML = hits.length ? '<h4 style="margin:12px 0 4px">Gefunden</h4>' + hits.map(h => `<div class="folder"><code title="${esc(h.models)}">${esc(h.models)}</code>
          ${(h.checkpoints && !have.has(h.checkpoints)) || (h.loras && !have.has(h.loras)) ? `<button class="btn small primary" data-add="${esc(h.models)}">Einbinden</button>` : '<span class="chip ok">eingebunden</span>'}</div>`).join('')
        : '<div class="hint">Keine ComfyUI-/Forge-/A1111-Installation gefunden. Pfad bitte manuell eingeben.</div>';
      $$('[data-add]', el).forEach(b => b.onclick = async () => { await this.addFolder(b.dataset.add); this.detect(); });
    } catch (e) { el.innerHTML = ''; toast(e.message, 'err'); }
  },
  /* VAE-Auswahl: fp16-fix, im Modell enthalten oder Dateien aus models/vae (bzw. ComfyUI/models/vae). */
  async vaes() {
    let r; try { r = await api('/api/vaes'); } catch { return; }
    const sel = $('#set-vae');
    sel.innerHTML = `<option value="fp16fix">SDXL fp16-fix – schnell (Standard)</option>
      <option value="builtin">Im Modell enthalten</option>`
      + r.items.map(v => `<option value="${esc(v.name)}">${esc(v.name.replace(/\.safetensors$/, ''))}${v.external ? ' ↗' : ''}${v.sd15 ? ' (SD 1.5? passt evtl. nicht)' : ''}</option>`).join('');
    sel.value = r.current;
    if (sel.value !== r.current) sel.value = 'fp16fix';  // gewählte Datei gibt es nicht mehr
    $('#set-vae-hint').innerHTML = (r.items.length ? '' : `Eigene VAE-Dateien (.safetensors) in <code>${esc(r.dir)}</code> legen – sie erscheinen dann hier. `)
      + 'Datei-VAEs dekodieren in voller Genauigkeit (etwas langsamer, keine schwarzen Bilder).'
      + (r.active ? ` · Gerade geladen: <b>${esc(r.active)}</b>` : '');
  },
  async login() {
    try {
      const me = await post('/api/civitai/login', { api_key: $('#set-key').value, base_url: $('#set-base').value });
      $('#set-key').value = '';
      toast('Angemeldet als ' + me.username, 'ok');
      this.load(); STATUS.poll();
    } catch (e) { toast(e.message, 'err'); }
  },
  async save(quiet) {
    try {
      CONFIG = await post('/api/config', {
        show_nsfw: $('#set-nsfw').checked, blur_nsfw: $('#set-blur').checked, include_noobai: $('#set-noobai').checked,
        low_vram: $('#set-lowvram').checked,
        default_positive: $('#set-pos').value, default_negative: $('#set-neg').value,
      });
      // Update-Quelle hat einen eigenen, geprüften Endpunkt
      const repo = $('#set-repo').value.trim(), url = $('#set-appurl').value.trim();
      if (repo !== (CONFIG.github_repo || '') || url !== (CONFIG.app_update_url || ''))
        CONFIG = { ...CONFIG, ...(await post('/api/config/update-source', { github_repo: repo, app_update_url: url })) };
    } catch (e) { return toast('Nicht gespeichert: ' + e.message, 'err'); }
    OPTIONS.default_positive = CONFIG.default_positive; OPTIONS.default_negative = CONFIG.default_negative;
    BR.loaded = false; BR.nsfwSeg();
    if (!quiet) toast('Gespeichert', 'ok');
    this.flash();
  },
  /* kurzes „✓ Gespeichert“ in der Seitenleiste */
  flash() {
    const el = $('#set-saved'); if (!el) return;
    el.classList.add('on'); clearTimeout(this._ft); this._ft = setTimeout(() => el.classList.remove('on'), 1600);
  },
  /* „unscharf“ ist nur bei eingeschalteten 18+-Inhalten von Bedeutung */
  dim() { $('#set-blur-row')?.classList.toggle('off', !$('#set-nsfw').checked); },
};

// ============================================================ Modell-Auswahl (oben)
const MODELS = {
  async refresh() {
    const list = await api('/api/checkpoints').catch(() => []);
    const sel = $('#ckpt-select');
    const usable = list.filter(c => c.arch === 'SDXL' || c.arch === 'unbekannt');
    const active = usable.find(c => c.active);
    this.fam = active?.family || null; this.vpred = !!active?.vpred;
    this.current = active ? active.name.split('/').pop().replace('.safetensors', '') : '';
    const famTag = c => c.family === 'noobai' ? (c.vpred ? ' · NoobAI V-Pred' : ' · NoobAI') : c.family === 'wai' ? ' · WAI' : '';
    sel.innerHTML = (active ? '' : '<option value="">Automatisch (neuestes WAI)</option>')
      + usable.map(c => `<option value="${esc(c.name)}" ${c.active ? 'selected' : ''}>${esc(c.name.split('/').pop().replace('.safetensors', ''))}${famTag(c)}${c.external ? ' ↗' : ''}</option>`).join('');
    sel.onchange = async () => {
      if (!sel.value) return;
      try { await post('/api/checkpoints/select', { name: sel.value }); }
      catch (e) { toast(e.message, 'err'); return this.refresh(); }  // Auswahl zurück auf das aktive Modell
      toast('Modell gewechselt – wird beim nächsten Generieren geladen', 'ok');
      UPD.local(); await this.refresh(); this.changed();
    };
    return usable;
  },
  changed() {  // Kompatibilitäts-Badges neu zeichnen
    Object.keys(GEN).forEach(id => { if ($('#' + id + '-loras')) renderLoraChips(id); });
    if (BR.src === 'local') BR.local();
  },
};

// ============================================================ Status
const STATUS = {
  eng: null,
  /* Rechtsklick auf die Modell-Anzeige oben: Modell laden bzw. entladen */
  modelMenu(ev) {
    const e = this.eng || {}, name = MODELS.current || 'Modell';
    const loadedName = e.loaded ? String(e.checkpoint || '').split(/[\\/]/).pop().replace('.safetensors', '') : '';
    const busy = e.state && e.state !== 'bereit';
    CtxMenu.open(ev.clientX, ev.clientY, [
      { label: e.loaded && loadedName === MODELS.current ? `✓ ${esc(name)} ist geladen` : `⬆ ${esc(name)} laden`,
        off: e.loaded && loadedName === MODELS.current, act: () => this.loadModel() },
      { label: '⬇ Entladen (Grafikspeicher freigeben)', off: !e.loaded, act: () => this.unloadModel() },
      ...(busy ? [{ label: `<span class="hint">Läuft gerade: ${esc(e.state)} – wird danach ausgeführt</span>`, off: true, act: () => {} }] : []),
    ]);
  },
  async loadModel() {
    let jobId;
    try { jobId = (await post('/api/model/load', {})).job_id; } catch (e) { return toast(e.message, 'err'); }
    toast('Modell wird geladen …');
    const j = await pollJob(jobId);
    if (j.status === 'fehler') toast(j.error, 'err'); else if (j.status === 'fertig') toast('Modell geladen', 'ok');
    this.poll();
  },
  async unloadModel() {
    try { await post('/api/model/unload', {}); } catch (e) { return toast(e.message, 'err'); }
    toast('Modell wird entladen – Grafikspeicher wird frei');
    setTimeout(() => this.poll(), 1200);
  },
  async poll() {
    try {
      const s = await api('/api/status');
      const e = this.eng = s.engine;
      // Ein Element statt Auswahl + Chip: Punkt zeigt, ob das gewählte Modell geladen ist
      const m = $('#st-model'), box = $('#model-box');
      const loadedName = e.loaded ? e.checkpoint.split(/[\\/]/).pop().replace('.safetensors', '') : '';
      const same = e.loaded && (!MODELS.current || loadedName === MODELS.current);
      const st = e.state !== 'bereit' ? 'busy' : same ? 'ok' : '';
      m.textContent = e.state !== 'bereit' ? '⏳ ' + e.state : same ? '● geladen' : e.loaded ? '○ wird beim Generieren gewechselt' : '○ nicht geladen';
      m.title = e.loaded ? `Im Grafikspeicher: ${loadedName}` : 'Wird beim ersten Generieren geladen (~30–60 s)';
      box.className = 'model-box ' + st;
      $('#st-gpu').textContent = e.gpu ? `${e.gpu.name.replace('NVIDIA GeForce ', '')} · ${e.gpu.vram_used_gb}/${e.gpu.vram_total_gb} GB` : 'GPU: ' + (e.device || '–');
      $('#st-gpu').title = e.gpu?.shared ? 'Apple-Chip: Grafik und Programm teilen sich den Arbeitsspeicher (Wert = vom Modell belegt / höchstens nutzbar)' : '';
      const r = e.ram, rp = $('#st-ram');
      if (r) {
        rp.classList.remove('hidden');
        rp.textContent = `RAM ${r.used}/${r.total} GB${r.warn ? ' ⚠' : ''}`;
        rp.classList.toggle('warn', !!r.warn);
        rp.title = `Arbeitsspeicher: ${r.free} GB frei` + (r.commit_free != null ? ` · mit Auslagerungsdatei noch ${r.commit_free} von ${r.commit_total} GB` : '')
          + (r.warn ? '\n⚠ Knapp – große Modelle (vor allem Video) können scheitern oder alles wird langsam.' : '') + '\nKlicken: Wer belegt wie viel?';
        if (r.warn && !this.ramWarned) { this.ramWarned = true; toast('Arbeitsspeicher wird knapp – oben auf „RAM ⚠“ klicken zeigt, wer ihn belegt.', 'err'); }
        if (!r.warn) this.ramWarned = false;
      }
      $('#st-queue').textContent = 'Warteschlange: ' + e.queue;
      $('#st-queue').classList.toggle('hidden', !e.queue);
      const c = $('#st-civitai');
      c.textContent = s.civitai.logged_in ? 'Civitai: ' + s.civitai.username : 'Civitai: nicht angemeldet';
      c.className = 'pill ' + (s.civitai.logged_in ? 'ok' : '');
      $('#version').textContent = 'WAI Studio v' + s.version;
    } catch { $('#st-model').textContent = 'Server nicht erreichbar'; }
  },
  async memDialog() {
    const body = modal('<h3 style="margin-top:0">Arbeitsspeicher</h3><div class="hint">Ermittle Programme …</div>');
    let d;
    try { d = await api('/api/system/memory'); } catch (e) { body.innerHTML = `<div class="hint">${esc(e.message)}</div>`; return; }
    const r = d.ram || {}, max = Math.max(1, ...d.processes.map(p => p.gb));
    const bar = (name, gb, extra = '') => `<div class="mem-row"><span>${esc(name)}${extra}</span>
      <div class="mem-bar"><i style="width:${Math.max(2, 100 * gb / max)}%"></i></div><b>${gb.toFixed(1)} GB</b></div>`;
    body.innerHTML = `<h3 style="margin-top:0">Arbeitsspeicher</h3>
      <p>Belegt <b>${r.used} von ${r.total} GB</b> (${r.free} GB frei).${r.commit_free != null ? ` Mit Auslagerungsdatei noch <b>${r.commit_free} von ${r.commit_total} GB</b> verfügbar.` : ''}
      ${r.warn ? '<br><b style="color:var(--warn)">⚠ Knapp:</b> Große Modelle (vor allem Video: ~21 GB + 11 GB Text-Encoder) können scheitern („Auslagerungsdatei zu klein“) oder alles wird sehr langsam.' : ''}</p>
      <h4>Größte Verbraucher</h4>${d.processes.map(p => bar(p.name, p.gb, p.count > 1 ? ` <span class="hint">(${p.count}×)</span>` : '')).join('') || '<div class="hint">–</div>'}
      ${d.gpu.length ? `<h4>Auf der Grafikkarte (außer WAI)</h4>${d.gpu.map(g => bar(g.name, g.gb)).join('')}` : ''}
      <p class="hint">Platz schaffen: nicht benötigte Programme schließen (z. B. ComfyUI, Spiele, viele Browser-Tabs).${CONFIG?.platform === 'mac' ? '' : ` Dauerhaft hilft eine größere
      Auslagerungsdatei: Windows-Suche „Erweiterte Systemeinstellungen“ → Leistung → Einstellungen → Erweitert → Virtueller Arbeitsspeicher.`}</p>`;
  },
};

// ============================================================ Start
(async function boot() {
  OPTIONS = await api('/api/options');
  // Antwortet der Server schneller, als die übrigen Skripte geladen sind, gäbe es deren Teile noch nicht
  if (document.readyState === 'loading') await new Promise(r => document.addEventListener('DOMContentLoaded', r, { once: true }));
  await SET.init();
  initGenPanel('t2i', $('#t2i-controls'));
  initOutput('t2i', $('#t2i-output'), () => ({ ...collectParams('t2i'), mode: 'txt2img' }));
  I2I.init(); BR.init(); GAL.init(); UPD.init(); CHAT.init();
  window.PhotoChar && PhotoChar.init();
  window.UPS && UPS.init();
  window.TRAIN && TRAIN.init();
  window.Comic && Comic.init();
  STATUS.poll(); setInterval(() => STATUS.poll(), 3000);
  setTimeout(() => { if (!LORAS.data) LORAS.fetch().catch(() => { /* beim Öffnen neu versuchen */ }); }, 1200);
  $('#model-box').addEventListener('contextmenu', ev => { ev.preventDefault(); STATUS.modelMenu(ev); });
  $('#st-ram').onclick = () => STATUS.memDialog();
  DL.poll();
  UPD.checkLoras(false);
  setTimeout(() => UPD.checkApp(), 4000);  // Programm-Update fürs Badge, nach dem Start
  const local = await MODELS.refresh();
  UPD.local();
  const hashTab = location.hash.slice(1);
  if (hashTab && hashTab !== 'txt2img') { showTab(hashTab); if (local.length) UPD.checkpoint(); }
  else if (!local.length) {
    showTab('settings');
    toast('Willkommen! Binde deinen vorhandenen Modell-Ordner ein (z. B. ComfyUI) oder lade WAI im Update-Center herunter.', 'ok');
    SET.detect();
  } else {
    UPD.checkpoint();
  }
})();
