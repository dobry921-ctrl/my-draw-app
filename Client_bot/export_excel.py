from io import BytesIO
from datetime import datetime
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment

from db import get_conn
from config import (
    LEAD_NEW, LEAD_ACCEPTED, LEAD_SCHEDULED, LEAD_DONE, LEAD_REJECTED,
    LEAD_STATUS_LABELS,
)

HEADER_FONT = Font(bold=True, color="FFFFFF", size=10)
HEADER_FILL = PatternFill("solid", fgColor="1a73e8")
THIN = Border(*[Side(style="thin")] * 4)
MONEY_FILL = PatternFill("solid", fgColor="E2EFDA")


def _style_header(ws, row=1):
    for cell in ws[row]:
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN
    ws.row_dimensions[row].height = 28


def _auto_width(ws, max_w=42):
    for col in ws.columns:
        length = 0
        letter = None
        for cell in col:
            if letter is None and hasattr(cell, "column_letter"):
                letter = cell.column_letter
            if cell.value is not None:
                length = max(length, len(str(cell.value)))
        if letter:
            ws.column_dimensions[letter].width = min(max(length + 2, 10), max_w)


def _money(ws, row, cols):
    for ci in cols:
        cell = ws.cell(row=row, column=ci)
        cell.number_format = "#,##0.00"
        cell.fill = MONEY_FILL


def export_all() -> BytesIO:
    wb = Workbook()
    conn = get_conn()

    # ============ Лист 1: Клиенты ============
    ws1 = wb.active
    ws1.title = "Клиенты"
    ws1.append([
        "Telegram ID", "Юзернейм", "Имя в Telegram", "Имя клиента",
        "Телефон", "Адрес", "Источник", "Тип источника", "Статус",
        "Первый визит", "Последний визит", "Всего визитов",
        "Проектов сохранено", "Дата заявки", "Напоминаний отправлено",
    ])
    _style_header(ws1)
    for r in conn.execute("""SELECT telegram_id, username, full_name, name,
                                    phone, address, source, source_type, status,
                                    first_seen_at, last_seen_at, open_count,
                                    project_count, lead_at, followup_count
                             FROM clients ORDER BY first_seen_at DESC"""):
        ws1.append([r[k] for k in r.keys()])
    _auto_width(ws1)
    ws1.freeze_panes = "A2"

    # ============ Лист 2: Заявки ============
    ws2 = wb.create_sheet("Заявки")
    ws2.append([
        "№", "Telegram ID", "Имя", "Телефон", "Адрес",
        "Удобное время", "Источник", "Статус", "Тип заявки",
        "Дата создания", "Дата монтажа", "Согласованная сумма",
        "Дата обработки", "КП отправлено",
    ])
    _style_header(ws2)
    kind_labels = {"visit": "Замер", "calc": "Расчёт стоимости"}
    for r in conn.execute("""SELECT id, telegram_id, name, phone, address,
                                    preferred_time, source, status, kind,
                                    created_at, install_date, final_total,
                                    contacted_at, kp_sent_at
                             FROM leads ORDER BY id DESC"""):
        ws2.append([
            r["id"], r["telegram_id"], r["name"], r["phone"], r["address"],
            r["preferred_time"], r["source"],
            LEAD_STATUS_LABELS.get(r["status"], r["status"] or "—"),
            kind_labels.get(r["kind"] or "visit", r["kind"] or "—"),
            r["created_at"], r["install_date"], r["final_total"],
            r["contacted_at"], r["kp_sent_at"],
        ])
    _auto_width(ws2)
    ws2.freeze_panes = "A2"

    # ============ Лист 3: Аналитика ============
    ws3 = wb.create_sheet("Аналитика")
    ws3.append(["Эффективность источников"])
    ws3["A1"].font = Font(bold=True, size=12)
    ws3.append(["Источник", "Тип источника", "Клиентов", "Заявок", "Конверсия %"])
    _style_header(ws3, ws3.max_row)
    src_clients, src_leads, src_type = defaultdict(int), defaultdict(int), {}
    for r in conn.execute("SELECT source, source_type FROM clients"):
        s = r["source"] or "direct"
        src_clients[s] += 1
        src_type[s] = r["source_type"] or "direct"
    for r in conn.execute("SELECT source FROM leads"):
        s = r["source"] or "direct"
        src_leads[s] += 1
        src_type.setdefault(s, "direct")
    for s in sorted(src_clients.keys(), key=lambda x: -src_clients[x]):
        c = src_clients[s]; l = src_leads.get(s, 0)
        pct = f"{(l / c * 100):.1f}" if c else "0"
        ws3.append([s, src_type.get(s, "direct"), c, l, pct])
    ws3.append([])
    ws3.append(["Динамика по дням (30 дней)"])
    ws3.cell(row=ws3.max_row, column=1).font = Font(bold=True, size=12)
    ws3.append(["Дата", "Зашли", "Новых", "Оставили заявку"])
    _style_header(ws3, ws3.max_row)
    by_day = defaultdict(lambda: {"starts": 0, "new": 0, "leads": 0})
    for r in conn.execute("""SELECT substr(created_at, 1, 10) AS d, event_type
                             FROM events
                             WHERE datetime(created_at) >= datetime('now', '-30 days')"""):
        d = r["d"]
        if r["event_type"] in ("start", "start_qr", "start_link", "return"):
            by_day[d]["starts"] += 1
        if r["event_type"] in ("start", "start_qr", "start_link"):
            by_day[d]["new"] += 1
        if r["event_type"] == "lead_created":
            by_day[d]["leads"] += 1
    for d in sorted(by_day.keys(), reverse=True):
        v = by_day[d]
        ws3.append([d, v["starts"], v["new"], v["leads"]])
    _auto_width(ws3)

    # ============ Лист 4: Прайс ============
    ws4 = wb.create_sheet("Прайс")
    ws4.append(["Категория", "Позиция", "Единица",
                "Цена закупки", "Цена продажи", "Маржа на ед.",
                "Наценка %", "Создано", "Обновлено"])
    _style_header(ws4)
    cat_labels = {"film": "Плёнка", "profile": "Профиль",
                  "cornice": "Карниз", "lighting": "Освещение"}
    for r in conn.execute("SELECT * FROM price_items ORDER BY category, name"):
        pp = float(r["purchase_price"] or 0)
        sp = float(r["sale_price"] or 0)
        m = sp - pp
        markup = (m / pp * 100) if pp > 0 else 0
        ws4.append([
            cat_labels.get(r["category"], r["category"]),
            r["name"], r["unit"], pp, sp, round(m, 2),
            round(markup, 1), r["created_at"], r["updated_at"],
        ])
    _auto_width(ws4)
    # Денежные колонки
    for i in range(2, ws4.max_row + 1):
        _money(ws4, i, [4, 5, 6])

    # ============ Лист 5: МАРЖА ПО МЕСЯЦАМ ============
    from helpers import calculate_project_cost
    ws5 = wb.create_sheet("Маржа по месяцам")
    ws5.append(["МЕСЯЦ", "ЗАКАЗОВ ВЫПОЛНЕНО",
                "СЕБЕСТОИМОСТЬ BYN", "ПРОДАЖА BYN",
                "МАРЖА BYN", "МАРЖА %", "СРЕДНИЙ ЧЕК BYN"])
    _style_header(ws5)

    # Собираем выполненные заказы (status = done)
    rows = conn.execute("""SELECT * FROM leads WHERE status = ?
                           ORDER BY COALESCE(install_date, created_at) ASC""",
                        (LEAD_DONE,)).fetchall()

    by_month = defaultdict(lambda: {
        "count": 0, "purchase": 0.0, "sale": 0.0, "margin": 0.0,
    })

    for r in rows:
        lead = dict(r)
        dt_raw = lead.get("install_date") or lead.get("created_at") or ""
        month = str(dt_raw)[:7] or "—"
        project_json = lead.get("project_json") or ""

        try:
            calc_sale = calculate_project_cost(project_json, mode="sale")
            calc_purchase = calculate_project_cost(project_json, mode="purchase")
        except Exception:
            calc_sale = {"total": 0}
            calc_purchase = {"total": 0}

        sale_total = float(lead.get("final_total") or calc_sale.get("total") or 0)
        purchase_total = float(calc_purchase.get("total") or 0)
        margin = sale_total - purchase_total

        by_month[month]["count"] += 1
        by_month[month]["purchase"] += purchase_total
        by_month[month]["sale"] += sale_total
        by_month[month]["margin"] += margin

    total_count = 0
    total_purchase = total_sale = total_margin = 0.0

    for month in sorted(by_month.keys(), reverse=True):
        v = by_month[month]
        avg_check = (v["sale"] / v["count"]) if v["count"] else 0
        margin_pct = (v["margin"] / v["sale"] * 100) if v["sale"] > 0 else 0
        ws5.append([
            month,
            v["count"],
            round(v["purchase"], 2),
            round(v["sale"], 2),
            round(v["margin"], 2),
            round(margin_pct, 1),
            round(avg_check, 2),
        ])
        total_count += v["count"]
        total_purchase += v["purchase"]
        total_sale += v["sale"]
        total_margin += v["margin"]

    # Строка итого
    if by_month:
        total_margin_pct = (total_margin / total_sale * 100) if total_sale > 0 else 0
        total_avg = (total_sale / total_count) if total_count else 0
        ws5.append([
            "ИТОГО", total_count,
            round(total_purchase, 2), round(total_sale, 2),
            round(total_margin, 2), round(total_margin_pct, 1),
            round(total_avg, 2),
        ])
        for cell in ws5[ws5.max_row]:
            cell.font = Font(bold=True)
            cell.border = THIN

    _auto_width(ws5)
    # Форматируем деньги
    for i in range(2, ws5.max_row + 1):
        _money(ws5, i, [3, 4, 5, 7])
    ws5.column_dimensions["B"].width = 20
    ws5.column_dimensions["C"].width = 20
    ws5.column_dimensions["D"].width = 18
    ws5.column_dimensions["E"].width = 16
    ws5.column_dimensions["F"].width = 12
    ws5.column_dimensions["G"].width = 18

    # ============ Лист 6: Заказы (детально) ============
    ws6 = wb.create_sheet("Заказы (детально)")
    ws6.append([
        "№", "Дата монтажа", "Клиент", "Телефон", "Адрес",
        "Статус", "Себестоимость BYN", "Продажа BYN",
        "Маржа BYN", "Маржа %",
    ])
    _style_header(ws6)

    for r in conn.execute("""SELECT * FROM leads
                             WHERE status IN (?, ?)
                             ORDER BY COALESCE(install_date, created_at) DESC""",
                          (LEAD_SCHEDULED, LEAD_DONE)):
        lead = dict(r)
        project_json = lead.get("project_json") or ""
        try:
            calc_sale = calculate_project_cost(project_json, mode="sale")
            calc_purchase = calculate_project_cost(project_json, mode="purchase")
        except Exception:
            calc_sale = {"total": 0}
            calc_purchase = {"total": 0}
        sale_total = float(lead.get("final_total") or calc_sale.get("total") or 0)
        purchase_total = float(calc_purchase.get("total") or 0)
        margin = sale_total - purchase_total
        margin_pct = (margin / sale_total * 100) if sale_total > 0 else 0

        ws6.append([
            lead.get("id"),
            lead.get("install_date") or "—",
            lead.get("name") or "—",
            lead.get("phone") or "—",
            lead.get("address") or "—",
            LEAD_STATUS_LABELS.get(lead.get("status"), lead.get("status") or "—"),
            round(purchase_total, 2),
            round(sale_total, 2),
            round(margin, 2),
            round(margin_pct, 1),
        ])
    _auto_width(ws6)
    for i in range(2, ws6.max_row + 1):
        _money(ws6, i, [7, 8, 9])
    ws6.freeze_panes = "A2"

    conn.close()
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf