import logging
import os
from datetime import datetime
from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, Color, white
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.utils import simpleSplit

from config import BRAND_NAME, BRAND_PHONE, BRAND_SLOGAN, local_now

logger = logging.getLogger(__name__)

IVORY = HexColor("#faf7f2")
IVORY_DEEP = HexColor("#f3eee6")
INK = HexColor("#3d3429")
MUTED = HexColor("#7a6f63")
LINE_SOFT = HexColor("#e0d6c8")
CHAMPAGNE = HexColor("#c4a574")
CHAMPAGNE_LT = HexColor("#e8d9bc")
CHAMPAGNE_DK = HexColor("#9a7b4f")
NAVY = HexColor("#1e2a3a")
NAVY_SOFT = HexColor("#2a3a4e")
CARD = HexColor("#ffffff")
ROW_ALT = HexColor("#f7f3ec")


def _register_fonts():
    reg, bold = "Helvetica", "Helvetica-Bold"
    candidates = [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
        (r"C:\Windows\Fonts\calibri.ttf", r"C:\Windows\Fonts\calibrib.ttf"),
        (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"),
    ]
    for r, b in candidates:
        if os.path.isfile(r) and os.path.isfile(b):
            try:
                pdfmetrics.registerFont(TTFont("CustomReg", r))
                pdfmetrics.registerFont(TTFont("CustomBold", b))
                return "CustomReg", "CustomBold"
            except Exception:
                continue
    return reg, bold


def _fmt(v):
    try:
        # Русский формат: 1 234,56
        return f"{float(v):,.2f}".replace(",", " ").replace(".", ",")
    except Exception:
        return "0"


def generate_kp_pdf(lead: dict, calc: dict) -> BytesIO:
    font_reg, font_bold = _register_fonts()
    buf = BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    page_w, page_h = A4

    def page_bg():
        c.setFillColor(IVORY)
        c.rect(0, 0, page_w, page_h, fill=1, stroke=0)
        c.setStrokeColor(CHAMPAGNE_LT)
        c.setLineWidth(0.6)
        m = 8 * mm
        c.rect(m, m, page_w - 2 * m, page_h - 2 * m, fill=0, stroke=1)
        c.setStrokeColor(LINE_SOFT)
        c.setLineWidth(0.3)
        c.rect(m + 1.5 * mm, m + 1.5 * mm,
               page_w - 2 * m - 3 * mm, page_h - 2 * m - 3 * mm, fill=0, stroke=1)

    def draw_header():
        band_h = 36 * mm
        steps = 12
        for i in range(steps):
            t = i / steps
            r = 0.12 + t * 0.06
            g = 0.16 + t * 0.08
            b = 0.23 + t * 0.10
            c.setFillColor(Color(r, g, b))
            y0 = page_h - band_h + (i * band_h / steps)
            c.rect(0, y0, page_w, band_h / steps + 0.3, fill=1, stroke=0)
        c.setFillColor(CHAMPAGNE)
        c.rect(0, page_h - band_h - 1.2 * mm, page_w, 1.2 * mm, fill=1, stroke=0)
        c.setFillColor(CHAMPAGNE_LT)
        c.rect(0, page_h - band_h - 1.8 * mm, page_w, 0.6 * mm, fill=1, stroke=0)

        c.setFillColor(white)
        c.setFont(font_bold, 22)
        c.drawString(16 * mm, page_h - 15 * mm, BRAND_NAME)
        c.setStrokeColor(CHAMPAGNE)
        c.setLineWidth(0.8)
        c.line(16 * mm, page_h - 17.5 * mm, 16 * mm + 40 * mm, page_h - 17.5 * mm)
        c.setFillColor(CHAMPAGNE_LT)
        c.setFont(font_reg, 7)
        c.drawString(16 * mm, page_h - 22 * mm, BRAND_SLOGAN)
        c.setFillColor(Color(0.85, 0.88, 0.92))
        c.setFont(font_reg, 8)
        c.drawString(16 * mm, page_h - 28 * mm, "Коммерческое предложение")

        c.setFillColor(CHAMPAGNE_LT)
        c.setFont(font_reg, 8)
        c.drawRightString(page_w - 14 * mm, page_h - 13 * mm,
                          local_now().strftime("%d.%m.%Y"))
        c.setFillColor(Color(0.95, 0.95, 0.98))
        c.setFont(font_bold, 9)
        c.drawRightString(page_w - 14 * mm, page_h - 20 * mm, BRAND_PHONE)

    def draw_footer():
        c.setFillColor(CHAMPAGNE)
        c.rect(0, 14 * mm, page_w, 0.7 * mm, fill=1, stroke=0)
        c.setFillColor(CHAMPAGNE_LT)
        c.rect(0, 13.3 * mm, page_w, 0.7 * mm, fill=1, stroke=0)
        c.setFillColor(MUTED)
        c.setFont(font_reg, 7)
        c.drawCentredString(page_w / 2, 8 * mm,
                            f"{BRAND_NAME}  ·  {BRAND_SLOGAN}  ·  {BRAND_PHONE}")
        c.setFillColor(HexColor("#a89880"))
        c.setFont(font_reg, 6.5)
        c.drawCentredString(page_w / 2, 4 * mm,
                            "Документ сформирован автоматически · цены действительны 14 дней")

    def section_title(y, title):
        c.setFillColor(INK)
        c.setFont(font_bold, 11)
        c.drawString(16 * mm, y, title)
        c.setStrokeColor(CHAMPAGNE)
        c.setLineWidth(1.4)
        c.line(16 * mm, y - 2.2 * mm, 16 * mm + 28 * mm, y - 2.2 * mm)
        c.setStrokeColor(LINE_SOFT)
        c.setLineWidth(0.4)
        c.line(16 * mm + 30 * mm, y - 2.2 * mm, page_w - 16 * mm, y - 2.2 * mm)
        return y - 9 * mm

    page_bg()
    draw_header()
    draw_footer()
    y = page_h - 48 * mm

    c.setFillColor(CARD)
    c.setStrokeColor(LINE_SOFT)
    c.setLineWidth(0.5)
    c.roundRect(14 * mm, y - 28 * mm, page_w - 28 * mm, 30 * mm, 3 * mm, fill=1, stroke=1)
    c.setFillColor(CHAMPAGNE)
    c.roundRect(14 * mm, y - 28 * mm, 2 * mm, 30 * mm, 1 * mm, fill=1, stroke=0)

    c.setFillColor(INK)
    c.setFont(font_bold, 12)
    c.drawString(20 * mm, y - 7 * mm, "Коммерческое предложение")
    c.setFont(font_reg, 9)
    c.setFillColor(MUTED)
    c.drawString(20 * mm, y - 13.5 * mm, f"Адрес объекта:  {lead.get('address') or '—'}")
    info_bits = []
    if lead.get("name"): info_bits.append(f"Клиент: {lead['name']}")
    if lead.get("phone"): info_bits.append(f"тел. {lead['phone']}")
    if info_bits:
        c.drawString(20 * mm, y - 19 * mm, "   ·   ".join(info_bits))
    c.setFillColor(HexColor("#9a8b78"))
    c.drawString(20 * mm, y - 24.5 * mm,
                 f"Дата: {datetime.now().strftime('%d.%m.%Y')}    ·    "
                 f"Позиций: {len(calc.get('lines') or [])}")
    y -= 38 * mm

    rooms = calc.get("rooms") or []
    if not rooms and calc.get("lines"):
        rooms = [{"name": "Потолок", "lines": calc.get("lines") or [],
                  "subtotal": calc.get("subtotal") or 0}]
    multi_rooms = len(rooms) > 1

    y = section_title(
        y,
        "Смета по потолкам" if multi_rooms else "Смета на работы и материалы",
    )

    col = {"n": 16 * mm, "name": 24 * mm, "unit": 105 * mm,
           "qty": 124 * mm, "price": 144 * mm, "sum": 166 * mm}
    headers = [(col["n"], "№"), (col["name"], "Наименование"),
               (col["unit"], "Ед."), (col["qty"], "Кол-во"),
               (col["price"], "Цена"), (col["sum"], "Сумма")]
    row_h = 7.0 * mm

    def table_header(yy):
        c.setFillColor(NAVY_SOFT)
        c.roundRect(14 * mm, yy - 1.2 * mm, page_w - 28 * mm,
                    row_h + 0.8 * mm, 1.8 * mm, fill=1, stroke=0)
        c.setFillColor(CHAMPAGNE_LT)
        c.setFont(font_bold, 7.5)
        for x, h in headers:
            if h in ("№", "Наименование"):
                c.drawString(x, yy + 1.0 * mm, h)
            else:
                c.drawRightString(x + 17 * mm, yy + 1.0 * mm, h)
        return yy - row_h - 1.2 * mm

    def ensure_space(yy, need=52 * mm):
        if yy < need:
            c.showPage()
            page_bg()
            draw_header()
            draw_footer()
            yy = page_h - 48 * mm
            yy = section_title(yy, "Смета (продолжение)")
        return yy

    n_item = 0
    for ri, room in enumerate(rooms, 1):
        y = ensure_space(y, 60 * mm)
        rname = room.get("name") or f"Потолок {ri}"
        if multi_rooms or (rooms and rooms[0].get("name")):
            # Заголовок комнаты/потолка
            c.setFillColor(IVORY_DEEP)
            c.setStrokeColor(CHAMPAGNE)
            c.setLineWidth(0.6)
            c.roundRect(14 * mm, y - 1.5 * mm, page_w - 28 * mm, row_h + 2 * mm,
                        1.5 * mm, fill=1, stroke=1)
            c.setFillColor(INK)
            c.setFont(font_bold, 9)
            prefix = f"{ri}. " if multi_rooms else ""
            c.drawString(17 * mm, y + 1.0 * mm, f"🏠 {prefix}{rname}"[:70])
            y -= row_h + 3 * mm

        y = table_header(y)
        room_lines = room.get("lines") or []
        if not room_lines:
            c.setFillColor(MUTED)
            c.setFont(font_reg, 8)
            c.drawString(col["name"], y + 1.2 * mm, "Нет позиций")
            y -= row_h
        for line in room_lines:
            y = ensure_space(y)
            if y < 52 * mm:
                y = ensure_space(y)
                y = table_header(y)
            n_item += 1
            if n_item % 2 == 0:
                c.setFillColor(ROW_ALT)
                c.rect(14 * mm, y - 1.0 * mm, page_w - 28 * mm, row_h, fill=1, stroke=0)
            c.setFillColor(INK)
            c.setFont(font_reg, 8)
            c.drawString(col["n"], y + 1.2 * mm, str(n_item))
            title = str(line.get("name") or "")[:48]
            c.drawString(col["name"], y + 1.2 * mm, title)
            c.drawString(col["unit"], y + 1.2 * mm, str(line.get("unit") or ""))
            c.drawRightString(col["qty"] + 17 * mm, y + 1.2 * mm, _fmt(line.get("qty")))
            c.drawRightString(col["price"] + 17 * mm, y + 1.2 * mm, _fmt(line.get("price")))
            c.setFont(font_bold, 8)
            c.drawRightString(col["sum"] + 22 * mm, y + 1.2 * mm, _fmt(line.get("total")))
            y -= row_h

        # Итого по потолку
        if multi_rooms:
            y = ensure_space(y, 40 * mm)
            room_sub = float(room.get("subtotal") or 0)
            c.setFillColor(NAVY_SOFT)
            c.roundRect(14 * mm, y - 0.8 * mm, page_w - 28 * mm, row_h + 0.5 * mm,
                        1.2 * mm, fill=1, stroke=0)
            c.setFillColor(CHAMPAGNE_LT)
            c.setFont(font_bold, 8)
            c.drawString(17 * mm, y + 1.0 * mm, "Итого по этому потолку")
            c.drawRightString(page_w - 18 * mm, y + 1.0 * mm, f"{_fmt(room_sub)} BYN")
            y -= row_h + 4 * mm
        else:
            y -= 2 * mm

    # ---- Сводка по заказу: общие количества ----
    try:
        from helpers import _aggregate_order_summary
        summary = _aggregate_order_summary(calc) or []
    except Exception as e:
        logger.warning("_aggregate_order_summary failed: %s", e)
        summary = []

    if summary and multi_rooms:
        y -= 4 * mm
        y = ensure_space(y, 55 * mm)
        y = section_title(y, "Сводка по заказу (всего)")
        y = table_header(y)
        n_sum = 0
        for line in summary:
            y = ensure_space(y)
            if y < 52 * mm:
                y = ensure_space(y)
                y = table_header(y)
            n_sum += 1
            if n_sum % 2 == 0:
                c.setFillColor(ROW_ALT)
                c.rect(14 * mm, y - 1.0 * mm, page_w - 28 * mm, row_h, fill=1, stroke=0)
            c.setFillColor(INK)
            c.setFont(font_reg, 8)
            c.drawString(col["n"], y + 1.2 * mm, str(n_sum))
            title = str(line.get("name") or "")[:48]
            c.drawString(col["name"], y + 1.2 * mm, title)
            c.drawString(col["unit"], y + 1.2 * mm, str(line.get("unit") or ""))
            qty = line.get("qty")
            c.drawRightString(col["qty"] + 17 * mm, y + 1.2 * mm, _fmt(qty))
            c.drawRightString(col["price"] + 17 * mm, y + 1.2 * mm, _fmt(line.get("price")))
            c.setFont(font_bold, 8)
            c.drawRightString(col["sum"] + 22 * mm, y + 1.2 * mm, _fmt(line.get("total")))
            y -= row_h

    y -= 4 * mm
    y = ensure_space(y, 48 * mm)

    c.setFillColor(NAVY)
    c.roundRect(14 * mm, y - 20 * mm, page_w - 28 * mm, 24 * mm, 3 * mm, fill=1, stroke=0)
    c.setFillColor(CHAMPAGNE)
    c.roundRect(14 * mm, y - 20 * mm, 2.2 * mm, 24 * mm, 1 * mm, fill=1, stroke=0)
    c.setStrokeColor(CHAMPAGNE)
    c.setLineWidth(0.9)
    c.line(18 * mm, y + 3.2 * mm, page_w - 16 * mm, y + 3.2 * mm)

    subtotal = float(calc.get("subtotal") or 0)
    discount_pct = float(calc.get("discount_pct") or 0)
    discount_amount = float(calc.get("discount_amount") or 0)
    total = float(calc.get("total") or 0)

    c.setFillColor(CHAMPAGNE_LT)
    c.setFont(font_reg, 8)
    c.drawString(22 * mm, y - 5 * mm, f"Сумма по смете: {_fmt(subtotal)} BYN")
    if discount_pct > 0:
        c.setFillColor(CHAMPAGNE)
        c.drawString(22 * mm, y - 10 * mm,
                     f"Скидка {int(discount_pct)}%:  -{_fmt(discount_amount)} BYN")
    c.setFillColor(white)
    c.setFont(font_bold, 14)
    y_total = y - 15 * mm if discount_pct > 0 else y - 13 * mm
    c.drawString(22 * mm, y_total, f"ИТОГО ЗАКАЗА  ·  {_fmt(total)} BYN")
    c.setFillColor(CHAMPAGNE)
    c.setFont(font_reg, 8)
    c.drawRightString(page_w - 18 * mm, y - 14 * mm, BRAND_NAME)

    c.showPage()
    page_bg()
    draw_header()
    draw_footer()
    y = page_h - 48 * mm
    y = section_title(y, f"Почему выбирают {BRAND_NAME}")

    benefits = [
        ("Точный замер", "Цифровой чертёж и расчёт — без сюрпризов на объекте"),
        ("Честная смета", "Каждая позиция открыта до подписания договора"),
        ("Свои бригады", "Опытные монтажники, а не случайные подрядчики"),
        ("Срок от 1 дня", "Быстрый монтаж без компромиссов по качеству"),
        ("Гарантия", "На материалы и работы — мы отвечаем за результат"),
        ("Премиум-материалы", "Проверенные поставщики плёнки и профиля"),
        ("Чистый монтаж", "Аккуратность и уважение к вашему интерьеру"),
        ("Под ключ", "От замера до готового потолка — один подрядчик"),
    ]
    box_w = (page_w - 32 * mm) / 2
    box_h = 20 * mm
    for i, (t, desc) in enumerate(benefits):
        if y - box_h < 24 * mm:
            c.showPage(); page_bg(); draw_header(); draw_footer()
            y = page_h - 48 * mm
            y = section_title(y, f"Почему выбирают {BRAND_NAME}")
        col_i = i % 2
        bx = 16 * mm + col_i * (box_w + 4 * mm)
        by = y - box_h
        c.setFillColor(CARD)
        c.setStrokeColor(LINE_SOFT)
        c.setLineWidth(0.5)
        c.roundRect(bx, by, box_w, box_h, 2.5 * mm, fill=1, stroke=1)
        c.setFillColor(CHAMPAGNE)
        c.circle(bx + 5.5 * mm, by + box_h / 2 + 1.5 * mm, 1.8 * mm, fill=1, stroke=0)
        c.setFillColor(INK)
        c.setFont(font_bold, 9)
        c.drawString(bx + 11 * mm, by + box_h / 2 + 2.5 * mm, t)
        c.setFillColor(MUTED)
        c.setFont(font_reg, 7)
        _lines = simpleSplit(desc, font_reg, 7, box_w - 18 * mm)[:3]
        for _li, _ln in enumerate(_lines):
            c.drawString(bx + 11 * mm, by + box_h / 2 - 2.5 * mm - _li * 3.4 * mm, _ln)
        if col_i == 1:
            y -= box_h + 3.2 * mm
    if len(benefits) % 2 == 1:
        y -= box_h + 3.2 * mm

    y -= 5 * mm
    if y < 42 * mm:
        c.showPage(); page_bg(); draw_header(); draw_footer()
        y = page_h - 48 * mm

    c.setFillColor(IVORY_DEEP)
    c.setStrokeColor(CHAMPAGNE)
    c.setLineWidth(0.8)
    c.roundRect(14 * mm, y - 26 * mm, page_w - 28 * mm, 28 * mm, 3 * mm, fill=1, stroke=1)
    c.setFillColor(INK)
    c.setFont(font_bold, 11)
    c.drawString(20 * mm, y - 9 * mm, "Ваш идеальный потолок ближе, чем вы думаете")
    c.setFillColor(MUTED)
    c.setFont(font_reg, 8)
    c.drawString(20 * mm, y - 15 * mm,
                 f"{BRAND_NAME} — точный замер, честная смета, аккуратный монтаж.")
    c.setFillColor(CHAMPAGNE_DK)
    c.setFont(font_bold, 9)
    c.drawString(20 * mm, y - 21 * mm, f"Остались вопросы? Звоните: {BRAND_PHONE}")

    c.save()
    buf.seek(0)
    return buf