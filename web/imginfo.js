/* ============================================================ Bild-Info
   Bild ablegen, einfügen oder auswählen → alles anzeigen, was darin steckt: Prompt, Negativ-Prompt, Modell, LoRAs,
   Sampler, Seed … (WAI Studio, A1111/Forge, ComfyUI, NovelAI) plus Datei-Angaben und alle Rohdaten.
   Von hier aus übernehmen: Prompt → Bild, Bild → Bild, Tagger, Video. */
const ImgInfo = {
  data: null,   // Bild als data-URL
  r: null,      // Antwort von /api/pnginfo (full)
  name: '',
  init() {
    const sec = $('#tab-imginfo');
    if (!sec || sec.dataset.ready) return;
    sec.dataset.ready = '1';
    sec.innerHTML = `
    <div class="split">
      <div class="controls">
        <div class="card">
          <h4>ℹ Bild <span class="hint" id="ii-name"></span></h4>
          <div class="dropzone ii-drop" id="ii-drop">
            <div class="drop-hint" id="ii-hint">Bild hierher ziehen, einfügen (Strg+V) oder <u>klicken</u><br>
              <span class="hint">PNG, JPG oder WebP – aus WAI Studio, A1111/Forge, ComfyUI, NovelAI oder von irgendwo</span></div>
            <img id="ii-img" class="hidden" alt="">
            <input type="file" id="ii-file" accept="image/*,.png,.jpg,.jpeg,.webp" hidden>
          </div>
          <div class="ii-facts" id="ii-facts"></div>
        </div>
        <div class="card hidden" id="ii-actions">
          <h4>Verwenden</h4>
          <div class="ii-btns">
            <button class="btn primary" id="ii-t2i" title="Auswahl-Dialog: Prompt, LoRAs und Einstellungen in Prompt → Bild übernehmen">⤴ In Prompt → Bild übernehmen</button>
            <button class="btn" id="ii-i2i" title="Bild in Bild → Bild laden (Variation), Einstellungen gleich mit">⇄ Bild → Bild</button>
            <button class="btn" id="ii-tag" title="Inhalt des Bildes als Tags erkennen (lokaler Tagger)">🏷 Tags erkennen</button>
            <button class="btn" id="ii-vid">🎬 Video</button>
            <button class="btn" id="ii-copyall" title="Alle Generierungsdaten als Text kopieren">⧉ Alles kopieren</button>
            <button class="btn" id="ii-clear">✕ Leeren</button>
          </div>
        </div>
      </div>
      <div class="output ii-out">
        <div class="card" id="ii-gen"><h4>Generierungsdaten</h4><div class="hint">Noch kein Bild geladen.</div></div>
        <div class="card hidden" id="ii-raw"></div>
      </div>
    </div>`;
    const drop = $('#ii-drop'), file = $('#ii-file');
    drop.onclick = e => { if (!e.target.closest('button')) file.click(); };
    file.onchange = async () => { const f = file.files[0]; file.value = ''; if (f) this.load(await fileToDataURL(f), f.name); };
    drop.ondragover = e => { e.preventDefault(); drop.classList.add('drag'); };
    drop.ondragleave = () => drop.classList.remove('drag');
    // auf dem ganzen Tab ablegen
    sec.addEventListener('dragover', e => e.preventDefault());
    sec.addEventListener('drop', async e => {
      e.preventDefault(); drop.classList.remove('drag');
      const got = await dropImage(e);
      if (got) this.load(got.data, got.name); else toast('Bitte eine Bilddatei hierher ziehen.', 'err');
    });
    document.addEventListener('paste', async e => {
      if (activeTab() !== 'imginfo') return;
      const it = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith('image'));
      if (it) { e.preventDefault(); this.load(await fileToDataURL(it.getAsFile()), 'Zwischenablage'); }
    });
    $('#ii-t2i').onclick = () => this.data && Importer.fromDataURL('t2i', this.data);
    $('#ii-i2i').onclick = () => this.data && I2I.fromURL(this.data, 'img2img', this.P()?.prompt ? this.P() : null);
    $('#ii-tag').onclick = () => this.data && Tagger.open(this.data, { target: 't2i', prompt: this.P()?.prompt || null });
    $('#ii-vid').onclick = () => this.data && toVideo(this.data);
    $('#ii-copyall').onclick = () => this.copyAll();
    $('#ii-clear').onclick = () => this.clear();
  },
  /* einheitliche Parameter (WAI, A1111, ComfyUI, NovelAI) */
  P() { const r = this.r || {}; return r.params || r.a1111?.params || r.comfy || r.novelai || null; },
  source() {
    const r = this.r || {};
    return r.params ? 'WAI Studio' : r.a1111 ? (r.a1111.source || 'A1111 / Forge') : r.comfy ? 'ComfyUI' : r.novelai ? 'NovelAI'
      : r.parameters ? 'Text-Metadaten' : '';
  },
  /* aus der Galerie (Pfad) – liest direkt vom Server */
  async fromGallery(it) {
    showTab('imginfo');
    try { await this.load(await urlToDataURL(it.url), it.path.split('/').pop()); }
    catch (e) { toast('Bild konnte nicht geladen werden: ' + e.message, 'err'); }
  },
  async load(data, name = '') {
    this.init();
    this.data = data; this.name = name; this.r = null;
    $('#ii-img').src = data; $('#ii-img').classList.remove('hidden'); $('#ii-hint').classList.add('hidden');
    $('#ii-name').textContent = name;
    $('#ii-gen').innerHTML = '<h4>Generierungsdaten</h4><div class="hint">Wird gelesen …</div>';
    try { this.r = await post('/api/pnginfo', { image: data, full: true }); }
    catch (e) { this.r = {}; toast(e.message, 'err'); }
    if (this.P()?.loras?.length) await LORAS.get().catch(() => null);  // für ✓ installiert / ⚠ fehlt
    if (this.data !== data) return;  // inzwischen ein anderes Bild
    this.render();
  },
  clear() {
    this.data = null; this.r = null; this.name = '';
    $('#ii-img').classList.add('hidden'); $('#ii-img').removeAttribute('src'); $('#ii-hint').classList.remove('hidden');
    $('#ii-name').textContent = ''; $('#ii-facts').innerHTML = '';
    $('#ii-actions').classList.add('hidden'); $('#ii-raw').classList.add('hidden');
    $('#ii-gen').innerHTML = '<h4>Generierungsdaten</h4><div class="hint">Noch kein Bild geladen.</div>';
  },
  render() {
    const r = this.r || {}, m = r.meta || {}, P = this.P();
    const kb = m.bytes ? (m.bytes > 1048576 ? (m.bytes / 1048576).toFixed(2) + ' MB' : Math.round(m.bytes / 1024) + ' KB') : '';
    const mp = m.width ? ((m.width * m.height) / 1e6).toFixed(2) + ' MP' : '';
    const facts = [
      ['Größe', m.width ? `${m.width} × ${m.height} px · ${mp}` : ''],
      ['Format', [m.format, m.mode, m.frames > 1 ? `${m.frames} Bilder (animiert)` : ''].filter(Boolean).join(' · ')],
      ['Datei', kb],
      ['Quelle', this.source() || 'keine Generierungsdaten'],
    ].filter(([, v]) => v);
    $('#ii-facts').innerHTML = facts.map(([k, v]) => `<div><span>${k}</span><b>${esc(v)}</b></div>`).join('');
    $('#ii-actions').classList.remove('hidden');
    $('#ii-t2i').disabled = false;

    const gen = $('#ii-gen');
    if (!P) {
      gen.innerHTML = `<h4>Generierungsdaten</h4><div class="hint">In diesem Bild stecken keine Generierungsdaten
        (z. B. weil es aus dem Internet stammt oder beim Speichern bereinigt wurde).
        Mit <b>🏷 Tags erkennen</b> lässt sich der Inhalt als Prompt erraten.</div>
        ${r.parameters ? `<div class="ii-sec"><div class="ii-k">Text im Bild</div><div class="params">${esc(r.parameters)}</div></div>` : ''}`;
    } else {
      const loraName = l => String(l.name || '').split(/[\\/]/).pop().replace(/\.safetensors$/i, '');
      const installed = new Set((LORAS.data || []).map(x => String(x.name || '').replace(/\.safetensors$/i, '').split(/[\\/]/).pop().toLowerCase()));
      const missOrig = r.a1111?.missing_loras || [];
      const missing = new Set(missOrig.map(s => s.toLowerCase()));
      const loras = (P.loras || []).map(l => {
        const n = loraName(l), have = LORAS.data ? installed.has(n.toLowerCase()) && !missing.has(n.toLowerCase()) : null;
        return `<span class="ii-lora ${have === false ? 'miss' : ''}" title="${have === false ? 'Nicht installiert' : have ? 'Installiert' : ''}">
          ${have === false ? '⚠' : have ? '✓' : ''} ${esc(n)}${l.weight !== '' && l.weight != null ? ` <i>${esc(l.weight)}</i>` : ''}</span>`;
      }).concat(missOrig.filter(n => !(P.loras || []).some(l => loraName(l).toLowerCase() === n.toLowerCase()))
        .map(n => `<span class="ii-lora miss" title="Nicht installiert">⚠ ${esc(n)}</span>`));
      const ck = P.checkpoint || r.a1111?.raw?.Model || '';
      const settings = [
        ['Modell', ck ? String(ck).split(/[\\/]/).pop().replace(/\.safetensors$/i, '') : ''],
        ['Sampler', P.sampler || ''],
        ['Schritte', P.steps ?? ''],
        ['CFG', P.cfg ?? ''],
        ['Seed', P.seed ?? '', true],
        ['Größe', P.width && P.height ? `${P.width} × ${P.height}` : ''],
        ['Modus', ({ txt2img: 'Prompt → Bild', img2img: 'Variation', inpaint: 'Inpainting', outpaint: 'Outpainting', upscale: 'Hochskaliert', photochar: 'Foto + Charakter' })[P.mode] || P.mode || ''],
        ['Stärke', P.strength ?? ''],
        ['Hires-Fix', P.hires ? (typeof P.hires === 'object' ? `×${P.hires.scale ?? ''} · ${P.hires.denoise ?? P.hires.strength ?? ''}` : 'an') : ''],
        ['Gesichts-Fix', P.facefix?.on ? 'an' : ''],
        ['ControlNet', P.controlnet?.type ? `${P.controlnet.type} · Stärke ${P.controlnet.scale ?? ''}` : ''],
      ].filter(([, v]) => v !== '' && v != null);
      // Weitere Angaben aus A1111 (alles, was oben noch nicht steht)
      const shown = new Set(['Steps', 'Sampler', 'CFG scale', 'Seed', 'Size', 'Model', 'Lora', 'Schedule type']);
      const extra = Object.entries(r.a1111?.raw || {}).filter(([k]) => !shown.has(k));
      gen.innerHTML = `<h4>Generierungsdaten <span class="hint">${esc(this.source())}</span></h4>
        ${this.block('Prompt', P.prompt, 'prompt')}
        ${P.negative ? this.block('Negativ-Prompt', P.negative, 'neg') : ''}
        ${loras.length ? `<div class="ii-sec"><div class="ii-k">LoRAs</div><div class="ii-loras">${loras.join('')}</div></div>` : ''}
        <div class="ii-grid">${settings.map(([k, v, copy]) => `<div><span>${k}</span><b>${esc(v)}</b>${copy ? ` <button class="btn tiny" data-copy="${esc(v)}" title="Kopieren">⧉</button>` : ''}</div>`).join('')}</div>
        ${extra.length ? `<details class="ii-more"><summary>Weitere Angaben (${extra.length})</summary><div class="ii-grid">${extra.map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('')}</div></details>` : ''}
        ${(r.a1111?.notes || []).length ? `<div class="hint ii-notes">${r.a1111.notes.map(esc).join('<br>')}</div>` : ''}`;
    }
    gen.querySelectorAll('[data-copy]').forEach(b => b.onclick = () => GAL.copyText(b.dataset.copy, 'Kopiert'));
    gen.querySelectorAll('[data-copyblock]').forEach(b => b.onclick = () => {
      const t = b.dataset.copyblock === 'prompt' ? P.prompt : P.negative;
      GAL.copyText(t, b.dataset.copyblock === 'prompt' ? 'Prompt kopiert' : 'Negativ-Prompt kopiert');
    });

    // Alle Rohdaten (Textblöcke / EXIF)
    const texts = Object.entries(m.texts || {});
    const raw = $('#ii-raw');
    raw.classList.toggle('hidden', !texts.length);
    raw.innerHTML = `<h4>Alle Metadaten <span class="hint">${texts.length} Einträge</span></h4>
      ${texts.map(([k, v], i) => {
        let shownV = v;
        if (/^\s*[{[]/.test(v)) try { shownV = JSON.stringify(JSON.parse(v), null, 1); } catch { /* kein JSON */ }
        return `<details class="ii-rawe" ${k === 'parameters' || k === 'EXIF Benutzerkommentar' ? 'open' : ''}>
          <summary><b>${esc(k)}</b> <span class="hint">${v.length > 1000 ? Math.round(v.length / 1000) + 'k Zeichen' : v.length + ' Zeichen'}</span>
          <button class="btn tiny" data-raw="${i}" title="Kopieren">⧉</button></summary>
          <div class="params">${esc(shownV)}</div></details>`;
      }).join('')}`;
    raw.querySelectorAll('[data-raw]').forEach(b => b.onclick = e => { e.preventDefault(); GAL.copyText(texts[+b.dataset.raw][1], `„${texts[+b.dataset.raw][0]}“ kopiert`); });
  },
  block(label, text, key) {
    return `<div class="ii-sec"><div class="ii-k">${label} <button class="btn tiny" data-copyblock="${key}" title="Kopieren">⧉</button></div>
      <div class="params ii-text">${esc(text || '–')}</div></div>`;
  },
  copyAll() {
    const r = this.r || {}, P = this.P();
    let t = r.parameters || '';
    if (!t && P) {
      t = [P.prompt, P.negative ? 'Negative prompt: ' + P.negative : '',
        [P.steps != null && `Steps: ${P.steps}`, P.sampler && `Sampler: ${P.sampler}`, P.cfg != null && `CFG scale: ${P.cfg}`,
          P.seed != null && `Seed: ${P.seed}`, P.width && `Size: ${P.width}x${P.height}`, P.checkpoint && `Model: ${P.checkpoint}`,
          (P.loras || []).length && `Lora: ${P.loras.map(l => `${l.name}:${l.weight}`).join(', ')}`].filter(Boolean).join(', ')].filter(Boolean).join('\n');
    }
    if (!t) return toast('Keine Generierungsdaten im Bild.', 'err');
    GAL.copyText(t, 'Generierungsdaten kopiert');
  },
};

/* Bild aus einem Drop-Ereignis lesen: Datei (auch ohne MIME-Typ, dann nach Endung) oder Link/Bild aus dem Browser */
async function dropImage(e) {
  const dt = e.dataTransfer; if (!dt) return null;
  const files = [...(dt.files || [])];
  const f = files.find(x => x.type.startsWith('image/')) || files.find(x => /\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(x.name));
  if (f) {  // ohne MIME-Typ (manche Quellen) nach Endung typisieren, sonst zeigt <img> nichts
    const ext = (f.name.split('.').pop() || '').toLowerCase();
    const typed = f.type ? f : new File([f], f.name, { type: 'image/' + ({ jpg: 'jpeg' }[ext] || ext) });
    return { data: await fileToDataURL(typed), name: f.name };
  }
  const url = (dt.getData('text/uri-list') || dt.getData('text/plain') || '').split('\n')[0].trim();
  if (/^(https?:|data:image\/|blob:)/i.test(url) || url.startsWith('/')) {
    try { return { data: await urlToDataURL(url), name: url.split('/').pop().split('?')[0] }; } catch { /* fremde Seite ohne Zugriff */ }
  }
  return null;
}
window.ImgInfo = ImgInfo;
document.addEventListener('DOMContentLoaded', () => ImgInfo.init());
if (document.readyState !== 'loading') ImgInfo.init();
