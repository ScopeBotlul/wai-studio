/* ============================================================ Bild-Tagger
   Ein Bild analysieren (WD14-Tagger, läuft lokal auf dem Prozessor) und erkannte Danbooru-Tags als anklickbare
   Vorschläge zeigen: Regler für die Mindest-Sicherheit, Rating, erkannte Figuren und – bei Bildern mit Prompt –
   welche Prompt-Tags im Bild kaum zu sehen sind. Ausgewählte Tags landen in Prompt → Bild oder Bild → Bild. */
const Tagger = {
  RATING: { general: 'harmlos', sensitive: 'leicht freizügig', questionable: 'freizügig', explicit: 'explizit' },
  TARGETS: [['t2i', 'Prompt → Bild', 'txt2img'], ['i2i', 'Bild → Bild', 'img2img'], ['pc', 'Foto + Charakter', 'photochar']],

  /* src: Daten- oder normale URL. opts.target: 't2i' | 'i2i', opts.prompt: Prompt des Bildes (zeigt, was fehlt),
     opts.note: Hinweis oben (z. B. „keine Generierungsdaten“). */
  async open(src, { target = 't2i', prompt = null, note = '' } = {}) {
    const gen = MODAL_GEN;
    modal(`<h3>🏷 Tags erkennen</h3><div class="tg-wait"><span class="ldspin"></span> Analysiere Bild …
      <div class="hint">Läuft lokal auf dem Prozessor. Beim ersten Mal wird der Tagger geladen (~400 MB).</div></div>`);
    const th = this.th();
    let img, r;
    try {
      img = await shrinkDataURL(src.startsWith('data:') ? src : await urlToDataURL(src), 1024);
      r = await post('/api/tag', { image: img, threshold: th, ...(prompt ? { prompt } : {}) });
    } catch (e) {
      if (gen === MODAL_GEN) closeModal();
      return toast(e.message, 'err');
    }
    if (gen !== MODAL_GEN) return;  // Dialog inzwischen geschlossen
    this.show(img, r, { target, prompt, note, th });
  },

  th() { const v = parseFloat(localStorage.getItem('wai-tag-th')); return v >= 0.15 && v <= 0.95 ? v : 0.35; },

  show(img, r, { target, prompt, note, th }) {
    const all = r.all || [];
    const inPrompt = new Set(prompt ? PromptUI.split(prompt).map(PromptUI.norm) : []);
    const off = new Set();  // vom Nutzer abgewählt
    const pct = p => Math.round(p * 100) + ' %';
    const rat = Object.entries(r.ratings || {}).filter(([, p]) => p >= 0.05)
      .map(([k, p]) => `<span class="chip ${k === r.rating ? 'act' : ''}">${esc(this.RATING[k] || k)} ${pct(p)}</span>`).join('');
    const tgt = localStorage.getItem('wai-tag-target') || target;
    const body = modal(`<h3>🏷 Tags erkennen</h3>
      ${note ? `<div class="hint" style="margin-bottom:8px">${esc(note)}</div>` : ''}
      <div class="tgr">
        <div class="tg-img"><img src="${img}"></div>
        <div class="tg-side">
          <div class="tg-row"><span class="hint">Rating</span><div class="gv-chips">${rat || '–'}</div></div>
          <div class="tg-row"><span class="hint">Mindest-Sicherheit</span>
            <input type="range" id="tg-th" min="0.15" max="0.95" step="0.05" value="${th}"><b id="tg-thv">${pct(th)}</b></div>
          <div class="tg-chars"></div>
          <div class="tg-head"><span class="hint" id="tg-count"></span>
            <button class="btn small ghost" data-sel="all">Alle</button><button class="btn small ghost" data-sel="none">Keine</button></div>
          <div class="tg-list" id="tg-list"></div>
          ${prompt ? '<div class="tg-miss" id="tg-miss"></div>' : ''}
        </div>
      </div>
      <div class="row wrap tg-acts">
        <label>Ziel <select id="tg-target">${this.TARGETS.map(([k, t]) => `<option value="${k}" ${k === tgt ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
        <button class="btn primary" data-go="add">➕ Hinzufügen</button>
        <button class="btn" data-go="replace" title="Bisherige Tags entfernen – Tags aktiver LoRAs bleiben stehen">⟲ Prompt ersetzen</button>
        <button class="btn ghost" data-go="copy">⧉ Kopieren</button>
        <span class="hint">Klick auf einen Tag wählt ihn ab bzw. wieder an. ✓ = steht schon im Prompt des Bildes.</span>
      </div>`);
    const chip = t => `<button class="tg-chip ${off.has(t.tag) ? '' : 'on'} ${t.char ? 'char' : ''} ${inPrompt.has(PromptUI.norm(t.tag)) ? 'inp' : ''}"
      data-t="${esc(t.tag)}" title="${t.char ? 'Figur · ' : ''}${pct(t.p)} sicher">${esc(t.tag.replace(/\\([()])/g, '$1'))}<small>${Math.round(t.p * 100)}</small></button>`;
    const cur = () => parseFloat($('#tg-th', body).value);
    // Figuren brauchen mehr Sicherheit als allgemeine Tags, sonst kommen viele Fehltreffer
    const visible = () => all.filter(t => t.p >= (t.char ? Math.max(cur(), 0.6) : cur()));
    const picked = () => visible().filter(t => !off.has(t.tag)).map(t => t.tag);
    const draw = () => {
      const vis = visible(), chars = vis.filter(t => t.char), gen = vis.filter(t => !t.char);
      $('.tg-chars', body).innerHTML = chars.length ? `<span class="hint">Figur</span> ${chars.map(chip).join('')}` : '';
      $('#tg-list', body).innerHTML = gen.map(chip).join('') || '<span class="hint">Keine Tags über dieser Schwelle – Regler nach links schieben.</span>';
      $('#tg-count', body).textContent = `${picked().length} von ${vis.length} Tags ausgewählt`;
      $('#tg-thv', body).textContent = pct(cur());
    };
    if (prompt) {
      const miss = r.missing || [];
      $('#tg-miss', body).innerHTML = miss.length
        ? `<span class="hint">Im Prompt, aber im Bild kaum erkannt:</span> ${miss.map(m => `<span class="chip bad" title="${pct(m.p)} sicher">${esc(m.tag.replace(/\\([()])/g, '$1'))} ${Math.round(m.p * 100)}</span>`).join(' ')}`
        : '<span class="hint">✓ Alle Prompt-Tags, die der Tagger kennt, sind im Bild zu sehen.</span>';
    }
    body.addEventListener('click', e => {
      const c = e.target.closest('.tg-chip');
      if (!c) return;
      const t = c.dataset.t;
      off.has(t) ? off.delete(t) : off.add(t);
      draw();
    });
    $('#tg-th', body).oninput = () => { localStorage.setItem('wai-tag-th', cur()); draw(); };
    $$('[data-sel]', body).forEach(b => b.onclick = () => {
      if (b.dataset.sel === 'all') off.clear(); else visible().forEach(t => off.add(t.tag));
      draw();
    });
    $('#tg-target', body).onchange = e => localStorage.setItem('wai-tag-target', e.target.value);
    $$('[data-go]', body).forEach(b => b.onclick = async () => {
      const tags = picked();
      if (!tags.length) return toast('Keine Tags ausgewählt.', 'err');
      if (b.dataset.go === 'copy') return GAL.copyText(tags.join(', '), `${tags.length} Tags kopiert`);
      const id = $('#tg-target', body).value;
      const n = this.insert(id, tags, b.dataset.go === 'replace');
      closeModal();
      showTab(this.TARGETS.find(x => x[0] === id)[2]);
      toast(n ? `${n} Tags eingefügt` : 'Alle Tags standen schon im Prompt', 'ok');
    });
    draw();
  },

  /* Tags in die Prompt-Felder einsortieren; „ersetzen“ lässt die Tags aktiver LoRAs stehen. */
  insert(id, tags, replace = false) {
    if (replace) {
      const keep = new Set((GEN[id]?.loras || []).flatMap(l => [...(l.trigger || []), ...(l.inserted || [])]).map(PromptUI.norm));
      PromptUI.removeTags(id, PromptUI.split(PromptUI.get(id)).filter(t => !keep.has(PromptUI.norm(t))));
    }
    const n = PromptUI.addTags(id, tags).length;
    $$(`#${id}-pgrid textarea, #${id}-prompt`).forEach(ta => ta.dispatchEvent(new Event('input', { bubbles: true })));
    TagAC.close?.();
    return n;
  },

  /* Bild vom Rechner wählen und analysieren */
  pick(target) {
    const inp = document.createElement('input');
    inp.type = 'file'; inp.accept = 'image/*';
    inp.onchange = async () => { const f = inp.files[0]; if (f) this.open(await fileToDataURL(f), { target }); };
    inp.click();
  },
};

document.addEventListener('click', e => {
  const b = e.target.closest('[data-tagimg]');
  if (!b) return;
  const id = b.dataset.tagimg;
  if (id === 'i2i' && I2I.hasImage) Tagger.open(I2I.src, { target: 'i2i' });  // geladenes Bild direkt nehmen
  else Tagger.pick(id);
});
