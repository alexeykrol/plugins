"""Journal of passes through cases on rails: SQLite `<VP_HOME>/cases/passes.sqlite`.

Built and migrated by code (PRAGMA user_version). Tables: `pass` (a job through a case version),
`step_run` (a step closed or refused by its check), `correction` (the person's words, addressed to
the case or to this recording only). The job keeps a copy of its own lines in `<job>/case.json`.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from ..core.paths import vp_home

SCHEMA_VERSION = 1
_MIGRATIONS = {
    1: """
        CREATE TABLE pass (
            id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL,
            case_version TEXT NOT NULL,
            mode TEXT NOT NULL,
            job TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT
        );
        CREATE TABLE step_run (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pass_id TEXT NOT NULL REFERENCES pass(id),
            step TEXT NOT NULL,
            n INTEGER NOT NULL,
            result TEXT NOT NULL,
            check_tool TEXT,
            check_rc INTEGER,
            at TEXT NOT NULL
        );
        CREATE TABLE correction (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pass_id TEXT NOT NULL REFERENCES pass(id),
            case_id TEXT NOT NULL,
            case_version TEXT NOT NULL,
            step TEXT NOT NULL,
            address TEXT NOT NULL CHECK (address IN ('case', 'job')),
            words TEXT NOT NULL,
            at TEXT NOT NULL
        );
        CREATE INDEX step_run_pass ON step_run(pass_id);
        CREATE INDEX correction_pass ON correction(pass_id);
    """,
}


def db_path() -> Path:
    return vp_home() / "cases" / "passes.sqlite"


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    version = con.execute("PRAGMA user_version").fetchone()[0]
    for target in range(version + 1, SCHEMA_VERSION + 1):
        with con:
            con.executescript(_MIGRATIONS[target])
            con.execute(f"PRAGMA user_version = {target}")
    return con


def start_pass(pass_id: str, case_id: str, version: str, mode: str, job: str, at: str) -> None:
    with closing(connect()) as con, con:
        con.execute("INSERT INTO pass (id, case_id, case_version, mode, job, started_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)", (pass_id, case_id, version, mode, job, at))


def finish_pass(pass_id: str, at: str) -> None:
    with closing(connect()) as con, con:
        con.execute("UPDATE pass SET finished_at = ? WHERE id = ?", (at, pass_id))


def add_step_run(pass_id: str, step: str, n: int, result: str, check_tool: str | None,
                 check_rc: int | None, at: str) -> None:
    with closing(connect()) as con, con:
        con.execute("INSERT INTO step_run (pass_id, step, n, result, check_tool, check_rc, at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", (pass_id, step, n, result, check_tool, check_rc, at))


def add_correction(pass_id: str, case_id: str, version: str, step: str, address: str,
                   words: str, at: str) -> None:
    with closing(connect()) as con, con:
        con.execute("INSERT INTO correction (pass_id, case_id, case_version, step, address, words, at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", (pass_id, case_id, version, step, address, words, at))


def passes(case_id: str | None = None) -> list[dict]:
    """Every pass (newest first) with its step runs and corrections."""
    if not db_path().is_file():
        return []
    with closing(connect()) as con:
        query = "SELECT * FROM pass" + (" WHERE case_id = ?" if case_id else "") + \
                " ORDER BY started_at DESC, id"
        rows = [dict(r) for r in con.execute(query, (case_id,) if case_id else ())]
        for row in rows:
            row["steps"] = [dict(r) for r in con.execute(
                "SELECT step, n, result, check_tool, check_rc, at FROM step_run "
                "WHERE pass_id = ? ORDER BY id", (row["id"],))]
            row["corrections"] = [dict(r) for r in con.execute(
                "SELECT step, address, words, case_version, at FROM correction "
                "WHERE pass_id = ? ORDER BY id", (row["id"],))]
    return rows
