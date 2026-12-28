#!/usr/bin/env python3
"""Basis-CV aus einem fertig aufgelösten Lebenslauf bauen (P2-98, Stufe A).

Deterministisch, ohne KI und ohne Datenbank: Eingabe ist ein Dictionary mit allen Fakten und Texten
(Format siehe `docx_bauen`), Ausgabe die Bytes einer .docx im Aufbau, den `pipeline/cv_export.py`
erwartet (Vorbild: `app/beispieldaten._basis_cv_bytes`):

  * Rubriken im Stil „Heading 1“ (Großbuchstaben).
  * Station = „Normal“-Zeile `Firma, Ort<TAB>Zeitraum` (fett), direkt danach der Titel (fett),
    optional eine kursive Firmenbeschreibung, dann Aufzählungen im Stil „List Paragraph“ MIT `numPr`.
  * Der Tabulator steht nur in Stations- und Ausbildungszeilen. Er ist das Erkennungszeichen einer
    Station (`cv_export._ist_stationsstart`); alle anderen Texte werden vorher von Tabs befreit.
  * Alles im Textkörper: nichts in Kopf- oder Fußzeile, keine Tabelle, kein Textfeld (Parser lesen
    beides schlecht). Die Fußzeile setzt erst `cv_export._nachbearbeiten`.

Das Foto steht in einem EIGENEN leeren Absatz vor dem Namen: `cv_export._text_ersetzen` leert beim
Bearbeiten einer Zeile alle Runs, ein Bild im Namensabsatz ginge dabei verloren; leere Absätze
überspringt `entwurf_extrahieren`, das Bild bleibt also beim Zuschneiden erhalten.

Dazu zwei reine Hilfen für den Aufrufer: `datum_normieren` und `zeitraum`.
"""
import datetime
import io
import re
import unicodedata
from typing import Optional

from pipeline import bewerbungssprache

_TEXTBREITE_CM = 17.0                 # A4 (21 cm) minus 2 × 2 cm Rand
# Abschluss, Institution und Entsprechung bis zu dieser Länge passen mit der Jahreszahl in eine Zeile
# (Calibri 10,5 pt fett, 17 cm). Darüber steht die Entsprechung in einer eigenen Zeile darunter.
_MAX_AUSBILDUNG_ZEILE = 85
_FOTO_BREITE_EMU = 1028700            # 2,86 cm, Maße des Vorbild-CV
_FOTO_HOEHE_MAX_EMU = 1371600         # 3,81 cm (3:4)
_NAVY = (0x0B, 0x1F, 0x3A)

_STEUERZEICHEN = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")
_LEER = re.compile(r" {2,}")


def _sauber(text) -> str:
    """Text ohne Tabs, Zeilenumbrüche und Steuerzeichen (die auch in XML verboten wären), einfache
    Leerzeichen. Der Tabulator darf im Dokument nur dort stehen, wo ihn der Aufbau selbst setzt."""
    if text is None:
        return ""
    return _LEER.sub(" ", _STEUERZEICHEN.sub(" ", str(text))).strip()


# ── Daten: normieren und als Zeitraum schreiben ───────────────────────────────────────────────
def _ohne_akzent(text: str) -> str:
    zerlegt = unicodedata.normalize("NFKD", text.casefold())
    return "".join(z for z in zerlegt if not unicodedata.combining(z))


def _monatstabelle() -> dict:
    """Voller Monatsname (ohne Akzente, klein) → Monatsnummer, aus allen Sprachen der Tabelle."""
    tabelle: dict = {}
    for s in bewerbungssprache.SPRACHEN.values():
        for nr, name in enumerate(s.monate, start=1):
            tabelle.setdefault(_ohne_akzent(name), nr)
    return tabelle


_MONATE = _monatstabelle()
# Abkürzungen, die kein Anfangsstück des vollen Namens sind („Mrz“ für März).
_ABKUERZUNGEN = {"mrz": 3}


def _monat_aus_wort(wort: str) -> Optional[int]:
    """Monatsnummer zu Name oder Abkürzung („Nov.“, „mars“, „Sept“, „dic“), sonst None.
    Eine Abkürzung (mindestens drei Buchstaben) gilt, wenn sie in allen Sprachen zusammen auf genau
    EINEN Monat passt; „jui“ (Juin oder Juillet) ist deshalb nicht lesbar und bleibt None."""
    w = _ohne_akzent(wort.strip().rstrip("."))
    if w in _ABKUERZUNGEN:
        return _ABKUERZUNGEN[w]
    if w in _MONATE:
        return _MONATE[w]
    if len(w) < 3:
        return None
    treffer = {nr for name, nr in _MONATE.items() if name.startswith(w)}
    return treffer.pop() if len(treffer) == 1 else None


_JAHR_OK = range(1900, 2101)
_MM_JJJJ = re.compile(r"^(\d{1,2})\s*[/.\-]\s*(\d{4})$")
_JJJJ_MM = re.compile(r"^(\d{4})\s*[/\-]\s*(\d{1,2})$")
_JJJJ = re.compile(r"^(\d{4})$")
_MONAT_JAHR = re.compile(r"^([^\W\d_]+)\.?\s+(?:de\s+|del\s+|di\s+)?(\d{4})$", re.UNICODE)


def datum_normieren(text) -> Optional[str]:
    """Freitext-Datum → `MM/JJJJ` oder `JJJJ`, sonst None.

    Versteht `03/2021`, `3/2021`, `03.2021`, `2021`, `2021-03` und „Monat JJJJ“ mit Monatsnamen und
    gängigen Abkürzungen der sechs Sprachen („Nov. 2024“, „mars 2020“, „marzo de 2020“). Ein
    Wort wie „heute“, ein leerer Text oder ein unmöglicher Monat/ein unplausibles Jahr ergibt None;
    das Wort für „laufend“ erkennt der Aufrufer selbst."""
    t = _sauber(text)
    if not t:
        return None
    monat = jahr = None
    if (m := _MM_JJJJ.match(t)):
        monat, jahr = int(m.group(1)), int(m.group(2))
    elif (m := _JJJJ_MM.match(t)):
        jahr, monat = int(m.group(1)), int(m.group(2))
    elif (m := _JJJJ.match(t)):
        return t if int(t) in _JAHR_OK else None
    elif (m := _MONAT_JAHR.match(t)):
        monat, jahr = _monat_aus_wort(m.group(1)), int(m.group(2))
    if monat is None or jahr is None or not 1 <= monat <= 12 or jahr not in _JAHR_OK:
        return None
    return f"{monat:02d}/{jahr}"


def zeitraum(von, bis, sprache, laufend: bool) -> str:
    """„03/2021 – heute“, „2015 – 2019“. Daten werden mit `datum_normieren` vereinheitlicht; was
    nicht lesbar ist, bleibt als Originaltext stehen (nichts weglassen, nichts raten). `laufend`
    setzt das Sprachwort statt `bis`. Eine unbekannte Sprache nimmt das englische Wort, nie das
    deutsche. Sind Beginn und Ende gleich, steht das Datum nur einmal."""
    s = bewerbungssprache.sprache(sprache) or bewerbungssprache.SPRACHEN["EN"]
    anfang = datum_normieren(von) or _sauber(von)
    if laufend:
        ende = s.cv_heute
    else:
        ende = datum_normieren(bis) or _sauber(bis)
    if anfang and ende and anfang == ende:
        return anfang
    if anfang and ende:
        return f"{anfang} – {ende}"
    return anfang or ende


# ── Foto ──────────────────────────────────────────────────────────────────────────────────────
def _foto_emu(foto: bytes) -> tuple:
    """(Breite, Höhe) in EMU: Breite 2,86 cm, Höhe nach Seitenverhältnis; wird sie größer als
    3,81 cm, gilt diese Höhe und die Breite schrumpft entsprechend."""
    from docx.image.image import Image

    bild = Image.from_blob(foto)
    if bild.px_width <= 0 or bild.px_height <= 0:
        raise ValueError("Foto ohne gültige Bildmaße")
    breite = _FOTO_BREITE_EMU
    hoehe = round(breite * bild.px_height / bild.px_width)
    if hoehe > _FOTO_HOEHE_MAX_EMU:
        hoehe = _FOTO_HOEHE_MAX_EMU
        breite = round(hoehe * bild.px_width / bild.px_height)
    return breite, hoehe


def _foto_absatz(doc, foto: bytes) -> None:
    """Leerer Absatz (Normal, 1 pt, Abstände 0) mit dem Bild als schwebendem `wp:anchor` wie im
    Vorbild: rechter Seitenrand, oben am Absatz, Text läuft links daran vorbei."""
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls, qn
    from docx.shared import Emu, Pt

    breite, hoehe = _foto_emu(foto)
    absatz = doc.add_paragraph()
    pf = absatz.paragraph_format
    pf.space_before = pf.space_after = Pt(0)
    lauf = absatz.add_run()
    lauf.font.size = Pt(1)
    lauf.add_picture(io.BytesIO(foto), width=Emu(breite), height=Emu(hoehe))
    # Absatzzeichen ebenfalls 1 pt, sonst bestimmt die Normalschrift die Zeilenhöhe.
    absatz._p.get_or_add_pPr().append(
        parse_xml(f'<w:rPr {nsdecls("w")}><w:sz w:val="2"/><w:szCs w:val="2"/></w:rPr>'))

    inline = lauf._r.find(".//" + qn("wp:inline"))
    anker = parse_xml(
        f'<wp:anchor {nsdecls("wp")} distT="0" distB="120000" distL="220000" distR="0" '
        'simplePos="0" relativeHeight="251658240" behindDoc="0" locked="0" layoutInCell="1" '
        'allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="margin"><wp:align>right</wp:align></wp:positionH>'
        '<wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{breite}" cy="{hoehe}"/>'
        '<wp:effectExtent l="0" t="0" r="0" b="0"/>'
        '<wp:wrapSquare wrapText="left"/>'
        '</wp:anchor>')
    # docPr, cNvGraphicFramePr und graphic (mit der Bildbeziehung) übernimmt der Anker vom Inline.
    for name in ("wp:docPr", "wp:cNvGraphicFramePr", "a:graphic"):
        kind = inline.find(qn(name))
        if kind is not None:
            anker.append(kind)
    inline.getparent().replace(inline, anker)


# ── Dokument ──────────────────────────────────────────────────────────────────────────────────
def docx_bauen(cv: dict, sprache: str, foto: "bytes | None" = None) -> bytes:
    """Baut den Basis-Lebenslauf und gibt die .docx-Bytes zurück.

    `cv`: `kopf` (`name`, `headline`, `ort`, `kontakt`, `linkedin`; leere Felder entfallen),
    `profil` (Text), `stationen` (je `firma`, `ort`, `zeitraum`, `titel`, `firmenbeschreibung`,
    `bullets`), `ausbildung` (je `text`, `jahr`, optional `entsprechung`), `zertifikate` (Zeilen),
    `kenntnisse` (je `kategorie`, `eintraege`), `sprachen` (Zeilen). Ein leerer Abschnitt entfällt samt Überschrift.
    `sprache`: einer der sechs Bewerbungssprachen-Codes (sonst ValueError, kein Rückfall auf
    Deutsch). `foto`: Bytes einer JPEG- oder PNG-Datei, oder None."""
    from docx import Document
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    spr = bewerbungssprache.sprache(sprache)
    if spr is None:
        raise ValueError(f"Unbekannte Bewerbungssprache: {sprache!r}")
    r_profil, r_erfahrung, r_ausbildung, r_zert, r_kenntnisse, r_sprachen = spr.cv_rubriken

    doc = Document()
    abschnitt = doc.sections[0]
    abschnitt.page_width, abschnitt.page_height = Cm(21.0), Cm(29.7)
    abschnitt.left_margin = abschnitt.right_margin = Cm(2.0)
    abschnitt.top_margin = abschnitt.bottom_margin = Cm(2.0)
    textbreite = Cm(_TEXTBREITE_CM)
    navy = RGBColor(*_NAVY)

    def schrift(stil, groesse, fett=None, farbe=None):
        stil.font.name = "Calibri"
        stil.font.size = Pt(groesse)
        if fett is not None:
            stil.font.bold = fett
        if farbe is not None:
            stil.font.color.rgb = farbe
        # Die Vorlage koppelt Überschriften an Theme-Schriften; ohne diese Zeilen gewinnt das Theme.
        rfonts = stil.element.rPr.rFonts
        for attribut in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            rfonts.attrib.pop(qn(attribut), None)
        rfonts.set(qn("w:eastAsia"), "Calibri")

    normal = doc.styles["Normal"]
    schrift(normal, 10.5)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(2)
    rubrik = doc.styles["Heading 1"]
    schrift(rubrik, 11.5, fett=True, farbe=navy)
    rubrik.paragraph_format.space_before = Pt(14)
    rubrik.paragraph_format.space_after = Pt(4)

    def zeile(text, groesse=None, fett=False, kursiv=False, farbe=None):
        absatz = doc.add_paragraph()
        lauf = absatz.add_run(text)
        lauf.bold = fett or None
        lauf.italic = kursiv or None
        if groesse:
            lauf.font.size = Pt(groesse)
        if farbe is not None:
            lauf.font.color.rgb = farbe
        return absatz

    def tab_zeile(links, rechts, groesse=None):
        """Die einzige Zeile mit Tabulator: links Firma/Abschluss, rechts bündig der Zeitraum."""
        absatz = zeile(f"{links}\t{rechts}", groesse=groesse, fett=True)
        absatz.paragraph_format.tab_stops.add_tab_stop(textbreite, WD_TAB_ALIGNMENT.RIGHT)
        return absatz

    def bullet(text):
        absatz = doc.add_paragraph(text, style="List Paragraph")
        nummerierung = absatz._p.get_or_add_pPr().get_or_add_numPr()
        nummerierung.get_or_add_ilvl().val = 0
        nummerierung.get_or_add_numId().val = 1          # Punkt-Aufzählung der Standardvorlage
        absatz.paragraph_format.left_indent = Cm(0.63)
        absatz.paragraph_format.first_line_indent = Cm(-0.63)

    # Foto: eigener Absatz VOR dem Namen (siehe Modulkopf).
    if foto:
        _foto_absatz(doc, foto)

    # Kopfblock im Textkörper
    kopf = cv.get("kopf") or {}
    name = _sauber(kopf.get("name"))
    if name:
        zeile(name, groesse=20, fett=True, farbe=navy)
    if _sauber(kopf.get("headline")):
        zeile(_sauber(kopf["headline"]), groesse=11)
    for feld in ("ort", "kontakt"):
        if _sauber(kopf.get(feld)):
            zeile(_sauber(kopf[feld]))
    if _sauber(kopf.get("linkedin")):
        zeile(f"LinkedIn: {_sauber(kopf['linkedin'])}")

    profil = _sauber(cv.get("profil"))
    if profil:
        doc.add_paragraph(r_profil, style="Heading 1")
        zeile(profil)

    stationen = [s for s in (cv.get("stationen") or []) if _sauber(s.get("firma")) or _sauber(s.get("titel"))]
    if stationen:
        doc.add_paragraph(r_erfahrung, style="Heading 1")
    for s in stationen:
        firma = _sauber(s.get("firma"))
        ort = _sauber(s.get("ort"))
        anker = tab_zeile(f"{firma}, {ort}" if firma and ort else firma or ort,
                          _sauber(s.get("zeitraum")), groesse=11)
        anker.paragraph_format.space_before = Pt(26)     # Stationsabstand der v10-Vorlage
        zeile(_sauber(s.get("titel")), groesse=11, fett=True)
        if _sauber(s.get("firmenbeschreibung")):
            zeile(_sauber(s["firmenbeschreibung"]), kursiv=True)
        for text in s.get("bullets") or []:
            if _sauber(text):
                bullet(_sauber(text))

    ausbildung = [a for a in (cv.get("ausbildung") or []) if _sauber(a.get("text"))]
    if ausbildung:
        doc.add_paragraph(r_ausbildung, style="Heading 1")
    for a in ausbildung:
        text, jahr = _sauber(a["text"]), _sauber(a.get("jahr"))
        zusatz = f"({_sauber(a.get('entsprechung'))})" if _sauber(a.get("entsprechung")) else ""
        eigene_zeile = zusatz and len(f"{text} {zusatz}") > _MAX_AUSBILDUNG_ZEILE
        if zusatz and not eigene_zeile:
            text = f"{text} {zusatz}"
        if jahr:
            tab_zeile(text, jahr)
        else:
            zeile(text, fett=True)
        if eigene_zeile:
            zeile(zusatz)

    zertifikate = [_sauber(z) for z in (cv.get("zertifikate") or []) if _sauber(z)]
    if zertifikate:
        doc.add_paragraph(r_zert, style="Heading 1")
        for z in zertifikate:
            bullet(z)

    kenntnisse = []
    for k in cv.get("kenntnisse") or []:
        eintraege = [_sauber(e) for e in (k.get("eintraege") or []) if _sauber(e)]
        if eintraege:
            kenntnisse.append((_sauber(k.get("kategorie")), eintraege))
    if kenntnisse:
        doc.add_paragraph(r_kenntnisse, style="Heading 1")
    # Französisch setzt vor den Doppelpunkt ein geschütztes Leerzeichen („Outils : …“).
    trenner = "\u00a0: " if sprache.upper() == "FR" else ": "
    for kategorie, eintraege in kenntnisse:
        absatz = doc.add_paragraph()
        if kategorie:
            absatz.add_run(f"{kategorie}{trenner}").bold = True
        absatz.add_run(" • ".join(eintraege))

    sprachen = [_sauber(x) for x in (cv.get("sprachen") or []) if _sauber(x)]
    if sprachen:
        doc.add_paragraph(r_sprachen, style="Heading 1")
        for x in sprachen:
            zeile(x)

    if spr.cv_schlusszeile:
        zeile(spr.cv_schlusszeile, groesse=8, farbe=RGBColor(0x80, 0x80, 0x80))

    eigenschaften = doc.core_properties
    eigenschaften.author = name
    eigenschaften.last_modified_by = name
    eigenschaften.title = f"{spr.cv_titel} {name}".strip()
    eigenschaften.comments = ""
    eigenschaften.created = eigenschaften.modified = datetime.datetime.now(
        datetime.timezone.utc).replace(tzinfo=None, microsecond=0)

    puffer = io.BytesIO()
    doc.save(puffer)
    return puffer.getvalue()
