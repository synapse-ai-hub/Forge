# Modified by SYNAPSE AI SAS from Anthropic's docx skill (Apache-2.0). See NOTICE and LICENSE.txt in this folder.
"""Unpack an OOXML package (.docx/.dotx/.pptx/.xlsx) into a directory.

Safe extraction: symlink entries and entries that escape the destination
folder are rejected (third-party packages are not trusted).

Usage:
    python unpack.py <file.docx> <dest_dir>
"""

import argparse
import sys
import zipfile
from pathlib import Path

from helpers import safe_extract


def main() -> int:
    """Extract a package into a directory.

    Returns:
        Process exit code (0 on success, 1 on error).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Package file (.docx/.dotx/.pptx/.xlsx)")
    parser.add_argument("dest", help="Destination directory")
    args = parser.parse_args()

    src = Path(args.input)
    dest = Path(args.dest)

    try:
        if not src.is_file():
            print(f"Error: {src} is not a file", file=sys.stderr)
            return 1
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(src) as zf:
            safe_extract(zf, dest)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Unpacked {src} -> {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
