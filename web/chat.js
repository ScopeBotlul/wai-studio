/* Chat mit Figuren. Hier: Bereich „Chat“ im Update-Center (Laufzeit und Sprachmodelle). */
const gb = n => (n / 1e9).toFixed(n < 995e6 ? 2 : 1).replace('.', ',') + ' GB';

const CHATUPD = {
  timer: null,
  ACTIVE: ['startet', 'lädt', 'prüft', 'entpackt'],
  async render() {
    const el = $('#upd-chat-list'); if (!el) return;
    let s; try { s = await api('/api/chat/packages'); } catch (e) { el.innerHTML = `<span class="hint">${esc(e.message)}</span>`; return; }
    clearTimeout(this.timer);
    UPD.chat = s; UPD.nav();
    if (s.blocked) { el.innerHTML = `<div class="hint">${esc(s.blocked)}</div>`; return; }
    const need = s.packages.filter(p => p.need && !p.installed), running = s.packages.some(p => this.ACTIVE.includes(p.download.status));
    const sum = need.reduce((n, p) => n + p.missing, 0);
    el.innerHTML = (need.length > 1 && !running ? `<div class="vm"><div><b>Chat einrichten</b><div class="hint">Lädt alles, was der Chat braucht. Frei auf dem Laufwerk: ${gb(s.free)}.</div></div>
        <div class="vm-act"><button class="btn primary small" data-all>⬇ Alles laden (${gb(sum)})</button></div></div>` : '')
      + s.packages.map(p => `<div class="vm"><div><b>${esc(p.name)}</b>${p.need ? '' : ' <span class="chip">freiwillig</span>'}
          <div class="hint">${esc(p.desc)}${p.license ? ` Lizenz: ${esc(p.license)} (${esc(p.by)}).` : ''}</div></div><div class="vm-act">${this.act(p)}</div></div>`).join('')
      + (s.zips ? `<div class="vm"><div><b>Entpackte Archive</b><div class="hint">Die Laufzeit ist eingerichtet, die beiden ZIP-Dateien werden nicht mehr gebraucht.</div></div>
          <div class="vm-act"><button class="btn small" data-zips>Löschen (${gb(s.zips)})</button></div></div>` : '')
      + '<div class="hint" style="margin-top:6px">Gespeichert in <code>models/llm</code>. Alles läuft nur auf diesem PC, kein Text verlässt ihn.</div>';
    const go = async f => { try { await f(); } catch (e) { toast(e.message, 'err'); } this.render(); };
    const by = id => s.packages.find(p => p.id === id);
    $$('[data-dl]', el).forEach(b => b.onclick = async () => {
      const p = by(b.dataset.dl);
      if (await ask(`${p.name} herunterladen? Das sind ${gb(p.missing)}.`, { ok: 'Herunterladen' })) go(() => post(`/api/chat/packages/${p.id}/download`, {}));
    });
    const all = $('[data-all]', el);
    if (all) all.onclick = async () => {
      if (await ask(`Alles für den Chat herunterladen? Das sind ${gb(sum)}.`, { ok: 'Herunterladen' })) go(async () => { for (const p of need) await post(`/api/chat/packages/${p.id}/download`, {}); });
    };
    $$('[data-cancel]', el).forEach(b => b.onclick = () => { b.disabled = true; go(() => post(`/api/chat/packages/${b.dataset.cancel}/cancel`, {})); });
    $$('[data-del]', el).forEach(b => b.onclick = async () => {
      const p = by(b.dataset.del);
      if (await ask(`${p.name} löschen? ${gb(p.size)} werden frei.${p.need ? ' Ohne geht der Chat nicht.' : ''}`, { ok: 'Löschen', danger: true })) go(() => del('/api/chat/packages/' + p.id));
    });
    const z = $('[data-zips]', el); if (z) z.onclick = () => go(() => del('/api/chat/packages/zips'));
    if (running) this.timer = setTimeout(() => { if (el.offsetParent) this.render(); }, 1000);
  },
  act(p) {
    const d = p.download, st = d.status;
    if (p.installed) return `<span class="chip ok">✓ Installiert</span><button class="btn small danger" data-del="${p.id}">Löschen</button>`;
    if (this.ACTIVE.includes(st)) {
      const pct = d.total ? Math.min(100, 100 * d.done / d.total) : 0;
      const txt = st === 'lädt' ? `${gb(d.done)} von ${gb(d.total)} · ${(d.speed / 1e6).toFixed(0)} MB/s` : { startet: 'startet …', prüft: 'Prüfsumme wird verglichen …', entpackt: 'wird entpackt …' }[st];
      return `<div class="vm-prog"><div class="progress"><div style="width:${pct}%"></div></div><span class="hint">${txt}</span><button class="btn small" data-cancel="${p.id}">Abbrechen</button></div>`;
    }
    const part = p.missing < p.size;
    return `<button class="btn ${p.need ? 'primary ' : ''}small" data-dl="${p.id}">⬇ ${part ? 'Fortsetzen (noch ' : 'Herunterladen ('}${gb(p.missing)})</button>
      ${st === 'fehler' ? `<div class="hint err">Fehler: ${esc(d.error || '')}</div>` : ''}`;
  },
  /* Kachel in der Übersicht des Update-Centers */
  tile(s) {
    if (!s) return ['', '–'];
    if (s.blocked) return ['', 'Auf diesem PC nicht möglich'];
    if (s.packages.some(p => this.ACTIVE.includes(p.download.status))) return ['busy', 'Wird geladen'];
    return s.ready ? ['ok', '✓ Eingerichtet'] : ['', 'Nicht eingerichtet'];
  },
};
