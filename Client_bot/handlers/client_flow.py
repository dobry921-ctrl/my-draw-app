import base64
import json
import logging
import zlib

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    KeyboardButton, ReplyKeyboardMarkup, WebAppInfo,
)
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import MENU, TRIAL_DAYS, ADMIN_CHAT_ID, BRAND_PHONE_RAW, BRAND_PHONE, BRAND_NAME
from helpers import (
    get_client, update_client, check_access, start_trial, log_event,
    build_webapp_url, build_restore_url, notify_admin, md_escape, now_str,
    add_client_project, list_client_projects, get_client_project,
    delete_client_project, rename_client_project, count_client_projects,
    format_date_ddmmyyyy, log_action, send_menu, remember_msg,
    admin_chat_url,
)
from drawing import generate_preview_from_payload

logger = logging.getLogger(__name__)

MAX_WEBAPP_DATA_BYTES = 1_000_000
MAX_WEBAPP_DECOMPRESSED_BYTES = 4_000_000


def _decode_compressed_webapp_payload(encoded: str) -> dict:
    """Декодирует сжатый WebApp payload с ограничением размера распаковки."""
    if not isinstance(encoded, str) or len(encoded) > MAX_WEBAPP_DATA_BYTES:
        raise ValueError("Некорректный или слишком большой сжатый payload")
    padded = encoded + "=" * (-len(encoded) % 4)
    compressed = base64.urlsafe_b64decode(padded)
    last_error = None
    for window_bits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            decoder = zlib.decompressobj(window_bits)
            decoded = decoder.decompress(compressed, MAX_WEBAPP_DECOMPRESSED_BYTES + 1)
            if len(decoded) > MAX_WEBAPP_DECOMPRESSED_BYTES or decoder.unconsumed_tail:
                raise ValueError("Распакованный проект превышает допустимый размер")
            decoded += decoder.flush()
            if len(decoded) > MAX_WEBAPP_DECOMPRESSED_BYTES or not decoder.eof:
                raise ValueError("Некорректный или слишком большой сжатый payload")
            payload = json.loads(decoded.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Корень проекта должен быть JSON-объектом")
            return payload
        except zlib.error as exc:
            last_error = exc
    raise ValueError("Не удалось распаковать проект") from last_error


def _admin_back_row():
    return [InlineKeyboardButton("🛡 Вернуться в админку", callback_data="adm_panel")]


def _write_master_row():
    """Кнопка «Написать мастеру» — открывает личный чат с админом."""
    url = admin_chat_url()
    if not url:
        return None
    return [InlineKeyboardButton("✍️ Написать мастеру", url=url)]



# ======================== FAQ ========================

FAQ_ITEMS = [
    {
        "q": "Что такое натяжной потолок?",
        "a": (
            "Это полотно из ПВХ-плёнки или ткани, которое натягивается на специальный "
            "профиль по периметру комнаты. Получается ровная поверхность без штукатурки "
            "и длительного ремонта — монтаж обычно занимает от нескольких часов до одного дня."
        ),
    },
    {
        "q": "Чем отличаются мат, глянец и сатин?",
        "a": (
            "• *Мат* — спокойный ровный свет, почти как покрашенный потолок, скрывает стыки.\n"
            "• *Глянец* — зеркальный эффект, визуально поднимает высоту и «раздвигает» комнату.\n"
            "• *Сатин* — мягкий шелковистый блеск, золотая середина между матом и глянцем."
        ),
    },
    {
        "q": "Сколько служит натяжной потолок?",
        "a": (
            "При правильном монтаже и нормальной эксплуатации — 15–25 лет и больше. "
            "Плёнка не выгорает, не трескается от усадки дома и легко моется."
        ),
    },
    {
        "q": "Безопасно ли для здоровья и детей?",
        "a": (
            "Мы используем сертифицированные материалы. Качественная ПВХ-плёнка не выделяет "
            "вредных веществ при комнатной температуре, не накапливает пыль так, как ткань, "
            "и подходит для детских и спален."
        ),
    },
    {
        "q": "Что будет при затоплении сверху?",
        "a": (
            "Плёнка удерживает воду (десятки литров на м²). Потолок провисает «пузырём», "
            "но спасает ремонт и мебель. Мастер аккуратно сливает воду и при необходимости "
            "подтягивает полотно — часто без полной замены."
        ),
    },
    {
        "q": "Насколько опускается потолок?",
        "a": (
            "Минимальный отступ от базового перекрытия — обычно 3–5 см. Если нужны встроенные "
            "светильники или обход труб/коробов — чуть больше. Точную цифру видно после замера."
        ),
    },
    {
        "q": "Можно ли ставить точечные светильники и люстры?",
        "a": (
            "Да. Под полотном заранее ставятся закладные и термокольца. Можно люстры, споты, "
            "треки и световые линии. В нашем 3D-конструкторе вы сразу расставляете свет "
            "и видите результат."
        ),
    },
    {
        "q": "Какие лампы можно использовать?",
        "a": (
            "Рекомендуем LED с умеренной температурой нагрева. Для встроенных светильников "
            "важно соблюдать мощность и тип, указанные мастером — так полотно не перегреется."
        ),
    },
    {
        "q": "Сколько длится монтаж?",
        "a": (
            "Одна комната средней сложности — чаще всего от 2 до 6 часов в один день. "
            "Большая квартира или сложный свет могут занять больше времени; сроки согласуем заранее."
        ),
    },
    {
        "q": "Нужно ли выносить мебель?",
        "a": (
            "Крупную мебель достаточно отодвинуть от стен. Мелочь и хрупкое лучше убрать. "
            "Мы работаем аккуратно: защищаем пол и стараемся оставить минимум пыли."
        ),
    },
    {
        "q": "Пахнет ли потолок после установки?",
        "a": (
            "Возможен лёгкий технический запах в первые дни — он быстро выветривается "
            "при проветривании. У сертифицированной плёнки он слабый и не должен быть резким."
        ),
    },
    {
        "q": "Можно ли мыть натяжной потолок?",
        "a": (
            "Да. Мягкая ткань или губка, тёплая вода, нейтральное средство без абразива "
            "и растворителей. Глянец протирают без круговых «разводов», мат — ещё проще в уходе."
        ),
    },
    {
        "q": "Подходит ли для ванной и кухни?",
        "a": (
            "Да. ПВХ не боится влаги и пара, не плесневеет как обычная штукатурка. "
            "На кухне удобно протирать от лёгкого налёта; в ванной часто выбирают влагостойкий свет."
        ),
    },
    {
        "q": "Что такое теневой и парящий профиль?",
        "a": (
            "• *Теневой* — аккуратная технологическая «тень» у стены без пластиковой заглушки.\n"
            "• *Парящий* — подсветка по периметру, потолок визуально «парит» в воздухе.\n"
            "В смете это отдельные позиции профиля — можно выбрать под интерьер."
        ),
    },
    {
        "q": "Можно ли сделать потолок с фотопечатью?",
        "a": (
            "Да: небо, геометрия, логотип, арт. Печать наносится на полотно до монтажа. "
            "Важно хорошее разрешение макета — обсудим при расчёте."
        ),
    },
    {
        "q": "Как считается цена?",
        "a": (
            "От площади полотна, типа плёнки, профиля, количества углов, обходов и света. "
            "В боте можно начертить комнату в 3D и отправить на расчёт — получите смету "
            "по вашему чертежу, без «средней цены с рекламы»."
        ),
    },
    {
        "q": "Нужен ли идеально ровный базовый потолок?",
        "a": (
            "Нет. Натяжной потолок как раз скрывает трещины, перепады и старую отделку. "
            "Главное — возможность закрепить профиль по периметру."
        ),
    },
    {
        "q": "Что если полотно повредили?",
        "a": (
            "Небольшие проколы иногда ремонтируют или маскируют (например, светильником). "
            "Крупный порез чаще требует замены полотна; профиль при этом обычно остаётся. "
            "Свяжитесь с нами — подскажем лучший вариант."
        ),
    },
    {
        "q": "Делаете ли гарантию?",
        "a": (
            "Да: на материалы и монтаж. Срок и условия фиксируем при заказе. "
            "Мы работаем своими бригадами и отвечаем за результат."
        ),
    },
    {
        "q": "Как начать прямо в этом боте?",
        "a": (
            "Нажмите *«🎨 Открыть конструктор 3D»* внизу экрана "
            "(кнопка всегда под рукой). Нарисуйте комнату, расставьте свет, "
            "сохраните проект и при желании сразу запросите расчёт или вызовите мастера."
        ),
    },
]


async def show_faq(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Раздел FAQ для клиента — вопросы и ответы про натяжные потолки."""
    q = update.callback_query
    if q:
        try:
            await q.answer()
        except Exception:
            pass
    lines = [
        "❓ *Часто задаваемые вопросы*",
        "",
        f"_{BRAND_NAME}: кратко о натяжных потолках._",
        "",
    ]
    for i, item in enumerate(FAQ_ITEMS, 1):
        lines.append(f"*{i}. {item['q']}*")
        lines.append(item["a"])
        lines.append("")
    lines.append(f"📞 Остались вопросы — {BRAND_PHONE}")
    kb_rows = [
        [InlineKeyboardButton("🎨 Открыть конструктор 3D", callback_data="client_start")],
        [InlineKeyboardButton("📞 Вызвать мастера", callback_data="lead_start_visit")],
        [InlineKeyboardButton("🏠 В меню", callback_data="main_menu")],
    ]
    if update.effective_user and update.effective_user.id == ADMIN_CHAT_ID:
        kb_rows.append(_admin_back_row())
    text_out = "\n".join(lines)
    # Telegram limit ~4096; режем аккуратно по блокам, если вдруг разрастётся
    if len(text_out) > 4000:
        # Отправляем двумя сообщениями
        mid = len(FAQ_ITEMS) // 2
        part1 = [
            "❓ *Часто задаваемые вопросы* (1/2)",
            "",
        ]
        for i, item in enumerate(FAQ_ITEMS[:mid], 1):
            part1.append(f"*{i}. {item['q']}*")
            part1.append(item["a"])
            part1.append("")
        part2 = [
            "❓ *Часто задаваемые вопросы* (2/2)",
            "",
        ]
        for i, item in enumerate(FAQ_ITEMS[mid:], mid + 1):
            part2.append(f"*{i}. {item['q']}*")
            part2.append(item["a"])
            part2.append("")
        part2.append(f"📞 Остались вопросы — {BRAND_PHONE}")
        target = q.message if q else update.effective_message
        await send_menu(update, context, "\n".join(part1), None)
        await send_menu(update, context, "\n".join(part2), InlineKeyboardMarkup(kb_rows))
        return MENU
    await send_menu(update, context, text_out, InlineKeyboardMarkup(kb_rows))
    return MENU


async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE,
                         is_new: bool = False) -> int:
    uid = update.effective_user.id
    is_admin = (uid == ADMIN_CHAT_ID)
    client = get_client(uid) or {}
    access = check_access(uid)
    projects_n = count_client_projects(uid)
    status = access["status"]

    if status in ("lead", "customer"):
        name = client.get("name") or "—"
        phone = client.get("phone") or "—"
        address = client.get("address") or "—"
        text = (
            f"🏠 *{BRAND_NAME}*\n\n"
            "✅ Заявка принята. Мастер свяжется с вами в ближайшее время.\n\n"
            f"👤 {md_escape(name)}\n📞 {md_escape(phone)}\n🏠 {md_escape(address)}"
        )
        if projects_n:
            text += f"\n\n📐 Ваших проектов: *{projects_n}*"
    elif status == "expired":
        text = (
            f"🏠 *{BRAND_NAME}*\n\n"
            "🔒 Бесплатный доступ к редактированию закончился.\n"
            "Проекты сохранены — их можно открыть и показать мастеру.\n\n"
            "Вызовите мастера на бесплатный замер: он уточнит размеры "
            "и даст точную смету на месте."
        )
        if projects_n:
            text += f"\n\n📐 Ваших проектов: *{projects_n}*"
    elif access["is_readonly"]:
        text = (
            f"🏠 *{BRAND_NAME}*\n\n"
            f"⏳ Осталось *{access['days_left']} дн.* бесплатного доступа.\n\n"
            "Можно смотреть и править проекты. "
            "Чтобы зафиксировать цену — отправьте чертёж на расчёт или вызовите мастера."
        )
        if projects_n:
            text += f"\n\n📐 Ваших проектов: *{projects_n}*"
    elif status == "trial":
        text = (
            f"🏠 *{BRAND_NAME}*\n\n"
            f"✅ Бесплатный доступ: ещё *{access['days_left']} дн.*\n"
            f"📐 Ваших проектов: *{projects_n}*\n\n"
            "Нарисуйте комнату в 3D и отправьте мастеру — "
            "получите смету по вашему чертежу, без «средней цены с рекламы»."
        )
    elif is_new:
        text = (
            f"🏗 *{BRAND_NAME}* — натяжные потолки\n\n"
            "Покажите, как будет выглядеть *ваш* потолок — бесплатно за 5 минут.\n\n"
            "1️⃣ Рисуете комнату в 3D\n"
            "2️⃣ Расставляете свет и выбираете плёнку\n"
            "3️⃣ Отправляете мастеру → получаете расчёт\n\n"
            f"🎁 Доступно *{TRIAL_DAYS} дней* бесплатно.\n"
            f"📞 {BRAND_PHONE}"
        )
    else:
        text = (
            f"🏠 *{BRAND_NAME}*\n\n"
            f"🎁 Доступно *{TRIAL_DAYS} дней* бесплатно.\n\n"
            "Нарисуйте потолок в 3D и отправьте мастеру на расчёт — "
            "или сразу вызовите на замер."
        )

    rows = []
    if status in ("lead", "customer"):
        if projects_n:
            rows.append([InlineKeyboardButton(f"🏠 Мои проекты ({projects_n})",
                                               callback_data="client_projects")])
        if projects_n == 0:
            rows.append([InlineKeyboardButton("🎨 Показать мой потолок в 3D",
                                               callback_data="client_start")])
        rows.append([InlineKeyboardButton(
            "📞 Позвонить мастеру",
            callback_data="client_call_master",
        )])
        rows.append([InlineKeyboardButton(
            "📝 Ещё одна заявка на замер",
            callback_data="lead_start_visit",
        )])
    elif status == "expired":
        if projects_n:
            rows.append([InlineKeyboardButton(f"🏠 Мои проекты ({projects_n})",
                                               callback_data="client_projects")])
        rows.append([InlineKeyboardButton("📞 Вызвать мастера на замер",
                                           callback_data="lead_start_visit")])
    elif access["is_readonly"]:
        if projects_n:
            rows.append([InlineKeyboardButton(f"🏠 Мои проекты ({projects_n})",
                                               callback_data="client_projects")])
        rows.append([InlineKeyboardButton("💰 Получить расчёт от мастера",
                                           callback_data="lead_start_calc")])
        rows.append([InlineKeyboardButton("📞 Вызвать мастера на замер",
                                           callback_data="lead_start_visit")])
    elif status == "trial":
        rows.append([InlineKeyboardButton("🎨 Показать мой потолок в 3D",
                                           callback_data="client_start")])
        if projects_n:
            rows.append([InlineKeyboardButton(f"🏠 Мои проекты ({projects_n})",
                                               callback_data="client_projects")])
            rows.append([InlineKeyboardButton("💰 Получить расчёт от мастера",
                                               callback_data="lead_start_calc")])
        rows.append([InlineKeyboardButton("📞 Вызвать мастера на замер",
                                           callback_data="lead_start_visit")])
    else:
        # Новый клиент и «new» без триала — одна главная кнопка
        rows.append([InlineKeyboardButton("🎨 Показать мой потолок в 3D",
                                           callback_data="client_start")])
        rows.append([InlineKeyboardButton("📞 Сразу вызвать мастера",
                                           callback_data="lead_start_visit")])

    # Вторичные действия — не отвлекают от главного CTA
    rows.append([
        InlineKeyboardButton("❓ Как это работает", callback_data="client_how"),
        InlineKeyboardButton("❓ FAQ", callback_data="client_faq"),
    ])
    rows.append([InlineKeyboardButton("📷 Фото объекта", callback_data="client_photo")])

    # Кнопка «Написать мастеру» — открывает чат с админом
    wm = _write_master_row()
    if wm:
        rows.append(wm)

    if is_admin:
        rows.append(_admin_back_row())

    kb = InlineKeyboardMarkup(rows)
    if update.callback_query:
        try: await update.callback_query.answer()
        except Exception: pass
    await send_menu(update, context, text, kb)
    context.user_data["state"] = MENU
    return MENU


async def open_constructor(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Открыть конструктор из inline-кнопки. Reply «Открыть конструктор 3D» — WebApp сразу."""
    query = update.callback_query
    if query:
        try:
            await query.answer()
        except Exception:
            pass
        uid = query.from_user.id
        msg_target = query.message
        chat_id = query.message.chat_id
    else:
        uid = update.effective_user.id
        msg_target = update.effective_message
        chat_id = update.effective_chat.id if update.effective_chat else None

    access = check_access(uid)
    if access["status"] == "new":
        start_trial(uid)
        log_event(uid, "trial_started")
        access = check_access(uid)

    from helpers import cleanup_bot_msgs, menu_reply_keyboard, build_webapp_url as _bwu
    if chat_id:
        await cleanup_bot_msgs(context, chat_id)

    if access["can_edit"]:
        web_url = ""
        try:
            web_url = _bwu(open3d=False) or ""
        except Exception:
            web_url = ""
        if not web_url:
            await msg_target.reply_text(
                "⚠️ Конструктор 3D временно недоступен (не настроен WEBAPP_URL).\n"
                "Напишите мастеру или попробуйте позже."
            )
            logger.error("open_constructor: WEBAPP_URL пустой")
            return MENU
        rk = menu_reply_keyboard()
        msg = await msg_target.reply_text(
            f"🎨 *Конструктор {BRAND_NAME}*\n\n"
            "Нажмите *«🎨 Открыть конструктор 3D»* внизу экрана.\n\n"
            "Что делать внутри:\n"
            "1️⃣ Тапните углы комнаты\n"
            "2️⃣ Введите размеры сторон\n"
            "3️⃣ Выберите плёнку и расставьте свет\n"
            "4️⃣ Нажмите *«Отправить проект мастеру»*\n\n"
            "Мастер посчитает стоимость по вашему чертежу.",
            reply_markup=rk,
            parse_mode=ParseMode.MARKDOWN,
        )
        remember_msg(context, msg, is_rk=True)
        log_event(uid, "project_opened")
        log_action(update.effective_user, "открыл конструктор")
    else:
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("📞 Вызвать мастера", callback_data="lead_start_visit")],
            [InlineKeyboardButton("👁 Мои проекты", callback_data="client_projects")],
        ])
        msg = await msg_target.reply_text(
            "🔒 Бесплатный доступ к редактированию закончился.\n"
            "Можно открыть сохранённые проекты или сразу вызвать мастера на замер.",
            reply_markup=kb,
        )
        remember_msg(context, msg)
        try:
            rk_msg = await msg_target.reply_text(
                "📋 Внизу: «🎨 Открыть конструктор 3D» и «🏠 Меню».",
                reply_markup=menu_reply_keyboard(),
            )
            remember_msg(context, rk_msg, is_rk=True)
        except Exception:
            pass
    return MENU


async def show_my_projects(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    projects = list_client_projects(uid)
    is_admin = (uid == ADMIN_CHAT_ID)

    if not projects:
        kb_rows = [[InlineKeyboardButton("🎨 Построить первый", callback_data="client_start")]]
        if is_admin: kb_rows.append(_admin_back_row())
        else: kb_rows.append([InlineKeyboardButton("🏠 В меню", callback_data="main_menu")])
        await send_menu(update, context,
            "🏠 *Мои проекты*\n\nПока ни одного.\n"
            "Постройте свою комнату в 3D — она появится здесь.",
            InlineKeyboardMarkup(kb_rows))
        return MENU

    kb_rows = []
    for p in projects:
        rooms = p.get("rooms_count") or 1
        rooms_word = "комната" if rooms == 1 else ("комнаты" if rooms in (2, 3, 4) else "комнат")
        when = format_date_ddmmyyyy(p.get("created_at"))
        name = (p.get("name") or f"Проект {p['id']}")[:30]
        label = f"📐 {name} · {rooms} {rooms_word} · {when}"
        kb_rows.append([InlineKeyboardButton(label, callback_data=f"client_project_{p['id']}")])
    kb_rows.append([InlineKeyboardButton("➕ Построить ещё комнату", callback_data="client_start")])
    kb_rows.append([InlineKeyboardButton("💰 Рассчитать стоимость по 3D",
                                           callback_data="lead_start_calc")])
    kb_rows.append([InlineKeyboardButton("📞 Вызвать мастера", callback_data="lead_start_visit")])
    if is_admin: kb_rows.append(_admin_back_row())
    else: kb_rows.append([InlineKeyboardButton("🏠 В меню", callback_data="main_menu")])

    await send_menu(update, context,
        f"🏠 *Мои проекты* ({len(projects)})\n\n"
        "Каждый проект — это одна сессия в конструкторе. "
        "Можно открыть, посмотреть в 3D, переименовать или удалить.",
        InlineKeyboardMarkup(kb_rows))
    return MENU


async def show_one_project(update: Update, context: ContextTypes.DEFAULT_TYPE,
                           pid: int = None) -> int:
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    if pid is None:
        try: pid = int((query.data or "").replace("client_project_", ""))
        except (ValueError, TypeError):
            await query.message.reply_text("Ошибка проекта."); return MENU
    p = get_client_project(pid, tg_id=uid)
    if not p:
        await query.message.reply_text("Проект не найден."); return MENU
    rooms = p.get("rooms_count") or 1
    fixtures = p.get("fixtures_count") or 0
    rooms_word = "комната" if rooms == 1 else ("комнаты" if rooms in (2, 3, 4) else "комнат")
    when = format_date_ddmmyyyy(p.get("created_at"))
    text = (f"📐 *{md_escape(p.get('name') or 'Проект')}*\n\n"
            f"🏠 Комнат: *{rooms}* ({rooms_word})\n"
            f"💡 Элементов света: *{fixtures}*\n"
            f"📅 Создан: {when}")
    kb_rows = [
        [InlineKeyboardButton("🏛 Открыть в 3D", callback_data=f"client_p3d_{pid}")],
        [InlineKeyboardButton("✏️ Открыть и править", callback_data=f"client_edit_{pid}")],
        [InlineKeyboardButton("💰 На расчёт мастеру", callback_data=f"calc_send_{pid}")],
        [InlineKeyboardButton("✏️ Переименовать", callback_data=f"client_ren_{pid}")],
        [InlineKeyboardButton("🗑 Удалить", callback_data=f"client_del_{pid}")],
        [InlineKeyboardButton("🔙 К проектам", callback_data="client_projects")]]
    if uid == ADMIN_CHAT_ID: kb_rows.append(_admin_back_row())
    await send_menu(update, context, text, InlineKeyboardMarkup(kb_rows))
    return MENU


async def open_project_in_3d(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    try: pid = int((query.data or "").replace("client_p3d_", ""))
    except (ValueError, TypeError): return MENU
    p = get_client_project(pid, tg_id=uid)
    if not p:
        await query.message.reply_text("Проект не найден."); return MENU
    from helpers import cleanup_bot_msgs
    await cleanup_bot_msgs(context, query.message.chat_id)
    url = build_restore_url(p["project_json"], open3d=True)
    from helpers import menu_reply_keyboard, MENU_BTN
    rk = ReplyKeyboardMarkup(
        [
            [KeyboardButton("🏛 Открыть 3D", web_app=WebAppInfo(url=url))],
            [KeyboardButton("🎨 Открыть конструктор 3D", web_app=WebAppInfo(url=build_webapp_url(open3d=False)))],
            [KeyboardButton(MENU_BTN)],
        ],
        resize_keyboard=True, is_persistent=True)
    msg = await query.message.reply_text(
        f"Проект: *{md_escape(p.get('name') or '')}*\n"
        "Нажмите кнопку «🏛 Открыть 3D» внизу 👇",
        reply_markup=rk, parse_mode=ParseMode.MARKDOWN)
    remember_msg(context, msg, is_rk=True)
    log_event(uid, "view_3d", {"pid": pid})
    return MENU


async def edit_project(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    try: pid = int((query.data or "").replace("client_edit_", ""))
    except (ValueError, TypeError): return MENU
    access = check_access(uid)
    if not access["can_edit"]:
        await query.message.reply_text(
            "🔒 Редактирование недоступно. Вызовите мастера.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📞 Вызвать мастера",
                                       callback_data="lead_start_visit")]]))
        return MENU
    p = get_client_project(pid, tg_id=uid)
    if not p:
        await query.message.reply_text("Проект не найден."); return MENU
    from helpers import cleanup_bot_msgs
    await cleanup_bot_msgs(context, query.message.chat_id)
    context.user_data["editing_project_id"] = pid
    url = build_restore_url(p["project_json"], open3d=False)
    from helpers import MENU_BTN
    rk = ReplyKeyboardMarkup(
        [
            [KeyboardButton("✏️ Открыть проект", web_app=WebAppInfo(url=url))],
            [KeyboardButton("🎨 Открыть конструктор 3D", web_app=WebAppInfo(url=build_webapp_url(open3d=False)))],
            [KeyboardButton(MENU_BTN)],
        ],
        resize_keyboard=True, is_persistent=True)
    msg = await query.message.reply_text(
        f"Проект: *{md_escape(p.get('name') or '')}*\n\n"
        "После правок нажмите *«Отправить проект мастеру»* — "
        "изменения *перезапишут* этот проект (версия +1).",
        reply_markup=rk, parse_mode=ParseMode.MARKDOWN)
    remember_msg(context, msg, is_rk=True)
    log_event(uid, "project_view", {"pid": pid})
    return MENU


async def ask_rename(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    try: pid = int((query.data or "").replace("client_ren_", ""))
    except (ValueError, TypeError): return MENU
    p = get_client_project(pid, tg_id=uid)
    if not p:
        await query.message.reply_text("Проект не найден."); return MENU
    context.user_data["renaming_pid"] = pid
    context.user_data["state"] = "WAIT_RENAME"
    from helpers import cleanup_bot_msgs
    await cleanup_bot_msgs(context, query.message.chat_id)
    msg = await query.message.reply_text(
        f"Введите новое название для «{md_escape(p.get('name') or '')}» (2–60 символов):",
        parse_mode=ParseMode.MARKDOWN)
    remember_msg(context, msg)
    return MENU


async def receive_rename(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    pid = context.user_data.get("renaming_pid")
    if not pid: return MENU
    text = (update.message.text or "").strip()
    if not (2 <= len(text) <= 60):
        await update.message.reply_text("Введите название (2–60 символов):")
        return MENU
    uid = update.effective_user.id
    if rename_client_project(pid, uid, text):
        await update.message.reply_text(f"✅ Проект переименован в «{md_escape(text)}».",
                                        parse_mode=ParseMode.MARKDOWN)
    else:
        await update.message.reply_text("Не удалось переименовать.")
    context.user_data.pop("renaming_pid", None)
    context.user_data["state"] = MENU
    return MENU


async def ask_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    try: pid = int((query.data or "").replace("client_del_", ""))
    except (ValueError, TypeError): return MENU
    p = get_client_project(pid, tg_id=uid)
    if not p:
        await query.message.reply_text("Проект не найден."); return MENU
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🗑 Да, удалить", callback_data=f"client_delok_{pid}")],
        [InlineKeyboardButton("↩️ Отмена", callback_data=f"client_project_{pid}")]])
    await send_menu(update, context,
        f"Удалить проект «{md_escape(p.get('name') or '')}»?\n\nЭто действие нельзя отменить.", kb)
    return MENU


async def do_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    try: pid = int((query.data or "").replace("client_delok_", ""))
    except (ValueError, TypeError): return MENU
    delete_client_project(pid, uid)
    return await show_my_projects(update, context)


async def examples(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    text = (
        f"💡 *Примеры работ — {BRAND_NAME}*\n\n"
        "Матовые, глянцевые и сатиновые потолки, световые линии, "
        "парящий профиль, точечный свет.\n\n"
        "Самый точный «пример» — *ваш* чертёж в 3D: "
        "нарисуйте комнату и сразу получите расчёт от мастера."
    )
    kb_rows = [
        [InlineKeyboardButton("🎨 Показать мой потолок в 3D", callback_data="client_start")],
        [InlineKeyboardButton("📞 Вызвать мастера", callback_data="lead_start_visit")],
        [InlineKeyboardButton("🏠 Назад", callback_data="main_menu")]]
    wm = _write_master_row()
    if wm: kb_rows.insert(2, wm)
    if update.effective_user.id == ADMIN_CHAT_ID: kb_rows.append(_admin_back_row())
    await send_menu(update, context, text, InlineKeyboardMarkup(kb_rows))
    return MENU


async def how(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    text = (
        f"❓ *Как это работает — {BRAND_NAME}*\n\n"
        "Цель простая: вы видите свой потолок, мастер считает по вашему чертежу.\n\n"
        "1️⃣ Нажмите *«Показать мой потолок в 3D»* (кнопка всегда внизу).\n\n"
        "2️⃣ Тапните углы комнаты и введите размеры сторон.\n\n"
        "3️⃣ Выберите плёнку, расставьте свет — смотрите в 3D.\n\n"
        "4️⃣ Нажмите *«Отправить проект мастеру»*.\n\n"
        "5️⃣ Получите расчёт или вызовите мастера на бесплатный замер.\n\n"
        f"📞 {BRAND_PHONE}"
    )
    kb_rows = [
        [InlineKeyboardButton("🎨 Показать мой потолок в 3D", callback_data="client_start")],
        [InlineKeyboardButton("📞 Вызвать мастера", callback_data="lead_start_visit")],
        [InlineKeyboardButton("🏠 Назад", callback_data="main_menu")]]
    if update.effective_user.id == ADMIN_CHAT_ID: kb_rows.append(_admin_back_row())
    await send_menu(update, context, text, InlineKeyboardMarkup(kb_rows))
    return MENU


async def snooze(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    from datetime import datetime, timedelta
    until = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    update_client(uid, snooze_until=until)
    log_event(uid, "snooze_set")
    await send_menu(update, context, "Ок, больше не будем напоминать 30 дней.",
                    InlineKeyboardMarkup([
                        [InlineKeyboardButton("🏠 Назад", callback_data="main_menu")]]))
    return MENU




async def call_master(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Telegram не поддерживает tel: в inline-кнопках — шлём контакт (тап = звонок)."""
    q = update.callback_query
    if q:
        try:
            await q.answer()
        except Exception:
            pass
        chat_id = q.message.chat_id
        msg = q.message
    else:
        msg = update.effective_message
        chat_id = msg.chat_id if msg else None
    if not chat_id:
        return MENU
    from config import BRAND_NAME as _bn
    phone = (BRAND_PHONE_RAW or "").strip() or "+375291945761"
    if not phone.startswith("+"):
        phone = "+" + phone.lstrip("+")
    phone_disp = BRAND_PHONE or phone
    try:
        await context.bot.send_contact(
            chat_id=chat_id,
            phone_number=phone,
            first_name=f"{_bn} мастер",
        )
    except Exception as e:
        logger.warning("send_contact: %s", e)
    try:
        await msg.reply_text(
            f"📞 Нажмите на контакт выше, чтобы позвонить,\n"
            f"или наберите: `{phone_disp}`",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception:
        await msg.reply_text(f"📞 Наберите: {phone_disp}")
    log_action(update.effective_user, "запросил звонок мастеру")
    return MENU



async def web_app_data(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not update.effective_message or not update.effective_message.web_app_data:
        return MENU
    raw = update.effective_message.web_app_data.data
    if not isinstance(raw, str) or len(raw) > MAX_WEBAPP_DATA_BYTES:
        logger.warning("web_app_data: payload too large or invalid")
        return MENU
    logger.info("web_app_data: %s байт", len(raw))
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        logger.error("web_app_data: не JSON")
        return MENU
    if not isinstance(payload, dict):
        logger.warning("web_app_data: корень payload не объект")
        return MENU

    if payload.get("type") == "drawing_set_z" and payload.get("z"):
        try:
            payload = _decode_compressed_webapp_payload(payload["z"])
        except Exception as e:
            logger.warning("web_app_data: compressed payload rejected: %s", e)
            return MENU

    if payload.get("type") != "drawing_set":
        logger.info("web_app_data: тип %s — игнорируем", payload.get("type")); return MENU

    uid = update.effective_user.id
    from rate_limit import allow, seconds_left
    from config import RATE_SAVE_PROJECT_SEC
    if not allow(f"save_project:{uid}", RATE_SAVE_PROJECT_SEC):
        left = int(seconds_left(f"save_project:{uid}", RATE_SAVE_PROJECT_SEC)) + 1
        await update.message.reply_text(
            f"⏳ Подождите {left} сек. перед следующим сохранением.")
        return MENU
    access = check_access(uid)
    if access["status"] == "new":
        start_trial(uid)
        log_event(uid, "trial_started")
        access = check_access(uid)
    if not access["can_edit"]:
        await update.message.reply_text(
            "🔒 Доступ к редактированию закончился.\n"
            "Вызовите мастера — он замерит бесплатно.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📞 Вызвать мастера",
                                       callback_data="lead_start_visit")]]))
        return MENU

    ceilings = payload.get("ceilings") or []
    if not ceilings:
        await update.message.reply_text("Проект пустой."); return MENU

    from project_normalize import normalize_project_payload, validate_project
    payload = normalize_project_payload(payload)
    warns = validate_project(payload)
    if warns:
        logger.warning("project validate uid=%s: %s", uid, warns)
    project_json = json.dumps(payload, ensure_ascii=False)
    # если пришёл edit_pid — обновляем на месте
    edit_pid = context.user_data.pop("editing_project_id", None)
    if edit_pid:
        from helpers import update_client_project_json
        if update_client_project_json(int(edit_pid), uid, project_json):
            pid = int(edit_pid)
        else:
            pid = add_client_project(uid, project_json)
    else:
        pid = add_client_project(uid, project_json)
    log_action(update.effective_user,
               f"сохранил проект #{pid} ({len(ceilings)} комнат)",
               role="client" if uid != ADMIN_CHAT_ID else "admin")

    from helpers import cleanup_bot_msgs
    await cleanup_bot_msgs(context, update.effective_chat.id)

    img = None
    try: img = generate_preview_from_payload(payload)
    except Exception as e: logger.warning("preview: %s", e)

    total_projects = count_client_projects(uid)
    estimate_line = ""
    try:
        from helpers import calculate_project_cost, fmt_money
        calc = calculate_project_cost(project_json, mode="sale")
        if calc.get("total"):
            estimate_line = (
                f"\n💵 *Ориентировочно:* ~{fmt_money(calc['total'])} BYN "
                f"(без скидки, по текущему прайсу)\n"
            )
    except Exception as e:
        logger.warning("estimate: %s", e)
    text = (
        f"✅ *Проект сохранён — {BRAND_NAME}*\n\n"
        f"📐 Комнат: *{len(ceilings)}* · всего проектов: *{total_projects}*\n"
        f"{estimate_line}\n"
        "Следующий шаг — *получить расчёт от мастера* по этому чертежу.\n"
        "Точную сумму и комплектацию подтвердим после проверки."
    )
    kb_rows = [
        [InlineKeyboardButton("💰 Получить расчёт от мастера",
                               callback_data=f"calc_send_{pid}")],
        [InlineKeyboardButton("📞 Вызвать на бесплатный замер",
                               callback_data="lead_start_visit")],
        [InlineKeyboardButton(f"🏠 Мои проекты ({total_projects})",
                               callback_data="client_projects")],
        [InlineKeyboardButton("🏠 В меню", callback_data="main_menu")]]
    if uid == ADMIN_CHAT_ID: kb_rows.append(_admin_back_row())
    kb = InlineKeyboardMarkup(kb_rows)

    if img:
        msg = await update.message.reply_photo(photo=img, caption=text,
                                               reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    else:
        msg = await update.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    remember_msg(context, msg)

    client = get_client(uid) or {}
    await notify_admin(
        context.bot,
        f"📐 *Клиент сохранил проект* (#{pid})\n\n"
        f"🆔 `{uid}` · @{update.effective_user.username or '—'}\n"
        f"🏠 Комнат: {len(ceilings)}\n"
        f"📊 Всего проектов у клиента: {total_projects}\n"
        f"📍 Источник: {client.get('source') or 'direct'}\n"
        f"🕐 {now_str()}")
    return MENU