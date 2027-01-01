import os
import warnings
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

warnings.filterwarnings("ignore", message=".*per_message.*")

from telegram import Update
from telegram.ext import (
    Application, CommandHandler, ConversationHandler,
    MessageHandler, CallbackQueryHandler, filters,
)

from config import (
    BOT_TOKEN, MENU, WAIT_LEAD_NAME, WAIT_LEAD_PHONE,
    WAIT_LEAD_ADDRESS, WAIT_LEAD_TIME, WAIT_RENAME,
    WAIT_PRICE_NAME, WAIT_PRICE_VALUE, WAIT_PRICE_EDIT,
    WAIT_KP_DISCOUNT, WAIT_INSTALL_DATE, WAIT_LEAD_NOTES,
    WAIT_OBJECT_PHOTO, WAIT_TEMPLATE_SEND,
    WAIT_PREPAY_AMOUNT,
    TIMEZONE, DAILY_REPORT_HOUR, MORNING_REPORT,
    HOT_CLIENT_NOTIFY_HOUR, LEAD_REMINDER_HOUR,
)
from logging_setup import setup_logging
from db import init_db

from handlers.start_cmd import start, client_mode, menu_button
from handlers.client_flow import web_app_data
from handlers.callback_router import handle_callback
from handlers.text_router import receive_text
from handlers.admin_cmd import (
    cmd_admin, cmd_clients, cmd_leads, cmd_today, cmd_week, cmd_month,
    cmd_export, cmd_broadcast,
)
from handlers.scheduler import (
    daily_report, followup_clients, trial_expiring_reminder, morning_report,
    daily_backup, hot_clients_notify, stale_leads_reminder, before_install_reminders,
)

logger = setup_logging()

_NETWORK_MARKERS = (
    "getaddrinfo failed", "connecterror", "connect timeout", "connecttimeout",
    "readerror", "readtimeout", "remoteprotocolerror", "pooltimeout",
    "writeerror", "timed out", "timeout", "server disconnected",
    "network is unreachable", "temporary failure in name resolution",
    "connection reset", "connection refused", "bad gateway", "service unavailable",
)


def _is_network_error(err) -> bool:
    if err is None: return False
    try:
        from telegram.error import NetworkError, TimedOut, RetryAfter
        if isinstance(err, (NetworkError, TimedOut, RetryAfter)): return True
    except Exception: pass
    en = type(err).__name__.lower()
    if en in ("connecterror", "readerror", "connecttimeout", "readtimeout",
              "remoteprotocolerror", "pooltimeout", "writeerror"):
        return True
    text = str(err).lower()
    return any(m in text for m in _NETWORK_MARKERS)


async def error_handler(update, context):
    err = context.error
    if _is_network_error(err):
        logger.debug("Сетевой сбой: %s", err); return
    logger.error("Ошибка: %s", err, exc_info=True)
    try:
        if update and isinstance(update, Update) and update.effective_chat:
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text="⚠️ Временный сбой. Попробуйте ещё раз или /start.")
    except Exception: pass


async def post_init(app):
    jq = app.job_queue
    if jq is None:
        logger.warning("JobQueue недоступен"); return
    tz = ZoneInfo(TIMEZONE)
    jq.run_daily(daily_report, time=dtime(hour=DAILY_REPORT_HOUR, minute=0, tzinfo=tz))
    jq.run_daily(followup_clients, time=dtime(hour=11, minute=0, tzinfo=tz))
    jq.run_daily(trial_expiring_reminder, time=dtime(hour=18, minute=0, tzinfo=tz))
    jq.run_daily(daily_backup, time=dtime(hour=3, minute=15, tzinfo=tz))
    jq.run_daily(hot_clients_notify, time=dtime(hour=HOT_CLIENT_NOTIFY_HOUR, minute=0, tzinfo=tz))
    jq.run_daily(stale_leads_reminder, time=dtime(hour=LEAD_REMINDER_HOUR, minute=0, tzinfo=tz))
    jq.run_daily(before_install_reminders, time=dtime(hour=18, minute=30, tzinfo=tz))
    # Повторные попытки после планового времени: временный сбой Telegram не
    # должен терять напоминание до следующего дня. Сами задачи защищены claims.
    retry_jobs = (
        (followup_clients, "followup"),
        (trial_expiring_reminder, "trial_expiring"),
        (hot_clients_notify, "hot_clients"),
        (stale_leads_reminder, "stale_leads"),
        (before_install_reminders, "before_install"),
    )
    for callback, job_name in retry_jobs:
        jq.run_repeating(callback, interval=1800, first=1800, name=f"retry_{job_name}")
    if MORNING_REPORT:
        jq.run_daily(morning_report, time=dtime(hour=9, minute=0, tzinfo=tz))
    logger.info(
        "Jobs: report %s:00, followup 11:00, trial 18:00, backup 03:15, "
        "hot %s:00, stale %s:00, before_install 18:30, morning=%s",
        DAILY_REPORT_HOUR, HOT_CLIENT_NOTIFY_HOUR, LEAD_REMINDER_HOUR, MORNING_REPORT)


def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()

    menu_filter = filters.Regex(r"^🏠\s*Меню$")

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CommandHandler("admin", cmd_admin),
            CommandHandler("client", client_mode),
            CommandHandler("clients", cmd_clients),
            CommandHandler("leads", cmd_leads),
            CommandHandler("today", cmd_today),
            CommandHandler("week", cmd_week),
            CommandHandler("month", cmd_month),
            CommandHandler("export", cmd_export),
            CommandHandler("broadcast", cmd_broadcast),
            MessageHandler(menu_filter, menu_button),
            MessageHandler(filters.StatusUpdate.WEB_APP_DATA, web_app_data),
            CallbackQueryHandler(handle_callback),
        ],
        states={
            MENU: [
                MessageHandler(menu_filter, menu_button),
                    CallbackQueryHandler(handle_callback),
                MessageHandler(filters.StatusUpdate.WEB_APP_DATA, web_app_data),
                MessageHandler(filters.Document.ALL, receive_text),
                MessageHandler(filters.PHOTO, receive_text),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text),
            ],
            WAIT_LEAD_NAME: [MessageHandler(menu_filter, menu_button),
                             MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_LEAD_PHONE: [MessageHandler(menu_filter, menu_button),
                              MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_LEAD_ADDRESS: [MessageHandler(menu_filter, menu_button),
                                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_LEAD_TIME: [MessageHandler(menu_filter, menu_button),
                             CallbackQueryHandler(handle_callback),
                             MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_RENAME: [MessageHandler(menu_filter, menu_button),
                          MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_PRICE_NAME: [MessageHandler(menu_filter, menu_button),
                              MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_PRICE_VALUE: [MessageHandler(menu_filter, menu_button),
                               MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_PRICE_EDIT: [MessageHandler(menu_filter, menu_button),
                              MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_KP_DISCOUNT: [MessageHandler(menu_filter, menu_button),
                               MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_INSTALL_DATE: [MessageHandler(menu_filter, menu_button),
                                CallbackQueryHandler(handle_callback),
                                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_LEAD_NOTES: [MessageHandler(menu_filter, menu_button),
                              MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_OBJECT_PHOTO: [
                MessageHandler(menu_filter, menu_button),
                CallbackQueryHandler(handle_callback),
                MessageHandler(filters.PHOTO, receive_text),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text),
            ],
            WAIT_TEMPLATE_SEND: [MessageHandler(menu_filter, menu_button),
                                 MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
            WAIT_PREPAY_AMOUNT: [MessageHandler(menu_filter, menu_button),
                                 MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)],
        },
        fallbacks=[
            CommandHandler("start", start),
            CommandHandler("admin", cmd_admin),
            CommandHandler("client", client_mode),
            MessageHandler(menu_filter, menu_button),
            CallbackQueryHandler(handle_callback),
        ],
        per_message=False, per_chat=True, per_user=True, allow_reentry=True,
    )

    app.add_handler(conv)
    app.add_error_handler(error_handler)

    try:
        mtime = os.path.getmtime(os.path.abspath(__file__))
        changed = datetime.fromtimestamp(mtime).strftime("%d.%m.%Y %H:%M:%S")
    except Exception:
        changed = "—"

    from config import WEBAPP_URL
    if not WEBAPP_URL:
        logger.error("WEBAPP_URL не задан — конструктор 3D недоступен клиентам!")
    else:
        logger.info("WEBAPP_URL: %s", WEBAPP_URL[:80])

    print()
    print("=" * 60)
    print("🟢🟢🟢 APEX бот запущен🟢🟢🟢")
    print(f"   main.py изменён: {changed}")
    if not WEBAPP_URL:
        print("   ⚠️  WEBAPP_URL не задан — 3D-конструктор недоступен!")
    print("=" * 60)
    print()

    # Не выбрасываем очередь Telegram при перезапуске: в ней могут быть заявки клиентов.
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=False)


if __name__ == "__main__":
    main()