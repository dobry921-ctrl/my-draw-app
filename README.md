# APEX bot — натяжные потолки

Telegram-бот + WebApp 3D-конструктор, CRM-воронка, КП, календарь монтажей.

## Быстрый старт

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# заполните BOT_TOKEN, ADMIN_CHAT_ID, WEBAPP_URL
python main.py
```

WebApp (`Draw.html` + `draw3d.js`) должен быть доступен по HTTPS-URL из `WEBAPP_URL`.

## Структура

```
main.py                 # точка входа
config.py               # настройки из .env
db.py                   # SQLite + миграции
helpers.py              # доменные операции
project_normalize.py    # канонический project_json
handlers/               # Telegram handlers
services/
  calendar_svc.py       # слоты, ёмкость, маршрут
  analytics_svc.py      # воронка, конверсия, LTV
  messaging_svc.py      # шаблоны сообщений
Draw.html, draw3d.js    # клиентский конструктор
tests/                  # pytest/unittest
```

## Тесты

```bash
BOT_TOKEN=0:TEST ADMIN_CHAT_ID=1 python -m tests.test_normalize_and_calendar
```

## Что исправлено в этой сборке

- Восстановлены пакеты `handlers/` и `services/`
- Реализованы `calendar_svc`, `analytics_svc`, `messaging_svc`
- Единая логика слотов (09:00 / 14:00) и ёмкости дня
- Rate-limit рассылки (`RATE_BROADCAST_PER_SEC`)
- Базовые тесты нормализации и календаря
- Понятные ошибки, если не задан `BOT_TOKEN` / `ADMIN_CHAT_ID`
