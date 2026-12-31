import logging

from telegram import Update
from telegram.ext import ContextTypes

from config import (
    MENU, WAIT_LEAD_NAME, WAIT_LEAD_PHONE, WAIT_LEAD_ADDRESS,
    WAIT_RENAME, WAIT_PRICE_NAME, WAIT_PRICE_VALUE, WAIT_PRICE_EDIT,
    WAIT_KP_DISCOUNT, WAIT_LEAD_NOTES, WAIT_OBJECT_PHOTO,
    WAIT_TEMPLATE_SEND, WAIT_PREPAY_AMOUNT, ADMIN_CHAT_ID,
)
from helpers import log_action, MENU_BTN
from handlers.lead_flow import (
    receive_lead_name, receive_lead_phone, receive_lead_address,
    receive_object_photo,
)
from handlers.client_flow import receive_rename
from handlers import price as price_mod
from handlers import kp as kp_mod

logger = logging.getLogger(__name__)


async def receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    state = context.user_data.get("state", MENU)
    user = update.effective_user
    uid = user.id if user else None
    text = (update.message.text or "").strip() if update.message else ""

    if text == MENU_BTN:
        from handlers.start_cmd import menu_button
        return await menu_button(update, context)


    if (uid == ADMIN_CHAT_ID and context.user_data.get("awaiting_broadcast")):
        from handlers.admin_cmd import do_broadcast
        return await do_broadcast(update, context)

    if (uid == ADMIN_CHAT_ID and context.user_data.get("awaiting_db_upload")):
        from handlers.admin_cmd import receive_db_upload
        return await receive_db_upload(update, context)

    if user and state not in (WAIT_LEAD_NAME, WAIT_LEAD_PHONE, WAIT_LEAD_ADDRESS,
                              WAIT_RENAME, WAIT_PRICE_NAME, WAIT_PRICE_VALUE,
                              WAIT_PRICE_EDIT, WAIT_KP_DISCOUNT, WAIT_LEAD_NOTES,
                              WAIT_OBJECT_PHOTO, WAIT_TEMPLATE_SEND, WAIT_PREPAY_AMOUNT):
        preview = text[:40]
        log_action(user, f"текст: «{preview}»")

    if state == WAIT_RENAME:
        return await receive_rename(update, context)
    if state == WAIT_PRICE_NAME:
        return await price_mod.price_new_name(update, context)
    if state == WAIT_PRICE_VALUE:
        return await price_mod.price_new_value(update, context)
    if state == WAIT_PRICE_EDIT:
        return await price_mod.price_edit_value(update, context)
    if state == WAIT_KP_DISCOUNT:
        return await kp_mod.kp_discount_value(update, context)
    if state == WAIT_LEAD_NOTES:
        from handlers.admin_cmd import lead_note_save
        return await lead_note_save(update, context)
    if state == WAIT_OBJECT_PHOTO:
        if update.message and update.message.photo:
            return await receive_object_photo(update, context)
        await update.message.reply_text(
            "Пришлите фото или нажмите «Готово» / «🏠 Меню».")
        return WAIT_OBJECT_PHOTO
    if state == WAIT_TEMPLATE_SEND:
        from handlers.admin_extra import template_send_to_id
        return await template_send_to_id(update, context)
    if state == WAIT_PREPAY_AMOUNT:
        from handlers.admin_extra import prepay_save
        return await prepay_save(update, context)
    if state == WAIT_LEAD_NAME:
        return await receive_lead_name(update, context)
    if state == WAIT_LEAD_PHONE:
        return await receive_lead_phone(update, context)
    if state == WAIT_LEAD_ADDRESS:
        return await receive_lead_address(update, context)

    # Фото вне состояния — предложить сохранить как фото объекта
    if update.message and update.message.photo and uid != ADMIN_CHAT_ID:
        from handlers.lead_flow import receive_object_photo
        context.user_data["state"] = WAIT_OBJECT_PHOTO
        return await receive_object_photo(update, context)

    await update.message.reply_text("Используйте кнопки меню или /start.")
    return MENU