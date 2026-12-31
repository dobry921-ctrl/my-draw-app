"""Дашборд, воронка, шаблоны сообщений, предоплата."""
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.constants import ParseMode

from config import (
    ADMIN_CHAT_ID, MENU, FUNNEL_GROUPS, LEAD_STATUS_LABELS,
    LEAD_PREPAY, WAIT_PREPAY_AMOUNT, WAIT_TEMPLATE_SEND,
    MSG_TEMPLATES, BRAND_NAME,
)
from helpers import (
    md_escape, log_action, send_menu, fmt_money, get_lead,
    set_lead_status, mark_prepay, now_str,
)
from services.analytics_svc import funnel_counts, conversion_stats, source_ltv
from services.messaging_svc import (
    get_template, list_template_keys, template_label, log_template_send,
    claim_template_send, confirm_template_send, release_template_send,
)

logger = logging.getLogger(__name__)


def _is_admin(update):
    return bool(update.effective_user and update.effective_user.id == ADMIN_CHAT_ID)


async def dashboard(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    if q:
        await q.answer()
    log_action(update.effective_user, "открыл дашборд", role="admin")
    s30 = conversion_stats(30)
    s7 = conversion_stats(7)
    funnel = funnel_counts()

    lines = [
        "📊 *Дашборд APEX*",
        "",
        "*Конверсия за 30 дней:*",
        f"👥 Зашли: *{s30['starts']}*",
        f"🎨 Триал: *{s30['trials']}* ({s30['c_start_trial']}%)",
        f"💾 Проекты: *{s30['projects']}*",
        f"📞 Заявки: *{s30['leads']}* ({s30['c_project_lead']}% от проектов)",
        f"🔧 В работу: *{s30['scheduled']}* ({s30['c_lead_schedule']}%)",
        f"✅ Выполнено: *{s30['done']}*",
        f"💰 Ср. чек: *{fmt_money(s30['avg_check'])}* · сумма: *{fmt_money(s30['sum_sales'])}*",
        "",
        f"_7 дней: зашли {s7['starts']}, заявки {s7['leads']}, монтаж {s7['scheduled']}_",
        "",
        "*Воронка (все время):*",
    ]
    for st, label in LEAD_STATUS_LABELS.items():
        cnt = funnel.get(st, 0)
        if cnt:
            lines.append(f"  {label}: *{cnt}*")

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🗂 Канбан / воронка", callback_data="adm_funnel")],
        [InlineKeyboardButton("📈 LTV по источникам", callback_data="adm_ltv")],
        [InlineKeyboardButton("💬 Шаблоны сообщений", callback_data="adm_templates")],
        [InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")],
    ])
    await send_menu(update, context, "\n".join(lines), kb)
    return MENU


async def funnel_board(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    if q:
        await q.answer()
    from db import get_conn
    counts = funnel_counts()
    lines = ["🗂 *Канбан заявок*", ""]
    kb_rows = []
    for key, group in FUNNEL_GROUPS.items():
        lines.append(f"*{group['title']}*")
        total = 0
        for st in group["statuses"]:
            c = counts.get(st, 0)
            total += c
            if c:
                lines.append(f"  {LEAD_STATUS_LABELS.get(st, st)}: *{c}*")
                kb_rows.append([InlineKeyboardButton(
                    f"{LEAD_STATUS_LABELS.get(st, st)} ({c})",
                    callback_data=f"adm_funnel_list_{st}",
                )])
        if total == 0:
            lines.append("  _пусто_")
        lines.append("")
    kb_rows.append([InlineKeyboardButton("🔙 Дашборд", callback_data="adm_dashboard")])
    await send_menu(update, context, "\n".join(lines), InlineKeyboardMarkup(kb_rows))
    return MENU


async def funnel_list(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    st = (q.data or "").replace("adm_funnel_list_", "")
    from db import get_conn
    conn = get_conn()
    try:
        rows = conn.execute(
            """SELECT id, name, phone, address, status, created_at, install_date
               FROM leads WHERE status=? ORDER BY id DESC LIMIT 25""",
            (st,),
        ).fetchall()
    finally:
        conn.close()
    lines = [f"{LEAD_STATUS_LABELS.get(st, st)} — {len(rows)}", ""]
    kb_rows = []
    for r in rows:
        label = f"#{r['id']} · {(r['name'] or '—')[:20]} · {(r['address'] or '')[:18]}"
        kb_rows.append([InlineKeyboardButton(label, callback_data=f"adm_lead_{r['id']}")])
    kb_rows.append([InlineKeyboardButton("🔙 Воронка", callback_data="adm_funnel")])
    await send_menu(update, context, "\n".join(lines), InlineKeyboardMarkup(kb_rows))
    return MENU


async def ltv_sources(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    rows = source_ltv(90)
    lines = ["📈 *LTV / выручка по источникам* (90 дн.)", ""]
    if not rows:
        lines.append("_Нет данных._")
    for r in rows[:20]:
        emoji = "📱" if r["source_type"] == "qr" else ("🔗" if r["source_type"] == "link" else "🌐")
        lines.append(
            f"{emoji} `{r['source']}`\n"
            f"  клиентов *{r['clients']}* · заявок *{r['leads']}* · "
            f"выполнено *{r['done']}* · выручка *{fmt_money(r['revenue'])}* · "
            f"LTV *{fmt_money(r['ltv'])}*"
        )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 Дашборд", callback_data="adm_dashboard")],
    ])
    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3950] + "\n…"
    await send_menu(update, context, text, kb)
    return MENU


async def templates_menu(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    if q:
        await q.answer()
    lines = [
        "💬 *Шаблоны сообщений*",
        "Выберите шаблон, затем укажите Telegram ID клиента "
        "или откройте из карточки заявки.",
        "",
    ]
    kb_rows = []
    for key in list_template_keys():
        lines.append(f"• *{template_label(key)}*")
        kb_rows.append([InlineKeyboardButton(
            template_label(key), callback_data=f"tpl_pick_{key}")])
    kb_rows.append([InlineKeyboardButton("🔙 Дашборд", callback_data="adm_dashboard")])
    await send_menu(update, context, "\n".join(lines), InlineKeyboardMarkup(kb_rows))
    return MENU


async def template_pick(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    key = (q.data or "").replace("tpl_pick_", "")
    if key not in MSG_TEMPLATES:
        return MENU
    context.user_data["tpl_key"] = key
    context.user_data["state"] = WAIT_TEMPLATE_SEND
    preview = get_template(key)
    await q.message.reply_text(
        f"Шаблон: *{template_label(key)}*\n\n"
        f"Текст:\n{preview}\n\n"
        f"Введите Telegram ID клиента для отправки:",
        parse_mode=ParseMode.MARKDOWN,
    )
    return WAIT_TEMPLATE_SEND


async def template_send_to_id(update, context) -> int:
    if not _is_admin(update):
        return MENU
    key = context.user_data.pop("tpl_key", None)
    if not key:
        return MENU
    raw = (update.message.text or "").strip()
    try:
        tg_id = int(raw)
    except ValueError:
        await update.message.reply_text("Нужен числовой Telegram ID:")
        context.user_data["tpl_key"] = key
        return WAIT_TEMPLATE_SEND
    text = get_template(key)
    try:
        await context.bot.send_message(tg_id, text)
        log_template_send(tg_id, key)
        log_action(update.effective_user, f"шаблон {key} → {tg_id}", role="admin")
        await update.message.reply_text(f"✅ Отправлено `{tg_id}`", parse_mode=ParseMode.MARKDOWN)
    except Exception as e:
        await update.message.reply_text(f"❌ Не удалось: {e}")
    context.user_data["state"] = MENU
    return MENU


async def send_template_to_lead(update, context) -> int:
    """callback: tpl_lead_{key}_{lead_id}"""
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    rest = (q.data or "").replace("tpl_lead_", "", 1)
    try:
        key, lead_id_str = rest.rsplit("_", 1)
        lead_id = int(lead_id_str)
    except Exception:
        return MENU
    lead = get_lead(lead_id)
    if not lead or not lead.get("telegram_id"):
        await q.message.reply_text("Нет клиента.")
        return MENU
    text = get_template(key)
    # Один и тот же callback на карточке заявки не должен рассылать сообщение повторно.
    source_id = getattr(q.message, "message_id", 0)
    claim_key = f"manual_{key}_{source_id}"[:64]
    tg_id = int(lead["telegram_id"])
    claim_id = claim_template_send(tg_id, claim_key, lead_id=lead_id)
    if claim_id is None:
        await q.message.reply_text("ℹ️ Это сообщение с данной карточки уже отправлялось.")
        return MENU
    sent_to_telegram = False
    try:
        await context.bot.send_message(tg_id, text)
        sent_to_telegram = True
        confirm_template_send(claim_id)
        log_template_send(tg_id, key, lead_id=lead_id)
        log_action(update.effective_user, f"шаблон {key} → lead #{lead_id}", role="admin")
        await q.message.reply_text("✅ Сообщение отправлено клиенту.")
    except Exception as e:
        if not sent_to_telegram:
            try:
                release_template_send(claim_id)
            except Exception:
                logger.exception("template send claim cleanup lead=%s", lead_id)
        await q.message.reply_text(f"❌ {e}")
    return MENU


async def prepay_start(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    try:
        lead_id = int((q.data or "").replace("lead_prepay_", ""))
    except (ValueError, TypeError):
        return MENU
    context.user_data["prepay_lead_id"] = lead_id
    context.user_data["state"] = WAIT_PREPAY_AMOUNT
    await q.message.reply_text(
        f"💳 Введите сумму предоплаты по заявке #{lead_id} (BYN):")
    return WAIT_PREPAY_AMOUNT


async def prepay_save(update, context) -> int:
    if not _is_admin(update):
        return MENU
    lead_id = context.user_data.pop("prepay_lead_id", None)
    if not lead_id:
        return MENU
    raw = (update.message.text or "").strip().replace(",", ".")
    try:
        amount = float(raw)
    except ValueError:
        await update.message.reply_text("Введите число:")
        context.user_data["prepay_lead_id"] = lead_id
        return WAIT_PREPAY_AMOUNT
    if not mark_prepay(lead_id, amount):
        await update.message.reply_text(
            "❌ Не удалось зафиксировать предоплату. Сумма должна быть положительной, "
            "не превышать сумму КП, а заявка должна существовать."
        )
        context.user_data["prepay_lead_id"] = lead_id
        context.user_data["state"] = WAIT_PREPAY_AMOUNT
        return WAIT_PREPAY_AMOUNT
    log_action(update.effective_user, f"предоплата {amount} по #{lead_id}", role="admin")
    await update.message.reply_text(
        f"✅ Предоплата *{fmt_money(amount)} BYN* зафиксирована. "
        f"Статус → {LEAD_STATUS_LABELS[LEAD_PREPAY]}",
        parse_mode=ParseMode.MARKDOWN,
    )
    context.user_data["state"] = MENU
    from handlers.admin_cmd import show_lead_card
    return await show_lead_card(update, context, lead_id=lead_id)
