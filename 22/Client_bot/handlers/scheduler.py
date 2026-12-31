import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import NetworkError

from config import TIMEZONE, FOLLOWUP_MAX, HOT_CLIENT_MIN_PROJECTS, ADMIN_CHAT_ID, HOT_CLIENT_NOTIFY_HOUR, LEAD_REMINDER_HOUR, local_now, local_today
from db import get_conn, backup_db
from helpers import (
    update_client, log_event, notify_admin, md_escape, now_str,
    find_hot_clients, mark_hot_notified,
)

logger = logging.getLogger(__name__)


def _after_local_time(hour: int, minute: int = 0) -> bool:
    now = local_now()
    return (now.hour, now.minute) >= (int(hour), int(minute))

async def daily_report(context):
    bot = context.bot
    tz = ZoneInfo(TIMEZONE)
    now = datetime.now(tz)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    from_s = start.strftime("%Y-%m-%d %H:%M:%S")
    to_s = end.strftime("%Y-%m-%d %H:%M:%S")
    today_str = start.strftime("%Y-%m-%d")

    conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT DISTINCT e.telegram_id,
                   c.username, c.full_name, c.source, c.source_type,
                   c.first_seen_at
            FROM events e
            LEFT JOIN clients c ON c.telegram_id = e.telegram_id
            WHERE e.event_type IN ('start','start_qr','start_link','return')
              AND e.created_at >= ? AND e.created_at < ?
        """, (from_s, to_s)).fetchall()

        new_clients = [r for r in rows if (r["first_seen_at"] or "")[:10] == today_str]

        trials_started = conn.execute(
            "SELECT COUNT(*) FROM events WHERE event_type='trial_started' "
            "AND created_at>=? AND created_at<?", (from_s, to_s)
        ).fetchone()[0]

        projects_saved = conn.execute(
            "SELECT COUNT(*) FROM events WHERE event_type='project_saved' "
            "AND created_at>=? AND created_at<?", (from_s, to_s)
        ).fetchone()[0]

        leads_created = conn.execute(
            "SELECT COUNT(*) FROM events WHERE event_type='lead_created' "
            "AND created_at>=? AND created_at<?", (from_s, to_s)
        ).fetchone()[0]

        by_source = conn.execute("""
            SELECT COALESCE(c.source, 'direct') AS src,
                   COALESCE(c.source_type, 'direct') AS stype,
                   COUNT(DISTINCT e.telegram_id) AS cnt
            FROM events e
            LEFT JOIN clients c ON c.telegram_id = e.telegram_id
            WHERE e.event_type IN ('start','start_qr','start_link','return')
              AND e.created_at >= ? AND e.created_at < ?
            GROUP BY src
            ORDER BY cnt DESC
        """, (from_s, to_s)).fetchall()

        conv_ids = {r["telegram_id"] for r in conn.execute(
            "SELECT DISTINCT telegram_id FROM leads "
            "WHERE created_at>=? AND created_at<?", (from_s, to_s)
        ).fetchall()}
    finally:
        conn.close()

    total = len(rows)
    lines = [
        f"📊 *Отчёт за {start.strftime('%d.%m.%Y')}*",
        "",
        f"👥 Зашли в бот: *{total}*",
        f"🆕 Из них новые: *{len(new_clients)}*",
        f"🎨 Запустили конструктор: *{trials_started}*",
        f"💾 Сохранили проект: *{projects_saved}*",
        f"📞 Оставили заявку: *{leads_created}*",
        "",
    ]

    if total == 0:
        lines.append("_Сегодня в бот никто не заходил._")
        await notify_admin(bot, "\n".join(lines))
        return

    if by_source:
        lines.append("📍 *Откуда пришли:*")
        for r in by_source:
            emoji = "📱" if r["stype"] == "qr" else ("🔗" if r["stype"] == "link" else "🌐")
            lines.append(f"{emoji} `{r['src']}` — *{r['cnt']}*")
        lines.append("")

    lines.append("👤 *Список (ID · username · источник):*")
    for r in rows[:50]:
        if r["username"]:
            uname = f"`@{r['username']}`"
        elif r["full_name"]:
            uname = md_escape(r["full_name"])
        else:
            uname = "—"
        src = r["source"] or "direct"
        flag = " ✅" if r["telegram_id"] in conv_ids else ""
        lines.append(f"`{r['telegram_id']}` · {uname} · `{src}`{flag}")
    if len(rows) > 50:
        lines.append(f"_…и ещё {len(rows) - 50}_")
    lines.append("")
    lines.append("✅ — оставил заявку")

    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3950] + "\n…"

    await notify_admin(bot, text)


def _followup_text(count: int) -> str:
    texts = [
        "👋 Как вам ваш потолок в 3D?\n\nМастер приедет и посмотрит на месте. Бесплатно.",
        "🏛 Ваш проект сохранён.\n\nПосмотрите ещё раз или вызовите мастера.",
        "📞 Есть свободные окна на замер на этой неделе.\n\nПозвать мастера?",
        "🎁 Дарим 10% на первый потолок тем, кто оставит заявку в этом месяце.",
        "👋 Мы всё ещё здесь, когда будете готовы.",
    ]
    return texts[min(count, len(texts) - 1)]


async def followup_clients(context):
    if not _after_local_time(11):
        return
    now = local_now()
    now_s = now.strftime("%Y-%m-%d %H:%M:%S")
    one_day_ago = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    forty_five_days_ago = (now - timedelta(days=45)).strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT telegram_id, followup_count
            FROM clients
            WHERE status IN ('trial', 'readonly', 'expired')
              AND lead_at IS NULL
              AND order_id IS NULL
              AND followup_count < ?
              AND (snooze_until IS NULL OR datetime(snooze_until) < datetime(?))
              AND (followup_last_at IS NULL OR datetime(followup_last_at) <= datetime(?))
              AND datetime(last_seen_at) >= datetime(?)
        """, (FOLLOWUP_MAX, now_s, one_day_ago, forty_five_days_ago)).fetchall()
    finally:
        conn.close()

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📞 Вызвать мастера", callback_data="lead_start_visit")],
        [InlineKeyboardButton("👁 Мой проект", callback_data="client_projects")],
        [InlineKeyboardButton("🔕 Не напоминать", callback_data="client_snooze")],
    ])

    from services.messaging_svc import claim_template_send, confirm_template_send, release_template_send, hold_template_send

    for r in rows:
        uid = int(r["telegram_id"])
        count = int(r["followup_count"] or 0)
        claim_id = None
        sent_to_telegram = False
        try:
            # One claim per follow-up step. BEGIN IMMEDIATE in the claim helper
            # prevents overlapping scheduler runs from sending the same step twice.
            claim_id = claim_template_send(uid, f"followup_{count}")
            if claim_id is None:
                continue
            await context.bot.send_message(uid, _followup_text(count), reply_markup=kb)
            sent_to_telegram = True
            confirm_template_send(claim_id)
            log_event(uid, "followup_sent", {"count": count})
            update_client(uid, followup_count=count + 1, followup_last_at=now_s)
        except Exception as e:
            if claim_id is not None and not sent_to_telegram:
                try:
                    if isinstance(e, NetworkError):
                        hold_template_send(claim_id)
                    else:
                        release_template_send(claim_id)
                except Exception:
                    logger.exception("followup claim cleanup %s", uid)
            logger.warning("followup %s: %s", uid, e)


async def trial_expiring_reminder(context):
    if not _after_local_time(18):
        return
    tomorrow = (local_now() + timedelta(days=1)).strftime("%Y-%m-%d")
    conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT telegram_id FROM clients
            WHERE status IN ('trial','readonly')
              AND substr(trial_ends_at, 1, 10) = ?
              AND lead_at IS NULL
        """, (tomorrow,)).fetchall()
    finally:
        conn.close()

    from services.messaging_svc import claim_template_send, confirm_template_send, release_template_send, hold_template_send
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📞 Вызвать мастера", callback_data="lead_start_visit")],
        [InlineKeyboardButton("🎨 Открыть конструктор", callback_data="client_start")],
    ])
    reminder_key = f"trial_expiring_{tomorrow}"
    for r in rows:
        uid = int(r["telegram_id"])
        claim_id = None
        sent_to_telegram = False
        try:
            claim_id = claim_template_send(uid, reminder_key)
            if claim_id is None:
                continue
            await context.bot.send_message(
                uid,
                "⏳ Завтра заканчивается бесплатный доступ к конструктору.\n\n"
                "Успейте посмотреть свой проект в 3D ещё раз "
                "или сразу вызовите мастера на замер.",
                reply_markup=kb,
            )
            sent_to_telegram = True
            confirm_template_send(claim_id)
        except Exception as e:
            if claim_id is not None and not sent_to_telegram:
                try:
                    if isinstance(e, NetworkError):
                        hold_template_send(claim_id)
                    else:
                        release_template_send(claim_id)
                except Exception:
                    logger.exception("trial reminder claim cleanup %s", uid)
            logger.warning("trial expiring %s: %s", uid, e)


async def morning_report(context):
    conn = get_conn()
    try:
        new_leads = conn.execute("""
            SELECT id, name, phone FROM leads
            WHERE status='new'
            ORDER BY id DESC LIMIT 20
        """).fetchall()
    finally:
        conn.close()

    if not new_leads:
        return

    lines = ["☀️ *Доброе утро!*", "", "Необработанные заявки:"]
    for r in new_leads:
        lines.append(f"#{r['id']} · {md_escape(r['name'] or '')} · `{md_escape(r['phone'] or '')}`")
    await notify_admin(context.bot, "\n".join(lines))


async def daily_backup(context):
    try:
        path = backup_db(reason="daily")
        logger.info("daily backup ok: %s", path)
    except Exception as e:
        logger.exception("daily backup failed: %s", e)
        try:
            await notify_admin(context.bot, f"⚠️ Ошибка ежедневного бэкапа БД: {e}")
        except Exception:
            pass


async def hot_clients_notify(context):
    """Админу: ежедневный список клиентов с несколькими проектами без заявки."""
    if not _after_local_time(HOT_CLIENT_NOTIFY_HOUR):
        return
    from services.messaging_svc import claim_template_send, confirm_template_send, release_template_send, hold_template_send
    day_key = local_today().strftime("%Y%m%d")
    claim_id = claim_template_send(ADMIN_CHAT_ID, f"hot_clients_{day_key}")
    if claim_id is None:
        return
    try:
        rows = find_hot_clients(min_projects=HOT_CLIENT_MIN_PROJECTS, days_since_notify=3)
        if not rows:
            confirm_template_send(claim_id)
            return
        lines = [
            f"🔥 *Горячие клиенты* (проектов ≥ {HOT_CLIENT_MIN_PROJECTS}, без заявки)",
            f"Найдено: *{len(rows)}*",
            "",
        ]
        for r in rows[:15]:
            uname = f"@{r['username']}" if r.get("username") else (r.get("full_name") or "—")
            lines.append(
                f"`{r['telegram_id']}` · {md_escape(uname)}\n"
                f"  проектов: *{r.get('projects_n') or 0}* · `{r.get('source') or 'direct'}`"
            )
        lines.extend(["", "_Клиенты активно строят 3D, но ещё не оставили заявку._"])
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔥 Список", callback_data="adm_hot")],
            [InlineKeyboardButton("🛡 Админ", callback_data="adm_panel")],
        ])
        delivered = await notify_admin(context.bot, "\n".join(lines), reply_markup=kb)
        if not delivered:
            release_template_send(claim_id)
            return
        confirm_template_send(claim_id)
        # Отмечаем только тех, кто действительно попал в отправленный список.
        for r in rows[:15]:
            try:
                mark_hot_notified(r["telegram_id"])
            except Exception:
                logger.exception("mark hot client notified %s", r.get("telegram_id"))
    except Exception:
        try:
            release_template_send(claim_id)
        except Exception:
            logger.exception("hot clients claim cleanup")
        logger.exception("hot_clients_notify failed")


async def stale_leads_reminder(context):
    """Админу: заявки без движения N часов; напоминания резервируются по каждой заявке."""
    from config import LEAD_STALE_HOURS, LEAD_STATUS_LABELS, ADMIN_CHAT_ID
    if not _after_local_time(LEAD_REMINDER_HOUR):
        return
    from services.analytics_svc import stale_leads
    from helpers import update_lead, md_escape, now_str
    from services.messaging_svc import claim_template_send, confirm_template_send, release_template_send, hold_template_send
    rows = stale_leads(hours=LEAD_STALE_HOURS)
    if not rows:
        return
    claimed = []
    for row in rows:
        if len(claimed) >= 15:
            break
        claim_id = claim_template_send(ADMIN_CHAT_ID, "stale_lead_reminder", lead_id=row["id"])
        if claim_id is not None:
            claimed.append((row, claim_id))
    if not claimed:
        return
    lines = [
        f"⏰ *Заявки без движения ≥ {LEAD_STALE_HOURS} ч*",
        f"Найдено: *{len(claimed)}*",
        "",
    ]
    kb_rows = []
    for row, _claim_id in claimed:
        lines.append(
            f"#{row['id']} · {LEAD_STATUS_LABELS.get(row.get('status'), row.get('status'))} · "
            f"{md_escape((row.get('name') or '—')[:20])} · `{md_escape(row.get('phone') or '')}`"
        )
        kb_rows.append([InlineKeyboardButton(
            f"#{row['id']} {(row.get('name') or '')[:16]}",
            callback_data=f"adm_lead_{row['id']}",
        )])
    kb_rows.append([InlineKeyboardButton("🛡 Админ", callback_data="adm_panel")])
    delivered = await notify_admin(
        context.bot, "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(kb_rows),
    )
    if not delivered:
        for _row, claim_id in claimed:
            try:
                release_template_send(claim_id)
            except Exception:
                logger.exception("stale lead claim cleanup %s", claim_id)
        return
    reminded_at = now_str()
    for row, claim_id in claimed:
        try:
            if update_lead(row["id"], last_reminded_at=reminded_at):
                confirm_template_send(claim_id)
            else:
                release_template_send(claim_id)
        except Exception:
            logger.exception("stale lead reminder confirmation %s", row["id"])


async def before_install_reminders(context):
    """Клиентам: завтра монтаж."""
    if not _after_local_time(18, 30):
        return
    from datetime import date, timedelta
    from config import LEAD_SCHEDULED, INSTALL_SLOT_LABELS
    from services.messaging_svc import get_template, claim_template_send, confirm_template_send, release_template_send, hold_template_send
    from db import get_conn
    tomorrow = (local_today() + timedelta(days=1)).strftime("%Y-%m-%d")
    conn = get_conn()
    try:
        rows = conn.execute(
            """SELECT id, telegram_id, name, install_date, install_slot, address
               FROM leads WHERE status=? AND install_date=?""",
            (LEAD_SCHEDULED, tomorrow),
        ).fetchall()
    finally:
        conn.close()
    text = get_template("before_install")
    for r in rows:
        tg_id = int(r["telegram_id"])
        reminder_key = f"before_install_{tomorrow}"
        claim_id = None
        sent_to_telegram = False
        try:
            claim_id = claim_template_send(tg_id, reminder_key, lead_id=r["id"])
            if claim_id is None:
                continue
            slot = INSTALL_SLOT_LABELS.get(r["install_slot"] or "", "")
            extra = f"\n📅 Завтра, {slot}\n🏠 {r['address'] or ''}"
            await context.bot.send_message(tg_id, text + extra)
            sent_to_telegram = True
            confirm_template_send(claim_id)
        except Exception as e:
            if claim_id is not None and not sent_to_telegram:
                try:
                    if isinstance(e, NetworkError):
                        hold_template_send(claim_id)
                    else:
                        release_template_send(claim_id)
                except Exception:
                    logger.exception("before_install claim cleanup %s", r["id"])
            logger.warning("before_install %s: %s", r["id"], e)
