"""`pipeline.mail_alerts.fetch` über beide Mail-Wege.

Anlass (öffentliche Fehlermeldung 1, 23.12.2026): `fetch` suchte über die Fassade, lud den Volltext
aber direkt über die Gmail-Schnittstelle. Mit einem IMAP-Postfach brach die Mail-Jobsuche deshalb ab
(„gmail_token.json fehlt“), obwohl die Suche Treffer hatte. Kein Netz: IMAP über das Fake aus
`test_imap_search_get`, Gmail über ersetzte `_creds`/`_client`/`_get`.
"""
import ast
import base64
import contextlib
import json
from email.message import EmailMessage
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import AlertMail
from pipeline import gmail_client, imap_mail, mail_alerts
from tests.test_imap_search_get import _FakeImapSearch

HTML = ('<p>Neue Stellen für Sie: Straßenbahnfahrer</p>'
        '<a href="https://www.linkedin.com/comm/jobs/view/4711/?trk=abc&amp;refId=x">Fahrer (m/w/d)</a>'
        '<a href="https://www.linkedin.com/comm/jobs/view/4712/?trk=abc">Disponent</a>'
        '<a href="mailto:hilfe@example.org">Hilfe</a>')
LINKS = ["https://www.linkedin.com/jobs/view/4711/", "https://www.linkedin.com/jobs/view/4712/"]


def _alert(mid, betreff="2 neue Stellen", von="LinkedIn <jobalerts-noreply@linkedin.com>", charset="utf-8"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = von, "ich@example.org", betreff
    m["Date"], m["Message-ID"] = "Tue, 22 Dec 2026 07:00:00 +0100", mid
    m.set_content("Neue Stellen für Sie: Straßenbahnfahrer, Disponent", charset=charset)
    m.add_alternative(HTML, subtype="html", charset=charset)
    return m.as_bytes()


@pytest.fixture()
def alerts(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.sqlite'}")
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(mail_alerts, "engine", engine)
    monkeypatch.setattr(mail_alerts, "init_db", lambda: None)
    monkeypatch.setattr(mail_alerts, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(mail_alerts, "OUT_DIR", tmp_path / "data" / "mail_alerts")
    monkeypatch.setattr(mail_alerts, "_load_config", lambda: {
        "absender": ["jobalerts-noreply@linkedin.com"],
        "betreff_zusatz": {"from": "newsletters-noreply@linkedin.com", "muster": ["stelle"]}})
    monkeypatch.setattr(imap_mail, "SETTINGS_FILE", tmp_path / "mail_settings.json")
    return tmp_path


@pytest.fixture()
def imap(alerts, monkeypatch):
    """IMAP-Postfach; jeder Griff zur Gmail-Schnittstelle wäre ein Fehler. Zählt die Verbindungen."""
    imap_mail.save_settings({"provider": "imap", "host": "imap.example.org", "port": 993,
                             "username": "ich@example.org", "password": "x"})

    def verboten(*_a, **_k):
        raise AssertionError("Gmail-Schnittstelle trotz IMAP aufgerufen")
    for name in ("_creds", "_client", "_get"):
        monkeypatch.setattr(gmail_client, name, verboten)
    fake = _FakeImapSearch({})
    fake.verbindungen = 0

    def verbinden(_host, _port):
        fake.verbindungen += 1
        return fake
    monkeypatch.setattr(imap_mail.imaplib, "IMAP4_SSL", verbinden)
    return fake


def _datei(tmp_path, ergebnis):
    return json.loads((tmp_path / ergebnis["datei"]).read_text(encoding="utf-8"))


def _zeilen():
    with Session(mail_alerts.engine) as s:
        return {r.gmail_message_id: r.processed_at for r in s.exec(select(AlertMail)).all()}


def test_imap_liefert_text_und_links(alerts, imap):
    imap.entries = {"1": _alert("<a1@example.org>"), "2": _alert("<a2@example.org>", charset="iso-8859-1"),
                    "3": _alert("<privat@example.org>", von="Oma <oma@example.org>")}
    out = mail_alerts.fetch(2, 30)

    assert {k: out[k] for k in ("neu", "offen", "uebersprungen")} == {"neu": 2, "offen": 2, "uebersprungen": 0}
    mails = _datei(alerts, out)
    assert {m["gmail_message_id"] for m in mails} == {"<a1@example.org>", "<a2@example.org>"}
    for m in mails:
        assert [link["url"] for link in m["links"]] == LINKS
        assert m["links"][0]["text"] == "Fahrer (m/w/d)"
        assert "Straßenbahnfahrer" in m["body_text"] and "<" not in m["body_text"]
        assert m["received_at"] == "2026-12-22T06:00:00Z"
    assert all(readonly for _box, readonly in imap.select_calls)
    assert imap.verbindungen == 3      # zwei Suchen, dann EINE Verbindung für alle Volltexte


def test_imap_einmal_schutz(alerts, imap):
    imap.entries = {"1": _alert("<a1@example.org>"), "2": _alert("<a2@example.org>")}
    mail_alerts.fetch(2, 30)
    mail_alerts.done("<a1@example.org>", 2)

    out = mail_alerts.fetch(2, 30)     # a2 blieb offen und kommt wieder, a1 nicht
    assert {k: out[k] for k in ("neu", "offen", "uebersprungen")} == {"neu": 0, "offen": 1, "uebersprungen": 1}
    assert [m["gmail_message_id"] for m in _datei(alerts, out)] == ["<a2@example.org>"]

    mail_alerts.done("<a2@example.org>", 0)
    vorher = imap.verbindungen
    assert mail_alerts.fetch(2, 30) == {"neu": 0, "offen": 0, "uebersprungen": 2, "datei": None}
    assert imap.verbindungen == vorher + 2      # nur die Suchen, kein leerer Volltext-Abruf


def test_imap_verschwundene_mail_stoppt_den_lauf_nicht(alerts, imap, monkeypatch, capsys):
    imap.entries = {"1": _alert("<weg@example.org>"), "2": _alert("<da@example.org>")}
    echt = imap_mail._find_uid_by_message_id
    monkeypatch.setattr(imap_mail, "_find_uid_by_message_id",
                        lambda i, mid: None if "weg@" in mid else echt(i, mid))
    out = mail_alerts.fetch(2, 30)
    assert out["neu"] == out["offen"] == 1
    assert list(_zeilen()) == ["<da@example.org>"]     # die fehlende Mail gilt nicht als eingesammelt
    assert "weg@example.org" in capsys.readouterr().err


def test_betreff_zusatz_nur_mit_muster(alerts, imap):
    news = "LinkedIn <newsletters-noreply@linkedin.com>"
    imap.entries = {"1": _alert("<n1@example.org>", "Neue Stelle für Sie", von=news),
                    "2": _alert("<n2@example.org>", "Lesetipps der Woche", von=news)}
    assert [m["gmail_message_id"] for m in _datei(alerts, mail_alerts.fetch(2, 30))] == ["<n1@example.org>"]


def test_gmail_weg_liefert_dasselbe(alerts, monkeypatch):
    def teil(mime, text, charset):
        return {"mimeType": mime, "headers": [{"name": "Content-Type", "value": f"{mime}; charset={charset}"}],
                "body": {"data": base64.urlsafe_b64encode(text.encode(charset)).decode()}}
    kopf = [{"name": "From", "value": "LinkedIn <jobalerts-noreply@linkedin.com>"},
            {"name": "Subject", "value": "2 neue Stellen"}]
    voll = {"id": "18c0ffee", "threadId": "t1", "internalDate": "1797919200000",
            "payload": {"mimeType": "multipart/alternative", "headers": kopf, "parts": [
                teil("text/plain", "Neue Stellen für Sie: Straßenbahnfahrer, Disponent", "iso-8859-1"),
                teil("text/html", HTML, "iso-8859-1")]}}

    def get(_cl, path, **params):
        if path == "/profile":
            return {"emailAddress": "ich@example.org"}
        if path == "/messages":
            return {"messages": [{"id": "18c0ffee"}] if "jobalerts" in params["q"] else []}
        return voll
    monkeypatch.setattr(gmail_client, "_creds", lambda: None)
    monkeypatch.setattr(gmail_client, "_client", lambda _c: contextlib.nullcontext())
    monkeypatch.setattr(gmail_client, "_get", get)

    out = mail_alerts.fetch(2, 30)
    assert out["neu"] == out["offen"] == 1
    mail, = _datei(alerts, out)
    assert mail["gmail_message_id"] == "18c0ffee"
    assert [link["url"] for link in mail["links"]] == LINKS
    assert "Straßenbahnfahrer" in mail["body_text"]


# ── Wächter ─────────────────────────────────────────────────────────────────────────────
def test_niemand_umgeht_die_weiche():
    """`_creds`/`_client`/`_get` sprechen nur mit Gmail. Außerhalb des Clients darf sie einzig der
    Verbindungstest der Einstellungen benutzen, dort im Gmail-Zweig."""
    backend = Path(__file__).resolve().parent.parent
    treffer = set()
    for ordner in ("app", "pipeline"):
        for datei in (backend / ordner).rglob("*.py"):
            for k in ast.walk(ast.parse(datei.read_text(encoding="utf-8"))):
                if (isinstance(k, ast.Attribute) and k.attr in ("_creds", "_client", "_get")
                        and isinstance(k.value, ast.Name) and k.value.id == "gmail_client"):
                    treffer.add(datei.relative_to(backend).as_posix())
    assert treffer == {"app/routes_mail_settings.py"}


def test_skills_setzen_die_mail_kennung_in_anfuehrungszeichen():
    """IMAP-Kennungen enthalten spitze Klammern; ohne Anführungszeichen liest die Shell sie als Umleitung."""
    skills = Path(__file__).resolve().parents[2] / ".claude" / "skills"
    aufrufe = ("mail_alerts done ", "gmail_client get ", "--in-reply-to ")
    gesehen, falsch = 0, []
    for datei in skills.glob("*/SKILL.md"):
        for nr, zeile in enumerate(datei.read_text(encoding="utf-8").splitlines(), start=1):
            for a in aufrufe:
                if a + "<" in zeile:
                    falsch.append(f"{datei.parent.name}:{nr}")
                gesehen += a + "'<gmail_message_id>'" in zeile
    assert falsch == []
    assert gesehen == 4
