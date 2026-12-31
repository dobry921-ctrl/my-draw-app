import logging

from telegram import Update
from telegram.ext import ContextTypes

from config import MENU, ADMIN_CHAT_ID
from helpers import (
    parse_source, register_client, log_event, get_client, log_action,
)
from handlers.client_flow import show_main_menu

logger = logging.getLogger(__name__)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    uid = user.id
    source, source_type = parse_source(context.args or [])

    if uid == ADMIN_CHAT_ID:
        log_action(user, f"/start (source={source or 'direct'})", role="admin")
        from handlers.admin_cmd import cmd_admin
        return await cmd_admin(update, context)

    is_new = get_client(uid) is None
    register_client(user, source=source, source_type=source_type)

    if source_type == "qr": log_event(uid, "start_qr", {"source": source})
    elif source_type == "link": log_event(uid, "start_link", {"source": source})
    elif is_new: log_event(uid, "start")
    else: log_event(uid, "return")

    log_action(user, f"/start source={source or 'direct'} new={is_new}", role="client")
    return await show_main_menu(update, context, is_new=is_new)


async def menu_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    uid = user.id if user else None
    if uid == ADMIN_CHAT_ID:
        log_action(user, "кнопка «🏠 Меню» (reply)", role="admin")
        context.user_data["state"] = MENU
        from handlers.admin_cmd import cmd_admin
        return await cmd_admin(update, context)
    log_action(user, "кнопка «🏠 Меню» (reply)", role="client")
    context.user_data["state"] = MENU
    return await show_main_menu(update, context)


async def client_mode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    uid = user.id
    if uid == ADMIN_CHAT_ID:
        log_action(user, "вошёл в клиентский режим (/client)", role="admin")
        register_client(user, source="admin_test", source_type="direct")
        context.user_data["admin_as_client"] = True
        context.user_data["state"] = MENU
        await show_main_menu(update, context, is_new=False)
        try:
            await update.message.reply_text(
                "👤 Клиентский режим. Для возврата — /admin или 🏠 Меню.")
        except Exception: pass
        return MENU
    return await start(update, context)