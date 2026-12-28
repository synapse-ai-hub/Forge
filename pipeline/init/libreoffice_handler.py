"""Optional step — verify LibreOffice for visual QA of generated documents.

LibreOffice is NOT required to create or edit documents (the docx skill
works without it). It is only used to render documents to PDF/images so
the result can be visually checked (QA). When it is missing, the user is
asked whether to install it; declining never fails the init.
"""

import shutil
import subprocess
import sys
from pathlib import Path

_DOWNLOAD_URL = "https://www.libreoffice.org/download/"
_WINGET_ID = "TheDocumentFoundation.LibreOffice"


def find_libreoffice() -> Path | None:
    """Locate the LibreOffice ``soffice`` executable, if installed.

    Returns:
        Path to ``soffice`` (or ``soffice.exe`` on Windows), or ``None``
        when LibreOffice is not installed.
    """
    found = shutil.which("soffice")
    if found:
        return Path(found)
    if sys.platform == "win32":
        for candidate in (
            Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
            Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        ):
            if candidate.is_file():
                return candidate
    return None


def ensure_libreoffice(interactive: bool = True) -> None:
    """Verify LibreOffice is present; offer to install it when missing.

    LibreOffice is only needed for visual QA (rendering documents to
    PDF/images to check them). It is never required to create or edit
    documents, so skipping or failing the install never aborts init.

    Args:
        interactive: Whether the user can be asked on the console. The
            GUI runs the pipeline on a worker thread, where ``input()``
            would block invisibly, so non-interactive runs only report
            the download URL instead of prompting.
    """
    try:
        found = find_libreoffice()
        if found is not None:
            print(f"  LibreOffice found: {found}")
            return

        print("  LibreOffice not found.")
        print("  It is NOT required to create or edit documents — it is only")
        print("  used for visual QA (rendering documents to PDF/images to check them).")
        if not interactive or not sys.stdin.isatty():
            print(f"  Skipped (non-interactive). Download it later from {_DOWNLOAD_URL}")
            return
        answer = input("  Install LibreOffice now for QA? [y/N]: ").strip().lower()
        if answer not in ("y", "yes", "s", "si", "sí"):
            print(f"  Skipped. You can install it later from {_DOWNLOAD_URL}")
            return

        if not _install_libreoffice():
            print(f"  Could not install automatically. Download it manually: {_DOWNLOAD_URL}")
            return

        found = find_libreoffice()
        if found is not None:
            print(f"  LibreOffice installed: {found}")
        else:
            print("  LibreOffice installed, but soffice was not found in PATH yet.")
            print("  It may require a new terminal/session to be detected.")
    except Exception as exc:  # never abort init because of the optional QA tool
        print(f"  WARNING: LibreOffice check failed: {exc}")


def _install_libreoffice() -> bool:
    """Install LibreOffice via winget (Windows) when available.

    Returns:
        ``True`` when the install command succeeded.
    """
    winget = shutil.which("winget")
    if not winget:
        print("  winget not found; automatic install is not available.")
        return False
    print("  Installing LibreOffice via winget (this may take a few minutes) ...")
    try:
        result = subprocess.run(
            [winget, "install", "-e", "--id", _WINGET_ID,
             "--accept-package-agreements", "--accept-source-agreements"],
            check=False,
            timeout=1800,
        )
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        print("  WARNING: winget install timed out after 30 minutes.")
        return False
    except OSError as exc:
        print(f"  WARNING: winget install failed: {exc}")
        return False
