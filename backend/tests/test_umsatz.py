"""Jahresumsatz als zweites Größenkriterium (Bau-Spec `tasks/spec_umsatz_firmengroesse.md`, Pakete A/B/C/G).

Deckt ab: `normalisieren`, `entscheiden` (Matrix E1/E4), `ezb_kurs` (HTTP gemockt, KEIN Netz), Speichern
und Nachschlagen, die Kommandozeile, GET/PATCH `/api/einstellungen`, den YAML-Kopf und die
Spalten-Migration. Testfirmen sind erfunden („Beispiel AG“).

App-Module werden — wie in der gesamten Suite — nur in Testfunktionen/Fixtures importiert.
"""
import json
import sqlite3
import urllib.error
from datetime import date

import pytest

HEUTE = date(2026, 12, 18)


# ── Hilfen ──────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture()
def ezb(monkeypatch, tmp_path):
    """Ersetzt den HTTP-Abruf und den Cache-Pfad. `kurse` = {(Reihenschlüssel, Zeitraum oder None): Kurs}."""
    from pipeline import umsatz

    aufrufe: list[str] = []
    kurse: dict = {}

    def fake_get(url: str) -> str:
        aufrufe.append(url)
        for (reihe, zeitraum), kurs in kurse.items():
            if reihe in url and (zeitraum is None or f"startPeriod={zeitraum}" in url):
                return f"KEY,TIME_PERIOD,OBS_VALUE\nEXR.{reihe},x,{kurs}\n"
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    monkeypatch.setattr(umsatz, "_http_get", fake_get)
    monkeypatch.setattr(umsatz, "_cache_pfad", lambda: tmp_path / "cache" / "ezb_kurse.json")
    return aufrufe, kurse


def _ang(betrag, einheit, waehrung, zeitraum):
    return {"betrag": betrag, "einheit": einheit, "waehrung": waehrung, "zeitraum": zeitraum}


# ── normalisieren ───────────────────────────────────────────────────────────────────────────────
def test_normalisieren_jahreswert_eur_ohne_kurs(ezb):
    from pipeline import umsatz

    aufrufe, _ = ezb
    r = umsatz.normalisieren([_ang(1.234, "Mrd", "EUR", "2025")], HEUTE)

    assert r["umsatz_mio_eur"] == 1234.0
    assert r["umsatz_art"] == "jahr"
    assert r["umsatz_zeitraum"] == "2025"
    assert r["umsatz_kurs"] is None
    assert r["umsatz_original"] == "1,234 Mrd. EUR"
    assert aufrufe == []          # EUR braucht keinen Kurs


def test_normalisieren_juengster_jahreswert_gewinnt(ezb):
    from pipeline import umsatz

    r = umsatz.normalisieren([_ang(100, "Mio", "EUR", "2023"), _ang(300, "Mio", "EUR", "2025"),
                              _ang(200, "Mio", "EUR", "2024")], HEUTE)
    assert r["umsatz_mio_eur"] == 300.0 and r["umsatz_zeitraum"] == "2025"


def test_normalisieren_tsd_und_absolut(ezb):
    from pipeline import umsatz

    assert umsatz.normalisieren([_ang(250000, "Tsd", "EUR", "2025")], HEUTE)["umsatz_mio_eur"] == 250.0
    assert umsatz.normalisieren([_ang(75_000_000, "absolut", "EUR", "2025")], HEUTE)["umsatz_mio_eur"] == 75.0


def test_normalisieren_usd_mit_gemocktem_kurs(ezb):
    from pipeline import umsatz

    _, kurse = ezb
    kurse[("A.USD.EUR.SP00.A", "2025")] = 1.25
    r = umsatz.normalisieren([_ang(1.2, "Mrd", "USD", "2025")], HEUTE)

    assert r["umsatz_mio_eur"] == 960.0       # 1.200 Mio. USD / 1,25
    assert r["umsatz_kurs"] == 1.25
    assert r["umsatz_original"] == "1,2 Mrd. USD"


def test_normalisieren_ttm_aus_vier_quartalen_mit_eigenen_kursen(ezb):
    from pipeline import umsatz

    _, kurse = ezb
    kurse[("Q.USD.EUR.SP00.A", "2025-Q2")] = 1.0
    kurse[("Q.USD.EUR.SP00.A", "2025-Q3")] = 2.0
    kurse[("Q.USD.EUR.SP00.A", "2025-Q4")] = 1.0
    kurse[("Q.USD.EUR.SP00.A", "2026-Q1")] = 4.0
    q = [_ang(100, "Mio", "USD", "Q2/2025"), _ang(100, "Mio", "USD", "Q3/2025"),
         _ang(100, "Mio", "USD", "Q4/2025"), _ang(100, "Mio", "USD", "Q1/2026")]
    r = umsatz.normalisieren(q, HEUTE)

    assert r["umsatz_art"] == "ttm"
    assert r["umsatz_zeitraum"] == "Q2/2025–Q1/2026"
    assert r["umsatz_mio_eur"] == 100 + 50 + 100 + 25
    assert r["umsatz_kurs"] == 2.0            # Mittel der vier verwendeten Kurse


def test_normalisieren_luecke_in_den_quartalen_wird_hochgerechnet(ezb):
    from pipeline import umsatz

    # Q3/2025 fehlt: Q2/2025, Q4/2025 und Q1/2026 bilden keine vier aufeinanderfolgenden Quartale.
    r = umsatz.normalisieren([_ang(80, "Mio", "EUR", "Q1/2026"), _ang(80, "Mio", "EUR", "Q4/2025"),
                              _ang(80, "Mio", "EUR", "Q2/2025")], HEUTE)
    assert r["umsatz_art"] == "hochgerechnet"
    assert r["umsatz_zeitraum"] == "Q1/2026"
    assert r["umsatz_mio_eur"] == 320.0
    assert r["umsatz_original"].endswith("(×4)")


def test_normalisieren_einzelnes_quartal_mal_vier(ezb):
    from pipeline import umsatz

    r = umsatz.normalisieren([_ang(50, "Mio", "EUR", "Q3/2026")], HEUTE)
    assert r["umsatz_art"] == "hochgerechnet" and r["umsatz_mio_eur"] == 200.0


def test_normalisieren_jahreswert_schlaegt_quartale(ezb):
    from pipeline import umsatz

    r = umsatz.normalisieren([_ang(10, "Mio", "EUR", "Q1/2026"), _ang(400, "Mio", "EUR", "2024")], HEUTE)
    assert r["umsatz_art"] == "jahr" and r["umsatz_mio_eur"] == 400.0


@pytest.mark.parametrize("angabe", [
    _ang(-1, "Mio", "EUR", "2025"),
    _ang(1, "Million", "EUR", "2025"),
    _ang(1, "Mio", "Euro", "2025"),
    _ang(1, "Mio", "EUR", "2025/Q3"),
    _ang(1, "Mio", "EUR", "2030"),            # Zukunft
    {"betrag": 1},
])
def test_normalisieren_lehnt_unbrauchbare_angaben_ab(ezb, angabe):
    from pipeline import umsatz

    with pytest.raises(ValueError):
        umsatz.normalisieren([angabe], HEUTE)


def test_normalisieren_ohne_angaben_wirft(ezb):
    from pipeline import umsatz

    with pytest.raises(ValueError):
        umsatz.normalisieren([], HEUTE)


# ── ezb_kurs ────────────────────────────────────────────────────────────────────────────────────
def test_ezb_kurs_ruft_ab_und_nutzt_den_cache(ezb):
    from pipeline import umsatz

    aufrufe, kurse = ezb
    kurse[("A.USD.EUR.SP00.A", "2025")] = 1.13

    assert umsatz.ezb_kurs("usd", "2025") == 1.13
    assert umsatz.ezb_kurs("USD", "2025") == 1.13
    assert len(aufrufe) == 1                                  # zweiter Aufruf aus dem Cache
    cache = json.loads(umsatz._cache_pfad().read_text(encoding="utf-8"))
    assert cache == {"USD|2025": 1.13}


def test_ezb_kurs_quartal_nutzt_quartalsreihe(ezb):
    from pipeline import umsatz

    aufrufe, kurse = ezb
    kurse[("Q.GBP.EUR.SP00.A", "2025-Q3")] = 0.86
    assert umsatz.ezb_kurs("GBP", "Q3/2025") == 0.86
    assert "Q.GBP.EUR.SP00.A" in aufrufe[0] and "endPeriod=2025-Q3" in aufrufe[0]


def test_ezb_kurs_rueckfall_auf_tageskurs(ezb):
    from pipeline import umsatz

    aufrufe, kurse = ezb
    kurse[("D.USD.EUR.SP00.A", None)] = 1.17        # Jahres-/Quartalsreihe liefert 404
    assert umsatz.ezb_kurs("USD", "2026") == 1.17
    assert len(aufrufe) == 2
    assert "A.USD.EUR.SP00.A" in aufrufe[0] and "D.USD.EUR.SP00.A" in aufrufe[1]
    assert "lastNObservations=1" in aufrufe[1]


def test_ezb_kurs_rueckfall_landet_nicht_im_cache(ezb):
    """Der Tageskurs ist nur ein Ersatz, bis der Durchschnitt des Zeitraums veröffentlicht ist."""
    from pipeline import umsatz

    aufrufe, kurse = ezb
    kurse[("D.USD.EUR.SP00.A", None)] = 1.17
    assert umsatz.ezb_kurs("USD", "2026") == 1.17
    assert not umsatz._cache_pfad().exists()
    kurse[("A.USD.EUR.SP00.A", "2026")] = 1.15      # später veröffentlicht
    assert umsatz.ezb_kurs("USD", "2026") == 1.15


def test_ezb_kurs_eur_ist_eins_ohne_abruf(ezb):
    from pipeline import umsatz

    aufrufe, _ = ezb
    assert umsatz.ezb_kurs("EUR", "2025") == 1.0
    assert aufrufe == []


def test_ezb_kurs_netzfehler_gibt_runtimeerror(monkeypatch, tmp_path):
    from pipeline import umsatz

    def kaputt(url):
        raise urllib.error.URLError("kein Netz")

    monkeypatch.setattr(umsatz, "_http_get", kaputt)
    monkeypatch.setattr(umsatz, "_cache_pfad", lambda: tmp_path / "ezb.json")
    with pytest.raises(RuntimeError, match="EZB-Kurs"):
        umsatz.ezb_kurs("USD", "2025")


def test_ezb_kurs_unbekannte_waehrung_gibt_runtimeerror(ezb):
    from pipeline import umsatz

    with pytest.raises(RuntimeError, match="nicht gefunden"):
        umsatz.ezb_kurs("XXX", "2025")


# ── Mitarbeiter-Beleg ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("beleg, erwartet", [
    ("51-200", (51, 200)),
    ("51–200", (51, 200)),
    ("1.000+", (1000, None)),
    ("10.001+", (10001, None)),
    ("ca. 80", (80, 80)),
    ("ca. 80 Mitarbeiter", (80, 80)),
    ("1.001-5.000", (1001, 5000)),
    (250, (250, 250)),
    ("", None),
    (None, None),
    ("unbekannt", None),
])
def test_mitarbeiter_spanne(beleg, erwartet):
    from pipeline import umsatz

    assert umsatz.mitarbeiter_spanne(beleg) == erwartet


# ── entscheiden ─────────────────────────────────────────────────────────────────────────────────
def _um(mio, zeitraum="2025", art="jahr"):
    return {"umsatz_mio_eur": mio, "umsatz_zeitraum": zeitraum, "umsatz_art": art}


def _e(ma, um, min_ma=100, min_um=50.0):
    from pipeline import umsatz

    return umsatz.entscheiden(ma, um, min_ma, min_um, HEUTE)["ergebnis"]


# Mitarbeiter-Teil: 500 = erfüllt, 80 = verfehlt, "51-200" = unbekannt. Umsatz-Teil: 80 Mio. erfüllt,
# 10 Mio. verfehlt, None unbekannt. Grenzen 100 und 50 Mio. €.
@pytest.mark.parametrize("ma, um, erwartet", [
    (500, _um(80), "drin"),            # erfüllt / erfüllt
    (500, _um(10), "drin"),            # erfüllt / verfehlt
    (500, None, "drin"),               # erfüllt / unbekannt
    (80, _um(80), "drin"),             # verfehlt / erfüllt
    ("51-200", _um(80), "drin"),       # unbekannt / erfüllt
    (80, _um(10), "raus"),             # verfehlt / verfehlt
    (80, None, "unklar"),              # verfehlt / unbekannt
    ("51-200", _um(10), "unklar"),     # unbekannt / verfehlt
    ("51-200", None, "unklar"),        # unbekannt / unbekannt
    (None, None, "unklar"),
    (None, _um(10), "unklar"),
])
def test_entscheiden_matrix_mit_beiden_grenzen(ma, um, erwartet):
    assert _e(ma, um) == erwartet


def test_entscheiden_hochgerechnet_darunter_ist_unbekannt_und_schliesst_nie_aus():
    assert _e(80, _um(10, "Q3/2026", "hochgerechnet")) == "unklar"      # statt raus
    assert _e(80, _um(80, "Q3/2026", "hochgerechnet")) == "drin"        # darüber zählt es


def test_entscheiden_umsatz_aelter_als_drei_jahre_ist_unbekannt():
    assert _e(80, _um(10, "2022")) == "unklar"                          # 2026 - 2022 = 4 Jahre
    assert _e(80, _um(10, "2023")) == "raus"                            # 3 Jahre zählen noch
    assert _e(500, _um(10, "2022")) == "drin"
    assert _e(80, _um(80, "2020")) == "unklar"                          # zu alt, auch wenn darüber


def test_entscheiden_ttm_zeitraum_wird_nach_dem_endjahr_bewertet():
    assert _e(80, _um(10, "Q2/2025–Q1/2026", "ttm")) == "raus"


@pytest.mark.parametrize("ma, erwartet", [
    (500, "drin"), ("1.000+", "drin"), (100, "drin"),      # Grenze erreicht
    (80, "raus"), ("10-50", "raus"), ("ca. 99", "raus"),   # belegt darunter
    ("51-200", "unklar"), ("101+", "drin"), ("1-100", "unklar"),
    (None, "unklar"), ("", "unklar"),
])
def test_entscheiden_ohne_umsatzgrenze_entspricht_dem_heutigen_verhalten(ma, erwartet):
    # Auch ein vorhandener Umsatz ändert nichts, solange min_umsatz = 0 ist.
    assert _e(ma, None, min_um=0) == erwartet
    assert _e(ma, _um(99999), min_um=0) == erwartet
    assert _e(ma, _um(1), min_um=0) == erwartet


def test_entscheiden_gibt_belege_im_grund():
    from pipeline import umsatz

    raus = umsatz.entscheiden(80, _um(10.5), 100, 50.0, HEUTE)
    assert raus["grund"].startswith("ZU_KLEIN")
    assert "80" in raus["grund"] and "10,5 Mio. €" in raus["grund"] and "2025" in raus["grund"]
    unklar = umsatz.entscheiden("51-200", None, 100, 0, HEUTE)
    assert unklar["grund"].startswith("Firmengröße unklar (")


# ── Speichern, Nachschlagen, Kommandozeile ──────────────────────────────────────────────────────
def _firma(session, name):
    from app.models import Company

    c = Company(name=name)
    session.add(c)
    session.commit()
    session.refresh(c)
    return c.id


def test_speichern_und_nachschlagen(session, ezb):
    from app.models import Company
    from pipeline import umsatz

    cid = _firma(session, "Umsatz Beispiel AG")
    daten = umsatz.normalisieren([_ang(1.2, "Mrd", "EUR", "2025")], HEUTE)
    daten["umsatz_hinweis"] = "Konzern"
    umsatz.speichern(cid, daten, "https://beispiel.example/bericht")

    treffer = umsatz.nachschlagen("  umsatz BEISPIEL ag ")
    assert treffer["company_id"] == cid
    assert treffer["umsatz_mio_eur"] == 1200.0
    assert treffer["umsatz_quelle"] == "https://beispiel.example/bericht"
    assert treffer["umsatz_hinweis"] == "Konzern"
    assert treffer["umsatz_geprueft_am"] == date.today().isoformat()
    session.expire_all()
    assert session.get(Company, cid).umsatz_art == "jahr"


def test_nachschlagen_ohne_firma_oder_ohne_umsatz(session):
    from pipeline import umsatz

    assert umsatz.nachschlagen("Gibt es Nicht GmbH") is None
    _firma(session, "Ohne Umsatz Beispiel AG")
    assert umsatz.nachschlagen("Ohne Umsatz Beispiel AG") is None
    assert umsatz.nachschlagen("") is None


def test_speichern_unbekannte_firma_wirft(session):
    from pipeline import umsatz

    with pytest.raises(ValueError):
        umsatz.speichern(987654321, {"umsatz_mio_eur": 1.0}, "https://beispiel.example")


def test_kommandozeile_erfassen_nachschlagen_entscheiden(session, ezb, tmp_path, capsys):
    from app.models import SuchEinstellung
    from pipeline import umsatz

    cid = _firma(session, "Kommando Beispiel AG")
    datei = tmp_path / "umsatz.json"
    datei.write_text(json.dumps({"angaben": [_ang(500, "Mio", "EUR", "2025")],
                                 "quelle": "https://beispiel.example/ir", "hinweis": "Konzern"}),
                     encoding="utf-8")

    assert umsatz.main(["erfassen", "--company-id", str(cid), "--json", str(datei)]) == 0
    ausgabe = json.loads(capsys.readouterr().out)
    assert ausgabe["umsatz_mio_eur"] == 500.0 and ausgabe["umsatz_hinweis"] == "Konzern"
    assert ausgabe["umsatz_quelle"] == "https://beispiel.example/ir"

    assert umsatz.main(["nachschlagen", "--firma", "kommando beispiel ag"]) == 0
    assert json.loads(capsys.readouterr().out)["umsatz_mio_eur"] == 500.0

    e = session.get(SuchEinstellung, 1) or SuchEinstellung(id=1)
    e.min_mitarbeiter, e.min_umsatz_mio_eur = 100, 200.0
    session.add(e)
    session.commit()
    assert umsatz.main(["entscheiden", "--firma", "Kommando Beispiel AG", "--mitarbeiter", "10-50"]) == 0
    assert json.loads(capsys.readouterr().out)["ergebnis"] == "drin"       # Umsatz 500 ≥ 200

    e.min_umsatz_mio_eur = 0.0
    session.add(e)
    session.commit()
    assert umsatz.main(["entscheiden", "--firma", "Kommando Beispiel AG", "--mitarbeiter", "10-50"]) == 0
    assert json.loads(capsys.readouterr().out)["ergebnis"] == "raus"       # nur Mitarbeiter zählen


def test_kommandozeile_entscheiden_mit_umsatz_aus_der_anzeige(session, ezb, tmp_path, capsys):
    """Eine Umsatzangabe aus der Anzeige hat Vorrang vor dem gespeicherten Wert und wird nicht gespeichert."""
    from app.models import Company, SuchEinstellung
    from pipeline import umsatz

    cid = _firma(session, "Anzeige Beispiel AG")
    e = session.get(SuchEinstellung, 1) or SuchEinstellung(id=1)
    e.min_mitarbeiter, e.min_umsatz_mio_eur = 100, 200.0
    session.add(e)
    session.commit()
    datei = tmp_path / "anzeige.json"
    datei.write_text(json.dumps({"angaben": [_ang(50, "Mio", "EUR", "2025")]}), encoding="utf-8")

    assert umsatz.main(["entscheiden", "--firma", "Anzeige Beispiel AG", "--mitarbeiter", "10-50",
                        "--umsatz-json", str(datei)]) == 0
    assert json.loads(capsys.readouterr().out)["ergebnis"] == "raus"       # beide Grenzen belegt verfehlt
    session.expire_all()
    assert session.get(Company, cid).umsatz_mio_eur is None


def test_kommandozeile_erfassen_ohne_quelle_speichert_nichts(session, ezb, tmp_path, capsys):
    from pipeline import umsatz

    cid = _firma(session, "Ohne Quelle Beispiel AG")
    datei = tmp_path / "u.json"
    datei.write_text(json.dumps({"angaben": [_ang(5, "Mio", "EUR", "2025")]}), encoding="utf-8")

    assert umsatz.main(["erfassen", "--company-id", str(cid), "--json", str(datei)]) == 1
    assert "fehler" in json.loads(capsys.readouterr().out)
    assert umsatz.nachschlagen("Ohne Quelle Beispiel AG") is None


# ── Einstellungen (GET/PATCH, YAML-Kopf) ────────────────────────────────────────────────────────
@pytest.fixture()
def yaml_kopie(tmp_path, monkeypatch):
    """Nie die echte config/suchprofile.yaml beschreiben (Muster test_einstellungen_portale.py)."""
    from pipeline import suchprofil

    pfad = tmp_path / "suchprofile.yaml"
    pfad.write_text(suchprofil.MARKER + "\nportale_technik: {}\n", encoding="utf-8")
    monkeypatch.setattr(suchprofil, "SUCHPROFILE_PATH", pfad)
    return pfad


def _zuruecksetzen(session):
    from app.models import SuchEinstellung

    vorhanden = session.get(SuchEinstellung, 1)
    if vorhanden:
        session.delete(vorhanden)
        session.commit()


def test_get_liefert_min_umsatz_standard_null(session, client, yaml_kopie):
    _zuruecksetzen(session)
    r = client.get("/api/einstellungen")
    assert r.status_code == 200
    assert r.json()["min_umsatz_mio_eur"] == 0


def test_patch_setzt_min_umsatz_und_schreibt_yaml_kopf(session, client, yaml_kopie):
    import yaml
    _zuruecksetzen(session)
    client.get("/api/einstellungen")

    r = client.patch("/api/einstellungen", json={"min_umsatz_mio_eur": 250.5})
    assert r.status_code == 200, r.text
    assert r.json()["min_umsatz_mio_eur"] == 250.5
    assert client.get("/api/einstellungen").json()["min_umsatz_mio_eur"] == 250.5

    text = yaml_kopie.read_text(encoding="utf-8")
    assert yaml.safe_load(text)["min_umsatz_mio_eur"] == 250.5
    zeilen = text.splitlines()
    i_ma = next(i for i, z in enumerate(zeilen) if z.startswith("min_mitarbeiter:"))
    assert zeilen[i_ma + 1] == "min_umsatz_mio_eur: 250.5"      # direkt unter min_mitarbeiter

    # PATCH ohne das Feld lässt den Wert stehen
    client.patch("/api/einstellungen", json={"min_mitarbeiter": 50})
    assert client.get("/api/einstellungen").json()["min_umsatz_mio_eur"] == 250.5


@pytest.mark.parametrize("wert", [-1, -0.1, 1_000_001, "abc", None, True, float("nan")])
def test_patch_lehnt_ungueltigen_min_umsatz_mit_422_ab(session, client, yaml_kopie, wert):
    _zuruecksetzen(session)
    client.get("/api/einstellungen")
    client.patch("/api/einstellungen", json={"min_umsatz_mio_eur": 10})

    r = client.patch("/api/einstellungen", content=json.dumps({"min_umsatz_mio_eur": wert}),
                     headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert client.get("/api/einstellungen").json()["min_umsatz_mio_eur"] == 10     # unverändert


def test_patch_grenzwerte_null_und_eine_million_sind_gueltig(session, client, yaml_kopie):
    _zuruecksetzen(session)
    client.get("/api/einstellungen")
    for wert in (0, 1_000_000):
        r = client.patch("/api/einstellungen", json={"min_umsatz_mio_eur": wert})
        assert r.status_code == 200
        assert r.json()["min_umsatz_mio_eur"] == wert


def test_baue_managed_schreibt_min_umsatz_direkt_unter_min_mitarbeiter():
    from pipeline import suchprofil

    managed = suchprofil.baue_managed(100, {}, [], min_umsatz_mio_eur=75)
    schluessel = list(managed)
    assert managed["min_umsatz_mio_eur"] == 75
    assert schluessel.index("min_umsatz_mio_eur") == schluessel.index("min_mitarbeiter") + 1
    assert suchprofil.baue_managed(100, {}, [])["min_umsatz_mio_eur"] == 0      # Vorgabe 0


def test_seed_aus_yaml_liest_min_umsatz_zurueck(tmp_path):
    from pipeline import suchprofil

    pfad = tmp_path / "s.yaml"
    managed = suchprofil.baue_managed(100, {}, [], min_umsatz_mio_eur=40)
    pfad.write_text(suchprofil.MARKER + "\n", encoding="utf-8")
    suchprofil.schreibe_suchprofile(managed, pfad)
    assert suchprofil.seed_aus_yaml(pfad)["min_umsatz_mio_eur"] == 40

    leer = tmp_path / "leer.yaml"
    leer.write_text(suchprofil.MARKER + "\n", encoding="utf-8")
    assert suchprofil.seed_aus_yaml(leer)["min_umsatz_mio_eur"] == 0


# ── Migration ───────────────────────────────────────────────────────────────────────────────────
def test_alte_db_bekommt_die_neuen_spalten(tmp_path, monkeypatch):
    from sqlmodel import create_engine
    import app.db as db_modul

    db_path = tmp_path / "alt.sqlite"
    monkeypatch.setattr(db_modul, "engine", create_engine(
        f"sqlite:///{db_path}", echo=False, connect_args={"check_same_thread": False}))
    db_modul.init_db()

    conn = sqlite3.connect(str(db_path))
    conn.execute("DROP TABLE company")
    conn.execute("CREATE TABLE company (id INTEGER PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO company (id, name) VALUES (1, 'Alt AG')")
    conn.execute("DROP TABLE sucheinstellung")
    conn.execute("CREATE TABLE sucheinstellung (id INTEGER PRIMARY KEY, min_mitarbeiter INTEGER)")
    conn.execute("INSERT INTO sucheinstellung (id, min_mitarbeiter) VALUES (1, 100)")
    conn.commit()
    conn.close()

    db_modul.init_db()

    conn = sqlite3.connect(str(db_path))
    try:
        firma = {r[1] for r in conn.execute("PRAGMA table_info(company)")}
        einst = {r[1] for r in conn.execute("PRAGMA table_info(sucheinstellung)")}
        wert = conn.execute("SELECT min_umsatz_mio_eur FROM sucheinstellung WHERE id = 1").fetchone()
    finally:
        conn.close()
    assert {"umsatz_mio_eur", "umsatz_zeitraum", "umsatz_art", "umsatz_original", "umsatz_kurs",
            "umsatz_quelle", "umsatz_hinweis", "umsatz_geprueft_am"} <= firma
    assert "min_umsatz_mio_eur" in einst
    assert wert == (0.0,)         # bestehende Zeile bekommt 0 (= aus)
