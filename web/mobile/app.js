/* WAI Studio – Oberfläche fürs Handy. Server dazu: app/mobile.py. Farbschema (theme.js) und Prompt-Felder (prompt.js)
   sind dieselben Dateien wie am PC. */
'use strict';

if (typeof THEME === 'undefined' || typeof PromptUI === 'undefined' || typeof Chat === 'undefined') {  // Seite schon neu, das laufende Programm noch nicht
  document.body.innerHTML = '<p class="old">WAI Studio wurde aktualisiert.<br>Bitte am PC einmal neu starten.</p>';
  throw new Error('WAI Studio am PC neu starten');
}

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = p => p.split('/').map(encodeURIComponent).join('/');  // Pfad als Adresse (# und ? in Dateinamen)

function toast(msg, err = false) {
  if ($$('#toasts .toast').some(t => t.textContent === msg)) return;
  const t = document.createElement('div');
  t.className = 'toast' + (err ? ' err' : '');
  t.textContent = msg;
  $('#toasts').append(t);
  setTimeout(() => t.remove(), err ? 6000 : 2500);
}

async function api(path, body, limit) {  // limit: Kommt so lange (ms) gar keine Antwort, gilt der PC als nicht erreichbar
  let r;
  const stop = new AbortController(), slow = setTimeout(() => Off.look(), 8000), late = limit && setTimeout(() => stop.abort(), limit);
  try {
    r = await fetch(path, body === undefined ? { signal: stop.signal } : body instanceof Blob ? { method: 'POST', body } : { method: 'POST', signal: stop.signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch { throw Object.assign(new Error('PC nicht erreichbar. Läuft WAI Studio, und ist Tailscale am Handy an?'), { offline: true }); }
  finally { clearTimeout(slow); clearTimeout(late); }
  const end = limit && setTimeout(() => stop.abort(), 3 * limit);  // auch mittendrin bleibt sie nicht ewig stecken
  const d = await r.json().catch(() => null);
  clearTimeout(end);
  if (!d && OFF.includes(r.status)) throw Object.assign(new Error('WAI Studio läuft am PC gerade nicht.'), { offline: true });
  Off.hid = false;
  if (r.ok) return d;
  if (r.status === 401 && path !== '/api/login') { document.body.className = 'out'; Chat.forget(); }
  const e = new Error((typeof d?.detail === 'string' && d.detail) || 'Fehler ' + r.status);
  e.status = r.status;
  throw e;
}
const fail = e => {
  if (e.offline) { Off.look(); if (Off.on) return; }
  if (e.status !== 401) toast(e.message, true);
  if (e.status === 403) refresh();
};
/* Nachfrage, meist vor dem Löschen → true/false */
const ask = (text, ok, kind = 'danger') => new Promise(done => {
  $('#ask-ok').className = 'btn ' + kind;
  const end = v => { $('#ask').hidden = true; done(v); };
  $('#ask-t').textContent = text; $('#ask-ok').textContent = ok; $('#ask').hidden = false;
  $('#ask-ok').onclick = () => end(true); $('#ask-no').onclick = () => end(false);
  $('#ask').onclick = e => { if (e.target.id === 'ask') end(false); };
});

// ============================================================ PC oder WAI Studio aus
/* Über HTTPS öffnet sich die App auch ohne PC: der Service-Worker (sw.js) liefert dann die Oberfläche, die beim letzten
   Besuch gespeichert wurde. Off zeigt darüber, woran es liegt, sucht weiter und macht von allein auf.
   Ist WAI Studio aus, der PC aber an, antwortet Tailscale selbst mit 502 (ohne Inhalt) – ohne Tailscale sieht beides gleich aus. */
const SHELL = ['/', '/style.css', '/chat.css', '/theme.js', '/prompt.js', '/emoji.js', '/chat.js', '/app.js', '/icon.png'], OFF = [502, 503, 504];
const CACHED = document.currentScript.src.endsWith('?off');  // diese Seite kommt aus dem Speicher
const booted = () => !/boot|out/.test(document.body.className);
const Off = {
  on: null, hid: false, looking: false, wake: null,  // hid: weggetippt – bis der PC wieder geantwortet hat
  TEXT: {
    search: ['Suche deinen PC …', ''],
    program: ['WAI Studio ist aus', 'Dein PC ist an, aber WAI Studio läuft dort gerade nicht. Falls doch: am PC unter Einstellungen → Handy den Zugang einschalten.'],
    pc: ['Dein PC antwortet nicht', 'Schau bitte kurz nach:'],
    net: ['Keine Internetverbindung', 'Dein Handy ist gerade offline.'],
  },
  /* null = erreichbar, sonst der Grund */
  async check() {
    let t;
    try {
      const r = await Promise.race([fetch('/manifest.json', { cache: 'no-store' }), new Promise((_, no) => { t = setTimeout(no, 6000); })]);
      return OFF.includes(r.status) ? 'program' : null;
    } catch { return navigator.onLine === false ? 'net' : 'pc'; }
    finally { clearTimeout(t); }
  },
  /* Mit etwas Geduld: Nach dem Aufwecken brauchen Handy und Tailscale oft ein paar Sekunden. */
  async find() {
    const t0 = Date.now();
    let why;
    while ((why = await this.check()) && why !== 'program' && Date.now() - t0 < 5000) await sleep(1000);
    return why;
  },
  draw(why) {
    const [t, p] = this.TEXT[why], vpn = location.protocol === 'https:' || location.hostname.startsWith('100.');
    $('#off-t').textContent = t; $('#off-p').textContent = p; $('#off-p').hidden = !p;
    $('#off-net').textContent = vpn ? 'Ist Tailscale am Handy an?' : 'Ist das Handy im WLAN zu Hause?';
    $('#off-net2').textContent = vpn ? 'In der Tailscale-App muss der Schalter an sein.' : 'Diese Adresse geht nur im Heimnetz.';
    $('#off-list').hidden = why !== 'pc';
    $('#off-go').hidden = why === 'search';
    $('#off-go').disabled = false; $('#off-go').textContent = 'Erneut versuchen';
    $('#off-x').hidden = !booted();
    $('#off').hidden = false;
  },
  /* Beim Öffnen der App */
  async start() {
    const t = setTimeout(() => this.draw('search'), 400), why = await this.find();
    clearTimeout(t);
    if (why) return this.run(why);
    $('#off').hidden = true;
    boot();
  },
  /* In der offenen App: antwortet der PC wirklich nicht mehr? */
  async look() {
    if (this.on || this.looking || this.hid || document.hidden || !booted() || Chat.k) return;  // im Gespräch schreibt man auch ohne PC weiter
    this.looking = true;
    const why = await this.find();
    this.looking = false;
    if (why && !document.hidden && booted() && !Chat.k) this.run(why);
  },
  /* Hinweis zeigen, bis der PC wieder da ist */
  async run(why) {
    if (this.on) return;
    const me = this.on = {};
    document.activeElement?.blur();  // Tastatur zu
    $$('#toasts .toast.err').forEach(t => t.remove());
    do {
      this.draw(why);
      await new Promise(r => { this.wake = r; if (!document.hidden) setTimeout(r, 4000); });
      why = (await Promise.all([this.check(), sleep(500)]))[0];
      if (this.on !== me) return;  // inzwischen weggetippt
    } while (why);
    this.on = null;
    $('#off').hidden = true;
    if (!booted()) return boot();
    const v = INFO.version;
    await refresh();
    if (INFO.version !== v) return location.reload();  // WAI Studio wurde inzwischen aktualisiert
    if (!S.job) drawResults();
    resume();
  },
  /* Die Oberfläche für das nächste Mal speichern – genau die Dateien, die gerade geladen wurden */
  async keep() {
    if (CACHED || !isSecureContext || !('serviceWorker' in navigator) || !window.caches) return;
    try {
      await navigator.serviceWorker.register('/sw.js');
      const all = await Promise.all(SHELL.map(async f => [f, await fetch(f, { cache: 'force-cache' })]));
      if (all.some(([, r]) => !r.ok)) return;
      const c = await caches.open('wai');
      for (const [f, r] of all) await c.put(f, r);
    } catch { /* nächstes Mal */ }
  },
};
$('#off-go').onclick = e => { e.target.disabled = true; e.target.textContent = 'Suche …'; Off.wake(); };
$('#off-x').onclick = () => { Off.on = null; Off.hid = true; $('#off').hidden = true; };
addEventListener('online', () => Off.wake?.());

// ============================================================ Gemerkter Stand (nur auf diesem Handy)
const DEF = { prompt: '', negative: null, quality: true, style: -1, sampler: 'Euler a', steps: 28, cfg: 6, seed: '', w: 832, h: 1216, batch: 1,
  hires: false, hscale: 1.5, hden: 0.4, hsteps: 15, loras: [], results: [], sel: 0, job: null, blur: true,
  split: true, fields: null, pctheme: true, nsfw: null, photo: null, pden: 0.55, meta: false };  // fields: nur bei aufgeteiltem Prompt; prompt ist immer der ganze Text. nsfw null: wie am PC
let S = { ...DEF };
try { S = { ...DEF, ...JSON.parse(localStorage.getItem('wai-m') || '{}') }; } catch { /* Standard */ }
const save = () => { try { localStorage.setItem('wai-m', JSON.stringify(S)); } catch { /* voll oder gesperrt */ } };
let INFO = { styles: [], samplers: [], negative: '', jobs: [] };

// ============================================================ Anmeldung & Start
$('#login').onsubmit = async e => {
  e.preventDefault();
  const b = $('#login .btn');
  b.disabled = true; $('#login-err').textContent = '';
  try { await api('/api/login', { password: $('#pw').value }); $('#pw').value = ''; $('#pw').blur(); await boot(); }
  catch (x) { $('#login-err').textContent = x.message; }
  b.disabled = false;
};
$('#logout').onclick = async () => {
  try { await api('/api/logout', {}); } catch (e) { return fail(e); }
  document.body.className = 'out'; Chat.forget();
};

async function boot() {
  try { INFO = await api('/api/state'); }
  catch (e) {
    if (e.status === 401) return;
    if (e.offline && !document.body.className.includes('out')) { await sleep(500); return Off.start(); }
    document.body.className = 'out';
    $('#login-err').textContent = e.message;
    return;
  }
  try {
    if (!CACHED) { localStorage.setItem('wai-m-ver', INFO.version); sessionStorage.removeItem('wai-m-re'); }
    else if (localStorage.getItem('wai-m-ver') !== INFO.version && !sessionStorage.getItem('wai-m-re')) {  // gespeicherte Seite ist älter als der PC
      sessionStorage.setItem('wai-m-re', '1');
      return location.reload();
    }
  } catch { /* Speicher gesperrt oder voll */ }
  document.body.className = S.blur ? 'blur' : '';
  $('#style').innerHTML = '<option value="-1">Keiner</option>' + INFO.styles.map((n, i) => `<option value="${i}">${esc(n)}</option>`).join('');
  $('#sampler').innerHTML = INFO.samplers.map(n => `<option>${esc(n)}</option>`).join('');
  $('#about').textContent = `WAI Studio ${INFO.version} · ${INFO.model || 'kein Modell'}`;
  Look.follow(); fill(); learn(); drawResults(); follow(); Push.init(); perms();
  PromptUI.loadChars();
}
/* Was am PC fürs Handy freigeschaltet ist (Einstellungen → Handy) */
const can = k => !!INFO.can?.[k];
function perms() {
  const loras = can('browser') || can('del_loras');
  $('#nav [data-tab=lora]').hidden = !loras;
  if (!loras && tab === 'lora') show('gen');
  if (can('browser') !== Browser.net) { Browser.net = can('browser'); Browser.source(Browser.net ? 'net' : 'own'); }
  else if (Browser.adult !== Browser.mode()) Browser.source(Browser.src);
  $('#b-src').hidden = !can('browser');
  $('#photo-box').hidden = $('#meta-row').hidden = $('#gal-share').hidden = $('#gal-alb').hidden = !INFO.feat;
  $('#gal-del').hidden = !can('del_images');
  $('#gal-sel').hidden = !INFO.feat && !can('del_images');
  if ($('#gal-sel').hidden && Gal.sel) Gal.select(false);
  if (!$('#view').hidden) View.btn();
  Chat.perms();
}
async function refresh() { try { INFO = await api('/api/state'); perms(); } catch { /* nächstes Mal */ } }

// ============================================================ Farbschema: das vom PC oder ein eigenes nur für dieses Gerät
THEME.save = () => {};
THEME.sync = () => Look.draw();
const Look = {
  follow() {
    if (S.pctheme) { try { localStorage.setItem('wai-theme', JSON.stringify(INFO.theme || {})); } catch { /* gesperrt */ } THEME.apply(); }
    this.draw();
  },
  draw() { $('#th-pc').checked = S.pctheme; $('#set-theme').hidden = S.pctheme; THEME.render(); },
};
$('#th-pc').onchange = e => { S.pctheme = e.target.checked; save(); Look.follow(); };

// ============================================================ Formular
function fill() {
  if (S.negative == null) S.negative = INFO.negative;
  if (S.style >= INFO.styles.length) S.style = -1;
  if (!INFO.samplers.includes(S.sampler)) S.sampler = INFO.samplers[0];
  ['negative', 'style', 'sampler', 'steps', 'cfg', 'seed'].forEach(k => { $('#' + k).value = S[k]; });
  $('#split').checked = S.split;
  $('#prompt').hidden = S.split; $('#p-fields').hidden = $('#sort').hidden = !S.split;
  setPrompt(S.prompt, S.fields);
  ['hscale', 'hden', 'hsteps', 'pden'].forEach(k => { $('#' + k).value = S[k]; });
  $('#hires').checked = S.hires; $('#quality').checked = S.quality; $('#blur').checked = S.blur; $('#meta').checked = S.meta;
  labels(); drawLoras();
}
function labels() {
  const de = v => String(v).replace('.', ','), snap = v => Math.round(v / 64) * 64;
  $('#steps-n').textContent = S.steps; $('#cfg-n').textContent = de(S.cfg);
  $('#hscale-n').textContent = '×' + de(S.hscale); $('#hden-n').textContent = de(S.hden); $('#hsteps-n').textContent = S.hsteps;
  $$('.hr').forEach(e => { e.classList.toggle('off', !S.hires); $('input', e).disabled = !S.hires; });
  $('#hires-state').textContent = S.hires ? `an, ×${de(S.hscale)}` : 'aus';
  $('#hires-hint').textContent = S.hires ? `Ergebnis etwa ${snap(S.w * S.hscale)} × ${snap(S.h * S.hscale)}, dauert länger.` : 'Größer und schärfer, dauert länger.';
  const p = S.photo;  // Foto als Vorlage: Format kommt vom Foto, Hires-Fix gibt es dabei nicht (wie am PC)
  $('#photo-state').textContent = p ? `an, Stärke ${de(S.pden)}` : 'aus'; $('#pden-n').textContent = de(S.pden);
  $('#photo-none').hidden = !!p; $('#photo-has').hidden = !p; if (p) $('#photo-img').src = p.th;
  $('#size').hidden = $('#hires-box').hidden = !!p; $('#size-photo').hidden = !p; $('#size-photo').textContent = p ? `Format wie das Foto: ${p.w} × ${p.h}` : '';
  $$('#size button').forEach(b => b.classList.toggle('on', +b.dataset.w === S.w && +b.dataset.h === S.h));
  $$('#batch button').forEach(b => b.classList.toggle('on', +b.dataset.v === S.batch));
}
['prompt', 'negative', 'seed', 'sampler'].forEach(k => { $('#' + k).oninput = e => { S[k] = e.target.value; save(); }; });
['steps', 'cfg', 'style', 'hscale', 'hden', 'hsteps', 'pden'].forEach(k => { $('#' + k).oninput = e => { S[k] = +e.target.value; labels(); save(); }; });
$('#hires').onchange = e => { S.hires = e.target.checked; labels(); save(); };
$('#quality').onchange = e => { S.quality = e.target.checked; save(); };
$('#split').onchange = e => { S.split = e.target.checked; S.fields = null; German.hide(); fill(); };
$('#blur').onchange = e => { S.blur = e.target.checked; document.body.classList.toggle('blur', S.blur); save(); };
$('#meta').onchange = e => { S.meta = e.target.checked; save(); };
$('#seed-x').onclick = () => { S.seed = $('#seed').value = ''; save(); };
$$('#size button').forEach(b => b.onclick = () => { S.w = +b.dataset.w; S.h = +b.dataset.h; labels(); save(); });
$$('#batch button').forEach(b => b.onclick = () => { S.batch = +b.dataset.v; labels(); save(); });
$('#clear-prompt').onclick = () => {
  const old = { prompt: S.prompt, fields: S.fields, loras: S.loras };
  if (!old.prompt && !old.loras.length) return;
  setPrompt(''); S.loras = []; drawLoras(); save();
  $('#clear-prompt').textContent = 'Rückgängig';
  const back = $('#clear-prompt').onclick;
  const reset = () => { $('#clear-prompt').textContent = 'Leeren'; $('#clear-prompt').onclick = back; clearTimeout(t); };
  const t = setTimeout(reset, 6000);
  $('#clear-prompt').onclick = () => { S.loras = old.loras; setPrompt(old.prompt, old.fields); drawLoras(); save(); reset(); };
};

// ============================================================ Foto als Vorlage (Bild → Bild)
/* Bilddatei verkleinert als JPEG: spart mobile Daten, und der Aufnahmeort bleibt am Handy */
async function shrink(file, max, how) {
  const src = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = no; r.readAsDataURL(file); });
  const im = new Image();
  await new Promise((ok, no) => { im.onload = ok; im.onerror = () => no(new Error('Dieses Bild lässt sich nicht öffnen.')); im.src = src; });
  return max.map(m => {
    const k = Math.min(1, m / Math.max(im.naturalWidth, im.naturalHeight)), c = document.createElement('canvas'), x = c.getContext('2d');
    c.width = Math.max(1, Math.round(im.naturalWidth * k)); c.height = Math.max(1, Math.round(im.naturalHeight * k));
    x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.imageSmoothingQuality = 'high'; x.drawImage(im, 0, 0, c.width, c.height);
    return c;
  });
}
function setPhoto(p) { S.photo = p; labels(); save(); }
$$('.photo-pick').forEach(b => { b.onclick = () => $('#photo').click(); });
$('#photo-x').onclick = () => setPhoto(null);
$('#photo').onchange = async e => {
  const f = e.target.files[0], btns = $$('.photo-pick'), names = btns.map(b => b.textContent);
  if (!f) return;
  btns.forEach(b => { b.disabled = true; b.textContent = 'Lade hoch …'; });
  try {
    const [big, small] = await shrink(f, [1600, 200]), blob = await new Promise(ok => big.toBlob(ok, 'image/jpeg', 0.92));
    if (!blob) throw new Error('Dieses Bild lässt sich nicht öffnen.');
    setPhoto({ ...await api('/api/photo', blob), th: small.toDataURL('image/jpeg', 0.7) });
  } catch (x) { fail(x); }
  e.target.value = '';  // sonst passiert nichts, wenn man dasselbe Foto nochmal wählt
  btns.forEach((b, i) => { b.disabled = false; b.textContent = names[i]; });
};

// ============================================================ Prompt & LoRAs
const norm = t => t.trim().toLowerCase().replace(/_/g, ' ');
const split = t => t.split(',').map(x => x.trim()).filter(Boolean);
/* Prompt setzen. Aufgeteilt: fields so übernehmen, wie sie sind, sonst t auf die Felder verteilen */
function setPrompt(t, fields) {
  if (S.split) {
    PromptUI.write('m', fields || PromptUI.sort(t, { triggers: S.loras.flatMap(l => l.trigger || []) }));
    if (!fields && t) PromptUI.refine('m').then(n => n && grab());
    grab();
  } else { S.prompt = $('#prompt').value = t; save(); }
  if ($('#de').textContent) German.show();
}
/* Felder → S. PromptUI kennt sie unter dem Namen „m“ und liest hier auch die Trigger der aktiven LoRAs. */
window.GEN = { get m() { return S; } };
function grab() { S.fields = PromptUI.read('m'); S.prompt = PromptUI.join(S.fields); save(); }
$('#p-fields').innerHTML = PromptUI.fieldsHTML('m');
$$('#p-fields textarea').forEach(ta => { ta.autocapitalize = 'off'; ta.spellcheck = false; ta.setAttribute('autocorrect', 'off'); });
PromptUI.bindFields('m', grab);
$('#p-fields').addEventListener('focusin', e => {  // breit bleibt es auch danach – sonst rutscht der Knopf weg, den man gerade antippt
  const f = e.target.closest('.pfield');
  $$('.pfield.open').forEach(x => x.classList.toggle('open', x === f));
  f.classList.add('open');
});
$('#sort').onclick = async () => {
  PromptUI.write('m', PromptUI.sortFields(PromptUI.read('m'), { triggers: S.loras.flatMap(l => l.trigger || []) }));
  await PromptUI.refine('m');
  grab(); toast('Prompt nach Kategorien sortiert');
};
const flash = ta => { const f = ta.closest('.pfield'); if (f) { f.classList.remove('flash'); void f.offsetWidth; f.classList.add('flash'); } };

/* Unter dem aktiven Feld: Gewichtung des Tags, in dem der Cursor steht (Leiste aus web/prompt.js), und die deutsche Zeile */
const under = ta => { const u = $('#under'); if (ta.nextSibling !== u) ta.after(u); };
TagTools.place = (bar, ta) => {
  if (bar.parentNode !== $('#under')) $('#under').prepend(bar);
  if (ta.id === 'negative') German.hide();  // gibt es nur beim Prompt
  under(ta);
};
document.addEventListener('selectionchange', () => { const a = document.activeElement; if (TagTools.inScope(a)) TagTools.show(a); });

/* Zeile „🇩🇪 …“: was die Tags auf Deutsch heißen (wie am PC) – unter dem Prompt oder unter dem Feld, in dem man gerade ist */
const German = {
  cache: new Map(), ta: null,
  hide() { clearTimeout(this.t); this.ta = null; $('#de').textContent = ''; },
  show(ta) {
    this.ta = ta = ta || this.ta;
    clearTimeout(this.t);
    if (ta) this.t = setTimeout(async () => {
      const tags = () => split(ta.value.replace(/\n/g, ',')), need = tags().filter(t => !this.cache.has(t));
      if (need.length) {
        try { const r = await api('/api/tags/german', { tags: need }); need.forEach(t => this.cache.set(t, r[t] || null)); } catch { return; }
      }
      if (this.ta !== ta) return;
      const de = tags().map(t => this.cache.get(t)).filter(Boolean);
      under(ta);
      $('#de').textContent = de.length ? '🇩🇪 ' + de.join(' · ') : '';
    }, 250);
  },
};
['focusin', 'input'].forEach(e => [$('#prompt'), $('#p-fields')].forEach(el => el.addEventListener(e, ev => German.show(ev.target))));

/* Tags einfügen, ohne vorhandene zu verdoppeln: in ihr Feld oder vorne in den Prompt; Ergebnis: was wirklich neu dazukam */
function addTags(tags, opt) {
  if (S.split) { const add = PromptUI.addTags('m', tags, opt); grab(); return add; }
  const N = PromptUI.norm, have = new Set(PromptUI.split(S.prompt).map(N)), add = [];
  tags.map(escapeTagParens).forEach(t => { if (t && !have.has(N(t))) { have.add(N(t)); add.push(t); } });
  if (add.length) setPrompt([...add, S.prompt.trim()].filter(Boolean).join(', '));
  return add;
}
function removeTags(tags) {
  if (!tags.length) return;
  if (S.split) { PromptUI.removeTags('m', tags); return grab(); }
  const del = new Set(tags.map(PromptUI.norm));
  setPrompt(PromptUI.split(S.prompt).filter(t => !del.has(PromptUI.norm(t))).join(', '));
}

const img = (src, cls) => src ? `<img class="${cls}" src="${esc(src)}" loading="lazy" alt="">` : `<div class="${cls} ph"></div>`;
const star = l => l.fav == null ? '' : `<i class="star${l.fav ? ' on' : ''}" role="button" aria-label="Favorit" aria-pressed="${!!l.fav}">${l.fav ? '★' : '☆'}</i>`;
async function favLora(name) {
  const all = [...(Picker.list || []), ...S.loras].filter(l => l.name === name), on = !all[0].fav;
  try { await api('/api/loras/favorite', { name, on }); } catch (e) { return fail(e); }
  all.forEach(l => { l.fav = on; });
  drawLoras(); save();
  $$(`.lgrid button[data-n="${CSS.escape(name)}"]`).forEach(b => { b.classList.toggle('f', on); $('.star', b).outerHTML = star(all[0]); });  // Karte bleibt an ihrem Platz, neu sortiert wird beim nächsten Öffnen
  toast(on ? `„${all[0].title}“ ist jetzt Favorit` : `„${all[0].title}“ ist kein Favorit mehr`);
}
function drawLoras() {
  $('#loras').innerHTML = S.loras.map((l, i) => `<div class="lora${l.off ? ' off' : ''}" data-i="${i}">${img(l.preview, '')}
    <div class="nm">${star(l)}${esc(l.title)}</div>
    <div class="w"><input type="range" min="0" max="1.5" step="0.05" value="${l.weight}" aria-label="Gewicht"><span>${l.weight.toFixed(2)}</span></div>
    <input type="checkbox" class="tgl on-off" aria-label="LoRA verwenden"${l.off ? '' : ' checked'}${learning.has(l) ? ' disabled' : ''}><button class="x" aria-label="LoRA entfernen">✕</button>${actRow(l)}</div>`).join('');
  $$('.lora').forEach(el => {
    const l = S.loras[+el.dataset.i];
    $('input', el).oninput = e => { l.weight = +e.target.value; $('.w span', el).textContent = l.weight.toFixed(2); save(); };
    $('.x', el).onclick = () => dropLora(l.name);
    $('.on-off', el).onchange = () => switchLora(l);
    if ($('.star', el)) $('.star', el).onclick = () => favLora(l.name);
    $$('.tog', el).forEach(b => b.onclick = () => { l[b.dataset.k] = !l[b.dataset.k]; applyAct(l); });
    if ($('select', el)) $('select', el).onchange = e => { l.variant = +e.target.value; applyAct(l); };
  });
}
/* Trigger, Variante und die Schalter „Aussehen“ und „Kleidung“ (wie am PC) */
function actRow(l) {
  if (!l.act) return learning.has(l) ? '<div class="act"><div class="trg">Ermittle Tags …</div></div>' : '';
  const t = activationTags(l), vars = l.act.variants;
  const tog = (k, tags, name) => tags.length ? `<button class="tog${l[k] ? ' on' : ''}" data-k="${k}" aria-pressed="${!!l[k]}">${l[k] ? '✓' : '+'} ${name}</button>` : '';
  return `<div class="act"><div class="trg">${esc(t.trigger.join(', ').replace(/\\([()])/g, '$1')) || 'ohne Trigger'}</div>
    ${vars.length ? `<label class="opt">Outfit <select><option value="-1">keins</option>${vars.map((v, i) => `<option value="${i}"${i === l.variant ? ' selected' : ''}>${esc(v.name)}</option>`).join('')}</select></label>` : ''}
    ${tog('withBody', t.body, 'Aussehen')}${tog('withOutfit', t.outfit, 'Kleidung')}</div>`;
}
/* LoRA aus- und wieder einschalten, ohne sie zu entfernen (wie am PC): ihre Tags kommen solange aus dem Prompt */
function switchLora(l) {
  l.off = !l.off;
  if (l.off) { l.offIns = l.inserted || []; removeTags(l.offIns); l.inserted = []; }
  else { l.inserted = addTags(l.offIns || [], { triggers: l.trigger || [] }); l.offIns = null; }
  drawLoras(); save(); learn();
}
/* Die gewählten Tags der LoRA in den Prompt; was vorher von ihr kam, wird ersetzt. War sie aus, ist sie danach an. */
function applyAct(l) {
  l.off = false; l.offIns = null;
  removeTags(l.inserted || []);
  const { trigger, body, outfit } = activationTags(l), kind = l.act.kind;
  const look = [...(l.withBody ? body : []), ...(l.withOutfit ? outfit : [])];
  l.trigger = trigger.map(escapeTagParens);
  l.inserted = S.split ? [...addTags(trigger, { forceKey: ['stil', 'pose', 'kleidung', 'ort'].includes(kind) ? kind : 'charakter' }), ...addTags(look, { triggers: trigger })]
    : addTags([...trigger, ...look]);
  drawLoras(); save();
}
const learning = new Set();  // LoRAs, deren Tags gerade ermittelt werden
/* LoRAs ohne Tag-Angaben (aus einem Bild übernommen, ältere Version der App): Angaben nachladen. Der Prompt bleibt, wie er
   ist; fehlen Variante und Schalter, ergeben sie sich aus den Tags, die von der LoRA schon drinstehen. */
async function learn() {
  for (const l of S.loras.filter(l => !l.act && !l.off)) {
    let a;
    try { a = cleanAct((await api('/api/loras/activation?name=' + encodeURIComponent(l.name))).act); } catch { continue; }
    if (l.act || l.off || !S.loras.includes(l)) continue;
    l.act = a;
    const N = PromptUI.norm, now = new Set(PromptUI.split(S.prompt).map(N));
    if (!l.inserted?.length) l.inserted = [...a.trigger, ...a.core, ...a.variants.flatMap(v => [...v.trigger, ...v.tags])].map(escapeTagParens).filter((t, i, all) => now.has(N(t)) && all.indexOf(t) === i);
    const mine = new Set(l.inserted.map(N)), has = tags => tags.some(t => mine.has(N(t)));
    if (l.variant == null) l.variant = a.variants.findIndex(v => has(v.trigger.length ? v.trigger : v.tags));
    const t = activationTags(l);
    l.trigger = t.trigger.map(escapeTagParens);
    if (l.withBody == null) l.withBody = has(t.body);
    if (l.withOutfit == null) l.withOutfit = has(t.outfit);
    drawLoras(); save();
  }
}
function dropLora(name) {
  const l = S.loras.find(x => x.name === name);
  if (!l) return;
  S.loras = S.loras.filter(x => x !== l);
  removeTags(l.inserted || []);
  drawLoras(); save();
}
async function addLora(l) {
  if (S.loras.length >= 10) return toast('Höchstens 10 LoRAs auf einmal.', true);
  const e = { name: l.name, title: l.title, preview: l.preview, fav: l.fav, weight: 0.8, inserted: [] };
  S.loras.push(e); learning.add(e); drawLoras(); save();
  try {
    const a = await api('/api/loras/activation?name=' + encodeURIComponent(l.name));
    learning.delete(e);
    if (!S.loras.includes(e) || e.act) return;  // inzwischen wieder entfernt
    e.act = cleanAct(a.act);
    e.variant = e.act.variants.length ? 0 : -1;
    e.withBody = e.withOutfit = ['charakter', 'kleidung'].includes(e.act.kind) && !!(e.act.core.length || e.act.variants.length);
    if (a.weight != null) e.weight = Math.min(1.5, Math.max(0, a.weight));
    applyAct(e);
  } catch (x) { learning.delete(e); drawLoras(); fail(x); }
}

const Picker = {
  list: null, fav: false,
  async open() {
    $('#sheet').hidden = false; document.body.style.overflow = 'hidden';
    if (!this.list) $('#l-grid').innerHTML = '<p class="hint">Lade LoRAs …</p>';
    else this.draw();
    try { await this.fetch(); } catch (e) { fail(e); if (!this.list) this.close(); return; }
    if (!$('#sheet').hidden) this.draw();
  },
  async fetch() {
    this.list = await api('/api/loras');
    S.loras.forEach(l => { l.fav = this.list.find(x => x.name === l.name)?.fav; });  // am PC inzwischen geändert?
    drawLoras(); save();
  },
  /* Karten der installierten LoRAs, Favoriten und Neueste zuerst */
  cards(q, ok) {
    const terms = norm(q).split(/\s+/).filter(Boolean), on = new Set(S.loras.map(l => l.name));
    const hits = this.list.filter(l => ok(l) && terms.every(t => norm(`${l.title} ${l.name} ${l.words}`).includes(t))).sort((a, b) => b.fav - a.fav || b.added - a.added);
    return hits.map(l => `<button data-n="${esc(l.name)}" class="${l.fav ? 'f ' : ''}${on.has(l.name) ? 'on' : ''}"><div class="th">${img(l.preview, 'im')}${star(l)}</div><span>${esc(l.title)}</span></button>`).join('')
      || '<p class="hint">Keine passende LoRA gefunden.</p>';
  },
  close() { $('#sheet').hidden = true; document.body.style.overflow = ''; },
  draw() {
    $('#l-grid').innerHTML = this.cards($('#l-q').value, l => !this.fav || l.fav);
  },
};
$('#add-lora').onclick = () => Picker.open();
$('#l-x').onclick = () => Picker.close();
$('#l-q').oninput = () => { clearTimeout(Picker.t); Picker.t = setTimeout(() => Picker.list && Picker.draw(), 150); };
$('#l-fav').onclick = e => { Picker.fav = !Picker.fav; e.currentTarget.setAttribute('aria-pressed', Picker.fav); if (Picker.list) Picker.draw(); };
$('#l-grid').onclick = e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (e.target.closest('.star')) return favLora(b.dataset.n);
  const on = S.loras.some(l => l.name === b.dataset.n);
  if (on) dropLora(b.dataset.n); else addLora(Picker.list.find(l => l.name === b.dataset.n));
  b.classList.toggle('on', S.loras.some(l => l.name === b.dataset.n));
};

// ============================================================ Vorschläge beim Tippen (Gegenstück am PC: TagAC in web/extras.js)
/* Tag zum Vergleichen: ohne Klammern, Gewichtung und Unterstriche */
const tagKey = t => t.replace(/\\\(/g, '\u0001').replace(/\\\)/g, '\u0002').replace(/^[\s(\[]+/, '').replace(/(:\s*-?[\d.]+\s*)?[)\]]+\s*$/, '')
  .replace(/\u0001/g, '(').replace(/\u0002/g, ')').toLowerCase().replace(/[_\s]+/g, ' ').trim();
const count = n => n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? (n / 1e3).toFixed(1) + 'k' : String(n);
const TagAC = {
  ta: null, items: [], idx: 0, mute: false, cache: new Map(),
  CAT: { character: 'Figur', copyright: 'Serie', artist: 'Künstler', meta: 'Meta', lora: 'LoRA' },
  init() {
    const box = $('#ac');
    [$('#prompt'), $('#negative'), ...$$('#p-fields textarea')].forEach(ta => {
      ta.addEventListener('input', () => this.input(ta));
      ta.addEventListener('keydown', e => this.key(e));
      ta.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== this.ta) this.close(); }, 150));
    });
    box.addEventListener('mousedown', e => e.preventDefault());  // Tastatur bleibt offen
    box.onclick = e => { const b = e.target.closest('.ac-it'); if (b) this.accept(+b.dataset.i); };
    visualViewport?.addEventListener('resize', () => this.place());
  },
  /* Der Tag, der gerade getippt wird (bis zum Cursor), und wo er im Text steht */
  token(ta) {
    const pos = ta.selectionStart, v = ta.value;
    if (pos !== ta.selectionEnd) return null;
    let i = pos - 1;
    for (; i >= 0; i--) if (',\n{|['.includes(v[i]) || (v[i] === '(' && v[i - 1] !== '\\')) break;
    const text = v.slice(i + 1, pos).trimStart();
    if (text.length < 2 || text.includes(':') || text.startsWith('<')) return null;
    return { text, start: pos - text.length, end: pos + v.slice(pos).match(/^(?:\\[()]|[^,\n|}\]):\\])*/)[0].length };
  },
  input(ta) {
    if (document.activeElement !== ta) return;  // vom Programm geändert, z. B. ein Tag ist in dieses Feld gesprungen
    clearTimeout(this.t);
    const tk = this.mute ? null : this.token(ta);
    if (!tk) return this.close();
    this.t = setTimeout(async () => {
      const q = tk.text.toLowerCase(), loras = S.loras.filter(l => !l.off).map(l => l.name).join('|'), key = q + '\n' + loras;  // nur Trigger der gewählten LoRAs
      let r = this.cache.get(key);
      if (!r) {
        try { r = await api('/api/tags?q=' + encodeURIComponent(q) + '&loras=' + encodeURIComponent(loras)); } catch { return; }
        if (this.cache.size > 300) this.cache.clear();
        this.cache.set(key, r); PromptUI.learned(r);
      }
      if (document.activeElement !== ta || this.token(ta)?.text !== tk.text) return;  // inzwischen weitergetippt
      this.ta = ta; this.idx = 0;
      this.items = r.filter(x => tagKey(x.tag) !== tagKey(tk.text) || r.length > 1);
      this.draw();
    }, 100);
  },
  /* Tags, die schon im Prompt stehen → ihr Feld; ohne den, der gerade getippt wird */
  have(tk) {
    const m = new Map(), v = this.ta.value, add = (text, f) => text.split(/[,\n|{}]/).forEach(t => m.set(tagKey(t), f));
    if (this.ta.dataset.k) $$('#p-fields textarea').forEach(f => { if (f !== this.ta) add(f.value, f); });
    add(v.slice(0, tk.start) + ',' + v.slice(tk.end), this.ta);
    return m;
  },
  /* Der getippte Tag steht in einer Klammer oder vor einer Gewichtung: an Ort und Stelle ersetzen */
  inside(tk) { const v = this.ta.value; return /[([{|]\s*$/.test(v.slice(0, tk.start)) || /^\s*[:)\]}|]/.test(v.slice(tk.end)); },
  /* Aufgeteilter Prompt: das Feld, in das der Vorschlag gehört, falls es ein anderes ist */
  dest(x, tk) {
    const from = this.ta.dataset.k;
    if (!from || this.inside(tk)) return null;
    const k = x.cat === 'lora' ? 'charakter' : PromptUI.home(x.tag, from);
    return k === from ? null : $('#m-f-' + k);
  },
  draw() {
    const tk = this.items.length && this.token(this.ta);
    if (!tk) return this.close();
    const have = this.have(tk);
    $('#ac').innerHTML = this.items.map((x, i) => {
      const at = have.get(tagKey(x.tag)), dup = !!at, to = dup ? null : this.dest(x, tk), lab = TagTools.labelOf(at || to || this.ta);
      return `<div class="ac-it${i === this.idx ? ' on' : ''}${dup ? ' dup' : ''}" role="option" data-i="${i}"><span class="t">${esc(x.tag)}${x.alias ? `<small>← ${esc(x.alias)}</small>` : ''}${x.de ? `<small>${esc(x.de)}</small>` : ''}</span>
        ${dup ? `<em>✓ schon ${lab ? 'in ' + esc(lab) : 'im Prompt'}</em>` : to ? `<em class="to">→ ${esc(lab)}</em>` : ''}${this.CAT[x.cat] ? `<b class="c-${x.cat}">${this.CAT[x.cat]}</b>` : ''}${x.count ? `<span class="n">${count(x.count)}</span>` : ''}</div>`;
    }).join('');
    $('#ac').hidden = false; $('#ac').scrollTop = 0;
    this.place();
    $('#ac .on').scrollIntoView({ block: 'nearest' });
  },
  /* Unter dem Feld und über der Tastatur; ist dort zu wenig Platz, rückt die Seite ein Stück hoch */
  place() {
    if ($('#ac').hidden) return;
    const vv = window.visualViewport, top = vv?.offsetTop || 0, end = top + (vv?.height || innerHeight);
    let r = this.ta.getBoundingClientRect();
    const miss = Math.min(210 - (end - r.bottom), r.top - top - 8);
    if (miss > 0) { scrollBy(0, miss); r = this.ta.getBoundingClientRect(); }
    Object.assign($('#ac').style, { left: r.left + scrollX + 'px', width: r.width + 'px', top: r.bottom + scrollY + 4 + 'px', maxHeight: Math.min(320, Math.max(120, end - r.bottom - 12)) + 'px' });
  },
  close() { clearTimeout(this.t); $('#ac').hidden = true; this.items = []; },
  key(e) {
    if ($('#ac').hidden || e.isComposing || e.ctrlKey || e.shiftKey) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { this.idx = (this.idx + (e.key === 'ArrowDown' ? 1 : -1) + this.items.length) % this.items.length; this.draw(); }
    else if (e.key === 'Enter' || e.key === 'Tab') this.accept(this.idx);
    else if (e.key === 'Escape') this.close();
    else return;
    e.preventDefault();
  },
  accept(i) {
    const x = this.items[i], ta = this.ta, tk = ta && this.token(ta);
    if (!x || !tk) return this.close();
    const v = ta.value, at = this.have(tk).get(tagKey(x.tag)), dst = at ? null : this.dest(x, tk);
    const tag = x.cat === 'lora' ? x.tag : x.tag.replace(/[()]/g, '\\$&');
    this.close();
    let { start, end } = tk, put;
    if (dst || (at && !this.inside(tk))) {  // gehört in ein anderes Feld oder steht schon da: Getipptes samt Komma wieder herausnehmen
      put = ''; end += v.slice(end).match(/^\s*,?[ \t]*/)[0].length;
      if (at) { const lab = TagTools.labelOf(at); toast(`„${x.tag}“ steht schon ${lab ? 'in ' + lab : 'im Prompt'}`); flash(at); }
    } else {
      put = tag;
      if (!/^\s*[,:)\]}|]/.test(v.slice(end))) { put += ', '; end += v.slice(end).match(/^[ \t]*/)[0].length; }  // vor „:1.2)“ kein Komma
    }
    ta.focus();
    ta.setRangeText(put, start, end, 'end');
    this.mute = true;
    ta.dispatchEvent(new Event('input'));  // merken wie getippt, aber ohne neue Vorschläge
    if (dst) {
      dst.value = [dst.value.trim().replace(/,$/, ''), tag].filter(Boolean).join(', ');
      dst.dispatchEvent(new Event('input')); flash(dst);
    }
    this.mute = false;
  },
};
TagAC.init();

// ============================================================ Generieren
function busy(on) {
  $('#go').hidden = on; $('#stop').hidden = !on;
  $('#stop').disabled = false; $('#stop').classList.remove('wait'); $('#stop').textContent = 'Abbrechen';
}
$('#go').onclick = async () => {
  if (S.job) return;
  $('#go').disabled = true;
  try {
    const seed = String(S.seed).trim();
    if (seed && !/^\d+$/.test(seed)) throw new Error('Der Seed darf nur aus Ziffern bestehen.');
    const r = await api('/api/generate', { prompt: S.prompt, fields: S.fields, negative: S.negative, quality: S.quality, style: S.style, sampler: S.sampler,
      steps: S.steps, cfg: S.cfg, seed: seed ? +seed : -1, width: S.w, height: S.h, batch: S.batch,
      photo: S.photo ? { id: S.photo.id, strength: S.pden } : null, hires: S.hires && !S.photo ? { scale: S.hscale, denoise: S.hden, steps: S.hsteps } : null,
      loras: S.loras.filter(l => !l.off).map(({ name, weight, inserted, variant, withBody, withOutfit }) => ({ name, weight, inserted, variant, withBody, withOutfit })) });
    S.job = r.job_id; save();
    scrollTo({ top: 0, behavior: 'smooth' });
    follow();
  } catch (e) { fail(e); if (e.status === 410) { setPhoto(null); $('#photo-box').open = true; } }
  $('#go').disabled = false;
};
$('#stop').onclick = async () => {
  const b = $('#stop');
  b.disabled = true; b.classList.add('wait'); b.textContent = 'Wird abgebrochen …';
  try { await api(`/api/jobs/${S.job}/cancel`, {}); } catch (e) { fail(e); busy(!!S.job); }
};

/* Verfolgt den laufenden Auftrag. iOS hält die Seite im Hintergrund an – beim Zurückkommen geht es hier weiter. */
let following = false;
async function follow() {
  if (following || !S.job) { if (!S.job) busy(false); return; }
  following = true; busy(true);
  let pv = '', shown = '';
  while (S.job && !document.hidden && document.body.className !== 'out') {
    let j;
    try { j = await api(`/api/jobs/${S.job}?pv=${pv}`); }
    catch (e) {
      if (e.status === 404) { S.job = null; save(); toast('Der Auftrag ist nicht mehr da – WAI Studio wurde neu gestartet.', true); break; }
      if (e.status === 401) break;
      if (e.offline) Off.look();
      progress('Verbindung unterbrochen, versuche es weiter …', 0, shown);
      await sleep(3000); continue;
    }
    if (j.preview) { pv = j.pv; shown = j.preview; }
    if (['fertig', 'fehler', 'abgebrochen'].includes(j.status)) {
      S.job = null;
      S.results = [...[...j.images].reverse().map(i => ({ url: i.url, seed: i.seed })), ...S.results].slice(0, 30);
      if (j.images.length) S.sel = 0;
      save();
      if (j.status === 'fehler') toast(j.error || 'Fehlgeschlagen', true);
      else if (j.status === 'abgebrochen') toast('Abgebrochen');
      break;
    }
    const wait = j.status === 'wartet' ? (j.queue_pos > 1 ? `Wartet, Platz ${j.queue_pos}` : 'Wartet, bis der PC frei ist') : j.message || 'Läuft …';
    progress(wait, j.step / Math.max(1, j.total), shown);
    await sleep(900);
  }
  following = false;
  if (!S.job) { busy(false); drawResults(); }
}
function resume() { follow(); refresh(); Chat.wake(); if (tab === 'more') Jobs.poll(); Gal.live(); Browser.poll(); Browser.buzz = null; if (Browser.buying && Browser.v?.id === Browser.buying) Browser.recheck().catch(() => {}); }
document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  if (Off.on) return Off.wake?.();
  if (booted()) { resume(); Off.look(); }
});

function progress(text, part, src) {
  const box = $('#res');
  if (!$('.res-bar', box)) box.innerHTML = '<img class="pv" alt="" hidden><div class="res-bar"><span></span><div><i></i></div></div>';
  const im = $('.pv', box);
  if (src && im.src !== src) { im.src = src; im.hidden = false; }
  $('span', box).textContent = text;
  $('i', box).style.width = Math.round(part * 100) + '%';
}

const unsaved = r => r.url.includes('/_unsaved/');
const pathOf = r => decodeURI(r.url.replace(/^\/outputs\//, ''));
function drawResults() {
  if (S.job) return;
  const r = S.results[S.sel] || S.results[0], box = $('#res');
  if (!r) box.innerHTML = '<div class="res-empty">Hier erscheinen deine Bilder</div>';
  else {
    box.innerHTML = `<img src="/outputs/${esc(enc(pathOf(r)))}" alt="Ergebnis">${unsaved(r) ? '<button class="btn small keep">💾 Speichern</button>' : '<span class="saved-ok">✓ In der Galerie</span>'}`;
    $('img', box).onclick = () => View.open(S.results.map(x => ({ path: pathOf(x), res: x })), S.results.indexOf(r));
    $('img', box).onerror = () => gone(r);
    if ($('.keep', box)) $('.keep', box).onclick = () => keep(r);
  }
  $('#strip').innerHTML = S.results.length > 1 ? S.results.map((x, i) => `<button class="${x === r ? 'on' : ''}" data-i="${i}" aria-label="Bild ${i + 1}"><img src="/thumb/${esc(enc(pathOf(x)))}" loading="lazy" alt=""></button>`).join('') : '';
  $$('#strip button').forEach(b => { b.onclick = () => { S.sel = +b.dataset.i; save(); drawResults(); }; });
}
/* Bild nicht ladbar: nur vergessen, wenn es wirklich weg ist (nicht gespeicherte Bilder räumt der PC nach 3 Tagen auf) */
async function gone(r) {
  try { await api('/api/gallery/info?path=' + encodeURIComponent(pathOf(r))); }
  catch (e) { if (e.status === 404) { S.results = S.results.filter(x => x !== r); S.sel = 0; save(); drawResults(); } }
}
async function keep(r) {
  try { r.url = (await api('/api/keep', { url: r.url })).url; Gal.stale = true; save(); toast('In der Galerie gespeichert'); }
  catch (e) { fail(e); }
  drawResults();
}

// ============================================================ Galerie
const Gal = {
  items: [], total: 0, fav: false, stale: true, req: 0, loading: false,
  async load(reset) {
    if (this.loading && !reset) return;
    if (reset) { this.items = []; this.stale = false; }
    const req = ++this.req;
    this.loading = true;
    try {
      const q = new URLSearchParams({ offset: this.items.length, limit: 60, q: $('#gal-q').value, fav: this.fav, album: $('#gal-album').value });
      const r = await api('/api/gallery?' + q);
      if (req !== this.req) return;
      if (reset) {
        $('#grid').innerHTML = '';
        this.albums(r.albums);
      }
      this.total = r.total;
      this.append(r.items);
      $('#gal-end').textContent = this.total ? (this.items.length < this.total ? 'Lade weitere …' : `${this.total} Bilder`) : 'Keine Bilder gefunden.';
    } catch (e) { if (req === this.req) { this.stale = true; $('#gal-end').textContent = ''; fail(e); } }
    finally { if (req === this.req) this.loading = false; }
    // Ist das Ende noch zu sehen (großer Bildschirm), gleich weiterladen – der Beobachter meldet sich nur bei Änderungen
    if (req === this.req && this.items.length < this.total && !this.stale && $('#gal-end').getBoundingClientRect().top < innerHeight + 600) this.load();
  },
  albums(list) {
    const sel = $('#gal-album'), v = sel.value;
    sel.innerHTML = '<option value="">Alle Alben</option><option value="__none">Ohne Album</option>' + list.map(a => `<option value="${esc(a.name)}">${esc(a.name)} (${a.n})</option>`).join('');
    sel.value = v; sel.hidden = !list.length;
  },
  html(items, last) {
    let h = '';
    items.forEach(it => {
      if (it.day !== last) { last = it.day; h += `<h3>${new Date(it.day + 'T12:00').toLocaleDateString('de-DE', { weekday: 'short', day: 'numeric', month: 'long', year: 'numeric' })}</h3>`; }
      h += `<button data-p="${esc(it.path)}" class="${it.fav ? 'f ' : ''}${it.nsfw ? 'n' : ''}" aria-label="Bild vom ${esc(it.time)}"><img src="/thumb/${esc(enc(it.path))}" loading="lazy" alt=""></button>`;
    });
    return h;
  },
  append(items) {
    const h = this.html(items, this.items.at(-1)?.day);
    this.items.push(...items);
    $('#grid').insertAdjacentHTML('beforeend', h);
  },
  /* Neue Bilder oben einreihen, ohne dass die Stelle verrutscht, an der man gerade schaut */
  prepend(items) {
    const g = $('#grid'), before = g.offsetHeight, y = scrollY;
    if (items.at(-1).day === this.items[0]?.day) $('h3', g)?.remove();  // gleicher Tag: die Überschrift kommt mit den neuen
    g.insertAdjacentHTML('afterbegin', this.html(items));
    this.items.unshift(...items);
    if (y > 80) scrollTo(0, y + g.offsetHeight - before);
  },
  /* Mehrere Bilder auswählen: teilen, in ein Album, löschen */
  sel: null,
  select(on) {
    this.sel = on ? new Set() : null;
    $$('#grid .sel').forEach(b => b.classList.remove('sel'));
    $('#gal-sel').setAttribute('aria-pressed', on);
    this.bar();
    if (!on) this.live();
  },
  bar() {
    $('#gal-bar').hidden = !this.sel || tab !== 'gal';
    if (this.sel) { $('#gal-n').textContent = this.sel.size ? `${this.sel.size} ausgewählt` : 'Bilder antippen'; ['#gal-share', '#gal-alb', '#gal-del'].forEach(s => { $(s).disabled = !this.sel.size; }); }
  },
  /* In den Papierkorb des PCs; Ergebnis: true, wenn alles geklappt hat */
  async remove(paths) {
    const gone = new Set();
    try {
      for (let i = 0; i < paths.length; i += 50) (await api('/api/gallery/delete', { paths: paths.slice(i, i + 50) })).deleted.forEach(p => gone.add(p));
    } catch (e) { fail(e); }
    this.drop(gone);
    if (S.results.some(r => gone.has(pathOf(r)))) { S.results = S.results.filter(r => !gone.has(pathOf(r))); S.sel = 0; save(); drawResults(); }
    toast(gone.size < paths.length ? `${paths.length - gone.size} nicht gelöscht` : gone.size === 1 ? 'Bild gelöscht' : `${gone.size} Bilder gelöscht`, gone.size < paths.length);
    return gone.size === paths.length;
  },
  /* Bilder aus der angezeigten Liste nehmen: gelöscht oder nicht mehr im gewählten Album */
  drop(gone) {
    const n = this.items.length;
    this.items.splice(0, n, ...this.items.filter(x => !gone.has(x.path)));  // dieselbe Liste behalten, die große Ansicht blättert darin
    this.total -= n - this.items.length;
    $$('#grid button').forEach(b => { if (gone.has(b.dataset.p)) b.remove(); });
    $$('#grid h3').forEach(h => { if (h.nextElementSibling?.tagName !== 'BUTTON') h.remove(); });
    if (tab === 'gal' && this.items.length < this.total) this.load(); else $('#gal-end').textContent = this.total ? `${this.total} Bilder` : 'Keine Bilder gefunden.';
  },
  /* Läuft nur, solange die Galerie zu sehen ist */
  async live() {
    clearTimeout(this.lt);
    if (tab !== 'gal' || this.sel || document.hidden || document.body.className.includes('out')) return;
    const req = this.req;
    if (!this.loading && !this.stale && $('#view').hidden) {
      try {
        const r = await api('/api/gallery/new?' + new URLSearchParams({ top: this.items[0]?.path || '', q: $('#gal-q').value, fav: this.fav, album: $('#gal-album').value }));
        if (req === this.req && !this.loading && $('#view').hidden && tab === 'gal') {
          const n = r.items?.length || 0;
          if (n) { this.prepend(r.items); this.total += n; }
          if (!r.items || r.total !== this.total) {  // etwas gelöscht oder umsortiert: neu laden, sobald man oben ist
            if (scrollY < 80) this.load(true);
          } else if (n) $('#gal-end').textContent = this.items.length < this.total ? 'Lade weitere …' : `${this.total} Bilder`;
        }
      } catch { /* nächstes Mal wieder */ }
    }
    clearTimeout(this.lt);
    this.lt = setTimeout(() => this.live(), 5000);
  },
};
$('#grid').onclick = e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (!Gal.sel) return View.open(Gal.items, Gal.items.findIndex(x => x.path === b.dataset.p));
  if (b.classList.toggle('sel')) Gal.sel.add(b.dataset.p); else Gal.sel.delete(b.dataset.p);
  Gal.bar();
};
$('#gal-sel').onclick = () => Gal.select(!Gal.sel);
$('#gal-done').onclick = () => Gal.select(false);
$('#gal-share').onclick = e => Share.run([...Gal.sel], e.currentTarget);
$('#gal-alb').onclick = () => Albums.open([...Gal.sel]);
$('#gal-del').onclick = async () => {
  const p = [...Gal.sel];
  if (await ask(p.length === 1 ? 'Dieses Bild löschen? Es kommt in den Papierkorb des PCs.' : `Diese ${p.length} Bilder löschen? Sie kommen in den Papierkorb des PCs.`, 'Löschen') && await Gal.remove(p)) Gal.select(false);
};
$('#gal-q').oninput = () => { clearTimeout(Gal.t); Gal.t = setTimeout(() => Gal.load(true), 350); };
$('#gal-fav').onclick = e => { Gal.fav = !Gal.fav; e.currentTarget.setAttribute('aria-pressed', Gal.fav); Gal.load(true); };
$('#gal-album').onchange = () => Gal.load(true);
new IntersectionObserver(x => { if (x[0].isIntersecting && tab === 'gal' && Gal.items.length && Gal.items.length < Gal.total) Gal.load(); }, { rootMargin: '600px' }).observe($('#gal-end'));

// ============================================================ Teilen
const Share = {
  MAX: 10,  // mehr nimmt Android nicht an
  url: p => `/api/share/${enc(p)}?info=${S.meta}`,
  async run(paths, btn) {
    if (paths.length > this.MAX) return toast(`Höchstens ${this.MAX} Bilder auf einmal teilen.`, true);
    if (!navigator.canShare) {  // ohne HTTPS gibt es das Teilen-Menü nicht
      if (IOS) return toast('Teilen geht nur über die HTTPS-Adresse, siehe Mehr → Meldungen. Oder in der großen Ansicht lange auf das Bild drücken.', true);
      return paths.forEach((p, i) => setTimeout(() => { const a = document.createElement('a'); a.href = this.url(p); a.download = this.name(i, p); a.click(); }, i * 400));
    }
    btn.disabled = true; btn.classList.add('wait');
    try {
      const files = [];
      for (const p of paths) {
        const r = await fetch(this.url(p));
        if (!r.ok) throw new Error(r.status === 404 ? 'Das Bild ist nicht mehr da.' : 'Bild konnte nicht geladen werden.');
        const b = await r.blob();
        files.push(new File([b], this.name(files.length, b.type), { type: b.type }));
      }
      try { await navigator.share({ files }); }
      catch (e) {  // hat das Laden zu lange gedauert, will das Handy nochmal einen Fingertipp
        if (e.name !== 'NotAllowedError') throw e;
        if (await ask(files.length === 1 ? 'Das Bild ist bereit.' : `${files.length} Bilder sind bereit.`, 'Teilen', 'primary')) await navigator.share({ files });
      }
    } catch (e) { if (e.name !== 'AbortError') toast(e instanceof TypeError ? 'Bild konnte nicht geteilt werden.' : e.message, true); }
    btn.disabled = false; btn.classList.remove('wait');
  },
  name: (i, type) => `WAI-Studio${i ? '-' + (i + 1) : ''}.${/png$/i.test(type) ? 'png' : S.meta && /webp$/i.test(type) ? 'webp' : 'jpg'}`,
};

// ============================================================ Alben: Bilder hineinlegen und herausnehmen
const Albums = {
  paths: [], list: [], changed: false,
  async open(paths) {
    if (paths.length > 300) return toast('Höchstens 300 Bilder auf einmal.', true);
    this.paths = paths; this.changed = false;
    $('#a-title').textContent = paths.length === 1 ? 'Bild in Alben' : `${paths.length} Bilder in Alben`;
    $('#a-name').value = ''; $('#a-list').innerHTML = '<p class="hint">Lade Alben …</p>';
    $('#a-sheet').hidden = false; $('#a-sheet').scrollTop = 0; document.body.style.overflow = 'hidden';
    if (!await this.send({})) this.close();
  },
  async send(o) {
    const paths = this.paths;
    try {
      const r = await api('/api/albums', { paths, ...o });
      if (paths !== this.paths) return false;
      this.list = r.albums; this.changed ||= 'name' in o;
      this.draw();
      return true;
    } catch (e) { fail(e); return false; }
  },
  draw() {
    const n = this.paths.length;
    $('#a-list').innerHTML = this.list.map((a, i) => {
      const k = a.in.length, sub = a.name.lastIndexOf('/') + 1;
      return `<button class="alb${sub ? ' sub' : ''}${k === n ? ' on' : ''}" data-i="${i}" aria-pressed="${k === n ? 'true' : k ? 'mixed' : 'false'}"><span class="${a.nsfw ? 'n' : ''}">${img(a.cover && '/thumb/' + enc(a.cover), 'im')}</span>
        <div>${esc(a.name.slice(sub))}<small>${a.n} ${a.n === 1 ? 'Bild' : 'Bilder'}${k && k < n ? `, ${k} von ${n} ausgewählten` : ''}</small></div><i>${k === n ? '✓' : k ? '–' : ''}</i></button>`;
    }).join('') || '<p class="hint">Noch keine Alben.</p>';
  },
  close() {
    $('#a-sheet').hidden = true;
    if ($('#view').hidden) document.body.style.overflow = '';
    if (!this.changed) return;
    Gal.albums(this.list);
    const f = $('#gal-album').value, shown = new Set(Gal.items.map(x => x.path));
    const stays = i => f === '__none' ? !this.list.some(a => a.in.includes(i)) : this.list.some(a => (a.name === f || a.name.startsWith(f + '/')) && a.in.includes(i));
    if (f) {  // Galerie zeigt gerade ein Album: was nicht mehr dazugehört, verschwindet
      const gone = this.paths.filter((p, i) => shown.has(p) && !stays(i));
      if (this.paths.some((p, i) => !shown.has(p) && stays(i))) Gal.stale = true;
      if (gone.length) { Gal.drop(new Set(gone)); if (!$('#view').hidden && View.list === Gal.items) View.again(); }
    }
    if (Gal.sel) Gal.select(false);
  },
};
$('#a-x').onclick = () => Albums.close();
$('#a-list').onclick = async e => {
  const b = e.target.closest('button');
  if (!b || b.disabled) return;
  const a = Albums.list[+b.dataset.i];
  b.disabled = true;
  if (!await Albums.send({ name: a.name, on: a.in.length < Albums.paths.length })) b.disabled = false;
};
$('#a-form').onsubmit = async e => {
  e.preventDefault();
  const i = $('#a-name'), name = i.value.trim(), b = $('#a-form .btn');
  if (!name || b.disabled) return;
  b.disabled = true;
  if (await Albums.send({ name, on: true, new: true })) { i.value = ''; i.blur(); }
  b.disabled = false;
};

// ============================================================ Bild groß
const View = {
  list: [], i: 0, info: null,
  open(list, i) { this.list = list; this.i = i; $('#view').hidden = false; $('#v-panel').hidden = true; document.body.style.overflow = 'hidden'; this.draw(); },
  close() { $('#view').hidden = true; $('#v-img').removeAttribute('src'); document.body.style.overflow = ''; if (tab === 'gen') drawResults(); else if (tab === 'gal' && Gal.stale) Gal.load(true); },
  go(d) { const n = this.i + d; if (n < 0 || n >= this.list.length) return; this.i = n; this.draw(); if (n > this.list.length - 5 && this.list === Gal.items && this.list.length < Gal.total) Gal.load(); },
  get cur() { return this.list[this.i]; },
  /* Das gezeigte Bild ist aus der Liste verschwunden: das nächste zeigen */
  again() { if (!this.list.length) return this.close(); this.i = Math.min(this.i, this.list.length - 1); this.draw(); },
  draw() {
    const it = this.cur;
    this.info = null;
    $('#v-box').style.backgroundImage = `url("/thumb/${enc(it.path)}")`;  // Vorschau, bis das große Bild da ist
    const im = $('#v-img');
    im.style.opacity = 0; im.onload = () => { im.style.opacity = 1; $('#v-box').style.backgroundImage = ''; };
    im.src = '/outputs/' + enc(it.path);
    $('#v-pos').textContent = `${this.i + 1} / ${this.list === Gal.items ? Gal.total : this.list.length}`;
    this.btn();
    if (!$('#v-panel').hidden) this.showInfo();
  },
  btn() {
    const it = this.cur, b = $('#v-main'), neu = !!it.res && unsaved(it.res), da = !!it.res && !neu;  // neues Bild: noch nicht / schon gespeichert
    $('#v-del').hidden = !can('del_images') || neu;
    $('#v-share').hidden = !INFO.feat; $('#v-alb').hidden = !INFO.feat || neu;  // ein Album nimmt nur gespeicherte Bilder
    b.disabled = da;
    b.classList.toggle('keep', neu); b.classList.toggle('saved-ok', da);
    b.textContent = neu ? '💾 Speichern' : da ? '✓ In der Galerie' : it.fav ? '★ Favorit' : '☆ Favorit';
    b.setAttribute('aria-pressed', !it.res && it.fav);
  },
  async load() {
    const it = this.cur;
    if (!this.info) { const r = await api('/api/gallery/info?path=' + encodeURIComponent(it.path)); if (it !== this.cur) return null; this.info = r; }
    return this.info;
  },
  async showInfo() {
    const p = $('#v-panel');
    try {
      const r = await this.load();
      if (!r) return;
      const row = (k, v) => v ? `<p><b>${k}</b>${esc(v)}</p>` : '';
      p.innerHTML = row('Prompt', r.ui?.prompt || r.prompt) + row('LoRAs', r.loras.map(l => `${l.name.replace(/\.safetensors$/, '')} (${l.weight})`).join(', '))
        + row('Einstellungen', [r.width && `${r.width}×${r.height}`, r.sampler, r.steps && `${r.steps} Schritte`, r.cfg && `CFG ${r.cfg}`, r.seed != null && `Seed ${r.seed}`, r.hires && `Hires ×${r.hires.scale}`].filter(Boolean).join(' · '))
        + row('Modell', r.model) || '<p>Keine Generierungsdaten im Bild.</p>';
    } catch (e) { fail(e); }
  },
};
$('#v-x').onclick = () => View.close();
$('#v-del').onclick = async () => {
  const it = View.cur;
  if (!await ask('Dieses Bild löschen? Es kommt in den Papierkorb des PCs.', 'Löschen') || !await Gal.remove([it.path])) return;
  if (View.list !== Gal.items) View.list.splice(View.list.indexOf(it), 1);
  View.again();
};
$('#v-share').onclick = e => Share.run([View.cur.path], e.currentTarget);
$('#v-alb').onclick = () => Albums.open([View.cur.path]);
$('#v-info').onclick = () => { const p = $('#v-panel'); p.hidden = !p.hidden; if (!p.hidden) { p.innerHTML = ''; View.showInfo(); } };
$('#v-main').onclick = async () => {
  const it = View.cur;
  if (it.res) { await keep(it.res); it.path = pathOf(it.res); return View.btn(); }
  try {
    await api('/api/gallery/favorite', { path: it.path, on: !it.fav });
    it.fav = !it.fav; View.btn();
    $(`#grid button[data-p="${CSS.escape(it.path)}"]`)?.classList.toggle('f', it.fav);
  } catch (e) { fail(e); }
};
$('#v-use').onclick = async () => {
  try {
    const r = await View.load();
    if (!r) return;
    if (!r.prompt && !r.ui) return toast('Keine Generierungsdaten im Bild.', true);
    const u = r.ui;
    S.prompt = u ? u.prompt : r.prompt; S.fields = S.split && u?.fields || null; S.negative = (u ? u.negative : r.negative) ?? '';
    S.quality = u ? !!u.quality : false; S.style = u && /^\d+$/.test(u.style) && +u.style < INFO.styles.length ? +u.style : -1;
    if (INFO.samplers.includes(r.sampler)) S.sampler = r.sampler;
    if (r.steps) S.steps = Math.min(50, Math.max(10, r.steps));
    if (r.cfg) S.cfg = Math.min(12, r.cfg);
    if (r.seed != null) S.seed = String(r.seed);
    S.hires = !!r.hires;
    if (r.mode !== 'img2img') S.photo = null; else if (S.photo && r.strength) S.pden = +r.strength;
    if (r.hires) { S.hscale = +r.hires.scale || 1.5; S.hden = +r.hires.denoise || 0.4; S.hsteps = +r.hires.steps || 15; }
    if (r.width && r.height) { const q = r.width / r.height; [S.w, S.h] = q > 1.1 ? [1216, 832] : q < 0.9 ? [832, 1216] : [1024, 1024]; }
    const all = Picker.list || (r.loras.length ? Picker.list = await api('/api/loras') : []);
    const missing = [];
    S.loras = r.loras.flatMap(l => {
      const m = all.find(x => x.name === l.name);
      if (!m) { missing.push(l.name); return []; }
      return [{ name: m.name, title: m.title, preview: m.preview, fav: m.fav, weight: +l.weight || 0, inserted: l.inserted || [],
        variant: l.variant, withBody: l.withBody, withOutfit: l.withOutfit }];
    });
    save(); fill(); learn(); View.close(); show('gen');
    toast(missing.length ? 'Übernommen, nicht installiert: ' + missing.join(', ') : 'Einstellungen übernommen', !!missing.length);
  } catch (e) { fail(e); }
};
/* Wischen: links/rechts blättern, nach unten schließen. Mit zwei Fingern oder im Zoom bleibt die Geste beim System. */
function swipe(box, go, close) {
  let x = 0, y = 0, on = false;
  box.addEventListener('touchstart', e => { on = e.touches.length === 1 && (visualViewport?.scale ?? 1) < 1.05; x = e.touches[0].clientX; y = e.touches[0].clientY; }, { passive: true });
  box.addEventListener('touchmove', e => { if (e.touches.length > 1) on = false; }, { passive: true });
  box.addEventListener('touchend', e => {
    if (!on) return;
    on = false;
    const dx = e.changedTouches[0].clientX - x, dy = e.changedTouches[0].clientY - y;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) go(dx < 0 ? 1 : -1);
    else if (dy > 90 && dy > Math.abs(dx) * 1.5) close();
  }, { passive: true });
}
swipe($('#v-box'), d => View.go(d), () => View.close());

// ============================================================ LoRAs: Civitai durchsuchen, herunterladen, löschen
const Browser = {
  net: true, src: 'net', items: [], next: '', loaded: false, loading: false, req: 0, dls: [], seen: new Set(), m: null, v: null,
  // ---------- Buzz: Preise und Guthaben. Gekauft wird auf Civitai selbst (Programmen ist das dort gesperrt).
  prices: {}, buzz: null, buying: null,
  BOLT: '<svg class="bolt" viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 2 4 13.6h6.6L9.8 22 20 10h-7.3z"/></svg>',
  num: n => Number(n).toLocaleString('de-DE'),
  /* { until, price, was, blue, owned } oder null = kostenlos. Der Preis kommt mit loadPrices() nach. */
  offer(id, vid, paid) {
    const p = this.prices[id], o = p && vid in p ? p[vid] : paid;
    return o && !(o.until && Date.parse(o.until) < Date.now()) ? o : null;
  },
  tag(m) {
    const o = m.installed ? null : this.offer(m.id, m.vid, m.paid);
    return !o ? '' : o.owned ? '<em>✓ freigeschaltet</em>' : `<em class="bz">${this.BOLT}${o.price ? this.num(o.price) : 'Buzz'}</em>`;
  },
  async loadPrices(ids, fresh = false) {
    if (!(INFO.feat >= 2)) return;
    for (let i = 0; i < ids.length; i += 100) {
      const part = ids.slice(i, i + 100);
      try { Object.assign(this.prices, await api(`/api/browser/prices?ids=${part}${fresh ? '&fresh=true' : ''}`)); } catch (e) { if (fresh) throw e; return; }  // dann ohne Preis
      if (this.src !== 'own') part.forEach(id => { const m = this.items.find(x => x.id === id), b = $(`#b-grid button[data-id="${id}"]`); if (m && b) b.outerHTML = this.card(m); });
      if (this.m && part.includes(this.m.id)) this.act();
    }
  },
  buy(box, m, v, o) {
    const b = this.buzz, best = b?.login ? Math.max(b[b.pays], o.blue ? b.blue : 0) : 0;
    const own = !b ? '' : !b.login ? 'Den Preis siehst du, wenn du am PC bei Civitai angemeldet bist.' : !o.price ? ''
      : `Du hast ${this.num(b[b.pays])} ${b.pays === 'green' ? 'grüne' : 'gelbe'}${o.blue ? ` und ${this.num(b.blue)} blaue` : ''} Buzz${best >= o.price ? ', das reicht.' : `, es fehlen ${this.num(o.price - best)}.`}`;
    box.innerHTML = `<div class="buy"><div><b>${this.BOLT}${o.price ? `${this.num(o.price)} Buzz` : 'Kostet Buzz'}</b>${o.was > o.price ? `<s>${this.num(o.was)}</s>` : ''}</div>
      <p class="hint">${o.until ? `Ab ${new Date(o.until).toLocaleString('de-DE', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' })} Uhr kostenlos.` : 'Dauerhaft kostenpflichtig.'}${own ? '<br>' + own : ''}</p>
      <a class="btn primary big" id="b-buy" target="_blank" rel="noopener" href="${esc(m.url)}?modelVersionId=${v.id}">Auf Civitai freischalten</a>
      <button class="btn big" id="b-chk">Schon freigeschaltet?</button></div>`;
    $('#b-buy').onclick = () => { this.buying = v.id; };
    $('#b-chk').onclick = async e => {
      e.target.disabled = true; e.target.textContent = 'Prüfe …';
      try { if (!await this.recheck()) toast('Auf Civitai noch nicht freigeschaltet.'); } catch (x) { fail(x); this.act(); }
    };
    if (!b) api('/api/browser/buzz').then(r => { this.buzz = r; if (this.v === v) this.act(); }).catch(() => { /* ohne Guthaben */ });
  },
  /* Inzwischen auf Civitai gekauft? */
  async recheck() {
    const { m, v } = this;
    await this.loadPrices([m.id], true);
    const o = this.offer(m.id, v.id, v.paid);
    if (o && !o.owned) return false;
    this.buying = this.buzz = null;
    toast(`„${m.name}“ ist freigeschaltet`);
    return true;
  },
  /* Normal / 18+: eigene Wahl für dieses Gerät, bis dahin die vom PC. null: WAI Studio am PC kennt den Umschalter noch nicht */
  mode: () => INFO.nsfw == null ? null : S.nsfw ?? INFO.nsfw,
  enter() {
    this.poll();
    if (this.src !== 'net' || !this.loaded) this.load(true);
  },
  source(v) {
    this.src = v; this.items = []; $('#b-grid').innerHTML = '';
    $$('#b-src button').forEach(b => b.classList.toggle('on', b.dataset.v === v));
    $('#b-filt').hidden = v === 'marks';
    this.adult = this.mode();
    $('#b-nsfw').hidden = v === 'own' || this.adult == null;
    $$('#b-nsfw button').forEach(b => { const on = (b.dataset.v === '1') === this.adult; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
    ['#b-sort', '#b-period', '#b-who'].forEach(s => { $(s).hidden = v === 'own'; });
    $('#b-pay').hidden = v === 'own' || !(INFO.feat >= 2);
    if (tab === 'lora') this.load(true); else this.loaded = false;
  },
  async load(reset) {
    if (this.loading && !reset) return;
    const req = ++this.req, end = $('#b-end'), q = $('#b-q').value.trim();
    this.loading = true;
    if (reset) { if (this.src !== 'marks') this.items = []; this.next = ''; this.empty = 0; this.lastQ = q; }
    try {
      if (this.src === 'own') {
        end.textContent = '';
        if (Picker.list) this.own(); else { $('#b-grid').innerHTML = ''; end.textContent = 'Lade LoRAs …'; }
        await Picker.fetch();
        if (req === this.req) this.own();
        return;
      }
      if (this.src === 'marks') {
        if (!this.items.length) end.textContent = 'Lade Merkliste …';
        const r = await api('/api/browser/marks?nsfw=' + !!this.adult);
        if (req === this.req) { this.items = r.items; this.marked(); this.loadPrices(r.items.filter(m => m.paid !== null).map(m => m.id)); }
        return;
      }
      if (reset) { $('#b-grid').innerHTML = ''; end.textContent = 'Suche auf Civitai …'; }
      $('#b-period').disabled = !!q && $('#b-sort').value === 'Relevance';  // Civitai sucht dann immer im ganzen Zeitraum
      const r = await api('/api/browser?' + new URLSearchParams({ q, sort: $('#b-sort').value, period: $('#b-period').value, cat: $('#b-cat').value, creator: $('#b-who').value, cursor: this.next, nsfw: !!this.adult, pay: $('#b-pay').hidden ? '' : $('#b-pay').value }));
      if (req !== this.req) return;
      this.loaded = true; this.next = r.next || '';
      this.empty = r.items.length ? 0 : this.empty + 1;
      if (this.empty > 2) this.next = '';  // Civitai liefert manchmal nur noch leere Seiten
      const have = new Set(this.items.map(m => m.id)), add = r.items.filter(m => !have.has(m.id));
      this.items.push(...add);
      $('#b-grid').insertAdjacentHTML('beforeend', add.map(m => this.card(m)).join(''));
      this.loadPrices(add.filter(m => m.paid).map(m => m.id));
      this.creators(r.creators);
      end.textContent = this.next ? 'Lade weitere …' : this.items.length ? `${this.items.length} LoRAs` : 'Nichts gefunden.';
    } catch (e) { if (req === this.req) { end.textContent = ''; this.next = ''; this.loaded = this.items.length > 0; fail(e); } }
    finally { if (req === this.req) this.loading = false; }
    if (req === this.req && tab === 'lora' && this.next && end.getBoundingClientRect().top < innerHeight + 600) this.load();
  },
  own() {
    const cat = $('#b-cat').value;
    $('#b-grid').innerHTML = Picker.cards($('#b-q').value, l => !cat || (l.kind || 'sonstiges') === cat);
    $('#b-end').textContent = `${$$('#b-grid button').length} LoRAs`;
  },
  /* Merkliste, dieselbe wie am PC. Die Suche filtert hier nur. */
  marked() {
    const t = norm($('#b-q').value).split(/\s+/).filter(Boolean), hits = this.items.filter(m => t.every(x => norm(`${m.name} ${m.creator}`).includes(x)));
    $('#b-grid').innerHTML = hits.map(m => this.card(m)).join('');
    $('#b-end').textContent = hits.length ? `${hits.length} gemerkt` : this.items.length ? 'Nichts gefunden.' : 'Noch nichts gemerkt. Unter „Civitai“ auf einer LoRA 🔖 antippen.';
  },
  async toggleMark(id) {
    const all = [this.items.find(x => x.id === id), this.m].filter(x => x?.id === id), on = !all[0].marked;
    try { await api('/api/browser/mark', { model: id, on, nsfw: this.adult }); } catch (e) { return fail(e); }
    all.forEach(x => { x.marked = on; });
    const b = $(`#b-grid button[data-id="${id}"]`);
    if (b) $('.mk', b).outerHTML = this.mk(on);
    if (this.m?.id === id) this.markBtn();
    toast(on ? `🔖 „${all[0].name}“ gemerkt` : `„${all[0].name}“ aus der Merkliste entfernt`);
    if (this.src === 'marks') this.load(true);
  },
  mk: on => `<i class="star mk${on ? ' on' : ''}" role="button" aria-label="Merken" aria-pressed="${!!on}">🔖</i>`,
  markBtn() { const b = $('#b-mk'); b.textContent = this.m.marked ? '🔖 Gemerkt' : '🔖 Merken'; b.classList.toggle('on', this.m.marked); b.setAttribute('aria-pressed', !!this.m.marked); },
  card: m => `<button data-id="${m.id}" class="${m.img?.n ? 'n' : ''}"><div class="th">${img(m.img?.url, 'im')}${m.img ? '' : '<p>Kein Bild</p>'}${m.installed ? '<em>✓ installiert</em>' : Browser.tag(m)}${Browser.mk(m.marked)}</div><span>${esc(m.name)}</span><small>⬇&nbsp;${count(m.downs)} 👍&nbsp;${count(m.likes)}</small></button>`,
  /* Lieblings-Ersteller vom PC zur Auswahl; dazu der, dessen LoRAs gerade gezeigt werden */
  creators(list) {
    const s = $('#b-who'), v = s.value;
    s.innerHTML = '<option value="">Alle Ersteller</option>' + (v && !list.includes(v) ? `<option>${esc(v)}</option>` : '') + list.map(n => `<option value="${esc(n)}">★ ${esc(n)}</option>`).join('');
    s.value = v;
  },
  sheet(title) { $('#b-title').textContent = title; $('#b-body').innerHTML = ''; $('#b-sheet').hidden = false; $('#b-sheet').scrollTop = 0; document.body.style.overflow = 'hidden'; },
  close() { $('#b-sheet').hidden = true; $('#b-body').innerHTML = ''; document.body.style.overflow = ''; this.m = this.v = this.l = null; },
  /* LoRA von Civitai */
  async open(id) {
    const it = this.items.find(m => m.id === id);
    this.sheet(it.name);
    $('#b-body').innerHTML = '<p class="hint">Lade …</p>';
    try {
      const [m] = await Promise.all([api(`/api/browser/model?id=${id}&nsfw=${!!this.adult}`), Picker.list || Picker.fetch()]);
      if ($('#b-sheet').hidden || $('#b-title').textContent !== it.name) return;
      this.m = m; this.v = m.versions.find(v => v.id === it.vid) || m.versions[0];  // die Version, die auf der Karte steht
      this.detail();
      if (!this.prices[m.id] && m.versions.some(v => v.paid !== null)) this.loadPrices([m.id]);
    } catch (e) { this.close(); fail(e); }
  },
  detail() {
    const { m, v } = this;
    $('#b-body').innerHTML = `<div class="b-imgs">${v.imgs.map(i => `<img src="${esc(i.url)}" class="${i.n ? 'n' : ''}" loading="lazy" alt="">`).join('')}</div>
      <p class="hint">von <button class="lnk" id="b-cr">${esc(m.creator || '?')}</button> · ⬇ ${count(m.downs)} · 👍 ${count(m.likes)}<br>${esc(v.base)} · ${v.mb} MB</p>
      ${m.versions.length > 1 ? `<select id="b-ver" aria-label="Version">${m.versions.map((x, i) => `<option value="${i}" ${x === v ? 'selected' : ''}>${esc(x.name)}${x.installed ? ' ✓' : ''}</option>`).join('')}</select>` : ''}
      <div id="b-act"></div>
      <button class="btn big" id="b-mk"></button>
      ${v.words.length ? `<div class="card"><b>Trigger-Wörter</b><p>${v.words.map(esc).join('<br>')}</p></div>` : ''}
      ${v.desc ? `<details class="card"><summary>Beschreibung</summary><p>${esc(v.desc)}</p></details>` : ''}`;
    if ($('#b-ver')) $('#b-ver').onchange = e => { this.v = m.versions[+e.target.value]; this.detail(); };
    $('#b-mk').onclick = () => this.toggleMark(m.id); this.markBtn();
    $('#b-cr').onclick = () => { if (!m.creator) return; this.close(); const s = $('#b-who'); s.append(new Option(m.creator, m.creator)); s.value = m.creator; $('#b-q').value = ''; scrollTo(0, 0); if (this.src === 'net') this.load(true); else this.source('net'); };
    $$('.b-imgs .n').forEach(i => { i.onclick = () => i.classList.remove('n'); });
    this.act();
  },
  /* Installierte LoRA */
  local(l) {
    this.sheet(l.title);
    this.l = l;
    $('#b-body').innerHTML = `${l.preview ? `<div class="b-imgs"><img src="${esc(l.preview)}&big=1" alt=""></div>` : ''}<p class="hint">${esc(l.name)}<br>${l.mb} MB</p><div id="b-act"></div>
      ${l.words ? `<div class="card"><b>Trigger-Wörter</b><p>${esc(l.words)}</p></div>` : ''}`;
    this.act();
  },
  /* Knöpfe je nach Zustand: herunterladen, läuft gerade, installiert */
  act() {
    const box = $('#b-act'), v = this.v;
    if (!box) return;
    const l = this.l || Picker.list?.find(x => x.vid === v.id), d = v && this.dls.find(x => x.vid === v.id);
    if (d) box.innerHTML = this.bar(d);
    else if (l) {
      box.innerHTML = `<button class="btn primary big" id="b-use">Im Prompt verwenden</button>${can('del_loras') && l.fav != null ? '<button class="btn danger big" id="b-del">Löschen</button>' : ''}`;
      $('#b-use').onclick = () => { if (!S.loras.some(x => x.name === l.name)) addLora(l); this.close(); show('gen'); scrollTo(0, 0); };
      if ($('#b-del')) $('#b-del').onclick = () => this.del(l);
    } else if (v.installed) box.innerHTML = '<p class="hint">✓ Installiert</p>';
    else if (this.offer(this.m.id, v.id, v.paid) && !this.offer(this.m.id, v.id, v.paid).owned) this.buy(box, this.m, v, this.offer(this.m.id, v.id, v.paid));
    else {
      box.innerHTML = `<button class="btn primary big" id="b-get">Herunterladen (${v.mb} MB)</button>`;
      $('#b-get').onclick = async e => {
        e.target.disabled = true; e.target.textContent = 'Starte …';
        try { this.seen.add((await api('/api/browser/download', { model: this.m.id, version: v.id, nsfw: this.adult })).id); await this.poll(); } catch (x) { fail(x); this.act(); }
      };
    }
  },
  async del(l) {
    if (!await ask(`„${l.title}“ löschen? Die Datei kommt in den Papierkorb des PCs.`, 'Löschen')) return;
    try { await api('/api/loras/delete', { name: l.name }); } catch (e) { return fail(e); }
    Picker.list = Picker.list.filter(x => x.name !== l.name);
    dropLora(l.name);
    this.mark(l.vid, false);
    toast(`„${l.title}“ gelöscht`);
    if (this.l) this.close(); else this.act();
    if (this.src === 'own') this.own();
  },
  /* „installiert“ in Liste und Detailansicht nachziehen */
  mark(vid, on) {
    const v = this.m?.versions.find(x => x.id === vid);
    if (!v) return;
    v.installed = on;
    const it = this.items.find(x => x.id === this.m.id), b = $(`#b-grid button[data-id="${this.m.id}"]`);
    if (it) it.installed = this.m.versions.some(x => x.installed);
    if (it && b) b.outerHTML = this.card(it);
  },
  // ---------- Downloads: fragt nur nach, solange einer läuft
  bar: d => `<div class="job"><div>${esc(d.title)}<small>${d.status === 'lädt' ? `${d.pct} %${d.speed ? ` · ${(d.speed / 1e6).toFixed(1).replace('.', ',')} MB/s` : ''}` : d.status === 'analysiere' ? 'wird eingerichtet …' : esc(d.status) + ' …'}</small><div class="pbar"><i style="width:${d.pct}%"></i></div></div><button class="btn small" data-x="${esc(d.id)}">Abbrechen</button></div>`,
  async poll() {
    clearTimeout(this.pt);
    if (document.hidden || !can('browser')) return;
    let r;
    try { r = await api('/api/browser/downloads'); } catch { if (this.dls.length) this.pt = setTimeout(() => this.poll(), 4000); return; }
    this.dls = r.filter(d => d.run);
    this.dls.forEach(d => this.seen.add(d.id));
    const done = r.filter(d => !d.run && this.seen.delete(d.id));  // seit dem letzten Mal fertig geworden
    if (done.length) {
      try { await Picker.fetch(); } catch { /* beim nächsten Öffnen */ }
      done.forEach(d => {
        if (d.status === 'fertig') { this.mark(d.vid, true); toast(`„${d.title}“ ist installiert`); }
        else if (d.status === 'fehler') toast(`${d.title}: ${d.error}`, true);
      });
      if (this.src === 'own' && tab === 'lora') this.own();
    }
    $('#b-dl').innerHTML = this.dls.length ? `<div class="card">${this.dls.map(this.bar).join('')}</div>` : '';
    if (this.v && (done.length || this.dls.length)) this.act();
    clearTimeout(this.pt);
    if (this.dls.length) this.pt = setTimeout(() => this.poll(), 1500);
  },
};
$$('#b-src button').forEach(b => { b.onclick = () => { if (Browser.src !== b.dataset.v) { scrollTo(0, 0); Browser.source(b.dataset.v); } }; });
$$('#b-nsfw button').forEach(b => { b.onclick = () => { const on = b.dataset.v === '1'; if (Browser.adult !== on) { S.nsfw = on; save(); scrollTo(0, 0); Browser.source(Browser.src); } }; });
$('#b-q').oninput = () => { clearTimeout(Browser.t); if (Browser.src === 'own') Browser.t = setTimeout(() => Picker.list && Browser.own(), 150); else if (Browser.src === 'marks') Browser.marked(); else if (!$('#b-q').value) Browser.load(true); };
$('#b-q').onkeydown = e => { if (e.key === 'Enter') { e.target.blur(); if (Browser.src === 'net' && Browser.lastQ !== e.target.value.trim()) Browser.load(true); } };
$('#b-q').onchange = e => { if (Browser.src === 'net' && Browser.lastQ !== e.target.value.trim()) Browser.load(true); };
$('#b-cat').onchange = () => { if (Browser.src === 'own') Browser.own(); else Browser.load(true); };
['#b-sort', '#b-period', '#b-who', '#b-pay'].forEach(s => { $(s).onchange = () => Browser.load(true); });
$('#b-x').onclick = () => Browser.close();
$('#b-grid').onclick = e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (e.target.closest('.star')) return b.dataset.id ? Browser.toggleMark(+b.dataset.id) : favLora(b.dataset.n);
  if (b.dataset.id) Browser.open(+b.dataset.id); else Browser.local(Picker.list.find(l => l.name === b.dataset.n));
};
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-x]');
  if (!b) return;
  b.disabled = true;
  try { await api('/api/browser/cancel', { id: b.dataset.x }); toast('Wird abgebrochen'); } catch (x) { fail(x); }
});
new IntersectionObserver(x => { if (x[0].isIntersecting && tab === 'lora' && Browser.src === 'net' && Browser.next) Browser.load(); }, { rootMargin: '600px' }).observe($('#b-end'));

// ============================================================ Was läuft gerade am PC?
const Jobs = {
  async poll() {
    clearTimeout(this.t);
    if (tab !== 'more' || document.hidden) return;
    try { INFO = await api('/api/state'); this.draw(); perms(); } catch (e) { fail(e); if (e.status === 401) return; }
    clearTimeout(this.t);
    this.t = setTimeout(() => this.poll(), 2500);
  },
  draw() {
    $('#jobs').innerHTML = INFO.jobs.map(j => `<div class="job"><div>${esc(j.kind)}${j.remote ? ' vom Handy' : ''}<small>${j.status === 'wartet' ? 'wartet' : `${Math.round(100 * j.step / Math.max(1, j.total))} % · ${esc(j.message)}`}</small></div>
      <button class="btn small" data-id="${esc(j.id)}">Abbrechen</button></div>`).join('') || '<span class="hint">Nichts – der PC ist frei.</span>';
    $$('#jobs button').forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { await api(`/api/jobs/${b.dataset.id}/cancel`, {}); toast('Wird abgebrochen'); } catch (e) { fail(e); }
    });
  },
};

// ============================================================ Navigation
let tab = 'gen';
function show(t) {
  if (t === tab) {
    if (t === 'gal' && scrollY < 5) Gal.load(true);  // schon ganz oben: neu laden
    return scrollTo({ top: 0, behavior: 'smooth' });
  }
  TagAC.close();
  show.pos = { ...show.pos, [tab]: scrollY };
  tab = t;
  $$('.tab').forEach(s => s.classList.toggle('active', s.id === 'tab-' + t));
  $$('#nav button').forEach(b => b.classList.toggle('active', b.dataset.tab === t));
  scrollTo(0, show.pos[t] || 0);
  if (t === 'gal' && (Gal.stale || !show.pos.gal)) Gal.load(true);  // oben angefangen: auch neue Bilder vom PC zeigen
  if (t === 'more') Jobs.poll();
  if (t === 'lora') Browser.enter();
  Gal.live(); Gal.bar(); Chat.wake();
}
$$('#nav button').forEach(b => { b.onclick = () => show(b.dataset.tab); });

// ============================================================ Meldungen
const UA = navigator.userAgent, IOS = /iPhone|iPad|iPod/.test(UA) || (/Macintosh/.test(UA) && navigator.maxTouchPoints > 1);
const IS_APP = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
const Push = {
  key: '', want: {},  // want: was dieses Handy wissen will (images, pc, chat, quiet). Angemeldet ist es, solange images oder chat an ist
  /* Warum es hier (noch) nicht geht – oder null */
  blocked() {
    if (!isSecureContext) return INFO.https && !INFO.https.startsWith(location.origin)
      ? `Geht nur über die neue Adresse: <a href="${esc(INFO.https)}">${esc(INFO.https.replace('https://', ''))}</a>. Dort neu als App hinzufügen.`
      : 'Zuerst am PC unter Einstellungen → Handy „Meldungen aufs Handy“ einschalten.';
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) return IOS && !IS_APP ? 'Zuerst als App hinzufügen und dann dort einschalten.' : 'Dieser Browser kann das nicht.';
    if (Notification.permission === 'denied') return 'Am Handy gesperrt. In den Einstellungen des Handys Mitteilungen für WAI Studio erlauben.';
    return null;
  },
  draw() {
    const why = this.blocked(), w = this.want;
    $('#push').disabled = $('#push-chat').disabled = !!why; $('#push').checked = !!w.images;
    $('#push-hint').innerHTML = why || 'Kommt, wenn die App zu oder im Hintergrund ist.';
    $('.push-pc').hidden = !w.images; $('#push-pc').checked = !!w.pc;
    $('.push-on').hidden = !w.images && !(w.chat && can('chat'));
    Chat.pushRow();
  },
  async init() {
    this.want = {}; this.draw();
    if (this.blocked()) return;
    try {
      const r = await api('/api/push'), sub = await (await this.worker()).pushManager.getSubscription();
      const on = r.on && !!sub && Notification.permission === 'granted';
      this.key = r.key; this.want = { images: on && r.images !== false, pc: on && r.pc, chat: on && r.chat, quiet: r.quiet };
      this.draw();
      if (on) await this.send(sub);  // Kennung kann sich geändert haben
    } catch (e) { fail(e); }
  },
  /* Schalter umgelegt */
  async set(change) {
    const old = this.want, w = this.want = { ...old, ...change };
    if (!w.images) w.pc = false;  // gehört zu den Bildern
    ['#push', '#push-pc', '#push-chat'].forEach(s => { $(s).disabled = true; });  // eins nach dem anderen
    try {
      const sub = (old.images || old.chat) && await (await this.worker()).pushManager.getSubscription();
      if (!w.images && !w.chat) await this.disable(); else if (sub) await this.send(sub); else await this.enable();
    } catch (e) { this.want = old; if (e.status || e.offline) fail(e); else toast('Nicht geändert: ' + e.message, true); }
    $('#push-pc').disabled = false; this.draw();
  },
  async worker() { await navigator.serviceWorker.register('/sw.js'); return navigator.serviceWorker.ready; },
  send: sub => api('/api/push', { sub: sub.toJSON(), ...Push.want }),
  async enable() {
    if (await Notification.requestPermission() !== 'granted') { this.want = { quiet: this.want.quiet }; return; }  // zuerst: iOS verlangt das direkt nach dem Antippen
    const pm = (await this.worker()).pushManager;
    if (!this.key) this.key = (await api('/api/push')).key;
    const raw = Uint8Array.from(atob(this.key.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
    const old = await pm.getSubscription();
    if (old) await old.unsubscribe();  // evtl. noch mit dem Schlüssel eines früheren PCs
    await this.send(await pm.subscribe({ userVisibleOnly: true, applicationServerKey: raw }));
  },
  async disable() {
    await api('/api/push/off', {});
    await (await (await this.worker()).pushManager.getSubscription())?.unsubscribe();
  },
};
$('#push').onchange = e => Push.set({ images: e.target.checked });
$('#push-pc').onchange = e => Push.set({ pc: e.target.checked });
$('#push-test').onclick = async e => {
  const b = e.currentTarget;
  b.disabled = true;
  try { await api('/api/push/test', {}); } catch (x) { fail(x); }
  b.disabled = false;
};

// ============================================================ Als App hinzufügen
/* iOS lässt keine Seite das Symbol selbst anlegen – daher eine Anleitung. Android kann es über HTTPS: Chrome meldet
   sich dann mit „beforeinstallprompt“, und statt der Anleitung gibt es einen Knopf. Beim ersten Besuch von allein: noch vor der Anmeldung, denn die fertige App hat eine eigene. */
{
  const ua = UA, ios = IOS, isApp = IS_APP;
  const phone = ios || /Android/.test(ua), box = $('#inst');
  $$('ol', box).forEach(o => { o.hidden = o.dataset.os !== (ios ? 'ios' : 'android'); });
  $('#inst-where').textContent = /CriOS/.test(ua) ? 'In Chrome oben rechts in der Adresszeile.' : /iPad|Macintosh/.test(ua) ? 'In Safari oben rechts.'
    : 'In Safari unten in der Leiste. Kein Teilen-Symbol zu sehen? Dann zuerst auf ••• tippen.';
  $('#inst-row').hidden = isApp || !phone;
  $('#inst-open').onclick = () => { box.hidden = false; box.scrollTop = 0; };
  $('#inst-x').onclick = () => { box.hidden = true; try { localStorage.setItem('wai-m-inst', '1'); } catch { /* egal */ } };
  box.hidden = isApp || !phone || localStorage.getItem('wai-m-inst') === '1';
  let ask = null;
  const button = on => { $('#inst-go').hidden = !on; $('#inst-after').hidden = on; $('ol[data-os=android]', box).hidden = on || ios; };
  addEventListener('beforeinstallprompt', e => { e.preventDefault(); ask = e; button(true); });
  $('#inst-go').onclick = async () => {
    const a = ask;
    ask = null; button(false);  // Chrome erlaubt die Nachfrage nur einmal – danach bleibt die Anleitung
    await a.prompt();
    if ((await a.userChoice).outcome === 'accepted') { $('#inst-x').click(); $('#inst-row').hidden = true; toast('WAI Studio liegt gleich bei deinen Apps.'); }
  };
}

if (CACHED) Off.start(); else boot();
if (document.readyState === 'complete') Off.keep(); else addEventListener('load', () => Off.keep());
