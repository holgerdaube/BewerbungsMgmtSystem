"""Mail-Zuordnung über Schwesterfirmen (20.11.2026).

Echtfall: Ein Konzern schreibt dieselbe Stelle unter zwei Gesellschaften aus, die Mails seines
Bewerbermanagements nennen nur den Konzernnamen. Den kannte das BMS von einer früheren Mail als
eigene Firma, dort lag die Stelle nicht, und der Postfach-Lauf legte eine dritte Stelle an.

Regel (`gmail_ingest._match_job_bei_schwesterfirmen`): Findet `_match_job` bei der Mail-Firma
nichts, zählt eine laufende Bewerbung (Beworben/Interview/Angebot) derselben Rolle bei einer Firma,
deren bereinigter Name mit dem Mail-Namen beginnt oder umgekehrt.

Alle Firmen- und Stellennamen synthetisch. Jeder Test bekommt einen eigenen Namensstamm (uuid),
damit Firmen anderer Tests in derselben Test-DB nie als Schwesterfirmen zählen.
"""
import uuid

import pytest

ROLLE = "Leitung Musterdienste (w/m/x) - Beispielservices"


def _stamm():
    return f"Konzernwerk{uuid.uuid4().hex[:8]}"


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
            found_date="2026-11-01", dedup_key=f"synthetic|schwester|{uuid.uuid4().hex}")
    session.add(j)
    session.commit()
    session.refresh(j)
    return j


def _mail(firma, titel=ROLLE, kategorie="Eingangsbestätigung", status="Beworben", kontakt=None):
    mid = f"synthetic-schwester-{uuid.uuid4().hex[:10]}"
    return mid, {
        "gmail_message_id": mid, "direction": "incoming",
        "from_addr": "recruiting@konzernwerk-example.test",
        "subject": f"Deine Bewerbung bei {firma} als {titel}",
        "snippet": "Vielen Dank für Deine Bewerbung.",
        "received_at": "2026-11-12T12:55:36Z", "category": kategorie,
        "company": firma, "job_title": titel, "job_status": status,
        "contact": kontakt,
    }


@pytest.fixture
def ohne_volltext(monkeypatch):
    import pipeline.gmail_ingest as gi
    monkeypatch.setattr(gi, "_volltext", lambda _mid: None)   # kein Gmail-Zugriff im Test
    return gi


def _jobs_der_firma(session, comp):
    from sqlmodel import select
    from app.models import Job
    return session.exec(select(Job).where(Job.company_id == comp.id)).all()


# ── Namensstamm ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("a, b, erwartet", [
    ("Konzern X", "Konzern X Deutschland SE", True),          # Zusätze fallen weg
    ("Konzern X", "Konzern X Nordics & Baltics", True),          # Stamm am Anfang
    ("Konzern X Deutschland SE", "Konzern X Nordics & Baltics", True),
    ("Konzern X", "Konzern X, Inc.", True),                   # gleich nach Bereinigung
    ("Vermittler Y", "Vermittler Y (Klient vertraulich)", True),
    ("Beratung", "Alpha Management Beratung", False),         # Wort nur in der Mitte
    ("Software AG", "Alpha Software SE", False),              # Gattungswort nur in der Mitte
    ("Konzern X", "Konzern Xy", False),                       # Wortgrenze, kein Zeichen-Präfix
    ("XY", "XY Werkstatt", True),                             # Kürzel aus 2 Zeichen trägt (10.12.2026)
    ("X", "X Werkstatt", False),                              # ein einzelnes Zeichen trägt nie
])
def test_ist_namensstamm(a, b, erwartet):
    from pipeline.gmail_ingest import _firmen_woerter, _ist_namensstamm

    assert _ist_namensstamm(_firmen_woerter(a), _firmen_woerter(b)) is erwartet
    assert _ist_namensstamm(_firmen_woerter(b), _firmen_woerter(a)) is erwartet


@pytest.mark.parametrize("name, schluessel", [
    ("Konzern X Deutschland SE", "konzernx"),
    ("Beispiel GmbH", "beispiel"),
    ("Firma S.p.A.", "firma"),
    ("SE Group", "segroup"),                                  # nur Zusätze: Rückfall auf den Slug
    ("Taller Ejemplo S.L.", "tallerejemplo"),
])
def test_firma_key_unveraendert_auf_firma_woertern(name, schluessel):
    from app import normalize as N

    assert N.firma_key(name) == schluessel


# ── Gesamter Mail-Durchlauf ─────────────────────────────────────────────────────────────────
def test_echtfall_mail_mit_konzernname_landet_an_der_laufenden_bewerbung(session, ohne_volltext):
    """Die Mail-Firma existiert schon (mit einer anderen Rolle), die Stelle liegt bei einer
    Schwestergesellschaft, eine zweite Schwester hat dieselbe Rolle ohne laufende Bewerbung."""
    from sqlmodel import select
    from app.models import Application, Contact, Email

    stamm = _stamm()
    mail_firma = _firma(session, stamm)
    _stelle(session, mail_firma, "Assistenz Einkaufsbüro (m/w/d)", "Absage")
    region = _firma(session, f"{stamm} Nordics & Baltics")
    land = _firma(session, f"{stamm} Deutschland SE")
    beworben = _stelle(session, region, ROLLE, "Beworben")
    _stelle(session, land, ROLLE, "Geparkt")

    mid, rec = _mail(stamm, kontakt={"name": "Erika Muster", "email": "erika@konzernwerk-example.test",
                                      "role": "Recruiter"})
    ergebnis = ohne_volltext.ingest_emails([rec])
    assert ergebnis["mehrdeutig"] == 0

    session.expire_all()
    mail = session.exec(select(Email).where(Email.gmail_message_id == mid)).one()
    assert mail.job_id == beworben.id
    assert mail.company_id == region.id                       # Firma der Stelle, nicht der Mail-Name
    bewerbung = session.exec(select(Application).where(Application.job_id == beworben.id)).one()
    assert mail.application_id == bewerbung.id
    assert [j.title for j in _jobs_der_firma(session, mail_firma)] == ["Assistenz Einkaufsbüro (m/w/d)"]
    kontakt = session.exec(select(Contact).where(Contact.email == "erika@konzernwerk-example.test")).one()
    assert kontakt.job_id == beworben.id and kontakt.company_id == region.id


def test_unbekannter_konzernname_legt_keine_leere_firma_an(session, ohne_volltext):
    """Vorher: zwei Schwestern → `_fuzzy_find_company` mehrdeutig → neue Firma mit neuer Stelle."""
    from sqlmodel import select
    from app.models import Company, Email

    stamm = _stamm()
    region = _firma(session, f"{stamm} Europe")
    land = _firma(session, f"{stamm} Deutschland SE")
    interview = _stelle(session, region, ROLLE, "Interview")
    _stelle(session, land, "Assistenz Einkaufsbüro (m/w/d)", "Beworben")

    mid, rec = _mail(stamm, kategorie="Einladung", status="Interview")
    ohne_volltext.ingest_emails([rec])

    session.expire_all()
    mail = session.exec(select(Email).where(Email.gmail_message_id == mid)).one()
    assert mail.job_id == interview.id and mail.company_id == region.id
    assert session.exec(select(Company).where(Company.name == stamm)).first() is None


def test_gender_variante_zaehlt_als_dieselbe_rolle(session, ohne_volltext):
    from sqlmodel import select
    from app.models import Email

    stamm = _stamm()
    _firma(session, stamm)
    schwester = _firma(session, f"{stamm} Deutschland GmbH")
    stelle = _stelle(session, schwester, "Leiter Musterbetrieb (m/w/d)", "Beworben")

    mid, rec = _mail(stamm, titel="Leiter Musterbetrieb (w/m/x)")
    ohne_volltext.ingest_emails([rec])

    session.expire_all()
    assert session.exec(select(Email).where(Email.gmail_message_id == mid)).one().job_id == stelle.id


def test_zwei_laufende_schwesterstellen_bleiben_mehrdeutig_ohne_neue_stelle(session, ohne_volltext):
    """Beide Gesellschaften tragen eine laufende Bewerbung auf dieselbe Rolle: die Mail bleibt ohne
    Stelle, und es entsteht keine dritte (Phase-61A-Regel)."""
    from sqlmodel import select
    from app.models import Email

    stamm = _stamm()
    mail_firma = _firma(session, stamm)
    _stelle(session, _firma(session, f"{stamm} Europe"), ROLLE, "Beworben")
    _stelle(session, _firma(session, f"{stamm} Deutschland SE"), ROLLE, "Beworben")

    mid, rec = _mail(stamm)
    ergebnis = ohne_volltext.ingest_emails([rec])
    assert ergebnis["mehrdeutig"] == 1

    session.expire_all()
    mail = session.exec(select(Email).where(Email.gmail_message_id == mid)).one()
    assert mail.job_id is None and mail.company_id == mail_firma.id
    assert _jobs_der_firma(session, mail_firma) == []


@pytest.mark.parametrize("status", ["Absage", "Keine Rückmeldung", "Kein Match", "Prüfen", "Geparkt"])
def test_ohne_laufende_bewerbung_bleibt_es_beim_alten_verhalten(session, ohne_volltext, status):
    """Ein abgeschlossener Vorgänger schluckt keine neue Bewerbung bei einer anderen Gesellschaft, und
    eine nie beworbene Stelle ist kein Beleg — dann entsteht wie bisher eine Stelle bei der Mail-Firma."""
    from sqlmodel import select
    from app.models import Email

    stamm = _stamm()
    mail_firma = _firma(session, stamm)
    alt = _stelle(session, _firma(session, f"{stamm} Deutschland SE"), ROLLE, status)

    mid, rec = _mail(stamm)
    ohne_volltext.ingest_emails([rec])

    session.expire_all()
    mail = session.exec(select(Email).where(Email.gmail_message_id == mid)).one()
    assert mail.job_id != alt.id
    assert [j.id for j in _jobs_der_firma(session, mail_firma)] == [mail.job_id]
    assert session.get(type(alt), alt.id).status == status


def test_wort_nur_in_der_mitte_ist_keine_schwesterfirma(session, ohne_volltext):
    from sqlmodel import select
    from app.models import Email

    stamm = _stamm()
    mail_firma = _firma(session, stamm)
    fremd = _stelle(session, _firma(session, f"Alpha Management {stamm}"), ROLLE, "Interview")

    mid, rec = _mail(stamm)
    ohne_volltext.ingest_emails([rec])

    session.expire_all()
    mail = session.exec(select(Email).where(Email.gmail_message_id == mid)).one()
    assert mail.job_id != fremd.id and mail.company_id == mail_firma.id


def test_andere_rolle_bei_der_schwesterfirma_zaehlt_nicht(session, ohne_volltext):
    """Über Firmengrenzen nur dieselbe Rolle, kein Fuzzy-Titel: „… Operations“ ist eine andere Stelle."""
    from sqlmodel import select
    from app.models import Email

    stamm = _stamm()
    _firma(session, stamm)
    fremd = _stelle(session, _firma(session, f"{stamm} Europe"), "Leitung Vertriebswerk (m/w/d)", "Beworben")

    mid, rec = _mail(stamm, titel="Leitung Vertriebswerk Betrieb (m/w/d)")
    ohne_volltext.ingest_emails([rec])

    session.expire_all()
    assert session.exec(select(Email).where(Email.gmail_message_id == mid)).one().job_id != fremd.id


def test_treffer_bei_der_mail_firma_selbst_geht_vor(session, ohne_volltext):
    """Die Schwesterfirmen zählen erst, wenn die Mail-Firma selbst keinen Kandidaten hat."""
    from sqlmodel import select
    from app.models import Email

    stamm = _stamm()
    eigene = _stelle(session, _firma(session, stamm), ROLLE, "Prüfen")
    _stelle(session, _firma(session, f"{stamm} Europe"), ROLLE, "Beworben")

    mid, rec = _mail(stamm)
    ohne_volltext.ingest_emails([rec])

    session.expire_all()
    assert session.exec(select(Email).where(Email.gmail_message_id == mid)).one().job_id == eigene.id
