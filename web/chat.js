/* Chat mit Figuren: Liste links, Gespräch in der Mitte. Der Verlauf steht nur auf dem Server, die Seite fragt nach Neuem. */
const TICK = '<svg viewBox="0 0 12 10"><path d="M1 5.5 4.2 8.6 11 1.4"/></svg>';
const CHAT = {
  data: null, key: null, view: null, msgs: [], pending: [], reply: null, timer: null, listTimer: null, busyUntil: 0, typedAt: 0, loading: false, fresh: false, gen: 0, broken: new Set(),

  shown() { return activeTab() === 'chat' && !document.hidden; },

  /* Tab wurde geöffnet */
  async open() {
    await this.list();
    const d = this.data; if (!d) return;
    if (d.blocked || !d.ready || !d.me) return this.setup();
    if (!$('#ch-main')) this.frame();
    this.drawList();
    const want = this.key || localStorage.getItem('wai-chat') || '', ok = c => !this.broken.has(c.key), next = d.chats.find(c => ok(c) && !c.lab) || d.chats.find(ok);
    if (d.worlds.some(w => want.startsWith(w.id + '.'))) this.select(want);  // auch Szenen, die in keiner Liste stehen. Gibt es den Chat nicht mehr, merkt es poll()
    else if (next) this.select(next.key);
    else this.nobody();
  },
  /* Kein Chat (mehr) da */
  nobody() {
    INSIGHT.close(); clearTimeout(this.timer); this.gen++;
    this.key = null; this.view = null; this.msgs = []; this.pending = []; this.reply = null;
    $('#ch-main').classList.add('empty');
  },
  async list() {
    try { this.data = await api('/api/chat/all'); } catch (e) { if (activeTab() === 'chat' && !$('#ch-main')) $('#chat-root').innerHTML = `<div class="card ch-setup">${esc(e.message)}</div>`; return; }
    const n = this.data.unread;
    $('#chat-badge').textContent = n > 99 ? '99+' : n; $('#chat-badge').classList.toggle('hidden', !n);
    if (this.data.note && !this.noted) { this.noted = true; this.note(); }
  },
  async note() {
    await ask(this.data.note, { title: 'Hinweis zu deinen Chats', ok: 'Verstanden', cancel: 'Später' }) && post(`/api/chat/worlds/${this.data.note_world}/note`, {}).catch(() => {});
  },

  // -------------------------------------------- Einrichten
  setup() {
    const d = this.data, root = $('#chat-root'); this.key = null; clearTimeout(this.timer);
    if (d.blocked) { root.innerHTML = `<div class="card ch-setup"><h3>💬 Chat</h3>${esc(d.blocked)}</div>`; return; }
    if (!d.ready) {
      root.innerHTML = `<div class="card ch-setup"><h3>💬 Chat mit Figuren</h3>
        <p>${d.me ? 'Deine Figuren und Chats sind noch da. Zum Antworten fehlt ihnen nur das Sprachmodell.' : 'Schreib mit Figuren, die auf deinem PC leben. Dafür braucht WAI Studio einmal ein Sprachmodell. Danach läuft alles ohne Internet, und kein Text verlässt diesen PC.'}</p>
        <p class="hint" id="ch-much"></p><button class="btn primary" id="ch-load">Zum Download im Update-Center</button></div>`;
      api('/api/chat/packages').then(s => { const el = $('#ch-much'); if (el) el.textContent = CHATUPD.much(s); }).catch(() => {});
      $('#ch-load').onclick = () => { showTab('updates'); UPD.show('chat'); };
      return;
    }
    root.innerHTML = `<div class="card ch-setup"><h3>💬 Chat einrichten</h3>
      <p>Deine erste Bekanntschaft ist <b>Mara</b>, 23, Buchhalterin aus Düren. Ihr habt euch vorgestern auf einem Spieleabend kennengelernt und Nummern getauscht. Viel wisst ihr noch nicht voneinander.</p>
      <label>Wie heißt du?<input id="ch-name" maxlength="30" placeholder="Vorname oder Spitzname" data-noac autocomplete="off"></label>
      <label>Wie soll Mara von dir sprechen?</label>
      <div class="seg" id="ch-pron"><button data-v="er" class="active">er / ihn</button><button data-v="sie">sie / ihr</button><button data-v="">nur mit Namen</button></div>
      <label class="chk"><input type="checkbox" id="ch-adult"> Ich bin volljährig.</label>
      <p class="hint">Mara ist eine erfundene Figur. Sie kann sich irren, flunkern und beleidigt sein. Sexuelle Inhalte gibt es hier nicht, und alle Figuren sind erwachsen.</p>
      <button class="btn primary" id="ch-go">Los geht’s</button></div>`;
    let pron = 'er';
    $$('#ch-pron button').forEach(b => b.onclick = () => { pron = b.dataset.v; $$('#ch-pron button').forEach(x => x.classList.toggle('active', x === b)); });
    const go = async () => {
      const b = $('#ch-go'); b.disabled = true;
      try { await post('/api/chat/setup', { name: $('#ch-name').value, pron, adult: $('#ch-adult').checked }); root.innerHTML = ''; this.open(); }
      catch (e) { toast(e.message, 'err'); b.disabled = false; }
    };
    $('#ch-go').onclick = go; $('#ch-name').onkeydown = e => { if (e.key === 'Enter') go(); };
    LAB.setup(root); $('#ch-name').focus();
  },

  // -------------------------------------------- Gerüst
  frame() {
    $('#chat-root').innerHTML = `<aside class="ch-list" id="ch-list"></aside>
      <div class="ch-main" id="ch-main">
        <div class="ch-empty hint">Hier ist gerade kein Chat offen. Mit „✚ Neu“ links fängst du einen an.</div>
        <div class="ch-head" id="ch-head"></div>
        <div class="ch-find hidden" id="ch-find"><input placeholder="In diesem Chat suchen …" data-noac autocomplete="off"><button class="btn small" title="Schließen">✕</button><div id="ch-hits"></div></div>
        <div class="ch-mitte"><div class="ch-log" id="ch-log"></div><button class="btn small ch-down hidden" id="ch-down"></button></div>
        <div class="ch-bar hidden" id="ch-bar"></div>
        <div class="ch-reply hidden" id="ch-reply"></div>
        <div class="ch-bar st-cast hidden" id="ch-cast"></div>
        <div class="ch-write"><button class="btn" id="ch-emo" title="Emoji einfügen">😊</button><textarea id="ch-in" rows="1" placeholder="Nachricht" data-noac spellcheck="true" lang="de"></textarea><button class="btn hidden" id="ch-photo" title="Um ein Foto bitten">📷</button><button class="btn primary" id="ch-send" title="Senden (Enter)">➤</button></div>
      </div>`;
    const inp = $('#ch-in'), log = $('#ch-log');
    const grow = () => { inp.style.height = 'auto'; inp.style.height = Math.min(160, inp.scrollHeight + 2) + 'px'; };
    inp.oninput = () => {
      grow(); this.draft(inp.value);
      if (inp.value.trim() && Date.now() - this.typedAt > 1200) { this.typedAt = Date.now(); post(`/api/chat/c/${this.key}/typing`, {}).catch(() => {}); }
    };
    inp.onkeydown = e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.send(); }
      if (e.key === 'Escape' && this.reply) { e.stopPropagation(); this.setReply(null); }
    };
    this.grow = grow;
    // Wächst das Eingabefeld oder klappt eine Leiste auf, bleibt das Ende des Verlaufs in Sicht
    let high = 0;
    new ResizeObserver(() => {
      const h = log.clientHeight; if (!h) return;
      if (high && h !== high && log.scrollHeight - log.scrollTop - high < 80) log.scrollTop = log.scrollHeight;
      high = h;
    }).observe(log);
    $('#ch-send').onclick = () => { this.send(); inp.focus(); };
    $('#ch-emo').onclick = e => EMOJI.open(e.currentTarget, x => { if (x) EMOJI.type(inp, x); else inp.focus(); }, true);
    log.onscroll = () => {
      if (log.scrollTop < 120 && this.view?.more && !this.loading) this.older();
      if (this.atEnd()) { $('#ch-down').classList.add('hidden'); this.seen(); }
    };
    log.onclick = e => {
      const b = e.target.closest('[data-a]'); if (!b) return;
      const id = +b.closest('[data-id]')?.dataset.id, m = this.msgs.find(x => x.id === id);
      if (b.dataset.a === 'reply' && m) { this.setReply(m); inp.focus(); }
      if (b.dataset.a === 'smile' && m) EMOJI.react(b, m.react?.find(r => r.me)?.mark, x => this.mark(m, x));
      if (b.dataset.a === 'mark' && m && !m.me) this.mark(m, b.dataset.e);
      if (b.dataset.a === 'copy' && m) navigator.clipboard.writeText(m.text).then(() => toast('Kopiert', 'ok'), () => toast('Kopieren ging nicht', 'err'));
      if (b.dataset.a === 'reflect' && m) REFLECT.begin(m.id);
      if (b.dataset.a === 'del' && m) this.remove(m);
      if (b.dataset.a === 'goto') this.jumpTo(+b.dataset.to);
      if (b.dataset.a === 'again') this.resend(b.dataset.uuid);
      if (b.dataset.a === 'edit') {
        const p = this.pending.find(x => x.uuid === b.dataset.uuid); this.drop(p.uuid);
        inp.value = [p.text, inp.value.trim()].filter(Boolean).join('\n'); this.draft(inp.value); grow(); inp.focus();
        if (!this.reply) this.setReply(this.msgs.find(m => m.id === p.reply) || null);
        this.draw(true);
      }
      if (b.dataset.a === 'drop') { this.drop(b.dataset.uuid); this.draw(); }
      if (b.dataset.a === 'first') GROUP.on(this.view) ? GROUP.watch({ n: 2 }) : this.act('first');
      if (b.dataset.a === 'retry') this.act('retry');
      if (b.dataset.a === 'helped') this.act('helped');
      if (b.dataset.a === 'skip') this.act('skip');
      if (b.dataset.a === 'scene') this.select(b.dataset.k);
      STORY.click(b, m); PHOTO.click(b, m); LAB.click(b, m);
    };
    $('#ch-down').onclick = () => this.msgs.length > 200 ? this.reload() : this.toEnd();
    const find = $('#ch-find input');
    $('#ch-find button').onclick = () => this.find(false);
    $('#ch-find').onkeydown = e => { if (e.key === 'Escape') { e.stopPropagation(); this.find(false); } };
    let wait; find.oninput = () => { clearTimeout(wait); wait = setTimeout(() => this.search(find.value), 200); };
  },
  /* Bild oder Anfangsbuchstabe. Jeder Name hat seine eigene Farbe, damit man in Gruppen sieht, wer spricht */
  avatar(name, pic) {
    if (pic) return `<img class="ch-av" src="${esc(pic)}" alt="">`;
    return `<span class="ch-av" style="--av:${this.hue(name)}">${esc([...(name || '?')][0].toUpperCase())}</span>`;
  },
  hue: name => [...(name || '?')].reduce((s, c) => (s * 31 + c.codePointAt(0)) % 360, 7),
  /* Zwei Gesichter für eine Gruppe */
  pair(names, pics = []) { return names.length < 2 ? this.avatar(names[0], pics[0]) : `<span class="ch-two">${names.slice(0, 2).map((n, i) => this.avatar(n, pics[i])).join('')}</span>`; },
  drawList() {
    const el = $('#ch-list'); if (!el) return;
    const item = c => `<button class="ch-item ${c.key === this.key ? 'active' : ''}" data-k="${esc(c.key)}" title="${esc(c.title)}">${c.names.length > 1 ? this.pair(c.names, c.pictures) : this.avatar(c.title, c.picture)}
      <span class="ch-t"><b>${esc(c.title)}</b><small>${c.typing ? '<i>schreibt …</i>' : c.last ? (c.last.me ? 'Du: ' : c.names.length > 1 && c.last.who ? esc(c.last.who) + ': ' : '') + esc(c.last.text) : esc(c.about)}</small></span>
      ${c.unread ? `<b class="badge">${c.unread}</b>` : ''}</button>`;
    const life = this.data.chats.filter(c => c.mode !== 'rollenspiel' && !c.lab), tales = this.data.chats.filter(c => c.mode === 'rollenspiel');
    el.innerHTML = `<div class="ch-group"><span>Alltag</span><button class="btn tiny" id="ch-more" title="Mit jemand anderem schreiben oder eine Gruppe erstellen">✚ Neu</button></div>` + life.map(item).join('') + `<div class="ch-group"><span>Rollenspiel</span><button class="btn tiny" id="ch-new" title="Neue Geschichte beginnen">✚ Neu</button></div>` + tales.map(item).join('')
      + (tales.length ? '' : '<div class="hint ch-none">Erlebe Geschichten mit Figuren: Abenteuer, Krimi, Grusel, Komödie, Romantik.</div>') + LAB.list(this.data.chats, item) + '<div class="ch-foot hint">Alle Figuren sind erfunden. Alles bleibt auf diesem PC.</div>';
    $('#lab-door', el).onclick = () => LAB.worlds(); $('#ch-new', el).onclick = () => STORY.create(); $('#ch-more', el).onclick = () => GROUP.create();
    $$('.ch-item', el).forEach(b => b.onclick = () => { INSIGHT.close(); if (b.dataset.k !== this.key) this.select(b.dataset.k); $('#ch-in').focus(); });
    $$('.ch-item', el).forEach(b => b.oncontextmenu = e => {
      e.preventDefault(); const k = b.dataset.k, c = this.data.chats.find(c => c.key === k); if (!c) return;
      CtxMenu.open(e.clientX, e.clientY, [c.title, { label: '💬 Öffnen', act: () => b.onclick() }, { label: '🗑 Chat löschen …', danger: true, act: () => this.wipe(k) }]);
    });
  },
  select(k) {
    $('#ch-main').classList.remove('empty');
    if (this.key !== k) INSIGHT.close();
    const other = this.key !== k;
    if (this.key !== k) { this.view = null; this.msgs = []; this.reply = null; this.seenId = null; $('#ch-log').innerHTML = ''; $('#ch-log')._html = ''; this.find(false); this.bar(); }
    if (this.key !== k) this.pending = this.unsent(k).map(p => ({ ...p, key: k, error: p.error || 'Noch nicht gesendet.' }));
    this.key = k; localStorage.setItem('wai-chat', k);
    const inp = $('#ch-in'); if (other || !inp.value) inp.value = this.draft(); else this.draft(inp.value); this.grow(); this.setReply(this.reply);
    this.goEnd = true;  // ausgeblendet hat der Verlauf seine Stelle verloren
    this.drawList(); this.poll(true);
    if (!modalOpen()) inp.focus();
  },
  draft(v) {
    const id = 'wai-chat-draft-' + this.key;
    if (v === undefined) return localStorage.getItem(id) || '';
    if (v) localStorage.setItem(id, v); else localStorage.removeItem(id);
  },

  /* Noch nicht Angekommenes übersteht auch einen Neustart: Liste je Chat, change ändert sie */
  unsent(k, change) {
    const id = 'wai-chat-unsent-' + k;
    let l = []; try { l = JSON.parse(localStorage.getItem(id)) || []; } catch { /* unlesbar: leer */ }
    if (change) { l = change(l); if (l.length) localStorage.setItem(id, JSON.stringify(l)); else localStorage.removeItem(id); }
    return l;
  },
  drop(uuid) { this.pending = this.pending.filter(p => p.uuid !== uuid); this.unsent(this.key, l => l.filter(p => p.uuid !== uuid)); },

  // -------------------------------------------- Neues holen
  /* Verlauf neu aufbauen, ab der letzten Seite */
  reload() { this.fresh = true; return this.poll(true); },
  async poll(now) {
    clearTimeout(this.timer);
    if (!this.key || !this.shown() || !$('#ch-main')) return;
    const gen = ++this.gen, k = this.key;
    const end0 = !!$('#ch-log').offsetParent && this.atEnd(), top = this.msgs[0]?.id, since = !this.fresh && this.msgs.length && !(end0 && this.msgs.length > 200) ? this.msgs[0].id : '';
    let v; try { v = await api(`/api/chat/c/${k}?tag=${encodeURIComponent(!this.fresh && this.view?.tag || '')}${since ? '&since=' + since : ''}`); this.lost = false; } catch (e) {
      if (gen !== this.gen) return;
      if (e.status === 404) {  // gelöscht. Steht er trotzdem noch in der Liste, darf open() ihn nicht gleich wieder nehmen
        this.broken.add(k); this.key = null; localStorage.removeItem('wai-chat'); await this.open();
        if (this.data?.chats.some(c => c.key === k)) toast('Dieser Chat lässt sich gerade nicht öffnen.', 'err');
        return;
      }
      this.lost = true; this.bar(); this.timer = setTimeout(() => this.poll(), 3000); return;
    }
    if (gen !== this.gen || k !== this.key) return;
    this.broken.delete(k);
    if (!v.same && top !== this.msgs[0]?.id) return this.poll(true);  // inzwischen zu einer anderen Stelle gesprungen: diese Antwort passt nicht mehr
    const first = !this.view || this.fresh, old = this.view; this.fresh = false;
    if (v.same) this.view = { ...old, ...v, messages: undefined };
    else {
      this.view = { ...v, messages: undefined };
      const end = first || this.goEnd || this.atEnd(), had = this.msgs.length ? this.msgs[this.msgs.length - 1].id : 0;
      this.msgs = v.messages; this.more = v.more;
      const there = new Set(v.messages.map(m => m.uuid));  // angekommen, auch wenn die Bestätigung verloren ging
      for (const p of this.pending.filter(p => there.has(p.uuid))) this.drop(p.uuid);
      if (this.reply && this.reply.id >= (this.msgs[0]?.id ?? 0) && !this.msgs.some(m => m.id === this.reply.id)) this.setReply(null);  // gelöscht
      this.draw(end);
      const last = this.msgs[this.msgs.length - 1];
      if (!end && last && last.id > had && !last.me) this.down('↓ Neue Nachrichten');
      this.list().then(() => { if (this.data) this.drawList(); });
    }
    const day = x => new Date(x.clock.now * 1000).toDateString();  // um Mitternacht wird aus „Heute“ „Gestern“
    if (v.same && (old.typing !== v.typing || old.writer !== v.writer || old.loading !== v.loading || JSON.stringify(old.busy) !== JSON.stringify(v.busy) || JSON.stringify(old.status) !== JSON.stringify(v.status) || JSON.stringify(old.photo) !== JSON.stringify(v.photo) || day(old) !== day(v))) { this.draw(this.atEnd()); this.list().then(() => { if (this.data) this.drawList(); }); }
    if (this.goEnd) { this.goEnd = false; this.toEnd(); }
    this.head(); this.bar(); this.seen();
    const fast = v.typing || v.busy || v.status || v.photo?.wait || Date.now() < this.busyUntil;
    this.timer = setTimeout(() => this.poll(), fast ? 600 : 2500);
  },
  async older() {
    if (!this.msgs.length) return;
    this.loading = true;
    const k = this.key, log = $('#ch-log'), h = log.scrollHeight - log.scrollTop, first = this.msgs[0].id;
    try {
      const v = await api(`/api/chat/c/${k}?before=${first}`);
      if (k === this.key && this.msgs[0]?.id === first) { this.msgs = [...v.messages, ...this.msgs]; this.view.more = this.more = v.more; this.draw(); log.scrollTop = log.scrollHeight - h; }
    } catch (e) { toast(e.message, 'err'); } finally { this.loading = false; }
  },
  atEnd() { const l = $('#ch-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 80; },
  down(text) { const b = $('#ch-down'); b.textContent = text; b.classList.remove('hidden'); },
  toEnd() { const l = $('#ch-log'); l.scrollTop = l.scrollHeight; $('#ch-down').classList.add('hidden'); this.seen(); },
  seen() {
    if (INSIGHT.on || !this.view?.unread || !this.shown() || !document.hasFocus() || !this.atEnd()) return;
    const last = this.msgs[this.msgs.length - 1]; if (!last || this.seenId === last.id) return;
    this.seenId = last.id; this.view.unread = 0;
    post(`/api/chat/c/${this.key}/seen`, { id: last.id }).then(() => this.list()).then(() => this.drawList()).catch(() => { this.seenId = null; });
  },

  // -------------------------------------------- zeichnen
  title(v) { const p = v.people?.filter(p => !p.gone); return v.meet ? `Treffen mit ${p.map(p => p.name.split(' ')[0]).join(' und ')}` : v.title || (p?.length > 1 ? p.map(p => p.name.split(' ')[0]).join(', ') : v.person.name); },
  /* Wer hat das geschrieben? Nur in Gruppen steht mehr als eine Figur zur Wahl */
  by(m) { return m.me ? 'Du' : this.view.people?.find(p => p.id === m.who)?.name || this.view.person.name; },
  day(t) {
    const d = new Date(t * 1000), n = new Date((this.view?.clock.now || Date.now() / 1000) * 1000), z = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const diff = Math.round((z(n) - z(d)) / 864e5);
    return diff === 0 ? 'Heute' : diff === 1 ? 'Gestern' : d.toLocaleDateString('de-DE', { weekday: 'long', day: 'numeric', month: 'long', ...(d.getFullYear() !== n.getFullYear() ? { year: 'numeric' } : {}) });
  },
  draw(end) {
    const v = this.view, log = $('#ch-log'); if (!v || !log) return;
    const time = t => new Date(t * 1000).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
    const text = t => esc(t).replace(/\n/g, '<br>');
    const tale = v.mode === 'rollenspiel', group = GROUP.on(v), final = this.msgs.filter(m => m.kind === 'text').pop();
    let day = '', prev = null, h = v.more ? '<div class="ch-mid hint">Ältere Nachrichten werden geladen …</div>' : tale ? STORY.begin(v) : group ? `<div class="ch-mid ch-begin"><b>${esc(this.title(v))}</b><span class="hint">Hier lesen alle mit: ${esc(GROUP.there(v).map(p => p.name).join(', '))} und du.</span></div>`
      : `<div class="ch-mid ch-begin">${this.avatar(v.person.name, v.person.picture)}<b>${esc(v.person.name)}</b><span class="hint">${esc(v.person.start)}</span>${PHOTO.first(v)}</div>`;
    for (const m of this.msgs) {
      if (tale) { h += STORY.row(m, v, m === final) + this.worry(m.help); continue; }
      const d = this.day(m.at);
      if (d !== day) { h += `<div class="ch-mid"><span>${esc(d)}</span></div>`; day = d; prev = null; }
      if (m.kind === 'zeit') { h += `<div class="ch-mid"><span>⏩ ${esc(m.text)}</span></div>`; prev = null; continue; }
      if (m.meet) { h += MEET.row(m); prev = null; continue; }
      if (m.kind === 'hinweis') { h += `<div class="ch-mid"><span>${esc(m.text)}</span></div>`; prev = null; continue; }
      if (m.kind === 'gelesen') { h += '<div class="ch-mid ch-read">gelesen</div>'; prev = null; continue; }
      const joined = prev && prev.who === m.who && m.at - prev.at < 180, face = group && !m.me; prev = m;
      const pic = m.kind === 'bild', smile = m.me || v.meet?.ended ? '' : '<button data-a="smile" title="Mit einem Emoji reagieren">☺</button>', acts = pic ? `<span class="ch-acts">${smile}<button data-a="del" title="Foto löschen">🗑</button></span>` : `<span class="ch-acts">${smile}<button data-a="reply" title="Antworten">↩</button><button data-a="copy" title="Kopieren">⧉</button><button data-a="reflect" title="In Ruhe prüfen">⚖</button>${LAB.button(m, v)}<button data-a="del" title="Löschen">🗑</button></span>`;
      h += `<div class="ch-row ${m.me ? 'me' : ''} ${joined ? 'joined' : ''} ${m.react ? 'marked' : ''}" data-id="${m.id}">${face ? joined ? '<span class="ch-av ch-gap"></span>' : this.avatar(this.by(m), GROUP.person(m.who)?.picture) : ''}<div class="ch-b ${pic ? 'ch-pic' : ''} ${!pic && !m.reply && EMOJI.big(m.text) ? 'jumbo' : ''}">${face && !joined ? `<div class="ch-who" style="--av:${this.hue(this.by(m))}">${esc(this.by(m))}</div>` : ''}${m.reply ? `<div class="ch-q" data-a="goto" data-to="${m.reply.id}">${m.reply.id ? `<b>${esc(this.by(m.reply))}</b> ` : ''}${esc(m.reply.text)}</div>` : ''}${pic ? PHOTO.photo(m) : text(m.text)}<span class="ch-time">${time(m.at)}${m.me ? ` <i class="${m.id <= v.seen ? 'on' : ''}" title="${m.id <= v.seen ? 'Gelesen' : 'Zugestellt'}">${TICK}${m.id <= v.seen ? TICK : ''}</i>` : ''}</span>${EMOJI.chips(m, r => this.by(r), 'ch-marks')}</div>${acts}</div>` + this.worry(m.help);
      if (m.help) prev = null;
    }
    for (const p of this.pending) h += `<div class="ch-row me"><div class="ch-b wait">${text(p.text)}<span class="ch-time">${p.error ? '' : 'wird gesendet …'}</span></div></div>`
      + (p.error ? `<div class="ch-mid err">${esc(p.error)} <button class="btn tiny" data-a="${p.refused ? 'edit' : 'again'}" data-uuid="${p.uuid}">${p.refused ? 'Bearbeiten' : 'Nochmal senden'}</button> <button class="btn tiny" data-a="drop" data-uuid="${p.uuid}">Verwerfen</button></div>` : '');
    if (tale) h += ((v.typing || v.busy) && !v.status ? STORY.dots(v) : '') + STORY.tools(v, final);  // wartet die Antwort, steht unten, worauf
    else if (v.typing) h += `<div class="ch-row">${group ? this.avatar(this.by({ who: v.writer }), GROUP.person(v.writer)?.picture) : ''}` + '<div class="ch-b ch-dots"><i></i><i></i><i></i></div></div>';
    if (v.loading) h += '<div class="ch-mid"><span>Das Sprachmodell wird noch geladen, gleich geht es los …</span></div>';
    h += PHOTO.line(v);
    if (v.status) h += `<div class="ch-mid ${v.status.state === 'fehler' ? 'err' : ''}">${esc(v.status.text)} ${v.status.again && v.status.state === 'fehler' ? '<button class="btn tiny" data-a="retry">Nochmal versuchen</button>' : ''} <button class="btn tiny" data-a="skip">${v.status.state === 'fehler' ? 'Ausblenden' : 'Nicht mehr warten'}</button></div>`;
    if (!tale && !this.msgs.some(m => !['zeit', 'gelesen', 'hinweis'].includes(m.kind)) && !this.pending.length && !v.typing && !v.busy && !v.status) h += `<div class="ch-mid"><button class="btn small" data-a="first">${group ? 'Die anderen anfangen lassen' : esc(v.person.name) + ' zuerst schreiben lassen'}</button></div>`;
    if (!tale) h += LAB.tools(v, this.msgs);
    // Nur bei Änderungen neu zeichnen: Jedes Verschieben schließt offene Menüs und hebt Markierungen auf
    if (log._html !== h) { const top = log.scrollTop; log._html = h; log.innerHTML = h; if (!end) log.scrollTop = top; }
    if (end) log.scrollTop = log.scrollHeight;
  },
  head() {
    const v = this.view, el = $('#ch-head'); if (!v) return;
    $('.ch-write').classList.toggle('hidden', !!v.meet?.ended);
    STORY.cast(v); PHOTO.button(v); LAB.frame(v); $('#ch-in').placeholder = v.mode === 'rollenspiel' ? 'Was tust oder sagst du?' : 'Nachricht';
    const tale = v.mode === 'rollenspiel', group = GROUP.on(v), there = v.people?.filter(p => !p.gone) || [], writes = tale ? v.busy?.who : group ? v.writer : 0, busy = writes && v.people.find(p => p.id === writes)?.name.split(' ')[0];
    const about = v.meet ? v.meet.when : group && !v.title ? 'Gruppe' : there.length > 1 ? there.map(p => p.name).join(', ') : v.person.about;
    const c = v.clock, html = `${there.length > 1 ? this.pair(there.map(p => p.name), there.map(p => p.picture)) : this.avatar(v.meet ? v.person.name : this.title(v), v.person.picture)}<div class="ch-t" title="${esc(this.title(v))}"><b>${esc(this.title(v))}</b><small>${v.typing ? `<i>${busy ? esc(busy) + ' ' : ''}schreibt …</i>` : esc(about)}</small></div>
      ${!tale && c.lead > 60 ? `<span class="chip act" title="Die Zeit im Chat ist der echten voraus. Gehst du weg, bleibt sie stehen, bis die echte Uhr sie eingeholt hat.">⏩ Hier ist es ${esc(c.label)}</span>` : ''}
      <button class="btn small" data-h="find" title="Suchen">🔍</button>${tale || v.meet ? '' : '<button class="btn small" data-h="insight" title="Einblick: Tag, Wissen und Geheimnisse ansehen"><i class="in-ico">💭</i><span class="in-word"> Einblick</span></button>'}${v.meet ? v.meet.ended ? '' : '<button class="btn small primary" data-h="end" title="Danach geht es im Chat weiter">✓ Treffen beenden</button>' : tale ? '<button class="btn small" data-h="scene" title="Szene, eigene Rolle und Länge der Antworten">⚙ Szene</button>' : (group ? '<button class="btn small" data-h="watch" title="Zuschauen, wie sie miteinander schreiben">👀 Zuschauen</button>' : '') + '<button class="btn small" data-h="jump" title="Zeit vorspulen">⏩ Zeit</button>'}<button class="btn small" data-h="more" title="Mehr">⋮</button>`;
    if (el.dataset.html === html) return;
    el.dataset.html = html; el.innerHTML = html;
    $('[data-h=find]', el).onclick = () => this.find($('#ch-find').classList.contains('hidden'));
    if (v.meet) { const b = $('[data-h=end]', el); if (b) b.onclick = () => MEET.end(); } else if (tale) $('[data-h=scene]', el).onclick = () => STORY.settings(); else $('[data-h=jump]', el).onclick = e => this.jumpMenu(e);
    if (group) $('[data-h=watch]', el).onclick = e => GROUP.watchMenu(e);
    const i = $('[data-h=insight]', el); if (i) i.onclick = () => INSIGHT.show();
    $('[data-h=more]', el).onclick = e => this.menu(e);
  },
  bar() {
    const el = $('#ch-bar'), n = this.view?.meet?.ended ? 0 : this.view?.undo, m = this.view ? MEET.bar(this.view) : '';
    const h = this.lost ? '<span class="err">Keine Verbindung zu WAI Studio. Ich versuche es weiter …</span>'
      : m || n ? m + (n ? `<span>${n === 1 ? 'Nachricht' : n + ' Nachrichten'} gelöscht. Nach zehn Minuten ist das endgültig.</span><button class="btn tiny" data-b="undo">Rückgängig</button>` : '')
      : this.view?.paused ? `<span>${GROUP.on(this.view) ? 'Gruppe pausiert. Hier schreibt erst wieder jemand, wenn du schreibst.' : `Kontakt pausiert. ${esc(this.view.person.name)} schreibt dir erst wieder, wenn du schreibst.`}</span><button class="btn tiny" data-b="resume">Rückgängig</button>` : '';
    if (el.dataset.h !== h) {
      el.dataset.h = h; el.innerHTML = h; el.classList.toggle('hidden', !h);
      if (this.view) MEET.bind(el);
      const u = $('[data-b=undo]', el); if (u) u.onclick = () => this.act('undo');
      const r = $('[data-b=resume]', el); if (r) r.onclick = () => this.act('options', { pause: false });
    }
  },

  // -------------------------------------------- schreiben
  setReply(m) {
    this.reply = m; const el = $('#ch-reply'); el.classList.toggle('hidden', !m);
    if (m) { el.innerHTML = `<div class="ch-q"><b>${esc(this.by(m))}</b> ${esc(m.text.slice(0, 160))}</div><button class="btn tiny" title="Doch nicht antworten">✕</button>`; $('button', el).onclick = () => this.setReply(null); }
  },
  send() {
    const inp = $('#ch-in'), text = inp.value.trim(); if (!text || !this.key) return;
    const n = [...text].length; if (n > 2000) return toast(`Die Nachricht ist zu lang: ${n} Zeichen, höchstens 2000 gehen.`, 'err');
    const p = { uuid: [...crypto.getRandomValues(new Uint8Array(12))].map(b => b.toString(16).padStart(2, '0')).join(''), text, reply: this.reply?.id ?? null, key: this.key };
    inp.value = ''; this.draft(''); this.grow(); this.setReply(null); this.pending.push(p);
    this.unsent(p.key, l => [...l, { uuid: p.uuid, text, reply: p.reply }]);
    this.draw(true);
    this.deliver(p);
  },
  resend(uuid) { if (this.view) this.view.tag = ''; const p = this.pending.find(x => x.uuid === uuid); if (p) { p.error = null; this.draw(true); this.deliver(p); } },
  /* Nacheinander: Die Reihenfolge muss stimmen, auch wenn man schnell schreibt. Dieselbe Kennung zählt auf dem Server nur einmal. */
  deliver(p) {
    this.queue = (this.queue || Promise.resolve()).then(async () => {
      try { p.id = (await post(`/api/chat/c/${p.key}/send`, { text: p.text, uuid: p.uuid, reply: p.reply })).id;
        this.unsent(p.key, l => l.filter(x => x.uuid !== p.uuid)); const q = this.pending.find(x => x.uuid === p.uuid); if (q) { q.id = p.id; q.error = null; }
        this.busyUntil = Date.now() + 15000; if (p.key === this.key) await this.poll(true); }
      catch (e) { p.refused = e.status === 400; p.error = e.status ? e.message : 'Nicht gesendet: keine Verbindung.';
        this.unsent(p.key, l => l.map(x => x.uuid === p.uuid ? { ...x, refused: p.refused, error: p.error } : x)); if (p.key === this.key) this.draw(true); }
    });
  },
  /* Rückgabe: Hat es geklappt? */
  /* Eine Nachricht klingt nach echter Not: Hier steht, welche Menschen jetzt zuhören */
  worry(h) {
    return !h ? '' : `<section class="ch-help" aria-label="Hilfe"><b>${esc(h.title)}</b><p>${esc(h.text)}</p>${h.contacts.map(c => `<div><strong>${esc(c.number)}</strong><span><b>${esc(c.name)}</b><small>${esc(c.about)}</small></span></div>`).join('')}<button class="btn tiny" data-a="helped">Ausblenden</button></section>`;
  },
  async act(what, body = {}) {
    let ok = true;
    try { await post(`/api/chat/c/${this.key}/${what}`, body); this.busyUntil = Date.now() + 8000; } catch (e) { toast(e.message, 'err'); ok = false; }
    if (this.view) this.view.tag = ''; this.poll(true);
    return ok;
  },
  /* Reaktion setzen. Dieselbe noch einmal nimmt sie weg */
  mark(m, e) { this.act('react', { id: m.id, mark: m.react?.some(r => r.me && r.mark === e) ? '' : e }); },
  async remove(m) {
    const yes = await ask(m.kind === 'bild' ? 'Dieses Foto löschen? Zehn Minuten lang geht noch „Rückgängig“, danach ist auch die Datei weg.' : m.meet ? 'Diesen Eintrag löschen? Dann hat es das Treffen nie gegeben, und niemand erinnert sich daran.' : `Diese Nachricht löschen?${m.me && this.view.mode !== 'rollenspiel' ? GROUP.on(this.view) ? ' Die anderen wissen dann auch nicht mehr, was darin stand.' : ` ${this.view.person.name} weiß dann auch nicht mehr, was darin stand.` : ''}`, { ok: 'Löschen', danger: true });
    $('#ch-in').focus(); if (yes) this.act('remove', { ids: [m.id] });
  },

  // -------------------------------------------- suchen, vorspulen, Menü
  find(on) { const el = $('#ch-find'), open = !el.classList.contains('hidden'); el.classList.toggle('hidden', !on); $('#ch-hits').innerHTML = ''; const i = $('input', el); i.value = ''; if (on) i.focus(); else if (open && !modalOpen()) $('#ch-in').focus(); },
  async search(q) {
    const el = $('#ch-hits'), k = this.key; if (q.trim().length < 2) { el.innerHTML = ''; return; }
    let r; try { r = await api(`/api/chat/c/${k}/search?q=${encodeURIComponent(q)}`); } catch (e) { return toast(e.message, 'err'); }
    if (k !== this.key || $('#ch-find input').value !== q) return;
    el.innerHTML = r.map(m => `<button data-to="${m.id}"><small>${m.me ? 'Du' : esc(m.who || this.view.person.name)} · ${esc(m.when)}</small>${esc(m.text)}</button>`).join('') || '<div class="hint">Nichts gefunden.</div>';
    $$('button', el).forEach(b => b.onclick = () => this.jumpTo(+b.dataset.to));
  },
  async jumpTo(id) {
    if (!id) return;
    if (!this.msgs.some(m => m.id === id)) {
      const k = this.key; let v; try { v = await api(`/api/chat/c/${k}?around=${id}`); } catch (e) { return toast(e.message, 'err'); }
      if (k !== this.key || !this.view) return;  // inzwischen ein anderer Chat
      this.msgs = v.messages; this.view = { ...this.view, more: v.more }; this.more = v.more; this.draw();
    }
    const el = $(`#ch-log [data-id="${id}"]`); if (!el) return toast('Diese Nachricht gibt es nicht mehr.');
    el.scrollIntoView({ block: 'center' }); el.classList.add('hit'); setTimeout(() => el.classList.remove('hit'), 1800);
    if (!this.atEnd()) this.down('↓ Zum Ende');
  },
  pop(ev, items) { const r = ev.currentTarget.getBoundingClientRect(); CtxMenu.open(r.left, r.bottom + 4, items); CtxMenu.el.classList.toggle('stay', !ev.currentTarget.closest('#ch-log')); },
  jumpMenu(ev) {
    const o = this.view.options || [];
    this.pop(ev, o.length ? o.map(x => ({ label: esc(`${x.label} (${x.text})`), act: async () => { await this.act('jump', { option: x.id }); this.toEnd(); $('#ch-in').focus(); } })).concat(LAB.times(this.view)) : [{ label: `Weiter als ${this.view.lab ? 'zwei Jahre' : 'einen Tag'} geht es nicht voraus`, off: true }]);
  },
  /* Wie oft und wann von sich aus geschrieben wird. who: Name der Figur oder „die Gruppe“ */
  optionRows(v, who) {
    const opt = (l, on) => l.map(([k, t]) => `<option value="${k}"${k === on ? ' selected' : ''}>${t}</option>`).join('');
    return `<div class="srow"><span><b>Wie oft</b><span class="hint">Am Anfang seltener, wenn ihr euch gut kennt, öfter. Antwortest du nicht, wird es von selbst still.</span></span>
        <select id="ch-o-often">${opt([['aus', 'Nie'], ['selten', 'Selten, etwa zweimal die Woche'], ['normal', 'Normal, etwa einmal am Tag'], ['oft', 'Oft, mehrmals am Tag']], v.initiative)}</select></div>
      ${v.lab ? '' : `<div class="srow"><span><b>Wann</b><span class="hint">Schreiben braucht die Grafikkarte. Beim Spielen kommt nur, was vorher schon geschrieben war oder noch Platz findet. Gilt für alle Figuren.</span></span>
        <select id="ch-o-when">${opt([['frei', 'Nur, wenn der PC frei ist'], ['immer', 'Immer, auch beim Spielen']], v.when)}</select></div>`}
      <label class="srow"><span><b>Pause</b><span class="hint">${who === 'die Gruppe' ? 'Hier schreibt erst wieder jemand' : esc(who) + ' schreibt erst wieder'}, wenn du schreibst. Das passiert auch, wenn du „lass mich in Ruhe“ schreibst.</span></span>
        <input type="checkbox" class="tgl" id="ch-o-pause"${v.paused ? ' checked' : ''}></label>${v.emojis ? `<div class="srow"><span><b>Emojis</b><span class="hint">Wie oft ${esc(who)} welche benutzt und damit auf deine Nachrichten reagiert. Bei Kummer und Streit fallen sie weg.</span></span>
        <select id="ch-o-emo">${opt([['nie', 'Nie'], ['selten', 'Selten'], ['manchmal', 'Manchmal'], ['oft', 'Oft']], v.emojis)}</select></div>` : ''}${PHOTO.option(v)}
      <p class="hint">${v.lab ? 'Das gilt nur in dieser Testwelt. Hier schreibt nur jemand von sich aus, solange du da bist, und Mitteilungen gibt es keine.' : 'WAI Studio muss dafür laufen, zum Beispiel neben der Uhr. Meldungen stellst du unter Einstellungen → Benachrichtigungen ein.'}</p>`;
  },
  options() {
    const v = this.view, crowd = GROUP.on(v);  // Gruppen kommen nur aus der Testwelt hierher, sonst haben sie ein eigenes Fenster
    this.bindOptions(modal(`<h2>${crowd ? esc(this.title(v)) : `Chat mit ${esc(v.person.name)}`}</h2><h3>Von sich aus schreiben</h3>${this.optionRows(v, crowd ? 'die Gruppe' : v.person.name)}`));
  },
  bindOptions(el) {
    REFLECT.tones(el);
    PHOTO.bind(el);
    $('#ch-o-often', el).onchange = e => this.act('options', { initiative: e.target.value });
    const emo = $('#ch-o-emo', el); if (emo) emo.onchange = e => this.act('options', { emojis: e.target.value });
    $('#ch-o-pause', el).onchange = e => this.act('options', { pause: e.target.checked });
    const when = $('#ch-o-when', el);  // fehlt in der Testwelt: Es gilt für den echten Chat mit
    if (when) when.onchange = async e => { try { await post('/api/chat/when', { when: e.target.value }); this.view.tag = ''; this.poll(true); } catch (x) { toast(x.message, 'err'); } };
  },
  menu(ev) {
    if (this.view.meet) return this.pop(ev, MEET.menu());
    if (this.view.lab) return this.pop(ev, LAB.menu(this.view));
    if (this.view.mode === 'rollenspiel') return this.pop(ev, LAB.add(STORY.menu()));
    if (GROUP.on(this.view)) return this.pop(ev, LAB.add(GROUP.menu()));
    const w = this.data.chats.find(c => c.key === this.key)?.world;
    this.pop(ev, LAB.add(['Figur', { label: '⚙ Einstellungen …', act: () => this.options() }, ...PHOTO.menu(this.view), INSIGHT.item(), REFLECT.item(), { label: '🗑 Chat löschen …', danger: true, act: () => this.wipe(this.key) }, { label: '↺ Von vorn beginnen …', danger: true, act: async () => {
      if (!await ask('Von vorn beginnen? Alle Figuren vergessen euch. Der alte Chat wird abgelegt und bleibt auf diesem PC gespeichert.', { ok: 'Von vorn beginnen', danger: true })) return;
      this.leave(w, false);
    } }, { label: '🗑 Alles endgültig löschen …', danger: true, act: async () => {
      if (!await ask(`Alltag und Rollenspiel endgültig löschen, mit allen Chats, Geschichten, eigenen Figuren, Erinnerungen und Sicherungen? Das lässt sich nicht zurücknehmen. Was du früher abgelegt hast, bleibt auf diesem PC gespeichert und steht unter „Welten und Sicherungen“.${this.data.chats.some(c => c.lab) ? ' Testwelten verschwinden mit.' : ''}`, { ok: 'Endgültig löschen', danger: true })) return;
      this.leave(w, true);
    } }]));
  },
  /* Einen Chat endgültig löschen: Einzelchat, Gruppe oder Geschichte */
  async wipe(k) {
    const c = this.data.chats.find(c => c.key === k); if (!c) return;
    const n = c.names[0], crowd = this.data.chats.some(x => x.world === c.world && x.kind === 'gruppe' && x.names.includes(n));
    const text = c.mode === 'rollenspiel' ? `Die Geschichte „${c.title}“ endgültig löschen, auch aus den Sicherungen?`
      : c.kind === 'gruppe' ? `Die Gruppe „${c.title}“ endgültig löschen, auch aus den Sicherungen? Die Einzelchats bleiben.`
        : `Den Chat mit ${n} endgültig löschen, auch aus den Sicherungen? ${n} vergisst, was ihr dort geschrieben habt. ${crowd ? 'Eure Gruppen bleiben.' : 'Über „✚ Neu“ könnt ihr später von vorn anfangen.'}`;
    if (!await ask(text + (c.lab ? ' Dein echter Chat bleibt, wie er ist.' : '') + ' Das lässt sich nicht zurücknehmen.', { ok: 'Endgültig löschen', danger: true })) return;
    try { toast((await del(`/api/chat/c/${k}`)).done ? 'Der Chat ist gelöscht.' : 'Der Chat ist gelöscht. Seine Sicherungen verschwinden, sobald sie niemand mehr festhält.', 'ok'); } catch (e) { return toast(e.message, 'err'); }
    if (this.key === k) this.key = null;
    await this.forget(k); this.open();
  },
  /* Was der Browser von Gelöschtem noch weiß: Entwürfe und nicht Gesendetes. k: Chat oder ganze Welt, dazu alles, was aus der Liste verschwunden ist. Szenen stehen in keiner Liste, bei ihnen weiß nur der Server, ob es sie noch gibt */
  async forget(k) {
    const keys = () => this.data.chats.map(c => c.key), old = keys(); await this.list(); const now = keys();
    for (const id of Object.keys(localStorage)) {
      const x = id === 'wai-chat' ? localStorage.getItem(id) : /^wai-chat-(?:draft|unsent)-(.+)/.exec(id)?.[1]; if (!x) continue;
      if (x === k || x.startsWith(k + '.') || !now.includes(x) && (old.includes(x) || await api(`/api/chat/c/${x}`).then(() => false, e => e.status === 404))) localStorage.removeItem(id);
    }
    for (const m of [INSIGHT.seen, INSIGHT.notes]) for (const id of [...m.keys()]) if (!now.some(x => id.startsWith(x + ':'))) m.delete(id);  // aufgedeckte Karten und Tagebuch
  },
  /* forever: alle Welten samt Testwelten, auch solchen aus einem früheren Alltag. Der jetzige Alltag kommt zuletzt. Klappt vorher etwas nicht, ist der Chat noch eingerichtet, und man kann es noch einmal versuchen */
  async leave(w, forever) {
    if (forever) await this.list();
    let done = true;
    for (const x of [...(forever ? this.data.worlds.filter(x => x.id !== w).map(x => x.id) : []), w]) {
      try { done = (await post(`/api/chat/worlds/${x}/restart`, { forever })).done && done; } catch (e) { toast(e.message, 'err'); return this.open(); }
      await this.forget(x);
    }
    if (!done) toast('Ein anderes Programm hält noch Dateien des Chats fest. Sie werden gelöscht, sobald es geht.');
    this.key = null; this.view = null; this.msgs = []; $('#chat-root').innerHTML = ''; this.open();
  },

  init() {
    // Die Liste auch dann holen, wenn ein Chat offen ist: Sonst merkt niemand, dass inzwischen jemand anders geschrieben hat
    const fresh = async () => {
      await this.list(); if (!this.data) return;
      if ($('#ch-load') && this.data.ready && activeTab() === 'chat') return this.open();  // das Sprachmodell ist inzwischen da
      this.drawList();
    };
    const again = () => { if (this.shown() && this.key) { this.poll(true); fresh(); } };
    document.addEventListener('visibilitychange', again); window.addEventListener('focus', again);
    const side = async () => { await fresh(); this.listTimer = setTimeout(side, 15000); };
    setTimeout(side, 2500);
  },
};

/* Bereich „Chat“ im Update-Center: was nötig ist, was freiwillig dazukommt, und ob der Platz reicht */
const gb = n => (n / 1e9).toFixed(n < 995e6 ? 2 : 1).replace('.', ',') + ' GB';

const CHATUPD = {
  timer: null,
  ACTIVE: ['startet', 'lädt', 'prüft', 'entpackt'],
  PARTS: [['chat', 'Nötig für den Chat', ''], ['bilder', 'Für Bilder im Chat', 'freiwillig'], ['rollenspiel', 'Für schönere Geschichten', 'freiwillig']],
  gone: (s, part) => s.packages.filter(p => p.part === part && !p.installed),
  sum: l => l.reduce((n, p) => n + p.missing, 0),
  loads(p) { return this.ACTIVE.includes(p.download.status); },
  /* Bytes, die für diese Pakete (samt laufender Downloads) auf dem Laufwerk fehlen. 0: Es reicht */
  short(s, l) { const all = s.packages.filter(p => !p.installed && (l.includes(p) || this.loads(p))); return Math.max(0, all.reduce((n, p) => n + p.missing + p.disk, s.reserve) - s.free); },
  tight(s, n) { return `Zu wenig Platz: Auf Laufwerk ${s.drive} sind ${gb(s.free)} frei. Mach dort noch mindestens ${gb(Math.max(n, 1e7))} frei.`; },
  /* Ein Satz für die Chat-Seite, solange noch etwas Nötiges fehlt */
  much(s) {
    const l = this.gone(s, 'chat'); if (s.blocked || !l.length) return '';
    if (l.some(p => this.loads(p))) return 'Der Download läuft schon.';
    const n = this.short(s, l); return n ? this.tight(s, n) : `Noch zu laden: ${gb(this.sum(l))}. Frei auf dem Laufwerk: ${gb(s.free)}.`;
  },
  async render() {
    const el = $('#upd-chat-list'); if (!el) return;
    let s; try { s = await api('/api/chat/packages'); } catch (e) { el.innerHTML = `<span class="hint">${esc(e.message)}</span>`; return; }
    clearTimeout(this.timer);
    UPD.chat = s; UPD.nav();
    if (s.blocked) { el.innerHTML = `<div class="hint">${esc(s.blocked)}</div>`; return; }
    const running = s.packages.some(p => this.loads(p)), miss = this.gone(s, 'chat'), extra = this.PARTS.slice(1).map(([k, t]) => [t, this.sum(this.gone(s, k))]).filter(x => x[1]);
    const state = miss.length ? `Bis zum ersten Chat fehlen noch ${gb(this.sum(miss))}.` : extra.length ? 'Der Chat ist eingerichtet.' : 'Alles ist eingerichtet.';
    const part = ([k, title, more]) => {
      const l = s.packages.filter(p => p.part === k), gone = this.gone(s, k), n = this.short(s, gone);
      return `<div class="up-part"><h3>${title}${more ? ` <span class="chip">${more}</span>` : ''}</h3>${gone.length > 1 && !gone.some(p => this.loads(p)) ? `<button class="btn ${k === 'chat' ? 'primary ' : ''}small" data-all="${k}" ${n ? 'disabled' : ''}>⬇ Alles laden (${gb(this.sum(gone))})</button>` : ''}</div>`
        + (n && gone.length && !running ? `<div class="hint err">${esc(this.tight(s, n))}</div>` : '')
        + l.map(p => `<div class="vm"><div><b>${esc(p.name)}</b>
          <div class="hint">${esc(p.desc)}${p.license ? ` Lizenz: ${esc(p.license)} (${esc(p.by)}).` : ''}</div></div><div class="vm-act">${this.act(p, !p.installed && this.short(s, [p]) > 0)}</div></div>`).join('');
    };
    el.innerHTML = `<div class="up-sum"><b>${state}</b><div class="hint">${extra.length ? `Freiwillig dazu: ${extra.map(([t, n]) => `${t.replace('Für ', '')} ${gb(n)}`).join(', ')}. ` : ''}Frei auf Laufwerk ${esc(s.drive)} ${gb(s.free)}.</div></div>`
      + this.PARTS.map(part).join('')
      + (s.zips ? `<div class="vm"><div><b>Entpackte Archive</b><div class="hint">Das Programm für Sprachmodelle ist eingerichtet, die beiden ZIP-Dateien werden nicht mehr gebraucht.</div></div>
          <div class="vm-act"><button class="btn small" data-zips>Löschen (${gb(s.zips)})</button></div></div>` : '')
      + '<div class="hint" style="margin-top:6px">Gespeichert in <code>models/llm</code> und <code>models/foto</code>.</div>';
    const go = async f => { try { await f(); } catch (e) { toast(e.message, 'err'); } this.render(); };
    const by = id => s.packages.find(p => p.id === id);
    $$('[data-dl]', el).forEach(b => b.onclick = async () => {
      const p = by(b.dataset.dl);
      if (!p.missing || await ask(`${p.name} herunterladen? Das sind ${gb(p.missing)}.`, { ok: 'Herunterladen' })) go(() => post(`/api/chat/packages/${p.id}/download`, {}));
    });
    $$('[data-all]', el).forEach(b => b.onclick = async () => {
      const l = this.gone(s, b.dataset.all);
      if (await ask(`${l.map(p => p.name).join(' und ')} herunterladen? Das sind ${gb(this.sum(l))}.`, { ok: 'Herunterladen' })) go(async () => { for (const p of l) await post(`/api/chat/packages/${p.id}/download`, {}); });
    });
    $$('[data-cancel]', el).forEach(b => b.onclick = () => { b.disabled = true; go(() => post(`/api/chat/packages/${b.dataset.cancel}/cancel`, {})); });
    $$('[data-del]', el).forEach(b => b.onclick = async () => {
      const p = by(b.dataset.del);
      if (await ask(`${p.name} löschen? ${gb(p.size)} werden frei.${p.need ? ' Ohne geht der Chat nicht.' : ''}`, { ok: 'Löschen', danger: true })) go(() => del('/api/chat/packages/' + p.id));
    });
    const z = $('[data-zips]', el); if (z) z.onclick = () => go(() => del('/api/chat/packages/zips'));
    if (running) this.timer = setTimeout(() => { if (el.offsetParent) this.render(); }, 1000);
  },
  act(p, full) {
    const d = p.download, st = d.status;
    if (p.installed) return `<span class="chip ok">✓ Installiert</span><span class="hint">${gb(p.size)}</span><button class="btn small danger" data-del="${p.id}">Löschen</button>`;
    if (this.ACTIVE.includes(st)) {
      const pct = d.total ? Math.min(100, 100 * d.done / d.total) : 0;
      const txt = st === 'lädt' ? `${gb(d.done)} von ${gb(d.total)} · ${(d.speed / 1e6).toFixed(0)} MB/s` : { startet: 'startet …', prüft: 'wird geprüft …', entpackt: 'wird entpackt …' }[st];
      return `<div class="vm-prog"><div class="progress"><div style="width:${pct}%"></div></div><span class="hint">${txt}</span><button class="btn small" data-cancel="${p.id}">Abbrechen</button></div>`;
    }
    return `<button class="btn ${p.need ? 'primary ' : ''}small" data-dl="${p.id}" ${full ? 'disabled title="Dafür ist auf dem Laufwerk zu wenig Platz"' : ''}>${p.missing ? `⬇ ${p.missing < p.size ? 'Fortsetzen (noch ' : 'Herunterladen ('}${gb(p.missing)})` : 'Fertig einrichten'}</button>
      ${st === 'fehler' ? `<div class="hint err">Fehler: ${esc(d.error || '')}</div>` : ''}`;
  },
  /* Kachel in der Übersicht des Update-Centers */
  tile(s) {
    if (!s) return ['', '–'];
    if (s.blocked) return ['', 'Auf diesem PC nicht möglich'];
    if (s.packages.some(p => this.loads(p))) return ['busy', 'Wird geladen'];
    return s.ready ? ['ok', '✓ Eingerichtet'] : ['', 'Nicht eingerichtet'];
  },
};
