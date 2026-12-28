"""Basis-CV aus dem Profil (P2-98): Vorprüfung, Quelle für die KI, Annahme und Aufbau des Entwurfs.

Ablauf: Die Oberfläche startet den Lauf `cv-aus-profil` (Sprache und Fotowunsch landen in `stand.json`). Der Skill
holt die Quelle (`quelle`), schreibt Texte und schickt sie als Entwurf zurück (`entwurf_annehmen`). Das Backend setzt
daraus den vollständigen Lebenslauf zusammen und baut Word und PDF als Vorschau unter `data/cv_basis/vorschau/`.
Der Nutzer übernimmt sie erst dort (`main.cv_aus_profil_uebernehmen`); ein vorhandener Basis-CV bleibt bis dahin.

Feste Regel: Fakten (Firma, Ort, Zeitraum, Titel, Institution, Abschluss, Zertifikat, Kontakt) kommen aus der
Datenbank und aus `config/profil.md`, nie aus dem Entwurf. Die KI liefert nur Texte und verweist über IDs auf
die Einträge; ein Entwurf kann Firma oder Datum gar nicht setzen. Name, Kontakt und Foto gehen nie an die KI.
"""
from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path
from typing import Optional

from sqlmodel import Session, select

from app.models import CareerEntry, Profile, ProfileSkill
from app.sprache import tx
from pipeline import bewerbungssprache, belege, cv_export, profil_foto, user_profile

VORSCHAU_REL = "data/cv_basis/vorschau"
# Den Entwurf schreibt der Skill hierhin. Ein Rest aus einem früheren Lauf (andere Sprache) wird beim Start gelöscht.
ENTWURF_REL = "data/tmp/cv_aus_profil_entwurf.json"
MAX_PROFIL = 900
MAX_BULLET = 300
MAX_BULLETS = 8
MAX_KATEGORIEN = 8
_MAX_ZEILE = 300

_SPRACHNAMEN = {"de": "Deutsch", "en": "Englisch", "fr": "Französisch", "it": "Italienisch",
                "es": "Spanisch", "pt": "Portugiesisch (europäische Form)"}
_SPRACH_BEREICHE = {"sprachen", "sprache", "languages", "language", "langues", "lingue", "idiomas", "línguas"}
_HEUTE = {"heute", "aktuell", "jetzt", "present", "current", "now", "today", "ongoing", "aujourd'hui",
          "oggi", "actualidad", "presente", "actualmente", "atualmente", "à ce jour", "ad oggi"}
_ARTEN_CV = ("Beruf", "Ausbildung", "Zertifizierung")
_STEUER = re.compile(r"[\x00-\x08\x0b-\x1f\x7f​-‏  ]")
_ZAHL = re.compile(r"\d+(?:[.,']\d+)*")
_GER = re.compile(r"\b([ABC][12])\b")


class EingabeFehler(ValueError):
    """Meldung für den KI-Lauf (HTTP 422); der Skill korrigiert den Entwurf danach."""


def sprachen() -> tuple:
    """Die sechs Bewerbungssprachen als Kleinbuchstaben-Codes."""
    return tuple(c.lower() for c in bewerbungssprache.CODES)


# ── Ablage der Vorschau ──────────────────────────────────────────────────────────────────────────
def vorschau_ordner() -> Path:
    return profil_foto.wurzel() / VORSCHAU_REL


def _stand_pfad() -> Path:
    return vorschau_ordner() / "stand.json"


def stand() -> Optional[dict]:
    pfad = _stand_pfad()
    if not pfad.is_file():
        return None
    try:
        return json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _stand_schreiben(daten: dict) -> None:
    ordner = vorschau_ordner()
    ordner.mkdir(parents=True, exist_ok=True)
    atomar_schreiben(_stand_pfad(), json.dumps(daten, ensure_ascii=False).encode("utf-8"))


def verwerfen() -> None:
    """Räumt die Vorschau samt `stand.json` weg. Es ist abgeleitete Ablage, kein Bestand: kein Papierkorb."""
    ordner = vorschau_ordner()
    if ordner.is_dir():
        for datei in ordner.iterdir():
            if datei.is_file():
                datei.unlink()


def starten(sprache: str, foto: bool) -> dict:
    """Beginn eines Laufs: alte Vorschau weg, Sprache und Fotowunsch festhalten. `foto` gilt nur mit Foto."""
    verwerfen()
    alter_entwurf = profil_foto.wurzel() / ENTWURF_REL
    if alter_entwurf.is_file():
        alter_entwurf.unlink()
    daten = {"sprache": sprache, "foto": bool(foto) and profil_foto.pfad() is not None,
             "gestartet": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"}
    _stand_schreiben(daten)
    return daten


def fertig(daten: Optional[dict]) -> bool:
    """Gibt es eine fertige Vorschau (Stand mit Erstelldatum und Word-Datei)?"""
    return bool(daten and daten.get("erstellt_am") and daten.get("sprache")
                and (vorschau_ordner() / f"base_{daten['sprache']}.docx").is_file())


def atomar_schreiben(ziel: Path, inhalt: bytes) -> None:
    """Datei neben dem Ziel vollständig schreiben, dann tauschen: Das Projekt liegt in iCloud, ein halb
    geschriebener Stand soll nie unter dem Namen stehen, den die Aufrufer lesen."""
    neu = ziel.with_name(f"{ziel.name}.neu")
    try:
        neu.write_bytes(inhalt)
        os.replace(neu, ziel)
    finally:
        neu.unlink(missing_ok=True)


def vorschau_bytes(sprache: str) -> tuple:
    """(Word, PDF oder None) der Vorschau."""
    docx = vorschau_ordner() / f"base_{sprache}.docx"
    pdf = vorschau_ordner() / f"base_{sprache}.pdf"
    return docx.read_bytes(), (pdf.read_bytes() if pdf.is_file() else None)


# ── Profildaten ──────────────────────────────────────────────────────────────────────────────────
def _text(wert) -> str:
    return (wert or "").strip()


def _beruf_gueltig(e: CareerEntry) -> bool:
    """Ein Berufseintrag kommt nur in den CV, wenn Firma und Rolle da sind. Ohne Beginn kommt er ans Ende."""
    return bool(_text(e.firma) and _text(e.rolle))


def _eintraege(session: Session) -> list:
    return list(session.exec(select(CareerEntry).order_by(CareerEntry.sort_order, CareerEntry.id)).all())


def _skills(session: Session) -> list:
    return list(session.exec(select(ProfileSkill).order_by(ProfileSkill.sort_order, ProfileSkill.id)).all())


def _ist_sprachbereich(skill: ProfileSkill) -> bool:
    return _text(skill.bereich).lower() in _SPRACH_BEREICHE


def _datum(text) -> Optional[str]:
    from pipeline import cv_aufbau
    return cv_aufbau.datum_normieren(_text(text)) if _text(text) else None


def _schluessel(norm: Optional[str]) -> Optional[tuple]:
    """`MM/JJJJ` oder `JJJJ` → (Jahr, Monat); Jahr allein zählt als Monat 0."""
    if not norm:
        return None
    m = re.fullmatch(r"(?:(\d{1,2})/)?(\d{4})", norm)
    return (int(m.group(2)), int(m.group(1) or 0)) if m else None


def _ist_heute(text) -> bool:
    return _text(text).lower() in _HEUTE


def vorpruefung(session: Session) -> dict:
    """Ob ein Basis-CV aus dem Profil möglich ist. Blockiert nur, was gar keinen CV ergäbe."""
    fehlt, hinweise = [], []
    if user_profile.user_name() == user_profile._fallback_name():
        fehlt.append(tx("Der Name fehlt (Karte „Identität“)."))
    berufe = [e for e in _eintraege(session) if e.art == "Beruf"]
    gueltig = [e for e in berufe if _beruf_gueltig(e) and _text(e.von)]
    if not gueltig:
        fehlt.append(tx("Es fehlt ein Berufseintrag mit Firma, Rolle und Beginn (Karte „Werdegang“)."))

    profil = session.get(Profile, 1)
    if not _text(getattr(profil, "positionierung", None)):
        hinweise.append(tx("Keine Positionierung hinterlegt: Das Profil im Lebenslauf fällt knapp aus."))
    skills = _skills(session)
    if not [s for s in skills if not _ist_sprachbereich(s)]:
        hinweise.append(tx("Keine Skills hinterlegt: Der Abschnitt Kenntnisse bleibt leer."))
    if not [s for s in skills if _ist_sprachbereich(s)]:
        hinweise.append(tx("Keine Sprachen erkennbar (Skills im Bereich „Sprachen“): Der Abschnitt Sprachen bleibt leer."))
    if not (user_profile._feld(user_profile._KONTAKT_RE) or user_profile._feld(user_profile._LINKEDIN_RE)
            or _text(getattr(profil, "linkedin_url", None))):
        hinweise.append(tx("Kein Kontakt hinterlegt: Der Kopf des Lebenslaufs hat keine Kontaktzeile."))
    ohne_firma = [e for e in berufe if not _beruf_gueltig(e)]
    if ohne_firma:
        hinweise.append(tx("{anzahl} Berufseinträge ohne Firma oder Rolle werden nicht übernommen.", anzahl=len(ohne_firma)))
    unlesbar = [e for e in berufe + [x for x in _eintraege(session) if x.art in ("Ausbildung", "Zertifizierung")]
                if (_text(e.von) and not _datum(e.von)) or (_text(e.bis) and not _ist_heute(e.bis) and not _datum(e.bis))]
    if unlesbar:
        hinweise.append(tx("{anzahl} Einträge haben Daten, die nicht im Format MM/JJJJ stehen. Sie werden unverändert "
                           "übernommen, Berufsstationen ohne lesbaren Beginn stehen am Ende.", anzahl=len(unlesbar)))
    nicht = [e for e in _eintraege(session) if e.art in ("Projekt", "Sonstiges")]
    if nicht:
        hinweise.append(tx("{anzahl} Einträge der Art „Projekt“ oder „Sonstiges“ werden nicht in den Lebenslauf übernommen.",
                           anzahl=len(nicht)))
    return {"bereit": not fehlt, "fehlt": fehlt, "hinweise": hinweise}


def quelle(session: Session, sprache: str) -> dict:
    """Was der Skill sieht. Bewusst ohne Name, Kontakt, LinkedIn-Adresse und Foto."""
    profil = session.get(Profile, 1)
    eintraege = [e for e in _eintraege(session) if e.art in _ARTEN_CV and (e.art != "Beruf" or _beruf_gueltig(e))]
    return {
        "sprache": sprache,
        "sprache_name": _SPRACHNAMEN.get(sprache, sprache),
        "heute": datetime.date.today().strftime("%Y-%m"),
        "headline": _text(getattr(profil, "headline", None)),
        "positionierung": _text(getattr(profil, "positionierung", None)),
        "skills": [{"id": s.id, "bereich": s.bereich, "name": s.name, "note": _text(s.note)} for s in _skills(session)],
        "werdegang": [{"id": e.id, "art": e.art, "firma": _text(e.firma), "rolle": _text(e.rolle), "ort": _text(e.ort),
                       "von": _text(e.von), "bis": _text(e.bis), "beschreibung": _text(e.beschreibung)}
                      for e in eintraege],
    }


# ── Entwurf prüfen ───────────────────────────────────────────────────────────────────────────────
def _sauber(wert) -> str:
    """Einzeiliger Text: Tabulatoren und Zeilenumbrüche werden zu Leerzeichen, Steuerzeichen fallen weg.
    Der Tabulator ist im Basis-CV den Stations- und Ausbildungszeilen vorbehalten."""
    if not isinstance(wert, str):
        return ""
    text = _STEUER.sub("", re.sub(r"[\t\r\n\v\f]+", " ", wert))
    return re.sub(r" {2,}", " ", text).strip()


def _ohne_schlusspunkt(text: str) -> str:
    """Bullets enden in allen Sprachen ohne Punkt. Auslassungspunkte („…“, „...“) bleiben stehen."""
    return text[:-1].rstrip() if text.endswith(".") and not text.endswith("..") else text


def _ort_ohne_doppelung(firma, ort) -> str:
    """Der Ort, außer er steht schon im Namen der Firma oder Institution („Berufsschule Musterstadt, Musterstadt“
    wäre doppelt). Verglichen wird ohne Groß- und Kleinschreibung."""
    ort_text, firma_text = _sauber(ort), _sauber(firma)
    if ort_text and ort_text.casefold() in firma_text.casefold():
        return ""
    return ort_text


def _ganzzahl(wert) -> Optional[int]:
    if isinstance(wert, bool):
        return None
    if isinstance(wert, int):
        return wert
    if isinstance(wert, str) and wert.strip().isdigit():
        return int(wert.strip())
    return None


def _zahlen(text: str) -> set:
    """Ziffernfolgen eines Textes ohne Tausender- und Dezimaltrenner: `1.200` und `1,200` werden zu `1200`."""
    return {re.sub(r"[.,']", "", z) for z in _ZAHL.findall(belege.normalisieren(text or ""))}


def _liste(wert, name: str, fehler: list) -> list:
    if wert is None:
        return []
    if not isinstance(wert, list):
        fehler.append(f"{name} muss eine Liste sein.")
        return []
    return wert


def _ids_pruefen(angegeben: list, erlaubt: set, name: str, fehler: list, vollstaendig: bool = False) -> None:
    doppelt = sorted({i for i in angegeben if angegeben.count(i) > 1})
    fremd = sorted(set(angegeben) - erlaubt)
    fehlt = sorted(erlaubt - set(angegeben)) if vollstaendig else []
    if fehlt:
        fehler.append(f"{name}: Es fehlen werdegang_id {fehlt}. Jeder Berufseintrag steht genau einmal in stationen.")
    if fremd:
        fehler.append(f"{name}: Unbekannte oder nicht passende ID {fremd}. Erlaubt sind nur die IDs aus der Quelle.")
    if doppelt:
        fehler.append(f"{name}: ID {doppelt} kommt mehrfach vor.")


def _jahr(norm: Optional[str], roh: str) -> str:
    """Jahr aus einem normierten Datum, sonst der Rohtext (ohne Tabulatoren)."""
    if norm:
        return norm[-4:]
    return _sauber(roh)


def _erfahrung_jahre(berufe: list) -> set:
    """Zahlen, die aus dem frühesten Beginn errechnet sein dürfen (Jahre Erfahrung): abgerundet und aufgerundet."""
    fruehest = min((s for s in (_schluessel(_datum(e.von)) for e in berufe) if s), default=None)
    if not fruehest:
        return set()
    heute = datetime.date.today()
    monate = (heute.year - fruehest[0]) * 12 + heute.month - (fruehest[1] or 1)
    return {str(monate // 12), str(monate // 12 + 1)}


def _beginn_text_in_quelle(eintraege: list) -> str:
    return " ".join(f"{_text(e.von)} {_text(e.bis)}" for e in eintraege)


def entwurf_annehmen(payload, session: Session) -> dict:
    """Prüft den Entwurf der KI, löst ihn mit den Datenbankwerten auf und baut die Vorschau (Word und PDF).

    Fehler im Format oder in den IDs werfen `EingabeFehler`; nichts wird geschrieben, solange der Entwurf nicht
    stimmt. Auffälligkeiten, die den CV nicht verhindern (Zahl ohne Beleg, GER-Stufe ohne Beleg, unlesbare Daten),
    stehen als Hinweise in der Vorschau."""
    from pipeline import cv_aufbau

    lauf = stand()
    if not lauf:
        raise EingabeFehler("Es läuft kein Auftrag für einen Basis-CV aus dem Profil.")
    if not isinstance(payload, dict):
        raise EingabeFehler("Der Entwurf muss ein JSON-Objekt sein.")
    sprache = _sauber(payload.get("sprache")).lower()
    if sprache != lauf["sprache"]:
        raise EingabeFehler(f"sprache muss \"{lauf['sprache']}\" sein (Sprache des gestarteten Laufs), "
                            f"angegeben ist \"{sprache}\".")

    eintraege = {e.id: e for e in _eintraege(session)}
    skills = {s.id: s for s in _skills(session)}
    berufe = {i: e for i, e in eintraege.items() if e.art == "Beruf" and _beruf_gueltig(e)}
    ausbildung = {i: e for i, e in eintraege.items() if e.art == "Ausbildung"}
    fehler: list = []

    profil_text = _sauber(payload.get("profil"))
    if len(profil_text) > MAX_PROFIL:
        fehler.append(f"profil ist zu lang ({len(profil_text)} Zeichen, höchstens {MAX_PROFIL}).")
    headline = _sauber(payload.get("headline"))
    if len(headline) > _MAX_ZEILE:
        fehler.append(f"headline ist zu lang (höchstens {_MAX_ZEILE} Zeichen).")

    # Stationen
    roh_stationen = _liste(payload.get("stationen"), "stationen", fehler)
    stationen: dict = {}
    for n, s in enumerate(roh_stationen, start=1):
        if not isinstance(s, dict) or _ganzzahl(s.get("werdegang_id")) is None:
            fehler.append(f"stationen[{n}] braucht eine ganzzahlige werdegang_id.")
            continue
        wid = _ganzzahl(s["werdegang_id"])
        bullets = [b for b in (_ohne_schlusspunkt(_sauber(x))
                               for x in _liste(s.get("bullets"), f"stationen[{n}].bullets", fehler)) if b]
        if len(bullets) > MAX_BULLETS:
            fehler.append(f"Station {wid}: höchstens {MAX_BULLETS} Bullets (angegeben {len(bullets)}).")
        for b in bullets:
            if len(b) > MAX_BULLET:
                fehler.append(f"Station {wid}: Ein Bullet ist zu lang ({len(b)} Zeichen, höchstens {MAX_BULLET}).")
        stationen.setdefault(wid, []).append({"titel_zusatz": _sauber(s.get("titel_zusatz")),
                                              "firmenbeschreibung": _sauber(s.get("firmenbeschreibung")),
                                              "bullets": bullets})
    _ids_pruefen([_ganzzahl(s.get("werdegang_id")) for s in roh_stationen if isinstance(s, dict)
                  and _ganzzahl(s.get("werdegang_id")) is not None], set(berufe), "stationen", fehler, vollstaendig=True)

    # Ausbildung
    entsprechungen: dict = {}
    roh_ausbildung = _liste(payload.get("ausbildung"), "ausbildung", fehler)
    ids_ausbildung = []
    for n, a in enumerate(roh_ausbildung, start=1):
        wid = _ganzzahl(a.get("werdegang_id")) if isinstance(a, dict) else None
        if wid is None:
            fehler.append(f"ausbildung[{n}] braucht eine ganzzahlige werdegang_id.")
            continue
        ids_ausbildung.append(wid)
        entsprechungen[wid] = _sauber(a.get("entsprechung"))
    _ids_pruefen(ids_ausbildung, set(ausbildung), "ausbildung", fehler)

    # Zertifikate: freiwillig, nur die Übersetzung des Namens. Name, Aussteller und Jahr setzt das Backend.
    zertifikat_ids = {i for i, e in eintraege.items() if e.art == "Zertifizierung"}
    zertifikat_zusatz: dict = {}
    ids_zertifikate = []
    for n, z in enumerate(_liste(payload.get("zertifikate"), "zertifikate", fehler), start=1):
        wid = _ganzzahl(z.get("werdegang_id")) if isinstance(z, dict) else None
        if wid is None:
            fehler.append(f"zertifikate[{n}] braucht eine ganzzahlige werdegang_id.")
            continue
        ids_zertifikate.append(wid)
        zusatz = _sauber(z.get("zusatz"))
        if len(zusatz) > _MAX_ZEILE:
            fehler.append(f"zertifikate[{n}]: zusatz ist zu lang (höchstens {_MAX_ZEILE} Zeichen).")
        zertifikat_zusatz[wid] = zusatz
    _ids_pruefen(ids_zertifikate, zertifikat_ids, "zertifikate", fehler)

    # Kenntnisse
    roh_kenntnisse = _liste(payload.get("kenntnisse"), "kenntnisse", fehler)
    if len(roh_kenntnisse) > MAX_KATEGORIEN:
        fehler.append(f"kenntnisse: höchstens {MAX_KATEGORIEN} Kategorien (angegeben {len(roh_kenntnisse)}).")
    kenntnisse = []
    for n, k in enumerate(roh_kenntnisse, start=1):
        if not isinstance(k, dict) or not _sauber(k.get("kategorie")):
            fehler.append(f"kenntnisse[{n}] braucht eine kategorie.")
            continue
        eintraege_k = []
        for m, sk in enumerate(_liste(k.get("skills"), f"kenntnisse[{n}].skills", fehler), start=1):
            sid = _ganzzahl(sk.get("skill_id")) if isinstance(sk, dict) else None
            if sid is None or sid not in skills:
                fehler.append(f"kenntnisse[{n}].skills[{m}]: skill_id {sk.get('skill_id') if isinstance(sk, dict) else sk!r} "
                              "gibt es nicht.")
                continue
            text = _sauber(sk.get("text")) or _sauber(skills[sid].name)
            if len(text) > _MAX_ZEILE:
                fehler.append(f"kenntnisse[{n}].skills[{m}]: Text zu lang (höchstens {_MAX_ZEILE} Zeichen).")
            eintraege_k.append(text)
        if eintraege_k:
            kenntnisse.append({"kategorie": _sauber(k["kategorie"]), "eintraege": eintraege_k})

    # Sprachen
    sprachzeilen, ger_ohne_beleg = [], []
    for n, sp in enumerate(_liste(payload.get("sprachen"), "sprachen", fehler), start=1):
        sid = _ganzzahl(sp.get("skill_id")) if isinstance(sp, dict) else None
        if sid is None or sid not in skills:
            fehler.append(f"sprachen[{n}]: skill_id {sp.get('skill_id') if isinstance(sp, dict) else sp!r} gibt es nicht.")
            continue
        text = _sauber(sp.get("text")) or _sauber(skills[sid].name)
        if len(text) > _MAX_ZEILE:
            fehler.append(f"sprachen[{n}]: Text zu lang (höchstens {_MAX_ZEILE} Zeichen).")
        sprachzeilen.append(text)
        beleg = f"{skills[sid].name} {skills[sid].note or ''}".upper()
        for stufe in _GER.findall(text.upper()):
            if not re.search(rf"\b{stufe}\b", beleg):
                ger_ohne_beleg.append((text, stufe))

    if fehler:
        raise EingabeFehler("\n".join(fehler))

    # ── Auflösen mit den Datenbankwerten ──
    hinweise: list = []

    def sortschluessel(e):
        beginn = _schluessel(_datum(e.von))
        ende = (9999, 12) if (_ist_heute(e.bis) or not _text(e.bis)) else (_schluessel(_datum(e.bis)) or (0, 0))
        return (beginn is None, tuple(-x for x in (beginn or (0, 0))), tuple(-x for x in ende), e.id)

    sortiert = sorted(berufe.values(), key=sortschluessel)
    juengster = sortiert[0].id if sortiert and _schluessel(_datum(sortiert[0].von)) else None

    positionierung = _text(getattr(session.get(Profile, 1), "positionierung", None))
    kopf_headline = headline or _text(getattr(session.get(Profile, 1), "headline", None))
    profil_quelle = " ".join([positionierung, _text(getattr(session.get(Profile, 1), "headline", None)),
                              " ".join(f"{s.name} {s.note or ''}" for s in skills.values()),
                              # Scope-Zahlen im Profiltext dürfen laut Inhaltsregeln auch aus den Beschreibungen kommen.
                              " ".join(_text(e.beschreibung) for e in berufe.values()),
                              _beginn_text_in_quelle(eintraege.values())])
    profil_erlaubt = _zahlen(profil_quelle) | _erfahrung_jahre(list(berufe.values()))

    def zahlen_pruefen(texte: list, erlaubt: set, ort: str) -> None:
        for z in sorted(_zahlen(" ".join(texte)) - erlaubt):
            hinweise.append(tx("Zahl „{zahl}“ in {ort} steht nicht in den Profildaten. Bitte prüfen.", zahl=z, ort=ort))

    zahlen_pruefen([profil_text, headline], profil_erlaubt, tx("dem Profiltext"))

    cv_stationen = []
    for e in sortiert:
        eintrag = stationen[e.id][0]
        beginn = _datum(e.von)
        laufend = _ist_heute(e.bis) or (not _text(e.bis) and e.id == juengster)
        von = beginn or _sauber(e.von)
        if _text(e.bis) and not _ist_heute(e.bis):
            bis = _datum(e.bis) or _sauber(e.bis)
        else:
            bis = ""
        name = _sauber(e.firma)
        if not _text(e.von):
            hinweise.append(tx("Station {firma}: Der Beginn fehlt, die Station steht am Ende.", firma=name))
        elif not beginn:
            hinweise.append(tx("Station {firma}: Der Beginn „{wert}“ ist nicht im Format MM/JJJJ lesbar, die Station "
                               "steht am Ende.", firma=name, wert=_sauber(e.von)))
        if _text(e.bis) and not _ist_heute(e.bis) and not _datum(e.bis):
            hinweise.append(tx("Station {firma}: Das Ende „{wert}“ ist nicht im Format MM/JJJJ lesbar und steht "
                               "unverändert im Lebenslauf.", firma=name, wert=_sauber(e.bis)))
        if not _text(e.bis) and not laufend:
            hinweise.append(tx("Station {firma}: Das Enddatum fehlt.", firma=name))
        zeit = cv_aufbau.zeitraum(von, bis, sprache, laufend)
        zeit = re.sub(r"\s*[–-]\s*$", "", _sauber(zeit))
        titel = _sauber(e.rolle) + (f" ({eintrag['titel_zusatz']})" if eintrag["titel_zusatz"] else "")
        quelle_bullets = " ".join([_text(e.beschreibung), positionierung])
        zahlen_pruefen([eintrag["firmenbeschreibung"], *eintrag["bullets"]], _zahlen(quelle_bullets),
                       tx("der Station {firma}", firma=name))
        cv_stationen.append({"firma": name, "ort": _ort_ohne_doppelung(name, e.ort), "zeitraum": zeit, "titel": titel,
                             "firmenbeschreibung": eintrag["firmenbeschreibung"], "bullets": eintrag["bullets"]})

    heute_wort = bewerbungssprache.SPRACHEN[sprache.upper()].cv_heute

    def jahre(e) -> str:
        von, bis = _datum(e.von), _datum(e.bis)
        j_von, j_bis = _jahr(von, e.von or ""), ("" if not _text(e.bis) else (heute_wort if _ist_heute(e.bis)
                                                                              else _jahr(bis, e.bis or "")))
        if j_bis and j_von and j_bis != j_von:
            return f"{j_von} – {j_bis}"
        return j_bis or j_von

    def jahr_schluessel(e):
        return tuple(-x for x in (_schluessel(_datum(e.bis)) or _schluessel(_datum(e.von)) or (0, 0)))

    cv_ausbildung = []
    for e in sorted(ausbildung.values(), key=jahr_schluessel):
        institution = ", ".join(p for p in (_sauber(e.firma), _ort_ohne_doppelung(e.firma, e.ort)) if p)
        text = " – ".join(p for p in (_sauber(e.rolle), institution) if p)
        if not text:
            hinweise.append(tx("Ein Ausbildungseintrag ohne Abschluss und Institution wird nicht übernommen."))
            continue
        cv_ausbildung.append({"text": text, "jahr": jahre(e), "entsprechung": entsprechungen.get(e.id, "")})

    zertifikate = []
    for e in sorted((x for x in eintraege.values() if x.art == "Zertifizierung"),
                    key=lambda x: tuple(-v for v in (_schluessel(_datum(x.von)) or (0, 0)))):
        jahr = _jahr(_datum(e.von), e.von or "")
        name = _sauber(e.rolle)
        if name and zertifikat_zusatz.get(e.id):
            name += f" ({zertifikat_zusatz[e.id]})"
        zeile = " – ".join(p for p in (name, _sauber(e.firma), jahr) if p)
        if zeile:
            zertifikate.append(zeile)

    for text, stufe in ger_ohne_beleg:
        hinweise.append(tx("Sprachzeile „{text}“: Die Stufe {stufe} steht nicht in den Profildaten. Bitte prüfen.",
                           text=text, stufe=stufe))

    profil = session.get(Profile, 1)
    kopf = {"name": user_profile.user_name(), "headline": kopf_headline, "ort": user_profile.briefkopf_ort(),
            "kontakt": _sauber(user_profile._feld(user_profile._KONTAKT_RE)),
            "linkedin": _sauber(_text(getattr(profil, "linkedin_url", None)) or user_profile._feld(user_profile._LINKEDIN_RE))}
    cv = {"kopf": kopf, "profil": profil_text, "stationen": cv_stationen, "ausbildung": cv_ausbildung,
          "zertifikate": zertifikate, "kenntnisse": kenntnisse, "sprachen": sprachzeilen}

    foto_bytes = profil_foto.lesen() if lauf.get("foto") else None
    docx = cv_aufbau.docx_bauen(cv, sprache, foto_bytes)

    ordner = vorschau_ordner()
    ordner.mkdir(parents=True, exist_ok=True)
    for alt in ordner.glob("base_??.*"):
        alt.unlink()
    ziel = ordner / f"base_{sprache}.docx"
    atomar_schreiben(ziel, docx)

    nachfehler, _warnung = cv_export._nachbearbeiten(ziel, sprache)
    if nachfehler:
        hinweise.append(tx("Seitenumbruch-Schutz und Fußzeile konnten nicht gesetzt werden ({fehler}).", fehler=nachfehler))
    pdf = ordner / f"base_{sprache}.pdf"
    ok, pdf_fehler = cv_export.to_pdf(ziel, pdf)
    if not ok or not pdf.is_file():
        pdf.unlink(missing_ok=True)
        hinweise.append(tx("Das PDF konnte nicht erzeugt werden, das Word-Dokument ist fertig."))

    ergebnis = {"sprache": sprache, "foto": foto_bytes is not None, "gestartet": lauf.get("gestartet"),
                "erstellt_am": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
                "stationen": len(cv_stationen), "hinweise": hinweise}
    _stand_schreiben(ergebnis)
    return {"ok": True, "stationen": len(cv_stationen), "hinweise": hinweise, "pdf": pdf.is_file()}
