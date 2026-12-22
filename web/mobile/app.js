/* WAI Studio – Oberfläche fürs Handy. Server dazu: app/mobile.py */
'use strict';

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

async function api(path, body) {
  let r;
  try {
    r = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch { throw Object.assign(new Error('PC nicht erreichbar. Läuft WAI Studio, und ist Tailscale am Handy an?'), { offline: true }); }
  const d = await r.json().catch(() => null);
  if (r.ok) return d;
  if (r.status === 401 && path !== '/api/login') document.body.className = 'out';
  const e = new Error((typeof d?.detail === 'string' && d.detail) || 'Fehler ' + r.status);
  e.status = r.status;
  throw e;
}
const fail = e => { if (e.status !== 401) toast(e.message, true); };

// ============================================================ Gemerkter Stand (nur auf diesem Handy)
const DEF = { prompt: '', negative: null, quality: true, style: -1, sampler: 'Euler a', steps: 28, cfg: 6, seed: '', w: 832, h: 1216, batch: 1,
  hires: false, hscale: 1.5, hden: 0.4, hsteps: 15, loras: [], results: [], sel: 0, job: null, blur: true };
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
  document.body.className = 'out';
};

async function boot() {
  try { INFO = await api('/api/state'); }
  catch (e) {
    if (e.status === 401) return;
    document.body.className = 'out';
    $('#login-err').textContent = e.message;
    return;
  }
  document.body.className = S.blur ? 'blur' : '';
  $('#style').innerHTML = '<option value="-1">Keiner</option>' + INFO.styles.map((n, i) => `<option value="${i}">${esc(n)}</option>`).join('');
  $('#sampler').innerHTML = INFO.samplers.map(n => `<option>${esc(n)}</option>`).join('');
  $('#about').textContent = `WAI Studio ${INFO.version} · ${INFO.model || 'kein Modell'}`;
  fill(); drawResults(); follow(); Push.init();
}

// ============================================================ Formular
function fill() {
  if (S.negative == null) S.negative = INFO.negative;
  if (S.style >= INFO.styles.length) S.style = -1;
  if (!INFO.samplers.includes(S.sampler)) S.sampler = INFO.samplers[0];
  ['prompt', 'negative', 'style', 'sampler', 'steps', 'cfg', 'seed'].forEach(k => { $('#' + k).value = S[k]; });
  ['hscale', 'hden', 'hsteps'].forEach(k => { $('#' + k).value = S[k]; });
  $('#hires').checked = S.hires; $('#quality').checked = S.quality; $('#blur').checked = S.blur;
  labels(); drawLoras();
  if ($('#de').textContent) German.show();
}
function labels() {
  const de = v => String(v).replace('.', ','), snap = v => Math.round(v / 64) * 64;
  $('#steps-n').textContent = S.steps; $('#cfg-n').textContent = de(S.cfg);
  $('#hscale-n').textContent = '×' + de(S.hscale); $('#hden-n').textContent = de(S.hden); $('#hsteps-n').textContent = S.hsteps;
  $$('.hr').forEach(e => { e.classList.toggle('off', !S.hires); $('input', e).disabled = !S.hires; });
  $('#hires-state').textContent = S.hires ? `an, ×${de(S.hscale)}` : 'aus';
  $('#hires-hint').textContent = S.hires ? `Ergebnis etwa ${snap(S.w * S.hscale)} × ${snap(S.h * S.hscale)}, dauert länger.` : 'Größer und schärfer, dauert länger.';
  $$('#size button').forEach(b => b.classList.toggle('on', +b.dataset.w === S.w && +b.dataset.h === S.h));
  $$('#batch button').forEach(b => b.classList.toggle('on', +b.dataset.v === S.batch));
}
['prompt', 'negative', 'seed', 'sampler'].forEach(k => { $('#' + k).oninput = e => { S[k] = e.target.value; save(); }; });
['steps', 'cfg', 'style', 'hscale', 'hden', 'hsteps'].forEach(k => { $('#' + k).oninput = e => { S[k] = +e.target.value; labels(); save(); }; });
$('#hires').onchange = e => { S.hires = e.target.checked; labels(); save(); };
$('#quality').onchange = e => { S.quality = e.target.checked; save(); };
$('#blur').onchange = e => { S.blur = e.target.checked; document.body.classList.toggle('blur', S.blur); save(); };
$('#seed-x').onclick = () => { S.seed = $('#seed').value = ''; save(); };
$$('#size button').forEach(b => b.onclick = () => { S.w = +b.dataset.w; S.h = +b.dataset.h; labels(); save(); });
$$('#batch button').forEach(b => b.onclick = () => { S.batch = +b.dataset.v; labels(); save(); });
$('#clear-prompt').onclick = () => {
  const old = { prompt: S.prompt, loras: S.loras };
  if (!old.prompt && !old.loras.length) return;
  setPrompt(''); S.loras = []; drawLoras(); save();
  $('#clear-prompt').textContent = 'Rückgängig';
  const back = $('#clear-prompt').onclick;
  const reset = () => { $('#clear-prompt').textContent = 'Leeren'; $('#clear-prompt').onclick = back; clearTimeout(t); };
  const t = setTimeout(reset, 6000);
  $('#clear-prompt').onclick = () => { setPrompt(old.prompt); S.loras = old.loras; drawLoras(); save(); reset(); };
};

// ============================================================ Prompt & LoRAs
const norm = t => t.trim().toLowerCase().replace(/_/g, ' ');
const split = t => t.split(',').map(x => x.trim()).filter(Boolean);
function setPrompt(t) { S.prompt = $('#prompt').value = t; save(); if ($('#de').textContent) German.show(); }
/* Zeile „🇩🇪 …“ unter dem Prompt: was die Tags auf Deutsch heißen (wie am PC) */
const German = {
  cache: new Map(),
  show() {
    clearTimeout(this.t);
    this.t = setTimeout(async () => {
      const tags = split(S.prompt.replace(/\n/g, ',')), need = tags.filter(t => !this.cache.has(t));
      if (need.length) {
        try { const r = await api('/api/tags/german', { tags: need }); need.forEach(t => this.cache.set(t, r[t] || null)); } catch { return; }
      }
      const de = split(S.prompt.replace(/\n/g, ',')).map(t => this.cache.get(t)).filter(Boolean);
      $('#de').textContent = de.length ? '🇩🇪 ' + de.join(' · ') : '';
    }, 250);
  },
};
['focus', 'input'].forEach(e => $('#prompt').addEventListener(e, () => German.show()));
/* Tags vorne einfügen, ohne vorhandene zu verdoppeln; Ergebnis: was wirklich neu dazukam */
function addTags(tags) {
  const have = new Set(split(S.prompt).map(norm)), add = [];
  tags.flatMap(split).forEach(t => { if (!have.has(norm(t))) { have.add(norm(t)); add.push(t); } });
  if (add.length) setPrompt([...add, S.prompt.trim()].filter(Boolean).join(', '));
  return add;
}
function removeTags(tags) {
  const del = new Set(tags.map(norm));
  if (del.size) setPrompt(split(S.prompt).filter(t => !del.has(norm(t))).join(', '));
}

const img = (src, cls) => src ? `<img class="${cls}" src="${esc(src)}" loading="lazy" alt="">` : `<div class="${cls} ph"></div>`;
const star = l => l.fav == null ? '' : `<i class="star${l.fav ? ' on' : ''}" role="button" aria-label="Favorit" aria-pressed="${!!l.fav}">${l.fav ? '★' : '☆'}</i>`;
async function favLora(name) {
  const all = [...(Picker.list || []), ...S.loras].filter(l => l.name === name), on = !all[0].fav;
  try { await api('/api/loras/favorite', { name, on }); } catch (e) { return fail(e); }
  all.forEach(l => { l.fav = on; });
  drawLoras(); save();
  const b = $(`#l-grid button[data-n="${CSS.escape(name)}"]`);  // Karte bleibt an ihrem Platz, neu sortiert wird beim nächsten Öffnen
  if (b) { b.classList.toggle('f', on); $('.star', b).outerHTML = star(all[0]); }
  toast(on ? `„${all[0].title}“ ist jetzt Favorit` : `„${all[0].title}“ ist kein Favorit mehr`);
}
function drawLoras() {
  $('#loras').innerHTML = S.loras.map((l, i) => `<div class="lora" data-i="${i}">${img(l.preview, '')}
    <div class="nm">${star(l)}${esc(l.title)}</div>
    <div class="w"><input type="range" min="0" max="1.5" step="0.05" value="${l.weight}" aria-label="Gewicht"><span>${l.weight.toFixed(2)}</span></div>
    <button class="x" aria-label="LoRA entfernen">✕</button></div>`).join('');
  $$('.lora').forEach(el => {
    const l = S.loras[+el.dataset.i];
    $('input', el).oninput = e => { l.weight = +e.target.value; $('.w span', el).textContent = l.weight.toFixed(2); save(); };
    $('.x', el).onclick = () => dropLora(l.name);
    if ($('.star', el)) $('.star', el).onclick = () => favLora(l.name);
  });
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
  S.loras.push(e); drawLoras(); save();
  try {
    const a = await api('/api/loras/activation?name=' + encodeURIComponent(l.name));
    if (!S.loras.includes(e)) return;  // inzwischen wieder entfernt
    e.inserted = addTags(a.tags);
    if (a.weight != null) e.weight = Math.min(1.5, Math.max(0, a.weight));
    drawLoras(); save();
  } catch (x) { fail(x); }
}

const Picker = {
  list: null, fav: false,
  async open() {
    $('#sheet').hidden = false; document.body.style.overflow = 'hidden';
    if (!this.list) $('#l-grid').innerHTML = '<p class="hint">Lade LoRAs …</p>';
    else this.draw();
    try { this.list = await api('/api/loras'); } catch (e) { fail(e); if (!this.list) this.close(); return; }
    S.loras.forEach(l => { l.fav = this.list.find(x => x.name === l.name)?.fav; });  // am PC inzwischen geändert?
    drawLoras(); save();
    if (!$('#sheet').hidden) this.draw();
  },
  close() { $('#sheet').hidden = true; document.body.style.overflow = ''; },
  draw() {
    const terms = norm($('#l-q').value).split(/\s+/).filter(Boolean), on = new Set(S.loras.map(l => l.name));
    const hits = this.list.filter(l => (!this.fav || l.fav) && terms.every(t => norm(`${l.title} ${l.name} ${l.words}`).includes(t)))
      .sort((a, b) => b.fav - a.fav || b.added - a.added);
    $('#l-grid').innerHTML = hits.length ? hits.map(l => `<button data-n="${esc(l.name)}" class="${l.fav ? 'f ' : ''}${on.has(l.name) ? 'on' : ''}"><div class="th">${img(l.preview, 'im')}${star(l)}</div><span>${esc(l.title)}</span></button>`).join('')
      : '<p class="hint">Keine passende LoRA gefunden.</p>';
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
    ['#prompt', '#negative'].forEach(s => {
      const ta = $(s);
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
    clearTimeout(this.t);
    const tk = this.mute ? null : this.token(ta);
    if (!tk) return this.close();
    this.t = setTimeout(async () => {
      const q = tk.text.toLowerCase();
      let r = this.cache.get(q);
      if (!r) {
        try { r = await api('/api/tags?q=' + encodeURIComponent(q)); } catch { return; }
        if (this.cache.size > 300) this.cache.clear();
        this.cache.set(q, r);
      }
      if (document.activeElement !== ta || this.token(ta)?.text !== tk.text) return;  // inzwischen weitergetippt
      this.ta = ta; this.idx = 0;
      this.items = r.filter(x => tagKey(x.tag) !== tagKey(tk.text) || r.length > 1);
      this.draw();
    }, 100);
  },
  /* Tags, die schon im selben Feld stehen – ohne den, der gerade getippt wird */
  have(tk) {
    const v = this.ta.value;
    return new Set((v.slice(0, tk.start) + ',' + v.slice(tk.end)).split(/[,\n|{}]/).map(tagKey));
  },
  draw() {
    const tk = this.items.length && this.token(this.ta);
    if (!tk) return this.close();
    const have = this.have(tk);
    $('#ac').innerHTML = this.items.map((x, i) => {
      const dup = have.has(tagKey(x.tag));
      return `<div class="ac-it${i === this.idx ? ' on' : ''}${dup ? ' dup' : ''}" role="option" data-i="${i}"><span class="t">${esc(x.tag)}${x.alias ? `<small>← ${esc(x.alias)}</small>` : ''}${x.de ? `<small>${esc(x.de)}</small>` : ''}</span>
        ${dup ? '<em>✓ schon im Prompt</em>' : ''}${this.CAT[x.cat] ? `<b class="c-${x.cat}">${this.CAT[x.cat]}</b>` : ''}${x.count ? `<span class="n">${count(x.count)}</span>` : ''}</div>`;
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
    const v = ta.value, dup = this.have(tk).has(tagKey(x.tag));
    const open = /[([{|]\s*$/.test(v.slice(0, tk.start)), shut = /^\s*[:)\]}|]/.test(v.slice(tk.end));
    this.close();
    let { start, end } = tk, put;
    if (dup && !open && !shut) {  // steht schon da: den getippten Rest samt Komma wieder herausnehmen
      put = ''; end += v.slice(end).match(/^\s*,?[ \t]*/)[0].length;
      toast(`„${x.tag}“ steht schon im Prompt`);
    } else {
      put = x.cat === 'lora' ? x.tag : x.tag.replace(/[()]/g, '\\$&');
      if (!/^\s*[,:)\]}|]/.test(v.slice(end))) { put += ', '; end += v.slice(end).match(/^[ \t]*/)[0].length; }  // vor „:1.2)“ kein Komma
    }
    ta.focus();
    ta.setRangeText(put, start, end, 'end');
    this.mute = true;
    ta.dispatchEvent(new Event('input'));  // merken wie getippt, aber ohne neue Vorschläge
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
    const r = await api('/api/generate', { prompt: S.prompt, negative: S.negative, quality: S.quality, style: S.style, sampler: S.sampler,
      steps: S.steps, cfg: S.cfg, seed: seed ? +seed : -1, width: S.w, height: S.h, batch: S.batch,
      hires: S.hires ? { scale: S.hscale, denoise: S.hden, steps: S.hsteps } : null,
      loras: S.loras.map(l => ({ name: l.name, weight: l.weight, inserted: l.inserted })) });
    S.job = r.job_id; save();
    scrollTo({ top: 0, behavior: 'smooth' });
    follow();
  } catch (e) { fail(e); }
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
document.addEventListener('visibilitychange', () => { if (!document.hidden && !document.body.className.includes('out')) { follow(); if (tab === 'more') Jobs.poll(); Gal.live(); } });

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
    box.innerHTML = `<img src="/outputs/${esc(enc(pathOf(r)))}" alt="Ergebnis"><button class="btn small keep" ${unsaved(r) ? '' : 'disabled'}>${unsaved(r) ? '💾 In Galerie' : '✓ In der Galerie'}</button>`;
    $('img', box).onclick = () => View.open(S.results.map(x => ({ path: pathOf(x), res: x })), S.results.indexOf(r));
    $('img', box).onerror = () => gone(r);
    $('.keep', box).onclick = () => keep(r);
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
        const sel = $('#gal-album'), v = sel.value;
        sel.innerHTML = '<option value="">Alle Alben</option>' + r.albums.map(a => `<option value="${esc(a.name)}">${esc(a.name)} (${a.n})</option>`).join('');
        sel.value = v; sel.hidden = !r.albums.length;
      }
      this.total = r.total;
      this.append(r.items);
      $('#gal-end').textContent = this.total ? (this.items.length < this.total ? 'Lade weitere …' : `${this.total} Bilder`) : 'Keine Bilder gefunden.';
    } catch (e) { if (req === this.req) { this.stale = true; $('#gal-end').textContent = ''; fail(e); } }
    finally { if (req === this.req) this.loading = false; }
    // Ist das Ende noch zu sehen (großer Bildschirm), gleich weiterladen – der Beobachter meldet sich nur bei Änderungen
    if (req === this.req && this.items.length < this.total && !this.stale && $('#gal-end').getBoundingClientRect().top < innerHeight + 600) this.load();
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
  /* Läuft nur, solange die Galerie zu sehen ist */
  async live() {
    clearTimeout(this.lt);
    if (tab !== 'gal' || document.hidden || document.body.className.includes('out')) return;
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
$('#grid').onclick = e => { const b = e.target.closest('button'); if (b) View.open(Gal.items, Gal.items.findIndex(x => x.path === b.dataset.p)); };
$('#gal-q').oninput = () => { clearTimeout(Gal.t); Gal.t = setTimeout(() => Gal.load(true), 350); };
$('#gal-fav').onclick = e => { Gal.fav = !Gal.fav; e.currentTarget.setAttribute('aria-pressed', Gal.fav); Gal.load(true); };
$('#gal-album').onchange = () => Gal.load(true);
new IntersectionObserver(x => { if (x[0].isIntersecting && tab === 'gal' && Gal.items.length && Gal.items.length < Gal.total) Gal.load(); }, { rootMargin: '600px' }).observe($('#gal-end'));

// ============================================================ Bild groß
const View = {
  list: [], i: 0, info: null,
  open(list, i) { this.list = list; this.i = i; $('#view').hidden = false; $('#v-panel').hidden = true; document.body.style.overflow = 'hidden'; this.draw(); },
  close() { $('#view').hidden = true; $('#v-img').removeAttribute('src'); document.body.style.overflow = ''; if (tab === 'gen') drawResults(); },
  go(d) { const n = this.i + d; if (n < 0 || n >= this.list.length) return; this.i = n; this.draw(); if (n > this.list.length - 5 && this.list === Gal.items && this.list.length < Gal.total) Gal.load(); },
  get cur() { return this.list[this.i]; },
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
    const it = this.cur, b = $('#v-main');
    b.disabled = !!it.res && !unsaved(it.res);
    b.textContent = it.res ? (unsaved(it.res) ? '💾 In Galerie' : '✓ In der Galerie') : it.fav ? '★ Favorit' : '☆ Favorit';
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
    S.prompt = u ? u.prompt : r.prompt; S.negative = (u ? u.negative : r.negative) ?? '';
    S.quality = u ? !!u.quality : false; S.style = u && /^\d+$/.test(u.style) && +u.style < INFO.styles.length ? +u.style : -1;
    if (INFO.samplers.includes(r.sampler)) S.sampler = r.sampler;
    if (r.steps) S.steps = Math.min(50, Math.max(10, r.steps));
    if (r.cfg) S.cfg = Math.min(12, r.cfg);
    if (r.seed != null) S.seed = String(r.seed);
    S.hires = !!r.hires;
    if (r.hires) { S.hscale = +r.hires.scale || 1.5; S.hden = +r.hires.denoise || 0.4; S.hsteps = +r.hires.steps || 15; }
    if (r.width && r.height) { const q = r.width / r.height; [S.w, S.h] = q > 1.1 ? [1216, 832] : q < 0.9 ? [832, 1216] : [1024, 1024]; }
    const all = Picker.list || (r.loras.length ? Picker.list = await api('/api/loras') : []);
    const missing = [];
    S.loras = r.loras.flatMap(l => {
      const m = all.find(x => x.name === l.name);
      if (!m) { missing.push(l.name); return []; }
      return [{ name: m.name, title: m.title, preview: m.preview, fav: m.fav, weight: +l.weight || 0, inserted: l.inserted || [] }];
    });
    save(); fill(); View.close(); show('gen');
    toast(missing.length ? 'Übernommen, nicht installiert: ' + missing.join(', ') : 'Einstellungen übernommen', !!missing.length);
  } catch (e) { fail(e); }
};
{ // Wischen: links/rechts blättern, nach unten schließen. Mit zwei Fingern oder im Zoom bleibt die Geste beim System.
  let x = 0, y = 0, on = false;
  const box = $('#v-box');
  box.addEventListener('touchstart', e => { on = e.touches.length === 1 && (visualViewport?.scale ?? 1) < 1.05; x = e.touches[0].clientX; y = e.touches[0].clientY; }, { passive: true });
  box.addEventListener('touchmove', e => { if (e.touches.length > 1) on = false; }, { passive: true });
  box.addEventListener('touchend', e => {
    if (!on) return;
    on = false;
    const dx = e.changedTouches[0].clientX - x, dy = e.changedTouches[0].clientY - y;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) View.go(dx < 0 ? 1 : -1);
    else if (dy > 90 && dy > Math.abs(dx) * 1.5) View.close();
  }, { passive: true });
}

// ============================================================ Was läuft gerade am PC?
const Jobs = {
  async poll() {
    clearTimeout(this.t);
    if (tab !== 'more' || document.hidden) return;
    try { INFO = await api('/api/state'); this.draw(); } catch (e) { fail(e); if (e.status === 401) return; }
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
  Gal.live();
}
$$('#nav button').forEach(b => { b.onclick = () => show(b.dataset.tab); });

// ============================================================ Meldungen
const UA = navigator.userAgent, IOS = /iPhone|iPad|iPod/.test(UA) || (/Macintosh/.test(UA) && navigator.maxTouchPoints > 1);
const IS_APP = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
const Push = {
  key: '',
  /* Warum es hier (noch) nicht geht – oder null */
  blocked() {
    if (!isSecureContext) return INFO.https && !INFO.https.startsWith(location.origin)
      ? `Geht nur über die neue Adresse: <a href="${esc(INFO.https)}">${esc(INFO.https.replace('https://', ''))}</a>. Dort neu als App hinzufügen.`
      : 'Zuerst am PC unter Einstellungen → Handy „Meldungen aufs Handy“ einschalten.';
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) return IOS && !IS_APP ? 'Zuerst als App hinzufügen und dann dort einschalten.' : 'Dieser Browser kann das nicht.';
    if (Notification.permission === 'denied') return 'Am Handy gesperrt. In den Einstellungen des Handys Mitteilungen für WAI Studio erlauben.';
    return null;
  },
  draw(on, pc) {
    const why = this.blocked();
    $('#push').disabled = !!why; $('#push').checked = on && !why;
    $('#push-hint').innerHTML = why || 'Kommt, wenn die App zu oder im Hintergrund ist.';
    $$('.push-on').forEach(e => { e.hidden = !on || !!why; });
    $('#push-pc').checked = pc;
  },
  async init() {
    this.draw(false, false);
    if (this.blocked()) return;
    try {
      const r = await api('/api/push');
      this.key = r.key;
      const sub = await (await this.worker()).pushManager.getSubscription();
      const on = r.on && !!sub && Notification.permission === 'granted';
      this.draw(on, r.pc);
      if (on) await this.send(sub, r.pc);  // Kennung kann sich geändert haben
    } catch (e) { fail(e); }
  },
  async worker() { await navigator.serviceWorker.register('/sw.js'); return navigator.serviceWorker.ready; },
  send: (sub, pc) => api('/api/push', { sub: sub.toJSON(), pc }),
  async enable() {
    if (await Notification.requestPermission() !== 'granted') return this.draw(false, false);  // zuerst: iOS verlangt das direkt nach dem Antippen
    const pm = (await this.worker()).pushManager;
    if (!this.key) this.key = (await api('/api/push')).key;
    const raw = Uint8Array.from(atob(this.key.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
    const old = await pm.getSubscription();
    if (old) await old.unsubscribe();  // evtl. noch mit dem Schlüssel eines früheren PCs
    await this.send(await pm.subscribe({ userVisibleOnly: true, applicationServerKey: raw }), $('#push-pc').checked);
    this.draw(true, $('#push-pc').checked);
  },
  async disable() {
    await api('/api/push/off', {});
    await (await (await this.worker()).pushManager.getSubscription())?.unsubscribe();
    this.draw(false, false);
  },
};
$('#push').onchange = async e => {
  const on = e.target.checked;
  e.target.disabled = true;
  try { await (on ? Push.enable() : Push.disable()); }
  catch (x) { toast('Nicht geändert: ' + x.message, true); Push.draw(!on, $('#push-pc').checked); }
};
$('#push-pc').onchange = async e => {
  try { await Push.send(await (await Push.worker()).pushManager.getSubscription(), e.target.checked); }
  catch (x) { e.target.checked = !e.target.checked; fail(x); }
};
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

boot();
