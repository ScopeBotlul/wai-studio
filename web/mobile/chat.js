/* WAI Studio – Handy: Chat mit den Figuren (Server: app/chat/phone.py). Wird vor app.js geladen und nutzt dessen Helfer;
   los geht es erst mit Chat.perms(), wenn die Anmeldung steht und der Chat am PC fürs Handy eingeschaltet ist.
   Der Verlauf steht nur auf dem PC. Auf dem Handy liegen höchstens Texte, die noch nicht hinausgegangen sind, und
   angefangene Nachrichten – beides ist nach dem Abmelden weg. Bilder hält nur die offene Seite. Neue Chats, Gruppen und Geschichten,
   Profilbilder und Bilder zur Szene entstehen am PC. */
const Chat = {
  FAST: 700, OPEN: 3000, REST: 30000,  // Abstand der Nachfragen: es läuft etwas / Chat oder Liste offen / nur die Zahl am Tab
  WAIT: 10000,  // PC im Standby oder Funkloch: So lange darf eine Antwort ausbleiben, sonst hinge der Browser minutenlang daran
  TICK: '<svg viewBox="0 0 12 10" aria-hidden="true"><path d="M1 5.5 4.2 8.6 11 1.4"/></svg>',
  data: null, k: null, v: null, msgs: [], out: [], reply: null, want: null, pics: new Map(), todo: [], loads: 0, deep: 0, gen: 0, busyUntil: 0, typedAt: 0, lost: false, live: false, built: false,

  // ============================================================ Erlaubnis, Öffnen, Abmelden
  /* Bei jedem neuen Stand vom PC: Ist der Chat fürs Handy eingeschaltet? */
  perms() {
    const on = can('chat');
    $('#nav [data-tab=chat]').hidden = !on;
    this.pushRow();
    if (!on) { this.live = false; this.gen++; clearTimeout(this.timer); if (this.k) this.close(); if (tab === 'chat') show('gen'); return; }
    this.build();
    const first = !this.live;
    this.live = true;
    if (this.want) this.go(this.want); else if (first) this.poll();
  },
  /* Einen bestimmten Chat öffnen (angetippte Meldung). Vor der Anmeldung: merken */
  go(k) {
    if (!/^\w+\.\d+$/.test(k || '')) return;
    this.want = this.live && booted() ? null : k;
    if (this.want) return;
    if (tab !== 'chat') show('chat');
    this.open(k);
  },
  /* Abgemeldet, hier oder vom PC aus: nichts bleibt zurück, auch nichts Ungesendetes */
  forget() {
    [this.OUT, this.DRAFT].forEach(x => { try { localStorage.removeItem(x); } catch { /* gesperrt */ } });
    this.out = []; this.data = null; this.live = false; this.gen++;
    clearTimeout(this.timer); this.unload();
    if (!this.built) return;  // noch gar nicht angemeldet: Die angetippte Meldung bleibt gemerkt
    this.want = null;
    if (this.k) this.close();
    [$('#tab-chat'), $('#c-who'), $('#c-bar'), $('#c-lead'), $('#c-hits'), $('#c-cast')].forEach(e => { e.innerHTML = e._html = ''; });
    $('#c-in').value = ''; $('#c-badge').hidden = true;
  },

  // ============================================================ Gerüst
  build() {
    if (this.built) return;
    this.built = true;
    this.out = this.load(this.OUT, []);
    const svg = d => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
    $('#chat').innerHTML = `<header class="c-head"><button id="c-back" aria-label="Zurück">${svg('M15 5l-7 7 7 7')}</button><div class="c-who" id="c-who"></div>
        <button id="c-find-b" aria-label="Suchen">${svg('M10.500 4a6.500 6.500 0 1 0 0 13 6.500 6.500 0 0 0 0-13zM15.500 15.500 20 20')}</button><button id="c-end" class="btn small primary" hidden>Beenden</button><button id="c-more" aria-label="Mehr">${svg('M5 12h.01M12 12h.01M19 12h.01')}</button></header>
      <div class="c-lead" id="c-lead" hidden></div>
      <div class="c-find" id="c-find" hidden><div class="row tight"><input type="search" placeholder="In diesem Chat suchen" autocapitalize="off" autocorrect="off" enterkeyhint="search" aria-label="In diesem Chat suchen"><button class="btn">Fertig</button></div><div id="c-hits"></div></div>
      <div class="c-body"><div class="c-log" id="c-log"></div><button class="btn small" id="c-down" hidden></button></div>
      <div id="c-bar"></div>
      <div class="c-cast" id="c-cast" hidden></div>
      <div class="c-reply" id="c-reply" hidden></div>
      <div class="c-write" id="c-write"><textarea id="c-in" rows="1" placeholder="Nachricht" lang="de" aria-label="Nachricht"></textarea><button id="c-send" aria-label="Senden">${svg('M5 12h13M12 5.500 18.500 12 12 18.500')}</button></div>
      <div class="c-menu" id="c-menu" hidden><div></div></div>
      <div class="view" id="c-view" role="dialog" aria-label="Bild" hidden><div class="view-top"><button id="c-vx" aria-label="Schließen">✕</button><span id="c-vn"></span><button id="c-vdel" aria-label="Foto löschen">${svg('M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5')}</button></div><div class="view-img"><img alt=""></div></div>`;
    const inp = $('#c-in'), log = $('#c-log');
    $('#c-back').onclick = () => this.back();
    $('#c-more').onclick = () => this.more();
    $('#c-end').onclick = () => this.endMeet();
    $('#c-find-b').onclick = () => this.find($('#c-find').hidden);
    $('#c-find .btn').onclick = () => this.find(false);
    let wait;
    $('#c-find input').oninput = e => { clearTimeout(wait); wait = setTimeout(() => this.search(e.target.value), 250); };
    inp.oninput = () => {
      this.grow(); this.draft(inp.value);
      if (inp.value.trim() && Date.now() - this.typedAt > 1200) { this.typedAt = Date.now(); api(`/api/chat/c/${this.k}/typing`, {}).catch(() => {}); }
    };
    $('#c-send').onmousedown = e => e.preventDefault();  // Tastatur bleibt offen
    $('#c-send').onclick = () => this.send();
    $('#c-down').onclick = () => { if (this.msgs.length > 200) { this.fresh = this.goEnd = true; this.poll(); } else this.toEnd(); };
    log.onscroll = () => {
      if (log.scrollTop < 200 && this.v?.more && !this.loading) this.older();
      if (this.atEnd()) { $('#c-down').hidden = true; this.seen(); }
    };
    log.onclick = e => this.tap(e);
    $('#c-menu').onclick = e => { if (e.target.id === 'c-menu') this.shut(); };
    $('#c-vx').onclick = () => this.unpic();
    $('#c-vdel').onclick = () => { const m = this.msgs.find(x => x.id === this.picId); if (m) this.remove(m); else this.unpic(); };
    swipe($('#c-view .view-img'), d => { const all = this.album(), m = all[all.findIndex(x => x.id === this.picId) + d]; if (m) this.pic(m); }, () => this.unpic());
    // Tastatur auf oder zu, Eingabefeld gewachsen, Handy gedreht: Das Ende des Verlaufs bleibt in Sicht
    let high = 0, wide = 0, end = true;
    log.addEventListener('scroll', () => { end = this.atEnd(); }, { passive: true });
    new ResizeObserver(() => {
      const h = log.clientHeight, w = log.clientWidth;
      if (h && high && (w !== wide ? end : h !== high && log.scrollHeight - log.scrollTop - high < 80)) log.scrollTop = log.scrollHeight;
      high = h; wide = w;
    }).observe(log);
    $('#push-chat').onchange = e => Push.set({ chat: e.target.checked });
    ['#push-from', '#push-to'].forEach(s => { $(s).onchange = () => Push.set({ quiet: [+$('#push-from').value, +$('#push-to').value] }); });
    ['resize', 'scroll'].forEach(x => visualViewport?.addEventListener(x, () => this.fit()));
    addEventListener('online', () => { if (this.live) this.poll(); });
    addEventListener('popstate', () => this.popped());
  },
  /* So hoch wie der sichtbare Teil: Die Tastatur schiebt das Eingabefeld hoch und deckt nichts zu */
  fit() {
    const vv = window.visualViewport, el = $('#chat');
    if (!vv || el.hidden || vv.scale > 1.01) return;
    el.style.height = vv.height + 'px'; el.style.top = vv.offsetTop + 'px';
    el.classList.toggle('kb', innerHeight - vv.height > 120);
  },

  // ============================================================ „Zurück“ am Handy
  /* Es schließt zuerst, was obenauf liegt (Nachfrage, Auswahl, Bild, Suche), dann das Gespräch. Jede Schicht legt dafür beim Öffnen einen
     Eintrag in den Verlauf (o: die wievielte sie ist). Anders geschlossen lässt sie ihn liegen: Die nächste nimmt ihn, „Zurück“ überspringt ihn. */
  tops() { return ['#ask', '#c-menu', '#c-view', '#c-find'].filter(s => !$(s).hidden); },
  layer() { const n = this.tops().length; if (this.k && (history.state?.o || 0) < n) history.pushState({ c: this.k, o: this.deep = n }, ''); },
  popped() {
    const s = history.state, o = s?.o || 0, was = this.deep;
    if (!s?.c) { if (this.k) this.close(); return; }
    if (!this.k) return history.replaceState(null, '');  // „Vorwärts“ öffnet nichts, sonst bräuchte es danach zweimal „Zurück“
    this.deep = o;
    if (o >= was) return;
    if (this.tops().length <= o) return history.back();
    const shut = { '#ask': () => $('#ask-no').click(), '#c-menu': () => this.shut(), '#c-view': () => this.unpic(), '#c-find': () => this.find(false) };
    for (let t; (t = this.tops()).length > o;) shut[t[0]]();
  },
  /* Nachfrage im Gespräch */
  sure(...a) { const p = ask(...a); this.layer(); return p; },
  grow() { const i = $('#c-in'); i.style.height = 'auto'; i.style.height = Math.min(140, i.scrollHeight + 2) + 'px'; },

  // ============================================================ Was nur auf dem Handy liegt
  OUT: 'wai-chat-out', DRAFT: 'wai-chat-draft',
  load(id, empty) { try { return JSON.parse(localStorage.getItem(id)) || empty; } catch { return empty; } },
  keep(id, x, some) { try { if (some) localStorage.setItem(id, JSON.stringify(x)); else localStorage.removeItem(id); } catch { /* voll oder gesperrt */ } },
  store() { const l = this.out.filter(p => !p.done); this.keep(this.OUT, l, l.length); },
  draft(t, k = this.k) {
    const all = this.load(this.DRAFT, {});
    if (t === undefined) return all[k] || '';
    if (t) all[k] = t; else delete all[k];
    this.keep(this.DRAFT, all, Object.keys(all).length);
  },

  /* Angefangenes zu Chats, die am PC gelöscht wurden, verschwindet auch hier. Szenen stehen in keiner Liste, bei ihnen weiß nur der Server, ob es sie noch gibt */
  async stale(d) {
    const there = new Set(d.chats.map(c => c.key)), of = k => k.split(' ')[0];
    for (const k of new Set(Object.keys(this.load(this.DRAFT, {})).map(of))) {
      if (there.has(k) || this.asked[k] === d.chats.length) continue;
      this.asked[k] = d.chats.length;  // einmal genügt, bis sich an der Liste etwas ändert
      try { await api(`/api/chat/c/${k}`, undefined, this.WAIT); } catch (e) {
        if (e.status !== 404) { if (e.offline) delete this.asked[k]; continue; }
        Object.keys(this.load(this.DRAFT, {})).filter(x => of(x) === k).forEach(x => this.draft('', x));
      }
    }
  },
  asked: {},

  // ============================================================ Neues holen
  /* Im Hintergrund fragt nichts nach; beim Zurückkommen geht es hier weiter (resume in app.js) */
  wake() { if (this.live) this.poll(); },
  async poll() {
    clearTimeout(this.timer);
    const me = ++this.gen;
    if (document.hidden || !booted() || !can('chat')) return;
    let ms;
    try {
      ms = await (this.k ? this.look(me) : this.list(me));
      if (this.lost) { this.lost = false; this.bar(); this.draw(); }
      this.flush();
    } catch (e) {
      if (me !== this.gen || e.status === 401) return;
      if (e.status === 403) { await refresh(); if (me !== this.gen) return; }  // wirklich ausgeschaltet? Dann hat perms() hier schon alles beendet
      else if (e.status === 404 && this.k) { toast('Diesen Chat gibt es nicht mehr.'); return this.close(); }
      else if (!this.lost) { this.lost = true; this.bar(); this.draw(); }
      if (!this.k) Off.look();
      ms = this.OPEN;
    }
    if (me === this.gen && !document.hidden) this.timer = setTimeout(() => this.poll(), ms);
  },
  async list(me) {
    const d = await api('/api/chat', undefined, this.WAIT);
    if (me === this.gen) { this.data = d; this.drawList(); this.stale(d); }
    return tab === 'chat' ? this.OPEN : this.REST;
  },
  async look(me) {
    const k = this.k, old = this.v, all = this.fresh || !old, top = this.msgs[0]?.id, sent = this.out.filter(p => p.done);  // was erst jetzt hinausgeht, fehlt in dieser Antwort vielleicht noch
    const since = !all && top && !(this.msgs.length > 200 && this.atEnd()) ? '&since=' + top : '';
    const v = await api(`/api/chat/c/${k}?tag=${all ? '' : encodeURIComponent(old.tag || '')}${since}`, undefined, this.WAIT);
    if (me !== this.gen) return 0;
    if (!v.same && top !== this.msgs[0]?.id) return 0;  // inzwischen an eine andere Stelle gesprungen: diese Antwort passt nicht mehr
    const end = !old || this.goEnd || this.atEnd(), had = this.last()?.id || 0;
    this.fresh = this.goEnd = false;
    if (v.same) this.v = { ...old, ...v };
    else {
      const pics = new Set(v.messages.map(m => m.picture?.url));  // Gelöschtes auch hier vergessen
      this.msgs.forEach(m => { if (m.picture && !pics.has(m.picture.url)) this.unload(m.picture.url + '/klein'); });
      this.msgs = v.messages; this.v = v;
      const there = new Set(v.messages.map(m => m.uuid));  // angekommen, auch wenn die Bestätigung verloren ging
      this.out = this.out.filter(p => !there.has(p.uuid) && !(p.k === k && sent.includes(p)));
      this.store();
      if (this.reply && this.reply.id >= (this.msgs[0]?.id ?? 0) && !this.msgs.some(m => m.id === this.reply.id)) this.setReply(null);  // gelöscht
    }
    this.draw(end); this.head(); this.bar(); this.seen();
    if (!end && this.last()?.id > had && !this.last().me) this.down('↓ Neue Nachrichten');
    return v.typing || v.busy || Date.now() < this.busyUntil ? this.FAST : this.OPEN;
  },
  async older() {
    if (!this.msgs.length) return;
    this.loading = true;
    const k = this.k, log = $('#c-log'), first = this.msgs[0].id;
    try {
      const v = await api(`/api/chat/c/${k}?before=${first}`, undefined, this.WAIT);
      if (k === this.k && this.msgs[0]?.id === first) {
        const rest = log.scrollHeight - log.scrollTop;
        this.msgs = [...v.messages, ...this.msgs]; this.v.more = v.more; this.draw(); log.scrollTop = log.scrollHeight - rest;
      }
    } catch { /* beim nächsten Blättern wieder */ }
    this.loading = false;
  },
  last() { return this.msgs[this.msgs.length - 1]; },
  atEnd() { const l = $('#c-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 80; },
  toEnd() { const l = $('#c-log'); l.scrollTop = l.scrollHeight; $('#c-down').hidden = true; this.seen(); },
  down(t) { $('#c-down').textContent = t; $('#c-down').hidden = false; },
  seen() {
    const m = this.last(), k = this.k;
    if (!m || !this.v?.unread || this.seenId === m.id || document.hidden || !this.atEnd()) return;
    this.seenId = m.id;
    api(`/api/chat/c/${k}/seen`, { id: m.id }).then(() => this.clear(k)).catch(() => { this.seenId = null; });
  },
  /* Die Meldung zu diesem Chat ist erledigt */
  async clear(k) {
    try { (await (await navigator.serviceWorker.getRegistration()).getNotifications({ tag: 'chat-' + k })).forEach(n => n.close()); } catch { /* gibt es hier nicht */ }
  },

  // ============================================================ Liste
  hue: name => [...(name || '?')].reduce((s, c) => (s * 31 + c.codePointAt(0)) % 360, 7),
  /* Der Buchstabe steht darunter, bis das Bild da ist */
  face(name, pic) { return `<span class="c-av" style="--av:${this.hue(name)}">${esc([...(name || '?')][0].toUpperCase())}${pic ? `<img data-pic="${esc(pic)}" alt="">` : ''}</span>`; },
  pair(names, pics = []) { return names.length < 2 ? this.face(names[0], pics[0]) : `<span class="c-two">${names.slice(0, 2).map((n, i) => this.face(n, pics[i])).join('')}</span>`; },
  when(t) {
    const d = new Date(t * 1000), n = new Date(), day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(), ago = Math.round((day(n) - day(d)) / 864e5);
    return ago <= 0 ? d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }) : ago === 1 ? 'Gestern' : d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' });
  },
  drawList() {
    const d = this.data, n = d.unread, b = $('#c-badge');
    b.textContent = n > 99 ? '99+' : n; b.hidden = !n;
    const item = c => {
      const p = this.out.filter(x => x.k === c.key && !x.done).pop();
      const text = p ? `<em>Noch nicht gesendet:</em> ${esc(p.text)}` : c.typing ? '<i>schreibt …</i>' : c.last ? (c.last.me ? 'Du: ' : c.names.length > 1 && c.last.who ? esc(c.last.who) + ': ' : '') + esc(c.last.text) : esc(c.about);
      return `<button class="c-item${c.unread ? ' new' : ''}" data-k="${esc(c.key)}">${c.names.length > 1 ? this.pair(c.names, c.pictures) : this.face(c.title, c.picture)}<span class="c-t"><b>${esc(c.title)}</b><small>${text}</small></span>
        <span class="c-r"><small>${c.last ? this.when(c.at) : ''}</small>${c.unread ? `<b class="c-n">${c.unread}</b>` : ''}</span></button>`;
    };
    const life = d.chats.filter(c => c.mode !== 'rollenspiel'), tales = d.chats.filter(c => c.mode === 'rollenspiel');
    const say = d.blocked ? esc(d.blocked) : !d.me ? 'Den Chat richtest du einmal am PC ein: dort in WAI Studio auf „Chat“ klicken. Danach schreibst du auch hier.'
      : !d.ready ? 'Am PC fehlt noch das Sprachmodell (Update-Center → Chat). Bis dahin antwortet niemand.'
      : d.unchecked ? 'Eingelesene Chats erscheinen hier, sobald sie geprüft sind. Das geschieht, wenn du am PC darin schreibst.' : '';
    const h = (say ? `<div class="card c-say">${say}</div>` : '') + (life.length ? '<h2>Alltag</h2>' + life.map(item).join('') : '') + (tales.length ? '<h2>Rollenspiel</h2>' + tales.map(item).join('') : '')
      + (d.me ? '<p class="hint center">Neue Chats, Gruppen und Geschichten legst du am PC an. Alle Figuren sind erfunden.</p>' : '');
    const el = $('#tab-chat');
    if (el._html === h && el.innerHTML) return this.hang();
    el._html = h; el.innerHTML = h; this.hang();
    $$('.c-item', el).forEach(x => { x.onclick = () => this.open(x.dataset.k); });
  },

  // ============================================================ Gespräch öffnen und schließen
  open(k) {
    const inside = !!this.k;
    if (this.k !== k) { this.v = null; this.msgs = []; this.seenId = null; this.fresh = false; const l = $('#c-log'); l.innerHTML = l._html = ''; $('#c-down').hidden = true; this.find(false); this.shut(); this.unpic(); }
    this.k = k;
    if (inside) history.replaceState({ ...history.state, c: k }, ''); else { this.flow = document.body.style.overflow; document.body.style.overflow = 'hidden'; this.deep = 0; history.pushState({ c: k }, ''); }  // „Zurück“ am Handy schließt nur das Gespräch
    $('#chat').hidden = false; this.fit();
    $('#c-in').value = this.draft(); this.grow(); this.setReply(null);
    this.goEnd = true; this.head(); this.bar(); this.draw(true);
    this.clear(k); this.poll();
  },
  back() { if (history.state?.c) history.back(); else this.close(); },
  close() {
    this.setReply(null); this.find(false); this.shut(); this.unpic();
    this.k = this.v = null; this.msgs = []; this.deep = 0;
    if (history.state?.c) history.replaceState(null, '');
    document.activeElement?.blur();
    $('#chat').hidden = true; $('#c-log').innerHTML = $('#c-log')._html = ''; document.body.style.overflow = this.flow || '';
    this.poll();
  },

  // ============================================================ Gespräch zeichnen
  tale() { return this.v?.mode === 'rollenspiel'; },
  there() { return this.v?.people?.filter(p => !p.gone) || []; },
  person(id) { return this.v.people?.find(p => p.id === id) || this.v.person; },
  by(m) { return m.me ? 'Du' : this.person(m.who).name; },
  first: n => n.split(' ')[0],
  title() {
    const v = this.v, p = this.there();
    return v.meet ? `Treffen mit ${p.map(x => this.first(x.name)).join(' und ')}` : v.title || (p.length > 1 ? p.map(x => this.first(x.name)).join(', ') : v.person.name);
  },
  day(t) {
    const d = new Date(t * 1000), n = new Date((this.v.clock?.now || Date.now() / 1000) * 1000), z = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(), diff = Math.round((z(n) - z(d)) / 864e5);
    return diff === 0 ? 'Heute' : diff === 1 ? 'Gestern' : d.toLocaleDateString('de-DE', { weekday: 'long', day: 'numeric', month: 'long', ...(d.getFullYear() !== n.getFullYear() ? { year: 'numeric' } : {}) });
  },
  /* Erzählung gedämpft, Gesprochenes hell (wie am PC) */
  story: t => t.split(/\n+/).map(p => '<p>' + esc(p).replace(/„[^“]*“?|&quot;.*?&quot;/g, s => `<span class="c-said">${s}</span>`) + '</p>').join(''),
  draw(end) {
    const v = this.v, log = $('#c-log');
    if (!this.k) return;
    const tale = this.tale(), group = v?.group, lines = t => esc(t).replace(/\n/g, '<br>'), mid = (t, c = '') => `<div class="c-mitte ${c}"><span>${t}</span></div>`;
    const final = this.msgs.filter(m => m.kind === 'text').pop(), out = this.out.filter(p => p.k === this.k);
    let h = '', day = '', prev = null;
    if (!v) h = mid(this.lost ? 'Der Verlauf ist da, sobald der PC wieder antwortet.' : 'Lade …');
    else if (v.more) h = mid('Ältere Nachrichten werden geladen …');
    else if (tale) h = `<div class="c-begin"><b>${esc(this.title())}</b><p>${esc(v.scene)}</p></div>`;
    else h = `<div class="c-begin">${group ? this.pair(this.there().map(p => p.name), this.there().map(p => p.picture)) : this.face(v.person.name, v.person.picture)}<b>${esc(this.title())}</b><p>${group ? `Hier lesen alle mit: ${esc(this.there().map(p => p.name).join(', '))} und du.` : esc(v.person.start)}</p></div>`;
    for (const m of this.msgs) {
      if (!tale && this.day(m.at) !== day) { day = this.day(m.at); prev = null; h += mid(esc(day)); }
      if (m.kind === 'zeit') { h += mid('⏩ ' + esc(m.text)); prev = null; continue; }
      if (m.meet) { h += this.met(m); prev = null; continue; }
      if (m.kind === 'hinweis') { h += mid(esc(m.text)); prev = null; continue; }
      if (m.kind === 'gelesen') { h += '<div class="c-read">gelesen</div>'; prev = null; continue; }
      const pic = m.kind === 'video' ? '<i class="c-none">🎬 Video, am PC zu sehen</i>' : m.picture || m.kind === 'bild' ? this.shot(m.picture) : '';
      if (tale) {
        h += `<div class="c-row tale${m.me ? ' me' : ''}${v.busy?.again === m.id ? ' stale' : ''}" data-id="${m.id}"><div class="c-b"><div class="c-name" style="--av:${this.hue(this.by(m))}">${esc(this.by(m))}${m.edited ? ' <small>geändert</small>' : ''}</div>${this.story(m.text)}${pic}</div></div>` + this.worry(m.help);
        continue;
      }
      const joined = prev && prev.who === m.who && m.at - prev.at < 180, face = group && !m.me; prev = m;
      h += `<div class="c-row${m.me ? ' me' : ''}${joined ? ' joined' : ''}${m.react ? ' marked' : ''}" data-id="${m.id}">${face ? joined ? '<span class="c-av gap"></span>' : this.face(this.by(m), this.person(m.who).picture) : ''}<div class="c-b${m.kind === 'bild' ? ' shot' : ''}${m.kind === 'text' && !m.reply && EMOJI.big(m.text) ? ' jumbo' : ''}">${face && !joined ? `<div class="c-name" style="--av:${this.hue(this.by(m))}">${esc(this.by(m))}</div>` : ''}${
        m.reply ? `<div class="c-q" data-a="goto" data-to="${m.reply.id}">${m.reply.id ? `<b>${esc(this.by(m.reply))}</b> ` : ''}${esc(m.reply.text)}</div>` : ''}${pic}${lines(m.text)}<span class="c-time">${new Date(m.at * 1000).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })}${
        m.me ? `<i class="${m.id <= v.seen ? 'on' : ''}" aria-label="${m.id <= v.seen ? 'Gelesen' : 'Zugestellt'}">${this.TICK}${m.id <= v.seen ? this.TICK : ''}</i>` : ''}</span>${EMOJI.chips(m, r => this.by(r), 'c-marks')}</div></div>` + this.worry(m.help);
      if (m.help) prev = null;
    }
    for (const p of out) h += `<div class="c-row me${tale ? ' tale' : p === out[0] ? '' : ' joined'}"><div class="c-b wait">${tale ? this.story(p.text) : lines(p.text)}<span class="c-time">${p.error ? '' : this.lost ? 'wartet auf Verbindung' : 'wird gesendet …'}</span></div></div>`
      + (p.error ? `<div class="c-mitte err">${esc(p.error)}<div class="row"><button class="btn small" data-a="${p.refused ? 'edit' : 'again'}" data-u="${esc(p.uuid)}">${p.refused ? 'Bearbeiten' : 'Nochmal senden'}</button><button class="btn small" data-a="drop" data-u="${esc(p.uuid)}">Verwerfen</button></div></div>` : '');
    if (v) {
      const s = v.status, still = v.typing || v.busy, f = v.photo;
      if (tale ? still && !v.busy?.again : v.typing) {
        const w = tale ? this.v.people?.find(p => p.id === v.busy?.who) : group && this.person(v.writer);
        h += `<div class="c-row">${w ? this.face(w.name, w.picture) : ''}<div class="c-b c-dots" aria-label="schreibt"><i></i><i></i><i></i></div></div>`;
      }
      if (tale && !still && !s && !out.length && !v.meet?.ended) h += this.tools(final);
      if (s) h += `<div class="c-mitte${s.state === 'fehler' ? ' err' : ''}">${esc(s.text)}<div class="row">${s.again && s.state === 'fehler' ? '<button class="btn small" data-a="retry">Nochmal versuchen</button>' : ''}<button class="btn small" data-a="skip">${s.state === 'fehler' ? 'Ausblenden' : 'Nicht mehr warten'}</button></div></div>`;
      if (!tale && !still && !s && !out.length && !this.msgs.some(m => !['zeit', 'gelesen', 'hinweis'].includes(m.kind))) h += `<div class="c-mitte"><button class="btn small" data-a="first">${group ? 'Die anderen anfangen lassen' : esc(v.person.name) + ' zuerst schreiben lassen'}</button></div>`;
      if (f?.wait || f?.oops) h += mid(f.wait ? `${f.wait.kind === 'foto' ? '📷' : '🎨'} ${esc(f.wait.text)}` : esc(f.oops), 'c-photo');
    }
    if (log._html !== h) { const top = log.scrollTop; log._html = h; log.innerHTML = h; if (!end) log.scrollTop = top; }
    if (end) log.scrollTop = log.scrollHeight;
    this.hang();
  },
  /* Eine Nachricht klingt nach echter Not: Hier steht, welche Menschen jetzt zuhören. Antippen ruft an */
  worry(h) {
    return !h ? '' : `<section class="c-help" aria-label="Hilfe"><b>${esc(h.title)}</b><p>${esc(h.text)}</p>${h.contacts.map(c => `<a href="tel:${c.number.replace(/\D/g, '')}"><strong>📞 ${esc(c.number)}</strong><span>${esc(c.name)}</span><small>${esc(c.about)}</small></a>`).join('')}<button class="btn small" data-a="helped">Ausblenden</button></section>`;
  },
  /* Rollenspiel, unter dem letzten Beitrag: Fassungen, Nochmal, Weiter */
  tools(m) {
    if (!m) return '<div class="c-mitte"><button class="btn small" data-a="on">Geschichte beginnen lassen</button></div>';
    const x = this.v.versions?.id === m.id ? this.v.versions : null;
    return `<div class="c-tools" data-id="${m.id}">${m.me ? '' : (x ? `<button class="btn small" data-a="version" data-n="${x.n - 1}" ${x.n <= 1 ? 'disabled' : ''} aria-label="Vorige Fassung">‹</button><span>${x.n} / ${x.of}</span><button class="btn small" data-a="version" data-n="${x.n + 1}" ${x.n >= x.of ? 'disabled' : ''} aria-label="Nächste Fassung">›</button>` : '')
      + '<button class="btn small" data-a="anew">↻ Nochmal</button>'}${this.v.group ? '' : `<button class="btn small" data-a="on">▶ ${m.me ? 'Antworten lassen' : 'Weiter'}</button>`}</div>`;
  },
  met(m) {
    const x = m.meet;
    return `<div class="c-meet" data-id="${m.id}"><b>🤝 ${x.how === 'ausfall' ? 'Treffen ausgefallen' : 'Ihr habt euch getroffen'}</b><small>${esc(x.when)} · ${esc(x.title)}</small>${x.how === 'erzählt' ? `<p>${esc(m.text).replace(/\n/g, '<br>')}</p>` : ''}${x.scene ? `<button class="btn small" data-a="scene" data-k="${esc(x.scene)}">Szene lesen</button>` : ''}</div>`;
  },
  head() {
    const v = this.v, c = this.data?.chats.find(x => x.key === this.k), put = (el, h) => { if (el._html !== h) { el._html = h; el.innerHTML = h; } };
    const there = this.there(), names = v ? there.length > 1 ? there.map(p => p.name) : [v.meet ? v.person.name : this.title()] : c ? c.names.length > 1 ? c.names : [c.title] : [];
    const pics = v ? there.length > 1 ? there.map(p => p.picture) : [v.person.picture] : c?.names.length > 1 ? c.pictures : [c?.picture];
    const writes = v && there.length > 1 && (this.tale() ? v.busy?.who : v.writer), who = writes && v.people.find(p => p.id === writes);
    const about = !v ? c?.about || '' : v.meet ? v.meet.when : v.group && !v.title ? 'Gruppe' : there.length > 1 ? there.map(p => p.name).join(', ') : v.person.about;
    put($('#c-who'), names.length ? `${this.pair(names, pics)}<div class="c-t"><b>${esc(v ? this.title() : c.title)}</b><small>${v?.typing ? `<i>${who ? esc(this.first(who.name)) + ' ' : ''}schreibt …</i>` : esc(about)}</small></div>` : '');
    this.hang();
    const ahead = v && !this.tale() && v.clock.lead > 60, on = !!v?.meet && !v.meet.ended;
    $('#c-lead').hidden = !ahead; if (ahead) $('#c-lead').textContent = `⏩ Hier ist es ${v.clock.label}`;
    $('#c-end').hidden = !on; $('#c-find-b').hidden = on; $('#c-more').hidden = !v || (this.tale() && !on);
    $('#c-write').hidden = !!v?.meet?.ended;
    $('#c-in').placeholder = this.tale() ? 'Was tust oder sagst du?' : 'Nachricht';
    // Rollenspiel mit mehreren: Wer ist als Nächstes dran?
    const cast = $('#c-cast'), more = this.tale() && v.group && !v.meet?.ended, off = v?.busy || v?.typing ? 'disabled' : '';
    cast.hidden = !more;
    put(cast, more ? `<span>Weiter mit</span>${there.map(p => `<button class="btn small" data-who="${p.id}" ${off}>${esc(this.first(p.name))}</button>`).join('')}<button class="btn small" data-n="1" ${off}>Egal wer</button><button class="btn small" data-n="4" ${off}>👀 Zuschauen</button>` : '');
    $$('button', cast).forEach(b => { b.onclick = () => this.act('on', b.dataset.who ? { who: +b.dataset.who } : { n: +b.dataset.n }); });
  },
  /* Zeilen über dem Eingabefeld: keine Verbindung, gelöscht, Treffen, Pause */
  bar() {
    const v = this.v, n = v?.undo, l = [], el = $('#c-bar');
    if (!this.built) return;
    if (this.lost) l.push('<span class="err">Keine Verbindung zum PC. Was du schreibst, geht hinaus, sobald sie wieder da ist.</span>');
    if (n) l.push(`<span>${n === 1 ? 'Nachricht' : n + ' Nachrichten'} gelöscht. Nach zehn Minuten ist das endgültig.</span><button class="btn small" data-b="undo">Rückgängig</button>`);
    if (v?.meet?.ended) l.push('<span>Dieses Treffen ist vorbei.</span><button class="btn small" data-b="home">Zurück zum Chat</button>');
    else if (v?.meeting) l.push('<span>🤝 Euer Treffen läuft gerade.</span><button class="btn small primary" data-b="scene">Zur Szene</button>');
    else if (v?.due) l.push(`<span class="all">🤝 <b>${esc(v.due.when)}</b> · ${esc(v.due.title)}</span><button class="btn small primary" data-b="play">Als Szene spielen</button><button class="btn small" data-b="tell">Danach erzählen</button><button class="btn small" data-b="off">Ausgefallen</button>`);
    if (v?.paused) l.push(`<span>${v.group ? 'Gruppe pausiert. Hier schreibt erst wieder jemand, wenn du schreibst.' : `Kontakt pausiert. ${esc(v.person.name)} schreibt dir erst wieder, wenn du schreibst.`}</span><button class="btn small" data-b="on">Rückgängig</button>`);
    const h = l.map(x => `<div class="c-line">${x}</div>`).join('');
    if (el._html === h) return;
    el._html = h; el.innerHTML = h;
    const go = { undo: () => this.act('undo'), home: () => this.open(this.v.meet.home), scene: () => this.open(this.v.meeting), play: () => this.meet({ how: 'szene' }), tell: () => this.tell(), on: () => this.act('options', { pause: false }),
      off: async () => { if (await this.sure('Ist das Treffen ausgefallen? Es zählt dann als nicht passiert.', 'Ausgefallen', 'primary')) this.meet({ how: 'ausfall' }); } };
    $$('[data-b]', el).forEach(b => { b.onclick = go[b.dataset.b]; });
  },

  // ============================================================ Schreiben. Ohne Netz bleibt der Text hier und geht später der Reihe nach hinaus.
  setReply(m) {
    const el = $('#c-reply');
    this.reply = m; el.hidden = !m;
    el.innerHTML = m ? `<div class="c-q"><b>${esc(this.by(m))}</b> ${esc(m.text.slice(0, 160))}</div><button aria-label="Doch nicht antworten">✕</button>` : '';
    if (m) $('button', el).onclick = () => this.setReply(null);
  },
  send() {
    const inp = $('#c-in'), text = inp.value.trim(), n = [...text].length;
    if (!text || !this.k) return;
    if (n > 2000) return toast(`Die Nachricht ist zu lang: ${n} Zeichen, höchstens 2000 gehen.`, true);
    const reply = this.reply?.id;
    inp.value = ''; this.draft(''); this.grow(); this.setReply(null);
    this.put(text, reply);
  },
  put(text, reply = null) {
    // getRandomValues gibt es auch ohne HTTPS. Dieselbe Kennung zählt am PC nur einmal, auch wenn der Text zweimal ankommt
    const uuid = [...crypto.getRandomValues(new Uint8Array(12))].map(b => b.toString(16).padStart(2, '0')).join('');
    this.out.push({ uuid, k: this.k, text, reply }); this.store();
    this.draw(true); this.flush();
  },
  async flush() {
    if (this.sending || !this.live) return;
    this.sending = true;
    let p, went = false;
    while (this.live && (p = this.out.find(x => !x.done && !x.error))) {
      try {
        if (!await api(`/api/chat/c/${p.k}/send`, { text: p.text, uuid: p.uuid, reply: p.reply }, this.WAIT)) throw { offline: true };  // das war nicht der PC (Anmeldeseite eines WLANs) oder die Antwort riss ab: noch einmal
        p.done = went = true; this.busyUntil = Date.now() + 15000;
      } catch (e) {
        if (e.offline) { this.lost = true; break; }  // bleibt liegen, die nächste Nachfrage versucht es wieder
        if (e.status === 401) break;
        if (e.status === 403) { refresh(); break; }
        if (e.status === 404) { this.out = this.out.filter(x => x !== p); toast(e.message, true); }  // Den Chat gibt es nicht mehr: Hier käme man an den Text nie wieder heran
        p.error = e.message; p.refused = e.status === 400;
      }
      this.store();
    }
    this.sending = false;
    if (!this.live) return;
    if (this.k) { this.bar(); this.draw(this.atEnd()); }
    if (went) this.poll();
  },
  async act(what, body = {}) {
    let r = null;
    try { r = await api(`/api/chat/c/${this.k}/${what}`, body); this.busyUntil = Date.now() + 8000; } catch (e) { fail(e); }
    if (this.v) this.v.tag = '';
    this.poll();
    return r;
  },

  // ============================================================ Antippen: Aktionen zu einer Nachricht
  tap(e) {
    const b = e.target.closest('[data-a]'), id = +e.target.closest('[data-id]')?.dataset.id, m = this.msgs.find(x => x.id === id);
    if (!b) { if (m && !String(getSelection())) this.actions(m); return; }
    const a = b.dataset.a, p = this.out.find(x => x.uuid === b.dataset.u);
    if (a === 'goto') this.jumpTo(+b.dataset.to);
    if (a === 'mark' && m) { if (m.me) this.actions(m); else this.mark(m, b.dataset.e); }
    if (a === 'scene') this.open(b.dataset.k);
    if (a === 'pic' && m) this.pic(m);
    if (a === 'first') { if (this.v.group) this.watch({ n: 2 }); else this.act('first'); }
    if (a === 'retry' || a === 'skip' || a === 'on' || a === 'helped') this.act(a);
    if (a === 'anew') this.act('again');
    if (a === 'version') this.act('version', { id, n: +b.dataset.n });
    if (a === 'again' && p) { p.error = null; this.store(); this.draw(true); this.flush(); }
    if ((a === 'drop' || a === 'edit') && p) {
      this.out = this.out.filter(x => x !== p); this.store();
      if (a === 'edit') { const i = $('#c-in'); i.value = [p.text, i.value.trim()].filter(Boolean).join('\n'); this.draft(i.value); this.grow(); this.setReply(this.msgs.find(x => x.id === p.reply) || null); i.focus(); }
      this.draw();
    }
  },
  actions(m) {
    const ended = this.v.meet?.ended, items = [];
    if (m.kind === 'text' && !this.tale()) items.push(['↩ Antworten', () => { this.setReply(m); $('#c-in').focus(); }]);
    if (m.text && navigator.clipboard) items.push(['⧉ Kopieren', () => navigator.clipboard.writeText(m.text).then(() => toast('Kopiert'), () => toast('Kopieren ging nicht', true))]);
    if (!ended) items.push(['🗑 Löschen', () => this.remove(m), 'danger']);
    if (!items.length) return;
    this.menu(m.text.length > 90 ? m.text.slice(0, 90) + ' …' : m.text || 'Foto', items);
    if (m.me || ended || this.tale() || !['text', 'bild'].includes(m.kind)) return;
    const now = m.react?.find(r => r.me)?.mark, row = document.createElement('div'); row.className = 'c-quick';
    row.innerHTML = [...new Set([...(now ? [now] : []), ...EMOJI.QUICK, '😍', '🥰', '😊', '😅', '😭', '😡', '🤔', '🙄', '😎', '🔥', '🎉', '👏', '💪', '🤗'])].map(e => `<button data-e="${esc(e)}" class="${e === now ? 'on' : ''}" aria-label="Mit ${esc(e)} reagieren">${esc(e)}</button>`).join('');
    row.onclick = e => { const b = e.target.closest('button'); if (b) { this.shut(); this.mark(m, b.dataset.e); } };
    $('#c-menu > div').prepend(row);
  },
  /* Reaktion setzen. Dieselbe noch einmal nimmt sie weg */
  mark(m, e) { this.act('react', { id: m.id, mark: m.react?.some(r => r.me && r.mark === e) ? '' : e }); },
  async remove(m) {
    const more = !m.me || this.tale() ? '' : this.v.group ? ' Die anderen wissen dann auch nicht mehr, was darin stand.' : ` ${this.v.person.name} weiß dann auch nicht mehr, was darin stand.`;
    if (!await this.sure(m.kind === 'bild' ? 'Dieses Foto löschen? Zehn Minuten lang geht noch „Rückgängig“, danach ist auch die Datei weg.'
      : m.meet ? 'Diesen Eintrag löschen? Dann hat es das Treffen nie gegeben, und niemand erinnert sich daran.' : 'Diese Nachricht löschen?' + more, 'Löschen')) return;
    this.unpic(); this.act('remove', { ids: [m.id] });
  },
  /* Auswahl von unten: [Text, Aktion, Art?, kleiner Zusatz?] */
  menu(title, items, foot = '') {
    const box = $('#c-menu > div');
    box.innerHTML = `<p class="hint">${esc(title)}</p>${items.map(([t, , kind, sub], i) => `<button class="${kind || ''}" data-i="${i}">${esc(t)}${sub ? `<small>${esc(sub)}</small>` : ''}</button>`).join('')}${foot ? `<p class="hint">${esc(foot)}</p>` : ''}<button class="no">Abbrechen</button>`;
    $$('button', box).forEach(b => { b.onclick = () => { this.shut(); items[+(b.dataset.i ?? -1)]?.[1](); }; });
    document.activeElement?.blur();
    $('#c-menu').hidden = false; this.layer();
  },
  shut() {
    $('#c-menu').hidden = true; $('#c-menu > div').innerHTML = '';
    if (!$('#ask').hidden) $('#ask-no').click();  // Eine offene Nachfrage gilt nur für den Chat, aus dem sie kommt
  },
  more() {
    const v = this.v, f = v.photo;
    if (v.meet) return this.menu(this.title(), [['‹ Zurück zum Chat', () => this.open(v.meet.home)], ['🗑 Treffen abbrechen', async () => {
      if (await this.sure('Die Szene verwerfen? Das Treffen steht danach wieder offen, und niemand weiß etwas davon.', 'Verwerfen')) this.meet({}, 'meet/cancel');
    }, 'danger']]);
    this.menu(this.title(), [...(v.group ? [['👀 Zuschauen', () => this.watchMenu(), '', 'Sie schreiben miteinander, ohne dass du etwas sagst.']] : []), ...(f ? [['📷 Um ein Foto bitten', () => this.photo(), '', f.lack && 'Am PC: ' + f.lack]] : []), ['⏩ Zeit vorspulen', () => this.jump()],
      v.paused ? ['▶ Pause beenden', () => this.act('options', { pause: false })] : [v.group ? '⏸ Gruppe pausieren' : '⏸ Kontakt pausieren', () => this.act('options', { pause: true }), '', 'Von sich aus schreibt dann niemand, bis du wieder schreibst.']]);
  },
  /* Schreibt nur eine gewöhnliche Nachricht: Ob ein Foto kommt, entscheidet die Figur */
  photo() {
    const v = this.v, f = v.photo, say = t => [t, () => this.put(t)];
    if (f.lack || f.wait) return toast(f.lack || f.wait.text);
    this.menu('Um ein Foto bitten', v.group ? this.there().map(p => say(`${this.first(p.name)}, schick mal ein Foto von dir`))
      : [say('Schick mir mal ein Foto von dir'), say('Schick mal ein Foto von da, wo du gerade bist'), say('Schick ein Foto von dem, was du gerade machst')], `Das schreibst du als Nachricht. Ob ein Foto kommt, entscheidet ${v.group ? 'die Figur' : v.person.name} selbst.`);
  },
  jump() {
    const o = this.v.options || [];
    if (!o.length) return toast('Weiter als einen Tag geht es nicht voraus.');
    this.menu('Zeit vorspulen', o.map(x => [x.label, async () => { if (await this.act('jump', { option: x.id })) this.goEnd = true; }, '', x.text]), 'Gilt für alle Figuren im Alltag.');
  },
  watch(body) { this.goEnd = true; this.act('watch', body); },
  watchMenu() {
    this.menu('Zuschauen', [...this.there().map(p => [`${this.first(p.name)} schreibt etwas`, () => this.watch({ who: p.id })]), ...[2, 4, 6].map(n => [`👀 ${n} Nachrichten`, () => this.watch({ n })])]);
  },

  // ============================================================ Treffen
  async meet(body, path = 'meet') {
    let r;
    try { r = await api(`/api/chat/c/${this.k}/${path}`, body); } catch (e) { fail(e); return false; }
    this.busyUntil = Date.now() + 8000;
    if (this.v) this.v.tag = '';
    if (r.key !== this.k) this.open(r.key); else { this.goEnd = true; this.poll(); }
    return true;
  },
  tell() {
    const v = this.v, box = $('#c-menu > div');
    box.innerHTML = `<h3>Wie war es?</h3><p class="hint">${esc(v.due.when)} · ${esc(v.due.title)}</p>
      <textarea id="c-tell" rows="5" maxlength="1500" lang="de" placeholder="Zum Beispiel: Sie kam zehn Minuten zu spät. Wir haben Kakao getrunken und uns über den Kellner lustig gemacht."></textarea>
      <p class="hint">${v.group ? 'Alle, die dabei waren, erinnern' : esc(v.person.name) + ' erinnert'} sich danach daran.</p><button class="btn primary big" id="c-told">So war es</button><button class="no">Abbrechen</button>`;
    const go = $('#c-told'), t = $('#c-tell'), k = this.k + ' treffen', head = v.due.title + '\n', old = this.draft(undefined, k);
    if (old.startsWith(head)) t.value = old.slice(head.length);  // daneben getippt, „Zurück“, App geschlossen: Das Geschriebene ist noch da
    t.oninput = () => this.draft(t.value && head + t.value, k);
    $('.no', box).onclick = () => this.shut();
    go.onclick = async () => { go.disabled = true; if (await this.meet({ how: 'erzählt', text: t.value.trim() })) { this.draft('', k); this.shut(); } else go.disabled = false; };
    $('#c-menu').hidden = false; this.layer(); t.focus();
  },
  async endMeet() { if (await this.sure('Das Treffen beenden? Danach geht es im Chat weiter, und ihr erinnert euch beide daran.', 'Treffen beenden', 'primary')) this.meet({}, 'meet/end'); },

  // ============================================================ Bilder
  /* Die kleinen Fassungen holt die Seite einmal und behält sie im Arbeitsspeicher. In den Speicher des Browsers dürfen sie nicht (no-store),
     deshalb käme sonst bei jedem Neuzeichnen jedes Bild noch einmal übers Netz. Höchstens zwei zugleich, damit Nachrichten nicht warten. */
  hang() {
    for (const i of $$('img[data-pic]:not([src])')) {
      const u = i.dataset.pic, p = this.pics.get(u);
      if (p?.src) { i.decoding = 'sync'; i.src = p.src; }
      i.parentNode.classList.toggle('gone', !!p?.gone);
      if (!p || p.next < Date.now()) { this.pics.set(u, { ...p, next: Infinity }); this.todo.push(u); }
    }
    while (this.loads < 2 && this.todo.length) this.pull(this.todo.pop());  // das neueste zuerst
  },
  async pull(u) {
    const all = this.pics, stop = new AbortController(), t = setTimeout(() => stop.abort(), 30000), p = {};
    this.loads++;
    try {
      const r = await fetch(u, { signal: stop.signal });
      if (r.ok && /^image\//.test(r.headers.get('content-type'))) p.src = URL.createObjectURL(await r.blob());
      p.gone = r.status === 404;
    } catch { /* kein Netz */ }
    clearTimeout(t); this.loads--;
    if (all.get(u)?.next !== Infinity) { if (p.src) URL.revokeObjectURL(p.src); }  // inzwischen abgemeldet oder gelöscht
    else all.set(u, p.src ? p : { ...p, next: Date.now() + (p.gone ? 60000 : 10000) });  // beim nächsten Zeichnen danach noch einmal
    this.hang();
  },
  /* Dieses Bild vergessen, ohne Angabe alle */
  unload(u) {
    for (const [x, p] of [...this.pics]) if (!u || x === u) { if (p.src) URL.revokeObjectURL(p.src); this.pics.delete(x); }
    if (!u) this.todo = [];
  },
  /* Bild im Verlauf. Die Höhe steht vorher fest, damit beim Laden nichts springt */
  shot(p) {
    return p?.url ? `<button class="c-pic" data-a="pic" style="--r:${((p.h || 1) / (p.w || 1)).toFixed(3)}"><img data-pic="${esc(p.url)}/klein" alt="${esc(p.alt || 'Foto')}"></button>` : `<i class="c-none">${p?.check ? 'Dieses Bild wird noch geprüft.' : 'Dieses Bild gibt es nicht mehr.'}</i>`;
  },
  /* Groß ansehen, durch alle geladenen Bilder dieses Chats wischen */
  album() { return this.msgs.filter(m => m.picture?.url); },
  pic(m) {
    const { url, alt } = m.picture, all = this.album(), im = $('#c-view img'), box = im.parentNode, small = this.pics.get(url + '/klein')?.src;
    this.picId = m.id;
    $('#c-vn').textContent = all.length > 1 ? `${all.indexOf(m) + 1} / ${all.length}` : '';
    $('#c-vdel').style.visibility = m.kind === 'bild' ? '' : 'hidden';  // ein Bild zur Szene löscht man am PC
    box.style.backgroundImage = small ? `url("${small}")` : '';  // bis das große da ist
    im.style.opacity = 0; im.alt = alt || 'Foto';
    im.onload = () => { im.style.opacity = 1; box.style.backgroundImage = ''; };
    im.onerror = () => toast('Das große Bild kam nicht an. Bitte noch einmal öffnen.', true);
    im.src = url;
    $('#c-view').hidden = false; this.layer();
  },
  unpic() {
    const im = $('#c-view img');
    $('#c-view').hidden = true; im.onload = im.onerror = null; im.removeAttribute('src'); im.alt = im.parentNode.style.backgroundImage = '';
  },

  // ============================================================ Suchen
  find(on) {
    $('#c-find').hidden = !on; $('#chat').classList.toggle('finding', on); $('#c-hits').innerHTML = '';
    const i = $('#c-find input');
    i.value = ''; if (on) { this.layer(); i.focus(); } else i.blur();
  },
  async search(q) {
    const el = $('#c-hits');
    if (q.trim().length < 2) { el.innerHTML = ''; return; }
    let r;
    try { r = await api(`/api/chat/c/${this.k}/search?q=${encodeURIComponent(q)}`); } catch (e) { return fail(e); }
    if ($('#c-find input').value !== q) return;
    el.innerHTML = r.map(m => `<button data-to="${m.id}"><small>${m.me ? 'Du' : esc(m.who)} · ${esc(m.when)}</small>${esc(m.text)}</button>`).join('') || '<p class="hint center">Nichts gefunden.</p>';
    $$('button', el).forEach(b => { b.onclick = () => { this.find(false); this.jumpTo(+b.dataset.to); }; });
  },
  async jumpTo(id) {
    if (!id) return;
    if (!this.msgs.some(m => m.id === id)) {
      const k = this.k;
      let v;
      try { v = await api(`/api/chat/c/${k}?around=${id}`); } catch (e) { return fail(e); }
      if (k !== this.k || !this.v) return;
      this.msgs = v.messages; this.v.more = v.more; this.draw();
    }
    const el = $(`#c-log [data-id="${id}"]`);
    if (!el) return toast('Diese Nachricht gibt es nicht mehr.');
    el.scrollIntoView({ block: 'center' }); el.classList.add('hit'); setTimeout(() => el.classList.remove('hit'), 1800);
    if (!this.atEnd()) this.down('↓ Zum Ende');
  },

  // ============================================================ Meldungen: eigener Schalter für dieses Gerät und Ruhezeit (unter „Mehr“, Push in app.js)
  pushRow() {
    const p = Push.want;
    $$('.push-chat').forEach((e, i) => { e.hidden = !can('chat') || (i > 0 && !(p.chat && p.quiet)); });
    $('#push-chat').checked = !!p.chat;
    if (!p.quiet) return;
    const [from, to] = ['#push-from', '#push-to'].map(s => $(s));
    if (!from.options.length) [from, to].forEach(s => { s.innerHTML = Array.from({ length: 24 }, (_, h) => `<option value="${h}">${h} Uhr</option>`).join(''); });
    [from.value, to.value] = p.quiet;
    $('#push-quiet').textContent = p.quiet[0] === p.quiet[1] ? 'Aus. Für eine Ruhezeit zwei verschiedene Uhrzeiten wählen.' : 'Dann kommen Nachrichten ohne Meldung an.';
  },
};
/* Angetippte Meldung: Die App war zu (Adresse) oder ist schon offen (Nachricht aus sw.js). Nach einem Neuladen geht es im selben Chat weiter. */
{
  const k = new URLSearchParams(location.search).get('chat') || history.state?.c;
  if (k) { if (/^\w+\.\d+$/.test(k)) Chat.want = k; history.replaceState(null, '', '/'); }
  navigator.serviceWorker?.addEventListener('message', e => Chat.go(e.data?.chat));
}
