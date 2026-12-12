/* Tag-Import: Danbooru & Co. (Link/Nummer) oder kopierte Tag-Liste → Auswahl → Prompt-Felder (Server: /api/tags/import) */
'use strict';

const BooruImport = {
  open(id) {
    const b = modal(`<h3>Tags importieren</h3>
      <div class="bo-img"><button class="btn" data-tagimg="${id}">🏷 Aus Bild erkennen …</button>
        <span class="hint">Ein Bild vom Rechner wählen – der lokale Tagger schlägt passende Tags vor. Geht auch: Bild ohne Generierungsdaten auf „Prompt → Bild“ ziehen.</span></div>
      <div class="hint">Oder: Link zu einem Beitrag (Danbooru, AIBooru, Safebooru, Gelbooru), eine Danbooru-Nummer oder eine kopierte Tag-Liste einfügen.</div><br>
      <textarea id="bo-in" rows="2" data-noac placeholder="https://danbooru.donmai.us/posts/…"></textarea>
      <div class="row"><button class="btn primary" id="bo-go">Laden</button><span class="hint" id="bo-msg"></span></div>
      <div id="bo-out"></div>`);
    const inp = $('#bo-in', b);
    inp.focus();
    $('#bo-go', b).onclick = () => this.load(id, inp.value);
    inp.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this.load(id, inp.value); } };
  },

  async load(id, source) {
    const btn = $('#bo-go'), msg = $('#bo-msg');
    if (!source.trim() || btn.disabled) return;
    const gen = MODAL_GEN;
    btn.disabled = true; msg.textContent = 'Lade Tags …'; $('#bo-out').innerHTML = '';
    let r;
    try { r = await post('/api/tags/import', { source }); }
    catch (e) { if (gen === MODAL_GEN) { btn.disabled = false; msg.textContent = ''; toast(e.message, 'err'); } return; }
    if (gen !== MODAL_GEN) return;  // Dialog inzwischen geschlossen
    btn.disabled = false;
    msg.textContent = `${r.site}${r.rating ? ' · ' + r.rating : ''}`;
    this.show(id, r.groups);
  },

  show(id, g) {
    // [Überschrift, Tags, Zielfeld, vorausgewählt] – Künstler, Serie und Meta nur auf Wunsch
    const label = k => PromptUI.CATS.find(c => c.k === k).label;
    const rows = [['Figur', g.character, 'charakter', true]];
    PromptUI.KEYS.forEach(k => rows.push([label(k), g.general.filter(t => PromptUI.classify(t) === k), k, true]));
    rows.push(['Serie', g.copyright, 'charakter', false], ['Künstler', g.artist, 'stil', false], ['Meta', g.meta, 'stil', false]);
    const list = rows.filter(r => r[1].length);
    if (!list.length) { $('#bo-out').innerHTML = '<div class="hint">Keine Tags gefunden.</div>'; return; }
    $('#bo-out').innerHTML = `${list.map(([title, tags, k, on], i) => `<div class="imp-g" data-g="${i}">
        <label class="chk imp-gt"><input type="checkbox" data-all ${on ? 'checked' : ''}> ${esc(title)}</label>
        <div class="de-it"><div class="tg">${tags.map(t => `<label class="de-tag"><input type="checkbox" ${on ? 'checked' : ''} data-k="${k}" data-t="${esc(t)}"> ${esc(t)}</label>`).join('')}</div></div></div>`).join('')}
      <div class="row imp-go"><button class="btn primary" data-m="add">Ergänzen</button>
        <button class="btn" data-m="replace" title="Vorhandenen Prompt leeren und nur die gewählten Tags übernehmen">Ersetzen</button></div>`;
    $$('#bo-out [data-g]').forEach(box => {
      const all = $('[data-all]', box), one = $$('[data-t]', box);
      const sync = () => { const n = one.filter(c => c.checked).length; all.checked = n === one.length; all.indeterminate = n > 0 && n < one.length; };
      all.onchange = () => one.forEach(c => { c.checked = all.checked; });
      one.forEach(c => { c.onchange = sync; });
    });
    $$('#bo-out [data-m]').forEach(b => { b.onclick = () => this.apply(id, b.dataset.m === 'replace'); });
  },

  apply(id, replace) {
    const sel = $$('#bo-out [data-t]').filter(c => c.checked);
    if (!sel.length) return toast('Keine Tags ausgewählt.', 'err');
    if (replace) PromptUI.setText(id, '');
    let n = 0;
    PromptUI.KEYS.forEach(k => {
      const tags = sel.filter(c => c.dataset.k === k).map(c => c.dataset.t);
      if (tags.length) n += PromptUI.addTags(id, tags, { forceKey: k }).length;
    });
    $$(`#${id}-pgrid textarea, #${id}-prompt`).forEach(ta => ta.dispatchEvent(new Event('input', { bubbles: true })));
    TagAC.close();
    closeModal();
    toast(n ? `${n} Tags importiert` : 'Alle Tags waren schon vorhanden', 'ok');
  },
};

document.addEventListener('click', e => {
  const b = e.target.closest('[data-booru]');
  if (b) BooruImport.open(b.dataset.booru);
});
