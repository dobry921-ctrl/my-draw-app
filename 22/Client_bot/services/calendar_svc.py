"""Календарь монтажей: ёмкость дня, слоты, маршрут, доступность."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from config import INSTALL_DAY_CAPACITY, INSTALL_SLOTS, INSTALL_SLOT_LABELS, LEAD_SCHEDULED, local_now, local_today
from db import get_conn

logger = logging.getLogger(__name__)


def _now_str() -> str:
    return local_now().strftime("%Y-%m-%d %H:%M:%S")


def normalize_slot(slot: str | None) -> str | None:
    """Приводит слот к каноническому виду 09:00 / 14:00."""
    if not slot:
        return None
    s = str(slot).strip()
    if s in INSTALL_SLOTS:
        return s
    mapped = INSTALL_SLOT_LABELS.get(s)
    if mapped in INSTALL_SLOTS:
        return mapped
    if s in ("morning", "утро"):
        return "09:00"
    if s in ("day", "день", "evening", "вечер"):
        return "14:00"
    return s


def day_capacity(date_str: str) -> int:
    date_str = str(date_str)[:10]
    conn = get_conn()
    try:
        row = conn.execute("SELECT capacity, is_busy FROM install_calendar WHERE date = ?", (date_str,)).fetchone()
        if row and row["capacity"] is not None:
            try:
                return max(0, int(row["capacity"]))
            except (TypeError, ValueError):
                pass
        return int(INSTALL_DAY_CAPACITY)
    finally:
        conn.close()


def count_installs_on_date(date_str: str, slot: str | None = None) -> int:
    date_str = str(date_str)[:10]
    conn = get_conn()
    try:
        if slot:
            slot_n = normalize_slot(slot)
            aliases = {slot_n}
            for k, v in INSTALL_SLOT_LABELS.items():
                if v == slot_n or k == slot_n:
                    aliases.update((k, v))
            placeholders = ",".join("?" * len(aliases))
            row = conn.execute(
                f"""SELECT COUNT(*) AS c FROM leads
                    WHERE status = ? AND install_date = ?
                      AND install_slot IN ({placeholders})""",
                [LEAD_SCHEDULED, date_str, *aliases],
            ).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) AS c FROM leads WHERE status = ? AND install_date = ?", (LEAD_SCHEDULED, date_str)).fetchone()
        return int(row["c"] if row else 0)
    finally:
        conn.close()


def _is_weekend(date_str: str) -> bool:
    try:
        return datetime.strptime(str(date_str)[:10], "%Y-%m-%d").date().weekday() >= 5
    except ValueError:
        return True


def _is_admin_busy(date_str: str) -> bool:
    conn = get_conn()
    try:
        row = conn.execute("SELECT is_busy FROM install_calendar WHERE date = ?", (str(date_str)[:10],)).fetchone()
        return bool(row and int(row["is_busy"] or 0) == 1)
    finally:
        conn.close()


def is_date_available_for_install(date_str: str, slot: str | None = None) -> bool:
    date_str = str(date_str)[:10]
    if _is_weekend(date_str) or _is_admin_busy(date_str):
        return False
    used, cap = count_installs_on_date(date_str), day_capacity(date_str)
    if used >= cap:
        return False
    if slot:
        slot_n = normalize_slot(slot)
        if slot_n not in INSTALL_SLOTS or count_installs_on_date(date_str, slot=slot_n) > 0:
            return False
    return True


def get_available_slots(date_str: str) -> list[str]:
    date_str = str(date_str)[:10]
    if _is_weekend(date_str) or _is_admin_busy(date_str):
        return []
    used, cap = count_installs_on_date(date_str), day_capacity(date_str)
    if used >= cap:
        return []
    free = []
    for slot in INSTALL_SLOTS:
        if count_installs_on_date(date_str, slot=slot) == 0:
            free.append(slot)
            if used + len(free) >= cap:
                break
    return free


def get_available_install_dates(days_ahead: int = 21, max_dates: int = 14) -> list[str]:
    today = local_today()
    result = []
    for i in range(0, days_ahead + 1):
        ds = (today + timedelta(days=i)).strftime("%Y-%m-%d")
        if is_date_available_for_install(ds):
            result.append(ds)
            if len(result) >= max_dates:
                break
    return result


def set_calendar_busy(date_str: str, is_busy: bool = True, note: str = None) -> bool:
    conn = get_conn()
    try:
        conn.execute(
            """INSERT INTO install_calendar (date, is_busy, note, updated_at)
               VALUES (?,?,?,?)
               ON CONFLICT(date) DO UPDATE SET is_busy=excluded.is_busy,
                 note=COALESCE(excluded.note, install_calendar.note), updated_at=excluded.updated_at""",
            (str(date_str)[:10], 1 if is_busy else 0, (note or "")[:200] or None, _now_str()),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def clear_calendar_date(date_str: str) -> bool:
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM install_calendar WHERE date = ?", (str(date_str)[:10],))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def list_calendar_busy(from_date: str = None, to_date: str = None) -> list:
    conn = get_conn()
    try:
        q, params = "SELECT * FROM install_calendar WHERE is_busy = 1", []
        if from_date:
            q += " AND date >= ?"; params.append(str(from_date)[:10])
        if to_date:
            q += " AND date <= ?"; params.append(str(to_date)[:10])
        return [dict(r) for r in conn.execute(q + " ORDER BY date ASC", params).fetchall()]
    finally:
        conn.close()


def list_scheduled_installs(from_date: str = None, to_date: str = None) -> list:
    conn = get_conn()
    try:
        q = """SELECT id, name, phone, address, install_date, install_slot,
                      status, final_total, telegram_id FROM leads
               WHERE status = ? AND install_date IS NOT NULL"""
        params = [LEAD_SCHEDULED]
        if from_date:
            q += " AND install_date >= ?"; params.append(str(from_date)[:10])
        if to_date:
            q += " AND install_date <= ?"; params.append(str(to_date)[:10])
        return [dict(r) for r in conn.execute(q + " ORDER BY install_date ASC, install_slot ASC", params).fetchall()]
    finally:
        conn.close()


def today_route() -> list:
    today = local_today().strftime("%Y-%m-%d")
    rows = list_scheduled_installs(today, today)
    order = {s: i for i, s in enumerate(INSTALL_SLOTS)}
    return sorted(rows, key=lambda r: (order.get(normalize_slot(r.get("install_slot")) or "", 99), normalize_slot(r.get("install_slot")) or "", r.get("id") or 0))
