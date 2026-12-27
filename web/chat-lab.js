/* Testwelt, Welten und Sicherungen (nur am PC). Verlauf, Abfragen und Senden liegen in chat.js; hier steht, was in der Testwelt dazukommt. */
const LAB = {
  size: n => n < 1e5 ? Math.max(1, Math.round(n / 1e3)) + ' KB' : n < 1e9 ? (n / 1e6).toFixed(n < 1e7 ? 1 : 0).replace('.', ',') + ' MB' : gb(n),
  KIND: { alltag: 'Alltag', rollenspiel: 'Rollenspiel' },

  // -------------------------------------------- in der Liste und im Menü
  /* Unter den echten Chats: je Testwelt ein eigener Kasten, ganz unten die Tür zur Verwaltung */
  list(chats, item) {
    const by = {}; for (const c of chats) if (c.lab) (by[c.world] ||= { title: c.lab, chats: [] }).chats.push(c);
    return Object.values(by).map(w => `<div class="lab-box" title="${esc(w.title)}: Nichts hiervon kommt im echten Chat an"><div class="ch-group"><span>🧪 ${esc(w.title)}</span></div>${w.chats.map(item).join('')}</div>`).join('')
      + '<button class="lab-door" id="lab-door" title="Welten und Sicherungen"><i>💾</i><span>Welten und Sicherungen</span></button>';
  },
  /* Weitere Punkte für die Menüs der echten Chats. Das Rote steht abgesetzt ganz unten */
  add(items) {
    const more = [...(CHAT.view.mode === 'rollenspiel' ? [] : [{ label: '🧪 Testwelt aus jetzigem Stand …', act: () => this.create() }]), this.asText(), { label: '💾 Welten und Sicherungen …', act: () => this.worlds() }];
    return [...items.filter(i => !i.danger), 'Verwalten', ...more, '-', ...items.filter(i => i.danger)];
  },
  asText() { const k = CHAT.key; return { label: '⬇ Als Textdatei speichern …', act: () => this.text(k) }; },
  /* Alles, was sich in einer Kopie ausprobieren lässt. Wer in einer Gruppe ist, steht fest: Dazuholen gibt es nur im echten Chat */
  menu(v) {
    return [GROUP.on(v) ? 'Gruppe' : 'Figur', { label: '⚙ Einstellungen …', act: () => CHAT.options() }, ...PHOTO.menu(v), INSIGHT.item(), REFLECT.item(), 'Verwalten', this.asText(), { label: '💾 Welten und Sicherungen …', act: () => this.worlds() },
      '-', { label: '🗑 Testwelt löschen …', danger: true, act: () => this.remove(v.lab.world, v.lab.title) }];
  },
  /* Oranger Rahmen und Leiste über dem Verlauf */
  frame(v) {
    const main = $('#ch-main'); let el = $('#lab-bar');
    if (!el) { $('#ch-head').insertAdjacentHTML('afterend', '<div class="lab-bar hidden" id="lab-bar"></div>'); el = $('#lab-bar'); }
    main.classList.toggle('lab', !!v.lab); el.classList.toggle('hidden', !v.lab);
    const h = v.lab ? `<b>🧪 TESTWELT</b><span class="lab-now">${esc(v.clock.label)}</span><span class="hint">Nichts hiervon kommt im echten Chat an.</span><button class="btn tiny" data-l="del">Löschen …</button>` : '';
    if (el._html === h) return;
    el._html = h; el.innerHTML = h;
    if (v.lab) $('[data-l=del]', el).onclick = () => this.remove(v.lab.world, v.lab.title);
  },

  // -------------------------------------------- Testwelt
  async create() {
    if (!await ask('Eine Kopie deines Alltags zum Ausprobieren anlegen? Darin kannst du alles schreiben, die Zeit um Tage vorstellen und dieselbe Nachricht mehrmals beantworten lassen. Deine Figuren im echten Chat erfahren davon nichts.', { title: 'Testwelt', ok: 'Testwelt anlegen' })) return;
    const v = CHAT.view, here = v && v.mode !== 'rollenspiel' && !v.lab && !v.meet ? CHAT.key.split('.')[1] : '';
    let r; try { r = await post('/api/chat/lab', {}); } catch (e) { return toast(e.message, 'err'); }
    toast(`${r.title} ist da.`, 'ok'); await CHAT.list();
    const k = CHAT.data.chats.find(c => c.key === `${r.id}.${here}`)?.key || r.key; if (k) CHAT.select(k); else CHAT.drawList();  // derselbe Chat wie eben
  },
  async remove(wid, title) {
    if (!await ask(`„${title}“ endgültig löschen? Alles, was du darin geschrieben hast, ist dann weg. Dein echter Chat bleibt, wie er ist.`, { ok: 'Löschen', danger: true })) return false;
    return this.gone(wid, `/api/chat/lab/${wid}`);
  },
  /* Welt löschen und alles vergessen, was die Seite sich zu ihr gemerkt hat */
  async gone(wid, path) {
    try { if (!(await del(path)).done) toast('Ein anderes Programm hält noch Dateien fest. Sie werden gelöscht, sobald es geht.'); } catch (e) { toast(e.message, 'err'); return false; }
    await CHAT.forget(wid);  // auch die Testwelten, die mit ihr verschwunden sind
    if (CHAT.key?.startsWith(wid + '.')) { CHAT.key = null; CHAT.view = null; CHAT.msgs = []; localStorage.removeItem('wai-chat'); await CHAT.open(); } else CHAT.drawList();
    return true;
  },
  /* Weitere Ziele im Menü „Zeit“ */
  times(v) { return v.lab ? [{ label: 'Genaues Datum …', act: () => this.date(v) }] : []; },
  date(v) {
    const k = CHAT.key, z = t => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin', dateStyle: 'short', timeStyle: 'short' }).format(new Date(t * 1000)).replace(' ', 'T'), n = v.clock.now;
    const el = modal(`<h2>Zeit vorstellen</h2><p class="hint">In der Testwelt ist es ${esc(v.clock.label)}. Zurück geht es nicht, und höchstens 60 Tage auf einmal.</p>
      <label>Neues Datum und Uhrzeit<input type="datetime-local" id="lab-date" min="${z(n + 60)}" max="${z(n + 60 * 86400)}" value="${z(n + 86400)}"></label><button class="btn primary" id="lab-go">Vorstellen</button>`);
    const go = $('#lab-go', el), t = $('#lab-date', el); t.focus();
    go.onclick = async () => {
      if (!t.value) return toast('Bitte ein Datum wählen.', 'err');
      go.disabled = true;
      try { await post(`/api/chat/c/${k}/jump`, { option: t.value.slice(0, 16) }); } catch (e) { go.disabled = false; return toast(e.message, 'err'); }
      closeModal(); CHAT.busyUntil = Date.now() + 8000; if (CHAT.view) CHAT.view.tag = ''; CHAT.goEnd = true; CHAT.poll(true);
    };
  },

  // -------------------------------------------- noch einmal beantworten
  button: (m, v) => v.lab && m.me ? '<button data-a="probe" title="Noch einmal beantworten lassen und die Antworten vergleichen">⟳</button>' : '',
  /* Unter dem Verlauf: dasselbe für die letzte eigene Nachricht */
  tools(v, msgs) {
    const m = v.lab && !v.typing && !v.busy && !CHAT.pending.length && msgs.filter(m => m.me && m.kind === 'text').pop();
    return m ? `<div class="ch-mid" data-id="${m.id}"><button class="btn tiny" data-a="probe" title="Der Verlauf ändert sich dabei nicht">⟳ Noch einmal beantworten lassen</button></div>` : '';
  },
  click(b, m) { if (b.dataset.a === 'probe' && m) this.probe(m); },
  async probe(m) {
    const url = `/api/chat/lab/${CHAT.key}/again`, was = this.asked, me = this.asked = { url, id: m.id }, el = modal(`<h2>Noch einmal beantworten</h2>
      <p class="hint">Dieselbe Nachricht, dieselbe Lage wie damals, eine neue Antwort. Der Verlauf ändert sich dabei nicht.</p>
      <div class="lab-ask" id="lab-ask"></div><div class="lab-answers" id="lab-answers"></div>
      <div class="mk-acts"><button class="btn primary" id="lab-more">⟳ Noch eine Antwort</button><span class="hint" id="lab-most"></span></div>`), gen = MODAL_GEN;
    const more = $('#lab-more', el), bubble = t => `<div class="ch-b">${esc(t).replace(/\n/g, '<br>')}</div>`; let d = null;
    const draw = () => {
      $('#lab-ask', el).innerHTML = d.asked.map(bubble).join(''); let n = 0;
      $('#lab-answers', el).innerHTML = d.answers.map(a => `<div class="lab-card ${a.chat ? 'now' : ''}"><small>${a.chat ? 'Im Chat' : 'Versuch ' + ++n} · ${esc(a.who)}</small>${a.texts.map(bubble).join('') || '<i class="hint">gelesen, keine Antwort</i>'}</div>`).join('')
        + (d.state === 'läuft' ? `<div class="lab-card"><small>${d.wait ? esc(d.wait) : 'Schreibt …'}</small>${d.wait ? '' : '<div class="ch-b ch-dots"><i></i><i></i><i></i></div>'}</div>` : '');
      $('#lab-most', el).textContent = n >= d.most ? `Es bleiben die letzten ${d.most} Versuche stehen.` : ''; more.disabled = d.state === 'läuft';
    };
    const load = async () => { try { d = await api(`${url}/${m.id}`); } catch (e) { if (gen === MODAL_GEN) toast(e.message, 'err'); return false; } if (gen !== MODAL_GEN) return false; draw(); return true; };
    const quit = () => { if (this.asked === me) del(url).catch(() => {}); };  // Fenster zu: nicht weiterschreiben, außer es ist schon wieder offen
    const watch = async () => {
      while (await load() && d.state === 'läuft') await new Promise(r => setTimeout(r, 700));
      if (gen !== MODAL_GEN) return quit();
      more.disabled = false; if (d?.error) toast(d.error, 'err');
    };
    const go = async () => { more.disabled = true; try { await post(`${url}/${m.id}`, {}); } catch (e) { more.disabled = false; return toast(e.message, 'err'); } watch(); };
    more.onclick = go;
    if (was && (was.url !== url || was.id !== m.id)) await del(was.url).catch(() => {});  // Das vorige Fenster wartet vielleicht noch auf seine Antwort
    if (await load()) { if (d.state === 'läuft') watch(); else if (!d.answers.some(a => !a.chat)) go(); } else if (gen !== MODAL_GEN) quit();
  },

  // -------------------------------------------- Welten
  /* Einrichtung: Wer schon eine Welt hat (neuer PC, abgelegter Chat), beginnt nicht von vorn */
  setup(root) {
    $('.ch-setup', root).insertAdjacentHTML('beforeend', '<p class="hint lab-old">Du hast schon eine Welt, abgelegt oder als Datei? <button class="btn small" id="lab-old">Gespeicherte Welt öffnen …</button></p>');
    $('#lab-old', root).onclick = () => this.worlds();
  },
  async worlds() {
    let d; const gen = MODAL_GEN; try { d = (await api('/api/chat/worlds')).worlds; } catch (e) { return toast(e.message, 'err'); }
    if (gen !== MODAL_GEN) return;
    const about = w => w.broken ? 'Diese Welt lässt sich gerade nicht lesen.' : `Mit ${esc(w.people.join(', ')) || 'noch niemandem'} · ${w.messages === 1 ? 'eine Nachricht' : w.messages + ' Nachrichten'}${w.from ? ` · ${esc(w.from === w.to ? w.from : `${w.from} bis ${w.to}`)}` : ''} · ${this.size(w.size)}`;
    const btn = (a, t, more = '') => `<button class="btn small ${more}" data-w="${a}">${t}</button>`;
    const row = w => `<div class="vm ${w.kind === 'test' ? 'lab-row' : ''}" data-id="${esc(w.id)}"><div><b>${esc(this.KIND[w.kind] || w.title)}</b>${w.kind !== 'test' && !w.archived ? ' <span class="chip ok">benutzt du gerade</span>' : ''}${w.imported ? ' <span class="chip">eingelesen</span>' : ''}<div class="hint">${about(w)}</div></div>
      <div class="vm-act">${w.kind === 'test' ? btn('open', 'Öffnen') + btn('del', 'Löschen …', 'danger') : (w.archived && !w.broken ? btn('use', 'Benutzen', 'primary') : '') + btn('backups', 'Sicherungen …') + (w.broken ? '' : btn('zip', '⬇ Als ZIP')) + (w.archived ? btn('del', 'Löschen …', 'danger') : '')}</div></div>`;
    const part = (title, l) => l.length ? `<h3>${title}</h3>${l.map(row).join('')}` : '';
    const now = d.filter(w => !w.archived && w.kind !== 'test'), tests = d.filter(w => w.kind === 'test'), old = d.filter(w => w.archived);
    const el = modal(`<h2>Welten und Sicherungen</h2><p class="hint">Eine Welt ist alles zusammen: Figuren, Chats, Erinnerungen und Bilder. Alltag und Rollenspiel sind getrennt.</p>
      ${part('In Benutzung', now)}${part('Zum Ausprobieren', tests)}${part('Abgelegt', old)}
      <div class="mk-acts">${now.some(w => w.kind === 'alltag') ? '<button class="btn" id="lab-new">🧪 Testwelt aus jetzigem Stand</button>' : ''}<button class="btn" id="lab-take">⬆ Welt aus ZIP einlesen …</button><input type="file" accept=".zip" class="hidden" id="lab-file"></div>`);
    const make = $('#lab-new', el), file = $('#lab-file', el);
    if (make) make.onclick = async () => { closeModal(); this.create(); };
    $('#lab-take', el).onclick = () => file.click();
    file.onchange = () => { const f = file.files[0]; file.value = ''; if (f) this.take(f); };
    $$('[data-w]', el).forEach(b => b.onclick = async () => {
      const w = d.find(x => x.id === b.closest('[data-id]').dataset.id), a = b.dataset.w;
      if (a === 'backups') return this.backups(w);
      if (a === 'zip') { b.disabled = true; await this.zip(w); b.disabled = false; }
      if (a === 'use') this.use(w);
      if (a === 'open') { closeModal(); await CHAT.list(); const c = CHAT.data.chats.find(c => c.world === w.id); if (c) CHAT.select(c.key); }
      if (a === 'del' && (w.kind === 'test' ? await this.remove(w.id, w.title) : await ask(`Diese abgelegte Welt endgültig löschen, mit allen Nachrichten, Erinnerungen und Sicherungen?${tests.length ? ' Testwelten, die aus ihr entstanden sind, verschwinden mit.' : ''} Das lässt sich nicht zurücknehmen.`, { ok: 'Endgültig löschen', danger: true }) && await this.gone(w.id, `/api/chat/worlds/${w.id}`)) && b.isConnected) this.worlds();
    });
  },
  /* Alles neu aufbauen: Hinter der Seite liegt jetzt eine andere Welt oder ein anderer Stand. k: Chat, der wieder offen sein soll */
  fresh(k = '') { closeModal(); CHAT.key = null; CHAT.view = null; CHAT.msgs = []; localStorage.setItem('wai-chat', k); $('#chat-root').innerHTML = ''; return CHAT.open(); },
  async use(w, sure = false) {
    if (!sure && !await ask(`Diese Welt wieder benutzen? ${w.kind === 'alltag' ? 'Dein jetziger Alltag' : 'Dein jetziges Rollenspiel'} wird dafür abgelegt und lässt sich genauso zurückholen.`, { ok: 'Benutzen' })) return;
    try { await post(`/api/chat/worlds/${w.id}/use`, {}); } catch (e) { return toast(e.message, 'err'); }
    await this.fresh(); toast('Du benutzt jetzt diese Welt.', 'ok');
  },

  // -------------------------------------------- speichern und einlesen
  async zip(w) {
    if (!await ask('Diese Welt als ZIP in den Ordner „Downloads“ speichern? Die Datei ist nicht verschlüsselt: Wer sie hat, kann alle Nachrichten und Erinnerungen lesen, auch die Geheimnisse deiner Figuren.', { ok: 'Speichern' })) return;
    try { const r = await post(`/api/chat/worlds/${w.id}/export`, {}); this.saved(r); } catch (e) { toast(e.message, 'err'); }
  },
  saved(r) { toast(`Gespeichert: ${r.name} in ${r.folder}`, 'ok'); },
  async text(k) {
    if (!await ask('Diesen Chat als Textdatei in den Ordner „Downloads“ speichern? Wer die Datei hat, kann alles lesen.', { ok: 'Speichern' })) return;
    try { const r = await post(`/api/chat/c/${k}/export`, {}); this.saved(r); } catch (e) { toast(e.message, 'err'); }
  },
  async take(file) {
    const known = !!CHAT.data?.me;
    if (!known && !await ask('Der Chat ist nur für Erwachsene. Bist du volljährig?', { ok: 'Ja, ich bin volljährig', cancel: 'Nein' })) return;
    modal('<h2>Welt einlesen</h2><div class="mk-wait" id="lab-wait"><span class="ch-dots"><i></i><i></i><i></i></span><span>Wird geprüft und eingelesen …</span></div>');
    let r; const gen = MODAL_GEN;
    try { r = await api(`/api/chat/import${known ? '' : '?adult=true'}`, { method: 'POST', body: file }); } catch (e) { toast(e.message, 'err'); return gen === MODAL_GEN ? this.worlds() : undefined; }
    const lost = r.lost ? ` ${r.lost === 1 ? 'Ein Eintrag passte' : r.lost + ' Einträge passten'} nicht in den Chat und ${r.lost === 1 ? 'fehlt' : 'fehlen'}.` : '';
    if (await ask(`Eingelesen: ${this.KIND[r.kind]} mit ${r.people.join(', ')}.${lost} Jetzt benutzen? ${known ? 'Deine jetzige Welt wird dafür abgelegt. Du findest beide unter „Welten und Sicherungen“.' : ''}`, { title: 'Welt einlesen', ok: 'Jetzt benutzen', cancel: 'Später' })) this.use(r, true); else this.worlds();
  },

  // -------------------------------------------- Sicherungen
  async backups(w, l) {
    const gen = MODAL_GEN;
    try { l ||= (await api(`/api/chat/worlds/${w.id}/backups`)).backups; } catch (e) { return toast(e.message, 'err'); }
    if (gen !== MODAL_GEN) return;
    const el = modal(`<h2>Sicherungen: ${esc(this.KIND[w.kind])}</h2><p class="hint">Einmal am Tag wird von selbst gesichert. Es bleiben die letzten 7. Löschst du Nachrichten endgültig, verschwinden auch die Sicherungen, in denen sie noch stehen.</p>
      ${l.map(b => `<div class="vm" data-b="${esc(b.name)}"><div><b>${esc(b.when)}</b><div class="hint">${esc(b.why)} · ${this.size(b.size)}</div></div><div class="vm-act"><button class="btn small">Wiederherstellen …</button></div></div>`).join('') || '<p>Noch keine Sicherung.</p>'}
      <div class="mk-acts"><button class="btn primary" id="lab-save">Jetzt sichern</button><button class="btn" id="lab-back">‹ Zurück</button></div>`);
    $('#lab-back', el).onclick = () => this.worlds();
    $('#lab-save', el).onclick = async e => {
      e.target.disabled = true;
      try { const r = await post(`/api/chat/worlds/${w.id}/backup`, {}); toast('Gesichert.', 'ok'); if (e.target.isConnected) this.backups(w, r.backups); } catch (x) { toast(x.message, 'err'); e.target.disabled = false; }
    };
    $$('[data-b] button', el).forEach(b => b.onclick = async () => {
      const x = l.find(x => x.name === b.closest('[data-b]').dataset.b);
      if (!await ask(`Den Stand von ${x.when} wiederherstellen? Alles, was danach geschrieben wurde, verschwindet aus dem Chat. Der jetzige Stand wird vorher gesichert, du kannst also zurück.`, { ok: 'Wiederherstellen', danger: true })) return;
      try { await post(`/api/chat/worlds/${w.id}/restore`, { name: x.name }); } catch (e) { return toast(e.message, 'err'); }
      await this.fresh(CHAT.key || ''); toast('Wiederhergestellt.', 'ok');
    });
  },
};
