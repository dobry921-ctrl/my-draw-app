import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import (
    ADMIN_CHAT_ID, TIMEZONE, MENU, LEAD_SCHEDULED, LEAD_DONE, LEAD_NEW,
    LEAD_CONTACTED, LEAD_POSTPONED, LEAD_STATUS_LABELS, WAIT_LEAD_NOTES, local_now,
)
from db import get_conn, backup_db, list_backups, restore_db_from_path
from helpers import (
    md_escape, format_date_ddmmyyyy, log_action, send_menu,
    build_restore_url, get_lead, count_active_orders, count_client_projects,
    update_lead, append_lead_note, list_object_photos, now_str,
)
from export_excel import export_all

logger = logging.getLogger(__name__)


def _is_admin(update):
    return bool(update.effective_user and update.effective_user.id == ADMIN_CHAT_ID)


async def _deny(update):
    if update.callback_query:
        await update.callback_query.answer("Нет доступа", show_alert=True)
    elif update.message:
        await update.message.reply_text("Нет доступа.")


# ============ /admin ============

async def cmd_admin(update, context) -> int:
    if not _is_admin(update):
        await _deny(update); return MENU
    user = update.effective_user
    was_client = context.user_data.pop("admin_as_client", None)
    log_action(user, "/admin (главная панель)" +
               (" — выход из клиентского режима" if was_client else ""), role="admin")

    conn = get_conn()
    try:
        total_clients = conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0]
        today = datetime.now(ZoneInfo(TIMEZONE)).strftime("%Y-%m-%d")
        today_clients = conn.execute(
            "SELECT COUNT(*) FROM clients WHERE substr(first_seen_at,1,10)=?", (today,)).fetchone()[0]
        today_leads = conn.execute(
            "SELECT COUNT(*) FROM leads WHERE substr(created_at,1,10)=?", (today,)).fetchone()[0]
        total_leads = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        total_projects = conn.execute("SELECT COUNT(*) FROM client_projects").fetchone()[0]
        new_leads = conn.execute("SELECT COUNT(*) FROM leads WHERE status=?",
                                  (LEAD_NEW,)).fetchone()[0]
        active_orders = conn.execute("SELECT COUNT(*) FROM leads WHERE status=?",
                                      (LEAD_SCHEDULED,)).fetchone()[0]
        done_orders = conn.execute("SELECT COUNT(*) FROM leads WHERE status=?",
                                    (LEAD_DONE,)).fetchone()[0]
    finally:
        conn.close()

    text = (
        "🛡 *Админ-панель APEX*\n\n"
        f"👥 Всего клиентов: *{total_clients}*\n"
        f"📅 Сегодня зашли: *{today_clients}*\n"
        f"📞 Новых заявок: *{new_leads}* (всего {total_leads})\n"
        f"🔧 Заказов в работе: *{active_orders}*\n"
        f"✅ Выполнено: *{done_orders}*\n"
        f"📐 Всего проектов: *{total_projects}*\n"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Дашборд", callback_data="adm_dashboard"),
         InlineKeyboardButton("🗂 Воронка", callback_data="adm_funnel")],
        [InlineKeyboardButton("📊 Сегодня", callback_data="adm_today"),
         InlineKeyboardButton("📊 Неделя", callback_data="adm_week"),
         InlineKeyboardButton("📊 Месяц", callback_data="adm_month")],
        [InlineKeyboardButton("📞 Заявки", callback_data="adm_leads"),
         InlineKeyboardButton("📦 Заказы", callback_data="orders_active")],
        [InlineKeyboardButton("👥 Клиенты", callback_data="adm_clients"),
         InlineKeyboardButton("💰 Прайс", callback_data="price_home")],
        [InlineKeyboardButton("📅 Календарь", callback_data="cal_home"),
         InlineKeyboardButton("🚚 Маршрут", callback_data="cal_route")],
        [InlineKeyboardButton("🔥 Горячие", callback_data="adm_hot"),
         InlineKeyboardButton("💬 Шаблоны", callback_data="adm_templates")],
        [InlineKeyboardButton("📎 QR/источники", callback_data="adm_qr")],
        [InlineKeyboardButton("📥 Excel", callback_data="adm_export"),
         InlineKeyboardButton("💾 Бэкап", callback_data="adm_backup")],
        [InlineKeyboardButton("📢 Рассылка", callback_data="adm_broadcast")],
        [InlineKeyboardButton("👤 Как клиент", callback_data="adm_as_client")],
    ])
    await send_menu(update, context, text, kb)
    return MENU


# ============ Отчёты ============

async def _report(update, context, days, title):
    tz = ZoneInfo(TIMEZONE)
    now = datetime.now(tz)
    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    end = now.replace(hour=23, minute=59, second=59)
    from_s = start.strftime("%Y-%m-%d %H:%M:%S")
    to_s = end.strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        total = conn.execute("""SELECT COUNT(DISTINCT telegram_id) FROM events
            WHERE event_type IN ('start','start_qr','start_link','return')
              AND created_at BETWEEN ? AND ?""", (from_s, to_s)).fetchone()[0]
        new_c = conn.execute("""SELECT COUNT(*) FROM clients
            WHERE first_seen_at BETWEEN ? AND ?""", (from_s, to_s)).fetchone()[0]
        trials = conn.execute("""SELECT COUNT(*) FROM events
            WHERE event_type='trial_started' AND created_at BETWEEN ? AND ?""",
            (from_s, to_s)).fetchone()[0]
        projects = conn.execute("""SELECT COUNT(*) FROM events
            WHERE event_type='project_saved' AND created_at BETWEEN ? AND ?""",
            (from_s, to_s)).fetchone()[0]
        leads = conn.execute("""SELECT COUNT(*) FROM leads
            WHERE created_at BETWEEN ? AND ?""", (from_s, to_s)).fetchone()[0]
        calc_leads = conn.execute("""SELECT COUNT(*) FROM leads
            WHERE kind='calc' AND created_at BETWEEN ? AND ?""", (from_s, to_s)).fetchone()[0]
        scheduled = conn.execute("""SELECT COUNT(*) FROM leads
            WHERE status=? AND created_at BETWEEN ? AND ?""",
            (LEAD_SCHEDULED, from_s, to_s)).fetchone()[0]
        top_src = conn.execute("""SELECT COALESCE(c.source,'direct') AS src,
                                         COUNT(DISTINCT e.telegram_id) AS cnt
            FROM events e LEFT JOIN clients c ON c.telegram_id = e.telegram_id
            WHERE e.event_type IN ('start','start_qr','start_link','return')
              AND e.created_at BETWEEN ? AND ?
            GROUP BY src ORDER BY cnt DESC LIMIT 10""", (from_s, to_s)).fetchall()
    finally:
        conn.close()

    lines = [
        f"📊 *{title}*",
        f"_{start.strftime('%d.%m')} – {end.strftime('%d.%m.%Y')}_",
        "",
        f"👥 Зашли: *{total}*",
        f"🆕 Новых: *{new_c}*",
        f"🎨 Запустили конструктор: *{trials}*",
        f"💾 Сохранили проект: *{projects}*",
        f"📞 Оставили заявку: *{leads}*",
        f"💰 Запросили расчёт: *{calc_leads}*",
        f"🔧 Согласовали и в работу: *{scheduled}*",
        "",
    ]
    if top_src:
        lines.append("*Топ источников:*")
        for i, r in enumerate(top_src, 1):
            lines.append(f"{i}. `{r['src']}` — {r['cnt']}")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")]])
    await send_menu(update, context, "\n".join(lines), kb)


async def cb_report_today(update, context):
    if not _is_admin(update):
        await _deny(update); return MENU
    await update.callback_query.answer()
    log_action(update.effective_user, "открыл отчёт за сегодня", role="admin")
    return await _report(update, context, 1, "Отчёт за сегодня")


async def cb_report_week(update, context):
    if not _is_admin(update):
        await _deny(update); return MENU
    await update.callback_query.answer()
    log_action(update.effective_user, "открыл отчёт за неделю", role="admin")
    return await _report(update, context, 7, "Отчёт за неделю")


async def cb_report_month(update, context):
    if not _is_admin(update):
        await _deny(update); return MENU
    await update.callback_query.answer()
    log_action(update.effective_user, "открыл отчёт за месяц", role="admin")
    return await _report(update, context, 30, "Отчёт за месяц")


# ============ Клиенты ============

async def cb_clients_list(update, context, page=0):
    if not _is_admin(update):
        await _deny(update); return MENU
    if update.callback_query:
        await update.callback_query.answer()
    per_page = 20
    offset = page * per_page
    conn = get_conn()
    try:
        total = conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0]
        rows = conn.execute("""SELECT c.telegram_id, c.username, c.full_name,
                                      c.source, c.status, c.first_seen_at,
                (SELECT COUNT(*) FROM client_projects p
                 WHERE p.telegram_id = c.telegram_id) AS projects_n
            FROM clients c ORDER BY c.first_seen_at DESC LIMIT ? OFFSET ?""",
            (per_page, offset)).fetchall()
    finally:
        conn.close()
    lines = [f"👥 *Клиенты* ({offset + 1}–{offset + len(rows)} из {total})", ""]
    for r in rows:
        uname = f"@{r['username']}" if r["username"] else (r["full_name"] or "—")
        lines.append(f"`{r['telegram_id']}` · {md_escape(uname)}\n"
                     f"  `{r['source'] or 'direct'}` · {r['status']} · "
                     f"{(r['first_seen_at'] or '')[:10]} · проектов: {r['projects_n'] or 0}")
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Назад", callback_data=f"adm_clients_p_{page - 1}"))
    if offset + per_page < total:
        nav.append(InlineKeyboardButton("Вперёд ▶", callback_data=f"adm_clients_p_{page + 1}"))
    kb_rows = []
    if nav: kb_rows.append(nav)
    kb_rows.append([InlineKeyboardButton("📥 Excel", callback_data="adm_export")])
    kb_rows.append([InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")])
    text = "\n".join(lines)
    if len(text) > 4000: text = text[:3950] + "\n…"
    await send_menu(update, context, text, InlineKeyboardMarkup(kb_rows))
    return MENU


# ============ Заявки (new / calc) ============

async def cb_leads_list(update, context):
    if not _is_admin(update):
        await _deny(update); return MENU
    if update.callback_query:
        await update.callback_query.answer()
    log_action(update.effective_user, "открыл список заявок", role="admin")
    conn = get_conn()
    try:
        rows = conn.execute("""SELECT id, name, phone, address, preferred_time,
                                      source, status, kind, created_at
                               FROM leads
                               WHERE status IN ('new','accepted','contacted','callback','postponed','kp_sent','prepay')
                               ORDER BY id DESC LIMIT 40""").fetchall()
    finally:
        conn.close()

    if not rows:
        text = "📞 *Новых заявок нет*\n\nЗаказы в работе — в разделе «📦 Заказы»."
        kb_rows = [[InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")]]
    else:
        lines = [f"📞 *Заявки* (новые и согласованные, {len(rows)})", ""]
        kb_rows = []
        for r in rows:
            kind_icon = "💰" if (r["kind"] or "visit") == "calc" else "📞"
            label = (f"{kind_icon} #{r['id']} · {(r['name'] or '—')[:18]} · "
                     f"{(r['address'] or '—')[:24]}")
            kb_rows.append([InlineKeyboardButton(label, callback_data=f"adm_lead_{r['id']}")])
        kb_rows.append([InlineKeyboardButton("📥 Excel", callback_data="adm_export")])
        kb_rows.append([InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")])
        text = "\n".join(lines)
    await send_menu(update, context, text, InlineKeyboardMarkup(kb_rows))
    return MENU


async def show_lead_card(update, context, lead_id=None):
    if not _is_admin(update): return MENU
    q = update.callback_query
    if lead_id is None:
        try: lead_id = int((q.data or "").replace("adm_lead_", ""))
        except (ValueError, TypeError): return MENU
    if q: await q.answer()
    lead = get_lead(lead_id)
    if not lead:
        await q.message.reply_text("Заявка не найдена."); return MENU
    kind = lead.get("kind") or "visit"
    kind_label = "💰 Расчёт по 3D" if kind == "calc" else "📞 Замер"
    status = lead.get("status") or "new"
    from config import LEAD_STATUS_LABELS
    lines = [
        f"📞 *Заявка #{lead_id}*",
        f"Тип: {kind_label}",
        f"Статус: {LEAD_STATUS_LABELS.get(status, status)}",
        "",
        f"👤 {md_escape(lead.get('name') or '—')}",
        f"📞 `{md_escape(lead.get('phone') or '—')}`",
        f"🏠 {md_escape(lead.get('address') or '—')}",
        f"🕐 {md_escape(lead.get('preferred_time') or '—')}",
        f"📅 {format_date_ddmmyyyy(lead.get('created_at'))}",
    ]
    notes = (lead.get("notes") or "").strip()
    if notes:
        lines.append("")
        lines.append("*Заметки:*")
        lines.append(md_escape(notes[-800:]))

    photos = list_object_photos(lead_id=lead_id, limit=5)
    if photos:
        lines.append("")
        lines.append(f"📷 Фото объекта: *{len(photos)}*")

    rows = []
    if kind == "calc":
        rows.append([InlineKeyboardButton("👁 Открыть проект клиента",
                                           callback_data=f"lead_open_{lead_id}")])
        rows.append([InlineKeyboardButton("💼 Коммерческое предложение",
                                           callback_data=f"lead_kp_{lead_id}")])
    # Статусы воронки
    rows.append([
        InlineKeyboardButton("📞 Связались", callback_data=f"lead_st_{lead_id}_contacted"),
        InlineKeyboardButton("🔁 Перезвонить", callback_data=f"lead_st_{lead_id}_callback"),
    ])
    rows.append([
        InlineKeyboardButton("⏸ Отложено", callback_data=f"lead_st_{lead_id}_postponed"),
        InlineKeyboardButton("💳 Предоплата", callback_data=f"lead_prepay_{lead_id}"),
    ])
    rows.append([InlineKeyboardButton("📝 Заметка", callback_data=f"lead_note_{lead_id}")])
    rows.append([
        InlineKeyboardButton("💬 Накануне монтажа", callback_data=f"tpl_lead_before_install_{lead_id}"),
        InlineKeyboardButton("💬 После работ", callback_data=f"tpl_lead_after_done_{lead_id}"),
    ])
    if photos:
        rows.append([InlineKeyboardButton("📷 Показать фото", callback_data=f"lead_photos_{lead_id}")])
    # Чат с клиентом: t.me/username предпочтительнее, иначе tg://user?id=
    tg_id = lead.get("telegram_id")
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
    rows.append([InlineKeyboardButton("🔙 К заявкам", callback_data="adm_leads")])
    await send_menu(update, context, "\n".join(lines), InlineKeyboardMarkup(rows))
    return MENU


async def lead_open_project(update, context):
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("lead_open_", ""))
    except (ValueError, TypeError): return MENU
    lead = get_lead(lead_id)
    if not lead:
        await q.message.reply_text("Заявка не найдена."); return MENU
    pj = lead.get("project_json") or ""
    if not pj:
        await q.message.reply_text("Нет проекта."); return MENU
    from telegram import KeyboardButton, ReplyKeyboardMarkup, WebAppInfo
    url = build_restore_url(pj, open3d=True)
    kb = ReplyKeyboardMarkup(
        [[KeyboardButton("👁 Открыть проект клиента", web_app=WebAppInfo(url=url))],
         [KeyboardButton("🏠 Меню")]],
        resize_keyboard=True, is_persistent=True)
    msg = await q.message.reply_text(
        f"Проект клиента по заявке #{lead_id}.\nНажмите кнопку внизу, чтобы открыть.",
        reply_markup=kb)
    from helpers import remember_msg
    remember_msg(context, msg, is_rk=True)
    log_action(update.effective_user, f"открыл проект заявки #{lead_id}", role="admin")
    return MENU


# ============ QR-статистика ============

async def cb_qr_stats(update, context):
    if not _is_admin(update):
        await _deny(update); return MENU
    await update.callback_query.answer()
    log_action(update.effective_user, "открыл статистику QR", role="admin")
    conn = get_conn()
    try:
        src_clients = {}
        for r in conn.execute("SELECT source, source_type FROM clients"):
            s = r["source"] or "direct"
            src_clients.setdefault(s, {"count": 0, "type": r["source_type"] or "direct"})
            src_clients[s]["count"] += 1
        src_leads = {}
        for r in conn.execute("SELECT source FROM leads"):
            s = r["source"] or "direct"
            src_leads[s] = src_leads.get(s, 0) + 1
    finally:
        conn.close()
    lines = ["📎 *Эффективность источников*", ""]
    for s in sorted(src_clients.keys(), key=lambda x: -src_clients[x]["count"]):
        c = src_clients[s]["count"]; l = src_leads.get(s, 0)
        stype = src_clients[s]["type"]
        emoji = "📱" if stype == "qr" else ("🔗" if stype == "link" else "🌐")
        pct = f"{(l / c * 100):.1f}%" if c else "0%"
        lines.append(f"{emoji} `{s}`\n  Клиентов: *{c}* · Заявок: *{l}* · Конверсия: *{pct}*")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")]])
    text = "\n".join(lines)
    if len(text) > 4000: text = text[:3950] + "\n…"
    await send_menu(update, context, text, kb)
    return MENU


# ============ Excel ============

async def cb_export(update, context):
    if not _is_admin(update):
        await _deny(update); return MENU
    await update.callback_query.answer()
    log_action(update.effective_user, "запросил Excel", role="admin")
    await update.callback_query.message.reply_text("⏳ Формирую Excel…")
    try:
        try:
            backup_db(reason="before_export")
        except Exception as be:
            logger.warning("backup before export: %s", be)
        buf = export_all()
        fname = f"apex_export_{local_now().strftime('%Y%m%d_%H%M')}.xlsx"
        await update.callback_query.message.reply_document(
            document=InputFile(buf, filename=fname),
            caption="📥 Экспорт: клиенты, заявки, аналитика, прайс, маржа по месяцам, заказы")
    except Exception as e:
        logger.exception("export: %s", e)
        await update.callback_query.message.reply_text(f"❌ Ошибка экспорта: {e}")
    return MENU


# ============ Broadcast ============

async def cb_broadcast_start(update, context):
    if not _is_admin(update):
        await _deny(update); return MENU
    await update.callback_query.answer()
    log_action(update.effective_user, "начал рассылку", role="admin")
    context.user_data["awaiting_broadcast"] = True
    conn = get_conn()
    try: n = conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0]
    finally: conn.close()
    await update.callback_query.message.reply_text(
        f"📢 *Рассылка*\n\nПолучателей: *{n}*\n\nОтправьте текст сообщения следующим сообщением.",
        parse_mode=ParseMode.MARKDOWN)
    return MENU


async def _run_broadcast(update, context, text: str):
    """Отправляет рассылку с защитой от повторной обработки одного сообщения."""
    import asyncio
    from config import RATE_BROADCAST_PER_SEC
    from telegram.error import NetworkError
    from services.messaging_svc import (
        claim_template_send, confirm_template_send, release_template_send,
    )
    message = update.effective_message
    if len(text) > 4096:
        await message.reply_text("Сообщение длиннее лимита Telegram (4096 символов). Сократите текст.")
        return MENU
    broadcast_key = f"broadcast_{getattr(message, 'message_id', 0)}"[:64]
    conn = get_conn()
    try:
        rows = conn.execute("SELECT telegram_id FROM clients").fetchall()
    finally:
        conn.close()
    delay = 1.0 / max(1, int(RATE_BROADCAST_PER_SEC or 25))
    sent, failed, skipped = 0, 0, 0
    for row in rows:
        tg_id = int(row["telegram_id"])
        claim_id = claim_template_send(tg_id, broadcast_key)
        if claim_id is None:
            skipped += 1
            continue
        sent_to_telegram = False
        try:
            await context.bot.send_message(tg_id, text)
            sent_to_telegram = True
            confirm_template_send(claim_id)
            sent += 1
        except NetworkError:
            # Результат сетевого запроса неопределён: не рискуем дублем.
            try:
                confirm_template_send(claim_id)
            except Exception:
                logger.exception("broadcast uncertain claim confirmation %s", tg_id)
            failed += 1
        except Exception as e:
            if not sent_to_telegram:
                try:
                    release_template_send(claim_id)
                except Exception:
                    logger.exception("broadcast claim cleanup %s", tg_id)
            logger.warning("broadcast to %s failed: %s", tg_id, e)
            failed += 1
        await asyncio.sleep(delay)
    await message.reply_text(
        f"📢 Рассылка завершена. Отправлено: {sent}, не дошло: {failed}, "
        f"уже обработано: {skipped}."
    )
    return MENU


async def do_broadcast(update, context):
    if not _is_admin(update):
        await _deny(update)
        return MENU
    context.user_data.pop("awaiting_broadcast", None)
    text = (update.message.text or "").strip()
    if not text:
        await update.message.reply_text("Пустой текст, рассылка отменена.")
        return MENU
    log_action(update.effective_user, f"запустил рассылку: «{text[:40]}»", role="admin")
    return await _run_broadcast(update, context, text)


# ============ Команды-обёртки ============

async def cmd_clients(update, context):
    if not _is_admin(update): return MENU
    log_action(update.effective_user, "/clients", role="admin")
    return await cb_clients_list(update, context)


async def cmd_leads(update, context):
    if not _is_admin(update): return MENU
    log_action(update.effective_user, "/leads", role="admin")
    return await cb_leads_list(update, context)


async def cmd_today(update, context):
    if not _is_admin(update): return MENU
    log_action(update.effective_user, "/today", role="admin")
    return await _report(update, context, 1, "Отчёт за сегодня")


async def cmd_week(update, context):
    if not _is_admin(update): return MENU
    log_action(update.effective_user, "/week", role="admin")
    return await _report(update, context, 7, "Отчёт за неделю")


async def cmd_month(update, context):
    if not _is_admin(update): return MENU
    log_action(update.effective_user, "/month", role="admin")
    return await _report(update, context, 30, "Отчёт за месяц")


async def cmd_export(update, context):
    if not _is_admin(update): return MENU
    log_action(update.effective_user, "/export", role="admin")
    await update.message.reply_text("⏳ Формирую Excel…")
    try:
        try:
            backup_db(reason="before_export")
        except Exception as be:
            logger.warning("backup before export: %s", be)
        buf = export_all()
        fname = f"apex_export_{local_now().strftime('%Y%m%d_%H%M')}.xlsx"
        await update.message.reply_document(document=InputFile(buf, filename=fname),
                                            caption="📥 Экспорт: клиенты, заявки, аналитика, прайс, маржа по месяцам, заказы")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}")
    return MENU


async def cmd_broadcast(update, context):
    if not _is_admin(update): return MENU
    parts = (update.message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        context.user_data["awaiting_broadcast"] = True
        await update.message.reply_text("📢 Отправьте текст рассылки следующим сообщением.")
        return MENU
    text = parts[1].strip()
    log_action(update.effective_user, f"/broadcast: «{text[:40]}»", role="admin")
    return await _run_broadcast(update, context, text)


# ============ Статусы заявки: связались / отложено ============

async def lead_set_status(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    raw = (q.data or "").replace("lead_st_", "")
    try:
        lead_id_str, status = raw.rsplit("_", 1)
        lead_id = int(lead_id_str)
    except Exception:
        return MENU
    allowed_st = ("contacted", "callback", "postponed", "new", "accepted",
                  "kp_sent", "prepay", "scheduled", "done", "rejected")
    if status not in allowed_st:
        return MENU
    current = get_lead(lead_id)
    if not current:
        await q.message.reply_text("Заявка не найдена.")
        return MENU
    if current.get("status") in (LEAD_SCHEDULED, LEAD_DONE) and status not in (LEAD_SCHEDULED, LEAD_DONE):
        await q.message.reply_text(
            "Эта заявка уже стала заказом. Меняйте её состояние через раздел «Заказы»."
        )
        return await show_lead_card(update, context, lead_id=lead_id)
    from helpers import set_lead_status
    fields = {}
    if status == "contacted":
        fields["contacted_at"] = now_str()
    set_lead_status(lead_id, status, **fields)
    log_action(update.effective_user,
               f"статус заявки #{lead_id} → {LEAD_STATUS_LABELS.get(status, status)}",
               role="admin")
    await q.message.reply_text(
        f"✅ Статус: {LEAD_STATUS_LABELS.get(status, status)}")
    return await show_lead_card(update, context, lead_id=lead_id)


async def lead_note_start(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    try:
        lead_id = int((q.data or "").replace("lead_note_", ""))
    except (ValueError, TypeError):
        return MENU
    context.user_data["note_lead_id"] = lead_id
    context.user_data["state"] = WAIT_LEAD_NOTES
    await q.message.reply_text(
        f"📝 Введите заметку к заявке #{lead_id} (до 500 символов):")
    return WAIT_LEAD_NOTES


async def lead_note_save(update, context) -> int:
    if not _is_admin(update):
        return MENU
    lead_id = context.user_data.pop("note_lead_id", None)
    if not lead_id:
        return MENU
    text_n = (update.message.text or "").strip()[:500]
    if not text_n:
        await update.message.reply_text("Пустая заметка, отменено.")
        context.user_data["state"] = MENU
        return MENU
    append_lead_note(lead_id, text_n, author="admin")
    log_action(update.effective_user, f"заметка к заявке #{lead_id}", role="admin")
    await update.message.reply_text("✅ Заметка сохранена.")
    context.user_data["state"] = MENU
    return await show_lead_card(update, context, lead_id=lead_id)


async def lead_show_photos(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    try:
        lead_id = int((q.data or "").replace("lead_photos_", ""))
    except (ValueError, TypeError):
        return MENU
    photos = list_object_photos(lead_id=lead_id, limit=10)
    if not photos:
        await q.message.reply_text("Нет фото.")
        return MENU
    for ph in photos:
        try:
            cap = ph.get("caption") or f"Фото заявки #{lead_id}"
            await q.message.reply_photo(photo=ph["file_id"], caption=cap[:200])
        except Exception as e:
            logger.warning("send photo: %s", e)
    return MENU


# ============ Горячие клиенты ============

async def cb_hot_clients(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    if q:
        await q.answer()
    from helpers import find_hot_clients
    from config import HOT_CLIENT_MIN_PROJECTS
    rows = find_hot_clients(min_projects=HOT_CLIENT_MIN_PROJECTS, days_since_notify=0)
    if not rows:
        text = "🔥 *Горячие клиенты*\n\nСейчас нет клиентов с 2+ проектами без заявки."
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")]])
        await send_menu(update, context, text, kb)
        return MENU
    lines = [f"🔥 *Горячие клиенты* (проектов ≥ {HOT_CLIENT_MIN_PROJECTS}, без заявки)", ""]
    for r in rows[:25]:
        uname = f"@{r['username']}" if r.get("username") else (r.get("full_name") or "—")
        lines.append(
            f"`{r['telegram_id']}` · {md_escape(uname)}\n"
            f"  проектов: *{r.get('projects_n') or r.get('project_count') or 0}* · "
            f"источник: `{r.get('source') or 'direct'}` · "
            f"был: {(r.get('last_seen_at') or '')[:10]}"
        )
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")]])
    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3950] + "\n…"
    await send_menu(update, context, text, kb)
    return MENU


# ============ Бэкап БД ============

async def cb_backup_menu(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    if q:
        await q.answer()
    files = list_backups(limit=10)
    lines = ["💾 *Бэкапы базы данных*", ""]
    if files:
        for f in files:
            size_kb = f["size"] // 1024
            lines.append(f"• `{f['name']}`\n  {f['mtime']} · {size_kb} КБ")
    else:
        lines.append("_Пока нет бэкапов._")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📦 Создать бэкап сейчас", callback_data="adm_backup_now")],
        [InlineKeyboardButton("⬇️ Скачать последний", callback_data="adm_backup_dl")],
        [InlineKeyboardButton("⬆️ Загрузить БД (файл .db)", callback_data="adm_backup_up")],
        [InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")],
    ])
    await send_menu(update, context, "\n".join(lines), kb)
    return MENU


async def cb_backup_now(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    try:
        path = backup_db(reason="manual")
        log_action(update.effective_user, f"создал бэкап {path}", role="admin")
        await q.message.reply_text(f"✅ Бэкап создан:\n`{path}`", parse_mode=ParseMode.MARKDOWN)
    except Exception as e:
        await q.message.reply_text(f"❌ Ошибка: {e}")
    return await cb_backup_menu(update, context)


async def cb_backup_download(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    files = list_backups(limit=1)
    if not files:
        # создаём на лету
        try:
            path = backup_db(reason="download")
        except Exception as e:
            await q.message.reply_text(f"❌ {e}")
            return MENU
    else:
        path = files[0]["path"]
    try:
        from telegram import InputFile
        with open(path, "rb") as f:
            await q.message.reply_document(
                document=InputFile(f, filename=files[0]["name"] if files else "client_bot.db"),
                caption="💾 Бэкап базы данных")
        log_action(update.effective_user, "скачал бэкап БД", role="admin")
    except Exception as e:
        await q.message.reply_text(f"❌ Ошибка отправки: {e}")
    return MENU


async def cb_backup_upload_start(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    context.user_data["awaiting_db_upload"] = True
    await q.message.reply_text(
        "⬆️ Пришлите файл `.db` следующим сообщением.\n"
        "Текущая база будет сохранена в бэкап перед восстановлением.")
    return MENU


async def receive_db_upload(update, context) -> int:
    if not _is_admin(update):
        return MENU
    # Не восстанавливаем БД только потому, что администратор прислал
    # документ с расширением .db. Загрузка должна быть явно инициирована
    # кнопкой в меню резервного копирования.
    if not context.user_data.pop("awaiting_db_upload", False):
        if update.message:
            await update.message.reply_text(
                "Для восстановления сначала нажмите «Загрузить БД» "
                "в разделе резервного копирования."
            )
        return MENU
    doc = update.message.document if update.message else None
    if not doc:
        await update.message.reply_text("Нужен документ .db")
        return MENU
    name = (doc.file_name or "").lower()
    if not name.endswith(".db"):
        await update.message.reply_text("Файл должен иметь расширение .db")
        return MENU
    max_size = 20 * 1024 * 1024
    if doc.file_size and doc.file_size > max_size:
        await update.message.reply_text(
            "Файл базы слишком большой для загрузки через Telegram. "
            "Максимальный размер: 20 МБ."
        )
        return MENU
    import os
    import tempfile
    tmp = None
    try:
        from config import BACKUP_DIR
        os.makedirs(BACKUP_DIR, exist_ok=True)
        # Не используем Telegram file_id в имени файла: это внешний
        # идентификатор, а имя временного файла генерирует сама ОС.
        fd, tmp = tempfile.mkstemp(prefix="_upload_", suffix=".db", dir=BACKUP_DIR)
        os.close(fd)
        tg_file = await context.bot.get_file(doc.file_id)
        await tg_file.download_to_drive(tmp)
        # Telegram metadata is not a security boundary: verify actual bytes too.
        actual_size = os.path.getsize(tmp)
        if actual_size <= 0 or actual_size > max_size:
            raise ValueError("Размер загруженной базы должен быть от 1 байта до 20 МБ")
        restore_db_from_path(tmp)
        log_action(update.effective_user, f"восстановил БД из {name}", role="admin")
        await update.message.reply_text(
            "✅ База восстановлена. Рекомендуется перезапустить бота.")
    except Exception:
        logger.exception("Не удалось восстановить загруженную БД")
        await update.message.reply_text(
            "❌ Не удалось восстановить базу. Проверьте файл и целостность SQLite; "
            "подробности записаны в журнал.")
    finally:
        if tmp and os.path.isfile(tmp):
            try:
                os.remove(tmp)
            except OSError as cleanup_error:
                logger.warning("Не удалось удалить загруженный файл БД %s: %s", tmp, cleanup_error)
    return MENU
