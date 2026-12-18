"""Mail-Zuordnung bei Stellentiteln mit vorangestelltem Firmennamen (17.12.2026).

Echtfall: Eine Stelle kam über die Arbeitsagentur als „Konzern X Deutschland GmbH: Rolle (gn)“. Die
Eingangsbestätigung des Bewerbermanagements nannte „Rolle (gn)“ und die Firma nur als „Konzern X“. Der
Postfach-Abgleich fand die laufende Bewerbung nicht und legte eine zweite Stelle an. Unter „Konzern X“
stand außerdem nur eine abgesagte Stelle, an der eine Mail ohne Titel gelandet wäre.

Regeln (`gmail_ingest`):
- Verglichen wird der Titel der Stelle ohne vorangestellten Firmennamen (`N.titel_ohne_firmenvorsatz`).
- Ohne Titel gilt die einzige Stelle der Mail-Firma nicht, wenn sie abgeschlossen ist und die
  Firmengruppe eine andere offene Bewerbung hat.

Alle Firmen- und Stellennamen synthetisch. Jeder Test bekommt einen eigenen Namensstamm (uuid), damit
Firmen anderer Tests in derselben Test-DB nie zur Gruppe zählen.
"""
import uuid

import pytest

ROLLE = "Teamleitung Musterberatung (gn) Daten"


def _stamm():
    return f"Vorsatzwerk{uuid.uuid4().hex[:8]}"


def _firma(session, name):
    from app.models import Company

    comp = Company(name=name)
    session.add(comp)
    session.commit()
    session.refresh(comp)
    return comp


def _stelle(session, comp, titel, status):
    from app.models import Job

    j = Job(company_id=comp.id, company_name=comp.name, title=titel, status=status,
            found_date="2026-12-01", dedup_key=f"synthetic|vorsatz|{uuid.uuid4().hex}")
    session.add(j)
    session.commit()
    session.refresh(j)
    return j


def _mail(firma, *, kategorie="Eingangsbestätigung", status="Beworben", titel=None):
    mid = f"synthetic-vorsatz-{uuid.uuid4().hex[:10]}"
    return mid, {
        "gmail_message_id": mid, "gmail_thread_id": mid, "direction": "incoming",
        "from_addr": f"{firma} <autoreply@vorsatzwerk-example.test>", "to_addr": "ich@example.test",
        "subject": f"Vielen Dank für deine Bewerbung bei {firma}!",
        "snippet": "Wir haben deine Unterlagen erhalten.",
        "received_at": "2026-12-13T06:24:00Z", "category": kategorie,
        "company": firma, "job_title": titel, "job_status": status, "contact": None,
    }


@pytest.fixture
def gi(monkeypatch):
    import pipeline.gmail_ingest as modul
    monkeypatch.setattr(modul, "_volltext", lambda _mid: None)   # kein Gmail-Zugriff im Test
    return modul


def _email(session, mid):
    from sqlmodel import select
    from app.models import Email

    session.expire_all()
    return session.exec(select(Email).where(Email.gmail_message_id == mid)).one()


def _stellen_der_firma(session, comp):
    from sqlmodel import select
    from app.models import Job

    session.expire_all()
    return session.exec(select(Job).where(Job.company_id == comp.id)).all()


def _konzern(session, status_kurzform="Absage"):
    """Konzern unter Kurzform und Landesgesellschaft. Die laufende Bewerbung steht mit Firmenvorsatz
    im Titel bei der Landesgesellschaft (andere Großschreibung als im Firmennamen, wie im Echtfall),
    unter der Kurzform steht eine andere Rolle."""
    stamm = _stamm()
    land = _firma(session, f"{stamm.upper()} Deutschland GmbH")
    kurz = _firma(session, stamm)
    laufend = _stelle(session, land, f"{stamm} Deutschland GmbH: {ROLLE}", "Beworben")
    andere = _stelle(session, kurz, "Leitung Musterbetrieb DACH", status_kurzform)
    return stamm, land, kurz, laufend, andere


# ── Titel ohne Firmenvorsatz (normalize) ──────────────────────────────────────────────────────
@pytest.mark.parametrize("titel, firma, erwartet", [
    ("Muster Deutschland GmbH: Leitung Vertrieb (gn)", "MUSTER Deutschland GmbH", "Leitung Vertrieb (gn)"),
    ("Muster SE: Head of Data (w/m/x)", "Muster Deutschland SE", "Head of Data (w/m/x)"),
    ("Beispiel Data Deutschland SE: Lead Delivery", "Beispiel Data Deutschland SE", "Lead Delivery"),
])
def test_vorsatz_der_eigenen_firma_faellt_weg(titel, firma, erwartet):
    from app import normalize as N

    assert N.titel_ohne_firmenvorsatz(titel, firma) == erwartet


@pytest.mark.parametrize("titel, firma", [
    ("Bereichsleitung: Vertrieb Nord", "Plattform Beispiel"),     # Doppelpunkt im Titel selbst
    ("Muster Consulting: Leitung Vertrieb", "Muster"),             # andere Firma (Namenszusatz zählt)
    ("Muster GmbH: ", "Muster GmbH"),                               # nach dem Vorsatz bleibt nichts
    ("GmbH: Leitung Vertrieb", "GmbH"),                             # Vorsatz nur aus Zusätzen
    ("Muster GmbH - Leitung Vertrieb", "Muster GmbH"),              # anderer Trenner
    ("Leitung Vertrieb", "Muster GmbH"),
])
def test_anderer_titel_bleibt_unveraendert(titel, firma):
    from app import normalize as N

    assert N.titel_ohne_firmenvorsatz(titel, firma) == titel


def test_leerer_titel():
    from app import normalize as N

    assert N.titel_ohne_firmenvorsatz(None, "Muster GmbH") == ""


# ── Echtfall ──────────────────────────────────────────────────────────────────────────────────
def test_echtfall_bestaetigung_mit_titel_findet_die_stelle_mit_vorsatz(session, gi):
    """Die Mail nennt die Kurzform und die Rolle ohne Vorsatz. Sie landet über die Schwesterfirma an der
    laufenden Bewerbung, und es entsteht keine zweite Stelle."""
    from app.models import Job

    stamm, land, kurz, laufend, andere = _konzern(session)

    mid, rec = _mail(stamm, titel=ROLLE)
    gi.ingest_emails([rec])

    mail = _email(session, mid)
    assert mail.job_id == laufend.id and mail.company_id == land.id
    assert [j.id for j in _stellen_der_firma(session, kurz)] == [andere.id]
    assert session.get(Job, andere.id).status == "Absage"


def test_mail_mit_vollem_firmennamen_trifft_die_stelle_direkt(session, gi):
    stamm, land, _kurz, laufend, _andere = _konzern(session)
    _stelle(session, land, f"{stamm} Deutschland GmbH: Leitung Musterbetrieb Nord", "Kein Match")

    mid, rec = _mail(land.name, kategorie="Einladung", status="Interview", titel=ROLLE)
    gi.ingest_emails([rec])

    assert _email(session, mid).job_id == laufend.id
    assert len(_stellen_der_firma(session, land)) == 2


def test_zwilling_mit_und_ohne_vorsatz(session, gi):
    """Dieselbe Rolle steht zweimal bei der Firma, einmal mit Vorsatz (beworben), einmal ohne (aussortiert).
    Beide sind Zwillinge, die Mail landet an der laufenden Bewerbung statt am Titel-Treffer ohne Vorsatz."""
    stamm = _stamm()
    firma = _firma(session, f"{stamm} GmbH")
    laufend = _stelle(session, firma, f"{stamm} GmbH: {ROLLE}", "Beworben")
    _stelle(session, firma, ROLLE, "Kein Match")

    mid, rec = _mail(firma.name, kategorie="Einladung", status="Interview", titel=ROLLE)
    gi.ingest_emails([rec])

    assert _email(session, mid).job_id == laufend.id


def test_volltext_findet_den_titel_ohne_vorsatz(session, monkeypatch):
    import pipeline.gmail_ingest as modul

    stamm = _stamm()
    firma = _firma(session, f"{stamm} GmbH")
    laufend = _stelle(session, firma, f"{stamm} GmbH: {ROLLE}", "Beworben")
    _stelle(session, firma, "Leitung Musterbetrieb DACH", "Beworben")
    monkeypatch.setattr(modul, "_volltext", lambda _mid: (
        f"Hallo, vielen Dank für deine Bewerbung als {ROLLE}. Leider müssen wir dir mitteilen ..."))

    mid, rec = _mail(firma.name, kategorie="Absage", status="Absage")
    modul.ingest_emails([rec])

    assert _email(session, mid).job_id == laufend.id


# ── Ohne Titel: einzige Stelle der Mail-Firma schon abgeschlossen ─────────────────────────────
@pytest.mark.parametrize("abgeschlossen", ["Absage", "Nicht verfügbar", "Kein Match", "Beirat abgelehnt"])
def test_einladung_ohne_titel_geht_an_die_offene_bewerbung_der_gruppe(session, gi, abgeschlossen):
    from app.models import Job

    stamm, _land, _kurz, laufend, andere = _konzern(session, abgeschlossen)

    mid, rec = _mail(stamm, kategorie="Einladung", status="Interview")
    assert gi.ingest_emails([rec])["in_firmengruppe"] == 1

    assert _email(session, mid).job_id == laufend.id
    assert session.get(Job, laufend.id).status == "Interview"
    assert session.get(Job, andere.id).status == abgeschlossen


def test_absage_ohne_titel_bleibt_ohne_stelle(session, gi):
    """Die abgesagte Stelle ist nicht mehr eindeutig, die Firmengruppe gilt für Absagen nicht: Die Mail
    wartet in der Inbox, keine Bewerbung ändert still ihren Status."""
    from app.models import Job

    stamm, _land, kurz, laufend, andere = _konzern(session)

    mid, rec = _mail(stamm, kategorie="Absage", status="Absage")
    gi.ingest_emails([rec])

    mail = _email(session, mid)
    assert mail.job_id is None and mail.company_id == kurz.id
    assert session.get(Job, laufend.id).status == "Beworben"
    assert session.get(Job, andere.id).status == "Absage"


def test_abgeschlossene_einzige_stelle_ohne_offene_bewerbung_bleibt_ziel(session, gi):
    """Ohne andere offene Bewerbung in der Gruppe bleibt es wie bisher: z. B. die Antwort auf eine Nachfrage
    nach einer Absage."""
    stamm = _stamm()
    firma = _firma(session, stamm)
    abgesagt = _stelle(session, firma, ROLLE, "Absage")
    _stelle(session, _firma(session, f"{stamm} Deutschland GmbH"), "Leitung Musterbetrieb DACH", "Absage")

    mid, rec = _mail(stamm, kategorie="Absage", status="Absage")
    gi.ingest_emails([rec])

    assert _email(session, mid).job_id == abgesagt.id


@pytest.mark.parametrize("vor_der_bewerbung", ["Neu", "Prüfen", "Geparkt"])
def test_einzige_stelle_vor_der_bewerbung_bleibt_ziel(session, gi, vor_der_bewerbung):
    """Fall aus der Messung: Der Nutzer hatte sich beworben, die Stelle stand noch auf „Prüfen“. Die
    Eingangsbestätigung gehört dorthin, auch wenn bei der Schwesterfirma eine andere Bewerbung läuft."""
    from app.models import Job

    stamm, _land, _kurz, laufend, andere = _konzern(session, vor_der_bewerbung)

    mid, rec = _mail(stamm)
    gi.ingest_emails([rec])

    assert _email(session, mid).job_id == andere.id
    assert session.get(Job, laufend.id).status == "Beworben"


def test_geloeschte_offene_bewerbung_zaehlt_nicht(session, gi):
    stamm, _land, _kurz, laufend, andere = _konzern(session)
    laufend.deleted_at = "2026-12-14T10:00:00"
    session.add(laufend)
    session.commit()

    mid, rec = _mail(stamm, kategorie="Absage", status="Absage")
    gi.ingest_emails([rec])

    assert _email(session, mid).job_id == andere.id
