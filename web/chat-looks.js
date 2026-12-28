/* Figuren-Editor im Chat: Aussehen auf Bildkarten auswählen, dazu die Vorschau. Reihen, Namen und vorhandene Karten kommen aus shape.py.
   Fehlt eine Karte, zeigt die Kachel eine schlichte eigene Zeichnung. */
const DOLL = {
  HAIR: '#8a5a48', SKIN: '#ecc7ab', EYE: '#5b7fb5', TOP: '#5d6f9c', LOW: '#39425f',
  FACE: { oval: 'M36 62c0-17 10-27 24-27s24 10 24 27c0 20-12 37-24 37S36 82 36 62Z', rund: 'M33 65c0-18 11-29 27-29s27 11 27 29c0 18-12 30-27 30S33 83 33 65Z', herz: 'M34 58c0-15 10-24 26-24s26 9 26 24c0 18-13 29-26 43-13-14-26-25-26-43Z', kantig: 'M35 60c0-16 10-25 25-25s25 9 25 25v18l-8 13c-3 5-9 7-17 7s-14-2-17-7l-8-13Z' },
  LONG: { sehr_kurz: 0, kurz: 72, kinn: 95, schulter: 114, lang: 138, sehr_lang: 166 },
  FRINGE: { ohne: 'M34 66C30 38 43 26 60 26s30 12 26 40c-2-12-7-20-20-27-9 9-26 9-32 27Z', gerade: 'M34 64C31 38 43 27 60 27s29 11 26 37l-4-7c-9-3-35-3-44 0Z', seitlich: 'M34 66C31 38 43 27 60 27s29 11 26 36c-13-2-24-9-29-19-3 10-11 18-23 22Z', curtain: 'M34 70C31 38 43 27 60 27s29 11 26 43c-10-6-22-15-26-29-4 14-16 23-26 29Z' },
  /* Kopf und Schultern aus einer Auswahl. c: Farben { haar, haut, augen } */
  head(b, c) {
    const hair = c.haar || this.HAIR, skin = c.haut || this.SKIN, eye = c.augen || this.EYE, st = b.frisur, art = b.haarart, bald = b.haarlaenge === 'glatze', x = b.extras || [], she = b.sex !== 'm', brow = bald ? '#5a4a45' : hair;
    const up = ['zopf', 'dutt', 'zurück', 'undercut', 'seitenzopf', 'flechtzopf'].includes(st), end = bald || up ? 0 : this.LONG[b.haarlaenge || (st === 'wuschelig' ? 'kinn' : 'schulter')] ?? 122, mirror = s => s + `<g transform="matrix(-1 0 0 1 120 0)">${s}</g>`;
    let back = '', front = '', on = '';
    if (!bald) {
      if (art === 'kraus') back = `<path fill="${hair}" d="M60 8c26 0 44 17 44 43 0 12-3 ${Math.max(20, end - 62)}-14 ${Math.max(28, end - 54)}H30C19 ${Math.max(79, end - 3)} 16 63 16 51 16 25 34 8 60 8Z"/>`;
      else if (end) {
        const n = Math.max(1, Math.round((end - 60) / 24)), h = (end - 60) / n, side = art === 'wellig' ? `c7 ${h * .4} -5 ${h * .6} 0 ${h}`.repeat(n) : art === 'glatt' ? `V${end}` : `c3 ${(end - 60) / 2} 3 ${end - 66} -2 ${end - 60}`;
        back = art === 'lockig' ? Array.from({ length: Math.ceil((end - 36) / 12) }, (_, i) => mirror(`<circle cx="${29 - (i % 2) * 5}" cy="${42 + i * 12}" r="10"/>`)).join('') + `<path d="M31 40h58v${end - 44}H31Z"/>` : mirror(`<path d="M59.5 24c19.5 0 32.5 12 30.5 36${side}L59.5 ${art === 'glatt' ? end : end + 4}Z"/>`);
        back = `<g fill="${hair}">${back}</g>`;
      }
      if (st === 'zopf') back += `<path fill="${hair}" d="M74 30c24-12 36 10 31 40-3 18-1 30 3 42-15-6-22-24-20-46 1-14-3-25-14-36Z"/>`;
      if (st === 'dutt' || st === 'halboffen') back += `<circle cx="60" cy="${st === 'dutt' ? 19 : 22}" r="${st === 'dutt' ? 14 : 9}" fill="${hair}"/>`;
      front = `<path fill="${hair}" d="${b.haarlaenge === 'sehr_kurz' ? 'M35 58C32 40 43 30 60 30s28 10 25 28c-4-9-10-13-25-13s-21 4-25 13Z' : st === 'zurück' ? 'M35 62C31 36 42 24 60 24s29 12 25 38c-2-13-9-24-25-24S37 49 35 62Z' : this.FRINGE[b.pony || (st === 'undercut' ? 'seitlich' : 'ohne')]}"/>`;
      if (st === 'undercut') front = `<path fill="${hair}" opacity=".45" d="M35 72V52l5-8v18Zm50 0V52l-5-8v18Z"/><path fill="${hair}" d="M37 50C33 28 48 18 66 20c16 2 24 14 20 32-10 0-20-4-28-10-5 5-12 8-21 8Z"/>`;
      if (st === 'zurück') front += `<path fill="none" stroke="#0003" stroke-width="1.6" d="M46 41q2-9 8-14M57 38q1-7 5-11M69 39q0-7-1-11M78 44q-1-8-5-13"/>`;
      if (st === 'wuschelig') front = `<path fill="${hair}" d="M30 70l-5-12 6-3-7-12 11-1-3-12 13 3 3-11 10 7 9-9 5 10 13-4-1 12 11 2-6 11 7 5-8 3 1 12c-5-9-8-15-11-21l-5 7-6-9-7 10-7-10-7 10-4-6c-4 6-8 11-13 18Z"/>`;
      if (st === 'seitenzopf') on = `<path fill="${hair}" d="M82 82c12 4 17 20 12 42-2 10-6 17-11 22-1-12-3-22-5-32-3-14-1-26 4-32Z"/><path stroke="#0005" stroke-width="3" d="M79 88l13 1"/>`;
      if (st === 'flechtzopf') on = Array.from({ length: 6 }, (_, i) => `<ellipse cx="${86 + (i % 2 ? 1.6 : -1.6)}" cy="${88 + i * 10}" rx="${7.5 - i * .5}" ry="6.6" fill="${hair}" stroke="#0004" stroke-width="1.2"/>`).join('') + `<path fill="${hair}" d="M82 146h8l1 10h-9Z"/>`;
      if (st === 'dreads') { back = `<g stroke="${hair}" stroke-width="6.4" stroke-linecap="round">${[27, 34, 41, 79, 86, 93].map((p, i) => `<path d="M${p < 60 ? p + 7 : p - 7} 44Q${p} 60 ${p} ${120 + (i % 2) * 10}"/>`).join('')}</g>`; front += `<path fill="none" stroke="#0004" stroke-width="1.4" d="M44 45l3-15M52 42l2-14M60 41V27M68 42l-2-14M76 45l-3-15"/>`; }
      if (art === 'lockig') front += `<g fill="${hair}">${[[38, 46, 8], [47, 37, 9], [60, 33, 10], [73, 37, 9], [82, 46, 8]].map(([p, q, r]) => `<circle cx="${p}" cy="${q}" r="${r}"/>`).join('')}</g>`;
      if (art === 'wellig' && end) front += `<path fill="none" stroke="#0002" stroke-width="1.6" d="M31 74q-4 8 0 16t0 16M89 74q4 8 0 16t0 16"/>`;
      if (x.includes('strähnen')) front += '<path fill="none" stroke="#f06fb4" stroke-width="3.4" stroke-linecap="round" d="M44 41q-9 9-10 24M50 36q-5 3-8 8"/><path fill="none" stroke="#58c7e0" stroke-width="3.4" stroke-linecap="round" d="M77 42q8 9 9 23"/>';
    }
    const covered = !bald && !up && (end >= 90 || art === 'kraus' && end > 72), ears = b.ohren === 'elf' ? mirror(`<path fill="${skin}" stroke="#0002" d="M37 60L15 47q5 21 22 28Z"/>`) : covered ? '' : mirror(`<ellipse cx="34.5" cy="67" rx="4.6" ry="7" fill="${skin}"/><path fill="none" stroke="#0002" d="M33 64q2 3 0 6"/>`);
    const beast = { katze: ['M35 41L31 11l23 16Z', 'M38 34l-2-14 11 8Z', hair, '#f3a9b5'], fuchs: ['M33 42L26 5l29 21Z', 'M36 33l-4-17 14 11Z', '#d97b36', '#fff3e6'], wolf: ['M34 41l-3-33 20 18Z', 'M37 33l-1-15 8 10Z', '#7c8290', '#d9dce4'] }[b.ohren];
    const topped = beast ? mirror(`<path fill="${beast[2]}" stroke="#0002" d="${beast[0]}"/><path fill="${beast[3]}" d="${beast[1]}"/>`) : b.ohren === 'hörner' ? mirror('<path fill="#d9cdb8" stroke="#0003" d="M41 37C29 30 24 17 31 4c3 11 11 15 21 24Z"/><path fill="none" stroke="#0003" d="M33 24l8-4M30 16l6-2"/>') : '';
    const m = b.schminke, lip = { kräftig: '#c4243f', gothic: '#241722', dezent: '#d9778a' }[m] || (she ? '#cf6f76' : '#a86656'), full = she || m && m !== 'ohne', beard = { stoppeln: [.28, 'M36 70c1 18 12 31 24 31s23-13 24-31c-5 8-10 10-14 9-6-3-14-3-20 0-4 1-9-1-14-9Z'], kurz: [.9, 'M36 72c1 18 12 31 24 31s23-13 24-31c-5 8-10 10-14 9-6-3-14-3-20 0-4 1-9-1-14-9Z'], voll: [1, 'M34 66c-1 26 11 48 26 48s27-22 26-48c-4 11-10 14-16 12-6-3-14-3-20 0-6 2-12-1-16-12Z'] }[b.bart];
    const look = mirror(`${m === 'kräftig' || m === 'gothic' ? `<ellipse cx="49" cy="${m === 'gothic' ? 65 : 63}" rx="8.4" ry="${m === 'gothic' ? 6.6 : 5}" fill="${m === 'gothic' ? '#2b1c2e' : '#a0527c'}" opacity="${m === 'gothic' ? .75 : .55}"/>` : ''}${x.includes('augenringe') ? '<path fill="none" stroke="#6a4a6a" stroke-width="2" opacity=".55" d="M43 72q6 5 12 0"/>' : ''}
      <path fill="#fff" d="M42 66q7-8 14 0-7 6-14 0Z"/><circle cx="49" cy="65.4" r="3.6" fill="${eye}"/><circle cx="49" cy="65.4" r="1.7" fill="#15131b"/><circle cx="50.3" cy="64" r="1" fill="#fff"/>
      <path fill="none" stroke="#2a2230" stroke-width="${m === 'kräftig' || m === 'gothic' ? 2.2 : 1.5}" stroke-linecap="round" d="M41.4 66.4q7.6-9.4 15 0"/><path fill="none" stroke="${brow}" stroke-width="${she ? 1.7 : 2.8}" stroke-linecap="round" d="${she ? 'M42 56q6-4.4 12.5-1.2' : 'M41.5 57q6-2.6 13 .2'}"/>${she ? '<path fill="none" stroke="#2a2230" stroke-width="1.6" stroke-linecap="round" d="M42.5 65l-3.2-2.600M44.5 62.800l-2.4-2.9"/>' : ''}
      ${m === 'dezent' || m === 'kräftig' ? `<ellipse cx="44" cy="77" rx="5" ry="3" fill="#e8697f" opacity="${m === 'dezent' ? .3 : .4}"/>` : ''}${x.includes('sommersprossen') ? '<g fill="#a8683f"><circle cx="43" cy="75" r="1"/><circle cx="47" cy="77" r="1"/><circle cx="51" cy="75" r="1"/><circle cx="45" cy="80" r="1"/><circle cx="55" cy="77" r=".9"/></g>' : ''}
      ${x.includes('grübchen') ? '<path fill="none" stroke="#7a4636" stroke-width="1.5" stroke-linecap="round" d="M46.5 83q-2.4 3 0 6"/>' : ''}${x.includes('ohrringe') ? '<circle cx="34" cy="79" r="3" fill="none" stroke="#f0c95a" stroke-width="1.8"/>' : ''}`);
    return `${back}<path fill="${skin}" d="M51 86h18v30l-9 10-9-10Z"/><path fill="#0002" d="M51 94q9 9 18 0v7q-9 9-18 0Z"/><path fill="${this.TOP}" d="M10 240V172c0-34 14-46 39-51 3 7 19 7 22 0 25 5 39 17 39 51v68Z"/><path fill="none" stroke="#fff3" stroke-width="2" d="M47 122c4 9 22 9 26 0"/>
      ${ears}<path fill="${skin}" d="${this.FACE[b.gesicht || 'oval']}"/>${beard ? `<path fill="${bald ? '#5a4a45' : hair}" opacity="${beard[0]}" d="${beard[1]}"/>` : ''}${look}<path fill="none" stroke="#0004" stroke-width="1.5" stroke-linecap="round" d="M60 70l-2 7h3"/>
      ${b.bart === 'schnurrbart' || b.bart === 'voll' || b.bart === 'kurz' ? `<path fill="${bald ? '#5a4a45' : hair}" d="M60 80c-5-3-10 0-13 4 5 1 10 1 13-1 3 2 8 2 13 1-3-4-8-7-13-4Z"/>` : ''}<path fill="${full ? lip : 'none'}" stroke="${lip}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" d="M53 86.4q7 ${x.includes('grübchen') ? 7 : 4.6} 14 0${full ? 'q-3-2.6-5-1.6-2 .8-4 0-2-1-5 1.6Z' : ''}"/>
      ${x.includes('narbe') ? '<path stroke="#b25b57" stroke-width="1.8" stroke-linecap="round" d="M70 72l7 11M71 78l4-2M74 82l4-2"/>' : ''}${x.includes('leberfleck') ? '<circle cx="73" cy="80" r="1.7" fill="#4a2a20"/>' : ''}${x.includes('piercing') ? '<circle cx="63.4" cy="76.4" r="1.7" fill="#e8edf5" stroke="#5a6070" stroke-width=".6"/>' : ''}
      ${front}${topped}${on}${x.includes('brille') ? '<g fill="#ffffff22" stroke="#231f2b" stroke-width="2"><circle cx="49" cy="66" r="9"/><circle cx="71" cy="66" r="9"/><path fill="none" d="M58 65q2-2 4 0M40 64l-6-2M80 64l6-2"/></g>' : ''}`;
  },
  /* Auge groß, für die Reihe Augenfarbe */
  eye: c => `<path fill="#ecc7ab" d="M0 0h120v90H0Z"/><path fill="#fff" d="M14 50C32 20 82 18 106 48 86 70 36 74 14 50Z"/><circle cx="61" cy="45" r="19" fill="${c}"/><circle cx="61" cy="45" r="19" fill="none" stroke="#0005" stroke-width="3"/><path fill="none" stroke="#fff4" stroke-width="2" d="M50 53q11 12 22 0"/><circle cx="61" cy="45" r="8.5" fill="#14121a"/><circle cx="68" cy="37" r="5" fill="#fff"/><path fill="none" stroke="#2a2230" stroke-width="5" stroke-linecap="round" d="M11 51C30 17 84 15 109 48l5-4"/><path fill="none" stroke="#7a5647" stroke-width="5" stroke-linecap="round" d="M18 15Q58-3 104 14" opacity=".8"/>`,
  // Schultern, Oberkörper, Taille, Hüfte, Arme: halbe Breiten
  BUILD: { schlank: [16, 13, 10, 14, 6], normal: [19, 16, 13, 17, 7.5], sportlich: [21, 17, 12, 16.5, 8.5], muskulös: [26, 22, 15, 18, 12], kurvig: [18, 17, 12, 22, 7.5], mollig: [21, 21, 23, 25, 10], kräftig: [26, 24, 23, 23, 12.5] },
  WEAR: { alltag: ['#6f8fc4', '#3b4a75'], schick: ['#2c2f45', '#23263a'], büro: ['#4a5168', '#3d4358'], sport: ['#c8504f', '#a83f42'], straße: ['#d9a441', '#3c3f4c'], rock: ['#26242c', '#40578c'], gothic: ['#201b28', '#17131d'], winter: ['#b85c4a', '#4b4f66'], rüstung: ['#9aa5b5', '#7d8898'], magie: ['#5b3f9c', '#4a3185'], kimono: ['#b8405e', '#b8405e'] },
  /* Ganze Figur bis zu den Knien, immer angezogen */
  body(b, c, big = 1) {
    const [s, o0, w, h0, a] = this.BUILD[b.statur || 'normal'], o = o0 + ({ klein: -2.5, groß: 3 }[b.brust] || 0), h = h0 + ({ klein: -3, groß: 3.5 }[b.hintern] || 0), [top, low] = b.kleidung ? this.WEAR[b.kleidung] : [this.TOP, this.LOW], skin = c.haut || this.SKIN, hair = c.haar || this.HAIR, k = b.kleidung, X = 60;
    const long = k === 'gothic' || k === 'magie' || k === 'kimono', side = v => `C${X + v * (s + 1)} 49 ${X + v * o} 54 ${X + v * o} 62C${X + v * o} 71 ${X + v * w} 74 ${X + v * w} 82C${X + v * w} 91 ${X + v * h} 93 ${X + v * h} 104`, trunk = `M60 37H${X - 6}Q${X - s + 3} 39 ${X - s} 44${side(-1)}H60ZM60 37H${X + 6}Q${X + s - 3} 39 ${X + s} 44${side(1)}H60Z`, arm = v => `M${X + v * (s - 1)} 48L${X + v * (s + 5)} 74L${X + v * (Math.max(s, h) + 3)} 99`;
    const more = {
      alltag: `<path fill="#fff5" d="M${X - 6} 37q6 8 12 0Z"/>`, schick: `<path fill="#f2f0f6" d="M53 37h14l-7 34Z"/><path fill="#c9a24a" d="M57 42l3 3 3-3v5l-3-3-3 3Z"/>`, büro: `<path fill="#f2f0f6" d="M53 37h14l-7 36Z"/><path fill="#a83248" d="M58.4 41h3.2l2 20-3.6 6-3.6-6Z"/><path fill="none" stroke="#0005" d="M53 37l7 38 7-38M60 75v27"/>`,
      sport: `<path stroke="#fff" stroke-width="1.4" d="M60 40v62"/><path fill="none" stroke="#fffb" stroke-width="2" d="M${X - h + 3} 104l1 56M${X + h - 3} 104l-1 56"/><path fill="#fff" d="M52 37h16v4H52Z"/>`, straße: `<path fill="none" stroke="#0004" stroke-width="5" d="M50 36q10 12 20 0"/><path stroke="#fffc" stroke-width="1.3" d="M57 44v12M63 44v11"/><path fill="#0003" d="M48 80h24l5 14H43Z"/>`,
      rock: `<path fill="#f0eff4" d="M54 37h12l5 65H49Z"/><path fill="none" stroke="#9a98a8" stroke-width="1.4" stroke-dasharray="2 2" d="M54 38l-5 64M66 38l5 64"/>`, gothic: `<path fill="#4a1f33" d="M54 37h12l-3 60h-6Z"/><path stroke="#c9ced6" d="M60 41v9M57 44h6"/>`,
      winter: `<path fill="#e8dcc4" d="M49 34q11 9 22 0l1 8q-12 8-24 0ZM64 42l8 1 1 30h-8Z"/><path stroke="#fff4" stroke-width="2" stroke-dasharray="3 3" d="M${X - o + 3} 66h${2 * o - 6}M${X - w + 1} 84h${2 * w - 2}"/>`, rüstung: `<path fill="none" stroke="#fff7" stroke-width="1.6" d="M60 40v44M${X - o + 2} 62q${o - 2} 12 ${2 * o - 4} 0M${X - w} 82h${2 * w}M${X - h + 1} 93h${2 * h - 2}"/><circle cx="${X - s}" cy="46" r="8" fill="#b9c3d1" stroke="#0003"/><circle cx="${X + s}" cy="46" r="8" fill="#b9c3d1" stroke="#0003"/>`,
      magie: `<path fill="#e7c65a" d="M${X - w - 1} 81h${2 * w + 2}v4h-${2 * w + 2}Z"/><path fill="#e7c65a" d="M60 52l2 5 5 1-4 3 1 5-4-3-4 3 1-5-4-3 5-1Z"/>`, kimono: `<path fill="#f7e9d8" d="M53 37h5l9 26-4 4Z"/><path fill="none" stroke="#f7e9d8" stroke-width="3" d="M67 37L52 70"/><path fill="#33446e" d="M${X - w - 2} 72h${2 * w + 4}v14h-${2 * w + 4}Z"/><g fill="#f4b9c7"><circle cx="50" cy="118" r="3"/><circle cx="68" cy="132" r="3"/><circle cx="55" cy="148" r="3"/></g>`,
    }[k] || '';
    const legs = long ? `<path fill="${low}" d="M${X - h} 103h${2 * h}l5 60H${X - h - 5}Z"/>` : `<path fill="${low}" d="M${X - h} 103h${2 * h}l-3 60H${X + 2}l-2-44-2 44H${X - h + 3}Z"/>`;
    return `<g transform="translate(60 160) scale(${big}) translate(-60 -160)">${b.haarlaenge === 'lang' ? `<path fill="${hair}" d="M46 18h28l3 34H43Z"/>` : ''}<g fill="none" stroke-linecap="round" stroke-linejoin="round" stroke-width="${a * 1.25}"><path stroke="${skin}" d="M${X - Math.max(s, h) - 3} 99v5M${X + Math.max(s, h) + 3} 99v5"/><path stroke="${top}" d="${arm(-1) + arm(1)}"/><path stroke="#0002" d="${arm(-1) + arm(1)}"/></g>
      ${legs}<path fill="${skin}" d="M55.5 26h9v13h-9Z"/><path fill="${top}" d="${trunk}"/>${more}<ellipse cx="60" cy="19" rx="9.5" ry="11.5" fill="${skin}"/><path fill="${hair}" d="M49.5 21C47 6 53 4 60 4s13 2 10.5 17c-1-6-4-9-10.5-9s-9.5 3-10.5 9Z"/></g>`;
  },
  ANY: '<circle cx="60" cy="66" r="25" fill="none" stroke="#fff9" stroke-width="3.5" stroke-dasharray="6 7" stroke-linecap="round"/><path stroke="#fff9" stroke-width="3.5" stroke-linecap="round" d="M50 66h.1M60 66h.1M70 66h.1"/>',
  svg: (inside, box = '0 0 120 160') => `<svg class="lk-art" viewBox="${box}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">${inside}</svg>`,
  /* Zeichnung für eine Karte: neutrale Figur, nur das eine Merkmal ist gesetzt */
  card(g, o, color, sex) {
    if (!o) return this.svg(this.ANY);
    const b = { sex, haarlaenge: sex === 'm' ? 'sehr_kurz' : 'schulter' }, c = {};
    if (g === 'augen') return this.svg(this.eye(color), '0 0 120 90');
    if (g === 'extras') b.extras = [o]; else b[g] = o;
    if (g === 'haarfarbe') { c.haar = color; b.haarlaenge = sex === 'm' ? 'kurz' : 'lang'; } if (g === 'haut') c.haut = color;
    if (g === 'frisur' && ['offen', 'halboffen'].includes(o)) b.haarlaenge = 'lang'; if (g === 'haarart') b.haarlaenge = sex === 'm' ? 'kurz' : 'lang'; if (g === 'gesicht') b.frisur = 'zurück';
    if (g === 'groesse') return this.svg('<path stroke="#fff4" stroke-width="1.5" stroke-dasharray="3 4" d="M8 6h104M8 32h104M8 58h104"/>' + this.body({}, c, { klein: .74, mittel: .87, groß: 1 }[o]));
    if (['statur', 'kleidung'].includes(g)) return this.svg(this.body(b, c), '7 -2 106 141.3');
    if (g === 'brust') return this.svg(this.body(b, c), '18 26 84 112'); if (g === 'hintern') return this.svg(this.body(b, c), '14 60 92 122.7');
    if (g === 'extras' && o === 'tattoo') return this.svg(`<path fill="${this.TOP}" d="M30 0h60l4 52H26Z"/><path fill="${this.SKIN}" d="M32 50h56l-5 112H42Z"/><g fill="none" stroke="#2d3a55" stroke-width="4" stroke-linecap="round"><path d="M46 78q14-16 28 0t-14 26q-16-10-14-26Z"/><path d="M60 104v26M50 116q10 8 20 0"/></g>`);
    return this.svg(this.head(b, c), g === 'schminke' ? '28 36 64 64' : g === 'extras' ? '18 26 84 112' : g === 'frisur' || g === 'ohren' || g === 'haarart' ? '6 1 108 144' : g === 'haarlaenge' ? '-14 8 148 197.3' : g === 'haarfarbe' ? '2 14 116 154.7' : '14 22 92 122.7');
  },
};

const LOOKS = {
  data: null,
  async load() { return this.data ??= await api('/api/chat/figures/looks'); },
  group(id) { return id === 'extras' ? { id, name: 'Besonderes', sex: 'wmd', options: this.data.extras.map(([o, t, card]) => [o, t, '', card]) } : this.data.groups.find(g => g.id === id); },
  fits: (g, ed) => g.sex.includes(ed.sex()) && (!g.drawn || ed.look.stil === 'anime'),
  has: (ed, g, o) => g === 'extras' ? o ? !!ed.look.bau.extras?.includes(o) : !ed.look.bau.extras : (ed.look.bau[g] || '') === o,
  color(ed, g) { return this.group(g).options.find(o => o[0] === ed.look.bau[g])?.[2]; },
  /* Name dessen, was gewählt ist; '' heißt egal */
  named(ed, g) { return this.group(g.id).options.filter(o => this.has(ed, g.id, o[0])).map(o => o[1]).join(', '); },
  picture(ed, g, [o, , color, card]) {
    const s = ed.sex() === 'm' ? 'm' : 'w', v = card && this.data.cards[ed.look.stil]?.[s]?.[card];
    return v ? `<img src="/karten/${ed.look.stil}/${s}/${card}.webp?v=${v}" alt="" loading="lazy" decoding="async" draggable="false">` : DOLL.card(g.id, o, color, s);
  },
  // -------------------------------------------- Reihen mit Karten
  row(ed, g) {
    const tile = x => `<button type="button" class="lk-tile" data-g="${g.id}" data-o="${x[0]}" aria-pressed="false" tabindex="-1">${this.picture(ed, g, x)}<span>${x[1]}</span><i class="lk-mark" aria-hidden="true">✓</i></button>`;
    return `<section class="lk-pick" data-row="${g.id}"><h3 id="lk-${g.id}">${g.name} <small></small></h3><div class="lk-strip"><button type="button" class="lk-go" data-by="-1" tabindex="-1" aria-hidden="true">‹</button>
      <div class="lk-deck" role="group" aria-labelledby="lk-${g.id}">${tile(['', g.id === 'extras' ? 'nichts davon' : 'egal'])}${g.options.map(tile).join('')}</div><button type="button" class="lk-go" data-by="1" tabindex="-1" aria-hidden="true">›</button></div></section>`;
  },
  /* Reihen neu aufbauen: am Anfang und wenn Geschlecht oder Bildstil wechseln */
  rows(ed) {
    ed.seen?.disconnect(); ed.seen = new ResizeObserver(l => l.forEach(x => this.edges(x.target)));
    for (const [id, , groups] of this.data.tabs) {
      const box = $(`[data-rows=${id}]`, ed.el); box.innerHTML = groups.map(g => this.group(g)).filter(g => this.fits(g, ed)).map(g => this.row(ed, g)).join('');
      $$('.lk-deck', box).forEach(d => { d.onscroll = () => this.edges(d); d.onkeydown = e => this.keys(d, e); ed.seen.observe(d); });
      $$('.lk-tile', box).forEach(t => { t.onclick = () => this.choose(ed, t); });
      $$('.lk-tile img', box).forEach(i => { i.onerror = () => { const t = i.parentElement, x = this.group(t.dataset.g).options.find(o => o[0] === t.dataset.o); i.outerHTML = DOLL.card(t.dataset.g, t.dataset.o, x[2], ed.sex()); }; });
      $$('.lk-go', box).forEach(b => { b.onclick = () => { const d = b.parentElement.children[1]; d.scrollBy({ left: b.dataset.by * d.clientWidth * .75, behavior: 'smooth' }); }; });
    }
    this.mark(ed); this.center(ed, false);
  },
  edges(d) { const p = d.parentElement; p.classList.toggle('lk-left', d.scrollLeft > 4); p.classList.toggle('lk-right', d.scrollLeft + d.clientWidth < d.scrollWidth - 4); },
  keys(d, e) {
    const all = $$('.lk-tile', d), i = all.indexOf(document.activeElement), n = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: all.length - 1 }[e.key];
    if (n == null || i < 0) return;
    e.preventDefault(); const t = all[Math.max(0, Math.min(all.length - 1, n))]; all.forEach(x => { x.tabIndex = x === t ? 0 : -1; }); t.focus({ preventScroll: true }); this.middle(t);
  },
  middle(t, smooth = true) { const d = t.parentElement; if (d.scrollWidth > d.clientWidth) d.scrollTo({ left: t.offsetLeft - (d.clientWidth - t.offsetWidth) / 2, behavior: smooth ? 'smooth' : 'auto' }); },
  center(ed, smooth) { $$('.lk-deck', ed.el).forEach(d => { const t = $('[aria-pressed=true]', d); if (t && d.clientWidth) this.middle(t, smooth); this.edges(d); }); },
  choose(ed, t) {
    const { g, o } = t.dataset, b = ed.look.bau;
    if (g === 'extras' && o) { const s = new Set(b.extras || []); if (!s.delete(o)) s.add(o); if (s.size) b.extras = [...s]; else delete b.extras; } else if (this.has(ed, g, o)) return this.middle(t); else if (o) b[g] = o; else delete b[g];
    ed.touched(); this.mark(ed); this.middle(t); $$('.lk-tile', t.parentElement).forEach(x => { x.tabIndex = x === t ? 0 : -1; });
  },
  /* Haken, Überschriften und Vorschau auf den Stand der Auswahl bringen, ohne etwas neu aufzubauen */
  mark(ed) {
    $$('.lk-pick', ed.el).forEach(p => {
      const all = $$('.lk-tile', p); all.forEach(t => t.setAttribute('aria-pressed', String(this.has(ed, t.dataset.g, t.dataset.o)))); $('h3 small', p).textContent = this.named(ed, { id: p.dataset.row });
      const now = all.find(t => t.getAttribute('aria-pressed') === 'true') || all[0]; all.forEach(t => { t.tabIndex = t === now ? 0 : -1; });
    });
    const words = this.data.tabs.flatMap(t => t[2]).map(g => this.group(g)).filter(g => this.fits(g, ed)).map(g => [g.id === 'extras' ? '' : g.name, this.named(ed, g)]).filter(x => x[1]);
    $('.mk-words', ed.el).innerHTML = words.length ? words.map(([a, v]) => `<span>${a ? `<small>${a}</small> ` : ''}${v}</span>`).join('') : '<p class="hint">Noch ist alles egal: Dann entscheidet der Zufall beim Malen.</p>';
    this.frame(ed);
  },
  random(ed) {
    const any = l => l[Math.floor(Math.random() * l.length)], real = ed.look.stil === 'foto', odd = { haarfarbe: ['blau', 'türkis', 'grün', 'lila', 'rosa', 'silber', 'weiß'], augen: ['rot', 'lila', 'gold', 'rosa'], haarlaenge: ['glatze'] };
    ed.look.bau = Object.fromEntries(this.data.groups.filter(g => this.fits(g, ed)).filter(g => !['ohren', 'kleidung'].includes(g.id) || !real && Math.random() < 0.4).map(g => [g.id, any(g.options.filter(o => !real || !odd[g.id]?.includes(o[0])))[0]]));
    const some = this.data.extras.filter(() => Math.random() < 0.12).map(x => x[0]); if (some.length) ed.look.bau.extras = some;
  },

  // -------------------------------------------- Fenster: Reiter und Vorschau
  /* ed: { kind, el, look: { stil, bau }, sex(), touched(), form() } */
  mount(ed) {
    const el = ed.el, change = () => { ed.touched(); this.mark(ed); this.center(ed, true); };
    const styles = () => { $('.mk-style', el).innerHTML = MAKER.styles(ed.look.stil); $$('.mk-style [data-stil]', el).forEach(b => { b.setAttribute('aria-pressed', String(b.dataset.stil === ed.look.stil)); b.onclick = () => { if (b.dataset.stil === ed.look.stil) return; ed.look.stil = b.dataset.stil; ed.touched(); styles(); this.rows(ed); $('.mk-style .active', el).focus(); }; }); };
    $('[data-k=geschlecht]', el).addEventListener('change', () => this.rows(ed));
    for (const k of ['alter', 'aussehen']) $(`[data-k=${k}]`, el).addEventListener('input', () => this.frame(ed));
    $('[data-dice]', el).onclick = () => { this.random(ed); change(); };
    $('[data-none]', el).onclick = () => { ed.look.bau = {}; change(); };
    $('[data-paint]', el).onclick = () => this.paint(ed);
    const tabs = $$('.mk-tabs button', el);
    tabs.forEach((b, i) => { b.onclick = () => this.tab(ed, b.dataset.tab); b.onkeydown = e => { const n = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key]; if (n == null) return; e.preventDefault(); const t = tabs[(n + tabs.length) % tabs.length]; this.tab(ed, t.dataset.tab); t.focus(); }; });
    styles(); ed.tab = 'gesicht'; this.rows(ed);
  },
  tab(ed, id) {
    ed.tab = id;
    $$('.mk-tabs button', ed.el).forEach(b => { const on = b.dataset.tab === id; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
    $$('.mk-pane', ed.el).forEach(p => p.classList.toggle('hidden', p.dataset.pane !== id));
    this.center(ed, false); this.frame(ed);
  },
  state: ed => JSON.stringify([ed.look.stil, Object.entries(ed.look.bau).sort(), ed.sex(), $('[data-k=alter]', ed.el).value.trim(), $('[data-k=aussehen]', ed.el).value.trim()]),
  /* Bild links: gemalt, sonst eine Skizze aus der Auswahl */
  frame(ed) {
    const now = this.state(ed); if (!ed.shot && this.shot?.was === now) ed.shot = this.shot;  // nach einem Fehler beim Speichern geht das Fenster neu auf
    const s = ed.shot, b = ed.look.bau, c = { haar: this.color(ed, 'haarfarbe'), haut: this.color(ed, 'haut'), augen: this.color(ed, 'augen') }, whole = ['koerper', 'kleidung'].includes(ed.tab), sex = ed.sex(), fit = Object.fromEntries(Object.entries(b).filter(([k]) => this.fits(this.group(k), ed)));
    const hair = fit.haarlaenge || (sex === 'm' ? 'sehr_kurz' : 'schulter'), h = s ? `<img src="${s.src}" alt="Gemalte Vorschau">` : whole ? DOLL.svg(DOLL.body({ ...fit, haarlaenge: ['lang', 'sehr_lang', 'schulter'].includes(hair) ? 'lang' : '' }, c, { klein: .86, groß: 1.03 }[fit.groesse] || .95)) : DOLL.svg(DOLL.head({ ...fit, sex, haarlaenge: hair }, c));
    const box = $('.mk-pic', ed.el), art = $('.mk-art', box); if (art._h !== h) { art._h = h; art.innerHTML = h; }
    $('.mk-note', ed.el).textContent = !s ? 'Skizze aus deiner Auswahl' : s.was === now ? 'So könnte die Figur aussehen' : 'Gemalt vor deiner letzten Änderung';
    const run = ed.run; box.classList.toggle('busy', !!run); $('.mk-step', box).textContent = run?.step || ''; $('[data-paint]', ed.el).textContent = run ? 'Abbrechen' : s ? '🎨 Neu malen' : '🎨 Vorschau malen';
  },
  /* Vorschau malen lassen. Geht das Fenster zu oder drückt jemand Abbrechen, hört auch das Malen auf */
  async paint(ed) {
    if (ed.run) { ed.run.stop = true; ed.run = null; return this.frame(ed); }
    const run = ed.run = { step: 'Einen Moment …' }, was = this.state(ed), on = () => !run.stop && ed.el.isConnected && $('.mk-pic', ed.el), url = '/api/chat/figures/preview/'; this.frame(ed);
    let id, d = null;
    try { id = (await post(`/api/chat/figures/${ed.kind}/preview`, { form: ed.form() })).id; } catch (e) { d = { error: e.message }; }
    for (let lost = 0; !d && on();) {
      let x = null; try { x = await api(url + id); lost = 0; } catch (e) { if (e.status === 400 || ++lost > 5) d = { error: e.message }; }
      if (x && x.state !== 'läuft') d = x; else if (x && on()) { run.step = x.step; this.frame(ed); }
      for (let i = 0; !d && i < 5 && on(); i++) await sleep(100);
    }
    if (id) del(url + id).catch(() => {});  // abgebrochen oder abgeholt: Der Server vergisst das Bild
    if (!on()) return;
    ed.run = null; if (d.image) ed.shot = this.shot = { src: d.image, was }; else toast(d.error, 'err');
    this.frame(ed);
  },
};
