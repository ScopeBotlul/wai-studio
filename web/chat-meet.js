/* Verabredungen im Alltag: Ist eine fällig, erzählt man danach, wie es war, oder spielt sie als Szene. Zeichnen und Senden der Szene liegen in chat-story.js. */
const MEET = {
  /* Leiste über dem Eingabefeld. Rückgabe: '' = hier steht nichts an */
  bar(v) {
    if (v.meet) return v.meet.ended ? '<span>Dieses Treffen ist vorbei.</span><button class="btn tiny" data-m="home">Zurück zum Chat</button>' : '';
    if (v.meeting) return '<span>🤝 Euer Treffen läuft gerade.</span><button class="btn tiny primary" data-m="scene">Zur Szene</button>';
    if (!v.due) return '';
    return `<span>🤝 <b>${esc(v.due.when)}</b> · ${esc(v.due.title)}</span><button class="btn tiny primary" data-m="play" title="Ihr spielt das Treffen gemeinsam, wie im Rollenspiel">Als Szene spielen</button>
      <button class="btn tiny" data-m="tell" title="Du schreibst kurz auf, wie es war">Danach erzählen</button><button class="btn tiny" data-m="off">Ausgefallen</button>`;
  },
  bind(el) {
    const on = (m, f) => { const b = $(`[data-m=${m}]`, el); if (b) b.onclick = f; };
    // Erst beim Klick nachsehen: Die Leiste kann in zwei Chats gleich lauten
    on('home', () => CHAT.select(CHAT.view.meet.home));
    on('scene', () => CHAT.select(CHAT.view.meeting));
    on('play', () => this.go({ how: 'szene' }));
    on('tell', () => this.tell(CHAT.view));
    on('off', async () => { if (await ask('Ist das Treffen ausgefallen? Es zählt dann als nicht passiert.', { ok: 'Ausgefallen' })) this.go({ how: 'ausfall' }); });
  },
  async go(body, path = 'meet', from = CHAT.key) {
    let r; try { r = await post(`/api/chat/c/${from}/${path}`, body); } catch (e) { toast(e.message, 'err'); return false; }
    await CHAT.list(); if (CHAT.view) CHAT.view.tag = '';
    CHAT.busyUntil = Date.now() + 8000; CHAT.select(r.key); $('#ch-in').focus();
    return true;
  },
  tell(v) {
    const k = CHAT.key, el = modal(`<h2>Wie war es?</h2><p class="hint">${esc(v.due.when)} · ${esc(v.due.title)}</p>
      <div data-guard><textarea id="me-text" rows="7" maxlength="1500" data-noac spellcheck="true" lang="de" placeholder="Zum Beispiel: Sie kam zehn Minuten zu spät und hat so getan, als wäre ich zu früh. Wir haben Kakao getrunken und uns über den Kellner lustig gemacht."></textarea></div>
      <p class="hint">Schreib auf, was passiert ist. ${GROUP.on(v) ? 'Alle, die dabei waren, erinnern' : esc(v.person.name) + ' erinnert'} sich danach daran.</p><button class="btn primary" id="me-go">So war es</button>`);
    const t = $('#me-text', el), go = $('#me-go', el); t.focus();
    go.onclick = async () => { go.disabled = true; if (await this.go({ how: 'erzählt', text: t.value.trim() }, 'meet', k)) closeModal(); else go.disabled = false; };
  },
  /* Eintrag im Messenger */
  row(m) {
    const x = m.meet, what = { szene: 'Ihr habt euch getroffen', 'erzählt': 'Ihr habt euch getroffen', ausfall: 'Treffen ausgefallen' }[x.how];
    return `<div class="ch-mid ch-meet" data-id="${m.id}"><div><b>🤝 ${what}</b><small>${esc(x.when)} · ${esc(x.title)}</small>${x.how === 'erzählt' ? `<p>${esc(m.text).replace(/\n/g, '<br>')}</p>` : ''}
      <span class="ch-meet-acts">${x.scene ? `<button class="btn tiny" data-a="scene" data-k="${esc(x.scene)}">Szene lesen</button>` : ''}<button class="btn tiny" data-a="del" title="Eintrag löschen">🗑</button></span></div></div>`;
  },
  menu() {
    const k = CHAT.key, done = CHAT.view.meet.ended;
    return [{ label: '‹ Zurück zum Chat', act: () => CHAT.select(CHAT.view.meet.home) }, ...(done ? [] : [{ label: '⚙ Länge der Antworten …', act: () => STORY.settings() },
      { label: '🗑 Treffen abbrechen …', danger: true, act: async () => {
        if (await ask('Die Szene verwerfen? Das Treffen steht danach wieder offen, und niemand weiß etwas davon.', { ok: 'Verwerfen', danger: true }) && await this.go({}, 'meet/cancel', k)) CHAT.forget(k);
      } }])];
  },
  async end() {
    const k = CHAT.key;
    if (await ask('Das Treffen beenden? Danach geht es im Chat weiter, und ihr erinnert euch beide daran.', { ok: 'Treffen beenden' })) this.go({}, 'meet/end', k);
  },
};
