"""P2-98 Stufe B: Basis-CV aus dem Profil — Vorprüfung, Lauf, Entwurf, Vorschau, Übernehmen, Foto.

`main._PROJECT_ROOT` wird umgebogen (die Ordner `data/cv_basis` und `data/profil/foto` hängen nicht an
`BMS_DATA_DIR`), `config/profil.md` über `user_profile._PROFIL_MD`. Die PDF-Erzeugung (LibreOffice) wird ersetzt.
Nur erfundene Firmen und Personen.
"""
import io
import struct
import zlib

import pytest
from docx import Document

PROFIL_MD = """## Identität
- **Name:** Erika Muster
- **Standort:** 12345 Musterstadt (Rhein-Main)
- **Kontakt:** erika@example.org · +49 170 1234567
- **LinkedIn:** https://www.linkedin.com/in/erika-muster
"""


def _png(breite: int = 30, hoehe: int = 40) -> bytes:
    def chunk(art: bytes, daten: bytes) -> bytes:
        return (struct.pack(">I", len(daten)) + art + daten
                + struct.pack(">I", zlib.crc32(art + daten) & 0xFFFFFFFF))
    zeile = b"\x00" + b"\x44\x66\x99" * breite
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", breite, hoehe, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(zeile * hoehe)) + chunk(b"IEND", b""))


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 40


@pytest.fixture
def projekt(client, session, tmp_path, monkeypatch):
    """Leerer Projektordner, Identität aus einer tmp-Datei, leere Profiltabellen, PDF-Attrappe."""
    from app import main
    from app.models import CareerEntry, Profile, ProfileSkill
    from pipeline import cv_aus_profil, cv_export, user_profile

    monkeypatch.setattr(main, "_PROJECT_ROOT", tmp_path)
    md = tmp_path / "profil.md"
    md.write_text(PROFIL_MD, encoding="utf-8")
    monkeypatch.setattr(user_profile, "_PROFIL_MD", md)
    for modell in (CareerEntry, ProfileSkill, Profile):
        for zeile in session.query(modell).all():
            session.delete(zeile)
    session.commit()

    def pdf_attrappe(docx, pdf):
        from pathlib import Path
        Path(pdf).write_bytes(b"%PDF-1.4 attrappe")
        return True, None

    monkeypatch.setattr(cv_export, "to_pdf", pdf_attrappe)
    yield tmp_path
    for modell in (CareerEntry, ProfileSkill, Profile):
        session.expire_all()
        for zeile in session.query(modell).all():
            session.delete(zeile)
    session.commit()
    cv_aus_profil.verwerfen()


@pytest.fixture
def lauf(monkeypatch):
    """Kein echter KI-Lauf: Der Task wird nur angelegt."""
    from app import main
    aufrufe = []

    async def create_task(payload, session):
        aufrufe.append(payload)
        return {"id": 4711, "status": "queued", "kind": payload["kind"]}

    monkeypatch.setattr(main, "create_task", create_task)
    return aufrufe


@pytest.fixture
def daten(projekt, session):
    """Ein kleines, vollständiges Profil. Gibt die IDs zurück."""
    from app.models import CareerEntry, Profile, ProfileSkill

    session.add(Profile(id=1, headline="Leiterin Beratung", standort="Musterstadt",
                        positionierung="Beraterin für Industrieautomation. Verantwortet 12 Teams.",
                        linkedin_url=None))
    def beruf(**kw):
        e = CareerEntry(art="Beruf", **kw)
        session.add(e)
        session.flush()
        return e.id
    ids = {
        "alt": beruf(firma="Demo KG", rolle="Beraterin", ort="Köln", von="2010", bis="2015",
                     beschreibung="Betreute Kunden."),
        "neu": beruf(firma="Muster GmbH", rolle="Director Beratung", ort="Hamburg", von="03/2021", bis="",
                     beschreibung="Leitung von 12 Teams, Umsatz 4,5 Mio EUR."),
        "mitte": beruf(firma="Beispiel AG", rolle="Senior Beraterin", ort="Berlin", von="2015", bis="02/2021",
                       beschreibung="Aufbau des Teams."),
    }
    aus = CareerEntry(art="Ausbildung", firma="Universität Muster", rolle="Diplom-Kauffrau", ort="Hamburg",
                      von="2005", bis="2010")
    zert = CareerEntry(art="Zertifizierung", firma="Muster Institut", rolle="Projektmanagement", von="05/2020")
    proj = CareerEntry(art="Projekt", firma="Hobby", rolle="App")
    session.add_all([aus, zert, proj])
    s1 = ProfileSkill(bereich="Führung", name="Teamführung")
    s2 = ProfileSkill(bereich="Sprachen", name="Englisch", note="C1")
    s3 = ProfileSkill(bereich="Sprachen", name="Deutsch", note="Muttersprache")
    session.add_all([s1, s2, s3])
    session.commit()
    ids.update(ausbildung=aus.id, zertifikat=zert.id, skill=s1.id, englisch=s2.id, deutsch=s3.id)
    return ids


def _entwurf(ids, sprache="de", **ueberschreiben):
    entwurf = {
        "sprache": sprache, "headline": "", "profil": "Beraterin mit Erfahrung in der Industrieautomation.",
        "stationen": [
            {"werdegang_id": ids["neu"], "titel_zusatz": "", "firmenbeschreibung": "",
             "bullets": ["Leitete 12 Teams."]},
            {"werdegang_id": ids["mitte"], "titel_zusatz": "", "firmenbeschreibung": "", "bullets": []},
            {"werdegang_id": ids["alt"], "titel_zusatz": "", "firmenbeschreibung": "", "bullets": []},
        ],
        "ausbildung": [{"werdegang_id": ids["ausbildung"], "entsprechung": ""}],
        "kenntnisse": [{"kategorie": "Führung", "skills": [{"skill_id": ids["skill"], "text": "Teamführung"}]}],
        "sprachen": [{"skill_id": ids["englisch"], "text": "Englisch – fließend (C1)"},
                     {"skill_id": ids["deutsch"], "text": "Deutsch – Muttersprache"}],
    }
    entwurf.update(ueberschreiben)
    return entwurf


def _start(client, sprache="de", foto=False):
    return client.post("/api/profil/cv-aus-profil", json={"sprache": sprache, "foto": foto})


def _zeilen(projekt, sprache="de"):
    doc = Document(str(projekt / "data" / "cv_basis" / "vorschau" / f"base_{sprache}.docx"))
    return [p.text for p in doc.paragraphs]


# ── Vorprüfung ───────────────────────────────────────────────────────────────────────────────
def test_vorpruefung_blockiert_ohne_name_und_ohne_beruf(client, projekt, monkeypatch):
    from pipeline import user_profile

    monkeypatch.setattr(user_profile, "_PROFIL_MD", projekt / "gibts-nicht.md")
    antwort = client.get("/api/profil/cv-aus-profil/vorpruefung").json()

    assert antwort["bereit"] is False
    assert len(antwort["fehlt"]) == 2
    assert any("Name" in f for f in antwort["fehlt"]) and any("Berufseintrag" in f for f in antwort["fehlt"])


def test_vorpruefung_bereit_mit_hinweisen(client, daten, session):
    from app.models import Profile

    session.get(Profile, 1).positionierung = ""
    session.commit()
    antwort = client.get("/api/profil/cv-aus-profil/vorpruefung").json()

    assert antwort["bereit"] is True and antwort["fehlt"] == []
    text = " ".join(antwort["hinweise"])
    assert "Positionierung" in text and "Projekt" in text
    assert "Sprachen" not in text            # Sprachen sind vorhanden


def test_vorpruefung_beruf_ohne_beginn_blockiert(client, projekt, session):
    from app.models import CareerEntry

    session.add(CareerEntry(art="Beruf", firma="Muster GmbH", rolle="Leiterin"))
    session.commit()
    assert client.get("/api/profil/cv-aus-profil/vorpruefung").json()["bereit"] is False


# ── Start ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("sprache", ["", "nl", "deu", "../x", None])
def test_start_mit_falscher_sprache_ist_422(client, daten, lauf, sprache):
    assert _start(client, sprache).status_code == 422
    assert lauf == []


def test_start_ohne_daten_ist_422_mit_detail(client, projekt, lauf):
    antwort = _start(client)
    assert antwort.status_code == 422 and "Berufseintrag" in antwort.json()["detail"]
    assert lauf == []


def test_start_startet_genau_einen_lauf_und_merkt_sich_die_sprache(client, daten, lauf, projekt):
    from pipeline import cv_aus_profil

    antwort = _start(client, "FR", foto=True)      # Großbuchstaben werden toleriert

    assert antwort.status_code == 200 and antwort.json()["task_id"] == 4711
    assert lauf == [{"kind": "cv-aus-profil", "params": {"sprache": "fr"}}]
    stand = cv_aus_profil.stand()
    assert stand["sprache"] == "fr" and stand["foto"] is False      # kein Foto vorhanden → ohne
    assert client.get("/api/profil/cv-aus-profil").json() == {"vorhanden": False}


def test_start_verwirft_eine_alte_vorschau(client, daten, lauf, projekt):
    assert _start(client).status_code == 200
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten)).status_code == 200
    assert client.get("/api/profil/cv-aus-profil").json()["vorhanden"] is True

    assert _start(client, "en").status_code == 200

    assert client.get("/api/profil/cv-aus-profil").json() == {"vorhanden": False}
    assert not (projekt / "data" / "cv_basis" / "vorschau" / "base_de.docx").exists()


def test_start_mit_laufendem_task_laesst_die_vorschau_stehen(client, daten, lauf, projekt, session):
    from app.models import AgentTask

    _start(client)
    client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten))
    session.add(AgentTask(kind="cv-aus-profil", status="running", prompt="x"))
    session.commit()
    try:
        assert _start(client, "en").status_code == 409
        assert client.get("/api/profil/cv-aus-profil").json()["vorhanden"] is True
    finally:
        for t in session.query(AgentTask).filter(AgentTask.kind == "cv-aus-profil").all():
            session.delete(t)
        session.commit()


# ── Quelle ───────────────────────────────────────────────────────────────────────────────────
def test_quelle_braucht_einen_lauf(client, daten):
    assert client.get("/api/profil/cv-aus-profil/quelle").status_code == 404


def test_quelle_hat_keine_kontaktdaten_kein_foto_keinen_namen(client, daten, lauf):
    _start(client, "it")
    antwort = client.get("/api/profil/cv-aus-profil/quelle")
    q = antwort.json()
    text = antwort.text

    assert q["sprache"] == "it" and q["headline"] == "Leiterin Beratung"
    for verboten in ("Erika", "erika@example.org", "+49 000", "linkedin.com", "Musterstadt", "foto"):
        assert verboten not in text
    assert {e["art"] for e in q["werdegang"]} == {"Beruf", "Ausbildung", "Zertifizierung"}   # kein Projekt
    assert {"id", "bereich", "name", "note"} <= set(q["skills"][0])
    assert {"id", "art", "firma", "rolle", "ort", "von", "bis", "beschreibung"} == set(q["werdegang"][0])


# ── Entwurf ──────────────────────────────────────────────────────────────────────────────────
def test_entwurf_ohne_lauf_ist_422(client, daten):
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten)).status_code == 422


def test_entwurf_mit_anderer_sprache_ist_422(client, daten, lauf):
    _start(client, "de")
    antwort = client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten, sprache="en"))
    assert antwort.status_code == 422 and "\"de\"" in antwort.json()["detail"]


def test_entwurf_mit_fehlender_und_fremder_id_ist_422(client, daten, lauf, projekt):
    _start(client)
    entwurf = _entwurf(daten)
    fehlende = entwurf["stationen"].pop(1)["werdegang_id"]
    entwurf["stationen"].append({"werdegang_id": 99999, "bullets": []})
    entwurf["stationen"].append({"werdegang_id": daten["ausbildung"], "bullets": []})   # falsche Art

    antwort = client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf)

    assert antwort.status_code == 422
    detail = antwort.json()["detail"]
    assert str(fehlende) in detail and "99999" in detail and str(daten["ausbildung"]) in detail
    assert not (projekt / "data" / "cv_basis" / "vorschau" / "base_de.docx").exists()


def test_entwurf_mit_doppelter_station_ist_422(client, daten, lauf):
    _start(client)
    entwurf = _entwurf(daten)
    entwurf["stationen"].append(dict(entwurf["stationen"][0]))
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf).status_code == 422


def test_entwurf_mit_unbekannter_skill_id_und_zu_langen_texten_ist_422(client, daten, lauf):
    _start(client)
    entwurf = _entwurf(daten, profil="x" * 901)
    entwurf["kenntnisse"][0]["skills"][0]["skill_id"] = 424242
    entwurf["stationen"][0]["bullets"] = ["y" * 301] + ["z"] * 8

    detail = client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf).json()["detail"]

    assert "profil ist zu lang" in detail and "424242" in detail
    assert "Bullet ist zu lang" in detail and "höchstens 8 Bullets" in detail


def test_datenbankwerte_schlagen_ki_werte(client, daten, lauf, projekt):
    """Ein Entwurf kann Firma, Ort, Zeitraum und Titel gar nicht setzen: Zusatzfelder werden ignoriert."""
    _start(client)
    entwurf = _entwurf(daten)
    entwurf["stationen"][0].update(firma="Erfundene AG", ort="Mars", von="01/1999", bis="01/2000",
                                   zeitraum="1999", titel="Weltherrscherin", rolle="Weltherrscherin")
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf).status_code == 200

    text = "\n".join(_zeilen(projekt))
    assert "Muster GmbH, Hamburg\t03/2021 – heute" in text and "Director Beratung" in text
    for erfunden in ("Erfundene AG", "Mars", "1999", "Weltherrscherin"):
        assert erfunden not in text


def test_stationen_antichronologisch_und_laufend_nur_beim_juengsten(client, daten, lauf, projekt):
    _start(client)
    antwort = client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten))

    assert antwort.status_code == 200 and antwort.json()["stationen"] == 3
    zeilen = _zeilen(projekt)
    firmen = [z.split(",")[0] for z in zeilen if "\t" in z and "Universität" not in z]
    assert firmen == ["Muster GmbH", "Beispiel AG", "Demo KG"]
    stationen = [z for z in zeilen if "\t" in z]
    assert stationen[0].endswith("03/2021 – heute")
    assert stationen[1].endswith("2015 – 02/2021") and stationen[2].endswith("2010 – 2015")
    assert antwort.json()["hinweise"] == [] or all("Enddatum" not in h for h in antwort.json()["hinweise"])


def test_leeres_ende_bei_aelterer_station_ist_ein_hinweis(client, daten, lauf, session):
    from app.models import CareerEntry

    session.get(CareerEntry, daten["mitte"]).bis = ""
    session.commit()
    _start(client)

    hinweise = client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten)).json()["hinweise"]

    assert any("Beispiel AG" in h and "Enddatum" in h for h in hinweise)
    assert not any("Muster GmbH" in h for h in hinweise)


def test_unlesbarer_beginn_steht_am_ende_mit_hinweis(client, daten, lauf, projekt, session):
    from app.models import CareerEntry

    session.get(CareerEntry, daten["neu"]).von = "irgendwann damals"
    session.commit()
    _start(client)

    antwort = client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten)).json()

    firmen = [z.split(",")[0] for z in _zeilen(projekt) if "\t" in z and "Universität" not in z]
    assert firmen == ["Beispiel AG", "Demo KG", "Muster GmbH"]
    assert any("Muster GmbH" in h and "Beginn" in h for h in antwort["hinweise"])


def test_ausbildung_zertifikat_und_titelzusatz(client, daten, lauf, projekt):
    _start(client)
    entwurf = _entwurf(daten)
    entwurf["ausbildung"][0]["entsprechung"] = "equivalent to Master's degree"
    entwurf["stationen"][0]["titel_zusatz"] = "Head of Consulting"
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf).status_code == 200

    text = "\n".join(_zeilen(projekt))
    assert "Diplom-Kauffrau – Universität Muster, Hamburg (equivalent to Master's degree)\t2005 – 2010" in text
    assert "Projektmanagement – Muster Institut – 2020" in text      # Zertifikate übernimmt das Backend selbst
    assert "Director Beratung (Head of Consulting)" in text


def test_zertifikat_bekommt_die_uebersetzung_in_klammern(client, daten, lauf, projekt):
    _start(client, "it")
    entwurf = _entwurf(daten, "it", zertifikate=[{"werdegang_id": daten["zertifikat"], "zusatz": "Gestione di progetti"}])
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf).status_code == 200
    # Name aus der Datenbank bleibt im Original, die Übersetzung steht dahinter; Aussteller und Jahr setzt das Backend.
    assert "Projektmanagement (Gestione di progetti) – Muster Institut – 2020" in "\n".join(_zeilen(projekt, "it"))


def test_zertifikat_ohne_zusatz_und_mit_fremder_id(client, daten, lauf, projekt):
    _start(client)
    leer = _entwurf(daten, zertifikate=[{"werdegang_id": daten["zertifikat"], "zusatz": ""}])
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=leer).status_code == 200
    assert "Projektmanagement – Muster Institut – 2020" in "\n".join(_zeilen(projekt))

    fremd = _entwurf(daten, zertifikate=[{"werdegang_id": daten["ausbildung"], "zusatz": "x"}])
    antwort = client.post("/api/profil/cv-aus-profil/entwurf", json=fremd)
    assert antwort.status_code == 422
    assert "zertifikate" in antwort.json()["detail"]


def test_start_loescht_den_entwurf_eines_frueheren_laufs(client, daten, lauf, projekt):
    from pipeline import cv_aus_profil
    alt = projekt / cv_aus_profil.ENTWURF_REL
    alt.parent.mkdir(parents=True, exist_ok=True)
    alt.write_text('{"sprache": "de"}', encoding="utf-8")
    assert _start(client, "it").status_code == 200
    assert not alt.exists()


def test_fehlende_ausbildung_ergaenzt_das_backend(client, daten, lauf, projekt):
    _start(client)
    entwurf = _entwurf(daten, ausbildung=[])
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf).status_code == 200
    assert "Diplom-Kauffrau – Universität Muster, Hamburg\t2005 – 2010" in "\n".join(_zeilen(projekt))


def test_zahlenpruefung_ist_ein_hinweis_und_blockiert_nicht(client, daten, lauf):
    _start(client)
    entwurf = _entwurf(daten, profil="Beraterin, 99 Kunden betreut.")
    entwurf["stationen"][0]["bullets"] = ["Leitete 12 Teams mit 4.5 Mio EUR Umsatz.", "Steigerte den Umsatz um 77 %."]

    antwort = client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf)

    assert antwort.status_code == 200
    hinweise = " | ".join(antwort.json()["hinweise"])
    assert "„99“" in hinweise and "„77“" in hinweise
    assert "„12“" not in hinweise and "„45“" not in hinweise      # 4,5 und 4.5 sind dieselbe Zahl


def test_zahl_aus_einer_beschreibung_im_profiltext_ist_belegt(client, daten, lauf):
    _start(client)
    # „4,5“ steht nur in der Beschreibung der jüngsten Station, nicht in Positionierung oder Headline.
    entwurf = _entwurf(daten, profil="Beraterin, verantwortet 4,5 Mio EUR Umsatz.")
    antwort = client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf)
    assert antwort.status_code == 200
    assert not [h for h in antwort.json()["hinweise"] if "„45“" in h]      # Hinweise nennen Zahlen ohne Trenner


def test_ger_stufe_ohne_beleg_ist_ein_hinweis(client, daten, lauf):
    _start(client)
    entwurf = _entwurf(daten)
    entwurf["sprachen"][0]["text"] = "Englisch – verhandlungssicher (C2)"      # in den Daten steht C1

    hinweise = client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf).json()["hinweise"]

    assert any("C2" in h for h in hinweise) and not any("C1" in h for h in hinweise)


def test_bullets_enden_ohne_punkt(client, daten, lauf, projekt):
    _start(client)
    entwurf = _entwurf(daten)
    entwurf["stationen"][0]["bullets"] = ["Leitete 12 Teams.", "Baute das Team auf …", "Führte Reviews ein..."]
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf).status_code == 200
    zeilen = _zeilen(projekt)
    assert "Leitete 12 Teams" in zeilen and "Leitete 12 Teams." not in zeilen
    assert "Baute das Team auf …" in zeilen and "Führte Reviews ein..." in zeilen


def test_tabs_und_steuerzeichen_werden_entfernt(client, daten, lauf, projekt):
    _start(client)
    entwurf = _entwurf(daten, profil="Beraterin\tmit\nErfahrung\x07.")
    entwurf["stationen"][0]["bullets"] = ["Leitete\t12 Teams."]
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=entwurf).status_code == 200

    zeilen = _zeilen(projekt)
    assert "Beraterin mit Erfahrung." in zeilen and "Leitete 12 Teams" in zeilen
    stationszeilen = [z for z in zeilen if "\t" in z]
    assert len(stationszeilen) == 4        # drei Berufe, eine Ausbildung, sonst nirgends ein Tabulator


def test_vorschau_hat_word_pdf_fusszeile_und_struktur_ohne_warnung(client, daten, lauf, projekt):
    _start(client)
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten)).status_code == 200

    vorschau = client.get("/api/profil/cv-aus-profil").json()

    assert vorschau["vorhanden"] is True and vorschau["sprache"] == "de"
    assert vorschau["docx_path"] == "data/cv_basis/vorschau/base_de.docx"
    assert vorschau["pdf_path"] == "data/cv_basis/vorschau/base_de.pdf"
    assert vorschau["stationen"] == 4 and vorschau["warnung"] is None      # drei Berufe + eine Ausbildung
    assert vorschau["foto"] is False and vorschau["ersetzt"] is None and vorschau["erstellt_am"]
    doc = Document(str(projekt / vorschau["docx_path"]))
    assert "Seite" in "".join(p.text for p in doc.sections[0].footer.paragraphs)
    # Word und PDF der Vorschau liefert /api/artifact aus
    assert client.get("/api/artifact", params={"path": vorschau["docx_path"]}).status_code == 200
    assert client.get("/api/artifact", params={"path": vorschau["pdf_path"]}).status_code == 200


def test_ohne_pdf_gibt_es_einen_hinweis_und_keinen_pdf_pfad(client, daten, lauf, monkeypatch):
    from pipeline import cv_export

    monkeypatch.setattr(cv_export, "to_pdf", lambda d, p: (False, "kein LibreOffice"))
    _start(client)
    client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten))

    vorschau = client.get("/api/profil/cv-aus-profil").json()
    assert vorschau["pdf_path"] is None and any("PDF" in h for h in vorschau["hinweise"])


def test_alle_sechs_sprachen_bauen(client, daten, lauf, projekt):
    for sprache in ("de", "en", "fr", "it", "es", "pt"):
        _start(client, sprache)
        antwort = client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten, sprache=sprache))
        assert antwort.status_code == 200, sprache
        text = "\n".join(_zeilen(projekt, sprache))
        assert "Muster GmbH" in text
    assert "Il presente curriculum" not in "\n".join(_zeilen(projekt, "pt"))


def test_verwerfen(client, daten, lauf, projekt):
    _start(client)
    client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten))

    assert client.delete("/api/profil/cv-aus-profil").json() == {"ok": True}
    assert client.get("/api/profil/cv-aus-profil").json() == {"vorhanden": False}
    assert list((projekt / "data" / "cv_basis" / "vorschau").iterdir()) == []


# ── Übernehmen ───────────────────────────────────────────────────────────────────────────────
def test_uebernehmen_ohne_vorschau_ist_404(client, projekt):
    assert client.post("/api/profil/cv-aus-profil/uebernehmen").status_code == 404


def test_uebernehmen_legt_neuen_basis_cv_an(client, daten, lauf, projekt):
    _start(client, "en")
    client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten, sprache="en"))
    vorschau_docx = (projekt / "data" / "cv_basis" / "vorschau" / "base_en.docx").read_bytes()

    antwort = client.post("/api/profil/cv-aus-profil/uebernehmen")

    assert antwort.status_code == 200
    dto = antwort.json()
    assert dto["sprache"] == "en" and dto["path"] == "data/cv_basis/base_en.docx" and dto["papierkorb"] is None
    assert (projekt / "data" / "cv_basis" / "base_en.docx").read_bytes() == vorschau_docx
    assert (projekt / "data" / "cv_basis" / "base_en.pdf").read_bytes().startswith(b"%PDF")
    assert client.get("/api/profil/cv-aus-profil").json() == {"vorhanden": False}
    assert list((projekt / "data" / "cv_basis" / "vorschau").iterdir()) == []
    liste = client.get("/api/profil/cv-basis").json()
    assert [(e["sprache"], e["stationen"], e["warnung"]) for e in liste] == [("en", 4, None)]


def test_uebernehmen_ersetzt_vorhandenen_basis_cv_ueber_den_papierkorb(client, daten, lauf, projekt):
    ordner = projekt / "data" / "cv_basis"
    ordner.mkdir(parents=True)
    (ordner / "base_de.docx").write_bytes(b"alter inhalt")
    (ordner / "base_de.pdf").write_bytes(b"altes pdf")
    _start(client)
    client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten))

    vorschau = client.get("/api/profil/cv-aus-profil").json()
    assert vorschau["ersetzt"]["sprache"] == "de" and vorschau["ersetzt"]["path"] == "data/cv_basis/base_de.docx"
    assert (ordner / "base_de.docx").read_bytes() == b"alter inhalt"      # bis zum Übernehmen unberührt

    antwort = client.post("/api/profil/cv-aus-profil/uebernehmen").json()

    papierkorb = sorted(p.read_bytes() for p in (projekt / "data" / "papierkorb").iterdir())
    assert papierkorb == [b"alter inhalt", b"altes pdf"]
    assert antwort["papierkorb"] and antwort["pdf_papierkorb"]
    assert (ordner / "base_de.pdf").read_bytes().startswith(b"%PDF-1.4 attrappe")
    assert not list(ordner.glob("*.neu"))


def test_uebernehmen_ohne_vorschau_pdf_raeumt_das_alte_pdf_weg(client, daten, lauf, projekt, monkeypatch):
    from pipeline import cv_export

    monkeypatch.setattr(cv_export, "to_pdf", lambda d, p: (False, "weg"))
    ordner = projekt / "data" / "cv_basis"
    ordner.mkdir(parents=True)
    (ordner / "base_de.pdf").write_bytes(b"altes pdf")
    _start(client)
    client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten))

    client.post("/api/profil/cv-aus-profil/uebernehmen")

    assert not (ordner / "base_de.pdf").exists()
    assert [p.read_bytes() for p in (projekt / "data" / "papierkorb").iterdir()] == [b"altes pdf"]


# ── _cv_struktur (E8) ────────────────────────────────────────────────────────────────────────
def _docx_struktur(berufe: int, ausbildungen: int, titel_direkt: bool = True) -> bytes:
    doc = Document()
    doc.add_paragraph("Berufserfahrung", style="Heading 1")
    for n in range(berufe):
        doc.add_paragraph(f"Muster {n} GmbH, Ort\t2020 – 2021")
        if titel_direkt:
            doc.add_paragraph().add_run("Leiterin").bold = True
            doc.add_paragraph("Aufgabe", style="List Paragraph")
        else:
            doc.add_paragraph("Firmenbeschreibung zwischen Firma und Titel")
            doc.add_paragraph().add_run("Leiterin").bold = True
    doc.add_paragraph("Ausbildung", style="Heading 1")
    for n in range(ausbildungen):
        doc.add_paragraph(f"Abschluss {n}, Institution\t201{n}")
    puffer = io.BytesIO()
    doc.save(puffer)
    return puffer.getvalue()


def test_cv_struktur_zwei_berufe_drei_ausbildungen_ohne_warnung():
    from app import main

    stationen, warnung = main._cv_struktur(_docx_struktur(2, 3))
    assert stationen == 5 and warnung is None


def test_cv_struktur_v7_muster_warnt_weiter():
    from app import main

    stationen, warnung = main._cv_struktur(_docx_struktur(3, 2, titel_direkt=False))
    assert stationen == 5 and warnung and "3 von 3" in warnung


def test_cv_struktur_nur_ausbildungszeilen_warnen_nicht():
    from app import main

    stationen, warnung = main._cv_struktur(_docx_struktur(0, 3))
    assert stationen == 3 and warnung is None


# ── Foto ─────────────────────────────────────────────────────────────────────────────────────
def _foto_hochladen(client, inhalt, name="foto.jpg"):
    return client.post("/api/profil/foto", files={"file": (name, inhalt, "application/octet-stream")})


def test_foto_ohne_datei_ist_nicht_vorhanden(client, projekt):
    assert client.get("/api/profil/foto").json() == {"vorhanden": False}


@pytest.mark.parametrize("inhalt, name, endung", [(JPEG, "a.jpg", "jpg"), (_png(), "b.png", "png"),
                                                   (JPEG, "falsch_benannt.png", "jpg")])
def test_foto_upload_jpeg_und_png(client, projekt, inhalt, name, endung):
    antwort = _foto_hochladen(client, inhalt, name)

    assert antwort.status_code == 200
    dto = antwort.json()
    assert dto["vorhanden"] is True and dto["path"] == f"data/profil/foto/foto.{endung}"
    assert dto["size_bytes"] == len(inhalt) and dto["updated_at"]
    assert (projekt / dto["path"]).read_bytes() == inhalt
    assert client.get("/api/profil/foto").json() == dto


@pytest.mark.parametrize("inhalt", [b"GIF89a" + b"\x00" * 30, b"das ist nur Text mit .jpg", b""])
def test_foto_upload_falscher_typ_ist_422(client, projekt, inhalt):
    assert _foto_hochladen(client, inhalt).status_code == 422
    assert not (projekt / "data" / "profil" / "foto").exists() or not list((projekt / "data" / "profil" / "foto").iterdir())


def test_foto_ueber_2_mb_ist_413(client, projekt):
    assert _foto_hochladen(client, JPEG + b"\x00" * (3 * 1024 * 1024)).status_code == 413
    assert client.get("/api/profil/foto").json() == {"vorhanden": False}


def test_zweiter_upload_ersetzt_und_schiebt_das_alte_in_den_papierkorb(client, projekt):
    _foto_hochladen(client, JPEG + b"alt")
    antwort = _foto_hochladen(client, _png(), "neu.png")

    assert antwort.json()["path"] == "data/profil/foto/foto.png"
    assert [p.name for p in (projekt / "data" / "profil" / "foto").iterdir()] == ["foto.png"]
    assert [p.read_bytes() for p in (projekt / "data" / "papierkorb").iterdir()] == [JPEG + b"alt"]

    _foto_hochladen(client, JPEG + b"dritt")                 # gleicher Typ wie zuvor nicht, wieder JPEG
    assert [p.name for p in (projekt / "data" / "profil" / "foto").iterdir()] == ["foto.jpg"]
    assert len(list((projekt / "data" / "papierkorb").iterdir())) == 2


def test_foto_entfernen_geht_in_den_papierkorb(client, projekt):
    _foto_hochladen(client, JPEG)
    assert client.delete("/api/profil/foto").json() == {"ok": True}
    assert client.get("/api/profil/foto").json() == {"vorhanden": False}
    assert len(list((projekt / "data" / "papierkorb").iterdir())) == 1


def test_artifact_liefert_das_foto_aber_nichts_anderes_aus_dem_ordner(client, projekt):
    _foto_hochladen(client, _png(), "x.png")
    ordner = projekt / "data" / "profil" / "foto"
    (ordner / "geheim.txt").write_text("nein")
    (ordner / "foto.png.neu").write_bytes(b"x")

    assert client.get("/api/artifact", params={"path": "data/profil/foto/foto.png"}).status_code == 200
    for pfad in ("data/profil/foto/geheim.txt", "data/profil/foto/foto.png.neu"):
        assert client.get("/api/artifact", params={"path": pfad}).status_code == 403


def test_lauf_mit_foto_baut_ein_bild_ein_ohne_foto_nicht(client, daten, lauf, projekt):
    _foto_hochladen(client, _png(), "p.png")

    _start(client, foto=True)
    assert client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten)).status_code == 200
    mit = client.get("/api/profil/cv-aus-profil").json()
    doc_xml = Document(str(projekt / mit["docx_path"])).element.xml
    assert mit["foto"] is True and doc_xml.count("<wp:anchor") == 1

    _start(client, foto=False)
    client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten))
    ohne = client.get("/api/profil/cv-aus-profil").json()
    assert ohne["foto"] is False and "<wp:anchor" not in Document(str(projekt / ohne["docx_path"])).element.xml


def test_lauf_mit_foto_true_ohne_vorhandenes_foto_baut_ohne_bild(client, daten, lauf, projekt):
    _start(client, foto=True)
    client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten))

    vorschau = client.get("/api/profil/cv-aus-profil").json()
    assert vorschau["foto"] is False
    assert "<wp:anchor" not in Document(str(projekt / vorschau["docx_path"])).element.xml


def test_foto_in_der_positivliste_aber_nicht_in_der_coach_site():
    from app import main

    assert main._ARTEFAKT_ORDNER["data/profil/foto"] == {".jpg", ".jpeg", ".png"}
    assert main._ARTEFAKT_ORDNER["data/profil/dateien"] != main._ARTEFAKT_ORDNER["data/profil/foto"]


def test_entwurf_wird_mit_dem_echten_aufbau_im_vertrag_gebaut(client, daten, lauf, projekt):
    """Vertrag mit Paket 1 und dem Bestand: Stationsgrenzen, Bullets und Nachbearbeitung greifen."""
    from pipeline import cv_export

    _start(client)
    client.post("/api/profil/cv-aus-profil/entwurf", json=_entwurf(daten))
    pfad = projekt / "data" / "cv_basis" / "vorschau" / "base_de.docx"
    doc = Document(str(pfad))

    assert len(cv_export._stationsgrenzen(doc.paragraphs)) == 4
    bullets = [e for e in cv_export.entwurf_extrahieren(pfad) if e["ist_bullet"]]
    assert any("Leitete 12 Teams" == b["text"] for b in bullets)
    assert cv_export._nachbearbeiten(pfad, "de") == (None, None)


def test_ort_steht_nicht_doppelt_wenn_er_im_namen_steckt():
    """„Berufsschule Musterstadt, Musterstadt“ wäre doppelt: Der Ort entfällt, wenn er schon im Namen steht."""
    from pipeline import cv_aus_profil
    assert cv_aus_profil._ort_ohne_doppelung("Berufsschule Musterstadt", "Musterstadt") == ""
    assert cv_aus_profil._ort_ohne_doppelung("Stadtwerke MUSTERSTADT GmbH", "musterstadt") == ""
    assert cv_aus_profil._ort_ohne_doppelung("Muster GmbH", "Hamburg") == "Hamburg"
    assert cv_aus_profil._ort_ohne_doppelung("Muster GmbH", None) == ""
