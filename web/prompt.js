/* WAI Studio – strukturierter Prompt: Kategorien, automatisches Sortieren, LoRA-Aktivierung */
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
    ['stil', W(String.raw`^(masterpiece|best quality|amazing quality|high quality|very aesthetic|aesthetic|absurdres|highres|newest|recent|score_\d|source_|rating_|official art|anime coloring|watercolor|oil painting|sketch|lineart|line art|monochrome|greyscale|manga|screentone|realistic|photorealistic|3d|chibi|pixel art|cel shading|flat colou?r|traditional media|retro artstyle|1990s|1980s|style|artist:|by )|\b(style|medium|artstyle|illustration|coloring)\b`)],
    ['charakter', W(String.raw`^(\d\+?(girl|boy|other)s?|solo|solo focus|multiple (girls|boys)|no humans|couple|group|original|yuri|yaoi|female|male)$`)],
    // Figur (Serie), z. B. "rossi (arknights)" – aber nicht "bow (weapon)" o. ä.
    ['charakter', /\((?!medium|weapon|object|instrument|food|animal|plant|pattern|hairstyle|cosplay|style|mood|clothing|shape|creature|emblem|symbol|module|meme|artwork)[^():]*[a-z][^():]*\)\s*$/i],
    ['kamera', W(String.raw`\b(close-up|closeup|upper body|lower body|full body|cowboy shot|portrait|from (above|below|side|behind|front)|dynamic angle|low angle|high angle|pov|looking (at|away|back|up|down|to the side|ahead)|eye contact|dutch angle|wide shot|very wide shot|profile|straight-on|facing (viewer|away)|depth of field|blurry (background|foreground)|bokeh|foreshortening|out of frame|head tilt|split screen|multiple views|aerial)\b`)],
    ['ausdruck', W(String.raw`\b(smile|smiling|grin|laugh(ing)?|blush(ing)?|open mouth|closed mouth|tears|crying|angry|anger|sad|surprised|shocked|expressionless|happy|pout(ing)?|frown(ing)?|smug|embarrassed|tongue( out)?|wink|closed eyes|half-closed eyes|scared|serious|annoyed|nervous|sweat(drop)?|parted lips|clenched teeth|teeth|furrowed brow|raised eyebrows?|light smile|evil smile|crazy|sleepy|bored|excited|determined|confused|:d|:o|:3|;d|;\)|>_<|\^_\^|o_o|=_=)\b|^[:;>^o=][a-z_<>()3^]+$`)],
    ['pose', W(String.raw`\b(sitting|seiza|standing|lying|kneeling|squatting|crouching|walking|running|jumping|flying|floating|falling|leaning( forward| back)?|bent over|arms? (up|behind|crossed|raised|at sides)|arm support|crossed arms|hands? (on|up|in|together|behind|between|over)|hand on|holding|reaching|stretching|pointing|waving|peace sign|v sign|salute|thumbs up|crossed legs|legs (up|apart|together|crossed)|knees up|spread|on back|on stomach|on side|fighting stance|dancing|sleeping|eating|drinking|reading|writing|singing|playing|hug(ging)?|kiss(ing)?|carrying|riding|swimming|bathing|wading|dynamic pose|action|attacking|casting|fighting|t-pose|contrapposto|head rest|chin rest|own hands together|outstretched)\b`)],
    ['kleidung', W(String.raw`\b(dress|shirt|t-shirt|blouse|skirt|uniform|jacket|coat|cloak|cape|capelet|hood|hoodie|hooded|pants|trousers|shorts|jeans|socks|thighhighs|kneehighs|pantyhose|legwear|stockings|boots|shoes|footwear|sandals|heels|slippers|gloves|mittens|hat|cap|beret|helmet|bow|ribbon|hair ornament|hairclip|hair clip|hairband|headband|headwear|headpiece|headphones|crown|tiara|earrings?|rings?|necklace|pendant|choker|jewelry|bracelet|ring|glasses|eyewear|sunglasses|goggles|mask|scarf|tie|necktie|bowtie|bikini|swimsuit|leotard|armor|armour|apron|kimono|yukata|hakama|sweater|cardigan|vest|corset|belt|pouch|strap|bag|backpack|sleeves|sleeveless|collar|frills|frilled|lace|bodysuit|underwear|bra|panties|lingerie|nude|naked|topless|clothes|clothing|outfit|costume|serafuku|blazer|camisole|gown|robe|holster|sash|veil|maid|nurse|witch|cosplay|buttons|double-breasted|zipper|pocket|cuffs|wrist|ankle|garter|harness|tabard|pauldrons?|gauntlets?|weapon|sword|katana|staff|wand|gun|rifle|bow \(weapon\)|spear|axe|shield|book|umbrella|phone|cup|flower in hair|hair flower|hair bow|hair ribbon|alternate costume|print|miniskirt|microskirt|pleated|sundress|overalls|brooch|pin|badge|headset|earpiece|magical girl|idol|cheerleader|thighhigh|thigh strap|wristband|armband|arm warmers|leg warmers|detached sleeves|neckerchief|sailor collar|hair tie|scrunchie|hair stick|hairpin|epaulettes?|medal|amulet|talisman|mantle|poncho|parka|tunic|shawl|stole|obi|haori|cheongsam|china dress|qipao|hanfu|tuxedo|suit|crop top|tank top|tube top|halterneck|off-shoulder|off shoulder|turtleneck|bunny suit|fishnets|leggings|tights|loafers|sneakers|mary janes|bandeau|bloomers|sarong|pareo|chain|bell|tassel|feather hair ornament|emblem|insignia|wristwatch|watch)\b`)],
    ['aussehen', W(String.raw`\b(hair|eyes|eye|pupils|iris|skin|tan|tanned|dark-skinned|pale|ears|tail|wings|horns?|halo|breasts|chest|flat chest|tall|short|petite|muscular|abs|freckles|mole|fang|fangs|elf|animal ears|kemonomimi|bangs|sidelocks|ponytail|twintails|braid|braids|bun|ahoge|drill|side up|two side up|hair intakes|odango|lips|eyelashes|eyebrows|makeup|lipstick|nail|nails|heterochromia|body|thighs|curvy|slim|plump|young|mature|old|aged|loli|shota|androgynous|bob cut|hime cut|ringlets|forehead|scar|tattoo|bandage|glowing eyes|slit pupils|catgirl|foxgirl|wolf girl|kitsune|demon|angel|vampire|robot|android|mecha|monster girl)\b`)],
    ['ort', W(String.raw`\b(background|outdoors|indoors|forest|woods|city|cityscape|street|road|town|village|beach|ocean|sea|shore|sky|cloud|clouds|room|bedroom|classroom|school|park|garden|field|meadow|mountain|hill|river|lake|pond|water|waterfall|snow|rain|cafe|restaurant|shop|store|castle|palace|ruins|space|stars|starry|moon|tree|trees|flower|flowers|cherry blossoms|petals|grass|building|window|bed|chair|couch|sofa|table|desk|train|car|bus|stage|library|kitchen|bathroom|bath|onsen|pool|desert|cave|dungeon|temple|shrine|church|bridge|rooftop|alley|scenery|landscape|nature|horizon|sunflower|leaves|autumn|winter|summer|spring|fantasy|sci-fi|cyberpunk|interior|office|hallway|corridor|stairs|balcony|fence|lantern|campfire|fireworks)\b`)],
    ['licht', W(String.raw`(sun|moon|star|candle|fire|day|back|side|rim|soft|hard|natural|ambient|neon)light(ing)?\b|\b(light|lighting|lit|shadow|shadows|glow|glowing|sunset|sunrise|dusk|dawn|twilight|backlight(ing)?|rim light|bloom|lens flare|light rays|sunbeam|god rays|dark|darkness|night|evening|day|daytime|morning|golden hour|neon|cinematic|atmospheric|moody|dramatic|soft|warm|cold|colorful|vibrant|pastel|chromatic aberration|film grain|bokeh)\b`)],
  ];

  // ------------------------------------------------------------ Tags
  function split(text) {
    const out = []; let depth = 0, cur = '';
    for (const ch of String(text || '')) {
      if (ch === '(' ) depth++;
      if (ch === ')') depth = Math.max(0, depth - 1);
      if ((ch === ',' || ch === '\n') && depth === 0) { out.push(cur); cur = ''; } else cur += ch;
    }
    out.push(cur);
    return out.map(t => t.trim().replace(/\s+/g, ' ')).filter(Boolean);
  }
  const norm = t => String(t).toLowerCase().replace(/_/g, ' ').replace(/\\([()])/g, '$1')
    .replace(/^\((.*):\s*-?[\d.]+\)$/, '$1').replace(/^\(([^()]*)\)$/, '$1').replace(/^\[([^[\]]*)\]$/, '$1').trim();

  let CHARS = new Set();
  fetch('/api/tags/characters').then(r => r.json()).then(l => CHARS = new Set(l)).catch(() => {});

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
    split(text).forEach(t => {
      let k = classify(t, triggers);
      if (!keys.includes(k)) k = fallback || keys[keys.length - 1];
      f[k].push(t);
    });
    Object.keys(f).forEach(k => f[k] = f[k].join(', '));
    return f;
  }

  const join = (fields, keys = KEYS) => keys.map(k => (fields[k] || '').trim().replace(/^,|,$/g, '').trim()).filter(Boolean).join(', ');

  // ------------------------------------------------------------ Felder im DOM
  // Kompakt-Ansicht: diese Felder immer, die übrigen nur wenn gefüllt oder „weitere Felder“ aufgeklappt
  const MAIN = ['charakter', 'aussehen', 'kleidung', 'pose', 'ort'];
  function fieldsHTML(id, keys = KEYS, compact = false) {
    const extra = compact ? keys.filter(k => !MAIN.includes(k)) : [];
    const open = localStorage.getItem('wai-pfields-all') === '1';
    return `<div class="pgrid ${compact && !open ? 'compact' : ''}" id="${id}-pgrid">${keys.map(k => {
      const c = CATS.find(x => x.k === k);
      return `<label class="pfield ${extra.includes(k) ? 'extra' : ''}"><span>${c.label}</span><textarea rows="1" data-k="${k}" id="${id}-f-${k}" placeholder="${esc(c.ph)}"></textarea></label>`;
    }).join('')}${extra.length ? `<button type="button" class="pmore" id="${id}-pmore" title="Ausdruck, Bildausschnitt, Licht, Stil, Sonstiges">${open ? '− weniger Felder' : `+ ${extra.length} weitere Felder`}</button>` : ''}</div>`;
  }
  function autoGrow(ta) {
    ta.style.height = 'auto'; ta.style.height = Math.min(160, ta.scrollHeight + 2) + 'px';
    ta.closest('.pfield')?.classList.toggle('filled', !!ta.value.trim());
  }
  function bindFields(id, onChange) {
    $$(`#${id}-pgrid textarea`).forEach(ta => {
      ta.addEventListener('input', () => { autoGrow(ta); onChange && onChange(); });
      autoGrow(ta);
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
        <button class="btn small ghost" id="${id}-pclear" title="Alle Prompt-Felder leeren">Leeren</button></div>
      ${fieldsHTML(id, KEYS, true)}
      <textarea id="${id}-prompt" rows="5" class="hidden" placeholder="1girl, solo, long silver hair, school uniform, cherry blossoms, smile"></textarea>
      <div class="hint">Tippen zeigt passende Tags – auch auf Deutsch („rote Ha…“) · ↑↓ + Enter · Gewichtung (tag:1.2) · Wildcards {rot|blau}</div>`;
  }
  const mode = id => ($(`#${id}-pmode .active`)?.dataset.m) || 'struct';
  function setMode(id, m) {
    if (mode(id) === m) return;
    if (m === 'free') $(`#${id}-prompt`).value = join(read(id));
    else write(id, sort($(`#${id}-prompt`).value, { triggers: triggersOf(id) }));
    $$(`#${id}-pmode button`).forEach(b => b.classList.toggle('active', b.dataset.m === m));
    $(`#${id}-pgrid`).classList.toggle('hidden', m === 'free');
    $(`#${id}-prompt`).classList.toggle('hidden', m !== 'free');
  }
  function bindPanel(id) {
    bindFields(id);
    const more = $(`#${id}-pmore`);
    if (more) more.onclick = () => {
      const g = $(`#${id}-pgrid`), open = g.classList.toggle('compact') === false;
      localStorage.setItem('wai-pfields-all', open ? '1' : '0');
      more.textContent = open ? '− weniger Felder' : `+ ${$$(`#${id}-pgrid .pfield.extra`).length} weitere Felder`;
    };
    $$(`#${id}-pmode button`).forEach(b => b.onclick = () => setMode(id, b.dataset.m));
    $(`#${id}-psort`).onclick = () => {
      const text = get(id);
      if (mode(id) === 'free') setMode(id, 'struct');
      write(id, sort(text, { triggers: triggersOf(id) }));
      toast('Prompt nach Kategorien sortiert', 'ok');
    };
    $(`#${id}-pclear`).onclick = async () => { if (await ask('Prompt leeren?', { ok: 'Leeren', danger: true })) setText(id, ''); };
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
  return { CATS, KEYS, split, norm, classify, sort, join, fieldsHTML, bindFields, read, write, panelHTML, bindPanel,
    get, setText, setMode, mode, state, restore, addTags, removeTags, knownChars };
})();
window.PromptUI = PromptUI;
