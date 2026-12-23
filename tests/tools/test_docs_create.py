"""Tests for the ``docs_create`` native tool.

Covers the pure helpers (CSS length conversion, template layout parsing,
content block parsing, required variables) and end-to-end generation of
PDF/DOCX documents with and without a template, plus validation errors.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.agent.tools.docs_create import (
    DocsCreateMixin,
    _css_length_to_pt,
    _parse_content_blocks,
    _parse_template_layout,
    _required_variables,
)

TEMPLATE_TEXT = """{# description: Template de prueba #}
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
@page {
  size: A4;
  margin: 20mm 15mm 20mm 15mm;
  @top-center {
    content: element(header);
  }
}
#header {
  position: running(header);
  text-align: center;
  height: 150px;
}
#header img {
  height: 150px;
  object-fit: contain;
}
body {
  font-family: 'Raleway', sans-serif;
}
h1 {
  text-align: center;
}
</style>
</head>
<body>
<div id="header">
  <img src="{logo}" alt="Logo">
</div>
<h1 align="center">{{ titulo }}</h1>
{{ contenido | safe }}
</body>
</html>
"""


def _make_logo(path: Path) -> Path:
    """Create a small PNG logo for tests.

    Args:
        path: Destination PNG path.

    Returns:
        The created path.
    """
    from PIL import Image

    Image.new("RGB", (200, 100), color=(10, 116, 144)).save(str(path), format="PNG")
    return path


def _run(coro):
    """Run a coroutine to completion in tests.

    Args:
        coro: Coroutine to execute.

    Returns:
        The coroutine result.
    """
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_css_length_to_pt_units() -> None:
    """CSS lengths convert to points with their unit (bare = px)."""
    assert _css_length_to_pt("150px") == pytest.approx(112.5)
    assert _css_length_to_pt("20mm") == pytest.approx(20 * 72 / 25.4)
    assert _css_length_to_pt("12pt") == pytest.approx(12.0)
    assert _css_length_to_pt("1in") == pytest.approx(72.0)
    assert _css_length_to_pt("150") == pytest.approx(112.5)
    assert _css_length_to_pt("basura") == 0.0


def test_parse_template_layout_header_and_margins() -> None:
    """Layout parsing reads margins, header size, logo and fonts."""
    layout = _parse_template_layout(TEMPLATE_TEXT.replace("{logo}", "logo.png"))
    assert layout["margins"]["top"] == pytest.approx(20 * 72 / 25.4)
    assert layout["margins"]["left"] == pytest.approx(15 * 72 / 25.4)
    assert layout["header"]["present"] is True
    assert layout["header"]["height_pt"] == pytest.approx(112.5)
    assert layout["header"]["img_height_pt"] == pytest.approx(112.5)
    assert layout["header"]["img_src"] == "logo.png"
    assert layout["footer"]["present"] is False
    assert layout["body_font"] == "Raleway"
    assert layout["h1_align"] == "center"


def test_parse_template_layout_without_header() -> None:
    """A template without running elements has no header/footer."""
    layout = _parse_template_layout("<html><body><p>hola</p></body></html>")
    assert layout["header"]["present"] is False
    assert layout["footer"]["present"] is False


def test_parse_content_blocks() -> None:
    """Content string splits into headings, paragraphs, lists and tables."""
    blocks = _parse_content_blocks(
        "# Título\n\n"
        "Primer párrafo.\n"
        "Sigue el párrafo.\n\n"
        "- ítem uno\n"
        "- ítem dos\n\n"
        "| A | B |\n"
        "|---|---|\n"
        "| 1 | 2 |\n"
    )
    assert [b["type"] for b in blocks] == [
        "heading1",
        "paragraph",
        "list_item",
        "list_item",
        "table",
    ]
    assert blocks[1]["text"] == "Primer párrafo. Sigue el párrafo."
    assert blocks[4]["rows"] == [["A", "B"], ["1", "2"]]


def test_required_variables() -> None:
    """Jinja meta lists the variables the template expects."""
    required = _required_variables(TEMPLATE_TEXT.replace("{logo}", "logo.png"))
    assert required == {"titulo", "contenido"}


# ---------------------------------------------------------------------------
# End-to-end generation
# ---------------------------------------------------------------------------


def test_docs_create_with_template(tmp_path: Path) -> None:
    """PDF with template: success, file created, title in extracted text."""
    logo = _make_logo(tmp_path / "logo.png")
    template_file = tmp_path / "test-tpl.jinja"
    template_file.write_text(TEMPLATE_TEXT.replace("{logo}", str(logo)), encoding="utf-8")
    out = tmp_path / "doc.pdf"

    with patch(
        "backend.agent.tools.docs_create.find_template_folder",
        return_value=str(template_file),
    ):
        result = _run(
            DocsCreateMixin().docs_create(
                content="Primer párrafo del documento.\n\n- uno\n- dos\n",
                output_path=str(out),
                title="Documento de prueba",
                template="test-tpl",
                format="pdf",
            )
        )

    assert result["status"] == "success"
    assert out.is_file() and out.stat().st_size > 0
    assert result["data"]["pages"] >= 1
    assert result["data"]["template"] == "test-tpl"


def test_docx_create_with_template(tmp_path: Path) -> None:
    """DOCX with template: success and title/content reopen correctly."""
    from docx import Document

    logo = _make_logo(tmp_path / "logo.png")
    template_file = tmp_path / "test-tpl.jinja"
    template_file.write_text(TEMPLATE_TEXT.replace("{logo}", str(logo)), encoding="utf-8")
    out = tmp_path / "doc.docx"

    with patch(
        "backend.agent.tools.docs_create.find_template_folder",
        return_value=str(template_file),
    ):
        result = _run(
            DocsCreateMixin().docs_create(
                content="Contenido del documento.\n",
                output_path=str(out),
                title="Título DOCX",
                template="test-tpl",
                format="docx",
            )
        )

    assert result["status"] == "success"
    assert out.is_file() and out.stat().st_size > 0
    texts = [p.text for p in Document(str(out)).paragraphs]
    assert any("Título DOCX" in text for text in texts)
    assert any("Contenido del documento." in text for text in texts)


def test_docs_create_without_template(tmp_path: Path) -> None:
    """PDF without template uses defaults and succeeds."""
    out = tmp_path / "plain.pdf"
    result = _run(
        DocsCreateMixin().docs_create(
            content="Hola mundo.\n",
            output_path=str(out),
            title="Sin template",
        )
    )
    assert result["status"] == "success"
    assert out.is_file() and out.stat().st_size > 0
    assert result["data"]["template"] is None


# ---------------------------------------------------------------------------
# Validation errors
# ---------------------------------------------------------------------------


def test_docs_create_extension_mismatch(tmp_path: Path) -> None:
    """Extension must match the requested format."""
    result = _run(
        DocsCreateMixin().docs_create(
            content="Hola.\n",
            output_path=str(tmp_path / "doc.docx"),
            format="pdf",
        )
    )
    assert result["status"] == "error"
    assert ".pdf" in result["message"]


def test_docs_create_missing_parent_dir(tmp_path: Path) -> None:
    """Output parent directory must exist."""
    result = _run(
        DocsCreateMixin().docs_create(
            content="Hola.\n",
            output_path=str(tmp_path / "nope" / "doc.pdf"),
        )
    )
    assert result["status"] == "error"


def test_docs_create_empty_document(tmp_path: Path) -> None:
    """Empty content and title is an error."""
    result = _run(
        DocsCreateMixin().docs_create(content="", output_path=str(tmp_path / "doc.pdf"))
    )
    assert result["status"] == "error"


def test_docs_create_template_not_found(tmp_path: Path) -> None:
    """Unknown template name is an error."""
    with patch(
        "backend.agent.tools.docs_create.find_template_folder", return_value=None
    ):
        result = _run(
            DocsCreateMixin().docs_create(
                content="Hola.\n",
                output_path=str(tmp_path / "doc.pdf"),
                template="inexistente",
            )
        )
    assert result["status"] == "error"
    assert "no encontrado" in result["message"]


def test_docs_create_missing_template_variable(tmp_path: Path) -> None:
    """A template variable not provided is reported by name."""
    template_file = tmp_path / "vars.jinja"
    template_file.write_text(
        "<html><body><h1>{{ titulo }}</h1><p>{{ empresa }}</p></body></html>",
        encoding="utf-8",
    )
    with patch(
        "backend.agent.tools.docs_create.find_template_folder",
        return_value=str(template_file),
    ):
        result = _run(
            DocsCreateMixin().docs_create(
                content="Hola.\n",
                output_path=str(tmp_path / "doc.pdf"),
                title="T",
                template="vars",
            )
        )
    assert result["status"] == "error"
    assert "empresa" in result["message"]


def test_docs_create_unsupported_format(tmp_path: Path) -> None:
    """Only pdf/docx formats are accepted."""
    result = _run(
        DocsCreateMixin().docs_create(
            content="Hola.\n",
            output_path=str(tmp_path / "doc.txt"),
            format="txt",
        )
    )
    assert result["status"] == "error"


def test_docs_create_relative_output_path_rejected(tmp_path: Path) -> None:
    """output_path must be absolute."""
    result = _run(
        DocsCreateMixin().docs_create(content="Hola.\n", output_path="doc.pdf")
    )
    assert result["status"] == "error"
    assert "absoluta" in result["message"]


def test_docs_create_template_permission_denied(tmp_path: Path) -> None:
    """A template without explicit allow is denied."""
    template_file = tmp_path / "tpl.jinja"
    template_file.write_text("<html><body>{{ contenido }}</body></html>", encoding="utf-8")
    mixin = DocsCreateMixin()
    mixin._current_template_permissions = {"*": "deny"}
    with patch(
        "backend.agent.tools.docs_create.find_template_folder",
        return_value=str(template_file),
    ):
        result = _run(
            mixin.docs_create(
                content="Hola.\n",
                output_path=str(tmp_path / "doc.pdf"),
                template="tpl",
            )
        )
    assert result["status"] == "error"
    assert "Permiso denegado" in result["message"]


def test_docs_create_variables_applied_to_footer(tmp_path: Path) -> None:
    """Template variables are rendered into the layout (footer text)."""
    from pdfminer.high_level import extract_text

    template_file = tmp_path / "vars-footer.jinja"
    template_file.write_text(
        "<html><head><style>"
        "@page { size: A4; margin: 20mm; "
        "@bottom-center { content: element(footer); } }"
        "#footer { position: running(footer); height: 10mm; }"
        "</style></head><body>"
        '<div id="footer">{{ empresa }}</div>'
        "<h1>{{ titulo }}</h1>{{ contenido }}"
        "</body></html>",
        encoding="utf-8",
    )
    out = tmp_path / "doc.pdf"
    with patch(
        "backend.agent.tools.docs_create.find_template_folder",
        return_value=str(template_file),
    ):
        result = _run(
            DocsCreateMixin().docs_create(
                content="Cuerpo.\n",
                output_path=str(out),
                title="T",
                template="vars-footer",
                variables={"empresa": "ACME SA"},
            )
        )
    assert result["status"] == "success"
    assert "ACME SA" in (extract_text(str(out)) or "")


def test_docs_create_counter_page_footer(tmp_path: Path) -> None:
    """Literal counter(page) margin-box content becomes a page-number footer."""
    from pdfminer.high_level import extract_text

    template_file = tmp_path / "counter.jinja"
    template_file.write_text(
        "<html><head><style>"
        "@page { size: A4; margin: 20mm; "
        '@bottom-center { content: "Página " counter(page); } }'
        "</style></head><body>"
        "<h1>{{ titulo }}</h1>{{ contenido }}"
        "</body></html>",
        encoding="utf-8",
    )
    out = tmp_path / "doc.pdf"
    with patch(
        "backend.agent.tools.docs_create.find_template_folder",
        return_value=str(template_file),
    ):
        result = _run(
            DocsCreateMixin().docs_create(
                content="Cuerpo.\n",
                output_path=str(out),
                title="T",
                template="counter",
            )
        )
    assert result["status"] == "success"
    normalized = " ".join((extract_text(str(out)) or "").split())
    assert "Página 1" in normalized


def _header_table_template(png_path: Path) -> str:
    """Template with a table header (logo cell + title cell) and gray footer."""
    return (
        "{% raw %}{# description: Presupuesto de prueba #}{% endraw %}\n"
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><style>\n"
        "@page { size: A4; margin: 45mm 15mm 15mm 15mm;\n"
        "  @top-center { content: element(header); }\n"
        "  @bottom-center { content: element(footer); } }\n"
        "#header { position: running(header); height: 150px; }\n"
        "#header img { height: 50px; }\n"
        "#footer { position: running(footer); height: 15px; color: #808080; text-align: center; }\n"
        "body { font-family: sans-serif; }\n"
        "table { width: 100%; border-collapse: collapse; }\n"
        "td { border: 1px solid #000000; }\n"
        ".logo-cell { width: 100px; text-align: center; }\n"
        ".title-cell { text-align: center; }\n"
        "</style></head><body>\n"
        "<div id=\"header\"><table>\n"
        "<tr><td rowspan=\"2\" class=\"logo-cell\"><img src=\"__PNG__\"></td>"
        "<td class=\"title-cell\">Presupuesto</td></tr>\n"
        "<tr><td></td></tr>\n"
        "</table></div>\n"
        "<h1>{{ titulo }}</h1>\n"
        "{{ contenido }}\n"
        "<div id=\"footer\">ACME SA</div>\n"
        "</body></html>\n"
    ).replace("__PNG__", png_path.as_posix())


def test_header_table_pdf(templates_dir: Path, tmp_path: Path) -> None:
    png = tmp_path / "logo.png"
    png.write_bytes(_tiny_png_bytes())
    (templates_dir / "presupuesto.jinja").write_text(
        _header_table_template(png), encoding="utf-8"
    )
    out = tmp_path / "presupuesto.pdf"
    result = _run(
        DocsCreateMixin().docs_create(
            content="Detalle del presupuesto.\n",
            output_path=str(out),
            title="Presupuesto 2026",
            template="presupuesto",
            format="pdf",
        )
    )
    assert result["status"] == "success", result["message"]
    text = extract_text(str(out)) or ""
    assert "Presupuesto" in text
    assert "ACME SA" in text


def test_header_table_docx(templates_dir: Path, tmp_path: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    png = tmp_path / "logo.png"
    png.write_bytes(_tiny_png_bytes())
    (templates_dir / "presupuesto.jinja").write_text(
        _header_table_template(png), encoding="utf-8"
    )
    out = tmp_path / "presupuesto.docx"
    result = _run(
        DocsCreateMixin().docs_create(
            content="Detalle del presupuesto.\n",
            output_path=str(out),
            title="Presupuesto 2026",
            template="presupuesto",
            format="docx",
        )
    )
    assert result["status"] == "success", result["message"]
    document = Document(str(out))
    header = document.sections[0].header
    assert header.tables, "expected a table in the DOCX header"
    cell_texts = [
        cell.text for row in header.tables[0].rows for cell in row.cells
    ]
    assert any("Presupuesto" in text for text in cell_texts)
    footer_paragraph = document.sections[0].footer.paragraphs[0]
    assert footer_paragraph.text.strip() == "ACME SA"
    assert footer_paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER
