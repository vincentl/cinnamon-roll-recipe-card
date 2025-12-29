#!/usr/bin/env python3
"""
Generate a multi-page recipe PDF from a JSON file.

USAGE:
    python recipe-card-from-json.py --json recipe.json --output recipe.pdf
        [--columns 2] [--column-gutter 14] [--card-padding 8]

JSON shape (abridged):
{
  "title": "Milkbar Carrot Graham Cake",
  "yield": "12 slices",
  "version": "v0.0.0",
  "source": "Author Name",
  "license": ["License: CC BY-NC-SA 4.0", "🅭🅯🄎"],  # optional second entry for CC glyphs
  "components": [
    {
      "name": "Carrot Cake",
      "equipment": [["Quarter-sheet pan 9×13 in (23×33 cm)"]],  # optional, single-column rows
      "ingredients": [["Butter, room temp", "230 grams"], ...],   # list of [name, amount]
      "instructions": ["Heat the oven to 350°F.", ...]            # list of strings
    },
    ...
  ]
}
"""

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

# ReportLab
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    PageTemplate,
    Paragraph,
    KeepInFrame,
    KeepTogether,
    Spacer,
    Table,
    TableStyle,
)

# -----------------------------------------------------------------------------
# Load & validate
# -----------------------------------------------------------------------------

def load_recipe_json(path: Path) -> Dict[str, Any]:
    """Load and minimally validate the recipe JSON."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"ERROR: JSON file not found: {path}")
    except json.JSONDecodeError as e:
        raise SystemExit(f"ERROR: Failed to parse JSON: {e}")

    if not isinstance(data, dict):
        raise SystemExit("ERROR: Top-level JSON must be an object.")
    if "components" not in data or not isinstance(data["components"], list):
        raise SystemExit("ERROR: JSON must contain a 'components' array.")

    # Soft warnings (not fatal)
    if "title" not in data:
        print("WARN: Missing 'title'; defaulting to 'Recipe'.")
    if "version" not in data:
        print("WARN: Missing 'version'; footer will be blank.")
    if "source" not in data:
        print("WARN: Missing 'source'; footer will omit source.")
    if "license" not in data:
        print("WARN: Missing 'license'; footer will omit license.")

    # Component-level checks
    for idx, comp in enumerate(data["components"], start=1):
        if not isinstance(comp, dict):
            raise SystemExit(f"ERROR: components[{idx}] must be an object.")
        if "name" not in comp:
            raise SystemExit(f"ERROR: components[{idx}] is missing 'name'.")

        if "ingredients" in comp:
            ing = comp["ingredients"]
            if not isinstance(ing, list) or any(
                not isinstance(row, list) or len(row) != 2 for row in ing
            ):
                raise SystemExit(
                    f"ERROR: components[{idx}].ingredients must be a list of [name, amount] pairs."
                )
        if "equipment" in comp:
            eq = comp["equipment"]
            if not isinstance(eq, list) or any(
                not isinstance(row, list) or len(row) != 1 for row in eq
            ):
                raise SystemExit(
                    f"ERROR: components[{idx}].equipment must be a list of single-item rows, e.g. [[\"Quarter-sheet pan\"], ...]."
                )
        if "instructions" in comp:
            ins = comp["instructions"]
            if not isinstance(ins, list) or any(not isinstance(s, str) for s in ins):
                raise SystemExit(
                    f"ERROR: components[{idx}].instructions must be a list of strings."
                )

    return data


def register_ccsymbols_font(font_name: str = "CCSymbols") -> str:
    """Register CCSymbols font so CC license glyphs render correctly."""
    if font_name in pdfmetrics.getRegisteredFontNames():
        return font_name

    search_paths = [
        Path.home() / "Library/Fonts/CCSymbols.ttf",
        Path("/Library/Fonts/CCSymbols.ttf"),
        Path("/System/Library/Fonts/CCSymbols.ttf"),
    ]
    for font_path in search_paths:
        if font_path.exists():
            pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
            return font_name

    raise SystemExit(
        "ERROR: CCSymbols font not found. Install CCSymbols.ttf (e.g., ~/Library/Fonts/CCSymbols.ttf)."
    )


def parse_license(raw_license: Any) -> Tuple[str, str]:
    """
    Normalize the license field into (label, symbols).

    Accepts:
      - missing/None: returns ("", "")
      - string: treated as the label
      - list of 1-2 strings: [label] or [label, cc_symbols]
    """
    if raw_license in (None, ""):
        return "", ""

    if isinstance(raw_license, list):
        if not (1 <= len(raw_license) <= 2):
            raise SystemExit("ERROR: 'license' list must have 1 or 2 string entries.")
        if any(not isinstance(item, str) for item in raw_license):
            raise SystemExit("ERROR: 'license' entries must be strings.")
        label = raw_license[0] if raw_license else ""
        symbols = raw_license[1] if len(raw_license) > 1 else ""
        return label, symbols

    if isinstance(raw_license, str):
        return raw_license, ""

    raise SystemExit("ERROR: 'license' must be a string or a list of up to 2 strings.")


# -----------------------------------------------------------------------------
# Page furniture: two rounded rules around the centered component name
# -----------------------------------------------------------------------------

class ComponentBanner(Flowable):
    """
    Component header with two rounded rules (top & bottom), centered horizontally,
    with vertical spacing derived from actual font metrics.

    Behavior (matching the original):
      - Rounded caps: setLineCap(1)
      - Text is centered horizontally
      - Vertical positions use font ascent/descent for optical centering
    """

    def __init__(
        self,
        text: str,
        container_width: float,
        line_thickness: float = 2.83465,  # ~1 mm
        color: colors.Color = colors.HexColor("#112c4c"),
        font_name: str = "Helvetica-Bold",
        font_size: float = 16.0,
        gap_above: float = 16.0,
        padding_top: float = 6.0,
        padding_bottom: float = 6.0,
        gap_below: float = 8.0,
        top_text_correction: float = 2.0,  # tiny optical nudge like original
    ) -> None:
        super().__init__()
        self.text = text
        self.container_width = float(container_width)
        self.line_thickness = float(line_thickness)
        self.color = color
        self.font_name = font_name
        self.font_size = float(font_size)
        self.gap_above = float(gap_above)
        self.padding_top = float(padding_top) + float(top_text_correction)
        self.padding_bottom = float(padding_bottom)
        self.gap_below = float(gap_below)

        # Font metrics for vertical placement
        face = pdfmetrics.getFont(self.font_name).face
        ascent = face.ascent * self.font_size / 1000.0
        descent = abs(face.descent) * self.font_size / 1000.0
        self.text_height = ascent + descent
        self.text_descent = descent

        # Band between rules (text + paddings)
        self.band_height = self.padding_top + self.text_height + self.padding_bottom

        # Flowable box size
        self.width = self.container_width
        self.height = self.gap_above + self.band_height + self.line_thickness + self.gap_below

    def wrap(self, availWidth: float, availHeight: float) -> Tuple[float, float]:
        return self.width, self.height

    def draw(self) -> None:
        c: Canvas = self.canv
        c.saveState()
        try:
            c.setStrokeColor(self.color)
            c.setFillColor(self.color)
            c.setLineWidth(self.line_thickness)
            c.setLineCap(1)  # rounded

            x0 = 0
            x1 = self.container_width

            # Vertical positions for rules and baseline
            y_bottom = self.gap_above
            y_top = self.gap_above + self.band_height
            c.line(x0, y_bottom, x1, y_bottom)
            c.line(x0, y_top, x1, y_top)

            # Centered text baseline inside the band
            text_w = pdfmetrics.stringWidth(self.text, self.font_name, self.font_size)
            tx = (self.container_width - text_w) / 2.0
            baseline_y = self.gap_above + self.padding_bottom + self.text_descent

            c.setFont(self.font_name, self.font_size)
            c.drawString(tx, baseline_y, self.text)
        finally:
            c.restoreState()


def make_footer(version_text: str):
    """Bottom-right version text on each page (kept for backward compat)."""
    return make_page_marks("", version_text, "", "", "", "", "Helvetica")


def make_page_marks(
    title_text: str,
    version_text: str,
    yield_text: str = "",
    source_text: str = "",
    license_label: str = "",
    license_symbols: str = "",
    license_symbol_font: str = "Helvetica",
):
    """Draw a centered header and footer on each page."""
    title_text = title_text or ""
    version_text = version_text or ""
    yield_text = f'Yield: {yield_text}' or ""
    source_text = source_text or ""
    license_label = license_label or ""
    license_symbols = license_symbols or ""

    def _marks(canvas: Canvas, doc: BaseDocTemplate) -> None:
        canvas.saveState()
        try:
            top_margin = getattr(doc, "topMargin", 72)
            left_margin = getattr(doc, "leftMargin", 72)
            right_margin = getattr(doc, "rightMargin", left_margin)
            bottom_margin = getattr(doc, "bottomMargin", 72)

            # Header
            header_font = "Helvetica-Bold"
            header_size = 16
            canvas.setFont(header_font, header_size)
            canvas.setFillColor(colors.HexColor("#112c4c"))
            tw = canvas.stringWidth(title_text, header_font, header_size)
            x_title = (doc.pagesize[0] - tw) / 2.0
            y_title = doc.pagesize[1] - top_margin * 0.75
            canvas.drawString(x_title, y_title, title_text)

            # Yield (top-right)
            if yield_text:
                yield_font = "Helvetica"
                yield_size = 10
                canvas.setFont(yield_font, yield_size)
                canvas.setFillColor(colors.grey)
                yw = canvas.stringWidth(yield_text, yield_font, yield_size)
                x_yield = doc.pagesize[0] - right_margin - yw
                y_yield = doc.pagesize[1] - top_margin + yield_size
                canvas.drawString(x_yield, y_yield, yield_text)

            # Footer (version)
            footer_font = "Helvetica"
            footer_size = 8
            canvas.setFillColor(colors.grey)
            if source_text:
                canvas.setFont(footer_font, footer_size)
                x_source = left_margin
                y_source = bottom_margin / 2.0
                canvas.drawString(x_source, y_source, source_text)
            if license_label or license_symbols:
                y_symbols = bottom_margin / 2.0
                y_label = y_symbols + 2*footer_size + 2
                center_x = doc.pagesize[0] / 2.0

                if license_label:
                    canvas.setFont(footer_font, footer_size)
                    label_width = canvas.stringWidth(license_label, footer_font, footer_size)
                    x_label = center_x - label_width / 2.0
                    canvas.drawString(x_label, y_label, license_label)
                if license_symbols:
                    canvas.setFont(license_symbol_font, 2 * footer_size)
                    symbols_width = canvas.stringWidth(license_symbols, license_symbol_font, 2 * footer_size)
                    x_symbols = center_x - symbols_width / 2.0
                    canvas.drawString(x_symbols, y_symbols, license_symbols)
            if version_text:
                canvas.setFont(footer_font, footer_size)
                vw = canvas.stringWidth(version_text, footer_font, footer_size)
                x_version = doc.pagesize[0] - right_margin - vw
                y_version = bottom_margin / 2.0
                canvas.drawString(x_version, y_version, version_text)
        finally:
            canvas.restoreState()

    return _marks


# -----------------------------------------------------------------------------
# Render
# -----------------------------------------------------------------------------

def build_pdf(
    json_path: str,
    out_path: str,
    columns: int = 2,
    column_gutter: float = 14.0,
    card_padding: float = 6.0,
) -> None:
    data = load_recipe_json(Path(json_path))

    title: str = data.get("title", "Recipe")
    version: str = data.get("version", "")
    recipe_yield: str = data.get("yield", "")
    source: str = data.get("source", "")
    license_label, license_symbols = parse_license(data.get("license"))
    components: List[Dict[str, Any]] = data["components"]
    columns = data.get("columns_override", columns)
    column_gutter = data.get("column_gutter_override", column_gutter)
    card_padding = data.get("card_padding_override", card_padding)

    if columns < 1:
        raise SystemExit("ERROR: columns must be >= 1.")
    if column_gutter < 0:
        raise SystemExit("ERROR: column_gutter must be >= 0.")
    if card_padding < 0:
        raise SystemExit("ERROR: card_padding must be >= 0.")

    license_symbol_font = "Helvetica"
    if license_symbols:
        license_symbol_font = register_ccsymbols_font()

    doc = BaseDocTemplate(
        out_path,
        pagesize=letter,
        leftMargin=54,   # slightly tighter margins for more column width
        rightMargin=54,
        topMargin=62,
        bottomMargin=48,
    )

    # Column layout: fill down the first column then continue in the second.
    col_width = (doc.width - column_gutter * (columns - 1)) / columns
    frames: List[Frame] = []
    for i in range(columns):
        x = doc.leftMargin + i * (col_width + column_gutter)
        frames.append(
            Frame(
                x,
                doc.bottomMargin,
                col_width,
                doc.height,
                leftPadding=0,
                rightPadding=0,
                topPadding=0,
                bottomPadding=0,
                id=f"col-{i}",
            )
        )

    page_marks = make_page_marks(
        title,
        version,
        recipe_yield,
        source,
        license_label,
        license_symbols,
        license_symbol_font,
    )
    tpl = PageTemplate(id="content", frames=frames, onPage=page_marks)
    doc.addPageTemplates(tpl)

    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="MainTitle",
            fontName="Helvetica-Bold",
            fontSize=24,
            textColor=colors.HexColor("#112c4c"),
            alignment=1,  # center
            spaceAfter=12,
        )
    )
    styles.add(
        ParagraphStyle(
            name="InstructionHeader",
            fontName="Helvetica-Bold",
            fontSize=12,
            textColor=colors.HexColor("#4682B4"),  # steelblue
            spaceBefore=12,
            spaceAfter=6,
        )
    )
    styles.add(
        ParagraphStyle(
            name="InstructionBlock",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            spaceBefore=1,
            spaceAfter=4,
        )
    )
    styles.add(
        ParagraphStyle(
            name="CardRecipeLabel",
            fontName="Helvetica-Bold",
            fontSize=10,
            textColor=colors.HexColor("#112c4c"),
            spaceAfter=4,
            leftIndent=0,
        )
    )
    styles.add(
        ParagraphStyle(
            name="InstructionHeaderSmall",
            fontName="Helvetica-Bold",
            fontSize=10.5,
            textColor=colors.HexColor("#3b6790"),
            spaceBefore=6,
            spaceAfter=3,
        )
    )

    def style_headered_table(table: Table) -> None:
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4682B4")),  # steelblue
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("TOPPADDING", (0, 0), (-1, 0), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, 0), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("TOPPADDING", (0, 1), (-1, -1), 1),
                    ("BOTTOMPADDING", (0, 1), (-1, -1), 1),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ]
            )
        )

    def build_component_card(comp: Dict[str, Any]) -> Flowable:
        inner: List[Any] = []

        inner.append(
            ComponentBanner(
                text=comp["name"],
                container_width=col_width - 2 * card_padding,
                line_thickness=1.5,
                color=colors.HexColor("#112c4c"),
                font_name="Helvetica-Bold",
                font_size=14,
                gap_above=3,
                padding_top=2,
                padding_bottom=2,
                gap_below=3,
                top_text_correction=1,
            )
        )
        inner.append(Spacer(1, 3))

        # Optional equipment (single-column)
        equipment: List[List[str]] = comp.get("equipment", [])
        if equipment:
            eq_table = Table(
                [["Equipment"]] + equipment,
                colWidths=[col_width - 2 * card_padding],
                hAlign="LEFT",
            )
            style_headered_table(eq_table)
            inner.append(eq_table)
            inner.append(Spacer(1, 6))

        # Ingredients table
        ingredients: List[List[str]] = comp.get("ingredients", [])
        if ingredients:
            ing_table = Table(
                [["Ingredient", "Amount"]] + ingredients,
                colWidths=[
                    (col_width - 2 * card_padding) * 0.65,
                    (col_width - 2 * card_padding) * 0.35,
                ],
                hAlign="LEFT",
            )
            style_headered_table(ing_table)
            inner.append(ing_table)

        # Instructions
        instructions: List[str] = comp.get("instructions", [])
        if instructions:
            inner.append(Paragraph("Instructions", styles["InstructionHeaderSmall"]))
            for step in instructions:
                inner.append(Paragraph(step, styles["InstructionBlock"]))

        body = KeepInFrame(
            maxWidth=col_width - 2 * card_padding,
            maxHeight=doc.height,
            content=inner,
            hAlign="LEFT",
            vAlign="TOP",
            mode="shrink",
        )

        card = Table(
            [[body]],
            colWidths=[col_width],
            style=TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f7f9fc")),
                    ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#c5d3e0")),
                    ("INNERPADDING", (0, 0), (-1, -1), card_padding),
                ]
            ),
        )
        return KeepTogether(card)

    story: List[Any] = []
    for idx, comp in enumerate(components):
        story.append(build_component_card(comp))
        if idx < len(components) - 1:
            story.append(Spacer(1, 8))

    doc.build(story)


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------

def parse_args(argv: Optional[Sequence[str]] = None):
    ap = argparse.ArgumentParser(description="Render a recipe PDF from JSON.")
    ap.add_argument("--json", required=True, help="Path to recipe JSON file")
    ap.add_argument("--output", required=True, help="Output PDF path")
    ap.add_argument(
        "--columns",
        type=int,
        default=2,
        help="Number of columns to flow cards through (default: 2)",
    )
    ap.add_argument(
        "--column-gutter",
        type=float,
        default=14.0,
        help="Gutter space between columns in points (default: 14)",
    )
    ap.add_argument(
        "--card-padding",
        type=float,
        default=6.0,
        help="Inner padding for each card in points (default: 6)",
    )
    return ap.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> None:
    args = parse_args(argv)
    build_pdf(
        json_path=args.json,
        out_path=args.output,
        columns=args.columns,
        column_gutter=args.column_gutter,
        card_padding=args.card_padding,
    )


if __name__ == "__main__":
    main()
