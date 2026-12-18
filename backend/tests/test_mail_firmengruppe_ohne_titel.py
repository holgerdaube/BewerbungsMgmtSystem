"""Mail-Zuordnung ohne Rollentitel über die Firmengruppe (14.12.2026).

Echtfall: Einladung und Terminbestätigung eines Konzerns nannten nur die Gesellschaft („Konzern Region“)
und keine Rolle. Den Konzern kannte das BMS unter mehreren Schreibweisen, die Mail blieb ohne Stelle in
einer neu angelegten Firma, obwohl genau eine Bewerbung bei dem Konzern offen war.

Regel (`gmail_ingest._match_job_in_firmengruppe`): Eine Einladung, Rückfrage oder ein Angebot ohne Titel
landet an der einzigen offenen Bewerbung (Beworben, Interview, Angebot, Keine Rückmeldung) bei der
Mail-Firma und ihren Schwesterfirmen. Eingangsbestätigungen und Absagen nicht.

Alle Firmen-, Personen- und Stellennamen synthetisch. Jeder Test bekommt einen eigenen Namensstamm
(uuid), damit Firmen anderer Tests in derselben Test-DB nie zur Gruppe zählen.
"""
import uuid

import pytest

ROLLE = "Leitung Musterberatung (all genders)"


def _stamm():
    return f"Gruppenwerk{uuid.uuid4().hex[:8]}"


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
            found_date="2026-11-01", dedup_key=f"synthetic|gruppe|{uuid.uuid4().hex}")
    session.add(j)
    session.commit()
    session.refresh(j)
    return j


def _mail(firma, *, kategorie="Einladung", status="Interview", titel=None, richtung="incoming",
          thread=None, am="2026-12-09T08:08:26Z"):
    mid = f"synthetic-gruppe-{uuid.uuid4().hex[:10]}"
    return mid, {
        "gmail_message_id": mid, "gmail_thread_id": thread or mid, "direction": richtung,
        "from_addr": f"{firma} <bewerbung@gruppenwerk-example.test>" if richtung == "incoming"
        else "ich@example.test",
        "to_addr": "ich@example.test" if richtung == "incoming" else "bewerbung@gruppenwerk-example.test",
        "subject": f"{firma} - Einladung zum Vorstellungsgespräch",
        "snippet": "Gerne möchten wir Sie in einem Video Call näher kennenlernen.",
        "received_at": am, "category": kategorie,
        "company": firma if richtung == "incoming" else None, "job_title": titel, "job_status": status,
        "contact": None,
    }


@pytest.fixture
def ohne_volltext(monkeypatch):
    import pipeline.gmail_ingest as gi
    monkeypatch.setattr(gi, "_volltext", lambda _mid: None)   # kein Gmail-Zugriff im Test
    return gi


def _email(session, mid):
    from sqlmodel import select
    from app.models import Email

    session.expire_all()
    return session.exec(select(Email).where(Email.gmail_message_id == mid)).one()


def _firmen_mit_namen(session, name):
    from sqlmodel import select
    from app.models import Company

    return session.exec(select(Company).where(Company.name == name)).all()


# ── Echtfall ────────────────────────────────────────────────────────────────────────────────
def test_echtfall_einladung_ohne_titel_landet_an_der_offenen_bewerbung(session, ohne_volltext):
    """Drei Schreibweisen des Konzerns passen auf den Mail-Namen (Fuzzy-Abgleich mehrdeutig), nur eine
    Stelle ist offen. Einladung, Terminbestätigung und die eigene Antwort im Thread landen dort, die
    Stelle geht auf Interview, und es entsteht keine weitere Firma."""
    from sqlmodel import select
    from app.models import Application, Job

    stamm = _stamm()
    kurz = _firma(session, stamm)
    region = _firma(session, f"{stamm} Nordwest GmbH")
    _firma(session, f"{stamm} Nordwest GmbH (ehem. Altname)")
    offen = _stelle(session, kurz, ROLLE, "Beworben")
    _stelle(session, kurz, "Musterreferent Einkauf (all genders)", "Kein Match")
    _stelle(session, region, "Teamleitung Musterbetrieb (all genders)", "Geparkt")
    _stelle(session, region, ROLLE, "Absage")

    thread = f"synthetic-thread-{uuid.uuid4().hex[:10]}"
    einladung, rec1 = _mail(f"{stamm} Nordwest")
    bestaetigung, rec2 = _mail(f"{stamm} Nordwest", thread=thread, am="2026-12-09T08:10:00Z")
    antwort, rec3 = _mail(f"{stamm} Nordwest", kategorie="Sonstige", status=None, richtung="outgoing",
                          thread=thread, am="2026-12-09T13:13:52Z")
    ergebnis = ohne_volltext.ingest_emails([rec1, rec2, rec3])
    assert ergebnis["in_firmengruppe"] == 2
    assert ergebnis["im_verlauf"] == 1

    for mid in (einladung, bestaetigung, antwort):
        mail = _email(session, mid)
        assert mail.job_id == offen.id and mail.company_id == kurz.id
    assert _firmen_mit_namen(session, f"{stamm} Nordwest") == []
    assert session.get(Job, offen.id).status == "Interview"
    bewerbung = session.exec(select(Application).where(Application.job_id == offen.id)).one()
    assert _email(session, einladung).application_id == bewerbung.id


def _gruppe(session):
    """Konzern unter drei Schreibweisen, auf die der Mail-Name „<Stamm> Nordwest“ gleich gut passt:
    `_fuzzy_find_company` findet keine eindeutige Firma, die Mail erreicht die Gruppen-Regel."""
    stamm = _stamm()
    return (f"{stamm} Nordwest", _firma(session, stamm), _firma(session, f"{stamm} Nordwest GmbH"),
            _firma(session, f"{stamm} Nordwest GmbH (ehem. Altname)"))


@pytest.mark.parametrize("kategorie, status", [("Rückfrage", None), ("Angebot", "Angebot")])
def test_rueckfrage_und_angebot_ohne_titel(session, ohne_volltext, kategorie, status):
    name, _kurz, region, _alt = _gruppe(session)
    offen = _stelle(session, region, ROLLE, "Interview")

    mid, rec = _mail(name, kategorie=kategorie, status=status)
    assert ohne_volltext.ingest_emails([rec])["in_firmengruppe"] == 1

    assert _email(session, mid).job_id == offen.id


def test_keine_rueckmeldung_zaehlt_als_offen(session, ohne_volltext):
    """Eine Einladung nach langer Funkstille ist der typische Fall."""
    name, kurz, region, _alt = _gruppe(session)
    still = _stelle(session, kurz, ROLLE, "Keine Rückmeldung")
    _stelle(session, region, "Assistenz Einkaufsbüro (m/w/d)", "Absage")

    mid, rec = _mail(name)
    ohne_volltext.ingest_emails([rec])

    assert _email(session, mid).job_id == still.id


def test_mail_firma_mit_mehreren_stellen_und_einer_offenen(session, ohne_volltext):
    """Die Mail-Firma ist eindeutig, hat aber mehrere Stellen verschiedener Rollen. `_match_job` ohne
    Titel gibt dann nichts zurück, die Gruppen-Regel nimmt die eine offene."""
    stamm = _stamm()
    firma = _firma(session, stamm)
    offen = _stelle(session, firma, ROLLE, "Beworben")
    _stelle(session, firma, "Musterreferent Einkauf (all genders)", "Kein Match")

    mid, rec = _mail(stamm)
    assert ohne_volltext.ingest_emails([rec])["in_firmengruppe"] == 1

    mail = _email(session, mid)
    assert mail.job_id == offen.id and mail.company_id == firma.id


# ── Grenzen ─────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("zweiter_status", ["Beworben", "Interview", "Keine Rückmeldung"])
def test_zwei_offene_bewerbungen_in_der_gruppe_bleiben_ohne_stelle(session, ohne_volltext, zweiter_status):
    """Auch eine Bewerbung ohne Rückmeldung macht die Gruppe mehrdeutig: Sonst hätte die Regel eine
    Einladung zur still gewordenen Bewerbung an die andere gehängt."""
    from app.models import Job

    name, kurz, region, _alt = _gruppe(session)
    erste = _stelle(session, kurz, ROLLE, "Beworben")
    zweite = _stelle(session, region, "Leitung Musterbetrieb (m/w/d)", zweiter_status)

    mid, rec = _mail(name)
    assert ohne_volltext.ingest_emails([rec])["in_firmengruppe"] == 0

    assert _email(session, mid).job_id is None
    assert session.get(Job, erste.id).status == "Beworben"
    assert session.get(Job, zweite.id).status == zweiter_status


@pytest.mark.parametrize("kategorie, status", [("Eingangsbestätigung", "Beworben"), ("Absage", "Absage"),
                                                ("Sonstige", None)])
def test_eingangsbestaetigung_und_absage_ohne_titel_bleiben_ohne_stelle(session, ohne_volltext,
                                                                       kategorie, status):
    """Beide gehören oft zu einer neuen Bewerbung, die noch nicht im System steht. Eine Absage an der
    falschen Stelle setzte die laufende Bewerbung still auf „Absage“."""
    from app.models import Job

    name, kurz, _region, _alt = _gruppe(session)
    offen = _stelle(session, kurz, ROLLE, "Beworben")

    mid, rec = _mail(name, kategorie=kategorie, status=status)
    ohne_volltext.ingest_emails([rec])

    assert _email(session, mid).job_id is None
    assert session.get(Job, offen.id).status == "Beworben"


def test_mail_mit_fremdem_titel_trifft_die_offene_bewerbung_nicht(session, ohne_volltext):
    """Nennt die Mail eine Rolle, entscheiden Titel und Schwesterfirmen wie bisher."""
    from app.models import Job

    name, kurz, _region, _alt = _gruppe(session)
    offen = _stelle(session, kurz, ROLLE, "Beworben")

    mid, rec = _mail(name, titel="Leitung Musterbetrieb (m/w/d)")
    assert ohne_volltext.ingest_emails([rec])["in_firmengruppe"] == 0

    assert _email(session, mid).job_id not in (None, offen.id)
    assert session.get(Job, offen.id).status == "Beworben"


@pytest.mark.parametrize("status", ["Absage", "Kein Match", "Prüfen", "Geparkt", "Neu"])
def test_ohne_offene_bewerbung_bleibt_die_mail_ohne_stelle(session, ohne_volltext, status):
    from app.models import Job

    name, kurz, _region, _alt = _gruppe(session)
    alt = _stelle(session, kurz, ROLLE, status)

    mid, rec = _mail(name)
    ohne_volltext.ingest_emails([rec])

    assert _email(session, mid).job_id is None
    assert session.get(Job, alt.id).status == status


def test_geloeschte_stelle_zaehlt_nicht(session, ohne_volltext):
    from app.models import Job

    name, kurz, _region, _alt = _gruppe(session)
    weg = _stelle(session, kurz, ROLLE, "Beworben")
    weg.deleted_at = "2026-12-01T10:00:00"
    session.add(weg)
    session.commit()

    mid, rec = _mail(name)
    ohne_volltext.ingest_emails([rec])

    assert _email(session, mid).job_id is None
    assert session.get(Job, weg.id).status == "Beworben"


def test_wort_nur_in_der_mitte_gehoert_nicht_zur_gruppe(session, ohne_volltext):
    """Zwei Firmen tragen den Mail-Namen nur in der Mitte: Der Fuzzy-Abgleich ist mehrdeutig, und keine
    der beiden zählt zur Gruppe."""
    stamm = _stamm()
    fremd = _stelle(session, _firma(session, f"Alpha Management {stamm}"), ROLLE, "Interview")
    _firma(session, f"Beta {stamm} Partner")

    mid, rec = _mail(stamm)
    assert ohne_volltext.ingest_emails([rec])["in_firmengruppe"] == 0

    assert _email(session, mid).job_id is None
    assert fremd.id is not None
