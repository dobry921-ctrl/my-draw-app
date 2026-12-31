"""Календарь монтажей: занятость, ёмкость, слоты, маршрут на день."""
import logging
from datetime import datetime, timedelta, date

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from config import ADMIN_CHAT_ID, MENU, INSTALL_SLOT_LABELS, INSTALL_DAY_CAPACITY, local_today
from helpers import md_escape, log_action, send_menu, format_date_ddmmyyyy
from services.calendar_svc import (
    set_calendar_busy, clear_calendar_date, list_calendar_busy,
    list_scheduled_installs, get_available_install_dates,
    is_date_available_for_install, count_installs_on_date, day_capacity,
    today_route, get_available_slots,
)

logger = logging.getLogger(__name__)


def _is_admin(update):
    return bool(update.effective_user and update.effective_user.id == ADMIN_CHAT_ID)


async def calendar_home(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    if q:
        await q.answer()
    log_action(update.effective_user, "открыл календарь монтажей", role="admin")

    today = local_today()
    to = today + timedelta(days=28)
    busy = list_calendar_busy(today.strftime("%Y-%m-%d"), to.strftime("%Y-%m-%d"))
    scheduled = list_scheduled_installs(today.strftime("%Y-%m-%d"), to.strftime("%Y-%m-%d"))
    free = get_available_install_dates(days_ahead=28, max_dates=20)
    route = today_route()

    lines = [
        "📅 *Календарь монтажей*",
        f"Период: {today.strftime('%d.%m')} – {to.strftime('%d.%m.%Y')}",
        f"Ёмкость дня по умолчанию: *{INSTALL_DAY_CAPACITY}*",
        "",
        f"✅ Свободных будней: *{len(free)}*",
        f"🔒 Занято админом: *{len(busy)}*",
        f"🔧 Назначено заказов: *{len(scheduled)}*",
        f"🚚 Сегодня в маршруте: *{len(route)}*",
        "",
        "_Сб/Вс — выходные. Клиент видит только свободные будни и слоты._",
        "",
    ]
    if route:
        lines.append("*Сегодня:*")
        for s in route:
            slot = INSTALL_SLOT_LABELS.get(s.get("install_slot") or "", s.get("install_slot") or "—")
            lines.append(
                f"• {slot} — {md_escape((s.get('name') or '—')[:18])} · "
                f"{md_escape((s.get('address') or '')[:28])}"
            )
        lines.append("")
    if scheduled:
        lines.append("*Ближайшие монтажи:*")
        for s in scheduled[:8]:
            slot = INSTALL_SLOT_LABELS.get(s.get("install_slot") or "", "")
            lines.append(
                f"• {format_date_ddmmyyyy(s.get('install_date'))} {slot} — "
                f"{md_escape((s.get('name') or '—')[:16])}"
            )

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🚚 Маршрут на сегодня", callback_data="cal_route")],
        [InlineKeyboardButton("🔒 Занять дату", callback_data="cal_busy_pick"),
         InlineKeyboardButton("🔓 Освободить", callback_data="cal_free_pick")],
        [InlineKeyboardButton("📋 Обзор 14 дней", callback_data="cal_overview")],
        [InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")],
    ])
    await send_menu(update, context, "\n".join(lines), kb)
    return MENU


async def calendar_route_today(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    route = today_route()
    today = local_today().strftime("%d.%m.%Y")
    if not route:
        text = f"🚚 *Маршрут на {today}*\n\n_Нет назначенных монтажей._"
    else:
        lines = [f"🚚 *Маршрут на {today}*", f"Заказов: *{len(route)}*", ""]
        for i, s in enumerate(route, 1):
            slot = INSTALL_SLOT_LABELS.get(s.get("install_slot") or "", "—")
            lines.append(
                f"*{i}. {slot}*\n"
                f"👤 {md_escape(s.get('name') or '—')}\n"
                f"📞 `{md_escape(s.get('phone') or '—')}`\n"
                f"🏠 {md_escape(s.get('address') or '—')}\n"
                f"#{s.get('id')}"
            )
            lines.append("")
        text = "\n".join(lines)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 Календарь", callback_data="cal_home")],
    ])
    await send_menu(update, context, text, kb)
    return MENU


async def calendar_overview(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    today = local_today()
    weekdays_ru = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    lines = ["📋 *Ближайшие 14 дней*", ""]
    for i in range(14):
        d = today + timedelta(days=i)
        ds = d.strftime("%Y-%m-%d")
        wd = weekdays_ru[d.weekday()]
        if d.weekday() >= 5:
            status = "🌙 выходной"
        else:
            used = count_installs_on_date(ds)
            cap = day_capacity(ds)
            if not is_date_available_for_install(ds):
                status = f"🔒 {used}/{cap}"
            else:
                status = f"✅ {used}/{cap}"
            slots = get_available_slots(ds)
            if slots:
                status += f" · слотов {len(slots)}"
        lines.append(f"`{ds}` {wd} — {status}")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 Календарь", callback_data="cal_home")],
    ])
    await send_menu(update, context, "\n".join(lines), kb)
    return MENU


def _date_pick_kb(prefix: str, days: int = 21):
    today = local_today()
    weekdays_ru = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    rows = []
    for i in range(days):
        d = today + timedelta(days=i)
        ds = d.strftime("%Y-%m-%d")
        label = f"{weekdays_ru[d.weekday()]} {d.strftime('%d.%m')}"
        if d.weekday() >= 5:
            label += " 🌙"
        else:
            used = count_installs_on_date(ds)
            cap = day_capacity(ds)
            label += f" {used}/{cap}"
        rows.append([InlineKeyboardButton(label, callback_data=f"{prefix}{ds}")])
    rows.append([InlineKeyboardButton("🔙 Календарь", callback_data="cal_home")])
    return InlineKeyboardMarkup(rows)


async def calendar_busy_pick(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    await send_menu(
        update, context,
        "🔒 Выберите дату, которую нужно *полностью занять*:",
        _date_pick_kb("cal_busy_set_"),
    )
    return MENU


async def calendar_free_pick(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    await send_menu(
        update, context,
        "🔓 Выберите дату, которую нужно *освободить*:",
        _date_pick_kb("cal_free_set_"),
    )
    return MENU


async def calendar_busy_set(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    ds = (q.data or "").replace("cal_busy_set_", "")[:10]
    set_calendar_busy(ds, is_busy=True)
    log_action(update.effective_user, f"занял дату {ds}", role="admin")
    await q.message.reply_text(f"🔒 Дата {format_date_ddmmyyyy(ds)} занята.")
    return await calendar_home(update, context)


async def calendar_free_set(update, context) -> int:
    if not _is_admin(update):
        return MENU
    q = update.callback_query
    await q.answer()
    ds = (q.data or "").replace("cal_free_set_", "")[:10]
    clear_calendar_date(ds)
    set_calendar_busy(ds, is_busy=False)
    log_action(update.effective_user, f"освободил дату {ds}", role="admin")
    await q.message.reply_text(f"🔓 Дата {format_date_ddmmyyyy(ds)} свободна.")
    return await calendar_home(update, context)
