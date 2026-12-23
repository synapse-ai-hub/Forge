"""DocsCreateMixin — native tool docs_create."""

import asyncio
import base64
import html
import logging
import os
import re
import shutil
import tempfile
import urllib.request
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from backend.agent.permissions import dict_to_ruleset, evaluate
from backend.agent.utils.contract import make_error_response, make_success_response, zero_usage
from backend.agent.utils.template_loader import find_template_folder

logger = logging.getLogger(__name__)

_PT_PER_UNIT = {
    "px": 0.75,
    "mm": 72.0 / 25.4,
    "cm": 72.0 / 2.54,
    "in": 72.0,
    "pt": 1.0,
    "pc": 12.0,
}

_DEFAULT_MARGIN_PT = 20 * _PT_PER_UNIT["mm"]


def _css_length_to_pt(value: str) -> float:
    """Convert a CSS length to points.

    Args:
        value: CSS length such as ``"150px"``, ``"20mm"`` or ``"12pt"``.
            A bare number is treated as pixels (CSS behaviour).

    Returns:
        Length in points, or 0.0 when unparsable.
    """
    match = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*(px|mm|cm|in|pt|pc)?\s*$", str(value), re.I)
    if not match:
        return 0.0
    number = float(match.group(1))
    unit = (match.group(2) or "px").lower()
    return number * _PT_PER_UNIT[unit]


def _parse_declarations(body: str) -> dict[str, str]:
    """Parse a CSS declaration block into ``{property: value}``.

    Args:
        body: Declarations text (``prop: value; ...``).

    Returns:
        Mapping of property to value.
    """
    declarations: dict[str, str] = {}
    for declaration in body.split(";"):
        if ":" in declaration:
            prop, _, val = declaration.partition(":")
            declarations[prop.strip().lower()] = val.strip()
    return declarations


def _css_rules(css: str) -> dict[str, dict[str, str]]:
    """Parse CSS rules into ``{selector: {property: value}}``.

    The ``@page`` block may contain nested margin boxes (``@top-center``
    etc.); it is extracted by brace matching so its own declarations and
    the nested boxes are both captured.

    Args:
        css: CSS text.

    Returns:
        Mapping of selector to its declarations.
    """
    rules: dict[str, dict[str, str]] = {}

    page_match = re.search(r"@page\s*\{", css)
    if page_match:
        start = page_match.end()
        depth = 1
        index = start
        while index < len(css) and depth > 0:
            if css[index] == "{":
                depth += 1
            elif css[index] == "}":
                depth -= 1
            index += 1
        page_body = css[start:index - 1]
        css = css[:page_match.start()] + css[index:]
        for selector, body in re.findall(r"(@[\w-]+\s*)\{([^{}]*)\}", page_body):
            rules[selector.strip()] = _parse_declarations(body)
        page_body = re.sub(r"@[\w-]+\s*\{[^{}]*\}", "", page_body)
        rules["@page"] = _parse_declarations(page_body)

    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        selector = selector.strip()
        if selector:
            rules[selector] = _parse_declarations(body)
    return rules


def _margin_shorthand_to_pt(value: str) -> dict[str, float]:
    """Expand a CSS ``margin`` shorthand to per-side points.

    Args:
        value: Shorthand value with 1 to 4 lengths.

    Returns:
        Dict with ``top``, ``right``, ``bottom`` and ``left`` in points.
    """
    parts = [_css_length_to_pt(token) for token in value.split() if token]
    if not parts:
        parts = [_DEFAULT_MARGIN_PT]
    if len(parts) == 1:
        top = right = bottom = left = parts[0]
    elif len(parts) == 2:
        top = bottom = parts[0]
        right = left = parts[1]
    elif len(parts) == 3:
        top, right, bottom = parts
        left = right
    else:
        top, right, bottom, left = parts[:4]
    return {"top": top, "right": right, "bottom": bottom, "left": left}


def _element_html(html_text: str, element_id: str) -> str:
    """Return the inner HTML of the element with the given ``id``.

    Matches the closing tag of the same element type, counting nested
    occurrences, so elements containing tables or other markup are
    returned whole instead of being cut at the first closing tag.

    Args:
        html_text: Template HTML text.
        element_id: Element id to locate.

    Returns:
        Inner HTML, or empty string when not found.
    """
    open_match = re.search(
        rf'<(\w+)[^>]*\bid\s*=\s*["\']{re.escape(element_id)}["\'][^>]*>',
        html_text,
        re.I,
    )
    if not open_match:
        return ""
    tag = open_match.group(1).lower()
    if tag in ("img", "br", "hr", "input", "meta", "link"):
        return ""
    depth = 1
    pos = open_match.end()
    tag_re = re.compile(rf"</?{re.escape(tag)}\b[^>]*>", re.I)
    for token_match in tag_re.finditer(html_text, pos):
        token = token_match.group(0)
        if token.startswith("</"):
            depth -= 1
            if depth == 0:
                return html_text[pos:token_match.start()]
        elif not token.rstrip().endswith("/>"):
            depth += 1
    return html_text[pos:]


def _parse_template_layout(template_text: str) -> dict[str, Any]:
    """Extract the document layout from a template's CSS/HTML.

    Args:
        template_text: Full ``.jinja`` template content.

    Returns:
        Layout dict with page margins (pt), header/footer presence, sizes
        and image sources, body/title fonts, sizes, alignment and colors,
        and table styling.
    """
    layout: dict[str, Any] = {
        "margins": {
            "top": _DEFAULT_MARGIN_PT,
            "right": _DEFAULT_MARGIN_PT,
            "bottom": _DEFAULT_MARGIN_PT,
            "left": _DEFAULT_MARGIN_PT,
        },
        "header": {"present": False, "height_pt": 0.0, "img_src": None, "img_height_pt": 0.0},
        "footer": {"present": False, "height_pt": 0.0, "img_src": None, "img_height_pt": 0.0, "text": ""},
        "body_font": "Helvetica",
        "body_size_pt": 12.0,
        "body_color": None,
        "h1_align": "left",
        "h1_size_pt": 24.0,
        "h1_color": None,
        "table_header_bg": None,
        "table_borders": False,
    }

    style_match = re.search(r"<style[^>]*>(.*?)</style>", template_text, re.S | re.I)
    css = style_match.group(1) if style_match else ""
    if not css:
        return layout
    rules = _css_rules(css)

    # @page margins (shorthand + longhand overrides).
    page_rule = rules.get("@page", {})
    if "margin" in page_rule:
        layout["margins"] = _margin_shorthand_to_pt(page_rule["margin"])
    for side in ("top", "right", "bottom", "left"):
        key = f"margin-{side}"
        if key in page_rule:
            layout["margins"][side] = _css_length_to_pt(page_rule[key])

    # Running elements referenced from @top-*/@bottom-* margin boxes.
    running: dict[str, str] = {}
    for selector, declarations in rules.items():
        position = declarations.get("position", "")
        match = re.match(r"running\(\s*([\w-]+)\s*\)", position)
        if match:
            running[match.group(1)] = selector

    def _box_side(kind: str) -> tuple[str | None, float, str]:
        """Resolve a margin-box side (top/bottom).

        Returns:
            Tuple ``(element name, height pt, box content)``. The element
            name is ``None`` when the margin box carries literal content
            (e.g. ``counter(page)``) instead of a running element.
        """
        for selector, declarations in rules.items():
            if not selector.startswith(f"@{kind}-"):
                continue
            content = declarations.get("content", "")
            element_match = re.search(r"element\(\s*([\w-]+)\s*\)", content)
            if element_match and element_match.group(1) in running:
                name = element_match.group(1)
                box_rule = rules.get(running[name], {})
                height = _css_length_to_pt(box_rule.get("height", "0"))
                return name, height, content
            if content:
                return None, 0.0, content
        return None, 0.0, ""

    def _img_for(element_name: str) -> tuple[str | None, float]:
        """Resolve the image source and height inside a running element."""
        inner = _element_html(template_text, element_name)
        src_match = re.search(r'<img[^>]+src\s*=\s*["\']([^"\']+)["\']', inner, re.I)
        if not src_match:
            return None, 0.0
        img_rule = rules.get(f"#{element_name} img", {})
        height = _css_length_to_pt(img_rule.get("height", "0"))
        return src_match.group(1), height

    def _inline_decls(style_text: str) -> dict[str, str]:
        """Parse an inline ``style`` attribute into a property dict.

        Args:
            style_text: Raw ``style`` attribute value.

        Returns:
            Mapping of lowercased property names to values.
        """
        decls: dict[str, str] = {}
        for part in style_text.split(";"):
            if ":" in part:
                prop, _, value = part.partition(":")
                decls[prop.strip().lower()] = value.strip()
        return decls

    def _class_rule(classes: list[str], prop: str) -> str | None:
        """Return a CSS property from the first class rule defining it.

        Args:
            classes: Class names on the element.
            prop: CSS property name.

        Returns:
            The property value, or ``None`` when no class rule defines it.
        """
        for cls in classes:
            rule = rules.get(f".{cls}", {})
            if prop in rule:
                return rule[prop]
        return None

    def _border_present(value: str | None) -> bool:
        """Whether a CSS border shorthand draws a visible border.

        Args:
            value: Border shorthand such as ``"1px solid #000"``.

        Returns:
            True when the shorthand has a positive width and is not ``none``.
        """
        if not value or "none" in value.lower():
            return False
        return any(_css_length_to_pt(token) > 0 for token in value.split())

    def _parse_header_table(element_name: str) -> dict[str, Any] | None:
        """Parse a ``<table>`` inside a running element into rows of cells.

        Args:
            element_name: Running element name (``header``).

        Returns:
            ``{"rows": [[cell, ...], ...], "col_count": int}`` or ``None``
            when the element has no table. Each cell carries ``text``,
            ``img_src``, ``rowspan``, ``colspan``, ``align``, ``width_pt``,
            ``font_pt``, ``color`` and ``border``.
        """
        inner = _element_html(template_text, element_name)
        table_match = re.search(r"<table[^>]*>(.*?)</table>", inner, re.S | re.I)
        if not table_match:
            return None
        rows: list[list[dict[str, Any]]] = []
        for row_html in re.findall(r"<tr[^>]*>(.*?)</tr>", table_match.group(1), re.S | re.I):
            cells: list[dict[str, Any]] = []
            for cell_match in re.finditer(r"<t[dh]([^>]*)>(.*?)</t[dh]>", row_html, re.S | re.I):
                attrs, cell_html = cell_match.group(1), cell_match.group(2)
                class_match = re.search(r'class\s*=\s*["\']([^"\']*)["\']', attrs, re.I)
                classes = class_match.group(1).split() if class_match else []
                style_match = re.search(r'style\s*=\s*["\']([^"\']*)["\']', attrs, re.I)
                inline = _inline_decls(style_match.group(1)) if style_match else {}
                align_match = re.search(r'align\s*=\s*["\']([^"\']*)["\']', attrs, re.I)
                align = (
                    inline.get("text-align")
                    or _class_rule(classes, "text-align")
                    or (align_match.group(1) if align_match else None)
                    or "left"
                ).strip().lower()
                width_raw = inline.get("width") or _class_rule(classes, "width")
                font_raw = (
                    inline.get("font-size")
                    or _class_rule(classes, "font-size")
                    or rules.get("td", {}).get("font-size")
                )
                color_raw = (
                    inline.get("color")
                    or _class_rule(classes, "color")
                    or rules.get("td", {}).get("color")
                )
                border_raw = (
                    inline.get("border")
                    or _class_rule(classes, "border")
                    or rules.get("td", {}).get("border")
                    or rules.get("table", {}).get("border")
                )
                img_match = re.search(r'<img[^>]+src\s*=\s*["\']([^"\']+)["\']', cell_html, re.I)
                text = html.unescape(
                    re.sub(r"<[^>]+>", " ", re.sub(r"<img[^>]*>", "", cell_html, flags=re.I))
                )
                rowspan_match = re.search(r'rowspan\s*=\s*["\']?(\d+)', attrs, re.I)
                colspan_match = re.search(r'colspan\s*=\s*["\']?(\d+)', attrs, re.I)
                cells.append({
                    "text": " ".join(text.split()),
                    "img_src": img_match.group(1) if img_match else None,
                    "img_path": None,
                    "rowspan": int(rowspan_match.group(1)) if rowspan_match else 1,
                    "colspan": int(colspan_match.group(1)) if colspan_match else 1,
                    "align": align if align in ("left", "center", "right") else "left",
                    "width_pt": _css_length_to_pt(width_raw) if width_raw else 0.0,
                    "font_pt": _css_length_to_pt(font_raw) if font_raw else 0.0,
                    "color": color_raw,
                    "border": _border_present(border_raw),
                })
            if cells:
                rows.append(cells)
        if not rows:
            return None
        col_count = max(sum(cell["colspan"] for cell in row) for row in rows)
        width_raw = rules.get("table", {}).get("width") or rules.get(
            f"#{element_name}", {}
        ).get("width")
        return {"rows": rows, "col_count": col_count, "width_raw": width_raw}

    header_name, header_height, _header_content = _box_side("top")
    if header_name:
        img_src, img_height = _img_for(header_name)
        header_inner = _element_html(template_text, header_name)
        header_text = " ".join(
            html.unescape(
                re.sub(r"<[^>]+>", " ", re.sub(r"<img[^>]*>", "", header_inner, flags=re.I))
            ).split()
        )
        layout["header"] = {
            "present": True,
            "height_pt": header_height,
            "img_src": img_src,
            "img_height_pt": img_height,
            "table": _parse_header_table(header_name),
            "text": header_text,
        }

    footer_name, footer_height, footer_content = _box_side("bottom")
    if footer_name:
        img_src, img_height = _img_for(footer_name)
        inner = _element_html(template_text, footer_name)
        text = re.sub(r"<[^>]+>", "", inner).strip()
        footer_rule = rules.get(f"#{footer_name}", {})
        footer_align = (footer_rule.get("text-align") or "center").strip().lower()
        layout["footer"] = {
            "present": True,
            "height_pt": footer_height,
            "img_src": img_src,
            "img_height_pt": img_height,
            "text": text,
            "color": footer_rule.get("color"),
            "align": footer_align if footer_align in ("left", "center", "right") else "center",
        }
    elif "counter(page)" in footer_content:
        # Literal margin-box content such as: content: "Página " counter(page)
        text = re.sub(r'"([^"]*)"', r"\1", footer_content).strip()
        layout["footer"] = {
            "present": True,
            "height_pt": 10 * _PT_PER_UNIT["mm"],
            "img_src": None,
            "img_height_pt": 0.0,
            "text": text,
            "color": None,
            "align": "center",
        }

    body_rule = rules.get("body", {})
    if "font-family" in body_rule:
        family = body_rule["font-family"].split(",")[0].strip().strip("\"'")
        if family:
            layout["body_font"] = family
    if "font-size" in body_rule:
        size = _css_length_to_pt(body_rule["font-size"])
        if size > 0:
            layout["body_size_pt"] = size
    if "color" in body_rule:
        layout["body_color"] = body_rule["color"]

    h1_rule = rules.get("h1", {})
    if h1_rule.get("text-align", "").lower() == "center":
        layout["h1_align"] = "center"
    if "font-size" in h1_rule:
        size = _css_length_to_pt(h1_rule["font-size"])
        if size > 0:
            layout["h1_size_pt"] = size
    if "color" in h1_rule:
        layout["h1_color"] = h1_rule["color"]

    th_rule = rules.get("th", {})
    layout["table_header_bg"] = th_rule.get("background") or th_rule.get("background-color")
    table_rule = rules.get("table", {})
    layout["table_borders"] = "border" in table_rule or "border" in th_rule

    return layout


def _required_variables(template_text: str) -> set[str]:
    """List the variables a Jinja template expects.

    Args:
        template_text: Full ``.jinja`` template content.

    Returns:
        Set of undeclared variable names.
    """
    try:
        from jinja2 import Environment, meta

        env = Environment()
        return meta.find_undeclared_variables(env.parse(template_text))
    except Exception:
        logger.warning("Could not parse template variables", exc_info=True)
        return set()


def _parse_content_blocks(content: str) -> list[dict[str, Any]]:
    """Split a content string into typed document blocks.

    Format: paragraphs separated by blank lines, ``# ``/``## ``/``### ``
    headings, ``- `` list items and markdown pipe tables.

    Args:
        content: Plain content string supplied by the caller.

    Returns:
        List of blocks: ``{"type": ..., "text": ...}`` or
        ``{"type": "table", "rows": [[...], ...]}``.
    """
    blocks: list[dict[str, Any]] = []
    lines = content.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line:
            continue
        if line.startswith("### "):
            blocks.append({"type": "heading3", "text": line[4:].strip()})
        elif line.startswith("## "):
            blocks.append({"type": "heading2", "text": line[3:].strip()})
        elif line.startswith("# "):
            blocks.append({"type": "heading1", "text": line[2:].strip()})
        elif line.startswith("- "):
            blocks.append({"type": "list_item", "text": line[2:].strip()})
        elif line.startswith("|") and line.endswith("|"):
            rows = [[cell.strip() for cell in line.strip("|").split("|")]]
            # Optional markdown separator row (|---|---|) is skipped.
            while index < len(lines):
                next_line = lines[index].strip()
                if not (next_line.startswith("|") and next_line.endswith("|")):
                    break
                cells = [cell.strip() for cell in next_line.strip("|").split("|")]
                index += 1
                if all(re.fullmatch(r":?-{2,}:?", cell or "-") for cell in cells):
                    continue
                rows.append(cells)
            if rows:
                width = len(rows[0])
                rows = [row + [""] * (width - len(row)) if len(row) < width else row[:width] for row in rows]
            blocks.append({"type": "table", "rows": rows})
        else:
            paragraph_lines = [line]
            while index < len(lines):
                next_line = lines[index].strip()
                if (
                    not next_line
                    or next_line.startswith(("# ", "## ", "### ", "- "))
                    or (next_line.startswith("|") and next_line.endswith("|"))
                ):
                    break
                paragraph_lines.append(next_line)
                index += 1
            blocks.append({"type": "paragraph", "text": " ".join(paragraph_lines)})
    return blocks


def _resolve_image(
    src: str, templates_dir: Path | None, temp_files: list[Path]
) -> tuple[Path, bool]:
    """Resolve a template image source to a local file.

    Args:
        src: Image URL or path from the template.
        templates_dir: Base for relative paths.
        temp_files: Registry of temporary files; downloads are appended
            before fetching so failures never leak temp files.

    Returns:
        Tuple ``(path, is_temp)``; ``is_temp`` marks files the caller must
        delete afterwards.

    Raises:
        OSError: When a local image does not exist or a download fails.
    """
    if src.startswith(("http://", "https://")):
        suffix = Path(src.split("?")[0]).suffix or ".png"
        handle, temp_name = tempfile.mkstemp(suffix=suffix)
        os.close(handle)
        temp_path = Path(temp_name)
        temp_files.append(temp_path)
        with urllib.request.urlopen(src, timeout=30) as response, open(
            temp_path, "wb"
        ) as target:
            shutil.copyfileobj(response, target)
        return temp_path, True
    path = Path(src)
    if not path.is_absolute() and templates_dir is not None:
        path = templates_dir / path
    if not path.is_file():
        raise OSError(f"Imagen del template no encontrada: {src}")
    return path, False


def _image_size_pt(path: Path, height_pt: float, max_width_pt: float) -> tuple[float, float]:
    """Compute drawn image size preserving aspect ratio.

    Args:
        path: Local image file.
        height_pt: Requested height in points (0 = natural height).
        max_width_pt: Maximum allowed width in points.

    Returns:
        Tuple ``(width_pt, height_pt)``.
    """
    from PIL import Image as PILImage

    with PILImage.open(str(path)) as image:
        width_px, height_px = image.size
    if height_px <= 0 or width_px <= 0:
        return max_width_pt, height_pt
    aspect = width_px / height_px
    drawn_height = height_pt if height_pt > 0 else max_width_pt / aspect
    drawn_width = drawn_height * aspect
    if drawn_width > max_width_pt:
        drawn_width = max_width_pt
        drawn_height = drawn_width / aspect
    return drawn_width, drawn_height


def _verify_pdf(path: Path, title: str, first_text: str = "") -> tuple[int, bool, str]:
    """Verify a generated PDF: pages, expected text and no logo overlap.

    Args:
        path: Generated PDF file.
        title: Title that must appear in the extracted text (may be empty).
        first_text: First content text that must appear (may be empty).

    Returns:
        Tuple ``(pages, ok, message)``.
    """
    from pdfminer.high_level import extract_pages, extract_text
    from pdfminer.layout import LTImage, LTTextBox

    try:
        pages = list(extract_pages(str(path)))
    except Exception as exc:
        return 0, False, f"No se pudo leer el PDF generado: {exc}"
    if not pages:
        return 0, False, "El PDF generado no tiene páginas."
    if title or first_text:
        # PDF text extraction inserts line breaks at wrap points: compare
        # with whitespace normalized on both sides.
        text = " ".join((extract_text(str(path)) or "").split())
        if title and " ".join(title.split()) not in text:
            return len(pages), False, "El título no aparece en el texto del PDF generado."
        if first_text and " ".join(first_text.split()) not in text:
            return len(pages), False, "El contenido no aparece en el texto del PDF generado."

    def _intersects(a: Any, b: Any) -> bool:
        return not (a.x1 <= b.x0 or b.x1 <= a.x0 or a.y1 <= b.y0 or b.y1 <= a.y0)

    for page in pages:
        images = [element for element in page if isinstance(element, LTImage)]
        texts = [element for element in page if isinstance(element, LTTextBox)]
        for image in images:
            for text_box in texts:
                if _intersects(image, text_box):
                    return len(pages), False, "El logo se superpone con el texto en el PDF generado."
    return len(pages), True, ""


def _verify_docx(path: Path, title: str, first_text: str) -> tuple[int, bool, str]:
    """Verify a generated DOCX by reopening it.

    Args:
        path: Generated DOCX file.
        title: Title that must appear (may be empty).
        first_text: First content text that must appear (may be empty).

    Returns:
        Tuple ``(paragraph_count, ok, message)``.
    """
    from docx import Document

    try:
        document = Document(str(path))
    except Exception as exc:
        return 0, False, f"No se pudo leer el DOCX generado: {exc}"
    texts = [paragraph.text for paragraph in document.paragraphs]
    joined = "\n".join(texts)
    if title and title.strip() not in joined:
        return len(texts), False, "El título no aparece en el DOCX generado."
    if first_text and first_text.strip() not in joined:
        return len(texts), False, "El contenido no aparece en el DOCX generado."
    return len(texts), True, ""


def _verify_xlsx(path: Path, title: str, first_text: str) -> tuple[int, bool, str]:
    """Verify a generated XLSX by reopening it.

    Args:
        path: Generated XLSX file.
        title: Title that must appear in some cell (may be empty).
        first_text: First content text that must appear (may be empty).

    Returns:
        Tuple ``(sheet_count, ok, message)``.
    """
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:
        return 0, False, f"No se pudo leer el XLSX generado: {exc}"
    values: list[str] = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows(values_only=True):
            for value in row:
                if value is not None:
                    values.append(str(value))
    joined = "\n".join(values)
    if title and title.strip() not in joined:
        return len(workbook.worksheets), False, "El título no aparece en el XLSX generado."
    if first_text and first_text.strip() not in joined:
        return len(workbook.worksheets), False, "El contenido no aparece en el XLSX generado."
    return len(workbook.worksheets), True, ""


def _verify_pptx(path: Path, title: str, first_text: str) -> tuple[int, bool, str]:
    """Verify a generated PPTX by reopening it.

    Args:
        path: Generated PPTX file.
        title: Title that must appear in some slide (may be empty).
        first_text: First content text that must appear (may be empty).

    Returns:
        Tuple ``(slide_count, ok, message)``.
    """
    from pptx import Presentation

    try:
        presentation = Presentation(str(path))
    except Exception as exc:
        return 0, False, f"No se pudo leer el PPTX generado: {exc}"
    texts: list[str] = []
    for slide in presentation.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                texts.append(shape.text)
            if shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        texts.append(cell.text)
    joined = "\n".join(texts)
    if title and title.strip() not in joined:
        return len(presentation.slides._sldIdLst), False, "El título no aparece en el PPTX generado."
    if first_text and first_text.strip() not in joined:
        return len(presentation.slides._sldIdLst), False, "El contenido no aparece en el PPTX generado."
    return len(presentation.slides._sldIdLst), True, ""


def _argb_color(value: Any) -> str | None:
    """Convert a CSS hex color to an ARGB string for openpyxl.

    Args:
        value: CSS color such as ``"#1a2b3c"`` (or None).

    Returns:
        ``"FF"``-prefixed uppercase ARGB hex, or None when unparsable.
    """
    text = str(value or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{6}", text):
        return "FF" + text.upper()
    if re.fullmatch(r"[0-9a-fA-F]{3}", text):
        return "FF" + "".join(ch * 2 for ch in text).upper()
    return None


def _rgb_color(value: Any):
    """Convert a CSS hex color to a pptx RGBColor.

    Args:
        value: CSS color such as ``"#1a2b3c"`` (or None).

    Returns:
        RGBColor instance, or None when unparsable.
    """
    from pptx.dml.color import RGBColor

    text = str(value or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{6}", text):
        return RGBColor.from_string(text.upper())
    if re.fullmatch(r"[0-9a-fA-F]{3}", text):
        return RGBColor.from_string("".join(ch * 2 for ch in text).upper())
    return None


_CONTENT_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")


def _extract_content_images(text: str) -> tuple[str, list[str]]:
    """Split markdown images out of a text block.

    Args:
        text: Block text possibly containing ``![alt](src)`` markdown.

    Returns:
        Tuple ``(clean_text, image_sources)`` with the image markdown removed.
    """
    sources = [match.group(2).strip() for match in _CONTENT_IMAGE_RE.finditer(text or "")]
    clean = _CONTENT_IMAGE_RE.sub("", text or "")
    return re.sub(r"\s+", " ", clean).strip(), sources


class DocsCreateMixin:
    """Native tool ``docs_create``: build PDF/DOCX/XLSX/PPTX documents from content and templates."""

    async def docs_create(
        self,
        content: str,
        output_path: str,
        title: str = "",
        template: str | None = None,
        format: str = "pdf",
        variables: dict | None = None,
    ) -> dict:
        """Create a PDF, DOCX, XLSX or PPTX document from content, optionally applying a template.

        The template (when given) is loaded and parsed by the tool itself:
        page margins, header/footer, logo, fonts, sizes, colors and title
        alignment come from the template. For ``pdf``/``docx`` the full
        template layout applies; for ``xlsx``/``pptx`` only fonts and colors
        are taken from it (spreadsheets and slides have no paged layout).

        Args:
            content: Document body as a plain string. Common markdown:
                paragraphs separated by blank lines, ``# ``/``## ``/``### ``
                headings, ``- `` list items and markdown pipe tables.
                Per format: ``pdf``/``docx`` render that markdown as-is;
                ``xlsx`` turns pipe tables into cell grids (use tables as
                the main structure); ``pptx`` turns each ``## `` heading
                into a slide, ``- `` items into bullets, pipe tables into
                slide tables, and images MUST be complete markdown
                ``![alt](url-or-path)`` inside the text.
            output_path: Absolute path of the file to create. Its extension
                must match ``format`` (``.pdf``, ``.docx``, ``.xlsx`` or
                ``.pptx``).
            title: Document title, rendered with the template's h1 style
                (sheet title in ``xlsx``, title slide in ``pptx``).
            template: Template name (file stem under the templates folder,
                without ``.jinja``). Omit for a plain document with defaults.
            format: Output format: ``pdf`` (default), ``docx``, ``xlsx``
                or ``pptx``.
            variables: Extra template variables beyond ``titulo``/``content``
                (keys are the variable names the template expects).

        Returns:
            dict with ``{status, message, data, usage}``. On success,
            ``data`` contains ``path``, ``size``, ``format``, ``template``
            and ``pages`` (PDF), ``paragraphs`` (DOCX), ``sheets`` (XLSX)
            or ``slides`` (PPTX).
        """
        temp_files: list[Path] = []
        build_started = False
        out: Path | None = None
        try:
            fmt = (format or "pdf").strip().lower()
            if fmt not in ("pdf", "docx", "xlsx", "pptx"):
                return make_error_response(
                    message=f"Formato no soportado: '{format}'. Usá 'pdf', 'docx', 'xlsx' o 'pptx'.",
                    usage=zero_usage(),
                )
            if not output_path or not str(output_path).strip():
                return make_error_response(
                    message="output_path es obligatorio: pasá la ruta absoluta del archivo a crear.",
                    usage=zero_usage(),
                )
            out = Path(str(output_path))
            expected_suffix = f".{fmt}"
            if out.suffix.lower() != expected_suffix:
                return make_error_response(
                    message=(
                        f"La extensión de output_path ('{out.suffix or 'ninguna'}') no coincide "
                        f"con el formato '{fmt}': debe terminar en '{expected_suffix}'."
                    ),
                    usage=zero_usage(),
                )
            if not out.is_absolute():
                return make_error_response(
                    message="output_path debe ser una ruta absoluta.",
                    usage=zero_usage(),
                )
            if not out.parent.is_dir():
                return make_error_response(
                    message=f"El directorio de salida no existe: {out.parent}",
                    usage=zero_usage(),
                )
            if not (content or "").strip() and not (title or "").strip():
                return make_error_response(
                    message="El documento está vacío: pasá contenido o título.",
                    usage=zero_usage(),
                )

            layout: dict[str, Any] = {
                "margins": {
                    "top": _DEFAULT_MARGIN_PT,
                    "right": _DEFAULT_MARGIN_PT,
                    "bottom": _DEFAULT_MARGIN_PT,
                    "left": _DEFAULT_MARGIN_PT,
                },
                "header": {"present": False, "height_pt": 0.0, "img_src": None, "img_height_pt": 0.0},
                "footer": {"present": False, "height_pt": 0.0, "img_src": None, "img_height_pt": 0.0, "text": ""},
                "body_font": "Helvetica",
                "body_size_pt": 12.0,
                "body_color": None,
                "h1_align": "left",
                "h1_size_pt": 24.0,
                "h1_color": None,
                "table_header_bg": None,
                "table_borders": False,
            }
            templates_dir: Path | None = None

            if template:
                # --- Explicit template permission check (deny by default) ---
                from backend.agent.utils.loop_helpers import _tool_call_ctx

                snapshot = _tool_call_ctx.get()
                if snapshot is not None and "template_permissions" in snapshot:
                    template_perms = snapshot.get("template_permissions")
                else:
                    template_perms = getattr(self, "_current_template_permissions", None)
                if template_perms is not None:
                    ruleset = dict_to_ruleset(template_perms)
                    if not ruleset or evaluate(template, "*", ruleset) != "allow":
                        logger.warning(
                            "Permission denied: template '%s' is not explicitly allowed.",
                            template,
                        )
                        return make_error_response(
                            message=f"Permiso denegado para el template '{template}'.",
                            usage=zero_usage(),
                        )

                template_path = find_template_folder(template)
                if not template_path:
                    return make_error_response(
                        message=f"Template '{template}' no encontrado.",
                        usage=zero_usage(),
                    )
                try:
                    template_text = Path(template_path).read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError) as exc:
                    return make_error_response(
                        message=f"Error leyendo el template '{template}': {exc}",
                        usage=zero_usage(),
                    )
                templates_dir = Path(template_path).parent

                provided = {"titulo": title or "", "contenido": content or ""}
                if variables:
                    provided.update({str(k): str(v) for k, v in variables.items()})
                missing = sorted(_required_variables(template_text) - set(provided))
                if missing:
                    return make_error_response(
                        message=(
                            f"Al template '{template}' le faltan variables: {', '.join(missing)}. "
                            "Pasálas en el parámetro 'variables' o pedíselas al usuario."
                        ),
                        usage=zero_usage(),
                    )
                try:
                    from jinja2 import Environment

                    rendered_text = Environment().from_string(template_text).render(**provided)
                except Exception as exc:
                    return make_error_response(
                        message=f"Error en la sintaxis del template '{template}': {exc}",
                        usage=zero_usage(),
                    )
                layout = _parse_template_layout(rendered_text)

            blocks = _parse_content_blocks(content or "")
            first_text = next((b["text"] for b in blocks if b.get("text")), "")

            def _generate() -> tuple[dict[str, Any] | None, str]:
                """Resolve images, build and verify the document (sync, in a thread)."""
                header_img: Path | None = None
                if layout["header"].get("img_src"):
                    header_img, _ = _resolve_image(
                        layout["header"]["img_src"], templates_dir, temp_files
                    )
                footer_img: Path | None = None
                if layout["footer"].get("img_src"):
                    footer_img, _ = _resolve_image(
                        layout["footer"]["img_src"], templates_dir, temp_files
                    )
                header_table = layout["header"].get("table")
                if header_table:
                    for row in header_table["rows"]:
                        for cell in row:
                            if cell.get("img_src"):
                                resolved, _ = _resolve_image(
                                    cell["img_src"], templates_dir, temp_files
                                )
                                cell["img_path"] = str(resolved)
                if fmt == "pdf":
                    self._build_pdf(layout, title or "", blocks, out, header_img, footer_img)
                    pages, ok, msg = _verify_pdf(out, title or "", first_text)
                    if not ok:
                        return None, msg
                    return {
                        "path": str(out),
                        "size": out.stat().st_size,
                        "format": fmt,
                        "template": template,
                        "pages": pages,
                    }, ""
                if fmt == "docx":
                    self._build_docx(layout, title or "", blocks, out, header_img, footer_img)
                    count, ok, msg = _verify_docx(out, title or "", first_text)
                    if not ok:
                        return None, msg
                    return {
                        "path": str(out),
                        "size": out.stat().st_size,
                        "format": fmt,
                        "template": template,
                        "paragraphs": count,
                    }, ""
                if fmt == "xlsx":
                    self._build_xlsx(layout, title or "", blocks, out)
                    sheets, ok, msg = _verify_xlsx(out, title or "", first_text)
                    if not ok:
                        return None, msg
                    return {
                        "path": str(out),
                        "size": out.stat().st_size,
                        "format": fmt,
                        "template": template,
                        "sheets": sheets,
                    }, ""
                self._build_pptx(layout, title or "", blocks, out, templates_dir, temp_files)
                slides, ok, msg = _verify_pptx(out, title or "", first_text)
                if not ok:
                    return None, msg
                return {
                    "path": str(out),
                    "size": out.stat().st_size,
                    "format": fmt,
                    "template": template,
                    "slides": slides,
                }, ""

            build_started = True
            data, error_msg = await asyncio.to_thread(_generate)
            if data is None:
                try:
                    out.unlink(missing_ok=True)
                except OSError:
                    pass
                return make_error_response(message=error_msg, usage=zero_usage())
            return make_success_response(
                message=f"Documento {fmt.upper()} creado en {out}",
                data=data,
                usage=zero_usage(),
            )
        except OSError as exc:
            if build_started and out is not None:
                try:
                    out.unlink(missing_ok=True)
                except OSError:
                    pass
            logger.warning("docs_create file error: %s", exc)
            return make_error_response(message=str(exc), usage=zero_usage())
        except Exception as exc:
            if build_started and out is not None:
                try:
                    out.unlink(missing_ok=True)
                except OSError:
                    pass
            logger.exception("Error in docs_create: %s", exc)
            return make_error_response(message=f"Error creando el documento: {exc}", usage=zero_usage())
        finally:
            for temp_file in temp_files:
                temp_file.unlink(missing_ok=True)

    def _build_pdf(
        self,
        layout: dict[str, Any],
        title: str,
        blocks: list[dict[str, Any]],
        out: Path,
        header_img: Path | None,
        footer_img: Path | None,
    ) -> dict[str, Any]:
        """Build the PDF with reportlab Platypus.

        Args:
            layout: Layout parsed from the template.
            title: Document title (may be empty).
            blocks: Content blocks from ``_parse_content_blocks``.
            out: Output path.
            header_img: Resolved header logo file, if any.
            footer_img: Resolved footer image file, if any.

        Returns:
            Dict with build stats (currently unused beyond diagnostics).
        """
        from reportlab.lib.colors import HexColor
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import (
            Image as RLImage,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )

        margins = layout["margins"]
        header = layout["header"]
        footer = layout["footer"]
        top_margin = margins["top"] + (header["height_pt"] if header["present"] else 0.0)
        bottom_margin = margins["bottom"] + (footer["height_pt"] if footer["present"] else 0.0)
        available_width = A4[0] - margins["left"] - margins["right"]

        def _color(value: str | None) -> Any:
            if not value:
                return None
            try:
                return HexColor(value.strip())
            except Exception:
                return None

        body_color = _color(layout.get("body_color"))
        h1_color = _color(layout.get("h1_color"))

        def _pdf_font(bold: bool) -> str:
            family = str(layout.get("body_font") or "").lower()
            if "times" in family:
                return "Times-Bold" if bold else "Times-Roman"
            if "courier" in family:
                return "Courier-Bold" if bold else "Courier"
            return "Helvetica-Bold" if bold else "Helvetica"

        body_kwargs: dict[str, Any] = {}
        if body_color is not None:
            body_kwargs["textColor"] = body_color
        body_style = ParagraphStyle(
            "docs_create_body",
            fontName=_pdf_font(False),
            fontSize=layout["body_size_pt"],
            leading=layout["body_size_pt"] * 1.35,
            spaceAfter=6,
            **body_kwargs,
        )
        h1_kwargs: dict[str, Any] = {}
        if h1_color is not None:
            h1_kwargs["textColor"] = h1_color
        h1_style = ParagraphStyle(
            "docs_create_h1",
            fontName=_pdf_font(True),
            fontSize=layout["h1_size_pt"],
            leading=layout["h1_size_pt"] * 1.25,
            alignment=1 if layout["h1_align"] == "center" else 0,
            spaceBefore=12,
            spaceAfter=8,
            **h1_kwargs,
        )
        h2_style = ParagraphStyle(
            "docs_create_h2",
            parent=h1_style,
            fontSize=max(layout["h1_size_pt"] * 0.7, 14),
            alignment=0,
        )
        h3_style = ParagraphStyle(
            "docs_create_h3",
            parent=h1_style,
            fontSize=max(layout["h1_size_pt"] * 0.55, 12),
            alignment=0,
        )

        story: list[Any] = []
        if title.strip():
            story.append(Paragraph(xml_escape(title.strip()), h1_style))
            story.append(Spacer(1, 4 * mm))
        for block in blocks:
            block_type = block["type"]
            if block_type == "heading1":
                story.append(Paragraph(xml_escape(block["text"]), h1_style))
            elif block_type == "heading2":
                story.append(Paragraph(xml_escape(block["text"]), h2_style))
            elif block_type == "heading3":
                story.append(Paragraph(xml_escape(block["text"]), h3_style))
            elif block_type == "list_item":
                story.append(
                    Paragraph(xml_escape(block["text"]), body_style, bulletText="•")
                )
            elif block_type == "table":
                rows = block["rows"]
                if not rows:
                    continue
                table_data = [
                    [Paragraph(xml_escape(cell), body_style) for cell in row] for row in rows
                ]
                table = Table(table_data, colWidths=[available_width / len(rows[0])] * len(rows[0]))
                style_commands = [("VALIGN", (0, 0), (-1, -1), "TOP")]
                if layout.get("table_borders"):
                    style_commands.append(("GRID", (0, 0), (-1, -1), 0.5, HexColor("#999999")))
                header_bg = _color(layout.get("table_header_bg"))
                if header_bg is not None:
                    style_commands.append(("BACKGROUND", (0, 0), (-1, 0), header_bg))
                table.setStyle(TableStyle(style_commands))
                story.append(table)
                story.append(Spacer(1, 4 * mm))
            else:
                story.append(Paragraph(xml_escape(block["text"]), body_style))

        def _draw_header_table(canvas: Any, table: dict[str, Any]) -> None:
            """Draw a parsed header table: borders, cell text and logos."""
            width_raw = (table.get("width_raw") or "").strip()
            available_width = A4[0] - margins["left"] - margins["right"]
            if width_raw.endswith("%"):
                try:
                    percent = float(width_raw.rstrip("%") or 100)
                except ValueError:
                    percent = 100.0
                total_width = available_width * percent / 100.0
                x0 = margins["left"]
            elif width_raw and _css_length_to_pt(width_raw) > 0:
                total_width = _css_length_to_pt(width_raw)
                x0 = max(0.0, (A4[0] - total_width) / 2)
            else:
                total_width = available_width
                x0 = margins["left"]
            col_count = table["col_count"]
            widths: list[float | None] = [None] * col_count
            col = 0
            for cell in table["rows"][0]:
                if cell["width_pt"] > 0:
                    per_col = cell["width_pt"] / cell["colspan"]
                    for offset in range(cell["colspan"]):
                        if col + offset < col_count:
                            widths[col + offset] = per_col
                col += cell["colspan"]
            known = sum(w for w in widths if w)
            unknown = widths.count(None)
            share = max(total_width - known, 0.0) / unknown if unknown else 0.0
            col_widths = [w if w else share for w in widths]
            row_height = header["height_pt"] / max(len(table["rows"]), 1)
            band_top = A4[1] - margins["top"]
            occupied: set[tuple[int, int]] = set()
            for row_index, row in enumerate(table["rows"]):
                col = 0
                for cell in row:
                    while (row_index, col) in occupied:
                        col += 1
                    cell_x = x0 + sum(col_widths[:col])
                    cell_w = sum(col_widths[col:col + cell["colspan"]])
                    cell_top = band_top - row_index * row_height
                    cell_h = row_height * cell["rowspan"]
                    cell_bottom = cell_top - cell_h
                    for r in range(row_index, row_index + cell["rowspan"]):
                        for c in range(col, col + cell["colspan"]):
                            occupied.add((r, c))
                    if cell["border"]:
                        canvas.rect(cell_x, cell_bottom, cell_w, cell_h, stroke=1, fill=0)
                    if cell.get("img_path"):
                        img_h = header["img_height_pt"] or cell_h * 0.8
                        width_pt, height_pt = _image_size_pt(
                            Path(cell["img_path"]), img_h, cell_w
                        )
                        if cell["align"] == "center":
                            img_x = cell_x + (cell_w - width_pt) / 2
                        elif cell["align"] == "right":
                            img_x = cell_x + cell_w - width_pt - 2 * mm
                        else:
                            img_x = cell_x + 2 * mm
                        img_y = cell_bottom + (cell_h - height_pt) / 2
                        canvas.drawImage(
                            str(cell["img_path"]), img_x, img_y,
                            width=width_pt, height=height_pt,
                            preserveAspectRatio=True, anchor="n", mask="auto",
                        )
                    elif cell["text"]:
                        size = cell["font_pt"] or layout["body_size_pt"]
                        canvas.setFont(_pdf_font(False), size)
                        color = _color(cell.get("color")) if cell.get("color") else None
                        if color is not None:
                            canvas.setFillColor(color)
                        baseline = cell_bottom + (cell_h - size) / 2 + size * 0.35
                        if cell["align"] == "center":
                            canvas.drawCentredString(
                                cell_x + cell_w / 2, baseline, cell["text"]
                            )
                        elif cell["align"] == "right":
                            canvas.drawRightString(
                                cell_x + cell_w - 2 * mm, baseline, cell["text"]
                            )
                        else:
                            canvas.drawString(cell_x + 2 * mm, baseline, cell["text"])
                        if color is not None:
                            canvas.setFillColorRGB(0, 0, 0)
                    col += cell["colspan"]

        def _draw_header(canvas: Any, doc: Any) -> None:
            if not header["present"]:
                return
            if header.get("table"):
                _draw_header_table(canvas, header["table"])
                return
            if header_img is None:
                text = (header.get("text") or "").strip()
                if text:
                    canvas.setFont(_pdf_font(False), layout["body_size_pt"])
                    box_top = A4[1] - margins["top"]
                    canvas.drawCentredString(
                        A4[0] / 2, box_top - header["height_pt"] / 2, text
                    )
                return
            img_height = header["img_height_pt"] or header["height_pt"]
            width_pt, height_pt = _image_size_pt(header_img, img_height, available_width)
            x = (A4[0] - width_pt) / 2
            box_top = A4[1] - margins["top"]
            y = box_top - (header["height_pt"] - height_pt) / 2 - height_pt
            canvas.drawImage(
                str(header_img), x, y, width=width_pt, height=height_pt,
                preserveAspectRatio=True, anchor="n", mask="auto",
            )

        def _draw_footer(canvas: Any, doc: Any) -> None:
            if footer_img is not None and footer["present"]:
                img_height = footer["img_height_pt"] or footer["height_pt"]
                width_pt, height_pt = _image_size_pt(footer_img, img_height, available_width)
                x = (A4[0] - width_pt) / 2
                y = margins["bottom"] + (footer["height_pt"] - height_pt) / 2
                canvas.drawImage(
                    str(footer_img), x, y, width=width_pt, height=height_pt,
                    preserveAspectRatio=True, anchor="n", mask="auto",
                )
                return
            text = (footer.get("text") or "").strip()
            if footer["present"] and text:
                text = text.replace("counter(page)", str(canvas.getPageNumber()))
                canvas.setFont("Helvetica", 9)
                color = _color(footer.get("color")) if footer.get("color") else None
                if color is not None:
                    canvas.setFillColor(color)
                y = margins["bottom"] + 4 * mm
                align = footer.get("align", "center")
                if align == "left":
                    canvas.drawString(margins["left"], y, text)
                elif align == "right":
                    canvas.drawRightString(A4[0] - margins["right"], y, text)
                else:
                    canvas.drawCentredString(A4[0] / 2, y, text)
                if color is not None:
                    canvas.setFillColorRGB(0, 0, 0)

        def _on_page(canvas: Any, doc: Any) -> None:
            _draw_header(canvas, doc)
            _draw_footer(canvas, doc)

        doc = SimpleDocTemplate(
            str(out),
            pagesize=A4,
            leftMargin=margins["left"],
            rightMargin=margins["right"],
            topMargin=top_margin,
            bottomMargin=bottom_margin,
        )
        doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
        return {"path": str(out)}

    def _build_docx(
        self,
        layout: dict[str, Any],
        title: str,
        blocks: list[dict[str, Any]],
        out: Path,
        header_img: Path | None,
        footer_img: Path | None,
    ) -> dict[str, Any]:
        """Build the DOCX with python-docx.

        Args:
            layout: Layout parsed from the template.
            title: Document title (may be empty).
            blocks: Content blocks from ``_parse_content_blocks``.
            out: Output path.
            header_img: Resolved header logo file, if any.
            footer_img: Resolved footer image file, if any.

        Returns:
            Dict with build stats (currently unused beyond diagnostics).
        """
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml.ns import qn
        from docx.oxml import OxmlElement
        from docx.shared import Mm, Pt

        def _mm(pt_value: float) -> float:
            return pt_value * 25.4 / 72.0

        margins = layout["margins"]
        header = layout["header"]
        footer = layout["footer"]

        document = Document()
        section = document.sections[0]
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Mm(_mm(margins["top"] + (header["height_pt"] if header["present"] else 0.0)))
        section.bottom_margin = Mm(_mm(margins["bottom"] + (footer["height_pt"] if footer["present"] else 0.0)))
        section.left_margin = Mm(_mm(margins["left"]))
        section.right_margin = Mm(_mm(margins["right"]))

        available_width_mm = 210 - _mm(margins["left"]) - _mm(margins["right"])

        def _set_cell_borders(cell: Any) -> None:
            """Draw single black borders on a DOCX table cell.

            Args:
                cell: python-docx table cell to border.
            """
            tc_pr = cell._tc.get_or_add_tcPr()
            borders = OxmlElement("w:tcBorders")
            for edge in ("top", "left", "bottom", "right"):
                element = OxmlElement(f"w:{edge}")
                element.set(qn("w:val"), "single")
                element.set(qn("w:sz"), "4")
                element.set(qn("w:color"), "000000")
                borders.append(element)
            tc_pr.append(borders)

        def _align_of(value: str) -> Any:
            """Map a CSS ``text-align`` value to a DOCX alignment.

            Args:
                value: ``left``, ``center`` or ``right``.

            Returns:
                The matching ``WD_ALIGN_PARAGRAPH`` member.
            """
            if value == "center":
                return WD_ALIGN_PARAGRAPH.CENTER
            if value == "right":
                return WD_ALIGN_PARAGRAPH.RIGHT
            return WD_ALIGN_PARAGRAPH.LEFT

        header_table = header.get("table")
        if header["present"] and header_table:
            rows_data = header_table["rows"]
            width_raw = (header_table.get("width_raw") or "").strip()
            if width_raw.endswith("%"):
                try:
                    percent = float(width_raw.rstrip("%") or 100)
                except ValueError:
                    percent = 100.0
                table_width_mm = available_width_mm * percent / 100.0
                table_indent_mm = _mm(margins["left"])
            elif width_raw and _css_length_to_pt(width_raw) > 0:
                table_width_mm = _mm(_css_length_to_pt(width_raw))
                table_indent_mm = max(0.0, (210.0 - table_width_mm) / 2)
            else:
                table_width_mm = available_width_mm
                table_indent_mm = _mm(margins["left"])
            doc_table = section.header.add_table(
                len(rows_data), header_table["col_count"], Mm(table_width_mm)
            )
            doc_table.autofit = False
            tbl_ind = OxmlElement("w:tblInd")
            tbl_ind.set(qn("w:w"), str(round(table_indent_mm * 1440.0 / 25.4)))
            tbl_ind.set(qn("w:type"), "dxa")
            doc_table._tbl.tblPr.append(tbl_ind)
            col_widths_mm: list[float | None] = [None] * header_table["col_count"]
            col = 0
            for cell in rows_data[0]:
                if cell["width_pt"] > 0:
                    per_col_mm = _mm(cell["width_pt"] / cell["colspan"])
                    for offset in range(cell["colspan"]):
                        if col + offset < len(col_widths_mm):
                            col_widths_mm[col + offset] = per_col_mm
                col += cell["colspan"]
            known_mm = sum(w for w in col_widths_mm if w)
            unknown_cols = col_widths_mm.count(None)
            share_mm = (
                max(table_width_mm - known_mm, 0.0) / unknown_cols
                if unknown_cols
                else 0.0
            )
            for index, width_mm in enumerate(col_widths_mm):
                doc_table.columns[index].width = Mm(
                    width_mm if width_mm else share_mm
                )
            row_height_pt = header["height_pt"] / max(len(rows_data), 1)
            occupied: set[tuple[int, int]] = set()
            for row_index, row in enumerate(rows_data):
                col = 0
                for cell in row:
                    while (row_index, col) in occupied:
                        col += 1
                    target = doc_table.cell(row_index, col)
                    if cell["rowspan"] > 1 or cell["colspan"] > 1:
                        target = target.merge(
                            doc_table.cell(
                                row_index + cell["rowspan"] - 1,
                                col + cell["colspan"] - 1,
                            )
                        )
                    for r in range(row_index, row_index + cell["rowspan"]):
                        for c in range(col, col + cell["colspan"]):
                            occupied.add((r, c))
                    if cell["border"]:
                        _set_cell_borders(target)
                    paragraph = target.paragraphs[0]
                    paragraph.alignment = _align_of(cell["align"])
                    if cell.get("img_path"):
                        img_h = (
                            header["img_height_pt"]
                            or row_height_pt * cell["rowspan"] * 0.8
                        )
                        width_pt, height_pt = _image_size_pt(
                            Path(cell["img_path"]), img_h,
                            available_width_mm * 72.0 / 25.4,
                        )
                        paragraph.add_run().add_picture(
                            str(cell["img_path"]),
                            width=Mm(_mm(width_pt)), height=Mm(_mm(height_pt)),
                        )
                    elif cell["text"]:
                        run = paragraph.add_run(cell["text"])
                        if cell["font_pt"]:
                            run.font.size = Pt(cell["font_pt"])
                        if cell.get("color"):
                            try:
                                from docx.shared import RGBColor

                                run.font.color.rgb = RGBColor.from_string(
                                    str(cell["color"]).lstrip("#")
                                )
                            except Exception:
                                pass
                    col += cell["colspan"]
        elif header["present"] and header_img is not None:
            header_paragraph = section.header.paragraphs[0]
            header_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            img_height = header["img_height_pt"] or header["height_pt"]
            width_pt, height_pt = _image_size_pt(header_img, img_height, available_width_mm * 72.0 / 25.4)
            header_paragraph.add_run().add_picture(str(header_img), width=Mm(_mm(width_pt)), height=Mm(_mm(height_pt)))
        elif header["present"] and (header.get("text") or "").strip():
            header_paragraph = section.header.paragraphs[0]
            header_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            header_paragraph.add_run(header["text"].strip())

        if footer["present"]:
            footer_paragraph = section.footer.paragraphs[0]
            footer_paragraph.alignment = _align_of(footer.get("align", "center"))
            if footer_img is not None:
                img_height = footer["img_height_pt"] or footer["height_pt"]
                width_pt, height_pt = _image_size_pt(footer_img, img_height, available_width_mm * 72.0 / 25.4)
                footer_paragraph.add_run().add_picture(str(footer_img), width=Mm(_mm(width_pt)), height=Mm(_mm(height_pt)))
            elif (footer.get("text") or "").strip():
                text = footer["text"].strip()
                if "counter(page)" in text:
                    before, _, after = text.partition("counter(page)")
                    if before:
                        footer_paragraph.add_run(before)
                    run = footer_paragraph.add_run()
                    field_begin = OxmlElement("w:fldChar")
                    field_begin.set(qn("w:fldCharType"), "begin")
                    run._r.append(field_begin)
                    run2 = footer_paragraph.add_run()
                    instr = OxmlElement("w:instrText")
                    instr.set(qn("xml:space"), "preserve")
                    instr.text = " PAGE "
                    run2._r.append(instr)
                    run3 = footer_paragraph.add_run()
                    field_separate = OxmlElement("w:fldChar")
                    field_separate.set(qn("w:fldCharType"), "separate")
                    run3._r.append(field_separate)
                    run4 = footer_paragraph.add_run("1")
                    run5 = footer_paragraph.add_run()
                    field_end = OxmlElement("w:fldChar")
                    field_end.set(qn("w:fldCharType"), "end")
                    run5._r.append(field_end)
                    if after:
                        footer_paragraph.add_run(after)
                else:
                    footer_paragraph.add_run(text)
            if footer.get("color"):
                try:
                    from docx.shared import RGBColor

                    rgb = RGBColor.from_string(str(footer["color"]).lstrip("#"))
                    for run in footer_paragraph.runs:
                        run.font.color.rgb = rgb
                except Exception:
                    pass

        normal_style = document.styles["Normal"]
        normal_style.font.name = layout["body_font"]
        normal_style.font.size = Pt(layout["body_size_pt"])
        if layout.get("body_color"):
            try:
                from docx.shared import RGBColor

                normal_style.font.color.rgb = RGBColor.from_string(
                    str(layout["body_color"]).lstrip("#")
                )
            except Exception:
                pass

        def _style_h1(paragraph: Any) -> None:
            """Apply template h1 alignment, size and color to a heading."""
            if layout["h1_align"] == "center":
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in paragraph.runs:
                run.font.size = Pt(layout["h1_size_pt"])
                if layout.get("h1_color"):
                    try:
                        from docx.shared import RGBColor

                        run.font.color.rgb = RGBColor.from_string(
                            str(layout["h1_color"]).lstrip("#")
                        )
                    except Exception:
                        pass

        if title.strip():
            _style_h1(document.add_heading(title.strip(), level=1))

        for block in blocks:
            block_type = block["type"]
            if block_type == "heading1":
                _style_h1(document.add_heading(block["text"], level=1))
            elif block_type == "heading2":
                document.add_heading(block["text"], level=2)
            elif block_type == "heading3":
                document.add_heading(block["text"], level=3)
            elif block_type == "list_item":
                document.add_paragraph(block["text"], style="List Bullet")
            elif block_type == "table":
                rows = block["rows"]
                if not rows:
                    continue
                table = document.add_table(rows=len(rows), cols=len(rows[0]))
                if layout.get("table_borders"):
                    table.style = "Table Grid"
                header_bg = layout.get("table_header_bg")
                for row_index, row in enumerate(rows):
                    for col_index, cell_text in enumerate(row):
                        cell = table.cell(row_index, col_index)
                        cell.text = cell_text
                        if row_index == 0 and header_bg:
                            shading = OxmlElement("w:shd")
                            shading.set(qn("w:fill"), str(header_bg).lstrip("#"))
                            cell._tc.get_or_add_tcPr().append(shading)
            else:
                document.add_paragraph(block["text"])

        document.save(str(out))
        return {"path": str(out)}

    def _build_xlsx(
        self,
        layout: dict[str, Any],
        title: str,
        blocks: list[dict[str, Any]],
        out: Path,
    ) -> dict[str, Any]:
        """Build an XLSX workbook from content blocks.

        Headings become styled rows, paragraphs/list items become rows and
        pipe tables become bordered cell grids with a filled header row.
        Fonts and colors come from the template layout when present.

        Args:
            layout: Parsed template layout (fonts/colors).
            title: Document title (sheet name and first row).
            blocks: Parsed content blocks.
            out: Destination ``.xlsx`` path.

        Returns:
            Dict with the created ``path``.
        """
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = (title or "Documento").strip()[:31] or "Documento"
        font_name = (
            str(layout.get("body_font") or "Calibri").split(",")[0].strip().strip("'\"")
            or "Calibri"
        )
        body_color = _argb_color(layout.get("body_color"))
        h1_color = _argb_color(layout.get("h1_color"))
        header_fill = PatternFill(
            "solid", fgColor=_argb_color(layout.get("table_header_bg")) or "FFD9D9D9"
        )
        thin = Side(style="thin", color="FFBFBFBF")
        cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)
        h1_size = float(layout.get("h1_size_pt") or 18)
        column_widths: dict[int, int] = {}

        def _track_width(column: int, value: str) -> None:
            column_widths[column] = max(column_widths.get(column, 0), len(value))

        row = 1
        if title:
            cell = sheet.cell(row=row, column=1, value=title)
            cell.font = Font(name=font_name, size=h1_size, bold=True, color=h1_color)
            _track_width(1, title)
            row += 2
        for block in blocks:
            block_type = block["type"]
            if block_type == "table":
                for row_index, cells in enumerate(block["rows"]):
                    for column_index, value in enumerate(cells, start=1):
                        cell_value: Any = value
                        number_format = None
                        if row_index > 0 and re.fullmatch(r"-?\d+", value or ""):
                            cell_value = int(value)
                            number_format = "#,##0"
                        elif row_index > 0 and re.fullmatch(r"-?\d+\.\d+", value or ""):
                            cell_value = float(value)
                            number_format = "#,##0.00"
                        cell = sheet.cell(row=row, column=column_index, value=cell_value)
                        if number_format:
                            cell.number_format = number_format
                        cell.font = Font(
                            name=font_name,
                            size=11,
                            bold=row_index == 0,
                            color=body_color,
                        )
                        cell.border = cell_border
                        cell.alignment = Alignment(vertical="center", wrap_text=True)
                        if row_index == 0:
                            cell.fill = header_fill
                        _track_width(column_index, value)
                    row += 1
                row += 1
                continue
            text = str(block.get("text") or "")
            if not text:
                continue
            cell = sheet.cell(row=row, column=1)
            if block_type == "heading1":
                cell.value = text
                cell.font = Font(name=font_name, size=h1_size, bold=True, color=h1_color)
            elif block_type == "heading2":
                cell.value = text
                cell.font = Font(name=font_name, size=14, bold=True, color=body_color)
            elif block_type == "heading3":
                cell.value = text
                cell.font = Font(name=font_name, size=12, bold=True, color=body_color)
            elif block_type == "list_item":
                cell.value = f"• {text}"
                cell.font = Font(name=font_name, size=11, color=body_color)
            else:
                cell.value = text
                cell.font = Font(name=font_name, size=11, color=body_color)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            _track_width(1, text)
            row += 1
        for column, width in column_widths.items():
            sheet.column_dimensions[get_column_letter(column)].width = min(
                max(width + 2, 10), 60
            )
        workbook.save(str(out))
        return {"path": str(out)}

    def _build_pptx(
        self,
        layout: dict[str, Any],
        title: str,
        blocks: list[dict[str, Any]],
        out: Path,
        templates_dir: Path | None,
        temp_files: list[Path],
    ) -> dict[str, Any]:
        """Build a PPTX presentation from content blocks.

        The first slide is the title slide; each ``heading2`` (or later
        ``heading1``) starts a content slide, list items and paragraphs
        become bullets, pipe tables become slide tables and markdown
        images inside the text are embedded as pictures.

        Args:
            layout: Parsed template layout (fonts/colors).
            title: Document title for the title slide.
            blocks: Parsed content blocks.
            out: Destination ``.pptx`` path.
            templates_dir: Base folder to resolve relative image paths.
            temp_files: Registry for downloaded/decoded temp images.

        Returns:
            Dict with the created ``path``.
        """
        from pptx import Presentation
        from pptx.util import Inches, Pt

        presentation = Presentation()
        # Fixed 16:9 canvas set before adding slides; every position below
        # is derived from the real slide size, never assumed.
        presentation.slide_width = Inches(13.333)
        presentation.slide_height = Inches(7.5)
        slide_w_in = presentation.slide_width.inches
        slide_h_in = presentation.slide_height.inches
        margin_in = 0.5
        content_w_in = slide_w_in - 2 * margin_in
        font_name = (
            str(layout.get("body_font") or "Calibri").split(",")[0].strip().strip("'\"")
            or "Calibri"
        )
        title_color = _rgb_color(layout.get("h1_color"))
        body_color = _rgb_color(layout.get("body_color"))
        h1_size = float(layout.get("h1_size_pt") or 32)
        doc_title = (title or "").strip() or next(
            (str(b.get("text") or "") for b in blocks if b["type"] == "heading1"), ""
        )

        def _style_run(run: Any, size: float, color: Any, bold: bool = False) -> None:
            run.font.name = font_name
            run.font.size = Pt(size)
            run.font.bold = bold
            if color is not None:
                run.font.color.rgb = color

        def _set_title(slide: Any, text: str, size: float) -> None:
            if slide.shapes.title is None or not text:
                return
            slide.shapes.title.text = text
            for paragraph in slide.shapes.title.text_frame.paragraphs:
                for run in paragraph.runs:
                    _style_run(run, size, title_color, bold=True)

        def _add_bullet(slide: Any, text: str, bold: bool = False) -> None:
            body = None
            for placeholder in slide.placeholders:
                if placeholder.placeholder_format.idx == 1:
                    body = placeholder
                    break
            if body is None:
                body = slide.shapes.add_textbox(
                    Inches(margin_in),
                    Inches(1.6),
                    Inches(content_w_in),
                    Inches(slide_h_in - 2.1),
                )
            text_frame = body.text_frame
            paragraph = text_frame.paragraphs[0] if not text_frame.paragraphs[0].text else text_frame.add_paragraph()
            paragraph.text = ""
            run = paragraph.add_run()
            run.text = text
            _style_run(run, 18, body_color, bold=bold)
            paragraph.level = 0

        def _add_images(slide: Any, sources: list[str]) -> None:
            from PIL import Image as PILImage

            top = 4.3
            for src in sources:
                try:
                    if src.startswith("data:"):
                        header, _, payload = src.partition(",")
                        suffix = ".png" if "png" in header else ".jpg"
                        handle, temp_name = tempfile.mkstemp(suffix=suffix)
                        os.close(handle)
                        temp_path = Path(temp_name)
                        temp_files.append(temp_path)
                        temp_path.write_bytes(base64.b64decode(payload))
                        image_path = temp_path
                    else:
                        image_path, _ = _resolve_image(src, templates_dir, temp_files)
                    with PILImage.open(str(image_path)) as image:
                        img_w, img_h = image.size
                    aspect = (img_w / img_h) if img_h > 0 else 1.0
                    max_h_in = max(slide_h_in - top - margin_in, 0.5)
                    width_in = min(content_w_in, max_h_in * aspect)
                    height_in = width_in / aspect if aspect > 0 else max_h_in
                    slide.shapes.add_picture(
                        str(image_path),
                        Inches(margin_in),
                        Inches(top),
                        width=Inches(width_in),
                        height=Inches(height_in),
                    )
                    top += height_in + 0.2
                except Exception as exc:
                    logger.warning("pptx image skipped (%s): %s", src[:80], exc)

        title_slide = presentation.slides.add_slide(presentation.slide_layouts[0])
        _set_title(title_slide, doc_title, h1_size)
        subtitle = next(
            (str(b.get("text") or "") for b in blocks if b["type"] == "paragraph"), ""
        )
        if subtitle and len(title_slide.placeholders) > 1:
            clean_subtitle, subtitle_images = _extract_content_images(subtitle)
            if clean_subtitle:
                title_slide.placeholders[1].text = clean_subtitle
            _add_images(title_slide, subtitle_images)

        current_slide = None
        current_heading = doc_title
        skip_first_h1 = True
        for block in blocks:
            block_type = block["type"]
            if block_type == "heading1":
                if skip_first_h1 and str(block.get("text") or "") == doc_title:
                    skip_first_h1 = False
                    continue
                skip_first_h1 = False
                current_heading = str(block.get("text") or "")
                current_slide = presentation.slides.add_slide(
                    presentation.slide_layouts[1]
                )
                _set_title(current_slide, current_heading, 28)
                continue
            if block_type == "heading2":
                skip_first_h1 = False
                current_heading = str(block.get("text") or "")
                current_slide = presentation.slides.add_slide(
                    presentation.slide_layouts[1]
                )
                _set_title(current_slide, current_heading, 28)
                continue
            if block_type == "table":
                table_slide = presentation.slides.add_slide(
                    presentation.slide_layouts[5]
                )
                _set_title(table_slide, current_heading, 28)
                rows = block["rows"]
                if rows:
                    frame = table_slide.shapes.add_table(
                        len(rows),
                        len(rows[0]),
                        Inches(margin_in),
                        Inches(1.6),
                        Inches(content_w_in),
                        Inches(slide_h_in - 2.1),
                    )
                    table = frame.table
                    for row_index, cells in enumerate(rows):
                        for column_index, value in enumerate(cells):
                            cell = table.cell(row_index, column_index)
                            cell.text = value
                            for paragraph in cell.text_frame.paragraphs:
                                for run in paragraph.runs:
                                    _style_run(
                                        run, 14, body_color, bold=row_index == 0
                                    )
                current_slide = table_slide
                continue
            text, images = _extract_content_images(str(block.get("text") or ""))
            if current_slide is None:
                current_slide = presentation.slides.add_slide(
                    presentation.slide_layouts[1]
                )
                _set_title(current_slide, current_heading, 28)
            if text:
                _add_bullet(current_slide, text, bold=block_type == "heading3")
            if images:
                _add_images(current_slide, images)

        presentation.save(str(out))
        return {"path": str(out)}
