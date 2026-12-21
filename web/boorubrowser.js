/* ============================================================ Booru-Browser
   Eigener Bereich: auf Danbooru, Gelbooru, Safebooru, Konachan, Yande.re oder Rule34 suchen, Bild anklicken →
   groß ansehen und die Tags direkt in den Prompt übernehmen (ohne Link kopieren). Der Server filtert
   sexualisierte Darstellungen Minderjähriger heraus und lädt die Bilder (manche Seiten blocken Einbettung). */
'use strict';

const BB = {
  SITES: [['danbooru', 'Danbooru'], ['gelbooru', 'Gelbooru'], ['safebooru', 'Safebooru'], ['konachan', 'Konachan'], ['yandere', 'Yande.re'], ['rule34', 'Rule34']],
  site: localStorage.getItem('wai-bb-site') || 'danbooru',
  posts: [], page: 1, more: false, loading: false, loaded: false, seq: 0, cur: -1,
  fav: false,  // „Meine Favoriten“ der gewählten Seite – beim Öffnen immer erst die Startseite
  img: u => '/api/booru/img?u=' + encodeURIComponent(u),
  nsfw() { const v = localStorage.getItem('wai-bb-nsfw'); return v == null ? !!window.CONFIG?.show_nsfw : v === '1'; },
  init() {
    const s = $('#bb-site');
    if (!s) return;
    s.innerHTML = this.SITES.map(([k, t]) => `<button data-site="${k}" class="${k === this.site ? 'active' : ''}">${t}</button>`).join('');
    $$('button', s).forEach(b => b.onclick = () => {
      this.site = b.dataset.site; localStorage.setItem('wai-bb-site', this.site);
      $$('button', s).forEach(x => x.classList.toggle('active', x === b));
      this.search(true);
    });
    const nb = $$('#bb-nsfw button');
    this.paintNsfw = () => nb.forEach(b => b.classList.toggle('active', (b.dataset.v === '1') === this.nsfw()));
    nb.forEach(b => b.onclick = () => { localStorage.setItem('wai-bb-nsfw', b.dataset.v); this.paintNsfw(); this.search(true); });
    this.paintNsfw();
    $('#bb-go').onclick = () => this.search(true);
    const fb = $('#bb-fav');
    fb.classList.toggle('on', this.fav);
    fb.onclick = () => { this.fav = !this.fav; fb.classList.toggle('on', this.fav); this.search(true); };
    $('#bb-q').onkeydown = e => { if (BBAC.key(e)) return; if (e.key === 'Enter') this.search(true); };
    BBAC.init();
    $('#bb-more').onclick = () => this.search(false);
    // weiter unten automatisch nachladen
    new IntersectionObserver(es => { if (es[0].isIntersecting && this.more && !this.loading && this.loaded) this.search(false); }, { rootMargin: '600px' })
      .observe($('#bb-sentinel'));
  },
  async search(reset) {
    if (this.loading && !reset) return;
    const n = ++this.seq;
    if (reset) { this.page = 1; this.posts = []; this.more = false; $('#bb-grid').innerHTML = ''; $('main')?.scrollTo(0, 0); }
    this.paintNsfw?.();
    this.loading = true; this.loaded = true;
    $('#bb-info').textContent = 'Suche …';
    $('#bb-more').classList.add('hidden');
    let r;
    try {
      r = await api(`/api/booru/search?site=${this.site}&q=${encodeURIComponent($('#bb-q').value)}&page=${this.page}&sfw=${!this.nsfw()}&fav=${this.fav}`);
    } catch (e) {
      if (n !== this.seq) return;
      this.loading = false;
      $('#bb-info').innerHTML = `<span class="err">${esc(e.message)}</span>`;
      return;
    }
    if (n !== this.seq) return;
    this.loading = false;
    // alter Server (Update ohne Neustart) kennt den Favoriten-Schalter nicht und zeigt sonst einfach die normale Suche
    if (this.fav && !('user' in r)) { $('#bb-info').innerHTML = '<span class="err">Die Favoriten-Funktion ist neu – bitte WAI Studio einmal schließen und neu starten.</span>'; return; }
    const start = this.posts.length;
    this.posts.push(...r.posts);
    this.more = r.more; this.page++;
    this.render(start);
    const site = this.SITES.find(s => s[0] === this.site)?.[1];
    this.hidden = (reset ? 0 : this.hidden || 0) + (r.hidden || 0);
    const who = this.fav ? ` · ★ Favoriten von ${r.user}` : '';
    const hid = this.hidden ? ` · ${this.hidden} ausgeblendet${!this.nsfw() ? ' (u. a. wegen „Normal“)' : ''}` : '';
    $('#bb-info').textContent = this.posts.length
      ? `${site}${who} · ${this.posts.length} Bilder${hid} · Bild anklicken: groß ansehen und Tags übernehmen`
      : this.fav ? `${site}${who}: keine Favoriten gefunden${hid}${this.more ? ' – weiter unten wird nachgeladen' : ''}.` : `${site}: nichts gefunden.${['yandere', 'konachan'].includes(this.site) ? ' Diese Seite benutzt teils eigene Tags (z. B. „seifuku“ statt „school_uniform“).' : ''}`;
    $('#bb-more').classList.toggle('hidden', !this.more);
  },
  render(start) {
    const blur = window.CONFIG?.blur_nsfw;
    $('#bb-grid').insertAdjacentHTML('beforeend', this.posts.slice(start).map((p, k) => `
      <div class="bb-card${blur && ['questionable', 'explicit'].includes(p.rating) ? ' nsfw' : ''}" data-i="${start + k}" title="${esc(p.tags.slice(0, 30).join(' '))}">
        <img src="${this.img(p.thumb)}" loading="lazy" alt="">
        ${p.rating && p.rating !== 'general' ? `<span class="bb-r ${esc(p.rating)}">${esc({ sensitive: 'S', questionable: 'Q', explicit: 'E' }[p.rating] || p.rating)}</span>` : ''}
      </div>`).join(''));
    $$('#bb-grid .bb-card').slice(start).forEach(c => c.onclick = () => this.open(+c.dataset.i));
  },
  async open(i) {
    const p = this.posts[i];
    if (!p) return;
    this.cur = i;
    const name = this.SITES.find(s => s[0] === this.site)?.[1] || '';
    const b = modal(`<div class="bb-detail">
      <div class="bb-big"><img src="${this.img(p.sample || p.thumb)}" alt="">
        <button class="bb-nav prev" title="Vorheriges Bild (←)" ${i <= 0 ? 'disabled' : ''}>‹</button>
        <button class="bb-nav next" title="Nächstes Bild (→)">›</button></div>
      <div class="bb-side">
        <h3>${esc(name)} #${esc(p.id)} <span class="hint">${esc(p.rating || '')}</span><span id="bb-favbox"></span></h3>
        <div class="row wrap"><a href="${esc(p.url)}" target="_blank">Auf der Seite öffnen ↗</a>
          <label class="bb-tg">Importieren nach <select id="bb-target"><option value="t2i">Prompt → Bild</option><option value="i2i">Bild → Bild</option></select></label></div>
        <div id="bo-out"><div class="hint">Lade Tags …</div></div>
      </div></div>`);
    $('#bb-target', b).value = localStorage.getItem('wai-bb-target') || 't2i';
    $('.prev', b).onclick = () => this.open(i - 1);
    $('.next', b).onclick = async () => {
      if (i + 1 >= this.posts.length && this.more) await this.search(false);
      if (this.posts[i + 1]) this.open(i + 1);
    };
    const gen = MODAL_GEN;
    this.favBox(p, i, gen);
    let d;
    try { d = await post('/api/booru/detail', { site: this.site, id: p.id, tags: p.tags, rating: p.rating, sample: p.sample }); }
    catch (e) { if (gen === MODAL_GEN && this.cur === i) $('#bo-out').innerHTML = `<div class="hint err">${esc(e.message)}</div>`; return; }
    if (gen !== MODAL_GEN || this.cur !== i) return;
    if (d.sample && d.sample !== p.sample) { p.sample = d.sample; $('.bb-big img', b).src = this.img(d.sample); }
    const show = () => BooruImport.show($('#bb-target').value, d.groups);
    show();
    $('#bb-target', b).onchange = e => { localStorage.setItem('wai-bb-target', e.target.value); show(); };
  },
};
/* ★ in der Großansicht: Favorit im eigenen Konto der Seite (Danbooru, Konachan, Yande.re); Gelbooru/Rule34 nur
   auf der Seite selbst. Taste F schaltet um. */
BB.favBox = async function (p, i, gen) {
  const box = $('#bb-favbox'), site = this.site;
  if (!box) return;
  if (p.fav == null) {
    try { p.fav = await api(`/api/booru/fav?site=${site}&id=${encodeURIComponent(p.id)}`); }
    catch (e) { p.fav = null; if (gen === MODAL_GEN && this.cur === i) box.innerHTML = `<span class="hint err" title="${esc(e.message)}">★ ?</span>`; return; }
  }
  if (gen !== MODAL_GEN || this.cur !== i || site !== this.site) return;
  const f = p.fav;
  if (!f.supported) {
    box.innerHTML = f.web ? `<a class="bb-favbtn" href="${esc(p.url)}" target="_blank" title="${esc(this.SITES.find(s => s[0] === site)?.[1] || '')} erlaubt Favorisieren nur auf der Seite selbst">☆ Auf der Seite favorisieren ↗</a>` : '';
    return;
  }
  box.innerHTML = `<button class="bb-favbtn${f.on ? ' on' : ''}" title="${f.login ? (f.on ? 'Aus deinen Favoriten entfernen (F)' : 'Zu deinen Favoriten hinzufügen (F)') : 'Zum Favorisieren erst unter „🔑 Zugänge“ anmelden'}">${f.on ? '★ Favorit' : '☆ Favorisieren'}</button>`;
  $('button', box).onclick = async () => {
    if (!f.login) { toast('Zum Favorisieren bitte erst unter „🔑 Zugänge“ anmelden', 'err'); closeModal(); return $('#bb-auth').click(); }
    const btn = $('button', box); btn.disabled = true;
    try {
      const r = await post('/api/booru/fav', { site, id: p.id, on: !f.on });
      f.on = r.on;
      toast(f.on ? '★ Zu deinen Favoriten hinzugefügt' : 'Aus deinen Favoriten entfernt', 'ok');
      $(`#bb-grid .bb-card[data-i="${i}"]`)?.classList.toggle('unfav', this.fav && !f.on);
    } catch (e) { toast(e.message, 'err'); }
    if (gen === MODAL_GEN && this.cur === i) this.favBox(p, i, gen);
  };
};
/* Vorschläge beim Tippen im Suchfeld – wie auf der Seite selbst (Tag, Beitragszahl, Farbe nach Art) */
const BBAC = {
  items: [], sel: -1, timer: null, seq: 0,
  /* Das Wort, an dem gerade getippt wird: ohne Komma durch Leerzeichen getrennt (wie auf der Seite), sonst durch Kommas */
  token() {
    const inp = $('#bb-q'), v = inp.value, pos = inp.selectionStart ?? v.length;
    const comma = v.includes(',');
    const sep = comma ? /,\s*/g : /\s+/g;
    let start = 0, m;
    while ((m = sep.exec(v)) && m.index + m[0].length <= pos) start = m.index + m[0].length;
    const rest = v.slice(pos), endM = rest.search(comma ? /,/ : /\s/);
    const end = endM < 0 ? v.length : pos + endM;
    let word = v.slice(start, end), pre = '';
    const pm = word.match(/^[-~]/); if (pm) { pre = pm[0]; word = word.slice(1); }
    return { start, end, word, pre, comma };
  },
  init() {
    const inp = $('#bb-q');
    const box = this.box = document.createElement('div');
    box.className = 'bb-ac'; box.hidden = true;
    inp.parentElement.insertBefore(box, inp.nextSibling);
    inp.addEventListener('input', () => { clearTimeout(this.timer); this.timer = setTimeout(() => this.fetch(), 120); });
    inp.addEventListener('blur', () => setTimeout(() => this.close(), 150));
    inp.addEventListener('click', () => this.close());
    box.addEventListener('mousedown', e => {
      const it = e.target.closest('[data-i]'); if (!it) return;
      e.preventDefault(); this.pick(+it.dataset.i);
    });
  },
  async fetch() {
    const t = this.token(), n = ++this.seq;
    if (!t.word || t.word.includes(':')) return this.close();  // Metatags wie rating:… nicht vorschlagen
    let list;
    try { list = await api(`/api/booru/suggest?site=${BB.site}&q=${encodeURIComponent(t.word)}`); } catch { return; }
    if (n !== this.seq || document.activeElement !== $('#bb-q')) return;
    this.items = list || []; this.sel = -1;
    if (!this.items.length) return this.close();
    const fmt = c => c >= 1e6 ? (c / 1e6).toFixed(1).replace('.0', '') + 'M' : c >= 1e3 ? Math.round(c / 1e3) + 'k' : String(c || '');
    this.box.innerHTML = this.items.map((x, i) => `<div class="bb-ac-it c-${esc(x.cat)}" data-i="${i}">
      <span class="v">${esc(x.value.replace(/_/g, ' '))}${x.alias ? ` <i>← ${esc(x.alias.replace(/_/g, ' '))}</i>` : ''}</span><span class="n">${fmt(x.count)}</span></div>`).join('');
    const inp = $('#bb-q');
    Object.assign(this.box.style, { left: inp.offsetLeft + 'px', top: inp.offsetTop + inp.offsetHeight + 2 + 'px', width: inp.offsetWidth + 'px' });
    this.box.hidden = false;
  },
  close() { if (this.box) this.box.hidden = true; this.items = []; this.sel = -1; },
  open() { return this.box && !this.box.hidden && this.items.length; },
  mark() { $$('.bb-ac-it', this.box).forEach((e, i) => e.classList.toggle('on', i === this.sel)); $$('.bb-ac-it', this.box)[this.sel]?.scrollIntoView({ block: 'nearest' }); },
  /* Tastatur: ↑↓ wählen, Enter/Tab übernehmen, Esc schließen. true = Taste verbraucht */
  key(e) {
    if (!this.open()) return false;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const n = this.items.length;
      this.sel = e.key === 'ArrowDown' ? (this.sel + 1) % n : (this.sel - 1 + n) % n;
      this.mark(); return true;
    }
    if (e.key === 'Tab' || (e.key === 'Enter' && this.sel >= 0)) { e.preventDefault(); this.pick(this.sel >= 0 ? this.sel : 0); return true; }
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); this.close(); return true; }
    if (e.key === 'Enter') this.close();
    return false;
  },
  pick(i) {
    const x = this.items[i]; if (!x) return;
    const inp = $('#bb-q'), t = this.token(), v = inp.value;
    const tag = t.comma ? x.value.replace(/_/g, ' ') : x.value;
    const after = t.comma ? ', ' : ' ';
    const rest = v.slice(t.end).replace(t.comma ? /^\s*,?\s*/ : /^\s*/, '');
    inp.value = v.slice(0, t.start) + t.pre + tag + after + rest;
    const pos = t.start + t.pre.length + tag.length + after.length;
    inp.setSelectionRange(pos, pos);
    inp.focus();
    this.close();
  },
};
BB.init();
/* Beim Öffnen: noch nichts da (oder letzter Versuch fehlgeschlagen) → Startseite laden */
BB.ensure = function () { if (!this.posts.length && !this.loading) this.search(true); };
// Startseite schon kurz nach dem Programmstart im Hintergrund holen – beim Öffnen sind die Bilder dann sofort da
setTimeout(() => { if (!BB.loaded) BB.search(true); }, document.getElementById('tab-booru')?.classList.contains('active') ? 0 : 2500);
// ← / → blättern, solange die Großansicht offen ist
document.addEventListener('keydown', e => {
  if (!$('#modal-body .bb-detail') || ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
  if (e.key === 'ArrowLeft') { e.preventDefault(); $('#modal-body .bb-nav.prev')?.click(); }
  if (e.key === 'ArrowRight') { e.preventDefault(); $('#modal-body .bb-nav.next')?.click(); }
  if ((e.key === 'f' || e.key === 'F') && !e.ctrlKey && !e.metaKey && !e.altKey) { const fb = $('#bb-favbox button'); if (fb && !fb.disabled) { e.preventDefault(); fb.click(); } }
});

/* Einstellungen → Booru-Zugänge: je Seite Anmeldung bzw. API-Schlüssel */
const BAUTH = {
  INFO: {
    danbooru: { name: 'Danbooru', u: 'Benutzername', k: 'API-Key', need: false,
      help: 'Optional. danbooru.donmai.us → My Account → <b>API Key</b> erstellen. Mehr als 2 Tags pro Suche gibt es dort erst mit einem Gold-Konto.' },
    gelbooru: { name: 'Gelbooru', u: 'User-ID', k: 'API-Key', need: false,
      help: 'Optional – mit Schlüssel über die offizielle API (zuverlässiger). gelbooru.com → My Account → Options → <b>API Access Credentials</b>: dort stehen user_id und api_key.' },
    rule34: { name: 'Rule34', u: 'User-ID', k: 'API-Key', need: true,
      help: '<b>Nötig</b> – ohne Schlüssel blockt Rule34 jede Suche. rule34.xxx → My Account → Options → <b>API Access Credentials</b> → Schlüssel erzeugen; dort stehen user_id und api_key.' },
    konachan: { name: 'Konachan', u: 'Benutzername', k: 'Passwort', pw: true, need: false,
      help: 'Optional – Anmeldung mit deinem Konachan-Konto (zeigt z. B. nur angemeldet sichtbare Beiträge).' },
    yandere: { name: 'Yande.re', u: 'Benutzername', k: 'Passwort', pw: true, need: false,
      help: 'Optional – Anmeldung mit deinem Yande.re-Konto.' },
  },
  users: {},
  async load() {
    try { this.users = await api('/api/booru/auth'); } catch { this.users = {}; }
    this.render();
    BB.paintAuth?.();
  },
  render() {
    const box = $('#ba-list');
    if (!box) return;
    box.innerHTML = Object.entries(this.INFO).map(([k, f]) => {
      const u = this.users[k]?.user;
      return `<div class="ba-row" data-site="${k}">
        <div class="ba-head"><b>${f.name}</b>${u ? `<span class="chip ok">✓ ${f.pw ? 'angemeldet als' : 'Schlüssel für'} ${esc(u)}</span>` : `<span class="chip">${f.need ? 'nötig' : 'nicht angemeldet'}</span>`}</div>
        <div class="hint">${f.help}</div>
        <div class="row wrap">
          <input data-f="user" placeholder="${f.u}" value="${esc(u || '')}" data-noac autocomplete="off">
          <input data-f="key" type="password" placeholder="${u ? f.k + ' – nur zum Ändern' : f.k}" data-noac autocomplete="new-password">
          <button class="btn primary small" data-a="save">${f.pw ? 'Anmelden' : 'Speichern'}</button>
          ${u ? `<button class="btn small" data-a="remove">${f.pw ? 'Abmelden' : 'Entfernen'}</button>` : ''}
        </div></div>`;
    }).join('');
    $$('.ba-row', box).forEach(row => {
      const site = row.dataset.site, f = this.INFO[site];
      const go = async remove => {
        const user = $('[data-f=user]', row).value, secret = $('[data-f=key]', row).value;
        const btn = $('[data-a=save]', row);
        btn.disabled = true; btn.textContent = 'Prüfe …';
        try {
          this.users = await post('/api/booru/auth', remove ? { site, remove: true } : { site, user, ...(f.pw ? { password: secret } : { key: secret }) });
          toast(remove ? `${f.name}: ${f.pw ? 'abgemeldet' : 'Schlüssel entfernt'}` : `${f.name}: ${f.pw ? 'angemeldet' : 'Schlüssel gespeichert'}`, 'ok');
          this.render(); BB.paintAuth?.();
          if (BB.site === site && BB.loaded) BB.search(true);
        } catch (e) { toast(e.message, 'err'); btn.disabled = false; btn.textContent = f.pw ? 'Anmelden' : 'Speichern'; }
      };
      $('[data-a=save]', row).onclick = () => go(false);
      $('[data-f=key]', row).onkeydown = e => { if (e.key === 'Enter') go(false); };
      const rm = $('[data-a=remove]', row); if (rm) rm.onclick = () => go(true);
    });
  },
};
BB.paintAuth = () => $$('#bb-site button').forEach(b => {
  const u = BAUTH.users[b.dataset.site]?.user;
  b.classList.toggle('authed', !!u);
  b.title = u ? `Angemeldet / Schlüssel: ${u}` : b.dataset.site === 'rule34' ? 'Braucht einen API-Schlüssel (🔑 Zugänge)' : '';
});
$('#bb-auth').onclick = () => {
  showTab('settings');
  $('#set-nav [data-s=browser]')?.click();
  setTimeout(() => $('#set-booru-auth')?.scrollIntoView({ block: 'start', behavior: 'smooth' }), 50);
};
BAUTH.load();
