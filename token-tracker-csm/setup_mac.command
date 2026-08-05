#!/bin/bash
# ============================================================
#  Token Tracker — Start (macOS)
#  Doppelklick genuegt. Fragt einmalig nach der E-Mail und
#  startet dann das Tracking im Hintergrund.
# ============================================================
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

# 1) Python 3 vorhanden?
if ! command -v python3 >/dev/null 2>&1; then
  osascript -e 'display dialog "Python 3 ist nicht installiert.\n\nBitte im SAP Self-Service oder unter python.org installieren und danach dieses Skript erneut doppelklicken." buttons {"OK"} default button "OK" with icon stop'
  exit 1
fi

# 2) E-Mail aus .env lesen; falls Platzhalter/leer -> per Dialog abfragen
EMAIL=$(grep '^TOKEN_TRACKER_EMAIL=' .env | cut -d= -f2)
if [ "$EMAIL" = "deine.email@sap.com" ] || [ -z "$EMAIL" ]; then
  EMAIL=$(osascript -e 'text returned of (display dialog "Bitte deine SAP-E-Mail-Adresse eingeben (z. B. max.mustermann@sap.com):" default answer "" buttons {"Abbrechen","OK"} default button "OK")' 2>/dev/null)
  if [ -z "$EMAIL" ]; then
    osascript -e 'display dialog "Keine E-Mail eingegeben. Vorgang abgebrochen." buttons {"OK"} default button "OK" with icon stop'
    exit 1
  fi
  # In .env schreiben (Zeile ersetzen)
  TMP=$(mktemp)
  grep -v '^TOKEN_TRACKER_EMAIL=' .env > "$TMP"
  echo "TOKEN_TRACKER_EMAIL=$EMAIL" >> "$TMP"
  mv "$TMP" .env
fi

# 3) Laeuft bereits?
if pgrep -f "watcher.py" >/dev/null 2>&1; then
  osascript -e 'display dialog "Token Tracker laeuft bereits im Hintergrund.\n\nDu musst nichts weiter tun." buttons {"OK"} default button "OK"'
  exit 0
fi

# 4) Testlauf (eine Sendung), damit Fehler sofort sichtbar werden
TEST=$(python3 "$DIR/watcher.py" --once 2>&1)
if echo "$TEST" | grep -q "OK"; then
  STATUS="Verbindung zum Dashboard erfolgreich getestet."
else
  STATUS="Hinweis: Der Testlauf meldete ein Problem. Das Tracking startet trotzdem und versucht es weiter.\n\nDetails:\n$TEST"
fi

# 5) Dauerhaft im Hintergrund starten (Log im Home-Verzeichnis)
nohup python3 "$DIR/watcher.py" >> "$HOME/token_tracker.log" 2>&1 &

osascript -e "display dialog \"Token Tracker gestartet fuer:\n$EMAIL\n\n$STATUS\n\nEr sendet ab jetzt alle 5 Minuten automatisch. Du kannst dieses Fenster schliessen.\" buttons {\"OK\"} default button \"OK\""
