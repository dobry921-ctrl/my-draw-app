import os
from datetime import datetime, date
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

load_dotenv()

def _require_env(name: str) -> str:
    val = os.environ.get(name)
    if not val:
        raise RuntimeError(
            f"Не задана переменная окружения {name}. "
            f"Создайте .env или export {name}=..."
        )
    return val

BOT_TOKEN = _require_env("BOT_TOKEN")
ADMIN_CHAT_ID = int(_require_env("ADMIN_CHAT_ID"))
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "").lstrip("@")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "")
WEBAPP_URL = os.environ.get("WEBAPP_URL", "")

# Приоритет: явный DB_PATH из .env. Для старых установок сохраняем
# существующую client_bot.db, чтобы обновление не запускало пустую базу.
if os.environ.get("DB_PATH"):
    DB_PATH = os.environ["DB_PATH"]
elif os.path.isfile("client_bot.db") and not os.path.isfile(os.path.join("data", "client_bot.db")):
    DB_PATH = "client_bot.db"
else:
    DB_PATH = os.path.join("data", "client_bot.db")
LOG_FILE = os.environ.get("LOG_FILE", "logs/bot.log")
BACKUP_DIR = os.environ.get("BACKUP_DIR", "backups")

TRIAL_DAYS = int(os.environ.get("TRIAL_DAYS", "5"))
TRIAL_READONLY_DAYS = int(os.environ.get("TRIAL_READONLY_DAYS", "2"))

TIMEZONE = os.environ.get("TIMEZONE", "Europe/Minsk")


def local_now() -> datetime:
    """Current timezone-aware local datetime used by business workflows."""
    return datetime.now(ZoneInfo(TIMEZONE))


def local_today() -> date:
    """Current local calendar date (not the host machine's date)."""
    return local_now().date()


DAILY_REPORT_HOUR = int(os.environ.get("DAILY_REPORT_HOUR", "21"))
MORNING_REPORT = os.environ.get("MORNING_REPORT", "0") == "1"

FOLLOWUP_DAYS = [1, 3, 7, 14, 30]
FOLLOWUP_MAX = 5

HOT_CLIENT_MIN_PROJECTS = int(os.environ.get("HOT_CLIENT_MIN_PROJECTS", "2"))
HOT_CLIENT_NOTIFY_HOUR = int(os.environ.get("HOT_CLIENT_NOTIFY_HOUR", "10"))

# Напоминания по «зависшим» заявкам (часы без движения)
LEAD_STALE_HOURS = int(os.environ.get("LEAD_STALE_HOURS", "24"))
LEAD_REMINDER_HOUR = int(os.environ.get("LEAD_REMINDER_HOUR", "12"))

# Календарь: сколько монтажей можно в один будний день
INSTALL_DAY_CAPACITY = int(os.environ.get("INSTALL_DAY_CAPACITY", "2"))

# Слоты монтажа (фиксированное время для клиента)
INSTALL_SLOTS = ("09:00", "14:00")
INSTALL_SLOT_LABELS = {
    "09:00": "09:00",
    "14:00": "14:00",
    # совместимость со старыми значениями в БД
    "morning": "09:00",
    "day": "14:00",
    "evening": "14:00",
}

# Rate limits
RATE_SAVE_PROJECT_SEC = 30          # мин. интервал между сохранениями проекта
RATE_BROADCAST_PER_SEC = 25         # сообщений в секунду при рассылке (Telegram ~30)
RATE_FOLLOWUP_PER_RUN = 40

QR_PREFIX = "qr_"
LINK_PREFIX = "src_"
OFFER_PREFIX = "offer_"

# Бренд
BRAND_NAME = "APEX"
BRAND_PHONE = "+375 29 194-57-61"
BRAND_PHONE_RAW = "+375291945761"
BRAND_SLOGAN = "НАТЯЖНЫЕ ПОТОЛКИ"

# Категории прайса
PRICE_CAT_PROFILE = "profile"
PRICE_CAT_FILM = "film"
PRICE_CAT_CORNICE = "cornice"
PRICE_CAT_LIGHTING = "lighting"

PRICE_CATEGORIES = {
    PRICE_CAT_FILM:     {"label": "🎞 Плёнки (м²)",        "unit": "м²"},
    PRICE_CAT_PROFILE:  {"label": "📐 Профили (пог.м)",    "unit": "пог.м"},
    PRICE_CAT_CORNICE:  {"label": "🪟 Карнизы (пог.м)",    "unit": "пог.м"},
    PRICE_CAT_LIGHTING: {"label": "💡 Освещение",          "unit": "шт"},
}

# Воронка статусов заявок/заказов
LEAD_NEW = "new"
LEAD_CONTACTED = "contacted"
LEAD_CALLBACK = "callback"          # перезвонить
LEAD_POSTPONED = "postponed"
LEAD_KP_SENT = "kp_sent"            # КП отправлено (дубль по kp_sent_at, но явный статус)
LEAD_ACCEPTED = "accepted"
LEAD_PREPAY = "prepay"              # предоплата получена
LEAD_SCHEDULED = "scheduled"
LEAD_DONE = "done"
LEAD_REJECTED = "rejected"

LEAD_STATUS_LABELS = {
    LEAD_NEW:       "🆕 Новая",
    LEAD_CONTACTED: "📞 Связались",
    LEAD_CALLBACK:  "🔁 Перезвонить",
    LEAD_POSTPONED: "⏸ Отложено",
    LEAD_KP_SENT:   "📄 КП отправлено",
    LEAD_ACCEPTED:  "🤝 Согласовал цену",
    LEAD_PREPAY:    "💳 Предоплата",
    LEAD_SCHEDULED: "🔧 В работу (дата выбрана)",
    LEAD_DONE:      "✅ Выполнено",
    LEAD_REJECTED:  "❌ Отказ",
}

# Группы для канбана
FUNNEL_GROUPS = {
    "inbox": {
        "title": "📥 Входящие",
        "statuses": (LEAD_NEW, LEAD_CONTACTED, LEAD_CALLBACK, LEAD_POSTPONED),
    },
    "sales": {
        "title": "💼 Продажи",
        "statuses": (LEAD_KP_SENT, LEAD_ACCEPTED, LEAD_PREPAY),
    },
    "work": {
        "title": "🔧 Монтаж",
        "statuses": (LEAD_SCHEDULED,),
    },
    "done": {
        "title": "✅ Закрыто",
        "statuses": (LEAD_DONE, LEAD_REJECTED),
    },
}

MAX_OBJECT_PHOTOS = 5
# Шаблоны сообщений клиенту (ключи)
MSG_TEMPLATES = {
    "after_project": (
        f"✅ Проект сохранён — {BRAND_NAME}.\n\n"
        "Следующий шаг: получите расчёт от мастера по этому чертежу "
        "или вызовите на бесплатный замер.\n"
        f"📞 {BRAND_PHONE}"
    ),
    "after_kp": (
        f"💼 Коммерческое предложение от {BRAND_NAME} уже у вас.\n\n"
        "Согласны с ценой — выберите дату монтажа в боте. "
        "Есть вопросы — напишите или позвоните.\n"
        f"📞 {BRAND_PHONE}"
    ),
    "before_install": (
        f"🔧 {BRAND_NAME}: завтра монтаж.\n\n"
        "Пожалуйста, обеспечьте доступ к помещению. "
        "Если нужно перенести — напишите нам.\n"
        f"📞 {BRAND_PHONE}"
    ),
    "after_done": (
        f"✅ Спасибо, что выбрали {BRAND_NAME}!\n\n"
        "Если понадобится ещё одна комната — мы рядом.\n"
        f"📞 {BRAND_PHONE}"
    ),
    "stale_client": (
        f"👋 {BRAND_NAME}: мы всё ещё готовы помочь с потолком.\n\n"
        "Откройте ваш 3D-проект и отправьте на расчёт "
        "или вызовите мастера на бесплатный замер.\n"
        f"📞 {BRAND_PHONE}"
    ),
}

(
    MENU,
    WAIT_LEAD_NAME,
    WAIT_LEAD_PHONE,
    WAIT_LEAD_ADDRESS,
    WAIT_LEAD_TIME,
    WAIT_RENAME,
    WAIT_PRICE_NAME,
    WAIT_PRICE_VALUE,
    WAIT_PRICE_EDIT,
    WAIT_KP_DISCOUNT,
    WAIT_INSTALL_DATE,
    WAIT_LEAD_NOTES,
    WAIT_OBJECT_PHOTO,
    WAIT_TEMPLATE_SEND,
    WAIT_PREPAY_AMOUNT,
) = range(15)
