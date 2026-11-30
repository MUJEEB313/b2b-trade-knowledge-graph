"""docs/design_note.md -> docs/design_note.pdf (2 pages A4). Needs reportlab:  python tools/make_design_note.py

Handles the Markdown the note uses: '#' title, '##' headings, paragraphs, '-' bullets, '1.' numbered items,
pipe tables, **bold**, *italic* and `code`.
"""
import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parents[1]
SRC, OUT = ROOT / "docs" / "design_note.md", ROOT / "docs" / "design_note.pdf"

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
for name, file in [("DV", "DejaVuSans.ttf"), ("DV-B", "DejaVuSans-Bold.ttf"), ("DV-I", "DejaVuSans-Oblique.ttf"),
                   ("DVM", "DejaVuSansMono.ttf")]:
    pdfmetrics.registerFont(TTFont(name, FONT_DIR + file))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DV-B", italic="DV-I", boldItalic="DV-B")

BLUE, INK, GREY, LINE = (colors.HexColor(c) for c in ("#2f6fdf", "#1f2933", "#6b7785", "#d5dbe3"))
SIZE, LEAD = 9.3, 12.6
S = {
    "title": ParagraphStyle("title", fontName="DV-B", fontSize=16, leading=20, textColor=INK, spaceAfter=4),
    "h2": ParagraphStyle("h2", fontName="DV-B", fontSize=11.5, leading=14.5, textColor=BLUE, spaceBefore=8, spaceAfter=2.5),
    "body": ParagraphStyle("body", fontName="DV", fontSize=SIZE, leading=LEAD, textColor=INK, spaceAfter=3.5),
    "bullet": ParagraphStyle("bullet", fontName="DV", fontSize=SIZE, leading=LEAD, textColor=INK, leftIndent=12,
                             bulletIndent=2, spaceAfter=1.8),
    "cell": ParagraphStyle("cell", fontName="DV", fontSize=8.5, leading=11, textColor=INK),
    "head": ParagraphStyle("head", fontName="DV-B", fontSize=8.5, leading=11, textColor=colors.white),
}


def inline(text):
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"`([^`]+)`", r"<font name='DVM' size='7.6'>\1</font>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"<i>\1</i>", text)


def table(lines):
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in lines]
    rows = [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r)]        # drop the |---| line
    data = [[Paragraph(inline(c), S["head" if i == 0 else "cell"]) for c in r] for i, r in enumerate(rows)]
    width = A4[0] - 3.2 * cm
    share = {2: [0.27, 0.73], 4: [0.22, 0.13, 0.24, 0.41]}.get(len(rows[0]), [1 / len(rows[0])] * len(rows[0]))
    t = Table(data, colWidths=[width * s for s in share], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), BLUE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
                           ("TOPPADDING", (0, 0), (-1, -1), 2.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
                           ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
    return [t, Spacer(1, 4)]


def build():
    story, para, tbl = [], [], []
    lines = SRC.read_text().splitlines() + [""]
    for line in lines:
        if tbl and not line.startswith("|"):
            story += table(tbl)
            tbl = []
        if line.startswith("|"):
            tbl.append(line)
        elif line.startswith("# "):
            story.append(Paragraph(inline(line[2:]), S["title"]))
        elif line.startswith("## "):
            story.append(Paragraph(inline(line[3:]), S["h2"]))
        elif line.startswith("- "):
            story.append(Paragraph(inline(line[2:]), S["bullet"], bulletText="•"))
        elif m := re.match(r"(\d+)\. (.*)", line):
            story.append(Paragraph(inline(m[2]), S["bullet"], bulletText=f"{m[1]}."))
        elif line.strip():
            story.append(Paragraph(inline(line), S["body"]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("DV", 7)
        canvas.setFillColor(GREY)
        canvas.drawString(1.6 * cm, 0.9 * cm, "B2B trade knowledge graph · design note")
        canvas.drawRightString(A4[0] - 1.6 * cm, 0.9 * cm, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.4 * cm,
                            bottomMargin=1.5 * cm, title="Design note: B2B trade knowledge graph",
                            author="kg-trade project", subject="Scale, entity resolution, next steps, trade-offs")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print("wrote", OUT.relative_to(ROOT))


if __name__ == "__main__":
    build()
