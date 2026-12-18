#!/usr/bin/env python3
"""Jahresumsatz einer Firma: umrechnen, speichern und gegen die Mindestgrenze entscheiden.

Deterministisch, ohne Sprachmodell: Das Modell recherchiert die Rohangaben (Betrag, Einheit, Währung,
Zeitraum samt Quelle), dieses Modul rechnet sie in Mio. € um (EZB-Referenzkurse), speichert sie einmal je
Firma und wendet die Größen-Regel an (Spec `tasks/spec_umsatz_firmengroesse.md`, Entscheidungen E1 bis E4).

Größen-Regel (E1): Eine Grenze reicht. Eine Firma bleibt drin, wenn eine belegte Zahl ihre Grenze erfüllt.
Raus nur, wenn JEDE gesetzte Grenze mit einer belegten Zahl verfehlt wird. Alles andere ist „unklar“
(durchlassen, mit Vermerk). Bei `min_umsatz_mio_eur = 0` zählt nur der Mitarbeiter-Beleg, wie bisher.

Kommandozeile (aus `backend/`):
    python -m pipeline.umsatz erfassen --company-id <id> --json <datei.json>
    python -m pipeline.umsatz nachschlagen --firma "<Name>"
    python -m pipeline.umsatz entscheiden --firma "<Name>" --mitarbeiter "<Beleg, z. B. 51-200>"

`erfassen` liest `{"angaben": [{"betrag", "einheit", "waehrung", "zeitraum"}, ...], "quelle": "<url>",
"hinweis": "Konzern"?}`, normalisiert, speichert und gibt das Ergebnis als JSON aus.
"""
import csv
import io
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

EZB_BASIS = "https://data-api.ecb.europa.eu/service/data/EXR/"
EZB_TIMEOUT = 20          # Sekunden
USER_AGENT = "BewerbungMgmtSystem-Umsatz/1.0 (lokale Bewerbungs-App; EZB-Referenzkurse)"

_FAKTOR = {"tsd": 1e3, "mio": 1e6, "mrd": 1e9, "absolut": 1.0}
_EINHEIT_TEXT = {"tsd": " Tsd.", "mio": " Mio.", "mrd": " Mrd.", "absolut": ""}
_MAX_ALTER_JAHRE = 3      # ältere Werte gelten als „unklar“

_FELDER = ("umsatz_mio_eur", "umsatz_zeitraum", "umsatz_art", "umsatz_original", "umsatz_kurs",
           "umsatz_quelle", "umsatz_hinweis", "umsatz_geprueft_am")


# ── Pfade / Netz ────────────────────────────────────────────────────────────────────────────────
def _cache_pfad() -> Path:
    from app.db import DATA_DIR      # respektiert BMS_DATA_DIR
    return DATA_DIR / "cache" / "ezb_kurse.json"


def _http_get(url: str) -> str:
    """Ein GET-Abruf; in Tests ersetzt. Wirft `urllib.error.HTTPError` bei 4xx/5xx."""
    anfrage = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/csv"})
    with urllib.request.urlopen(anfrage, timeout=EZB_TIMEOUT) as antwort:      # noqa: S310 (feste https-Basis)
        return antwort.read().decode("utf-8")


def _kurs_aus_csv(text: str) -> float | None:
    """Erster `OBS_VALUE` der EZB-CSV-Antwort, `None` wenn keine Beobachtung enthalten ist."""
    for zeile in csv.DictReader(io.StringIO(text)):
        wert = (zeile.get("OBS_VALUE") or "").strip()
        if wert:
            try:
                kurs = float(wert)
            except ValueError:
                continue
            if kurs > 0:
                return kurs
    return None


def _ezb_abfrage(waehrung: str, frequenz: str, zeitraum: str | None) -> float | None:
    schluessel = f"{frequenz}.{waehrung}.EUR.SP00.A"
    if zeitraum:
        abfrage = {"format": "csvdata", "startPeriod": zeitraum, "endPeriod": zeitraum}
    else:
        abfrage = {"format": "csvdata", "lastNObservations": "1"}
    url = EZB_BASIS + schluessel + "?" + urllib.parse.urlencode(abfrage)
    try:
        text = _http_get(url)
    except urllib.error.HTTPError as e:
        if e.code in (404, 400):          # Zeitraum (noch) nicht veröffentlicht oder Reihe unbekannt
            return None
        raise
    return _kurs_aus_csv(text)


def _zeitraum_ezb(zeitraum: str) -> tuple[str, str]:
    """`2025` → ("A", "2025"); `Q3/2025` → ("Q", "2025-Q3")."""
    z = zeitraum.strip()
    if re.fullmatch(r"\d{4}", z):
        return "A", z
    m = re.fullmatch(r"Q([1-4])/(\d{4})", z)
    if m:
        return "Q", f"{m.group(2)}-Q{m.group(1)}"
    raise ValueError(f"Zeitraum nicht lesbar: {zeitraum!r} (erwartet 2025 oder Q3/2025)")


def ezb_kurs(waehrung: str, zeitraum: str) -> float:
    """EZB-Referenzkurs in Währungseinheiten je 1 EUR (`EUR = Betrag / Kurs`).

    Zeitraum `2025` (Jahresdurchschnitt) oder `Q3/2025` (Quartalsdurchschnitt). Ist der Zeitraum noch nicht
    veröffentlicht, gilt der letzte Tageskurs. Treffer landen in `<DATA_DIR>/cache/ezb_kurse.json`
    (Schlüssel `USD|2025`). Netzfehler → `RuntimeError`."""
    w = (waehrung or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", w):
        raise ValueError(f"Währung nicht lesbar: {waehrung!r}")
    if w == "EUR":
        return 1.0
    frequenz, ezb_zeitraum = _zeitraum_ezb(zeitraum)
    schluessel = f"{w}|{zeitraum.strip()}"

    pfad = _cache_pfad()
    cache: dict = {}
    try:
        cache = json.loads(pfad.read_text(encoding="utf-8"))
        if not isinstance(cache, dict):
            cache = {}
    except (OSError, ValueError):
        cache = {}
    if isinstance(cache.get(schluessel), (int, float)) and cache[schluessel] > 0:
        return float(cache[schluessel])

    rueckfall = False
    try:
        kurs = _ezb_abfrage(w, frequenz, ezb_zeitraum)
        if kurs is None:
            kurs = _ezb_abfrage(w, "D", None)       # Rückfall: letzter Tageskurs
            rueckfall = True
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise RuntimeError(f"EZB-Kurs für {w} ({zeitraum}) nicht abrufbar: {e}") from e
    if kurs is None:
        raise RuntimeError(f"EZB-Kurs für {w} ({zeitraum}) nicht gefunden (Währung unbekannt?)")
    if rueckfall:
        # Den Tageskurs NICHT unter dem Zeitraum ablegen: Sonst bliebe er dort auch dann noch stehen,
        # wenn die EZB den Jahres- bzw. Quartalsdurchschnitt veröffentlicht hat.
        return kurs

    cache[schluessel] = kurs
    try:
        pfad.parent.mkdir(parents=True, exist_ok=True)
        pfad.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")
    except OSError:
        pass       # der Cache ist nur eine Abkürzung
    return kurs


# ── Normalisieren ───────────────────────────────────────────────────────────────────────────────
def _zeitraum_lesen(zeitraum: str) -> tuple[int, int | None]:
    """→ (Jahr, Quartal oder None)."""
    z = str(zeitraum).strip()
    if re.fullmatch(r"\d{4}", z):
        return int(z), None
    m = re.fullmatch(r"Q([1-4])/(\d{4})", z)
    if m:
        return int(m.group(2)), int(m.group(1))
    raise ValueError(f"Zeitraum nicht lesbar: {zeitraum!r} (erwartet 2025 oder Q3/2025)")


def _quartal_nr(jahr: int, q: int) -> int:
    return jahr * 4 + (q - 1)


def _quartal_text(nr: int) -> str:
    return f"Q{nr % 4 + 1}/{nr // 4}"


def _zahl_de(x: float) -> str:
    text = f"{x:.10g}"
    return text.replace(".", ",")


def _original(a: dict) -> str:
    return f"{_zahl_de(a['betrag'])}{_EINHEIT_TEXT[a['einheit']]} {a['waehrung']}"


def _pruefe(angabe: dict, heute: date) -> dict:
    try:
        betrag = float(angabe["betrag"])
        einheit = str(angabe.get("einheit", "")).strip().lower()
        waehrung = str(angabe["waehrung"]).strip().upper()
        zeitraum = str(angabe["zeitraum"]).strip()
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError(f"Angabe unvollständig oder unlesbar: {angabe!r}") from e
    if betrag != betrag or betrag < 0:
        raise ValueError(f"Betrag ungültig: {angabe!r}")
    if einheit not in _FAKTOR:
        raise ValueError(f"Einheit ungültig (Tsd|Mio|Mrd|absolut): {angabe!r}")
    if not re.fullmatch(r"[A-Z]{3}", waehrung):
        raise ValueError(f"Währung ungültig: {angabe!r}")
    jahr, q = _zeitraum_lesen(zeitraum)
    if jahr > heute.year:
        raise ValueError(f"Zeitraum liegt in der Zukunft: {angabe!r}")
    return {"betrag": betrag, "einheit": einheit, "waehrung": waehrung, "zeitraum": zeitraum,
            "jahr": jahr, "quartal": q}


def _in_mio_eur(a: dict) -> tuple[float, float | None]:
    """→ (Mio. €, EZB-Kurs oder None bei EUR)."""
    mio = a["betrag"] * _FAKTOR[a["einheit"]] / 1e6
    if a["waehrung"] == "EUR":
        return mio, None
    kurs = ezb_kurs(a["waehrung"], a["zeitraum"])
    return mio / kurs, kurs


def normalisieren(angaben: list[dict], heute: date) -> dict:
    """Rohangaben → Umsatzfelder (ohne Quelle und Prüfdatum).

    Jede Angabe: `betrag` (float), `einheit` (`Tsd`|`Mio`|`Mrd`|`absolut`), `waehrung` (ISO), `zeitraum`
    (`2025` oder `Q3/2025`). Vorrang: jüngster Jahreswert (`jahr`), sonst die Summe der vier jüngsten
    aufeinanderfolgenden Quartale (`ttm`), sonst das jüngste Quartal ×4 (`hochgerechnet`). Jedes Quartal
    wird mit seinem eigenen Quartalskurs umgerechnet. Unbrauchbare Angaben → `ValueError`."""
    geprueft = [_pruefe(a, heute) for a in (angaben or [])]
    if not geprueft:
        raise ValueError("Keine Umsatzangaben übergeben")

    jahre = sorted((a for a in geprueft if a["quartal"] is None), key=lambda a: a["jahr"], reverse=True)
    if jahre:
        a = jahre[0]
        mio, kurs = _in_mio_eur(a)
        return {"umsatz_mio_eur": round(mio, 1), "umsatz_zeitraum": a["zeitraum"], "umsatz_art": "jahr",
                "umsatz_original": _original(a), "umsatz_kurs": None if kurs is None else round(kurs, 6)}

    # je Quartal höchstens eine Angabe (die zuletzt genannte gewinnt)
    quartale = {_quartal_nr(a["jahr"], a["quartal"]): a for a in geprueft}
    for ende in sorted(quartale, reverse=True):
        fenster = [ende - i for i in range(3, -1, -1)]
        if all(n in quartale for n in fenster):
            summe, kurse, teile = 0.0, [], []
            for n in fenster:
                mio, kurs = _in_mio_eur(quartale[n])
                summe += mio
                if kurs is not None:
                    kurse.append(kurs)
                teile.append(f"{quartale[n]['zeitraum']}: {_original(quartale[n])}")
            return {"umsatz_mio_eur": round(summe, 1),
                    "umsatz_zeitraum": f"{_quartal_text(fenster[0])}–{_quartal_text(fenster[-1])}",
                    "umsatz_art": "ttm", "umsatz_original": " + ".join(teile),
                    "umsatz_kurs": round(sum(kurse) / len(kurse), 6) if kurse else None}

    jüngstes = quartale[max(quartale)]
    mio, kurs = _in_mio_eur(jüngstes)
    return {"umsatz_mio_eur": round(mio * 4, 1), "umsatz_zeitraum": jüngstes["zeitraum"],
            "umsatz_art": "hochgerechnet", "umsatz_original": f"{_original(jüngstes)} (×4)",
            "umsatz_kurs": None if kurs is None else round(kurs, 6)}


# ── Entscheiden ─────────────────────────────────────────────────────────────────────────────────
_ZAHL = r"\d{1,3}(?:\.\d{3})+|\d+"


def _zahl(text: str) -> int:
    return int(text.replace(".", ""))


def mitarbeiter_spanne(beleg) -> tuple[int, int | None] | None:
    """Mitarbeiter-Beleg → (untere, obere Grenze oder None = offen). `None`, wenn nichts Lesbares da ist.

    Akzeptiert Texte wie „51-200“, „51–200“, „1.000+“, „10.001+“, „ca. 80“, „ca. 80 Mitarbeiter“, eine
    Zahl oder ein Dict mit `beleg` / `anzahl` / `von` und `bis`."""
    if beleg is None:
        return None
    if isinstance(beleg, bool):
        return None
    if isinstance(beleg, dict):
        if beleg.get("von") is not None:
            von = int(beleg["von"])
            bis = beleg.get("bis")
            return von, None if bis is None else int(bis)
        for schluessel in ("anzahl", "beleg"):
            if beleg.get(schluessel) not in (None, ""):
                return mitarbeiter_spanne(beleg[schluessel])
        return None
    if isinstance(beleg, (int, float)):
        n = int(beleg)
        return n, n
    text = str(beleg).strip()
    if not text:
        return None
    m = re.search(rf"({_ZAHL})\s*[-–—]\s*({_ZAHL})", text)
    if m:
        a, b = _zahl(m.group(1)), _zahl(m.group(2))
        return (a, b) if a <= b else (b, a)
    m = re.search(rf"({_ZAHL})\s*\+", text)
    if m:
        return _zahl(m.group(1)), None
    m = re.search(_ZAHL, text)
    if m:
        n = _zahl(m.group(0))
        return n, n
    return None


def _mitarbeiter_teil(beleg, grenze: int) -> tuple[str, str]:
    spanne = mitarbeiter_spanne(beleg)
    if spanne is None:
        return "unbekannt", "Mitarbeiter: kein Beleg"
    lo, hi = spanne
    text = f"{lo}+" if hi is None else (str(lo) if lo == hi else f"{lo}–{hi}")
    if lo >= grenze:
        return "erfuellt", f"Mitarbeiter {text} (Grenze {grenze})"
    if hi is not None and hi < grenze:
        return "verfehlt", f"Mitarbeiter {text} (Grenze {grenze})"
    return "unbekannt", f"Mitarbeiter {text} (Grenze {grenze}) nicht eindeutig"


def _ende_jahr(zeitraum: str) -> int | None:
    """Jahr des Zeitraum-Endes (`2025`, `Q3/2025`, `Q2/2025–Q1/2026` → 2026)."""
    jahre = re.findall(r"(\d{4})", zeitraum or "")
    return int(jahre[-1]) if jahre else None


def _umsatz_text(umsatz: dict) -> str:
    mio = _zahl_de(round(float(umsatz["umsatz_mio_eur"]), 1))
    art = umsatz.get("umsatz_art")
    vorsatz = "≈ " if art == "hochgerechnet" else ""
    return f"{vorsatz}{mio} Mio. € ({umsatz.get('umsatz_zeitraum') or 'Zeitraum unbekannt'})"


def _umsatz_teil(umsatz: dict | None, grenze: float, heute: date) -> tuple[str, str]:
    if not umsatz or umsatz.get("umsatz_mio_eur") is None:
        return "unbekannt", "Umsatz: kein Beleg"
    jahr = _ende_jahr(umsatz.get("umsatz_zeitraum") or "")
    text = _umsatz_text(umsatz)
    if jahr is None or heute.year - jahr > _MAX_ALTER_JAHRE:
        return "unbekannt", f"Umsatz {text} zu alt"
    mio = float(umsatz["umsatz_mio_eur"])
    if mio >= grenze:
        return "erfuellt", f"Umsatz {text} (Grenze {_zahl_de(grenze)} Mio. €)"
    if umsatz.get("umsatz_art") == "hochgerechnet":
        return "unbekannt", f"Umsatz {text} hochgerechnet unter der Grenze {_zahl_de(grenze)} Mio. €"
    return "verfehlt", f"Umsatz {text} (Grenze {_zahl_de(grenze)} Mio. €)"


def entscheiden(mitarbeiter, umsatz: dict | None, min_mitarbeiter: int, min_umsatz: float,
                heute: date) -> dict:
    """Größen-Regel E1/E4 → `{"ergebnis": "drin"|"raus"|"unklar", "grund": str}`.

    Je aktiver Grenze (Mitarbeiter immer, Umsatz nur bei `min_umsatz > 0`) ein Teilergebnis `erfuellt`,
    `verfehlt` oder `unbekannt`. Mindestens ein `erfuellt` → drin; alle `verfehlt` → raus (`ZU_KLEIN`);
    sonst unklar. `unbekannt`: fehlende Zahl, Bracket über der Grenze, Umsatz älter als drei Jahre,
    hochgerechneter Umsatz unter der Grenze."""
    teile = [_mitarbeiter_teil(mitarbeiter, int(min_mitarbeiter or 0))]
    if (min_umsatz or 0) > 0:
        teile.append(_umsatz_teil(umsatz, float(min_umsatz), heute))
    belege = "; ".join(t[1] for t in teile)
    stati = [t[0] for t in teile]
    if "erfuellt" in stati:
        return {"ergebnis": "drin", "grund": belege}
    if all(s == "verfehlt" for s in stati):
        return {"ergebnis": "raus", "grund": f"ZU_KLEIN: {belege}"}
    return {"ergebnis": "unklar", "grund": f"Firmengröße unklar ({belege})"}


# ── Datenbank ───────────────────────────────────────────────────────────────────────────────────
def speichern(company_id: int, daten: dict, quelle: str) -> None:
    """Schreibt die Umsatzfelder an die Firma. `daten` = Ergebnis von `normalisieren()`, optional mit
    `umsatz_hinweis` (oder `hinweis`)."""
    from sqlmodel import Session
    from app.db import engine
    from app.models import Company

    with Session(engine) as s:
        firma = s.get(Company, company_id)
        if firma is None:
            raise ValueError(f"Firma {company_id} nicht gefunden")
        firma.umsatz_mio_eur = daten["umsatz_mio_eur"]
        firma.umsatz_zeitraum = daten.get("umsatz_zeitraum")
        firma.umsatz_art = daten.get("umsatz_art")
        firma.umsatz_original = daten.get("umsatz_original")
        firma.umsatz_kurs = daten.get("umsatz_kurs")
        firma.umsatz_quelle = quelle
        firma.umsatz_hinweis = daten.get("umsatz_hinweis") or daten.get("hinweis") or None
        firma.umsatz_geprueft_am = date.today().isoformat()
        firma.updated_at = datetime.utcnow()
        s.add(firma)
        s.commit()


def nachschlagen(firma: str) -> dict | None:
    """Gespeicherter Umsatz der Firma (Namensvergleich ohne Groß-/Kleinschreibung und Randleerzeichen wie in
    `ingest._get_or_create_company`). `None`, wenn es die Firma nicht gibt oder kein Umsatz gespeichert ist."""
    from sqlmodel import Session, select
    from app.db import engine
    from app.models import Company

    schluessel = (firma or "").strip().lower()
    if not schluessel:
        return None
    with Session(engine) as s:
        treffer = next((c for c in s.exec(select(Company)).all() if c.name.strip().lower() == schluessel), None)
        if treffer is None or treffer.umsatz_mio_eur is None:
            return None
        return {"company_id": treffer.id, **{f: getattr(treffer, f) for f in _FELDER}}


def _einstellungen() -> tuple[int, float]:
    from sqlmodel import Session
    from app.db import engine
    from app.models import SuchEinstellung

    with Session(engine) as s:
        e = s.get(SuchEinstellung, 1)
        if e is None:
            return 100, 0.0
        return int(e.min_mitarbeiter), float(e.min_umsatz_mio_eur or 0)


# ── Kommandozeile ───────────────────────────────────────────────────────────────────────────────
def _ausgabe(daten) -> None:
    print(json.dumps(daten, ensure_ascii=False, default=str))


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="pipeline.umsatz", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="befehl", required=True)
    p_erf = sub.add_parser("erfassen", help="Angaben normalisieren und an der Firma speichern")
    p_erf.add_argument("--company-id", type=int, required=True)
    p_erf.add_argument("--json", required=True, dest="json_datei")
    p_nach = sub.add_parser("nachschlagen", help="gespeicherten Umsatz einer Firma ausgeben")
    p_nach.add_argument("--firma", required=True)
    p_ent = sub.add_parser("entscheiden", help="Größen-Regel auf eine Firma anwenden")
    p_ent.add_argument("--firma", required=True)
    p_ent.add_argument("--mitarbeiter", default="")
    p_ent.add_argument("--umsatz-json", default=None, dest="umsatz_json",
                       help="Umsatzangabe aus der Anzeige (Format wie bei `erfassen`, ohne Quelle nötig); "
                            "hat Vorrang vor dem gespeicherten Wert, wird nicht gespeichert")
    a = ap.parse_args(argv)

    from app.db import init_db
    init_db()
    try:
        if a.befehl == "erfassen":
            with open(a.json_datei, encoding="utf-8") as fh:
                eingabe = json.load(fh)
            quelle = (eingabe.get("quelle") or "").strip()
            if not quelle:
                raise ValueError("Ohne Quelle (URL) wird nichts gespeichert")
            daten = normalisieren(eingabe.get("angaben") or [], date.today())
            if eingabe.get("hinweis"):
                daten["umsatz_hinweis"] = str(eingabe["hinweis"])
            speichern(a.company_id, daten, quelle)
            _ausgabe({**daten, "umsatz_quelle": quelle, "umsatz_hinweis": daten.get("umsatz_hinweis"),
                      "umsatz_geprueft_am": date.today().isoformat(), "company_id": a.company_id})
        elif a.befehl == "nachschlagen":
            _ausgabe(nachschlagen(a.firma))
        else:
            min_ma, min_um = _einstellungen()
            if a.umsatz_json:
                with open(a.umsatz_json, encoding="utf-8") as fh:
                    umsatz_daten = normalisieren(json.load(fh).get("angaben") or [], date.today())
            else:
                umsatz_daten = nachschlagen(a.firma)
            _ausgabe(entscheiden(a.mitarbeiter or None, umsatz_daten, min_ma, min_um, date.today()))
    except (ValueError, RuntimeError, OSError) as e:
        _ausgabe({"fehler": str(e)})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
