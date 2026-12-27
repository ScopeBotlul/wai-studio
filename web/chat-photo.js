/* Bilder im Chat: Fotos im Verlauf, Profilbilder aussuchen, Bild zur Szene. Gemalt und geprüft wird auf dem Server, die Seite zeigt nur, was fertig ist. */
const PHOTO = {
  // -------------------------------------------- zeichnen
  /* Mit fester Größe, damit beim Laden nichts springt */
  img(p, wide, high) {
    if (!p?.url) return `<span class="hint">${p?.check ? 'Dieses Bild wird noch geprüft.' : 'Dieses Bild gibt es nicht mehr.'}</span>`;  // eingelesen: erst prüfen, dann zeigen
    const k = Math.min(1, wide / (p.w || wide), high / (p.h || high));
    return `<button class="ph-open" data-a="pic" data-src="${esc(p.url)}" title="Groß ansehen"><img src="${esc(p.url)}" width="${Math.round((p.w || wide) * k)}" height="${Math.round((p.h || high) * k)}" alt="${esc(p.alt || 'Foto')}"></button>`;
  },
  /* Foto im Messenger, anstelle des Textes */
  photo(m) { return this.img(m.picture, 280, 360); },
  /* Bild unter einem Beitrag im Rollenspiel */
  scene(m, v) {
    if (!m.picture) return '';
    const off = v.photo?.wait ? 'disabled' : '';
    return `<div class="ph-scene">${this.img(m.picture, 620, 480)}${v.meet?.ended ? '' : `<div class="ph-acts"><button class="btn tiny" data-a="paint" ${off} title="Zu diesem Beitrag ein neues Bild malen. Es ersetzt das alte.">↻ Neu malen</button><button class="btn tiny" data-a="unpaint" ${off} title="Nur das Bild löschen, der Beitrag bleibt">🗑 Bild löschen</button></div>`}</div>`;
  },
  tool(v, m) { return m.picture || v.photo?.wait ? '' : '<button class="btn tiny" data-a="paint" title="Diesen Augenblick als Bild malen">🎨 Bild zur Szene</button>'; },
  /* Unter dem Verlauf: ein Bild ist unterwegs, oder es hat nicht geklappt */
  line(v) {
    const p = v.photo; if (!p) return '';
    if (p.wait) return `<div class="ch-mid ph-wait"><span>${p.wait.kind === 'foto' ? '📷' : '🎨'} ${esc(p.wait.text)}</span> <button class="btn tiny" data-a="unphoto">Abbrechen</button></div>`;
    return p.oops ? `<div class="ch-mid"><span>${esc(p.oops)}</span></div>` : '';
  },
  /* Beim ersten Mal unter dem Namen: Hier fehlt noch ein Gesicht */
  first(v) { return v.person.picture || v.photo?.lack || v.mode === 'rollenspiel' && v.people.length > 1 ? '' : '<button class="btn small" data-a="face">🖼 Profilbild aussuchen</button>'; },
  click(b, m) {
    const a = b.dataset.a;
    if (a === 'pic') this.big(b.dataset.src);
    if (a === 'paint' && m) this.paint(m);
    if (a === 'unpaint' && m) this.unpaint(m);
    if (a === 'unphoto') CHAT.act('photo/cancel');
    if (a === 'face') this.face(CHAT.view.person.id);
  },
  /* Groß ansehen, mit ← → durch alle geladenen Bilder dieses Chats */
  big(url) {
    const all = CHAT.msgs.map(m => m.picture?.url).filter(Boolean), list = all.includes(url) ? all : [url];
    FS.open(list.map(url => ({ url })), list.indexOf(url));
  },
  /* Fehlt für diesen Bildstil etwas, geht vielleicht der andere */
  async other(path, d, pid, wid, back) {
    try { await post(path + '/style', { style: d.style === 'foto' ? 'anime' : 'foto' }); d = await api(path); } catch (e) { return toast(e.message, 'err'); }
    if (d.lack) { await post(path + '/style', { style: d.style === 'foto' ? 'anime' : 'foto' }).catch(() => {}); return toast(d.lack, 'err'); }
    this.face(pid, wid, back);
  },
  lack(text, other) {
    const el = modal(`<h2>Bilder im Chat</h2><p>${esc(text)}</p><p class="hint">Bilder entstehen nur auf diesem PC und bleiben in deinen Chats. Jedes wird geprüft, bevor du es siehst.</p><button class="btn primary" id="ph-load">Zum Update-Center</button>${other ? ' <button class="btn" id="ph-other">Anderen Bildstil versuchen</button>' : ''}`);
    if (other) $('#ph-other', el).onclick = other;
    $('#ph-load', el).onclick = () => { closeModal(); showTab('updates'); UPD.show('chat'); };
  },

  // -------------------------------------------- Fotos im Alltag
  /* Der Knopf schreibt nur eine gewöhnliche Nachricht: Ob ein Foto kommt, entscheidet die Figur */
  button(v) {
    const b = $('#ch-photo'); if (!b) return;
    b.classList.toggle('hidden', v.mode !== 'alltag' || !!v.meet);
    b.onclick = e => {
      const p = CHAT.view.photo; if (p?.lack) return this.lack(p.lack);
      if (p?.wait) return toast(p.wait.text);
      const top = e.currentTarget.getBoundingClientRect().top, say = t => ({ label: esc(t), act: () => this.say(t) }), group = GROUP.on(CHAT.view);
      CHAT.pop(e, group ? GROUP.there(CHAT.view).map(p => say(`${GROUP.first(p.name)}, schick mal ein Foto von dir`))
        : [say('Schick mir mal ein Foto von dir'), say('Schick mal ein Foto von da, wo du gerade bist'), say('Schick ein Foto von dem, was du gerade machst')]);
      const el = CtxMenu.el; el.style.top = `${top - 6 - el.offsetHeight}px`;  // darüber, damit nichts verdeckt ist
    };
  },
  /* Als eigene Nachricht, ohne Angefangenes im Eingabefeld zu verlieren */
  say(t) {
    const inp = $('#ch-in'), old = inp.value, reply = CHAT.reply;
    CHAT.reply = null; inp.value = t; CHAT.send();
    inp.value = old; CHAT.draft(old); CHAT.grow(); CHAT.setReply(reply); inp.focus();
  },
  option(v) {
    if (GROUP.on(v) || v.mode !== 'alltag' || v.photo?.lack) return '';
    return `<label class="srow"><span><b>Fotos</b><span class="hint">Schickt ab und zu von selbst ein Foto mit, höchstens eins am Tag und nur, wenn der PC frei ist.</span></span><input type="checkbox" class="tgl" id="ch-o-foto"${v.photo?.auto ? ' checked' : ''}></label>`;
  },
  bind(el) { const b = $('#ch-o-foto', el); if (b) b.onchange = e => CHAT.act('photo/auto', { on: e.target.checked }); },

  // -------------------------------------------- Bild zur Szene
  paint(m) {
    const p = CHAT.view.photo; if (p?.lack) return this.lack(p.lack);
    CHAT.act('scene', { id: m.id });
  },
  async unpaint(m) { if (await ask('Dieses Bild löschen? Der Beitrag bleibt.', { ok: 'Löschen', danger: true })) CHAT.act('scene/remove', { id: m.id }); },

  // -------------------------------------------- Profilbilder
  /* Einträge für das Menü ⋮: einer je Figur, bei mehr als zweien ein Fenster zum Auswählen */
  menu(v) {
    const all = v.people?.filter(p => !p.gone) || [v.person];
    if (all.length > 2) return [{ label: '🖼 Profilbilder …', act: () => this.cast(all, CHAT.key.split('.')[0]) }];
    return all.map(p => ({ label: all.length > 1 ? `🖼 Profilbild: ${esc(GROUP.first(p.name))} …` : '🖼 Profilbild …', act: () => this.face(p.id) }));
  },
  cast(all, wid) {
    const el = modal(`<h2>Profilbilder</h2><p class="hint">Wessen Bild möchtest du ansehen oder neu malen lassen?</p><div class="st-figs">${all.map(p => `<button class="st-fig" data-p="${p.id}">${CHAT.avatar(p.name, p.picture)}<span><b>${esc(p.name)}</b><small>${esc(p.about)}</small></span></button>`).join('')}</div>`);
    $$('[data-p]', el).forEach(b => b.onclick = () => this.face(+b.dataset.p, wid));
  },
  open: null, timer: null, back: null,
  /* Fenster „Profilbild“. Schließen bricht nichts ab: Die Vorschläge warten dann hier. back: [Beschriftung, Funktion], wohin es danach zurückgeht */
  async face(pid, wid = CHAT.key.split('.')[0], back = null) {
    const path = `/api/chat/faces/${wid}/${pid}`;
    let d; try { d = await api(path); } catch (e) { return toast(e.message, 'err'); }
    if (d.lack && !d.picture) return this.lack(d.lack, () => this.other(path, d, pid, wid, back));
    modal('<div id="ph-face"></div>');
    clearTimeout(this.timer); this.open = path; this.picked = null; this.back = back;
    this.faces(path, d);
  },
  faces(path, d) {
    const el = $('#ph-face'); if (!el || this.open !== path) return;
    const n = d.faces.length, pic = (f, i) => `<button class="ph-face ${f.id === this.picked ? 'active' : ''}" data-f="${f.id}" title="Vorschlag ${i + 1}"><img src="${esc(f.url)}" alt="Vorschlag ${i + 1}"></button>`;
    const back = this.back ? `<button class="btn" data-p="back">${esc(this.back[0])}</button>` : '', h = `<h2>Profilbild: ${esc(d.name)}</h2>`
      + (d.work ? `<div class="ph-now">${d.picture ? `<img src="${esc(d.picture)}" alt="">` : CHAT.avatar(d.name)}<div><div class="mk-wait"><span class="ch-dots"><i></i><i></i><i></i></span><span>${esc(d.work)}</span></div>
          <p class="hint">Das dauert etwas. Du kannst das Fenster schließen und weiterschreiben, die Vorschläge warten dann hier.</p></div></div><div class="mk-acts"><button class="btn" data-p="stop">Abbrechen</button>${back}</div>`
        : n ? `<p class="hint">Such dir eins aus. Es ist auch die Vorlage für alle späteren Bilder, damit ${esc(d.name)} immer gleich aussieht.${d.picture ? ' Das jetzige bleibt, bis du ein anderes nimmst.' : ''}</p>
          <div class="ph-faces">${d.faces.map(pic).join('')}</div>
          <div class="mk-acts"><button class="btn primary" data-p="take" ${this.picked ? '' : 'disabled'}>Dieses nehmen</button><button class="btn" data-p="more" ${d.lack ? 'disabled' : ''} title="Diese hier verschwinden, sobald die neuen da sind">↻ Andere vorschlagen</button>${back}</div>`
        : `<div class="ph-now">${d.picture ? `<img src="${esc(d.picture)}" alt="${esc(d.name)}">` : CHAT.avatar(d.name)}<div><p>${d.picture ? `So sieht ${esc(d.name)} aus. ${d.guest ? 'Das Bild kam mit einer eingelesenen Welt und ist keine Vorlage: Auf neuen Fotos sieht das Gesicht anders aus. Mit einem neuen Profilbild von hier passt beides wieder zusammen.' : 'Das Bild ist auch die Vorlage für alle späteren.'}` : `${esc(d.name)} hat noch kein Bild. Hier entstehen vier Vorschläge, passend zur Beschreibung der Figur. Eins davon suchst du aus.`}</p>
          <p class="hint">${esc(d.lack || 'Gemalt wird auf diesem PC, das dauert etwas. Antworten im Chat kommen erst danach.')}</p></div></div>
          <div class="mk-acts"><button class="btn ${d.picture ? '' : 'primary'}" data-p="more" ${d.lack ? 'disabled' : ''}>${d.picture ? '↻ Andere vorschlagen' : '🎨 Vier Vorschläge malen'}</button>${d.picture ? '<button class="btn" data-p="none">Wieder ohne Bild</button>' : ''}${back}</div>`)
      + (d.work ? '' : `<div class="ph-style"><b>Bildstil</b>${MAKER.styles(d.style)}</div>`) + (d.oops ? `<p class="err ph-oops">${esc(d.oops)}</p>` : '');
    if (el._html !== h) { el._html = h; el.innerHTML = h; }
    const go = async (f, picked = null) => {
      if (this.busy) return;
      this.busy = true;
      try { await f(); this.picked = picked; } catch (e) { toast(e.message, 'err'); } finally { this.busy = false; }
      this.look(path);
    };
    const on = (p, f) => { const b = $(`[data-p=${p}]`, el); if (b) b.onclick = f; };
    $$('.ph-face', el).forEach(b => {
      b.onclick = () => { this.picked = +b.dataset.f; $$('.ph-face', el).forEach(x => x.classList.toggle('active', x === b)); $('[data-p=take]', el).disabled = false; el._html = ''; };
      b.ondblclick = () => FS.open(d.faces.map(f => ({ url: f.url })), d.faces.findIndex(f => f.id === +b.dataset.f));
    });
    on('more', () => go(() => post(path, {})));
    $$('[data-stil]', el).forEach(b => b.onclick = () => b.dataset.stil !== d.style && go(async () => { await post(path + '/style', { style: b.dataset.stil }); toast('Gilt ab dem nächsten Bild. Mal am besten gleich neue Vorschläge, damit das Gesicht dazu passt.', 'ok'); }));
    on('stop', () => go(() => del(path)));
    on('back', () => this.back[1]());
    on('take', () => go(async () => { await post(path + '/choose', { id: this.picked }); toast(`${d.name} hat jetzt ein Bild.`, 'ok'); this.fresh(); if (this.back) this.back[1](); else closeModal(); }));
    on('none', () => go(async () => { await post(path + '/choose', { id: null }); this.fresh(); }));
    if (d.work) this.timer = setTimeout(() => this.look(path), 1000);
  },
  /* Neuer Stand. Ist das Fenster inzwischen zu, sagt ein Hinweis Bescheid, sobald die Vorschläge da sind */
  async look(path) {
    clearTimeout(this.timer);
    if (this.open !== path) return;
    let d; try { d = await api(path); } catch (e) { if (e.status !== 404) this.timer = setTimeout(() => this.look(path), 4000); return; }
    if (this.open !== path) return;
    if ($('#ph-face')) return this.faces(path, d);
    if (d.work) { this.timer = setTimeout(() => this.look(path), 3000); return; }
    this.open = null;
    if (d.faces.length) toast(`Die Vorschläge für ${d.name} sind da (${this.back ? 'beim Bearbeiten der Figur ✎' : '⋮ → Profilbild'}).`, 'ok'); else if (d.oops) toast(d.oops, 'err');
  },
  /* Liste, Kopf und Verlauf mit dem neuen Bild */
  fresh() { if (CHAT.view) CHAT.view.tag = ''; CHAT.poll(true); CHAT.list().then(() => { if (CHAT.data) CHAT.drawList(); }); },
};
