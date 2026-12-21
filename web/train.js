/* WAI Studio – eigene LoRAs trainieren: Datensatz (Bilder + Tags) zusammenstellen, Training starten, Fortschritt. */
'use strict';

const TRAIN = (() => {
  let cur = null;      // aktueller Datensatz (vom Server)
  let job = null;      // laufendes Training
  const KINDS = { charakter: 'Charakter / Figur', stil: 'Stil', kleidung: 'Outfit / Kleidung', sonstiges: 'Konzept / Sonstiges' };

  function html() {
    return `<div class="train-grid">
      <div class="card">
        <h3>🎓 LoRA trainieren</h3>
        <div class="hint">Bring dem Modell eine eigene Figur oder einen Stil bei. <b>15–40 Bilder</b> mit verschiedenen Posen, Blickwinkeln und Hintergründen
          funktionieren am besten. Die Tags werden automatisch erkannt (Tagger) und lassen sich pro Bild bearbeiten.
          Dauer: je nach Schritten ca. 20–60 Minuten, die Grafikkarte ist währenddessen belegt.</div>
        <ol class="tr-flow" id="tr-flow">
          <li data-s="1">Datensatz anlegen</li><li data-s="2">Bilder hinzufügen <span class="hint">(15–40)</span></li><li data-s="3">Training starten</li></ol>
        <div class="tr-empty hidden" id="tr-empty">
          <div>Noch kein Datensatz. Ein Datensatz ist eine Sammlung von Bildern einer Figur oder eines Stils – daraus wird die LoRA.</div>
          <button class="btn primary" id="tr-new0">＋ Ersten Datensatz anlegen</button></div>
        <div class="row wrap" style="margin-top:10px" id="tr-setrow">
          <select id="tr-set" style="flex:1"></select>
          <button class="btn small" id="tr-new">＋ Neuer Datensatz</button>
          <button class="btn small danger" id="tr-del" title="Datensatz löschen (die fertige LoRA bleibt)">Löschen</button>
        </div>
        <div id="tr-body" class="hidden">
          <div class="row wrap" style="margin-top:12px">
            <label style="flex:1">Trigger-Wort <input id="tr-trig" placeholder="z. B. mychar_v1" data-noac></label>
            <label>Art <select id="tr-kind">${Object.entries(KINDS).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
          </div>
          <div class="hint">Das Trigger-Wort steht später im Prompt und ruft die Figur auf – am besten ein Fantasiewort, das das Modell noch nicht kennt.</div>
          <h4>Bilder <span class="hint" id="tr-count"></span></h4>
          <div class="row wrap"><input type="file" id="tr-files" accept="image/*" multiple hidden>
            <button class="btn small" id="tr-add">＋ Bilder hinzufügen</button>
            <button class="btn small" id="tr-gal">Aus der Galerie …</button>
            <button class="btn small" id="tr-retag" title="Tags aller Bilder neu erkennen (überschreibt Änderungen)">🏷 Tags neu erkennen</button>
            <span class="hint">oder Bilder hierher ziehen</span></div>
          <div class="tr-imgs" id="tr-imgs"></div>
        </div>
      </div>
      <div class="card" id="tr-side">
        <h3>Einstellungen</h3>
        <label>Schritte <input type="number" id="tr-steps" min="200" max="6000" step="50"></label>
        <div class="hint" id="tr-steps-hint"></div>
        <label>Rang (Kapazität) <select id="tr-rank"><option value="8">8 – klein, Stil/Konzept</option><option value="16" selected>16 – Standard (Figur)</option><option value="32">32 – viele Details / Outfits</option></select></label>
        <label>Lernrate <select id="tr-lr"><option value="0.00005">0,00005 – vorsichtig</option><option value="0.0001" selected>0,0001 – Standard</option><option value="0.0002">0,0002 – schnell</option></select></label>
        <label>Auflösung <select id="tr-res"><option value="1024" selected>1024 (empfohlen)</option><option value="768">768 (schneller, weniger Speicher)</option></select></label>
        <label class="chk"><input type="checkbox" id="tr-flip"> Bilder zusätzlich gespiegelt lernen <span class="hint">(gut für Stile; bei asymmetrischen Figuren aus)</span></label>
        <div class="hint" id="tr-model"></div>
        <div class="row" style="margin-top:12px"><button class="btn primary big" id="tr-go" disabled>Training starten</button>
          <button class="btn big stop" id="tr-stop" disabled>■ Abbrechen</button></div>
        <div class="hint" id="tr-why"></div>
        <div class="progress"><div id="tr-bar"></div></div>
        <div class="hint" id="tr-msg"></div>
        <div id="tr-done"></div>
      </div>
    </div>`;
  }

  async function init() {
    $('#tab-train').innerHTML = html();
    $('#tr-new').onclick = $('#tr-new0').onclick = newSet;
    $('#tr-del').onclick = delSet;
    $('#tr-set').onchange = () => open($('#tr-set').value);
    $('#tr-add').onclick = () => $('#tr-files').click();
    $('#tr-files').onchange = async e => { await addFiles([...e.target.files]); e.target.value = ''; };
    $('#tr-gal').onclick = fromGallery;
    $('#tr-retag').onclick = async () => {
      if (!cur || !await ask('Tags aller Bilder neu erkennen? Eigene Änderungen gehen verloren.', { ok: 'Neu erkennen', danger: true })) return;
      busyMsg('Erkenne Tags …'); cur = await post('/api/train/caption', { name: cur.name, auto: true }); draw(); busyMsg('');
    };
    $('#tr-trig').onchange = $('#tr-kind').onchange = saveInfo;
    $('#tr-kind').addEventListener('change', () => { $('#tr-flip').checked = $('#tr-kind').value === 'stil'; });
    $('#tr-go').onclick = start;
    $('#tr-stop').onclick = () => {
      if (!job) return;
      stopLock($('#tr-stop'), true);
      post(`/api/jobs/${job}/cancel`).catch(e => { stopLock($('#tr-stop'), false); $('#tr-stop').disabled = !job; toast(e.message, 'err'); });
    };
    const drop = $('#tab-train');
    drop.addEventListener('dragover', e => { if (cur) { e.preventDefault(); drop.classList.add('drag'); } });
    drop.addEventListener('dragleave', () => drop.classList.remove('drag'));
    drop.addEventListener('drop', async e => {
      drop.classList.remove('drag');
      if (!cur) return;
      e.preventDefault();
      await addFiles([...e.dataTransfer.files].filter(f => f.type.startsWith('image/')));
    });
    await refreshSets();
    recover();
  }

  async function refreshSets(select) {
    const sets = await api('/api/train/sets');
    $('#tr-set').innerHTML = sets.length
      ? sets.map(s => `<option value="${esc(s.name)}">${esc(s.name)} · ${s.images} Bilder${s.trained ? ' · ✓ trainiert' : ''}</option>`).join('')
      : '<option value="">– noch kein Datensatz –</option>';
    const name = select || cur?.name || sets[0]?.name;
    if (name) { $('#tr-set').value = name; await open(name); } else { cur = null; $('#tr-body').classList.add('hidden'); }
    flow();
  }

  /* Geführte Schritte ①②③: was ist erledigt, was kommt als Nächstes? „Training starten“ erst, wenn es Sinn ergibt. */
  function flow() {
    const n = cur?.images?.length || 0, step = !cur ? 1 : n < 3 ? 2 : 3;
    $$('#tr-flow li').forEach(li => { const s = +li.dataset.s; li.className = s < step ? 'done' : s === step ? 'cur' : ''; });
    $('#tr-empty').classList.toggle('hidden', !!cur);
    $('#tr-setrow').classList.toggle('hidden', !cur);
    $('#tr-side').classList.toggle('dim', !cur);
    if (!job) $('#tr-go').disabled = step < 3;
    $('#tr-why').textContent = job ? '' : !cur ? 'Erst einen Datensatz anlegen.' : n < 3 ? `Noch ${3 - n} Bild${3 - n > 1 ? 'er' : ''} nötig (mindestens 3, besser 15–40).` : '';
  }

  async function open(name) {
    if (!name) return;
    try { cur = await api('/api/train/set?name=' + encodeURIComponent(name)); } catch (e) { return toast(e.message, 'err'); }
    $('#tr-body').classList.remove('hidden');
    $('#tr-trig').value = cur.trigger || '';
    $('#tr-kind').value = cur.kind || 'charakter';
    const st = cur.settings || {};
    $('#tr-steps').value = st.steps || cur.suggested_steps;
    $('#tr-rank').value = String(st.rank || 16);
    $('#tr-lr').value = String(st.lr || 0.0001);
    $('#tr-res').value = String(st.resolution || 1024);
    $('#tr-flip').checked = st.flip ?? (cur.kind === 'stil');
    draw();
  }

  function draw() {
    const n = cur.images.length;
    $('#tr-count').textContent = `${n} · ${n < 10 ? 'mehr Bilder wären besser (15–40)' : n > 60 ? 'viele Bilder – Schritte ggf. erhöhen' : 'gute Menge'}`;
    $('#tr-steps-hint').textContent = `Vorschlag für ${n} Bilder: ${cur.suggested_steps} Schritte (≈ ${Math.round(cur.suggested_steps * 0.9 / 60)}–${Math.round(cur.suggested_steps * 1.4 / 60)} min auf einer RTX 4080)`;
    $('#tr-model').textContent = `Grundlage: aktives Modell ${MODELS.current || ''} – die LoRA passt dann zu ${FAM_NAME[MODELS.fam] || 'diesem Modell'}.`;
    $('#tr-imgs').innerHTML = cur.images.map(im => `
      <div class="tr-img" data-f="${esc(im.file)}">
        <img src="${im.url}" loading="lazy">
        <textarea rows="4" placeholder="Tags, durch Komma getrennt">${esc(im.caption)}</textarea>
        <div class="row"><button class="btn small" data-a="tag" title="Tags dieses Bildes neu erkennen">🏷</button>
          <button class="btn small danger" data-a="rm" title="Bild entfernen">✕</button></div>
      </div>`).join('') || '<span class="hint">Noch keine Bilder – füge welche hinzu.</span>';
    $$('#tr-imgs .tr-img').forEach(el => {
      const f = el.dataset.f;
      $('textarea', el).onchange = e => post('/api/train/caption', { name: cur.name, file: f, caption: e.target.value })
        .then(() => { const im = cur.images.find(x => x.file === f); if (im) im.caption = e.target.value; }).catch(err => toast(err.message, 'err'));
      $('[data-a=rm]', el).onclick = async () => { await del(`/api/train/image?name=${encodeURIComponent(cur.name)}&file=${encodeURIComponent(f)}`); cur.images = cur.images.filter(x => x.file !== f); el.remove(); };
      $('[data-a=tag]', el).onclick = async () => { cur = await post('/api/train/caption', { name: cur.name, file: f, auto: true }); draw(); };
    });
    $$('#tr-imgs [data-a=rm]').forEach(b => b.addEventListener('click', () => setTimeout(flow, 50)));
    flow();
  }

  async function newSet() {
    const name = await ask('Name des Datensatzes (wird auch der Name der LoRA):', { input: '', placeholder: 'z. B. frieren_v1', ok: 'Anlegen' });
    if (!name) return;
    try {
      const s = await post('/api/train/set', { name, trigger: name.toLowerCase().replace(/[^a-z0-9]+/g, '_'), kind: 'charakter' });
      await refreshSets(s.name);
    } catch (e) { toast(e.message, 'err'); }
  }
  async function delSet() {
    if (!cur || !await ask(`Datensatz „${cur.name}“ mit allen Bildern löschen? Eine fertige LoRA bleibt erhalten.`, { ok: 'Löschen', danger: true })) return;
    await del('/api/train/set?name=' + encodeURIComponent(cur.name));
    cur = null; await refreshSets();
  }
  async function saveInfo() {
    if (!cur) return;
    try { cur = { ...cur, ...(await post('/api/train/set', { name: cur.name, trigger: $('#tr-trig').value.trim(), kind: $('#tr-kind').value })) }; }
    catch (e) { toast(e.message, 'err'); }
  }
  function busyMsg(t) { $('#tr-msg').textContent = t; }

  async function addFiles(files) {
    if (!cur || !files.length) return;
    busyMsg(`Lade ${files.length} Bilder hoch und erkenne Tags …`);
    for (let i = 0; i < files.length; i += 4) {
      const imgs = await Promise.all(files.slice(i, i + 4).map(async f => shrinkDataURL(await fileToDataURL(f), 1536)));
      try { cur = await post('/api/train/images', { name: cur.name, images: imgs }); } catch (e) { toast(e.message, 'err'); break; }
      busyMsg(`${Math.min(i + 4, files.length)}/${files.length} Bilder …`);
    }
    busyMsg(''); await open(cur.name); refreshList();
  }
  async function refreshList() {
    const sets = await api('/api/train/sets');
    $('#tr-set').innerHTML = sets.map(s => `<option value="${esc(s.name)}">${esc(s.name)} · ${s.images} Bilder${s.trained ? ' · ✓ trainiert' : ''}</option>`).join('');
    if (cur) $('#tr-set').value = cur.name;
  }

  async function fromGallery() {
    if (!cur) return;
    let r; try { r = await api('/api/gallery?limit=200&sort=new'); } catch (e) { return toast(e.message, 'err'); }
    const chosen = new Set();
    const body = modal(`<h3>Bilder aus der Galerie</h3><div class="hint">Anklicken zum Auswählen.</div>
      <div class="tr-pick" id="tp-grid">${r.items.map((it, i) => `<img src="${it.thumb}" data-i="${i}" loading="lazy">`).join('')}</div>
      <div class="row" style="margin-top:10px"><button class="btn primary" id="tp-ok">Ausgewählte übernehmen</button><span class="hint" id="tp-n"></span></div>`);
    $$('#tp-grid img', body).forEach(im => im.onclick = () => {
      const i = +im.dataset.i; chosen.has(i) ? chosen.delete(i) : chosen.add(i); im.classList.toggle('sel', chosen.has(i));
      $('#tp-n').textContent = `${chosen.size} ausgewählt`;
    });
    $('#tp-ok', body).onclick = async () => {
      closeModal();
      const urls = [...chosen].map(i => r.items[i].url);
      busyMsg(`Übernehme ${urls.length} Bilder und erkenne Tags …`);
      for (let i = 0; i < urls.length; i += 6) {
        try { cur = await post('/api/train/images', { name: cur.name, images: urls.slice(i, i + 6) }); } catch (e) { toast(e.message, 'err'); break; }
      }
      busyMsg(''); await open(cur.name); refreshList();
    };
  }

  async function start() {
    if (!cur) return toast('Erst einen Datensatz anlegen.', 'err');
    if (cur.images.length < 3) return toast('Mindestens 3 Bilder nötig (besser 15–40).', 'err');
    await saveInfo();
    const settings = { steps: +$('#tr-steps').value, rank: +$('#tr-rank').value, lr: +$('#tr-lr').value,
      resolution: +$('#tr-res').value, flip: $('#tr-flip').checked };
    await post('/api/train/set', { name: cur.name, trigger: $('#tr-trig').value.trim(), kind: $('#tr-kind').value, settings });
    if (!await ask(`Training „${cur.name}“ starten? ${settings.steps} Schritte – die Grafikkarte ist so lange belegt (Generieren wartet in der Warteschlange).`, { ok: 'Training starten' })) return;
    if (job) return;
    $('#tr-go').disabled = true;
    let id;
    try { id = (await post('/api/train/start', { name: cur.name, trigger: $('#tr-trig').value.trim(), ...settings })).job_id; }
    catch (e) { flow(); return toast(e.message, 'err'); }
    mem.set({ id, name: cur.name });
    await follow(id);
  }

  /* Auftragsnummer merken: nach dem Neuladen der Seite läuft die Anzeige weiter. */
  const mem = {
    get() { try { return JSON.parse(localStorage.getItem('wai.job.train') || 'null'); } catch { return null; } },
    set(v) { try { v ? localStorage.setItem('wai.job.train', JSON.stringify(v)) : localStorage.removeItem('wai.job.train'); } catch { /* privat */ } },
  };

  async function recover() {
    let m = null;
    try {  // Server-Liste offener Aufträge (falls vorhanden), sonst die gemerkte Nummer
      const r = await api('/api/jobs?active=1');
      const t = (Array.isArray(r) ? r : r?.jobs || []).find(x => x.mode === 'train' && ['wartet', 'läuft'].includes(x.status));
      if (t) m = { id: t.id, name: t.name };
    } catch { /* gibt es (noch) nicht */ }
    m = m || mem.get();
    if (!m?.id || job) return;
    let r; try { r = await fetch('/api/jobs/' + m.id); } catch { return; }
    if (r.status === 404) return mem.set(null);  // Server wurde neu gestartet – Auftrag gibt es nicht mehr
    if (!r.ok) return;
    if (m.name && m.name !== cur?.name && [...$('#tr-set').options].some(o => o.value === m.name)) {
      $('#tr-set').value = m.name; await open(m.name);
    }
    follow(m.id);
  }

  async function follow(id) {
    job = id;
    $('#tr-go').disabled = true; stopLock($('#tr-stop'), false); $('#tr-stop').disabled = false; $('#tr-done').innerHTML = '';
    let j;
    try {
      j = await pollJob(job, s => {
        $('#tr-bar').style.width = (100 * (s.step || 0) / Math.max(1, s.total || 1)) + '%';
        busyMsg(s.message || '');
      });
    } catch (e) { j = { status: 'fehler', error: e.message }; }
    job = null; mem.set(null);
    stopLock($('#tr-stop'), false); $('#tr-stop').disabled = true; $('#tr-bar').style.width = '0%'; flow();
    if (!j || j.status === 'fehler') {
      const err = j?.error || 'Auftrag nicht mehr vorhanden (Server neu gestartet?)';
      busyMsg('Fehler: ' + err); return toast(err, 'err');
    }
    const loras = (j.images || []).filter(x => x.lora);
    if (j.status === 'abgebrochen') {
      const part = loras.find(x => x.partial);
      if (part) refreshList();
      return busyMsg(part ? `Abgebrochen – Zwischenstand nach ${part.steps} Schritten gespeichert als „${part.lora}“.`
        : 'Abgebrochen – es wurde keine LoRA gespeichert.');
    }
    const lora = (loras.find(x => !x.partial) || {}).lora;
    if (!lora) { busyMsg(''); return toast('Training beendet, aber es wurde keine LoRA gemeldet.', 'err'); }
    busyMsg('');
    if (j.warning) toast(j.warning, 'err');
    toast(`🎓 LoRA „${lora}“ fertig trainiert`, 'ok');
    $('#tr-done').innerHTML = `<div class="tr-result"><img src="/lora-preview/${encodeURIComponent(lora)}?t=${Date.now()}" onerror="this.remove()">
      <div><b>${esc(lora)}</b><div class="hint">liegt in models/loras · Trigger: ${esc($('#tr-trig').value)}</div>
      <button class="btn small primary" id="tr-use">→ Im Prompt verwenden</button></div></div>`;
    $('#tr-use').onclick = async () => {
      const list = await api('/api/loras'); const l = list.find(x => x.name === lora);
      if (!l) return toast('LoRA nicht gefunden', 'err');
      showTab('txt2img'); addLora('t2i', l, 1.0);
    };
    refreshList();
  }

  return { init };
})();
window.TRAIN = TRAIN;
