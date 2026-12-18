"""Postfach-Check: Kurznamen bei Schwesterfirmen und Zuordnung über frühere Kontakte (10.12.2026).

Echtfall: Einladung und Absage kamen über ein Bewerbermanagement mit Sammeladresse, die Antwort des
Nutzers auf die Absage im selben Thread. Die Firma stand
dort nur als Kürzel aus zwei Zeichen, die Recruiterin war als Kontakt an der laufenden Bewerbung
eingetragen. Der Lauf legte trotzdem eine neue Stelle an, die Bewerbung blieb auf „Interview“.

Regeln (Details in `pipeline/gmail_ingest.py`):
  * Mail-Verlauf: Hängen die übrigen Mails des Gmail-Threads an genau einer Stelle, gehört die Mail
    dorthin, auch bei abgeschlossener Bewerbung. Nur in Gesprächen (eine Mail des Threads ist
    ausgehend), nicht in reinen Benachrichtigungs-Threads.
  * Schwesterfirmen: Ein Kürzel aus 2 Zeichen zählt als Namensstamm, 1 Zeichen nie.
  * Frühere Kontakte: Passt die Person auf der Gegenseite (Name oder persönliche Adresse) zu einem
    Kontakt, zählen die laufenden Bewerbungen seiner Firmen. Genau eine (bei Titel: derselben Rolle)
    → Treffer. Sammeladressen zählen nie. Hat die Mail-Firma eine eigene laufende Bewerbung, greift
    die Regel nicht.

Alle Firmen-, Personen- und Stellennamen synthetisch, je Test eigene Namen.
"""
import random
import string
import uuid

import pytest


def _buchstaben(n=8):
    return "".join(random.choices(string.ascii_lowercase, k=n))


def _person():
    """Personenname nur aus Buchstaben, damit `_personen_schluessel` ihn als Person liest."""
    return f"Jörg {_buchstaben().capitalize()}"


def _titel():
    return f"Leitung {_buchstaben().capitalize()} Beispielservices (w/m/x)"


def _firma(session, name):
    from app.models import Company

    comp = Company(name=name)
    session.add(comp)
    session.commit()
    session.refresh(comp)
    return comp


def _stelle(session, comp, titel, status="Interview"):
    from app import normalize as N
    from app.models import Application, Job

    job = Job(company_id=comp.id, company_name=comp.name, title=titel, status=status, portal="LinkedIn",
              found_date="2026-11-13", dedup_key=N.dedup_key(comp.name, titel) + uuid.uuid4().hex[:6])
    session.add(job)
    session.commit()
    session.refresh(job)
    session.add(Application(job_id=job.id, status=status))
    session.commit()
    return job


def _kontakt(session, comp, job, name, email=None):
    from app.models import Contact

    session.add(Contact(company_id=comp.id, job_id=job.id if job else None, name=name, email=email,
                        role="Recruiting / HR"))
    session.commit()


def _mail(*, firma=None, titel=None, kategorie="Absage", status="Absage", von=None, an=None,
          richtung="incoming", kontakt=None, thread=None, am="2026-12-10T12:05:04Z"):
    mid = f"synthetic-kontakt-{uuid.uuid4().hex[:10]}"
    return mid, {
        "gmail_message_id": mid, "gmail_thread_id": thread or mid, "direction": richtung,
        "from_addr": von or "Beispiel <no-reply@ats.example.test>", "to_addr": an or "",
        "subject": "Deine Bewerbung", "snippet": "Vielen Dank für deine Bewerbung.",
        "received_at": am, "category": kategorie,
        "company": firma, "job_title": titel, "job_status": status, "contact": kontakt,
    }


def _zugeordnet(session, mid):
    from sqlmodel import select
    from app.models import Email

    session.expire_all()
    return session.exec(select(Email).where(Email.gmail_message_id == mid)).one()


# Sammeladresse eines Bewerbermanagements. Die echten Domains stehen in `_ADRESSE_SAMMELDOMAIN`; im Test
# eine reservierte Beispiel-Domain, die die Fixture unten an die Liste anhängt. Der Lokalteil sieht
# bewusst persönlich aus: Hier entscheidet allein die Domain.
SAMMEL = "musterwerk@kunde.ats.example"


@pytest.fixture(autouse=True)
def test_sammeldomain(monkeypatch):
    import pipeline.gmail_ingest as gi
    monkeypatch.setattr(gi, "_ADRESSE_SAMMELDOMAIN", gi._ADRESSE_SAMMELDOMAIN | {"ats.example"})


@pytest.fixture
def ohne_volltext(monkeypatch):
    import pipeline.gmail_ingest as gi
    monkeypatch.setattr(gi, "_volltext", lambda _mid: None)   # kein Gmail-Zugriff im Test
    return gi


# ── Kurznamen bei Schwesterfirmen ────────────────────────────────────────────────────────────

def test_kuerzel_aus_zwei_zeichen_findet_die_laufende_bewerbung(session, ohne_volltext):
    """Die Mail nennt nur das Kürzel, eine Firma dieses Namens gibt es schon (ohne Stelle). Die
    Absage landet trotzdem an der laufenden Bewerbung beim Vollnamen, es entsteht keine Stelle."""
    from sqlmodel import select
    from app.models import Application, Company, Job

    kuerzel = random.choice(string.ascii_uppercase) + random.choice(string.digits)
    titel = _titel()
    voll = _firma(session, f"{kuerzel}. {_buchstaben().capitalize()}beratung GmbH")
    stelle = _stelle(session, voll, titel)
    kurz = session.exec(select(Company).where(Company.name == kuerzel)).first() or _firma(session, kuerzel)

    mid, rec = _mail(firma=kuerzel, titel=titel)
    ergebnis = ohne_volltext.ingest_emails([rec])

    mail = _zugeordnet(session, mid)
    assert mail.job_id == stelle.id and mail.company_id == voll.id
    assert session.get(Job, stelle.id).status == "Absage"
    assert session.exec(select(Application).where(Application.job_id == stelle.id)).one().status == "Absage"
    assert session.exec(select(Job).where(Job.company_id == kurz.id)).first() is None
    assert ergebnis["ueber_kontakt"] == 0


def test_ein_einzelnes_zeichen_traegt_nie(session, ohne_volltext):
    """Gegenprobe: Ein Kürzel aus einem Zeichen bleibt ohne Schwesterfirma, wie bisher entsteht eine
    neue Stelle, die laufende Bewerbung bleibt unverändert."""
    from app.models import Job

    kuerzel = random.choice(string.ascii_uppercase)
    titel = _titel()
    voll = _firma(session, f"{kuerzel} {_buchstaben().capitalize()}werk GmbH")
    stelle = _stelle(session, voll, titel)

    mid, rec = _mail(firma=kuerzel, titel=titel)
    ohne_volltext.ingest_emails([rec])

    mail = _zugeordnet(session, mid)
    assert mail.job_id != stelle.id
    assert session.get(Job, stelle.id).status == "Interview"


# ── Frühere Kontakte ─────────────────────────────────────────────────────────────────────────

def test_kontakt_ueber_den_namen_ordnet_die_absage_zu(session, ohne_volltext):
    """Der Kontakt steht als „Nachname, Jörg (Zusatz)“ an der Stelle, die Mail kommt von „Joerg
    Nachname“ über eine Sammeladresse und nennt eine unbekannte Kurzform der Firma, ohne Titel."""
    from sqlmodel import select
    from app.models import Company, Job, Run

    comp = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
    stelle = _stelle(session, comp, _titel())
    person = _person()
    vorname, nachname = person.split()
    _kontakt(session, comp, stelle, f"{nachname}, {vorname} (Recruiting, aus dem Gespräch)")

    unbekannt = f"Kurzform{uuid.uuid4().hex[:8]}"
    mid, rec = _mail(firma=unbekannt, von=f'"Joerg {nachname}" <{SAMMEL}>')
    ergebnis = ohne_volltext.ingest_emails([rec])

    mail = _zugeordnet(session, mid)
    assert mail.job_id == stelle.id and mail.company_id == comp.id
    assert mail.application_id is not None
    assert session.get(Job, stelle.id).status == "Absage"
    assert session.exec(select(Company).where(Company.name == unbekannt)).first() is None
    assert ergebnis["ueber_kontakt"] == 1
    assert "1 über frühere Kontakte zugeordnet" in session.get(Run, ergebnis["run_id"]).summary


def test_kontakt_ueber_die_adresse_ordnet_die_eigene_antwort_zu(session, ohne_volltext):
    """Ausgehende Mail ohne Firma an die persönliche Adresse eines Kontakts: zählt der Empfänger."""
    comp = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
    stelle = _stelle(session, comp, _titel())
    adresse = f"vorname.{_buchstaben()}@musterwerk-example.test"
    _kontakt(session, comp, stelle, "Unbekannt", email=adresse)

    mid, rec = _mail(kategorie="Sonstige", status=None, richtung="outgoing",
                     von="Ich <ich@example.test>", an=f"<{adresse.upper()}>")
    ohne_volltext.ingest_emails([rec])

    assert _zugeordnet(session, mid).job_id == stelle.id


def test_sammeladresse_ordnet_nie_zu(session, ohne_volltext):
    """Die Adresse eines Kontakts ist ein geteiltes Postfach des Bewerbermanagements: Eine Mail einer
    anderen Person von dort bleibt ohne Stelle."""
    from app.models import Job

    comp = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
    stelle = _stelle(session, comp, _titel())
    _kontakt(session, comp, stelle, _person(), email=SAMMEL)

    mid, rec = _mail(von=f'"{_person()}" <{SAMMEL}>')
    ergebnis = ohne_volltext.ingest_emails([rec])

    assert _zugeordnet(session, mid).job_id is None
    assert session.get(Job, stelle.id).status == "Interview"
    assert ergebnis["ueber_kontakt"] == 0


def test_titel_einer_anderen_rolle_bleibt_beim_alten_verhalten(session, ohne_volltext):
    """Nennt die Mail eine andere Rolle, ordnet der Kontakt nicht zu: Wie bisher entsteht eine Stelle
    bei der Mail-Firma, die laufende Bewerbung bleibt unverändert."""
    from app.models import Job

    comp = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
    stelle = _stelle(session, comp, _titel())
    person = _person()
    _kontakt(session, comp, stelle, person)

    mid, rec = _mail(firma=f"Vermittler{uuid.uuid4().hex[:8]}", titel=_titel(), kategorie="Einladung",
                     status="Interview", von=f'"{person}" <{_buchstaben()}@vermittler-example.test>')
    ohne_volltext.ingest_emails([rec])

    mail = _zugeordnet(session, mid)
    assert mail.job_id is not None and mail.job_id != stelle.id
    assert session.get(Job, stelle.id).status == "Interview"


def test_person_mit_zwei_laufenden_bewerbungen_ordnet_nicht_zu(session, ohne_volltext):
    """Steht die Person an zwei Firmen mit laufender Bewerbung, ist sie mehrdeutig: keine Zuordnung."""
    from app.models import Job

    person = _person()
    stellen = []
    for _ in range(2):
        comp = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
        stellen.append(_stelle(session, comp, _titel()))
        _kontakt(session, comp, stellen[-1], person)

    mid, rec = _mail(von=f'"{person}" <{SAMMEL}>')
    ohne_volltext.ingest_emails([rec])

    assert _zugeordnet(session, mid).job_id is None
    assert all(session.get(Job, s.id).status == "Interview" for s in stellen)


def test_abgeschlossene_bewerbung_zaehlt_nicht(session, ohne_volltext):
    """Steht die Stelle des Kontakts schon auf Absage, ordnet die Regel nicht zu."""
    comp = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
    stelle = _stelle(session, comp, _titel(), status="Absage")
    person = _person()
    _kontakt(session, comp, stelle, person)

    mid, rec = _mail(von=f'"{person}" <{SAMMEL}>')
    ohne_volltext.ingest_emails([rec])

    assert _zugeordnet(session, mid).job_id is None


def test_eigene_laufende_bewerbung_der_mail_firma_hat_vorrang(session, ohne_volltext):
    """Hat die Mail-Firma selbst laufende Bewerbungen (hier zwei, ohne Titel nicht entscheidbar),
    greift die Regel nicht, auch wenn die Person woanders als Kontakt steht."""
    from app.models import Job

    eigene = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
    eigene_stellen = [_stelle(session, eigene, _titel()) for _ in range(2)]
    andere = _firma(session, f"Fremdhaus{uuid.uuid4().hex[:8]}")
    fremde_stelle = _stelle(session, andere, _titel())
    person = _person()
    _kontakt(session, andere, fremde_stelle, person)

    mid, rec = _mail(firma=eigene.name, von=f'"{person}" <{SAMMEL}>')
    ohne_volltext.ingest_emails([rec])

    mail = _zugeordnet(session, mid)
    assert mail.job_id is None and mail.company_id == eigene.id
    assert session.get(Job, fremde_stelle.id).status == "Interview"
    assert all(session.get(Job, s.id).status == "Interview" for s in eigene_stellen)


def test_personen_schluessel_und_persoenliche_adresse():
    """Die Bausteine einzeln: Namen ohne Rücksicht auf Umlaute, Reihenfolge und Zusätze;
    Funktionspostfächer und Sammeladressen sind keine Personen."""
    from pipeline.gmail_ingest import _persoenliche_adresse as adr, _personen_schluessel as key

    assert key("Beispielmann, Jörg (HR, aus dem Gespräch)") == key("Joerg Beispielmann") == ("beispielmann", "joerg")
    assert key("Dr. René Muster") == key("Rene Muster")
    assert key("Musterwerk Recruiting Team") is None
    assert key("Erika") is None
    assert adr("Erika.Muster@musterwerk-example.test") == "erika.muster@musterwerk-example.test"
    assert adr("MUSTER.E@beispiel.test") == "muster.e@beispiel.test"
    for sammel in (SAMMEL, "no-reply@kunde.example", "wire-1-jobs@m.beispiel.example",
                   "jobs@musterwerk-example.test", "hr@musterwerk-example.test", "keine-adresse"):
        assert adr(sammel) is None, sammel
    assert adr("vorname.name@clever-ats.example") is not None        # Domain-Suffix, kein Teilstring
    for sammel in ("person@ats.example", "person@tief.kunde.ats.example"):
        assert adr(sammel) is None, sammel


# ── Mail-Verlauf ─────────────────────────────────────────────────────────────────────────────

def test_echtfall_absage_und_eigene_antwort_im_selben_lauf(session, ohne_volltext):
    """Absage unter dem Kürzel, die eigene Antwort im selben Thread und Lauf: Die Absage findet die
    laufende Bewerbung über die Schwesterfirma, die Antwort danach die nun abgeschlossene über den
    Verlauf. Beim Kürzel entsteht keine Stelle."""
    from sqlmodel import select
    from app.models import Company, Job, Run

    kuerzel = random.choice(string.ascii_uppercase) + random.choice(string.digits)
    titel = _titel()
    voll = _firma(session, f"{kuerzel}. {_buchstaben().capitalize()}beratung GmbH")
    stelle = _stelle(session, voll, titel)
    kurz = session.exec(select(Company).where(Company.name == kuerzel)).first() or _firma(session, kuerzel)
    thread = f"synthetic-thread-{uuid.uuid4().hex[:10]}"

    absage, rec_absage = _mail(firma=kuerzel, titel=titel, thread=thread, von=f'"{_person()}" <{SAMMEL}>')
    antwort, rec_antwort = _mail(firma=kuerzel, titel=titel, kategorie="Sonstige", status=None,
                                 richtung="outgoing", thread=thread, am="2026-12-10T12:27:05Z",
                                 von="Ich <ich@example.test>", an=f"<{SAMMEL}>")
    ergebnis = ohne_volltext.ingest_emails([rec_antwort, rec_absage])   # sortiert nach Eingang

    assert _zugeordnet(session, absage).job_id == stelle.id
    assert _zugeordnet(session, antwort).job_id == stelle.id
    assert session.get(Job, stelle.id).status == "Absage"
    assert session.exec(select(Job).where(Job.company_id == kurz.id)).first() is None
    assert ergebnis["im_verlauf"] == 1
    assert "1 über den Mail-Verlauf zugeordnet" in session.get(Run, ergebnis["run_id"]).summary


def test_benachrichtigungs_thread_ohne_eigene_mail_vererbt_nicht(session, ohne_volltext):
    """Zwei eingehende Mails in einem Thread, nur die erste lässt sich zuordnen: Ohne eigene Mail im
    Thread ist er kein Gespräch, die zweite bleibt ohne Stelle. Gegenprobe: eine eigene Mail im selben
    Thread erbt die Stelle."""
    comp = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
    titel = _titel()
    stelle = _stelle(session, comp, titel)
    thread = f"synthetic-thread-{uuid.uuid4().hex[:10]}"

    erste, rec_erste = _mail(firma=comp.name, titel=titel, kategorie="Eingangsbestätigung",
                             status="Interview", thread=thread)
    zweite, rec_zweite = _mail(kategorie="Eingangsbestätigung", status=None, thread=thread,
                               am="2026-12-10T12:06:00Z")
    eigene, rec_eigene = _mail(kategorie="Sonstige", status=None, richtung="outgoing", thread=thread,
                               am="2026-12-10T12:07:00Z", von="Ich <ich@example.test>", an=f"<{SAMMEL}>")
    ohne_volltext.ingest_emails([rec_erste, rec_zweite, rec_eigene])

    assert _zugeordnet(session, erste).job_id == stelle.id
    assert _zugeordnet(session, zweite).job_id is None
    assert _zugeordnet(session, eigene).job_id == stelle.id


def test_verlauf_mit_titel_einer_anderen_rolle_vererbt_nicht(session, ohne_volltext):
    """Nennt die Antwort im Thread eine andere Rolle, erbt sie die Stelle des Threads nicht."""
    comp = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
    titel = _titel()
    stelle = _stelle(session, comp, titel, status="Absage")
    thread = f"synthetic-thread-{uuid.uuid4().hex[:10]}"

    _, rec_erste = _mail(firma=comp.name, titel=titel, thread=thread)
    eigene, rec_eigene = _mail(titel=_titel(), kategorie="Sonstige", status=None, richtung="outgoing",
                               thread=thread, am="2026-12-10T12:07:00Z", von="Ich <ich@example.test>")
    ohne_volltext.ingest_emails([rec_erste, rec_eigene])

    assert _zugeordnet(session, eigene).job_id != stelle.id


def test_verlauf_zu_geloeschter_stelle_vererbt_nicht(session, ohne_volltext):
    """Hängt der Thread nur an einer gelöschten Stelle, bleibt die Mail ohne Stelle."""
    from app.models import Email

    comp = _firma(session, f"Musterwerk{uuid.uuid4().hex[:8]}")
    stelle = _stelle(session, comp, _titel())
    stelle.deleted_at = "2026-12-09T10:00:00"
    session.add(stelle)
    thread = f"synthetic-thread-{uuid.uuid4().hex[:10]}"
    session.add(Email(gmail_message_id=f"synthetic-alt-{uuid.uuid4().hex[:10]}", gmail_thread_id=thread,
                      direction="outgoing", job_id=stelle.id, company_id=comp.id, category="Sonstige"))
    session.commit()

    mid, rec = _mail(kategorie="Sonstige", status=None, thread=thread)
    ohne_volltext.ingest_emails([rec])

    assert _zugeordnet(session, mid).job_id is None
