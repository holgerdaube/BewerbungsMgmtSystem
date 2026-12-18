"""Mails zu einer gelöschten Stelle (20.11.2026).

Echtfall: Der Postfach-Lauf hatte zu einer Bewerbung eine eigene „aus Gmail erkannt“-Stelle angelegt.
Der Nutzer führte sie in die echte Stelle zusammen und löschte sie. Die nächste Einladung trug
denselben Firmennamen und Titel. `_match_job` überspringt gelöschte Stellen, also wollte der Ingest
eine neue anlegen. Deren `dedup_key` gehörte aber noch der gelöschten Stelle (Tombstone), und der
P2-3-Rückfall hängte die Einladung samt Statuswechsel und neuer Bewerbung genau dorthin. In der
Oberfläche war sie damit unsichtbar.

Regel: Gehört der Schlüssel einer gelöschten Stelle, bleibt die Mail ohne Stelle (Inbox „Ohne
Stelle“), gezählt als `geloeschte_stelle`. Gehört er einer aktiven Stelle, bleibt es beim P2-3-Rückfall.

Alle Firmen- und Stellennamen synthetisch, je Test ein eigener Name (uuid).
"""
import uuid

import pytest

TITEL = "Leitung Musterbetrieb (w/m/x) - Beispielservices"


def _name(praefix):
    return f"{praefix}{uuid.uuid4().hex[:8]}"


def _firma(session, name):
    from app.models import Company

    comp = Company(name=name)
    session.add(comp)
    session.commit()
    session.refresh(comp)
    return comp


def _mail(firma, kategorie, status, richtung="incoming"):
    mid = f"synthetic-geloescht-{uuid.uuid4().hex[:10]}"
    return mid, {
        "gmail_message_id": mid, "direction": richtung,
        "from_addr": "recruiting@musterwerk-example.test",
        "subject": f"Ihre Bewerbung als {TITEL}", "snippet": "Wir möchten Sie gern kennenlernen.",
        "received_at": "2026-11-20T07:39:00Z", "category": kategorie,
        "company": firma, "job_title": TITEL, "job_status": status,
    }


@pytest.fixture
def ohne_volltext(monkeypatch):
    import pipeline.gmail_ingest as gi
    monkeypatch.setattr(gi, "_volltext", lambda _mid: None)   # kein Gmail-Zugriff im Test
    return gi


def test_mail_zum_schluessel_einer_geloeschten_stelle_bleibt_ohne_stelle(session, ohne_volltext):
    """Einladung und eigene Antwort im selben Lauf: beide ohne Stelle, die gelöschte Stelle bleibt
    unverändert, und es entsteht weder eine Stelle noch eine Bewerbung."""
    from sqlmodel import select
    from app import normalize as N
    from app.models import Application, Email, Job, Run

    comp = _firma(session, _name("Musterwerk"))
    geloescht = Job(company_id=comp.id, company_name=comp.name, title=TITEL, portal="E-Mail",
                    status="Beworben", found_date="2026-11-19",
                    dedup_key=N.dedup_key(comp.name, TITEL), deleted_at="2026-11-19T18:40:00")
    session.add(geloescht)
    session.commit()
    session.refresh(geloescht)

    einladung, rec_ein = _mail(comp.name, "Einladung", "Interview")
    antwort, rec_aus = _mail(comp.name, "Sonstige", None, richtung="outgoing")
    ergebnis = ohne_volltext.ingest_emails([rec_ein, rec_aus])

    session.expire_all()
    for mid in (einladung, antwort):
        mail = session.exec(select(Email).where(Email.gmail_message_id == mid)).one()
        assert mail.job_id is None and mail.application_id is None
        assert mail.company_id == comp.id                    # firmenbezogen in der Inbox
    alt = session.get(Job, geloescht.id)
    assert alt.deleted_at is not None and alt.status == "Beworben"
    assert session.exec(select(Application).where(Application.job_id == geloescht.id)).first() is None
    assert [j.id for j in session.exec(select(Job).where(Job.company_id == comp.id)).all()] == [geloescht.id]
    assert ergebnis["new"] == 2 and ergebnis["mehrdeutig"] == 0
    assert ergebnis["geloeschte_stelle"] == 2
    lauf = session.get(Run, ergebnis["run_id"])
    assert "2 zu gelöschter Stelle (ohne Stelle)" in lauf.summary


def test_schluessel_einer_aktiven_stelle_bleibt_beim_p2_3_rueckfall(session, ohne_volltext):
    """Gegenprobe: Gehört der Schlüssel einer AKTIVEN Stelle, die `_match_job` nicht sieht (hier
    bei einer anderen Firmen-Zeile), ordnet der Ingest die Mail ihr zu wie bisher."""
    from sqlmodel import select
    from app import normalize as N
    from app.models import Application, Email, Job

    mail_firma = _firma(session, _name("Musterwerk"))
    andere = _firma(session, _name("Fremdhaus"))
    besitzer = Job(company_id=andere.id, company_name=andere.name, title=TITEL, status="Beworben",
                   found_date="2026-11-01", dedup_key=N.dedup_key(mail_firma.name, TITEL))
    session.add(besitzer)
    session.commit()
    session.refresh(besitzer)

    mid, rec = _mail(mail_firma.name, "Einladung", "Interview")
    ergebnis = ohne_volltext.ingest_emails([rec])

    session.expire_all()
    mail = session.exec(select(Email).where(Email.gmail_message_id == mid)).one()
    assert mail.job_id == besitzer.id
    assert session.get(Job, besitzer.id).status == "Interview"
    bewerbung = session.exec(select(Application).where(Application.job_id == besitzer.id)).one()
    assert mail.application_id == bewerbung.id
    assert ergebnis["geloeschte_stelle"] == 0


def test_ohne_geloeschte_stelle_bleibt_die_zusammenfassung_gleich(session, ohne_volltext):
    """Der Zusatz in der Lauf-Zusammenfassung erscheint nur, wenn es solche Mails gab."""
    from app.models import Run

    _, rec = _mail(_firma(session, _name("Musterwerk")).name, "Eingangsbestätigung", "Beworben")
    ergebnis = ohne_volltext.ingest_emails([rec])
    assert "gelöschter Stelle" not in session.get(Run, ergebnis["run_id"]).summary
    assert ergebnis["geloeschte_stelle"] == 0
