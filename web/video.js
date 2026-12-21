/* Bild → Video (Wan 2.2). Modelle kommen aus dem Update-Center, Video-LoRAs aus dem LoRA-Browser („🎬 Video-LoRAs“). */
/* Auftragsnummer merken, damit ein laufender Auftrag nach dem Neuladen der Seite weiter verfolgt wird. */
const jobMem = {
  get(k) { try { return localStorage.getItem('wai.job.' + k); } catch { return null; } },
  set(k, v) { try { v ? localStorage.setItem('wai.job.' + k, v) : localStorage.removeItem('wai.job.' + k); } catch { /* privat */ } },
};
const VID = {
  src: null, loras: [], status: null, job: null, timer: null, cur: null, busy: false, errs: 0,

  html() {
    return `
    <div class="card">
      <h3 style="margin-top:0">Startbild</h3>
      <div class="dropzone vid-drop" id="vid-drop">
        <div class="drop-hint">Bild hierher ziehen, einfügen (Strg+V) oder <u>klicken</u><br>
          <span class="hint">oder in der Galerie / bei einem Ergebnis „🎬 Video“ wählen</span></div>
        <img id="vid-img" class="hidden" alt="">
        <input type="file" id="vid-file" accept="image/*" hidden>
      </div>
    </div>
    <div class="card hidden" id="vid-deps"></div>
    <div class="card" id="vid-nomodel"></div>
    <div class="card" id="vid-form">
      <label>Modell <select id="vid-model"></select></label>
      <label>Was soll passieren? <span class="hint">(Bewegung beschreiben – Englisch oder Danbooru-Tags funktionieren am besten)</span>
        <textarea id="vid-prompt" rows="3" data-noac placeholder="z. B. she smiles and waves at the viewer, hair blowing in the wind, slow camera push-in"></textarea></label>
      <details><summary>Negativ-Prompt <span class="hint">(leer = bewährter Standard)</span></summary>
        <textarea id="vid-neg" rows="2" data-noac placeholder="leer lassen für den Standard"></textarea></details>
      <div class="vid-lora-head"><b>Video-LoRAs</b>
        <button class="btn small" id="vid-lora-add">＋ Video-LoRA</button>
        <button class="btn small ghost" id="vid-lora-find" title="Im LoRA-Browser nach Video-LoRAs für das gewählte Modell suchen">🔍 Auf Civitai suchen</button></div>
      <div id="vid-loras" class="vid-loras"></div>
      ${slider('vid-sec', 'Länge (Sek.)', 2, 10, 0.5, 5)}
      <div class="hint" id="vid-sec-hint"></div>
      <div class="row wrap">
        <label>Qualität <select id="vid-quality"><option value="">Standard (480p, schneller)</option><option value="hoch">Hoch (720p, ca. 2,5× länger)</option></select></label>
        <label>Seed <input type="number" id="vid-seed" value="-1" style="width:130px"></label>
        <button class="btn small" id="vid-seed-r" title="Zufällig">🎲</button>
      </div>
      <label class="chk sw" title="4 statt 20 Schritte dank Beschleunigungs-LoRA (Lightning) – etwa 5× schneller, kaum schlechter"><input type="checkbox" id="vid-fast" checked> ⚡ Schnellmodus (4 Schritte)</label>
      <div id="vid-slow" class="hidden">${slider('vid-steps', 'Schritte', 10, 40, 1, 20)}${slider('vid-cfg', 'CFG', 1, 8, 0.5, 3.5)}</div>
      <label class="chk"><input type="checkbox" id="vid-gif"> Zusätzlich als GIF speichern</label>
    </div>`;
  },
  outHTML() {
    return `<div class="out-card">
      <div class="go-row"><button class="btn primary big" id="vid-go">🎬 Video erzeugen</button>
        <button class="btn big stop" id="vid-stop" disabled>■ Abbrechen</button></div>
      <div class="row"><span class="hint" id="vid-msg"></span></div>
      <div class="progress"><div id="vid-bar"></div></div>
      <div class="vid-stage" id="vid-stage"><div class="hint">Hier erscheint dein Video.<br>Ein 5-Sekunden-Clip dauert mit dem 14B-Modell im Schnellmodus etwa 2–5 Minuten; das erste Mal länger (Modell laden).</div></div>
      <div class="row wrap hidden" id="vid-acts">
        <button class="btn small primary" id="vid-keep" title="Video behalten (sonst wird es nach 3 Tagen gelöscht)">💾 Speichern</button>
        <button class="btn small" id="vid-full" title="Vollbild">⛶ Vollbild</button>
        <a class="btn small" id="vid-dl" download>⬇ MP4</a>
        <button class="btn small" id="vid-togif">🎞 Als GIF</button>
        <button class="btn small" id="vid-again" title="Gleiche Einstellungen, neuer Seed">↻ Nochmal</button>
        <button class="btn small" id="vid-next" title="Letztes Bild dieses Videos als neues Startbild – so lassen sich Clips zu einem längeren Video aneinanderhängen">⏭ Weiter ab letztem Bild</button>
        <button class="btn small" id="vid-reveal">📂 Im Ordner</button>
        <button class="btn small danger" id="vid-del">Löschen</button>
      </div>
      <h4 style="margin:16px 0 6px">Letzte Videos</h4>
      <div class="vid-hist" id="vid-hist"></div>
    </div>`;
  },

  async init() {
    $('#vid-controls').innerHTML = this.html();
    $('#vid-output').innerHTML = this.outHTML();
    bindSliders($('#tab-video'));
    const drop = $('#vid-drop'), file = $('#vid-file');
    drop.onclick = () => file.click();
    file.onchange = async e => { if (e.target.files[0]) this.setImage(await fileToDataURL(e.target.files[0])); e.target.value = ''; };
    drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
    drop.ondragleave = () => drop.classList.remove('over');
    drop.ondrop = async e => {
      e.preventDefault(); drop.classList.remove('over');
      const f = e.dataTransfer.files[0];
      if (f) return this.setImage(await fileToDataURL(f));
      const url = e.dataTransfer.getData('text/uri-list') || e.dataTransfer.getData('text/plain');
      if (url) this.fromURL(url, false);
    };
    document.addEventListener('paste', async e => {
      if (activeTab() !== 'video') return;
      const it = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith('image'));
      if (it) this.setImage(await fileToDataURL(it.getAsFile()));
    });
    $('#vid-fast').onchange = () => $('#vid-slow').classList.toggle('hidden', $('#vid-fast').checked);
    $('#vid-seed-r').onclick = () => $('#vid-seed').value = -1;
    $('#vid-model').onchange = () => { this.loras = []; this.renderLoras(); this.modelUI(); };
    ['#vid-sec', '#vid-sec-n', '#vid-quality'].forEach(s => $(s).addEventListener('input', () => this.secHint()));
    $('#vid-sec-n').addEventListener('change', () => this.modelUI());  // eingetippte Werte auf das Maximum begrenzen
    $('#vid-lora-add').onclick = () => this.pickLora();
    $('#vid-lora-find').onclick = () => BR.videoMode($('#vid-model').value || 'wan22-14b');
    $('#vid-go').onclick = () => this.go();
    $('#vid-stop').onclick = () => {
      if (!this.job) return;
      stopLock($('#vid-stop'), true);
      post(`/api/jobs/${this.job}/cancel`, {}).catch(e => { stopLock($('#vid-stop'), false); $('#vid-stop').disabled = !this.busy; toast(e.message, 'err'); });
    };
    $('#vid-again').onclick = () => { if (this.busy) return; $('#vid-seed').value = -1; this.go(); };
    $('#vid-togif').onclick = () => this.toGif();
    $('#vid-next').onclick = async () => {
      if (!this.cur) return;
      try {
        this.setImage((await post('/api/video/lastframe', { path: this.cur.path })).image);
        toast('Letztes Bild ist das neue Startbild – Bewegung beschreiben und „Video erzeugen“', 'ok');
        $('#vid-drop')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      } catch (e) { toast(e.message, 'err'); }
    };
    $('#vid-keep').onclick = async () => {
      if (!this.cur || this.cur.saved !== false) return;
      try {
        this.show(await post('/api/video/keep', { path: this.cur.path }));
        toast('Video gespeichert', 'ok');
        this.history();
      } catch (e) { toast(e.message, 'err'); }
    };
    $('#vid-reveal').onclick = () => this.cur && post('/api/gallery/reveal', { path: this.cur.path }).catch(e => toast(e.message, 'err'));
    $('#vid-del').onclick = async () => {
      if (!this.cur || !await ask('Video löschen?', { ok: 'Löschen', danger: true })) return;
      await del('/api/video?path=' + encodeURIComponent(this.cur.path));
      this.cur = null; $('#vid-stage').innerHTML = '<div class="hint">Gelöscht.</div>'; $('#vid-acts').classList.add('hidden'); this.history();
    };
    await this.refresh();
    this.history();
    this.recover();
  },
  /* Nach dem Neuladen der Seite einen laufenden / wartenden Video-Auftrag wieder verfolgen. */
  async recover() {
    if (this.job) return;
    let id = null;
    try {  // Server-Liste der offenen Aufträge (falls vorhanden), sonst die zuletzt gemerkte Auftragsnummer
      const r = await api('/api/jobs?active=1');
      const v = (Array.isArray(r) ? r : r?.jobs || []).find(j => j.mode === 'video' && ['wartet', 'läuft'].includes(j.status));
      if (v) id = v.id;
    } catch { /* gibt es (noch) nicht */ }
    if (!id) id = jobMem.get('vid');
    if (!id || this.job) return;
    this.job = id; this.errs = 0; this.quietGone = true;
    this.setBusy(true);
    $('#vid-msg').textContent = 'Verfolge laufenden Auftrag …';
    this.poll();
  },

  async refresh() {
    try { this.status = await api('/api/video/models'); } catch (e) { return; }
    const inst = this.status.models.filter(m => m.installed);
    const sel = $('#vid-model'), cur = sel.value;
    sel.innerHTML = inst.map(m => `<option value="${m.id}">${esc(m.name)}</option>`).join('');
    if (inst.some(m => m.id === cur)) sel.value = cur;
    $('#vid-nomodel').classList.toggle('hidden', inst.length > 0);
    $('#vid-form').classList.toggle('dim', !inst.length);
    $('#vid-nomodel').innerHTML = inst.length ? '' : `<b>Noch kein Video-Modell installiert.</b>
      <div class="hint" style="margin:6px 0 10px">Im Update-Center unter „Video-Modelle“ auswählen und herunterladen (14B: beste Qualität, ca. 32 GB · 5B Turbo: schnell, ca. 20 GB).</div>
      <button class="btn primary" id="vid-goupd">Zum Update-Center</button>`;
    if ($('#vid-goupd')) $('#vid-goupd').onclick = () => { showTab('updates'); UPD.show('video'); };
    const dp = $('#vid-deps');
    if (dp) { dp.innerHTML = VIDDEPS.html(this.status); dp.classList.toggle('hidden', !dp.innerHTML); VIDDEPS.bind(dp, this.status); }
    this.modelUI();
    this.renderLoras();
  },
  modelUI() {
    const m = $('#vid-model').value;
    const is5 = m === 'wan22-5b';
    $('#vid-quality').disabled = is5;
    $('#vid-fast').disabled = is5;  // Turbo ist immer schnell
    if (is5) { $('#vid-fast').checked = true; $('#vid-slow').classList.add('hidden'); }
    // Längen-Grenze je Modell (14B: 161 Bilder bei 16/s = 10 s · 5B: 201 Bilder bei 24/s ≈ 8 s)
    const max = this.lim().maxSec;
    ['#vid-sec', '#vid-sec-n'].forEach(s => { const el = $(s); el.max = max; if (+el.value > max) el.value = max; });
    this.secHint();
  },
  /* Grenzen und Kennzahlen des gewählten Modells (wie in app/video.py). */
  lim() {
    const is5 = $('#vid-model').value === 'wan22-5b';
    return is5 ? { fps: 24, cap: 201, maxSec: 8, area: 704 * 1280, mod: 32, hd: 3072 }
      : { fps: 16, cap: 161, maxSec: 10, area: ($('#vid-quality').value === 'hoch' ? 720 * 1280 : 480 * 832), mod: 16, hd: 5120 };
  },
  frames(sec) {
    const L = this.lim();
    return Math.max(17, Math.min(Math.round(sec * L.fps / 4) * 4 + 1, L.cap));
  },
  /* Hinweis unter dem Längen-Regler: Bilderzahl, Grenze und grob geschätzter Rechenspeicher (Formel aus _fit_memory). */
  secHint() {
    const el = $('#vid-sec-hint'); if (!el) return;
    const L = this.lim(), sec = Math.min(num('vid-sec'), L.maxSec), fr = this.frames(sec);
    const im = $('#vid-img'), ar = im?.naturalWidth ? im.naturalHeight / im.naturalWidth : 1.5;
    const h = Math.max(L.mod, Math.round(Math.sqrt(L.area * ar) / L.mod) * L.mod), w = Math.max(L.mod, Math.round(Math.sqrt(L.area / ar) / L.mod) * L.mod);
    const gb = (((fr - 1) / 4 + 1) * (h / L.mod) * (w / L.mod) * L.hd * 56 / 1e9) + 1.5;
    const vram = parseFloat(($('#st-gpu')?.textContent.match(/\/([\d.]+) GB/) || [])[1]) || 16;
    el.innerHTML = `${fr} Bilder (${(fr / L.fps).toFixed(1).replace('.', ',')} s bei ${L.fps}/s) · max. ${L.maxSec} s bei diesem Modell`
      + ` · Grafikspeicher ca. ${gb.toFixed(0)} GB`
      + (gb > vram - 1 ? ` <b class="err">– mehr als die Grafikkarte frei hat, wird sehr langsam. Kürzer oder Standard-Qualität wählen.</b>` : '');
  },

  setImage(dataURL) {
    this.src = dataURL;
    const im = $('#vid-img'); im.onload = () => this.secHint(); im.src = dataURL; im.classList.remove('hidden');
    $('#vid-drop .drop-hint').classList.add('hidden');
  },
  /* Von außen: Galerie, Ergebnisse („🎬 Video“). */
  async fromURL(url, show = true) {
    try { this.setImage(await urlToDataURL(url)); } catch (e) { return toast(e.message, 'err'); }
    if (show) showTab('video');
  },

  renderLoras() {
    const el = $('#vid-loras'); if (!el) return;
    if (this.loras.some(l => !l.words)) this.fillWords();
    el.innerHTML = this.loras.length ? this.loras.map((l, i) => `<div class="vid-lora-w"><div class="vid-lora" data-i="${i}">
        ${l.preview ? `<img src="${l.preview}">` : '<span class="noimg">🎬</span>'}
        <span class="nm" title="${esc(l.name)}">${esc(l.title || l.name)} ${l.pair ? '<span class="chip" title="High- und Low-Datei – beide werden zusammen geladen">High + Low</span>' : '<span class="chip" title="Nur eine Datei – wirkt in beiden Modell-Hälften">1 Datei</span>'}</span>
        <input type="number" min="-1" max="2" step="0.05" value="${l.weight}" title="Stärke">
        <button title="Entfernen">✕</button></div>${!l.words ? '' : !l.words.length ? `<div class="vid-tw"><span class="hint">Keine Aktivierungswörter auf Civitai hinterlegt – die Bewegung einfach im Prompt beschreiben.</span></div>`
          : `<div class="vid-tw" data-i="${i}"><span class="hint">${l.words.length > 1 ? 'Szene wählen:' : 'Aktivierung:'}</span>${l.words.map(w => `<button class="chip${$('#vid-prompt').value.includes(w) ? ' on' : ''}" data-w="${esc(w)}" title="In den Prompt einfügen / entfernen">${esc(w)}</button>`).join('')}</div>`}</div>`).join('')
      : '<span class="hint">Keine – optional für bestimmte Bewegungen oder Inhalte (Video-LoRAs aus dem LoRA-Browser → „🎬 Video-LoRAs“).</span>';
    $$('.vid-lora', el).forEach(r => {
      const l = this.loras[+r.dataset.i];
      $('input', r).oninput = e => l.weight = +e.target.value;
      $('button', r).onclick = () => { this.loras.splice(+r.dataset.i, 1); this.renderLoras(); };
    });
    // Aktivierungswörter: Klick fügt das Wort in den Prompt ein bzw. nimmt es wieder heraus
    $$('.vid-tw button', el).forEach(b => b.onclick = () => {
      const w = b.dataset.w, pr = $('#vid-prompt');
      pr.value = pr.value.includes(w)
        ? pr.value.replace(w, '').replace(/^[\s,]+|[\s,]+$/g, '').replace(/,\s*,/g, ',')
        : [w, pr.value.trim()].filter(Boolean).join(', ');
      this.renderLoras();
    });
  },
  /* Video-LoRA hinzufügen (aus der Auswahl, dem LoRA-Browser oder nach dem Download) – immer samt Aktivierungswörtern von Civitai. */
  addLora(l) {
    if (!l || this.loras.some(x => x.name === l.name)) return false;
    const words = [...new Set((l.trainedWords || []).map(w => String(w).trim()).filter(Boolean))];
    this.loras.push({ name: l.name, title: l.title, preview: l.preview, weight: 1, words, pair: 'high' in (l.files || {}) && 'low' in (l.files || {}) });
    // Ein einzelnes Aktivierungswort direkt in den Prompt; mehrere sind meist Alternativen (je Szene eins) → als Chips zur Auswahl
    if (words.length === 1 && !$('#vid-prompt').value.includes(words[0]))
      $('#vid-prompt').value = [words[0], $('#vid-prompt').value.trim()].filter(Boolean).join(', ');
    if (words.length > 1) toast('Diese LoRA hat mehrere Aktivierungswörter (je Szene eins) – unter der LoRA eins anklicken.', 'ok');
    this.renderLoras();
    return true;
  },
  /* LoRAs ohne gemerkte Wörter (z. B. vor diesem Update hinzugefügt) nachträglich ergänzen. */
  async fillWords() {
    const miss = this.loras.filter(l => !l.words);
    if (!miss.length) return;
    const list = await api('/api/video/loras').catch(() => []);
    miss.forEach(l => { const g = list.find(x => x.name === l.name); l.words = g ? [...new Set((g.trainedWords || []).filter(Boolean))] : []; });
    this.renderLoras();
  },
  async pickLora() {
    const m = $('#vid-model').value;
    const all = BR.sorted((await api('/api/video/loras').catch(() => [])).filter(l => !m || l.model === m));  // Reihenfolge wie unter „Installiert“
    const body = modal(`<h3>Video-LoRA wählen</h3><div class="hint">High- und Low-Datei einer LoRA sind ein Eintrag – beim Auswählen werden automatisch beide geladen.</div>
      ${all.length ? `<div class="vid-pick">${all.map((l, i) => `<button class="vid-pick-i" data-i="${i}">
        ${l.preview ? `<img src="${l.preview}">` : '<span>🎬</span>'}<b>${esc(l.title)}</b>
        <span class="hint">${'high' in l.files && 'low' in l.files ? '✓ High + Low' : 'high' in l.files ? '⚠ nur High (Low fehlt)' : 'low' in l.files ? '⚠ nur Low (High fehlt)' : '1 Datei'}${l.trainedWords.length ? ' · ' + esc(l.trainedWords.slice(0, 3).join(', ')) : ''}</span></button>`).join('')}</div>`
        : '<div class="hint">Noch keine Video-LoRAs für dieses Modell installiert.</div>'}
      <br><button class="btn" id="vp-find">🔍 Video-LoRAs auf Civitai suchen</button>`);
    $('#vp-find', body).onclick = () => { closeModal(); BR.videoMode(m || 'wan22-14b'); };
    $$('.vid-pick-i', body).forEach(b => b.onclick = () => {
      this.addLora(all[+b.dataset.i]);
      closeModal(); this.renderLoras();
    });
  },

  collect() {
    return { image: this.src, prompt: $('#vid-prompt').value.trim(), negative: $('#vid-neg').value.trim(),
      model: $('#vid-model').value, loras: this.loras.map(l => ({ name: l.name, weight: l.weight })),
      seconds: Math.min(num('vid-sec'), this.lim().maxSec), quality: $('#vid-quality').value, fast: $('#vid-fast').checked,
      steps: $('#vid-fast').checked ? null : num('vid-steps'), cfg: $('#vid-fast').checked ? null : num('vid-cfg'),
      seed: parseInt($('#vid-seed').value || '-1'), gif: $('#vid-gif').checked };
  },
  /* Während ein Auftrag läuft: „Video erzeugen“ und „↻ Nochmal“ gesperrt, „Abbrechen“ frei. */
  setBusy(on) {
    this.busy = on;
    $('#vid-go').disabled = on; $('#vid-again').disabled = on;
    stopLock($('#vid-stop'), false); $('#vid-stop').disabled = !on;
  },
  done() {
    clearTimeout(this.timer);
    this.job = null; this.quietGone = false; jobMem.set('vid', null);
    this.setBusy(false);
  },
  async go() {
    if (this.busy) return;
    if (!this.src) return toast('Erst ein Startbild wählen.', 'err');
    if (!$('#vid-model').value) return toast('Erst im Update-Center ein Video-Modell herunterladen.', 'err');
    const p = this.collect();
    if (!p.prompt) p.prompt = 'the character moves naturally, subtle motion, anime';
    this.setBusy(true);  // vor dem Senden – sonst startet ein Doppelklick zwei Aufträge
    $('#vid-msg').textContent = 'Sende Auftrag …';
    try { this.job = (await post('/api/video/generate', p)).job_id; }
    catch (e) { this.setBusy(false); $('#vid-msg').textContent = ''; return toast(e.message, 'err'); }
    jobMem.set('vid', this.job);
    this.errs = 0; this.quietGone = false;
    $('#vid-msg').textContent = 'In Warteschlange …'; $('#vid-bar').style.width = '0';
    this.poll();
  },
  async poll() {
    clearTimeout(this.timer);
    const id = this.job; if (!id) return;
    let j = null, gone = false;
    try {
      const r = await fetch('/api/jobs/' + id);
      if (r.status === 404) gone = true;
      else if (r.ok) j = await r.json();
    } catch { /* Server nicht erreichbar (Neustart?) */ }
    if (id !== this.job) return;
    if (!j) {
      // 404 = Auftrag unbekannt (z. B. nach einem Neustart des Servers); sonst nach ~1 Min. ohne Antwort aufgeben
      if (gone || ++this.errs >= 30) {
        const quiet = this.quietGone && gone;
        this.done(); $('#vid-bar').style.width = '0';
        $('#vid-msg').textContent = quiet ? '' : gone ? 'Auftrag nicht mehr vorhanden (Server neu gestartet?)' : 'Keine Verbindung zum Server – Auftrag wird nicht mehr verfolgt.';
        if (!quiet) toast(gone ? 'Video-Auftrag nicht mehr vorhanden – bitte neu starten.' : 'Keine Verbindung zum Server.', 'err');
        return;
      }
      this.timer = setTimeout(() => this.poll(), 2000); return;
    }
    this.errs = 0;
    $('#vid-msg').textContent = j.message || '';
    if (j.warning && this.warned !== id) { this.warned = id; toast(j.warning, 'err'); }
    $('#vid-bar').style.width = (j.total ? 100 * j.step / j.total : 0) + '%';
    if (['fertig', 'fehler', 'abgebrochen'].includes(j.status)) {
      this.done();
      $('#vid-bar').style.width = '0';
      if (j.status === 'fehler') toast(j.error, 'err');
      if (j.videos?.length) {
        this.show(j.videos[0]);
        toast(`Video fertig (${j.videos[0].seconds} s) – mit „💾 Speichern“ behalten`, 'ok');
        if (j.videos[0].gif) toast('GIF gespeichert', 'ok');
      }
      this.history();
      return;
    }
    this.timer = setTimeout(() => this.poll(), 1500);
  },
  show(v) {
    this.cur = v;
    $('#vid-stage').innerHTML = `<video src="${v.url}" controls autoplay loop muted playsinline></video>
      ${v.gif ? `<div class="hint">GIF: <a href="${v.gif}" download>herunterladen</a></div>` : ''}`;
    $('#vid-dl').href = v.url;
    const k = $('#vid-keep'), unsaved = v.saved === false;
    k.disabled = !unsaved;
    k.textContent = unsaved ? '💾 Speichern' : '✓ Gespeichert';
    $('#vid-full').onclick = () => {  // Vollbild; ← → blättert durch die letzten Videos
      let list = this.list || [], i = list.findIndex(x => x.url === v.url);
      if (i < 0) { list = [v]; i = 0; }
      $('#vid-stage video')?.pause();
      FS.open(list.map(x => ({ url: x.url, video: true })), i);
    };
    $('#vid-acts').classList.remove('hidden');
  },
  async toGif() {
    if (!this.cur) return;
    $('#vid-togif').disabled = true; $('#vid-togif').textContent = '🎞 erstelle GIF …';
    try {
      const r = await post('/api/video/gif', { path: this.cur.path });
      this.cur.gif = r.gif; this.show(this.cur);
      const a = document.createElement('a'); a.href = r.gif; a.download = ''; document.body.appendChild(a); a.click(); a.remove();
      toast('GIF erstellt', 'ok');
    } catch (e) { toast(e.message, 'err'); }
    $('#vid-togif').disabled = false; $('#vid-togif').textContent = '🎞 Als GIF';
  },
  async history() {
    const list = await api('/api/video/list').catch(() => []);
    const el = $('#vid-hist'); if (!el) return;
    el.innerHTML = list.length ? list.map((v, i) => `<div class="vid-h ${v.saved === false ? 'unsaved' : ''}" data-i="${i}" title="${esc(v.time)}${v.saved === false ? ' · nicht gespeichert' : ''}${v.prompt ? ' · ' + esc(v.prompt.slice(0, 80)) : ''}">
        ${v.thumb ? `<img src="${v.thumb}" loading="lazy">` : ''}<video src="${v.url}" muted loop preload="none"></video><span>▶</span>${v.saved === false ? '<em class="vid-unsaved">nicht gespeichert</em>' : ''}</div>`).join('')
      : '<span class="hint">Noch keine Videos.</span>';
    this.list = list;
    $$('.vid-h', el).forEach(d => {
      const v = list[+d.dataset.i], vid = $('video', d);
      d.onmouseenter = () => { vid.play().catch(() => {}); d.classList.add('play'); };
      d.onmouseleave = () => { vid.pause(); d.classList.remove('play'); };
      d.onclick = () => this.show(v);
    });
  },
};

/* Update-Center: Video-Modelle einzeln herunterladen / löschen. */
/* Hinweis, wenn Python-Pakete für Videos fehlen oder zu alt sind – mit Knopf zum Nachinstallieren. */
const VIDDEPS = {
  html(s) {
    const f = s.fix || {};
    if (s.no_gpu) return `<div class="vid-deps"><b>⚠ Bild → Video braucht eine NVIDIA-Grafikkarte.</b>
      <div class="hint">${CONFIG?.platform === 'mac' ? 'Auf dem Mac (Apple-Chip) ist Wan 2.2 viel zu langsam und braucht zu viel Speicher – Videos sind dort abgeschaltet. Bilder funktionieren normal.' : 'Es wurde keine NVIDIA-Grafikkarte gefunden (oder PyTorch ohne CUDA installiert).'}</div></div>`;
    if (f.done && f.ok) return `<div class="vid-deps ok"><b>✓ Video-Pakete installiert.</b> Bitte WAI Studio einmal schließen und neu starten.</div>`;
    if (!s.deps?.length && !f.running) return '';
    return `<div class="vid-deps"><b>⚠ Für Videos fehlen Python-Pakete oder sind zu alt:</b>
      <ul>${(s.deps || []).map(d => `<li>${esc(d)}</li>`).join('')}</ul>
      ${s.python_old ? `<div class="hint">Mit Python 3.10 gibt es die nötige diffusers-Version nicht – Bilder funktionieren weiter, nur Videos nicht.
          Anleitung zum Wechsel auf Python 3.11: Update-Center → „Python &amp; Pakete“.</div>
          <button class="btn" data-goupd>Zum Update-Center</button>`
      : f.running ? `<div class="hint">⏳ ${esc(f.log || 'Installiere …')} (dauert ein paar Minuten)</div>`
        : `<button class="btn primary" data-depsfix>Pakete installieren</button>
           ${f.done && !f.ok ? `<pre class="params">${esc(f.log)}</pre>` : ''}`}</div>`;
  },
  bind(root, s) {
    const b = $('[data-depsfix]', root);
    if (b) b.onclick = async () => { b.disabled = true; try { await post('/api/video/deps/fix', {}); } catch (e) { toast(e.message, 'err'); } this.poll(); };
    const g = $('[data-goupd]', root);
    if (g) g.onclick = () => { showTab('updates'); UPD.show('system'); };
    if (s.fix?.running) this.poll();
  },
  poll() {
    clearTimeout(this.t);
    this.t = setTimeout(() => { VID.refresh(); if ($('#upd-video-list')?.offsetParent) VIDUPD.render(); }, 2500);
  },
};

const VIDUPD = {
  timer: null,
  async render() {
    const el = $('#upd-video-list'); if (!el) return;
    let s; try { s = await api('/api/video/models'); } catch (e) { el.innerHTML = `<span class="hint">${esc(e.message)}</span>`; return; }
    const running = s.models.some(m => ['lädt', 'startet'].includes(m.download?.status));
    UPD.video = { installed: s.models.filter(m => m.installed).length, total: s.models.length }; UPD.nav();
    el.innerHTML = VIDDEPS.html(s) + s.models.map(m => {
      const d = m.download || {};
      const busy = ['lädt', 'startet'].includes(d.status);
      const pct = d.total ? Math.min(100, 100 * d.done / d.total) : 0;
      let act;
      if (m.installed) act = `<span class="chip ok">✓ Installiert · ${m.size_gb} GB</span>
        <button class="btn small" data-use="${m.id}">🎬 Verwenden</button>
        <button class="btn small danger" data-del="${m.id}">Löschen</button>`;
      else if (busy) act = `<div class="vm-prog"><div class="progress"><div style="width:${pct}%"></div></div>
        <span class="hint">${d.status === 'startet' ? 'startet …' : `${(d.done / 1e9).toFixed(1)} / ${(d.total / 1e9).toFixed(1)} GB · ${(d.speed / 1e6).toFixed(0)} MB/s · ${esc(d.file || '')}`}</span>
        <button class="btn small" data-cancel="${m.id}">Abbrechen</button></div>`;
      else act = `<button class="btn primary small" data-dl="${m.id}">⬇ Herunterladen (ca. ${m.need_gb} GB)</button>
        ${d.status === 'fehler' ? `<div class="hint err">Fehler: ${esc(d.error || '')} – erneut starten setzt fort.</div>` : ''}
        ${d.status === 'abgebrochen' ? '<span class="hint">abgebrochen – erneut starten setzt fort</span>' : ''}`;
      return `<div class="vm"><div><b>${esc(m.name)}</b><div class="hint">${esc(m.desc)}</div></div><div class="vm-act">${act}</div></div>`;
    }).join('') + `<div class="hint" style="margin-top:6px">Gespeichert in <code>models/video</code>. Der Text-Encoder (11 GB) wird von beiden Modellen geteilt und nur einmal geladen. Video-LoRAs: LoRA-Browser → „🎬 Video-LoRAs“.</div>`;
    $$('[data-dl]', el).forEach(b => b.onclick = async () => {
      const m = s.models.find(x => x.id === b.dataset.dl);
      if (!await ask(`${m.name} herunterladen? Das sind ca. ${m.need_gb} GB.`, { ok: 'Herunterladen' })) return;
      await post(`/api/video/models/${m.id}/download`, {}); this.render();
    });
    $$('[data-cancel]', el).forEach(b => b.onclick = async () => { await post(`/api/video/models/${b.dataset.cancel}/cancel`, {}); this.render(); });
    $$('[data-del]', el).forEach(b => b.onclick = async () => {
      const m = s.models.find(x => x.id === b.dataset.del);
      if (!await ask(`${m.name} löschen? (${m.size_gb} GB werden frei)`, { ok: 'Löschen', danger: true })) return;
      try { await del('/api/video/models/' + m.id); } catch (e) { toast(e.message, 'err'); }
      this.render(); VID.refresh();
    });
    VIDDEPS.bind(el, s);
    $$('[data-use]', el).forEach(b => b.onclick = () => { showTab('video'); $('#vid-model').value = b.dataset.use; VID.modelUI(); });
    clearTimeout(this.timer);
    if (running) this.timer = setTimeout(() => { this.render(); }, 2000);
    else if (this._wasRunning) VID.refresh();
    this._wasRunning = running;
  },
};

/* „🎬 Video“ an Ergebnissen und in der Galerie: Bild als Startbild übernehmen. */
function toVideo(url) { VID.fromURL(url); }

function vidBoot() {
  if (!$('#tab-video') || VID._booted) return;
  VID._booted = true;
  VID.init();
  // Update-Center: Video-Modelle lädt UPD.refresh() beim Öffnen des Bereichs
  $$('#nav button').forEach(b => b.addEventListener('click', () => {
    if (b.dataset.tab === 'video') { VID.refresh(); VID.history(); }
  }));
  if (location.hash === '#updates') VIDUPD.render();
}
document.addEventListener('DOMContentLoaded', vidBoot);
if (document.readyState !== 'loading') vidBoot();
