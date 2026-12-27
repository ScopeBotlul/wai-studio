/* Rollenspiel im Chat: Figuren auswählen, Geschichte beginnen, Beiträge zeichnen und ändern. Verlauf, Abfragen und Senden liegen in chat.js. */
const LENGTHS = [['kurz', 'Kurz'], ['mittel', 'Mittel'], ['lang', 'Lang']];

const STORY = {
  // -------------------------------------------- neue Geschichte
  async create(pre = []) {
    let d; try { d = await api('/api/chat/roles'); } catch (e) { return toast(e.message, 'err'); }
    const pick = new Set(pre), by = id => d.figures.find(f => f.id === id);
    let auto = '', length = 'mittel';
    const el = modal(`<h2>Neue Geschichte</h2>
      <p class="hint">Hier erzählt ihr gemeinsam: Du spielst dich selbst oder eine Rolle, die Figuren reagieren. Jede Geschichte steht für sich.</p>
      <div class="st-figs">${d.figures.map(f => `<button class="st-fig" data-f="${esc(f.id)}">${CHAT.avatar(f.name, f.picture)}<span><b>${esc(f.name)}</b>${f.genre ? ` <span class="chip">${esc(f.genre)}</span>` : ''}<small>${esc(f.about)}</small></span>${MAKER.pen(f)}</button>`).join('')}${MAKER.plus()}</div>
      <div class="hint">Mehrere anklicken geht auch, dann reden sie miteinander. Fertige Runden: ${d.rounds.map((r, i) => `<button class="btn tiny" data-r="${i}">${esc(r.title)}</button>`).join(' ')}</div>
      <div data-guard><label>Wo spielt es, und was ist gerade los?<textarea id="st-scene" rows="4" maxlength="1500" data-noac placeholder="Zum Beispiel: Ein leerer Bahnhof, kurz nach Mitternacht. Der letzte Zug fällt aus."></textarea></label>
      <label>Wer bist du darin? <span class="hint">(freiwillig)</span><textarea id="st-role" rows="2" maxlength="600" data-noac placeholder="Zum Beispiel: ein Dieb auf der Flucht, 35, mit einem schlechten Gewissen"></textarea></label></div>
      <label>Länge der Antworten</label><div class="seg" id="st-len">${LENGTHS.map(([v, t]) => `<button data-v="${v}" class="${v === length ? 'active' : ''}">${t}</button>`).join('')}</div>
      <p class="hint">Spannung, Grusel, Streit und Romantik gehören dazu. Sexuelle Inhalte gibt es nicht, und alle Figuren sind erwachsen.</p>
      <button class="btn primary" id="st-go">Geschichte beginnen</button>`);
    const scene = $('#st-scene', el), go = $('#st-go', el);
    const draw = () => {
      $$('.st-fig', el).forEach(b => b.classList.toggle('active', pick.has(b.dataset.f)));
      go.disabled = !pick.size;
      const own = pick.size === 1 ? by([...pick][0]).scene : '';
      if (scene.value === auto) { scene.value = scene.defaultValue = auto = own; }  // Selbstgeschriebenes bleibt stehen
    };
    MAKER.bind(el, 'rollenspiel');
    $$('.st-fig[data-f]', el).forEach(b => b.onclick = () => {
      const id = b.dataset.f;
      if (pick.has(id)) pick.delete(id); else if (pick.size >= d.most) return toast(`Höchstens ${d.most} Figuren.`, 'err'); else pick.add(id);
      draw();
    });
    $$('[data-r]', el).forEach(b => b.onclick = () => { const r = d.rounds[+b.dataset.r]; pick.clear(); r.figures.forEach(f => pick.add(f)); scene.value = auto = ''; draw(); scene.value = scene.defaultValue = auto = r.scene; });
    $$('#st-len button', el).forEach(b => b.onclick = () => { length = b.dataset.v; $$('#st-len button', el).forEach(x => x.classList.toggle('active', x === b)); });
    go.onclick = async () => {
      go.disabled = true;
      try {
        const r = await post('/api/chat/roles/start', { figures: [...pick], scene: scene.value.trim(), role: $('#st-role', el).value.trim(), length });
        closeModal(); await CHAT.list(); if (!$('#ch-main')) return CHAT.open(); CHAT.select(r.key); $('#ch-in').focus();
      } catch (e) { toast(e.message, 'err'); go.disabled = false; }
    };
    draw();
  },

  // -------------------------------------------- zeichnen
  /* Erzählung gedämpft, Gesprochenes hell */
  text(t) {
    return t.split(/\n+/).map(p => '<p>' + esc(p).replace(/„[^“]*“?|&quot;.*?&quot;/g, s => `<span class="st-say">${s}</span>`) + '</p>').join('');
  },
  person(id) { return CHAT.view.people.find(p => p.id === id); },
  begin(v) {
    return `<div class="ch-mid ch-begin">${v.people.length === 1 ? CHAT.avatar(v.people[0].name, v.people[0].picture) : ''}<b>${esc(CHAT.title(v))}</b><span class="hint">${esc(v.scene)}</span>${PHOTO.first(v)}</div>`;
  },
  row(m, v, last) {
    if (m.kind === 'hinweis') return `<div class="ch-mid"><span>${esc(m.text)}</span></div>`;
    const p = this.person(m.who), again = v.busy?.again === m.id;
    const acts = v.meet?.ended ? '' : `<span class="ch-acts"><button data-a="copy" title="Kopieren">⧉</button><button data-a="change" title="Ändern">✎</button>${last ? '' : `<button data-a="rewind" title="${m.me ? 'Ab hier neu: alles danach verwerfen und neu antworten lassen' : 'Ab hier neu: alles danach verwerfen'}">↶</button>`}<button data-a="del" title="Löschen">🗑</button></span>`;
    return `<div class="ch-row st-row ${m.me ? 'me' : ''} ${again ? 'st-old' : ''}" data-id="${m.id}">${m.me ? '' : CHAT.avatar(p?.name, p?.picture)}<div class="ch-b"><div class="st-name">${m.me ? 'Du' : esc(p?.name || 'Figur')}${m.edited ? ' <small>geändert</small>' : ''}</div>${this.text(m.text)}${PHOTO.scene(m, v)}</div>${acts}</div>`;
  },
  /* Unter dem letzten Beitrag: Fassungen, neu schreiben, weiter */
  tools(v, last) {
    if (v.meet?.ended) return '';
    if (v.typing || v.busy || v.status || CHAT.pending.length) return '';
    if (!last) return '<div class="ch-mid"><button class="btn small" data-a="on">Geschichte beginnen lassen</button></div>';
    const x = v.versions?.id === last.id ? v.versions : null;
    const flip = x ? `<button class="btn tiny" data-a="version" data-n="${x.n - 1}" ${x.n <= 1 ? 'disabled' : ''} title="Vorige Fassung">‹</button><span>${x.n} / ${x.of}</span><button class="btn tiny" data-a="version" data-n="${x.n + 1}" ${x.n >= x.of ? 'disabled' : ''} title="Nächste Fassung">›</button>` : '';
    return `<div class="st-tools" data-id="${last.id}">${last.me ? '' : flip + '<button class="btn tiny" data-a="anew" title="Diesen Beitrag neu schreiben lassen. Die alte Fassung bleibt.">↻ Neu schreiben</button>'}${v.group ? '' : `<button class="btn tiny" data-a="on" title="Weiterschreiben lassen, ohne selbst etwas zu sagen">${last.me ? '▶ Antworten lassen' : '▶ Weiter'}</button>`}${PHOTO.tool(v, last)}</div>`;
  },
  dots(v) {
    if (v.busy?.again) return '';
    const p = this.person(v.busy?.who) || (v.people.length === 1 ? v.people[0] : null);
    return `<div class="ch-row st-row">${p ? CHAT.avatar(p.name, p.picture) : '<span class="ch-av st-any"></span>'}<div class="ch-b ch-dots"><i></i><i></i><i></i></div></div>`;
  },
  /* Gruppe: Wer als Nächstes dran ist, entscheidet ein Klick, sonst die Runde selbst */
  cast(v) {
    const el = $('#ch-cast'), on = v.mode === 'rollenspiel' && v.group && !v.meet?.ended, off = v.busy || v.typing ? 'disabled' : '';
    const h = on ? `<span class="hint">Weiter mit</span>${v.people.map(p => `<button class="btn tiny" data-who="${p.id}" ${off} title="${esc(p.name)} ist dran">${esc(p.name.split(' ')[0])}</button>`).join('')}<button class="btn tiny" data-n="1" ${off} title="Wer dran ist, ergibt sich">▶ Egal wer</button><button class="btn tiny" data-n="4" ${off} title="Vier Beiträge ohne dich. Schreibst du, hören sie auf und reagieren auf dich.">👀 Zuschauen</button>` : '';
    if (el._html === h) return;
    el._html = h; el.innerHTML = h; el.classList.toggle('hidden', !on);
    $$('button', el).forEach(b => b.onclick = () => CHAT.act('on', b.dataset.who ? { who: +b.dataset.who } : { n: +b.dataset.n }));
  },

  // -------------------------------------------- ändern
  click(b, m) {
    const a = b.dataset.a;
    if (a === 'on') CHAT.act('on');
    if (a === 'anew') CHAT.act('again');
    if (a === 'version' && m) CHAT.act('version', { id: m.id, n: +b.dataset.n });
    if (a === 'change' && m) this.change(m);
    if (a === 'rewind' && m) this.rewind(m);
  },
  async rewind(m) {
    const n = CHAT.msgs.filter(x => x.id > m.id).length;
    if (await ask(`${n === 1 ? 'Den Beitrag' : `Die ${n} Beiträge`} danach verwerfen${m.me ? ' und neu antworten lassen' : ''}? Zehn Minuten lang geht noch „Rückgängig“. Was bis dahin neu dazukam, verschwindet dann wieder.`, { ok: 'Ab hier neu' })) CHAT.act('rewind', { id: m.id });
  },
  change(m) {
    const el = modal(`<h2>Beitrag ändern</h2><textarea id="st-edit" rows="12" maxlength="4000" data-guard data-noac spellcheck="true" lang="de">${esc(m.text)}</textarea>
      <p class="hint">Die Geschichte geht danach mit dem geänderten Text weiter. Was schon danach kam, bleibt stehen.</p><button class="btn primary" id="st-save">Speichern</button>`);
    const t = $('#st-edit', el); t.focus();
    const save = async () => {
      if (!t.value.trim()) return toast('Der Beitrag ist leer.', 'err');
      try { await post(`/api/chat/c/${CHAT.key}/edit`, { id: m.id, text: t.value }); } catch (e) { return toast(e.message, 'err'); }
      closeModal(); CHAT.view.tag = ''; CHAT.poll(true);
    };
    $('#st-save', el).onclick = save; t.onkeydown = e => { if (e.key === 'Enter' && e.ctrlKey) save(); };
  },
  settings() {
    const v = CHAT.view, k = CHAT.key; let length = v.length;
    const el = modal(`<h2>${esc(CHAT.title(v))}</h2><div data-guard class="${v.meet ? 'hidden' : ''}">
      <label>Titel<input id="st-title" maxlength="60" data-noac value="${esc(v.title)}" placeholder="${esc(v.people.map(p => p.name).join(', '))}"></label>
      <label>Szene<textarea id="st-scene" rows="5" maxlength="1500" data-noac>${esc(v.scene)}</textarea></label>
      <label>Deine Rolle<textarea id="st-role" rows="2" maxlength="600" data-noac placeholder="freiwillig">${esc(v.role)}</textarea></label></div>
      <label>Länge der Antworten</label><div class="seg" id="st-len">${LENGTHS.map(([x, t]) => `<button data-v="${x}" class="${x === length ? 'active' : ''}">${t}</button>`).join('')}</div>
      <p class="hint">Gilt ab dem nächsten Beitrag.</p><button class="btn primary" id="st-save">Speichern</button>`);
    $$('#st-len button', el).forEach(b => b.onclick = () => { length = b.dataset.v; $$('#st-len button', el).forEach(x => x.classList.toggle('active', x === b)); });
    $('#st-save', el).onclick = async () => {
      try { await post(`/api/chat/c/${k}/story`, v.meet ? { length } : { title: $('#st-title', el).value, scene: $('#st-scene', el).value, role: $('#st-role', el).value, length }); } catch (e) { return toast(e.message, 'err'); }
      closeModal(); CHAT.view.tag = ''; CHAT.poll(true);
    };
  },
  menu() {
    const v = CHAT.view, k = CHAT.key;
    return [{ label: '⚙ Szene und Länge …', act: () => this.settings() }, ...PHOTO.menu(v),
      { label: '✚ Neue Geschichte …', act: () => this.create() },
      { label: '🗑 Geschichte löschen …', danger: true, act: async () => {
        if (!await ask(`„${CHAT.title(v)}“ endgültig löschen, auch aus den Sicherungen? Das lässt sich nicht zurücknehmen.`, { ok: 'Endgültig löschen', danger: true })) return;
        CHAT.dropChat(k, 'Die Geschichte ist gelöscht. Ihre Sicherungen verschwinden, sobald sie niemand mehr festhält.');
      } }];
  },
};
