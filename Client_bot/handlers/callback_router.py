import logging

from telegram import Update
from telegram.ext import ContextTypes

from config import MENU, ADMIN_CHAT_ID
from helpers import log_action
from handlers.client_flow import (
    show_main_menu, open_constructor, examples, how, snooze, show_faq,
    show_my_projects, show_one_project, open_project_in_3d, edit_project,
    ask_rename, ask_delete, do_delete, call_master,
)
from handlers.lead_flow import (
    lead_start_visit, lead_start_calc,
    lead_name_ok, lead_name_edit, lead_time_choose,
    client_accept_price, client_reject_price, install_date_chosen,
)
from handlers import price as price_mod
from handlers import kp as kp_mod
from handlers import orders as orders_mod
from handlers import admin_cmd as adm

logger = logging.getLogger(__name__)


async def handle_callback(update, context):
    q = update.callback_query
    data = q.data or ""
    user = update.effective_user
    uid = user.id if user else None
    is_admin = (uid == ADMIN_CHAT_ID)

    if user and data not in ("adm_panel", "main_menu"):
        log_action(user, f"нажал «{data}»")

    # ==================== АДМИН ====================
    if is_admin:
        if data == "adm_as_client":
            await q.answer()
            from helpers import register_client
            context.user_data["admin_as_client"] = True
            register_client(user, source="admin_test", source_type="direct")
            await show_main_menu(update, context, is_new=False)
            return MENU

        # Прайс
        if data == "price_home":
            return await price_mod.price_home(update, context)
        if data.startswith("price_section_"):
            return await price_mod.price_section(update, context)
        if data.startswith("price_cat_"):
            return await price_mod.price_cat(update, context)
        if data.startswith("price_new_"):
            return await price_mod.price_new_start(update, context)
        if data.startswith("price_item_"):
            return await price_mod.price_item_view(update, context)
        if data.startswith("price_edit_"):
            return await price_mod.price_edit_start(update, context)
        if data.startswith("price_del_"):
            return await price_mod.price_delete(update, context)

        # Заказы (в работе / выполненные)
        if data in ("orders_active", "orders_done"):
            return await orders_mod.orders_list(update, context)
        if data.startswith("order_view_"):
            return await orders_mod.order_card(update, context)
        if data.startswith("order_open_"):
            return await orders_mod.order_open_project(update, context)
        if data.startswith("order_kp_"):
            return await orders_mod.order_open_kp(update, context)
        if data.startswith("order_done_"):
            return await orders_mod.order_mark_done(update, context)
        if data.startswith("order_reopen_"):
            return await orders_mod.order_reopen(update, context)

        # Заявки / КП
        if data in ("adm_lead_list", "adm_leads"):
            return await adm.cb_leads_list(update, context)
        if data.startswith("adm_lead_"):
            return await adm.show_lead_card(update, context)
        if data.startswith("lead_open_"):
            return await adm.lead_open_project(update, context)
        if data.startswith("lead_kp_"):
            return await kp_mod.show_kp(update, context)
        if data.startswith("kp_discount_"):
            return await kp_mod.kp_discount_start(update, context)
        if data.startswith("kp_pdf_"):
            return await kp_mod.kp_pdf_preview(update, context)
        if data.startswith("kp_send_"):
            return await kp_mod.kp_send_to_client(update, context)

        # Прочее
        from handlers.admin_cmd import (
            cmd_admin, cb_report_today, cb_report_week, cb_report_month,
            cb_clients_list, cb_qr_stats, cb_export, cb_broadcast_start,
        )
        if data == "adm_panel":
            return await cmd_admin(update, context)
        if data == "adm_today":
            return await cb_report_today(update, context)
        if data == "adm_week":
            return await cb_report_week(update, context)
        if data == "adm_month":
            return await cb_report_month(update, context)
        if data == "adm_clients":
            return await cb_clients_list(update, context, page=0)
        if data.startswith("adm_clients_p_"):
            try: page = int(data.split("_")[-1])
            except ValueError: page = 0
            return await cb_clients_list(update, context, page=page)
        if data == "adm_qr":
            return await cb_qr_stats(update, context)
        if data == "adm_export":
            return await cb_export(update, context)
        if data == "adm_broadcast":
            return await cb_broadcast_start(update, context)

        # Статусы / заметки / фото заявки
        if data.startswith("lead_st_"):
            return await adm.lead_set_status(update, context)
        if data.startswith("lead_note_"):
            return await adm.lead_note_start(update, context)
        if data.startswith("lead_photos_"):
            return await adm.lead_show_photos(update, context)

        # Горячие клиенты
        if data == "adm_hot":
            return await adm.cb_hot_clients(update, context)

        # Бэкап
        if data == "adm_backup":
            return await adm.cb_backup_menu(update, context)
        if data == "adm_backup_now":
            return await adm.cb_backup_now(update, context)
        if data == "adm_backup_dl":
            return await adm.cb_backup_download(update, context)
        if data == "adm_backup_up":
            return await adm.cb_backup_upload_start(update, context)

        # Календарь
        from handlers import calendar_admin as cal
        if data == "cal_home":
            return await cal.calendar_home(update, context)
        if data == "cal_overview":
            return await cal.calendar_overview(update, context)
        if data == "cal_busy_pick":
            return await cal.calendar_busy_pick(update, context)
        if data == "cal_free_pick":
            return await cal.calendar_free_pick(update, context)
        if data.startswith("cal_busy_set_"):
            return await cal.calendar_busy_set(update, context)
        if data.startswith("cal_free_set_"):
            return await cal.calendar_free_set(update, context)
        if data == "cal_route":
            return await cal.calendar_route_today(update, context)

        # Дашборд / воронка / шаблоны / предоплата
        from handlers import admin_extra as aex
        if data == "adm_dashboard":
            return await aex.dashboard(update, context)
        if data == "adm_funnel":
            return await aex.funnel_board(update, context)
        if data.startswith("adm_funnel_list_"):
            return await aex.funnel_list(update, context)
        if data == "adm_ltv":
            return await aex.ltv_sources(update, context)
        if data == "adm_templates":
            return await aex.templates_menu(update, context)
        if data.startswith("tpl_pick_"):
            return await aex.template_pick(update, context)
        if data.startswith("tpl_lead_"):
            return await aex.send_template_to_lead(update, context)
        if data.startswith("lead_prepay_"):
            return await aex.prepay_start(update, context)

    # ==================== КЛИЕНТ ====================
    if data == "client_call_master":
        return await call_master(update, context)
    if data == "main_menu":
        return await show_main_menu(update, context)
    if data == "client_start":
        return await open_constructor(update, context)
    if data == "client_projects":
        return await show_my_projects(update, context)
    if data.startswith("client_project_"):
        return await show_one_project(update, context)
    if data.startswith("client_p3d_"):
        return await open_project_in_3d(update, context)
    if data.startswith("client_edit_"):
        return await edit_project(update, context)
    if data.startswith("client_ren_"):
        return await ask_rename(update, context)
    if data.startswith("client_delok_"):
        return await do_delete(update, context)
    if data.startswith("client_del_"):
        return await ask_delete(update, context)
    if data == "client_examples":
        return await examples(update, context)
    if data == "client_how":
        return await how(update, context)
    if data == "client_faq":
        return await show_faq(update, context)
    if data == "client_snooze":
        return await snooze(update, context)
    if data == "client_photo":
        from handlers.lead_flow import client_photo_start
        return await client_photo_start(update, context)
    if data == "client_photo_done":
        from handlers.lead_flow import client_photo_done
        return await client_photo_done(update, context)

    if data.startswith("client_accept_"):
        return await client_accept_price(update, context)
    if data.startswith("client_reject_"):
        return await client_reject_price(update, context)
    if data.startswith("install_date_"):
        return await install_date_chosen(update, context)
    if data.startswith("install_slot_"):
        from handlers.lead_flow import install_slot_chosen
        return await install_slot_chosen(update, context)

    if data == "lead_start_visit":
        return await lead_start_visit(update, context)
    if data == "lead_start_calc" or data.startswith("lead_start_calc_"):
        return await lead_start_calc(update, context)
    if data.startswith("calc_send_") or data.startswith("calc_pick_"):
        from handlers.lead_flow import calc_pick_project
        return await calc_pick_project(update, context)
    if data == "lead_name_ok":
        return await lead_name_ok(update, context)
    if data == "lead_name_edit":
        return await lead_name_edit(update, context)
    if data.startswith("lead_time_"):
        return await lead_time_choose(update, context)

    await q.answer()
    logger.debug("unknown callback: %s", data)
    return MENU