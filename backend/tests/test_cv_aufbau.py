"""Basis-CV-Baustein `pipeline/cv_aufbau.py` (P2-98, Stufe A): Aufbau, Vertrag mit dem Bestand
(`cv_export`, `main._cv_struktur`), alle sechs Sprachen, Datums-Hilfen und das Foto.

Nur erfundene Firmen („Muster GmbH“). Testbilder entstehen im Test (PNG über zlib/struct, JPEG aus
einer winzigen Konstante mit angepassten Bildmaßen), ohne Pillow. App-Module nur in den Tests
importieren (Regel der conftest).
"""
import base64
import io
import struct
import zipfile
import zlib

import pytest

# Kleinstes gültiges JPEG (1 × 1); die Maße im Kopf (SOF2) werden je Test umgeschrieben. Das Bild
# wird nie dekodiert, python-docx liest nur den Kopf.
_JPEG_1X1 = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP////////////////////////////////////////////////////////"
    "//////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=")


def _jpeg(breite: int, hoehe: int) -> bytes:
    b = bytearray(_JPEG_1X1)
    sof = b.find(b"\xff\xc2")
    b[sof + 5:sof + 9] = struct.pack(">HH", hoehe, breite)
    return bytes(b)


def _png(breite: int, hoehe: int) -> bytes:
    """Einfarbiges, echtes PNG (auch für LibreOffice lesbar)."""
    def chunk(art: bytes, daten: bytes) -> bytes:
        return (struct.pack(">I", len(daten)) + art + daten
                + struct.pack(">I", zlib.crc32(art + daten) & 0xFFFFFFFF))
    zeile = b"\x00" + b"\x44\x66\x99" * breite
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", breite, hoehe, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(zeile * hoehe)) + chunk(b"IEND", b""))


def _cv(**ueberschreiben) -> dict:
    cv = {
        "kopf": {"name": "Erika Muster", "headline": "Leiterin Beratung", "ort": "Hamburg",
                 "kontakt": "erika@example.org · +49 170 1234567",
                 "linkedin": "https://www.linkedin.com/in/erika-muster"},
        "profil": "Beraterin mit 12 Jahren Erfahrung in der Industrieautomation.",
        "stationen": [
            {"firma": "Muster GmbH", "ort": "Hamburg", "zeitraum": "03/2021 – heute",
             "titel": "Director Beratung", "firmenbeschreibung": "Softwareanbieter, 1.200 MA",
             "bullets": ["Steigerte die Auslastung von 50 % auf 70 %.", "Führte 12 Direct Reports."]},
            {"firma": "Beispiel AG", "ort": "Berlin", "zeitraum": "2015 – 2019",
             "titel": "Senior Beraterin", "firmenbeschreibung": "", "bullets": ["Baute das Team auf."]},
            {"firma": "Demo KG", "ort": "", "zeitraum": "2010 – 2015",
             "titel": "Beraterin", "firmenbeschreibung": "", "bullets": ["Betreute Kunden."]},
        ],
        "ausbildung": [{"text": "Diplom-Kauffrau – Universität Muster, Hamburg", "jahr": "2005 – 2010"}],
        "zertifikate": ["Projektmanagement-Zertifikat – Muster Institut – 2021"],
        "kenntnisse": [{"kategorie": "Führung", "eintraege": ["Teamführung", "Coaching"]},
                       {"kategorie": "Werkzeuge", "eintraege": ["Excel", "SQL", "Jira"]}],
        "sprachen": ["Deutsch – Muttersprache", "Englisch – verhandlungssicher (C2)"],
    }
    cv.update(ueberschreiben)
    return cv


def _doc(cv=None, sprache="de", foto=None):
    from docx import Document
    from pipeline import cv_aufbau
    return Document(io.BytesIO(cv_aufbau.docx_bauen(cv or _cv(), sprache, foto)))


def _datei(tmp_path, cv=None, sprache="de", foto=None):
    from pipeline import cv_aufbau
    pfad = tmp_path / "base.docx"
    pfad.write_bytes(cv_aufbau.docx_bauen(cv or _cv(), sprache, foto))
    return pfad


# ── Struktur ────────────────────────────────────────────────────────────────────────────────
def test_struktur_rubriken_stationen_bullets():
    doc = _doc()
    absaetze = doc.paragraphs
    rubriken = [p.text for p in absaetze if p.style.name == "Heading 1"]
    assert rubriken == ["PROFIL", "BERUFSERFAHRUNG", "AUSBILDUNG", "ZERTIFIZIERUNGEN", "KENNTNISSE", "SPRACHEN"]

    tab = [i for i, p in enumerate(absaetze) if "\t" in p.text]
    stationen = [i for i in tab if absaetze[i].text.startswith(("Muster GmbH", "Beispiel AG", "Demo KG"))]
    assert len(stationen) == 3
    for i in stationen:
        anker, titel = absaetze[i], absaetze[i + 1]
        assert anker.style.name == "Normal" and all(r.bold for r in anker.runs)
        assert titel.style.name == "Normal" and "\t" not in titel.text and all(r.bold for r in titel.runs)
    assert absaetze[stationen[0]].text == "Muster GmbH, Hamburg\t03/2021 – heute"
    assert absaetze[stationen[2]].text == "Demo KG\t2010 – 2015"      # ohne Ort kein Komma
    beschreibung = absaetze[stationen[0] + 2]
    assert beschreibung.text == "Softwareanbieter, 1.200 MA"
    assert all(r.italic and not r.bold for r in beschreibung.runs)

    bullets = [p for p in absaetze if p.style.name == "List Paragraph"]
    assert len(bullets) == 5                                          # 4 Stations-Bullets + 1 Zertifikat
    for p in bullets:
        ppr = p._p.pPr
        assert ppr is not None and ppr.numPr is not None and ppr.numPr.numId.val == 1

    # Kenntnisse: Kategorie fett, Einträge mit „•“
    kenntnis = next(p for p in absaetze if p.text.startswith("Führung: "))
    assert kenntnis.runs[0].bold and kenntnis.text == "Führung: Teamführung • Coaching"


def test_kurze_entsprechung_steht_in_der_ausbildungszeile():
    cv = _cv(ausbildung=[{"text": "Diplom-Kauffrau – Universität Muster", "jahr": "2005 – 2010",
                          "entsprechung": "Master's degree"}])
    texte = [p.text for p in _doc(cv).paragraphs]
    assert "Diplom-Kauffrau – Universität Muster (Master's degree)\t2005 – 2010" in texte


def test_lange_entsprechung_steht_in_einer_eigenen_zeile_darunter():
    text = "Fachkraft für Kurier-, Express- und Postdienstleistungen – Berufsschule Musterstadt"
    cv = _cv(ausbildung=[{"text": text, "jahr": "2017 – 2019", "entsprechung": "Formación Profesional Dual"}])
    absaetze = _doc(cv, sprache="es").paragraphs
    i = next(n for n, p in enumerate(absaetze) if p.text == f"{text}\t2017 – 2019")
    assert absaetze[i + 1].text == "(Formación Profesional Dual)"
    assert not any(r.bold for r in absaetze[i + 1].runs)


def test_kenntnisse_franzoesisch_mit_geschuetztem_leerzeichen_vor_dem_doppelpunkt():
    absaetze = _doc(sprache="fr").paragraphs
    kenntnis = next(p for p in absaetze if p.text.startswith("Führung"))
    assert kenntnis.runs[0].bold and kenntnis.text == "Führung\u00a0: Teamführung • Coaching"


def test_kein_tisch_kein_textfeld_keine_kopf_fusszeile():
    doc = _doc()
    assert not doc.tables
    xml = doc.element.xml
    assert "w:txbxContent" not in xml and "w:pict" not in xml and "w:framePr" not in xml
    sect = doc.sections[0]._sectPr
    assert sect.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}headerReference") is None
    assert sect.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}footerReference") is None
    assert (doc.core_properties.author, doc.core_properties.title) == ("Erika Muster", "Lebenslauf Erika Muster")


def test_tab_nur_in_stations_und_ausbildungszeilen():
    cv = _cv()
    cv["profil"] = "Zeile\tmit\nTab"
    cv["stationen"][0]["bullets"] = ["Bullet\tmit Tab"]
    cv["kenntnisse"][0]["eintraege"] = ["A\tB"]
    cv["sprachen"] = ["Deutsch\t– Muttersprache"]
    doc = _doc(cv)
    mit_tab = [p.text for p in doc.paragraphs if "\t" in p.text]
    assert len(mit_tab) == 4                                          # 3 Stationen + 1 Ausbildung
    assert all(t.startswith(("Muster GmbH", "Beispiel AG", "Demo KG", "Diplom")) for t in mit_tab)
    assert any(p.text == "Zeile mit Tab" for p in doc.paragraphs)


def test_leere_rubriken_entfallen():
    cv = _cv(profil="", ausbildung=[], zertifikate=[], kenntnisse=[{"kategorie": "X", "eintraege": []}],
             sprachen=[])
    kopf = [p.text for p in _doc(cv).paragraphs if p.style.name == "Heading 1"]
    assert kopf == ["BERUFSERFAHRUNG"]
    nur_kopf = _cv(profil="", stationen=[], ausbildung=[], zertifikate=[], kenntnisse=[], sprachen=[])
    assert not [p for p in _doc(nur_kopf).paragraphs if p.style.name == "Heading 1"]


def test_kopf_felder_entfallen_wenn_leer():
    cv = _cv(kopf={"name": "Erika Muster", "headline": "", "ort": "", "kontakt": "", "linkedin": ""})
    texte = [p.text for p in _doc(cv).paragraphs][:2]
    assert texte[0] == "Erika Muster" and texte[1] == "PROFIL"
    voll = [p.text for p in _doc().paragraphs][:5]
    assert voll[4] == "LinkedIn: https://www.linkedin.com/in/erika-muster"


def test_unbekannte_sprache_ist_fehler():
    from pipeline import cv_aufbau
    with pytest.raises(ValueError):
        cv_aufbau.docx_bauen(_cv(), "xx")


# ── Vertrag mit dem Bestand ───────────────────────────────────────────────────────────────────
def test_vertrag_mit_cv_export_und_cv_struktur(tmp_path):
    from docx import Document
    import app.main as main
    from pipeline import cv_export

    pfad = _datei(tmp_path)
    doc = Document(str(pfad))
    # 3 Berufsstationen + 1 Ausbildung. Mehr Berufs- als Ausbildungszeilen: die heutige Heuristik von
    # `_cv_struktur` zählt Ausbildungszeilen als Station ohne Titel (Korrektur E8 kommt in Paket 2).
    assert len(cv_export._stationsgrenzen(doc.paragraphs)) == 4
    assert main._cv_struktur(pfad) == (4, None)

    entwurf = cv_export.entwurf_extrahieren(pfad)
    bullets = [e["text"] for e in entwurf if e["ist_bullet"]]
    assert "Steigerte die Auslastung von 50 % auf 70 %." in bullets and len(bullets) == 5

    fehler, warnung = cv_export._nachbearbeiten(pfad, "de")
    assert (fehler, warnung) == (None, None)
    fuss = Document(str(pfad)).sections[0].footer.paragraphs[0].text
    assert "Erika Muster" not in fuss or "Seite" in fuss          # Name kommt aus dem Profil, nicht aus dem Test
    assert "Seite" in fuss


# ── Sprachen ──────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("code,rubriken,heute", [
    ("de", ["PROFIL", "BERUFSERFAHRUNG", "AUSBILDUNG", "ZERTIFIZIERUNGEN", "KENNTNISSE", "SPRACHEN"], "heute"),
    ("en", ["PROFESSIONAL SUMMARY", "PROFESSIONAL EXPERIENCE", "EDUCATION", "CERTIFICATIONS", "SKILLS", "LANGUAGES"], "Present"),
    ("fr", ["PROFIL PROFESSIONNEL", "EXPÉRIENCE PROFESSIONNELLE", "FORMATION", "CERTIFICATIONS", "COMPÉTENCES", "LANGUES"], "aujourd'hui"),
    ("it", ["PROFILO PROFESSIONALE", "ESPERIENZA PROFESSIONALE", "ISTRUZIONE E FORMAZIONE", "CERTIFICAZIONI", "COMPETENZE", "LINGUE"], "oggi"),
    ("es", ["PERFIL PROFESIONAL", "EXPERIENCIA PROFESIONAL", "FORMACIÓN ACADÉMICA", "CERTIFICACIONES", "COMPETENCIAS", "IDIOMAS"], "actualidad"),
    ("pt", ["PERFIL PROFISSIONAL", "EXPERIÊNCIA PROFISSIONAL", "FORMAÇÃO ACADÉMICA", "CERTIFICAÇÕES", "COMPETÊNCIAS", "LÍNGUAS"], "presente"),
])
def test_sprachen_ueberschriften_heute_und_schlusszeile(code, rubriken, heute):
    from pipeline import cv_aufbau, bewerbungssprache
    laufend = cv_aufbau.zeitraum("03/2021", "", code, True)
    assert laufend == f"03/2021 – {heute}"
    cv = _cv()
    cv["stationen"][0]["zeitraum"] = laufend
    doc = _doc(cv, code)
    assert [p.text for p in doc.paragraphs if p.style.name == "Heading 1"] == rubriken
    assert any(p.text.endswith(f"– {heute}") for p in doc.paragraphs)
    letzte = doc.paragraphs[-1]
    klausel = bewerbungssprache.SPRACHEN[code.upper()].cv_schlusszeile
    if code == "it":
        assert letzte.text == klausel and "art. 111-bis" in klausel
        assert letzte.runs[0].font.size.pt == 8
    else:
        assert klausel == "" and "Privacy" not in letzte.text and letzte.text.startswith("Englisch")


def test_dokumenttitel_je_sprache():
    titel = {"de": "Lebenslauf", "en": "CV", "fr": "CV", "it": "Curriculum vitae",
             "es": "Currículum vítae", "pt": "Curriculum vitae"}
    for code, wort in titel.items():
        assert _doc(sprache=code).core_properties.title == f"{wort} Erika Muster"


# ── Datum und Zeitraum ────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text,erwartet", [
    ("03/2021", "03/2021"), ("3/2021", "03/2021"), ("03.2021", "03/2021"), ("2021-03", "03/2021"),
    ("2019", "2019"), (" 2019 ", "2019"),
    ("Nov. 2024", "11/2024"), ("November 2024", "11/2024"), ("mars 2020", "03/2020"),
    ("marzo de 2020", "03/2020"), ("Mär 2018", "03/2018"), ("Sept 2017", "09/2017"),
    ("janvier 2016", "01/2016"), ("dic 2012", "12/2012"), ("fev 2011", "02/2011"),
    ("heute", None), ("", None), (None, None), ("13/2020", None), ("00/2020", None),
    ("irgendwann", None), ("Mai", None), ("juil 2020", "07/2020"), ("jui 2020", None), ("1850", None),
])
def test_datum_normieren(text, erwartet):
    from pipeline import cv_aufbau
    assert cv_aufbau.datum_normieren(text) == erwartet


def test_zeitraum():
    from pipeline import cv_aufbau as a
    assert a.zeitraum("03/2021", "", "de", True) == "03/2021 – heute"
    assert a.zeitraum("März 2021", "heute", "EN", True) == "03/2021 – Present"
    assert a.zeitraum("2015", "2019", "de", False) == "2015 – 2019"
    assert a.zeitraum("Nov. 2024", "mars 2025", "fr", False) == "11/2024 – 03/2025"
    assert a.zeitraum("2019", "2019", "de", False) == "2019"
    assert a.zeitraum("2019", "", "de", False) == "2019"                       # kein Ende bekannt
    assert a.zeitraum("Frühjahr 2019", "2020", "de", False) == "Frühjahr 2019 – 2020"   # Unlesbares bleibt
    assert a.zeitraum("", "", "de", False) == ""
    assert a.zeitraum("2020", "", "xx", True) == "2020 – Present"               # nie das deutsche Wort


# ── Foto ──────────────────────────────────────────────────────────────────────────────────────
_NS = {"wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"}


def _anker(doc) -> list:
    return doc.element.body.findall(".//wp:anchor", _NS)


def test_foto_anker_vor_dem_namen():
    doc = _doc(foto=_png(60, 80))
    erster = doc.paragraphs[0]
    assert erster.text == "" and doc.paragraphs[1].text == "Erika Muster"
    anker = _anker(doc)
    assert len(anker) == 1 and not doc.element.body.findall(".//wp:inline", _NS)
    a = anker[0]
    assert a.getparent().getparent() is erster._p or a.getparent().getparent().getparent() is erster._p
    assert (a.get("distT"), a.get("distB"), a.get("distL"), a.get("distR")) == ("0", "120000", "220000", "0")
    h = a.find("wp:positionH", _NS)
    assert h.get("relativeFrom") == "margin" and h.find("wp:align", _NS).text == "right"
    v = a.find("wp:positionV", _NS)
    assert v.get("relativeFrom") == "paragraph" and v.find("wp:posOffset", _NS).text == "0"
    wrap = a.find("wp:wrapSquare", _NS)
    assert wrap is not None and wrap.get("wrapText") == "left"
    ext = a.find("wp:extent", _NS)
    assert (int(ext.get("cx")), int(ext.get("cy"))) == (1028700, 1371600)       # 3:4 → Breite 2,86, Höhe 3,81 cm
    assert erster.style.name == "Normal"
    assert erster.paragraph_format.space_before.pt == 0 and erster.paragraph_format.space_after.pt == 0
    assert erster.runs[0].font.size.pt == 1


def test_foto_seitenverhaeltnis_und_hoechsthoehe():
    quer = _anker(_doc(foto=_jpeg(400, 200)))[0].find("wp:extent", _NS)         # 2:1 → niedriger
    assert int(quer.get("cx")) == 1028700 and int(quer.get("cy")) == 514350
    hoch = _anker(_doc(foto=_jpeg(300, 600)))[0].find("wp:extent", _NS)         # 1:2 → Höhe gedeckelt
    assert int(hoch.get("cy")) == 1371600 and int(hoch.get("cx")) == 685800
    assert int(hoch.get("cy")) <= 1371600


def test_ohne_foto_kein_absatz_und_kein_bild(tmp_path):
    ohne = _datei(tmp_path)
    doc = _doc()
    assert doc.paragraphs[0].text == "Erika Muster" and not _anker(doc)
    with zipfile.ZipFile(ohne) as z:
        assert not [n for n in z.namelist() if n.startswith("word/media/")]


def test_text_mit_und_ohne_foto_identisch():
    mit = [p.text for p in _doc(foto=_png(30, 40)).paragraphs if p.text]
    ohne = [p.text for p in _doc().paragraphs if p.text]
    assert mit == ohne


def test_foto_im_paket_und_kaputtes_foto(tmp_path):
    from pipeline import cv_aufbau
    pfad = _datei(tmp_path, foto=_png(30, 40))
    with zipfile.ZipFile(pfad) as z:
        assert [n for n in z.namelist() if n.startswith("word/media/")]
    with pytest.raises(Exception):
        cv_aufbau.docx_bauen(_cv(), "de", b"kein bild")


def test_foto_bleibt_beim_zurueckschreiben(tmp_path):
    from docx import Document
    from pipeline import cv_export
    pfad = _datei(tmp_path, foto=_png(30, 40))
    entwurf = cv_export.entwurf_extrahieren(pfad)
    name = next(e for e in entwurf if e["text"] == "Erika Muster")
    assert name["i"] == 1                                             # Leerer Foto-Absatz fehlt im Entwurf
    cv_export.entwurf_zurueckschreiben(pfad, [{"i": name["i"], "text": "Erika Beispiel"}])
    doc = Document(str(pfad))
    assert doc.paragraphs[1].text == "Erika Beispiel"
    assert len(_anker(doc)) == 1


def test_pdf_probe_lesereihenfolge(tmp_path):
    """Mit Foto in PDF wandeln (LibreOffice) und die Textreihenfolge prüfen. Ohne `soffice` oder
    ohne PDF-Textwerkzeug übersprungen."""
    import shutil
    import subprocess
    if not shutil.which("soffice"):
        pytest.skip("LibreOffice nicht installiert")
    try:
        from pypdf import PdfReader
    except ImportError:
        PdfReader = None
    if not (shutil.which("pdftotext") or PdfReader):
        pytest.skip("kein PDF-Textwerkzeug")
    from pipeline import cv_export
    pfad = _datei(tmp_path, foto=_png(60, 80))
    pdf = tmp_path / "base.pdf"
    ok, fehler = cv_export.to_pdf(pfad, pdf)
    if not ok:
        pytest.skip(f"PDF-Erzeugung nicht möglich: {fehler}")
    if shutil.which("pdftotext"):
        text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
    else:
        text = "\n".join(s.extract_text() for s in PdfReader(str(pdf)).pages)
    marken = ["Erika Muster", "PROFIL", "BERUFSERFAHRUNG", "Muster GmbH", "Beispiel AG", "AUSBILDUNG",
              "ZERTIFIZIERUNGEN", "KENNTNISSE", "SPRACHEN"]
    stellen = [text.find(m) for m in marken]
    assert all(s >= 0 for s in stellen) and stellen == sorted(stellen)
