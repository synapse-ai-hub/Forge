"""Create a consistent SQLite snapshot for a Docker image build."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path


def main() -> int:
    """Create and verify a consistent SQLite database snapshot.

    Returns:
        0 if the snapshot succeeds, or 2 if the command-line arguments are invalid.

    Raises:
        sqlite3.Error: If the database cannot be opened, copied, or validated.
    """
    if len(sys.argv) != 3:
        print("Usage: snapshot_agent_db.py SOURCE DESTINATION", file=sys.stderr)
        return 2

    source_path = Path(sys.argv[1])
    snapshot_path = Path(sys.argv[2])
    source = sqlite3.connect(str(source_path), timeout=60)
    snapshot = sqlite3.connect(str(snapshot_path))
    try:
        source.backup(snapshot)
        integrity = snapshot.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise sqlite3.DatabaseError("Snapshot failed SQLite integrity_check.")
    finally:
        snapshot.close()
        source.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
