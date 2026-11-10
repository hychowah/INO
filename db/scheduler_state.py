"""When each periodic job last ran, so weekly jobs survive restarts."""

from db.core import execute, query_one


def get_last_run(job_name: str) -> str | None:
    row = query_one("SELECT last_run_at FROM scheduler_state WHERE job_name = ?", (job_name,))
    return row["last_run_at"] if row else None


def set_last_run(job_name: str, last_run_at: str) -> None:
    execute(
        "INSERT INTO scheduler_state (job_name, last_run_at) VALUES (?, ?) "
        "ON CONFLICT(job_name) DO UPDATE SET last_run_at = excluded.last_run_at",
        (job_name, last_run_at),
    )
