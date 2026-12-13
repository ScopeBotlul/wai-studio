#!/bin/bash
# WAI Studio für macOS (Apple-Chip M1–M4). Doppelklick startet das Programm; beim ersten Start wird alles
# selbst eingerichtet (ca. 10–20 Minuten).
#   ./start.command           starten
#   ./start.command install   Python-Pakete neu einrichten / reparieren
# Dieses Terminal-Fenster zeigt die Meldungen. Schließen beendet WAI Studio.
cd "$(dirname "$0")" || exit 1

NEU=0
ARGS=()
for a in "$@"; do
  case "$a" in
    install) NEU=1 ;;
    konsole) ;;
    *) ARGS+=("$a") ;;
  esac
done

fail() {
  echo
  echo "$1"
  echo "Die Einrichtung ist nicht fertig geworden. Bitte die Meldungen oben lesen und start.command danach erneut starten."
  read -r -p "Enter drücken zum Schließen …" _
  exit 1
}

if [ "$(uname -m)" != "arm64" ]; then
  fail "WAI Studio braucht einen Mac mit Apple-Chip (M1 oder neuer). Intel-Macs werden nicht unterstützt."
fi

CHK='import sys,platform; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,12) and platform.machine()=="arm64" else 1)'

find_py() {
  for c in python3.12 python3.11 python3.10 \
           /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
           /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c "$CHK" >/dev/null 2>&1; then
      PY="$c"
      return 0
    fi
  done
  return 1
}

install() {
  echo "=== WAI Studio wird eingerichtet ==="
  echo "Das dauert beim ersten Mal 10–20 Minuten (mehrere GB Download). Dieses Fenster bitte offen lassen."
  echo
  if ! find_py; then
    echo "Kein passendes Python gefunden. Benötigt wird Python 3.12 (3.11 oder 3.10 gehen auch)."
    if command -v brew >/dev/null 2>&1; then
      read -r -p "Python 3.12 jetzt mit Homebrew installieren? [J/n] " ok
      if [ "${ok:-j}" != "n" ] && [ "${ok:-j}" != "N" ]; then
        brew install python@3.12 && find_py
      fi
    fi
    if [ -z "$PY" ]; then
      echo "Bitte Python 3.12 für macOS installieren: https://www.python.org/downloads/release/python-31210/"
      open "https://www.python.org/downloads/release/python-31210/"
      fail "Nach der Installation start.command erneut starten."
    fi
  fi
  echo "Verwende Python $("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])') ($PY)"

  if [ -x .venv/bin/python ] && ! .venv/bin/python -c "import sys" >/dev/null 2>&1; then
    echo "Die vorhandene Umgebung .venv funktioniert nicht mehr und wird neu erstellt …"
    rm -rf .venv
  fi
  if [ ! -x .venv/bin/python ]; then
    rm -rf .venv
    echo "Erstelle virtuelle Umgebung …"
    "$PY" -m venv .venv || fail "Fehler beim Erstellen der Umgebung."
  fi
  rm -f .venv/.wai-installiert
  .venv/bin/python -m pip install --upgrade pip
  echo "Installiere PyTorch (mit Apple-Chip-Unterstützung) …"
  .venv/bin/python -m pip install torch torchvision || fail "PyTorch-Installation fehlgeschlagen."
  echo "Installiere weitere Pakete …"
  .venv/bin/python -m pip install -r requirements.txt || fail "Paket-Installation fehlgeschlagen."
  echo ok > .venv/.wai-installiert
  echo
  echo "=== Fertig! WAI Studio startet jetzt. ==="
}

if [ "$NEU" = 1 ] || [ ! -f .venv/.wai-installiert ] || ! .venv/bin/python -c "import sys" >/dev/null 2>&1; then
  install
fi

echo "WAI Studio läuft. Dieses Fenster offen lassen (minimieren geht) – schließen beendet das Programm."
exec .venv/bin/python run.py --window "${ARGS[@]}"
