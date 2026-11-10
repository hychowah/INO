import sqlite3
from datetime import datetime, timedelta

import config
import db
from services import backup


def test_backup_copies_the_database_and_prunes_old_snapshots(test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "backups")
    db.add_topic("Kept in backup")
    old = datetime.now() - timedelta(days=config.BACKUP_RETENTION_DAYS + 1)
    config.BACKUP_DIR.mkdir()
    stale = config.BACKUP_DIR / old.strftime("ino-%Y-%m-%d_%H-%M-%S.db")
    stale.write_bytes(b"")
    unrelated = config.BACKUP_DIR / "notes.txt"
    unrelated.write_text("keep me")

    summary = backup.run_backup_cycle()

    snapshots = list(config.BACKUP_DIR.glob("ino-*.db"))
    assert len(snapshots) == 1 and not stale.exists() and unrelated.exists()
    assert "1 old backup(s) removed" in summary
    with sqlite3.connect(snapshots[0]) as conn:
        assert conn.execute("SELECT title FROM topics").fetchone()[0] == "Kept in backup"


def test_backup_failure_is_reported_not_raised(test_db, tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    monkeypatch.setattr(config, "BACKUP_DIR", blocker)
    assert backup.run_backup_cycle().startswith("Backup failed")
