/* Gruppen im Alltag: jemanden dazuholen, Gruppe erstellen und einstellen, zusehen. Verlauf, Abfragen und Senden liegen in chat.js. */
const GROUP = {
  on: v => v?.mode === 'alltag' && v.group,
  person(id) { return CHAT.view.people?.find(p => p.id === id); },
  there(v) { return v.people.filter(p => !p.gone); },
  first: n => n.split(' ')[0],
  card(f, extra = '') {
    return `<button class="st-fig" data-f="${f.id}" ${f.open === false ? 'disabled' : ''}>${CHAT.avatar(f.name, f.picture)}<span><b>${esc(f.name)}</b>${extra}<small>${esc(f.about)}</small>${f.why ? `<small>🔒 ${esc(f.why)}</small>` : ''}</span>${MAKER.pen(f)}</button>`;
  },

  // -------------------------------------------- neuer Chat
  /* Eine Figur: ihr eigener Chat. Mehrere: eine Gruppe. */
  async create() {
    let d; try { d = await api('/api/chat/people'); } catch (e) { return toast(e.message, 'err'); }
    const pick = new Set(), all = [...d.figures, ...d.friends], by = id => all.find(f => f.id === id);
    const el = modal(`<h2>Neuer Chat</h2>
      <p class="hint">Eine Figur anklicken: Ihr schreibt zu zweit. Mehrere anklicken: Ihr schreibt in einer Gruppe, und sie antworten auch einander.</p>
      <div class="st-figs">${d.figures.map(f => this.card(f)).join('')}${d.friends.map(f => this.card(f, f.open ? ' <span class="chip">neu</span>' : '')).join('')}${MAKER.plus()}</div>
      <label id="gr-name" class="hidden">Name der Gruppe <span class="hint">(freiwillig)</span><input maxlength="40" data-noac autocomplete="off" placeholder="Zum Beispiel: Spieleabend"></label>
      <p class="hint">Was du jemandem einzeln erzählst, bleibt dort. In der Gruppe lesen alle mit.</p>
      <button class="btn primary" id="gr-go"></button>`);
    const go = $('#gr-go', el), name = $('#gr-name', el);
    const draw = () => {
      $$('.st-fig', el).forEach(b => b.classList.toggle('active', pick.has(+b.dataset.f)));
      const one = pick.size === 1 ? by([...pick][0]) : null;
      name.classList.toggle('hidden', pick.size < 2); go.disabled = !pick.size;
      go.textContent = pick.size > 1 ? 'Gruppe erstellen' : one ? (one.key ? `Zum Chat mit ${this.first(one.name)}` : `Mit ${this.first(one.name)} schreiben`) : 'Wähle jemanden aus';
    };
    MAKER.bind(el, 'alltag');
    $$('.st-fig[data-f]', el).forEach(b => b.onclick = () => {
      const id = +b.dataset.f;
      if (pick.has(id)) pick.delete(id); else if (pick.size >= d.most) return toast(`Höchstens ${d.most} Figuren.`, 'err'); else pick.add(id);
      draw();
    });
    const start = async () => {
      if (go.disabled) return;
      go.disabled = true; const ids = [...pick];
      try {
        const key = ids.length > 1 ? (await post('/api/chat/groups', { people: ids, title: $('input', name).value.trim() })).key : by(ids[0]).key || (await post(`/api/chat/people/${ids[0]}`, {})).key;
        closeModal(); await CHAT.list(); CHAT.select(key); $('#ch-in').focus();
      } catch (e) { toast(e.message, 'err'); go.disabled = false; }
    };
    go.onclick = start; $('input', name).onkeydown = e => { if (e.key === 'Enter') start(); };
    draw();
  },

  // -------------------------------------------- Einstellungen
  async settings() {
    const k = CHAT.key; let d;
    try { d = await api('/api/chat/people'); } catch (e) { return toast(e.message, 'err'); }
    if (k !== CHAT.key || !this.on(CHAT.view)) return;
    const v = CHAT.view, there = this.there(v), out = [...d.figures, ...d.friends].filter(f => !there.some(p => p.id === f.id));
    const row = (f, b) => `<div class="srow gr-row">${CHAT.avatar(f.name, f.picture)}<span><b>${esc(f.name)}</b><span class="hint">${esc(f.why || f.about)}</span></span>${b}</div>`;
    const el = modal(`<h2>Gruppe</h2>
      <label>Name<input id="gr-title" maxlength="40" data-noac autocomplete="off" value="${esc(v.title)}" placeholder="${esc(there.map(p => this.first(p.name)).join(', '))}"></label>
      <label>Dabei</label>${there.map(p => row(p, `<button class="btn small" data-out="${p.id}" ${there.length <= 2 ? 'disabled title="Zwei Figuren braucht eine Gruppe mindestens"' : ''}>Herausnehmen</button>`)).join('')}
      ${out.length ? `<label>Dazuholen</label>${out.map(f => row(f, `<button class="btn small" data-in="${f.id}" ${f.open === false || there.length >= d.most ? 'disabled' : ''}>Dazuholen</button>`)).join('')}<p class="hint">Wer dazukommt, sieht nur, was ab dann geschrieben wird.</p>` : ''}
      <label>Von sich aus schreiben</label>${CHAT.optionRows(v, 'die Gruppe')}`);
    CHAT.bindOptions(el);
    const change = async (body, again) => {
      try { await post(`/api/chat/c/${k}/group`, body); } catch (e) { return toast(e.message, 'err'); }
      if (k !== CHAT.key) return;
      CHAT.view.tag = ''; await CHAT.poll(true);
      if (again && el.isConnected && modalOpen()) this.settings();
    };
    $('#gr-title', el).onchange = e => change({ title: e.target.value.trim() });
    $('#gr-title', el).onkeydown = e => { if (e.key === 'Enter') e.target.blur(); };
    $$('[data-in]', el).forEach(b => b.onclick = () => { b.disabled = true; change({ add: +b.dataset.in }, true); });
    $$('[data-out]', el).forEach(b => b.onclick = () => { b.disabled = true; change({ remove: +b.dataset.out }, true); });
  },

  // -------------------------------------------- zusehen
  watch(body) { CHAT.act('watch', body); CHAT.toEnd(); },
  watchMenu(ev) {
    const v = CHAT.view, n = x => ({ label: `👀 ${x} Nachrichten`, act: () => this.watch({ n: x }) });
    CHAT.pop(ev, [...this.there(v).map(p => ({ label: `${esc(this.first(p.name))} schreibt etwas`, act: () => this.watch({ who: p.id }) })), '-', n(2), n(4), n(6), '-', { label: '💬 Mit Thema …', act: () => this.topic() }]);
  },
  topic() {
    let n = 4;
    const el = modal(`<h2>Worüber sollen sie reden?</h2><label data-guard>Thema<input id="gr-topic" maxlength="200" data-noac autocomplete="off" placeholder="Zum Beispiel: wohin es im Sommer gehen soll"></label>
      <label>Wie lange</label><div class="seg" id="gr-n">${[2, 4, 6].map(x => `<button data-v="${x}" class="${x === n ? 'active' : ''}">${x} Nachrichten</button>`).join('')}</div>
      <p class="hint">Eine Figur fängt davon an, die anderen steigen ein. Schreibst du dazwischen, antworten sie dir.</p>
      <button class="btn primary" id="gr-go">Los</button>`);
    const t = $('#gr-topic', el); t.focus();
    $$('#gr-n button', el).forEach(b => b.onclick = () => { n = +b.dataset.v; $$('#gr-n button', el).forEach(x => x.classList.toggle('active', x === b)); });
    const b = $('#gr-go', el), go = async () => {
      const topic = t.value.trim(); if (!topic) return toast('Schreib kurz, worum es gehen soll.', 'err');
      if (b.disabled) return; b.disabled = true;
      if (await CHAT.act('watch', { n, topic })) { closeModal(); CHAT.toEnd(); } else b.disabled = false;  // abgelehnt: Das Thema bleibt stehen
    };
    b.onclick = go; t.onkeydown = e => { if (e.key === 'Enter') go(); };
  },

  menu() {
    const v = CHAT.view, k = CHAT.key;
    return [{ label: '⚙ Gruppe einstellen …', act: () => this.settings() }, { label: '⚖ In Ruhe prüfen …', act: () => REFLECT.begin() }, INSIGHT.item(), ...PHOTO.menu(v), { label: '✚ Neuer Chat …', act: () => this.create() },
      { label: '🗑 Gruppe löschen …', danger: true, act: async () => {
        if (!await ask(`Die Gruppe „${CHAT.title(v)}“ endgültig löschen, auch aus den Sicherungen? Die Einzelchats bleiben. Das lässt sich nicht zurücknehmen.`, { ok: 'Endgültig löschen', danger: true })) return;
        CHAT.dropChat(k, 'Die Gruppe ist gelöscht. Ihre Sicherungen verschwinden, sobald sie niemand mehr festhält.');
      } }];
  },
};
