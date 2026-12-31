"""Шаблоны сообщений клиенту и лог отправок."""
from __future__ import annotations

import logging
from datetime import datetime

from config import MSG_TEMPLATES
from db import get_conn

logger = logging.getLogger(__name__)

_LABELS = {
    "after_project": "После сохранения проекта",
    "after_kp": "После отправки КП",
    "before_install": "Накануне монтажа",
    "after_done": "После выполнения",
    "stale_client": "Зависший клиент",
}


def list_template_keys() -> list[str]:
    return list(MSG_TEMPLATES.keys())


def template_label(key: str) -> str:
    return _LABELS.get(key, key)


def get_template(key: str) -> str:
    text = MSG_TEMPLATES.get(key)
    return text if text else f"[{key}]"


def log_template_send(telegram_id: int, template_key: str, lead_id: int = None) -> int:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        cur = conn.execute(
            """INSERT INTO message_log (telegram_id, template_key, lead_id, created_at)
               VALUES (?,?,?,?)""",
            (int(telegram_id), str(template_key)[:64], lead_id, now),
        )
        conn.commit()
        return int(cur.lastrowid)
    except Exception as e:
        logger.warning("log_template_send: %s", e)
        return 0
    finally:
        conn.close()
