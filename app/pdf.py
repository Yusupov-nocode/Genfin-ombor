"""Nakladnoyning PDF ko'rinishi (chop etiladigan nakladnoy bilan bir xil). Telegram orqali mijozga yuboriladi."""
import io
import os
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, A5
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_FONTS = os.path.join(os.path.dirname(__file__), "fonts")
_registered = False


def _fonts():
    global _registered
    if not _registered:
        pdfmetrics.registerFont(TTFont("Sans", os.path.join(_FONTS, "LiberationSans-Regular.ttf")))
        pdfmetrics.registerFont(TTFont("Sans-Bold", os.path.join(_FONTS, "LiberationSans-Bold.ttf")))
        pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans", boldItalic="Sans-Bold")
        _registered = True


def money(v, d=2):
    s = f"{abs(v):,.{d}f}".replace(",", " ").replace(".", ",")
    return ("-" if v < -0.005 else "") + s


def qty(v):
    return money(v, 0) if float(v).is_integer() else money(v, 2)


def nakl_pdf(n: dict, lines: list, settings: dict, balance_usd=None) -> bytes:
    """n: nakls jadvalidagi qator; lines: [{name, qty, price}]; balance_usd: musbat = mijoz bizdan qarz."""
    _fonts()
    small = settings.get("print_format") in ("A5", "Чек 80 мм")
    fs = 9 if small else 10
    st = ParagraphStyle("t", fontName="Sans", fontSize=fs, leading=fs + 3)
    st_b = ParagraphStyle("b", parent=st, fontName="Sans-Bold")
    st_r = ParagraphStyle("r", parent=st, alignment=TA_RIGHT)
    st_h1 = ParagraphStyle("h1", parent=st, fontName="Sans-Bold", fontSize=fs + 4, leading=fs + 8, spaceAfter=2)
    st_tot = ParagraphStyle("tot", parent=st_r, fontName="Sans-Bold", fontSize=fs + 2, leading=fs + 6)

    buf = io.BytesIO()
    page = A5 if small else A4
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=10 * mm, bottomMargin=10 * mm,
                            title=f"Накладная № {n.get('no')}", author=settings.get("firm_name") or "")
    W = doc.width - 12   # ramka ichki chekinishi (6pt + 6pt)
    e = lambda s: escape(str(s or ""))
    d = str(n.get("date") or "")
    date_s = ".".join(reversed(d.split("-"))) if d else ""

    story = []
    head = Table([[Paragraph(f"<b>{e(settings.get('firm_name'))}</b><br/>{e(settings.get('firm_phone'))}", st), Paragraph(date_s, st_r)]],
                 colWidths=[W * 0.7, W * 0.3])
    head.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 1.5, colors.black), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    story += [head, Spacer(1, 8)]
    kind = "Расходная" if n.get("kind") == "sale" else "Приходная"
    story.append(Paragraph(f"{kind} накладная № {e(n.get('no'))}", st_h1))
    story.append(Paragraph(f"Контрагент: <b>{e(n.get('client_name'))}</b>", st))
    if n.get("project"):
        story.append(Paragraph(f"Проект: {e(n['project'])}", st))
    if n.get("manager"):
        story.append(Paragraph(f"Менеджер: {e(n['manager'])}", st))
    story.append(Spacer(1, 6))

    data = [[Paragraph(f"<b>{h}</b>", st) for h in ("№", "Наименование", "Кол-во", "Цена, $", "Сумма, $")]]
    total = 0.0
    for i, l in enumerate(lines, 1):
        s = float(l["qty"]) * float(l["price"])
        total += s
        data.append([str(i), Paragraph(e(l["name"]), st), qty(float(l["qty"])), money(float(l["price"])), money(s)])
    tbl = Table(data, colWidths=[W * 0.06, W * 0.52, W * 0.12, W * 0.14, W * 0.16], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Sans", fs), ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEEEEE")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (0, -1), "CENTER"), ("ALIGN", (2, 1), (2, -1), "CENTER"), ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
    ]))
    story += [tbl, Spacer(1, 6), Paragraph(f"Итого: {money(n.get('total', total) or total)} $", st_tot)]
    if balance_usd is not None and settings.get("print_balance", "1") == "1":
        v = -balance_usd  # chop etiladigan nakladnoydagidek: mijoz qarzi minus bilan
        sign = "+" if v > 0.005 else ""
        story.append(Paragraph(f"Баланс контрагента: <b>{sign}{money(v)} $</b>", st))
    story.append(Spacer(1, 30))
    sign_t = Table([[Paragraph(f"Отпустил: ____________ {e(n.get('picker'))}", st), Paragraph("Получил: ____________", st_r)]],
                   colWidths=[W * 0.6, W * 0.4])
    sign_t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story.append(sign_t)
    doc.build(story)
    return buf.getvalue()
