"""Copy complete creator sessions from SQLite into eval results."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agent.utils.db import DB_PATH
from evals.schema import (
    CREATOR_FOLDERS,
    CREATOR_KINDS,
    DATASET_COLUMNS,
    EVALS_ROOT,
    RESULT_COLUMNS,
)


def _open_database() -> sqlite3.Connection:
    """Open the app database read-only.

    Returns:
        SQLite connection with named-column access.

    Raises:
        FileNotFoundError: If the app database does not exist.
        sqlite3.Error: If SQLite cannot open the database.
    """
    path = Path(DB_PATH).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"No se encontró la base de datos: {path}")
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _read_dataset(path: Path) -> list[dict[str, str]]:
    """Read case definitions and verify the columns used by this command.

    Args:
        path: Dataset CSV for one creator.

    Returns:
        Dataset rows in file order.

    Raises:
        OSError: If the dataset cannot be read.
        csv.Error: If the CSV is malformed.
        ValueError: If the header is missing required columns.
    """
    with path.open("r", encoding="utf-8-sig", newline="") as dataset_file:
        reader = csv.DictReader(dataset_file)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: falta la fila de encabezados.")
        missing = set(DATASET_COLUMNS).difference(reader.fieldnames)
        if missing:
            raise ValueError(
                f"{path}: faltan columnas: {', '.join(sorted(missing))}."
            )
        return list(reader)


def _read_existing_results(path: Path) -> tuple[set[tuple[str, str]], bool]:
    """Read previously captured case/session pairs to prevent duplicate imports.

    Args:
        path: Results CSV for one creator.

    Returns:
        Existing ``(case_id, session_id)`` pairs and whether the file exists.

    Raises:
        OSError: If the results file cannot be read.
        csv.Error: If the CSV is malformed.
        ValueError: If an existing results file has an incompatible header.
    """
    if not path.exists():
        return set(), False
    with path.open("r", encoding="utf-8-sig", newline="") as results_file:
        reader = csv.DictReader(results_file)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: falta la fila de encabezados.")
        missing = set(RESULT_COLUMNS).difference(reader.fieldnames)
        if missing:
            raise ValueError(
                f"{path}: faltan columnas: {', '.join(sorted(missing))}."
            )
        existing = {
            ((row.get("case_id") or "").strip(), (row.get("session_id") or "").strip())
            for row in reader
        }
    return existing, True


def _load_trace(
    connection: sqlite3.Connection,
    session_id: str,
    expected_kind: str,
) -> list[dict[str, Any]]:
    """Load every stored row for a creator ID, without filtering or reordering.

    Args:
        connection: Read-only connection to the app database.
        session_id: Creator conversation ID entered in the dataset.
        expected_kind: Singular creator kind expected by the dataset folder.

    Returns:
        All database rows in insertion order, including all turns, steps,
        tool calls, results, and bookkeeping rows.

    Raises:
        LookupError: If the ID is absent or belongs to another creator kind.
        sqlite3.Error: If the database query fails.
    """
    raw_rows = connection.execute(
        "SELECT * FROM creators WHERE creator_id = ? ORDER BY id",
        (session_id,),
    ).fetchall()
    if not raw_rows:
        raise LookupError(f"No hay filas en creators para la sesión {session_id}.")

    rows = [dict(row) for row in raw_rows]
    kinds = {row["kind"] for row in rows}
    if kinds != {expected_kind}:
        actual = ", ".join(sorted(str(kind) for kind in kinds))
        raise LookupError(
            f"La sesión {session_id} tiene kind={actual}; "
            f"el dataset espera kind={expected_kind}."
        )
    return rows


def _unique_values(rows: list[dict[str, Any]], column: str) -> str:
    """Collect distinct non-empty provider/model values in database order.

    Args:
        rows: Ordered database rows for one creator session.
        column: Database column to collect.

    Returns:
        Distinct values separated by semicolons.
    """
    values = dict.fromkeys(
        str(row[column])
        for row in rows
        if row.get(column) is not None and str(row[column]).strip()
    )
    return "; ".join(values)


def _case_use(row: dict[str, str]) -> str:
    """Build the case-use input stored with each captured run.

    Args:
        row: Dataset row.

    Returns:
        Title, preconditions, and the exact request from the case.
    """
    return (
        f"Título: {row['title']}\n"
        f"Precondiciones: {row['preconditions']}\n"
        f"Solicitud del caso:\n{row['user_request']}"
    )


def _append_result(path: Path, result: dict[str, str], create_header: bool) -> None:
    """Append one captured run without changing prior evaluations.

    Args:
        path: Results CSV.
        result: Complete result row.
        create_header: Whether the file needs its header.

    Returns:
        None.

    Raises:
        OSError: If the result cannot be written.
        csv.Error: If CSV serialization fails.
    """
    mode = "w" if create_header else "a"
    with path.open(mode, encoding="utf-8-sig" if create_header else "utf-8", newline="") as results_file:
        writer = csv.DictWriter(
            results_file,
            fieldnames=RESULT_COLUMNS,
            extrasaction="raise",
            lineterminator="\n",
        )
        if create_header:
            writer.writeheader()
        writer.writerow(result)


def record_creator_run(
    folder: str,
    case: dict[str, str],
    session_id: str | None,
    run_status: str,
    run_error: str = "",
    run_warnings: str = "",
) -> dict[str, str]:
    """Capture and append one browser-driven creator run.

    Args:
        folder: Plural creator folder name.
        case: Dataset row for the executed case.
        session_id: Creator conversation ID observed in the real UI request.
        run_status: Execution result, usually ``"completed"`` or ``"failed"``.
        run_error: Error that stopped the run, if any.
        run_warnings: Non-fatal execution warnings, such as a recovered retry.

    Returns:
        The appended result row, including the complete database trace when
        one is available.

    Raises:
        OSError: If the results CSV cannot be read or written.
        csv.Error: If the results CSV is malformed.
        ValueError: If the results CSV has an incompatible header.
    """
    results_path = EVALS_ROOT / folder / "results.csv"
    _, results_exist = _read_existing_results(results_path)
    trace: list[dict[str, Any]] = []
    errors = [run_error.strip()] if run_error.strip() else []
    effective_status = run_status

    if session_id:
        connection: sqlite3.Connection | None = None
        try:
            connection = _open_database()
            trace = _load_trace(connection, session_id, CREATOR_KINDS[folder])
        except (FileNotFoundError, LookupError, sqlite3.Error) as exc:
            errors.append(f"No se pudo capturar la traza: {exc}")
            effective_status = "failed"
        finally:
            if connection is not None:
                connection.close()
    else:
        errors.append("La UI no expuso el creator_id de la solicitud.")
        effective_status = "failed"

    result = {column: "" for column in RESULT_COLUMNS}
    result.update(
        {
            "run_id": uuid.uuid4().hex,
            "case_id": case["case_id"],
            "difficulty": case["difficulty"],
            "title": case["title"],
            "creator_kind": CREATOR_KINDS[folder],
            "session_id": session_id or "",
            "run_status": effective_status,
            "run_error": "\n".join(errors),
            "run_warnings": run_warnings,
            "case_use": _case_use(case),
            "expected_behavior": case["expected_behavior"],
            "trace_json": (
                json.dumps(trace, ensure_ascii=False, separators=(",", ":"))
                if trace
                else ""
            ),
            "creator_provider": _unique_values(trace, "provider"),
            "creator_model": _unique_values(trace, "model"),
            "captured_at": datetime.now().astimezone().isoformat(),
            "evaluation_status": (
                "captured" if effective_status == "completed" else "execution_failed"
            ),
        }
    )
    _append_result(results_path, result, create_header=not results_exist)
    return result


def capture_creator(
    folder: str,
    connection: sqlite3.Connection,
) -> tuple[int, int, int]:
    """Capture populated session IDs for one creator dataset.

    Args:
        folder: Plural creator folder name.
        connection: Read-only app database connection.

    Returns:
        Counts of captured sessions, empty session IDs, and errors.

    Raises:
        OSError: If either CSV cannot be read or written.
        csv.Error: If either CSV is malformed.
        ValueError: If either CSV has an incompatible header.
    """
    dataset_path = EVALS_ROOT / folder / "dataset.csv"
    results_path = EVALS_ROOT / folder / "results.csv"
    rows = _read_dataset(dataset_path)
    existing, results_exist = _read_existing_results(results_path)
    captured = 0
    empty = 0
    errors = 0
    kind = CREATOR_KINDS[folder]

    for row in rows:
        session_id = (row.get("session_id") or "").strip()
        if not session_id:
            empty += 1
            continue
        if not (row.get("case_id") or "").strip():
            print(f"ERROR: {dataset_path}: una sesión no tiene case_id.")
            errors += 1
            continue
        key = (row["case_id"].strip(), session_id)
        if key in existing:
            print(f"OMITIDA: {folder}/{key[0]}: sesión ya capturada.")
            continue

        try:
            trace = _load_trace(connection, session_id, kind)
        except (LookupError, sqlite3.Error) as exc:
            print(f"ERROR: {folder}/{key[0]}: {exc}", file=sys.stderr)
            errors += 1
            continue

        result = {column: "" for column in RESULT_COLUMNS}
        result.update(
            {
                "run_id": uuid.uuid4().hex,
                "case_id": key[0],
                "difficulty": row["difficulty"],
                "title": row["title"],
                "creator_kind": kind,
                "session_id": session_id,
                "run_status": "captured",
                "run_error": "",
                "run_warnings": "",
                "case_use": _case_use(row),
                "expected_behavior": row["expected_behavior"],
                "creator_provider": _unique_values(trace, "provider"),
                "creator_model": _unique_values(trace, "model"),
                "trace_json": json.dumps(trace, ensure_ascii=False, separators=(",", ":")),
                "captured_at": datetime.now().astimezone().isoformat(),
                "evaluation_status": "captured",
            }
        )
        _append_result(results_path, result, create_header=not results_exist)
        results_exist = True
        existing.add(key)
        captured += 1

    return captured, empty, errors


def main() -> int:
    """Capture sessions for one creator or all four creator datasets.

    Returns:
        Zero when all requested datasets were processed without errors.
    """
    parser = argparse.ArgumentParser(
        description="Importa trazas completas de sesiones manuales desde agent.db."
    )
    parser.add_argument(
        "-c",
        "--creator",
        choices=(*CREATOR_FOLDERS, "all"),
        default="all",
        help="Creador a importar; por defecto procesa los cuatro.",
    )
    args = parser.parse_args()

    try:
        connection = _open_database()
    except (FileNotFoundError, sqlite3.Error) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    folders = CREATOR_FOLDERS if args.creator == "all" else (args.creator,)
    total_captured = 0
    total_empty = 0
    total_errors = 0
    with connection:
        for folder in folders:
            try:
                captured, empty, errors = capture_creator(folder, connection)
            except (OSError, csv.Error, ValueError, sqlite3.Error) as exc:
                print(f"ERROR: evals/{folder}: {exc}", file=sys.stderr)
                total_errors += 1
                continue
            total_captured += captured
            total_empty += empty
            total_errors += errors
            print(
                f"{folder}: {captured} capturada(s), "
                f"{empty} sin session_id, {errors} error(es)."
            )

    print(
        f"Total: {total_captured} sesión(es) capturada(s), "
        f"{total_empty} sin session_id, {total_errors} error(es)."
    )
    return 1 if total_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
