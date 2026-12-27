/* In Ruhe prüfen: Nachrichten markieren, das Modell sieht sich den Ausschnitt unparteiisch an. Dazu die Hinweise zum Ton in den Einstellungen des Chats. Nur am PC. */
const REFLECT = {
  item() { return { label: '⚖ In Ruhe prüfen …', act: () => this.begin() }; },
  key: null, on: new Set(), last: null,  // key: Chat, in dem gerade markiert wird; last: zuletzt angetippt (für Umschalt + Klick)

  // -------------------------------------------- markieren
  begin(id, ids = [id]) {
    this.stop();
    const log = $('#ch-log'), v = CHAT.view; if (!log || !v || v.mode === 'rollenspiel') return;
    this.key = CHAT.key; this.on = new Set(ids.filter(Boolean)); this.last = id || null;
    const bar = document.createElement('div'); bar.className = 'ch-bar rf-bar'; bar.id = 'rf-bar';
    bar.innerHTML = '<span aria-live="polite" id="rf-count"></span><button class="btn small primary" id="rf-go">⚖ In Ruhe prüfen</button><button class="btn small" id="rf-no">Abbrechen</button>';
    $('.ch-write').before(bar); $('#ch-main').classList.add('rf-on');
    $('#rf-go').onclick = () => this.go(); $('#rf-no').onclick = () => { this.stop(); $('#ch-in').focus(); };
    this.click = e => {
      const row = e.target.closest('.ch-row[data-id]'); if (!row) return;
      e.preventDefault(); e.stopPropagation(); this.pick(+row.dataset.id, e.shiftKey);
    };
    this.keys = e => {
      if (modalOpen() || $('.ask') || !$('#ch-main')?.offsetParent) return;
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); this.stop(); $('#ch-in').focus(); }
      const row = e.target.closest?.('.ch-row[data-id]');
      if (row && (e.key === ' ' || e.key === 'Enter')) { e.preventDefault(); e.stopPropagation(); this.pick(+row.dataset.id, e.shiftKey); }
    };
    log.addEventListener('click', this.click, true); document.addEventListener('keydown', this.keys, true);
    this.watch = new MutationObserver(() => this.paint()); this.watch.observe(log, { childList: true });  // Der Verlauf wird bei jeder neuen Nachricht neu gezeichnet
    this.paint(); log.querySelector('.rf-yes')?.focus({ preventScroll: true });
  },
  pick(id, range) {
    const all = CHAT.msgs.filter(m => m.kind === 'text').map(m => m.id), a = all.indexOf(this.last), b = all.indexOf(id);
    if (range && a >= 0 && b >= 0) all.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(i => this.on.add(i));
    else if (!this.on.delete(id)) this.on.add(id);
    this.last = id; getSelection()?.removeAllRanges(); this.paint();
  },
  paint() {
    const log = $('#ch-log'); if (!log || CHAT.key !== this.key) return this.stop();
    if (CHAT.msgs.length) for (const id of this.on) if (id >= CHAT.msgs[0].id && !CHAT.msgs.some(m => m.id === id)) this.on.delete(id);  // gelöscht
    $$('.ch-row[data-id]', log).forEach(r => {
      const yes = this.on.has(+r.dataset.id);
      r.classList.toggle('rf-yes', yes); r.tabIndex = 0; r.setAttribute('role', 'checkbox'); r.setAttribute('aria-checked', yes);
    });
    const n = this.on.size;
    $('#rf-count').textContent = n ? `${n === 1 ? 'Eine Nachricht' : n + ' Nachrichten'} markiert. Klick an, worum es noch geht.` : 'Klick die Nachrichten an, um die es geht.';
    $('#rf-go').disabled = !n;
  },
  stop() {
    this.watch?.disconnect(); this.watch = null; this.key = null;
    const log = $('#ch-log'); $('#rf-bar')?.remove(); $('#ch-main')?.classList.remove('rf-on');
    document.removeEventListener('keydown', this.keys, true);
    if (!log) return;
    log.removeEventListener('click', this.click, true);
    $$('.ch-row[data-id]', log).forEach(r => { r.classList.remove('rf-yes'); for (const a of ['tabindex', 'role', 'aria-checked']) r.removeAttribute(a); });
  },

  // -------------------------------------------- prüfen lassen
  async go() {
    const k = this.key, ids = [...this.on], last = this.last; if (!k || !ids.length) return;
    const b = $('#rf-go'); b.disabled = true;
    let r; try { r = await post(`/api/chat/c/${k}/reflect`, { ids }); } catch (e) { b.disabled = false; return toast(e.message, 'err'); }
    this.stop();
    const again = () => { if (CHAT.key === k && !modalOpen()) this.begin(last, ids); }, d = await this.wait(r.id);
    if (!d) return again();  // abgebrochen: Die Auswahl bleibt für einen neuen Versuch
    if (d.error) { closeModal(); toast(d.error, 'err'); return again(); }
    if (d.result.help) this.help(d.result.help); else this.show(d.result, r.id);
    // Mit dem Fenster ist auch das Ergebnis weg, es steht nirgends sonst
    const gen = MODAL_GEN, o = new MutationObserver(() => { if (gen !== MODAL_GEN) { o.disconnect(); this.drop(r.id); } });
    o.observe($('#modal-body'), { childList: true });
  },
  drop: id => api(`/api/chat/reflect/${id}`, { method: 'DELETE' }).catch(() => {}),
  /* Wartet im Fenster auf den Auftrag. null: Der Nutzer hat das Fenster geschlossen, dann wird abgebrochen */
  async wait(id) {
    const el = modal('<div class="rf"><h2>⚖ In Ruhe prüfen</h2><div class="mk-wait"><span class="ch-dots"><i></i><i></i><i></i></span><span id="rf-step" aria-live="polite"></span></div><p class="hint">Das dauert etwa eine Minute. Im Chat ändert sich dabei nichts.</p><button class="btn" id="rf-stop">Abbrechen</button></div>'), gen = MODAL_GEN;
    $('#rf-stop', el).onclick = closeModal; $('#rf-stop', el).focus();
    for (let lost = 0; ;) {
      let d; try { d = await api(`/api/chat/reflect/${id}`); lost = 0; } catch (e) { if (e.status || ++lost > 5) d = { state: 'fehler', error: e.message }; }
      if (gen !== MODAL_GEN) { this.drop(id); return null; }
      if (d && d.state !== 'läuft') return d;
      if (d && $('#rf-step', el).textContent !== d.step) $('#rf-step', el).textContent = d.step;
      await new Promise(r => setTimeout(r, 500));
    }
  },

  // -------------------------------------------- Ergebnis
  show(r, id) {
    const name = i => r.sides.find(s => s.id === i)?.name || '', face = s => `<div class="rf-who">${CHAT.avatar(s.name, s.picture)}<b>${esc(s.name)}</b>${s.me ? '<small>du</small>' : ''}</div>`;
    const no = n => `<sup class="rf-n" title="${esc(r.quotes.find(q => q.n === n)?.text || '')}">${n}</sup>`, list = l => `<ul>${l.join('')}</ul>`, a = r.reaction, v = r.verdict;
    const word = v.kind === 'seite' ? `Eher ${esc(name(v.who))}` : v.kind === 'beide' ? 'Beide gleich' : 'Nicht entscheidbar';
    const el = modal(`<div class="rf"><h2>⚖ In Ruhe geprüft</h2>
      <h3>Darauf stützt sich die Prüfung</h3>
      <div class="rf-two">${r.sides.map(s => { const l = r.quotes.filter(q => q.who === s.id); return `<div>${face(s)}${l.map(q => `<blockquote>${no(q.n)}„${esc(q.text).replace(/\n/g, '<br>')}“</blockquote>`).join('') || '<p class="hint">Hat hier nichts geschrieben.</p>'}</div>`; }).join('')}</div>
      <h3>Das steht fest</h3>${r.sure.length ? list(r.sure.map(s => `<li>${esc(s.text)}${no(s.n)}</li>`)) : '<p class="hint">Nichts, was sich allein aus diesen Nachrichten sicher sagen lässt.</p>'}
      ${r.open.length ? `<h3>Das bleibt offen</h3>${list(r.open.map(t => `<li>${esc(t)}</li>`))}` : ''}
      ${r.against.length ? `<h3>Der stärkste Einwand</h3><div class="rf-two">${r.against.map(x => `<div class="rf-card"><b>gegen ${esc(name(x.who))}</b><p>${esc(x.text)}</p></div>`).join('')}</div>` : ''}
      <h3>Ergebnis</h3><div class="rf-card rf-end"><b>${word}</b><p>${esc(v.text)}</p></div>
      ${a ? `<h3>So hätte ${esc(a.name)} auch reagieren können</h3><div class="rf-other">${a.messages.map((t, i) => `<div class="ch-row${i ? ' joined' : ''}"><div class="ch-b">${esc(t)}</div></div>`).join('')}</div>
        ${a.hint ? `<p class="hint" id="rf-hint">Daraus wird auf Wunsch ein Hinweis zum Ton: „${esc(a.hint)}“</p>` : ''}` : ''}
      <div class="mk-acts">${a?.hint ? '<button class="btn primary" id="rf-wish">So hätte ich es mir gewünscht</button>' : ''}<button class="btn" id="rf-close">Schließen</button></div>
      <p class="hint">Die Prüfung kennt nur diese Nachrichten und kann sich irren. Im Chat ändert sie nichts, und niemand dort erfährt davon.</p></div>`);
    $('#rf-close', el).onclick = closeModal; $('#rf-close', el).focus({ preventScroll: true });
    const w = $('#rf-wish', el);
    if (w) w.onclick = async () => {
      w.disabled = true;
      try { await post(`/api/chat/reflect/${id}/wish`, {}); } catch (e) { w.disabled = false; return toast(e.message, 'err'); }
      w.textContent = '✓ Gemerkt'; $('#rf-hint', el).textContent = `${a.name} achtet ab jetzt darauf: „${a.hint}“ Löschen kannst du das in den Einstellungen dieses Chats (⋮).`;
    };
  },
  /* Jemandem geht es schlecht: keine Bewertung */
  help(h) {
    const el = modal(`<div class="rf rf-help"><h2>${esc(h.title)}</h2>${h.text.map(t => `<p>${esc(t)}</p>`).join('')}
      <div class="rf-two">${(h.danger ? [...h.contacts].reverse() : h.contacts).map(c => `<div class="rf-card"><b>${esc(c.name)}</b><strong>${esc(c.number)}</strong><p class="hint">${esc(c.about)}</p></div>`).join('')}</div>
      <div class="mk-acts"><button class="btn" id="rf-close">Schließen</button></div></div>`);
    $('#rf-close', el).onclick = closeModal; $('#rf-close', el).focus();
  },

  // -------------------------------------------- Hinweise zum Ton (Einstellungen des Chats)
  async tones(el) {
    const k = CHAT.key, box = document.createElement('div'); box.id = 'rf-tones'; el.append(box);
    let l; try { l = await api(`/api/chat/c/${k}/tone`); } catch (e) { box.innerHTML = `<p class="hint">${esc(e.message)}</p>`; return; }
    const draw = () => {
      const some = l.some(p => p.hints.length), who = l.length === 1 ? esc(l[0].name) : 'die Figur';
      box.innerHTML = `<h3>Hinweise zum Ton</h3><p class="hint">${some ? 'Das hast du dir nach einer Prüfung gewünscht. Es gilt überall, wo ihr euch schreibt.' : `Noch keine. Fahr im Chat über eine Nachricht und wähle ⚖ In Ruhe prüfen. Gefällt dir die andere Reaktion dort besser, merkt sich ${who} den Ton.`}</p>`
        + l.flatMap(p => p.hints.map(h => `<div class="srow"><span>${l.length > 1 ? `<b>${esc(p.name)}</b>` : ''}${esc(h.text)}</span><button class="btn small" data-tone="${h.id}" title="Diesen Hinweis löschen">🗑</button></div>`)).join('');
      $$('[data-tone]', box).forEach(b => b.onclick = async () => {
        b.disabled = true;
        try { await del(`/api/chat/c/${k}/tone/${b.dataset.tone}`); } catch (e) { b.disabled = false; return toast(e.message, 'err'); }
        for (const p of l) p.hints = p.hints.filter(h => h.id !== +b.dataset.tone); draw();
      });
    };
    draw();
  },
};
