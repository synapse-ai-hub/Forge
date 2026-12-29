# Modified by SYNAPSE AI SAS from Anthropic's docx skill (Apache-2.0). See NOTICE and LICENSE.txt in this folder.
"""Pack a directory (or an existing package) into an OOXML package.

Folder entries (``word/``, ``docProps/``) are never written: Word has
rejected packages that carry them when opened through a cloud
co-editing service.

Usage:
    python pack.py <src> <out.docx>

<src> is either an unpacked directory or an existing .docx/.dotx package
(the package is unpacked to a temporary folder first).
"""

import argparse
import sys
import tempfile
import zipfile
from pathlib import Path

from helpers import rezip, safe_extract


def main() -> int:
    """Write an OOXML package without folder entries.

    Returns:
        Process exit code (0 on success, 1 on error).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src", help="Unpacked directory or existing package")
    parser.add_argument("out", help="Output package path (.docx)")
    args = parser.parse_args()

    src = Path(args.src)
    out = Path(args.out)

    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            rezip(src, out)
        elif src.is_file():
            with tempfile.TemporaryDirectory() as tmp:
                with zipfile.ZipFile(src) as zf:
                    safe_extract(zf, Path(tmp))
                rezip(Path(tmp), out)
        else:
            print(f"Error: {src} is neither a directory nor a package", file=sys.stderr)
            return 1
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Wrote {out} (no folder entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
