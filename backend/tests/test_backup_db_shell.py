"""scripts/backup_db.sh findet die Datenbank unabhängig von der aufrufenden Shell.

Unter zsh ist BASH_SOURCE leer; früher landete das Skript dann eine Ebene über dem Projekt
und meldete „Live-DB nicht gefunden“. Es startet sich jetzt unter fremden Shells mit bash neu.
"""
from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

_SKRIPT = Path(__file__).resolve().parent.parent.parent / "scripts" / "backup_db.sh"

pytestmark = pytest.mark.skipif(
    sys.platform.startswith("win") or shutil.which("sqlite3") is None or not Path("/bin/bash").exists(),
    reason="braucht /bin/bash und die sqlite3-Kommandozeile",
)


def _probeprojekt(tmp_path: Path) -> Path:
    projekt = tmp_path / "projekt mit leerzeichen"
    (projekt / "scripts").mkdir(parents=True)
    (projekt / "data").mkdir()
    shutil.copy2(_SKRIPT, projekt / "scripts" / "backup_db.sh")
    with sqlite3.connect(projekt / "data" / "bewerbung.sqlite") as db:
        db.execute("CREATE TABLE t (x INTEGER)")
        db.execute("INSERT INTO t VALUES (1)")
    return projekt


@pytest.mark.parametrize("shell", ["bash", "zsh", "sh"])
def test_backup_mit_jeder_shell_im_projektordner(tmp_path, shell):
    if shutil.which(shell) is None:
        pytest.skip(f"{shell} nicht verfügbar")
    projekt = _probeprojekt(tmp_path)
    lauf = subprocess.run([shell, "scripts/backup_db.sh", "--label", shell], cwd=projekt,
                          capture_output=True, text=True, timeout=60)
    assert lauf.returncode == 0, lauf.stderr
    assert len(list((projekt / "data" / "backups").glob(f"bewerbung_backup_*_{shell}.sqlite"))) == 1


def test_backup_mit_zsh_aus_fremdem_ordner(tmp_path):
    if shutil.which("zsh") is None:
        pytest.skip("zsh nicht verfügbar")
    projekt = _probeprojekt(tmp_path)
    fremd = tmp_path / "anderswo"
    fremd.mkdir()
    lauf = subprocess.run(["zsh", str(projekt / "scripts" / "backup_db.sh")], cwd=fremd,
                          capture_output=True, text=True, timeout=60)
    assert lauf.returncode == 0, lauf.stderr
    assert len(list((projekt / "data" / "backups").glob("bewerbung_backup_*.sqlite"))) == 1
    assert not (tmp_path / "data").exists()
