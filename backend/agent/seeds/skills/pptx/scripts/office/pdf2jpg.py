# Modified by SYNAPSE AI SAS from Anthropic's pptx skill (Apache-2.0). See NOTICE and LICENSE.txt in this folder.
"""Render every page of a PDF to a JPG image.

Used to look at a rendered presentation: convert the .pptx to PDF with
``office/soffice.py`` and then render the pages with this script.

Usage:
    python pdf2jpg.py <file.pdf> <out_dir> [--dpi 100]

Page files are named ``page-01.jpg`` … ``page-12.jpg`` (zero-padded to the
width of the page count) and the written paths are printed.
"""

import argparse
import sys
from pathlib import Path


def main() -> int:
    """Render a PDF to one JPG per page.

    Returns:
        Process exit code (0 on success, 1 on error).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="PDF file")
    parser.add_argument("dest", help="Output directory for the JPG files")
    parser.add_argument("--dpi", type=int, default=100, help="Render resolution (default: 100)")
    args = parser.parse_args()

    src = Path(args.input)
    dest = Path(args.dest)

    if not src.is_file():
        print(f"Error: {src} is not a file", file=sys.stderr)
        return 1

    try:
        import pypdfium2 as pdfium
    except ImportError:
        print("Error: pypdfium2 is not installed (pip install pypdfium2)", file=sys.stderr)
        return 1

    written: list[Path] = []
    try:
        dest.mkdir(parents=True, exist_ok=True)
        pdf = pdfium.PdfDocument(str(src))
        try:
            width = len(str(len(pdf)))
            for index in range(len(pdf)):
                page = pdf[index]
                try:
                    target = dest / f"page-{index + 1:0{width}d}.jpg"
                    page.render(scale=args.dpi / 72).to_pil().convert("RGB").save(str(target), "JPEG")
                finally:
                    page.close()
                written.append(target)
        finally:
            pdf.close()
    except (OSError, RuntimeError, ValueError, pdfium.PdfiumError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
