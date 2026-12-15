/* WAI Studio – Posen-Editor: OpenPose-Strichmännchen ziehen statt Foto suchen.
   Ergebnis ist ein OpenPose-Bild (schwarzer Hintergrund, farbige Gliedmaßen) für das ControlNet „Pose“. */
'use strict';

const PoseEditor = (() => {
  // OpenPose-Reihenfolge (COCO-18): 0 Nase, 1 Hals, 2–4 rechter Arm, 5–7 linker Arm, 8–10 rechtes Bein,
  // 11–13 linkes Bein, 14/15 Augen, 16/17 Ohren. „rechts“ = rechte Seite der Figur (im Bild links, wenn sie uns ansieht).
  const NAMES = ['Nase', 'Hals', 'R. Schulter', 'R. Ellbogen', 'R. Hand', 'L. Schulter', 'L. Ellbogen', 'L. Hand',
    'R. Hüfte', 'R. Knie', 'R. Fuß', 'L. Hüfte', 'L. Knie', 'L. Fuß', 'R. Auge', 'L. Auge', 'R. Ohr', 'L. Ohr'];
  const LIMBS = [[1, 2], [1, 5], [2, 3], [3, 4], [5, 6], [6, 7], [1, 8], [8, 9], [9, 10], [1, 11], [11, 12], [12, 13],
    [1, 0], [0, 14], [14, 16], [0, 15], [15, 17]];
  const COLORS = [[255, 0, 0], [255, 85, 0], [255, 170, 0], [255, 255, 0], [170, 255, 0], [85, 255, 0], [0, 255, 0],
    [0, 255, 85], [0, 255, 170], [0, 255, 255], [0, 170, 255], [0, 85, 255], [0, 0, 255], [85, 0, 255], [170, 0, 255],
    [255, 0, 255], [255, 0, 170], [255, 0, 85]];

  // Vorlagen in Figuren-Koordinaten: x um 0 zentriert, y von 0 (Scheitel) bis 1 (Füße)
  const HEAD = { 0: [0, .07], 14: [-.025, .05], 15: [.025, .05], 16: [-.055, .06], 17: [.055, .06], 1: [0, .17], 2: [-.1, .18], 5: [.1, .18] };
  const LEGS = { 8: [-.06, .5], 9: [-.07, .72], 10: [-.07, .95], 11: [.06, .5], 12: [.07, .72], 13: [.07, .95] };
  const P = (o) => Array.from({ length: 18 }, (_, i) => o[i] ? [...o[i]] : null);
  const PRESETS = {
    stehen: { label: 'Stehen', k: P({ ...HEAD, ...LEGS, 3: [-.13, .32], 4: [-.14, .45], 6: [.13, .32], 7: [.14, .45] }) },
    winken: { label: 'Winken', k: P({ ...HEAD, ...LEGS, 3: [-.2, .1], 4: [-.21, -.02], 6: [.13, .32], 7: [.14, .45] }) },
    huefte: { label: 'Hände an der Hüfte', k: P({ ...HEAD, ...LEGS, 3: [-.21, .32], 4: [-.09, .47], 6: [.21, .32], 7: [.09, .47] }) },
    verschraenkt: { label: 'Arme verschränkt', k: P({ ...HEAD, ...LEGS, 3: [-.12, .33], 4: [.07, .3], 6: [.12, .33], 7: [-.07, .29] }) },
    armehoch: { label: 'Arme hoch', k: P({ ...HEAD, ...LEGS, 3: [-.16, .05], 4: [-.18, -.08], 6: [.16, .05], 7: [.18, -.08] }) },
    gehen: { label: 'Gehen', k: P({ ...HEAD, 3: [-.12, .32], 4: [-.08, .45], 6: [.13, .31], 7: [.17, .43], 8: [-.06, .5], 9: [-.1, .72], 10: [-.14, .94], 11: [.06, .5], 12: [.08, .72], 13: [.1, .95] }) },
    rennen: { label: 'Rennen', k: P({ ...HEAD, 3: [-.17, .27], 4: [-.1, .18], 6: [.15, .33], 7: [.22, .25], 8: [-.06, .5], 9: [-.17, .63], 10: [-.12, .85], 11: [.06, .5], 12: [.1, .7], 13: [.2, .88] }) },
    sitzen: { label: 'Sitzen (Stuhl)', k: P({ ...HEAD, 3: [-.13, .32], 4: [-.1, .46], 6: [.13, .32], 7: [.1, .46], 8: [-.07, .5], 9: [-.1, .6], 10: [-.1, .85], 11: [.07, .5], 12: [.1, .6], 13: [.1, .85] }) },
    knien: { label: 'Knien', k: P({ ...HEAD, 3: [-.13, .32], 4: [-.1, .46], 6: [.13, .32], 7: [.1, .46], 8: [-.07, .5], 9: [-.08, .74], 10: [-.08, .76], 11: [.07, .5], 12: [.08, .74], 13: [.08, .76] }) },
    seite: { label: 'Von der Seite', k: P({ 0: [.04, .07], 15: [.03, .05], 17: [-.01, .06], 1: [0, .17], 5: [0, .18], 6: [.02, .32], 7: [.06, .45], 2: [-.01, .18], 3: [.01, .32], 4: [.05, .45], 11: [0, .5], 12: [.02, .72], 13: [0, .95], 8: [-.01, .5], 9: [.01, .72], 10: [-.01, .95] }) },
  };

  let S = null; // Editor-Zustand

  const person = (preset = 'stehen', cx = .5, scale = .8) => {
    const k = PRESETS[preset].k.map(p => p && [cx + p[0] * scale, .1 + p[1] * scale]);
    return { k, hidden: new Set() };
  };

  const dims = id => [+$('#' + id + '-width')?.value || 832, +$('#' + id + '-height')?.value || 1216];
  /* Punkte sind relativ (0..1) zum Bildformat W0×H0 gespeichert. Anderes Format → Figuren unverzerrt einpassen
     (gleicher Maßstab in x und y, mittig), statt sie mitzustrecken. */
  function refit(people, W0, H0, W, H) {
    if (!W0 || !H0 || Math.abs(W0 / H0 - W / H) < 1e-3) return people;
    const s = Math.min(W / W0, H / H0), ox = (W - W0 * s) / 2, oy = (H - H0 * s) / 2;
    return people.map(p => ({ ...p, k: p.k.map(v => v && [(v[0] * W0 * s + ox) / W, (v[1] * H0 * s + oy) / H]) }));
  }

  function open(id) {
    const [W, H] = dims(id);
    const prev = GEN[id].pose;
    const old = prev ? refit(prev.people, prev.W, prev.H, W, H) : null;
    S = { id, W, H, people: old ? old.map(p => ({ k: p.k.map(x => x && [...x]), hidden: new Set(p.hidden || []) })) : [person()],
      sel: 0, drag: null, bg: prev?.bg || null, bgAlpha: .45 };
    const opts = Object.entries(PRESETS).map(([k, v]) => `<button class="btn small" data-pre="${k}">${v.label}</button>`).join('');
    const body = modal(`<h3>🕺 Posen-Editor</h3>
      <div class="pose-wrap">
        <div class="pose-stage"><canvas id="pe-c"></canvas></div>
        <div class="pose-side">
          <div class="hint">Punkte ziehen = Gelenk bewegen · Figur anklicken und ziehen = verschieben · Mausrad = Größe ·
            Doppelklick auf einen Punkt = aus-/einblenden (z. B. Beine bei Brustbild).</div>
          <h4>Vorlage für die gewählte Figur</h4><div class="row wrap">${opts}</div>
          <h4>Figuren</h4>
          <div class="row wrap"><button class="btn small" id="pe-add">＋ Figur</button>
            <button class="btn small" id="pe-mirror">⇋ Spiegeln</button>
            <button class="btn small" id="pe-big">＋ Größer</button><button class="btn small" id="pe-small">－ Kleiner</button>
            <button class="btn small danger" id="pe-del">Figur entfernen</button></div>
          <h4>Hilfsbild (nur zum Nachzeichnen)</h4>
          <div class="row wrap"><input type="file" id="pe-bgf" accept="image/*" hidden>
            <button class="btn small" id="pe-bg">Foto/Bild als Vorlage</button><button class="btn small" id="pe-bgx">Entfernen</button>
            <input type="range" id="pe-bga" min="0.1" max="0.9" step="0.05" value="0.45" title="Deckkraft"></div>
          <div class="hint" id="pe-info"></div>
          <div class="row" style="margin-top:14px"><button class="btn primary" id="pe-ok">Als Pose übernehmen</button>
            <button class="btn" id="pe-cancel">Abbrechen</button></div>
          <div class="hint">Übernehmen setzt ControlNet auf „Pose“ mit diesem Bild (Stärke ~0,7–0,9).</div>
        </div>
      </div>`);
    const c = $('#pe-c');
    const maxH = Math.min(window.innerHeight * .72, 720), maxW = Math.min(window.innerWidth * .55, 720);
    const s = Math.min(maxW / W, maxH / H);
    c.width = Math.round(W * s); c.height = Math.round(H * s);
    S.c = c; S.ctx = c.getContext('2d');
    if (S.bg) loadBg(S.bg);
    $$('[data-pre]', body).forEach(b => b.onclick = () => applyPreset(b.dataset.pre));
    $('#pe-add').onclick = () => {
      // neue Figur gleich groß wie die gewählte, dann alle nebeneinander verteilen
      const ref = S.people[S.sel];
      S.people.push(ref ? like('stehen', ref, .5) : person());
      layout(); S.sel = S.people.length - 1; draw();
    };
    $('#pe-mirror').onclick = () => { const p = S.people[S.sel]; if (p) { mirror(p); draw(); } };
    $('#pe-big').onclick = () => { scaleSel(1.1); };
    $('#pe-small').onclick = () => { scaleSel(1 / 1.1); };
    $('#pe-del').onclick = () => { if (S.people.length) { S.people.splice(S.sel, 1); S.sel = Math.max(0, S.sel - 1); draw(); } };
    $('#pe-bg').onclick = () => $('#pe-bgf').click();
    $('#pe-bgf').onchange = async e => { if (e.target.files[0]) { S.bg = await shrinkDataURL(await fileToDataURL(e.target.files[0]), 1024); loadBg(S.bg); } };
    $('#pe-bgx').onclick = () => { S.bg = null; S.bgImg = null; draw(); };
    $('#pe-bga').oninput = e => { S.bgAlpha = +e.target.value; draw(); };
    $('#pe-cancel').onclick = closeModal;
    $('#pe-ok').onclick = () => apply();
    c.onpointerdown = down; c.onpointermove = move; c.onpointerup = c.onpointerleave = () => { S.drag = null; };
    c.ondblclick = dbl;
    c.onwheel = e => { e.preventDefault(); scaleSel(e.deltaY < 0 ? 1.06 : 1 / 1.06); };
    draw();
  }

  function loadBg(src) { const im = new Image(); im.onload = () => { S.bgImg = im; draw(); }; im.src = src; }

  const pts = p => p.k.filter(Boolean);
  function center(p) { const q = pts(p); return [q.reduce((a, v) => a + v[0], 0) / q.length, q.reduce((a, v) => a + v[1], 0) / q.length]; }
  function shift(p, dx, dy) { p.k.forEach(v => { if (v) { v[0] += dx; v[1] += dy; } }); }
  function scale(p, f) { const [cx, cy] = center(p); p.k.forEach(v => { if (v) { v[0] = cx + (v[0] - cx) * f; v[1] = cy + (v[1] - cy) * f; } }); }
  function scaleSel(f) { const p = S.people[S.sel]; if (p) { scale(p, f); draw(); } }
  function mirror(p) {
    const [cx] = center(p);
    p.k.forEach(v => { if (v) v[0] = 2 * cx - v[0]; });
    // links/rechts tauschen, damit die Farben (= Körperseiten) stimmen
    [[2, 5], [3, 6], [4, 7], [8, 11], [9, 12], [10, 13], [14, 15], [16, 17]].forEach(([a, b]) => {
      [p.k[a], p.k[b]] = [p.k[b], p.k[a]];
      const ha = p.hidden.has(a), hb = p.hidden.has(b);
      p.hidden.delete(a); p.hidden.delete(b); if (ha) p.hidden.add(b); if (hb) p.hidden.add(a);
    });
  }
  function layout() {
    // Figuren gleichmäßig nebeneinander verteilen
    const n = S.people.length;
    S.people.forEach((p, i) => { const cx = p.k[1] ? p.k[1][0] : center(p)[0]; shift(p, (i + .5) / n - cx, 0); });
  }
  /* Größe einer Figur = Abstand Hals–Hüfte (bei allen Vorlagen 0,33) – erhobene Arme oder Knien verfälschen das nicht. */
  function sizeOf(p) {
    const n = p.k[1], hs = [p.k[8], p.k[11]].filter(Boolean);
    if (n && hs.length) return Math.max(.1, (hs.reduce((a, v) => a + v[1], 0) / hs.length - n[1]) / .33);
    const ys = pts(p).map(v => v[1]); return Math.max(.2, (Math.max(...ys) - Math.min(...ys)) / .95);
  }
  /* Neue Figur so hinlegen, dass ihr Hals dort sitzt, wo der Hals der alten saß. */
  function like(k, p, cx = null) {
    const np = person(k, cx ?? center(p)[0], sizeOf(p));
    if (p.k[1] && np.k[1]) shift(np, (cx == null ? p.k[1][0] : cx) - np.k[1][0], p.k[1][1] - np.k[1][1]);
    return np;
  }
  function applyPreset(k) {
    const p = S.people[S.sel];
    if (!p) { S.people.push(person(k)); S.sel = S.people.length - 1; return draw(); }
    const np = like(k, p);
    np.hidden = p.hidden;
    S.people[S.sel] = np;
    draw();
  }

  function toPx(v) { return [v[0] * S.c.width, v[1] * S.c.height]; }
  function hit(e) {
    const r = S.c.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    let best = null;
    S.people.forEach((p, pi) => p.k.forEach((v, ki) => {
      if (!v) return;
      const [px, py] = toPx(v), d = Math.hypot(px - x, py - y);
      if (d < 11 && (!best || d < best.d)) best = { pi, ki, d };
    }));
    return { x, y, best };
  }
  function down(e) {
    const { x, y, best } = hit(e);
    S.c.setPointerCapture(e.pointerId);
    if (best) { S.sel = best.pi; S.drag = { type: 'joint', ...best }; return draw(); }
    // sonst: nächste Figur (Abstand zum Schwerpunkt) verschieben
    let pi = -1, bd = 1e9;
    S.people.forEach((p, i) => {
      const q = pts(p).map(toPx), xs = q.map(v => v[0]), ys = q.map(v => v[1]);
      const inside = x > Math.min(...xs) - 20 && x < Math.max(...xs) + 20 && y > Math.min(...ys) - 20 && y < Math.max(...ys) + 20;
      const [cx, cy] = toPx(center(p)), d = Math.hypot(cx - x, cy - y);
      if (inside && d < bd) { bd = d; pi = i; }
    });
    if (pi >= 0) { S.sel = pi; S.drag = { type: 'person', pi, x, y }; }
    draw();
  }
  function move(e) {
    if (!S.drag) {
      const { best } = hit(e);
      S.c.style.cursor = best ? 'grab' : 'default';
      $('#pe-info').textContent = best ? NAMES[best.ki] + (S.people[best.pi].hidden.has(best.ki) ? ' (ausgeblendet)' : '') : '';
      return;
    }
    const r = S.c.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    if (S.drag.type === 'joint') {
      S.people[S.drag.pi].k[S.drag.ki] = [Math.max(0, Math.min(1, x / S.c.width)), Math.max(0, Math.min(1, y / S.c.height))];
    } else {
      shift(S.people[S.drag.pi], (x - S.drag.x) / S.c.width, (y - S.drag.y) / S.c.height);
      S.drag.x = x; S.drag.y = y;
    }
    draw();
  }
  function dbl(e) {
    const { best } = hit(e);
    if (!best) return;
    const h = S.people[best.pi].hidden;
    h.has(best.ki) ? h.delete(best.ki) : h.add(best.ki);
    draw();
  }

  /* OpenPose-Zeichnung (wie controlnet_aux): Gliedmaßen als Ellipsen mit 60 % Deckkraft, Gelenke als Punkte. */
  function render(ctx, w, h, people, { ghosts = false } = {}) {
    const sw = Math.max(2, 4 * Math.min(w, h) / 512), r = Math.max(2, 4 * Math.min(w, h) / 512);
    people.forEach(p => {
      const vis = i => p.k[i] && (ghosts || !p.hidden.has(i));
      LIMBS.forEach(([a, b], li) => {
        if (!vis(a) || !vis(b)) return;
        const [x1, y1] = [p.k[a][0] * w, p.k[a][1] * h], [x2, y2] = [p.k[b][0] * w, p.k[b][1] * h];
        const ghost = p.hidden.has(a) || p.hidden.has(b);
        ctx.save();
        ctx.globalAlpha = ghost ? .15 : .6;
        ctx.fillStyle = `rgb(${COLORS[li].join(',')})`;
        ctx.translate((x1 + x2) / 2, (y1 + y2) / 2);
        ctx.rotate(Math.atan2(y2 - y1, x2 - x1));
        ctx.beginPath(); ctx.ellipse(0, 0, Math.hypot(x2 - x1, y2 - y1) / 2, sw, 0, 0, Math.PI * 2); ctx.fill();
        ctx.restore();
      });
      p.k.forEach((v, i) => {
        if (!vis(i)) return;
        ctx.globalAlpha = p.hidden.has(i) ? .25 : 1;
        ctx.fillStyle = `rgb(${COLORS[i].join(',')})`;
        ctx.beginPath(); ctx.arc(v[0] * w, v[1] * h, r, 0, Math.PI * 2); ctx.fill();
      });
      ctx.globalAlpha = 1;
    });
  }

  function draw() {
    const { ctx, c } = S;
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, c.width, c.height);
    if (S.bgImg) { ctx.globalAlpha = S.bgAlpha; ctx.drawImage(S.bgImg, 0, 0, c.width, c.height); ctx.globalAlpha = 1; }
    render(ctx, c.width, c.height, S.people, { ghosts: true });
    // Auswahl + Griffe
    S.people.forEach((p, i) => {
      p.k.forEach(v => {
        if (!v) return;
        ctx.strokeStyle = i === S.sel ? '#fff' : 'rgba(255,255,255,.35)'; ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.arc(v[0] * c.width, v[1] * c.height, 7, 0, Math.PI * 2); ctx.stroke();
      });
    });
  }

  // Ausgabe in ~Halbauflösung, wie es OpenPose-Detektoren liefern; die Engine skaliert auf Bildgröße.
  // full = genau W×H (z. B. „Foto + Charakter“: Pose einer Person übernehmen)
  function poseImage(W, H, people, full = false) {
    const f = full ? 1 : 768 / Math.max(W, H), w = Math.round(W * f), h = Math.round(H * f);
    const out = document.createElement('canvas'); out.width = w; out.height = h;
    const ctx = out.getContext('2d');
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, w, h);
    render(ctx, w, h, people.map(p => ({ k: p.k, hidden: p.hidden instanceof Set ? p.hidden : new Set(p.hidden || []) })));
    return out.toDataURL('image/png');
  }

  /* Bildformat geändert, während die Pose aktiv ist: Pose neu einpassen und Steuerbild neu zeichnen,
     sonst streckt die Engine das alte Bild aufs neue Format. */
  const watched = new Set();
  function watch(id) {
    if (watched.has(id)) return;
    watched.add(id);
    const upd = () => {
      const g = GEN[id], ps = g?.pose;
      if (!ps || g.cn !== ps.cn) return;  // inzwischen anderes Steuerbild
      const [W, H] = dims(id);
      if (W === ps.cnW && H === ps.cnH) return;
      // immer von der gespeicherten Pose aus einpassen – mehrfaches Hin und Her lässt die Figur nicht schrumpfen
      g.cn = ps.cn = poseImage(W, H, refit(ps.people, ps.W, ps.H, W, H));
      Object.assign(ps, { cnW: W, cnH: H });
      renderCN(id);
    };
    [`#${id}-width`, `#${id}-height`].forEach(s => $(s)?.addEventListener('input', upd));
    [`#${id}-width`, `#${id}-height`].forEach(s => $(s)?.addEventListener('change', upd));
    $$(`#${id}-sizes button, #${id}-swap`).forEach(b => b.addEventListener('click', () => setTimeout(upd)));
  }

  function apply() {
    const id = S.id;
    GEN[id].cn = poseImage(S.W, S.H, S.people);
    GEN[id].pose = { people: S.people.map(p => ({ k: p.k, hidden: [...p.hidden] })), bg: S.bg, W: S.W, H: S.H, cn: GEN[id].cn, cnW: S.W, cnH: S.H };
    watch(id);
    $('#' + id + '-cn-type').value = 'openpose';
    $('#' + id + '-cn-pre').value = 'none';
    if (num(id + '-cn-scale') < .6) setNum(id + '-cn-scale', .8);
    const det = $('#' + id + '-cn-type').closest('details'); if (det) det.open = true;
    renderCN(id);
    closeModal();
    toast(`Pose übernommen (${S.people.length} Figur${S.people.length > 1 ? 'en' : ''}) – ControlNet steht auf „Pose“`, 'ok');
  }

  return { open, PRESETS, poseImage, watch };
})();
window.PoseEditor = PoseEditor;
