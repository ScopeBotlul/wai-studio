/* ============================================================ Hochskalieren
   Eigener Bereich (früher ein Modus in Bild → Bild):
   - ⚡ KI-Upscaler (Real-ESRGAN): schnell und scharf, ohne Bild-Modell – für Bilder, GIFs, animierte WebPs, Videos
   - ✨ KI + Details (WAI): erst KI-Upscaler, dann malt WAI mit niedriger Stärke feine Details neu (nur Einzelbilder)
   Ausgabe wie in den anderen Bereichen (Verlauf, 💾 Speichern, Download). */
const UPS = {
  src: null,      // data-URL oder /outputs/…-Pfad
  kind: null,     // 'image' | 'anim' | 'video'
  w: 0, h: 0, frames: 0, fmt: '',
  method: 'fast',
  init() {
    const sec = $('#tab-upscale');
    if (!sec || sec.dataset.ready) return;
    sec.dataset.ready = '1';
    sec.innerHTML = `
    <div class="split">
      <div class="controls">
        <div class="card">
          <h4>⤢ Hochskalieren <span class="hint" id="up-info"></span></h4>
          <div class="dropzone up-drop" id="up-drop">
            <div class="drop-hint" id="up-hint">Bild, GIF oder Video hierher ziehen, einfügen (Strg+V) oder <u>klicken</u><br>
              <span class="hint">PNG, JPG, WebP, GIF, MP4, WebM</span></div>
            <div id="up-prev"></div>
            <input type="file" id="up-file" accept="image/*,video/mp4,video/webm,.gif,.mp4,.webm" hidden>
          </div>
        </div>
        <div class="card">
          <div class="seg" id="up-method">
            <button data-m="fast" class="active" title="Real-ESRGAN: scharfe Linien, entfernt Unschärfe, Artefakte und GIF-Raster – braucht das Bild-Modell nicht">⚡ KI-Upscaler</button>
            <button data-m="wai" title="Erst KI-Upscaler, dann malt WAI feine Details neu (wie Hires-Fix) – nur Einzelbilder">✨ KI + Details (WAI)</button>
          </div>
          <div class="up-row"><span class="up-l">Faktor</span><div class="seg" id="up-factor"></div></div>
          <div class="up-row"><span class="up-l">Stil</span>
            <div class="seg" id="up-model">
              <button data-v="anime" class="active" title="Real-ESRGAN Anime 6B – für Anime, Illustrationen, Zeichnungen">🎨 Anime</button>
              <button data-v="photo" title="Real-ESRGAN x4plus – für Fotos und realistische Bilder">📷 Foto</button>
            </div></div>
          <div class="up-row hidden" id="up-fmt-row"><span class="up-l">Ausgabe</span>
            <div class="seg" id="up-fmt">
              <button data-v="gif" title="Wie das Original – größere Datei, max. 256 Farben pro Bild">GIF</button>
              <button data-v="webp" title="Animiertes WebP – bessere Farben, kleinere Datei, Transparenz bleibt">WebP</button>
              <button data-v="mp4" title="Video (H.264) – kleinste Datei, ohne Transparenz">MP4</button>
            </div></div>
          <div class="hint" id="up-size"></div>
          <div class="hint" id="up-model-hint"></div>
          <div id="up-strength-wrap" class="hidden"></div>
        </div>
        <div id="up-wai" class="hidden"><div id="up-controls"></div></div>
      </div>
      <div class="output" id="up-output"></div>
    </div>`;
    initGenPanel('up', $('#up-controls'), true);
    $('#up-strength-wrap').innerHTML = slider('up-strength', 'Stärke (wie viel neu gemalt wird)', 0.05, 0.7, 0.01, 0.3);
    bindSliders($('#up-strength-wrap'));
    initOutput('up', $('#up-output'), () => this.collect());
    OUT.up.goLabel = 'Hochskalieren';
    setBusy('up', false);

    const drop = $('#up-drop'), file = $('#up-file');
    drop.onclick = e => { if (!e.target.closest('video')) file.click(); };
    file.onchange = async () => { const f = file.files[0]; file.value = ''; if (f) this.fromFile(f); };
    drop.ondragover = e => { e.preventDefault(); drop.classList.add('drag'); };
    drop.ondragleave = () => drop.classList.remove('drag');
    sec.addEventListener('dragover', e => e.preventDefault());
    sec.addEventListener('drop', async e => {
      e.preventDefault(); drop.classList.remove('drag');
      const f = [...(e.dataTransfer?.files || [])].find(x => /^(image|video)\//.test(x.type) || /\.(png|jpe?g|webp|gif|mp4|webm|avif|bmp)$/i.test(x.name));
      if (f) return this.fromFile(f);
      const got = await dropImage(e);
      if (got) this.setSource(got.data, got.name); else toast('Bitte ein Bild, GIF oder Video hierher ziehen.', 'err');
    });
    document.addEventListener('paste', async e => {
      if (activeTab() !== 'upscale') return;
      const it = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith('image'));
      if (it) { e.preventDefault(); this.fromFile(it.getAsFile()); }
    });
    $$('#up-method button').forEach(b => b.onclick = () => this.setMethod(b.dataset.m));
    this.segPick('#up-model', () => this.modelHint());
    this.segPick('#up-fmt', () => this.sizeHint());
    this.setMethod('fast');
    this.modelHint();
  },
  segPick(sel, after) {
    $$(sel + ' button').forEach(b => b.onclick = () => {
      $$(sel + ' button').forEach(x => x.classList.toggle('active', x === b)); after && after();
    });
  },
  val(sel) { return $(sel + ' button.active')?.dataset.v; },
  setMethod(m) {
    if (m === 'wai' && this.kind && this.kind !== 'image') { toast('„KI + Details“ geht nur mit Einzelbildern – GIFs und Videos laufen über den KI-Upscaler.', 'err'); m = 'fast'; }
    this.method = m;
    $$('#up-method button').forEach(b => b.classList.toggle('active', b.dataset.m === m));
    $('#up-wai').classList.toggle('hidden', m !== 'wai');
    $('#up-strength-wrap').classList.toggle('hidden', m !== 'wai');
    // WAI malt das ganze Bild neu → Größe durch den Grafikspeicher begrenzt; KI-Upscaler bis ×4
    const fs = m === 'wai' ? [[1.5, '×1,5'], [2, '×2'], [2.5, '×2,5']]
      : [[1, '×1', 'Gleiche Größe – nur verbessern (Unschärfe, Artefakte, GIF-Raster weg)'], [2, '×2'], [3, '×3'], [4, '×4']];
    const cur = +this.val('#up-factor') || 2;
    $('#up-factor').innerHTML = fs.map(([v, l, t]) => `<button data-v="${v}" ${t ? `title="${t}"` : ''}>${l}</button>`).join('');
    const pick = fs.find(f => f[0] === cur) ? cur : 2;
    $$('#up-factor button').forEach(b => b.classList.toggle('active', +b.dataset.v === pick));
    this.segPick('#up-factor', () => this.sizeHint());
    this.sizeHint();
  },
  async modelHint() {
    let st = null;
    try { st = await api('/api/upscale/status'); } catch { /* egal */ }
    const m = st?.models?.[this.val('#up-model')];
    $('#up-model-hint').textContent = m && !m.ready ? `Beim ersten Mal wird das Modell geladen (ca. ${m.size_mb} MB).` : '';
  },
  sizeHint() {
    const el = $('#up-size'); if (!el) return;
    if (!this.w) { el.textContent = ''; return; }
    const f = +this.val('#up-factor') || 2;
    let w = Math.round(this.w * f), h = Math.round(this.h * f);
    const s = Math.min(1, 8192 / Math.max(w, h)); w = Math.round(w * s); h = Math.round(h * s);
    let t = `${this.w}×${this.h} → ${w}×${h} px`;
    if (this.method === 'wai' && w * h > 6.6e6) t += ' · wird für „Details neu malen“ etwas verkleinert (Grafikspeicher)';
    if (this.kind !== 'image' && this.frames) t += ` · ${this.kind === 'video' ? 'ca. ' : ''}${this.frames} Bilder`;
    el.textContent = t;
  },
  async fromFile(f) {
    const ext = (f.name?.split('.').pop() || '').toLowerCase();
    const type = f.type || ({ mp4: 'video/mp4', webm: 'video/webm', gif: 'image/gif', webp: 'image/webp', jpg: 'image/jpeg', jpeg: 'image/jpeg' }[ext] || 'image/' + ext);
    const typed = f.type ? f : new File([f], f.name, { type });
    this.setSource(await fileToDataURL(typed), f.name || '');
  },
  /* aus Ergebnis, Galerie oder Bild-Info: url (/outputs/… oder data:), Generierungsdaten optional */
  async fromURL(url, params) {
    showTab('upscale');
    await this.setSource(url, url.startsWith('data:') ? '' : url.split('/').pop().split('?')[0], params);
  },
  async setSource(src, name = '', params = null) {
    this.init();
    this.src = src;
    const isVid = /^data:video\//.test(src) || /\.(mp4|webm)(\?|$)/i.test(src);
    const isGif = /^data:image\/gif/.test(src) || /\.gif(\?|$)/i.test(src);
    const isWebp = /^data:image\/webp/.test(src) || /\.webp(\?|$)/i.test(src);
    const prev = $('#up-prev');
    $('#up-hint').classList.add('hidden');
    this.w = this.h = this.frames = 0;
    if (isVid) {
      this.kind = 'video'; this.fmt = 'MP4';
      prev.innerHTML = `<video src="${src}" muted loop autoplay playsinline controls></video>`;
      const v = $('video', prev);
      await new Promise(r => { v.onloadedmetadata = r; v.onerror = r; setTimeout(r, 4000); });
      this.w = v.videoWidth; this.h = v.videoHeight;
      this.frames = v.duration ? Math.round(v.duration * 16) : 0;  // grobe Schätzung (Wan: 16 Bilder/s)
    } else {
      prev.innerHTML = `<img src="${src}" alt="">`;
      const img = $('img', prev);
      await new Promise(r => { img.onload = r; img.onerror = r; });
      this.w = img.naturalWidth; this.h = img.naturalHeight;
      this.kind = isGif || isWebp ? 'anim' : 'image';  // ob ein WebP wirklich animiert ist, entscheidet der Server
      this.fmt = isGif ? 'GIF' : isWebp ? 'WebP' : '';
      if (isGif || isWebp) {  // Bildzahl vom Server (liest nur die Kopfdaten)
        try {
          const r = await post('/api/pnginfo', { image: src.startsWith('data:') ? src : await urlToDataURL(src), full: true });
          this.frames = r.meta?.frames || 1;
          if (this.frames <= 1) this.kind = 'image';
          if (!params) params = r.params || r.a1111?.params || null;
        } catch { /* egal */ }
      } else if (!params) {
        try { const r = await post('/api/pnginfo', { image: src.startsWith('data:') ? src : await urlToDataURL(src) }); params = r.params || r.a1111?.params || null; } catch { /* egal */ }
      }
    }
    const kindTxt = this.kind === 'video' ? 'Video' : this.kind === 'anim' ? `${this.fmt}, animiert` : (this.fmt || 'Bild');
    $('#up-info').textContent = [name, this.w ? `${this.w}×${this.h}` : '', kindTxt].filter(Boolean).join(' · ');
    $('#up-fmt-row').classList.toggle('hidden', this.kind === 'image');
    if (this.kind !== 'image') {
      const d = this.kind === 'video' ? 'mp4' : this.fmt === 'WebP' ? 'webp' : 'gif';
      $$('#up-fmt button').forEach(b => b.classList.toggle('active', b.dataset.v === d));
      if (this.method === 'wai') this.setMethod('fast');
    }
    $('#up-method [data-m=wai]').disabled = this.kind !== 'image';
    if (params?.prompt) await applyParams('up', params, { size: false, seed: false }).catch(() => {});
    this.sizeHint();
  },
  async collect() {
    if (!this.src) throw new Error('Bitte zuerst ein Bild, GIF oder Video laden.');
    const factor = +this.val('#up-factor') || 2, model = this.val('#up-model') || 'anime';
    if (this.method === 'fast' || this.kind !== 'image')
      return { mode: 'esrgan', image: this.src, model, factor, format: this.kind === 'image' ? null : this.val('#up-fmt'), batch: 1 };
    const p = collectParams('up');
    p.mode = 'upscale';
    p.init_image = this.src.startsWith('data:') ? this.src : await urlToDataURL(this.src);
    p.strength = num('up-strength');
    p.upscale_factor = factor;
    p.upscaler = model;
    p.batch = 1;
    return p;
  },
};
window.UPS = UPS;
