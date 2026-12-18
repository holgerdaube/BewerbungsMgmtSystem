#!/usr/bin/env bash
# shellcheck disable=SC2329  # backend_starten und frontend_starten laufen über "${d}_starten"
# start.sh — startet die App im Hintergrund, gebunden an 127.0.0.1. Vorlage aus dem Daube.Tech AI Kit
# (vorlagen/app-web/, Kit 1.14.4), Regeln in ai-kit/bauen/10-stack.md, „Starten und Stoppen“.
#
# Aufruf:  ./start.sh [--open]     --open öffnet die Oberfläche zusätzlich im Browser
# Ports:   aus der .env (PORT, FRONTEND_PORT), zeilenweise gelesen, ohne source, nie ausgegeben
# Exit:    0 läuft (auch: lief schon) · 1 Voraussetzung fehlt · 2 Port von fremdem Programm belegt ·
#          3 App antwortet nicht
set -euo pipefail
cd "$(dirname "$0")"

# ===== Anpassen: nur dieser Block ==========================================================
# Nur für das App-Portal auf dem Mac (tasks/spec_portal_start_stopp.md). Kunden starten mit start.command bzw.
# start_windows.bat; diese Datei kommt nicht ins Kundenpaket. $PORT kommt aus der .env, run_server.py liest ihn aus
# der Umgebung und bindet ohne HOST an 127.0.0.1. Das venv liegt außerhalb des Projekts, wie bei start.command.
VENV="$HOME/.bewerbung_mgmt_venv/bin/python"
backend_starten() {
  cd backend && "$VENV" run_server.py
}
HEALTH_PFAD="/api/health"

OBERFLAECHE=0           # Das Backend liefert die Oberfläche aus; 5173 ist nur der Vite-Dev-Server
frontend_starten() { :; }

# Was vor dem Start da sein muss. Installiert wird nichts, jede Meldung sagt, wie man es behebt.
voraussetzungen_pruefen() {
  [ -x "$VENV" ] || fehlt "Die Python-Umgebung fehlt (~/.bewerbung_mgmt_venv). Einrichten: README.de.md."
}
# ===== Ende des Blocks =====================================================================

APP="$(basename "$PWD")"
fehlt() { echo "Fehler: $*" >&2; exit 1; }

OPEN=0
for arg in "$@"; do
  case "$arg" in
    --open) OPEN=1 ;;
    *) fehlt "Unbekannte Option: $arg (erlaubt: --open)" ;;
  esac
done

# --- 1. Voraussetzungen -------------------------------------------------------------------
[ -f .env ] || fehlt "Die Datei .env fehlt. Vorlage kopieren: cp .env.example .env"
command -v curl >/dev/null 2>&1 || fehlt "curl wurde nicht gefunden."
voraussetzungen_pruefen

# --- 2. Ports aus der .env ------------------------------------------------------------------
trim() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

# env_wert NAME: Wert der letzten Zeile NAME=… der .env, leer, wenn sie fehlt
env_wert() {
  local gesucht="$1" ergebnis="" zeile schluessel wert
  while IFS= read -r zeile || [ -n "$zeile" ]; do
    zeile="${zeile%$'\r'}"
    case "$zeile" in *=*) ;; *) continue ;; esac
    schluessel="$(trim "${zeile%%=*}")"
    [ "$schluessel" = "$gesucht" ] || continue
    wert="$(trim "${zeile#*=}")"
    case "$wert" in
      \"*\") wert="${wert#\"}"; wert="${wert%\"}" ;;
      \'*\') wert="${wert#\'}"; wert="${wert%\'}" ;;
      *) wert="$(trim "${wert%% \#*}")" ;;
    esac
    [ -n "$wert" ] && ergebnis="$wert"
  done < .env
  printf '%s' "$ergebnis"
}

port_lesen() { # port_lesen NAME: gibt die Portnummer aus oder bricht mit Exit 1 ab
  local wert
  wert="$(env_wert "$1")"
  [ -n "$wert" ] || fehlt "$1 fehlt in der .env. Den Wert aus .env.example übernehmen (Register: bauen/ports.md im Kit)."
  case "$wert" in ''|*[!0-9]*) fehlt "$1 in der .env ist keine gültige Portnummer (Zahl von 1 bis 65535)." ;; esac
  [ "$wert" -ge 1 ] && [ "$wert" -le 65535 ] || fehlt "$1 in der .env ist keine gültige Portnummer (Zahl von 1 bis 65535)."
  printf '%s' "$wert"
}

PORT="$(port_lesen PORT)"
DIENSTE="backend"
ADRESSE="http://127.0.0.1:$PORT"
if [ "$OBERFLAECHE" = 1 ]; then
  FRONTEND_PORT="$(port_lesen FRONTEND_PORT)"
  [ "$PORT" != "$FRONTEND_PORT" ] || fehlt "PORT und FRONTEND_PORT in der .env müssen verschieden sein."
  DIENSTE="backend frontend"
  ADRESSE="http://127.0.0.1:$FRONTEND_PORT"
  export FRONTEND_PORT   # für vite.config, etwa den Proxy zum Backend
fi
export PORT

port_von()   { if [ "$1" = backend ]; then printf '%s' "$PORT"; else printf '%s' "$FRONTEND_PORT"; fi; }
pruef_url()  { if [ "$1" = backend ]; then printf 'http://127.0.0.1:%s%s' "$PORT" "$HEALTH_PFAD"; else printf 'http://127.0.0.1:%s/' "$FRONTEND_PORT"; fi; }
bezeichnung(){ if [ "$1" = backend ]; then printf 'Backend'; else printf 'Oberfläche'; fi; }

# --- Hilfen -----------------------------------------------------------------------------------
# .run/<dienst>.pid: Zeile 1 die Prozessnummer (= Prozessgruppe), Zeile 2 ihre Startzeit.
# Die Startzeit schützt vor Nummern, die nach einem Absturz oder Neustart an ein fremdes Programm
# vergeben wurden. ps schreibt sie in der Sprache der Umgebung („Mo. 14 Dez.“ statt „Mon Dec 14“), und das
# App-Portal startet mit LANG=de_DE.UTF-8, ein Terminal oder Claude oft ohne. Deshalb immer in der Sprache C.
startzeit() { LC_ALL=C ps -o lstart= -p "$1" 2>/dev/null || true; }

# startzeit_passt PID ZEILE: die gespeicherte Startzeit gehört zu diesem Prozess. Der zweite Vergleich in der
# Sprache der Umgebung gilt PID-Dateien, die vor Kit 1.14.4 geschrieben wurden.
startzeit_passt() {
  [ "$(startzeit "$1")" = "$2" ] || [ "$(ps -o lstart= -p "$1" 2>/dev/null || true)" = "$2" ]
}

# seit_neustart DATEI: die Datei wurde nach dem letzten Start des Rechners geschrieben. Solange eine
# Prozessgruppe lebt, vergibt macOS ihre Nummer nicht neu; nach einem Neustart kann sie einem fremden
# Programm gehören. Lässt sich die Startzeit des Rechners nicht lesen, gilt die Datei als veraltet.
seit_neustart() {
  local boot
  boot="$(sysctl -n kern.boottime 2>/dev/null | sed -n 's/^{ sec = \([0-9]*\),.*/\1/p')"
  [ -n "$boot" ] && [ "$(stat -f %m "$1")" -ge "$boot" ]
}

# laeuft DIENST: die Prozessgruppe aus der PID-Datei lebt und gehört uns
laeuft() {
  local datei=".run/$1.pid" pid start jetzt
  [ -f "$datei" ] || return 1
  pid="$(sed -n 1p "$datei" | tr -d '[:space:]')"
  start="$(sed -n 2p "$datei")"
  case "$pid" in ''|*[!0-9]*|0|1) return 1 ;; esac   # 1 wäre „alle Prozesse“, nie gültig
  kill -0 -- "-$pid" 2>/dev/null || return 1
  jetzt="$(startzeit "$pid")"
  # Anführer noch derselbe: unsere Gruppe. Anführer beendet, Kindprozesse leben noch: unsere Gruppe, wenn
  # die PID-Datei seit dem letzten Neustart besteht.
  if [ -n "$jetzt" ]; then startzeit_passt "$pid" "$start"; else seit_neustart "$datei"; fi
}

# belegt_von PORT: „Programm (PID n)“ eines Programms, das auf dem Port lauscht, sonst nichts
belegt_von() {
  local aus cmd pid
  aus="$(lsof -nP -iTCP:"$1" -sTCP:LISTEN -Fpc 2>/dev/null || true)"
  [ -n "$aus" ] || return 0
  pid="$(printf '%s\n' "$aus" | sed -n '/^p/{s/^p//p;q;}')"
  cmd="$(printf '%s\n' "$aus" | sed -n '/^c/{s/^c//p;q;}')"
  printf '%s (PID %s)' "${cmd:-unbekanntes Programm}" "${pid:-?}"
}

# gruppe_beenden PGID: TERM, nach 3 Sekunden KILL (nur für Prozesse, die dieser Lauf gestartet hat)
gruppe_beenden() {
  local i=0
  kill -TERM -- "-$1" 2>/dev/null || return 0
  while [ "$i" -lt 15 ] && kill -0 -- "-$1" 2>/dev/null; do sleep 0.2; i=$((i + 1)); done
  kill -KILL -- "-$1" 2>/dev/null || true
}

mkdir -p .run logs

# --- 3. Läuft sie schon? --------------------------------------------------------------------
FEHLEN=""
for d in $DIENSTE; do
  if laeuft "$d"; then :; else rm -f ".run/$d.pid"; FEHLEN="$FEHLEN $d"; fi
done

if [ -z "$FEHLEN" ]; then
  echo "$APP läuft schon: $ADRESSE"
  echo "Beenden mit ./stop.sh"
  if [ "$OPEN" = 1 ]; then open "$ADRESSE"; fi
  exit 0
fi

# --- 4. Port von einem fremden Programm belegt? -------------------------------------------
PORT_FEHLER=""
for d in $FEHLEN; do
  fremd="$(belegt_von "$(port_von "$d")")"
  [ -z "$fremd" ] || PORT_FEHLER="$PORT_FEHLER  Port $(port_von "$d") ($(bezeichnung "$d")) ist belegt von: $fremd"$'\n'
done
if [ -n "$PORT_FEHLER" ]; then
  echo "Fehler: Ein fremdes Programm belegt einen benötigten Port. Es wird nicht beendet." >&2
  printf '%s' "$PORT_FEHLER" >&2
  echo "Ist es ein Rest dieser App, erst ./stop.sh. Sonst das Programm selbst beenden oder in der .env und im Register andere Ports eintragen." >&2
  exit 2
fi

# --- 5. Im Hintergrund starten, jeder Dienst in einer eigenen Prozessgruppe ----------------
# set -m gibt jedem Dienst eine eigene Prozessgruppe außerhalb des Terminalfensters, Eingabe kommt aus
# /dev/null: Schließt das Fenster, läuft die App weiter. trap '' HUP wirkt zusätzlich wie nohup.
set -m
GESTARTET=""
for d in $FEHLEN; do
  ( trap '' HUP; "${d}_starten" ) > "logs/$d.log" 2>&1 < /dev/null &
  pid=$!
  disown "$pid"
  printf '%s\n%s\n' "$pid" "$(startzeit "$pid")" > ".run/$d.pid"
  GESTARTET="$GESTARTET $d"
done
set +m

abbrechen() { # abbrechen MELDUNG: Logs zeigen, eben Gestartetes beenden, Exit 3
  local d
  echo "Fehler: $1" >&2
  for d in $GESTARTET; do
    echo "--- letzte Zeilen aus logs/$d.log ---" >&2
    tail -n 20 "logs/$d.log" >&2 || true
  done
  for d in $GESTARTET; do
    gruppe_beenden "$(sed -n 1p ".run/$d.pid")"
    rm -f ".run/$d.pid"
  done
  exit 3
}

# --- 6. Warten, bis alle antworten (höchstens 30 Sekunden) ---------------------------------
FRIST=$((SECONDS + 30))
while :; do
  offen=""
  for d in $DIENSTE; do
    curl -fsS --max-time 2 -o /dev/null "$(pruef_url "$d")" 2>/dev/null || offen="$offen $d"
  done
  [ -z "$offen" ] && break

  for d in $GESTARTET; do
    kill -0 "$(sed -n 1p ".run/$d.pid")" 2>/dev/null || abbrechen "$(bezeichnung "$d") wurde unerwartet beendet."
  done
  if [ "$SECONDS" -ge "$FRIST" ]; then
    abbrechen "Die App antwortet nach 30 Sekunden nicht (keine Antwort von:$offen)."
  fi
  sleep 0.5
done

echo "$APP läuft: $ADRESSE"
[ "$OBERFLAECHE" = 0 ] || echo "  Backend: http://127.0.0.1:$PORT"
echo "Beenden mit ./stop.sh, Ausgaben in logs/."
if [ "$OPEN" = 1 ]; then open "$ADRESSE"; fi
exit 0
