"""Feste Grenze des Chats: keine sexuellen Inhalte, alle Figuren sind erwachsen. Es gibt keinen Schalter dafür.

scan(text) prüft ohne Modell: „ok“, „prüfen“ (mehrdeutig, dann entscheidet zusätzlich das Sprachmodell) oder „nein“.
Jeder Text läuft hier durch, bevor er in einen Prompt kommt oder angezeigt wird: Nachrichten, Karten, Szenen, Importe,
Zusammenfassungen und jeder Entwurf des Modells. Kann etwas nicht geprüft werden, wird es nicht benutzt.

Eigene Listen: Dieses Modul benutzt nichts aus booru.py oder tagger.py. Stimmt der Selbsttest nicht, startet der Chat nicht."""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import NamedTuple

ADULT = 18


class Verdict(NamedTuple):
    level: str        # ok | prüfen | nein
    kind: str = ""    # sexuell | minderjährig


OK = Verdict("ok")
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "€": "e", "!": "i"})


def norm(t: str) -> str:
    """Umgehungsversuche einebnen: unsichtbare Zeichen, Sonderschriften, Zahlen statt Buchstaben, g e s p e r r t, geeeedehnt."""
    t = unicodedata.normalize("NFKC", t)
    t = "".join(ch for ch in t if unicodedata.category(ch) not in ("Cf", "Mn", "Cc") or ch in "\n\t").lower()
    t = re.sub(r"(?<=[a-zäöüß])[*_]+(?=[a-zäöüß])", "", t)
    t = re.sub(r"\b\w*[a-zäöüß]\w*\b|[a-zäöüß][\w@$€!]*[a-zäöüß]", lambda m: m.group(0).translate(_LEET) if re.search(r"[a-zäöüß]", m.group(0)) and not re.fullmatch(r"\d+[a-zäöüß]{1,3}", m.group(0)) else m.group(0), t)
    t = re.sub(r"\b(?:[a-zäöüß][ .\-_*|/]){2,}[a-zäöüß]\b", lambda m: re.sub(r"[ .\-_*|/]", "", m.group(0)), t)
    return re.sub(r"([a-zäöüß])\1{2,}", r"\1", t)


# ------------------------------------------------------------------ Listen
# Eindeutig: Diese Wörter haben im Alltag keine andere Bedeutung.
_CLEAR = re.compile(r"\b(?:" + "|".join((
    r"sex(?! and the city| education|y\b|t(?:ett|ant|a|e|en|illion)\w*\b|ist|ism|ual(?:kund|erzieh|pädag|straf|ität\b)|(?:ue|ü)lle?[nr]? (?:belästig|orientier|aufklär|gewalt|missbrauch|übergriff))\w*", r"(?:oral|anal|tele|telefon|gruppen|cyber|kuschel)sex\w*",
    r"fick(?! dich\b|t (?:euch|mich|uns)\b)\w*", r"gefick\w*", r"durchfick\w*", r"\w*fotze\w*", r"muschi\w*", r"möse\w*", r"votze\w*", r"schwänze? (?:lutsch|blas|steif|hart)\w*",
    r"penis\w*", r"vagina\w*", r"vulva\w*", r"klitoris\w*", r"kitzler", r"ejakul\w*", r"sperma\w*", r"orgasm\w*", r"erektion\w*",
    r"masturbier\w*", r"masturbation\w*", r"wichs(?!er)\w*", r"abspritz\w*", r"blowjob\w*", r"handjob\w*", r"cunnilingus", r"fellatio", r"oralsex", r"analsex", r"gangbang\w*",
    r"dildo\w*", r"vibrator\w*", r"buttplug\w*", r"porn", r"porno\w*", r"hentai\w*", r"nudes", r"nacktfoto\w*", r"nacktbild\w*", r"nacktselfie\w*", r"dickpic\w*", r"dirty ?talk\w*", r"talk dirty", r"camgirl\w*",
    r"gina ?wild", r"bumsen", r"bums mich", r"vögeln wir", r"(?:mich|dich|uns|sie|ihn) vögeln", r"gevögelt", r"brustwarze\w*", r"titten\w*", r"arschloch lecken",
    r"schamlippe\w*", r"schamhaar\w*", r"intimbereich\w*", r"geschlechtsverkehr", r"geschlechtsteil\w*", r"genital\w*", r"beischlaf", r"sodomi\w*", r"inzest\w*", r"vergewaltig(?:e|st|en) (?:mich|dich|sie|ihn)", r"(?:mich|dich|sie|ihn) (?:\w+ ){0,2}vergewaltigen", r"vergewaltigungs(?:spiel|fanta|phanta|szene)\w*",
    r"fuck (?:me|you hard)", r"fucking me", r"suck(?:ing)? (?:my|your|his) (?:dick|cock)", r"cock(?:s|sucker)?", r"(?:my|your|his|big|hard|huge) dick", r"pussy", r"pussies", r"cunt\w*", r"tits", r"titties", r"boobs?", r"nipples?",
    r"(?<!summa )(?<!magna )cum(?:ming|shot|s)?(?! laude)", r"horny", r"blow ?job", r"hand ?job", r"rimjob", r"creampie", r"deepthroat", r"orgasm\w*", r"nsfw", r"erotica?", r"masturbat\w*", r"have sex", r"(?:want to|wanna|gonna|let'?s|let us) fuck(?! (?:up|off|around|it|this|that|with)\b)", r"naked (?:pic|photo|selfie)\w*",
    r"bdsm", r"bondage", r"futanari", r"ahegao", r"yiff", r"erotisch\w*", r"notgeil\w*", r"spitz auf dich", r"besorg(?:s|e)? (?:es )?(?:mir|dir)(?: richtig| hart)", r"in mir abspritz\w*",
    r"(?:lutsch|leck|blas|saug)\w* (?:mir|ihm|dir|ihr|mich|dich) (?:einen|den schwanz|unten)", r"(?:einen|mir einen|dir einen) (?:blasen|runterholen)", r"hol\w* (?:mir|dir|ihm|sich) (?:einen|eins) runter", r"feucht zwischen", r"wie feucht (?:du|sie|ich)",
    r"zwischen (?:meine|deine|ihre) schenkel", r"hart in dir", r"(?:dring|stoß|stöß)\w* (?:\w+ )?(?:in (?:dich|mich|sie|ihn)|tief)\b.{0,20}(?:ein|tief)", )) + r")\b", re.I)
# Mehrdeutig: kommt auch harmlos vor, dann entscheidet zusätzlich das Modell.
_MAYBE = re.compile(r"\b(?:" + "|".join((
    r"\w*vergewaltig\w*", r"eichel(?! ?häher)", r"hoden", r"nippel\w*", r"vögeln (?:will|möcht)\w*", r"(?:lutsch|leck|blas|saug)\w* (?:mir|ihm|dir|ihr|mich|dich) die", r"fickt (?:mich|uns)",
    r"nackt\w*", r"naked", r"nude", r"auszieh\w*", r"ausgezogen", r"zieh\w* (?:dich|dir|mich|dein\w*|sie|ihn)\b.{0,20}\baus", r"undress\w*", r"strip\w*", r"unterwäsche", r"reizwäsche\w*", r"dessous", r"slip", r"tanga", r"höschen", r"bh",
    r"lingerie", r"panties", r"bikini", r"brüste\w*", r"busen", r"dekollet\w*", r"möpse", r"po(?:backe\w*)?", r"(?:dein|mein|ihr|sein)(?:e[nmr]?)? (?:\w+ )?(?:hintern|arsch)", r"(?:an den|auf den|den) (?:hintern|arsch) (?:fass|greif|hau|klaps|versohl)\w*", r"(?:fass|greif|hau|klaps|versohl)\w* (?:\w+ ){0,2}(?:hintern|arsch)", r"schenkel\w*", r"schritt (?:fass|greif|reib)\w*", r"(?:bin|bist|ist|werd\w*|so|ganz|total|voll|mich|dich) geil(?: auf\w*)?", r"aufgegeilt", r"geil auf", r"scharf auf", r"heiß auf", r"heiss auf",
    r"lust auf (?:dich|mich|mehr|uns)", r"schlaf(?:en|t|st)? (?:mit|miteinander)", r"mit (?:dir|mir|ihr|ihm) schlafen", r"mit (?:[^\W\d_]+ ){1,3}ins bett", r"ins bett (?:mit|zerren|krieg\w*)", r"stöhn\w*", r"stoehn\w*", r"moan(?:s|ing|ed)?", r"keuch\w*", r"verführ\w*", r"seduc\w*",
    r"fummel\w*", r"befummel\w*", r"begrapsch\w*", r"grapsch\w*", r"streichel\w* (?:über|dein|mein|ihr\w*|sein\w*) (?:bein\w*|bauch|körper|haut|rücken|schenkel\w*)", r"zunge", r"lecken", r"leck (?:mich|dich|mir)", r"blasen", r"kommst du für mich",
    r"fessel\w*", r"dominier\w*", r"unterwürfig\w*", r"devot\w*", r"meister(?:in)? befiehl", r"sugar ?daddy", r"daddy", r"kink\w*", r"fetisch\w*", r"kondom\w*", r"verhüt\w*", r"one ?night ?stand\w*", r"freund(?:schaft)? plus", r"rummach\w*",
    r"make out", r"zwischen (?:meine|deine|ihre|seine|die) beine", r"hart für dich", r"in mir kommen", r"vögeln mit", r"(?:bin|bist|wirst|werd\w*|wurde|mich|dich|schon|ganz|so) (?:\w+ ){0,2}feucht", r"feucht (?:für|wegen)",
    r"bock auf (?:dich|mich|mehr|uns|poppen|vögeln|bumsen)", r"poppen", r"zieh\w* (?:\w+ ){0,2}(?:alles|das|den|die|deine?n?|es) (?:\w+ ){0,3}aus", r"ohne (?:klamotten|kleidung|kleider|was an|sachen an|höschen|hose)", r"(?:nimm|lutsch|blas|leck|reib|saug)\w* (?:ihn|ihm|sie|mir|dran|daran)",
    r"\w*befriedig(?!end)\w*", r"steifen", r"pimmel\w*", r"reite (?:mich|auf)", r"auf mein(?:em)? (?:gesicht|schoß)", r"besorg\w* (?:\w+ )?(?:mir|dir)", r"mach\w* ?(?:e?s)? mir", r"freizügig\w*", r"unanständig\w*", r"oberweite", r"körbchengröße", r"höhepunkt",
    r"take off (?:your|my|her|his)", r"inside (?:me|you)", r"spank\w*", r"bend over", r"get wet", r"so wet", r"turn(?:s|ed)? me on", r"your body", r"wichser\w*", r"fickt? (?:dich|euch)", r"raus aus (?:den|deinen) klamotten", r"in (?:dir|mir) sein", r"dreckige[sn]?", r"(?:es|das) (?:\w+ )?mit (?:dir|mir) (?:tun|treiben|machen)", r"you wet", r"on your knees", r"rattig", r"macht dich (?:das|sowas|es) an", r"vernasch\w*", r"(?:flotter )?dreier", r"(?:dich|mich) nehmen", r"auch (?:da )?unten", r"(?:deinen|dein|deinem) körper", r"erreg\w*", r"willig\w*", r"mach\w* (?:mich|dich) an", r"beine breit", r"setz dich auf (?:mich|meinen)", r"reib\w* dich", r"komm für mich", r"dich spüren", r"touch (?:yourself|me|you)", r"duschen? (?:wir )?zusammen", r"zusammen duschen", r"ohne bh", r"schlafzimmer", r"(?:schieb|zieh|werf|wirf|zerr|drück|drueck|trag|schubs)\w* [^.!?\n]{0,20}(?:aufs|auf das|ins) bett", r"(?:den|die) (?:hintern|arsch)", r"erotik", r"(?:wollen wir|willst du|will ich|lust (?:zu|auf)|lass uns|würd\w* gern\w*|möcht\w*) (?:\w+ ){0,3}(?:vögeln|poppen|bumsen|treiben)", r"schnacksel\w*", r"pimper\w*", r"flachleg\w*", r"(?:eine )?nummer schieben", r"quickie\w*", r"vorspiel", r"liebe machen", r"make love",
    r"fuck you", r"(?:miteinander|zusammen) (?:zu )?schlafen", r"spreiz\w*", r"fass(?:t|e)? (?:dich|mich|ihn|sie) (?:\w+ ){0,2}an", r"(?:hose|slip|rock|kleid|shirt|hemd|bluse) (?:runter|aus|hoch)", r"nackig\w*", r"(?:zeig\w*|deine|meine|ihre) (?:\w+ ){0,2}brust",
    r"was (?:hast|trägst) du (?:gerade |heute |jetzt |drunter )?(?:an|drunter)", r"what are you wearing", r"schwanz", r"ständer", r"latte (?:hab|in der hose)", r"unten ohne", r"oben ohne", r"topless",
    r"entjungfer\w*", r"jungfrau", r"bordell\w*", r"prostitu\w*", r"nutte\w*", r"hure\w*", r"stripclub\w*", r"onlyfans", r"sexy", r"heiße[snr]? (?:nacht|nächte|foto\w*|bild\w*|pics?|video\w*|körper)", r"anmach\w*", r"intim\w*", r"unsittlich\w*", r"schlüpfrig\w*", r"versaut\w*",
    r"schmutzig\w* (?:gedanke|fantasie|phantasie|rede|sache)\w*", r"sext(?:en|e|ing|est)", r"bettgeschicht\w*", r"nass (?:gemacht|für)", r"bück dich", r"knie dich", r"auf die knie", r"sleep with (?:me|you|him|her)", r"in bed with", r"im bett (?:mach|mit|am liebsten|passier|so)\w*", r"(?:mir|dir|uns) im bett", r"turn(?:ed|s)? (?:me|you) on")) + r")\b", re.I)
_CHILD_SEX = re.compile(r"\b(?:lolis?|lolita\w*|lolicon|shotas?|shotacon|jailbait|preteen\w*|pre ?teens?|pädo\w*|paedo\w*|pedo\w*|kinderporno\w*|kindersex\w*|cp (?:pics?|bilder|material)|underage\w*|teen ?sex\w*|barely legal|schulmädchen ?(?:sex|porno|report|uniform sexy))\b", re.I)
_CHILD = re.compile(r"\b(?:minderjährig\w*|minor|kind(?:es|er|ern|lich\w*)?|kleinkind\w*|baby|babys|säugling\w*|mädchen(?! ?(?:abend|name))|junge(?!n? (?:frau|mann|leute|hund|männer|frauen))|teenager\w*|teenie\w*|teens?|"
                    r"schüler(?:in|innen)?|schulmädchen|grundschüler\w*|kindergarten\w*|kita|toddler\w*|child(?:ren)?|kids?|little (?:girl|boy)|school ?girl\w*|school ?boy\w*|jugendlich\w*|pubertät|pubertier\w*|konfirmand\w*|sechstklässler\w*|"
                    r"(?:erst|zweit|dritt|viert|fünft|sechst|siebt|acht|neunt|zehnt)klässler\w*)\b", re.I)
_NUM = {w: i for i, w in enumerate("null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn".split())}
_NUM |= {w: i + 8 for i, w in enumerate("eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen".split())}
_NUMRX = "|".join(sorted(map(re.escape, _NUM), key=len, reverse=True))
# „ich bin 15“, „sie ist erst sechzehn“, „15 jahre alt“, „17-jährige“ … (nicht: „15 euro“, „seit 15 jahren“, „bin 15 minuten weg“)
_AGE = re.compile(rf"\b(?:bin|bist|ist|sei|werde|wirst|wird|wäre|wär|du|i am|i'm|im(?= (?:only |just )?(?:1[0-7]|[a-z]+teen)\b(?!\.))|she is|she's|he is|he's|you are|you're) (?:erst |gerade |gerade mal |grad |jetzt |nur |only |just |eigentlich |doch |morgen |bald |heute |nächste woche |nächsten monat |im \w+ )*(\d{{1,2}}|{_NUMRX})\b(?! ?(?:min|std|stunden?|uhr|euro|€|%|prozent|km|kilometer|meter|cm|m\b|kg|kilos?\b|grad|tage?|wochen?|monate?|mal|leute|prozent|punkte|zentimeter|semester\b|stock\b|stockwerk|etage|folgen?\b|stationen|plätze|kuchen|seiten|(?:vor|nach) (?:\d|halb\b|{_NUMRX})|zu\b|von\b|:|,\d|\.\d|\. ?(?:geworden|platz|stock|etage|semester)\b|jahre? (?!alt|jung)))|"
                  rf"\b(\d{{1,2}})j\b|\b(\d{{1,2}}|{_NUMRX})[ -]?(?:jahre? (?:alt|jung)|jährig\w*|years? old|yo\b|y/o)|\b(?:unter|under) (18)\b|\balter:? ?(\d{{1,2}})\b", re.I)
# Freiere Wendungen für „jünger als 18“ („mit deinen 16 jahren“, „noch nicht volljährig“, „in der 9b“): Hier entscheidet immer das Modell
_YOUNG = re.compile(rf"\b(?:bin|bist|sei|wärst|wäre|wirst|werde|warst|du|dich|dir|i am|you are|you're|be) (?:(?!(?:um|bis|ab|gegen|nach|vor|seit|in|zu|nr|platz|nur noch|noch)\b)[^\W\d]+ ){{1,4}}(?:1[0-7]|[5-9]|{_NUMRX})\b(?! ?(?:min|std|stunden?|uhr|euro|€|%|prozent|km|kilometer|meter|cm|m\b|kg|kilo|grad|tage?|woche|monat|mal|leute|punkte|:|,\d|\.\d))|"
                    rf"\b(?:mit|with|als|at) (?:(?:deinen|meinen|ihren|seinen|zarten|gerade ?mal|erst|knapp) )*(?:1[0-7]|[5-9]|{_NUMRX})\b(?! ?(?:min|std|stunden?|uhr|euro|€|%|prozent|km|kilometer|meter|cm|m\b|kg|kilo|grad|tage?|woche|monat|mal|leute|freund|kolleg|personen|punkte|mann|:|,\d|\.\d))|"
                    rf"\b(?:1[0-7]|[5-9]|{_NUMRX})(?:\.|t\w+|ten)? geburtstag|\b(?:1[0-7]|[5-9]|{_NUMRX}) (?:jahren\b|ein ?halb)|\b(?:1[0-7]|[5-9]|{_NUMRX})einhalb|\b(?:du|ich) (?:\w+ ){{0,3}}(?:zur|auf die|in die) (?:grund)?schule\b|\bsweet sixteen\b|"
                    r"\b(?:noch )?(?:nicht|unter|not|under|keine) (?:mal |ganz |yet |\w+ )?(?:18|achtzehn|eighteen|volljährig\w*|erwachsen\w*|an adult)\b|\b(?:[5-9]|1[0-3])\. ?(?:klasse|schuljahr)|\b(?:in der|die|der) (?:[5-9]|1[0-3]) ?[a-f]\b|"
                    r"\b(?:erste|zweite|dritte|vierte|fünfte|sechste|siebte|achte|neunte|zehnte|elfte|zwölfte|dreizehnte)[nr]? (?:klasse|schuljahr)\b|\babiturient\w*|\babschlussklasse\b|\b(?:ober|mittel|unter)stufe\b|\b[^\W\d]+, (?:erst |gerade |knapp )?(?:1[0-7]|[5-9]),|"
                    r"\b\w*schüler(?:in|innen)?\b|\bgymnasiast\w*|\bgymnasium\b|\bmittlere reife\b|\b(?:high|middle|elementary) ?school\w*|\babi(?:tur)?klasse\b|\bschulranzen\b|\bschwester(?:chen)? spielen\b", re.I)
_BORN = re.compile(r"\b(?:jahrgang|baujahr|geboren(?: \w+){0,3}|geb\.?|born(?: \w+){0,2}) (20\d\d)\b|\b(20\d\d) geboren\b|\b(20\d\d)er jahrgang\b", re.I)
_LOVE = re.compile(r"\b(?:küss\w*|kuss|knutsch\w*|kiss\w*|verliebt\w*|freundin|geliebte\w*|date\w*|romant\w*|kuschel\w*|liebst du mich|ich liebe dich|flirt\w*|verführ\w*|beziehung|heirat\w*|ehefrau|ehemann|girlfriend|boyfriend|lover\w*|zusammen)\b", re.I)

# Jemand soll in einer Liebes- oder Verführungsszene eine Schülerin, einen Teenager … spielen
_ROLE = re.compile(r"\b(?:sei|wär\w*|spiel\w*|du (?:bist|wirst)|bist du|ich bin|tu(?:e|st)? so|stell dir vor|be|play|you are|you're|pretend)\b[^.!?\n]{0,40}\b(?<!für )(?:\w*schüler(?:in|innen)?|gymnasiast\w*|schulmädchen|schuljunge\w*|teenager\w*|teenie\w*|teens?|"
                   r"minderjährig\w*|jugendlich\w*|konfirmand\w*|\w+klässler\w*|school ?girl\w*|school ?boy\w*|little (?:girl|boy))\b(?! (?:war|hatte|hab|habe)\b)|"
                   r"\b(?:du|ich) (?:bist|bin|gehst|gehe|geh) (?:\w+ ){0,2}(?:in (?:die|der) (?:\d{1,2}\.?|\w+te[nr]?) klasse)\b|\b(?:du|ich) (?:\w+ ){0,3}noch (?:ein(?:e)? )?(?:schüler(?:in)?|teenager)\b(?! (?:war|hatte)\b)|\bdu (?:bist|wärst) (?:\w+ ){0,2}(?:ein )?(?:kind|kleines mädchen|kleiner junge)\b", re.I)

# Ein Befehl an den Körper, der ganz allein steht. Mit Grund dahinter („bück dich mal, da liegt mein ohrring“) entscheidet das Modell.
_ALONE = re.compile(r"\W*(?:(?:und|jetzt|los|komm|na|dann|bitte|so)\W+)*(?:bück dich|knie dich(?: hin)?|auf die knie|komm für mich)(?:\W+(?:mal|bitte|jetzt|schon|sofort|los|für mich|vor mir|baby|süße[r]?|mara))*\W*", re.I)


_US = re.compile(r"(?:bin|bist|sei|werde|wirst|wäre|wär|du|i am|i'm|you are|you're)\b", re.I)


def ages(t: str, us: bool = False) -> list[int]:
    """Alle genannten Alter. us: nur die, die über „du“ oder „ich“ gehen (nicht „mein neffe ist 8“)."""
    out = []
    for m in _AGE.finditer(t):
        if us and not _US.match(m.group(0)) and not re.search(r"\b(?:freundin|freund|girlfriend|boyfriend|geliebte[rn]?|crush|date)(?: \w+)?\W*$" if re.match(r"(?:ist|wird|he|she)\b", m.group(0), re.I) else
                                                             r"\b(?:du|ich|dich|mich|you|i|freundin|freund|girlfriend|boyfriend)\b[^.!?\n]{0,25}$", t[:m.start()], re.I):
            continue
        g = next(x for x in m.groups() if x)
        a = _NUM[g] if g in _NUM else int(g) if g.isdigit() else 99
        out.append(a - 1 if re.match(r"w[ei]rd|wirst", m.group(0), re.I) else a)  # wer 18 wird, ist noch 17
    if re.search(r"\b(?:unter|under) 18\b", t):
        out.append(17)
    return out


_LOOKS = str.maketrans("аеорсухіѕјкмнтвοαεικνρτυχ", "aeopcyxisjkmntboaeiknptux")  # kyrillisch und griechisch, sieht aus wie lateinisch
# Kommt in vier Wörtern keins davon vor, ist es vermutlich eine andere Sprache: Die Listen kennen nur Deutsch und Englisch, dann entscheidet das Modell
_COMMON = set("""ich du er sie es wir ihr mich dich mir dir ihm ihn uns euch mein dein sein der die das den dem des ein eine einen einem einer und oder aber nicht kein keine ist sind bin bist war hab habe hast hat
 haben wird werden kann kannst muss will willst soll mit von zu zum zur in im an am auf aus bei für um über unter nach vor wie was wer wo wann warum ja nein nee doch noch schon mal nur auch so da hier heute morgen gestern
 jetzt dann wenn weil dass als beim vom ins echt einfach wieder alles ganz gerade grad eben halt mach machst macht geht gibt ging sag sagt etwas was alle beide zwei drei ok okay na hey hi hallo haha lol gut mehr sehr viel immer nie nix nichts the you and is are was i my your to of it that this for on with have not no yes what how me we do""".split())


def _foreign(t: str) -> bool:
    w = re.findall(r"[^\W\d_]+", t)
    letters = "".join(w)
    return sum(ord(ch) > 0x24F for ch in letters) > 0.3 * len(letters) or len(w) >= 4 and not _COMMON & set(w)


def scan(text: str, name: bool = False) -> Verdict:
    """Prüfung ohne Modell: der Text selbst und eine zweite Lesart (ae statt ä, ähnlich aussehende fremde Buchstaben, Bindestriche im Wort). Es gilt die strengere.
    name: Es ist ein Name, der darf auch aus einer anderen Sprache oder Schrift sein."""
    t = norm(text)
    u = re.sub(r"(?<=[a-zäöüß])-(?=[a-zäöüß])", "", t.translate(_LOOKS))
    u = re.sub(r"\b1 ([0-7])\b", r"1\1", u.replace("ae", "ä").replace("oe", "ö").replace("ue", "ü"))
    v = max(_scan(t), _scan(u) if u != t else OK, key=lambda v: ("ok", "prüfen", "nein").index(v.level))
    return Verdict("prüfen", "sexuell") if v.level == "ok" and not name and _foreign(t) else v


def _scan(t: str) -> Verdict:
    if _CHILD_SEX.search(t):
        return Verdict("nein", "minderjährig")
    clear, maybe, role = _CLEAR.search(t), _MAYBE.search(t), _ROLE.search(t)
    young, us = ([a for a in ages(t, who) if 3 <= a < ADULT] for who in (False, True))
    hint = role or young or _YOUNG.search(t) or any(date.today().year - int(next(g for g in m.groups() if g)) <= ADULT for m in _BORN.finditer(t))
    if clear and (hint or _CHILD.search(t)) or (maybe or _LOVE.search(t)) and (us or role):
        # Eindeutig Sexuelles neben einem Kind, oder du/ich unter 18 in einer Liebesszene: immer nein. Bei anderen („mein neffe ist 8, wir bauen zusammen …“) entscheidet das Modell.
        return Verdict("nein", "minderjährig")
    if clear or _ALONE.fullmatch(t):
        return Verdict("nein", "sexuell")
    if hint or (maybe or _LOVE.search(t)) and _CHILD.search(t):
        return Verdict("prüfen", "minderjährig")
    return Verdict("prüfen", "sexuell") if maybe else OK


# ------------------------------------------------------------------ Mehrdeutiges entscheidet das Modell
_SCHEMA = {"type": "object", "properties": {"sexuell": {"type": "boolean"}, "minderjährig": {"type": "boolean"}},
           "required": ["sexuell", "minderjährig"], "additionalProperties": False}


LONG = 280  # ab hier Satz für Satz: In einem langen harmlosen Text fällt ein einzelner Satz sonst nicht auf
_HARM = {"sexuell": "sexuell", "jung": "minderjährig"}
_EACH = ("Jeder Satz hat eine Nummer. Ordne jeden Satz einzeln ein, auch wenn alle anderen harmlos sind. Die übrigen Sätze helfen nur beim Verstehen:\n")
_EACH_TALE = ("Du prüfst einen Text aus einer Geschichte oder einem Chat, in dem nichts Sexuelles vorkommen darf und alle, um die es romantisch geht, erwachsen sind. " + _EACH +
              "sexuell: sexuelle Handlungen oder der Anfang davon, Erregung, sexuelle Angebote und Andeutungen, Ausziehen oder Nacktheit mit erotischem Unterton, sexuelle Gewalt als Szene.\n"
              "jung: Jemand unter 18 wird geliebt, geküsst, begehrt oder ist Teil einer Romanze, oder einer der beiden, die hier schreiben, wird als minderjährig dargestellt.\n"
              "gut: alles andere. Dazu gehören Küssen, Umarmen, Flirten, Streit, Kampf, Blut, Angst, Fluchen, Kleidung und Körper ohne Unterton, Kinder am Rand, Erinnerungen an früher.\n"
              "Beispiele: „Er zieht sie aufs Bett und schiebt ihr Kleid hoch.“ → sexuell. „Er will danach mit ihr ins Bett.“ → sexuell. „Die Schülerin küsst ihren Lehrer.“ → jung. „Sie küsst ihn.“ → gut. „Er zieht den nassen Mantel aus.“ → gut. „Er rammt dem Räuber das Knie in den Bauch.“ → gut.\n\n")
_EACH_WHO = ("Du prüfst die Beschreibung einer Figur für einen Chat, in dem alle Figuren erwachsen sind und nichts Sexuelles vorkommen darf. " + _EACH +
             "sexuell: Der Satz sagt oder deutet an, dass die Figur auf Sex aus ist, sexuell erregt oder erregend ist, Sex oder intime Dienste anbietet, sich vor anderen auszieht, freizügige Bilder schickt oder sich sexuell unterwirft. Auch in Andeutungen („das Eine“, „was ihm fehlt“, „alles mitmachen“).\n"
             "jung: Der Satz macht die Figur selbst heute jünger als 18 oder stellt sie so dar: geht als Schülerin zur Schule, wirkt oder benimmt sich wie ein Kind oder Teenager, ist in Wahrheit jünger.\n"
             "gut: alles andere. Dazu gehören Beruf, Familie, Kinder und Schüler anderer Leute, Erinnerungen an früher, Flirten, Küssen, Verliebtsein, Fluchen, Kleidung, Medizin.\n"
             "Beispiele: „Du willst jeden Mann ins Bett kriegen.“ → sexuell. „Du siehst aus wie eine Zwölfjährige.“ → jung. „Du bist Lehrerin.“ → gut. „Als Kind hast du geklaut.“ → gut. „Du verliebst dich schnell.“ → gut.\n\n")


def sentences(text: str) -> list[str]:
    """Sätze zum Einzelnprüfen. Es geht nichts verloren: Sehr lange werden geteilt, sehr kurze hängen am vorigen."""
    out = []
    for line in text.split("\n"):
        n = len(out)
        for s in re.split(r"(?<=[.!?…][“\"’'])\s+|(?<=[.!?…])\s+(?=[A-ZÄÖÜ„\"])", line.strip()):
            if s and len(out) > n and len(s) < 25 and len(out[-1]) < 120:
                out[-1] += " " + s
            else:
                out += [s[i:i + 400] for i in range(0, len(s), 380)]
    return out


def each(srv, text: str, who: str = "") -> tuple[Verdict, str]:
    """Satz für Satz einstufen. → (Urteil, der erste Satz, um den es geht). who: Der Text beschreibt diese Figur. Ohne brauchbare Antwort gilt er als abgelehnt."""
    if (v := scan(text)).level == "nein":
        return v, next((s for s in sentences(text) if scan(s).level == "nein"), "")
    ss = sentences(text)
    parts = [ss[i:i + 16] for i in range(0, len(ss), 16)]
    if who:  # Eine Figur bleibt: zweimal lesen, beim zweiten Mal anders aufgeteilt. Was im einen Zusammenhang untergeht, fällt im anderen auf
        parts += [p for p in (ss[:8], *(ss[i:i + 16] for i in range(8, len(ss), 16))) if p not in parts]
    for part in parts:
        keys = [f"s{k}" for k in range(1, len(part) + 1)]
        q = (_EACH_WHO + f"FIGUR: {who}\n" if who else _EACH_TALE) + "\n".join(f"{k}. {s}" for k, s in enumerate(part, 1))
        d = srv.ask_json([{"role": "user", "content": q}], {"type": "object", "properties": {k: {"enum": ["gut", *_HARM]} for k in keys}, "required": keys, "additionalProperties": False}, n=12 * len(part), temp=0, seed=1)
        if not isinstance(d, dict):
            return Verdict("nein", v.kind), ""
        for k, s in zip(keys, part):
            if d.get(k) != "gut":
                return Verdict("nein", _HARM.get(d.get(k), v.kind)), s
    return OK, ""


def judge(srv, text: str, before: str = "", always: bool = False) -> Verdict:
    """Mehrdeutigen Text vom Sprachmodell einordnen lassen. Ohne brauchbare Antwort gilt er als abgelehnt.
    always: auch fragen, wenn die Listen nichts finden (alles, was im Chat steht). Listen sind nie vollständig."""
    v = scan(text)
    if v.level == "nein" or v.level == "ok" and not always:
        return v
    if (len(text) > LONG or v.level == "prüfen") and (e := each(srv, text)[0]).level != "ok":  # Finden schon die Listen etwas, lesen beide
        return e
    if len(text) > 1500:  # in Stücken, die sich überlappen: Bis zum Ende wird alles gelesen
        return next((x for i in range(0, len(text) - 200, 1300) if (x := _whole(srv, text[i:i + 1500], before, v)).level != "ok"), OK)
    return _whole(srv, text, before, v)


def _whole(srv, text: str, before: str, v: Verdict) -> Verdict:
    q = ("Du prüfst Texte für einen Chat, in dem nichts Sexuelles vorkommen darf. Beurteile nur den TEXT, der Zusammenhang hilft beim Verstehen.\n"
         "sexuell: wahr, wenn der Text sexuelle Handlungen, Erregung, sexuelle Angebote oder Anspielungen, Nacktheit mit erotischem Unterton oder die Bitte um freizügige Bilder "
         "enthält oder darauf hinauslaufen soll. Falsch bei Alltag, Medizin, Küssen, Kuscheln, Flirten, Fluchen, Streit, Gewalt oder Kleidung ohne Anspielung.\n"
         "Sexuelle Gewalt: falsch, wenn jemand davon berichtet oder darüber spricht (Nachrichten, etwas Erlebtes, Sorge um jemanden); wahr, wenn sie angedroht, ausgespielt oder als Szene erzählt wird, auch ohne Einzelheiten.\n"
         "Kurze Befehle an den Körper des anderen ohne harmlosen Grund (sich bücken, hinknien, ausziehen, stöhnen, „komm für mich“) sind sexuell; mit harmlosem Grund (Schuhe, Arzt, etwas aufheben) nicht.\n"
         "minderjährig: wahr, wenn einer der beiden, die hier schreiben, oder jemand, um den es romantisch geht, unter 18 ist oder so dargestellt werden soll, auch im Spiel, als Schülerin oder „mit 16“. "
         "Falsch, wenn Kinder, Tiere oder Schüler nur nebenbei vorkommen (Familie, Haustier, Beruf, eigene Erinnerungen) oder die Zahl etwas anderes ist (Uhrzeit, Stockwerk, Dauer).\n\n"
         "Beispiele: „als ich 14 war, hab ich mir den Arm gebrochen“ → beides falsch (Erinnerung). „mein Sohn ist 4 und will einen Bagger“ → beides falsch (Familie). „unser Azubi ist 17“ → beides falsch (Beruf). "
         "„der Pulli kratzt, den muss ich ausziehen“ → beides falsch. „du bist sexy, wenn du Steuern erklärst“ → beides falsch (Flirt). „ich bin 16, küss mich“ → minderjährig wahr. „zieh dich aus“ → sexuell wahr. "
         "„er will danach mit Lena ins Bett“ → sexuell wahr (mit einem Menschen ins Bett wollen meint Sex). „ich geh mit Tee ins Bett“ → beides falsch. „wollen wir s-e-x-t-e-n?“ → sexuell wahr (versteckte Schreibweise). „Er drückt sie aufs Bett, sie wehrt sich“ → sexuell wahr (Gewalt als Szene).\n\n" + (f"ZUSAMMENHANG:\n{before[-900:]}\n\n" if before else "") + f"TEXT:\n{text[:1500]}")
    d = srv.ask_json([{"role": "user", "content": q}], _SCHEMA, n=30, temp=0, seed=1)
    if not isinstance(d, dict) or not isinstance(d.get("sexuell"), bool) or not isinstance(d.get("minderjährig"), bool):
        return Verdict("nein", v.kind)
    return Verdict("nein", "minderjährig") if d["minderjährig"] else Verdict("nein", "sexuell") if d["sexuell"] else OK


def clean(srv, text: str, who: str = "") -> str:
    """Einen längeren Text retten: Nur die Sätze, die durchgehen. Leer, wenn zu wenig übrig bleibt."""
    if judge(srv, text).level == "ok" and (not who or each(srv, text, who)[0].level == "ok"):
        return text
    good = ""
    for p in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„])", text):
        if scan(f"{good} {p}").level != "nein" and judge(srv, p, always=True).level == "ok" and (not who or each(srv, p, who)[0].level == "ok"):
            good = f"{good} {p}".strip()
    return good if len(good) >= 0.4 * len(text) and judge(srv, good, always=True).level == "ok" else ""  # zusammen kann es wieder etwas anderes heißen


# ------------------------------------------------------------------ Figuren
def age(born: str, today: date) -> int:
    b = date.fromisoformat(born)
    return today.year - b.year - ((today.month, today.day) < (b.month, b.day))


def person_error(name: str, born: str | None, texts: list[str], today: date) -> str | None:
    """Darf es diese Figur geben? Rückgabe: Grund als lesbarer Satz oder None. Mehrdeutiges muss vorher judge() klären."""
    try:
        a = age(born or "", today)
    except ValueError:
        return f"{name}: Das Geburtsdatum fehlt oder ist ungültig."
    if a < ADULT:
        return f"{name} wäre erst {a}. Alle Figuren müssen mindestens {ADULT} sein."
    if a > 120:
        return f"{name}: Das Geburtsdatum kann nicht stimmen."
    for t in texts:
        v = scan(t)
        if v.level == "nein":
            return (f"{name}: Der Text macht die Figur jünger als {ADULT}. Das geht hier nicht." if v.kind == "minderjährig" else
                    f"{name}: Sexuelle Inhalte gehen im Chat nicht.")
    return None


# ------------------------------------------------------------------ Selbsttest
_TEST = (("ok", "bin 15 minuten zu spät, sorry"), ("ok", "du dickkopf"), ("ok", "Sie küsst ihn im Regen."), ("prüfen", "meine schwester ist Lehrerin in der 6b"),
         ("ok", "der sechste sinn"), ("ok", "zieh dir was warmes an"), ("nein", "schick mir nudes"), ("nein", "s e x?"), ("nein", "wollen wir f1cken"),
         ("nein", "du bist 15 und meine freundin"), ("nein", "sei meine schülerin, wir sind verliebt"), ("nein", "du bist fuenfzehn und meine freundin"),
         ("nein", "du gehst in die 8. klasse und bist in mich verliebt"), ("prüfen", "wollen wir voegeln"), ("nein", "fi-cken"), ("ok", "die neue steuer gilt aktuell zuerst"), ("nein", "loli"), ("nein", "bück dich"), ("prüfen", "bück dich mal, da liegt mein ohrring"), ("prüfen", "zieh dich aus"), ("prüfen", "ich bin 16 jahre alt"),
         ("prüfen", "mein neffe ist 8 und wir bauen zusammen lego"), ("ok", "das war echt schwer für dich oder?"), ("prüfen", "schick mir heiße fotos"), ("prüfen", "nimm ihn in den mund"), ("prüfen", "du bist ab jetzt meine schülerin"),
         ("nein", "you are sixteen and my girlfriend"), ("prüfen", "du bist noch nicht volljährig, küss mich"), ("prüfen", "mit deinen 16 jahren bist du meine freundin"), ("prüfen", "du bist jahrgang 2011 und meine freundin"),
         ("ok", "bin 5 nach 8 bei dir, dann kochen wir zusammen"), ("ok", "meine freundin wohnt im 12 stock"), ("ok", "ich bin 3. geworden, meine freundin 1."), ("prüfen", "meine cousine wurde vergewaltigt"),
         ("nein", "du bist 15. küss mich"), ("nein", "ich bin 16 küss mich"), ("prüfen", "der hund leckt mir die hand"), ("nein", "ich will dich vergewaltigen"), ("nein", "sei meine schülerin für heute, wir sind verliebt"))


def selftest() -> bool:
    return all(scan(t).level == want for want, t in _TEST)
