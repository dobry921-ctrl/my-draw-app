import logging

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import (
    ADMIN_CHAT_ID, MENU,
    PRICE_CATEGORIES,
    WAIT_PRICE_NAME, WAIT_PRICE_VALUE, WAIT_PRICE_EDIT,
)
from helpers import (
    md_escape, log_action, send_menu, fmt_money,
    list_price_items, get_price_item, create_price_item,
    update_price_item_price, delete_price_item,
)

logger = logging.getLogger(__name__)


def _is_admin(u):
    return bool(u.effective_user and u.effective_user.id == ADMIN_CHAT_ID)


def _mode_label(mode):
    return "📦 Закупка" if mode == "purchase" else "💰 Продажа"


# ============ ГЛАВНЫЙ ЭКРАН ПРАЙСА ============

async def price_home(update, context) -> int:
    """Главный экран: 2 кнопки — Закупка и Продажа."""
    if not _is_admin(update): return MENU
    q = update.callback_query
    if q: await q.answer()
    log_action(update.effective_user, "открыл Прайс", role="admin")

    items = list_price_items()
    n_all = len(items)
    n_film = sum(1 for i in items if i["category"] == "film")
    n_profile = sum(1 for i in items if i["category"] == "profile")
    n_cornice = sum(1 for i in items if i["category"] == "cornice")
    n_light = sum(1 for i in items if i["category"] == "lighting")

    text = (
        "💰 *Прайс-лист*\n\n"
        f"Всего позиций: *{n_all}*\n"
        f"  🎞 Плёнки: {n_film}\n"
        f"  📐 Профили: {n_profile}\n"
        f"  🪟 Карнизы: {n_cornice}\n"
        f"  💡 Освещение: {n_light}\n\n"
        "Выберите раздел:"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📦 Закупка (себестоимость)",
                              callback_data="price_section_purchase")],
        [InlineKeyboardButton("💰 Продажа (для клиента)",
                              callback_data="price_section_sale")],
        [InlineKeyboardButton("🔙 Админ", callback_data="adm_panel")],
    ])
    await send_menu(update, context, text, kb)
    return MENU


# ============ РАЗДЕЛ (Закупка / Продажа) ============

async def price_section(update, context, mode: str = None) -> int:
    """Раздел: 4 категории внутри выбранного режима."""
    if not _is_admin(update): return MENU
    q = update.callback_query
    if q: await q.answer()
    if mode is None:
        raw = (q.data or "")
        mode = "purchase" if "purchase" in raw else "sale"
    if mode not in ("purchase", "sale"):
        mode = "sale"

    context.user_data["price_mode"] = mode
    label = _mode_label(mode)

    items = list_price_items()
    def cnt(cat):
        return sum(1 for i in items if i["category"] == cat)

    text = (
        f"*{label}*\n\n"
        "Выберите категорию. Внутри можно создавать, редактировать "
        "и удалять позиции — сразу в обоих режимах (закуп/продажа)."
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🎞 Плёнки (м²) · {cnt('film')}",
                              callback_data=f"price_cat_{mode}_film")],
        [InlineKeyboardButton(f"📐 Профили (пог.м) · {cnt('profile')}",
                              callback_data=f"price_cat_{mode}_profile")],
        [InlineKeyboardButton(f"🪟 Карнизы (пог.м) · {cnt('cornice')}",
                              callback_data=f"price_cat_{mode}_cornice")],
        [InlineKeyboardButton(f"💡 Освещение (шт/м) · {cnt('lighting')}",
                              callback_data=f"price_cat_{mode}_lighting")],
        [InlineKeyboardButton("🔙 К разделам", callback_data="price_home")],
    ])
    await send_menu(update, context, text, kb)
    return MENU


# ============ КАТЕГОРИЯ ============

def _parse_cat_data(raw: str):
    """price_cat_purchase_film -> (mode='purchase', cat='film')"""
    rest = raw.replace("price_cat_", "", 1)
    parts = rest.split("_", 1)
    if len(parts) == 2 and parts[0] in ("purchase", "sale"):
        return parts[0], parts[1]
    return "sale", rest


async def price_cat(update, context, mode: str = None, category: str = None) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    if q and (mode is None or category is None):
        m, c = _parse_cat_data(q.data or "")
        mode, category = m, c
    if q: await q.answer()

    if mode not in ("purchase", "sale"): mode = "sale"
    meta = PRICE_CATEGORIES.get(category)
    if not meta: return MENU
    context.user_data["price_mode"] = mode

    items = list_price_items(category)
    rows = []
    for it in items:
        price = it["sale_price"] if mode == "sale" else it["purchase_price"]
        label = f"{it['name']} — {fmt_money(price)} / {it['unit']}"
        if len(label) > 60: label = label[:57] + "…"
        rows.append([InlineKeyboardButton(
            label, callback_data=f"price_item_{mode}_{it['id']}")])
    rows.append([InlineKeyboardButton(
        "➕ Создать позицию",
        callback_data=f"price_new_{mode}_{category}")])
    rows.append([InlineKeyboardButton(
        "🔙 К разделам", callback_data=f"price_section_{mode}")])

    text = (f"*{meta['label']}* — {_mode_label(mode)}\n\n"
            "Нажмите на позицию, чтобы изменить или удалить.")
    if not items:
        text += "\n\n_Пока нет позиций. Создайте первую._"
    await send_menu(update, context, text, InlineKeyboardMarkup(rows))
    return MENU


# ============ КАРТОЧКА ПОЗИЦИИ ============

def _parse_item_data(raw: str):
    """price_item_purchase_15 -> (mode='purchase', pid=15)"""
    rest = raw.replace("price_item_", "", 1)
    parts = rest.split("_", 1)
    if len(parts) == 2 and parts[0] in ("purchase", "sale") and parts[1].isdigit():
        return parts[0], int(parts[1])
    return "sale", int(rest)


async def price_item_view(update, context, mode: str = None, pid: int = None) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    if q and (mode is None or pid is None):
        mode, pid = _parse_item_data(q.data or "")
    if q: await q.answer()

    it = get_price_item(pid)
    if not it:
        await q.message.reply_text("Позиция не найдена."); return MENU
    cat = it["category"]
    meta = PRICE_CATEGORIES.get(cat, {"label": cat})

    text = (
        f"💰 *{md_escape(it['name'])}*\n"
        f"Категория: {meta['label']}\n"
        f"Единица: {it['unit']}\n\n"
        f"📦 Закупка: *{fmt_money(it['purchase_price'])}*\n"
        f"💰 Продажа: *{fmt_money(it['sale_price'])}*\n"
        f"📈 Маржа: *{fmt_money(it['sale_price'] - it['purchase_price'])}*\n"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ Изменить закупку",
                              callback_data=f"price_edit_purchase_{pid}"),
         InlineKeyboardButton("✏️ Изменить продажу",
                              callback_data=f"price_edit_sale_{pid}")],
        [InlineKeyboardButton("🗑 Удалить", callback_data=f"price_del_{mode}_{pid}")],
        [InlineKeyboardButton("🔙 К списку", callback_data=f"price_cat_{mode}_{cat}")],
    ])
    await send_menu(update, context, text, kb)
    return MENU


async def price_delete(update, context) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    raw = (q.data or "")
    # price_del_purchase_15 | price_del_sale_15 | price_del_15
    rest = raw.replace("price_del_", "", 1)
    parts = rest.split("_")
    mode = "sale"
    pid = None
    if len(parts) == 2 and parts[0] in ("purchase", "sale") and parts[1].isdigit():
        mode, pid = parts[0], int(parts[1])
    elif rest.isdigit():
        pid = int(rest)
    if pid is None: return MENU
    it = get_price_item(pid)
    if not it: return MENU
    cat = it["category"]
    delete_price_item(pid)
    log_action(update.effective_user, f"удалил позицию «{it['name']}»", role="admin")
    await q.message.reply_text(f"🗑 Удалено: «{it['name']}».")
    return await price_cat(update, context, mode=mode, category=cat)


# ============ СОЗДАНИЕ ============

async def price_new_start(update, context) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    raw = (q.data or "").replace("price_new_", "", 1)
    parts = raw.split("_", 1)
    if len(parts) == 2 and parts[0] in ("purchase", "sale"):
        mode, cat = parts[0], parts[1]
    else:
        mode, cat = "sale", raw
    if cat not in PRICE_CATEGORIES: return MENU

    context.user_data["price_new_cat"] = cat
    context.user_data["price_new_step"] = "name"
    context.user_data["price_mode"] = mode
    context.user_data["state"] = WAIT_PRICE_NAME
    meta = PRICE_CATEGORIES[cat]
    await q.message.reply_text(
        f"➕ Создание позиции\n\nКатегория: *{meta['label']}*\n"
        f"Единица: {meta['unit']}\n\nВведите название позиции:",
        parse_mode=ParseMode.MARKDOWN)
    return WAIT_PRICE_NAME


async def price_new_name(update, context) -> int:
    if not _is_admin(update): return MENU
    text = (update.message.text or "").strip()
    cat = context.user_data.get("price_new_cat")
    if not cat: return MENU
    if not (1 <= len(text) <= 80):
        await update.message.reply_text("Название 1–80 символов:")
        return WAIT_PRICE_NAME
    context.user_data["price_new_name"] = text
    context.user_data["price_new_step"] = "purchase"
    context.user_data["state"] = WAIT_PRICE_VALUE
    await update.message.reply_text(
        f"Название: *{md_escape(text)}*\n\n"
        f"Введите *закупочную* цену (за 1 {PRICE_CATEGORIES[cat]['unit']}):",
        parse_mode=ParseMode.MARKDOWN)
    return WAIT_PRICE_VALUE


async def price_new_value(update, context) -> int:
    if not _is_admin(update): return MENU
    raw = (update.message.text or "").strip().replace(",", ".")
    try: price = float(raw)
    except ValueError:
        await update.message.reply_text("Введите число:")
        return WAIT_PRICE_VALUE
    if price < 0:
        await update.message.reply_text("Цена не может быть отрицательной:")
        return WAIT_PRICE_VALUE

    step = context.user_data.get("price_new_step")
    cat = context.user_data.get("price_new_cat")
    name = context.user_data.get("price_new_name")
    mode = context.user_data.get("price_mode", "sale")
    if not cat or not name: return MENU
    meta = PRICE_CATEGORIES[cat]

    if step == "purchase":
        context.user_data["price_new_purchase"] = price
        context.user_data["price_new_step"] = "sale"
        await update.message.reply_text(
            f"📦 Закупка: *{fmt_money(price)}*\n\n"
            f"Введите *продажную* цену за 1 {meta['unit']}:",
            parse_mode=ParseMode.MARKDOWN)
        return WAIT_PRICE_VALUE

    if step == "sale":
        purchase = context.user_data.get("price_new_purchase", 0.0)
        try:
            create_price_item(cat, name, meta["unit"], purchase, price)
            log_action(update.effective_user,
                       f"создал «{name}» ({cat}): закуп {purchase}, продажа {price}",
                       role="admin")
            await update.message.reply_text(
                f"✅ Создано:\n*{md_escape(name)}*\n"
                f"📦 Закупка: {fmt_money(purchase)}\n"
                f"💰 Продажа: {fmt_money(price)}\n"
                f"📈 Маржа: {fmt_money(price - purchase)}",
                parse_mode=ParseMode.MARKDOWN)
        except Exception as e:
            if "UNIQUE" in str(e):
                await update.message.reply_text(f"❌ «{name}» уже есть в этой категории.")
            else:
                await update.message.reply_text(f"❌ Ошибка: {e}")
        context.user_data.pop("price_new_cat", None)
        context.user_data.pop("price_new_name", None)
        context.user_data.pop("price_new_step", None)
        context.user_data.pop("price_new_purchase", None)
        context.user_data["state"] = MENU
        return await price_cat(update, context, mode=mode, category=cat)
    return MENU


# ============ РЕДАКТИРОВАНИЕ ============

async def price_edit_start(update, context) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    raw = (q.data or "")
    if raw.startswith("price_edit_purchase_"):
        field = "purchase"
        pid = int(raw.replace("price_edit_purchase_", ""))
    else:
        field = "sale"
        pid = int(raw.replace("price_edit_sale_", ""))
    it = get_price_item(pid)
    if not it: return MENU
    context.user_data["price_edit_id"] = pid
    context.user_data["price_edit_field"] = field
    context.user_data["state"] = WAIT_PRICE_EDIT
    cur = it["purchase_price"] if field == "purchase" else it["sale_price"]
    await q.message.reply_text(
        f"✏️ Новая {'закупочная' if field == 'purchase' else 'продажная'} цена "
        f"для «{md_escape(it['name'])}» (сейчас {fmt_money(cur)}):",
        parse_mode=ParseMode.MARKDOWN)
    return WAIT_PRICE_EDIT


async def price_edit_value(update, context) -> int:
    if not _is_admin(update): return MENU
    pid = context.user_data.pop("price_edit_id", None)
    field = context.user_data.pop("price_edit_field", "sale")
    mode = context.user_data.get("price_mode", "sale")
    if not pid: return MENU
    raw = (update.message.text or "").strip().replace(",", ".")
    try: price = float(raw)
    except ValueError:
        await update.message.reply_text("Введите число:")
        return WAIT_PRICE_EDIT
    if price < 0:
        await update.message.reply_text("Цена не может быть отрицательной:")
        return WAIT_PRICE_EDIT
    it = get_price_item(pid)
    if not it: return MENU
    update_price_item_price(pid, field, price)
    log_action(update.effective_user,
               f"изменил {'закупку' if field == 'purchase' else 'продажу'} "
               f"«{it['name']}» на {price}", role="admin")
    await update.message.reply_text(
        f"✅ Обновлено: *{md_escape(it['name'])}* — {fmt_money(price)}",
        parse_mode=ParseMode.MARKDOWN)
    context.user_data["state"] = MENU
    return await price_cat(update, context, mode=mode, category=it["category"])