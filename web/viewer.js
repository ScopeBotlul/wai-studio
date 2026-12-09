/* Vollbild-Ansicht für Bilder und Videos (Galerie, Ergebnisse, Videos).
   FS.open([{ url, video? }], start, { onClose(index) })
   ← → blättern · Mausrad / + − zoomen · Doppelklick 1:1 ↔ eingepasst · ziehen verschiebt · Esc / F schließt.
   Im App-Fenster füllt sie den ganzen Bildschirm (Fenster wird randlos), im Browser per Fullscreen-API. */
const FS = {
  el: null, list: [], i: 0, z: 1, x: 0, y: 0, opts: {}, native: false,

  open(list, i = 0, opts = {}) {
    if (!list?.length) return;
    this.list = list; this.i = Math.max(0, Math.min(i, list.length - 1)); this.opts = opts;
    if (!this.el) this.build();
    this.el.classList.remove('hidden');
    this.show();
    this.idle();
    this.screen(true);
  },

  close() {
    if (!this.el || this.el.classList.contains('hidden')) return;
    $('video', this.el)?.pause();
    this.el.classList.add('hidden');
    $('.fs-stage', this.el).innerHTML = '';
    this.screen(false);
    this.opts.onClose?.(this.i);
  },

  /* Echter Vollbildmodus: im App-Fenster über den Server (Fenster randlos), sonst Browser-API. */
  async screen(on) {
    const api = window.pywebview?.api;
    if (api?.fullscreen) { try { await api.fullscreen(on); return; } catch {} }  // App-Fenster: ganzer Bildschirm
    try {
      if (on && !document.fullscreenElement) await document.documentElement.requestFullscreen();
      else if (!on && document.fullscreenElement) await document.exitFullscreen();
    } catch {}
  },

  build() {
    const el = this.el = document.createElement('div');
    el.className = 'fs hidden';
    el.innerHTML = `<div class="fs-stage"></div>
      <button class="fs-btn fs-x" title="Schließen (Esc)">✕</button>
      <button class="fs-btn fs-nav l" title="Vorheriges (←)">‹</button>
      <button class="fs-btn fs-nav r" title="Nächstes (→)">›</button>
      <div class="fs-bar"><span class="fs-pos"></span><span class="fs-zoom"></span>
        <span class="fs-keys">← → blättern · Mausrad zoomen · Doppelklick 1:1 · Esc schließen</span></div>`;
    document.body.appendChild(el);
    $('.fs-x', el).onclick = () => this.close();
    $('.fs-nav.l', el).onclick = e => { e.stopPropagation(); this.go(-1); };
    $('.fs-nav.r', el).onclick = e => { e.stopPropagation(); this.go(1); };
    const st = $('.fs-stage', el);
    // Klick auf den leeren Rand schließt; ziehen verschiebt das gezoomte Bild
    let drag = null, moved = false;
    st.addEventListener('mousedown', e => {
      if (e.button !== 0) return;
      moved = false;
      if (this.z > 1 && e.target.tagName === 'IMG') { drag = { sx: e.clientX - this.x, sy: e.clientY - this.y }; e.preventDefault(); }
    });
    window.addEventListener('mousemove', e => {
      if (!drag) return;
      moved = true; this.x = e.clientX - drag.sx; this.y = e.clientY - drag.sy; this.apply();
    });
    window.addEventListener('mouseup', () => { drag = null; });
    st.addEventListener('click', e => { if (e.target === st && !moved) this.close(); });
    st.addEventListener('dblclick', e => {
      const img = $('img', st); if (!img || e.target !== img) return;
      if (this.z !== 1) return this.reset();
      const full = img.naturalWidth / img.clientWidth;  // 1:1 – jedes Pixel des Bildes ein Bildschirmpixel
      this.zoomAt(Math.max(full, 2), e.clientX, e.clientY);
    });
    st.addEventListener('wheel', e => {
      if (!$('img', st)) return;
      e.preventDefault();
      this.zoomAt(this.z * (e.deltaY < 0 ? 1.2 : 1 / 1.2), e.clientX, e.clientY);
    }, { passive: false });
    el.addEventListener('mousemove', () => this.idle());
    // Tasten vor allen anderen abfangen (Galerie-Ansicht darunter soll nicht mitblättern)
    window.addEventListener('keydown', e => {
      if (el.classList.contains('hidden')) return;
      const k = e.key, act = {
        Escape: () => this.close(), f: () => this.close(), F: () => this.close(),
        ArrowLeft: () => this.go(-1), ArrowRight: () => this.go(1),
        '+': () => this.zoomAt(this.z * 1.25), '=': () => this.zoomAt(this.z * 1.25),
        '-': () => this.zoomAt(this.z / 1.25), '0': () => this.reset(),
        ' ': () => { const v = $('video', el); if (v) v.paused ? v.play() : v.pause(); },
      }[k];
      e.stopImmediatePropagation();
      if (act) { e.preventDefault(); act(); this.idle(); }
    }, true);
    // Browser-Vollbild per Esc/F11 verlassen → Ansicht auch schließen
    document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement) this.close(); });
  },

  show() {
    const it = this.list[this.i], st = $('.fs-stage', this.el);
    this.z = 1; this.x = this.y = 0;
    st.innerHTML = it.video
      ? `<video src="${it.url}" controls autoplay loop playsinline></video>`
      : `<img src="${it.url}" draggable="false">`;
    $('.fs-nav.l', this.el).classList.toggle('hidden', this.i <= 0);
    $('.fs-nav.r', this.el).classList.toggle('hidden', this.i >= this.list.length - 1);
    $('.fs-pos', this.el).textContent = this.list.length > 1 ? `${this.i + 1} / ${this.list.length}` : '';
    this.apply();
    // Nachbarbilder vorladen – Blättern ohne Wartezeit
    [this.i - 1, this.i + 1].forEach(j => { const n = this.list[j]; if (n && !n.video) new Image().src = n.url; });
  },

  go(d) {
    const j = this.i + d;
    if (j < 0 || j >= this.list.length) return;
    $('video', this.el)?.pause();
    this.i = j; this.show();
  },

  zoomAt(z, cx = innerWidth / 2, cy = innerHeight / 2) {
    z = Math.max(1, Math.min(z, 16));
    if (z === 1) return this.reset();
    // Punkt unter dem Mauszeiger bleibt beim Zoomen an seiner Stelle
    const ox = cx - innerWidth / 2, oy = cy - innerHeight / 2, f = z / this.z;
    this.x = ox - (ox - this.x) * f; this.y = oy - (oy - this.y) * f; this.z = z;
    this.apply();
  },
  reset() { this.z = 1; this.x = this.y = 0; this.apply(); },
  apply() {
    const img = $('.fs-stage img', this.el);
    if (img) {
      img.style.transform = `translate(${this.x}px, ${this.y}px) scale(${this.z})`;
      img.style.cursor = this.z > 1 ? 'grab' : 'zoom-in';
    }
    $('.fs-zoom', this.el).textContent = this.z > 1 ? `${Math.round(this.z * 100)} %` : '';
  },

  /* Bedienelemente nach kurzer Ruhe ausblenden */
  idle() {
    this.el.classList.remove('calm');
    clearTimeout(this._t);
    this._t = setTimeout(() => this.el.classList.add('calm'), 2200);
  },
};

// Lädt die Seite neu, während das Fenster im Vollbild war (z. B. F5): wieder normal
window.addEventListener('pywebviewready', () => window.pywebview?.api?.fullscreen?.(false));
