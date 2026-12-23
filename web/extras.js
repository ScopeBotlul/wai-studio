/* WAI Studio – Erweiterungen: Fortschrittsring, Tag-Autovervollständigung, Charakter-Bibliothek, Bereiche */
'use strict';

// ============================================================ Fortschrittsring (Downloads, Vorschau-Erzeugung)
function ringHTML(s) {
  const p = Math.max(0, Math.min(100, s.pct || 0));
  return `<div class="dlring ${s.spin ? 'spin' : ''} ${s.cls || ''}"><div class="ring" style="--p:${p}"><span>${esc(s.label ?? Math.round(p) + '%')}</span></div>${s.sub ? `<div class="sub">${esc(s.sub)}</div>` : ''}</div>`;
}
function setRing(host, s) {
  const el = host.querySelector(':scope > .dlring');
  if (!s) { el?.remove(); return; }
  if (el) el.outerHTML = ringHTML(s); else host.insertAdjacentHTML('beforeend', ringHTML(s));
}
function dlRingState(d) {
  if (d.status === 'lädt') return { pct: d.total ? 100 * d.done / d.total : 0, sub: d.speed ? (d.speed / 1e6).toFixed(1) + ' MB/s' : 'lädt …' };
  if (d.status === 'startet' || d.status.startsWith('verbinde')) return { spin: true, label: '…', sub: d.status === 'startet' ? 'startet …' : d.status };
  if (d.status === 'analysiere') return { pct: 100, spin: true, label: '✓', sub: 'analysiere …' };
  if (d.status === 'fertig') return { pct: 100, label: '✓', cls: 'done', sub: 'installiert' };
  if (d.status === 'fehler') return { pct: 100, label: '!', cls: 'err', sub: 'Fehler' };
  return null;
}
function jobRingState(j) {
  if (!j || j.status === 'wartet') return { spin: true, label: '…', sub: 'wartet' };
  if (j.status === 'läuft') {
    const loading = /Lade|Vorbereitung/.test(j.message || '');
    return loading ? { spin: true, label: '…', sub: (j.message || '').split('…')[0].slice(0, 40) } : { pct: 100 * j.step / Math.max(1, j.total), sub: 'Vorschau wird erzeugt' };
  }
  return null;
}

// ============================================================ Tag-Autovervollständigung
const TagAC = {
  box: null, ta: null, items: [], idx: 0, timer: null, cache: new Map(), mute: false,
  CAT: { general: '', character: 'Figur', copyright: 'Serie', artist: 'Künstler', meta: 'Meta', lora: 'LoRA' },
  init() {
    this.box = document.createElement('div');
    this.box.className = 'ac-box hidden';
    document.body.appendChild(this.box);
    document.addEventListener('input', e => {
      const t = e.target;
      if (this.mute || t.tagName !== 'TEXTAREA' || TagTools.off(t)) return;  // nicht in Freitext (Video-Prompt, Notizen …)
      this.onInput(t);
    });
    document.addEventListener('keydown', e => this.onKey(e), true);
    document.addEventListener('focusout', e => { if (e.target === this.ta) setTimeout(() => { if (document.activeElement !== this.ta) this.close(); }, 120); });
    document.addEventListener('scroll', () => this.place(), true);
    window.addEventListener('resize', () => this.close());
    this.box.addEventListener('mousedown', e => e.preventDefault());
    this.box.addEventListener('click', e => { const it = e.target.closest('.ac-it'); if (it) this.accept(+it.dataset.i); });
  },
  token(ta) {
    const pos = ta.selectionStart, v = ta.value;
    if (pos !== ta.selectionEnd) return null;
    let i = pos - 1;
    for (; i >= 0; i--) {
      const ch = v[i];
      if (',\n{|['.includes(ch) || (ch === '(' && v[i - 1] !== '\\')) break;
    }
    const raw = v.slice(i + 1, pos), text = raw.replace(/^\s+/, '');
    if (text.length < 2 || text.includes(':') || text.startsWith('<')) return null;
    // Rest des Wortes bis Komma/Klammer – aber vor „:1.2“ halt, sonst ginge die Gewichtung beim Übernehmen verloren
    const rest = v.slice(pos).match(/^(?:\\[()]|[^,\n|}\]):\\])*/)[0];
    return { text, start: pos - text.length, end: pos + rest.length };
  },
  // Wort steht in einer Klammer/Gewichtung wie „(blue eyes:1.2)“ → an Ort und Stelle ersetzen, nicht verschieben
  inGroup(ta, tk) {
    const v = ta.value;
    return /[([{|]\s*$/.test(v.slice(0, tk.start)) || /^\s*[:)\]}|]/.test(v.slice(tk.end));
  },
  // Tags, die schon im selben Prompt stehen (alle Felder des Panels) – ohne das Wort, das gerade getippt wird
  present(ta, tk) {
    const m = new Map();
    TagTools.group(ta).forEach(o => TagTools.spans(o.value).forEach(s => {
      if (o === ta && tk && s.start <= tk.end && s.end >= tk.start) return;
      if (!PromptUI.repeatable(s.text)) m.set(PromptUI.norm(s.text), o);
    }));
    return m;
  },
  /* LoRAs des Prompts, zu dem das Feld gehört – nur ihre Trigger werden vorgeschlagen */
  loras(ta) {
    const list = ta.closest('.char-edit') ? CHARS.editing?.loras : ta.closest('#tab-comic') || /^cmp?-/.test(ta.id) ? GEN.cm?.loras : Object.values(GEN).find(g => g.root?.contains(ta))?.loras;
    return (list || []).filter(l => !l.off).map(l => l.name).join('|');
  },
  onInput(ta) {
    const tk = this.token(ta);
    if (!tk) return this.close();
    this.ta = ta;
    clearTimeout(this.timer);
    this.timer = setTimeout(async () => {
      const q = tk.text.toLowerCase();
      const loras = this.loras(ta), key = q + '\n' + loras;
      let res = this.cache.get(key);
      if (!res) {
        try { res = await api('/api/tags/search?q=' + encodeURIComponent(q) + '&loras=' + encodeURIComponent(loras)); } catch { return; }
        this.cache.set(key, res); PromptUI.learned(res);
      }
      if (this.ta !== ta || document.activeElement !== ta || this.token(ta)?.text !== tk.text) return;
      this.items = res.filter(r => PromptUI.norm(r.tag) !== PromptUI.norm(tk.text) || res.length > 1);
      this.idx = 0;
      this.render();
    }, 80);
  },
  destKey(it) {
    const ta = this.ta;
    if (!ta?.dataset.k) return null;
    const tk = this.token(ta);
    if (tk && this.inGroup(ta, tk)) return null;
    const k = it.cat === 'lora' ? 'charakter' : PromptUI.home(it.tag, ta.dataset.k);
    if (k === ta.dataset.k) return null;
    return ta.closest('.pgrid')?.querySelector(`textarea[data-k="${k}"]`) ? k : null;
  },
  render() {
    if (!this.items.length) return this.close();
    const have = this.ta ? this.present(this.ta, this.token(this.ta)) : new Map();
    this.box.innerHTML = this.items.map((it, i) => {
      const k = this.destKey(it), at = have.get(PromptUI.norm(it.tag));
      const lab = at && TagTools.labelOf(at);
      return `<div class="ac-it ${i === this.idx ? 'on' : ''}" data-i="${i}" title="${esc(it.lora ? 'Trigger von ' + it.lora : it.tag)}"${at ? ' style="opacity:.55"' : ''}>
        <span class="t">${esc(it.tag)}${it.alias ? `<span class="al"> ← ${esc(it.alias)}</span>` : ''}${it.de ? `<span class="de">${esc(it.de)}</span>` : ''}</span>
        ${at ? `<span class="dest">✓ schon ${lab ? 'in ' + esc(lab) : 'im Prompt'}</span>` : k ? `<span class="dest">→ ${esc(PromptUI.CATS.find(c => c.k === k).label)}</span>` : ''}
        ${this.CAT[it.cat] ? `<span class="c c-${it.cat}">${this.CAT[it.cat]}</span>` : ''}
        <span class="n">${it.count ? fmtNum(it.count) : ''}</span></div>`;
    }).join('');
    this.box.classList.remove('hidden');
    this.place();
    this.box.querySelector('.on')?.scrollIntoView({ block: 'nearest' });
  },
  place() {
    if (!this.ta || this.box.classList.contains('hidden')) return;
    const r = this.ta.getBoundingClientRect();
    if (r.bottom < 0 || r.top > innerHeight) return this.close();
    this.box.style.left = Math.min(r.left, innerWidth - 380) + 'px';
    this.box.style.minWidth = Math.max(300, Math.min(r.width, 460)) + 'px';
    const below = innerHeight - r.bottom > 260;
    this.box.style.top = below ? r.bottom + 2 + 'px' : '';
    this.box.style.bottom = below ? '' : innerHeight - r.top + 2 + 'px';
  },
  close() { this.box?.classList.add('hidden'); this.items = []; },
  onKey(e) {
    if (this.box.classList.contains('hidden') || e.target !== this.ta || e.ctrlKey) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      this.idx = (this.idx + (e.key === 'ArrowDown' ? 1 : -1) + this.items.length) % this.items.length;
      this.render();
    } else if ((e.key === 'Enter' || e.key === 'Tab') && !e.ctrlKey && !e.shiftKey) {
      e.preventDefault(); e.stopPropagation();
      this.accept(this.idx);
    } else if (e.key === 'Escape') { e.stopPropagation(); this.close(); }
  },
  accept(i) {
    const it = this.items[i], ta = this.ta, tk = ta && this.token(ta);
    this.close();
    if (!it || !tk) return;
    const tag = it.cat === 'lora' ? it.tag : escapeTagParens(it.tag);
    const v = ta.value, after = v.slice(tk.end);
    const k = this.destKey(it);
    let val, caret, dst = null, fired = false;
    if (k) {
      // Tag gehört in ein anderes Feld: dort anhängen, hier entfernen
      val = (v.slice(0, tk.start).replace(/,\s*$/, tk.start ? ', ' : '') + after.replace(/^\s*,?\s*/, '')).replace(/^,\s*/, '');
      caret = Math.min(tk.start, val.length);
      dst = ta.closest('.pgrid').querySelector(`textarea[data-k="${k}"]`);
    } else {
      // vor „:1.2)“, „)“ usw. kein Komma einfügen – Gewichtung bleibt erhalten
      const comma = /^\s*[,:)\]}|]/.test(after) ? '' : ', ';
      val = v.slice(0, tk.start) + tag + comma + after.replace(/^\s+/, comma ? '' : '');
      caret = tk.start + tag.length + comma.length;
    }
    ta.focus();
    this.mute = true;
    try {
      // über execCommand, damit Strg+Z die Übernahme rückgängig machen kann
      fired = PromptUI.replace(ta, val);
      ta.setSelectionRange(caret, caret);
      if (dst) {
        dst.value = (dst.value.trim() ? dst.value.trim().replace(/,$/, '') + ', ' : '') + tag;
        dst.dispatchEvent(new Event('input', { bubbles: true }));
        const lab = dst.closest('.pfield');
        lab.classList.remove('flash'); void lab.offsetWidth; lab.classList.add('flash');
      }
      if (!fired) ta.dispatchEvent(new Event('input', { bubbles: true }));
    } finally { this.mute = false; }
    // abgeschlossener Tag: steht er schon im Prompt, gleich wieder heraus (ein programmatisches input prüft das selbst)
    if (fired && !dst) TagTools.settle(ta);
  },
};

// ============================================================ Charakter-Bibliothek
const CHAR_FIELDS = ['charakter', 'aussehen', 'kleidung'];
const CHARS = {
  async open(target) {
    let list = [];
    try { list = await api('/api/characters'); } catch (e) { return toast(e.message, 'err'); }
    const inRegion = target.region != null;
    const body = modal(`<h3>Charakter-Bibliothek</h3>
      <div class="hint">Figuren mit Aussehen, Outfit, LoRAs, Referenzbildern und Seed speichern und mit einem Klick einsetzen.
        ${inRegion ? `Die Figur wird in <b>Bereich ${target.region + 1}</b> eingesetzt.` : ''}</div>
      <div class="row wrap"><input id="ch-filter" placeholder="Filtern …" style="flex:1">
        ${inRegion ? '' : '<button class="btn primary small" id="ch-new">＋ Aktuelle Figur speichern</button>'}</div>
      <div class="char-grid" id="ch-grid"></div>`);
    const draw = () => {
      const f = $('#ch-filter').value.toLowerCase();
      const items = list.filter(c => (c.name + JSON.stringify(c.fields || {})).toLowerCase().includes(f));
      $('#ch-grid').innerHTML = items.length ? items.map(c => `
        <div class="ccard" data-id="${c.id}">
          <div class="cthumb">${c.thumb ? `<img src="${c.thumb}">` : '<span>👤</span>'}</div>
          <div class="cmeta"><b>${esc(c.name)}</b>
            <div class="hint">${(c.loras || []).length} LoRA · ${c.ip_count} Referenz${c.seed >= 0 ? ' · Seed ' + c.seed : ''}</div>
            <div class="ctags">${esc(PromptUI.join(c.fields || {}, CHAR_FIELDS))}</div></div>
          <div class="cact"><button class="btn small primary" data-a="use">Einsetzen</button>
            <button class="btn small" data-a="edit" title="Bearbeiten">✎</button>
            <button class="btn small danger" data-a="del" title="Löschen">🗑</button></div>
        </div>`).join('')
        : `<div class="hint">${list.length ? 'Kein Treffer.' : 'Noch keine Figuren gespeichert. Stelle im Prompt Charakter, Aussehen, Kleidung und LoRAs ein und klicke auf „Aktuelle Figur speichern“.'}</div>`;
      $$('#ch-grid .ccard').forEach(card => {
        const c = list.find(x => x.id === card.dataset.id);
        card.onclick = async e => {
          const a = e.target.closest('[data-a]')?.dataset.a || 'use';
          if (a === 'del') {
            if (!await ask(`Charakter „${c.name}“ löschen?`, { ok: 'Löschen', danger: true })) return;
            await del('/api/characters/' + c.id); list = list.filter(x => x !== c); return draw();
          }
          if (a === 'edit') return this.edit(await api('/api/characters/' + c.id), target);
          closeModal();
          this.apply(c.id, target);
        };
      });
    };
    $('#ch-filter', body).oninput = draw;
    if ($('#ch-new', body)) $('#ch-new', body).onclick = () => this.edit(this.fromPanel(target.id), target);
    draw();
  },

  fromPanel(id) {
    const fields = PromptUI.mode(id) === 'free' && $(`#${id}-prompt`)
      ? PromptUI.sort(PromptUI.get(id), { triggers: (GEN[id]?.loras || []).flatMap(l => l.trigger || []) })
      : PromptUI.read(id);
    const seed = parseInt($(`#${id}-seed`)?.value ?? '-1');
    const thumbs = [OUT[id]?.sel?.url, id === 'cm' && window.Comic?.currentImage?.(), ...(GEN[id]?.ip || [])].filter(Boolean);
    return {
      name: '', fields: Object.fromEntries(CHAR_FIELDS.map(k => [k, fields[k] || ''])),
      loras: (GEN[id]?.loras || []).map(l => ({ name: l.name, title: l.title, weight: l.weight, variant: l.variant ?? -1, withLook: !!l.withLook, withBody: !!l.withBody, withOutfit: !!l.withOutfit })),
      ip: [...(GEN[id]?.ip || [])], ipVariant: $(`#${id}-ip-variant`)?.value, ipScale: num(id + '-ip-scale'),
      seed: seed >= 0 ? seed : (GEN[id]?.lastSeed >= 0 ? GEN[id].lastSeed : -1), notes: '', _thumbs: thumbs,
    };
  },

  edit(c, target) {
    this.editing = c;
    const thumbs = [...new Set([c.thumb, ...(c._thumbs || []), ...(c.ip || [])].filter(Boolean))];
    let thumbSel = thumbs[0] || null;
    const body = modal(`<h3>${c.id ? 'Charakter bearbeiten' : 'Charakter speichern'}</h3>
      <div class="char-edit">
        <div>
          <label>Name <input id="ce-name" value="${esc(c.name)}" placeholder="z. B. Frieren (Winter)"></label>
          ${PromptUI.fieldsHTML('ce', CHAR_FIELDS)}
          <h4>LoRAs</h4><div id="ce-loras" class="ce-list"></div>
          <div class="row wrap"><label>Seed <input type="number" id="ce-seed" value="${c.seed ?? -1}" style="width:140px"></label>
            <span class="hint">-1 = zufällig. Ein fester Seed hält Gesicht & Pose ähnlicher.</span></div>
          <label>Notizen <textarea id="ce-notes" rows="2" data-noac>${esc(c.notes || '')}</textarea></label>
        </div>
        <div>
          <h4>Vorschaubild</h4><div class="ce-thumbs" id="ce-thumbs"></div>
          <h4>Referenzbilder (IP-Adapter)</h4><div class="out-thumbs" id="ce-ip"></div>
          <div class="hint">Werden beim Einsetzen als Charakter-Referenz übernommen. Klick entfernt ein Bild.</div>
        </div>
      </div><br>
      <div class="row"><button class="btn primary" id="ce-save">Speichern</button>${c.id ? '' : '<span class="hint">Tipp: Erst ein gutes Bild generieren – es wird automatisch als Vorschau vorgeschlagen.</span>'}</div>`);
    PromptUI.write('ce', c.fields || {});
    PromptUI.bindFields('ce');
    const drawLoras = () => {
      $('#ce-loras').innerHTML = (c.loras || []).map((l, i) => `<div class="folder"><span style="flex:1">${esc(l.title || l.name)}</span>
        <input type="number" step="0.05" value="${l.weight}" data-i="${i}" style="width:70px"><button class="btn small" data-rm="${i}">✕</button></div>`).join('')
        || '<span class="hint">Keine LoRAs.</span>';
      $$('#ce-loras input').forEach(n => n.oninput = () => c.loras[+n.dataset.i].weight = +n.value);
      $$('#ce-loras [data-rm]').forEach(b => b.onclick = () => { c.loras.splice(+b.dataset.rm, 1); drawLoras(); });
    };
    const drawThumbs = () => {
      $('#ce-thumbs').innerHTML = thumbs.map((t, i) => `<img src="${t}" data-i="${i}" class="${t === thumbSel ? 'sel' : ''}">`).join('') || '<span class="hint">Noch kein Bild – generiere eins oder füge ein Referenzbild hinzu.</span>';
      $$('#ce-thumbs img').forEach(im => im.onclick = () => { thumbSel = thumbs[+im.dataset.i]; drawThumbs(); });
      $('#ce-ip').innerHTML = (c.ip || []).map((s, i) => `<img src="${s}" data-i="${i}" title="Entfernen">`).join('') || '<span class="hint">Keine.</span>';
      $$('#ce-ip img').forEach(im => im.onclick = () => { c.ip.splice(+im.dataset.i, 1); drawThumbs(); });
    };
    drawLoras(); drawThumbs();
    $('#ce-save', body).onclick = async () => {
      const name = $('#ce-name').value.trim();
      if (!name) return toast('Bitte einen Namen eingeben.', 'err');
      const data = { id: c.id, name, fields: PromptUI.read('ce'), loras: c.loras, ip: c.ip, ipVariant: c.ipVariant, ipScale: c.ipScale,
        seed: parseInt($('#ce-seed').value || '-1'), notes: $('#ce-notes').value };
      if (thumbSel && thumbSel !== c.thumb) data.thumb_image = thumbSel.startsWith('data:') || thumbSel.startsWith('/outputs/') ? thumbSel : await urlToDataURL(thumbSel);
      try {
        await post('/api/characters', data);
        toast(`Charakter „${name}“ gespeichert`, 'ok');
        this.open(target);
      } catch (e) { toast(e.message, 'err'); }
    };
  },

  async apply(cid, target) {
    let c, local;
    try { [c, local] = await Promise.all([api('/api/characters/' + cid), api('/api/loras')]); } catch (e) { return toast(e.message, 'err'); }
    const id = target.id, g = GEN[id], inRegion = target.region != null;
    const fields = c.fields || {};
    if (inRegion) {
      const txt = PromptUI.split(PromptUI.join(fields, CHAR_FIELDS)).filter(t => !/^solo( focus)?$/i.test(PromptUI.norm(t))).join(', ');
      Regions.setPrompt(id, target.region, txt);
    } else if (PromptUI.mode(id) === 'free' && $(`#${id}-prompt`)) {
      const rest = PromptUI.sort(PromptUI.get(id));
      CHAR_FIELDS.forEach(k => rest[k] = '');
      $(`#${id}-prompt`).value = [PromptUI.join(fields, CHAR_FIELDS), PromptUI.join(rest)].filter(Boolean).join(', ');
    } else {
      PromptUI.write(id, { ...PromptUI.read(id), ...Object.fromEntries(CHAR_FIELDS.map(k => [k, fields[k] || ''])) });
    }
    const missing = [];
    // im Bereich: dessen Tags, sonst der Hauptprompt
    const have = new Set(PromptUI.split(inRegion ? g.regions[target.region]?.prompt || '' : PromptUI.get(id)).map(PromptUI.norm));
    (c.loras || []).forEach(l => {
      const m = local.find(x => x.name === l.name);
      if (!m) return missing.push(l.title || l.name);
      if (g.loras.some(x => x.name === l.name)) return;
      const e = { name: m.name, title: m.title, preview: m.preview, weight: l.weight, act: m.activation, variant: l.variant ?? -1,
        withLook: !!l.withLook, withBody: l.withBody, withOutfit: l.withOutfit, inserted: [], loading: false };
      const t = activationTags(lookFlags(e));
      e.trigger = t.trigger.map(escapeTagParens);
      const mine = [...t.trigger, ...(e.withBody || inRegion ? t.body : []), ...(e.withOutfit ? t.outfit : [])].map(escapeTagParens).filter(x => have.has(PromptUI.norm(x)));
      // im Bereich eingesetzt: LoRA wirkt nur dort (wie beim Verteilen), ihre Tags gehören zum Bereich
      if (inRegion) Object.assign(e, { region: target.region, regTags: mine, keepGlobal: false });
      else e.inserted = mine;
      g.loras.push(e);
    });
    if (inRegion && g.regOn) Regions.fixCount(id);
    if (inRegion) Regions._chips[id] = null;
    renderLoraChips(id);
    if (!inRegion) {
      if (c.ip?.length) {
        g.ip.splice(0, g.ip.length, ...c.ip);
        renderIP(id);
        if (c.ipVariant && $(`#${id}-ip-variant`)) $(`#${id}-ip-variant`).value = c.ipVariant;
        if (c.ipScale != null) setNum(id + '-ip-scale', c.ipScale);
      }
      if (c.seed >= 0 && $(`#${id}-seed`)) $(`#${id}-seed`).value = c.seed;
    }
    promptChanged(id);
    toast(`„${c.name}“ eingesetzt${inRegion ? ` (Bereich ${target.region + 1})` : ''}${missing.length ? ' – fehlende LoRAs: ' + missing.join(', ') : ''}`, missing.length ? 'err' : 'ok');
    if (inRegion && c.ip?.length) toast('Hinweis: Referenzbilder gelten für das ganze Bild und werden in Bereichen nicht übernommen.');
  },
};
document.addEventListener('click', e => {
  const b = e.target.closest('[data-char]');
  if (b) { e.preventDefault(); CHARS.open({ id: b.dataset.char }); }
});

// ============================================================ Bereiche (Regional Prompting)
const Regions = {
  _chips: {},
  COLORS: ['#ff6cab', '#4fc3f7', '#ffd54f', '#81c784'],
  PRESETS: {
    '2v': [[0, 0, .5, 1], [.5, 0, .5, 1]], '2h': [[0, 0, 1, .5], [0, .5, 1, .5]],
    '3v': [[0, 0, 1 / 3, 1], [1 / 3, 0, 1 / 3, 1], [2 / 3, 0, 1 / 3, 1]], 'lb': [[0, 0, .6, 1], [.6, 0, .4, 1]],
  },
  html(id) {
    const help = 'Im Hauptprompt steht nur die Szene (z. B. 2girls, park, sunset), jede Figur in ihrem Bereich.\n'
      + 'Rechtecke verschieben oder an der Ecke ziehen.\n'
      + 'Beim Einschalten wandern Trigger und Aussehen der Charakter-LoRAs automatisch in die Bereiche (beim Ausschalten zurück).\n'
      + 'Jede Charakter-LoRA wirkt nur in ihrem Bereich – an der LoRA unter „wirkt in“ änderbar.';
    return `<details id="${id}-reg"><summary>Bereiche – mehrere Figuren getrennt <span class="sum-state on" id="${id}-reg-state"></span></summary>
      <div class="row"><label class="chk"><input type="checkbox" id="${id}-reg-on"> Bereiche verwenden</label>
        <span class="info" title="${esc(help)}">ⓘ So geht's</span></div>
      <div class="reg-body" id="${id}-reg-body">
      <div class="row wrap"><span class="hint">Vorlage:</span>
        <button class="btn small" data-preset="2v" title="2 nebeneinander">▥ 2</button><button class="btn small" data-preset="2h" title="2 übereinander">▤ 2</button>
        <button class="btn small" data-preset="3v" title="3 nebeneinander">▥ 3</button><button class="btn small" data-preset="lb" title="Links groß, rechts klein">◧</button>
        <button class="btn small" id="${id}-reg-add">+ Bereich</button>
        <button class="btn small" id="${id}-reg-split" title="Trigger und Aussehen jeder Charakter-LoRA aus dem Hauptprompt in ihren Bereich verschieben">⇣ Figuren verteilen</button></div>
      <div class="reg-stage" id="${id}-reg-stage"></div>
      <div id="${id}-reg-list" class="reg-list"></div>
      ${slider(id + '-reg-base', 'Szene überall', 0, 0.6, 0.05, 0.2)}
      <div class="hint">„Szene überall“: wie stark der Hauptprompt auch in den Bereichen mitwirkt (Standard 0,2).</div>
      </div>
    </details>`;
  },
  init(id) {
    const g = GEN[id];
    g.regions = []; g.regOn = false;
    bindSliders($(`#${id}-reg`));
    $(`#${id}-reg-on`).onchange = e => {
      g.regOn = e.target.checked;
      if (g.regOn) {
        const n = this.figures(id).length;
        if (!g.regions.length || (n >= 2 && g.regions.length < n && !g.regions.some(r => r.prompt.trim())))
          this.preset(id, n >= 3 ? '3v' : '2v');
        this.distribute(id, true);
      } else this.gather(id);
      this.render(id);
    };
    $(`#${id}-reg-split`).onclick = () => { g.loras.forEach(l => { l.keepGlobal = false; }); if (!g.regOn) { g.regOn = true; if (!g.regions.length) this.preset(id, '2v'); } this.distribute(id); this.render(id); };
    $$(`#${id}-reg [data-preset]`).forEach(b => b.onclick = () => this.preset(id, b.dataset.preset));
    $(`#${id}-reg-add`).onclick = () => {
      if (g.regions.length >= 4) return toast('Maximal 4 Bereiche.', 'err');
      g.regions.push({ x: .3, y: .3, w: .4, h: .4, prompt: '' }); g.regOn = true; this.render(id);
    };
    [`#${id}-width`, `#${id}-height`].forEach(s => $(s).addEventListener('input', () => this.stage(id)));
    $$(`#${id}-sizes button, #${id}-swap`).forEach(b => b.addEventListener('click', () => setTimeout(() => this.stage(id))));
    this.render(id);
  },
  preset(id, k) {
    const g = GEN[id], n = this.PRESETS[k].length;
    // Vorlage hat weniger Bereiche: Tags der überzähligen zurück in den Hauptprompt, ihre LoRAs wirken wieder überall
    const drop = g.regions.length > n;
    let back = 0;
    for (let i = g.regions.length - 1; i >= n; i--) back += this.take(id, i);
    g.regions = this.PRESETS[k].map(([x, y, w, h], i) => ({ x, y, w, h, prompt: g.regions[i]?.prompt || '' }));
    g.regOn = true;
    if (drop) { this.fixCount(id); this._chips[id] = null; }
    if (back) toast('Überzählige Bereiche entfernt – ihre Tags stehen wieder im Hauptprompt.');
    this.render(id);
    if (drop) promptChanged(id);
  },
  /* Figuren im Hauptprompt: je Charakter-LoRA eine Gruppe aus Trigger + Aussehen (alle Varianten),
     dazu Danbooru-Figuren ohne LoRA. Nur Tags, die tatsächlich im Hauptprompt stehen. */
  figures(id) {
    const N = PromptUI.norm, COUNT = /^(\d\+?(girl|boy|other)s?|solo|solo focus|multiple (girls|boys))$/;
    const main = PromptUI.split(PromptUI.get(id)), have = new Map(main.map(t => [N(t), t]));
    const pick = list => [...new Set(list.map(N))].filter(n => have.has(n) && !COUNT.test(n)).map(n => have.get(n));
    const figs = [];
    (GEN[id].loras || []).forEach(l => {
      const a = l.act; if (!a || a.kind !== 'charakter') return;
      // nur die Variante(n), deren Trigger im Prompt steht (sonst die gewählte) – sonst klaut z. B. das Nachthemd-Outfit „white dress“
      const all = a.variants || [], on = all.filter(v => v.trigger.some(t => have.has(N(t))));
      const vs = on.length ? on : all.filter((v, i) => i === l.variant);
      const trig = pick([...a.trigger, ...vs.flatMap(v => v.trigger)]);
      const found = pick([...a.trigger, ...vs.flatMap(v => v.trigger), ...(a.core || []), ...vs.flatMap(v => v.tags)]);
      if (!found.length || l.keepGlobal) return;  // bewusst auf „ganzem Bild“ gestellt
      // schon verteilt und nur gemeinsame Tags (z. B. „long hair“ einer anderen Figur) im Hauptprompt → nicht neu verteilen
      const redo = l._redo; l._redo = false;  // Variante/Aussehen/Kleidung an der LoRA geändert → neu verteilen
      if (!redo && l.region != null && l.regTags?.length) { const had = new Set(l.regTags.map(N)); if (found.every(t => had.has(N(t)))) return; }
      // Im Bereich reicht der Trigger allein nicht – dort immer das komplette Aussehen der gewählten Variante,
      // auch wenn „Aussehen“ an der LoRA aus ist (sonst vermischen sich die Figuren). Kleidung nur, wenn „Kleidung“ an ist.
      const sel = all[l.variant] ? [all[l.variant]] : vs;
      const trg = [...a.trigger, ...sel.flatMap(v => v.trigger)], dress = t => PromptUI.classify(t, trg) === 'kleidung';
      const look = [...trg, ...[...(a.core || []), ...sel.flatMap(v => v.tags)].filter(t => lookFlags(l).withOutfit || !dress(t))]
        .filter(t => !COUNT.test(N(t)));
      const seen = new Set(), tags = [];
      [...found, ...look].forEach(t => { if (!seen.has(N(t))) { seen.add(N(t)); tags.push(t); } });
      const words = [l.title, l.name, ...trig].join(' ').toLowerCase();
      figs.push({ name: (l.title || l.name).split(/[\s|\[(]/)[0], tags, words, pos: Math.min(...found.map(t => main.indexOf(t))), lora: l });
    });
    PromptUI.knownChars(main.join(', ')).forEach(c => {
      const base = N(c).replace(/\s*\(.*\)$/, ''), f = figs.find(x => base.split(' ').some(w => w.length > 2 && x.words.includes(w)));
      if (f) f.tags.unshift(c); else figs.push({ name: c, tags: [c], words: base, pos: main.indexOf(c) });
    });
    return figs.sort((a, b) => a.pos - b.pos);
  },
  distribute(id, auto = false) {
    const g = GEN[id], N = PromptUI.norm, figs = this.figures(id);
    // Sind schon Figuren in Bereichen, reicht eine neue (z. B. LoRA bei eingeschalteten Bereichen hinzugefügt)
    const filled = g.regions.some(r => r.prompt.trim());
    if (!figs.length || (figs.length < 2 && !filled)) {
      if (!auto) toast('Keine zwei Figuren erkannt – Charakter-LoRAs oder Figuren-Tags (z. B. frieren) im Prompt?', 'err');
      else if (figs.length === 1) toast(`Nur eine Figur erkannt (${figs[0].name}) – sobald die zweite Charakter-LoRA dazukommt, wird verteilt.`);
      return;
    }
    if (figs.length > 4) figs.length = 4;
    // Tags, die eine LoRA früher in ihren Bereich gelegt hat (z. B. altes Outfit), vorher wieder herausnehmen
    figs.forEach(f => {
      const l = f.lora, r = l && g.regions[l.region];
      if (r && l.regTags?.length) { const rm = new Set(l.regTags.map(N)); r.prompt = PromptUI.split(r.prompt).filter(t => !rm.has(N(t))).join(', '); }
    });
    const used = new Set(), slot = new Map();
    // Bereiche, die einer anderen LoRA gehören, sind tabu
    g.loras.forEach(l => { if (l.region != null && g.regions[l.region] && !figs.some(f => f.lora === l)) used.add(l.region); });
    // 1. LoRA war schon einem Bereich zugeordnet → dort bleiben
    figs.forEach(f => { const k = f.lora?.region; if (k != null && g.regions[k] && !used.has(k)) { used.add(k); slot.set(f, k); } });
    // 2. Bereiche, in denen schon der Name steht (z. B. „Frieren“), behalten ihre Figur
    figs.forEach(f => {
      if (slot.has(f)) return;
      const i = g.regions.findIndex((r, k) => !used.has(k) && r.prompt.trim() &&
        PromptUI.split(r.prompt).some(t => { const w = N(t); return w.length > 2 && (f.words.includes(w) || N(f.name) === w); }));
      if (i >= 0) { used.add(i); slot.set(f, i); }
    });
    // 3. sonst der Reihe nach – erst leere Bereiche, damit keine verteilte Figur überschrieben wird
    figs.forEach(f => {
      if (slot.has(f)) return;
      let i = g.regions.findIndex((r, k) => !used.has(k) && !r.prompt.trim());
      if (i < 0 && g.regions.length < 4) { i = this.addColumn(g); }
      if (i < 0) i = g.regions.findIndex((r, k) => !used.has(k));
      if (i < 0) return;
      used.add(i); slot.set(f, i);
    });
    const lost = figs.filter(f => !slot.has(f));
    if (lost.length) toast(`Kein freier Bereich mehr (max. 4) für: ${lost.map(f => f.name).join(', ')}`, 'err');
    figs.splice(0, figs.length, ...figs.filter(f => slot.has(f)));
    if (!figs.length) return;
    figs.forEach(f => {
      const r = g.regions[slot.get(f)];
      let old = PromptUI.split(r.prompt);
      // 1girl/1boy vorn in den Bereich – steht dort schon eins, gilt die eigene Angabe (und rückt nach vorn)
      const own = old.find(t => /^1(girl|boy)$/.test(N(t)));
      const sex = own ? [own] : [this.sexOf(f.lora) === 'boy' ? '1boy' : '1girl'];
      if (own) old = old.filter(t => t !== own);
      if (f.lora) f.lora.regTags = own ? [...f.tags] : [...sex, ...f.tags];
      const seen = new Set(), out = [];
      [...sex, ...f.tags, ...old].forEach(t => { if (!seen.has(N(t))) { seen.add(N(t)); out.push(t); } });
      r.prompt = out.join(', ');
    });
    // Regional LoRA: jede Charakter-LoRA wirkt nur in ihrem Bereich
    figs.forEach(f => { if (f.lora) f.lora.region = slot.get(f); });
    renderLoraChips(id);
    const moved = new Set(figs.flatMap(f => f.tags.map(N)));
    // Tags von LoRAs, die bewusst im ganzen Bild wirken, bleiben im Hauptprompt (z. B. gemeinsames „long hair“)
    g.loras.filter(l => l.keepGlobal).forEach(l => this.loraTags(l).forEach(t => moved.delete(N(t))));
    PromptUI.removeTags(id, [...moved]);
    g.loras.forEach(l => { if (l.inserted) l.inserted = l.inserted.filter(t => !moved.has(N(t))); });
    this.fixCount(id);
    promptChanged(id);
    toast(`Figuren verteilt: ${figs.map((f, i) => `${f.name} → Person ${slot.get(f) + 1}`).join(', ')}. Im Hauptprompt bleibt die Szene.`, 'ok');
  },
  /* Neuer Bereich für eine weitere Figur: waren die Bereiche gleich breite Spalten, wird neu aufgeteilt. */
  addColumn(g) {
    const n = g.regions.length, eq = (a, b) => Math.abs(a - b) < .01;
    const cols = g.regions.every((r, k) => eq(r.x, k / n) && eq(r.w, 1 / n) && eq(r.y, 0) && eq(r.h, 1));
    g.regions.push({ x: .3, y: .3, w: .4, h: .4, prompt: '' });
    if (cols) g.regions.forEach((r, k) => Object.assign(r, { x: k / (n + 1), y: 0, w: 1 / (n + 1), h: 1 }));
    return n;
  },
  /* Geschlecht einer Charakter-LoRA aus ihren Tags (1boy / male focus …), sonst Mädchen. */
  sexOf(l) {
    const a = l?.act; if (!a) return 'girl';
    const tags = [...(a.core || []), ...(a.variants || []).flatMap(v => v.tags), ...(l.trainedWords || []).flatMap(w => PromptUI.split(w))]
      .map(PromptUI.norm);
    const boy = tags.some(t => /^(\d\+?boys?|male focus|male|boy|otoko no ko)$/.test(t));
    const girl = tags.some(t => /^(\d\+?girls?|female|girl)$/.test(t));
    return boy && !girl ? 'boy' : 'girl';
  },
  /* Personenzahl im Hauptprompt aus den gefüllten Bereichen: 1girl/1boy steht vorn im Bereich
     (dort änderbar) → z. B. „1boy, 1girl“, „2girls“ oder „2boys, 1girl“. */
  fixCount(id) {
    const g = GEN[id], N = PromptUI.norm;
    const sexes = g.regions.map(r => {
      const s = PromptUI.split(r.prompt).map(N);
      if (!s.length) return null;
      return s.includes('1boy') ? 'boy' : 'girl';
    }).filter(Boolean);
    // Figuren, deren Tags (noch) im Hauptprompt stehen, zählen mit
    this.figures(id).filter(f => f.lora?.region == null).forEach(f => sexes.push(f.lora ? this.sexOf(f.lora) : 'girl'));
    g.loras.filter(l => l.keepGlobal && l.act?.kind === 'charakter').forEach(l => sexes.push(this.sexOf(l)));
    if (!sexes.length) return;
    const b = sexes.filter(s => s === 'boy').length, w = sexes.length - b;
    const want = [b ? (b === 1 ? '1boy' : `${b}boys`) : null, w ? (w === 1 ? '1girl' : `${w}girls`) : null].filter(Boolean);
    const isCount = t => /^(\d\+?(girl|boy)s?|solo|multiple (girls|boys))$/.test(N(t));
    const old = PromptUI.split(PromptUI.get(id)).filter(isCount);
    if (old.map(N).sort().join() === want.slice().sort().join()) return;
    PromptUI.removeTags(id, old);
    PromptUI.addTags(id, want, { forceKey: 'charakter' });
  },
  /* Beim Ausschalten: Bereichs-Tags zurück in den Hauptprompt, damit nichts verloren geht. */
  gather(id) {
    const g = GEN[id], tags = g.regions.flatMap(r => PromptUI.split(r.prompt));
    if (!tags.length) return;
    PromptUI.addTags(id, tags, { triggers: g.loras.flatMap(l => l.trigger || []) });
    g.regions.forEach(r => r.prompt = '');
    g.loras.forEach(l => { l.region = null; l.regTags = null; l.keepGlobal = false; });
    renderLoraChips(id);
    promptChanged(id);
    toast('Bereiche aus – ihre Tags stehen wieder im Hauptprompt.');
  },
  setPrompt(id, i, text) {
    const r = GEN[id].regions[i];
    if (!r) return;
    r.prompt = text;
    this.render(id);
  },
  stage(id) {
    const st = $(`#${id}-reg-stage`);
    const w = +$(`#${id}-width`).value || 1024, h = +$(`#${id}-height`).value || 1024;
    st.style.aspectRatio = `${w} / ${h}`;
    st.style.width = `min(100%, ${Math.round(260 * w / h)}px)`;
  },
  render(id) {
    const g = GEN[id];
    $(`#${id}-reg-on`).checked = g.regOn;
    const active = g.regOn && g.regions.some(r => r.prompt.trim());
    $(`#${id}-reg-state`).textContent = g.regOn ? `· aktiv · ${g.regions.filter(r => r.prompt.trim()).length} Figuren` : '';
    $(`#${id}-reg-body`).classList.toggle('hidden', !g.regOn);  // Vorlagen & Vorschau nur, wenn an
    $(`#${id}-reg`).classList.toggle('on', active);
    this.stage(id);
    const st = $(`#${id}-reg-stage`);
    st.classList.toggle('off', !g.regOn);
    st.innerHTML = g.regions.map((r, i) => `<div class="reg-box" data-i="${i}" style="left:${r.x * 100}%;top:${r.y * 100}%;width:${r.w * 100}%;height:${r.h * 100}%;--c:${this.COLORS[i]}">
        <b>${i + 1}</b><span>${esc(r.prompt.slice(0, 40))}</span><i class="rh"></i></div>`).join('');
    $(`#${id}-reg-list`).innerHTML = g.regions.map((r, i) => `<div class="reg-item">
        <span class="dot" style="background:${this.COLORS[i]}">${i + 1}</span>
        <div class="reg-main"><div class="reg-head"><b style="color:${this.COLORS[i]}">Person ${i + 1}</b><span class="reg-loras" data-i="${i}"></span>
          <button class="btn small" data-addl="${i}" title="LoRA nur für diese Person hinzufügen – Trigger und Aussehen landen in ihrem Feld">+ LoRA</button></div>
        <textarea rows="2" data-i="${i}" placeholder="1girl, frieren, long white hair, twintails, white capelet">${esc(r.prompt)}</textarea></div>
        <div class="col"><button class="btn small" data-ch="${i}" title="Figur aus der Charakter-Bibliothek einsetzen">👤</button>
        <button class="btn small" data-del="${i}" title="Bereich entfernen">✕</button></div></div>`).join('');
    $$(`#${id}-reg-list textarea`).forEach(t => t.oninput = () => {
      g.regions[+t.dataset.i].prompt = t.value;
      const lab = $(`#${id}-reg-stage .reg-box[data-i="${t.dataset.i}"] span`);
      if (lab) lab.textContent = t.value.slice(0, 40);
      $(`#${id}-reg`).classList.toggle('on', g.regOn && g.regions.some(r => r.prompt.trim()));
    });
    // 1girl ↔ 1boy im Bereich geändert → Personenzahl im Hauptprompt nachziehen
    $$(`#${id}-reg-list textarea`).forEach(t => t.onchange = () => { if (g.regOn) { this.fixCount(id); promptChanged(id); } });
    $$(`#${id}-reg-list [data-ch]`).forEach(b => b.onclick = () => CHARS.open({ id, region: +b.dataset.ch }));
    $$(`#${id}-reg-list [data-del]`).forEach(b => b.onclick = () => this.removeRegion(id, +b.dataset.del));
    $$(`#${id}-reg-list [data-addl]`).forEach(b => b.onclick = () => openLoraPicker(l => addLora(id, l, null, { region: +b.dataset.addl })));
    this.paintLoras(id);
    PromptUI.paintRegions(id);  // LoRA-Tags in den Bereichen farbig wie in den Prompt-Feldern
    $$('.reg-box', st).forEach(box => box.onpointerdown = e => this.drag(id, e, box));
    g.loras.forEach(l => { if (l.region != null && l.region >= g.regions.length) l.region = null; });
    // je Panel merken (t2i und i2i getrennt), sonst zeichnet das eine die LoRA-Chips des anderen nicht neu
    const ck = `${g.regOn}|${g.regions.length}`;
    if (this._chips[id] !== ck) { this._chips[id] = ck; renderLoraChips(id); }
  },
  /* Bereich k herausnehmen (ohne Neuzeichnen): seine Tags gehen zurück in den Hauptprompt (nichts geht verloren),
     LoRAs in diesem Bereich wirken wieder im ganzen Bild, die Nummern dahinter rücken auf. Gibt die Zahl der Tags zurück. */
  take(id, k) {
    const g = GEN[id], N = PromptUI.norm, r = g.regions[k];
    if (!r) return 0;
    const tags = PromptUI.split(r.prompt).filter(t => !/^1(girl|boy)$/.test(N(t)));
    g.regions.splice(k, 1);
    g.loras.forEach(l => {
      if (l.region === k) {
        l.region = null;
        if (l.regTags?.length) { const mine = new Set(l.regTags.map(N)); l.inserted = [...(l.inserted || []), ...tags.filter(t => mine.has(N(t)))]; }
        l.regTags = null;
      } else if (l.region != null && l.region > k) l.region--;
    });
    if (tags.length) PromptUI.addTags(id, tags, { triggers: g.loras.flatMap(l => l.trigger || []) });
    return tags.length;
  },
  removeRegion(id, k) {
    const g = GEN[id];
    if (!g.regions[k]) return;
    if (this.take(id, k)) toast(`Bereich ${k + 1} entfernt – seine Tags stehen wieder im Hauptprompt.`);
    if (!g.regions.length) g.regOn = false;
    if (g.regOn) this.fixCount(id);
    this._chips[id] = null;
    this.render(id);
    promptChanged(id);
  },
  /* Kurzname einer Person: Titel ihrer Charakter-LoRA (bis zur Klammer), sonst erstes Tag ohne Personenzahl. */
  label(id, k) {
    const g = GEN[id], l = g.loras.find(x => x.region === k && x.act?.kind === 'charakter') || g.loras.find(x => x.region === k);
    if (l) return (l.title || l.name).split(/\s*[([|]/)[0].slice(0, 24);
    return PromptUI.split(g.regions[k]?.prompt || '').find(t => !/^(\d\+?(girl|boy|other)s?|solo)$/i.test(t.trim())) || '';
  },
  /* LoRAs jeder Person in deren Kopfzeile (Bild + Name; Klick = Ganzes Bild). */
  paintLoras(id) {
    const g = GEN[id];
    $$(`#${id}-reg-list .reg-loras`).forEach(sp => {
      const k = +sp.dataset.i;
      sp.innerHTML = g.loras.map((l, i) => l.region === k ? `<span class="reg-lora" data-li="${i}" title="${esc(l.title || l.name)} – Klick: wieder fürs ganze Bild">
        ${LPREV.url(l) ? `<img src="${LPREV.url(l)}">` : ''}${esc((l.title || l.name).slice(0, 22))}</span>` : '').join('');
      $$('.reg-lora', sp).forEach(e => e.onclick = () => { const l = g.loras[+e.dataset.li]; if (l) this.moveLora(id, l, null); });
    });
  },
  /* Trigger + Aussehen einer LoRA (gewählte Variante), ohne Personenzahl. */
  loraTags(l) {
    const a = l.act || {}, N = PromptUI.norm, v = (a.variants || [])[l.variant];
    const t = [...(a.trigger || []), ...(v?.trigger || []), ...(a.core || []), ...(v?.tags || [])]
      .filter(x => !/^(\d\+?(girl|boy|other)s?|solo|solo focus|multiple (girls|boys))$/.test(N(x)));
    return [...new Map(t.map(x => [N(x), x])).values()];
  },
  /* „wirkt in“ an einer LoRA geändert: ihre Tags wandern mit – in den Bereich oder zurück in den Hauptprompt. */
  moveLora(id, l, k) {
    const g = GEN[id], N = PromptUI.norm;
    if (k != null && !g.regions[k]) k = null;
    const tags = l.regTags?.length ? l.regTags.filter(t => !/^1(girl|boy)$/.test(N(t))) : this.loraTags(l);
    const rm = new Set(tags.map(N));
    // alte Stelle aufräumen
    if (l.region != null && g.regions[l.region]) {
      const r = g.regions[l.region];
      const left = PromptUI.split(r.prompt).filter(t => !rm.has(N(t)));
      r.prompt = left.every(t => /^1(girl|boy)$/.test(N(t))) ? '' : left.join(', ');
    } else {
      PromptUI.removeTags(id, tags);
      if (l.inserted) l.inserted = l.inserted.filter(t => !rm.has(N(t)));
    }
    // neue Stelle
    if (k == null) {
      l.inserted = [...(l.inserted || []), ...PromptUI.addTags(id, tags, { triggers: l.trigger || [] })];
      l.regTags = null;
    } else {
      const r = g.regions[k], old = PromptUI.split(r.prompt);
      const own = old.find(t => /^1(girl|boy)$/.test(N(t)));
      const sex = own ? [own] : [this.sexOf(l) === 'boy' ? '1boy' : '1girl'];
      const seen = new Set(), out = [];
      [...sex, ...tags, ...old].forEach(t => { if (!seen.has(N(t))) { seen.add(N(t)); out.push(t); } });
      r.prompt = out.join(', ');
      l.regTags = own ? [...tags] : [...sex, ...tags];
    }
    l.region = k;
    l.keepGlobal = k == null;
    if (g.regOn) this.fixCount(id);
    this._chips[id] = null;
    this.render(id);
    promptChanged(id);
  },
  drag(id, e, box) {
    e.preventDefault();
    const st = $(`#${id}-reg-stage`), R = st.getBoundingClientRect();
    const r = GEN[id].regions[+box.dataset.i], resize = e.target.classList.contains('rh');
    const sx = e.clientX, sy = e.clientY, o = { ...r };
    const snap = v => Math.round(v * 40) / 40;
    box.setPointerCapture(e.pointerId);
    box.onpointermove = ev => {
      const dx = (ev.clientX - sx) / R.width, dy = (ev.clientY - sy) / R.height;
      if (resize) { r.w = Math.max(.1, Math.min(1 - r.x, snap(o.w + dx))); r.h = Math.max(.1, Math.min(1 - r.y, snap(o.h + dy))); }
      else { r.x = Math.max(0, Math.min(1 - r.w, snap(o.x + dx))); r.y = Math.max(0, Math.min(1 - r.h, snap(o.y + dy))); }
      Object.assign(box.style, { left: r.x * 100 + '%', top: r.y * 100 + '%', width: r.w * 100 + '%', height: r.h * 100 + '%' });
    };
    box.onpointerup = () => { box.onpointermove = null; };
  },
  collect(id, p) {
    const g = GEN[id];
    if (!g?.regions) return;
    p.ui.regions = { on: g.regOn, list: g.regions.map(r => ({ ...r })), base: num(id + '-reg-base') };
    const list = g.regions.filter(r => r.prompt.trim());
    if (g.regOn && list.length) {
      p.regions = list.map(({ x, y, w, h, prompt }) => ({ x, y, w, h, prompt: prompt.trim() }));
      p.region_base = num(id + '-reg-base');
      (p.loras || []).forEach((pl, k) => {
        const l = g.loras[k];
        const idx = l && l.region != null ? list.indexOf(g.regions[l.region]) : -1;
        if (idx >= 0) pl.region = idx;
      });
    }
  },
  restore(id, p) {
    const g = GEN[id];
    if (!g?.regions || !$(`#${id}-reg`)) return;
    const st = p.ui?.regions || (p.regions ? { on: true, list: p.regions, base: p.region_base } : { on: false, list: [] });
    g.regOn = !!st.on; g.regions = (st.list || []).map(r => ({ x: r.x, y: r.y, w: r.w, h: r.h, prompt: r.prompt || '' }));
    if (st.base != null) setNum(id + '-reg-base', st.base);
    this.render(id);
    if (g.regOn) $(`#${id}-reg`).open = true;
  },
};

TagAC.init();

/* ============================================================ Bild als IP-Adapter-Referenz
   Ausschnitt (Gesicht / Figur / ganzes Bild) eines generierten Bildes als Referenz übernehmen.
   Tipp: immer EIN gutes Vorbild verwenden – Panel für Panel weiterzureichen lässt die Figur „wandern“. */
const RefCrop = {
  TARGETS: { cm: 'Comic Studio', t2i: 'Prompt → Bild', i2i: 'Bild → Bild', pc: 'Foto + Charakter' },
  async open(url, target = 'cm') {
    let img;
    try { img = await loadImage(url); } catch { return toast('Bild konnte nicht geladen werden', 'err'); }
    const W = img.naturalWidth || img.width, H = img.naturalHeight || img.height;
    const presets = {
      face: () => { const s = Math.min(W, H) * 0.5; return { x: (W - s) / 2, y: H * 0.09, w: s, h: s }; },
      figure: () => { const w = Math.min(W, H * 0.62); return { x: (W - w) / 2, y: 0, w, h: H }; },
      full: () => ({ x: 0, y: 0, w: W, h: H }),
    };
    let r = presets.face(), kind = 'face';
    const opts = Object.entries(this.TARGETS).filter(([k]) => GEN[k] || k === 'cm')
      .map(([k, v]) => `<option value="${k}" ${k === target ? 'selected' : ''}>${v}</option>`).join('');
    const body = modal(`<h3>Als Referenzbild (IP-Adapter) verwenden</h3>
      <div class="hint">Rahmen verschieben oder an der Ecke ziehen. Für eine gleichbleibende Figur am besten <b>nur das Gesicht</b> mit „Plus Face“ (Stärke 0,3–0,45).
        Ein ganzes Panel überträgt auch Hintergrund und Pose – alle Bilder sähen dann ähnlich aus. Immer dasselbe gute Vorbild verwenden, nicht Panel für Panel weiterreichen.</div><br>
      <div class="row wrap">
        <button class="btn small" data-p="face">🙂 Gesicht</button><button class="btn small" data-p="figure">🧍 Figur</button><button class="btn small" data-p="full">▭ Ganzes Bild</button>
        <span style="flex:1"></span>
        <label>Ziel <select id="rc-target">${opts}</select></label>
        <label class="chk"><input type="checkbox" id="rc-face" checked> Variante „Plus Face“ einstellen</label>
      </div>
      <div class="rc-stage" id="rc-stage"><img src="${url}" draggable="false"><div class="rc-box" id="rc-box"><i class="rc-h"></i></div></div>
      <div class="row"><button class="btn primary" id="rc-ok">Als Referenz übernehmen</button><span class="hint" id="rc-info"></span></div>`);
    const stage = $('#rc-stage', body), box = $('#rc-box', body), im = $('img', stage);
    const scale = () => im.clientWidth / W;
    const clamp = () => {
      r.w = Math.max(48, Math.min(W, r.w)); r.h = Math.max(48, Math.min(H, r.h));
      r.x = Math.max(0, Math.min(W - r.w, r.x)); r.y = Math.max(0, Math.min(H - r.h, r.y));
    };
    const draw = () => {
      clamp(); const s = scale();
      Object.assign(box.style, { left: r.x * s + 'px', top: r.y * s + 'px', width: r.w * s + 'px', height: r.h * s + 'px' });
      $('#rc-info', body).textContent = `${Math.round(r.w)}×${Math.round(r.h)} px`;
    };
    im.complete ? draw() : im.onload = draw;
    $$('[data-p]', body).forEach(b => b.onclick = () => {
      kind = b.dataset.p; r = presets[kind](); $('#rc-face', body).checked = kind === 'face'; draw();
    });
    box.onpointerdown = e => {
      e.preventDefault(); box.setPointerCapture(e.pointerId);
      const resize = e.target.classList.contains('rc-h'), s = scale(), start = { ...r, px: e.clientX, py: e.clientY };
      box.onpointermove = m => {
        const dx = (m.clientX - start.px) / s, dy = (m.clientY - start.py) / s;
        if (resize) { r.w = start.w + dx; r.h = start.h + dy; } else { r.x = start.x + dx; r.y = start.y + dy; }
        draw();
      };
      box.onpointerup = () => { box.onpointermove = null; };
    };
    $('#rc-ok', body).onclick = async () => {
      const t = $('#rc-target', body).value;
      const c = document.createElement('canvas');
      const s = Math.min(1, 768 / Math.max(r.w, r.h));
      c.width = Math.round(r.w * s); c.height = Math.round(r.h * s);
      c.getContext('2d').drawImage(img, r.x, r.y, r.w, r.h, 0, 0, c.width, c.height);
      const data = c.toDataURL('image/jpeg', 0.92);
      if (t === 'cm' && window.Comic) Comic.ensureInit?.();
      const g = GEN[t];
      if (!g) return toast('Ziel nicht verfügbar', 'err');
      g.ip.push(data);
      while (g.ip.length > 4) g.ip.shift();  // gleiche Array-Referenz behalten (Comic-Projekt)
      if ($('#rc-face', body).checked) {
        const v = $('#' + t + '-ip-variant');
        if (v) { v.value = 'plus-face'; v.dispatchEvent(new Event('change', { bubbles: true })); }
      }
      closeModal();
      if ($('#' + t + '-ip-list')) renderIP(t);
      toast(`Referenzbild in ${this.TARGETS[t]} übernommen (${g.ip.length}/4)`, 'ok');
      if (t === 'cm' && window.Comic) Comic.saveState?.();
    };
  },
};

/* ============================================================ Deutsch -> Tags
   Deutsch schreiben, als Danbooru-Tags einfügen. Wörterbuch + Übersetzungsmodell laufen offline. */
const DEU = {
  cache: new Map(),
  open(id, { shared = null } = {}) {
    const body = modal(`<h3>🇩🇪 Deutsch → Tags</h3>
      <div class="hint">Beschreibe auf Deutsch, was du sehen willst – als Stichworte oder Sätze. Figurennamen und LoRA-Trigger bleiben unverändert.
        Beim ersten Mal wird das Übersetzungsmodell geladen (~300 MB, danach offline und in unter einer Sekunde).</div><br>
      <textarea id="de-in" rows="4" data-noac placeholder="z. B. Frieren sitzt lächelnd auf einem Baumstamm im Wald, Winterjacke, Schal, Sonnenuntergang"></textarea>
      <div class="row"><button class="btn primary" id="de-go">Übersetzen <span style="opacity:.6;font-weight:400">· Strg+Enter</span></button>
        <span class="hint" id="de-msg"></span></div>
      <div id="de-out"></div>`);
    const inp = $('#de-in', body);
    inp.value = this.last || '';
    inp.focus();
    const go = () => this.run(id, inp.value, { shared });
    $('#de-go', body).onclick = go;
    inp.onkeydown = e => { if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); go(); } };
  },
  async run(id, text, { shared }) {
    if (!text.trim()) return;
    this.last = text;
    const msg = $('#de-msg'), btn = $('#de-go');
    btn.disabled = true; msg.textContent = 'Übersetze …';
    const slow = setTimeout(() => { msg.textContent = 'Lade Übersetzungsmodell … (nur beim ersten Mal)'; }, 1500);
    let r;
    try { r = await post('/api/translate', { text }); }
    catch (e) { clearTimeout(slow); btn.disabled = false; msg.textContent = ''; return toast(e.message, 'err'); }
    clearTimeout(slow); btn.disabled = false; msg.textContent = '';
    Object.entries(r.german || {}).forEach(([t, d]) => this.cache.set(t, d));
    const label = t => PromptUI.CATS.find(c => c.k === PromptUI.classify(t))?.label || '';
    $('#de-out').innerHTML = `<div class="de-items">${r.items.map((it, k) => `<div class="de-it">
        <div class="src">${esc(it.src)} <span class="hint">· ${esc(it.how)}</span></div>
        <div class="tg">${it.tags.map(t => {
          const phr = (it.phrases || []).includes(t);
          return `<label class="de-tag ${phr ? 'phr' : ''}" title="${phr ? 'Kurze Beschreibung statt Danbooru-Tag – SDXL versteht solche Phrasen meist' : esc(label(t))}"><input type="checkbox" checked data-t="${esc(t)}">
          ${esc(t)}${r.german?.[t] ? `<i>${esc(r.german[t])}</i>` : ''}${phr ? '<i>Phrase</i>' : ''}</label>`;
        }).join('') || '<span class="hint">kein Tag erkannt</span>'}
          ${(it.unmatched || []).map(u => `<label class="de-tag miss" title="Kein passender Danbooru-Tag – als freier Text übernehmen?"><input type="checkbox" data-t="${esc(u)}"> ${esc(u)}</label>`).join('')}</div>
        ${it.en ? `<div class="hint">Übersetzung: ${esc(it.en)}</div>` : ''}</div>`).join('')}</div>
      ${shared ? `<label class="chk"><input type="checkbox" id="de-shared" checked> Figur, Aussehen & Kleidung in die gemeinsamen Charakter-Felder</label>` : ''}
      <div class="row"><button class="btn primary" id="de-ok">Einfügen</button><span class="hint">Grau = nicht erkannt, nur auf Wunsch als Text.</span></div>`;
    $('#de-ok').onclick = () => {
      const tags = $$('#de-out [data-t]').filter(c => c.checked).map(c => c.dataset.t);
      let added = [];
      if (shared && $('#de-shared')?.checked) {
        const own = tags.filter(t => !['charakter', 'aussehen', 'kleidung'].includes(PromptUI.classify(t)));
        added = PromptUI.addTags(id, own).concat(PromptUI.addTags(shared, tags.filter(t => !own.includes(t))));
        $$(`#${shared}-pgrid textarea`).forEach(ta => ta.dispatchEvent(new Event('input', { bubbles: true })));
      } else added = PromptUI.addTags(id, tags);
      $$(`#${id}-pgrid textarea, #${id}-prompt`).forEach(ta => ta.dispatchEvent(new Event('input', { bubbles: true })));
      TagAC.close();
      closeModal();
      toast(added.length ? `${added.length} Tags eingefügt` : 'Alle Tags waren schon vorhanden', 'ok');
      this.last = '';
    };
  },

  /* „🇩🇪 Deutsch anzeigen“: unter JEDEM Prompt-Feld dauerhaft die deutsche Bedeutung der Tags (Maus drauf = englischer Tag).
     Erst das Wörterbuch (sofort), dann Unbekanntes per Übersetzungsmodell (offline, wird gemerkt). */
  view: false,  // „🇩🇪 Deutsch“-Ansicht (Übersetzung unter jedem Feld) entfernt – stattdessen Maus auf einen Tag
  mtTried: new Set(),
  viewFields() {
    return $$('.pgrid textarea[data-k], textarea[id$="-prompt"], textarea[id$="-negative"]')
      .filter(ta => ta.offsetParent && !TagTools.off(ta));
  },
  setView(on) {
    this.view = on;
    localStorage.setItem('wai-de-view', on ? '1' : '0');
    $$('[data-deview]').forEach(b => b.classList.toggle('on', on));
    $$('.de-hint').forEach(e => e.remove());
    if (on) this.paintAll(true);
    else { $$('.de-line').forEach(e => e.remove()); $$('textarea').forEach(ta => { delete ta._deVal; }); }
  },
  lineOf(ta) {
    const host = ta.closest('.hlwrap') || ta;
    let el = host.nextElementSibling?.classList?.contains('de-line') ? host.nextElementSibling : null;
    if (!el) { el = document.createElement('div'); el.className = 'de-line'; host.after(el); }
    return el;
  },
  render(ta) {
    const tags = PromptUI.split(ta.value);
    ta._deVal = ta.value;
    if (!tags.length) { const h = ta.closest('.hlwrap') || ta; if (h.nextElementSibling?.classList?.contains('de-line')) h.nextElementSibling.remove(); return; }
    this.lineOf(ta).innerHTML = tags.map(t => {
      const de = this.cache.get(t);
      return de ? `<span class="de-t" title="${esc(t)}">${esc(de)}</span>` : `<span class="de-t miss" title="keine Übersetzung – Name, LoRA-Trigger o. Ä.">${esc(t)}</span>`;
    }).join('<span class="de-sep"> · </span>');
  },
  async paintAll(force = false) {
    if (!this.view || this._painting) return;
    const fields = this.viewFields().filter(ta => force || ta._deVal !== ta.value);
    if (!fields.length) return;
    this._painting = true;
    try {
      const all = [...new Set(fields.flatMap(ta => PromptUI.split(ta.value)))];
      const need = all.filter(t => !this.cache.has(t));
      if (need.length) {
        try { const r = await post('/api/translate/german', { tags: need }); need.forEach(t => this.cache.set(t, r[t] || null)); } catch { /* ohne Server: Tags bleiben englisch */ }
      }
      fields.forEach(ta => ta.isConnected && this.render(ta));
      // Unbekanntes einmal mit dem Übersetzungsmodell versuchen (dauert beim ersten Mal ein paar Sekunden)
      const miss = all.filter(t => !this.cache.get(t) && !this.mtTried.has(t));
      if (miss.length) {
        miss.forEach(t => this.mtTried.add(t));
        try {
          const r = await post('/api/translate/german', { tags: miss, mt: true });
          let any = false;
          miss.forEach(t => { if (r[t]) { this.cache.set(t, r[t]); any = true; } });
          if (any) fields.forEach(ta => ta.isConnected && this.render(ta));
        } catch { /* Modell nicht verfügbar */ }
      }
    } finally { this._painting = false; }
  },

  /* Unter dem aktiven Feld die deutsche Bedeutung seiner Tags zeigen */
  timer: null,
  hint(ta) {
    if (this.view) return;  // „Deutsch anzeigen“ zeigt es ohnehin unter jedem Feld
    clearTimeout(this.timer);
    this.timer = setTimeout(async () => {
      const tags = PromptUI.split(ta.value);
      const need = tags.filter(t => !this.cache.has(t));
      if (need.length) {
        try { const r = await post('/api/translate/german', { tags: need }); need.forEach(t => this.cache.set(t, r[t] || null)); } catch { return; }
      }
      // inzwischen anderes Feld aktiv → Ergebnis wäre veraltet (das neue Feld bekommt seinen eigenen Hinweis)
      if (document.activeElement !== ta || !ta.isConnected) return;
      const grid = ta.closest('.pgrid') || ta;
      let el = grid.nextElementSibling?.classList?.contains('de-hint') ? grid.nextElementSibling : null;
      if (!el) { el = document.createElement('div'); el.className = 'de-hint'; grid.after(el); }
      const parts = tags.map(t => this.cache.get(t)).filter(Boolean);
      el.textContent = parts.length ? '🇩🇪 ' + parts.join(' · ') : '';
      el.dataset.for = ta.id;
    }, 250);
  },
  /* Maus über einem Tag in einem Prompt-Feld: nach 0,3 s seine deutsche Bedeutung als kleines Fenster */
  tipFor(t) {
    return t?.tagName === 'TEXTAREA' && (t.dataset.k || /-(prompt|negative)$/.test(t.id || '') || t.closest('.reg-list')) && !TagTools.off(t) ? t : null;
  },
  /* Welcher Tag liegt unter dem Mauszeiger? Ein Textfeld verrät das nicht – deshalb kurz eine unsichtbare Kopie
     mit gleicher Schrift und gleichem Umbruch darüberlegen und dort die Textstelle unter dem Zeiger bestimmen. */
  tagAt(ta, x, y) {
    if (!ta.value.trim() || !document.caretRangeFromPoint) return null;
    const cs = getComputedStyle(ta), R = ta.getBoundingClientRect();
    const m = document.createElement('div');
    for (const k of ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'lineHeight', 'letterSpacing', 'wordSpacing', 'textTransform', 'textIndent', 'tabSize',
      'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'borderTopWidth', 'borderLeftWidth', 'borderRightWidth', 'borderBottomWidth', 'wordBreak', 'overflowWrap']) m.style[k] = cs[k];
    Object.assign(m.style, { position: 'fixed', left: R.left + 'px', top: R.top + 'px', boxSizing: 'border-box', borderStyle: 'solid', borderColor: 'transparent',
      width: ta.clientWidth + parseFloat(cs.borderLeftWidth) + parseFloat(cs.borderRightWidth) + 'px', height: R.height + 'px',
      overflow: 'hidden', whiteSpace: 'pre-wrap', opacity: '0', zIndex: '2147483647', margin: '0' });
    m.textContent = ta.value + '\n';
    document.body.append(m);
    m.scrollTop = ta.scrollTop;
    let idx = -1;
    try {
      const cr = document.caretRangeFromPoint(x, y), node = m.firstChild;
      if (cr && cr.startContainer === node) {
        // nur wenn der Zeiger wirklich auf einem Zeichen liegt (nicht im Leerraum hinter dem Zeilenende)
        const hit = o => { if (o < 0 || o >= ta.value.length) return false;
          const r = document.createRange(); r.setStart(node, o); r.setEnd(node, o + 1);
          return [...r.getClientRects()].some(b => x >= b.left - 1 && x <= b.right + 1 && y >= b.top - 1 && y <= b.bottom + 1); };
        const o = cr.startOffset;
        idx = hit(o) ? o : hit(o - 1) ? o - 1 : -1;
      }
    } finally { m.remove(); }
    if (idx < 0) return null;
    const sp = PromptUI.spans(ta.value).find(s => idx >= s.start && idx < s.end);
    if (!sp) return null;
    // Rechteck des Tags (für die Position des Fensters): erste Zeile, in der er steht
    return { text: sp.text, start: sp.start, end: sp.end };
  },
  async showTip(ta, sp, x, y) {
    const t = sp.text;
    if (!this.cache.has(t)) {
      try { const r = await post('/api/translate/german', { tags: [t] }); this.cache.set(t, r[t] || null); } catch { return; }
    }
    if (this._tipKey !== ta._tipKey) return;
    if (!this.cache.get(t) && !this.mtTried.has(t)) {
      this.drawTip(t, null, x, y, true);
      this.mtTried.add(t);
      try { const r = await post('/api/translate/german', { tags: [t], mt: true }); if (r[t]) this.cache.set(t, r[t]); } catch { /* Modell nicht verfügbar */ }
      if (this._tipKey !== ta._tipKey) return;
    }
    this.drawTip(t, this.cache.get(t), x, y);
  },
  drawTip(tag, de, x, y, busy = false) {
    let el = $('#de-tip');
    if (!el) { el = document.createElement('div'); el.id = 'de-tip'; document.body.append(el); }
    el.innerHTML = busy ? `<span class="miss">übersetze „${esc(tag)}“ …</span>`
      : de ? `<b>🇩🇪</b> ${esc(de)}` : `<span class="miss">${esc(tag)} – keine Übersetzung (Name, LoRA-Trigger o. Ä.)</span>`;
    el.hidden = false;
    const w = el.offsetWidth, h = el.offsetHeight;
    el.style.left = Math.max(8, Math.min(x - 12, innerWidth - w - 8)) + 'px';
    el.style.top = (y + 22 + h < innerHeight ? y + 22 : Math.max(4, y - 14 - h)) + 'px';
  },
  hideTip() {
    clearTimeout(this._tipT); this._tipKey = null;
    const el = $('#de-tip'); if (el) el.hidden = true;
  },
  init() {
    // Zeiger bewegt: liegt er auf einem anderen Tag als eben, nach 0,3 s Ruhe dessen Übersetzung zeigen
    let raf = 0, last = null;
    document.addEventListener('mousemove', e => {
      last = e;
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        const ev = last, ta = this.tipFor(ev.target);
        const sp = ta ? this.tagAt(ta, ev.clientX, ev.clientY) : null;
        const key = sp ? `${sp.start}:${sp.text}` : null;
        if (!sp) { if (this._tipKey) this.hideTip(); return; }
        if (key === this._tipKey) return;
        this.hideTip();
        this._tipKey = ta._tipKey = key;
        this._tipT = setTimeout(() => this.showTip(ta, sp, ev.clientX, ev.clientY), 300);
      });
    });
    document.documentElement.addEventListener('mouseleave', () => this.hideTip());
    ['input', 'keydown', 'mousedown'].forEach(ev => document.addEventListener(ev, () => this._tipKey && this.hideTip(), true));  // beim Tippen/Klicken nicht im Weg
    document.addEventListener('scroll', () => this._tipKey && this.hideTip(), true);
    const ok = t => t.tagName === 'TEXTAREA' && (t.dataset.k || t.id?.endsWith('-prompt')) && !TagTools.off(t);  // nicht im Video-Prompt
    document.addEventListener('focusin', e => ok(e.target) && this.hint(e.target));
    document.addEventListener('input', e => ok(e.target) && document.activeElement === e.target && this.hint(e.target));
    document.addEventListener('click', e => {
      const b = e.target.closest('[data-de]');
      if (b) this.open(b.dataset.de, { shared: b.dataset.shared || null });
      if (e.target.closest('[data-deview]')) this.setView(!this.view);
    });
    // Felder ändern sich auch ohne Tippen (Einstellungen übernehmen, Sortieren, Import, anderer Bereich …) → regelmäßig abgleichen
    let dt;
    document.addEventListener('input', e => { if (this.view && e.target.tagName === 'TEXTAREA') { clearTimeout(dt); dt = setTimeout(() => this.paintAll(), 300); } });
    setInterval(() => this.view && !document.hidden && this.paintAll(), 1000);
    if (this.view) setTimeout(() => this.paintAll(true), 800);
  },
};
DEU.init();
