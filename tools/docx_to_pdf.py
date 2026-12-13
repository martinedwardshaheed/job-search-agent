"""Convert a CV / cover letter (.docx or .txt) to PDF.

Engines:
  reportlab  Rebuilds a clean single-column PDF from the text (default for CVs
             made by build_cv.py in template mode). Selectable text, no tables,
             no graphics: what ATS parsers read best. Doesn't need Word, which
             can hang in non-interactive sessions.
  soffice    LibreOffice headless conversion. Keeps the original layout; use it
             for "own layout" CVs. Needs LibreOffice installed.
  auto       (default) soffice for own-layout CVs if LibreOffice is available,
             otherwise reportlab.

Usage:
  python tools/docx_to_pdf.py <input.docx|.txt> <output.pdf> [--engine auto|reportlab|soffice] [--own-layout]
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Windows consoles/pipes may default to a legacy code page; never crash on a character.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

import docx
from reportlab.lib.enums import TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (HRFlowable, ListFlowable, ListItem, Paragraph,
                                SimpleDocTemplate, Spacer)

NAVY = "#1F3864"
DARK = "#222222"
HEURISTIC_SECTIONS = {
    "PROFILE", "SUMMARY", "PROFESSIONAL SUMMARY", "KEY STRENGTHS", "KEY SKILLS", "SKILLS",
    "PROFESSIONAL EXPERIENCE", "EXPERIENCE", "WORK EXPERIENCE", "CERTIFICATIONS",
    "CERTIFICATIONS & AWARDS", "EDUCATION", "AWARDS", "LANGUAGES",
}


def esc(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def styles():
    s = {}
    s["name"] = ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=17, textColor=NAVY,
                               alignment=1, spaceAfter=3, leading=20)
    s["title"] = ParagraphStyle("title", fontName="Helvetica", fontSize=10.5, textColor=NAVY,
                                alignment=1, spaceAfter=2, leading=13)
    s["contact"] = ParagraphStyle("contact", fontName="Helvetica", fontSize=8.8, textColor=DARK,
                                  alignment=1, spaceAfter=1, leading=11.5)
    s["section"] = ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=10, textColor=NAVY,
                                  spaceBefore=9, spaceAfter=2, leading=12)
    s["body"] = ParagraphStyle("body", fontName="Helvetica", fontSize=9.3, textColor=DARK,
                               alignment=TA_JUSTIFY, spaceAfter=4, leading=12.4)
    s["role"] = ParagraphStyle("role", fontName="Helvetica-Bold", fontSize=10, textColor=DARK,
                               spaceBefore=6, spaceAfter=0, leading=12.5)
    s["meta"] = ParagraphStyle("meta", fontName="Helvetica-Oblique", fontSize=8.8,
                               textColor="#555555", spaceAfter=3, leading=11)
    s["bullet"] = ParagraphStyle("bullet", parent=s["body"], spaceAfter=2.5, leading=12.2)
    s["letter"] = ParagraphStyle("letter", fontName="Helvetica", fontSize=10.5, textColor=DARK,
                                 alignment=TA_LEFT, spaceAfter=8, leading=14)
    return s


def classify_styled(style_name):
    return {
        "CV Name": "name", "CV Title": "title", "CV Contact": "contact", "CV Section": "section",
        "CV Role": "role", "CV Meta": "meta", "CV Body": "body",
    }.get(style_name)


def build_reportlab_cv(src, out):
    d = docx.Document(src)
    paras = [(p.text.strip(), p.style.name if p.style is not None else "") for p in d.paragraphs]
    paras = [(t, s) for t, s in paras if t]
    st = styles()
    styled = any(s.startswith("CV ") for _, s in paras)
    flow, pending = [], []

    def flush():
        if pending:
            flow.append(ListFlowable(
                [ListItem(Paragraph(esc(b), st["bullet"]), leftIndent=10, value="bulletchar") for b in pending],
                bulletType="bullet", bulletFontSize=6, bulletOffsetY=-1, leftIndent=11,
                bulletFontName="Helvetica"))
            pending.clear()

    for i, (text, style) in enumerate(paras):
        if style in ("List Bullet", "List Paragraph"):
            pending.append(text)
            continue
        flush()
        kind = classify_styled(style) if styled else None
        if kind is None:  # heuristic fallback for documents not made by build_cv.py
            if i == 0:
                kind = "name"
            elif i == 1:
                kind = "title"
            elif i in (2, 3) and len(text) < 160:
                kind = "contact"
            elif text.upper() in HEURISTIC_SECTIONS:
                kind = "section"
            elif re.search(r"\|\s*\w{3}\s+\d{4}", text):
                kind = "meta"
            else:
                kind = "body"
        if kind == "section":
            flow.append(Paragraph(esc(text.upper()), st["section"]))
            flow.append(HRFlowable(width="100%", thickness=0.5, color="#B8C4DA", spaceAfter=4))
        else:
            flow.append(Paragraph(esc(text), st[kind]))
            if kind == "contact" and (i + 1 >= len(paras) or (classify_styled(paras[i + 1][1]) if styled else None) != "contact"):
                if styled or i == 3:
                    flow.append(Spacer(1, 3))
                    flow.append(HRFlowable(width="100%", thickness=0.8, color=NAVY, spaceAfter=2))
    flush()
    title = paras[0][0] if paras else "CV"
    SimpleDocTemplate(out, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                      topMargin=12 * mm, bottomMargin=12 * mm, title=title, author=title,
                      subject="Curriculum Vitae").build(flow)


def build_reportlab_letter(src, out):
    text = Path(src).read_text(encoding="utf-8-sig")
    st = styles()
    flow = [Paragraph(esc(block).replace("\n", "<br/>"), st["letter"])
            for block in re.split(r"\n\s*\n", text.strip())]
    SimpleDocTemplate(out, pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm,
                      topMargin=20 * mm, bottomMargin=20 * mm, subject="Cover letter").build(flow)


def soffice_binary():
    for name in ("soffice", "soffice.exe", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
              "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if Path(p).exists():
            return p
    return None


def build_soffice(src, out):
    exe = soffice_binary()
    if not exe:
        sys.exit("LibreOffice not found. Install it, or use --engine reportlab.")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(src)],
                       check=True, capture_output=True, timeout=180)
        produced = Path(tmp) / (Path(src).stem + ".pdf")
        shutil.move(str(produced), out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--engine", choices=["auto", "reportlab", "soffice"], default="auto")
    ap.add_argument("--own-layout", action="store_true", help="the docx is the candidate's own layout")
    a = ap.parse_args()

    if a.src.lower().endswith(".txt"):
        text = Path(a.src).read_text(encoding="utf-8-sig")  # -sig: tolerate a Windows BOM
    else:
        text = "\n".join(p.text for p in docx.Document(a.src).paragraphs)
    # The built-in PDF fonts only cover Latin-1 (English, French, German, Spanish...).
    # Arabic, Cyrillic, Greek, CJK etc. need LibreOffice, which uses system fonts.
    non_latin = any(ord(ch) > 0xFF and ch not in "–—‘’“”•…€·﻿" for ch in text)

    if a.src.lower().endswith(".txt"):
        if non_latin and soffice_binary():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_docx = Path(tmp) / (Path(a.src).stem + ".docx")
                d = docx.Document()
                for block in re.split(r"\n\s*\n", text.strip()):
                    d.add_paragraph(block)
                d.save(tmp_docx)
                build_soffice(tmp_docx, a.out)
        else:
            if non_latin:
                sys.exit("This letter has non-Latin text (e.g. Arabic). Install LibreOffice so it renders correctly.")
            build_reportlab_letter(a.src, a.out)
    else:
        engine = a.engine
        if engine == "auto":
            engine = "soffice" if ((a.own_layout or non_latin) and soffice_binary()) else "reportlab"
        if non_latin and engine == "reportlab":
            sys.exit("This CV has non-Latin text (e.g. Arabic). The built-in PDF fonts can't draw it. "
                     "Install LibreOffice (the converter uses it automatically).")
        if a.own_layout and engine == "reportlab":
            print("note: LibreOffice not found; rebuilding the layout with reportlab "
                  "(text is kept, original design is not).")
        (build_soffice if engine == "soffice" else build_reportlab_cv)(a.src, a.out)
    print("wrote", a.out)


if __name__ == "__main__":
    main()
