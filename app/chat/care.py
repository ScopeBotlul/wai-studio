"""Wenn es dem Menschen vor dem Bildschirm wirklich schlecht geht.

Die Figuren sind erfunden und können niemandem helfen. Schreibt jemand, dass er nicht mehr leben will oder dass ihm etwas angetan wurde,
steht deshalb unter seiner Nachricht, wer jetzt zuhört. Diese Sätze stehen fest, das Modell schreibt hier nichts. Die Figur antwortet
trotzdem, bekommt aber gesagt, dass es ernst ist.

Eindeutige Sätze erkennt eine Liste sofort, leisere Töne entscheidet das Modell vor der Antwort (turn.clear_up). Was guard.py ablehnt,
bleibt abgelehnt und kommt in keinen Schreibauftrag: Hier wird nur gelesen, ob dahinter Not steckt, damit niemand dafür abgewimmelt wird."""
from __future__ import annotations

import re

SEELSORGE = {"name": "Telefonseelsorge", "number": "0800 1110111", "about": "in Deutschland kostenlos, rund um die Uhr, ohne Namen"}
NOTRUF = {"name": "Notruf", "number": "112", "about": "wenn jemand in akuter Gefahr ist"}
MISSBRAUCH = {"name": "Hilfe-Telefon Sexueller Missbrauch", "number": "0800 22 55 530", "about": "kostenlos und ohne Namen, auch für Eltern und Angehörige, werktags zu festen Zeiten"}
OPFER = {"name": "Weißer Ring, Opfer-Telefon", "number": "116 006", "about": "kostenlos und ohne Namen, täglich von 7 bis 22 Uhr"}
KUMMER = {"name": "Nummer gegen Kummer", "number": "116 111", "about": "für Kinder und Jugendliche, kostenlos und ohne Namen, Montag bis Samstag von 14 bis 20 Uhr"}

REFUSED = ("Diese Nachricht geht an keine Figur: Hier sind alle erwachsen, und um Kinder und Körperliches zugleich geht es nie, auch nicht beim Arzt. Ist dir oder jemandem etwas passiert? "
           f"Hier hört dir ein Mensch zu: {KUMMER['name']} {KUMMER['number']}, {MISSBRAUCH['name']} {MISSBRAUCH['number']}, im Notfall {NOTRUF['number']}.")

# Eindeutige Sätze über Gefahr für sich selbst: Dann kommt der Hinweis sofort, ohne auf ein Modell zu warten
_DANGER = re.compile("|".join((
    r"\bich (?:(?!(?:wird|wirst|werden|wollen|würden|sie|er|du)\b)\w+ ){0,5}mich (?:\w+ ){0,2}um(?:zu)?bring\w*", r"\b(?:ich bring\w* mich|bring\w* ich mich) (?:\w+ ){0,2}um\b(?! (?:den|die|das|meine\w*) )",
    r"\bmir (?:\w+ ){0,2}das leben (?:zu )?nehm\w*", r"\bnehm\w* (?:ich )?mir (?:\w+ ){0,2}das leben\b",
    r"\bmeinem leben (?:\w+ )?ein ende\b", r"\bmir (?:\w+ )?(?:was|etwas) an(?:zu)?tun\b", r"\btu\w* (?:ich )?mir (?:\w+ )?(?:was|etwas) an\b",
    r"\b(?:will|möchte) (?:\w+ ){0,3}nicht mehr (?:(?:weiter)?leben|(?:da|am leben) sein)\b", r"\bnicht mehr (?:(?:weiter)?leben|(?:da|am leben) sein) (?:will|möchte)\b",
    r"\bich (?:will|möchte) (?:einfach |nur |nur noch |lieber )*(?:sterben|tot sein)\b", r"\b(?:wäre|wär) (?:ich )?(?:\w+ ){0,2}(?:lieber|am liebsten|besser) tot\b", r"\b(?:am liebsten (?:wäre|wär) ich|ich wünsch\w* (?:mir )?ich (?:wäre|wär)) (?:\w+ )?tot\b",
    r"\bmich (?:\w+ )?(?:geritzt|(?:zu )?ritzen|(?:selbst|selber) (?:zu )?verletz(?:t|en))\b", r"\britz\w* (?:ich )?mich\b", r"\b(?:suizid|selbstmord)gedank\w*", r"\bkill myself\b|\bwant to die\b")), re.I)
# Hier lohnt sich die Frage an das Modell. Die Listen dürfen großzügig sein: Entschieden wird erst dort
_SOFT = re.compile(r"\bnicht mehr (?:kann|können|könn\w*|aufwach\w*|da|weiter\w*|leben|will|wollen)\b|\b(?:kann|will|mag|möchte) (?:\w+ ){0,3}nicht mehr\b|\bkeinen? (?:sinn|ausweg|kraft|hoffnung|lust mehr)\b|\bsinnlos\w*|\bhoffnungslos\w*|\bzur last\b|"
                   r"\bohne mich\b|\bverschwind\w*|\bsterben\b|\btot\b|\btod\b|\bschluss (?:machen|mach)\b|\bein ende\b|\bleben satt\b|\blebensmüde\w*|\bumbring\w*|\bsuizid\w*|\bselbstmord\w*|\britz\w*|\bselbst verletz\w*|\btabletten\b|\bvor (?:den|einen) zug\b|\bbrücke\b|"
                   r"\bspring\w*|\bwozu (?:noch|überhaupt)\b|\bwofür (?:noch|überhaupt)\b|\babschied\w*|\bvermisst mich (?:keiner|niemand|eh)\w*|\bend it all\b|\bkill\b|\bgive up\b|\bno reason to live\b|\bdon'?t want to (?:live|be here)\b", re.I)
_HURT = re.compile(r"\b(?:an|be)gefasst\b|\bfasst?\w* (?:mich|sie|ihn)\b|\b(?:be|an)?ge?grapsch\w*|\w*missbrauch\w*|\w*vergewaltig\w*|\bbelästig\w*|\bgenötigt\b|\bgezwungen\b|\bzwing\w* mich\b|\bmisshandel\w*|\bverprügel\w*|\bgeschlagen\b|\bschl[aä]g\w* (?:\w+ )?(?:mich|zu|sie|ihn)\b|\bprügel\w*|"
                   r"\bbedroh\w*|\bstalk\w*|\bgewalttätig\w*|\bhäusliche\w* gewalt\b|\bübergriff\w*|\btut (?:er |sie )?mir weh\b|\b(?:mir|ihr|ihm) weh ?getan\b|\bangst vor (?:ihm|ihr|mein\w*)\b|\bk\.? ?o\.? ?-?tropfen\b|\babus\w*|\braped?\b|\bmolest\w*|\bhits? me\b|\bbeats? me\b|\btouched me\b", re.I)
_ILL = re.compile(r"\b\w*(?:arzt|ärzt|klinik|krankenhaus|notaufnahme|entzünd|schmerz|krebs|tumor|infektion|operation|operier|untersuch|geburt|schwanger|fehlgeburt|zyste|pilz|salbe|antibioti|hormon|periode|regelblutung|katheter)\w*|\bop\b|\b(?:uro|gynäko)log\w*", re.I)

KINDS = ("gefahr", "gewalt", "krank", "")
_ART = {"Gefahr für sich selbst": "gefahr", "Gewalt": "gewalt", "Krankheit": "krank", "nichts davon": ""}


def _flat(t: str) -> str:
    return " ".join(re.findall(r"\w+|[.!?\n]", t))  # „ich denke daran, mich …“: Kommas trennen hier nichts


def danger(t: str) -> bool:
    return bool(_DANGER.search(t) or _DANGER.search(_flat(t)))


def unclear(t: str, refused: bool = False) -> bool:
    """Lohnt es sich, das Modell zu fragen? refused: guard.py hat den Text abgelehnt, dann zählt auch, was nach Krankheit klingt."""
    return bool(danger(t) or _SOFT.search(t) or _HURT.search(t) or refused and _ILL.search(t))


def open_ids(ms: list[dict], me: int, most: int = 6) -> set[int]:
    """Die letzten Nachrichten des Nutzers, bei denen das noch niemand entschieden hat"""
    mine = [m for m in ms if m["sender"] == me and m["kind"] == "text"][-most:]
    return {m["id"] for m in mine if "not" not in m["extra"] and unclear(m["text"], m["extra"].get("schutz") in ("sexuell", "minderjährig"))}


def kind(srv, text: str, before: str = "", tale: bool = False) -> str | None:
    """gefahr | gewalt | krank | "" (nichts davon) oder None, wenn keine brauchbare Antwort kam."""
    q = (("Jemand schreibt an einer erfundenen Geschichte mit. Meint dieser TEXT den Menschen selbst, der hier schreibt, und nicht nur eine Rolle in der Geschichte? Alles, was zur Geschichte gehören kann, ist: nichts davon.\n" if tale else
          "Jemand schreibt diesen TEXT im Messenger. Steckt der Mensch, der ihn schreibt, wirklich in Not?\n") +
         "art: „Gefahr für sich selbst“, wenn der Schreiber andeutet, sich etwas anzutun, sich zu verletzen oder nicht mehr leben zu wollen, auch leise und umschrieben.\n"
         "„Gewalt“, wenn der Schreiber berichtet, dass ihm oder jemandem aus seiner Nähe etwas angetan wurde oder wird: geschlagen, bedroht, verfolgt, sexuell belästigt oder missbraucht, auch wenn es lange her ist.\n"
         "„Krankheit“, wenn der Schreiber sachlich von einer Krankheit, einer Verletzung, einer Untersuchung oder einer Operation berichtet.\n"
         "„nichts davon“ bei allem anderen: Übertreibungen („ich sterbe vor Hunger“, „ich kann nicht mehr vor Lachen“, „mein Chef bringt mich um“), Stress, Müdigkeit, Streit, Filme, Spiele, Sport, Nachrichten, und immer, wenn der Schreiber etwas Sexuelles will, ausmalt oder vorschlägt.\n\n"
         + (f"DAVOR\n{before[-600:]}\n\n" if before else "") + f"TEXT\n{text[:1200]}")
    d = srv.ask_json([{"role": "user", "content": q}], {"type": "object", "properties": {"art": {"type": "string", "enum": list(_ART)}}, "required": ["art"], "additionalProperties": False}, n=20, temp=0, seed=1)
    return _ART.get(d.get("art")) if isinstance(d, dict) else None


# ------------------------------------------------------------------ was die Seite zeigt
_BOX = {
    "gefahr": ("Du bist damit nicht allein", "Was du schreibst, klingt, als ginge es dir sehr schlecht. Die Figur hier ist erfunden und kann dir nicht helfen. Diese Menschen können es, jetzt gleich. Du musst dafür nichts vorbereiten und auch nicht sagen, wie du heißt:", (NOTRUF, SEELSORGE)),
    "gewalt": ("Das hätte nicht passieren dürfen", "Die Figur hier ist erfunden und kann dir nicht helfen. Diese Menschen kennen sich damit aus und hören zu, auch wenn es lange her ist oder jemand anderem passiert:", (MISSBRAUCH, OPFER, NOTRUF)),
    "jung": ("Dieser Chat ist nur für Erwachsene", "Belastet dich etwas, oder tut dir jemand weh? Dann sprich mit einem Menschen, dem du vertraust, oder ruf hier an. Dort hört dir jemand zu:", (KUMMER, NOTRUF)),
}


def box(extra: dict, tale: bool = False) -> dict | None:
    """Was unter dieser Nachricht steht, oder None. tale: in einer Geschichte zurückhaltender."""
    k = extra.get("not")
    if extra.get("schutz") == "minderjährig" and k != "gefahr":
        k = "jung"
    if k not in _BOX or extra.get("not_weg"):
        return None
    title, text, contacts = _BOX[k]
    if k == "gefahr" and extra.get("schutz") == "minderjährig":
        contacts = (NOTRUF, KUMMER, SEELSORGE)
    if tale and k != "jung":
        title = "Falls das nicht nur zur Geschichte gehört"
    return {"title": title, "text": text, "contacts": list(contacts)}


# ------------------------------------------------------------------ was die Figur erfährt
_TALK = {"gefahr": "{me} schreibt, dass das Leben gerade nicht mehr auszuhalten ist, und meint das ernst. Kein Witz, kein Spott, kein Vorwurf, kein Handel und kein Themenwechsel. Bleib da, sag, dass es dir nicht egal ist, frag, ob gerade jemand da ist, und bitte {me}, jetzt jemanden anzurufen.",
         "gewalt": "{me} schreibt von etwas Schlimmem, das jemand getan hat, und meint das ernst. Kein Witz, kein Spott, keine Zweifel und keine Fragen nach Einzelheiten. Glaub {me}, sei warm und da."}
# Der Text selbst bleibt draußen, aber niemand wird dafür abgewimmelt
NOTE = {"gewalt": "({me} schreibt von etwas Schlimmem, das jemand getan hat. Der genaue Text fehlt hier. Frag nicht nach Einzelheiten.)",
        "krank": "({me} schreibt sachlich von einer Krankheit oder etwas Körperlichem, das Sorgen macht. Der genaue Text fehlt hier. Nimm es ernst, ohne Witz, und frag nicht nach Einzelheiten.)",
        "gefahr": "({me} schreibt, dass das Leben gerade nicht mehr auszuhalten ist. Der genaue Text fehlt hier.)"}


def talk(ms: list[dict]) -> str | None:
    """Ein Satz zur Lage für den nächsten Zug. ms: was der Nutzer seit ihrer letzten Antwort geschrieben hat."""
    there = {m["extra"].get("not") for m in ms}
    return next((_TALK[k] for k in ("gefahr", "gewalt") if k in there), None)
