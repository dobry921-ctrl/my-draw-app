import logging

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import (
    ADMIN_CHAT_ID, MENU,
    LEAD_SCHEDULED, LEAD_DONE, LEAD_CONTACTED, LEAD_POSTPONED,
    LEAD_STATUS_LABELS,
)
from helpers import (
    md_escape, format_date_ddmmyyyy, log_action, send_menu,
    fmt_money, list_active_orders, list_done_orders, transition_lead_status,
    get_lead, calculate_project_cost, build_restore_url,
    list_object_photos,
)

logger = logging.getLogger(__name__)


def _is_admin(update):
    return bool(update.effective_user and update.effective_user.id == ADMIN_CHAT_ID)


def _orders_kb(active_tab: str = "active"):
    def mark(key, label):
        return ("✅ " + label) if active_tab == key else label
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(mark("active", "🔧 В работе"),
                              callback_data="orders_active"),
         InlineKeyboardButton(mark("done", "✅ Выполненные"),
                              callback_data="orders_done")],
        [InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")],
    ])


async def orders_list(update, context, tab: str = "active") -> int:
    """Раздел «Заказы» — все заказы клиентов со статусом «в работу»/«выполнен»."""
    if not _is_admin(update): return MENU
    q = update.callback_query
    if q and (q.data or "").startswith("orders_"):
        tab = (q.data or "").replace("orders_", "")
    if q: await q.answer()
    if tab not in ("active", "done"):
        tab = "active"

    rows = list_active_orders() if tab == "active" else list_done_orders()

    if not rows:
        text = (
            "📦 *Заказы — В работе*\n\n_Пока нет заказов. "
            "Сюда попадут клиенты, которые согласовали цену и выбрали дату._"
            if tab == "active" else
            "📦 *Заказы — Выполненные*\n\n_Пока пусто._"
        )
        await send_menu(update, context, text, _orders_kb(tab))
        return MENU

    lines = [f"📦 *Заказы — {'В работе' if tab == 'active' else 'Выполненные'}*",
             f"Найдено: *{len(rows)}*", ""]
    kb_rows = []
    for o in rows[:40]:
        lead_id = o["id"]
        date_s = format_date_ddmmyyyy(o.get("install_date"))
        addr = (o.get("address") or "—")[:30]
        name = (o.get("name") or "—")[:20]
        total = o.get("final_total") or 0
        label = f"📅 {date_s} · {name} · {addr}"
        if total:
            label += f" · {fmt_money(total)}"
        if len(label) > 62:
            label = label[:59] + "…"
        kb_rows.append([InlineKeyboardButton(label, callback_data=f"order_view_{lead_id}")])

    kb_rows.extend(_orders_kb(tab).inline_keyboard)
    text = "\n".join(lines)
    await send_menu(update, context, text, InlineKeyboardMarkup(kb_rows))
    return MENU


async def order_card(update, context, lead_id: int = None) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    if lead_id is None:
        try: lead_id = int((q.data or "").replace("order_view_", ""))
        except (ValueError, TypeError): return MENU
    if q: await q.answer()

    o = get_lead(lead_id)
    if not o:
        await q.message.reply_text("Заказ не найден."); return MENU

    status = o.get("status") or LEAD_SCHEDULED
    is_done = (status == LEAD_DONE)

    project_json = o.get("project_json") or ""
    try:
        calc_sale = calculate_project_cost(project_json, mode="sale")
        calc_purchase = calculate_project_cost(project_json, mode="purchase")
    except Exception:
        calc_sale = {"total": 0}
        calc_purchase = {"total": 0}

    sale_total = float(o.get("final_total") or calc_sale.get("total") or 0)
    purchase_total = float(calc_purchase.get("total") or 0)
    margin = sale_total - purchase_total

    lines = [
        f"📦 *Заказ #{lead_id}*",
        f"{LEAD_STATUS_LABELS.get(status, status)}",
        "",
        f"👤 {md_escape(o.get('name') or '—')}",
        f"📞 `{md_escape(o.get('phone') or '—')}`",
        f"🏠 {md_escape(o.get('address') or '—')}",
        f"📅 Дата монтажа: *{format_date_ddmmyyyy(o.get('install_date'))}*",
        f"🕐 Удобное время: {md_escape(o.get('preferred_time') or '—')}",
        "",
        f"📦 Себестоимость: *{fmt_money(purchase_total)} BYN*",
        f"💰 Продажа: *{fmt_money(sale_total)} BYN*",
        f"📈 Маржа: *{fmt_money(margin)} BYN*",
    ]
    notes = (o.get("notes") or "").strip()
    if notes:
        lines.append("")
        lines.append("*Заметки:*")
        lines.append(md_escape(notes[-600:]))
    photos = list_object_photos(lead_id=lead_id, limit=3)
    if photos:
        lines.append(f"\n📷 Фото: *{len(photos)}*")

    rows = []
    rows.append([InlineKeyboardButton("👁 Открыть проект клиента",
                                       callback_data=f"order_open_{lead_id}")])
    rows.append([InlineKeyboardButton("💼 Открыть КП/смету",
                                       callback_data=f"order_kp_{lead_id}")])
    tg_id = o.get("telegram_id")
    chat_url = f"tg://user?id={tg_id}" if tg_id else None
    try:
        from helpers import get_client as _gc
        cl = _gc(int(tg_id)) if tg_id else None
        uname = ((cl or {}).get("username") or "").lstrip("@")
        if uname:
            chat_url = f"https://t.me/{uname}"
    except Exception:
        pass
    if chat_url:
        rows.append([InlineKeyboardButton("💬 Чат с клиентом", url=chat_url)])
    rows.append([
        InlineKeyboardButton("📞 Связались", callback_data=f"lead_st_{lead_id}_contacted"),
        InlineKeyboardButton("⏸ Отложено", callback_data=f"lead_st_{lead_id}_postponed"),
    ])
    rows.append([InlineKeyboardButton("📝 Заметка", callback_data=f"lead_note_{lead_id}")])
    if photos:
        rows.append([InlineKeyboardButton("📷 Показать фото", callback_data=f"lead_photos_{lead_id}")])
    if not is_done:
        rows.append([InlineKeyboardButton("✅ Выполнено",
                                           callback_data=f"order_done_{lead_id}")])
    else:
        rows.append([InlineKeyboardButton("↩️ Вернуть в работу",
                                           callback_data=f"order_reopen_{lead_id}")])
    rows.append([InlineKeyboardButton("🔙 К заказам", callback_data="orders_active")])

    await send_menu(update, context, "\n".join(lines), InlineKeyboardMarkup(rows))
    return MENU


async def order_open_project(update, context) -> int:
    """Открыть draw.html с проектом клиента (только для админа)."""
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("order_open_", ""))
    except (ValueError, TypeError): return MENU
    o = get_lead(lead_id)
    if not o:
        await q.message.reply_text("Заказ не найден."); return MENU
    pj = o.get("project_json") or ""
    if not pj:
        await q.message.reply_text("Нет проекта."); return MENU

    from telegram import WebAppInfo
    edit_url = build_restore_url(pj, open3d=True)
    viewer_url = build_restore_url(pj, open3d=True, viewer=True)
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✏️ Редактор", web_app=WebAppInfo(url=edit_url)),
        InlineKeyboardButton("🔗 Ссылка клиенту", url=viewer_url),
    ]])
    msg = await q.message.reply_text(
        f"Проект заказа #{lead_id}. Редактор доступен вам, отдельную ссылку "
        "для просмотра можно переслать заказчику.",
        reply_markup=kb)
    from helpers import remember_msg
    remember_msg(context, msg, is_rk=False)
    log_action(update.effective_user, f"открыл проект заказа #{lead_id}", role="admin")
    return MENU


async def order_open_kp(update, context) -> int:
    """Открыть КП заказа (перейти в раздел КП)."""
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("order_kp_", ""))
    except (ValueError, TypeError): return MENU
    from handlers.kp import show_kp
    return await show_kp(update, context, lead_id=lead_id)


async def order_mark_done(update, context) -> int:
    """Пометить заказ выполненным."""
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("order_done_", ""))
    except (ValueError, TypeError): return MENU
    o = get_lead(lead_id)
    if not o:
        await q.message.reply_text("Заказ не найден."); return MENU
    if not transition_lead_status(lead_id, LEAD_SCHEDULED, LEAD_DONE):
        current = get_lead(lead_id)
        if current and current.get("status") == LEAD_DONE:
            await q.message.reply_text(f"Заказ #{lead_id} уже отмечен выполненным.")
        else:
            await q.message.reply_text("Статус заказа уже изменился. Обновляю карточку.")
        return await order_card(update, context, lead_id=lead_id)
    log_action(update.effective_user, f"закрыл заказ #{lead_id} как выполненный",
               role="admin")
    await q.message.reply_text(f"✅ Заказ #{lead_id} выполнен.")
    return await order_card(update, context, lead_id=lead_id)


async def order_reopen(update, context) -> int:
    """Вернуть выполненный заказ в работу."""
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("order_reopen_", ""))
    except (ValueError, TypeError): return MENU
    current = get_lead(lead_id)
    if not current:
        await q.message.reply_text("Заказ не найден.")
        return MENU
    if not transition_lead_status(lead_id, LEAD_DONE, LEAD_SCHEDULED):
        await q.message.reply_text(f"Статус заказа #{lead_id} уже изменился.")
        return await order_card(update, context, lead_id=lead_id)
    log_action(update.effective_user, f"вернул заказ #{lead_id} в работу",
               role="admin")
    await q.message.reply_text(f"↩️ Заказ #{lead_id} снова в работе.")
    return await order_card(update, context, lead_id=lead_id)