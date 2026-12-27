/* Einblick in eine Alltagsfigur: ihr Tag, was sie weiß und woher, was sie verheimlicht. Nur am PC. Ansehen ändert in ihrer Welt nichts.
   Die Ansicht liegt über dem Chat. Den Inhalt einer verdeckten Karte holt die Seite erst beim Klick, und nur sie merkt sich, was offen liegt. */
const INSIGHT = {
  on: false, key: null, who: null, data: null, tab: 'tag', edit: false, timer: null, seen: new Map(), notes: new Map(), wide: new Set(),
  TABS: [['tag', 'Heute'], ['wissen', 'Wissen und Beziehungen'], ['geheim', 'Geheimnisse']],
  STAGES: ['fremd', 'bekannt', 'vertraut', 'eng'],

  // -------------------------------------------- öffnen, schließen
  item() { return { label: '💭 Einblick …', act: () => this.show() }; },
  async show() {
    const k = CHAT.key, box = $('#ch-main'); if (!box || !k || this.on) return;
    let d; try { d = await api(`/api/chat/c/${k}/insight`); } catch (e) { return toast(e.message, 'err'); }
    if (this.on || k !== CHAT.key || !box.isConnected) return;
    this.on = true; this.key = k; this.data = d; this.who = d.id; this.tab = 'tag'; this.edit = false; this.wide.clear();
    const el = this.el = document.createElement('div'); el.className = 'in'; el.tabIndex = -1;
    for (const x of box.children) x.inert = true;
    box.append(el);
    el.onkeydown = e => { if (e.key === 'Escape') { e.stopPropagation(); this.back(); } };
    el.onclick = e => { const b = e.target.closest('[data-x]'); if (b && !b.disabled) this.act(b.dataset.x, b); };
    el.addEventListener('toggle', e => { const i = e.target.dataset?.d; if (i) this.wide[e.target.open ? 'add' : 'delete'](i); }, true);
    this.draw(true); el.focus(); this.refresh(); this.again();
  },
  close() {
    if (!this.on) return;
    this.on = false; clearTimeout(this.timer); this.el.remove(); this.el = this.data = null;
    for (const x of $('#ch-main')?.children || []) x.inert = false;
  },
  back() { this.close(); CHAT.seen(); $('#ch-in').focus(); },
  url(rest = '') { return `/api/chat/c/${this.key}/insight${rest}`; },
  id(ref = '') { return `${this.key}:${this.who}:${ref}`; },

  /* Neu holen. Gezeichnet wird nur, wenn sich etwas geändert hat und niemand gerade Text markiert */
  async load(force) {
    const k = this.key, who = this.who;
    let d; try { d = await api(this.url(`?person=${who}`)); } catch (e) {
      if (!this.on || k !== this.key || who !== this.who) return;
      if (e.status === 404 || e.status === 400) { toast(e.message, 'err'); this.close(); }
      return;
    }
    if (!this.on || k !== this.key || who !== this.who) return;
    const s = getSelection(); this.data.now = d.now; $('.in-now', this.el).textContent = `Stand: ${d.now}`;
    if (!force && (JSON.stringify(d) === JSON.stringify(this.data) || !s.isCollapsed && this.el.contains(s.anchorNode))) return;
    this.data = d; this.draw();
  },
  again() {
    clearTimeout(this.timer);
    this.timer = setTimeout(async () => { if (!this.el.isConnected) return this.close(); if (CHAT.shown() && !modalOpen() && !$('.ask')) await this.load(); if (this.on) this.again(); }, 20000);
  },
  async change(to) {
    if (to === this.who) return;
    const k = this.key; let d; try { d = await api(this.url(`?person=${to}`)); } catch (e) { return toast(e.message, 'err'); }
    if (!this.on || k !== this.key) return;
    this.who = to; this.data = d; this.edit = false; this.wide.clear(); this.draw(true); this.refresh();
  },

  // -------------------------------------------- Bausteine
  box(title, body, more = '') { return `<section class="card in-box"><h3>${title}${more}</h3>${body}</section>`; },
  none: t => `<p class="hint in-none">${t}</p>`,
  /* Knopf, der nur beim Eingreifen da ist */
  tool(x, i, text, title = '') { return this.edit ? `<button class="btn tiny" data-x="${x}" data-i="${i}" title="${esc(title)}">${text}</button>` : ''; },
  origin(l) {
    return l.map(o => `<div class="in-src"><small>${[o.who, o.when, o.where].filter(Boolean).map(esc).join(' · ')}</small>${o.text ? `<q>${esc(o.text)}</q>` : ''}${o.key ? `<button class="in-link" data-x="goto" data-k="${esc(o.key)}" data-i="${o.id}">Im Chat zeigen</button>` : ''}</div>`).join('');
  },
  more(id, title, body) { return `<details class="in-more" data-d="${esc(id)}"${this.wide.has(id) ? ' open' : ''}><summary>${title}</summary>${body}</details>`; },
  /* Ein Eintrag aus ihrem Wissen, zum Aufklappen: woher er stammt und was vorher galt */
  fact(f, tools = true) {
    const where = x => x.fixed ? '<div class="in-src"><small>Das hast du selbst berichtigt.</small></div>' : this.origin(x.origin) || `<div class="in-src"><small>${x.start ? 'Aus der Vorgeschichte, nicht aus einem Chat' : 'Ohne Nachricht'} · ${esc(x.when)}</small></div>`;
    const past = x => x.before.map(b => `<div class="in-past"><small>Vorher, seit ${esc(b.when)}</small><s>${esc(b.text)}</s>${where(b)}</div>${past(b)}`).join('');
    return `<li class="in-fact"><div class="in-line"><span>${f.topic ? `<span class="chip">${esc(f.topic)}</span>` : ''}${esc(f.text)}${f.guess ? ' <span class="chip in-warn" title="Nur geschlossen, gesagt hast du es nicht">vermutet</span>' : ''}${f.before.length ? ' <span class="chip">geändert</span>' : ''}</span>
      ${tools ? `<span class="in-tools">${this.tool('fix', f.id, 'Berichtigen')}${this.tool('forget', f.id, 'Vergessen')}</span>` : ''}</div>${this.more('f' + f.id, 'Woher?', where(f) + past(f))}</li>`;
  },
  facts(l, tools) { return `<ul class="in-list">${l.map(f => this.fact(f, tools)).join('')}</ul>`; },

  // -------------------------------------------- zeichnen
  draw(top) {
    const d = this.data, el = this.el, body = $('.in-body', el), y = top || !body ? 0 : body.scrollTop, at = document.activeElement, focus = el.contains(at) ? [at.dataset.x, at.dataset.i, at.dataset.k] : null;
    el.innerHTML = `<div class="ch-head in-head"><button class="btn small" data-x="close" title="Zurück zum Chat (Esc)">‹ Chat</button>${CHAT.avatar(d.people.find(p => p.id === d.id).name, d.people.find(p => p.id === d.id).picture)}
        <div class="ch-t"><b>Einblick: ${esc(d.name)}</b><small class="in-now">Stand: ${esc(d.now)}</small></div>
        <button class="btn small ${this.edit ? 'primary' : ''}" data-x="edit" aria-pressed="${this.edit}" title="Wissen, Stimmung und Verabredungen ändern">✎ Eingreifen${this.edit ? '<span class="in-word"> ist an</span>' : ''}</button></div>
      <div class="in-body"><div class="in-bar"><div class="seg">${this.TABS.map(([k, t]) => `<button data-x="tab" data-i="${k}" class="${k === this.tab ? 'active' : ''}">${t}</button>`).join('')}</div>
        ${d.people.length > 1 ? `<div class="seg">${d.people.map(p => `<button data-x="who" data-i="${p.id}" class="${p.id === d.id ? 'active' : ''}">${esc(p.short)}</button>`).join('')}</div>` : ''}</div>
      ${this.edit ? '<p class="in-note">Eingreifen ist an. Was du änderst, gilt sofort. Was im Chat schon geschrieben ist, bleibt dort stehen.</p>' : ''}
      ${this[this.tab](d)}${this.changes(d)}</div>`;
    $('.in-body', el).scrollTop = y;
    if (focus?.[0]) $$(`[data-x="${focus[0]}"]`, el).find(b => b.dataset.i === focus[1] && b.dataset.k === focus[2])?.focus({ preventScroll: true });
    else if (focus || at === document.body) el.focus({ preventScroll: true });
  },

  tag(d) {
    const t = d.today, n = esc(d.name);
    const mood = t.moods.map(m => `<li class="in-fact"><div class="in-line"><span><b>${esc(m.text)}</b> <span class="in-dots" title="Stärke ${m.strength} von 3">${'●'.repeat(m.strength)}<i>${'●'.repeat(3 - m.strength)}</i></span>${m.cause ? ` · ${esc(m.cause)}` : ''}</span><span class="in-tools">${this.tool('calm', m.id, 'Beenden')}</span></div>
      ${this.more('s' + m.id, `Seit ${esc(m.when)}${m.until ? `, klingt ab bis ${esc(m.until)}` : ''}`, this.origin(m.origin) || '<div class="in-src"><small>Ohne Nachricht</small></div>')}</li>`).join('');
    const STATE = { offen: 'noch nicht fest', fest: 'abgemacht', dran: 'wäre jetzt', war: 'schon vorbei', 'läuft': 'läuft gerade' };
    const dates = t.dates.map(x => `<li class="in-fact"><div class="in-line"><span>🤝 ${esc(x.text)} <span class="chip${x.state === 'offen' ? ' in-warn' : ''}">${STATE[x.state]}</span></span><span class="in-tools">${x.state === 'offen' || x.state === 'fest' ? this.tool('off', x.id, 'Absagen') : ''}</span></div>
      ${this.more('p' + x.id, [x.when, x.where].filter(Boolean).map(esc).join(', ') || 'Woher?', this.origin(x.origin))}</li>`).join('');
    const KIND = { schreiben: '💬', fragen: '❓', 'erzählen': '📖', 'weitererzählen': '👂' };
    const wants = t.wants.map(w => `<li><span class="in-ico" title="${esc(w.kind)}">${KIND[w.kind]}</span><span>${esc(w.text)}${w.about ? `<small>${esc(w.about)}</small>` : ''}</span></li>`).join('');
    const plan = t.plan.map(p => `<li class="${p.state} ${p.kind}"><time>${esc(p.from)}</time><i></i><span>${p.kind === 'treffen' ? '🤝 ' : ''}${esc(p.text)}${p.state === 'aus' ? ' <span class="chip">fällt aus</span>' : p.state === 'jetzt' ? ' <span class="chip act">jetzt</span>' : ''}${p.after ? `<small>${esc(p.after)}</small>` : p.kind === 'termin' && p.to ? `<small>bis ${esc(p.to)}</small>` : ''}</span></li>`).join('');
    return `<p class="hint in-you">Die Sätze sind an ${n} gerichtet: „Du“ ist darin ${n}.</p><div class="in-grid"><div>
      ${this.box('Gerade', `<p class="in-big">${esc(t.now.text)}</p>${t.now.place ? `<p>Ort: ${esc(t.now.place)}</p>` : ''}${t.now.away ? `<p>${n} hat das Handy gerade nicht in der Hand.</p>` : ''}${t.now.weather ? `<p class="hint">${esc(t.now.weather)}</p>` : ''}<p class="hint">${esc(t.reach)}</p>`)}
      ${this.box('Stimmung', mood ? `<ul class="in-list">${mood}</ul>` : this.none('Ganz normal. Gerade wirkt nichts nach.'))}
      ${this.box('Zuletzt von selbst geschrieben', t.last ? `<div class="in-src"><small>${esc(t.last.when)}${t.last.where ? ' · ' + esc(t.last.where) : ''}</small><q>${esc(t.last.text)}</q><button class="in-link" data-x="goto" data-k="${esc(t.last.key)}" data-i="${t.last.id}">Im Chat zeigen</button></div>
        <p class="in-why"><b>Warum?</b> ${esc(t.last.why)}${t.last.about ? `<small>${esc(t.last.about)}</small>` : ''}</p>` : this.none(`Bisher hat ${n} dir nur geantwortet.`))}
      ${this.box(`Das will ${n} noch erzählen oder fragen`, wants ? `<ul class="in-list in-wants">${wants}</ul>` : this.none('Gerade nichts.'))}
      ${this.box('Verabredungen mit dir', dates ? `<ul class="in-list">${dates}</ul>` : this.none('Keine.'))}
      ${this.box('Noch offen zwischen euch', t.open.length ? this.facts(t.open) : this.none('Nichts.'))}
    </div><div>
      ${this.box('Der Tag', `<ol class="in-day">${plan}</ol>`)}
      ${t.soon.length ? this.box('Die nächsten Tage', `<ul class="in-list in-soon">${t.soon.map(s => `<li><small>${esc(s.when)}</small><span>${esc(s.text)}</span></li>`).join('')}</ul>`) : ''}
      <div id="in-diary">${this.diary()}</div>
    </div></div>`;
  },

  wissen(d) {
    const k = d.knows, b = k.bond, n = esc(d.name), step = this.STAGES.indexOf(b.stage);
    const log = b.log.map((l, i) => `<li class="${l.kind}"><small>${esc(l.when)}</small><b>${esc(l.what)}</b>${l.cause ? `<span>${esc(l.cause)}</span>` : ''}${l.origin.length ? this.more('l' + (b.log.length - i), 'Woher?', this.origin(l.origin)) : ''}</li>`).join('');
    const other = o => {
      const known = (o.heard.length ? `<p class="hint">Das hat ${esc(o.first)} erzählt, „du“ ist darin ${esc(o.first)}:</p><ul class="in-list in-soon">${o.heard.map(h => `<li><small>${esc(h.when)}</small><span>${esc(h.text)}</span></li>`).join('')}</ul>` : '') + (o.facts.length ? this.facts(o.facts, false) : '');
      return `<li class="in-other"><div class="in-line">${CHAT.avatar(o.name, o.picture)}<span><b>${esc(o.name)}</b> · ${esc(o.bond)}${o.close ? ` <span class="chip">${esc(o.close)}</span>` : ''}<small>${esc(o.about)}</small></span></div>${known ? this.more('o' + o.id, `Was ${n} gehört hat`, known) : ''}</li>`;
    };
    return `<div class="in-grid"><div>
      ${this.box(`Was ${n} über dich weiß`, k.facts.length ? this.facts(k.facts) + (k.facts.some(f => /\b(du|dir|dich|dein\w*)\b/i.test(f.text)) ? `<p class="hint">„Du“ ist in diesen Sätzen ${n}.</p>` : '') + '<p class="hint">Stimmt etwas nicht? Schalte oben „Eingreifen“ ein, oder sag es einfach im Chat.</p>' : this.none(`Noch nichts. ${n} merkt sich, was du im Chat erzählst, sobald eine Weile Ruhe ist.`))}
      ${k.meetings.length ? this.box(`Eure Treffen: Daran erinnert sich ${n}`, `<ul class="in-list">${k.meetings.map(m => `<li>${esc(m)}</li>`).join('')}</ul><p class="hint">„Du“ ist in diesen Sätzen ${n}.</p>`) : ''}
      ${k.past.length ? this.box('Was aus älteren Gesprächen hängen blieb', k.past.map((p, i) => this.more('z' + (k.past.length - i), esc(p.when), `<p>${esc(p.text)}</p>`)).join('')) : ''}
    </div><div>
      ${this.box(`${n} und du`, `<ol class="in-steps">${this.STAGES.map((s, i) => `<li class="${i < step ? 'done' : i === step ? 'now' : ''}">${s}</li>`).join('')}</ol>
        <p>${esc(b.words)}</p><div class="in-meter" role="img" aria-label="Vertrauen ${b.trust} von 100"><i style="width:${b.trust}%"></i></div><p class="hint">Vertrauen ${b.trust} von 100 · Ihr kennt euch ${esc(b.since)}.</p>
        ${b.conflict ? `<div class="in-fight"><span><b>Offener Streit</b>${esc(b.conflict)}</span>${this.tool('peace', '', 'Beilegen')}</div>` : ''}<h4>Wie es dazu kam</h4><ul class="in-list in-log">${log}</ul>`)}
      ${this.box(`Wen ${n} sonst kennt`, k.others.length ? `<ul class="in-list">${k.others.map(other).join('')}</ul>` : this.none('Hier gibt es sonst niemanden.'))}
    </div></div>`;
  },

  geheim(d) {
    const s = d.secrets, n = esc(d.name);
    const card = (r, i, what) => {
      const c = this.seen.get(this.id(r));
      if (!c) return `<button class="in-card" data-x="card" data-i="${esc(r)}" aria-label="${what} ${i + 1} aufdecken"><b>🔒</b><small>${what}</small></button>`;
      return `<button class="in-card open" data-x="card" data-i="${esc(r)}" title="Wieder zudecken"><b>${esc(c.title)}</b>${c.value === undefined ? '' : `<span class="in-meter"><i style="width:${+c.value}%"></i></span>`}<span>${esc(c.text)}</span></button>`;
    };
    return `<p class="hint in-you">Hier liegt, was ${n} dir nicht von selbst sagt. Jede Karte deckst du einzeln auf, noch ein Klick deckt sie wieder zu. ${n} merkt davon nichts, und in der Welt ändert sich nichts. Aber was du hier liest, kannst du nicht mehr selbst herausfinden.</p>
      ${this.box('Geheimnisse', s.cards.length ? `<div class="in-cards">${s.cards.map((r, i) => card(r, i, 'Geheimnis')).join('')}</div>` : this.none(`${n} hat keine Geheimnisse.`))}
      ${s.traits.length ? this.box('Verborgene Eigenschaften', `<div class="in-cards small">${s.traits.map((r, i) => card(r, i, 'Eigenschaft')).join('')}</div>`) : ''}`;
  },

  /* Alle Eingriffe, auch zurückgenommene */
  changes(d) {
    if (!d.changes.length) return '';
    return this.box('Deine Eingriffe', `<ul class="in-list in-changes">${d.changes.map(c => `<li class="${c.undone ? 'undone' : ''}"><small>${esc(c.when)}</small><span><b>${esc(c.what)}</b>${c.undone ? ' · zurückgenommen' : c.gone ? ' · Die Nachricht dazu ist inzwischen gelöscht.' : ''}${c.old ? `<br>${c.new ? `<s>${esc(c.old)}</s> → ${esc(c.new)}` : esc(c.old)}` : ''}</span>
      ${c.undone ? '' : this.tool('undo', c.id, 'Zurücknehmen')}</li>`).join('')}</ul>${this.edit ? '' : '<p class="hint">Zurücknehmen kannst du sie, solange „Eingreifen“ an ist.</p>'}`);
  },

  // -------------------------------------------- Tagebuch: steht nur hier, nicht in ihrer Welt
  diary() {
    const x = this.notes.get(this.id()), n = esc(this.data.name), go = t => `<button class="btn small" data-x="diary">${t}</button>`;
    return this.box('Tagebuch', x?.state === 'läuft' ? `<div class="mk-wait in-wait"><span class="ch-dots"><i></i><i></i><i></i></span><span class="in-step">${esc(x.step)}</span><button class="btn tiny" data-x="stop">Abbrechen</button></div>`
      : x?.entry ? `<p class="hint">${esc(x.when)}</p><div class="in-entry">${esc(x.entry).replace(/\n/g, '<br>')}</div><p class="hint">Nur für dich zum Lesen. Der Eintrag wird nicht gespeichert, und ${n} weiß nichts von ihm.</p>${go('Neu schreiben')}`
      : `<p class="hint">Wie sieht ${n} den heutigen Tag? Das Sprachmodell schreibt aus dem, was heute wirklich war, einen kurzen Eintrag. Geheimnisse verrät er nicht.</p>${go('📔 Eintrag schreiben lassen')}${x?.error ? `<p class="err">${esc(x.error)}</p>` : ''}`);
  },
  drawDiary() { const el = this.on && $('#in-diary', this.el); if (el) el.innerHTML = this.diary(); },
  async write() {
    const me = this.id(), old = this.notes.get(me); if (old?.state === 'läuft') return;
    const x = { state: 'läuft', step: 'Einen Moment …' }; this.notes.set(me, x); this.drawDiary();
    try { x.id = (await post(this.url('/diary'), { person: this.who })).id; } catch (e) { this.notes.set(me, { ...old, state: '', error: e.message }); if (old?.entry) toast(e.message, 'err'); return this.drawDiary(); }
    const d = await this.wait(x.id, s => { if (x.step === s) return; x.step = s; const t = this.on && this.id() === me && $('.in-step', this.el); if (t) t.textContent = s; }, () => x.gone);
    this.notes.set(me, x.gone || d.error ? { ...old, state: '', error: x.gone ? '' : d.error } : d);
    if (d?.error && old?.entry) toast(d.error, 'err');
    if (this.on && this.id() === me) this.drawDiary();
  },
  /* Wartet auf einen Auftrag. gone(): Der Nutzer will ihn nicht mehr */
  async wait(id, step, gone) {
    for (let lost = 0; ;) {
      if (gone()) { del(`/api/chat/insight/work/${id}`).catch(() => {}); return null; }
      let d; try { d = await api(`/api/chat/insight/work/${id}`); lost = 0; } catch (e) { if (e.status === 400 || ++lost > 5) return { state: 'fehler', error: e.message }; }
      if (d && d.state !== 'läuft') return d;
      if (d) step(d.step);
      await sleep(500);
    }
  },

  // -------------------------------------------- Klicks
  async act(x, b) {
    const i = b.dataset.i, d = this.data, n = d.name;
    if (x === 'close') return this.back();
    if (x === 'tab') { this.tab = i; return this.draw(true); }
    if (x === 'who') return this.change(+i);
    if (x === 'edit') {
      if (!this.edit && !await ask(`Damit änderst du von außen, was ${n} weiß, fühlt und vorhat. Das kann die Geschichte zwischen euch verändern.\n\nJeder Eingriff steht danach unten in der Liste und lässt sich zurücknehmen.`, { title: 'Eingreifen?', ok: 'Eingreifen' })) return;
      this.edit = !this.edit; return this.on && this.draw();
    }
    if (x === 'goto') return this.goto(b.dataset.k, +i);
    if (x === 'card') return this.flip(i, b);
    if (x === 'diary') return this.write();
    if (x === 'stop') { const w = this.notes.get(this.id()); if (w) w.gone = true; return; }
    if (!this.edit) return;
    const fact = [...d.today.open, ...d.knows.facts].find(f => f.id === +i);
    if (x === 'fix' && fact) return this.fix(fact);
    if (x === 'forget' && fact) return await ask(`${n} vergisst das: „${fact.text}“\n\nIm Chat steht es weiterhin. Redet ihr wieder darüber, kann ${n} es neu lernen.`, { ok: 'Vergessen lassen' }) && this.go('vergessen', +i);
    if (x === 'calm') return this.go('stimmung', +i);
    if (x === 'off') return await ask(`Die Verabredung absagen? ${n} rechnet dann nicht mehr damit. Geschrieben wird dabei nichts, im Chat steht sie also noch.`, { ok: 'Absagen' }) && this.go('absagen', +i);
    if (x === 'peace') return await ask(`Den Streit beilegen? ${n} ist dann nicht mehr sauer, als hättet ihr euch ausgesprochen.`, { ok: 'Beilegen' }) && this.go('streit');
    if (x === 'undo') return this.go('zurück', +i);
  },
  async goto(k, id) {
    this.close();
    if (k !== CHAT.key) { CHAT.select(k); await CHAT.poll(true); }
    if (k === CHAT.key) CHAT.jumpTo(id);
  },
  async flip(ref, b) {
    const me = this.id(ref);
    if (this.seen.has(me)) this.seen.delete(me);
    else {
      b.disabled = true;
      try { const c = await api(this.url(`/card/${ref}?person=${this.who}`)); this.seen.set(me, c); } catch (e) { b.disabled = false; return toast(e.message, 'err'); }
    }
    if (this.on && this.id(ref) === me) this.draw();
  },
  /* Beim Öffnen: Karten, die schon offen lagen, frisch holen (eine eigene Figur kann inzwischen geändert sein) */
  async refresh() {
    const me = this.id(), all = [...this.data.secrets.cards, ...this.data.secrets.traits];
    for (const [k] of [...this.seen]) {
      if (!k.startsWith(me)) continue;
      const ref = k.slice(me.length); this.seen.delete(k);
      if (all.includes(ref)) try { const c = await api(`/api/chat/c/${me.split(':')[0]}/insight/card/${ref}?person=${me.split(':')[1]}`); this.seen.set(k, c); } catch { /* bleibt zugedeckt */ }
    }
    if (this.on && this.id() === me && this.tab === 'geheim') this.draw();
  },
  async go(what, id, text) {
    let r; try { r = await post(this.url('/change'), { person: this.who, what, id, text }); } catch (e) { toast(e.message, 'err'); if (e.status === 400 && what !== 'berichtigen') this.load(true); return null; }
    if (!r.work) await this.load(true);
    return r;
  },
  fix(f) {
    const n = this.data.name, el = modal(`<h2>Wissen berichtigen</h2><p class="hint">So steht es bei ${esc(n)}. Schreib den Satz so, wie er stimmt, mit deinem Namen statt „ich“.</p>
      <div data-guard><textarea id="in-text" rows="3" maxlength="200" data-noac spellcheck="true" lang="de">${esc(f.text)}</textarea></div>
      <p class="hint">Im Chat bleibt die alte Nachricht stehen. ${esc(n)} weiß es ab jetzt aber so, wie du es hier schreibst.</p>
      <div class="mk-acts"><button class="btn primary" id="in-go">So stimmt es</button><span class="hint" id="in-msg"></span></div>`), t = $('#in-text', el), b = $('#in-go', el), msg = $('#in-msg', el), gen = MODAL_GEN;
    t.focus(); t.setSelectionRange(t.value.length, t.value.length);
    const send = async () => {
      if (b.disabled) return;
      b.disabled = t.readOnly = true;
      const r = await this.go('berichtigen', f.id, t.value.trim()), open = () => gen === MODAL_GEN;
      if (r?.work) {
        const d = await this.wait(r.work, s => { if (open()) msg.textContent = s; }, () => !open());
        if (!d) return this.on && this.load();  // zu spät abgebrochen: vielleicht gilt es schon
        if (d.error) { toast(d.error, 'err'); msg.textContent = ''; b.disabled = t.readOnly = false; return; }
        if (this.on) await this.load(true);
      }
      if (!open()) return;
      if (r) closeModal(); else b.disabled = t.readOnly = false;
    };
    b.onclick = send; t.onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); send(); } };
  },
};
