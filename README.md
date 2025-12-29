# Cinnamon Roll Recipe Card

Generate a printable recipe card PDF from a structured JSON recipe using ReportLab. This repo includes an example cinnamon roll recipe (`cinnamon-rolls.json`) and a generated PDF output.

## Quick start

- Python 3.10+ recommended.
- Install deps:

```bash
python -m venv venv
source venv/bin/activate
pip install reportlab
```

- Render the example PDF:

```bash
./venv/bin/python recipe-card-from-json.py --json cinnamon-rolls.json --output cinnamon-rolls.pdf
```

- The script reads layout overrides from the JSON (columns, gutters, padding) and writes a letter-sized PDF.

See `recipe-card-from-json.py` for the full JSON shape and field-level notes; the top docstring stays in sync with the renderer.

## Fonts

- Helvetica variants are used for nearly all the text.
- CCSymbols.ttf is used to render Creative Commons glyphs for the second string in the `license` list.

## Notes

- `LICENSE.md` covers project licensing; individual recipe content can specify its own license via the JSON.
- If you change JSON fields or layout needs, update `recipe-card-from-json.py` accordingly.
