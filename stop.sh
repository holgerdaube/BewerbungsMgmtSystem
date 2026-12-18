#!/usr/bin/env bash
# stop.sh — beendet, was start.sh gestartet hat. Vorlage aus dem Daube.Tech AI Kit (vorlagen/app-web/,
# Kit 1.14.4), Regeln in ai-kit/bauen/10-stack.md. Bleibt in jedem Projekt unverändert.
#
# Nur Prozessgruppen aus .run/*.pid werden beendet, nie „alles auf dem Port“: erst TERM, nach
# 10 Sekunden KILL. Exit: 0 gestoppt oder lief nicht · 1 Fehler, auch: KI-Läufe aktiv (ohne --force)
#
# BMS: eine Abweichung von der Vorlage, der Schutz laufender KI-Läufe (Block unten). Nur für das App-Portal auf dem Mac,
# Kunden beenden mit stop.command bzw. stop_windows.bat (tasks/spec_portal_start_stopp.md).
set -euo pipefail
cd "$(dirname "$0")"

APP="$(basename "$PWD")"
# Startzeit immer in der Sprache C, wie in start.sh: ps folgt sonst LANG, und das App-Portal startet mit
# LANG=de_DE.UTF-8, ein Terminal oder Claude oft ohne. Der zweite Vergleich in startzeit_passt gilt
# PID-Dateien, die vor Kit 1.14.4 geschrieben wurden.
startzeit() { LC_ALL=C ps -o lstart= -p "$1" 2>/dev/null || true; }
startzeit_passt() { # startzeit_passt PID ZEILE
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

# .run/<dienst>.pid: Zeile 1 Prozessnummer (= Prozessgruppe), Zeile 2 Startzeit. Eine Gruppe zählt nur,
# wenn sie lebt und ihr Anführer noch derselbe ist, oder wenn er beendet ist, nur Kindprozesse übrig sind
# und die PID-Datei seit dem letzten Neustart besteht.
GRUPPEN=""
for datei in .run/*.pid; do
  [ -f "$datei" ] || continue
  pid="$(sed -n 1p "$datei" | tr -d '[:space:]')"
  start="$(sed -n 2p "$datei")"
  case "$pid" in ''|*[!0-9]*|0|1) rm -f "$datei"; continue ;; esac   # kill -- -1 träfe alle Prozesse
  jetzt="$(startzeit "$pid")"
  if kill -0 -- "-$pid" 2>/dev/null &&
     { if [ -n "$jetzt" ]; then startzeit_passt "$pid" "$start"; else seit_neustart "$datei"; fi; }; then
    GRUPPEN="$GRUPPEN $pid"
  else
    rm -f "$datei"   # veraltet, etwa nach einem Absturz
  fi
done

if [ -z "$GRUPPEN" ]; then
  echo "$APP läuft nicht. Nichts zu beenden."
  exit 0
fi

# ===== Abweichung von der Vorlage: laufende KI-Läufe schützen (wie stop.command) =============
# Ein Beirats-Lauf läuft im Server selbst und wäre nach dem Beenden verloren, wartende Schritte einer Kette kämen nie
# mehr an die Reihe. Laufen oder warten Läufe, endet stop.sh ohne --force mit Exit 1; das App-Portal zeigt die Meldung.
# Antwortet die API nicht, gilt „unbekannt“, und es wird beendet (wie stop.command). Port aus der .env.
FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1
if [ "$FORCE" -eq 0 ]; then
  port="$(sed -n 's/^PORT=//p' .env 2>/dev/null | tail -n 1 | tr -d '"'"'"' \r')"
  antwort=""
  if [ -n "$port" ]; then
    for zustand in running queued; do
      teil="$(curl -s --noproxy '*' --max-time 3 "http://127.0.0.1:$port/api/tasks?status=$zustand&limit=50" 2>/dev/null || true)"
      antwort="$antwort$teil"
    done
  fi
  # grep findet bei leerer Liste nichts; mit pipefail bräche das Skript sonst still ab, deshalb || true
  anzahl="$( { printf '%s' "$antwort" | grep -o '"kind"' || true; } | wc -l | tr -d ' ')"
  if [ -n "$antwort" ] && [ "$anzahl" != "0" ]; then
    arten="$( { printf '%s' "$antwort" | grep -o '"kind": *"[^"]*"' || true; } | cut -d'"' -f4 | sort | uniq -c | awk '{ printf "%s%s × %s", (NR > 1 ? ", " : ""), $1, $2 }')"
    echo "Fehler: Es laufen oder warten $anzahl KI-Läufe ($arten). Beenden bricht sie ab, eine laufende Beirats-Debatte wäre verloren." >&2
    echo "Warte, bis sie fertig sind, oder beende trotzdem: ./stop.sh --force" >&2
    exit 1
  fi
fi
# ===== Ende der Abweichung ======================================================================

for pgid in $GRUPPEN; do kill -TERM -- "-$pgid" 2>/dev/null || true; done

lebende() { # die Gruppen aus $GRUPPEN, in denen noch ein Prozess lebt
  local pgid aus=""
  for pgid in $GRUPPEN; do
    if kill -0 -- "-$pgid" 2>/dev/null; then aus="$aus $pgid"; fi
  done
  printf '%s' "$aus"
}

i=0
while [ "$i" -lt 50 ] && [ -n "$(lebende)" ]; do sleep 0.2; i=$((i + 1)); done

rest="$(lebende)"
if [ -n "$rest" ]; then
  echo "Einige Prozesse reagieren nicht auf TERM, beende sie hart."
  for pgid in $rest; do kill -KILL -- "-$pgid" 2>/dev/null || true; done
  sleep 1
  rest="$(lebende)"
  if [ -n "$rest" ]; then
    echo "Fehler: Prozessgruppe(n)$rest lassen sich nicht beenden." >&2
    exit 1
  fi
fi

rm -f .run/*.pid
echo "$APP beendet."
exit 0
