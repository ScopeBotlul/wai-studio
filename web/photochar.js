/* ============================================================ Foto + Charakter
   Eine mit WAI erzeugte Anime-Figur in ein echtes Foto setzen:
   links Foto + Charakter-Prompt (normales Generierungs-Panel „pc“), rechts die Bühne (Editor) und die Ausgabe.
   Ablauf: Foto laden → Charakter erzeugen (schlichter Hintergrund) → „➕ Ins Foto setzen“ (Server schneidet aus)
   → verschieben/skalieren/drehen, Schatten, Farbe angleichen, Vordergrund-Pinsel → „✨ Einpassen“ malt nur einen
   Rand um die Figur (bzw. die ganze Figur) im Foto neu, das Foto bleibt in voller Auflösung. */
'use strict';

const PhotoChar = {
  BG_SUFFIX: 'simple background, white background, full body',
  photo: null,        // { img, W, H, small: ImageData (≤256 px), sw, sh }
  layers: [],         // Charakter-Ebenen (siehe newLayer)
  sel: -1,
  fg: null,           // Vordergrund-Maske in Foto-Auflösung (Alpha = vor der Figur)
  fgAny: false,
  tool: 'move',       // 'move' | 'fg' | 'rm'
  rm: null,           // Entfernen-Pinsel: Maske in Foto-Auflösung (weiß = aus dem Foto entfernen)
  rmAny: false,
  undo: [],           // frühere Foto-Stände (Daten-URLs) für „↶ Foto zurück“
  UNDO_MAX: 5,
  erase: false,
  busy: 0,
  objects: [],        // erkannte Objekte der Szene (Foto-Koordinaten)
  target: null,       // Platzierungsziel { anchor:{x,y}, figure_h, pose, text, label }
  placeMode: false,   // „📍 Hier hinstellen“: nächster Klick aufs Foto = Stehplatz
  view: { cw: 0, ch: 0, vs: 1, ox: 0, oy: 0, dpr: 1 },
  inited: false,

  // ------------------------------------------------------------ Aufbau
  init() {
    if (this.inited) return;
    this.inited = true;
    initGenPanel('pc', $('#pc-controls'), false);
    initOutput('pc', $('#pc-output'), () => this.collectChar());
    $('#pc-stage-card').innerHTML = this.stageHTML();
    bindSliders($('#pc-stage-card'));
    this.cv = $('#pc-canvas'); this.ctx = this.cv.getContext('2d');
    this.tmp = document.createElement('canvas');  // Hilfsfläche fürs Vordergrund-Overlay
    this.bindPhoto(); this.bindChar(); this.bindStage(); this.bindTools();
    new ResizeObserver(() => this.layout()).observe($('#pc-stage'));
    this.layout(); this.updateUI();
  },

  stageHTML() {
    return `<h4>🎭 Bühne
        <span class="pc-head-tools">
          <button class="btn small" id="pcs-scene" title="Stühle, Sofas, Betten, Tische, Personen … im Foto erkennen – anklicken zum Platzieren">🔍 Szene erkennen</button>
          <label class="chk"><input type="checkbox" id="pcs-objs" checked> Objekte zeigen</label>
          <button class="btn small" id="pcs-place" title="Danach auf den Boden im Foto klicken: die Figur steht dort (Größe passend zur Perspektive). Auch: Alt+Klick">📍 Hier hinstellen</button>
        </span></h4>
      <div class="row wrap pc-tools">
        <div class="seg" id="pcs-tool"><button data-t="move" class="active">✥ Bewegen</button><button data-t="fg">🖌 Vordergrund-Pinsel</button><button data-t="rm" title="Dinge im Foto übermalen und von der KI entfernen lassen (Hintergrund wird ergänzt)">🧽 Entfernen-Pinsel</button></div>
        <span class="pc-brush hidden" id="pcs-brushtools">
          <label>Pinsel <input type="range" id="pcs-brush" min="4" max="160" value="36"></label>
          <button class="btn small" id="pcs-eraser">Radierer</button>
          <button class="btn small" id="pcs-fgclear">Pinsel leeren</button>
          <button class="btn small primary hidden" id="pcs-rmgo" title="Die bemalte Fläche aus dem Foto entfernen – die KI ergänzt den Hintergrund">🧽 Bemaltes entfernen</button>
        </span>
        <button class="btn small" id="pcs-undo" disabled title="Letztes Entfernen rückgängig machen (Foto wie vorher)">↶ Foto zurück</button>
        <span class="hint" id="pcs-scene-msg"></span>
      </div>
      <div class="pc-stage" id="pc-stage">
        <canvas id="pc-canvas"></canvas>
        <div class="pc-empty" id="pcs-empty"></div>
        <div class="pc-busy hidden" id="pcs-busy"><span class="ldspin"></span><div id="pcs-busy-msg"></div></div>
      </div>
      <div class="hint pc-help">Figur ziehen = verschieben · Mausrad / Ecken = Größe · Umschalt+Mausrad / runder Griff = drehen ·
        Objekt-Rahmen anklicken = Figur dort platzieren, entfernen oder durch die Figur ersetzen · Alt+Klick = hier hinstellen · Entf = Figur entfernen</div>
      <div class="pc-layers" id="pcs-layers"></div>
      <div class="pc-layer-tools hidden" id="pcs-ltools">
        <div class="row wrap">
          <button class="btn small" id="pcs-flip" title="Spiegeln">⇋ Spiegeln</button>
          <button class="btn small" id="pcs-up" title="Vor die anderen Figuren">⬆ Nach vorn</button>
          <button class="btn small" id="pcs-down" title="Hinter die anderen Figuren">⬇ Nach hinten</button>
          <button class="btn small" id="pcs-del" title="Figur entfernen (Entf)">🗑 Entfernen</button>
        </div>
        ${slider('pcs-rot', 'Drehung (°)', -180, 180, 1, 0)}
        ${slider('pcs-shadow', 'Schatten', 0, 100, 1, 45)}
        ${slider('pcs-match', 'Farbe angleichen', 0, 100, 1, 30)}
        ${slider('pcs-bright', 'Helligkeit', -50, 50, 1, 0)}
      </div>
      <div class="pc-fit">
        ${slider('pcs-strength', 'Stärke', 0.15, 0.7, 0.01, 0.45)}
        ${slider('pcs-rand', 'Rand (px)', 6, 128, 1, 24)}
        <label class="chk"><input type="checkbox" id="pcs-whole"> Ganze Figur überarbeiten <span class="info" title="Aus: Nur ein Band um den Umriss der Figur (und ihr Schatten) wird neu gemalt – die Figur bleibt, wie sie ist, die Kanten verschmelzen mit dem Foto. An: Auch die Figur selbst wird überarbeitet (Licht, Farben passen besser, Details ändern sich stärker).">ⓘ</span></label>
        <div class="row wrap">
          <button class="btn primary" id="pcs-fitgo" title="Kanten, Schatten und Licht von der KI ins Foto einpassen lassen">✨ Einpassen</button>
          <button class="btn" id="pcs-flat" title="Das Bild so, wie es auf der Bühne zu sehen ist, in der Galerie speichern">💾 Ohne KI speichern</button>
          <button class="btn" id="pcs-reset" title="Alle Figuren und den Vordergrund-Pinsel entfernen (das Foto bleibt)">↺ Zurücksetzen</button>
        </div>
      </div>`;
  },

  bindPhoto() {
    const drop = $('#pc-drop'), file = $('#pc-file');
    drop.onclick = () => file.click();
    file.onchange = async () => { if (file.files[0]) this.setPhoto(await fileToDataURL(file.files[0])); file.value = ''; };
    drop.ondragover = e => { e.preventDefault(); drop.classList.add('drag'); };
    drop.ondragleave = () => drop.classList.remove('drag');
    drop.ondrop = async e => {
      e.preventDefault(); drop.classList.remove('drag');
      const src = await this.dropSource(e);
      if (src) this.setPhoto(src);
    };
    document.addEventListener('paste', async e => {
      if (activeTab() !== 'photochar') return;
      const it = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith('image'));
      if (it) { e.preventDefault(); this.setPhoto(await fileToDataURL(it.getAsFile())); }
    });
  },

  bindChar() {
    const f = $('#pcc-file');
    $('#pcc-fromfile').onclick = () => f.click();
    f.onchange = async () => { if (f.files[0]) this.addCharacter(await fileToDataURL(f.files[0])); f.value = ''; };
    $('#pcc-fromgal').onclick = () => this.pickGallery();
  },

  /* Gezogene Datei oder Bild-Link (z. B. ein Ergebnis-Vorschaubild) → Daten-URL */
  async dropSource(e) {
    const f = [...(e.dataTransfer?.files || [])].find(x => x.type.startsWith('image/'));
    if (f) return fileToDataURL(f);
    const url = (e.dataTransfer?.getData('text/uri-list') || e.dataTransfer?.getData('text/plain') || '').split('\n')[0].trim();
    if (!url) return null;
    try { return await urlToDataURL(url); } catch { toast('Bild konnte nicht geladen werden', 'err'); return null; }
  },

  bindTools() {
    $$('#pcs-tool button').forEach(b => b.onclick = () => this.setTool(b.dataset.t));
    $('#pcs-eraser').onclick = () => { this.erase = !this.erase; $('#pcs-eraser').classList.toggle('primary', this.erase); };
    $('#pcs-fgclear').onclick = () => {  // leert den Pinsel des aktiven Werkzeugs
      if (this.tool === 'rm') this.clearRm();
      else { if (this.fg) this.fg.getContext('2d').clearRect(0, 0, this.fg.width, this.fg.height); this.fgAny = false; }
      this.draw();
    };
    $('#pcs-rmgo').onclick = () => this.eraseBrush();
    $('#pcs-undo').onclick = () => this.undoPhoto();
    $('#pcs-flip').onclick = () => { const L = this.cur(); if (L) { L.flip *= -1; this.draw(); } };
    $('#pcs-up').onclick = () => this.order(1);
    $('#pcs-down').onclick = () => this.order(-1);
    $('#pcs-del').onclick = () => this.removeSel();
    const bindL = (k, fn) => {
      const set = () => { const L = this.cur(); if (L) { fn(L, num(k)); this.draw(); } };
      $('#' + k).addEventListener('input', set); $('#' + k + '-n').addEventListener('input', set);
    };
    bindL('pcs-rot', (L, v) => L.rot = v * Math.PI / 180);
    bindL('pcs-shadow', (L, v) => L.shadow = v / 100);
    bindL('pcs-match', (L, v) => { L.match = v / 100; if (!L.pstats) this.regionStats(L); });
    bindL('pcs-bright', (L, v) => L.bright = v / 100);
    $('#pcs-fitgo').onclick = () => this.fit();
    $('#pcs-flat').onclick = () => this.saveFlat();
    $('#pcs-reset').onclick = () => this.reset();
    $('#pcs-scene').onclick = () => this.analyze(false);
    $('#pcs-objs').onchange = () => this.draw();
    $('#pcs-place').onclick = () => this.setPlaceMode(!this.placeMode);
    document.addEventListener('keydown', e => {
      if (activeTab() !== 'photochar' || modalOpen() || $('.ask')) return;
      const t = e.target;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
      if ((e.key === 'Delete' || e.key === 'Backspace') && this.cur()) { e.preventDefault(); this.removeSel(); }
    });
  },

  setTool(t) {
    this.tool = t;
    $$('#pcs-tool button').forEach(b => b.classList.toggle('active', b.dataset.t === t));
    $('#pcs-brushtools').classList.toggle('hidden', t !== 'fg' && t !== 'rm');
    $('#pcs-rmgo').classList.toggle('hidden', t !== 'rm');
    if (t !== 'move') this.setPlaceMode(false);
    this.draw();
  },
  setPlaceMode(on) {
    this.placeMode = !!on;
    $('#pcs-place')?.classList.toggle('primary', this.placeMode);
    if (on && this.tool !== 'move') this.setTool('move');
    this.draw();
  },

  // ------------------------------------------------------------ Foto
  async setPhoto(src) {
    let img;
    try { img = await loadImage(src); } catch { return toast('Foto konnte nicht geladen werden', 'err'); }
    const W = img.naturalWidth || img.width, H = img.naturalHeight || img.height;
    this.photo = { img, src, W, H, rev: 0, ...this.smallOf(img, W, H) };
    this.fg = document.createElement('canvas'); this.fg.width = W; this.fg.height = H; this.fgAny = false;
    this.rm = document.createElement('canvas'); this.rm.width = W; this.rm.height = H; this.rmAny = false;
    this.undo = []; this.updateUndo();
    this.objects = []; this.dropTargetCN(this.target); this.target = null; this.renderTarget();
    setNum('pcs-rand', Math.max(12, Math.min(64, Math.round(Math.max(W, H) / 64))));
    $('#pc-drop-img').src = src; $('#pc-drop-img').classList.remove('hidden');
    $('.drop-hint', $('#pc-drop')).classList.add('hidden');
    $('#pc-photo-info').textContent = `${W}×${H} px`;
    this.layers.forEach(L => { if (!L.placed) this.placeNew(L); else this.regionStats(L); });
    this.photoC = null;
    this.layout(); this.updateUI();
    this.analyze(true);  // Szene einmal leise erkennen
  },
  /* kleine Kopie für Farb-Statistik (Farbe angleichen) */
  smallOf(img, W, H) {
    const k = Math.min(1, 256 / Math.max(W, H)), sc = document.createElement('canvas');
    sc.width = Math.max(1, Math.round(W * k)); sc.height = Math.max(1, Math.round(H * k));
    const sx = sc.getContext('2d', { willReadFrequently: true }); sx.drawImage(img, 0, 0, sc.width, sc.height);
    return { small: sx.getImageData(0, 0, sc.width, sc.height), sw: sc.width, sh: sc.height };
  },
  async setPhotoFromURL(url) {
    try { await this.setPhoto(await urlToDataURL(url)); }
    catch (e) { return toast('Bild konnte nicht geladen werden' + (e?.message ? ': ' + e.message : ''), 'err'); }
    showTab('photochar');
  },

  // ------------------------------------------------------------ Charaktere
  busyOn(msg, sub = '') {
    this.busy++;
    $('#pcs-busy-msg').innerHTML = `${esc(msg)}${sub ? `<div class="hint">${esc(sub)}</div>` : ''}`;
    $('#pcs-busy').classList.remove('hidden');
  },
  busyOff() { if (--this.busy <= 0) { this.busy = 0; $('#pcs-busy').classList.add('hidden'); } },

  async addCharacterFromURL(url) {
    showTab('photochar');
    let d;
    try { d = await urlToDataURL(url); } catch { return toast('Bild konnte nicht geladen werden', 'err'); }
    return this.addCharacter(d);
  },
  async addCharacter(dataURL) {
    if (activeTab() !== 'photochar') showTab('photochar');
    this.busyOn('Figur wird ausgeschnitten …', 'Beim ersten Mal: Ausschneide-Modell wird geladen (einmalig ~170 MB) …');
    let r, img, done = false;
    // Fortschritt beim einmaligen Laden des Ausschneide-Modells zeigen
    const poll = async () => {
      while (!done) {
        await sleep(1000);
        if (done) break;
        try {
          const s = await api('/api/cutout/status');
          if (!done && s.downloading) $('#pcs-busy-msg').innerHTML = `Ausschneide-Modell wird geladen … ${Math.round(s.downloaded_mb || 0)}/${Math.round(s.total_mb || 176)} MB<div class="hint">einmalig – danach geht es schnell</div>`;
          else if (!done && s.ready && !s.loaded) $('#pcs-busy-msg').innerHTML = 'Ausschneide-Modell wird gestartet …';
        } catch { /* egal */ }
      }
    };
    poll();
    try {
      r = await post('/api/cutout', { image: dataURL });
      img = await loadImage(r.image);
    } catch (e) { done = true; this.busyOff(); return toast(e.message || 'Ausschneiden fehlgeschlagen', 'err'); }
    done = true;
    this.busyOff();
    const L = this.newLayer(img);
    if (!L) return toast('Keine Figur im Bild gefunden.', 'err');
    this.layers.push(L);
    this.sel = this.layers.length - 1;
    if (this.photo) this.placeNew(L);
    else toast('Figur ausgeschnitten – jetzt links ein Foto laden', 'ok');
    this.updateUI();
  },

  newLayer(img) {
    const w0 = img.naturalWidth || img.width, h0 = img.naturalHeight || img.height;
    if (!w0 || !h0) return null;
    const c = document.createElement('canvas'); c.width = w0; c.height = h0;
    const x = c.getContext('2d', { willReadFrequently: true }); x.drawImage(img, 0, 0);
    const d = x.getImageData(0, 0, w0, h0).data;
    const alpha = new Uint8Array(w0 * h0);
    const step = Math.max(1, Math.floor(Math.sqrt(w0 * h0 / 60000)));
    const s = [0, 0, 0], q = [0, 0, 0]; let n = 0;
    for (let i = 0, p = 0; i < alpha.length; i++, p += 4) alpha[i] = d[p + 3];
    for (let yy = 0; yy < h0; yy += step) for (let xx = 0; xx < w0; xx += step) {
      const p = (yy * w0 + xx) * 4;
      if (d[p + 3] < 128) continue;
      for (let ch = 0; ch < 3; ch++) { s[ch] += d[p + ch]; q[ch] += d[p + ch] * d[p + ch]; }
      n++;
    }
    const m = s.map(v => n ? v / n : 128), sd = q.map((v, ch) => n ? Math.sqrt(Math.max(1, v / n - m[ch] * m[ch])) : 50);
    const t = document.createElement('canvas'), tk = 48 / Math.max(w0, h0);
    t.width = Math.max(1, Math.round(w0 * tk)); t.height = Math.max(1, Math.round(h0 * tk));
    t.getContext('2d').drawImage(c, 0, 0, t.width, t.height);
    return { img: c, w0, h0, alpha, cstats: { m, sd }, pstats: null, cx: 0, cy: 0, s: 1, rot: 0, flip: 1,
      shadow: num('pcs-shadow') / 100, match: num('pcs-match') / 100, bright: 0, adj: null, adjKey: '', placed: false, thumb: t.toDataURL() };
  },

  /* Neue Figur: Platzierungsziel, falls gesetzt – sonst unten mittig, Höhe ≈ 60 % des Fotos */
  placeNew(L) {
    const { W, H } = this.photo;
    L.placed = true;
    if (this.target) { this.applyTarget(L, this.target); return; }
    L.s = 0.6 * H / L.h0;
    const n = this.layers.filter(x => x.placed && x !== L).length;
    L.cx = W / 2 + (n ? ((n % 2 ? 1 : -1) * Math.ceil(n / 2) * 0.18 * W) : 0);
    L.cy = H * 0.97 - L.h0 * L.s / 2;
    this.regionStats(L);
  },

  cur() { return this.layers[this.sel] || null; },
  removeSel() {
    if (!this.cur()) return;
    this.layers.splice(this.sel, 1);
    this.sel = Math.min(this.sel, this.layers.length - 1);
    this.updateUI();
  },
  order(dir) {
    const i = this.sel, j = i + dir;
    if (!this.cur() || j < 0 || j >= this.layers.length) return;
    [this.layers[i], this.layers[j]] = [this.layers[j], this.layers[i]];
    this.sel = j; this.updateUI();
  },
  select(i) { this.sel = i; this.updateUI(); },

  async reset() {
    if (!this.layers.length && !this.fgAny && !this.target) return;
    if (!await ask('Alle Figuren und den Vordergrund-Pinsel entfernen? Das Foto bleibt.', { ok: 'Zurücksetzen', danger: true })) return;
    this.layers = []; this.sel = -1;
    if (this.fg) this.fg.getContext('2d').clearRect(0, 0, this.fg.width, this.fg.height);
    this.fgAny = false; this.dropTargetCN(this.target); this.target = null; this.renderTarget();
    this.updateUI();
  },

  /* Ebenen-Leiste, Werkzeuge der gewählten Figur, Hinweise auf der Bühne */
  updateUI() {
    const L = this.cur();
    $('#pcs-layers').innerHTML = this.layers.map((l, i) =>
      `<img src="${l.thumb}" data-i="${i}" class="${i === this.sel ? 'sel' : ''}" title="Figur ${i + 1} auswählen">`).join('');
    $$('#pcs-layers img').forEach(im => im.onclick = () => this.select(+im.dataset.i));
    $('#pcs-ltools').classList.toggle('hidden', !L);
    if (L) {
      setNum('pcs-rot', Math.round(L.rot * 180 / Math.PI)); setNum('pcs-shadow', Math.round(L.shadow * 100));
      setNum('pcs-match', Math.round(L.match * 100)); setNum('pcs-bright', Math.round(L.bright * 100));
    }
    const empty = $('#pcs-empty');
    if (!this.photo) { empty.innerHTML = '📷 Links ein Foto laden (klicken, hineinziehen oder Strg+V)'; empty.classList.remove('hidden'); }
    else if (!this.layers.length) { empty.innerHTML = 'Charakter erzeugen (links) oder aus Datei/Galerie laden'; empty.classList.remove('hidden'); empty.classList.add('over'); }
    else empty.classList.add('hidden');
    if (!this.photo) empty.classList.remove('over');
    this.draw();
  },

  // ------------------------------------------------------------ Geometrie
  toPhotoPt(L, lx, ly) {  // Ebenen-Koordinaten (Mitte = 0) → Foto
    const c = Math.cos(L.rot), s = Math.sin(L.rot), x = lx * L.s * L.flip, y = ly * L.s;
    return { x: L.cx + x * c - y * s, y: L.cy + x * s + y * c };
  },
  toLocal(L, px, py) {
    const c = Math.cos(-L.rot), s = Math.sin(-L.rot), dx = px - L.cx, dy = py - L.cy;
    return { x: (dx * c - dy * s) / (L.s * L.flip), y: (dx * s + dy * c) / L.s };
  },
  hitLayer(L, px, py) {
    const p = this.toLocal(L, px, py), x = Math.floor(p.x + L.w0 / 2), y = Math.floor(p.y + L.h0 / 2);
    return x >= 0 && y >= 0 && x < L.w0 && y < L.h0 && L.alpha[y * L.w0 + x] > 40;
  },
  aabb(L) {
    const pts = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => this.toPhotoPt(L, a * L.w0 / 2, b * L.h0 / 2));
    const xs = pts.map(p => p.x), ys = pts.map(p => p.y);
    return { x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) };
  },
  disp(p) { const v = this.view; return { x: v.ox + p.x * v.vs, y: v.oy + p.y * v.vs }; },
  shadowGeom(L) {
    const foot = this.toPhotoPt(L, 0, L.h0 / 2 - L.h0 * 0.01);
    const b = this.aabb(L), wid = Math.max(8, Math.min(b.x1 - b.x0, L.w0 * L.s) * 0.8);
    return { x: foot.x, y: foot.y, rx: wid / 2, ry: wid * 0.1 };
  },

  // ------------------------------------------------------------ Farbe angleichen
  /* Mittelwert/Streuung der Fotofarben rund um die Figur (aus der kleinen Fotokopie) */
  regionStats(L) {
    const P = this.photo; if (!P) return;
    const b = this.aabb(L), mx = (b.x1 - b.x0) * 0.3, my = (b.y1 - b.y0) * 0.3;
    const k = P.sw / P.W;
    const x0 = Math.max(0, Math.floor((b.x0 - mx) * k)), x1 = Math.min(P.sw, Math.ceil((b.x1 + mx) * k));
    const y0 = Math.max(0, Math.floor((b.y0 - my) * k)), y1 = Math.min(P.sh, Math.ceil((b.y1 + my) * k));
    const d = P.small.data, s = [0, 0, 0], q = [0, 0, 0]; let n = 0;
    for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) {
      const p = (y * P.sw + x) * 4;
      for (let c = 0; c < 3; c++) { s[c] += d[p + c]; q[c] += d[p + c] * d[p + c]; }
      n++;
    }
    if (!n) { L.pstats = null; return; }
    const m = s.map(v => v / n);
    L.pstats = { m, sd: q.map((v, c) => Math.sqrt(Math.max(1, v / n - m[c] * m[c]))) };
  },
  /* Figur mit Farbangleichung + Helligkeit (zwischengespeichert, nur bei Änderung neu berechnet) */
  adjusted(L) {
    const st = L.pstats, m = st ? L.match : 0;
    if (!m && !L.bright) return L.img;
    const key = `${m}|${L.bright}|${st ? st.m.join(',') + st.sd.join(',') : ''}`;
    if (L.adj && L.adjKey === key) return L.adj;
    const lut = [0, 1, 2].map(c => {
      const mc = L.cstats.m[c], sc = L.cstats.sd[c];
      const k = st ? 1 + (Math.min(1.6, Math.max(0.6, st.sd[c] / sc)) - 1) * m * 0.7 : 1;
      const shift = st ? (st.m[c] - mc) * m * 0.75 : 0;
      const t = new Uint8ClampedArray(256);
      for (let v = 0; v < 256; v++) t[v] = ((v - mc) * k + mc + shift) * (1 + L.bright);
      return t;
    });
    const c = L.adj || document.createElement('canvas');
    c.width = L.w0; c.height = L.h0;
    const x = c.getContext('2d');
    x.clearRect(0, 0, L.w0, L.h0); x.drawImage(L.img, 0, 0);
    const id = x.getImageData(0, 0, L.w0, L.h0), d = id.data;
    for (let p = 0; p < d.length; p += 4) { if (!d[p + 3]) continue; d[p] = lut[0][d[p]]; d[p + 1] = lut[1][d[p + 1]]; d[p + 2] = lut[2][d[p + 2]]; }
    x.putImageData(id, 0, 0);
    L.adj = c; L.adjKey = key;
    return c;
  },

  // ------------------------------------------------------------ Zeichnen (in Foto-Koordinaten)
  drawShadow(ctx, L) {
    if (!(L.shadow > 0)) return;
    const g = this.shadowGeom(L);
    ctx.save();
    ctx.translate(g.x, g.y); ctx.scale(1, g.ry / g.rx);
    const gr = ctx.createRadialGradient(0, 0, 0, 0, 0, g.rx);
    gr.addColorStop(0, `rgba(0,0,0,${0.8 * L.shadow})`);
    gr.addColorStop(0.45, `rgba(0,0,0,${0.5 * L.shadow})`);
    gr.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = gr; ctx.beginPath(); ctx.arc(0, 0, g.rx, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  },
  drawLayer(ctx, L, src = null) {
    ctx.save();
    ctx.translate(L.cx, L.cy); ctx.rotate(L.rot); ctx.scale(L.s * L.flip, L.s);
    ctx.drawImage(src || this.adjusted(L), -L.w0 / 2, -L.h0 / 2);
    ctx.restore();
  },

  /* Bühne: Größe an Spalte und Foto anpassen */
  layout() {
    const wrap = $('#pc-stage'); if (!wrap) return;
    const cw = wrap.clientWidth; if (!cw) return;
    const P = this.photo, maxH = Math.max(280, innerHeight * 0.62);
    const ch = P ? Math.max(200, Math.min(cw * P.H / P.W, maxH)) : 340;
    const dpr = window.devicePixelRatio || 1;
    const vs = P ? Math.min(cw / P.W, ch / P.H) : 1;
    this.view = { cw, ch, vs, ox: P ? (cw - P.W * vs) / 2 : 0, oy: P ? (ch - P.H * vs) / 2 : 0, dpr };
    this.cv.style.height = ch + 'px';
    this.cv.width = Math.round(cw * dpr); this.cv.height = Math.round(ch * dpr);
    this.tmp.width = this.cv.width; this.tmp.height = this.cv.height;
    this.photoC = null;  // Foto in Anzeigegröße neu zwischenspeichern
    this.draw(true);
  },
  draw(now = false) {
    if (now) { this.raf && cancelAnimationFrame(this.raf); this.raf = 0; return this.paint(); }
    if (this.raf) return;
    this.raf = requestAnimationFrame(() => { this.raf = 0; this.paint(); });
  },
  paint() {
    const ctx = this.ctx, v = this.view, P = this.photo;
    if (!ctx || !v.cw) return;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.cv.width, this.cv.height);
    if (!P) return;
    const d = v.dpr, rx = v.ox * d, ry = v.oy * d, rw = P.W * v.vs * d, rh = P.H * v.vs * d;
    if (!this.photoC) {  // Foto einmal pro Bühnengröße herunterrechnen – flüssiges Ziehen auch bei großen Fotos
      const c = this.photoC = document.createElement('canvas');
      c.width = Math.max(1, Math.round(rw)); c.height = Math.max(1, Math.round(rh));
      const x = c.getContext('2d'); x.imageSmoothingQuality = 'high'; x.drawImage(P.img, 0, 0, c.width, c.height);
    }
    ctx.drawImage(this.photoC, rx, ry, rw, rh);
    ctx.setTransform(d * v.vs, 0, 0, d * v.vs, rx, ry);
    this.layers.forEach(L => { if (L.placed) { this.drawShadow(ctx, L); this.drawLayer(ctx, L); } });
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    if (this.fgAny) {  // Foto-Teile vor der Figur
      const t = this.tmp, tx = t.getContext('2d');
      tx.globalCompositeOperation = 'source-over'; tx.clearRect(0, 0, t.width, t.height);
      tx.drawImage(this.photoC, rx, ry, rw, rh);
      tx.globalCompositeOperation = 'destination-in'; tx.drawImage(this.fg, rx, ry, rw, rh);
      tx.globalCompositeOperation = 'source-over';
      ctx.drawImage(t, 0, 0);
      if (this.tool === 'fg') {  // im Pinsel-Modus rot markieren
        tx.clearRect(0, 0, t.width, t.height);
        tx.fillStyle = '#ff3d6e'; tx.fillRect(rx, ry, rw, rh);
        tx.globalCompositeOperation = 'destination-in'; tx.drawImage(this.fg, rx, ry, rw, rh);
        tx.globalCompositeOperation = 'source-over';
        ctx.globalAlpha = 0.4; ctx.drawImage(t, 0, 0); ctx.globalAlpha = 1;
      }
    }
    if (this.rmAny) {  // Entfernen-Pinsel: halbtransparent gelb (im Werkzeug kräftiger)
      const t = this.tmp, tx = t.getContext('2d');
      tx.globalCompositeOperation = 'source-over'; tx.clearRect(0, 0, t.width, t.height);
      tx.fillStyle = '#ffb020'; tx.fillRect(rx, ry, rw, rh);
      tx.globalCompositeOperation = 'destination-in'; tx.drawImage(this.rm, rx, ry, rw, rh);
      tx.globalCompositeOperation = 'source-over';
      ctx.globalAlpha = this.tool === 'rm' ? 0.55 : 0.3; ctx.drawImage(t, 0, 0); ctx.globalAlpha = 1;
    }
    ctx.setTransform(d, 0, 0, d, 0, 0);  // ab hier in CSS-Pixeln der Bühne
    if ($('#pcs-objs')?.checked && this.objects.length) this.paintObjects(ctx);
    if (this.target) {
      const a = this.disp(this.target.anchor);
      ctx.strokeStyle = '#fff'; ctx.lineWidth = 2; ctx.fillStyle = '#7c6cff';
      ctx.beginPath(); ctx.arc(a.x, a.y, 6, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    }
    const L = this.cur();
    if (L && L.placed && this.tool === 'move') this.paintHandles(ctx, L);
    if ((this.tool === 'fg' || this.tool === 'rm') && this.hover) {
      ctx.strokeStyle = this.erase ? '#fff' : this.tool === 'rm' ? '#ffb020' : '#ff3d6e'; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(this.hover.x, this.hover.y, +$('#pcs-brush').value / 2, 0, Math.PI * 2); ctx.stroke();
    }
  },
  handles(L) {  // Griffe in Bühnen-Koordinaten
    const c = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => this.disp(this.toPhotoPt(L, a * L.w0 / 2, b * L.h0 / 2)));
    const top = this.disp(this.toPhotoPt(L, 0, -L.h0 / 2));
    const ang = L.rot - Math.PI / 2;
    const rot = { x: top.x + Math.cos(ang) * 26, y: top.y + Math.sin(ang) * 26 };
    return { c, top, rot };
  },
  paintHandles(ctx, L) {
    const h = this.handles(L);
    ctx.strokeStyle = '#7c6cff'; ctx.lineWidth = 1.5; ctx.setLineDash([5, 4]);
    ctx.beginPath(); h.c.forEach((p, i) => i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)); ctx.closePath(); ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath(); ctx.moveTo(h.top.x, h.top.y); ctx.lineTo(h.rot.x, h.rot.y); ctx.stroke();
    ctx.fillStyle = '#fff';
    h.c.forEach(p => { ctx.fillRect(p.x - 5, p.y - 5, 10, 10); ctx.strokeRect(p.x - 5, p.y - 5, 10, 10); });
    ctx.beginPath(); ctx.arc(h.rot.x, h.rot.y, 6, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  },
  paintObjects(ctx) {
    ctx.font = '11px system-ui, sans-serif'; ctx.lineWidth = 1.2;
    this.objects.forEach(o => {
      const a = this.disp({ x: o.box[0], y: o.box[1] }), b = this.disp({ x: o.box[2], y: o.box[3] });
      const col = o === this.hoverObj ? '#ff6cab' : 'rgba(124,108,255,.9)';
      ctx.strokeStyle = col;
      if (o.polygon) {  // Umriss statt Rahmen, wenn der Server ihn liefert
        ctx.beginPath(); o.polygon.forEach((p, i) => { const q = this.disp({ x: p[0], y: p[1] }); i ? ctx.lineTo(q.x, q.y) : ctx.moveTo(q.x, q.y); });
        ctx.closePath(); ctx.stroke();
        if (o === this.hoverObj) { ctx.fillStyle = 'rgba(255,108,171,.15)'; ctx.fill(); }
      } else ctx.strokeRect(a.x, a.y, b.x - a.x, b.y - a.y);
      const label = o.label_de || o.label || '';
      const tw = ctx.measureText(label).width + 8;
      ctx.fillStyle = col; ctx.fillRect(a.x, Math.max(0, a.y - 15), tw, 15);
      ctx.fillStyle = '#fff'; ctx.fillText(label, a.x + 4, Math.max(0, a.y - 15) + 11);
    });
  },

  // ------------------------------------------------------------ Maus / Stift
  bindStage() {
    const cv = this.cv, wrap = $('#pc-stage');
    const pt = e => { const r = cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
    const toP = p => ({ x: (p.x - this.view.ox) / this.view.vs, y: (p.y - this.view.oy) / this.view.vs });
    let drag = null;
    cv.addEventListener('pointerdown', e => {
      if (!this.photo || e.button !== 0) return;
      const p = pt(e), q = toP(p);
      cv.setPointerCapture(e.pointerId);
      if (this.tool === 'fg' || this.tool === 'rm') { drag = { kind: 'brush', last: q }; this.brush(q, q); return; }
      if (this.placeMode || e.altKey) { drag = { kind: 'place', q }; return; }
      const L = this.cur();
      if (L && L.placed) {  // zuerst die Griffe der gewählten Figur
        const h = this.handles(L), near = (a, r = 9) => Math.hypot(a.x - p.x, a.y - p.y) <= r;
        if (near(h.rot)) { drag = { kind: 'rot', L, a0: Math.atan2(q.y - L.cy, q.x - L.cx), r0: L.rot }; return; }
        if (h.c.some(c => near(c))) { drag = { kind: 'scale', L, d0: Math.hypot(q.x - L.cx, q.y - L.cy), s0: L.s }; return; }
      }
      for (let i = this.layers.length - 1; i >= 0; i--) {
        const l = this.layers[i];
        if (l.placed && this.hitLayer(l, q.x, q.y)) {
          if (i !== this.sel) this.select(i);
          drag = { kind: 'move', L: l, dx: q.x - l.cx, dy: q.y - l.cy, p0: p };
          return;
        }
      }
      drag = { kind: 'none', p0: p, q };
    });
    cv.addEventListener('pointermove', e => {
      const p = pt(e), q = toP(p);
      const brushT = this.tool === 'fg' || this.tool === 'rm';
      if (brushT) { this.hover = p; if (!drag) this.draw(); }
      if (!drag) {  // Objekt unter der Maus hervorheben
        const o = this.tool === 'move' && $('#pcs-objs').checked ? this.objectAt(q) : null;
        if (o !== this.hoverObj) { this.hoverObj = o; this.draw(); }
        cv.style.cursor = brushT ? 'none' : this.placeMode || e.altKey ? 'crosshair' : o ? 'pointer' : 'default';
        return;
      }
      const L = drag.L;
      if (drag.kind === 'brush') { this.brush(drag.last, q); drag.last = q; }
      else if (drag.kind === 'move') { L.cx = q.x - drag.dx; L.cy = q.y - drag.dy; drag.moved = true; }
      else if (drag.kind === 'scale') { L.s = Math.max(0.02, drag.s0 * Math.hypot(q.x - L.cx, q.y - L.cy) / Math.max(1, drag.d0)); drag.moved = true; }
      else if (drag.kind === 'rot') {
        let r = drag.r0 + Math.atan2(q.y - L.cy, q.x - L.cx) - drag.a0;
        r = Math.atan2(Math.sin(r), Math.cos(r));
        if (e.shiftKey) r = Math.round(r / (Math.PI / 12)) * (Math.PI / 12);
        L.rot = r; setNum('pcs-rot', Math.round(r * 180 / Math.PI)); drag.moved = true;
      }
      this.draw();
    });
    const end = e => {
      const d = drag; drag = null;
      if (!d) return;
      if (d.kind === 'brush') return this.draw();
      if (d.kind === 'place') return this.placeAt(d.q);
      if (d.kind === 'none') {  // Klick ohne Ziehen auf ein erkanntes Objekt → Platzierungs-Menü
        const p = pt(e);
        if (Math.hypot(p.x - d.p0.x, p.y - d.p0.y) < 5) {
          const o = $('#pcs-objs').checked ? this.objectAt(d.q) : null;
          if (o) return this.objectMenu(o, e.clientX, e.clientY);
          if (this.sel >= 0) this.select(-1);
        }
        return;
      }
      if (d.L && d.moved) { this.regionStats(d.L); this.draw(); }
    };
    cv.addEventListener('pointerup', end);
    cv.addEventListener('pointercancel', () => { drag = null; });
    cv.addEventListener('pointerleave', () => { if (this.hover) { this.hover = null; this.draw(); } });
    cv.addEventListener('wheel', e => {
      const L = this.cur();
      if (!this.photo || !L || this.tool !== 'move') return;
      e.preventDefault();
      if (e.shiftKey) {
        L.rot = Math.atan2(Math.sin(L.rot + Math.sign(e.deltaY || e.deltaX) * Math.PI / 36), Math.cos(L.rot + Math.sign(e.deltaY || e.deltaX) * Math.PI / 36));
        setNum('pcs-rot', Math.round(L.rot * 180 / Math.PI));
      } else L.s = Math.max(0.02, L.s * Math.pow(1.1, -Math.sign(e.deltaY)));
      clearTimeout(this.wheelT); this.wheelT = setTimeout(() => { this.regionStats(L); this.draw(); }, 250);
      this.draw();
    }, { passive: false });
    // Bild auf die Bühne ziehen: ohne Foto = Foto, sonst = neue Figur
    wrap.addEventListener('dragover', e => { e.preventDefault(); wrap.classList.add('drag'); });
    wrap.addEventListener('dragleave', () => wrap.classList.remove('drag'));
    wrap.addEventListener('drop', async e => {
      e.preventDefault(); wrap.classList.remove('drag');
      const src = await this.dropSource(e);
      if (!src) return;
      if (this.photo) this.addCharacter(src); else this.setPhoto(src);
    });
  },
  brush(a, b) {
    const rm = this.tool === 'rm', x = (rm ? this.rm : this.fg).getContext('2d');
    x.globalCompositeOperation = this.erase ? 'destination-out' : 'source-over';
    x.strokeStyle = '#fff'; x.lineCap = x.lineJoin = 'round';
    x.lineWidth = +$('#pcs-brush').value / this.view.vs;
    x.beginPath(); x.moveTo(a.x, a.y); x.lineTo(b.x, b.y); x.stroke();
    x.globalCompositeOperation = 'source-over';
    if (!this.erase) { if (rm) this.rmAny = true; else this.fgAny = true; }
    this.draw();
  },

  // ------------------------------------------------------------ Szene erkennen + Platzieren
  async analyze(quiet) {
    if (!this.photo) return quiet ? null : toast('Erst ein Foto laden.', 'err');
    const P = this.photo, rev = P.rev, msg = $('#pcs-scene-msg');
    msg.textContent = 'Erkenne Szene …';
    let r;
    try { r = await post('/api/scene/analyze', { image: await this.photoForAnalyze() }); }
    catch (e) { msg.textContent = 'Szene nicht erkannt' + (e?.message ? ': ' + e.message : ''); if (!quiet) toast(e.message, 'err'); return; }
    if (this.photo !== P || P.rev !== rev) return;  // inzwischen anderes Foto bzw. Foto verändert
    const kx = P.W / (r.width || P.W), ky = P.H / (r.height || P.H);
    this.objects = (r.objects || []).filter(o => Array.isArray(o.box) && o.box.length === 4).map(o => ({
      ...o, box: [o.box[0] * kx, o.box[1] * ky, o.box[2] * kx, o.box[3] * ky],
      polygon: Array.isArray(o.polygon) && o.polygon.length >= 3 ? o.polygon.map(p => [p[0] * kx, p[1] * ky]) : null,
      keypoints: Array.isArray(o.keypoints) && o.keypoints.length === 17 ? o.keypoints.map(k => k ? [k[0] * kx, k[1] * ky, k[2] ?? 1] : null) : null,
      anchor: o.anchor ? { x: o.anchor.x * kx, y: o.anchor.y * ky } : { x: (o.box[0] + o.box[2]) / 2 * kx, y: o.box[3] * ky },
      figure_h: o.figure_h ? o.figure_h * ky : null,
      alt: o.alt ? { ...o.alt, anchor: o.alt.anchor ? { x: o.alt.anchor.x * kx, y: o.alt.anchor.y * ky } : null, figure_h: o.alt.figure_h ? o.alt.figure_h * ky : null } : null,
    }));
    this.floorY = r.floor_y_hint != null ? r.floor_y_hint * ky : null;
    msg.textContent = this.objects.length ? `${this.objects.length} Objekt${this.objects.length > 1 ? 'e' : ''} erkannt – Rahmen anklicken zum Platzieren` : 'Keine passenden Objekte erkannt';
    this.draw();
  },
  /* Für die Erkennung reicht eine verkleinerte Kopie (schneller, weniger Daten) */
  async photoForAnalyze() {
    const P = this.photo, k = Math.min(1, 1280 / Math.max(P.W, P.H));
    if (k === 1 && P.src.startsWith('data:')) return P.src;
    const c = document.createElement('canvas'); c.width = Math.round(P.W * k); c.height = Math.round(P.H * k);
    c.getContext('2d').drawImage(P.img, 0, 0, c.width, c.height);
    return c.toDataURL('image/jpeg', 0.9);
  },
  objectAt(q) {  // kleinstes Objekt unter dem Punkt
    let best = null, ba = Infinity;
    this.objects.forEach(o => {
      const [x1, y1, x2, y2] = o.box;
      if (q.x >= x1 && q.x <= x2 && q.y >= y1 && q.y <= y2 && (x2 - x1) * (y2 - y1) < ba) { best = o; ba = (x2 - x1) * (y2 - y1); }
    });
    return best;
  },
  objectMenu(o, x, y) {
    const name = o.label_de || o.label || 'Objekt';
    const it = (label, pose, how) => ({ label, act: () => this.setTarget(this.targetFor(o, pose, how)) });
    const main = { sitting: 'sitting', lying: 'lying', riding: 'ride', standing: 'standing' }[o.pose];
    const items = {
      seat: [it('🪑 Hier hinsetzen', 'sitting', 'on'), it('🧍 Daneben stellen', 'standing', 'beside')],
      bed: [it('🪑 Hier hinsetzen', 'sitting', 'on'), it('🛏 Hier hinlegen', 'lying', 'on')],
      person: [it('🧍 Daneben stellen', 'standing', 'beside')],
      ride: [it('🐎 Hier draufsetzen', main && main !== 'standing' ? main : 'ride', 'on')],
      table: [it('🧍 Davor stellen', 'standing', 'front')],
    }[o.kind] || [it('🧍 Daneben stellen', 'standing', 'beside')];
    const edit = [{ label: '🧽 Entfernen', act: () => this.eraseObject(o) }];
    if (o.kind === 'person') edit.push({ label: '🔁 Durch Charakter ersetzen', act: () => this.replacePerson(o) });
    CtxMenu.open(x, y, [{ label: `<b>${esc(name)}</b>`, off: true, act: () => {} }, '-', ...items, '-', ...edit]);
  },
  targetFor(o, pose, how) {
    const [x1, , x2, y2] = o.box, W = this.photo.W, name = o.label_de || o.label || 'Objekt';
    const fh = o.figure_h || (o.box[3] - o.box[1]) * (o.kind === 'person' ? 1 : 1.6);
    let anchor = { ...o.anchor }, figH = fh;
    if (how === 'beside' && o.alt?.anchor) {  // Server kennt den Stehplatz neben dem Sitz
      anchor = { ...o.alt.anchor }; if (o.alt.figure_h > 0) figH = o.alt.figure_h;
    } else if (how === 'beside') {  // auf die Seite mit mehr Platz, Füße auf Höhe der Objekt-Unterkante
      const right = (x1 + x2) / 2 < W / 2, gap = fh * 0.22;
      anchor = { x: Math.max(0, Math.min(W, right ? x2 + gap : x1 - gap)), y: y2 };
    } else if (how === 'front') anchor = { x: (x1 + x2) / 2, y: Math.min(this.photo.H, y2 + fh * 0.04) };
    const { text, neg } = this.poseSpec(pose);
    const label = { sitting: `sitzend auf ${name}`, lying: `liegend auf ${name}`, ride: `reitend auf ${name}` }[pose]
      || (how === 'front' ? `stehend vor ${name}` : `stehend neben ${name}`);
    return { anchor, figure_h: figH, pose, text, label, neg };
  },
  /* Prompt-Zusatz + Negativ je Haltung. Das Möbelstück steht schon im Foto – WAI soll es nicht mitmalen
     (sonst wird es mit ausgeschnitten): „invisible chair“ = sitzt auf nichts, Möbel/Tiere zusätzlich im Negativ-Prompt */
  poseSpec(pose) {
    const NO_SEAT = 'couch, sofa, chair, bench, stool, bed, furniture, cushion';
    if (pose === 'sitting') return { text: 'sitting, invisible chair, full body', neg: NO_SEAT };
    if (pose === 'lying') return { text: 'lying, on back, full body', neg: NO_SEAT + ', pillow, blanket' };
    if (pose === 'ride') return { text: 'sitting, straddling, invisible chair, full body', neg: NO_SEAT + ', horse, bicycle, motorcycle' };
    return { text: 'standing, full body', neg: '' };
  },
  /* Freier Bodenpunkt (Alt+Klick / „📍 Hier hinstellen“): Größe aus der Perspektive der erkannten Objekte schätzen */
  placeAt(q) {
    this.setPlaceMode(false);
    this.setTarget({ anchor: { x: q.x, y: q.y }, figure_h: this.estimateHeight(q.y), pose: 'standing', text: 'standing, full body', label: 'stehend (Punkt im Foto)' });
  },
  estimateHeight(y) {
    const H = this.photo.H, refs = this.objects.filter(o => o.figure_h > 0 && o.anchor).map(o => ({ y: o.anchor.y, h: o.figure_h }));
    if (!refs.length) return null;  // ohne Bezug: Größe beibehalten
    const hz = (this.floorY != null && this.floorY < H * 0.9 ? Math.min(this.floorY, H * 0.6) : H * 0.35);
    const clamp = h => Math.max(H * 0.05, Math.min(H * 1.5, h));
    if (refs.length >= 2) {  // lineare Regression h = a + b·y (weiter unten = größer)
      const n = refs.length, my = refs.reduce((s, r) => s + r.y, 0) / n, mh = refs.reduce((s, r) => s + r.h, 0) / n;
      const sxy = refs.reduce((s, r) => s + (r.y - my) * (r.h - mh), 0), sxx = refs.reduce((s, r) => s + (r.y - my) ** 2, 0);
      if (sxx > 1 && sxy > 0) return clamp(mh + sxy / sxx * (y - my));
    }
    const ref = refs.reduce((a, b) => Math.abs(b.y - y) < Math.abs(a.y - y) ? b : a);
    return clamp(ref.h * Math.max(H * 0.05, y - hz) / Math.max(H * 0.05, ref.y - hz));
  },
  setTarget(t) {
    if (this.target && this.target !== t) this.dropTargetCN(this.target);  // übernommene Pose passt nicht mehr
    this.target = t;
    this.renderTarget();
    const L = this.cur();
    if (L && L.placed) this.applyTarget(L, t);
    this.draw();
  },
  /* Figur aufs Ziel setzen: Höhe = figure_h; sitzend/reitend: Hüfte (≈55 % der Höhe) aufs Ziel, sonst Fußmitte
     (t.foot: immer Unterkante – „wie die Person“, figure_h ist dann die Höhe der Person in ihrer Haltung) */
  applyTarget(L, t) {
    if (t.figure_h > 0) L.s = t.pose === 'lying' ? t.figure_h / Math.max(L.w0, L.h0) : t.figure_h / L.h0;
    const ly = !t.foot && (t.pose === 'sitting' || t.pose === 'ride') ? -L.h0 / 2 + 0.55 * L.h0 : L.h0 / 2;
    const off = this.toPhotoPt({ ...L, cx: 0, cy: 0 }, 0, ly);
    L.cx = t.anchor.x - off.x; L.cy = t.anchor.y - off.y;
    L.placed = true;
    this.regionStats(L);
    this.draw();
  },
  renderTarget() {
    const box = $('#pcc-pose'); if (!box) return;
    const t = this.target, cn = t?.cnTok && this.ownsCN(t);
    box.innerHTML = t ? `<span class="pc-chip" title="Wird beim Generieren an den Prompt angehängt: ${esc(t.text)}${t.neg ? ' · Negativ: ' + esc(t.neg) : ''}${cn ? ' · ControlNet „Pose“ mit der Haltung der Person ist an (wird mit der Haltung entfernt)' : ''}">Haltung: ${esc(t.label)}${cn ? ' · 🕺 Pose' : ''} <button title="Haltung entfernen${cn ? ' (schaltet auch ControlNet „Pose“ aus)' : ''}">✕</button></span>` : '';
    const b = $('button', box); if (b) b.onclick = () => { this.dropTargetCN(this.target); this.target = null; this.renderTarget(); this.draw(); };
  },

  // ------------------------------------------------------------ Entfernen (LaMa) + Foto-Verlauf
  /* Aktuelles Foto als Daten-URL in voller Auflösung */
  photoDataURL() {
    const P = this.photo;
    if (P.src.startsWith('data:')) return P.src;
    const c = document.createElement('canvas'); c.width = P.W; c.height = P.H;
    c.getContext('2d').drawImage(P.img, 0, 0);
    return c.toDataURL('image/png');
  },
  /* Maske fürs Entfernen eines Objekts: Umriss (sonst Rahmen) gefüllt, um ~1,5 % der längeren Fotoseite
     vergrößert (Füllen + Umriss mit runder Linie = Dilatation), unten etwas mehr für den Kontaktschatten */
  objectMask(o) {
    const P = this.photo, W = P.W, H = P.H;
    const [x1, y1, x2, y2] = o.box;
    const poly = o.polygon || [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];
    const d = Math.max(3, Math.round(0.015 * Math.max(W, H)));
    const M = document.createElement('canvas'); M.width = W; M.height = H;
    const x = M.getContext('2d');
    x.fillStyle = '#000'; x.fillRect(0, 0, W, H);
    x.fillStyle = x.strokeStyle = '#fff'; x.lineJoin = x.lineCap = 'round'; x.lineWidth = 2 * d;
    [0, d * 0.5, d].forEach(dy => {  // nach unten verschmiert = Schatten unter dem Objekt mit erfassen
      x.beginPath(); poly.forEach((p, i) => i ? x.lineTo(p[0], p[1] + dy) : x.moveTo(p[0], p[1] + dy)); x.closePath();
      x.fill(); x.stroke();
    });
    return M;
  },
  /* Maske an /api/erase schicken, Foto-Pixel ersetzen (Figuren bleiben). true = geklappt */
  async eraseWith(mask, what) {
    if (!this.photo) { toast('Erst ein Foto laden.', 'err'); return false; }
    if (this.busy) { toast('Bitte warten – es läuft gerade etwas.', 'err'); return false; }
    const P = this.photo;
    this.busyOn(`Entferne ${what} …`, '(beim ersten Mal wird das Modell geladen, ~200 MB)');
    let done = false;
    (async () => {  // Fortschritt, falls das Entfernen-Modell gerade heruntergeladen wird
      while (!done) {
        await sleep(1200);
        if (done) break;
        try {
          const h = (await api('/api/helpers')).find(x => x.id === 'erase');
          if (!done && h?.downloading) $('#pcs-busy-msg').innerHTML = `Entfernen-Modell wird geladen … ${Math.round(h.downloaded_mb || 0)}/${Math.round(h.size_mb || 200)} MB<div class="hint">einmalig – danach geht es schnell</div>`;
        } catch { /* egal */ }
      }
    })();
    let img, src;
    try {
      const before = this.photoDataURL();
      const r = await post('/api/erase', { image: before, mask: mask.toDataURL('image/png') });
      img = await loadImage(r.image); src = r.image;
      if (this.photo !== P) throw new Error('Inzwischen wurde ein anderes Foto geladen.');
      const w = img.naturalWidth || img.width, h = img.naturalHeight || img.height;
      if (w !== P.W || h !== P.H) {  // sicherheitshalber auf Fotogröße bringen
        const c = document.createElement('canvas'); c.width = P.W; c.height = P.H;
        c.getContext('2d').drawImage(img, 0, 0, P.W, P.H);
        src = c.toDataURL('image/png'); img = await loadImage(src);
      }
      this.undo.push(before);
      if (this.undo.length > this.UNDO_MAX) this.undo.shift();
    } catch (e) {
      done = true; this.busyOff();
      toast('Entfernen fehlgeschlagen' + (e?.message ? ': ' + e.message : ''), 'err');
      return false;
    }
    done = true; this.busyOff();
    this.replacePhoto(img, src);
    return true;
  },
  /* Foto-Pixel tauschen (gleiche Größe) – Figuren, Pinsel, Ziel bleiben */
  replacePhoto(img, src) {
    const P = this.photo;
    Object.assign(P, { img, src, ...this.smallOf(img, P.W, P.H) });
    P.rev++;
    this.photoC = null;
    $('#pc-drop-img').src = src;
    this.layers.forEach(L => { if (L.placed) { this.regionStats(L); L.adjKey = ''; } });
    this.updateUndo();
    this.draw();
  },
  async undoPhoto() {
    if (!this.photo || !this.undo.length || this.busy) return;
    const src = this.undo.pop();
    let img; try { img = await loadImage(src); } catch { this.updateUndo(); return toast('Früherer Stand konnte nicht geladen werden', 'err'); }
    this.replacePhoto(img, src);
    this.analyze(true);
  },
  updateUndo() {
    const b = $('#pcs-undo'); if (!b) return;
    b.disabled = !this.undo.length;
    b.title = this.undo.length ? `Letztes Entfernen rückgängig machen (${this.undo.length} Schritt${this.undo.length > 1 ? 'e' : ''} möglich)` : 'Noch nichts entfernt';
  },
  async eraseObject(o) {
    const name = o.label_de || o.label || 'Objekt';
    if (!await this.eraseWith(this.objectMask(o), name)) return false;
    this.objects = this.objects.filter(x => x !== o);
    if (this.hoverObj === o) this.hoverObj = null;
    this.draw();
    toast(`${name} entfernt – „↶ Foto zurück“ macht es rückgängig`, 'ok');
    this.analyze(true);  // Szene leise neu erkennen
    return true;
  },
  clearRm() { if (this.rm) this.rm.getContext('2d').clearRect(0, 0, this.rm.width, this.rm.height); this.rmAny = false; },
  /* Entfernen-Pinsel: bemalte Fläche als Maske (weiß auf schwarz) */
  rmMask() {
    const P = this.photo, M = document.createElement('canvas'); M.width = P.W; M.height = P.H;
    const x = M.getContext('2d', { willReadFrequently: true });
    x.fillStyle = '#000'; x.fillRect(0, 0, P.W, P.H); x.drawImage(this.rm, 0, 0);
    const d = x.getImageData(0, 0, P.W, P.H).data;
    for (let p = 0; p < d.length; p += 4) if (d[p] > 20) return M;
    return null;
  },
  async eraseBrush() {
    if (!this.photo) return toast('Erst ein Foto laden.', 'err');
    const m = this.rmAny ? this.rmMask() : null;
    if (!m) return toast('Erst mit dem Entfernen-Pinsel über das malen, was weg soll.', 'err');
    if (!await this.eraseWith(m, 'die bemalte Fläche')) return;
    this.clearRm(); this.draw();
    toast('Entfernt – „↶ Foto zurück“ macht es rückgängig', 'ok');
    this.analyze(true);
  },

  // ------------------------------------------------------------ Person durch Charakter ersetzen
  /* Haltung aus den Körperpunkten (COCO-17): sitzend, wenn Hüfte und Knie etwa auf einer Höhe sind */
  personPose(o) {
    const [x1, y1, x2, y2] = o.box, bw = x2 - x1, bh = y2 - y1;
    if (bw > bh * 1.3) return 'lying';
    const k = o.keypoints; if (!k) return 'standing';
    const ok = i => k[i] && (k[i][2] ?? 1) >= 0.3;
    const y = (a, b) => ok(a) && ok(b) ? (k[a][1] + k[b][1]) / 2 : ok(a) ? k[a][1] : ok(b) ? k[b][1] : null;
    const sh = y(5, 6), hip = y(11, 12), knee = y(13, 14);
    if (sh == null || hip == null || knee == null) return 'standing';
    return Math.abs(knee - hip) < 0.35 * Math.abs(hip - sh) ? 'sitting' : 'standing';
  },
  async replacePerson(o) {
    if (!this.photo) return;
    const pose = this.personPose(o);
    if (!await this.eraseObject(o)) return;
    const [x1, y1, x2, y2] = o.box, bw = x2 - x1, bh = y2 - y1;
    let { text, neg } = this.poseSpec(pose);
    // Mit übernommener Pose bestimmt das Pose-Bild die Haltung – „standing“ im Prompt würde z. B. einen Schritt
    // nach vorn wieder zu geradem Stehen machen
    if (o.keypoints && pose === 'standing') text = 'full body';
    const t = { anchor: { x: (x1 + x2) / 2, y: y2 }, figure_h: pose === 'lying' ? Math.max(bw, bh) : bh, pose, text, neg,
      foot: true, label: o.keypoints ? 'wie die Person (Pose übernommen)' : 'wie die Person' };
    if (o.keypoints) t.cnTok = this.setPoseCN(o);
    this.setTarget(t);
    if (t.cnTok) toast('Pose übernommen (ControlNet „Pose“, erster Einsatz lädt ~2,5 GB)', 'ok');
  },
  /* COCO-17 → OpenPose-18 (Hals = Mitte der Schultern); Punkte mit zu kleiner Sicherheit fallen weg */
  cocoToOP(k) {
    const MAP = [0, -1, 6, 8, 10, 5, 7, 9, 12, 14, 16, 11, 13, 15, 2, 1, 4, 3];
    const ok = i => k[i] && (k[i][2] ?? 1) >= 0.3;
    return MAP.map(i => i === -1 ? (ok(5) && ok(6) ? [(k[5][0] + k[6][0]) / 2, (k[5][1] + k[6][1]) / 2] : null)
      : ok(i) ? [k[i][0], k[i][1]] : null);
  },
  /* Pose der Person als OpenPose-Bild (Generierungsgröße, Figur mittig, ~85 % der Höhe) → ControlNet „Pose“ im Panel pc */
  setPoseCN(o) {
    const W = Math.round(num('pc-width')) || 832, H = Math.round(num('pc-height')) || 1216;
    const op = this.cocoToOP(o.keypoints);
    if (op.filter(Boolean).length < 4) return null;
    const [x1, y1, x2, y2] = o.box, bw = Math.max(1, x2 - x1), bh = Math.max(1, y2 - y1);
    const s = Math.min(0.85 * H / bh, 0.95 * W / bw), cx = (x1 + x2) / 2, cy = (y1 + y2) / 2;
    const people = [{ k: op.map(v => v && [((v[0] - cx) * s + W / 2) / W, ((v[1] - cy) * s + H / 2) / H]), hidden: [] }];
    const tok = 'pc' + Date.now();
    const cn = PoseEditor.poseImage(W, H, people, true);
    GEN.pc.cn = cn;
    GEN.pc.pose = { people, bg: null, W, H, cn, cnW: W, cnH: H, fromPC: tok };  // im Pose-Editor weiter bearbeitbar
    PoseEditor.watch('pc');
    const ct = $('#pc-cn-type');
    ct.value = Object.keys(OPTIONS.controlnets || {}).find(k => /pose/i.test(k)) || 'openpose';
    $('#pc-cn-pre').value = 'none';
    // Das Pose-Modell (xinsir) folgt erst bei ~1,0 zuverlässig; bei 0,7 setzt sich der Prompt oft durch
    setNum('pc-cn-scale', 1); setNum('pc-cn-start', 0); setNum('pc-cn-end', 1);
    const det = ct.closest('details'); if (det) det.open = true;
    renderCN('pc'); updateSums('pc');
    return tok;
  },
  /* Steuerbild stammt noch von uns (nicht im Pose-Editor geändert / ersetzt)? */
  ownsCN(t) { return !!(t?.cnTok && GEN.pc?.pose?.fromPC === t.cnTok); },
  /* Haltung „wie die Person“ weg → das von uns gesetzte ControlNet wieder ausschalten */
  dropTargetCN(t) {
    if (!this.ownsCN(t)) return;
    GEN.pc.cn = null; GEN.pc.pose = null;
    $('#pc-cn-type').value = '';
    renderCN('pc'); updateSums('pc');
    toast('ControlNet „Pose“ ausgeschaltet');
  },

  // ------------------------------------------------------------ Generieren / Einpassen / Speichern
  /* „Generieren“ erzeugt den CHARAKTER: Prompt + Haltung + (optional) schlichter Hintergrund */
  collectChar() {
    const p = { ...collectParams('pc'), mode: 'txt2img' };
    const extra = [this.target?.text, $('#pcc-bg').checked ? this.BG_SUFFIX : ''].filter(Boolean).join(', ');
    if (extra) {
      const have = new Set(p.prompt.split(',').map(s => s.trim().toLowerCase()).filter(Boolean));
      const add = extra.split(',').map(s => s.trim()).filter(s => s && !have.has(s.toLowerCase()) && (have.add(s.toLowerCase()), true));
      if (add.length) p.prompt = [p.prompt, add.join(', ')].filter(Boolean).join(', ');
    }
    if (this.target?.neg) p.negative = [p.negative.replace(/[,\s]+$/, ''), this.target.neg].filter(Boolean).join(', ');
    return p;
  },

  /* Foto + Figuren (+ Schatten, Farbangleichung) + Vordergrund in voller Fotoauflösung */
  compositeCanvas() {
    const P = this.photo, c = document.createElement('canvas');
    c.width = P.W; c.height = P.H;
    const x = c.getContext('2d');
    x.drawImage(P.img, 0, 0);
    this.layers.forEach(L => { if (L.placed) { this.drawShadow(x, L); this.drawLayer(x, L); } });
    if (this.fgAny) {
      const t = document.createElement('canvas'); t.width = P.W; t.height = P.H;
      const tx = t.getContext('2d');
      tx.drawImage(P.img, 0, 0); tx.globalCompositeOperation = 'destination-in'; tx.drawImage(this.fg, 0, 0);
      x.drawImage(t, 0, 0);
    }
    return c;
  },
  /* Maske (weiß = neu malen): Band um den Umriss jeder Figur + Schatten, bzw. Band + ganze Figur.
     Vordergrund-Pinsel bleibt ausgespart. Weichzeichnen per shadowBlur (läuft in jedem Browser). */
  maskCanvas(rand, whole) {
    const P = this.photo, W = P.W, H = P.H;
    const S = document.createElement('canvas'); S.width = W; S.height = H;
    const sx = S.getContext('2d');
    this.layers.forEach(L => { if (L.placed) this.drawLayer(sx, L, L.img); });
    const sigma = Math.max(1, rand / 3.3);
    const B = document.createElement('canvas'); B.width = W; B.height = H;
    const bx = B.getContext('2d', { willReadFrequently: true }), OFF = W + 4 * sigma + 50;
    bx.shadowColor = '#fff'; bx.shadowBlur = sigma * 2; bx.shadowOffsetX = OFF;
    bx.drawImage(S, -OFF, 0);
    const bd = bx.getImageData(0, 0, W, H), d = bd.data;
    let any = false;
    for (let p = 0; p < d.length; p += 4) {
      const a = d[p + 3], on = a > 13 && (whole || a < 242);
      const v = on ? 255 : 0; if (on) any = true;
      d[p] = d[p + 1] = d[p + 2] = v; d[p + 3] = on ? 255 : 0;
    }
    const M = document.createElement('canvas'); M.width = W; M.height = H;
    const mx = M.getContext('2d');
    mx.putImageData(bd, 0, 0);
    mx.fillStyle = '#fff';
    this.layers.forEach(L => {  // Schattenfläche mit überarbeiten
      if (!L.placed || !(L.shadow > 0)) return;
      const g = this.shadowGeom(L);
      mx.beginPath(); mx.ellipse(g.x, g.y, g.rx * 1.1 + rand / 2, g.ry * 1.1 + rand / 2, 0, 0, Math.PI * 2); mx.fill();
      any = true;
    });
    if (this.fgAny) { mx.globalCompositeOperation = 'destination-out'; mx.drawImage(this.fg, 0, 0); }
    mx.globalCompositeOperation = 'destination-over'; mx.fillStyle = '#000'; mx.fillRect(0, 0, W, H);
    mx.globalCompositeOperation = 'source-over';
    return any ? M : null;
  },
  checkReady() {
    if (!this.photo) throw new Error('Bitte zuerst links ein Foto laden.');
    if (!this.layers.some(L => L.placed)) throw new Error('Noch keine Figur im Foto – erst einen Charakter erzeugen oder laden.');
  },
  buildFitParams() {
    this.checkReady();
    const rand = Math.round(num('pcs-rand'));
    const mask = this.maskCanvas(rand, $('#pcs-whole').checked);
    if (!mask) throw new Error('Keine Fläche zum Einpassen gefunden.');
    const p = collectParams('pc');  // Charakter-Prompt ohne „schlichter Hintergrund“
    delete p.controlnet; delete p.hires; delete p.regions; delete p.variation;
    return { ...p, mode: 'photochar', width: this.photo.W, height: this.photo.H,
      init_image: this.compositeCanvas().toDataURL('image/png'), mask: mask.toDataURL('image/png'),
      strength: num('pcs-strength'), mask_blur: 8, padding: rand * 2 };
  },
  async fit() {
    if (OUT.pc?.busy) return toast('Es läuft gerade eine Generierung.', 'err');
    let params;
    try { params = this.buildFitParams(); } catch (e) { return toast(e.message, 'err'); }
    return generate('pc', false, params);
  },
  async saveFlat() {
    try { this.checkReady(); } catch (e) { return toast(e.message, 'err'); }
    const image = this.compositeCanvas().toDataURL('image/png');
    let meta = {};
    try {
      const p = collectParams('pc');
      meta = { prompt: p.prompt, negative: p.negative, loras: p.loras, sampler: p.sampler, steps: p.steps, cfg: p.cfg, ui: p.ui };
    } catch { /* egal */ }
    const params = { mode: 'photochar', ...meta, width: this.photo.W, height: this.photo.H };
    let r;
    try { r = await post('/api/images/upload', { image, params }); } catch (e) { return toast(e.message, 'err'); }
    addResult('pc', { url: r.url, width: r.width || this.photo.W, height: r.height || this.photo.H, seed: r.seed ?? -1 }, params);
    showResult('pc', OUT.pc.history[0]);
    if (typeof GAL !== 'undefined') GAL.loaded = false;
    toast('Ohne KI gespeichert', 'ok');
  },

  // ------------------------------------------------------------ Galerie-Auswahl
  async pickGallery() {
    const gen = MODAL_GEN;
    const body = modal(`<h3>▣ Charakter aus der Galerie</h3><div class="hint">Bild anklicken – die Figur wird ausgeschnitten und ins Foto gesetzt.</div>
      <div class="pc-galgrid" id="pcg-grid"><span class="hint"><span class="ldspin"></span> Lade …</span></div>
      <div class="row"><button class="btn small hidden" id="pcg-more">Mehr laden</button></div>`);
    let off = 0;
    const load = async () => {
      let r;
      try { r = await api(`/api/gallery?offset=${off}&limit=60&sort=new`); } catch (e) { $('#pcg-grid', body).innerHTML = `<span class="hint">${esc(e.message)}</span>`; return; }
      if (gen !== MODAL_GEN || !body.isConnected) return;  // Dialog inzwischen geschlossen
      const grid = $('#pcg-grid', body); if (!grid) return;
      if (!off) grid.innerHTML = '';
      const items = (r.items || []).filter(it => !/\.(mp4|webm|gif)$/i.test(it.url || ''));
      items.forEach(it => {
        const im = document.createElement('img');
        im.src = it.thumb || it.url; im.loading = 'lazy'; im.title = it.time || '';
        im.onclick = () => { closeModal(); this.addCharacterFromURL(it.url); };
        grid.appendChild(im);
      });
      off += (r.items || []).length;
      if (!off) grid.innerHTML = '<span class="hint">Noch keine Bilder in der Galerie.</span>';
      $('#pcg-more', body).classList.toggle('hidden', off >= (r.total || 0));
    };
    $('#pcg-more', body).onclick = load;
    load();
  },
};
window.PhotoChar = PhotoChar;

/* Update-Center → Modelle: Hilfsmodelle für „Foto + Charakter“ (Ausschneiden, Szene erkennen, Entfernen) */
const PCHELP = {
  timer: null,
  async render() {
    const el = $('#upd-helpers'); if (!el) return;
    let list;
    try { list = await api('/api/helpers'); } catch (e) { el.innerHTML = `<span class="hint">${esc(e.message)}</span>`; return; }
    if (!Array.isArray(list)) list = [];
    const mb = v => `${Math.round(v || 0)} MB`;
    el.innerHTML = (list.length ? list.map(h => {
      let act;
      if (h.downloading) {
        const pct = h.size_mb ? Math.min(100, 100 * (h.downloaded_mb || 0) / h.size_mb) : 0;
        act = `<div class="vm-prog"><div class="progress"><div style="width:${pct}%"></div></div>
          <span class="hint">lädt ${Math.round(h.downloaded_mb || 0)}/${Math.round(h.size_mb || 0)} MB</span></div>`;
      } else if (h.installed) act = `<span class="chip ok">installiert ✓ · ${mb(h.size_mb)}</span>
          <button class="btn small danger" data-hdel="${esc(h.id)}">Löschen</button>`;
      else act = `<button class="btn primary small" data-hdl="${esc(h.id)}">⬇ Herunterladen (ca. ${mb(h.size_mb)})</button>
          ${h.error ? `<div class="hint err">Fehler: ${esc(h.error)}</div>` : ''}`;
      return `<div class="vm" data-helper="${esc(h.id)}"><div><b>${esc(h.name)}</b><div class="hint">${esc(h.desc || '')}</div></div><div class="vm-act">${act}</div></div>`;
    }).join('') : '<span class="hint">Keine Hilfsmodelle gefunden.</span>')
      + '<div class="hint" style="margin-top:6px">Werden sonst beim ersten Gebrauch automatisch geladen. Laufen auf der CPU, brauchen keinen Grafikspeicher.</div>';
    $$('[data-hdl]', el).forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { await post(`/api/helpers/${encodeURIComponent(b.dataset.hdl)}/download`, {}); } catch (e) { toast(e.message, 'err'); }
      this.render();
    });
    $$('[data-hdel]', el).forEach(b => b.onclick = async () => {
      const h = list.find(x => x.id === b.dataset.hdel);
      if (!await ask(`${h?.name || b.dataset.hdel} löschen? (${mb(h?.size_mb)} werden frei – wird beim nächsten Gebrauch neu geladen)`, { ok: 'Löschen', danger: true })) return;
      try { await del('/api/helpers/' + encodeURIComponent(b.dataset.hdel)); } catch (e) { toast(e.message, 'err'); }
      this.render();
    });
    clearTimeout(this.timer);
    if (list.some(h => h.downloading) && el.isConnected) this.timer = setTimeout(() => this.render(), 1500);
  },
};
window.PCHELP = PCHELP;
