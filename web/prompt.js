/* WAI Studio – strukturierter Prompt: Kategorien, automatisches Sortieren, LoRA-Aktivierung.
   Läuft am PC und in der Handy-App (web/mobile/app.js); dort gibt es nur die Felder, nicht das ganze Panel. */
'use strict';

const PromptUI = (() => {
  const CATS = [
    { k: 'charakter', label: 'Charakter', ph: '1girl, solo, frieren' },
    { k: 'aussehen', label: 'Aussehen', ph: 'long white hair, twintails, green eyes, pointy ears' },
    { k: 'kleidung', label: 'Kleidung & Gegenstände', ph: 'white capelet, striped shirt, earrings, staff' },
    { k: 'ausdruck', label: 'Ausdruck', ph: 'smile, blush, closed eyes' },
    { k: 'pose', label: 'Pose & Aktion', ph: 'sitting, holding staff, arms behind back' },
    { k: 'kamera', label: 'Bildausschnitt & Blick', ph: 'upper body, looking at viewer, from side' },
    { k: 'ort', label: 'Ort & Hintergrund', ph: 'forest, cherry blossoms, detailed background' },
    { k: 'licht', label: 'Licht & Stimmung', ph: 'sunlight, sunset, dramatic lighting' },
    { k: 'stil', label: 'Stil', ph: 'watercolor (medium), anime coloring' },
    { k: 'sonstiges', label: 'Sonstiges', ph: 'alles andere' },
  ];
  const KEYS = CATS.map(c => c.k);
  const W = s => new RegExp(s, 'i');
  // Reihenfolge ist wichtig: spezifischere Regeln zuerst
  const RULES = [
    ['stil', W(String.raw`^(masterpiece|best quality|amazing quality|high quality|very aesthetic|aesthetic|absurdres|highres|newest|recent|score_\d|source_|rating_|official art|anime coloring|watercolor|oil painting|sketch|lineart|line art|monochrome|greyscale|manga|screentone|realistic|photorealistic|3d|chibi|pixel art|cel shading|flat colou?r|traditional media|retro artstyle|1990s|1980s|style|artist:|by )|\b(style|medium|artstyle|illustration|coloring|comic|4koma|signature|watermark|artist name|twitter username|patreon username|web address|dated|(english|japanese|chinese|korean) text|speech bubble|character name|copyright name|white border|black border|border|motion lines|parody|cover page|doujin cover|translated|commentary|logo|text|aesthetic|saturated|saturation|(high|low) contrast|colou?r palette|lineart|line art|shading|anime screencap|retro-futuristic)\b`)],
    ['charakter', W(String.raw`^(\d\+?(girl|boy|other)s?|solo|solo focus|multiple (girls|boys)|no humans|couple|group|original|yuri|yaoi|female|male|male focus|female focus|siblings|sisters|brothers|twins|virtual youtuber)$`)],
    // Figur (Serie), z. B. "rossi (arknights)" – aber nicht "bow (weapon)" o. ä.
    ['charakter', /\((?!medium|weapon|object|instrument|food|animal|plant|pattern|hairstyle|cosplay|style|mood|clothing|shape|creature|emblem|symbol|module|meme|artwork)[^():]*[a-z][^():]*\)\s*$/i],
    ['kamera', W(String.raw`\b(close-up|closeup|upper body|lower body|full body|cowboy shot|portrait|from (above|below|side|behind|front)|dynamic angle|low angle|high angle|pov|looking (at|away|back|up|down|to the side|ahead)|eye contact|dutch angle|wide shot|very wide shot|profile|straight-on|facing (viewer|away)|depth of field|blurry (background|foreground)|bokeh|foreshortening|out of frame|head tilt|split screen|multiple views|aerial|perspective|fisheye|composition|wide-angle|macro)\b`)],
    ['ausdruck', W(String.raw`\b(smile|smiling|grin|laugh(ing)?|blush(ing)?|open mouth|closed mouth|tears|crying|angry|anger|sad|surprised|shocked|expressionless|happy|pout(ing)?|frown(ing)?|smug|embarrassed|tongue( out)?|wink|closed eyes|half-closed eyes|scared|serious|annoyed|nervous|sweat(drop)?|parted lips|clenched teeth|teeth|furrowed brow|raised eyebrows?|light smile|evil smile|crazy|sleepy|bored|excited|determined|confused|wavy mouth|trembling|crying with eyes open|naughty face|light blush|sparkling eyes|happy tears|:d|:o|:3|;d|;\)|>_<|\^_\^|o_o|=_=)\b|^[:;>=][a-z_<>()3^]+$|^\^+$|^\^ \^$|^\?+$|^!+$`)],
    ['pose', W(String.raw`\b(sitting|seiza|standing|lying|kneeling|squatting|crouching|walking|running|jumping|flying|floating|falling|leaning( forward| back)?|bent over|arms? (up|behind|crossed|raised|at sides)|arm support|crossed arms|hands? (on|up|in|together|behind|between|over)|hand on|holding|reaching|stretching|pointing|waving|peace sign|v sign|salute|thumbs up|crossed legs|legs (up|apart|together|crossed)|knees up|spread|on back|on stomach|on side|fighting stance|dancing|sleeping|eating|drinking|reading|writing|singing|playing|hug(ging)?|kiss(ing)?|carrying|riding|swimming|bathing|wading|dynamic pose|action|attacking|casting|fighting|t-pose|contrapposto|head rest|chin rest|own hands together|outstretched|leg up|wariza|mouth hold|^v$|hand up|arm up|selfie|stretch|yawning|praying|clenched hands?|fist|paw pose|claw pose|heart hands|finger to mouth|index finger raised|looking at phone)\b`)],
    ['kleidung', W(String.raw`\b(dress|shirt|t-shirt|blouse|skirt|uniform|jacket|coat|cloak|cape|capelet|hood|hoodie|hooded|pants|trousers|shorts|jeans|socks|thighhighs|kneehighs|pantyhose|legwear|stockings|boots|shoes|footwear|sandals|heels|slippers|gloves|mittens|hat|cap|beret|helmet|bow|ribbon|hair ornament|hairclip|hair clip|hairband|headband|headwear|headpiece|headphones|crown|tiara|earrings?|rings?|necklace|pendant|choker|jewelry|bracelet|ring|glasses|eyewear|sunglasses|goggles|mask|scarf|tie|necktie|bowtie|bikini|swimsuit|leotard|armor|armour|apron|kimono|yukata|hakama|sweater|cardigan|vest|corset|belt|pouch|strap|bag|backpack|sleeves|sleeveless|collar|frills|frilled|lace|bodysuit|underwear|bra|panties|lingerie|nude|naked|topless|clothes|clothing|outfit|costume|serafuku|blazer|camisole|gown|robe|holster|sash|veil|maid|nurse|witch|cosplay|buttons|double-breasted|zipper|pocket|cuffs|wrist|ankle|garter|harness|tabard|pauldrons?|gauntlets?|weapon|sword|katana|staff|wand|gun|rifle|bow \(weapon\)|spear|axe|shield|book|umbrella|phone|cup|flower in hair|hair flower|hair bow|hair ribbon|alternate costume|print|miniskirt|microskirt|pleated|sundress|overalls|brooch|pin|badge|headset|earpiece|magical girl|idol|cheerleader|thighhigh|thigh strap|wristband|armband|arm warmers|leg warmers|detached sleeves|neckerchief|sailor collar|hair tie|scrunchie|hair stick|hairpin|epaulettes?|medal|amulet|talisman|mantle|poncho|parka|tunic|shawl|stole|obi|haori|cheongsam|china dress|qipao|hanfu|tuxedo|suit|crop top|tank top|tube top|halterneck|off-shoulder|off shoulder|turtleneck|bunny suit|fishnets|leggings|tights|loafers|sneakers|mary janes|bandeau|bloomers|sarong|pareo|chain|bell|tassel|feather hair ornament|emblem|insignia|wristwatch|watch|ascot|fur trim|fur-trimmed|strapless|highleg|denim|suspenders|eyepatch|headgear|piercing|ear piercing|gem|gemstone|jewel|stuffed toys?|stuffed animals?|plush(ies?)?|cellphone|smartphone|bottle|military uniform|military hat|bandana|bandaid|cross necklace|lanyard|dog tags|name tag|shoulder armor|knee pads|elbow gloves|fingerless gloves|detached collar|bowtie|neck bell|hair bobbles|hair beads|hairpin|food in mouth)\b`)],
    ['aussehen', W(String.raw`\b(hair|eyes|eye|pupils|iris|skin|tan|tanned|dark-skinned|pale|ears|tail|wings|horns?|halo|breasts|chest|flat chest|tall|short|petite|muscular|abs|freckles|mole|fang|fangs|elf|animal ears|kemonomimi|bangs|sidelocks|ponytail|twintails|braid|braids|bun|ahoge|drill|side up|two side up|hair intakes|odango|lips|eyelashes|eyebrows|makeup|lipstick|nail|nails|heterochromia|body|thighs|curvy|slim|plump|young|mature|old|aged|loli|shota|androgynous|bob cut|hime cut|ringlets|forehead|scar|tattoo|bandage|glowing eyes|slit pupils|catgirl|foxgirl|wolf girl|kitsune|demon|angel|vampire|robot|android|mecha|monster girl|collarbone|bare shoulders|bare arms|fingernails|animal ear fluff|facial mark|alternate hairstyle|animal hands|animal nose|animal feet|bun cover|dragon (girl|boy)|colored (extremities|skin|tips)|scales|cat girl|cat boy|dog boy|fox boy|wolf boy|fox girl|horse girl|dog girl|furry|bandages|wet|beard|mustache|stubble|whisker markings|pointy ears|hair between eyes|blunt bangs|swept bangs|parted bangs|asymmetrical bangs|multicolored hair|streaked hair|gradient hair|colored inner hair|eyeshadow|eyeliner|blood on face)\b`)],
    ['ort', W(String.raw`\b(background|outdoors|indoors|forest|woods|city|cityscape|street|road|town|village|beach|ocean|sea|shore|sky|cloud|clouds|room|bedroom|classroom|school|park|garden|field|meadow|mountain|hill|river|lake|pond|water|waterfall|snow|rain|cafe|restaurant|shop|store|castle|palace|ruins|space|stars|starry|moon|tree|trees|flower|flowers|cherry blossoms|petals|grass|building|window|bed|chair|couch|sofa|table|desk|train|car|bus|stage|library|kitchen|bathroom|bath|onsen|pool|desert|cave|dungeon|temple|shrine|church|bridge|rooftop|alley|scenery|landscape|nature|horizon|sunflower|leaves|autumn|winter|summer|spring|fantasy|sci-fi|cyberpunk|interior|office|hallway|corridor|stairs|balcony|fence|lantern|campfire|fireworks|pillow|curtains|food|fruit|rose|bird|leaf|animal|cat|dog|plant|feathers|bug|butterfly|fire|creature|cushion|blanket|bookshelf|shelf|mirror|lamp|clock|vase|potted plant|cake|candy|dessert|drink|bread|sky|sunlight through|wall|floor|door|tatami|futon|vehicle|carpet|rug|tiles|night sky|moonlight scene|environment|claw machine|crane game|arcade|neon signs?|machine)\b`)],
    ['licht', W(String.raw`(sun|moon|star|candle|fire|day|back|side|rim|soft|hard|natural|ambient|neon)light(ing)?\b|\b(light|lighting|lit|shadow|shadows|glow|glowing|sunset|sunrise|dusk|dawn|twilight|backlight(ing)?|rim light|bloom|lens flare|light rays|sunbeam|god rays|dark|darkness|night|evening|day|daytime|morning|golden hour|neon|cinematic|atmospheric|moody|dramatic|soft|warm|cold|colorful|vibrant|pastel|chromatic aberration|film grain|bokeh|reflections?|highlights)\b`)],
  ];

  // ------------------------------------------------------------ Tags
  /* Tags mit Position: [{text, start, end}]. Komma/Zeilenumbruch trennt nur außerhalb von Klammern; escapte
     Klammern „\(“ zählen nicht. Bleibt eine „(“ offen (Smiley „>:(“, halb getippt), gilt sie als normales Zeichen –
     sonst würde sie den ganzen Rest des Prompts verschlucken. */
  const EMPTY = /[ \t]*(,|\n|$)/y;
  function spans(text) {
    const v = String(text || ''), lit = new Set();
    for (;;) {
      const out = [], open = []; let s = 0;
      for (let i = 0; i <= v.length; i++) {
        const ch = v[i];
        if (!lit.has(i) && v[i - 1] !== '\\') {
          // „(“ direkt vor Komma/Ende öffnet keine Gruppe (Smiley wie „:(“)
          if (ch === '(' && !(EMPTY.lastIndex = i + 1, EMPTY.test(v))) open.push(i);
          else if (ch === ')' && open.length) open.pop();
        }
        if (i === v.length || ((ch === ',' || ch === '\n') && !open.length)) {
          const raw = v.slice(s, i), lead = raw.length - raw.trimStart().length, t = raw.trim();
          if (t) out.push({ text: t, start: s + lead, end: s + lead + t.length });
          s = i + 1;
        }
      }
      if (!open.length) return out;
      lit.add(open[0]);  // äußerste offene Klammer als Zeichen werten und neu trennen
    }
  }
  const split = text => spans(text).map(t => t.text.replace(/\s+/g, ' '));

  /* Text in einem Feld ersetzen. Hat das Feld den Fokus, über execCommand – dann bleibt Strg+Z (nativ) erhalten.
     true = es wurde ein (echtes) input-Ereignis ausgelöst; false = Wert direkt gesetzt, kein Ereignis. */
  let editing = false;
  function edit(ta, a, b, text, native = true) {
    const want = ta.value.slice(0, a) + text + ta.value.slice(b);
    if (want === ta.value) return false;
    if (native && !editing && document.activeElement === ta && typeof document.execCommand === 'function') {
      editing = true;
      let ok = false;
      try { ta.setSelectionRange(a, b); ok = document.execCommand(text ? 'insertText' : 'delete', false, text); } catch { ok = false; } finally { editing = false; }
      if (ok) { if (ta.value !== want) ta.value = want; return true; }
    }
    ta.value = want;
    return false;
  }
  /* Ganzen Wert ersetzen – nur der geänderte Abschnitt wird ausgetauscht (kleiner Rückgängig-Schritt). */
  function replace(ta, value, native = true) {
    const v = ta.value;
    if (v === value) return false;
    let p = 0, q = 0;
    while (p < v.length && p < value.length && v[p] === value[p]) p++;
    while (q < v.length - p && q < value.length - p && v[v.length - 1 - q] === value[value.length - 1 - q]) q++;
    return edit(ta, p, v.length - q, value.slice(p, value.length - q), native);
  }
  // Vergleichsform eines Tags: ohne Gewichtung/Klammern, "_" = Leerzeichen → "(blue eyes:1.2)" == "((blue_eyes))"
  const norm = t => {
    let s = String(t).toLowerCase().replace(/_/g, ' ').trim(), prev;
    do {
      prev = s;
      s = s.replace(/^\((.*):\s*-?[\d.]+\)$/, '$1').replace(/^\((.*)\)$/, '$1').replace(/^\[(.*)\]$/, '$1').trim();
    } while (s !== prev);
    return s.replace(/\\([()])/g, '$1').replace(/\s+/g, ' ');
  };

  // Darf mehrfach vorkommen: BREAK-Trenner und Wildcards {a|b}
  const repeatable = t => /^BREAK$/.test(t.trim()) || /[{}|]/.test(t);

  let CHARS = new Set(), chars = null;
  const loadChars = () => chars = chars || fetch('/api/tags/characters').then(r => r.json()).then(l => { CHARS = new Set(l); })
    .catch(() => { chars = null; });  // Handy vor der Anmeldung: später noch einmal
  loadChars();

  function classify(tag, triggers = []) {
    const n = norm(tag);
    if (triggers.some(t => norm(t) === n) || CHARS.has(n)) return 'charakter';
    // Bracket-escaped Tags ("rossi \(arknights\)") sind fast immer Figuren – vor Kleidung prüfen
    for (const [k, re] of RULES) if (re.test(n)) return k;
    return 'sonstiges';
  }

  function sort(text, { triggers = [], keys = KEYS, fallback } = {}) {
    const f = {};
    keys.forEach(k => f[k] = []);
    const seen = new Set();
    split(text).forEach(t => {
      if (!repeatable(t)) { if (seen.has(norm(t))) return; seen.add(norm(t)); }
      let k = classify(t, triggers);
      if (!keys.includes(k)) k = fallback || keys[keys.length - 1];
      f[k].push(t);
    });
    Object.keys(f).forEach(k => f[k] = f[k].join(', '));
    return f;
  }

  /* Wie sort, aber Tags, die keine Regel kennt, bleiben in ihrem bisherigen Feld (statt „Sonstiges“). */
  function sortFields(fields, { triggers = [], keys = KEYS } = {}) {
    const f = {}, seen = new Set();
    keys.forEach(k => f[k] = []);
    keys.forEach(src => split(fields[src] || '').forEach(t => {
      if (!repeatable(t)) { if (seen.has(norm(t))) return; seen.add(norm(t)); }
      let k = classify(t, triggers);
      if (k === 'sonstiges' || !keys.includes(k)) k = src;
      f[k].push(t);
    }));
    Object.keys(f).forEach(k => f[k] = f[k].join(', '));
    return f;
  }

  /* Abgeschlossene Tags (Cursor nicht darin) eines Feldes in ihre Kategorie verschieben, wenn die eindeutig ist.
     Gibt die Zielfelder zurück. Unbekannte Tags („Sonstiges“) bleiben, wo sie getippt wurden. */
  function autoMove(ta, { all = false } = {}) {
    const grid = ta?.closest?.('.pgrid'), src = ta?.dataset?.k;
    if (!grid || !src) return [];
    const id = grid.id.replace(/-pgrid$/, ''), caret = all ? -1 : ta.selectionStart;
    const triggers = triggersOf(id), moves = [];
    spans(ta.value).forEach(sp => {
      if (caret >= sp.start && caret <= sp.end) return;     // daran wird gerade getippt
      if (repeatable(sp.text) || /^</.test(sp.text)) return; // BREAK, Wildcards, <lora:…>
      const k = classify(sp.text, triggers);
      if (k === 'sonstiges' || k === src) return;
      const dst = grid.querySelector(`textarea[data-k="${k}"]`);
      if (dst) moves.push({ sp, dst });
    });
    if (!moves.length) return [];
    // Feld aus den verbleibenden Tags neu zusammensetzen; was hinter dem letzten Tag steht („,“ gerade getippt)
    // bleibt, damit das nächste getippte Leerzeichen kein doppeltes ergibt
    const old = ta.value, all_ = spans(old), gone = new Set(moves.map(m => m.sp.start));
    const keep = all_.filter(sp => !gone.has(sp.start)), last = all_[all_.length - 1];
    let tail = old.slice(last.end);
    if (!keep.length) tail = tail.replace(/^\s*,\s*/, '');
    let v = '', pos = null;
    keep.forEach((sp, i) => {
      if (i) v += ', ';
      if (caret >= sp.start && caret <= sp.end) pos = v.length + (caret - sp.start);
      v += sp.text;
    });
    if (pos === null) pos = v.length + Math.max(0, Math.min(tail.length, caret - last.end));
    v += tail;
    replace(ta, v);
    if (document.activeElement === ta) ta.setSelectionRange(pos, pos);
    const dsts = new Set();
    moves.forEach(({ sp, dst }) => {
      const have = new Set(split(dst.value).map(norm));
      if (!have.has(norm(sp.text))) dst.value = (dst.value.trim() ? dst.value.trim().replace(/,$/, '') + ', ' : '') + sp.text;
      dsts.add(dst);
    });
    dsts.forEach(dst => {
      autoGrow(dst);
      dst.dispatchEvent(new Event('input', { bubbles: true }));
      const lab = dst.closest('.pfield');
      if (lab) { lab.classList.remove('flash'); void lab.offsetWidth; lab.classList.add('flash'); }
    });
    ta.dispatchEvent(new Event('input', { bubbles: true }));
    return [...dsts];
  }

  const join = (fields, keys = KEYS) => keys.map(k => (fields[k] || '').trim().replace(/^,|,$/g, '').trim()).filter(Boolean).join(', ');

  // ------------------------------------------------------------ Felder im DOM
  function fieldsHTML(id, keys = KEYS) {
    return `<div class="pgrid" id="${id}-pgrid">${keys.map(k => {
      const c = CATS.find(x => x.k === k);
      return `<label class="pfield"><span>${c.label}</span><textarea rows="1" data-k="${k}" id="${id}-f-${k}" placeholder="${esc(c.ph)}"></textarea></label>`;
    }).join('')}</div>`;
  }
  function autoGrow(ta) {
    ta.closest('.pfield')?.classList.toggle('filled', !!ta.value.trim());
    if (!ta.offsetWidth) return;  // unsichtbar (anderer Bereich/Tab): Höhe wäre falsch → beim Sichtbarwerden (s. u.)
    ta.style.height = 'auto';
    const h = ta.scrollHeight + 2;
    ta.style.height = Math.min(420, h) + 'px';
    ta.style.overflowY = h > 420 ? 'auto' : 'hidden';  // sehr lange Felder: scrollbar statt abgeschnitten
    if (ta._hl) paintHL(ta);
  }
  /* ------------------------------------------------------------ Suche in den Tags
     Ein Textfeld kann einzelne Wörter nicht einfärben: hinter jedes Feld kommt eine Kopie des Textes mit <mark>,
     das Feld selbst wird durchsichtig. Leerzeichen und _ gelten als gleich („long_hair“ findet „long hair“). */
  const hlQuery = {};
  const hlRegex = q => q ? new RegExp(q.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/[ _]+/g, '[ _]+'), 'gi') : null;
  function hlWrap(ta) {
    if (ta._hl) return ta._hl;
    const w = document.createElement('div'); w.className = 'hlwrap';
    const b = document.createElement('div'); b.className = 'hlback'; b.setAttribute('aria-hidden', 'true');
    ta.before(w); w.append(b, ta);
    ta.addEventListener('scroll', () => { b.scrollTop = ta.scrollTop; });
    ta.addEventListener('input', () => { if (hlQuery[ta._hlId] && ta.closest(`#${ta._hlId}-pgrid`) || ta.id === `${ta._hlId}-prompt`) searchAll(ta._hlId); else paintHL(ta); });
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(() => ta._hl && paintHL(ta)).observe(ta);  // Freitext lässt sich größer ziehen
    return ta._hl = b;
  }
  /* Tags der aktiven LoRAs: Trigger (kräftig) und mit der LoRA eingefügtes Aussehen (dezent) */
  // Eine Farbe pro LoRA (Reihenfolge der LoRA-Liste); Orange bleibt der Suche vorbehalten
  const LORA_COLORS = ['#a78bfa', '#38bdf8', '#4ade80', '#f472b6', '#f87171', '#a3e635', '#22d3ee', '#e879f9'];
  const loraColor = i => LORA_COLORS[i % LORA_COLORS.length];
  /* Tag → [Nummer der LoRA, 1 = Trigger / 2 = mit eingefügt]; gehört ein Tag zu mehreren LoRAs, zählt die erste */
  function loraSets(id) {
    const map = new Map();
    (window.GEN?.[id]?.loras || []).forEach((l, i) => {
      (l.trigger || []).forEach(t => { const k = norm(t); if (!map.has(k)) map.set(k, [i, 1]); });
      (l.inserted || []).forEach(t => { const k = norm(t); if (!map.has(k)) map.set(k, [i, 2]); });
    });
    return map;
  }
  function paintHL(ta) {
    const b = ta._hl, v = ta.value, re = hlRegex(hlQuery[ta._hlId] || '');
    const cls = new Int16Array(v.length), mi = new Int32Array(v.length).fill(-1);  // cls: LoRA-Nr.·2 + Art, 0 = keine
    const map = loraSets(ta._hlId);
    let lt = 0, n = 0;
    if (map.size) for (const sp of spans(v)) {
      const hit = map.get(norm(sp.text));
      if (hit) { lt++; cls.fill(hit[0] * 2 + hit[1], sp.start, sp.end); }
    }
    if (re && re.source) for (const m of v.matchAll(re)) { if (!m[0]) break; mi.fill(n++, m.index, m.index + m[0].length); }
    // gleich markierte Stücke zusammenfassen; ein Treffer über eine LoRA-Grenze hinweg behält seine Nummer (data-i)
    let html = '';
    for (let i = 0; i < v.length;) {
      let j = i + 1;
      while (j < v.length && cls[j] === cls[i] && mi[j] === mi[i]) j++;
      let t = esc(v.slice(i, j));
      if (mi[i] >= 0) t = `<mark data-i="${mi[i]}">${t}</mark>`;
      if (cls[i]) t = `<span class="${cls[i] % 2 ? 'lt-trig' : 'lt-look'}" style="--lc:${loraColor((cls[i] - 1) >> 1)}">${t}</span>`;
      html += t; i = j;
    }
    ta._ltN = lt;
    const cs = getComputedStyle(ta);  // gleiche Schrift und Abstände, sonst liegen die Markierungen daneben
    for (const k of ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'borderTopWidth', 'borderLeftWidth', 'borderRightWidth', 'borderBottomWidth']) b.style[k] = cs[k];
    b.style.width = ta.clientWidth + parseFloat(cs.borderLeftWidth) + parseFloat(cs.borderRightWidth) + 'px';  // ohne Scrollbalken-Breite
    b.innerHTML = html + '\n';  // letzte Zeile mitzählen, sonst verrutscht sie
    b.style.height = ta.offsetHeight + 'px'; b.scrollTop = ta.scrollTop;
    b.style.display = ta.offsetParent ? '' : 'none';  // ausgeblendetes Feld (z. B. Freitext im Felder-Modus): Kopie auch weg, sonst bleibt ein dunkler Fleck
    ta._hlN = n;
    (ta.closest('.pfield') || ta.parentElement).classList.toggle('hl-hit', n > 0);
    return n;
  }
  function searchAll(id) {
    const tas = [...$$(`#${id}-pgrid textarea`), $(`#${id}-prompt`)].filter(Boolean);
    tas.forEach(ta => { ta._hlId = id; hlWrap(ta); });
    const q = hlQuery[id] || '';
    let n = 0, f = 0, lt = 0;
    tas.forEach(ta => { const k = paintHL(ta); if (ta.offsetParent) { n += k; lt += ta._ltN; if (k) f++; } });  // ausgeblendeter Modus zählt nicht
    $(`#${id}-ltleg`)?.classList.toggle('hidden', !lt);
    const out = $(`#${id}-psearch-n`);
    if (out) out.textContent = !q.trim() ? '' : n ? `${n} Treffer${f > 1 ? ` in ${f} Feldern` : ''} · Enter: springen` : 'nichts gefunden';
    $(`#${id}-psearch`)?.classList.toggle('none', !!q.trim() && !n);
    return tas;
  }
  /* Enter: nächsten Treffer im Feld markieren (ohne den Fokus aus der Suche zu nehmen, wenn möglich) */
  function nextHit(id, back) {
    const re = hlRegex(hlQuery[id] || ''); if (!re) return;
    const hits = [];
    searchAll(id).filter(ta => !ta.classList.contains('hidden') && ta.offsetParent).forEach(ta => {
      for (const m of ta.value.matchAll(re)) if (m[0]) hits.push([ta, m.index, m.index + m[0].length]);
    });
    if (!hits.length) return;
    const st = hlQuery['_pos' + id] = ((hlQuery['_pos' + id] ?? -1) + (back ? -1 : 1) + hits.length) % hits.length;
    const [ta, a, z] = hits[st];
    $$(`#${id}-pgrid .hlback mark.cur, .hlwrap mark.cur`).forEach(m => m.classList.remove('cur'));
    const idx = hits.filter(h => h[0] === ta).findIndex(h => h[1] === a);
    const pieces = ta._hl.querySelectorAll(`mark[data-i="${idx}"]`), mk = pieces[0];
    pieces.forEach(m => m.classList.add('cur'));
    if (mk && ta.scrollHeight > ta.clientHeight) {  // langes Feld: Treffer in die Mitte scrollen
      ta.scrollTop = Math.max(0, mk.offsetTop - ta.clientHeight / 2); ta._hl.scrollTop = ta.scrollTop;
    }
    ta.closest('.pfield, .hlwrap')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    ta.setSelectionRange(a, z);  // so steht der Cursor schon richtig, wenn man ins Feld klickt
    $(`#${id}-psearch-n`).textContent = `${st + 1} / ${hits.length} · ⇧+Enter zurück`;
  }
  // Höhe neu berechnen, sobald ein Feld sichtbar wird oder seine Breite sich ändert (Fenstergröße, Bereichswechsel) –
  // sonst bleibt die beim Start im Verborgenen berechnete Höhe stehen und der Text wird abgeschnitten
  const growObs = typeof ResizeObserver !== 'undefined' && new ResizeObserver(entries => entries.forEach(e => {
    const w = Math.round(e.contentRect.width);  // 0 = gerade unsichtbar geworden → beim Wiedererscheinen neu messen
    if (e.target._w !== w) { e.target._w = w; if (w) autoGrow(e.target); }
  }));
  const observed = new Set();
  function bindFields(id, onChange) {
    // Felder, die inzwischen ersetzt wurden (Comic-Panel gewechselt, Dialog zu), nicht weiter beobachten
    observed.forEach(ta => { if (!ta.isConnected) { growObs.unobserve(ta); observed.delete(ta); } });
    $$(`#${id}-pgrid textarea`).forEach(ta => {
      ta.addEventListener('input', () => { autoGrow(ta); onChange && onChange(); });
      autoGrow(ta);
      if (growObs && !observed.has(ta)) { growObs.observe(ta); observed.add(ta); }
    });
  }
  function read(id) {
    const f = {};
    $$(`#${id}-pgrid textarea`).forEach(ta => f[ta.dataset.k] = ta.value);
    return f;
  }
  function write(id, fields) {
    $$(`#${id}-pgrid textarea`).forEach(ta => { ta.value = fields[ta.dataset.k] || ''; autoGrow(ta); });
  }
  const fieldKeys = id => $$(`#${id}-pgrid textarea`).map(ta => ta.dataset.k);

  // ------------------------------------------------------------ Panel mit Modus-Umschalter (Prompt-Studios)
  function panelHTML(id) {
    return `<div class="prow ptools">
        <div class="seg mini" id="${id}-pmode" title="Felder: Tags nach Kategorien sortiert · Freitext: alles in einem Feld"><button data-m="struct" class="active">Felder</button><button data-m="free">Freitext</button></div>
        <button class="btn small" id="${id}-psort" title="Tags automatisch den Kategorien zuordnen">⇅ Sortieren</button>
        <button class="btn small" data-char="${id}" title="Charakter-Bibliothek: Figur einsetzen oder speichern">👤 Charakter</button>
        <button class="btn small" data-de="${id}" title="Auf Deutsch beschreiben und als Tags einfügen">🇩🇪 → Tags</button>
        <button class="btn small" data-booru="${id}" title="Tags aus einem Bild erkennen (lokaler Tagger) oder von Danbooru, AIBooru, Safebooru, Gelbooru bzw. aus einer kopierten Liste übernehmen">⇩ Import</button>
        <button class="btn small ghost" id="${id}-pclear" title="Alle Prompt-Felder leeren" aria-label="Leeren">✕</button></div>
      <div class="psearch"><input id="${id}-psearch" type="search" autocomplete="off" spellcheck="false" placeholder="🔍 In den Tags suchen – Treffer werden markiert"><span class="hint" id="${id}-psearch-n"></span>
        <span class="lt-legend hidden" id="${id}-ltleg" title="Tags deiner aktiven LoRAs – jede LoRA hat ihre Farbe (Streifen am LoRA-Eintrag)"><span class="lt-trig" style="--lc:#9aa0b4">Trigger</span><span class="lt-look" style="--lc:#9aa0b4">Aussehen</span><span>Farbe = LoRA</span></span></div>
      ${fieldsHTML(id, KEYS)}
      <textarea id="${id}-prompt" rows="5" class="hidden" placeholder="1girl, solo, long silver hair, school uniform, cherry blossoms, smile"></textarea>
      <div class="hint">Tippen zeigt passende Tags – auch auf Deutsch („rote Ha…“) · ↑↓ + Enter · Tags springen nach dem Komma in ihr Feld · Gewichtung: Cursor in einen Tag setzen → Leiste oben rechts oder Strg+↑/↓ · keine doppelten Tags · Wildcards {rot|blau}</div>`;
  }
  const mode = id => ($(`#${id}-pmode .active`)?.dataset.m) || 'struct';
  function setMode(id, m) {
    if (mode(id) === m) return;
    if (m === 'free') $(`#${id}-prompt`).value = join(read(id));
    else { write(id, sort($(`#${id}-prompt`).value, { triggers: triggersOf(id) })); refine(id); }
    $$(`#${id}-pmode button`).forEach(b => b.classList.toggle('active', b.dataset.m === m));
    $(`#${id}-pgrid`).classList.toggle('hidden', m === 'free');
    if (id in hlQuery) requestAnimationFrame(() => searchAll(id));  // Kopien an den Wechsel anpassen
    $(`#${id}-prompt`).classList.toggle('hidden', m !== 'free');
  }
  function bindPanel(id) {
    bindFields(id);
    $$(`#${id}-pmode button`).forEach(b => b.onclick = () => setMode(id, b.dataset.m));
    $(`#${id}-psort`).onclick = () => {
      if (mode(id) === 'free') { setMode(id, 'struct'); write(id, sort(join(read(id)), { triggers: triggersOf(id) })); }
      else write(id, sortFields(read(id), { triggers: triggersOf(id), keys: fieldKeys(id) }));
      refine(id).then(n => toast('Prompt nach Kategorien sortiert' + (n ? ` (${n} über die Tag-Datenbank zugeordnet)` : ''), 'ok'));
    };
    $(`#${id}-pclear`).onclick = async () => {
      const keep = loraSets(id), tas = mode(id) === 'free' ? [$(`#${id}-prompt`)] : $$(`#${id}-pgrid textarea`);
      const n = tas.reduce((s, ta) => s + spans(ta.value).filter(sp => keep.has(norm(sp.text))).length, 0);
      if (!await ask(n ? `Prompt leeren?\nDie ${n} Tags der aktiven LoRAs (farbig markiert) bleiben stehen.` : 'Prompt leeren?', { ok: 'Leeren', danger: true })) return;
      // LoRA-Trigger und von LoRAs eingefügte Tags bleiben – sie gehören zur LoRA, nicht zum eigenen Prompt
      const ac = typeof TagAC !== 'undefined' ? TagAC : null;  // keine Tag-Vorschläge für die stehengebliebenen Tags
      if (ac) ac.mute = true;
      try {
        tas.forEach(ta => {
          const v = spans(ta.value).filter(sp => keep.has(norm(sp.text))).map(sp => sp.text).join(', ');
          if (v !== ta.value) { ta.value = v; ta.dispatchEvent(new Event('input', { bubbles: true })); }
        });
      } finally { if (ac) ac.mute = false; }
    };
    const sIn = $(`#${id}-psearch`);
    if (sIn) {
      sIn.oninput = () => { hlQuery[id] = sIn.value; delete hlQuery['_pos' + id]; searchAll(id); };
      sIn.onkeydown = e => {
        if (e.key === 'Enter') { e.preventDefault(); nextHit(id, e.shiftKey); }
        else if (e.key === 'Escape' && sIn.value) { e.stopPropagation(); sIn.value = ''; sIn.oninput(); }
      };
    }
    searchAll(id);  // LoRA-Tags von Anfang an hervorheben (nicht erst nach einer Suche)
  }
  /* Was die Regeln nicht kennen („Sonstiges“), in der Danbooru-Tagliste nachschlagen: Figuren/Serien → Charakter,
     Künstler/Meta → Stil. Gibt die Zahl verschobener Tags zurück. */
  const DB_KEY = { character: 'charakter', copyright: 'charakter', artist: 'stil', meta: 'stil' };
  async function refine(id) {
    const keys = fieldKeys(id), f = read(id), rest = split(f.sonstiges || '');
    if (!rest.length || !keys.includes('sonstiges')) return 0;
    let cats;
    try {
      const r = await fetch('/api/tags/categories', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tags: rest.map(norm) }) });
      if (!r.ok) return 0;
      cats = await r.json();
    } catch { return 0; }
    const now = read(id);
    if (now.sonstiges !== f.sonstiges) return 0;  // inzwischen weitergetippt → nichts verschieben
    const stay = [], moved = {};
    rest.forEach(t => {
      const k = DB_KEY[cats[norm(t)]];
      if (k && keys.includes(k)) (moved[k] = moved[k] || []).push(t); else stay.push(t);
    });
    const n = rest.length - stay.length;
    if (!n) return 0;
    Object.entries(moved).forEach(([k, ts]) => { now[k] = [now[k], ...ts].filter(x => (x || '').trim()).join(', '); });
    now.sonstiges = stay.join(', ');
    write(id, now);
    return n;
  }
  const triggersOf = id => (window.GEN?.[id]?.loras || []).flatMap(l => l.trigger || []);
  const get = id => mode(id) === 'free' ? $(`#${id}-prompt`).value.trim() : join(read(id));
  function setText(id, text) {
    if (mode(id) === 'free') $(`#${id}-prompt`).value = text;
    else write(id, sort(text, { triggers: triggersOf(id) }));
  }
  function state(id) { return { mode: mode(id), fields: read(id), text: $(`#${id}-prompt`)?.value || '' }; }
  function restore(id, st) {
    if (!st) return;
    setMode(id, st.mode || 'struct');
    if ((st.mode || 'struct') === 'struct') write(id, st.fields || {});
    else $(`#${id}-prompt`).value = st.text || '';
  }

  // ------------------------------------------------------------ Tags einfügen / entfernen
  /* Fügt Tags in die passenden Felder ein; gibt die tatsächlich eingefügten Tags zurück. */
  function addTags(id, tags, { triggers = [], forceKey = null } = {}) {
    tags = tags.map(escapeTagParens).filter(Boolean);
    const free = $(`#${id}-prompt`) && mode(id) === 'free';
    const keys = fieldKeys(id);
    const have = new Set(split(free ? $(`#${id}-prompt`).value : join(read(id))).map(norm));
    const added = [];
    tags.forEach(t => {
      if (have.has(norm(t))) return;
      have.add(norm(t)); added.push(t);
      if (free) {
        const ta = $(`#${id}-prompt`);
        ta.value = (ta.value.trim() ? ta.value.trim().replace(/,$/, '') + ', ' : '') + t;
        return;
      }
      let k = forceKey && keys.includes(forceKey) ? forceKey : classify(t, triggers);
      if (!keys.includes(k)) k = keys.includes('sonstiges') ? 'sonstiges' : keys[0];
      const ta = $(`#${id}-f-${k}`);
      if (!ta) return;
      ta.value = (ta.value.trim() ? ta.value.trim().replace(/,$/, '') + ', ' : '') + t;
      autoGrow(ta);
    });
    return added;
  }
  function removeTags(id, tags) {
    const rm = new Set(tags.map(norm));
    const strip = text => split(text).filter(t => !rm.has(norm(t))).join(', ');
    if ($(`#${id}-prompt`) && mode(id) === 'free') $(`#${id}-prompt`).value = strip($(`#${id}-prompt`).value);
    else $$(`#${id}-pgrid textarea`).forEach(ta => { ta.value = strip(ta.value); autoGrow(ta); });
  }

  // Figuren, die das Modell schon über ihren Danbooru-Tag kennt (z. B. "frieren")
  const knownChars = text => split(text || '').filter(t => CHARS.has(norm(t)));
  /* Textfelder der Bereiche: LoRA-Tags dort genauso farbig hervorheben */
  const paintRegions = id => $$(`#${id}-reg-list textarea`).forEach(ta => { ta._hlId = id; hlWrap(ta); paintHL(ta); });
  const paintAll = id => { if ($(`#${id}-pgrid`)) searchAll(id); paintRegions(id); };
  return { paintAll, paintRegions, loraColor, CATS, KEYS, spans, split, edit, replace, norm, repeatable, classify, sort, sortFields, autoMove, join, fieldsHTML, bindFields, read, write, refine, loadChars, panelHTML, bindPanel,
    get, setText, setMode, mode, state, restore, addTags, removeTags, knownChars };
})();
window.PromptUI = PromptUI;

/* ============================================================ Tag-Werkzeuge
   1) Keine doppelten Tags: ein abgeschlossener Tag (Komma, Vorschlag übernommen, Einfügen, Feld verlassen),
      der im selben Prompt schon steht, wird wieder entfernt – mit Hinweis, wo er bereits steht.
   2) Gewichtung: steht der Cursor in einem Tag, zeigt eine kleine Leiste − 1.15 + ; Strg+↑/↓ geht auch.
      Bei <lora:name:0.8> ändert sie die Zahl der LoRA. */
const TagTools = (() => {
  const STEP = 0.05, MIN = 0.1, MAX = 2;
  const SCOPE = '.pgrid textarea, #prompt, #negative, textarea[id$="-prompt"], textarea[id$="-negative"], [id$="-reg-list"] textarea, #cm-style, #cm-negative';
  // Freitext-Felder ohne Tags (Video-Prompt, Notizen, Sprechblasen …)
  const off = el => !el?.matches || el.matches('#vid-prompt') || !!el.closest('[data-noac]');
  const inScope = el => el?.tagName === 'TEXTAREA' && el.matches(SCOPE) && !off(el);
  // Felder, die zusammen einen Prompt bilden: alle Kategorie-Felder eines Panels, sonst das Feld allein
  const group = ta => ta.closest('.pgrid') ? [...ta.closest('.pgrid').querySelectorAll('textarea')] : [ta];
  const spans = PromptUI.spans;
  const labelOf = el => el.closest('.pfield')?.querySelector('span')?.textContent || '';
  const quiet = fn => {  // Änderung melden, ohne dass die Vorschlagsliste aufgeht
    const ac = typeof TagAC !== 'undefined' ? TagAC : null, was = ac?.mute;
    if (ac) ac.mute = true;
    try { return fn(); } finally { if (ac) ac.mute = was; }
  };

  // ------------------------------------------------------------ Doppelte entfernen
  function flash(ta) {
    const lab = ta.closest('.pfield') || ta;
    lab.classList.remove('flash'); void lab.offsetWidth; lab.classList.add('flash');
  }
  // Tags samt angrenzendem Komma/Leerraum aus v entfernen; Cursor c mitführen
  function strip(v, drop, c) {
    let out = v;
    drop.slice().sort((x, y) => y.start - x.start).forEach(t => {
      let a = t.start, b = t.end;
      const after = out.slice(b).match(/^\s*,\s*/);
      if (after) b += after[0].length;
      else { const before = out.slice(0, a).match(/,\s*$/); if (before) a -= before[0].length; }
      out = out.slice(0, a) + out.slice(b);
      if (c > a) c -= Math.min(c, b) - a;
    });
    return { out, c };
  }
  function put(ta, value, c, native) {
    const fired = PromptUI.replace(ta, value, native);
    if (document.activeElement === ta) ta.setSelectionRange(c, c);
    return fired;
  }
  /* Entfernt in `ta` Tags, die schon (weiter vorne) im selben Prompt stehen. Der Tag unter dem Cursor bleibt,
     solange noch getippt wird (sonst würde "blue" verschwinden, während man "blue eyes" schreibt).
     native: mit Fokus über execCommand (Strg+Z bleibt) – nicht während eines input-Ereignisses.
     Rückgabe: entfernte Tags; .fired = es wurde ein input-Ereignis ausgelöst. */
  function dedupe(ta, { typing = false, native = true } = {}) {
    const N = PromptUI.norm, others = new Map();
    group(ta).forEach(o => { if (o !== ta) spans(o.value).forEach(t => { if (!PromptUI.repeatable(t.text)) others.set(N(t.text), o); }); });
    const v = ta.value, caret = ta.selectionStart, list = spans(v), seen = new Set(), drop = [];
    list.forEach(t => {
      if (PromptUI.repeatable(t.text)) return;
      const n = N(t.text);
      if (typing && caret === t.end && !/^\s*,/.test(v.slice(t.end))) {
        seen.add(n); return;  // wird gerade getippt
      }
      if (seen.has(n) || others.has(n)) drop.push({ ...t, where: others.get(n) || ta });
      seen.add(n);
    });
    if (!drop.length) return [];
    const { out, c } = strip(v, drop, caret);
    const fired = quiet(() => put(ta, out, c, native));
    const names = [...new Set(drop.map(d => d.text))];
    const where = drop[0].where, lab = labelOf(where);
    toast(`${names.length > 1 ? names.length + ' Tags stehen' : '„' + names[0] + '“ steht'} schon im Prompt${lab && where !== ta ? ' (' + lab + ')' : ''} – nicht doppelt eingefügt`);
    flash(where);
    names.fired = fired;
    return names;
  }
  /* Mehrere Felder auf einmal vom Programm geändert (Deutsch → Tags, Vorschlag in anderes Feld …):
     ganze Gruppe einmal prüfen. Behalten wird die Kopie im Feld, in das der Tag gehört, sonst die erste. */
  function dedupeGroup(ta) {
    const fields = group(ta);
    if (fields.length < 2) return dedupe(ta, { native: false });
    const N = PromptUI.norm, occ = new Map();
    fields.forEach(f => spans(f.value).forEach(t => {
      if (PromptUI.repeatable(t.text)) return;
      const n = N(t.text);
      if (!occ.has(n)) occ.set(n, []);
      occ.get(n).push({ ...t, f });
    }));
    const drops = new Map(), names = [];
    let keepAt = null;
    occ.forEach(list => {
      if (list.length < 2) return;
      const k = PromptUI.classify(list[0].text);
      const keep = list.find(o => o.f.dataset.k === k) || list[0];
      list.forEach(o => { if (o !== keep) { if (!drops.has(o.f)) drops.set(o.f, []); drops.get(o.f).push(o); } });
      names.push(keep.text); keepAt = keepAt || keep.f;
    });
    if (!names.length) return [];
    quiet(() => drops.forEach((d, f) => { const r = strip(f.value, d, f.selectionStart); put(f, r.out, r.c, false); }));
    toast(`${names.length > 1 ? names.length + ' Tags standen' : '„' + names[0] + '“ stand'} doppelt im Prompt – nur einmal behalten${labelOf(keepAt) ? ' (' + labelOf(keepAt) + ')' : ''}`);
    flash(keepAt);
    return names;
  }
  /* Nach einer Änderung außerhalb eines input-Ereignisses (Feld verlassen, Vorschlag übernommen): Doppelte
     entfernen und die Änderung melden, damit gespeicherte Zustände (Bereiche, Comic) sie mitbekommen. */
  let syncing = false;
  function settle(ta) {
    const r = dedupe(ta);
    if (r.length && !r.fired) {
      syncing = true;
      try { quiet(() => ta.dispatchEvent(new Event('input', { bubbles: true }))); } finally { syncing = false; }
    }
    return r;
  }

  // ------------------------------------------------------------ Gewichtung
  function balanced(s, o = '(', cl = ')') {
    let d = 0;
    for (let i = 0; i < s.length; i++) {
      if (s[i] === o && s[i - 1] !== '\\') d++;
      else if (s[i] === cl && s[i - 1] !== '\\' && --d < 0) return false;
    }
    return d === 0;
  }
  const LORA = /^<(lora|lyco):([^:>]+)(?::\s*(-?\d*\.?\d+))?(:[^>]*)?>$/i;
  /* „(tag:1.2)“, „((tag))“, „[tag]“ und verschachtelt „((tag:1.2))“ = 1.2 × 1.1 */
  function parse(text) {
    const l = String(text).trim().match(LORA);
    if (l) return { tag: l[2].trim(), w: l[3] != null ? parseFloat(l[3]) : 1, lora: l[1], extra: l[4] || '' };
    let w = 1, t = String(text).trim(), m;
    for (;;) {
      if ((m = t.match(/^\((.*):\s*(-?\d*\.?\d+)\s*\)$/s)) && m[1].trim() && balanced(m[1]) && !m[1].endsWith('\\')) { w *= parseFloat(m[2]); t = m[1].trim(); }
      else if ((m = t.match(/^\((.*)\)$/s)) && balanced(m[1]) && !m[1].endsWith('\\')) { w *= 1.1; t = m[1].trim(); }
      else if ((m = t.match(/^\[(.*)\]$/s)) && balanced(m[1], '[', ']') && !m[1].endsWith('\\')) { w *= 0.9; t = m[1].trim(); }
      else break;
    }
    return { tag: t, w: Math.round(w * 100) / 100 };
  }
  const num = w => (+w.toFixed(2)).toString();
  const fmt = (t, w) => t.lora ? `<${t.lora}:${t.tag}:${num(w)}${t.extra || ''}>` : Math.abs(w - 1) < 0.001 ? t.tag : `(${t.tag}:${num(w)})`;
  const weighable = t => t && !PromptUI.repeatable(t) && (!/^<.*>$/.test(t) || LORA.test(t));

  function current(ta) {
    if (!inScope(ta) || ta.selectionStart !== ta.selectionEnd && spans(ta.value.slice(ta.selectionStart, ta.selectionEnd)).length > 1) return null;
    const c = ta.selectionStart;
    const t = spans(ta.value).find(s => c >= s.start && c <= s.end);
    if (!t || !weighable(t.text)) return null;
    const p = parse(t.text);
    return p.tag ? { ...t, ...p } : null;
  }
  function setWeight(ta, w) {
    const t = current(ta);
    if (!t) return;
    w = Math.min(MAX, Math.max(t.lora ? 0 : MIN, Math.round(w * 100) / 100));
    const rep = fmt(t, w);
    if (rep === t.text) return show(ta);
    // Über execCommand, damit Strg+Z auch außerhalb von Prompt → Bild greift; ohne Vorschlagsliste
    const fired = quiet(() => PromptUI.edit(ta, t.start, t.end, rep));
    // Cursor im Tag-Text halten, damit weitere Klicks/Tasten denselben Tag treffen
    const off = rep.indexOf(t.tag), pos = t.start + (off < 0 ? 0 : off) + t.tag.length;
    ta.setSelectionRange(pos, pos);
    // ohne execCommand: Änderung trotzdem melden (Rückgängig, Bereiche …)
    if (!fired) quiet(() => ta.dispatchEvent(new Event('input', { bubbles: true })));
    if (typeof TagAC !== 'undefined') TagAC.close();
    show(ta);
  }

  // ------------------------------------------------------------ Leiste
  let bar = null, barTa = null;
  function makeBar() {
    bar = document.createElement('div');
    bar.className = 'wbar hidden';
    bar.innerHTML = `<span class="wt" title="Tag unter dem Cursor"></span>
      <button data-d="-1" title="Schwächer (Strg+↓)">−</button>
      <input type="number" step="${STEP}" min="${MIN}" max="${MAX}" title="Gewichtung: 1 = normal, über 1 stärker, unter 1 schwächer. Üblich: 0.6 – 1.4">
      <button data-d="1" title="Stärker (Strg+↑)">+</button>
      <button data-d="0" class="wr" title="Auf 1 zurücksetzen">↺</button>`;
    document.body.appendChild(bar);
    bar.addEventListener('mousedown', e => { if (e.target.tagName !== 'INPUT') e.preventDefault(); });
    bar.addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b || !barTa) return;
      const t = current(barTa); if (!t) return;
      const d = +b.dataset.d;
      setWeight(barTa, d ? t.w + d * STEP : 1);
    });
    const inp = bar.querySelector('input');
    inp.addEventListener('change', () => {
      if (!barTa) return;
      const w = parseFloat(inp.value);
      const ta = barTa;
      ta.focus(); ta.setSelectionRange(bar._caret, bar._caret);
      if (!isNaN(w)) setWeight(ta, w);
    });
    inp.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); inp.dispatchEvent(new Event('change')); } });
    // Zahlenfeld verlassen und woanders hingeklickt → Leiste weg (außer zurück ins Prompt-Feld)
    inp.addEventListener('focusout', () => setTimeout(() => {
      const a = document.activeElement;
      if (a !== barTa && !bar.contains(a)) hide();
    }, 120));
  }
  function show(ta) {
    if (!bar) makeBar();
    const t = document.activeElement === ta ? current(ta) : null;
    if (!t) return hide();
    barTa = ta; bar._caret = ta.selectionStart;
    const name = t.lora ? 'LoRA ' + t.tag : t.tag;
    bar.querySelector('.wt').textContent = name.length > 28 ? name.slice(0, 27) + '…' : name;
    const inp = bar.querySelector('input');
    inp.min = t.lora ? 0 : MIN;
    if (document.activeElement !== inp) inp.value = t.w.toFixed(2);
    bar.classList.toggle('changed', Math.abs(t.w - 1) > 0.001);
    bar.classList.remove('hidden');
    if (TagTools.place) return TagTools.place(bar, ta);  // Handy: die Leiste steht unter dem Feld
    const r = ta.getBoundingClientRect(), bw = bar.offsetWidth;
    bar.style.left = Math.max(4, Math.min(r.right - bw, innerWidth - bw - 4)) + 'px';
    bar.style.top = Math.max(4, r.top - bar.offsetHeight - 2) + 'px';
  }
  function hide() { bar?.classList.add('hidden'); }

  // ------------------------------------------------------------ Ereignisse
  function init() {
    // Capture-Phase: vor den oninput-Handlern der Felder (Bereiche, Comic) – die speichern sonst den Wert mit Duplikat
    document.addEventListener('input', e => {
      const ta = e.target;
      if (!inScope(ta)) return;
      const t = e.inputType || '';
      if (!syncing) {
        if (!e.isTrusted) {
          // vom Programm gesetzt (Vorschlag, Deutsch → Tags …): ganze Gruppe einmal prüfen
          if (ta.closest('.pgrid')) dedupeGroup(ta); else dedupe(ta, { native: false });
        } else if (t === 'insertFromPaste' || t === 'insertFromDrop' || t === 'insertLineBreak' || (t === 'insertText' && e.data === ',')) {
          // Komma/Umbruch getippt, Einfügen, Drag&Drop → Tag ist abgeschlossen
          dedupe(ta, { typing: false, native: false });
          PromptUI.autoMove(ta);
        }
      }
      if (document.activeElement === ta) show(ta);
    }, true);
    document.addEventListener('focusout', e => {
      if (!inScope(e.target)) return;
      settle(e.target);
      PromptUI.autoMove(e.target, { all: true });
      setTimeout(() => { if (!bar?.contains(document.activeElement) && !inScope(document.activeElement)) hide(); }, 120);
    });
    const upd = e => { if (inScope(e.target)) show(e.target); };
    document.addEventListener('focusin', upd);
    document.addEventListener('mouseup', upd);
    document.addEventListener('keyup', upd);
    document.addEventListener('scroll', () => { if (barTa && document.activeElement === barTa) show(barTa); else hide(); }, true);
    window.addEventListener('resize', () => { if (!TagTools.place) hide(); });
    document.addEventListener('keydown', e => {
      if (!e.ctrlKey || e.altKey || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') || !inScope(e.target)) return;
      const t = current(e.target);
      if (!t) return;
      e.preventDefault(); e.stopImmediatePropagation();
      setWeight(e.target, t.w + (e.key === 'ArrowUp' ? STEP : -STEP));
    }, true);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
  return { dedupe, dedupeGroup, settle, parse, spans, group, inScope, off, labelOf, show, place: null };
})();
window.TagTools = TagTools;

// ============================================================ Tags einer LoRA (PC und Handy)
/* Tags einer LoRA: Trigger, Aussehen (Haare, Augen, Ohren …) und Kleidung (Outfit, Accessoires) getrennt. */
function activationTags(l) {
  const a = l.act || { trigger: [], core: [], variants: [] };
  const v = l.variant >= 0 ? a.variants?.[l.variant] : null;
  const trigger = [...new Map([...a.trigger, ...(v?.trigger || [])].map(t => [PromptUI.norm(t), t])).values()], look = [...(a.core || []), ...(v?.tags || [])];
  const outfit = look.filter(t => PromptUI.classify(t, trigger) === 'kleidung');
  return { trigger, look, outfit, body: look.filter(t => !outfit.includes(t)) };
}
/* Ältere Einträge (ein gemeinsamer „Aussehen“-Schalter) auf die zwei Schalter umstellen. */
function lookFlags(l) {
  if (l.withBody === undefined) l.withBody = !!l.withLook;
  if (l.withOutfit === undefined) l.withOutfit = !!l.withLook;
  l.withLook = l.withBody || l.withOutfit;
  return l;
}

/* Platzhalter-„Trigger“ wie „see description“ (manche Ersteller tragen das bei Civitai ein) herausfiltern –
   auch für Aktivierungen, die vor dem Filter gespeichert wurden. */
const JUNK_TRIG = /^(see|check|read)( the)? (description|desc|notes?|below|details)|^(no|none|n\/?a|not needed|no trigger( words?)?|trigger( words?)?|description)$/i;
function cleanAct(a) {
  if (!a) return a;
  const ok = t => !JUNK_TRIG.test(String(t).trim());
  let trigger = (a.trigger || []).filter(ok), core = (a.core || []).filter(ok);
  if (!trigger.length && a.trigger?.length && core.length) { trigger = core.slice(0, 1); core = core.slice(1); }  // nur Platzhalter → erstes Tag (meist der Name)
  return { ...a, trigger, core,
    variants: (a.variants || []).map(v => ({ ...v, trigger: (v.trigger || []).filter(ok), tags: (v.tags || []).filter(ok) })) };
}

/* Klammern in Tag-Namen wie "rossi_(arknights)" maskieren – sonst werden sie als Gewichtung gelesen.
   Echte Gewichtungen wie "(tag:1.2)" und bereits maskierte "\(" bleiben unverändert. */
function escapeTagParens(text) {
  const weights = [];
  let t = String(text).replace(/\((?:[^()]*?):\s*-?[0-9.]+\)/g, m => `\u0000${weights.push(m) - 1}\u0000`);
  // Klammergruppe mit Komma, z. B. „(net overlay, tangled net)“ aus Civitai-Triggern: Betonung, kein Teil eines Namens → nicht schützen
  t = t.replace(/(^|[^\\])(\([^()]*,[^()]*\))/g, (m, pre, g) => `${pre}\u0000${weights.push(g) - 1}\u0000`);
  t = t.replace(/(^|[^\\])\(/g, '$1\\(').replace(/(^|[^\\])\)/g, '$1\\)');
  t = t.replace(/(^|[^\\])\(/g, '$1\\(').replace(/(^|[^\\])\)/g, '$1\\)'); // direkt aufeinanderfolgende
  return t.replace(/\u0000(\d+)\u0000/g, (_, i) => weights[+i]);
}
