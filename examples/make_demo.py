"""Build the fictional North Pier report using vector rules and selectable type."""

from pathlib import Path
from reportlab.pdfgen.canvas import Canvas

out = Path(__file__).resolve().parents[1] / "src/rowkite/demo.pdf"
pdf = Canvas(str(out), pagesize=(632, 458), invariant=True)
pdf.setTitle("North Pier • Stock movement")
pdf.setAuthor("RowKite")
ink = "#133B3F"


def label(x, y, text, bold=False, size=11, end=False):
    pdf.setFillColor(ink)
    pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
    (pdf.drawRightString if end else pdf.drawString)(x, 458 - y, text)


def rule(a, b, c, d):
    pdf.setLineWidth(0.65)
    pdf.setStrokeColor("#75928F")
    pdf.line(a, 458 - b, c, 458 - d)


for i, items in enumerate(
    [
        [
            ("Stationery", "Field notebook", "120", "43", "77"),
            ("", "Graph pad", "80", "12", "68"),
            ("Textiles", "Canvas tote", "95", "25", "70"),
            ("", "Cotton pouch", "64", "18", "46"),
            ("Packaging", "Kraft mailer", "250", "", "250"),
        ],
        [
            ("Home", "Stoneware mug", "92", "27", "65"),
            ("", "Linen cloth", "48", "16", "32"),
            ("Outdoor", "Camp stool", "36", "8", "28"),
            ("", "Trail flask", "150", "99", "51"),
            ("Lighting", "Desk lamp", "50", "17", "33"),
        ],
    ],
    1,
):
    pdf.saveState()
    pdf.translate(4 * (i - 1), -3 * (i - 1))
    label(38, 40, "NORTH PIER    /    GOODS", True, 10)
    label(590, 40, "WAREHOUSE  02     /     APRIL", True, 9, True)
    label(38, 86, "Stock movement", True, 29)
    label(38, 108, "Inventory by category and item. All quantities are in units.")
    pdf.setFillColor("#D9F4E6")
    pdf.rect(38, 458 - 202, 552, 64, stroke=0, fill=1)
    for y in (138, 202, 266, 330, 362):
        rule(38, y, 590, y)
    for y in (234, 298):
        rule(151, y, 590, y)
    rule(303, 170, 486, 170)
    for x in (38, 151, 303, 486, 590):
        rule(x, 138, x, 362)
    rule(387, 170, 387, 362)
    for x, y, txt in [
        (50, 174, "Category"),
        (163, 174, "Item"),
        (366, 158, "Movement"),
        (315, 190, "Received"),
        (399, 190, "Shipped"),
        (498, 174, "In stock"),
    ]:
        label(x, y, txt, True)
    for j, (category, name, received, shipped, stock) in enumerate(items):
        y = 222 + 32 * j
        if category:
            label(50, y + (16 if j < 4 else 0), category, True)
        label(163, y, name)
        for x, value in zip((375, 474, 578), (received, shipped, stock)):
            label(x, y, value, end=True)
    label(38, 390, "A blank shipment entry means no shipment was recorded.", size=10)
    label(38, 429, "ROWKITE     /     FICTIONAL SAMPLE", True, 9)
    label(590, 429, f"0{i}   /   02", True, 10, True)
    pdf.restoreState()
    pdf.showPage()
pdf.save()
