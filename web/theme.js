/* Farbschema (Einstellungen → Farbschema). Wird im <head> geladen und sofort angewendet – kein Aufblitzen der
   Standardfarben. Gespeichert in localStorage (sofort beim Start) und config.json (gleich in jedem Browser).
   Die Handy-App lädt dieselbe Datei; save() und sync() ersetzt sie in web/mobile/app.js durch eigene. */
const THEME = {
  PRESETS: {
    violett: { name: 'Violett', accent: '#7c6cff', accent2: '#ff6cab', hue: 225 },
    ozean: { name: 'Ozean', accent: '#3b9eff', accent2: '#2ee6d6', hue: 210 },
    smaragd: { name: 'Smaragd', accent: '#22c07a', accent2: '#3fd0c9', hue: 165 },
    sonne: { name: 'Sonnenuntergang', accent: '#ff7a3d', accent2: '#ffc34d', hue: 20 },
    rose: { name: 'Rosé', accent: '#ff5c93', accent2: '#c86bff', hue: 330 },
    rot: { name: 'Feuer', accent: '#ff4d5e', accent2: '#ff9f43', hue: 355 },
    graphit: { name: 'Graphit', accent: '#8f9bb3', accent2: '#c9d1e0', hue: 220 },
  },
  BASES: { dark: 'Dunkel', oled: 'Schwarz (OLED)', light: 'Hell' },
  DEFAULT: { preset: 'violett', base: 'dark', accent: null, accent2: null },

  get() {
    try { return { ...this.DEFAULT, ...JSON.parse(localStorage.getItem('wai-theme') || '{}') }; }
    catch { return { ...this.DEFAULT }; }
  },

  /* Grundfarben aus Grundton + Farbton der Vorlage (leicht eingefärbte Flächen) */
  vars(t) {
    const p = this.PRESETS[t.preset] || this.PRESETS.violett, h = p.hue;
    const hsl = (s, l) => `hsl(${h} ${s}% ${l}%)`;
    const base = {
      dark: { bg: hsl(20, 7.5), panel: hsl(18, 11.5), panel2: hsl(18, 15.5), line: hsl(16, 21), text: '#e6e8ef', muted: hsl(12, 61) },
      oled: { bg: '#000', panel: hsl(12, 5.5), panel2: hsl(12, 9.5), line: hsl(10, 16), text: '#e6e8ef', muted: hsl(8, 58) },
      light: { bg: hsl(22, 95.5), panel: '#fff', panel2: hsl(20, 92.5), line: hsl(16, 84), text: hsl(22, 13), muted: hsl(10, 40) },
    }[t.base] || {};
    return { ...base, accent: t.accent || p.accent, accent2: t.accent2 || p.accent2 };
  },

  apply(t = this.get()) {
    const r = document.documentElement;
    const v = this.vars(t);
    Object.entries(v).forEach(([k, c]) => r.style.setProperty('--' + k, c));
    // Schrift auf Akzentflächen: dunkel bei hellen Farben (Gelb, Cyan …), sonst weiß
    r.style.setProperty('--on-accent', this.onColor(v.accent));
    r.style.setProperty('--on-accent2', this.onColor(v.accent2));
    r.style.setProperty('--accent-mix', this.mix(v.accent, v.accent2, .72));  // Ende des Verlaufs auf Hauptknöpfen
    r.style.setProperty('--accent-soft', this.hex(v.accent) + '40');
    document.querySelector('meta[name=theme-color]')?.setAttribute('content', v.bg);  // Leiste des Handys
    r.dataset.base = t.base;
    r.style.colorScheme = t.base === 'light' ? 'light' : 'dark';  // Bildlaufleisten, Formularfelder
  },

  set(changes, redraw = true) {
    const t = { ...this.get(), ...changes };
    localStorage.setItem('wai-theme', JSON.stringify(t));
    this.apply(t);
    this.save(t);
    if (redraw) this.render();
  },
  save(t) {
    clearTimeout(this._s);  // gesammelt speichern (Farbwähler feuert beim Ziehen ständig)
    this._s = setTimeout(() => fetch('/api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ theme: t }) }).catch(() => {}), 400);
  },

  /* Einstellungen → Karte „Farbschema“ */
  render() {
    const el = document.getElementById('set-theme'); if (!el) return;
    const t = this.get(), v = this.vars(t);
    const swatch = (id, p) => `<button class="th-sw ${t.preset === id ? 'on' : ''}" data-preset="${id}" title="${p.name}">
        <span style="background:linear-gradient(135deg, ${p.accent}, ${p.accent2})"></span>${p.name}</button>`;
    el.innerHTML = `
      <div class="th-label">Vorlage</div>
      <div class="th-grid">${Object.entries(this.PRESETS).map(([id, p]) => swatch(id, p)).join('')}</div>
      <div class="th-label">Grundton</div>
      <div class="seg th-base">${Object.entries(this.BASES).map(([id, n]) => `<button data-base="${id}" class="${t.base === id ? 'active' : ''}">${n}</button>`).join('')}</div>
      <div class="th-label">Eigene Akzentfarben <span class="hint">(überschreiben die Vorlage)</span></div>
      <div class="row th-custom">
        <label class="th-pick"><input type="color" data-c="accent" value="${this.hex(v.accent)}"> Hauptfarbe</label>
        <label class="th-pick"><input type="color" data-c="accent2" value="${this.hex(v.accent2)}"> Zweitfarbe</label>
        <button class="btn small ghost" data-reset="colors"${t.accent || t.accent2 ? '' : ' style="display:none"'}>Farben der Vorlage</button>
        <button class="btn small ghost" data-reset="all">Standard</button>
      </div>
      <div class="th-preview"><span class="th-brand">WAI <span>Studio</span></span>
        <button class="btn primary small" tabindex="-1">Generieren</button><span class="chip act">LoRA</span><span class="chip new">Neu</span></div>`;
    el.querySelectorAll('[data-preset]').forEach(b => b.onclick = () => this.set({ preset: b.dataset.preset, accent: null, accent2: null }));
    el.querySelectorAll('[data-base]').forEach(b => b.onclick = () => this.set({ base: b.dataset.base }));
    el.querySelectorAll('[data-c]').forEach(i => {
      i.oninput = () => { const t2 = { ...this.get(), [i.dataset.c]: i.value }; this.apply(t2); };  // live beim Ziehen
      i.onchange = () => {  // nicht neu zeichnen: am iPhone kommt das bei jeder Bewegung, und der offene Farbwähler ginge zu
        this.set({ [i.dataset.c]: i.value }, false);
        el.querySelector('[data-reset=colors]').style.display = '';
      };
    });
    el.querySelectorAll('[data-reset]').forEach(b => b.onclick = () =>
      this.set(b.dataset.reset === 'all' ? { ...this.DEFAULT } : { accent: null, accent2: null }));
  },
  onColor(hex) {
    const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || ''); if (!m) return '#fff';
    const lin = x => { x = parseInt(x, 16) / 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; };
    const L = .2126 * lin(m[1]) + .7152 * lin(m[2]) + .0722 * lin(m[3]);
    return L > .4 ? '#14161d' : '#fff';  // Kontrast: ab mittelhellen Farben dunkle Schrift
  },
  hex(c) { return /^#[0-9a-f]{6}$/i.test(c) ? c : '#7c6cff'; },
  /* Mischfarbe aus a und b (Anteil w von a) – color-mix() kennen ältere iPhones nicht */
  mix(a, b, w) {
    const n = c => [1, 3, 5].map(i => parseInt(this.hex(c).slice(i, i + 2), 16)), y = n(b);
    return '#' + n(a).map((x, i) => Math.round(x * w + y[i] * (1 - w)).toString(16).padStart(2, '0')).join('');
  },

  /* Anderer Browser / gelöschter Speicher: Schema aus config.json übernehmen */
  async sync() {
    if (localStorage.getItem('wai-theme')) return this.render();
    try {
      const c = await (await fetch('/api/config')).json();
      if (c.theme) { localStorage.setItem('wai-theme', JSON.stringify(c.theme)); this.apply(); }
    } catch {}
    this.render();
  },
};
THEME.apply();
document.addEventListener('DOMContentLoaded', () => THEME.sync());
