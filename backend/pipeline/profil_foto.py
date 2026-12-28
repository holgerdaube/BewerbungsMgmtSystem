"""Foto für den Basis-CV aus dem Profil (P2-98): Typprüfung, Ablage und Auslesen.

Ablage: genau eine Datei `data/profil/foto/foto.jpg` oder `foto.png`. Das Backend hat kein Pillow; Zuschnitt
und Verkleinerung macht die Oberfläche vor dem Hochladen. Hier wird nur geprüft, was ankommt: der Dateityp
an den ersten Bytes (nie am Namen) und die Größe. Das Foto geht nie an die KI und nie in die Coach-Site.

Der Ordner hängt wie `data/cv_basis` an der Projektwurzel (`main._PROJECT_ROOT`), nicht an `BMS_DATA_DIR`:
`/api/artifact` und der Papierkorb lösen Pfade ebenfalls dort auf.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Optional

from app.sprache import tx

ORDNER_REL = "data/profil/foto"
MAX_BYTES = 2 * 1024 * 1024
_ENDUNGEN = ("jpg", "png")


class FotoFehler(ValueError):
    """Meldung für den Nutzer (HTTP 422)."""


def wurzel() -> Path:
    """Projektwurzel, wie sie die Endpunkte kennen. Erst beim Aufruf gelesen, damit Tests sie umbiegen können."""
    from app import main
    return main._PROJECT_ROOT


def typ_erkennen(inhalt: bytes) -> Optional[str]:
    """`jpg` oder `png` nach den ersten Bytes, sonst None. Der Dateiname zählt nicht."""
    if inhalt[:3] == b"\xff\xd8\xff":
        return "jpg"
    if inhalt[:4] == b"\x89PNG":
        return "png"
    return None


def pfad() -> Optional[Path]:
    """Die vorhandene Fotodatei, sonst None. Liegen aus irgendeinem Grund zwei da, gewinnt die neuere."""
    ordner = wurzel() / ORDNER_REL
    kandidaten = [ordner / f"foto.{e}" for e in _ENDUNGEN if (ordner / f"foto.{e}").is_file()]
    return max(kandidaten, key=lambda p: p.stat().st_mtime) if kandidaten else None


def lesen() -> Optional[bytes]:
    p = pfad()
    return p.read_bytes() if p else None


def schreiben(inhalt: bytes, papierkorb: Callable[[str], Optional[str]]) -> Path:
    """Legt das Foto atomar ab. Erst die neue Datei vollständig daneben, dann die alte in den Papierkorb, dann
    tauschen (Reihenfolge wie `main._cv_basis_schreiben`): Bei einem Schreibfehler bleibt das alte Foto liegen.
    Beim Wechsel zwischen JPEG und PNG wandert die Datei des anderen Typs ebenfalls in den Papierkorb."""
    if not inhalt:
        raise FotoFehler(tx("Datei ist leer"))
    endung = typ_erkennen(inhalt)
    if endung is None:
        raise FotoFehler(tx("Das Foto muss eine JPEG- oder PNG-Datei sein."))
    ordner = wurzel() / ORDNER_REL
    ordner.mkdir(parents=True, exist_ok=True)
    ziel = ordner / f"foto.{endung}"
    neu = ordner / f"foto.{endung}.neu"
    try:
        neu.write_bytes(inhalt)
        for e in _ENDUNGEN:
            if (ordner / f"foto.{e}").exists():
                papierkorb(f"{ORDNER_REL}/foto.{e}")
        os.replace(neu, ziel)
    finally:
        if neu.exists():
            neu.unlink()
    return ziel


def entfernen(papierkorb: Callable[[str], Optional[str]]) -> None:
    for e in _ENDUNGEN:
        if (wurzel() / ORDNER_REL / f"foto.{e}").exists():
            papierkorb(f"{ORDNER_REL}/foto.{e}")
