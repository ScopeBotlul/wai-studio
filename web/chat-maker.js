/* Eigene Figuren für den Chat: ein Satz genügt, das Modell füllt das Formular, danach lässt sich alles ändern. Nur am PC. */
const MAKER = {
  TRAITS: {  // Grenzen wie in assets/alltag.json („wenn“)
    humor: ['Humor', [[0, 'nimmt Witze, wie sie kommen'], [60, 'legt bei Witzen einen drauf'], [75, 'dazu kommt schwarzer Humor']]], durchsetzung: ['Durchsetzung', [[0, 'tut Gefallen auch einfach so'], [75, 'verhandelt um jeden Gefallen']]],
    fehler: ['Mist bauen', [[0, 'macht selten etwas falsch'], [40, 'baut Mist und macht ihn mit Aufschlag wieder gut']]], strategie: ['Bluffen', [[0, 'sagt, was Sache ist'], [70, 'blufft eiskalt und verrät nichts']]],
    stolz: ['Stolz', [[0, 'sagt ruhig, wenn etwas verletzt'], [60, 'wird kühl und bleibt erst mal sauer']]], eifersucht: ['Eifersucht', [[0, 'gönnt dir andere Leute'], [60, 'wird spitz und streitet es ab']]],
  },
  SEX: [['w', 'Frau'], ['m', 'Mann'], ['d', 'divers']], STAGE: [['fremd', 'gerade erst kennengelernt'], ['bekannt', 'seit ein paar Wochen'], ['vertraut', 'gut befreundet']],
  DAY: [['tags', 'arbeitet tagsüber'], ['nachts', 'arbeitet nachts'], ['frei', 'teilt sich die Zeit frei ein']],
  VOICE: [['locker', 'locker: klein, halbe Sätze'], ['ordentlich', 'ordentlich: Großschreibung und Punkt'], ['sprunghaft', 'sprunghaft: schnell, viele Gedanken'], ['wortkarg', 'wortkarg: so wenig wie möglich']],
  TOPICS: ['Arbeit', 'Wohnung', 'Familie', 'Freunde', 'Freizeit', 'Liebe', 'Essen', 'Macke'], SECRETS: ['Traum', 'Angst', 'Früher'],

  // -------------------------------------------- Aussehen
  /* Zwei Knöpfe für den Bildstil. Klicken übernimmt set() */
  styles: now => `<div class="mk-styles">${[['anime', '🎨 Anime', 'gezeichnet, wie die Bilder von WAI'], ['foto', '📷 Realistisch', 'wie ein echtes Foto']].map(([k, t, s]) => `<button type="button" class="${k === now ? 'active' : ''}" data-stil="${k}"><b>${t}</b><small>${s}</small></button>`).join('')}</div>`,
  /* Auswahl aus shape.py: Farben als Punkte, der Rest als Listen. look: { stil, bau } */
  look(box, look, sex, touched) {
    const L = this.LOOKS, b = look.bau, fits = g => g.sex.includes(sex) && (!g.drawn || look.stil === 'anime');
    const dots = g => `<div class="mk-dots"><span>${g.name} <small>${esc(g.options.find(o => o[0] === b[g.id])?.[1] || 'egal')}</small></span><div><button type="button" class="mk-any ${b[g.id] ? '' : 'active'}" data-g="${g.id}" data-o="" title="egal"></button>${g.options.map(([o, t, c]) => `<button type="button" class="${b[g.id] === o ? 'active' : ''}" style="background:${c}" data-g="${g.id}" data-o="${o}" title="${t}" aria-label="${g.name}: ${t}"></button>`).join('')}</div></div>`;
    const list = g => `<label>${g.name}<select data-g="${g.id}"><option value="">egal</option>${g.options.map(([o, t]) => `<option value="${o}" ${b[g.id] === o ? 'selected' : ''}>${t}</option>`).join('')}</select></label>`;
    const all = L.groups.filter(fits), color = g => g.options.some(o => o[2]);
    box.innerHTML = `${this.styles(look.stil)}${all.filter(color).map(dots).join('')}<div class="mk-two">${all.filter(g => !color(g)).map(list).join('')}</div>
      <div class="mk-extras">${L.extras.map(([k, t]) => `<button type="button" class="${b.extras?.includes(k) ? 'on' : ''}" data-e="${k}">${t}</button>`).join('')}</div>
      <div class="mk-acts"><button type="button" class="btn tiny" data-dice>🎲 Zufällig</button><button type="button" class="btn tiny" data-none>Alles auf egal</button></div>`;
    const again = () => { touched(); this.look(box, look, sex, touched); }, put = (g, o) => { if (o) b[g] = o; else delete b[g]; again(); };
    $$('[data-stil]', box).forEach(x => x.onclick = () => { look.stil = x.dataset.stil; again(); });
    $$('button[data-g]', box).forEach(x => x.onclick = () => put(x.dataset.g, x.dataset.o));
    $$('select[data-g]', box).forEach(x => x.onchange = () => { put(x.dataset.g, x.value); $(`select[data-g=${x.dataset.g}]`, box)?.focus(); });
    $$('[data-e]', box).forEach(x => x.onclick = () => { const s = new Set(b.extras || []); if (!s.delete(x.dataset.e)) s.add(x.dataset.e); if (s.size) b.extras = [...s]; else delete b.extras; again(); });
    $('[data-none]', box).onclick = () => { look.bau = {}; again(); };
    $('[data-dice]', box).onclick = () => {
      const any = l => l[Math.floor(Math.random() * l.length)], real = look.stil === 'foto', odd = { haarfarbe: ['blau', 'türkis', 'grün', 'lila', 'rosa', 'silber', 'weiß'], augen: ['rot', 'lila', 'gold', 'rosa'], haarlaenge: ['glatze'] };
      look.bau = Object.fromEntries(all.filter(g => !['ohren', 'kleidung'].includes(g.id) || !real && Math.random() < 0.4).map(g => [g.id, any(g.options.filter(o => !real || !odd[g.id]?.includes(o[0])))[0]]));
      const some = L.extras.filter(() => Math.random() < 0.12).map(x => x[0]); if (some.length) look.bau.extras = some;
      again();
    };
  },

  // -------------------------------------------- Einstieg in den Auswahl-Fenstern
  plus: () => '<button class="st-fig mk-plus" data-mk="new"><span class="ch-av">＋</span><span><b>Eigene Figur</b><small>Ein Satz genügt, den Rest erfindet WAI Studio</small></span></button>',
  pen: f => f.own ? `<span class="mk-pen" role="button" tabindex="0" data-mk="${esc(f.id)}" title="${esc(f.name)} bearbeiten">✎</span>` : '',
  bind(el, kind) {
    $$('[data-mk]', el).forEach(b => {
      const go = async e => {
        e.preventDefault(); e.stopPropagation();
        if (modalDirty() && !await ask('Änderungen verwerfen?', { ok: 'Verwerfen', danger: true })) return;  // zum Beispiel eine schon geschriebene Szene
        if (b.dataset.mk === 'new') this.open(kind); else this.edit(kind, b.dataset.mk);
      };
      b.onclick = go; if (b.tagName === 'SPAN') b.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') go(e); };
    });
  },
  open(kind, idea = '') {
    const life = kind === 'alltag', el = modal(`<h2>Eigene Figur</h2>
      <p class="hint">${life ? 'Sie lebt im Alltag wie Mara: mit Beruf, Tagesablauf und eigener Meinung, und ihr schreibt am Handy.' : 'Sie spielt in Geschichten mit, in jeder Zeit und jeder Welt.'}</p>
      <div data-guard><label>Beschreib sie in einem Satz <span class="hint">(oder lass es leer und dich überraschen)</span><textarea id="mk-idea" rows="3" maxlength="600" data-noac placeholder="${life ? 'Zum Beispiel: ein ruhiger Nachtportier Mitte 40, der heimlich Gedichte schreibt und schlechte Laune hat, bis der Kaffee wirkt' : 'Zum Beispiel: eine Drachenjägerin im Ruhestand, die eigentlich nur ihr Gasthaus führen will'}"></textarea></label></div>
      <b>So sehen ihre Bilder aus</b><div id="mk-stil"></div>
      <p class="hint">Haare, Augen, Körperbau und alles andere stellst du im nächsten Schritt ein. Nur erfundene, erwachsene Figuren. Sexuelle Inhalte gibt es nicht.</p>
      <div class="mk-acts"><button class="btn primary" id="mk-go">✨ Entwerfen</button><button class="btn" id="mk-self">Selbst ausfüllen</button><button class="btn" id="mk-file">Aus Datei …</button><input type="file" accept=".json" class="hidden" id="mk-in"></div>`);
    const t = $('#mk-idea', el); t.value = idea; t.focus();
    let stil = this.stil?.[kind] || (life ? 'foto' : 'anime');
    const pick = () => { $('#mk-stil', el).innerHTML = this.styles(stil); $$('[data-stil]', el).forEach(b => b.onclick = () => { stil = b.dataset.stil; this.stil = { ...this.stil, [kind]: stil }; pick(); }); }; pick();
    $('#mk-go', el).onclick = () => this.draft(kind, t.value.trim(), stil);
    $('#mk-self', el).onclick = () => this.form(kind, { name: '', alter: '', geschlecht: 'w', stil, bau: {}, merkmale: {}, wissen: [], geheimnisse: [], beispiele: {}, redselig: 50 });
    $('#mk-file', el).onclick = () => $('#mk-in', el).click();
    $('#mk-in', el).onchange = async e => {
      const f = e.target.files[0]; e.target.value = ''; if (!f) return;
      let d; try { d = f.size < 200000 ? JSON.parse(await f.text()) : null; } catch { d = null; }
      if (!d || d.wai_figur !== 1 || !d.form || typeof d.form !== 'object') return toast('Das ist keine Figur aus WAI Studio.', 'err');
      if (d.form.art !== kind) return toast(d.form.art === 'alltag' ? 'Diese Figur lebt im Alltag. Öffne sie über „Alltag → Neu“.' : 'Diese Figur ist fürs Rollenspiel. Öffne sie über „Rollenspiel → Neu“.', 'err');
      try { d = await post(`/api/chat/figures/${kind}/file`, { form: d.form }); } catch (x) { return toast(x.message, 'err'); }
      this.form(kind, d.form, null, { fresh: true });
    };
  },
  async draft(kind, idea, style) {
    let r; try { r = await post(`/api/chat/figures/${kind}/draft`, { idea, style }); } catch (e) { return toast(e.message, 'err'); }
    const d = await this.wait(r.id, 'Die Figur entsteht'); if (!d) { if (idea && !modalOpen()) this.open(kind, idea); return; }  // Der Satz bleibt
    if (d.error) { toast(d.error, 'err'); return this.open(kind, idea); }
    this.form(kind, d.form, null, { fresh: true, idea });
  },
  /* Wartet im Fenster auf den Auftrag. null: Der Nutzer hat das Fenster geschlossen, dann wird abgebrochen (außer die Figur ist gerade noch gespeichert worden) */
  async wait(id, title) {
    const el = modal(`<h2>${esc(title)}</h2><div class="mk-wait"><span class="ch-dots"><i></i><i></i><i></i></span><span id="mk-step"></span></div><button class="btn" id="mk-stop">Abbrechen</button>`), gen = MODAL_GEN;
    $('#mk-stop', el).onclick = closeModal;
    for (let lost = 0; ;) {
      let d; try { d = await api(`/api/chat/figures/work/${id}`); lost = 0; } catch (e) { if (++lost > 5) d = { state: 'fehler', error: e.message }; }
      if (gen !== MODAL_GEN) { api(`/api/chat/figures/work/${id}`, { method: 'DELETE' }).catch(() => {}); return d?.id ? d : null; }
      if (d && d.state !== 'läuft') return d;
      if (d) $('#mk-step', el).textContent = d.step;
      for (let i = 0; i < 5 && gen === MODAL_GEN; i++) await sleep(100);
    }
  },
  async edit(kind, ref) {
    let d; try { d = await api(`/api/chat/figures/${kind}/${ref}`); } catch (e) { return toast(e.message, 'err'); }
    this.form(kind, d.form, d.id);
  },

  // -------------------------------------------- Formular
  text: (k, t, v, most, rows = 1, more = '') => `<label>${t}${rows > 1 ? `<textarea data-k="${k}" rows="${rows}" maxlength="${most}" data-noac spellcheck="true" lang="de" ${more}>${esc(v ?? '')}</textarea>` : `<input data-k="${k}" maxlength="${most}" data-noac autocomplete="off" value="${esc(v ?? '')}" ${more}>`}</label>`,
  pick: (k, t, v, list) => `<label>${t}<select data-k="${k}">${list.map(([a, b]) => `<option value="${a}" ${a === v ? 'selected' : ''}>${b}</option>`).join('')}</select></label>`,
  line(list, x) {
    return list === 'ex' ? `<div class="mk-line mk-ex" data-l="${x.stage}"><input maxlength="200" data-noac value="${esc(x.er)}" placeholder="Du schreibst …"><textarea rows="${Math.max(1, String(x.du).split('\n').length)}" maxlength="400" data-noac spellcheck="false" placeholder="… und die Antwort. Neue Zeile = neue Nachricht">${esc(x.du)}</textarea><button class="btn tiny" data-x title="Weg damit">✕</button></div>`
      : `<div class="mk-line" data-l="${list}"><input maxlength="40" data-noac value="${esc(x.thema)}" placeholder="Thema"><textarea rows="2" maxlength="300" data-noac spellcheck="true" lang="de" placeholder="Du …">${esc(x.text)}</textarea><button class="btn tiny" data-x title="Weg damit">✕</button></div>`;
  },
  async form(kind, f, id = null, { fresh = false, idea = '' } = {}) {
    try { this.LOOKS ??= await api('/api/chat/figures/looks'); } catch (e) { return toast(e.message, 'err'); }
    const look = { stil: f.stil || (kind === 'alltag' ? 'foto' : 'anime'), bau: { ...f.bau } }, before = JSON.stringify([look, f.aussehen || '']);
    const life = kind === 'alltag', T = this.text, m = f.merkmale || {}, rows = v => Array.isArray(v) ? v : [], ex = f.beispiele || {}, num = (v, d) => Number.isFinite(+v) && v !== '' && v != null ? Math.max(0, Math.min(100, Math.round(+v))) : d;
    const samples = s => rows(ex[s]).map(x => this.line('ex', { stage: s, er: x?.er ?? '', du: x?.du ?? '' })).join('');
    const facts = (l, topics) => (rows(f[l]).length ? rows(f[l]) : topics.map(thema => ({ thema, text: '' }))).map(x => this.line(l, { thema: x?.thema ?? '', text: x?.text ?? '' })).join('');
    const el = modal(`<h2>${id ? esc(f.name) : fresh ? 'Dein Entwurf' : 'Eigene Figur'}</h2>${fresh ? '<p class="hint">Ändere, was dir nicht gefällt. Gespeichert wird erst mit dem Knopf unten.</p>' : ''}
      <div class="mk-form" data-guard><input class="hidden" id="mk-new">
      <div class="mk-two">${T('name', 'Name', f.name, 30)}${T('alter', 'Alter', f.alter, 3, 1, 'inputmode="numeric"')}${this.pick('geschlecht', 'Geschlecht', f.geschlecht, this.SEX)}${life ? T('beruf', 'Beruf', f.beruf, 60) + T('wohnort', 'Wohnort', f.wohnort, 40) : T('genre', 'Genre', f.genre, 24)}</div>
      <details class="mk-look" open><summary>Aussehen</summary><div id="mk-look"></div>${T('aussehen', 'Weitere Einzelheiten <span class="hint">(englische Stichworte, wenn oben etwas fehlt)</span>', f.aussehen, 400, 2)}
        <p class="hint">Danach richten sich Profilbild und Fotos. Die Figur ist auf Bildern immer erwachsen und angezogen.</p></details>
      ${T('kurz', 'In wenigen Worten <span class="hint">(steht unter dem Namen)</span>', f.kurz, life ? 60 : 80)}
      ${T('karte', `Wer ist das? <span class="hint">${life ? '(an die Figur gerichtet: „Du bist …“)' : '(Aussehen, Eigenheiten, Widersprüche)'}</span>`, f.karte, 1400, 7)}
      ${life ? T('kennen', 'Woher kennt ihr euch? <span class="hint">(„Ihr habt euch …“)</span>', f.kennen, 400, 2) + (id ? '' : this.pick('stufe', 'Wie gut?', f.stufe, this.STAGE))
        : T('redet', 'So redet die Figur', f.redet, 400, 2) + T('will', 'Was sie will und was sie verschweigt', f.will, 500, 3) + T('szene', 'Ihre Szene <span class="hint">(wo beginnt es, und was ist gerade los?)</span>', f.szene, 1500, 4) + T('anfang', 'Der erste Beitrag <span class="hint">(leer: wird jedes Mal neu geschrieben)</span>', f.anfang, 1500, 5)}
      ${life ? `<details><summary>Charakter</summary>${Object.entries(this.TRAITS).map(([k, [t]]) => `<div class="mk-slide"><span>${t}</span><input type="range" min="0" max="100" data-t="${k}" value="${num(m[k], 50)}"><b></b><small></small></div>`).join('')}</details>
      <details><summary>So klingt die Figur</summary>${this.pick('stimme', 'Tonfall', f.stimme, this.VOICE)}<p class="hint">Beispiele wirken am stärksten: links schreibst du, rechts antwortet die Figur. Eine neue Zeile ist eine neue Nachricht.</p>
        <b>Ihr kennt euch kaum</b><div data-list="fremd">${samples('fremd')}</div><button class="btn tiny" data-add="fremd">＋ Beispiel</button><br><b>Ihr seid gut befreundet</b><div data-list="vertraut">${samples('vertraut')}</div><button class="btn tiny" data-add="vertraut">＋ Beispiel</button></details>
      <details><summary>Aus dem Leben</summary><p class="hint">Das weiß die Figur über sich und erzählt davon, wenn es passt.</p><div data-list="wissen">${facts('wissen', this.TOPICS)}</div><button class="btn tiny" data-add="wissen">＋ Eintrag</button></details>
      <details><summary>Geheimnisse</summary><p class="hint">Damit rückt die Figur erst heraus, wenn ihr euch gut kennt. Unscharf, damit du dir die Überraschung nicht verdirbst: Hineinklicken zeigt sie.</p><div class="mk-secret" data-list="geheimnisse">${facts('geheimnisse', this.SECRETS)}</div><button class="btn tiny" data-add="geheimnisse">＋ Geheimnis</button></details>` : ''}
      <details><summary>Weiteres</summary>${life ? this.pick('rhythmus', 'Tagesablauf', f.rhythmus, this.DAY) : `<div class="mk-slide"><span>Redselig</span><input type="range" min="0" max="100" data-k="redselig" value="${num(f.redselig, 50)}"><b></b><small>Wie oft sie in Runden mit mehreren drankommt</small></div>`}</details></div>
      <div class="mk-acts"><button class="btn primary" id="mk-save">${id ? 'Speichern' : life ? 'Speichern und schreiben' : 'Speichern'}</button>${fresh && idea != null && !id ? '<button class="btn" id="mk-again">✨ Noch einmal entwerfen</button>' : ''}<button class="btn" id="mk-out" title="Als Datei speichern, zum Weitergeben oder Aufheben">Als Datei</button>${id ? '<button class="btn" id="mk-face">🖼 Profilbild …</button>' : ''}${id ? '<button class="btn danger" id="mk-del">Löschen</button>' : ''}</div>`);
    if (fresh) $('#mk-new', el).value = '1';  // Schließen fragt nach
    const sex = $('[data-k=geschlecht]', el), paint = () => this.look($('#mk-look', el), look, sex.value, () => { $('#mk-new', el).value = '1'; });
    sex.addEventListener('change', paint); paint(); el._look = look;
    const slide = i => { i.nextElementSibling.textContent = i.value; const t = this.TRAITS[i.dataset.t]; if (t) i.parentElement.lastElementChild.textContent = t[1].filter(([n]) => +i.value >= n).at(-1)[1]; };
    $$('input[type=range]', el).forEach(i => { slide(i); i.oninput = () => slide(i); });
    el.onclick = e => {
      const b = e.target.closest('[data-x],[data-add]'); if (!b || !el.contains(b)) return;
      if ('x' in b.dataset) { b.closest('.mk-line').remove(); $('#mk-new', el).value = '1'; return; }
      const l = b.dataset.add, box = $(`[data-list=${l}]`, el);
      if (box.children.length >= (l === 'wissen' ? 14 : l === 'geheimnisse' ? 6 : 8)) return toast('Mehr Einträge gehen hier nicht.', 'err');
      box.insertAdjacentHTML('beforeend', this.line(l in ASKED_STAGES ? 'ex' : l, { stage: l, er: '', du: '', thema: '', text: '' })); $('input', box.lastElementChild).focus();
    };
    $('#mk-save', el).onclick = () => this.save(kind, this.read(el, kind), id, idea, before);
    $('#mk-out', el).onclick = () => this.file(this.read(el, kind));
    const again = $('#mk-again', el), del = $('#mk-del', el), face = $('#mk-face', el);
    if (face) face.onclick = async () => { if (!modalDirty() || await ask('Änderungen verwerfen? Speichere sie sonst zuerst.', { ok: 'Verwerfen', danger: true })) PHOTO.face(id, this.world(kind), ['‹ Zurück zur Figur', () => this.edit(kind, id)]); };
    if (again) again.onclick = async () => { if (await ask('Diesen Entwurf verwerfen und einen neuen machen?', { ok: 'Neu entwerfen' })) this.draft(kind, idea, look.stil); };
    if (del) del.onclick = () => this.remove(kind, id, f.name);
  },
  read(el, kind) {
    const f = { art: kind, merkmale: {}, wissen: [], geheimnisse: [], beispiele: { fremd: [], vertraut: [] } };
    $$('[data-k]', el).forEach(i => { f[i.dataset.k] = i.type === 'range' ? +i.value : i.value.trim(); });
    f.stil = el._look.stil; f.bau = el._look.bau;
    $$('[data-t]', el).forEach(i => { f.merkmale[i.dataset.t] = +i.value; });
    $$('.mk-line', el).forEach(r => {
      const a = $('input', r).value.trim(), b = $('textarea', r).value.trim(), l = r.dataset.l;
      if (b && l in ASKED_STAGES) { if (a) f.beispiele[l].push({ er: a, du: b }); } else if (b) f[l].push({ thema: a, text: b });
    });
    return f;
  },
  /* In der Datei steht statt deines Namens ein Platzhalter. Wer sie einliest, setzt damit seinen eigenen ein */
  async file(form) {
    try { LAB.saved(await post(`/api/chat/figures/${form.art}/export`, { form })); } catch (e) { toast(e.message, 'err'); }
  },
  async save(kind, form, id, idea, before) {
    let r; try { r = await post(`/api/chat/figures/${kind}`, { form, id }); } catch (e) { return toast(e.message, 'err'); }
    const d = await this.wait(r.id, id ? 'Änderungen speichern' : 'Figur speichern');
    if (!d || d.error) {  // Das Ausgefüllte geht nicht verloren
      if (d) toast(d.error, 'err'); else if (modalOpen()) return;
      this.form(kind, form, id, { fresh: true, idea: idea || null }); return;
    }
    toast(`${form.name} ist gespeichert.`, 'ok'); await CHAT.list();
    const story = () => STORY.create(id ? undefined : [String(d.id)]), changed = !!id && before !== JSON.stringify([{ stil: form.stil, bau: form.bau }, form.aussehen]);
    if (kind === 'rollenspiel') return id && !changed ? STORY.create() : await this.offer(kind, d.id, form.name, changed) ? PHOTO.face(d.id, this.world(kind), ['Weiter zur Geschichte', story]) : story();
    closeModal(); if (d.key) { if (CHAT.view) CHAT.view.tag = ''; if (!$('#ch-main')) await CHAT.open(); CHAT.select(d.key); $('#ch-in')?.focus(); }
    if ((!id || changed) && await this.offer(kind, d.id, form.name, changed)) PHOTO.face(d.id, this.world(kind));
  },
  world: kind => CHAT.data.worlds.find(w => w.kind === kind)?.id,
  /* Neue Figur: Soll sie gleich ein Gesicht bekommen? Fehlt dafür noch etwas, wird nicht gefragt */
  async offer(kind, id, name, changed) {
    const gen = MODAL_GEN, d = await api(`/api/chat/faces/${this.world(kind)}/${id}`).catch(() => null);
    if (!d || d.lack || gen !== MODAL_GEN) return false;
    return await ask(changed ? `${name} sieht jetzt anders aus. Soll WAI Studio neue Profilbilder vorschlagen? Bis du eins nimmst, bleibt das alte, und neue Fotos richten sich noch nach ihm.` : `Soll ${name} ein Gesicht bekommen? WAI Studio malt vier Vorschläge, passend zur Beschreibung, und du suchst eins aus. Das geht auch jederzeit später.`, { title: 'Profilbild', ok: '🎨 Vorschläge malen', cancel: 'Später' })
      && post(`/api/chat/faces/${this.world(kind)}/${id}`, {}).then(() => true, e => { toast(e.message, 'err'); return true; });
  },
  async remove(kind, id, name) {
    if (!await ask(kind === 'alltag' ? `${name} endgültig löschen? Euer Chat und alles, was ${name} weiß, ist dann weg.` : `${name} endgültig löschen? Auch die Geschichten, die ihr zu zweit gespielt habt, sind dann weg.`, { ok: 'Löschen', danger: true })) return;
    try { await api(`/api/chat/figures/${kind}/${id}`, { method: 'DELETE' }); } catch (e) { return toast(e.message, 'err'); }
    closeModal(); toast(`${name} ist gelöscht.`, 'ok'); CHAT.key = ''; CHAT.view = null; await CHAT.forget(); CHAT.open();
  },
};
const ASKED_STAGES = { fremd: 1, vertraut: 1 };
