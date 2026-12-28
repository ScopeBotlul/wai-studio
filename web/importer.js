/* Bild mit Generierungsdaten auf „Prompt → Bild“ ziehen → Auswahl, was übernommen wird
   (Prompt-Felder einzeln, Negativ-Prompt, LoRAs, Seed, Größe, Sampler, Hires-Fix, Gesichts-Fix, Bereiche, Modell).
   Liest eigene WAI-Bilder und A1111/Forge-Bilder (Server: /api/pnginfo). */
const Importer = {
  /* Datei bzw. Bild-URL → Daten lesen → Dialog */
  async fromDataURL(id, dataURL) {
    let r;
    try { r = await post('/api/pnginfo', { image: dataURL, full: true }); } catch (e) { return toast(e.message, 'err'); }
    let P = r.params || r.a1111?.params || r.comfy || r.novelai || null;
    if (!P && r.parameters) {  // unbekanntes Format: wenigstens Prompt und Negativ-Prompt
      const [pos, rest] = r.parameters.split('\nNegative prompt:');
      P = { prompt: pos.trim(), negative: rest ? rest.split('\n')[0].trim() : '' };
    }
    if (!P || !(P.prompt || P.ui?.prompt || P.ui?.pstate))  // fremdes Bild ohne Daten: Inhalt per Tagger erkennen
      return Tagger.open(dataURL, { target: id === 'i2i' || id === 'pc' ? id : 't2i', note: 'Im Bild stecken keine Generierungsdaten – stattdessen die Tags, die der Tagger im Bild erkennt:' });
    this.dialog(id, P, { image: dataURL, source: r.params ? 'WAI Studio' : r.a1111?.source || (r.comfy ? 'ComfyUI' : r.novelai ? 'NovelAI' : 'Bild-Metadaten'),
      notes: r.a1111?.notes || [], raw: r.parameters || '', missing: r.a1111?.missing_loras || [] });
  },

  async dialog(id, P, { image, source, notes = [], raw = '', missing = [] }) {
    const local = await api('/api/loras').catch(() => []);
    const st = P.ui?.pstate;
    const fields = st?.mode === 'struct' && st.fields ? st.fields : PromptUI.sort(P.ui?.prompt ?? P.prompt ?? '');
    const negative = P.ui?.negative ?? P.negative ?? '';
    const name = s => String(s || '').split('/').pop().replace(/\.safetensors$/, '');
    // A1111-Bilder: nicht installierte LoRAs liefert der Server getrennt – trotzdem anzeigen (mit Suchen-Knopf)
    const loras = (P.loras || []).map(l => ({ ...l, local: local.find(x => x.name === l.name) }))
      .concat(missing.filter(n => !(P.loras || []).some(l => name(l.name) === n)).map(n => ({ name: n, weight: '', local: null })));
    const ck = P.checkpoint && name(P.checkpoint) !== MODELS.current ? P.checkpoint : null;

    // Auswahlpunkte: [Schlüssel, Beschriftung, Vorschau, vorausgewählt, verfügbar]
    const groups = [
      ['Prompt', PromptUI.CATS.filter(c => (fields[c.k] || '').trim()).map(c => ['f:' + c.k, c.label, fields[c.k], true, true])
        .concat(negative ? [['neg', 'Negativ-Prompt', negative, true, true]] : [])
        .concat(P.ui && (P.ui.quality || P.ui.style) ? [['quality', 'Qualitäts-Tags & Stil-Preset',
          [P.ui.quality ? 'Qualitäts-Tags an' : 'Qualitäts-Tags aus', P.ui.style && (OPTIONS.styles[P.ui.style]?.label || P.ui.style)].filter(Boolean).join(' · '), true, true]] : [])],
      ['LoRAs', loras.map((l, i) => ['l:' + i, l.local?.title || name(l.name),
        l.local ? `Stärke ${l.weight}${l.region != null ? ` · Bereich ${l.region + 1}` : ''}` : 'nicht installiert – erst herunterladen oder die Datei hierher ziehen',
        !!l.local, !!l.local])],
      ['Einstellungen', [
        P.seed != null && P.seed !== -1 && ['seed', 'Seed', String(P.seed), true, true],
        P.width && ['size', 'Bildgröße', `${P.width} × ${P.height}`, true, true],
        (P.sampler || P.steps || P.cfg) && ['sampler', 'Sampler, Schritte & CFG', [P.sampler, P.steps && `${P.steps} Schritte`, P.cfg && `CFG ${P.cfg}`].filter(Boolean).join(' · '), true, true],
        P.hires && ['hires', 'Hires-Fix', `×${P.hires.scale} · Denoise ${P.hires.denoise}`, true, true],
        P.facefix?.on && ['face', 'Gesichts-Fix', `Stärke ${P.facefix.strength ?? ''}`, true, true],
        P.regions?.length && ['regions', 'Bereiche (mehrere Figuren)', `${P.regions.length} Bereiche`, true, true],
        ck && ['ckpt', 'Modell aktivieren', name(ck), true, true],
      ].filter(Boolean)],
    ].filter(g => g[1].length);

    const row = ([k, label, prev, on, ok]) => `<label class="imp-row ${ok ? '' : 'off'}">
        <input type="checkbox" data-k="${k}" ${on && ok ? 'checked' : ''} ${ok ? '' : 'disabled'}>
        <span class="imp-l">${esc(label)}</span><span class="imp-p" title="${esc(prev)}">${esc(prev)}</span>
        ${k.startsWith('l:') && !ok ? `<button class="btn small" data-find="${esc(name(loras[+k.slice(2)].name))}" title="Auf Civitai suchen">🔍 nicht installiert</button>` : ''}</label>`;
    const b = modal(`<div class="imp">
      <div class="imp-head">${image ? `<img src="${image}">` : ''}<div><h3>Aus Bild übernehmen</h3>
        <div class="hint">Gefunden: ${esc(source)} · Häkchen setzen, was übernommen werden soll.</div>
        <div class="seg mini imp-mode" title="Ersetzen: gewählte Felder werden überschrieben · Ergänzen: Tags und LoRAs kommen dazu">
          <button data-m="replace" class="active">Ersetzen</button><button data-m="add">Ergänzen</button></div>
        <div class="row imp-quick"><button class="btn small ghost" data-q="all">Alles</button><button class="btn small ghost" data-q="prompt">Nur Prompt</button>
          <button class="btn small ghost" data-q="look">Nur Figur (Charakter + Aussehen + LoRAs)</button><button class="btn small ghost" data-q="none">Nichts</button></div></div></div>
      ${notes.length ? `<ul class="hint">${notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
      ${groups.map(([title, rows]) => `<div class="imp-g"><div class="imp-gt">${title}</div>${rows.map(row).join('')}</div>`).join('')}
      ${raw ? `<details><summary class="hint">Rohdaten anzeigen</summary><div class="params">${esc(raw)}</div></details>` : ''}
      <div class="row imp-go"><button class="btn primary" id="imp-ok">Übernehmen</button><button class="btn" id="imp-cancel">Abbrechen</button></div></div>`);

    let mode = 'replace';
    $$('.imp-mode button', b).forEach(x => x.onclick = () => { mode = x.dataset.m; $$('.imp-mode button', b).forEach(y => y.classList.toggle('active', y === x)); });
    const boxes = () => $$('input[data-k]:not(:disabled)', b);
    $$('[data-q]', b).forEach(x => x.onclick = () => boxes().forEach(c => {
      const k = c.dataset.k, q = x.dataset.q;
      c.checked = q === 'all' || (q === 'prompt' && (k.startsWith('f:') || k === 'neg' || k === 'quality'))
        || (q === 'look' && (k === 'f:charakter' || k === 'f:aussehen' || k.startsWith('l:')));
    }));
    $$('[data-find]', b).forEach(x => x.onclick = e => { e.preventDefault(); closeModal(); BR.findOnline(x.dataset.find); });
    $('#imp-cancel', b).onclick = closeModal;
    $('#imp-ok', b).onclick = async () => {
      const sel = new Set(boxes().filter(c => c.checked).map(c => c.dataset.k));
      if (!sel.size) return toast('Nichts ausgewählt.', 'err');
      closeModal();
      try { await this.apply(id, P, { fields, negative, loras, ck, sel, mode }); }
      catch (e) { return toast(e.message, 'err'); }
      toast(`${sel.size} Punkt${sel.size > 1 ? 'e' : ''} übernommen`, 'ok');
    };
  },

  async apply(id, P, { fields, negative, loras, ck, sel, mode }) {
    const add = mode === 'add';
    // Prompt-Felder: nur die gewählten überschreiben bzw. ergänzen – die übrigen bleiben, wie sie sind
    const fk = [...sel].filter(k => k.startsWith('f:')).map(k => k.slice(2));
    if (fk.length) {
      if (PromptUI.mode(id) === 'free') PromptUI.setMode(id, 'struct');
      if (add) fk.forEach(k => PromptUI.addTags(id, PromptUI.split(fields[k]), { forceKey: k }));
      else {
        const cur = PromptUI.read(id);
        fk.forEach(k => cur[k] = fields[k]);
        PromptUI.write(id, cur);
      }
    }
    if (sel.has('neg')) {
      const el = $('#' + id + '-negative');
      el.value = add ? [...new Set(PromptUI.split(el.value + ', ' + negative))].join(', ') : negative;
    }
    if (sel.has('quality')) { $('#' + id + '-quality').checked = !!P.ui.quality; $('#' + id + '-style').value = P.ui.style ?? ''; }

    const picked = loras.filter((l, i) => sel.has('l:' + i) && l.local);
    if (picked.length || (!add && [...sel].some(k => k.startsWith('l:')))) {
      if (!add) GEN[id].loras = [];
      picked.forEach(l => {
        const m = l.local, have = GEN[id].loras.find(x => x.name === m.name);
        const region = sel.has('regions') ? l.region ?? null : null;
        if (have) { have.weight = l.weight; have.region = region; return; }
        GEN[id].loras.push(restoredLora(id, m, l, region));  // merkt sich die LoRA-Tags im Prompt (zum späteren Entfernen)
      });
      renderLoraChips(id);
    }

    if (sel.has('seed')) $('#' + id + '-seed').value = P.seed;
    if (sel.has('size')) { $('#' + id + '-width').value = P.width; $('#' + id + '-height').value = P.height; $('#' + id + '-width').oninput?.(); }
    if (sel.has('sampler')) {
      if (P.sampler) $('#' + id + '-sampler').value = P.sampler;
      if (P.steps) setNum(id + '-steps', P.steps);
      if (P.cfg) setNum(id + '-cfg', P.cfg);
    }
    if (sel.has('hires') && $('#' + id + '-hires')) {
      $('#' + id + '-hires').checked = true;
      setNum(id + '-hscale', P.hires.scale); setNum(id + '-hden', P.hires.denoise); setNum(id + '-hsteps', P.hires.steps);
    }
    if (sel.has('face') && $('#' + id + '-face')) {
      const f = P.facefix;
      $('#' + id + '-face').checked = true;
      if (f.strength != null) setNum(id + '-fden', f.strength);
      if (f.conf != null) setNum(id + '-fconf', f.conf);
      if (f.padding != null) setNum(id + '-fpad', f.padding);
      $('#' + id + '-fprompt').value = f.prompt || '';
    }
    if (sel.has('regions')) Regions.restore(id, P);
    updateSums(id);
    if (sel.has('ckpt') && ck) {
      toast('Modell wird aktiviert …');
      await post('/api/checkpoints/select', { name: ck }); await MODELS.refresh(); MODELS.changed();
    }
  },

  /* Ablegen auf dem ganzen Bereich „Prompt → Bild“ */
  bind(id, section) {
    if (!section) return;
    const isImg = e => [...(e.dataTransfer?.types || [])].some(t => t === 'Files' || t === 'text/uri-list');
    let depth = 0;
    section.addEventListener('dragenter', e => { if (isImg(e)) { depth++; section.classList.add('imp-drag'); } });
    section.addEventListener('dragleave', () => { if (--depth <= 0) { depth = 0; section.classList.remove('imp-drag'); } });
    section.addEventListener('dragover', e => { if (isImg(e)) e.preventDefault(); });
    // Wer den Abwurf vorher abfängt (z. B. .safetensors → ModelDrop mit stopPropagation), darf den Overlay nicht stehen lassen
    const reset = () => { depth = 0; section.classList.remove('imp-drag'); };
    window.addEventListener('drop', reset, true);
    window.addEventListener('dragend', reset, true);
    section.addEventListener('drop', async e => {
      depth = 0; section.classList.remove('imp-drag');
      if (e.defaultPrevented || !isImg(e)) return;  // eigene Ablageflächen (z. B. Referenzbild) haben Vorrang
      e.preventDefault();
      const files = [...e.dataTransfer.files];
      const f = files.find(x => x.type.startsWith('image/')) || files.find(x => /\.(png|jpe?g|webp)$/i.test(x.name));
      let data = null;
      if (f) data = await fileToDataURL(f);
      else {
        const url = (e.dataTransfer.getData('text/uri-list') || e.dataTransfer.getData('text/plain') || '').split('\n')[0].trim();
        if (/^https?:\/\/[^/]*booru[^/]*\/(posts|index\.php)/i.test(url)) {  // Link zu einem Booru-Beitrag → Tag-Import
          BooruImport.open(id); $('#bo-in').value = url; return BooruImport.load(id, url);
        }
        if (url) try { data = await urlToDataURL(url); } catch { /* fremde Seite ohne Zugriff */ }
      }
      if (!data) return toast('Bitte eine Bilddatei (PNG) hierher ziehen.', 'err');
      if (!/^data:(image\/png|application\/octet-stream)/.test(data)) toast('Hinweis: Generierungsdaten stecken meist nur in PNG-Originaldateien.');
      this.fromDataURL(id, data);
    });
  },
};
document.addEventListener('DOMContentLoaded', () => Importer.bind('t2i', $('#tab-txt2img')));
if (document.readyState !== 'loading') Importer.bind('t2i', $('#tab-txt2img'));

/* LoRA- oder Checkpoint-Datei (.safetensors) irgendwo ins Fenster ziehen → installieren.
   Der Server erkennt die Art (Bild-LoRA, Video-LoRA, Checkpoint) und lehnt Unpassendes ab. */
const ModelDrop = {
  init() {
    const files = e => [...(e.dataTransfer?.files || [])].filter(f => /\.safetensors$/i.test(f.name));
    const hasFiles = e => [...(e.dataTransfer?.types || [])].includes('Files');
    let depth = 0;
    window.addEventListener('dragenter', e => { if (hasFiles(e)) { depth++; document.body.classList.add('file-drag'); } });
    window.addEventListener('dragleave', () => { if (--depth <= 0) { depth = 0; document.body.classList.remove('file-drag'); } });
    window.addEventListener('dragover', e => { if (hasFiles(e)) e.preventDefault(); });  // sonst öffnet das Fenster die Datei
    window.addEventListener('drop', e => {
      depth = 0; document.body.classList.remove('file-drag');
      const fs = files(e);
      if (!fs.length) { if (hasFiles(e) && !e.target.closest('#tab-txt2img, .drop, [id$=-drop]')) e.preventDefault(); return; }
      e.preventDefault(); e.stopPropagation();  // nicht zusätzlich als Bild behandeln
      this.install(fs);
    }, true);
  },
  /* Dateiauswahl als Alternative zum Ziehen */
  pick() {
    const inp = document.createElement('input');
    inp.type = 'file'; inp.accept = '.safetensors'; inp.multiple = true;
    inp.onchange = () => { const fs = [...inp.files].filter(f => /\.safetensors$/i.test(f.name)); if (fs.length) this.install(fs); };
    inp.click();
  },
  async install(fs) {
    for (const f of fs) {
      const mb = Math.round(f.size / 1048576);
      toast(`Installiere „${f.name}“ (${mb >= 1024 ? (mb / 1024).toFixed(1) + ' GB' : mb + ' MB'}) …`);
      let r;
      try {
        const res = await fetch('/api/import/model?name=' + encodeURIComponent(f.name), { method: 'POST', body: f });
        r = await res.json().catch(() => ({}));
        if (typeof LORAS !== 'undefined') LORAS.clear();  // neue Datei → gemerkte LoRA-Liste neu laden
        if (!res.ok) throw new Error(r.detail || res.statusText);
      } catch (e) { toast(e.message, 'err'); continue; }
      await this.done(r);
    }
  },
  async done(r) {
    const tab = activeTab();
    if (r.kind === 'lora') {
      toast(r.existed ? `LoRA „${r.name}“ war schon installiert` : `LoRA „${r.name}“ installiert`, 'ok');
      if (typeof BR !== 'undefined' && BR.src === 'local') BR.local?.();  // const-Objekte liegen nicht auf window
      const id = tab === 'txt2img' ? 't2i' : tab === 'img2img' ? 'i2i' : tab === 'photochar' ? 'pc' : null;
      if (id) {  // gleich in den aktuellen Prompt
        const m = (await api('/api/loras').catch(() => [])).find(x => x.name === r.name || x.name.split('/').pop() === r.name);
        if (m) addLora(id, m);
      }
    } else if (r.kind === 'video_lora') {
      toast(r.existed ? `Video-LoRA „${r.name}“ war schon installiert` : `Video-LoRA „${r.name}“ installiert – unter „Bild → Video“ wählbar`, 'ok');
      if (typeof VID !== 'undefined') VID.refresh?.();
    } else if (r.kind === 'checkpoint') {
      toast(r.existed ? `Modell „${r.name}“ war schon installiert` : `Modell „${r.name}“ installiert – aktivieren unter Update-Center → Modelle`, 'ok');
      await MODELS.refresh?.();
    }
  },
};
ModelDrop.init();