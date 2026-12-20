/* Übersetzer Deutsch ↔ Englisch: von überall per Tastenkürzel (Standard F2, in den Einstellungen änderbar).
   Der Hintergrund wird unscharf, in der Mitte zwei Felder – in welches man tippt, das wird ins andere übersetzt.
   Läuft offline über dieselben Übersetzungsmodelle wie „Deutsch → Tags“. */
const TRANSL = {
  DEFAULT: { code: 'F2', ctrl: false, alt: false, shift: false, meta: false },
  key() {
    try { return { ...this.DEFAULT, ...JSON.parse(localStorage.getItem('wai-tr-key') || 'null') }; } catch { return { ...this.DEFAULT }; }
  },
  /* Anzeige wie „Strg + Umschalt + Y“ */
  label(k = this.key()) {
    const name = k.name || k.code.replace(/^Key/, '').replace(/^Digit/, '').replace(/^Space$/, 'Leertaste');
    return [k.ctrl && 'Strg', k.alt && 'Alt', k.shift && 'Umschalt', k.meta && '⌘', name].filter(Boolean).join(' + ');
  },
  matches(e, k = this.key()) {
    return e.code === k.code && e.ctrlKey === !!k.ctrl && e.altKey === !!k.alt && e.shiftKey === !!k.shift && e.metaKey === !!k.meta;
  },
  el: null, seq: 0, timer: null,
  build() {
    const o = document.createElement('div');
    o.className = 'tr-ov'; o.hidden = true;
    o.innerHTML = `<div class="tr-box" role="dialog" aria-label="Übersetzer">
      <div class="tr-head"><b>🌐 Übersetzer</b><span class="hint">Tippe in ein Feld – das andere wird übersetzt · <span class="tr-k"></span> oder Esc schließt</span>
        <button class="tr-x" title="Schließen (Esc)">✕</button></div>
      <div class="tr-cols">
        <div class="tr-col"><div class="tr-lab">🇩🇪 Deutsch <button class="btn small" data-copy="de">⧉ Kopieren</button></div>
          <textarea id="tr-de" data-noac spellcheck="true" lang="de" placeholder="Hier auf Deutsch schreiben …"></textarea></div>
        <div class="tr-col"><div class="tr-lab">🇬🇧 Englisch <button class="btn small" data-copy="en">⧉ Kopieren</button></div>
          <textarea id="tr-en" data-noac spellcheck="true" lang="en" placeholder="… oder hier auf Englisch"></textarea></div>
      </div>
      <div class="tr-foot"><span class="tr-st"></span><button class="btn small" id="tr-clear">Leeren</button></div>
    </div>`;
    document.body.append(o);
    o.addEventListener('mousedown', e => { if (e.target === o) this.close(); });
    $('.tr-x', o).onclick = () => this.close();
    $('#tr-clear', o).onclick = () => { $('#tr-de').value = $('#tr-en').value = ''; this.status(''); $('#tr-de').focus(); };
    $$('[data-copy]', o).forEach(b => b.onclick = async () => {
      const t = $('#tr-' + b.dataset.copy).value;
      if (!t.trim()) return;
      try { await navigator.clipboard.writeText(t); } catch { const ta = $('#tr-' + b.dataset.copy); ta.select(); document.execCommand('copy'); }
      toast('Kopiert', 'ok');
    });
    ['de', 'en'].forEach(s => $('#tr-' + s).addEventListener('input', () => {
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.run(s), 450);
    }));
    return this.el = o;
  },
  async run(src) {
    const dst = src === 'de' ? 'en' : 'de', text = $('#tr-' + src).value;
    const n = ++this.seq;
    if (!text.trim()) { $('#tr-' + dst).value = ''; return this.status(''); }
    const slow = setTimeout(() => n === this.seq && this.status('Lade Übersetzungsmodell … (nur beim ersten Mal, ein paar Sekunden)'), 1200);
    this.status('Übersetze …');
    try {
      const r = await post('/api/translate/text', { text, dir: `${src}-${dst}` });
      if (n !== this.seq) return;  // inzwischen weitergetippt
      $('#tr-' + dst).value = r.text;
      this.status(src === 'de' ? 'Deutsch → Englisch' : 'Englisch → Deutsch');
    } catch (e) { if (n === this.seq) this.status('Fehler: ' + e.message, true); }
    finally { clearTimeout(slow); }
  },
  status(t, err = false) { const s = $('.tr-st', this.el); if (s) { s.textContent = t; s.classList.toggle('err', err); } },
  isOpen() { return !!this.el && !this.el.hidden; },
  open() {
    const o = this.el || this.build();
    this._prev = document.activeElement;
    $('.tr-k', o).textContent = this.label();
    o.hidden = false;
    requestAnimationFrame(() => o.classList.add('show'));
    const f = $('#tr-en').value && !$('#tr-de').value ? $('#tr-en') : $('#tr-de');
    f.focus(); f.select();
  },
  close() {
    if (!this.isOpen()) return;
    this.el.classList.remove('show'); this.el.hidden = true;
    if (this._prev?.isConnected) this._prev.focus?.();
  },
  toggle() { this.isOpen() ? this.close() : this.open(); },
  /* Einstellungen: neues Kürzel aufnehmen */
  record(btn) {
    btn.textContent = 'Drücke die neue Tastenkombination … (Esc = abbrechen)';
    btn.classList.add('rec');
    this._rec = e => {
      e.preventDefault(); e.stopPropagation();
      if (['Control', 'Shift', 'Alt', 'Meta', 'AltGraph'].includes(e.key)) return;  // auf die eigentliche Taste warten
      window.removeEventListener('keydown', this._rec, true); this._rec = null;
      btn.classList.remove('rec');
      if (e.code === 'Escape') return this.setBtn(btn);
      const k = { code: e.code, ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey, meta: e.metaKey,
        name: /^(Key|Digit|F\d)/.test(e.code) ? null : (e.key.length === 1 ? e.key.toUpperCase() : e.key === ' ' ? 'Leertaste' : e.code) };
      const fkey = /^F\d{1,2}$/.test(e.code);
      // ohne Strg/Alt/⌘ würde eine normale Taste beim Tippen den Übersetzer öffnen
      if (!fkey && !k.ctrl && !k.alt && !k.meta) { toast('Bitte mit Strg oder Alt kombinieren (oder eine F-Taste wählen) – sonst stört es beim Tippen.', 'err'); return this.setBtn(btn); }
      if (['F5'].includes(e.code) && !k.ctrl && !k.alt) { toast('F5 lädt die Seite neu – bitte eine andere Taste wählen.', 'err'); return this.setBtn(btn); }
      if (k.ctrl && !k.alt && !k.shift && ['KeyC', 'KeyV', 'KeyX', 'KeyA', 'KeyZ', 'KeyY', 'KeyS', 'KeyR', 'Enter'].includes(e.code)) {
        toast(`${this.label(k)} ist schon belegt (Kopieren, Einfügen, Rückgängig …) – bitte eine andere wählen.`, 'err'); return this.setBtn(btn);
      }
      localStorage.setItem('wai-tr-key', JSON.stringify(k));
      this.setBtn(btn);
      toast(`Übersetzer jetzt mit ${this.label(k)}`, 'ok');
    };
    window.addEventListener('keydown', this._rec, true);
  },
  setBtn(btn) { btn.textContent = this.label(); btn.classList.remove('rec'); },
  initSettings() {
    const b = $('#set-trkey'); if (!b) return;
    this.setBtn(b);
    b.onclick = () => { if (!this._rec) this.record(b); };
    $('#set-trkey-reset').onclick = () => { localStorage.removeItem('wai-tr-key'); this.setBtn(b); toast(`Übersetzer wieder mit ${this.label()}`, 'ok'); };
    $('#set-tropen').onclick = () => this.open();
  },
  init() {
    window.addEventListener('keydown', e => {
      if (this._rec) return;
      if (this.matches(e)) { e.preventDefault(); e.stopPropagation(); return this.toggle(); }
      if (e.key === 'Escape' && this.isOpen()) { e.preventDefault(); e.stopPropagation(); this.close(); }
    }, true);
    this.initSettings();
  },
};
TRANSL.init();
