"""Daily snapshots of the database file, pruned after BACKUP_RETENTION_DAYS."""

import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import config
from db import core

logger = logging.getLogger(__name__)

_NAME_FORMAT = "ino-%Y-%m-%d_%H-%M-%S.db"


def perform_backup() -> Path:
    """Copy the live database with SQLite's online backup API (safe while in use)."""
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dest = config.BACKUP_DIR / datetime.now().strftime(_NAME_FORMAT)
    with sqlite3.connect(core.DB_PATH) as src, sqlite3.connect(dest) as dst:
        src.backup(dst)
    return dest


def prune_old_backups(now: datetime | None = None) -> int:
    cutoff = (now or datetime.now()) - timedelta(days=config.BACKUP_RETENTION_DAYS)
    removed = 0
    for path in config.BACKUP_DIR.glob("ino-*.db"):
        try:
            taken_at = datetime.strptime(path.name, _NAME_FORMAT)
        except ValueError:
            continue
        if taken_at < cutoff:
            path.unlink()
            removed += 1
    return removed


def run_backup_cycle() -> str:
    """Back up, prune, and return a one-line summary for the user."""
    try:
        dest = perform_backup()
        removed = prune_old_backups()
    except Exception as exc:
        logger.exception("Backup failed")
        return f"Backup failed: {exc}"
    return f"Backup saved: {dest.name} ({removed} old backup(s) removed)."
