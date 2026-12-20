/* ============================================================ Booru-Browser
   Eigener Bereich: auf Danbooru, Gelbooru, Safebooru, Konachan, Yande.re oder Rule34 suchen, Bild anklicken →
   groß ansehen und die Tags direkt in den Prompt übernehmen (ohne Link kopieren). Der Server filtert
   sexualisierte Darstellungen Minderjähriger heraus und lädt die Bilder (manche Seiten blocken Einbettung). */
'use strict';

const BB = {
  SITES: [['danbooru', 'Danbooru'], ['gelbooru', 'Gelbooru'], ['safebooru', 'Safebooru'], ['konachan', 'Konachan'], ['yandere', 'Yande.re'], ['rule34', 'Rule34']],
  site: localStorage.getItem('wai-bb-site') || 'danbooru',
  posts: [], page: 1, more: false, loading: false, loaded: false, seq: 0, cur: -1,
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
    $('#bb-q').onkeydown = e => { if (e.key === 'Enter') this.search(true); };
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
      r = await api(`/api/booru/search?site=${this.site}&q=${encodeURIComponent($('#bb-q').value)}&page=${this.page}&sfw=${!this.nsfw()}`);
    } catch (e) {
      if (n !== this.seq) return;
      this.loading = false;
      $('#bb-info').innerHTML = `<span class="err">${esc(e.message)}</span>`;
      return;
    }
    if (n !== this.seq) return;
    this.loading = false;
    const start = this.posts.length;
    this.posts.push(...r.posts);
    this.more = r.more; this.page++;
    this.render(start);
    const site = this.SITES.find(s => s[0] === this.site)?.[1];
    $('#bb-info').textContent = this.posts.length
      ? `${site} · ${this.posts.length} Bilder · Bild anklicken: groß ansehen und Tags übernehmen`
      : `${site}: nichts gefunden.${['yandere', 'konachan'].includes(this.site) ? ' Diese Seite benutzt teils eigene Tags (z. B. „seifuku“ statt „school_uniform“).' : ''}`;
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
        <h3>${esc(name)} #${esc(p.id)} <span class="hint">${esc(p.rating || '')}</span></h3>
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
BB.init();
// ← / → blättern, solange die Großansicht offen ist
document.addEventListener('keydown', e => {
  if (!$('#modal-body .bb-detail') || ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
  if (e.key === 'ArrowLeft') { e.preventDefault(); $('#modal-body .bb-nav.prev')?.click(); }
  if (e.key === 'ArrowRight') { e.preventDefault(); $('#modal-body .bb-nav.next')?.click(); }
});

/* Einstellungen → Booru-Browser: Rule34-Zugang */
(() => {
  const save = $('#set-r34-save');
  if (!save) return;
  const state = () => api('/api/config').then(c => {
    $('#set-r34-state').textContent = c.has_r34_key ? '✓ Schlüssel gespeichert' : 'kein Schlüssel';
    $('#set-r34-uid').value = c.rule34_user_id || '';
  }).catch(() => {});
  save.onclick = async () => {
    try {
      const r = await post('/api/booru/rule34', { user_id: $('#set-r34-uid').value, api_key: $('#set-r34-key').value });
      $('#set-r34-key').value = '';
      toast(r.has_r34_key ? 'Rule34-Zugang gespeichert' : 'Rule34-Zugang entfernt', 'ok');
      state();
    } catch (e) { toast(e.message, 'err'); }
  };
  state();
})();
