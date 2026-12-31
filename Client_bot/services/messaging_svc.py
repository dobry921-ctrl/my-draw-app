"""Шаблоны сообщений клиенту и лог отправок."""
from __future__ import annotations

import logging
from config import MSG_TEMPLATES, local_now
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


def claim_template_send(telegram_id: int, template_key: str, lead_id: int = None) -> int | None:
    """Резервирует отправку; зависший pending можно повторить через 15 минут."""
    now = local_now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT id, send_status, created_at FROM message_log "
            "WHERE telegram_id = ? AND template_key = ? AND lead_id IS ? "
            "ORDER BY id DESC LIMIT 1",
            (int(telegram_id), str(template_key)[:64], lead_id),
        ).fetchone()
        if existing:
            if existing["send_status"] != "pending":
                conn.commit()
                return None
            cur = conn.execute(
                "UPDATE message_log SET created_at = ? "
                "WHERE id = ? AND send_status = 'pending' "
                "AND datetime(created_at) <= datetime(?, '-15 minutes')",
                (now, int(existing["id"]), now),
            )
            if cur.rowcount != 1:
                conn.commit()
                return None
            conn.commit()
            return int(existing["id"])
        cur = conn.execute(
            "INSERT INTO message_log "
            "(telegram_id, template_key, lead_id, created_at, send_status) "
            "VALUES (?,?,?,?, 'pending')",
            (int(telegram_id), str(template_key)[:64], lead_id, now),
        )
        conn.commit()
        return int(cur.lastrowid)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def confirm_template_send(log_id: int) -> None:
    """Фиксирует успешную отправку, чтобы повторный запуск не дублировал её."""
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE message_log SET send_status = 'sent' WHERE id = ?",
            (int(log_id),),
        )
        conn.commit()
    finally:
        conn.close()


def release_template_send(log_id: int) -> None:
    """Снимает резерв, если отправка в Telegram завершилась ошибкой."""
    conn = get_conn()
    try:
        conn.execute(
            "DELETE FROM message_log WHERE id = ? AND send_status = 'pending'",
            (int(log_id),),
        )
        conn.commit()
    finally:
        conn.close()

def hold_template_send(log_id: int) -> None:
    """Оставляет неоднозначную отправку заблокированной до ручной проверки.

    NetworkError/timeout не доказывает, что Telegram не доставил сообщение:
    сервер мог принять его, а ответ потерялся по дороге.
    """
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE message_log SET send_status = 'uncertain' "
            "WHERE id = ? AND send_status = 'pending'",
            (int(log_id),),
        )
        conn.commit()
    finally:
        conn.close()


def log_template_send(telegram_id: int, template_key: str, lead_id: int = None) -> int:
    now = local_now().strftime("%Y-%m-%d %H:%M:%S")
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
