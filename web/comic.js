/* WAI Studio – Comic Studio */
'use strict';

const Comic = (() => {
  const W = 1654, H = 2339;          // A4 hoch @ 200 dpi
  const M = 50, G = 26;               // Seitenrand, Panel-Abstand
  const LAYOUTS = {
    splash: { name: 'Splash', r: [[0, 0, 1, 1]] },
    two_h: { name: '2 Reihen', r: [[0, 0, 1, .5], [0, .5, 1, .5]] },
    two_v: { name: '2 Spalten', r: [[0, 0, .5, 1], [.5, 0, .5, 1]] },
    three: { name: '3 Reihen', r: [[0, 0, 1, 1 / 3], [0, 1 / 3, 1, 1 / 3], [0, 2 / 3, 1, 1 / 3]] },
    steps: { name: '1 + 2', r: [[0, 0, 1, .45], [0, .45, .5, .55], [.5, .45, .5, .55]] },
    grid4: { name: '2×2', r: [[0, 0, .5, .5], [.5, 0, .5, .5], [0, .5, .5, .5], [.5, .5, .5, .5]] },
    action4: { name: 'Action', r: [[0, 0, .62, .4], [.62, 0, .38, .4], [0, .4, 1, .28], [0, .68, 1, .32]] },
    manga5: { name: 'Manga 5', r: [[0, 0, 1, .3], [0, .3, .58, .35], [.58, .3, .42, .35], [0, .65, .4, .35], [.4, .65, .6, .35]] },
    grid6: { name: '2×3', r: [[0, 0, .5, 1 / 3], [.5, 0, .5, 1 / 3], [0, 1 / 3, .5, 1 / 3], [.5, 1 / 3, .5, 1 / 3], [0, 2 / 3, .5, 1 / 3], [.5, 2 / 3, .5, 1 / 3]] },
  };
  const FONTS = { comic: '"Comic Sans MS", "Comic Neue", "Segoe Print", sans-serif', sans: '"Segoe UI", Arial, sans-serif', serif: 'Georgia, serif', impact: 'Impact, "Arial Black", sans-serif' };
  const MONO = 'monochrome, greyscale, manga, screentone, lineart';
  const CHAR_KEYS = ['charakter', 'aussehen', 'kleidung'];
  const PANEL_KEYS = ['ausdruck', 'pose', 'kamera', 'ort', 'licht', 'sonstiges'];
  const charFieldsOf = s => s.charFields || PromptUI.sort(s.character || '', { keys: CHAR_KEYS, fallback: 'charakter' });
  const panelFieldsOf = p => p.fields || PromptUI.sort(p.prompt || '', { keys: PANEL_KEYS, fallback: 'sonstiges' });

  let syncSettings = null;
  let P, pageIdx = 0, sel = { type: 'panel', i: 0 }, canvas, ctx, drag = null, thumbTimer = null;
  const imgCache = new Map();

  const newPanel = () => ({ prompt: '', seed: -1, lastSeed: null, url: null, ox: 0, oy: 0, zoom: 1 });
  const newPage = (layout = 'manga5') => ({ layout, panels: LAYOUTS[layout].r.map(newPanel), bubbles: [] });
  const newProject = () => ({
    version: 1,
    settings: { character: '', style: '', negative: OPTIONS.default_negative || '', quality: true, mono: false,
      sampler: 'Euler a', steps: 28, cfg: 6, seed: -1, lockSeed: false, ipVariant: 'plus-face', ipScale: 0.35 },
    loras: [], ip: [], pages: [newPage()],
  });
  const page = () => P.pages[pageIdx];

  function rects(layout) {
    const iw = W - 2 * M, ih = H - 2 * M;
    return LAYOUTS[layout].r.map(([x, y, w, h]) => ({ x: M + x * iw + G / 2, y: M + y * ih + G / 2, w: w * iw - G, h: h * ih - G }));
  }
  function getImg(url) {
    if (!url) return null;
    let im = imgCache.get(url);
    if (!im) {
      im = new Image();
      im.onload = () => { render(); };
      im.src = url;
      imgCache.set(url, im);
    }
    return im.complete && im.naturalWidth ? im : null;
  }
  function sizeFor(aspect) {
    aspect = Math.min(3, Math.max(1 / 3, aspect));
    let w = Math.sqrt(1024 * 1024 * aspect), h = w / aspect;
    const k = Math.min(1, 1536 / Math.max(w, h)); w *= k; h *= k;
    const snap = v => Math.max(512, Math.round(v / 64) * 64);
    return [snap(w), snap(h)];
  }

  // ------------------------------------------------------------ Zeichnen
  function drawPage(c, pg, { selection = false } = {}) {
    c.fillStyle = '#fff'; c.fillRect(0, 0, W, H);
    rects(pg.layout).forEach((r, i) => {
      const p = pg.panels[i];
      c.save();
      c.beginPath(); c.rect(r.x, r.y, r.w, r.h); c.clip();
      const im = getImg(p.url);
      const pv = p._preview && getImg(p._preview);
      const src = p._busy && pv ? pv : im;
      if (src) {
        const s = Math.max(r.w / src.naturalWidth, r.h / src.naturalHeight) * (p._busy ? 1 : p.zoom);
        const dw = src.naturalWidth * s, dh = src.naturalHeight * s;
        c.drawImage(src, r.x + (r.w - dw) / 2 + (p._busy ? 0 : p.ox * r.w), r.y + (r.h - dh) / 2 + (p._busy ? 0 : p.oy * r.h), dw, dh);
      } else if (selection) {
        c.fillStyle = '#eef0f5'; c.fillRect(r.x, r.y, r.w, r.h);
        c.fillStyle = '#9aa0b4'; c.font = '600 42px "Segoe UI"'; c.textAlign = 'center'; c.textBaseline = 'middle';
        c.fillText(`Panel ${i + 1}`, r.x + r.w / 2, r.y + r.h / 2 - 20);
        c.font = '28px "Segoe UI"';
        c.fillText(p.prompt ? p.prompt.slice(0, 40) + (p.prompt.length > 40 ? '…' : '') : 'Prompt rechts eingeben', r.x + r.w / 2, r.y + r.h / 2 + 30);
      }
      if (p._busy && selection) {
        c.fillStyle = '#0008'; c.fillRect(r.x, r.y + r.h - 50, r.w, 50);
        c.fillStyle = '#7c6cff'; c.fillRect(r.x, r.y + r.h - 50, r.w * (p._progress || 0), 50);
        c.fillStyle = '#fff'; c.font = '600 28px "Segoe UI"'; c.textAlign = 'center'; c.textBaseline = 'middle';
        c.fillText(p._msg || 'Generiere …', r.x + r.w / 2, r.y + r.h - 25);
      }
      c.restore();
      c.lineWidth = 7; c.strokeStyle = '#111'; c.strokeRect(r.x, r.y, r.w, r.h);
      if (selection && sel.type === 'panel' && sel.i === i) {
        c.lineWidth = 8; c.strokeStyle = '#7c6cff'; c.setLineDash([24, 14]);
        c.strokeRect(r.x - 6, r.y - 6, r.w + 12, r.h + 12); c.setLineDash([]);
      }
    });
    pg.bubbles.forEach((b, i) => drawBubble(c, b, selection && sel.type === 'bubble' && sel.i === i));
  }

  function tailTriangle(cx, cy, tx, ty, bw) {
    const dx = tx - cx, dy = ty - cy, len = Math.hypot(dx, dy) || 1;
    const nx = -dy / len, ny = dx / len;
    return [[cx + nx * bw / 2, cy + ny * bw / 2], [tx, ty], [cx - nx * bw / 2, cy - ny * bw / 2]];
  }
  function polyPath(c, pts) { c.beginPath(); c.moveTo(...pts[0]); pts.slice(1).forEach(p => c.lineTo(...p)); c.closePath(); }

  function wrapText(c, text, maxW) {
    const lines = [];
    String(text || '').split('\n').forEach(par => {
      let line = '';
      par.split(' ').forEach(w => {
        const t = line ? line + ' ' + w : w;
        if (c.measureText(t).width > maxW && line) { lines.push(line); line = w; } else line = t;
      });
      lines.push(line);
    });
    return lines;
  }

  function drawBubble(c, b, selected) {
    const cx = b.x + b.w / 2, cy = b.y + b.h / 2, rx = b.w / 2, ry = b.h / 2;
    c.save();
    c.lineWidth = 5; c.strokeStyle = '#111'; c.fillStyle = '#fff'; c.lineJoin = 'round';
    const hasTail = ['speech', 'shout'].includes(b.type) && b.tail;
    if (b.type === 'speech' || b.type === 'shout') {
      const shape = () => {
        c.beginPath();
        if (b.type === 'speech') c.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
        else {
          const n = 22;
          for (let k = 0; k <= n * 2; k++) {
            const a = (k / (n * 2)) * Math.PI * 2, f = k % 2 ? 0.8 : 1.08;
            const px = cx + Math.cos(a) * rx * f, py = cy + Math.sin(a) * ry * f;
            k ? c.lineTo(px, py) : c.moveTo(px, py);
          }
          c.closePath();
        }
      };
      const bw = Math.min(b.w, b.h) * 0.28;
      if (hasTail) { polyPath(c, tailTriangle(cx, cy, b.tail.x, b.tail.y, bw)); c.fill(); c.stroke(); }
      shape(); c.fill(); c.stroke();
      if (hasTail) {
        const t = tailTriangle(cx, cy, b.tail.x, b.tail.y, bw * 0.86);
        const dx = b.tail.x - cx, dy = b.tail.y - cy, len = Math.hypot(dx, dy) || 1;
        t[1] = [b.tail.x - dx / len * 9, b.tail.y - dy / len * 9];
        polyPath(c, t); c.fill();
      }
    } else if (b.type === 'thought') {
      const n = 14;
      for (let k = 0; k < n; k++) {
        const a = (k / n) * Math.PI * 2;
        c.beginPath(); c.arc(cx + Math.cos(a) * rx * 0.82, cy + Math.sin(a) * ry * 0.82, Math.min(rx, ry) * 0.38, 0, Math.PI * 2);
        c.fill(); c.stroke();
      }
      c.beginPath(); c.ellipse(cx, cy, rx * 0.86, ry * 0.86, 0, 0, Math.PI * 2); c.fill();
      if (b.tail) {
        [0.55, 0.78, 0.95].forEach((t, k) => {
          const px = cx + (b.tail.x - cx) * (0.5 + t * 0.5), py = cy + (b.tail.y - cy) * (0.5 + t * 0.5);
          c.beginPath(); c.arc(px, py, [22, 15, 9][k], 0, Math.PI * 2); c.fill(); c.stroke();
        });
      }
    } else if (b.type === 'caption') {
      c.fillStyle = '#fff8dc'; c.fillRect(b.x, b.y, b.w, b.h); c.strokeRect(b.x, b.y, b.w, b.h);
    }
    // Text
    const fs = b.font || 38;
    const fam = FONTS[b.family || 'comic'];
    c.font = `${b.type === 'sfx' ? 'italic 900' : b.type === 'shout' ? '800' : '600'} ${fs}px ${fam}`;
    c.textAlign = 'center'; c.textBaseline = 'middle';
    const maxW = b.type === 'caption' || b.type === 'sfx' ? b.w * 0.9 : b.w * 0.7;
    const lines = wrapText(c, b.text, maxW);
    const lh = fs * 1.18;
    lines.forEach((ln, k) => {
      const y = cy + (k - (lines.length - 1) / 2) * lh;
      if (b.type === 'sfx') {
        c.lineWidth = fs * 0.22; c.strokeStyle = '#fff'; c.strokeText(ln, cx, y);
        c.fillStyle = b.color || '#e0262b'; c.fillText(ln, cx, y);
        c.lineWidth = 3; c.strokeStyle = '#111'; c.strokeText(ln, cx, y);
      } else { c.fillStyle = '#111'; c.fillText(ln, cx, y); }
    });
    if (selected) {
      c.setLineDash([12, 8]); c.lineWidth = 3; c.strokeStyle = '#7c6cff'; c.strokeRect(b.x, b.y, b.w, b.h); c.setLineDash([]);
      c.fillStyle = '#7c6cff'; c.fillRect(b.x + b.w - 16, b.y + b.h - 16, 32, 32);
      if (b.tail && b.type !== 'caption' && b.type !== 'sfx') {
        c.beginPath(); c.arc(b.tail.x, b.tail.y, 16, 0, Math.PI * 2); c.fillStyle = '#ffd400'; c.fill(); c.stroke();
      }
    }
    c.restore();
  }

  function render() {
    if (!canvas) return;
    drawPage(ctx, page(), { selection: true });
    clearTimeout(thumbTimer);
    thumbTimer = setTimeout(renderPages, 400);
  }

  // ------------------------------------------------------------ Linke Spalte
  function renderPages() {
    const el = $('#cm-pages');
    el.innerHTML = P.pages.map((_, i) => `<div class="page-item ${i === pageIdx ? 'active' : ''}" data-i="${i}">
      <canvas width="${W / 20}" height="${H / 20}"></canvas> Seite ${i + 1}
      ${P.pages.length > 1 ? `<button data-del="${i}" title="Seite löschen">✕</button>` : ''}</div>`).join('');
    $$('.page-item', el).forEach(it => {
      const i = +it.dataset.i, c = $('canvas', it).getContext('2d');
      c.scale(1 / 20, 1 / 20); drawPage(c, P.pages[i]);
      it.onclick = async e => {
        if (e.target.dataset.del) {
          if (!await ask('Seite löschen?', { ok: 'Löschen', danger: true })) return;
          P.pages.splice(i, 1); pageIdx = Math.min(pageIdx, P.pages.length - 1);
        } else pageIdx = i;
        sel = { type: 'panel', i: 0 }; refreshAll();
      };
    });
  }
  function renderLayouts() {
    const el = $('#cm-layouts');
    el.innerHTML = Object.entries(LAYOUTS).map(([k, l]) => `<button data-l="${k}" class="${page().layout === k ? 'active' : ''}"><canvas width="70" height="99"></canvas>${l.name}</button>`).join('');
    $$('button', el).forEach(b => {
      const c = $('canvas', b).getContext('2d');
      c.fillStyle = '#fff'; c.fillRect(0, 0, 70, 99); c.scale(70 / W, 99 / H);
      c.fillStyle = '#c9cede'; c.strokeStyle = '#333'; c.lineWidth = 30;
      rects(b.dataset.l).forEach(r => { c.fillRect(r.x, r.y, r.w, r.h); c.strokeRect(r.x, r.y, r.w, r.h); });
      b.onclick = () => setLayout(b.dataset.l);
    });
  }
  async function setLayout(l) {
    const pg = page(), n = LAYOUTS[l].r.length;
    if (pg.panels.slice(n).some(p => p.url || p.prompt) && !await ask('Das neue Layout hat weniger Panels – überzählige Panels gehen verloren. Fortfahren?', { ok: 'Fortfahren', danger: true })) return;
    pg.layout = l;
    while (pg.panels.length < n) pg.panels.push(newPanel());
    pg.panels.length = n;
    sel = { type: 'panel', i: 0 };
    refreshAll();
  }

  // ------------------------------------------------------------ Rechte Spalte
  function settingsHTML() {
    const s = P.settings;
    const samplers = OPTIONS.samplers.map(x => `<option ${x === s.sampler ? 'selected' : ''}>${x}</option>`).join('');
    const ips = Object.entries(OPTIONS.ip_adapters).map(([k, v]) => `<option value="${k}" ${k === s.ipVariant ? 'selected' : ''}>${esc(v)}</option>`).join('');
    return `
    <details open class="card"><summary>Story-Einstellungen (alle Panels)</summary>
      <div class="prow"><b>Charakter(e)</b><span class="hint">gilt für alle Panels</span>
        <button class="btn small" id="cm-psort" title="Tags automatisch einsortieren">⇅ Sortieren</button>
        <button class="btn small" data-char="cm" title="Charakter-Bibliothek: Figur einsetzen oder speichern">👤 Charakter</button>
        <button class="btn small" id="cm-lock" title="Aussehen & Kleidung aus einem gelungenen Panel auslesen und für alle Panels festlegen">🎯 Aussehen aus Panel</button>
        <button class="btn small" data-de="cm" title="Figur auf Deutsch beschreiben und als Tags einfügen">🇩🇪 → Tags</button></div>
      ${PromptUI.fieldsHTML('cm', CHAR_KEYS)}
      <div class="outfits"><div class="prow"><b>Outfits</b><span class="hint">„Kleidung“ oben = Standard</span>
        <button class="btn small" id="cm-of-add" title="Weiteres Outfit anlegen (z. B. Winter, Schlafanzug)">+ Outfit</button>
        <button class="btn small" id="cm-of-lora" title="Outfit aus einer Variante der aktiven LoRAs anlegen">+ aus LoRA-Variante</button></div>
        <div id="cm-of-list"></div></div>
      <label>Stil / Umgebung <textarea id="cm-style" rows="2" placeholder="anime coloring, city at night">${esc(s.style)}</textarea></label>
      <div class="row wrap"><label class="chk"><input type="checkbox" id="cm-quality" ${s.quality ? 'checked' : ''}> Qualitäts-Tags</label>
        <label class="chk"><input type="checkbox" id="cm-mono" ${s.mono ? 'checked' : ''}> Manga S/W</label></div>
      <label>Negativ <textarea id="cm-negative" rows="2">${esc(s.negative)}</textarea></label>
      <div class="row"><label style="flex:1">Sampler <select id="cm-sampler">${samplers}</select></label>
        <label>Schritte <input type="number" id="cm-steps" value="${s.steps}" style="width:64px"></label>
        <label>CFG <input type="number" id="cm-cfg" value="${s.cfg}" step="0.5" style="width:64px"></label></div>
      <div class="row"><label class="chk"><input type="checkbox" id="cm-lockseed" ${s.lockSeed ? 'checked' : ''}> Gleicher Seed für alle</label>
        <input type="number" id="cm-seed" value="${s.seed}" style="width:120px"></div>
      <h4>LoRAs <button class="btn small" id="cm-lora-add">+ LoRA</button></h4>
      <div class="lora-chips" id="cm-loras"></div>
      <h4 style="margin-top:10px">Charakter-Referenz (IP-Adapter)</h4>
      <div class="row wrap"><input type="file" id="cm-ip-file" accept="image/*" multiple hidden>
        <button class="btn small" id="cm-ip-add">+ Referenzbild</button>
        <button class="btn small" id="cm-ip-pick" title="Ein bereits generiertes Panel als Referenz verwenden">🖼 Aus Comic wählen</button><select id="cm-ip-variant">${ips}</select></div>
      <div class="out-thumbs" id="cm-ip-list"></div>
      <div class="slider"><span>Stärke</span><input type="range" id="cm-ip-scale" min="0" max="1" step="0.05" value="${s.ipScale}"><input type="number" id="cm-ip-scale-n" min="0" max="1" step="0.05" value="${s.ipScale}"></div>
      <div id="cm-ip-warn"></div>
      <div class="hint">Referenz nur für <b>eigene Figuren</b>, die das Modell nicht kennt. Bekannte Figuren (Danbooru-Tag wie „frieren“ oder Charakter-LoRA) bleiben über Tags allein gleich – eine Referenz macht sie eher flacher und verfälscht Farben.</div>
    </details>
    <div class="card" id="cm-sel"></div>
    <div class="card"><button class="btn primary big" id="cm-gen-empty">Leere Panels generieren</button>
      <div class="row"><button class="btn small" id="cm-gen-all">Alle Panels dieser Seite neu</button><button class="btn small" id="cm-stop">Stopp</button></div></div>`;
  }

  // ------------------------------------------------------------ Outfits
  /* Zieht sich die Figur im Lauf der Geschichte um, ersetzt das Outfit eines Panels das Feld „Kleidung“.
     Panels ohne eigene Wahl übernehmen das Outfit des vorherigen Panels („ab hier umgezogen“). */
  const outfits = () => (P.settings.outfits = P.settings.outfits || []);
  function outfitOf(p) {
    let cur = '';
    for (const x of allPanels()) {
      if (x.p.outfit !== undefined) cur = x.p.outfit;
      if (x.p === p) break;
    }
    return outfits().some(o => o.id === cur) ? cur : '';
  }
  const outfitName = id => outfits().find(o => o.id === id)?.name || 'Standard';

  function renderOutfits() {
    const el = $('#cm-of-list'); if (!el) return;
    const used = id => allPanels().filter(x => outfitOf(x.p) === id).length;
    el.innerHTML = outfits().map((o, k) => `<div class="of-row" data-k="${k}">
        <div class="row"><input data-a="name" value="${esc(o.name)}" placeholder="Name, z. B. Winter" data-noac>
          <span class="hint">${used(o.id)} Panel${used(o.id) === 1 ? '' : 's'}</span>
          <button class="btn small" data-a="lock" title="Kleidung aus einem Panel auslesen">🎯</button>
          <button class="btn small danger" data-a="del" title="Outfit löschen">✕</button></div>
        <textarea data-a="cloth" rows="2" placeholder="Kleidung dieses Outfits, z. B. winter coat, scarf, boots">${esc(o.kleidung)}</textarea></div>`).join('')
      || '<div class="hint">Nur ein Outfit (Standard). Zieht sich die Figur um, hier weitere anlegen und im Panel auswählen.</div>';
    $$('.of-row', el).forEach(row => {
      const o = outfits()[+row.dataset.k];
      $('[data-a=name]', row).oninput = e => { o.name = e.target.value; };
      $('[data-a=name]', row).onchange = () => renderSel();
      $('[data-a=cloth]', row).oninput = e => { o.kleidung = e.target.value; };
      $('[data-a=lock]', row).onclick = () => lockLook(o.id);
      $('[data-a=del]', row).onclick = async () => {
        if (!await ask(`Outfit „${o.name}“ löschen? Panels damit tragen dann wieder Standard.`, { ok: 'Löschen', danger: true })) return;
        allPanels().forEach(x => { if (x.p.outfit === o.id) x.p.outfit = ''; });
        outfits().splice(+row.dataset.k, 1); renderOutfits(); renderSel();
      };
    });
  }

  function addOutfit(name, kleidung = '') {
    const o = { id: 'o' + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), name, kleidung };
    outfits().push(o); renderOutfits();
    return o;
  }

  function outfitFromLora() {
    const vs = P.loras.flatMap(l => (l.act?.variants || []).map(v => ({ l, v })));
    if (!vs.length) return toast('Keine aktive LoRA mit Outfit-Varianten.');
    const body = modal(`<h3>Outfit aus LoRA-Variante</h3><div class="hint">Legt ein Outfit mit Trigger und Kleidung der Variante an. Panels mit diesem Outfit bekommen dann nur diese Variante.</div><br>
      ${vs.map(({ l, v }, k) => `<div class="folder"><button class="btn small" data-k="${k}">+</button><b>${esc(v.name)}</b>
        <span class="hint">${esc(l.title || l.name)} · ${esc([...v.trigger, ...v.tags].join(', '))}</span></div>`).join('')}`);
    $$('[data-k]', body).forEach(b => b.onclick = () => {
      const { v } = vs[+b.dataset.k];
      addOutfit(v.name, [...v.trigger, ...v.tags].join(', ')); closeModal(); renderSel();
      toast(`Outfit „${v.name}“ angelegt – im Panel auswählen`, 'ok');
    });
  }

  /* Charakter-Prompt für ein Panel: Kleidung durch das Outfit ersetzen. Enthält das Outfit den Trigger
     einer LoRA-Variante, werden Trigger und Tags der übrigen Varianten dieser LoRA weggelassen. */
  function characterFor(p) {
    const s = P.settings, id = outfitOf(p), o = outfits().find(x => x.id === id);
    if (!o) return s.character;
    const f = { ...(s.charFields || charFieldsOf(s)), kleidung: o.kleidung };
    let tags = PromptUI.split(PromptUI.join(f, CHAR_KEYS));
    const mine = new Set(PromptUI.split(o.kleidung).map(PromptUI.norm));
    P.loras.forEach(l => {
      const vs = l.act?.variants || [];
      const chosen = vs.filter(v => v.trigger.some(t => mine.has(PromptUI.norm(t))));
      if (!chosen.length) return;
      const keep = new Set(chosen.flatMap(v => [...v.trigger, ...v.tags]).map(PromptUI.norm));
      const drop = new Set(vs.filter(v => !chosen.includes(v)).flatMap(v => [...v.trigger, ...v.tags]).map(PromptUI.norm));
      tags = tags.filter(t => !drop.has(PromptUI.norm(t)) || keep.has(PromptUI.norm(t)) || mine.has(PromptUI.norm(t)));
    });
    return tags.join(', ');
  }

  /* Warnen, wenn eine Referenz eher schadet: Figur ist dem Modell schon bekannt (Tag oder Charakter-LoRA),
     oder "Plus" ist gewählt (überträgt Farben & Stil des Referenzbilds). */
  let ipWarnBound = false;
  function ipWarn() {
    const el = $('#cm-ip-warn'); if (!el) return;
    if (!P.ip.length) { el.innerHTML = ''; return; }
    const known = PromptUI.knownChars(PromptUI.join(PromptUI.read('cm'), CHAR_KEYS));
    const loras = P.loras.filter(l => l.act?.kind === 'charakter').map(l => l.title || l.name);
    const msgs = [];
    if (known.length || loras.length) {
      const who = [...known, ...loras.map(t => `LoRA „${t}“`)].join(', ');
      msgs.push(`<b>${esc(who)}</b> kennt das Modell schon – die Figur bleibt über die Tags gleich. Die Referenz ist hier unnötig und macht die Bilder eher flacher und farbstichig.
        <button class="btn small" id="cm-ip-clear">Referenz entfernen</button>`);
    }
    if ($('#cm-ip-variant')?.value === 'plus') {
      msgs.push('„Plus“ überträgt auch Farben, Licht und Stil des Referenzbilds. Für eine Figur besser <b>Plus Face</b> mit einem Gesichts-Ausschnitt.');
    }
    el.innerHTML = msgs.map(m => `<div class="ip-warn">⚠ ${m}</div>`).join('');
    const b = $('#cm-ip-clear');
    if (b) b.onclick = () => { P.ip.splice(0); renderIP('cm'); toast('Referenzbilder entfernt', 'ok'); };
  }

  function bindSettings() {
    const s = P.settings, r = $('#cm-right');
    const sync = () => {
      Object.assign(s, {
        charFields: PromptUI.read('cm'), character: PromptUI.join(PromptUI.read('cm'), CHAR_KEYS), style: $('#cm-style').value, negative: $('#cm-negative').value,
        quality: $('#cm-quality').checked, mono: $('#cm-mono').checked, sampler: $('#cm-sampler').value,
        steps: +$('#cm-steps').value, cfg: +$('#cm-cfg').value, seed: parseInt($('#cm-seed').value || '-1'),
        lockSeed: $('#cm-lockseed').checked, ipVariant: $('#cm-ip-variant').value, ipScale: +$('#cm-ip-scale-n').value,
      });
      ipWarn();
    };
    $$('input, textarea, select', r).forEach(el => { if (!el.closest('#cm-sel')) el.addEventListener('input', sync); el.addEventListener('change', sync); });
    if (!ipWarnBound) {
      ipWarnBound = true;
      document.addEventListener('ip-changed', e => e.detail === 'cm' && ipWarn());
      document.addEventListener('prompt-changed', e => e.detail === 'cm' && ipWarn());
    }
    bindSliders(r);
    PromptUI.write('cm', charFieldsOf(s));
    PromptUI.bindFields('cm');
    $('#cm-psort').onclick = () => {
      PromptUI.write('cm', PromptUI.sort(PromptUI.join(PromptUI.read('cm'), CHAR_KEYS),
        { keys: CHAR_KEYS, fallback: 'charakter', triggers: GEN.cm.loras.flatMap(l => l.trigger || []) }));
      sync();
    };
    syncSettings = sync;
    GEN.cm = GEN.cm || { loras: [], ip: [], cn: null };
    GEN.cm.loras = P.loras; GEN.cm.ip = P.ip;
    renderLoraChips('cm'); renderIP('cm');
    $('#cm-lora-add').onclick = () => openLoraPicker(addCmLora);
    $('#cm-ip-add').onclick = () => $('#cm-ip-file').click();
    $('#cm-ip-pick').onclick = pickPanelRef;
    $('#cm-lock').onclick = () => lockLook();
    $('#cm-of-add').onclick = () => { addOutfit('Outfit ' + (outfits().length + 2)); renderSel(); $$('#cm-of-list [data-a=name]').pop()?.select(); };
    $('#cm-of-lora').onclick = outfitFromLora;
    renderOutfits();
    $('#cm-ip-file').onchange = async e => {
      for (const f of e.target.files) GEN.cm.ip.push(await shrinkDataURL(await fileToDataURL(f), 768));
      while (GEN.cm.ip.length > 4) GEN.cm.ip.shift();
      e.target.value = ''; renderIP('cm');
    };
    $('#cm-gen-empty').onclick = () => genMany(false);
    $('#cm-gen-all').onclick = async () => { if (await ask('Alle Panels dieser Seite neu generieren?', { ok: 'Neu generieren' })) genMany(true); };
    $('#cm-stop').onclick = () => { stopAll = true; page().panels.forEach(p => p._job && post(`/api/jobs/${p._job}/cancel`)); };
  }

  function renderSel() {
    const el = $('#cm-sel'); if (!el) return;
    if (sel.type === 'bubble' && page().bubbles[sel.i]) {
      const b = page().bubbles[sel.i];
      const fams = Object.keys(FONTS).map(f => `<option ${f === (b.family || 'comic') ? 'selected' : ''}>${f}</option>`).join('');
      const types = { speech: 'Sprechblase', thought: 'Gedanke', shout: 'Ausruf', caption: 'Erzähltext', sfx: 'Soundeffekt' };
      el.innerHTML = `<h4>Sprechblase</h4>
        <label>Text <textarea id="cmb-text" rows="3" data-noac>${esc(b.text)}</textarea></label>
        <div class="row"><select id="cmb-type">${Object.entries(types).map(([k, v]) => `<option value="${k}" ${k === b.type ? 'selected' : ''}>${v}</option>`).join('')}</select>
          <select id="cmb-family">${fams}</select>
          <label>Größe <input type="number" id="cmb-font" value="${b.font}" style="width:64px"></label></div>
        ${b.type === 'sfx' ? `<label>Farbe <input type="color" id="cmb-color" value="${b.color || '#e0262b'}"></label>` : ''}
        <div class="row"><button class="btn small" id="cmb-front">Nach vorne</button><button class="btn small" id="cmb-dup">Duplizieren</button>
          <button class="btn small danger" id="cmb-del">Löschen (Entf)</button></div>`;
      $('#cmb-text').oninput = e => { b.text = e.target.value; render(); };
      $('#cmb-type').onchange = e => { b.type = e.target.value; if (!b.tail) b.tail = { x: b.x + b.w * .3, y: b.y + b.h + 90 }; render(); renderSel(); };
      $('#cmb-family').onchange = e => { b.family = e.target.value; render(); };
      $('#cmb-font').oninput = e => { b.font = +e.target.value; render(); };
      if ($('#cmb-color')) $('#cmb-color').oninput = e => { b.color = e.target.value; render(); };
      $('#cmb-front').onclick = () => { page().bubbles.push(page().bubbles.splice(sel.i, 1)[0]); sel.i = page().bubbles.length - 1; render(); };
      $('#cmb-dup').onclick = () => { const c = JSON.parse(JSON.stringify(b)); c.x += 40; c.y += 40; if (c.tail) { c.tail.x += 40; c.tail.y += 40; } page().bubbles.push(c); sel.i = page().bubbles.length - 1; render(); renderSel(); };
      $('#cmb-del').onclick = deleteBubble;
      return;
    }
    const i = sel.type === 'panel' ? sel.i : 0, p = page().panels[i];
    if (!p) { el.innerHTML = ''; return; }
    prefill(i, p);
    el.innerHTML = `<h4>Panel ${i + 1}</h4>
      <div class="prow"><b>Was passiert in diesem Panel?</b>
        <button class="btn small" id="cmp-take" title="Felder aus einem anderen Panel übernehmen">⤵ Übernehmen</button>
        <button class="btn small" data-de="cmp" data-shared="cm" title="Panel auf Deutsch beschreiben und als Tags einfügen">🇩🇪</button>
        <button class="btn small" id="cmp-psort" title="Tags automatisch einsortieren">⇅</button></div>
      ${p.prefill ? `<div class="prefill-note" id="cmp-prefill">${esc(p.prefill)}<button id="cmp-prefill-x" title="Übernommene Felder leeren">✕ leeren</button></div>` : ''}
      ${PromptUI.fieldsHTML('cmp', PANEL_KEYS)}
      ${outfits().length ? `<div class="row"><label style="flex:1">Outfit <select id="cmp-outfit">
          ${[{ id: '', name: 'Standard' }, ...outfits()].map(o => `<option value="${o.id}" ${o.id === outfitOf(p) ? 'selected' : ''}>${esc(o.name)}</option>`).join('')}</select></label>
        <span class="hint">${p.outfit === undefined ? 'wie vorheriges Panel' : 'ab hier, bis zum nächsten Wechsel'}</span></div>` : ''}
      <div class="row"><label>Seed <input type="number" id="cmp-seed" value="${p.seed}" style="width:120px"></label>
        ${p.lastSeed != null ? `<button class="btn small" id="cmp-fix" title="Letzten Seed fixieren">📌 ${p.lastSeed}</button>` : ''}</div>
      <div class="row wrap"><button class="btn primary" id="cmp-gen">${p.url ? 'Neu generieren' : 'Generieren'}</button>
        <input type="file" id="cmp-file" accept="image/*" hidden><button class="btn small" id="cmp-upload">Eigenes Bild</button>
        ${p.url ? '<button class="btn small" id="cmp-edit">→ Inpainting</button><button class="btn small" id="cmp-ref" title="Ausschnitt als IP-Adapter-Referenz für gleichbleibende Figuren">👤 Als Referenz</button><button class="btn small" id="cmp-clear">Bild entfernen</button>' : ''}</div>
      ${p.url ? `<div class="row wrap"><button class="btn small" id="cmp-restore" title="Prompt und Seed, mit denen dieses Bild entstanden ist, zurück in die Panel-Felder holen">↺ Einstellungen wiederherstellen</button>
        <button class="btn small" id="cmp-apply" title="Alle Einstellungen dieses Bildes in „Prompt → Bild“ übernehmen">⤴ In Prompt → Bild</button></div>
      <div class="slider"><span>Zoom</span><input type="range" id="cmp-zoom" min="1" max="3" step="0.02" value="${p.zoom}"><span></span></div>
        <button class="btn small" id="cmp-reset">Position zurücksetzen</button>` : ''}
      <div class="hint">Format wird automatisch an die Panelgröße angepasst (${sizeFor(rects(page().layout)[i].w / rects(page().layout)[i].h).join('×')}).</div>`;
    PromptUI.write('cmp', panelFieldsOf(p));
    const syncPanel = () => { p.fields = PromptUI.read('cmp'); p.prompt = PromptUI.join(p.fields, PANEL_KEYS); if (!p.url) render(); };
    PromptUI.bindFields('cmp', syncPanel);
    if ($('#cmp-prefill-x')) $('#cmp-prefill-x').onclick = () => {
      const f = PromptUI.read('cmp');
      (p.prefillKeys || []).forEach(k => f[k] = '');
      PromptUI.write('cmp', f); p.prefill = null; p.prefillKeys = null; syncPanel(); renderSel();
    };
    $('#cmp-take').onclick = () => takeFrom(i);
    if ($('#cmp-outfit')) $('#cmp-outfit').onchange = e => {
      p.outfit = e.target.value; renderOutfits(); renderSel();
      toast(`Panel ${i + 1}: ${outfitName(p.outfit)} – folgende Panels übernehmen das Outfit, bis du wieder wechselst`, 'ok');
    };
    $('#cmp-psort').onclick = () => {
      PromptUI.write('cmp', PromptUI.sort(PromptUI.join(PromptUI.read('cmp'), PANEL_KEYS), { keys: PANEL_KEYS, fallback: 'sonstiges' }));
      syncPanel();
    };
    $('#cmp-seed').oninput = e => p.seed = parseInt(e.target.value || '-1');
    if ($('#cmp-fix')) $('#cmp-fix').onclick = () => { p.seed = p.lastSeed; $('#cmp-seed').value = p.seed; };
    $('#cmp-gen').onclick = () => genPanel(i);
    $('#cmp-upload').onclick = () => $('#cmp-file').click();
    $('#cmp-file').onchange = async e => {
      const f = e.target.files[0]; if (!f) return;
      const data = await fileToDataURL(f);
      const r = await post('/api/comic/save', { name: '_upload_' + Date.now(), pages: [data] });
      Object.assign(p, { url: r.pages[0], ox: 0, oy: 0, zoom: 1 });
      await importParams(p, { image: data });
      render(); renderSel();
    };
    if (p.url) {
      $('#cmp-clear').onclick = () => { p.url = null; render(); renderSel(); };
      $('#cmp-edit').onclick = () => I2I.fromURL(p.url, 'inpaint');
      $('#cmp-ref').onclick = () => RefCrop.open(p.url, 'cm');
      $('#cmp-zoom').oninput = e => { p.zoom = +e.target.value; render(); };
      $('#cmp-reset').onclick = () => { Object.assign(p, { ox: 0, oy: 0, zoom: 1 }); render(); renderSel(); };
      $('#cmp-restore').onclick = async () => {
        const path = outPath(p.url);
        if (!path || !await importParams(p, { path, restore: true })) return;
        renderSel(); if (!p.url) render();
      };
      $('#cmp-apply').onclick = async () => {
        const path = outPath(p.url);
        let r; try { r = path && await api('/api/gallery/info?path=' + encodeURIComponent(path)); } catch { r = null; }
        if (r?.params) { await applyParams('t2i', r.params); showTab('txt2img'); toast('Einstellungen des Panels übernommen', 'ok'); }
        else if (r?.a1111 || r?.parameters) importA1111(r.a1111, r.parameters);
        else toast('Keine Generierungsdaten im Bild.', 'err');
      };
    }
  }

  const hasText = p => PANEL_KEYS.some(k => (panelFieldsOf(p)[k] || '').trim());
  const allPanels = () => P.pages.flatMap((pg, pi) => pg.panels.map((p, i) => ({ p, pi, i, label: P.pages.length > 1 ? `Seite ${pi + 1} · Panel ${i + 1}` : `Panel ${i + 1}` })));

  /* Leeres Panel: Ort & Licht vom vorherigen Panel übernehmen (eine Szene spielt meist am selben Ort).
     Nur einmal pro Panel – wer die Felder leert, bekommt sie nicht wieder. */
  function prefill(i, p) {
    if (p.prefillDone || p.url || hasText(p)) return;
    p.prefillDone = true;
    const list = allPanels(), idx = list.findIndex(x => x.p === p);
    const prev = list.slice(0, idx).reverse().find(x => hasText(x.p));
    if (!prev) return;
    const src = panelFieldsOf(prev.p), keys = ['ort', 'licht'].filter(k => (src[k] || '').trim());
    if (!keys.length) return;
    const f = panelFieldsOf(p);
    keys.forEach(k => f[k] = src[k]);
    p.fields = f; p.prompt = PromptUI.join(f, PANEL_KEYS);
    p.prefill = `${keys.map(k => ({ ort: 'Ort', licht: 'Licht' })[k]).join(' & ')} von ${prev.label} übernommen`;
    p.prefillKeys = keys;
  }

  function takeFrom(i) {
    const target = page().panels[i];
    const src = allPanels().filter(x => x.p !== target && hasText(x.p));
    if (!src.length) return toast('Noch kein anderes Panel mit Prompt vorhanden.');
    const names = { ausdruck: 'Ausdruck', pose: 'Pose & Aktion', kamera: 'Bildausschnitt & Blick', ort: 'Ort & Hintergrund', licht: 'Licht & Stimmung', sonstiges: 'Sonstiges' };
    let pick = src[src.length - 1];
    const body = modal(`<h3>Felder in Panel ${i + 1} übernehmen</h3>
      <div class="hint">Charakter, Aussehen und Kleidung gelten ohnehin für alle Panels. Der Seed wird nicht übernommen.</div>
      <div class="take-grid">${src.map((x, k) => `<div class="tp ${x === pick ? 'sel' : ''}" data-k="${k}">
        ${x.p.url ? `<img src="${x.p.url}">` : '<div class="noimg"></div>'}<b>${esc(x.label)}</b><div class="pt">${esc(x.p.prompt || '')}</div></div>`).join('')}</div>
      <div class="row wrap">${PANEL_KEYS.map(k => `<label class="chk"><input type="checkbox" data-f="${k}" ${k !== 'sonstiges' ? 'checked' : ''}> ${names[k]}</label>`).join('')}</div>
      <div class="row"><label class="chk"><input type="checkbox" id="tk-add"> anhängen statt ersetzen</label><span style="flex:1"></span>
        <button class="btn primary" id="tk-ok">Übernehmen</button></div>`);
    $$('.tp', body).forEach(t => t.onclick = () => { pick = src[+t.dataset.k]; $$('.tp', body).forEach(x => x.classList.toggle('sel', x === t)); });
    $('#tk-ok', body).onclick = () => {
      const from = panelFieldsOf(pick.p), f = panelFieldsOf(target), add = $('#tk-add', body).checked;
      $$('[data-f]', body).filter(c => c.checked).forEach(c => {
        const k = c.dataset.f, v = (from[k] || '').trim();
        if (!v) return;
        f[k] = add && (f[k] || '').trim() ? [f[k].trim(), ...PromptUI.split(v).filter(t => !PromptUI.split(f[k]).includes(t))].join(', ') : v;
      });
      target.fields = f; target.prompt = PromptUI.join(f, PANEL_KEYS); target.prefill = null;
      closeModal(); renderSel(); render();
      toast(`Von ${pick.label} übernommen`, 'ok');
    };
  }

  /* Eingesetzte Bilder: eingebettete Generierungsdaten (WAI Studio, A1111, Forge) auf die Panel-Felder verteilen.
     Charakter-/Qualitäts-Tags, die ohnehin gemeinsam gesetzt sind, werden weggelassen. */
  const outPath = url => { const m = /^\/outputs\/(.+?)(\?.*)?$/.exec(url || ''); return m ? decodeURIComponent(m[1]) : null; };
  /* restore: auf Knopfdruck – meldet fehlende Daten, setzt auch den Seed und fragt immer nach */
  async function importParams(p, { image, path, restore = false } = {}) {
    const fail = msg => { if (restore) toast(msg, 'err'); return false; };
    let r;
    try {
      r = path ? await api('/api/gallery/info?path=' + encodeURIComponent(path)) : await post('/api/pnginfo', { image });
    } catch { return fail('Generierungsdaten konnten nicht gelesen werden.'); }
    let text = r?.params?.ui?.prompt || r?.params?.prompt || (r?.parameters || '').split('\nNegative prompt:')[0];
    if (!text || !text.trim()) return fail('Keine Generierungsdaten im Bild.');
    const skip = new Set([OPTIONS.default_positive, P.settings.character, P.settings.style, MONO]
      .flatMap(t => PromptUI.split(t || '')).map(t => t.toLowerCase()));
    const tags = PromptUI.split(text).filter(t => !skip.has(t.toLowerCase()) && !/^<lora:/i.test(t));
    const all = PromptUI.sort(tags.join(', '));
    const f = Object.fromEntries(PANEL_KEYS.map(k => [k, all[k] || '']));
    // Figuren-Tags, die nicht im gemeinsamen Charakter stehen (z. B. zweite Figur), nicht verlieren
    const extra = CHAR_KEYS.map(k => all[k] || '').filter(t => t.trim()).join(', ');
    if (extra) f.sonstiges = [extra, f.sonstiges].filter(t => t.trim()).join(', ');
    const seed = parseInt(r?.params?.seed ?? (/Seed:\s*(\d+)/.exec(r?.parameters || '') || [])[1]);
    if (!PANEL_KEYS.some(k => f[k].trim())) return fail('Das Bild enthält keine panelspezifischen Tags.');
    if (restore ? !await ask(`Panel-Felder${Number.isFinite(seed) ? ` und Seed (${seed})` : ''} durch die Einstellungen dieses Bildes ersetzen?`, { ok: 'Wiederherstellen' })
      : hasText(p) && !p.prefill && !await ask('Das Bild enthält einen Prompt. Die Panel-Felder damit ersetzen?', { ok: 'Ersetzen' })) return false;
    p.fields = f; p.prompt = PromptUI.join(f, PANEL_KEYS); p.prefill = null; p.prefillDone = true;
    if (restore && Number.isFinite(seed)) { p.seed = seed; p.lastSeed = seed; }
    toast(restore ? 'Einstellungen des Bildes wiederhergestellt' : 'Prompt aus dem Bild in die Panel-Felder übernommen', 'ok');
    return true;
  }

  /* Panel mit Bild auswählen (alle Seiten) */
  function pickPanel(title, hint, onPick) {
    const imgs = allPanels().filter(x => x.p.url);
    if (!imgs.length) return toast('Noch kein Panel mit Bild – erst ein Panel generieren.');
    const body = modal(`<h3>${title}</h3><div class="hint">${hint}</div>
      <div class="take-grid">${imgs.map((x, k) => `<div class="tp" data-k="${k}"><img src="${x.p.url}"><b>${esc(x.label)}</b></div>`).join('')}</div>`);
    $$('.tp', body).forEach(t => t.onclick = () => onPick(imgs[+t.dataset.k]));
  }

  function pickPanelRef() {
    pickPanel('Referenzbild aus dem Comic wählen',
      'Am besten das Panel, in dem die Figur am klarsten zu sehen ist. Danach legst du den Ausschnitt fest (z. B. nur das Gesicht).',
      x => RefCrop.open(x.p.url, 'cm'));
  }

  /* Ohne genaue Beschreibung entscheidet das Modell bei jedem Bild neu, was die Figur trägt
     (z. B. Strumpfhose vs. Overknees). Aussehen & Kleidung aus einem gelungenen Panel auslesen
     und in die gemeinsamen Charakter-Felder schreiben -> gilt für alle Panels. */
  function lockLook(target = null) {
    pickPanel('Aussehen & Kleidung aus Panel festlegen',
      'Wähle das Panel, in dem die Figur so aussieht, wie sie im ganzen Comic aussehen soll – am besten mit möglichst vollständig sichtbarem Outfit.',
      async x => {
        const body = modal('<h3>Analysiere Panel …</h3><div class="hint">Erster Start lädt den Tagger (~400 MB).</div>');
        let r;
        try { r = await post('/api/tag', { image: await shrinkDataURL(x.p.url, 1024), threshold: 0.35 }); }
        catch (e) { closeModal(); return toast(e.message, 'err'); }
        const f = PromptUI.sort(r.prompt);
        const cur = PromptUI.read('cm');
        const known = PromptUI.knownChars(r.prompt).filter(t => !PromptUI.split(cur.charakter).map(PromptUI.norm).includes(PromptUI.norm(t)));
        const b2 = modal(`<h3>Aussehen & Kleidung festlegen</h3>
          <div class="hint">Aus ${esc(x.label)} erkannt. Prüfen, unpassendes löschen (z. B. „no shoes“, wenn die Figur sonst Schuhe trägt) – danach gelten die Tags für <b>alle</b> Panels.</div><br>
          ${known.length ? `<label class="chk"><input type="checkbox" id="lk-char" checked> Figur ergänzen: <b>${esc(known.join(', '))}</b></label>` : ''}
          <label>Aussehen <span class="hint">(gilt immer, egal welches Outfit)</span> <textarea id="lk-look" rows="3">${esc(f.aussehen || '')}</textarea></label>
          <label class="chk"><input type="checkbox" id="lk-look-on" ${target ? '' : 'checked'}> Aussehen übernehmen</label>
          <label>Kleidung & Gegenstände <textarea id="lk-cloth" rows="3">${esc(f.kleidung || '')}</textarea></label>
          <label>Kleidung speichern als <select id="lk-target">
            <option value="">Standard (Feld „Kleidung“)</option>
            ${outfits().map(o => `<option value="${o.id}" ${o.id === target ? 'selected' : ''}>Outfit „${esc(o.name)}“</option>`).join('')}
            <option value="new">Neues Outfit …</option></select></label>
          <div class="hint">Bisher: Aussehen „${esc(cur.aussehen || '–')}“ · Kleidung „${esc(cur.kleidung || '–')}“</div><br>
          <div class="row"><button class="btn primary" id="lk-ok">Für alle Panels übernehmen</button><button class="btn" id="lk-x">Abbrechen</button></div>`);
        $('#lk-x', b2).onclick = closeModal;
        $('#lk-ok', b2).onclick = async () => {
          const nf = PromptUI.read('cm'), tgt = $('#lk-target').value, cloth = $('#lk-cloth').value.trim();
          if ($('#lk-look-on').checked) nf.aussehen = $('#lk-look').value.trim();
          if ($('#lk-char')?.checked) nf.charakter = [nf.charakter, ...known].filter(Boolean).join(', ');
          let msg;
          if (!tgt) { nf.kleidung = cloth; msg = 'Aussehen & Kleidung gelten jetzt für alle Panels'; }
          else {
            let o = outfits().find(x => x.id === tgt);
            if (tgt === 'new') {
              const name = await ask('Name des Outfits:', { input: 'Outfit ' + (outfits().length + 2), ok: 'Anlegen' });
              if (!name) return;
              o = addOutfit(name);
              x.p.outfit = o.id;  // das ausgelesene Panel trägt dieses Outfit
            }
            o.kleidung = cloth; msg = `Outfit „${o.name}“ gespeichert – im Panel auswählen`;
          }
          PromptUI.write('cm', nf);
          closeModal();
          syncSettings && syncSettings();
          renderOutfits(); renderSel();
          toast(msg + ' – Panels neu generieren', 'ok');
        };
      });
  }

  function refreshAll() {
    $('#cm-name').value = P.name || 'Mein Comic';
    renderLayouts(); renderSel(); render(); renderPages();
  }

  // ------------------------------------------------------------ Generierung
  let stopAll = false;
  function buildParams(i) {
    const s = P.settings, pg = page(), r = rects(pg.layout)[i], p = pg.panels[i];
    const [w, h] = sizeFor(r.w / r.h);
    const parts = [];
    if (s.quality && OPTIONS.default_positive) parts.push(OPTIONS.default_positive);
    if (s.mono) parts.push(MONO);
    [s.style, characterFor(p), p.prompt].forEach(t => t && t.trim() && parts.push(t.trim()));
    const seed = s.lockSeed && s.seed >= 0 ? s.seed : p.seed;
    const params = { mode: 'txt2img', prompt: parts.join(', '), negative: s.negative + (s.mono ? ', color' : ''),
      sampler: s.sampler, steps: s.steps, cfg: s.cfg, width: w, height: h, seed, batch: 1,
      loras: P.loras.filter(l => !l.off).map(l => ({ name: l.name, weight: l.weight })) };
    if (P.ip.length) params.ip = { images: P.ip, variant: s.ipVariant, scale: s.ipScale };
    params.store = 'comic';  // Panel-Bilder gehören zum Comic, nicht in die Galerie
    return params;
  }

  async function genPanel(i) {
    const pg = page(), p = pg.panels[i];
    if (p._busy) return;
    if (!p.prompt.trim() && !P.settings.character.trim()) { toast(`Panel ${i + 1}: bitte einen Prompt eingeben.`, 'err'); return; }
    let jobId;
    p._busy = true;  // schon vor dem Absenden – sonst startet ein Doppelklick zwei Aufträge
    try { jobId = (await post('/api/generate', buildParams(i))).job_id; } catch (e) { p._busy = false; toast(e.message, 'err'); return; }
    Object.assign(p, { _busy: true, _job: jobId, _progress: 0, _msg: 'In Warteschlange', _preview: null });
    render();
    const j = await pollJob(jobId, j => {
      p._progress = j.step / Math.max(1, j.total); p._msg = j.message;
      if (j.preview && j.preview !== p._preview) {
        if (p._preview) imgCache.delete(p._preview);
        p._preview = j.preview;
      }
      if (pg === page()) render();
    });
    if (p._preview) imgCache.delete(p._preview);
    Object.assign(p, { _busy: false, _job: null, _preview: null });
    if (j.status === 'fehler') toast(`Panel ${i + 1}: ${j.error}`, 'err');
    if (j.images.length) Object.assign(p, { url: j.images[0].url, lastSeed: j.images[0].seed, ox: 0, oy: 0, zoom: 1 });
    render();
    if (sel.type === 'panel' && sel.i === i && pg === page()) renderSel();
  }

  async function genMany(all) {
    stopAll = false;
    const pg = page();
    for (let i = 0; i < pg.panels.length; i++) {
      if (stopAll || pg !== page()) break;
      if (!all && pg.panels[i].url) continue;
      await genPanel(i);
    }
  }

  // ------------------------------------------------------------ Maus & Tastatur
  function toCanvas(e) {
    const r = canvas.getBoundingClientRect();
    return [(e.clientX - r.left) * W / r.width, (e.clientY - r.top) * H / r.height];
  }
  function hitPanel(x, y) { return rects(page().layout).findIndex(r => x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h); }
  function hitBubble(x, y) {
    const bs = page().bubbles;
    for (let i = bs.length - 1; i >= 0; i--) { const b = bs[i]; if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) return i; }
    return -1;
  }

  function onDown(e) {
    const [x, y] = toCanvas(e), pg = page();
    if (sel.type === 'bubble' && pg.bubbles[sel.i]) {
      const b = pg.bubbles[sel.i];
      if (b.tail && Math.hypot(x - b.tail.x, y - b.tail.y) < 26) { drag = { kind: 'tail', b }; return; }
      if (x > b.x + b.w - 26 && x < b.x + b.w + 20 && y > b.y + b.h - 26 && y < b.y + b.h + 20) { drag = { kind: 'resize', b, x, y, w: b.w, h: b.h }; return; }
    }
    const bi = hitBubble(x, y);
    if (bi >= 0) {
      const b = pg.bubbles[bi];
      sel = { type: 'bubble', i: bi };
      drag = { kind: 'move', b, x, y, bx: b.x, by: b.y, tx: b.tail?.x, ty: b.tail?.y };
      renderSel(); render(); return;
    }
    const pi = hitPanel(x, y);
    if (pi >= 0) {
      const changed = !(sel.type === 'panel' && sel.i === pi);
      sel = { type: 'panel', i: pi };
      if (e.altKey && pg.panels[pi].url) drag = { kind: 'pan', p: pg.panels[pi], r: rects(pg.layout)[pi], x, y, ox: pg.panels[pi].ox, oy: pg.panels[pi].oy };
      if (changed) renderSel();
      render();
    }
  }
  function onMove(e) {
    if (!drag) return;
    const [x, y] = toCanvas(e);
    if (drag.kind === 'move') {
      const dx = x - drag.x, dy = y - drag.y;
      drag.b.x = drag.bx + dx; drag.b.y = drag.by + dy;
      if (drag.b.tail) { drag.b.tail.x = drag.tx + dx; drag.b.tail.y = drag.ty + dy; }
    } else if (drag.kind === 'resize') {
      drag.b.w = Math.max(80, drag.w + x - drag.x); drag.b.h = Math.max(50, drag.h + y - drag.y);
    } else if (drag.kind === 'tail') { drag.b.tail.x = x; drag.b.tail.y = y; }
    else if (drag.kind === 'pan') { drag.p.ox = drag.ox + (x - drag.x) / drag.r.w; drag.p.oy = drag.oy + (y - drag.y) / drag.r.h; }
    render();
  }
  function onWheel(e) {
    if (!e.altKey) return;
    const [x, y] = toCanvas(e), pi = hitPanel(x, y);
    if (pi < 0 || !page().panels[pi].url) return;
    e.preventDefault();
    const p = page().panels[pi];
    p.zoom = Math.min(3, Math.max(1, p.zoom * (e.deltaY < 0 ? 1.06 : 1 / 1.06)));
    render();
    if (sel.type === 'panel' && sel.i === pi && $('#cmp-zoom')) $('#cmp-zoom').value = p.zoom;
  }
  function deleteBubble() {
    if (sel.type !== 'bubble') return;
    page().bubbles.splice(sel.i, 1);
    sel = { type: 'panel', i: 0 }; renderSel(); render();
  }
  function addBubble(type) {
    const pg = page(), r = rects(pg.layout)[sel.type === 'panel' ? sel.i : 0] || { x: W / 3, y: H / 3, w: 400, h: 400 };
    const w = type === 'caption' ? Math.min(520, r.w * 0.8) : type === 'sfx' ? 420 : 380;
    const h = type === 'caption' ? 110 : type === 'sfx' ? 160 : 230;
    const x = r.x + 30, y = r.y + 30;
    const text = { speech: 'Hallo!', thought: 'Hmm …', shout: 'WAS?!', caption: 'Am nächsten Morgen …', sfx: 'BAM!' }[type];
    pg.bubbles.push({ type, x, y, w, h, text, font: type === 'sfx' ? 110 : 40, family: type === 'sfx' ? 'impact' : 'comic',
      tail: ['speech', 'shout', 'thought'].includes(type) ? { x: x + w * 0.35, y: y + h + 110 } : null });
    sel = { type: 'bubble', i: pg.bubbles.length - 1 };
    renderSel(); render();
    setTimeout(() => { $('#cmb-text')?.focus(); $('#cmb-text')?.select(); }, 30);
  }

  // ------------------------------------------------------------ Export & Projekt
  /* Vor dem Export warten, bis alle Panel-Bilder geladen sind – sonst fehlen nicht angesehene Seiten im PNG. */
  function imgReady(url) {
    if (!url) return Promise.resolve();
    getImg(url);
    const im = imgCache.get(url);
    if (im.complete) return Promise.resolve();
    return new Promise(res => {
      im.addEventListener('load', res, { once: true });
      im.addEventListener('error', res, { once: true });
      setTimeout(res, 20000);
    });
  }
  const pagesReady = pages => Promise.all(pages.flatMap(pg => pg.panels.map(p => imgReady(p.url))));
  function pageDataURL(pg) {
    const c = document.createElement('canvas'); c.width = W; c.height = H;
    drawPage(c.getContext('2d'), pg);
    return c.toDataURL('image/png');
  }
  function download(url, name) { const a = document.createElement('a'); a.href = url; a.download = name; a.click(); }
  function serialize() {
    return JSON.parse(JSON.stringify(P, (k, v) => (k.startsWith('_') ? undefined : v)));
  }
  async function save(withPages) {
    P.name = $('#cm-name').value.trim() || 'Mein Comic';
    try {
      if (withPages) await pagesReady(P.pages);
      const r = await post('/api/comic/save', { name: P.name, project: serialize(), pages: withPages ? P.pages.map(pageDataURL) : [] });
      const as = r.project && r.project !== P.name ? ` als „${r.project}“` : '';
      toast(withPages ? `Gespeichert${as}: Projekt + ${r.pages.length} ${r.pages.length === 1 ? 'Seite' : 'Seiten'} (Galerie → Comics)` : `Projekt gespeichert${as}`, 'ok');
      loadProjectList();
      return r;
    } catch (e) { toast(e.message, 'err'); }
  }
  async function loadProjectList() {
    const list = await api('/api/comic/projects').catch(() => []);
    $('#cm-open').innerHTML = '<option value="">Öffnen …</option>' + list.map(n => `<option>${esc(n)}</option>`).join('');
  }

  // ------------------------------------------------------------ Öffentlich
  function init() {
    P = newProject();
    canvas = $('#cm-canvas'); canvas.width = W; canvas.height = H; ctx = canvas.getContext('2d');
    $('#cm-right').innerHTML = settingsHTML(); bindSettings();
    canvas.addEventListener('pointerdown', onDown);
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', () => drag = null);
    canvas.addEventListener('wheel', onWheel, { passive: false });
    canvas.addEventListener('dblclick', e => { const [x, y] = toCanvas(e); if (hitBubble(x, y) >= 0) $('#cmb-text')?.focus(); });
    document.addEventListener('keydown', e => {
      if (activeTab() !== 'comic' || ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) return;
      if (e.key === 'Delete' || e.key === 'Backspace') deleteBubble();
    });
    $$('[data-bubble]').forEach(b => b.onclick = () => addBubble(b.dataset.bubble));
    document.addEventListener('prompt-changed', e => { if (e.detail === 'cm' && syncSettings) syncSettings(); });
    $('#cm-add-page').onclick = () => { P.pages.push(newPage(page().layout)); pageIdx = P.pages.length - 1; sel = { type: 'panel', i: 0 }; refreshAll(); };
    $('#cm-export').onclick = async () => {
      const pg = page(), n = pageIdx + 1;
      await pagesReady([pg]);
      download(pageDataURL(pg), `${$('#cm-name').value || 'comic'}_seite${n}.png`);
    };
    $('#cm-export-all').onclick = async () => {
      const r = await save(true);
      if (r) r.pages.forEach((u, i) => download(u, `${P.name}_seite${i + 1}.png`));
    };
    $('#cm-save').onclick = () => save(true);  // Seiten mitspeichern, sonst bleibt die Galerie auf dem alten Stand
    $('#cm-new').onclick = async () => {
      if (!await ask('Neues Projekt beginnen? Nicht gespeicherte Änderungen gehen verloren.', { ok: 'Neues Projekt', danger: true })) return;
      P = newProject(); pageIdx = 0; sel = { type: 'panel', i: 0 };
      $('#cm-right').innerHTML = settingsHTML(); bindSettings(); refreshAll();
    };
    $('#cm-open').onchange = e => e.target.value && openProject(e.target.value);
    loadProjectList();
    refreshAll();
  }

  async function openProject(name, pageNo = 1) {
      try {
        P = await api('/api/comic/projects/' + encodeURIComponent(name));
        P.loras = P.loras || []; P.ip = P.ip || [];
        pageIdx = Math.min(Math.max(0, pageNo - 1), P.pages.length - 1); sel = { type: 'panel', i: 0 };
        $('#cm-right').innerHTML = settingsHTML(); bindSettings(); refreshAll();
        toast('Projekt geladen', 'ok');
      } catch (er) { toast(er.message, 'err'); }
      $('#cm-open').value = '';
  }
  const open = (name, pageNo) => { showTab('comic'); return openProject(name, pageNo); };

  async function receiveImage(url, seed) {
    // ungespeichertes Bild: eigene Kopie fürs Comic, damit es beim Aufräumen nicht verschwindet
    if (url.includes('/_unsaved/')) { try { url = (await post('/api/images/keep', { url, to: 'comic' })).url; } catch (e) { return toast(e.message, 'err'); } }
    const pg = page();
    let i = sel.type === 'panel' ? sel.i : pg.panels.findIndex(p => !p.url);
    if (i < 0) i = 0;
    Object.assign(pg.panels[i], { url, ox: 0, oy: 0, zoom: 1, lastSeed: seed ?? null });
    const op = outPath(url);
    if (op && !op.startsWith('comics/')) await importParams(pg.panels[i], { path: op });
    sel = { type: 'panel', i };
    showTab('comic'); renderSel(); render();
    toast(`Bild in Panel ${i + 1} eingesetzt`, 'ok');
  }

  function addCmLora(l) {
    addLora('cm', l);
    syncSettings && syncSettings();
  }

  const currentImage = () => (sel.type === 'panel' && page().panels[sel.i]?.url) || page().panels.find(p => p.url)?.url || null;

  return { init, render, receiveImage, addLora: addCmLora, currentImage, open };
})();
window.Comic = Comic;
