"""Office suite for the assistant: Word, Excel, PowerPoint.

The assistant works like a person at a computer with the full office
suite open: it creates and edits .docx/.xlsx/.pptx files (headings,
RTL Arabic, tables, formulas, charts, slides, images), reads existing
files, and converts between formats / to PDF via LibreOffice.
Microsoft Office itself is proprietary and cannot be embedded; the
files produced are standard Office formats that open in Word/Excel/
PowerPoint, and LibreOffice provides the full free suite behind them.
"""
from __future__ import annotations

import subprocess
from pathlib import Path


def create_word(path: str | Path, title: str, sections: list[dict]) -> Path:
    """sections: [{heading, paragraphs:[...], table:[[..],[..]]?}]"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    doc = Document()

    def rtl(paragraph):
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        pPr = paragraph._p.get_or_add_pPr()
        bidi = OxmlElement("w:bidi")
        pPr.append(bidi)
        return paragraph

    rtl(doc.add_heading(title, level=0))
    for section in sections:
        if section.get("heading"):
            rtl(doc.add_heading(section["heading"], level=1))
        for text in section.get("paragraphs", []):
            rtl(doc.add_paragraph(text))
        table_data = section.get("table")
        if table_data:
            table = doc.add_table(rows=len(table_data), cols=len(table_data[0]))
            table.style = "Table Grid"
            for r, row in enumerate(table_data):
                for c, value in enumerate(row):
                    cell = table.cell(r, c)
                    cell.text = str(value)
                    for paragraph in cell.paragraphs:
                        rtl(paragraph)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out


def create_excel(path: str | Path, sheets: dict[str, list[list]],
                 formulas: dict[str, str] | None = None,
                 chart: dict | None = None) -> Path:
    """sheets: {name: rows}; formulas: {'Sheet!A1': '=SUM(...)'};
    chart: {sheet, type:'bar'|'line', data:'B1:B5', title}"""
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    wb.remove(wb.active)
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(bold=True, color="FFFFFF")
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        ws.sheet_view.rightToLeft = True
        for r, row in enumerate(rows, start=1):
            for c, value in enumerate(row, start=1):
                cell = ws.cell(row=r, column=c, value=value)
                cell.alignment = Alignment(horizontal="right")
                if r == 1:
                    cell.fill = header_fill
                    cell.font = header_font
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 18
    for ref, formula in (formulas or {}).items():
        sheet, cell = ref.split("!", 1)
        wb[sheet][cell] = formula
    if chart:
        ws = wb[chart["sheet"]]
        cls = BarChart if chart.get("type", "bar") == "bar" else LineChart
        ch = cls()
        ch.title = chart.get("title", "")
        ch.add_data(Reference(ws, min_col=chart["col"], min_row=1,
                              max_row=chart["max_row"]), titles_from_data=True)
        ws.add_chart(ch, chart.get("anchor", "E2"))
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out


def create_powerpoint(path: str | Path, title: str, slides: list[dict]) -> Path:
    """slides: [{title, bullets:[...]}]"""
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.enum.text import PP_ALIGN

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(Inches(0.5), Inches(2.2), Inches(9), Inches(1.5))
    frame = box.text_frame
    frame.word_wrap = True
    para = frame.paragraphs[0]
    para.text = title
    para.font.size = Pt(40)
    para.font.bold = True
    para.alignment = PP_ALIGN.CENTER
    for item in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        tbox = slide.shapes.add_textbox(Inches(0.5), Inches(0.4), Inches(9), Inches(0.9))
        tpara = tbox.text_frame.paragraphs[0]
        tpara.text = item.get("title", "")
        tpara.font.size = Pt(32)
        tpara.font.bold = True
        tpara.alignment = PP_ALIGN.RIGHT
        bbox = slide.shapes.add_textbox(Inches(0.7), Inches(1.5), Inches(8.6), Inches(5))
        frame = bbox.text_frame
        frame.word_wrap = True
        for i, bullet in enumerate(item.get("bullets", [])):
            para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            para.text = "• " + bullet
            para.font.size = Pt(22)
            para.alignment = PP_ALIGN.RIGHT
            para.space_after = Pt(10)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(out)
    return out


def convert(path: str | Path, to: str, out_dir: str | Path) -> Path:
    """Convert any office file (docx/xlsx/pptx/odt...) via LibreOffice."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["soffice", "--headless", "--convert-to", to,
         "--outdir", str(out_dir), str(path)],
        check=True, capture_output=True, timeout=180,
    )
    return out_dir / (Path(path).stem + "." + to)
