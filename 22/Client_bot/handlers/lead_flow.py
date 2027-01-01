import json
import logging
import re
from datetime import datetime, timedelta

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import (
    MENU, WAIT_LEAD_NAME, WAIT_LEAD_PHONE, WAIT_LEAD_ADDRESS,
    WAIT_LEAD_TIME, WAIT_INSTALL_DATE, WAIT_OBJECT_PHOTO,
    MAX_OBJECT_PHOTOS, LEAD_SCHEDULED, LEAD_KP_SENT, INSTALL_SLOT_LABELS, local_today,
)
from helpers import (
    get_client, create_lead, create_lead_once, create_calc_lead_once, log_event, notify_admin, md_escape, now_str,
    count_client_projects, get_all_projects_json_for_lead, get_last_project_json,
    get_selected_project_json_for_lead, list_client_projects, get_client_project,
    log_action, get_lead, update_lead, set_lead_status, transition_lead_status, format_date_ddmmyyyy,
    get_available_install_dates, is_date_available_for_install,
    add_object_photo, count_object_photos, link_photos_to_lead,
)
from services.calendar_svc import get_available_slots, reserve_install_slot, normalize_slot
from drawing import generate_preview_from_payload

logger = logging.getLogger(__name__)


async def _notify_install_booking_admin(context, lead_id: int, lead: dict, date_str: str, slot: str) -> bool:
    """Однократно уведомляет администратора о подтверждённом монтаже."""
    from services.messaging_svc import claim_template_send, confirm_template_send, release_template_send
    claim_id = None
    try:
        normalized_slot = normalize_slot(slot)
        claim_id = claim_template_send(
            int(lead.get("telegram_id") or 0),
            f"install_booked_{date_str}_{normalized_slot}",
            lead_id=lead_id,
        )
        if claim_id is None:
            return True
        try:
            pretty = datetime.strptime(date_str, "%Y-%m-%d").strftime("%d.%m.%Y")
        except ValueError:
            pretty = date_str
        slot_label = INSTALL_SLOT_LABELS.get(normalized_slot, slot)
        sent = await notify_admin(
            context.bot,
            f"🎉 *Клиент согласовал КП, дату и время!*\n\n"
            f"📞 Заявка #{lead_id}\n"
            f"👤 {md_escape(lead.get('name') or '—')}\n"
            f"📞 `{md_escape(lead.get('phone') or '—')}`\n"
            f"🏠 {md_escape(lead.get('address') or '—')}\n"
            f"💰 Итого: *{lead.get('final_total') or '—'} BYN*\n"
            f"📅 *Монтаж:* {pretty}, {slot_label}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(f"📞 Открыть заявку #{lead_id}",
                                      callback_data=f"adm_lead_{lead_id}")]
            ]),
        )
        if sent:
            confirm_template_send(claim_id)
            return True
        release_template_send(claim_id)
        return False
    except Exception:
        if claim_id is not None:
            try:
                release_template_send(claim_id)
            except Exception:
                logger.exception("install booking notification claim cleanup %s", lead_id)
        logger.exception("install booking notification %s failed", lead_id)
        return False

async def lead_start_visit(update, context) -> int:
    return await _lead_start(update, context, kind="visit")


async def lead_start_calc(update, context) -> int:
    """Расчёт по 3D: только выбранный/последний чертёж, без анкеты из 4 шагов.

    callback_data:
      lead_start_calc        — показать выбор проекта (или сразу последний, если один)
      lead_start_calc_{pid}  — сразу отправить этот проект
      calc_send_{pid}        — то же (после сохранения / выбора)
    """
    query = update.callback_query
    if query:
        try:
            await query.answer()
        except Exception:
            pass
    uid = (query.from_user.id if query else update.effective_user.id)
    data = (query.data if query else "") or ""

    # Явно указан id проекта
    pid = None
    for prefix in ("lead_start_calc_", "calc_send_"):
        if data.startswith(prefix):
            rest = data[len(prefix):].strip()
            if rest.isdigit():
                pid = int(rest)
            break

    projects = list_client_projects(uid)
    if not projects:
        target = query.message if query else update.effective_message
        await target.reply_text(
            "Сначала сохраните проект в конструкторе "
            "(кнопка «📨 Отправить проект мастеру»).",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🎨 Открыть конструктор", callback_data="client_start")],
                [InlineKeyboardButton("🏠 Меню", callback_data="main_menu")],
            ]),
        )
        return MENU

    # Без id — если проект один, берём его; иначе даём выбрать
    if pid is None:
        if data in ("lead_start_calc",) or not data.startswith(("lead_start_calc_", "calc_send_")):
            if len(projects) == 1:
                pid = projects[0]["id"]
            else:
                # Выбор: превью последних проектов
                msg = query.message if query else update.effective_message
                await msg.reply_text(
                    f"💰 *Расчёт по 3D*\n\n"
                    f"У вас *{len(projects)}* сохранённых чертежей.\n"
                    f"Выберите, *какой* отправить мастеру на расчёт "
                    f"(в КП попадёт только он):",
                    parse_mode=ParseMode.MARKDOWN,
                )
                for pr in projects[:10]:
                    await _send_calc_project_preview(update, context, pr["id"], confirm_only=False)
                return MENU

    if pid is None:
        # fallback — самый свежий (только что сохранённый)
        pid = projects[0]["id"]

    return await _create_calc_lead_now(update, context, pid)


async def _send_calc_project_preview(update, context, pid: int, confirm_only: bool = False) -> int:
    """Отправляет PNG-превью проекта и кнопку выбора."""
    uid = update.effective_user.id
    msg = update.callback_query.message if update.callback_query else update.effective_message
    p = get_client_project(pid, tg_id=uid)
    if not p:
        return MENU
    name = p.get("name") or f"Проект {pid}"
    rooms = p.get("rooms_count") or 1
    when = format_date_ddmmyyyy(p.get("created_at"))
    caption = f"📐 *{md_escape(name)}*\n🏠 комнат: {rooms} · 📅 {when}"
    if confirm_only:
        caption += "\n\nОтправить *этот* чертёж на расчёт стоимости?"
    else:
        caption += "\n\nОтправить этот чертёж на расчёт:"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ На расчёт мастеру", callback_data=f"calc_send_{pid}")],
        [InlineKeyboardButton("🏠 Меню", callback_data="main_menu")],
    ])

    img = None
    try:
        payload = json.loads(p.get("project_json") or "{}")
        img = generate_preview_from_payload(payload)
    except Exception as e:
        logger.warning("calc preview %s: %s", pid, e)

    if img:
        await msg.reply_photo(photo=img, caption=caption, reply_markup=kb,
                              parse_mode=ParseMode.MARKDOWN)
    else:
        await msg.reply_text(caption + "\n_Превью недоступно_", reply_markup=kb,
                             parse_mode=ParseMode.MARKDOWN)
    return MENU


async def calc_pick_project(update, context) -> int:
    """Совместимость со старыми кнопками calc_pick_{id}."""
    query = update.callback_query
    await query.answer()
    try:
        pid = int((query.data or "").replace("calc_pick_", "").replace("calc_send_", ""))
    except (ValueError, TypeError):
        return MENU
    return await _create_calc_lead_now(update, context, pid)


async def _create_calc_lead_now(update, context, pid: int) -> int:
    """Создаёт заявку kind=calc с project_json ТОЛЬКО этого проекта, без анкеты."""
    query = update.callback_query
    uid = (query.from_user.id if query else update.effective_user.id)
    p = get_client_project(pid, tg_id=uid)
    if not p or not p.get("project_json"):
        target = query.message if query else update.effective_message
        await target.reply_text("Проект не найден. Сохраните чертёж ещё раз.")
        return MENU

    client = get_client(uid) or {}
    user = update.effective_user
    name = (
        (client.get("name") or "").strip()
        or (client.get("full_name") or "").strip()
        or (getattr(user, "full_name", None) or "").strip()
        or (client.get("first_name") or "").strip()
        or "Клиент"
    )
    phone = (client.get("phone") or "").strip() or "не указан"
    address = (client.get("address") or "").strip() or "не указан"
    time_s = "расчёт по 3D"

    # В заявку — только этот чертёж (не client_multi со всеми проектами)
    project_json = p["project_json"]
    project_label = p.get("name") or f"Проект {pid}"
    rooms = p.get("rooms_count") or 1

    lead_id, created = create_calc_lead_once(
        telegram_id=uid,
        name=name,
        phone=phone,
        address=address,
        time_s=time_s,
        project_json=project_json,
        comment=f"project_id={pid}",
    )
    if not created:
        target = query.message if query else update.effective_message
        duplicate_text = (
            f"✅ Заявка по проекту *{md_escape(project_label)}* уже отправлена "
            f"(№{lead_id}). Повторно создавать её не нужно."
        )
        try:
            if query and query.message and query.message.text is not None:
                await query.edit_message_text(
                    duplicate_text, parse_mode=ParseMode.MARKDOWN,
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")]
                    ]))
            else:
                await target.reply_text(duplicate_text, parse_mode=ParseMode.MARKDOWN)
        except Exception:
            await target.reply_text(duplicate_text, parse_mode=ParseMode.MARKDOWN)
        context.user_data["state"] = MENU
        return MENU

    linked = link_photos_to_lead(uid, lead_id)
    log_event(uid, "lead_created_calc", {
        "lead_id": lead_id, "project_id": pid, "rooms": rooms, "photos": linked,
    })
    log_action(update.effective_user, f"заявка на расчёт #{lead_id} по проекту #{pid}")

    admin_kb_rows = [
        [InlineKeyboardButton("👁 Открыть проект", callback_data=f"lead_open_{lead_id}")],
        [InlineKeyboardButton("💼 Коммерческое предложение", callback_data=f"lead_kp_{lead_id}")],
    ]
    uname = (client.get("username") or "").lstrip("@")
    if uname:
        admin_kb_rows.append([InlineKeyboardButton(
            "💬 Чат с клиентом", url=f"https://t.me/{uname}")])
    else:
        admin_kb_rows.append([InlineKeyboardButton(
            "💬 Чат с клиентом", url=f"tg://user?id={uid}")])
    admin_kb_rows.append([InlineKeyboardButton(
        f"📞 Заявка #{lead_id}", callback_data=f"adm_lead_{lead_id}")])

    await notify_admin(
        context.bot,
        f"💰 *Расчёт по 3D*\n#{lead_id}\n\n"
        f"👤 {md_escape(name)}\n"
        f"📞 `{md_escape(phone)}`\n"
        f"🏠 {md_escape(address)}\n"
        f"📐 Чертёж: *{md_escape(project_label)}* (id {pid}, комнат: {rooms})\n"
        f"🆔 TG: `{uid}`\n"
        f"📎 Источник: {client.get('source') or 'direct'}\n"
        f"🕐 {now_str()}",
        reply_markup=InlineKeyboardMarkup(admin_kb_rows),
    )

    text = (
        f"✅ *Чертёж отправлен на расчёт!*\n\n"
        f"📐 {md_escape(project_label)}\n"
        f"🏠 Комнат: *{rooms}*\n\n"
        f"Мастер подготовит коммерческое предложение "
        f"именно по этому чертежу и свяжется с вами."
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")],
    ])
    target = query.message if query else update.effective_message
    try:
        if query and query.message and query.message.text is not None:
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
        else:
            await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)

    context.user_data.pop("pending_project_id", None)
    context.user_data.pop("calc_package", None)
    context.user_data.pop("lead_kind", None)
    context.user_data["state"] = MENU
    return MENU


async def _lead_start(update, context, kind: str, skip_answer: bool = False) -> int:
    query = update.callback_query
    if query and not skip_answer:
        try:
            await query.answer()
        except Exception:
            pass
    uid = (query.from_user.id if query else update.effective_user.id)
    context.user_data["lead_kind"] = kind
    log_event(uid, f"lead_started_{kind}")
    log_action(update.effective_user,
               f"начал заявку ({'расчёт' if kind == 'calc' else 'замер'})")
    context.user_data["state"] = WAIT_LEAD_NAME

    client = get_client(uid) or {}
    prefill = (client.get("name") or client.get("first_name") or "").strip()

    title = "💰 *Расчёт по 3D-проекту*" if kind == "calc" else "📞 *Заявка на замер*"
    sub = ("Шаг 1 из 4. Как вас зовут?" if not prefill
           else "Шаг 1 из 4. Подтвердите имя:")

    if prefill:
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"✅ {prefill}", callback_data="lead_name_ok")],
            [InlineKeyboardButton("✏️ Изменить", callback_data="lead_name_edit")]])
        context.user_data["pending_name"] = prefill
        text = f"{title}\n\n{sub}"
    else:
        kb = None
        text = f"{title}\n\n{sub}\n(Имя)"

    target = query.message if query else update.effective_message
    try:
        if query and query.message and query.message.text is not None:
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
        else:
            await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    return WAIT_LEAD_NAME


async def lead_name_ok(update, context) -> int:
    query = update.callback_query
    await query.answer()
    name = context.user_data.get("pending_name")
    if not name:
        await query.message.reply_text("Данные потерялись. Начните заново.")
        return MENU
    context.user_data["state"] = WAIT_LEAD_PHONE
    await query.message.reply_text(
        f"Имя: *{md_escape(name)}*\n\nШаг 2 из 4. Телефон для связи:\n"
        "Например: +375 29 123-45-67",
        parse_mode=ParseMode.MARKDOWN)
    return WAIT_LEAD_PHONE


async def lead_name_edit(update, context) -> int:
    query = update.callback_query
    await query.answer()
    context.user_data.pop("pending_name", None)
    await query.message.reply_text("Введите ваше имя (2–60 символов):")
    return WAIT_LEAD_NAME


async def receive_lead_name(update, context) -> int:
    text = (update.message.text or "").strip()
    if not (2 <= len(text) <= 60):
        await update.message.reply_text("Введите имя (2–60 символов):")
        return WAIT_LEAD_NAME
    context.user_data["pending_name"] = text
    context.user_data["state"] = WAIT_LEAD_PHONE
    await update.message.reply_text(
        f"Имя: *{md_escape(text)}*\n\nШаг 2 из 4. Телефон для связи:\n"
        "Например: +375 29 123-45-67",
        parse_mode=ParseMode.MARKDOWN)
    return WAIT_LEAD_PHONE


async def receive_lead_phone(update, context) -> int:
    raw = (update.message.text or "").strip()
    digits = re.sub(r"\D", "", raw)
    if not (9 <= len(digits) <= 15):
        await update.message.reply_text("Нужен номер от 9 до 15 цифр. Попробуйте снова:")
        return WAIT_LEAD_PHONE
    normalized = raw if raw.startswith("+") else ("+" + digits)
    context.user_data["pending_phone"] = normalized
    context.user_data["state"] = WAIT_LEAD_ADDRESS
    await update.message.reply_text(
        "Шаг 3 из 4. Адрес объекта:\nНапример: Минск, ул. Притыцкого 120, кв. 45")
    return WAIT_LEAD_ADDRESS


async def receive_lead_address(update, context) -> int:
    text = (update.message.text or "").strip()
    if len(text) < 5:
        await update.message.reply_text("Введите адрес подробнее:")
        return WAIT_LEAD_ADDRESS
    context.user_data["pending_address"] = text
    context.user_data["state"] = WAIT_LEAD_TIME
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("Утро (9–12)", callback_data="lead_time_утро")],
        [InlineKeyboardButton("День (12–17)", callback_data="lead_time_день")],
        [InlineKeyboardButton("Вечер (17–21)", callback_data="lead_time_вечер")],
        [InlineKeyboardButton("Выходные", callback_data="lead_time_выходные")],
        [InlineKeyboardButton("Любое время", callback_data="lead_time_любое")]])
    await update.message.reply_text("Шаг 4 из 4. Когда удобно принять мастера?", reply_markup=kb)
    return WAIT_LEAD_TIME


async def lead_time_choose(update, context) -> int:
    query = update.callback_query
    await query.answer()
    time_s = (query.data or "").replace("lead_time_", "")

    uid = query.from_user.id
    d = context.user_data
    name = d.get("pending_name")
    phone = d.get("pending_phone")
    address = d.get("pending_address")
    kind = d.get("lead_kind", "visit")

    if not all([name, phone, address]):
        await query.message.reply_text("Данные потерялись. Начните заново.")
        return MENU

    # Замер (visit): все проекты клиента. Расчёт (calc) сюда обычно не попадает —
    # он создаётся через _create_calc_lead_now с одним project_json.
    selected_pid = d.get("pending_project_id")
    if kind == "calc":
        if selected_pid:
            projects_json = get_selected_project_json_for_lead(uid, selected_pid)
            projects_n = 1 if projects_json else 0
            project_label = ""
            sp = get_client_project(int(selected_pid), tg_id=uid)
            if sp:
                project_label = sp.get("name") or f"Проект {selected_pid}"
        else:
            # только последний чертёж, не все
            last = get_last_project_json(uid)
            projects_json = last or get_selected_project_json_for_lead(uid, None)
            projects_n = 1 if projects_json else 0
            project_label = "последний чертёж"
    else:
        projects_json = get_all_projects_json_for_lead(uid)
        projects_n = count_client_projects(uid)
        project_label = ""

    client = get_client(uid) or {}
    lead_id, created = create_lead_once(
        telegram_id=uid, name=name, phone=phone, address=address,
        time_s=time_s, project_json=projects_json, kind=kind,
    )
    if not created:
        await query.edit_message_text(
            f"✅ Ваша заявка уже принята (№{lead_id}). Повторно отправлять её не нужно.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                "🏠 Главное меню", callback_data="main_menu")]]),
        )
        d.clear()
        return MENU
    linked = link_photos_to_lead(uid, lead_id)
    log_event(uid, f"lead_created_{kind}",
              {"lead_id": lead_id, "time": time_s, "projects": projects_n,
               "photos": linked, "project_id": selected_pid})

    if kind == "calc" and project_label:
        projects_line = f"📐 Вариант: *{md_escape(project_label)}*\n"
    else:
        projects_line = f"📐 Проектов: *{projects_n}*\n" if projects_n else ""
    kind_label = "💰 *Расчёт по 3D-проекту*" if kind == "calc" else "📞 *Новая заявка*"

    admin_kb_rows = []
    if kind == "calc":
        admin_kb_rows.append([InlineKeyboardButton("👁 Открыть проект клиента",
                                                    callback_data=f"lead_open_{lead_id}")])
        admin_kb_rows.append([InlineKeyboardButton("💼 Коммерческое предложение",
                                                    callback_data=f"lead_kp_{lead_id}")])
    # Чат с клиентом
    uname = (client.get("username") or "").lstrip("@")
    if uname:
        admin_kb_rows.append([InlineKeyboardButton(
            "💬 Чат с клиентом", url=f"https://t.me/{uname}")])
    else:
        admin_kb_rows.append([InlineKeyboardButton(
            "💬 Чат с клиентом", url=f"tg://user?id={uid}")])
    admin_kb_rows.append([InlineKeyboardButton(f"📞 Заявка #{lead_id}",
                                                callback_data=f"adm_lead_{lead_id}")])

    await notify_admin(
        context.bot,
        f"{kind_label}\n#{lead_id}\n\n"
        f"👤 {md_escape(name)}\n"
        f"📞 `{md_escape(phone)}`\n"
        f"🏠 {md_escape(address)}\n"
        f"🕐 {md_escape(time_s)}\n"
        f"{projects_line}"
        f"🆔 TG: `{uid}`\n"
        f"📎 Источник: {client.get('source') or 'direct'}\n"
        f"🕐 {now_str()}",
        reply_markup=InlineKeyboardMarkup(admin_kb_rows))

    text = (f"✅ *Заявка принята!*\n\n"
            f"👤 {md_escape(name)}\n"
            f"📞 {md_escape(phone)}\n"
            f"🏠 {md_escape(address)}\n"
            f"🕐 {md_escape(time_s)}\n\n"
            + (f"📐 Вариант на расчёт: *{md_escape(project_label)}*\n\n"
               if kind == "calc" and project_label else
               (f"📐 Прикреплено проектов: *{projects_n}*\n\n" if projects_n else ""))
            + "Мастер свяжется в течение 30 минут (в рабочее время).")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")]])
    try:
        await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await query.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    d.clear()
    return MENU


# ======================== Приём КП клиентом ========================

async def client_accept_price(update, context) -> int:
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("client_accept_", ""))
    except (ValueError, TypeError): return MENU

    lead = get_lead(lead_id)
    if not lead or int(lead.get("telegram_id") or 0) != int(q.from_user.id):
        # Callback IDs are user-controlled. Never let one client change another
        # client's lead by guessing or reusing its numeric identifier.
        await q.message.reply_text("Заявка не найдена."); return MENU

    if lead.get("status") == LEAD_SCHEDULED:
        try:
            booked_date = datetime.strptime(
                str(lead.get("install_date") or ""), "%Y-%m-%d"
            ).strftime("%d.%m.%Y")
        except ValueError:
            booked_date = lead.get("install_date") or "дата не указана"
        booked_slot = INSTALL_SLOT_LABELS.get(
            normalize_slot(lead.get("install_slot")),
            lead.get("install_slot") or "время не указано",
        )
        await q.message.reply_text(
            f"ℹ️ Монтаж по этой заявке уже назначен: {booked_date}, {booked_slot}. "
            "Повторно менять статус заявки не нужно."
        )
        return MENU

    current_status = lead.get("status")
    if current_status == "accepted":
        # Клиент мог открыть кнопку с другого устройства или после перезапуска бота.
        # Повторное подтверждение не меняет статус и не создаёт лишнее событие.
        pass
    elif current_status == LEAD_KP_SENT:
        if transition_lead_status(lead_id, LEAD_KP_SENT, "accepted"):
            log_event(update.effective_user.id, "client_accept", {"lead_id": lead_id})
        else:
            latest = get_lead(lead_id) or {}
            if latest.get("status") != "accepted":
                await q.message.reply_text(
                    "Статус заявки уже изменился. Это предложение больше нельзя подтвердить."
                )
                return MENU
    else:
        await q.message.reply_text(
            "Это предложение уже неактуально. Если цена изменилась, дождитесь нового КП от мастера."
        )
        return MENU

    context.user_data["accept_lead_id"] = lead_id
    context.user_data["state"] = WAIT_INSTALL_DATE

    available = get_available_install_dates(days_ahead=28, max_dates=14)
    weekdays_ru = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    rows = []
    today = local_today()
    for ds in available:
        d = datetime.strptime(ds, "%Y-%m-%d").date()
        label = f"{weekdays_ru[d.weekday()]} {d.strftime('%d.%m')}"
        delta = (d - today).days
        if delta == 0:
            label += " (сегодня)"
        elif delta == 1:
            label += " (завтра)"
        rows.append([InlineKeyboardButton(label, callback_data=f"install_date_{lead_id}_{ds}")])
    if not rows:
        rows.append([InlineKeyboardButton("Нет свободных дат — свяжитесь с нами",
                                          callback_data="main_menu")])
    rows.append([InlineKeyboardButton("🏠 Меню", callback_data="main_menu")])

    await q.message.reply_text(
        "🎉 Отлично!\n\nВыберите удобную *свободную* дату монтажа "
        "(суббота и воскресенье — выходные, занятые даты скрыты):",
        reply_markup=InlineKeyboardMarkup(rows),
        parse_mode=ParseMode.MARKDOWN)
    return WAIT_INSTALL_DATE


async def install_date_chosen(update, context) -> int:
    q = update.callback_query
    await q.answer()
    raw = (q.data or "")
    try:
        rest = raw.replace("install_date_", "")
        lead_id_str, date_str = rest.split("_", 1)
        lead_id = int(lead_id_str)
    except Exception:
        return MENU

    lead = get_lead(lead_id)
    if not lead or int(lead.get("telegram_id") or 0) != int(q.from_user.id):
        # Callback IDs are user-controlled. Never let one client change another
        # client's lead by guessing or reusing its numeric identifier.
        await q.message.reply_text("Заявка не найдена."); return MENU
    if lead.get("status") != "accepted":
        await q.message.reply_text(
            "Выбор даты больше недоступен: статус заявки уже изменился. "
            "Дождитесь актуального предложения от мастера."
        )
        return MENU

    if not is_date_available_for_install(date_str):
        try:
            await q.edit_message_text(
                "⚠️ Эта дата уже занята или выходной. Выберите другую.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🔄 Выбрать снова",
                                          callback_data=f"client_accept_{lead_id}")],
                    [InlineKeyboardButton("🏠 Меню", callback_data="main_menu")],
                ]))
        except Exception:
            await q.message.reply_text(
                "⚠️ Эта дата уже занята или выходной. Выберите другую.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🔄 Выбрать снова",
                                          callback_data=f"client_accept_{lead_id}")],
                ]))
        return WAIT_INSTALL_DATE

    # Слоты: только 09:00 и 14:00 (с учётом занятости)
    slots = get_available_slots(date_str)
    # Нормализуем старые morning/day/evening → 09:00/14:00.
    # Пустой список означает, что дата полностью занята: нельзя подставлять
    # конфигурационные слоты и показывать клиенту заведомо недоступное время.
    if slots:
        mapped = []
        for s in slots:
            if s in ("09:00", "14:00"):
                mapped.append(s)
            elif s == "morning":
                mapped.append("09:00")
            elif s in ("day", "evening") and "14:00" not in mapped:
                mapped.append("14:00")
        slots = mapped
    # убрать дубли, сохранить порядок
    seen = set()
    slots = [s for s in slots if not (s in seen or seen.add(s))]

    if not slots:
        try:
            await q.edit_message_text(
                "⚠️ На эту дату нет свободных слотов. Выберите другую дату.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🔄 Выбрать снова",
                                          callback_data=f"client_accept_{lead_id}")],
                ]))
        except Exception:
            await q.message.reply_text(
                "⚠️ На эту дату нет свободных слотов. Выберите другую дату.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🔄 Выбрать снова",
                                          callback_data=f"client_accept_{lead_id}")],
                ]))
        return WAIT_INSTALL_DATE

    rows = []
    for slot in slots:
        label = INSTALL_SLOT_LABELS.get(slot, slot)
        rows.append([InlineKeyboardButton(
            label, callback_data=f"install_slot_{lead_id}_{date_str}_{slot}")])
    rows.append([InlineKeyboardButton("🔙 Другая дата",
                                      callback_data=f"client_accept_{lead_id}")])
    try:
        pretty = datetime.strptime(date_str, "%Y-%m-%d").strftime("%d.%m.%Y")
    except Exception:
        pretty = date_str
    text = f"📅 Дата: *{pretty}*\n\nВыберите удобное время:"
    try:
        # Заменяем сообщение с выбором даты — не оставляем два чата подряд
        await q.edit_message_text(
            text, reply_markup=InlineKeyboardMarkup(rows),
            parse_mode=ParseMode.MARKDOWN)
    except Exception:
        try:
            await q.message.delete()
        except Exception:
            pass
        await q.message.reply_text(
            text, reply_markup=InlineKeyboardMarkup(rows),
            parse_mode=ParseMode.MARKDOWN)
    return WAIT_INSTALL_DATE


async def install_slot_chosen(update, context) -> int:
    q = update.callback_query
    await q.answer()
    # format: install_slot_{leadId}_{YYYY-MM-DD}_{slot}
    rest = (q.data or "").replace("install_slot_", "", 1)
    try:
        lead_id_str, date_str, slot = rest.split("_", 2)
        lead_id = int(lead_id_str)
        # date_str is YYYY-MM-DD (contains dashes, no extra underscores)
    except Exception:
        return MENU

    lead = get_lead(lead_id)
    if not lead or int(lead.get("telegram_id") or 0) != int(q.from_user.id):
        await q.message.reply_text("Заявка не найдена.")
        return MENU

    # A stale/re-delivered callback for an already booked slot must not
    # send the administrator a second "new booking" notification.
    if lead.get("status") == LEAD_SCHEDULED:
        same_date = str(lead.get("install_date") or "")[:10] == date_str
        same_slot = normalize_slot(lead.get("install_slot")) == normalize_slot(slot)
        if same_date and same_slot:
            try:
                pretty_existing = datetime.strptime(date_str, "%Y-%m-%d").strftime("%d.%m.%Y")
            except ValueError:
                pretty_existing = date_str
            # Повторный callback не должен дублировать уведомление админу.
            await q.edit_message_text(
                f"✅ Монтаж уже назначен: *{pretty_existing}*, "
                f"*{INSTALL_SLOT_LABELS.get(normalize_slot(slot), slot)}*.",
                parse_mode=ParseMode.MARKDOWN)
            return MENU
        await q.message.reply_text(
            "Эта заявка уже записана в график. Чтобы изменить дату, "
            "вернитесь к подтверждению КП и выберите дату заново.")
        return MENU

    # Reserve inside one SQLite write transaction. A separate availability
    # check followed by UPDATE allowed two clients to book the same slot.
    if not reserve_install_slot(lead_id, q.from_user.id, date_str, slot):
        await q.message.reply_text(
            "⚠️ Слот уже занят или больше недоступен. Выберите другую дату/время.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔄 Снова", callback_data=f"client_accept_{lead_id}")],
            ]))
        return WAIT_INSTALL_DATE
    log_event(update.effective_user.id, "install_date_set",
              {"lead_id": lead_id, "date": date_str, "slot": slot})

    try:
        pretty = datetime.strptime(date_str, "%Y-%m-%d").strftime("%d.%m.%Y")
    except Exception:
        pretty = date_str
    slot_label = INSTALL_SLOT_LABELS.get(slot, slot)

    await _notify_install_booking_admin(context, lead_id, lead, date_str, slot)

    confirm = (
        f"✅ Отлично!\n\n"
        f"📅 Монтаж: *{pretty}*\n"
        f"🕐 Время: *{slot_label}*\n\n"
        f"Мы свяжемся для подтверждения.\n"
        f"📞 +375 29 194-57-61"
    )
    try:
        await q.edit_message_text(confirm, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await q.message.reply_text(confirm, parse_mode=ParseMode.MARKDOWN)
    context.user_data.pop("accept_lead_id", None)
    context.user_data["state"] = MENU
    return MENU


async def client_reject_price(update, context) -> int:
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("client_reject_", ""))
    except (ValueError, TypeError): return MENU

    lead = get_lead(lead_id)
    if not lead or int(lead.get("telegram_id") or 0) != int(q.from_user.id):
        # Callback IDs are user-controlled. Never let one client change another
        # client's lead by guessing or reusing its numeric identifier.
        await q.message.reply_text("Заявка не найдена."); return MENU

    if lead.get("status") == "rejected":
        await q.message.reply_text("ℹ️ По этой заявке отказ уже зафиксирован.")
        return MENU
    if lead.get("status") != LEAD_KP_SENT:
        await q.message.reply_text(
            "Статус заявки уже изменился. Отказ по этому предложению больше недоступен."
        )
        return MENU
    if not transition_lead_status(lead_id, LEAD_KP_SENT, "rejected"):
        latest = get_lead(lead_id) or {}
        if latest.get("status") == "rejected":
            await q.message.reply_text("ℹ️ По этой заявке отказ уже зафиксирован.")
        else:
            await q.message.reply_text(
                "Статус заявки уже изменился. Отказ по этому предложению больше недоступен."
            )
        return MENU

    context.user_data.pop("accept_lead_id", None)
    log_event(update.effective_user.id, "client_reject", {"lead_id": lead_id})

    await notify_admin(
        context.bot,
        f"❌ *Клиент отказался от КП*\n\n"
        f"Заявка #{lead_id} · {md_escape(lead.get('name') or '—')}\n"
        f"📞 `{md_escape(lead.get('phone') or '—')}`")

    await q.message.reply_text(
        "😔 Жаль, что не подошло.\n\n"
        "Если что-то изменить — напишите нам, попробуем подобрать решение.\n\n"
        "🏠 Меню: /start")
    context.user_data["state"] = MENU
    return MENU


# ======================== Фото объекта ========================

async def client_photo_start(update, context) -> int:
    """Клиент начинает прикреплять фото объекта."""
    q = update.callback_query
    if q:
        await q.answer()
        uid = q.from_user.id
        msg = q.message
    else:
        uid = update.effective_user.id
        msg = update.message
    n = count_object_photos(telegram_id=uid)
    context.user_data["state"] = WAIT_OBJECT_PHOTO
    text = (
        f"📷 *Фото объекта*\n\n"
        f"Пришлите 1–{MAX_OBJECT_PHOTOS} фото комнаты/потолка "
        f"(сейчас сохранено: *{n}*).\n\n"
        f"Можно отправить несколько фото подряд. "
        f"Когда закончите — нажмите «Готово» или «🏠 Меню»."
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Готово", callback_data="client_photo_done")],
        [InlineKeyboardButton("🏠 Меню", callback_data="main_menu")],
    ])
    if q:
        try:
            await q.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
        except Exception:
            await msg.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    else:
        await msg.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    return WAIT_OBJECT_PHOTO


async def receive_object_photo(update, context) -> int:
    """Приём фото от клиента."""
    uid = update.effective_user.id
    msg = update.message
    if not msg:
        return WAIT_OBJECT_PHOTO
    if not msg.photo:
        await msg.reply_text("Пришлите фото (изображение), или нажмите «Готово».")
        return WAIT_OBJECT_PHOTO
    photo = msg.photo[-1]  # largest
    caption = (msg.caption or "")[:500]
    saved_id = add_object_photo(
        telegram_id=uid,
        file_id=photo.file_id,
        file_unique_id=getattr(photo, "file_unique_id", None),
        caption=caption,
        max_count=MAX_OBJECT_PHOTOS,
    )
    if saved_id is None:
        await msg.reply_text(
            f"Достигнут лимит ({MAX_OBJECT_PHOTOS} фото). "
            "Нажмите «Готово» или удалите лишние через мастера.")
        return WAIT_OBJECT_PHOTO
    n2 = count_object_photos(telegram_id=uid)
    await msg.reply_text(
        f"✅ Фото сохранено ({n2}/{MAX_OBJECT_PHOTOS}). "
        "Можете прислать ещё или нажать «Готово».",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Готово", callback_data="client_photo_done")],
            [InlineKeyboardButton("🏠 Меню", callback_data="main_menu")],
        ]))
    log_event(uid, "object_photo_added", {"count": n2})
    return WAIT_OBJECT_PHOTO


async def client_photo_done(update, context) -> int:
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    n = count_object_photos(telegram_id=uid)
    context.user_data["state"] = MENU
    from handlers.client_flow import show_main_menu
    await q.message.reply_text(f"📷 Сохранено фото: *{n}*.", parse_mode=ParseMode.MARKDOWN)
    return await show_main_menu(update, context)
