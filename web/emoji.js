/* Emojis im Chat: die Auswahl neben dem Eingabefeld, die Reaktionen an einer Nachricht und große Emojis, wenn sonst nichts dasteht. */
const EMOJI = {
  QUICK: ['👍', '❤️', '😂', '😮', '😢', '🙏'],
  // Je Gruppe: Zeichen für den Reiter, Name, dann „Emoji Suchworte“, getrennt mit |
  SETS: [['😀', 'Gesichter', '😀 grinsen lachen froh|😃 lachen froh|😄 lachen freuen|😁 strahlen grinsen|😆 lachen haha|😅 schwitzen puh peinlich|😂 tränen lachen haha witz|🤣 kringeln lachen haha|🙂 lächeln|🙃 verkehrt ironie|😉 zwinkern|😊 lächeln lieb rot|😇 engel brav|🥰 verliebt herzen lieb|😍 verliebt herzaugen|🤩 begeistert sterne wow|😘 kuss|😗 kuss|😚 kuss|😙 kuss|🥲 träne lächeln gerührt|😋 lecker|😛 zunge frech|😜 zunge zwinkern frech|🤪 verrückt|😝 zunge|🤑 geld reich|🤗 umarmung drücken|🤭 kichern ups|🫢 oh ups|🫣 gucken peinlich|🤫 psst leise geheim|🤔 denken hm überlegen|🫡 salutieren jawohl|🤐 mund zu geheim|🤨 skeptisch augenbraue|😐 neutral|😑 genervt|😶 sprachlos stumm|🫥 unsichtbar|😏 schmunzeln frech|😒 genervt unzufrieden|🙄 augen rollen genervt|😬 oh oh peinlich zähne|🤥 lügen nase|😌 erleichtert ruhig|😔 traurig nachdenklich|😪 müde|🤤 sabbern lecker|😴 schlafen müde zzz|🥱 gähnen müde|😷 maske krank|🤒 fieber krank|🤕 verletzt kopf|🤢 übel schlecht|🤮 kotzen eklig|🤧 niesen erkältung krank|🥶 kalt frieren|🥴 benommen|😵 schwindelig|🤯 kopf explodiert wow|🤠 cowboy|🥳 party feiern geburtstag|🥸 verkleidet|😎 cool sonnenbrille|🤓 nerd brille streber|🧐 monokel prüfen|😕 verwirrt|🫤 na ja|😟 besorgt|🙁 traurig|☹️ traurig|😮 oh staunen|😯 staunen|😲 schock staunen|😳 rot peinlich|🥺 bitte betteln hundeblick|🥹 gerührt tränen|😦 entsetzt|😨 angst|😰 angst schweiß|😥 traurig erleichtert|😢 weinen traurig|😭 heulen weinen|😱 schreien schock angst|😖 gequält|😣 gequält|😞 enttäuscht|😓 schweiß|😩 fertig müde|😫 fertig müde|😤 schnauben wütend stolz|😡 wütend sauer|😠 sauer böse|🤬 fluchen wütend|😈 teufel frech|👿 teufel böse|💀 tot totenkopf lachen|☠️ totenkopf|💩 kacke haufen|🤡 clown|👻 geist halloween|👽 alien|🤖 roboter|😺 katze|😹 katze lachen|😻 katze verliebt|🙀 katze schock|😿 katze traurig|🙈 affe nichts sehen peinlich|🙉 affe nichts hören|🙊 affe nichts sagen'],
    ['👋', 'Hände und Leute', '👋 winken hallo tschüss|🤚 hand|✋ hand stopp|🖖 spock|👌 ok perfekt|🤌 italienisch was|🤏 klein bisschen|✌️ peace sieg|🤞 daumen drücken glück|🫰 fingerherz|🤟 liebe rock|🤘 rock metal|🤙 anrufen locker|👈 links|👉 rechts du|👆 oben|👇 unten|☝️ achtung eins|👍 daumen hoch gut ja|👎 daumen runter schlecht nein|✊ faust|👊 faust|🤛 faust|🤜 faust|👏 klatschen applaus|🙌 hurra hände|🫶 herz hände|🤲 hände|🤝 handschlag deal abgemacht|🙏 bitte danke beten|✍️ schreiben|💅 nägel|🤳 selfie|💪 stark muskel kraft|👀 augen gucken|🧠 gehirn schlau|🤷 schulterzucken keine ahnung|🤷‍♀️ schulterzucken keine ahnung|🤷‍♂️ schulterzucken keine ahnung|🤦 facepalm|🤦‍♀️ facepalm|🤦‍♂️ facepalm|🙋 melden hier|🙅 nein stopp|🙆 ok|💁 bitte sehr|🙇 verbeugen entschuldigung|💃 tanzen party|🕺 tanzen party|🚶 gehen|🏃 rennen laufen eile|🧘 yoga ruhe|🛌 schlafen bett|🥷 ninja|🦸 held|🧙 zauberer|🧛 vampir|🧟 zombie|🧚 fee|🎅 weihnachtsmann|👑 krone könig königin'],
    ['❤️', 'Herzen und Zeichen', '❤️ herz liebe rot|🧡 herz orange|💛 herz gelb|💚 herz grün|💙 herz blau|🩵 herz hellblau|💜 herz lila|🩷 herz rosa|🖤 herz schwarz|🤍 herz weiß|🤎 herz braun|💔 gebrochen herz traurig|❤️‍🔥 herz feuer|❤️‍🩹 herz heilen|💕 herzen liebe|💞 herzen|💓 herz klopfen|💗 herz|💖 herz funkeln|💘 herz pfeil|💝 herz geschenk|💯 hundert genau|💢 wütend|💥 knall bumm|💫 schwindel stern|💬 sprechblase reden|💭 gedanke|💤 schlafen zzz|✅ haken fertig ja|❌ kreuz nein falsch|❓ frage|❗ achtung ausrufezeichen|⁉️ was frage|⚠️ warnung achtung|🚫 verboten|♻️ recycling|🆗 ok|🆒 cool|🔝 top|🔜 bald|⏰ wecker uhr zeit|⏳ sanduhr warten|🔔 glocke|🔕 stumm|🎵 musik note|🎶 musik noten|➡️ rechts pfeil|⬅️ links pfeil|⬆️ hoch pfeil|⬇️ runter pfeil|🏁 ziel|🚩 rote flagge warnung|🏳️‍🌈 regenbogen flagge|🇩🇪 deutschland|🇦🇹 österreich|🇨🇭 schweiz'],
    ['🐶', 'Tiere und Natur', '🐶 hund|🐱 katze|🐈 katze|🐈‍⬛ katze schwarz|🐕 hund|🐭 maus|🐹 hamster|🐰 hase|🦊 fuchs|🐻 bär|🐼 panda|🐨 koala|🐯 tiger|🦁 löwe|🐮 kuh|🐷 schwein|🐸 frosch|🐵 affe|🐔 huhn|🐧 pinguin|🐦 vogel|🐤 küken|🦆 ente|🦉 eule|🦇 fledermaus|🐺 wolf|🐴 pferd|🦄 einhorn|🐝 biene|🦋 schmetterling|🐌 schnecke|🐞 marienkäfer|🐢 schildkröte|🐍 schlange|🦖 dino|🐙 krake|🐟 fisch|🐬 delfin|🐳 wal|🦈 hai|🦔 igel|🐾 pfoten|🌸 blüte blume|🌹 rose blume|🌻 sonnenblume|🌷 tulpe blume|💐 blumenstrauß|🍀 glück klee|🌵 kaktus|🎄 weihnachten baum|🌳 baum|🍁 herbst blatt|🍂 herbst blätter|🍄 pilz|🌞 sonne|🌝 mond|🌚 mond|🌙 mond nacht|⭐ stern|🌟 stern|✨ funkeln glitzer|⚡ blitz gewitter|🔥 feuer heiß stark|🌈 regenbogen|☀️ sonne|⛅ wolken|☁️ wolke|🌧️ regen|⛈️ gewitter|❄️ schnee kalt|⛄ schneemann|🌊 welle meer|🌍 erde welt'],
    ['🍕', 'Essen und Trinken', '🍏 apfel|🍎 apfel|🍐 birne|🍊 orange|🍋 zitrone|🍌 banane|🍉 melone|🍇 trauben|🍓 erdbeere|🫐 blaubeeren|🥝 kiwi|🥑 avocado|🥕 karotte|🌽 mais|🥔 kartoffel|🥐 croissant|🍞 brot|🥨 brezel|🧀 käse|🥚 ei|🍳 spiegelei kochen|🥞 pfannkuchen|🧇 waffel|🥓 speck|🍔 burger|🍟 pommes|🍕 pizza|🌭 hotdog|🥪 sandwich|🥙 döner|🌯 wrap|🥗 salat|🍝 nudeln spaghetti|🍜 suppe ramen|🍲 eintopf|🍛 curry|🍣 sushi|🍚 reis|🍦 eis|🍨 eis|🍩 donut|🍪 keks|🎂 torte geburtstag|🍰 kuchen|🧁 muffin|🍫 schokolade|🍬 bonbon|🍭 lolli|🍿 popcorn kino|☕ kaffee|🍵 tee|🧃 saft|🥤 cola|🧋 bubble tea|🍺 bier|🍻 prost bier|🥂 sekt prost|🍷 wein|🍸 cocktail|🍹 cocktail|🥃 whisky|🍽️ essen teller'],
    ['⚽', 'Freizeit und Reisen', '⚽ fußball|🏀 basketball|🏈 football|🎾 tennis|🏐 volleyball|🎱 billard|🏓 tischtennis|🏸 badminton|🥊 boxen|🏋️ gym gewichte|🚴 rad fahren|🏊 schwimmen|🧗 klettern|⛷️ ski|🎮 zocken spiel konsole|🕹️ spiel|🎲 würfel spiel|♟️ schach|🧩 puzzle|🎯 dart ziel|🎳 bowling|🎨 malen kunst|🎬 film|🎤 singen karaoke|🎧 musik kopfhörer|🎸 gitarre|🎹 klavier|🥁 trommel|🎭 theater|🎪 zirkus|🏆 pokal gewonnen|🥇 gold erster|🎉 party konfetti feiern|🎊 konfetti|🎈 luftballon geburtstag|🎁 geschenk|🎆 feuerwerk silvester|🎃 kürbis halloween|🚗 auto|🚕 taxi|🚌 bus|🚓 polizei|🚑 krankenwagen|🚒 feuerwehr|🏎️ rennwagen|🏍️ motorrad|🚲 fahrrad|🛴 roller|🚆 zug bahn|🚇 u-bahn|✈️ flugzeug urlaub|🚀 rakete|🚢 schiff|⛵ boot|🏖️ strand urlaub|🏕️ zelten camping|⛰️ berg|🏠 haus zuhause|🏢 büro arbeit|🏥 krankenhaus|🏰 schloss|🗺️ karte'],
    ['💡', 'Dinge', '📱 handy|💻 laptop computer|🖥️ computer pc|⌨️ tastatur|🖱️ maus|📷 foto kamera|📸 foto selfie|🎥 kamera film|📺 fernseher|📞 telefon anrufen|🔋 akku|🪫 akku leer|🔌 stecker|💡 idee licht|🔦 taschenlampe|🕯️ kerze|💸 geld weg|💶 geld euro|💰 geld|💳 karte zahlen|💎 diamant|🔧 schraubenschlüssel reparieren|🔨 hammer|🪛 schraubenzieher|🧰 werkzeug|🔪 messer|💣 bombe|🛡️ schild|🔑 schlüssel|🔒 schloss zu|🔓 offen|🛋️ sofa|🛏️ bett|🚿 dusche|🚽 klo|🧻 klopapier|🧹 besen putzen|🧺 wäsche|🧸 teddy|📦 paket|✉️ brief|📌 pin|📎 büroklammer|✂️ schere|📝 notiz schreiben|📚 bücher lernen|📖 buch lesen|📅 kalender termin|📈 hoch|📉 runter|🔍 suchen lupe|💊 tablette medizin|💉 spritze|🩹 pflaster|🌡️ fieber thermometer|🎓 abschluss uni|👓 brille|🕶️ sonnenbrille|👕 t-shirt|👖 jeans hose|🧥 jacke|🧦 socken|👗 kleid|👟 schuhe|🧢 kappe|🎒 rucksack|☂️ regenschirm|💍 ring heiraten|🗑️ müll|🚬 zigarette']],
  all: null,
  list() { return this.all ||= this.SETS.map(([, name, text]) => [name, text.split('|').map(t => { const i = t.indexOf(' '); return [t.slice(0, i), t.slice(i + 1)]; })]); },
  last() { let l = []; try { l = JSON.parse(localStorage.getItem('wai-emoji')) || []; } catch { /* unlesbar: leer */ } return l.filter(e => typeof e === 'string'); },
  used(e) { localStorage.setItem('wai-emoji', JSON.stringify([e, ...this.last().filter(x => x !== e)].slice(0, 24))); },

  /* Nur Emojis und höchstens drei? Dann werden sie groß gezeigt */
  big(text) {
    const t = (text || '').trim(); if (!t || t.length > 60) return false;
    const parts = [...new Intl.Segmenter('de', { granularity: 'grapheme' }).segment(t.replace(/\s+/g, ''))].map(s => s.segment);
    return parts.length <= 3 && parts.every(p => /^(?:\p{Extended_Pictographic}|\p{Regional_Indicator}{2})/u.test(p));
  },
  /* Kleine Schilder unter der Nachricht: gleiche zusammen, dazu, von wem sie sind */
  chips(m, name, cls) {
    if (!m.react?.length) return '';
    const by = new Map(); for (const r of m.react) by.set(r.mark, [...(by.get(r.mark) || []), r]);
    return `<span class="${cls}">${[...by].map(([e, l]) => `<button data-a="mark" data-e="${esc(e)}" class="${l.some(r => r.me) ? 'on' : ''}" title="${esc(l.map(r => r.me ? 'Du' : name(r)).join(', '))}">${esc(e)}${l.length > 1 ? `<small>${l.length}</small>` : ''}</button>`).join('')}</span>`;
  },

  // -------------------------------------------- Auswahl (nur am PC, das Handy hat seine eigene Tastatur)
  el: null, by: null,
  close() { if (!this.el) return; this.el.remove(); this.el = this.by = null; },
  place(at) {
    const r = at.getBoundingClientRect(), b = this.el.getBoundingClientRect();
    this.el.style.left = Math.max(6, Math.min(r.left, innerWidth - b.width - 6)) + 'px';
    this.el.style.top = (r.top - b.height - 6 > 6 ? r.top - b.height - 6 : Math.min(r.bottom + 6, innerHeight - b.height - 6)) + 'px';
  },
  /* stay: offen lassen, damit man mehrere hintereinander setzen kann */
  open(at, done, stay = false) {
    if (this.el && this.by === at) return this.close();
    this.close();
    const el = this.el = document.createElement('div'); el.className = 'emo'; this.by = at;
    el.innerHTML = `<input placeholder="Emoji suchen …" data-noac autocomplete="off" aria-label="Emoji suchen"><nav>${this.SETS.map(([e, n], i) => `<button type="button" data-s="${i}" title="${n}">${e}</button>`).join('')}</nav><div class="emo-all"></div>`;
    document.body.appendChild(el);
    const box = $('.emo-all', el), inp = $('input', el), cell = ([e, w]) => `<button type="button" data-e="${esc(e)}" title="${esc(w || '')}">${esc(e)}</button>`;
    const show = q => {
      const all = this.list(), words = q.toLowerCase().split(/\s+/).filter(Boolean);
      if (words.length) { const hits = all.flatMap(([, l]) => l).filter(([e, w]) => words.every(x => e === x || w.split(' ').some(y => y.startsWith(x)))); box.innerHTML = hits.length ? `<div>${hits.map(cell).join('')}</div>` : '<p class="hint">Nichts gefunden.</p>'; return; }
      const last = this.last();
      box.innerHTML = (last.length ? `<small>Zuletzt benutzt</small><div>${last.map(e => cell([e])).join('')}</div>` : '') + all.map(([n, l], i) => `<small data-g="${i}">${n}</small><div>${l.map(cell).join('')}</div>`).join('');
    };
    show(''); this.place(at); inp.focus();
    inp.oninput = () => { show(inp.value); box.scrollTop = 0; };
    el.onkeydown = e => {
      if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); this.close(); done(null); }
      if (e.key === 'Enter' && e.target === inp) { e.preventDefault(); const b = $('[data-e]', box); if (b && inp.value.trim()) b.click(); }
    };
    el.onclick = e => {
      const s = e.target.closest('[data-s]'), b = e.target.closest('[data-e]');
      if (s) { inp.value = ''; show(''); box.scrollTop = $(`[data-g="${s.dataset.s}"]`, box).offsetTop - box.offsetTop; }
      if (b) { this.used(b.dataset.e); if (!stay) this.close(); done(b.dataset.e); }
    };
  },
  /* An der Schreibmarke einsetzen, so als hätte man es getippt */
  type(inp, e) {
    const a = inp.selectionStart ?? inp.value.length, b = inp.selectionEnd ?? a;
    inp.setRangeText(e, a, b, 'end'); inp.dispatchEvent(new Event('input', { bubbles: true }));
  },
  /* Die sechs üblichen und ＋ für alle anderen. now: was schon daran hängt */
  react(at, now, done) {
    if (this.el && this.by === at) return this.close();
    this.close();
    const el = this.el = document.createElement('div'); el.className = 'emo emo-quick'; this.by = at;
    el.innerHTML = this.QUICK.map(e => `<button type="button" data-e="${e}" class="${e === now ? 'on' : ''}">${e}</button>`).join('') + '<button type="button" data-more title="Alle Emojis">＋</button>';
    document.body.appendChild(el); this.place(at); $('button', el).focus();
    el.onkeydown = e => {
      const l = $$('button', el), i = l.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); this.close(); }
      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { e.preventDefault(); l[(i + (e.key === 'ArrowRight' ? 1 : -1) + l.length) % l.length].focus(); }
    };
    el.onclick = e => {
      const b = e.target.closest('button'); if (!b) return;
      if ('more' in b.dataset) { const r = el.getBoundingClientRect(); this.close(); return this.open({ getBoundingClientRect: () => r }, x => x && done(x)); }
      this.close(); done(b.dataset.e);
    };
  },
};
if (typeof CtxMenu !== 'undefined') {  // am PC
  document.addEventListener('pointerdown', e => { if (EMOJI.el && !e.target.closest('.emo') && e.target.closest('button') !== EMOJI.by) EMOJI.close(); }, true);
  addEventListener('hashchange', () => EMOJI.close()); addEventListener('resize', () => EMOJI.close());
}
