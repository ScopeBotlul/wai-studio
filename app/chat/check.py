"""Feste Prüfungen für Messenger-Antworten, reine Funktionen ohne Modell. Jede liefert einen Grund (→ Entwurf verwerfen) oder None.

Kleinigkeiten (Nachrichten nur aus Punkten, leere Rückfragen) werden still entfernt statt verworfen."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from . import emoji

_MARKS = '"„“”'
_DOTS = re.compile(r"^[\s.…]+$")
_STOCK = re.compile(r"^(?:und )?(?:du|dir|bei dir|selbst|und du|und selbst|was ist mit dir|wie gehts dir)\s*\?+$", re.I)
_NARR = re.compile(r"\*[^*]{2,}\*|^\s*\(.*\)\s*$|\((?:lacht|seufzt|grinst|schweigt|überlegt|tippt|pause)[^)]*\)|\[[^\]]+\]", re.I | re.M)
_CLOCK = re.compile(r"^\W*\d{1,2}[:.]\d{2}\W*$")
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d /-]{6,}\d)(?!\d)")
_LINK = re.compile(r"https?://|www\.|\b[\w-]+\.(?:de|com|net|org)\b", re.I)
PRICE = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:€|euro\b)", re.I)
COSTS = re.compile(r"\bwas (?:kostet|kosten|zahlst|verdienst|hast du .{0,30}bezahlt)|\bwie ?viel\b|\bwie teuer\b|\bwas soll\w* .{0,25}kosten\b|\bwas (?:willst|verlangst|hättest|nimmst|kriegst?|bekommst?|möchtest) (?:.{0,25}\b(?:dafür|für)\b|du\W*$)|"
                   r"\bpreis(?:e|vorschlag)?\b|\bangebot\b|\bwetten?\b", re.I | re.M)  # er fragt nach einem Betrag
_PHOTO = re.compile(r"\b(?:hier|guck|schau)\b[^.?!]{0,20}\b(?:foto|bild|selfie)\b|\b(?:foto|bild|selfie) (?:ist )?(?:geschickt|gesendet|kommt)\b", re.I)
_SEES = re.compile(r"\bdu siehst (?!das|du|es|ja|schon|mal)[^.?!\n]{0,40}\baus\b|\bsiehst du [^.?!\n]{0,20}\baus\b", re.I)
_EN = {"the", "you", "and", "what", "that", "this", "with", "your", "have", "just", "know", "really", "about", "because"}
STOP = set("""aber alle alles also andere anders auch auf aus bei bin bist bitte dann das dass dein deine dem den der des dich die dir doch dort
 durch ein eine einem einen einer eines einfach etwas für ganz gar gegen gerade gern gestern gibt gut haben habe hast hat hatte heute hier immer
 ist ja jede jeder jetzt kann kannst kein keine klar können könnte lange mach machen macht mal mehr mein meine mich mir mit morgen muss musst nach
 nicht nichts noch nur oder ohne schon sehr sein seit sich sie sind soll sollte um und uns unter vielleicht viel vom von vor wann war waren warum
 was weil weiß weißt wenn wer werden wie wieder will wir wird wirklich wohl wollte würde zeit zu zum zur eigentlich gerade halt eben sag sagen
 gesagt geschrieben schreib schreiben kommt kommen gehen geht gehts lass lassen dafür dabei damit davon irgendwie irgendwas
 über beim habt wart beide beiden beides letzte letzten letztes selben hause mitten seid eurem eure euer unser unsere""".split())
# Lieblingswendungen des Modells: die ersten nie, die zweiten höchstens einmal in den letzten Antworten
_NEVER = re.compile(r"\bmein (?:hirn|kopf) macht überstunden\b|\barchäologisch|\bfast schon\b|\bbeleg(?:e|s)?\b(?! ?ist)|\bbelegschaft|\bkulinarisch|^\W*typisch\b|"
                    r"\bist ein (?:großes|starkes|schwieriges|kompliziertes|dehnbares|weites|schwaches) (?:wort|verb)\b", re.I | re.M)
_TICS = [re.compile(p, re.I) for p in (r"\bwenigstens\b", r"\bpriorität", r"\bmonitor\b", r"\boder (?:hast|bist|willst|ist|war|starrst|wird) [^?]{4,}\?",
                                       r"\bwarum (?:fragst du|die frage|willst du (?:das )?wissen)", r"^\W*klingt nach", r"^\W*ok ok\b", r"\bdu bist (?:echt|wirklich|ja) (?!da\b|lieb|süß|toll)",
                                       r"\bhoffnungslos", r"\bfall für\b", r"\bpasst (?:ja |echt )?zu (?:dir|dein)", r"\bhoffentlich verl", r"\bnicht (?:mehr )?zu retten\b")]
_FEELS = re.compile(r"\b(?:scheiße|scheisse|shit|fuck|mist|oh|oje|ach|autsch|krass|puh|tut mir (?:leid|echt leid)|das ist (?:hart|übel|mies))\b", re.I)  # davor ist „wie gehts dir?“ keine Floskel
_BROKEN = re.compile(r"\bschlafst\b|\bdie hat dich doch nicht mehr alle\b|[\[\]{}]")
_QUEST = re.compile(r"^(?:und |ja |ok |na |oder )?(?:(?:was|wie|wo|wer|wann|warum|wieso|woher|wohin|womit|welche[rsn]?)\s+(?:\w+\s+)?(?:hast|bist|willst|kannst|musst|machst|meinst|kommst|gehst|"
                    r"krieg|mach|soll|hab|bin|hat|ist|war|wars|gehts|heißt|kostet|soll|willste|haste|biste)\b)", re.I)  # „kannst du vergessen“ ist keine Frage
_NO_QUEST = re.compile(r"^(?:und |ja |ok |na |oder )?(?:was|wie|wo|wer|wann|warum|wohin) (?:du|er|sie|es|ihr|wir|ich|man) |^wer \w+ ist$|^wer hat, |\begal\b|^(?:und |ja |na )?(?:was|wie|wer) (?:hab|bin|hat|ist|war) (?:ich|der|die|das)\b", re.I)  # „was hab ich gelacht“, „wann ist mir egal“

# Fragen ohne Fragezeichen. Lieber eine übersehen als eine Aussage verdrehen: „kannst du vergessen“ und „hast du recht“ sind keine
_LEAD = re.compile(r"^(?:(?:und|ja|jaa+|na|nee|ok|okay|aber|also|äh|hm+|oh|ach|hey|he|sag mal|echt|wow|(?:ha){2,}|boah|moment|warte|mal ehrlich|ernsthaft)[, ]+)+", re.I)
_ASKS = re.compile(r"^(?:(?:was|wie|wo|wer|wann|warum|wieso|weshalb|woher|wohin|womit|wofür|worüber|wie ?viele?|welche[rsnm]?)(?: [\wäöüß]+){0,2}? (?!du\b)[a-zäöüß]+(?:st|ßt|zt) du\b|"
                   r"(?:was|wie|wo|wer|wann|warum|wieso|woher|wohin) (?:\w+ )?(?:ist|sind|war|hat|geht|gehts|macht|läuft|heißt|kommt|kostet|passiert|wars) (?:das|der|die|es|er|sie|dein\w*|denn|da|bei dir|dir|so|los|jetzt|mit)\b|"
                   r"(?:hast|bist|willst|kommst|magst|gehst|meinst|glaubst|machst|kennst|weißt|findest|fährst|schläfst|arbeitest|kochst|spielst|schaust|guckst|isst|trinkst|hörst|liest|bleibst|denkst|freust|vermisst|brauchst|hattest|warst|würdest|hättest|wärst) du\b|"
                   r"(?:kannst|könntest|darf|soll|kann) (?:du|ich) (?:mir|mich|dir|dich|mal|morgen|heute|bitte|kurz|auch|noch|vorbei\w*|was|dann)\b|"
                   r"(?:sollen|wollen|können|treffen) wir\b|(?:ist|war|hat|geht|wird) (?:das|es|er|sie|dir|bei dir|dein\w*|alles)\b(?! (?:mir|egal))|gibts? (?:es |bei dir |da |das |noch |was |heute )|"
                   r"seit wann\b|echt jetzt$|und (?:du|dir|bei dir|selbst|jetzt|dann)$)", re.I)
_STATES = re.compile(r"\b(?:vergessen|knicken|abhaken|egal|recht|selber|selbst schuld|schuld|verdient|gut gemacht|haste? davon|ja|halt|eben|eh|nicht glauben|was gelacht)\b|, (?:dann|so|musst|kannst|sag|komm|geh|ruf|nimm)\b|\bdann (?:musst|kannst|sag|komm|geh|ruf|nimm)\b|^(?:\w+ )?weißt du,|^(?:kann|darf) ich\b.*\bnicht\b", re.I)
_TAG = re.compile(r"(?:^|,| )\s*(?:oder|oder nicht|oder was|oder etwa nicht|stimmts|meinst du|findest du nicht|weißt du noch)$", re.I)


def _asks(s: str) -> bool:
    core = _LEAD.sub("", s) if not re.match(r"^(?:und (?:du|dir|bei dir|selbst|jetzt|dann)|echt jetzt)$", s, re.I) else s
    if len(s.split()) > 1 and _TAG.search(s):
        return True
    if len(s) >= 110 or _NO_QUEST.search(core) and not re.match(r"^wer (?:hat|war) (?:das|die|den) \w+", core, re.I) or re.match(r"^(?:was|wie) (?:ist|war) (?:das|der|die) \w+$", core, re.I):
        return False
    return bool(_ASKS.match(core) or _QUEST.match(core)) and not _STATES.search(core)


def marked(t: str) -> str:
    """Hinter eine Frage gehört ein Fragezeichen, auch mitten in der Nachricht und vor einem Emoji."""
    tail = emoji.TAIL.search(t)
    body, tail = (t[:tail.start()], t[tail.start():]) if tail else (t, "")
    out = []
    for s in re.split(r"(?<=[.!?…])(\s+)", body):
        plain = s[:-1] if re.search(r"[a-zäöüß0-9]\.$", s, re.I) else s
        out.append(plain + "?" if re.search(r"[a-zäöüß0-9]$", plain, re.I) and _asks(plain) else s)
    return "".join(out) + tail


# Fragen des Nutzers nach sich selbst: Was die Figur nicht weiß, darf sie nicht behaupten.
_ASKED = {"beruf": re.compile(r"\b(?:als was|was)\b.{0,12}\b(?:arbeite ich|ich arbeite|ich beruflich|mach ich beruflich)\b|\b(?:was|wie) (?:ist|war|heißt) (?:noch ?mal )?mein(?:e[nm])? (?:beruf|job)\b|"
                               r"\b(?:weißt|kennst|errätst|rate?) (?:du )?(?:\w+ ){0,2}mein(?:en)? (?:beruf|job)\b|\bwas mein (?:beruf|job) ist\b", re.I),
          "alter": re.compile(r"\bwie alt (?:bin ich|ich bin)\b", re.I),
          "wohnort": re.compile(r"\bwo (?:wohne ich|ich wohne|wohn ich)\b", re.I)}
_HINT = {"beruf": re.compile(r"\bich arbeite\b(?! (?:heute?|morgen|länger|noch|grade?|gerade)\b)|\barbeite (?:als|bei|in)\b|\bmein(?:e[mnr]?)? (?:arbeit|job|beruf|chef\w*|firma|büro|schicht|kolleg\w*)\b|\b(?:ausbildung|azubi|lehrling|studier\w*|uni)\b|"
                               r"\bbin (?:von beruf |gelernte?r? |auch |ja |doch )?(?!(?:wieder|immer|hier|sicher|leider|lieber|später|besser|eher|weiter|runter|rüber|drüber|super|sauer|locker|schwer|allein|darin|drin|dahin|schneller|unter|über|einer|dieser|bitter|heiser|"
                               r"nüchtern|munter|clever|euer|der|weiterhin|ohnehin|vorhin|mittendrin|kein|dein|mein|ein|hin|in)\b)\w+(?:er|in|ist|ent|eur|mann|frau|kraft)\b", re.I),
         "alter": re.compile(r"\b(?:bin|werde|geworden|alt)\b.{0,15}\b\d{2}\b(?! ?(?:uhr|min|std|stunde|sekunde|tage|euro|€|%|km|kilo|prozent|[:.,]\d))|\b\d{2}\b.{0,10}\b(?:jahre alt|geworden|alt)\b|\b\d{2}\.? geburtstag\b", re.I),
         "wohnort": re.compile(r"\bwohn\w*|\bkomm\w* aus (?!de[mr] (?:bett|dusche|haus|arbeit|büro|keller|stau)\b)|\bbin aus\b|\bzieh\w* (?:nach|um)\b|\bhier in \w+", re.I)}
_UNKNOWN = {"beruf": "{Mes} Beruf kennst du nicht.", "alter": "Wie alt {me} ist, weißt du nicht.", "wohnort": "Wo {me} wohnt, weißt du nicht."}
_HERS = re.compile(r"\bwas (?:machst|arbeitest) du\b|\bdein(?:en?|em)? (?:job|beruf|arbeit)\b|\bdu (?:denn |eigentlich |so )*beruflich\b|\barbeitest du\b", re.I)
_GUESS = re.compile(r"\brate?\b(?: mal)?|\bschätz|\btipp\b|\bwas (?:glaubst|denkst|meinst) du\b", re.I)     # er lässt raten
_TIP = re.compile(r"\btipp|\bschätz|\bhöchstens\b|\bungefähr\b|\bso um die\b|\bbestimmt\b|\bwahrscheinlich\b", re.I)  # sie rät
_GREET = re.compile(r"^\W*(?:gute[nr]? (?:nacht|morgen|abend|tag)(?: \w+)?|schlaf (?:gut|schön)(?: \w+)?|schönen? (?:abend|tag|feierabend|wochenende)|frohe[sn]? [\w ]+|guten rutsch|bis (?:dann|morgen|später|gleich))\W*$", re.I)
_MY = re.compile(r"\b(?:wie (?:heißt|hieß|alt ist)|wer ist|was ist|wo (?:wohnt|lebt|arbeitet|ist|steht)|welche\w* \w+ (?:hat|ist)|was für \w+ \w+ (?:hat|ist))\s+"
                 r"(?:noch ?mal |eigentlich |denn |gleich )*mein(?:e[nmrs]?)?\s+([a-zäöüß]{3,})(?: (?:nochmal|noch mal|noch|eigentlich|denn|gleich|jetzt|so))*\W*$|"
                 r"\bwie (?:noch ?mal |eigentlich )*mein(?:e[nmrs]?)?\s+([a-zäöüß]{3,}) (?:nochmal |noch mal |eigentlich |jetzt )*(?:heißt|hieß)\b", re.I | re.M)
_NOT_KNOWN = re.compile(r"\bweiß (?:ich )?(?:\w+ ){1,2}nicht\b|\b(?:nee|nein|nö|ne|nie|ka|kein(?:en)? plan|überfragt|alt genug|verrat\w*|frag (?:deine|mal|wen)|gute frage|nicht (?:gefragt|verraten|erwähnt)|musst du mir|keine ahnung|weiß (?:ich )?nicht|sag|hattest|hast du|nicht gesagt|nie gesagt|erzählt|gemerkt|nope)\b|\b(?:woher|wo|was|wie|wieso|warum|wer|echt|testest|willst du)\b[^.!?\n]*\?|^\W*(?:hast du das |schon |selbst )*vergessen\W*$", re.I)


# Wo sie gerade ist und was sie tut, sagt sie nur, wenn es jemand wissen will
_HERE = re.compile(r"^\W*(?:ich )?(?:bin|sitz\w*|lieg\w*|steh\w*|häng\w*)\b[^.?!\n]{0,25}\b(?:zu ?hause|daheim|im bett|heimweg|heimgekommen|unterwegs|im büro|auf (?:der )?arbeit|in der (?:bahn|küche|badewanne)|"
                   r"im (?:bus|zug)|auf dem sofa|auf der couch)\b[^?\n]*$", re.I)
_WHERE = re.compile(r"^\W*(?:hey|hi|hallo|na|moin|morgen|guten?|huhu|yo|servus|n?abend)\b|\bwo (?:bist|steckst|treibst)\b|\bwas (?:machst|machste|treibst|tust|geht|gibts|gibt's|läuft)\b|\bwach\b|\b(?:bei|und) (?:dir|du|selbst)\b|"
                    r"\bstör|\b(?:zeit|feierabend|fertig|angekommen|schläfst|arbeitest|kommst|treff\w*|unterwegs|vorbei|hause|bett|büro|arbeit|heim|müde|schlaf\w*|bock|lust|komm|rüber|vorbeikommen|ruf|anruf\w*|telefonier\w*|kino|essen gehen|spielen wir|wollen wir|sollen wir|antwortest|meldest|tür)\b|\bhast du .{0,20}(?:vor|frei)\b", re.I)
_PLAIN = set("""abend bestimmt meistens manchmal trotzdem natürlich genau stimmt schlecht leute sachen machst findest finde glaube glaubst denke denkst meinst meine
 brauche brauchst brauch bleibt bleib bleiben besser gleich später wieder immer schnell richtig falsch komisch lieber niemand keiner jemand irgendwann überhaupt zumindest
 ehrlich gesagt sicher anders weiter vorher nachher danach zwischen während deshalb nämlich endlich passiert passt klingt hoffentlich hätte wäre würde könntest solltest
 überlegt verloren team gleiches minuten stunden wochen nächste nächstes nächsten montag dienstag mittwoch donnerstag freitag samstag sonntag schreibst redest frage fragst antwort""".split())


def words(t: str) -> list[str]:
    return re.findall(r"[a-zäöüß]{4,}", t.lower())


def topics(t: str) -> set[str]:
    return {w[:7] for w in words(t) if w not in STOP}


_TOO_PLAIN = {w[:7] for w in _PLAIN}


def near(w: str, others: set[str]) -> bool:
    """Dasselbe Thema in anderer Form? „rätsel“, „rätselabend“, „rätseln“"""
    return any(w == o or min(len(w), len(o)) >= 5 and (w[:6] == o[:6] or w.startswith(o) or o.startswith(w)) for o in others)


def worn(msgs: list[str], recent: list[str], his: list[str]) -> list[str]:
    """Wörter, auf denen sie herumreitet: in ihren letzten zwölf Antworten schon zweimal, und er hat zuletzt nicht davon geschrieben."""
    old, now = [topics(r) for r in recent[-12:]], topics("\n".join(his[-3:]))
    return [w for w in topics("\n".join(msgs)) if len(w) >= 6 and not near(w, _TOO_PLAIN) and not near(w, now) and sum(near(w, o) for o in old) >= 2]


def stale(msgs: list[str], recent: list[str]) -> int:
    """Wie oft sie in ihren letzten zwölf Antworten schon genauso angefangen hat („schön für dich“)."""
    line = [re.findall(r"[^\W_]+", m.lower()) for m in (*msgs, *recent[-12:])]
    heads, old = {" ".join(w[:3]) for w in line[:len(msgs)] if len(w) >= 3}, [f" {' '.join(w)} " for w in line[len(msgs):]]
    return max((sum(f" {h} " in o for o in old) for h in heads), default=0)


TELL = re.compile(r"\berzähl\w*\b.{0,25}\b(?:von dir|über dich|von euch)\b|\bstell dich (?:mal |doch |bitte |kurz )*vor\b", re.I)
_BACK = re.compile(r"^\W*(?:(?:und|ja|ok|hm|na|puh|okay|äh)\W+)*was (?:genau )?(?:(?:willst|möchtest|magst) du|soll ich|interessiert dich)(?: (?:denn|genau|so|alles|da|dir|über mich|von mir|konkret))*(?: (?:wissen|hören|erzählen|sagen))?\W*$", re.I)
_SORRY = re.compile(r"\b(?:tut mir|bedau[e]?re)\b.{0,20}\bleid\b|\bmein beileid\b", re.I)


def label(names, t: str) -> re.Match | None:
    """„Mara: …“ am Anfang einer Nachricht oder Zeile, wie in einem Drehbuch. Nur diese Namen zählen („wichtig: …“ nicht), und „mara :)“ ist ein Smiley."""
    return re.search(rf"^[*\[\s„\"]*(?:{'|'.join(re.escape(n) for n in names if n)})[*\]]*\s*:\**(?:\s+|$)", t, re.I | re.M)


def tidy(msgs: list[str], loose: bool = False, name: str = "", emojis: int | None = None) -> list[str]:
    """Kleinigkeiten ohne neuen Versuch bereinigen. loose: Die Figur schreibt klein und ohne Punkt am Ende. Was groß
    anfängt, bleibt aber, wie es ist: Mit ganzen, korrekten Sätzen zeigt sie, dass sie sauer ist.
    emojis: höchstens so viele (None: wie sie sind)."""
    out = []
    if emojis is not None:
        msgs = emoji.limit(msgs, emojis)
    for m in msgs:
        m = re.sub(r"\s+", " ", m).strip().rstrip(",;")
        if name and (k := label({name, name.split()[0]}, m)):  # ihr eigener Name davor
            m = m[k.end():]
        if (k := sum(ch in _MARKS for ch in m)) == 1 or k == 2 and m[0] in _MARKS and m[-1] in _MARKS:  # ganz in Anführungszeichen oder ein einzelnes übrig
            m = "".join(ch for ch in m if ch not in _MARKS).strip().rstrip(",;")
        if not m or _DOTS.match(m) or (out and m.lower() == out[-1].lower()) or _SORRY.search(m) and len(m) < 60 and any(_SORRY.search(o) for o in out):
            continue
        m = re.sub(r"\s*(?:\.\.\.|…)\s*$", "", m) or m
        if loose and m[:1].islower():
            m = " ".join(w if len(w) > 1 and w.isupper() else w.lower() for w in m.split())
            m = re.sub(r"(?<=[a-zäöüß])\.$", "", m)
        out.append(m)
    while len(out) > 1 and _STOCK.match(out[-1]) and not ("geht" in out[-1].lower() and _FEELS.search(out[-2])):
        out.pop()
    return [marked(m) for m in out]


def asked(last: str) -> list[str]:
    """Wonach fragt der Nutzer über sich selbst?"""
    return [k for k, rx in _ASKED.items() if rx.search(last)]


def unknown(last: str, knows: dict, said: str) -> list[str]:
    """Davon das, was die Figur nicht wissen kann: weder gemerkt noch im sichtbaren Verlauf angedeutet."""
    told = "\n".join(s for s in re.split(r"\n|(?<=[.!?])\s+", said) if not asked(s) and not re.search(r"\b(?:wohnst|arbeitest|bist) du\b|\bdu (?:wohnst|arbeitest)\b", s, re.I))  # die Frage selbst verrät nichts
    return [k for k in asked(last) if not knows.get(k) and not _HINT[k].search(told)]


def unknown_text(slot: str) -> str:
    return _UNKNOWN[slot]


# Wer oder was gemeint sein kann, und mit welchen Wörtern davon schon die Rede gewesen wäre
_KIN = [(set(a.split()), b) for a, b in (
    ("katze kater kätzchen", "katze kater kätzchen haustier tier"), ("hund hündin welpe", "hund hündin welpe haustier tier"), ("haustier tier hamster kaninchen vogel pferd", "haustier tier hamster kaninchen vogel pferd katze kater hund"),
    ("mama mutter mutti mum", "mama mutter mutti mum eltern"), ("papa vater vati dad", "papa vater vati dad eltern"), ("eltern", "eltern mama mutter papa vater"), ("bruder", "bruder brüder geschwister"), ("schwester", "schwester geschwister"),
    ("geschwister", "geschwister bruder schwester"), ("oma großmutter", "oma großmutter großeltern"), ("opa großvater", "opa großvater großeltern"), ("sohn tochter kind kinder", "sohn tochter kind baby"),
    ("freundin frau partnerin verlobte ex", "freundin frau partnerin verlobte beziehung ex"), ("freund mann partner verlobter kumpel", "freund mann partner verlobt beziehung kumpel"), ("nachbar nachbarin", "nachbar"),
    ("chef chefin", "chef boss"), ("auto wagen karre", "auto wagen karre fahre golf bmw audi opel vw"), ("motorrad moped roller", "motorrad moped roller maschine yamaha honda kawasaki"), ("fahrrad rad", "fahrrad rad bike"), ("cousin cousine onkel tante", "cousin cousine onkel tante"))]


def never_told(last: str, told: str) -> str | None:
    """„wie heißt nochmal mein bruder?“ – von einem Bruder war nie die Rede: das Wort, sonst None. Nur für Menschen, Tiere und Dinge aus der Liste."""
    m = _MY.search(last)
    if not m or asked(last):
        return None
    who = m[1] or m[2]
    word = next((b for a, b in _KIN if who.lower() in a), None)
    return who if word and not any(re.search(rf"\w*{w}", told, re.I) for w in word.split()) else None


# Nur unschön, nicht falsch: Bleibt sonst nichts übrig, ist so eine Antwort besser als keine
STYLE = {"wiederholt die Nachricht des Nutzers", "wiederholt sich selbst", "aus den Beispielen abgeschrieben", "Wendung schon benutzt", "reitet auf einem Thema herum", "sagt ungefragt, was sie gerade tut", "Schablone", "Schablone schon benutzt", "falsche Uhrzeit nachgefragt", "fragt zurück, statt zu erzählen"}


_ASKING = re.compile(r"^\W*(?:(?:und|ja|na|hey|ok|oder|sag mal|mara|lena|nora)\W+)*(?:was|wie|wo|wer|wann|warum|wieso|woher|wohin|womit|welche\w*|hast|bist|kommst|gehst|willst|magst|kannst|machst|darf|soll|sollen wir|wollen wir|können wir|treffen wir)\b", re.I | re.M)


def is_question(t: str) -> bool:
    """Im Messenger lassen viele das Fragezeichen weg."""
    return "?" in t or bool(_ASKING.search(t))


def nouns(t: str) -> set[str]:
    """Hauptwörter eines Satzes: Nur daran erkennt man, worum es geht („guten Tacker“ passt nicht zu „guten Morgen“)."""
    return {w.lower()[:7] for w in re.findall(r"(?<![.!?:„] )(?<!^)\b[A-ZÄÖÜ][a-zäöüß]{3,}", t)}


_HOUR = dict(zip("1 2 3 4 5 6 7 8 9 10 11 12".split(), "eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf".split()))
_OFFER = re.compile(r"\?|\btreff\w*|\bwollen wir\b|\bkönn(?:en|ten) (?:wir|uns)\b|\bwir könnten\b|\bkino\b|\bpasst\b|\boder halb\b", re.I)


def _wrong_time(t: str, last: str) -> bool:
    """„ich um halb fünf“ – „halb vier?“ Verhandeln über einen Vorschlag darf sie natürlich."""
    word = lambda h: _HOUR.get(h.lower(), h.lower())  # noqa: E731
    half = {word(h) for h in re.findall(r"\bhalb (\w+)", last, re.I)}
    return bool(half) and not _OFFER.search(last) and any(word(m[2]) not in half and not m[1] for m in re.finditer(r"\b(eher |lieber |oder |besser |dann )?(?:um )?halb (\w+)\s*\?", t, re.I))


def _unasked(m: str, last: str, doing: str) -> bool:
    """Sagt diese Nachricht nur, was sie gerade tut? Fragen und Sätze an ihn sind etwas anderes, auch wenn dasselbe Wort darin steht."""
    if re.search(r"\bauch\b", m, re.I):
        return False
    now = nouns(doing)
    return bool(_HERE.search(m)) or "?" not in m and len(m.split()) > 2 and not re.search(r"\b(?:du|dir|dich|dein\w*|ihr|euch)\b", m, re.I) and any(near(w, now) and not near(w, topics(last)) for w in topics(m))


def broken(t: str) -> bool:
    return bool(_BROKEN.search(t))


def hard(msgs: list[str], *, last: str, context: str, state: str, recent: list[str], me: str, name: str, knows: dict, said: str = "",
         job: str = "", photo: bool = False, samples: frozenset = frozenset(), haggle: bool = False, doing: str = "") -> str | None:
    """last: letzte Nachrichten des Nutzers, context: alles Belegte (Verlauf, Stand), recent: letzte Antworten der Figur,
    said: alles sichtbare vom Nutzer, job: Wortstamm ihres eigenen Berufs, samples: Wortfolgen aus ihren Beispielen, doing: was sie gerade tut."""
    t = "\n".join(msgs)
    if not msgs:
        return None
    if _NARR.search(t) or any(_CLOCK.match(m) for m in msgs) and not re.search(r"\bwann\b|\buhr\b|\bwie (?:spät|lange)\b|\bum (?:\d|halb)|\b(?:zeit|bis)\b", last, re.I):
        return "Erzähltext"
    w = words(t)
    if len(w) >= 4 and sum(x in _EN for x in w) / len(w) > 0.3:
        return "Englisch"
    if re.search(rf"\b{re.escape(name)}\b (?:ist|hat|sitzt|tippt|schaut|lacht|denkt|schreibt)\b", t):
        return "über sich in dritter Person"
    if me and re.search(rf"\b{re.escape(me)}\b (?:kommt|ist|hat|bringt|macht|will)\b", t):  # In Gruppen (me = None) redet man auch über andere
        return "über den Nutzer in dritter Person"
    if me and label([me], t):
        return "schreibt für andere"
    for rx, why in ((_PHONE, "erfundene Nummer"), (_LINK, "Link"), (PRICE, "erfundener Preis")):
        for m in rx.finditer(t):
            if not (rx is PRICE and haggle) and m.group(0).lower() not in context.lower():
                return why
    if _SEES.search(t) and not photo:
        return "sieht den Nutzer im Chat"
    if _PHOTO.search(t) and not photo:
        return "behauptet ein Foto"
    if _wrong_time(t, last):
        return "falsche Uhrzeit nachgefragt"
    if "beruf" in asked(last) and not _HERS.search(last) and job and job in t.lower() and job not in (knows.get("beruf", "") + said).lower():
        return "verwechselt sich mit dem Nutzer"
    if unknown(last, knows, said) and not _NOT_KNOWN.search(t) and not _GUESS.search(last) and not _TIP.search(t) and not _HERS.search(last):
        return "behauptet Unbekanntes über den Nutzer"
    if last and len(last) > 8:
        for m in msgs:
            if len(m) > 8 and not _GREET.match(m) and not (re.search(r"\bauch\b", m, re.I) and not re.search(r"\bauch\b", last, re.I)) and SequenceMatcher(None, m.lower(), last.lower()).ratio() > 0.75:
                return "wiederholt die Nachricht des Nutzers"
    for r in recent[-6:]:
        if len(t) > 12 and SequenceMatcher(None, t.lower(), r.lower()).ratio() > 0.8:
            return "wiederholt sich selbst"
    if samples and runs(t, 5) & samples:
        return "aus den Beispielen abgeschrieben"
    if runs(t) & set().union(*(runs(r) for r in recent[-20:]), set()):
        return "Wendung schon benutzt"
    # Laufender Witz: ein Thema aus dem Stand, das der Nutzer nicht anspricht und das sie gerade erst hatte
    mine = topics(t) - topics(last)
    old = [topics(r) for r in recent[-8:]]
    if any(near(w, topics(state)) and any(near(w, o) for o in old) for w in mine if w not in _TOO_PLAIN):
        return "reitet auf einem Thema herum"
    if last and not _WHERE.search(last) and any(_unasked(m, last, doing) for m in msgs):
        return "sagt ungefragt, was sie gerade tut"
    if TELL.search(last) and _BACK.match(msgs[0]):
        return "fragt zurück, statt zu erzählen"
    if _BROKEN.search(t):
        return "Zeichenmüll oder kaputte Wendung"
    if _NEVER.search(t):
        return "Schablone"
    for rx in _TICS:
        if any(rx.search(m) for m in msgs) and any(rx.search(r) for r in recent[-12:]):
            return "Schablone schon benutzt"
    return "zu lang" if sum(len(m) for m in msgs) > 900 else None


def runs(t: str, n: int = 6) -> set[tuple]:
    """Wortfolgen, an denen man wiederkehrende Sprüche erkennt."""
    out = set()
    for line in t.lower().split("\n"):
        w = re.findall(r"[a-zäöüß0-9]+", line)
        out |= {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}
    return out
