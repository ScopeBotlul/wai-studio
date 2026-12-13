# WAI Studio

Lokales Bildgenerierungs-Programm für **WAI-illustrious-SDXL** (aktuell v17.0) mit Civitai-Anbindung.

## Installation & Start

1. **Windows:** `WAI Studio.exe` (oder `start.bat`) doppelklicken. Beim ersten Start richtet sich WAI Studio in einem Konsolenfenster selbst ein (erstellt `.venv`, installiert PyTorch mit CUDA und alle Pakete, ca. 10–20 Min.; fehlt Python, bietet es die Installation von Python 3.12 an). Danach öffnet es sich in einem eigenen Fenster ohne Konsole (oder `python run.py` für den Browser, Adresse `http://127.0.0.1:7860`). Meldungen und Fehler stehen in `logs/wai.log`. Zur Fehlersuche: **Einstellungen → Fehlersuche → „Konsole anzeigen“** oder `start.bat konsole`. Pakete reparieren: `start.bat install`. Die EXE ist nur ein kleines Startprogramm (Quelltext in `tools/launcher.cs`); Windows kann sie beim ersten Mal mit „Der Computer wurde durch Windows geschützt“ melden → „Weitere Informationen“ → „Trotzdem ausführen“.
2. **Mac (Apple-Chip M1–M4):** `start.command` doppelklicken (beim ersten Mal per Rechtsklick → „Öffnen“, weil macOS Dateien aus dem Internet sonst blockiert). Richtet sich beim ersten Start genauso selbst ein (PyTorch mit Apple-Chip-Unterstützung) und öffnet dann das Fenster; das Terminal-Fenster bleibt dabei offen. Auf dem Mac laufen Bilder, Comic, LoRA-Browser, Galerie und Tagger – langsamer als mit einer NVIDIA-Karte (grob 15–60 s pro Bild je nach Chip), empfohlen sind 24 GB Arbeitsspeicher oder mehr. **Bild → Video** und **LoRA trainieren** brauchen eine NVIDIA-Karte und sind auf dem Mac abgeschaltet.
3. Modell bereitstellen – eine der beiden Varianten:
   - **Vorhandenes Modell nutzen:** Einstellungen → „Vorhandene Modell-Ordner einbinden“ → „Laufwerke durchsuchen“ (findet ComfyUI/Forge/A1111) oder Pfad eingeben. Es werden nur WAI/SDXL-kompatible Checkpoints und LoRAs angezeigt.
   - **Herunterladen:** Update-Center → neueste WAI-Version (~6,6 GB). Abgebrochene Downloads werden automatisch fortgesetzt.
4. Oben links in der Leiste das aktive Modell wählen.

Voraussetzung (Windows): NVIDIA-GPU mit ≥ 8 GB VRAM (mit Einstellung „Wenig VRAM“ ab ~6 GB), Python 3.11 oder 3.12 (3.10 geht für Bilder, Bild → Video braucht 3.11+). Die Startdatei wählt automatisch 3.12/3.11, wenn installiert. Läuft WAI Studio schon mit Python 3.10: Update-Center → „Python & Pakete“ → **„🐍 Python 3.12 automatisch einrichten“** installiert Python 3.12 (nur für den Benutzer, ohne Admin), baut daneben eine neue Umgebung (`.venv-new`, ca. 10 GB) und tauscht sie per „Umstellen & neu starten“ aus. Modelle, Bilder und Einstellungen bleiben erhalten.

## Funktionen

| Bereich | Inhalt |
|---|---|
| **Prompt → Bild** | Prompt/Negativ, Qualitäts-Tags, Stil-Presets, 10 Sampler, Schritte, CFG, Größen-Presets, Seed (🎲/♻), Anzahl, Endlos-Modus, Hires-Fix (Warnung bei zu großer Auflösung über ca. 1,3 MP mit Ein-Klick-Umstellung auf Grundgröße + Hires-Fix, weil SDXL sonst Figuren und Gliedmaßen doppelt malt), Gesichts-Fix (wie ADetailer), LoRAs mit Gewicht, IP-Adapter (Plus / Plus-Face / Standard), ControlNet (Canny, Skizze, OpenPose, Tiefe), Live-Vorschau während des Generierens |
| **Bild → Bild** | Variation, Inpainting (Maske malen, „nur maskierter Bereich“), Outpainting (Bild erweitern), Hochskalieren mit Detail-Neugenerierung, **🏷 Tags aus Bild** (lokaler WD14-Tagger, siehe Bild-Tagger), Parameter aus PNG lesen (auch A1111/Forge-Bilder), Einfügen per Strg+V / Drag & Drop |
| **Bild → Video** | Aus einem Bild einen kurzen Clip machen (Wan 2.2): Bewegung beschreiben, Länge 2–10 s, Video-LoRAs, Schnellmodus (4 Schritte), Ergebnis als MP4 und auf Wunsch als GIF; „🎬 Video“ an jedem Ergebnis und in der Galerie |
| **Comic Studio** | Mehrere Seiten (A4), 9 Panel-Layouts, Prompt pro Panel + gemeinsame Charakter-/Stil-Tags, gemeinsame LoRAs & Charakter-Referenz (IP-Adapter) für konsistente Figuren, Seed-Sperre, Panel-Bild verschieben/zoomen (Alt+Ziehen / Alt+Mausrad), Sprechblasen (Sprache, Gedanke, Ausruf, Erzähltext, Soundeffekt) mit verschiebbarer Spitze, Projekte speichern/öffnen („Speichern“ legt auch die Seiten als PNG in `outputs/comics` ab → Galerie „Comics“), Export als PNG |
| **Comic: Figur festlegen** | „🎯 Aussehen aus Panel“ liest Aussehen & Kleidung eines gelungenen Panels per Tagger aus und schreibt sie in die gemeinsamen Charakter-Felder – sonst wählt das Modell bei jeder Pose neu (z. B. Strumpfhose statt Overknees). Warnung, wenn eine IP-Adapter-Referenz bei bekannten Figuren eher schadet |
| **Comic: Outfits** | Zieht sich die Figur um: weitere Outfits anlegen (von Hand, per 🎯 aus einem Panel oder aus einer LoRA-Variante) und im Panel wählen. Das Outfit gilt ab diesem Panel, bis wieder gewechselt wird, und ersetzt dort „Kleidung“. Bei LoRA-Varianten werden die Trigger der anderen Varianten automatisch weggelassen |
| **Comic: Panels** | Leeres Panel übernimmt Ort & Licht vom vorherigen (✕ leeren), „⤵ Übernehmen“ kopiert ausgewählte Felder aus einem anderen Panel, eingesetzte Bilder mit Generierungsdaten füllen die Panel-Felder automatisch. Panels mit Bild: „↺ Einstellungen wiederherstellen“ holt Prompt & Seed des Bildes zurück ins Panel, „⤴ In Prompt → Bild“ übernimmt alle Einstellungen nach Prompt → Bild. Fertige Comic-Seiten in der Galerie haben keine eigenen Generierungsdaten – „📖 Im Comic Studio öffnen“ lädt dort das Projekt mit allen Panels |
| **Als Referenz** | „👤 Als Referenz“ an Comic-Panels, Ergebnissen und in der Galerie: Ausschnitt (Gesicht / Figur / ganzes Bild) als IP-Adapter-Referenz übernehmen – ein gutes Vorbild für alle Panels hält die Figur gleich |
| **LoRA-Browser** | Civitai-Suche direkt im Programm, **nur WAI-kompatible LoRAs** (Basismodell Illustrious, optional NoobAI), Vorschaubilder/Videos, NSFW-Filter & Unschärfe (Umschalter **Normal / 18+** direkt neben der **Arten-Auswahl** – Charaktere, Stil, Kleidung, Posen, Konzept, Hintergrund; gilt für die Civitai-Suche, installierte LoRAs und die LoRA-Auswahl – Civitai blendet im 18+-Modus Figuren aus, die es als minderjährig einstuft; die findet man unter „Normal“), Versionen, Trigger-Wörter, **Rechtsklick auf ein Beispielbild → „Als Vorschau festlegen“** (für installierte LoRAs), Ein-Klick-Download mit Fortschritt, Verwaltung installierter LoRAs (**☑ Auswählen** bzw. Strg/Shift+Klick: mehrere LoRAs auf einmal löschen; **🧹 unpassende**: zeigt LoRAs für Pony/reines SDXL, andere Bauarten wie SD 1.5/Flux und defekte Dateien und wählt sie zum Löschen aus – auch über den Filter „Unpassend“; auch **LyCORIS-LoRAs** wie LoHa/LoKr und LoRAs mit Original-UNet-Namen aus ComfyUI/OneTrainer werden geladen – sie werden beim Laden in normale LoRAs umgewandelt), Sortierung nach Relevanz, **Suchverlauf** und **🔖 Merkliste** für LoRAs, die man später ausprobieren will. In der LoRA-Auswahl und unter LoRA-Browser → Installiert öffnet ein **Rechtsklick** auf eine LoRA ein Menü (Einfügen bzw. → Prompt / → Comic, Aktivierung bearbeiten, Vorschau erzeugen, Trigger kopieren, Civitai-Info, Update laden, Löschen) |
| **Bild-Tagger** | Erkennt Danbooru-Tags in einem Bild – lokal auf dem Prozessor, ohne Grafikkarte. Dialog mit anklickbaren Vorschlägen samt Sicherheit in %, Regler für die Mindest-Sicherheit, Rating und erkannte Figuren; ausgewählte Tags werden in Prompt → Bild oder Bild → Bild einsortiert (Hinzufügen oder Ersetzen – Tags aktiver LoRAs bleiben). Bei eigenen Bildern zeigt er zusätzlich, welche Prompt-Tags im Bild kaum zu sehen sind. Erreichbar über Galerie (Detailansicht und Rechtsklick „🏷 Tags erkennen“), Bild → Bild, den Import-Dialog („⇩ Import“: Bild hineinziehen, mit Strg+V einfügen oder „🏷 Aus Bild erkennen“ – ein hineingezogener Danbooru-Link wird direkt geladen) und automatisch, wenn man ein Bild ohne Generierungsdaten auf Prompt → Bild zieht |
| **Galerie** | Nach Tagen gruppiert, Vorschaubilder im echten Seitenverhältnis (Größe per Regler), lädt beim Scrollen nach. Suche, Favoriten, Filter (Art, LoRA, Datum). **Alben:** Leiste mit Titelbildern über den Bildern (Alle · Favoriten · ＋ Neues Album · Ohne Album · eigene Alben); Bilder per Drag & Drop auf ein Album ziehen (ausgewählte gleich mit) oder „▣ Zum Album“; ein Bild kann in mehreren Alben sein, die Dateien bleiben, wo sie sind. Beim Ziehen bleibt die Album-Leiste oben sichtbar, auch weit unten in der Galerie; bei vielen Alben scrollt sie per Mausrad (über der Leiste) oder wenn man an ihren linken oder rechten Rand zieht; kurz über einem Hauptalbum halten zeigt seine Unteralben rechts daneben als weitere Ziele (die Karte unter dem Mauszeiger bleibt, wo sie ist). Alben selbst lassen sich auf ein anderes Album ziehen (hinein) oder auf „↩“ (eine Ebene höher). Umschalt+Klick wählt alle Bilder zwischen dem zuletzt angeklickten und dem aktuellen aus. **Unteralben:** In einem Hauptalbum legt „＋ Neues Unteralbum“ ein Album darin an (z. B. Anime → Charakter); es gibt nur diese zwei Ebenen, Unteralben enthalten keine weiteren; ein geöffnetes Hauptalbum zeigt zuerst „Unsortiert“ (seine Bilder, die in keinem Unteralbum liegen) und dahinter alle Unteralben; beim Wechsel in ein Unteralbum bleibt die Leiste gleich, nur das aktive Album ist markiert; „↩“ geht zurück. Titelbild, Umbenennen, Verschieben in ein anderes Album („Liegt in“) und Löschen (samt Unteralben, die Bilder bleiben) über ⚙ bzw. die Detailansicht. **Rechtsklick** auf ein Bild: Öffnen, Favorit, Auswählen, Einstellungen übernehmen, Prompt/Seed kopieren, Variation, Hochskalieren, Video, Zum Album, Aus Album entfernen, Als Titelbild, Im Ordner zeigen, Löschen (gehört das Bild zur Auswahl, gelten die Aktionen für alle ausgewählten). Rechtsklick auf ein Album: Öffnen, Unteralbum anlegen, Umbenennen/Verschieben, Titelbild automatisch, Zum Hauptalbum machen, Löschen. „Unscharf“: alle oder nur 18+ – erkannt am Prompt und per Bild-Tagger (WD14, prüft neue Bilder einmal im Hintergrund). Detailansicht mit Einstellungen als Übersicht, Prompt kopieren, Seed kopieren (Klick auf „Seed …“), „Einstellungen übernehmen“, Weiterverarbeitung, „Im Ordner zeigen“; Tasten ← → blättern, F Favorit, Entf löschen; im Raster löscht Entf die ausgewählten Bilder, Strg+A wählt alle, Esc beendet die Auswahl **Vollbild:** Klick aufs Bild in der Detailansicht (auch bei Ergebnissen und Videos) – ganzer Bildschirm, ← → blättern, Mausrad zoomen, Doppelklick 1:1. |
| **Update-Center** | Gegliedert in Bereiche mit Zählern für anstehende Updates und einer **Übersicht** (Programm, Modelle, LoRA-Updates, Video-Modelle, Downloads, Python – ein Klick öffnet den Bereich). WAI- und **NoobAI**-Checkpoint-Versionen (NoobAI getrennt nach Epsilon und V-Pred) (Neueste markiert, Download mit Fortsetzen, Aktivieren; vorhandene Dateien werden per Hash erkannt, auch wenn sie anders heißen), Downloads, installierte Checkpoints, Python-Pakete gegen PyPI prüfen und aktualisieren, Programm-Version |
| **Speicher-Anzeige** | Oben neben der Grafikkarte: belegter Arbeitsspeicher, Warnung (⚠) wenn er knapp wird; ein Klick zeigt die größten Verbraucher (auch ComfyUI, Discord …) und die Programme auf der Grafikkarte. |
| **Einstellungen** | Übersichtlich in Bereiche gegliedert (Civitai-Konto, Generieren, LoRA-Browser, Modell-Ordner, Aussehen, Updates, Fehlersuche) mit Kippschaltern; alles wird **automatisch gespeichert**. Civitai-Login per API-Key (civitai.red), 18+, NoobAI, Wenig-VRAM, VAE, Standard-Prompts, **Farbschema** (7 Vorlagen, Dunkel/Schwarz/Hell, eigene Akzentfarben). |

### Prompt-Syntax
- Gewichtung wie A1111: `(silver hair:1.3)`, `(smile)`, `[background]`
- **Gewichtungs-Regler:** Cursor in einen Tag setzen → kleine Leiste über dem Feld (− / Wert / + / ↺), alternativ Strg+↑/↓ in 0,05er-Schritten
- **Keine doppelten Tags:** steht ein Tag schon im Prompt (auch in einem anderen Feld oder mit anderer Gewichtung), wird er nicht noch einmal eingefügt
- Wildcards: `{red|blue|green} dress` → pro Bild zufällig (seed-abhängig)
- Lange Prompts (> 77 Token) werden vollständig berücksichtigt.
- Tags mit Klammern im Namen (z. B. `rossi_(arknights)`) werden beim Einfügen automatisch maskiert: `rossi_\(arknights\)`.

### Strukturierter Prompt
In allen Studios lässt sich der Prompt nach Kategorien aufteilen: **Charakter, Aussehen, Kleidung & Gegenstände, Ausdruck, Pose & Aktion, Bildausschnitt & Blick, Ort & Hintergrund, Licht & Stimmung, Stil, Sonstiges**.
- **LoRA-Tags hervorgehoben:** Jede aktive LoRA hat eine eigene Farbe (Streifen links am LoRA-Eintrag). Ihre Trigger sind in den Prompt-Feldern und den Bereichen in dieser Farbe hinterlegt und umrandet, das mit ihr eingefügte Aussehen und Outfit heller hinterlegt und unterstrichen (Legende neben der Suche).
- **🔍 Suche in den Tags** (über den Feldern): markiert alle Treffer in allen Feldern bzw. im Freitext, zeigt die Anzahl; Enter springt zum nächsten Treffer (Umschalt+Enter zurück, lange Felder scrollen mit), Esc leert die Suche. Leerzeichen und _ gelten als gleich.
- **⇩ Import:** Link zu einem Beitrag von Danbooru, AIBooru, Safebooru oder Gelbooru, eine Danbooru-Nummer oder eine kopierte Tag-Liste einfügen. Die Tags erscheinen nach Feldern gruppiert zum An- und Abwählen (Künstler, Serie und Meta sind zunächst aus) und ergänzen oder ersetzen dann den Prompt.
- Umschalter **Felder / Freitext**. Beim Tippen springt ein Tag, sobald er mit Komma abgeschlossen ist (oder beim Verlassen des Feldes), in sein passendes Feld – z. B. „long hair“ aus „Charakter“ nach „Aussehen“. Tags ohne eindeutige Kategorie bleiben, wo sie getippt wurden. „⇅ Sortieren“ verteilt einen eingefügten Freitext-Prompt automatisch auf die Felder. Auch dabei bleiben unbekannte Tags in ihrem Feld statt unter „Sonstiges“. Tags, die keine Regel kennt, werden in der Danbooru-Tagliste nachgeschlagen: Figuren und Serien kommen zu „Charakter“, Künstler und Meta-Tags (z. B. `highres`) zu „Stil“.
- Alle zehn Felder sind immer sichtbar und wachsen mit dem Text mit.
- **Strg+Z / Strg+Y** (bzw. Strg+Umschalt+Z) macht Änderungen in Prompt → Bild und Bild → Bild rückgängig bzw. wiederholt sie: Tippen, LoRA hinzufügen/entfernen (samt ihrer Tags), Gewichte, „Einstellungen übernehmen“, Sortieren, Leeren und alle Einstellungen (bis zu 100 Schritte).
- Die Felder werden in fester Reihenfolge zu einem Prompt zusammengesetzt.
- Im Comic Studio stehen Charakter, Aussehen und Kleidung im gemeinsamen Bereich (gilt für alle Panels). Ausdruck, Pose, Bildausschnitt, Ort und Licht werden pro Panel gesetzt.
- Die Einsortierung beruht auf Schlüsselwörtern und einer Liste von rund 2 700 Danbooru-Figuren. Seltene Tags landen unter „Sonstiges“.

### LoRA-Aktivierung automatisch
Beim Hinzufügen einer LoRA wird der Aktivierungs-Prompt ermittelt und in die passenden Felder eingefügt. Die Quellen:
1. **Civitai**: Trigger-Wörter der Version. Bei fremden Dateien wird die Version per SHA256-Hash gesucht.
2. **Trainingsdaten in der Datei** (Kohya-Metadaten): Trigger-Wort, typisches Aussehen und benannte **Outfit-Varianten**.
3. **Beispielbilder auf Civitai**: Prompts, die die Ersteller tatsächlich verwendet haben.

**Empfehlungen des Erstellers:** Beim Hinzufügen wird das Gewicht übernommen, das der Ersteller in seinen Beispielbildern nutzt (sonst 0,8). Verlangt die Beschreibung, ohne Qualitäts-Tags zu arbeiten (z. B. bei Pixel-Art), werden die Qualitäts-Tags abgeschaltet und `lowres`/`low quality` aus dem Negativ entfernt. Beim Entfernen der LoRA wird das wiederhergestellt. Der Hinweistext steht unter „ⓘ Ersteller“ auf dem Chip.

Auf dem LoRA-Chip lässt sich die Variante wählen; **Aussehen** (Haare, Augen, Frisur …) und **Kleidung** (Outfit, Accessoires) sind getrennt schaltbar – z. B. Kleidung aus, um der Figur ein eigenes Outfit zu geben (gilt auch in Bereichen). Der Tooltip zeigt die jeweiligen Tags. Mit ✎ kann man den Prompt bearbeiten oder neu ermitteln. Wird die LoRA entfernt, verschwinden auch ihre eingefügten Tags.

Nach jedem Download wird automatisch analysiert. Im LoRA-Browser ermittelt „Aktivierung für alle ermitteln“ die Aktivierung für bereits vorhandene LoRAs.

### Tag-Autovervollständigung
Beim Tippen in jedem Prompt-Feld erscheinen passende Danbooru-Tags mit Häufigkeit (≈ 100 000 Tags inkl. Aliase, beim ersten Start automatisch geladen) sowie die Trigger-Wörter installierter LoRAs. Auswahl mit ↑↓ und Enter/Tab. Gehört ein Tag in eine andere Kategorie (z. B. „twintails“ im Feld Sonstiges), wird er direkt ins richtige Feld verschoben („→ Aussehen“). Ist NSFW in den Einstellungen aus, werden explizite Tags nicht vorgeschlagen.

### Auf Deutsch schreiben
- **„🇩🇪 → Tags“** im Prompt-Kopf (auch im Comic Studio für Figur und Panel): deutsche Beschreibung als Stichworte oder Sätze eingeben, z. B. „Frieren sitzt lächelnd auf einem Baumstamm im Wald, Winterjacke“ → `frieren, sitting, smile, log, forest, winter coat`. Vor dem Einfügen lassen sich die Tags prüfen und abwählen; die Tags werden automatisch in die passenden Felder sortiert.
- Ablauf: Abschnitte, die im deutschen Tag-Wörterbuch stehen, werden direkt zum Tag; Figurennamen und LoRA-Trigger bleiben unverändert; der Rest wird mit opus-mt-de-en übersetzt und mit der Danbooru-Liste abgeglichen. Alles offline, ohne Grafikspeicher.
- **Handlungen** bleiben erhalten: „schaut auf ein Haus“ → `looking at house` + `house`, „hält ein Schwert“ → `holding sword`, „lehnt an einer Wand“ → `leaning on wall`. Gibt es dafür keinen Danbooru-Tag, wird eine kurze englische Phrase eingefügt (im Dialog blau mit „Phrase“ markiert); SDXL versteht solche Phrasen meist.
- Die **Autovervollständigung** versteht Deutsch („rote Ha…“ → `red hair · rote Haare`), unter dem aktiven Feld steht die deutsche Bedeutung der Tags.
- Das Wörterbuch (`models/tagger/tags_de.json`, ~7 000 Tags maschinell übersetzt + handgepflegte Begriffe) wird beim ersten Gebrauch einmalig erstellt (lädt 2 × ~300 MB Übersetzungsmodelle).

### LoRAs und Modelle vom PC einbinden
LoRA-Browser → „Installiert“ → **„💻 PC durchsuchen“**: durchsucht alle Laufwerke (parallel, liest nur die Dateiköpfe) nach SDXL-LoRAs **und Modellen (Checkpoints wie WAI, NoobAI, andere SDXL-Modelle)**. Pro Ordner steht, was zu WAI/NoobAI passt, was schon in der Sammlung liegt und was für andere Modelle ist (SD 1.5, Flux, Wan, Anima …). Ausgewählte Ordner werden **eingebunden** – die Dateien werden direkt aus ihrem Ordner geladen, nichts wird kopiert (`extra_lora_dirs` / `extra_checkpoint_dirs`, Unterordner inklusive). LoRAs lassen sich auf Wunsch auch nach `models/loras` kopieren.

**Per Drag & Drop installieren:** eine `.safetensors`-Datei einfach ins Programmfenster ziehen. Die Art wird automatisch erkannt: SDXL-LoRAs landen in `models/loras` (und werden in „Prompt → Bild“ gleich eingefügt), Wan-2.2-Video-LoRAs in `models/video_loras`, SDXL-Checkpoints in `models/checkpoints`. Passt eine Datei nicht (SD 1.5, Flux …), kommt eine Meldung. Civitai-Infos (Aktivierungswörter, Vorschaubild) werden automatisch nachgeladen. Alternativ „📂 Datei importieren“ im LoRA-Browser unter „Installiert“ oder in der LoRA-Auswahl.

### Lieblings-Ersteller
Im LoRA-Browser neben jedem Ersteller-Namen ein **☆** – anklicken merkt den Ersteller. **„★ Ersteller“** oben listet alle gemerkten Ersteller; ein Klick zeigt nur ihre LoRAs (neueste zuerst). Ein Klick auf einen Ersteller-Namen filtert ebenfalls. Ersteller lassen sich dort auch per Benutzername hinzufügen oder entfernen.

### ✨ Mehr davon
Unter jedem Bild (Prompt → Bild): erzeugt 4 Varianten mit gleicher Komposition und leicht anderen Details (Startrauschen des Originals wird zu 20 % mit neuem Rauschen gemischt, Shift-Klick: 35 % = stärker abweichend). Funktioniert auch mit LoRAs, Bereichen und ControlNet.

### 🕺 Posen-Editor
ControlNet → **„🕺 Pose-Editor“**: Strichmännchen (OpenPose) direkt zusammenstellen statt ein passendes Foto zu suchen. Vorlagen (Stehen, Winken, Hände an der Hüfte, Arme verschränkt, Arme hoch, Gehen, Rennen, Sitzen, Knien, Seitenansicht), Gelenke ziehen, Figur verschieben, Mausrad = Größe, mehrere Figuren (gleich groß nebeneinander), Spiegeln, Gelenke per Doppelklick ausblenden (z. B. Beine beim Brustbild), Foto als Vorlage zum Nachzeichnen. „Als Pose übernehmen“ stellt ControlNet auf „Pose“. Klick auf das Steuerbild öffnet die Pose wieder zum Bearbeiten.

### 🎓 LoRA trainieren
Zwischenstände werden bei langen Trainings automatisch als `<Name>_step<N>` gespeichert, beim Abbrechen (ab 100 Schritten) als `<Name>_abgebrochen`. Eine gleichnamige fremde LoRA wird nicht überschrieben (Endung `_2`).
Eigener Bereich in der Seitenleiste: Datensatz anlegen, 15–40 Bilder hinzufügen (Dateien, Drag & Drop oder aus der Galerie), Tags werden automatisch erkannt und sind pro Bild bearbeitbar, Trigger-Wort und Art (Figur, Stil, Outfit, Konzept) festlegen, Training starten. Trainiert wird auf dem aktiven Modell (WAI oder NoobAI, auch V-Pred) mit Rang 8/16/32, Min-SNR-Gewichtung, Gradient Checkpointing und fp16 (~11–13 GB Grafikspeicher, RTX 4080: ~1 Schritt/s). Ergebnis: `models/loras/<Name>.safetensors` im Kohya-Format (läuft auch in ComfyUI/Forge) mit automatisch erkanntem Trigger und Aussehen plus Vorschaubild. Datensätze liegen in `models/training`.

### Charakter-Bibliothek
„👤 Charakter“ im Prompt-Kopf (alle Studios inkl. Comic): Figur mit Charakter-/Aussehen-/Kleidungs-Feldern, LoRAs (Gewicht, Variante), Referenzbildern (IP-Adapter), Seed, Vorschaubild und Notizen speichern und mit einem Klick wieder einsetzen. Gespeichert in `models/characters`.

### Bereiche (Regional Prompting, Prompt → Bild)
Mehrere Figuren getrennt beschreiben, ohne dass sich Haarfarben und Outfits vermischen. Vorlagen (2 nebeneinander/übereinander, 3 Spalten, links groß) oder eigene Rechtecke ziehen; pro Bereich ein Prompt, Figuren auch direkt aus der Charakter-Bibliothek. Der Hauptprompt beschreibt die Szene (z. B. `2girls, park`), „Szene überall“ regelt, wie stark er überall mitwirkt. **Regional LoRA:** An jeder LoRA lässt sich unter „wirkt in“ ein Bereich wählen – die LoRA wirkt dann nur dort (ihre Wirkung wird mit der Bereichsmaske multipliziert; Text-Schlüssel der Cross-Attention nur für den Text des eigenen Bereichs). So bekommt Frieren keinen Fuchsschwanz von Rossis LoRA. **Automatisch verteilen:** Beim Einschalten der Bereiche (oder mit „⇣ Figuren verteilen“) werden Trigger und Aussehen jeder Charakter-LoRA aus dem Hauptprompt in einen eigenen Bereich verschoben – steht im Bereich schon ein Name („Frieren“), kommt die Figur dorthin. Im Hauptprompt bleibt die Szene (`2girls`, Pose, Ort), und jede Charakter-LoRA wird automatisch ihrem Bereich zugeordnet. Beim Ausschalten wandern die Tags zurück. Funktioniert mit Hires-Fix, Gesichts-Fix, ControlNet und IP-Adapter.

### Bild → Video (Wan 2.2)
Eigener Bereich „🎬 Bild → Video“: Startbild wählen (ziehen, einfügen oder „🎬 Video“ an einem Ergebnis bzw. in der Galerie), beschreiben, was passieren soll, Länge wählen, „Video erzeugen“. Ergebnis als MP4 (Schleife), auf Wunsch zusätzlich als GIF. Wie bei Bildern wird ein Video erst mit **„💾 Speichern“** behalten (`outputs/videos`); nicht gespeicherte Videos sind in „Letzte Videos“ markiert und werden nach 3 Tagen gelöscht. Während der Erzeugung zeigt WAI die Restzeit. **„⏭ Weiter ab letztem Bild“** nimmt das letzte Bild als neues Startbild – so lassen sich Clips zu einem längeren Video aneinanderhängen.

- **Modelle** lädt man im **Update-Center → Video-Modelle** selbst herunter:
  - **Wan 2.2 Bild → Video 14B** (ca. 33 GB): beste Qualität, passt zu fast allen Video-LoRAs auf Civitai. Komprimiert (GGUF Q4_K_M) mit 4-Schritt-Beschleunigung (Lightning). 480p, 16 Bilder/s; „Hoch“ = 720p.
  - **Wan 2.2 Bild → Video 5B Turbo** (ca. 20 GB): schneller, 720p mit 24 Bildern/s, schwächere Bewegung.
  - Der Text-Encoder (UMT5-XXL, 11 GB) wird geteilt. Gespeichert in `models/video`.
- **Speicher:** Für Videos wird das Bild-Modell entladen (und umgekehrt). Der Text-Encoder rechnet den Prompt nur kurz auf der Grafikkarte und wird sofort wieder freigegeben – so reichen 16 GB Grafik- und 32 GB Arbeitsspeicher. Andere Programme (vor allem Spiele) sollten währenddessen geschlossen sein. Das Video-Modell kommt im Schnellmodus bzw. bei knappem Grafikspeicher (z. B. wenn Discord oder ein Stream welchen belegt) im **sparsamen Modus** blockweise auf die Grafikkarte (~5 GB statt ~14 GB, im Schnellmodus sogar etwas schneller) – sonst würde Windows in den Arbeitsspeicher auslagern und alles extrem langsam machen. Reicht selbst das nicht, zeigt WAI an, welche Programme wie viel belegen. **Abbrechen** wirkt sofort.
- **Dauer** (RTX 4080, 14B, Schnellmodus, 480p): 2-Sek.-Clip ca. 2 Min., 5-Sek.-Clip ca. 4–5 Min. inkl. Laden.
- **Video-LoRAs:** LoRA-Browser → „🎬 Video-LoRAs“ zeigt nur passende LoRAs (Basis Wan 2.2 I2V-A14B bzw. TI2V-5B); High-/Low-Noise-Paare (auch als getrennte Versionen hochgeladen; erkannt an „high/low“, „HN/LN“ oder „-H-/-L-“ im Dateinamen) erscheinen als **ein** Eintrag „High + Low“ und werden zusammen geladen und automatisch dem richtigen Modellteil zugeordnet. Gespeichert in `models/video_loras`. Aktivierungswörter: Ein einzelnes kommt beim Hinzufügen automatisch in den Prompt. Hat eine LoRA mehrere (meist je Szene eins), erscheinen sie als Chips unter der LoRA – eins anklicken, nicht alle.

### Gesichts-Fix (wie ADetailer)
Schalter unter „Gesichts-Fix“ (Prompt → Bild und Bild → Bild): Nach dem Generieren (und nach dem Hires-Fix) findet ein kleines Erkennungsmodell (`face_yolov8n`, ~6 MB, wird beim ersten Mal nach `models/adetailer` geladen) alle Gesichter. Jedes wird mit Rand ausgeschnitten, in ~1 Megapixel mit wenig Denoise (Standard 0,4) neu gemalt und mit weicher Maske wieder eingesetzt – schärfere Augen und Gesichter, besonders bei kleinen Figuren. Mit Bereichen bekommt jedes Gesicht den Prompt und die LoRAs seines Bereichs. Optional ein Zusatz-Prompt nur fürs Gesicht. Einstellungen entsprechen ADetailer (Erkennung ab 0,3, Rand 32 px, Masken-Weichzeichnung 4, Vergrößerung 4).

### Bild in „Prompt → Bild“ ziehen
Ein PNG mit Metadaten (eigene WAI-Bilder, A1111/Forge) auf „Prompt → Bild“ ziehen öffnet ein Auswahlfenster: einzeln anhaken, was übernommen wird, nämlich Charakter, Aussehen, Kleidung, Ausdruck, Pose, Ort … (jede Prompt-Gruppe einzeln), Negativ-Prompt, LoRAs mit Gewicht, Seed, Größe, Sampler/Schritte/CFG, Hires-Fix, Gesichts-Fix, Bereiche und Modell. **Ersetzen** oder **Ergänzen**, Schnellauswahl „Alles / Nur Prompt / Nur Figur / Nichts“. Nicht installierte LoRAs werden angezeigt und lassen sich per Klick suchen.

### Bilder aus A1111 / Forge nachstellen
„Parameter aus Bild lesen“ (Bild → Bild) und „Einstellungen übernehmen“ (Galerie) verstehen auch Bilder aus A1111/Forge: Prompt und Negativ, `<lora:Name:Gewicht>` (wird der installierten LoRA zugeordnet), Sampler inkl. „Schedule type: Karras“, Schritte, CFG, Seed, Größe, Hires-Fix und ADetailer (→ Gesichts-Fix). Ist das Modell installiert, kann es gleich aktiviert werden; fehlende LoRAs lassen sich per Klick auf Civitai suchen. Wichtig: Bilder als **Originaldatei** weitergeben (z. B. Discord-Anhang über `cdn.discordapp.com` herunterladen) – Vorschaubilder, WebP-Konvertierung oder Upscaler wie Upscayl entfernen die Daten.

### Programm-Updates (GitHub)
Update-Center → **Programm**: prüft das in den Einstellungen eingetragene GitHub-Repository (neuestes Release, sonst `version.json` im Hauptzweig), zeigt die Neuerungen und installiert per Klick. Das Update wird erst vollständig entpackt und geprüft, dann übernommen; schlägt etwas fehl (auch die Paket-Installation), wird der alte Stand aus `backup/` automatisch wiederhergestellt (die letzten 3 bleiben). `config.json`, `models/`, `outputs/` und `.venv/` werden nie angefasst. Danach „⟳ Jetzt neu starten“ – laufen noch Aufträge oder Downloads, fragt WAI vorher nach. In einem Git-Ordner (Entwicklerkopie) ist das Selbst-Update gesperrt, dort `git pull` verwenden.

Startet WAI nach einem Update nicht mehr, erscheint eine Meldung mit den letzten Log-Zeilen und dem Angebot, den vorherigen Stand wiederherzustellen.

**Neue Version veröffentlichen:** in `version.json` die Versionsnummer erhöhen und unter `changes` die Neuerungen eintragen, dann `git commit` + `git push` (optional zusätzlich ein GitHub-Release mit Tag `v1.2.0` – dessen Text erscheint dann als Änderungsnotiz).

### Generieren & Speichern
- Während einer Generierung ist **„Generieren“ gesperrt** (kein versehentlicher Doppelstart); rechts daneben **„■ Abbrechen“**.
- Neue Bilder landen erst in `outputs/_unsaved` und **nicht in der Galerie**. **„💾 Speichern“** (oder Strg+S) übernimmt das angezeigte Bild in die Galerie; gespeicherte Bilder tragen in der Verlaufsleiste ein ✓. Nicht gespeicherte Bilder werden nach 3 Tagen beim Programmstart gelöscht.
- Comic-Panels speichern ihre Bilder in `outputs/comics/_panels` (gehören zum Comic, erscheinen nicht in der Galerie).

### Galerie
Suche nach Prompt-Tags, Seed oder Dateiname, Filter nach LoRA und Zeitraum, Favoriten (★), Sammlungen, Mehrfachauswahl (Strg/Shift+Klick), Blättern mit ← →, **Vergleich** zweier Bilder mit Schieberegler (unterschiedliche Tags werden markiert). Gelöschte Bilder landen im **Windows-Papierkorb**. Ein Index (`outputs/.gallery_index.json`) hält die Suche auch bei vielen Bildern schnell.

### LoRA-Updates & Vorschau
- Installierte LoRAs werden einmal täglich (oder per „Jetzt prüfen“) auf neuere WAI-kompatible Versionen geprüft – Anzeige im Update-Center und im LoRA-Browser, Download mit einem Klick. Die alte Version bleibt erhalten.
- LoRAs ohne Vorschaubild: „🖼 Vorschau erzeugen“ generiert ein Testbild mit dem ermittelten Aktivierungs-Prompt (auch für alle auf einmal).
- Während eines Downloads oder einer Vorschau-Erzeugung zeigt die Vorschau einen Ladekreis mit Fortschritt in Prozent.
- Hat eine andere LoRA schon denselben Dateinamen, wird die neue als `name_v<Version>` gespeichert statt sie zu überschreiben. Abgebrochene Downloads setzen beim nächsten Mal fort.

### WAI & NoobAI
- Beide Modelle basieren auf Illustrious – LoRAs funktionieren meist in beide Richtungen, am besten aber auf dem Modell, für das sie trainiert wurden.
- Jede LoRA zeigt ein Badge relativ zum aktiven Modell: **✓** passt · **≈** meist kompatibel (WAI ↔ NoobAI) · **✗** anderes Basismodell (Pony, SDXL). Erkannt wird das über das Civitai-Basismodell bzw. die Trainingsdaten in der Datei.
- Im LoRA-Browser (Installiert) lässt sich die Markierung pro LoRA überschreiben (WAI / NoobAI / WAI + NoobAI) und nach Familie filtern. Sortierung: Neueste / Älteste zuerst (nach Download- bzw. Hinzufügedatum) oder A – Z / Z – A, auch bei Video-LoRAs; die Wahl wird gemerkt. Die LoRA-Auswahl („+ LoRA hinzufügen“) hat dieselbe Sortierung plus „Passende zuerst“ (Standard); die Video-LoRA-Auswahl folgt der Sortierung unter „Installiert“. Die LoRA-Auswahl sortiert passende LoRAs nach oben.
- NoobAI-**V-Pred**-Modelle werden automatisch erkannt (v-prediction, Zero-SNR, CFG-Rescale 0,7). NoobAI-Checkpoints in BF16 werden speichersparend geladen.
- Empfohlene NoobAI-Tags: `masterpiece, best quality, newest, absurdres, highres` · Negativ: `worst quality, old, early, low quality, lowres, signature, username, logo, bad hands, mutated hands` · Euler a, CFG 4–5, 28 Schritte.

## Ordner
- `models/checkpoints` – Checkpoints (eigene .safetensors hier ablegen)
- `models/loras` – LoRAs (+ `.civitai.json` Infos und `.preview.jpg`)
- `outputs/JJJJ-MM-TT` – generierte Bilder · `outputs/comics` – Comic-Seiten & Projekte
- `config.json` – Einstellungen inkl. API-Key (nur lokal)

IP-Adapter, ControlNet und Tagger werden beim ersten Einsatz automatisch von HuggingFace geladen.

## Hinweise
- IP-Adapter: **Plus Face bei 0,3–0,45** funktioniert mit WAI am besten; höhere Werte übersättigen.
- Typische Zeiten auf einer RTX 4080: 832×1216 mit 20 Schritten ≈ 5 s, Hires-Fix ≈ 9 s.
- Eingebundene Ordner werden nie verändert – Löschen geht nur im eigenen `models`-Ordner.
