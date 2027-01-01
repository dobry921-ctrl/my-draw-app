import base64
import json
import math
import logging
import zlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode, quote

from telegram import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
from telegram.constants import ParseMode

from config import (
    ADMIN_CHAT_ID, ADMIN_USERNAME, TRIAL_DAYS, TRIAL_READONLY_DAYS,
    QR_PREFIX, LINK_PREFIX, OFFER_PREFIX, WEBAPP_URL,
    PRICE_CATEGORIES, PRICE_CAT_FILM, PRICE_CAT_PROFILE,
    PRICE_CAT_CORNICE, PRICE_CAT_LIGHTING,
    BRAND_NAME, BRAND_PHONE, BRAND_PHONE_RAW, BRAND_SLOGAN,
    LEAD_NEW, LEAD_CONTACTED, LEAD_CALLBACK, LEAD_POSTPONED, LEAD_KP_SENT,
    LEAD_ACCEPTED, LEAD_PREPAY, LEAD_SCHEDULED, LEAD_DONE, LEAD_REJECTED,
    LEAD_STATUS_LABELS, INSTALL_DAY_CAPACITY, RATE_SAVE_PROJECT_SEC, local_now, local_today, TIMEZONE,
)
from db import get_conn

logger = logging.getLogger(__name__)

MENU_BTN = "🏠 Меню"


# ======================== УТИЛИТЫ ========================

def now_str() -> str:
    return local_now().strftime("%Y-%m-%d %H:%M:%S")


def safe_float(v, default=0.0):
    try:
        if v is None:
            return float(default)
        if isinstance(v, str):
            v = v.strip().replace(",", ".")
            if not v:
                return float(default)
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def md_escape(text) -> str:
    if text is None:
        return ""
    s = str(text)
    for ch in ("_", "*", "`", "["):
        s = s.replace(ch, "\\" + ch)
    return s


def format_date_ddmmyyyy(value) -> str:
    if not value:
        return "—"
    s = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19] if len(s) > 10 else s, fmt).strftime("%d.%m.%Y")
        except ValueError:
            continue
    return s[:10]


def fmt_money(v) -> str:
    try:
        return f"{float(v):.2f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return "0"


def admin_chat_url() -> str:
    """Ссылка на личный чат с админом (для кнопки «Написать мастеру»)."""
    if not ADMIN_USERNAME:
        return ""
    return f"https://t.me/{ADMIN_USERNAME.lstrip('@')}"


# ======================== МЕНЮ-КЛАВИАТУРА ========================

def menu_reply_keyboard() -> ReplyKeyboardMarkup:
    """Постоянная reply-клавиатура: «Открыть конструктор 3D» всегда на виду + меню."""
    rows = []
    url = ""
    try:
        url = build_webapp_url(open3d=False)
    except Exception:
        url = WEBAPP_URL or ""
    if url:
        rows.append([
            KeyboardButton(
                "🎨 Открыть конструктор 3D",
                web_app=WebAppInfo(url=url),
            )
        ])
    rows.append([KeyboardButton(MENU_BTN)])
    return ReplyKeyboardMarkup(
        rows,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Откройте конструктор 3D или «Меню»",
    )


# ======================== УПРАВЛЕНИЕ СООБЩЕНИЯМИ ========================

def remember_msg(context, message, is_rk: bool = False):
    if not message:
        return
    try:
        mid = message.message_id
    except AttributeError:
        return
    ids = context.user_data.setdefault("_bot_msg_ids", [])
    if mid not in ids:
        ids.append(mid)
    if is_rk:
        context.user_data["_rk_msg_id"] = mid


async def cleanup_bot_msgs(context, chat_id: int):
    if not chat_id:
        return
    ids = list(context.user_data.get("_bot_msg_ids") or [])
    rk_id = context.user_data.get("_rk_msg_id")
    remaining = []
    for mid in ids:
        if mid == rk_id:
            remaining.append(mid)
            continue
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=mid)
        except Exception:
            pass
    context.user_data["_bot_msg_ids"] = remaining


async def send_menu(update, context, text: str, kb=None, parse_mode=ParseMode.MARKDOWN):
    if update.callback_query:
        target = update.callback_query.message
        chat_id = target.chat_id
    else:
        target = update.effective_message
        chat_id = update.effective_chat.id if update.effective_chat else None

    if not target:
        return

    await cleanup_bot_msgs(context, chat_id)

    if not context.user_data.get("_rk_msg_id"):
        try:
            rk_msg = await target.reply_text(
                "📋 Внизу всегда: «🎨 Открыть конструктор 3D» и «🏠 Меню».",
                reply_markup=menu_reply_keyboard(),
            )
            remember_msg(context, rk_msg, is_rk=True)
        except Exception as e:
            logger.warning("send_menu reply-keyboard: %s", e)

    try:
        msg = await target.reply_text(text, reply_markup=kb, parse_mode=parse_mode)
        remember_msg(context, msg)
    except Exception as e:
        logger.warning("send_menu inline: %s", e)
        try:
            msg = await target.reply_text(text, reply_markup=kb, parse_mode=None)
            remember_msg(context, msg)
        except Exception as e2:
            logger.warning("send_menu inline (no md): %s", e2)


# ======================== ЛОГИ ========================

def _extract_user_info(user):
    if user is None:
        return None, None, None
    if hasattr(user, "id"):
        return (
            user.id,
            (getattr(user, "username", None) or "").strip() or None,
            (getattr(user, "full_name", None) or "").strip() or None,
        )
    if isinstance(user, dict):
        return (
            user.get("id") or user.get("telegram_id"),
            (user.get("username") or "").strip() or None,
            (user.get("full_name") or "").strip() or None,
        )
    if isinstance(user, int):
        return user, None, None
    return None, None, None


def log_action(user, action: str, role: str = None):
    uid, username, full_name = _extract_user_info(user)
    if uid is None:
        return
    if role is None:
        try:
            role = "admin" if int(uid) == int(ADMIN_CHAT_ID) else "client"
        except (TypeError, ValueError):
            role = "client"
    parts = [str(uid)]
    if username: parts.append("@" + username.lstrip("@"))
    if full_name and full_name != username: parts.append(full_name)
    tag = " · ".join(parts)
    prefix = "[ADMIN]" if role == "admin" else "[CLIENT]"
    logger.info("%s %s — %s", prefix, tag, action, extra={"log_role": role})


# ======================== EVENTS ========================

def log_event(telegram_id: int, event_type: str, payload: dict = None):
    try:
        conn = get_conn()
        conn.execute(
            "INSERT INTO events (telegram_id, event_type, payload, created_at) VALUES (?,?,?,?)",
            (int(telegram_id), event_type,
             json.dumps(payload, ensure_ascii=False) if payload else None,
             now_str()))
        conn.commit(); conn.close()
    except Exception as e:
        logger.warning("log_event: %s", e)


# ======================== КЛИЕНТЫ ========================

def get_client(tg_id: int):
    conn = get_conn()
    row = conn.execute("SELECT * FROM clients WHERE telegram_id = ?",
                       (int(tg_id),)).fetchone()
    conn.close()
    return dict(row) if row else None


def register_client(user, source: str = None, source_type: str = "direct"):
    tg_id = int(user.id)
    username = getattr(user, "username", None)
    full_name = ((getattr(user, "full_name", None) or "").strip()) or None
    first_name = getattr(user, "first_name", None)
    language_code = getattr(user, "language_code", None)
    existing = get_client(tg_id)
    conn = get_conn()
    if existing is None:
        conn.execute("""INSERT INTO clients
            (telegram_id, username, full_name, first_name, language_code,
             source, source_type, first_seen_at, last_seen_at, open_count, status)
            VALUES (?,?,?,?,?,?,?,?,?,1,'new')""",
            (tg_id, username, full_name, first_name, language_code,
             source, source_type, now_str(), now_str()))
    else:
        updates = ["last_seen_at = ?", "open_count = open_count + 1"]
        params = [now_str()]
        if username and username != existing.get("username"):
            updates.append("username = ?"); params.append(username)
        if full_name and full_name != existing.get("full_name"):
            updates.append("full_name = ?"); params.append(full_name)
        if source and not existing.get("source"):
            updates.append("source = ?"); params.append(source)
            updates.append("source_type = ?"); params.append(source_type)
        params.append(tg_id)
        conn.execute(f"UPDATE clients SET {', '.join(updates)} WHERE telegram_id = ?", params)
    conn.commit(); conn.close()
    return get_client(tg_id)


def update_client(tg_id: int, **fields) -> bool:
    allowed = {"name", "phone", "address", "source", "source_type", "status",
               "project_json", "project_updated_at", "project_count",
               "last_seen_at", "lead_at", "order_id",
               "followup_count", "followup_last_at", "snooze_until", "notes",
               "hot_notified_at", "last_project_saved_at", "offer_code"}
    sets, params = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k} = ?"); params.append(v)
    if not sets: return False
    params.append(int(tg_id))
    conn = get_conn()
    try:
        conn.execute(f"UPDATE clients SET {', '.join(sets)} WHERE telegram_id = ?", params)
        conn.commit(); return True
    finally:
        conn.close()


# ======================== ТРИАЛ ========================

def start_trial(tg_id: int):
    client = get_client(tg_id)
    if client is None: return None
    if client.get("trial_started_at"): return client
    now = local_now()
    ends = now + timedelta(days=TRIAL_DAYS)
    conn = get_conn()
    conn.execute("UPDATE clients SET trial_started_at=?, trial_ends_at=?, status='trial' "
                 "WHERE telegram_id=?",
                 (now.strftime("%Y-%m-%d %H:%M:%S"),
                  ends.strftime("%Y-%m-%d %H:%M:%S"), int(tg_id)))
    conn.commit(); conn.close()
    return get_client(tg_id)


def check_access(tg_id: int) -> dict:
    client = get_client(tg_id)
    if not client:
        return {"status": "new", "can_edit": False, "days_left": TRIAL_DAYS,
                "is_readonly": False, "has_lead": False}
    status = client.get("status") or "new"
    has_lead = status in ("lead", "customer") or bool(client.get("lead_at"))
    if status in ("lead", "customer"):
        return {"status": status, "can_edit": True, "days_left": 0,
                "is_readonly": False, "has_lead": True}
    if status == "new":
        return {"status": "new", "can_edit": False, "days_left": TRIAL_DAYS,
                "is_readonly": False, "has_lead": False}
    ends_raw = client.get("trial_ends_at")
    if not ends_raw:
        return {"status": "expired", "can_edit": False, "days_left": 0,
                "is_readonly": False, "has_lead": has_lead}
    try:
        # Legacy timestamps are stored as local wall time without an offset.
        # Interpret them in the configured business timezone before comparing
        # with the timezone-aware current time.
        ends = datetime.strptime(ends_raw[:19], "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=ZoneInfo(TIMEZONE)
        )
    except ValueError:
        return {"status": "expired", "can_edit": False, "days_left": 0,
                "is_readonly": False, "has_lead": has_lead}
    delta = ends - local_now()
    days_left = max(0, delta.days if delta.total_seconds() > 0 else 0)
    if delta.total_seconds() <= 0:
        if status != "expired":
            update_client(tg_id, status="expired")
        return {"status": "expired", "can_edit": False, "days_left": 0,
                "is_readonly": False, "has_lead": has_lead}
    if days_left <= TRIAL_READONLY_DAYS:
        return {"status": "readonly", "can_edit": True, "days_left": days_left,
                "is_readonly": True, "has_lead": has_lead}
    return {"status": "trial", "can_edit": True, "days_left": days_left,
            "is_readonly": False, "has_lead": has_lead}


# ======================== ПРОЕКТЫ КЛИЕНТА ========================

def _analyze_payload_for_meta(payload: dict) -> tuple:
    ceilings = payload.get("ceilings") or []
    rooms = len(ceilings)
    fixtures = 0
    for c in ceilings:
        if not isinstance(c, dict): continue
        fx = c.get("fx") or c.get("fixtures") or []
        if isinstance(fx, list): fixtures += len(fx)
    return rooms, fixtures


def add_client_project(tg_id: int, project_json: str, name: str = None,
                       parent_id: int = None) -> int:
    from project_normalize import normalize_project_json_str, normalize_project_payload
    project_json = normalize_project_json_str(project_json)
    try: payload = json.loads(project_json)
    except Exception: payload = {}
    rooms, fixtures = _analyze_payload_for_meta(payload)
    now = now_str()
    conn = get_conn()
    try:
        # Serialize project numbering, insertion and legacy metadata updates.
        conn.execute("BEGIN IMMEDIATE")
        if not name:
            row = conn.execute(
                "SELECT COUNT(*) FROM client_projects WHERE telegram_id = ?",
                (int(tg_id),),
            ).fetchone()
            name = f"Проект {(row[0] if row else 0) + 1}"
        ver = 1
        if parent_id:
            prow = conn.execute(
                "SELECT COALESCE(version,1) FROM client_projects "
                "WHERE id = ? AND telegram_id = ?",
                (int(parent_id), int(tg_id)),
            ).fetchone()
            if not prow:
                raise ValueError("Родительский проект не найден у этого клиента")
            ver = int(prow[0]) + 1
        cur = conn.execute("""INSERT INTO client_projects
            (telegram_id, name, project_json, rooms_count, fixtures_count,
             created_at, updated_at, parent_id, version)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (int(tg_id), name, project_json, rooms, fixtures, now, now,
             parent_id, ver))
        pid = int(cur.lastrowid)
        count = conn.execute(
            "SELECT COUNT(*) FROM client_projects WHERE telegram_id = ?",
            (int(tg_id),),
        ).fetchone()[0]
        conn.execute(
            "UPDATE clients SET project_json = ?, project_updated_at = ?, "
            "project_count = ? WHERE telegram_id = ?",
            (project_json, now, int(count), int(tg_id)),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    log_event(tg_id, "project_saved", {"pid": pid, "rooms": rooms, "fixtures": fixtures})
    return pid


def list_client_projects(tg_id: int) -> list:
    conn = get_conn()
    rows = conn.execute("""SELECT id, name, rooms_count, fixtures_count,
                                  created_at, updated_at
                           FROM client_projects WHERE telegram_id = ?
                           ORDER BY id DESC""", (int(tg_id),)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_client_project(pid: int, tg_id: int = None):
    conn = get_conn()
    if tg_id is not None:
        row = conn.execute("SELECT * FROM client_projects WHERE id = ? AND telegram_id = ?",
                           (int(pid), int(tg_id))).fetchone()
    else:
        row = conn.execute("SELECT * FROM client_projects WHERE id = ?",
                           (int(pid),)).fetchone()
    conn.close()
    return dict(row) if row else None


def rename_client_project(pid: int, tg_id: int, new_name: str) -> bool:
    new_name = (new_name or "").strip()[:60]
    if not new_name: return False
    conn = get_conn()
    try:
        cur = conn.execute("UPDATE client_projects SET name = ?, updated_at = ? "
                           "WHERE id = ? AND telegram_id = ?",
                           (new_name, now_str(), int(pid), int(tg_id)))
        conn.commit(); return cur.rowcount > 0
    finally: conn.close()


def delete_client_project(pid: int, tg_id: int) -> bool:
    """Удаляет только проект владельца и синхронизирует legacy-поля клиента."""
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "DELETE FROM client_projects WHERE id = ? AND telegram_id = ?",
            (int(pid), int(tg_id)),
        )
        if cur.rowcount != 1:
            conn.rollback()
            return False
        remaining = conn.execute(
            "SELECT project_json FROM client_projects WHERE telegram_id = ? "
            "ORDER BY id DESC LIMIT 1",
            (int(tg_id),),
        ).fetchone()
        count = conn.execute(
            "SELECT COUNT(*) FROM client_projects WHERE telegram_id = ?",
            (int(tg_id),),
        ).fetchone()[0]
        conn.execute(
            "UPDATE clients SET project_json = ?, project_count = ?, "
            "project_updated_at = ? WHERE telegram_id = ?",
            (remaining["project_json"] if remaining else None, int(count),
             now_str() if remaining else None, int(tg_id)),
        )
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def count_client_projects(tg_id: int) -> int:
    conn = get_conn()
    row = conn.execute("SELECT COUNT(*) FROM client_projects WHERE telegram_id = ?",
                       (int(tg_id),)).fetchone()
    conn.close()
    return int(row[0] or 0) if row else 0


def get_all_projects_json_for_lead(tg_id: int) -> str:
    projects = []
    conn = get_conn()
    rows = conn.execute("""SELECT id, name, project_json, created_at
                           FROM client_projects WHERE telegram_id = ?
                           ORDER BY id ASC""", (int(tg_id),)).fetchall()
    conn.close()
    for r in rows:
        try: data = json.loads(r["project_json"])
        except Exception: data = {}
        projects.append({"id": r["id"], "name": r["name"],
                         "created_at": r["created_at"], "data": data})
    return json.dumps({"type": "client_multi", "projects": projects}, ensure_ascii=False)


def get_last_project_json(tg_id: int):
    conn = get_conn()
    row = conn.execute("""SELECT project_json FROM client_projects
                          WHERE telegram_id = ? ORDER BY id DESC LIMIT 1""",
                       (int(tg_id),)).fetchone()
    conn.close()
    return row["project_json"] if row else None


# ======================== ЗАЯВКИ / ЗАКАЗЫ ========================

def create_lead(telegram_id, name, phone, address, time_s,
                comment=None, project_json=None, kind="visit") -> int:
    client = get_client(telegram_id) or {}
    conn = get_conn()
    cur = conn.execute("""INSERT INTO leads
        (telegram_id, name, phone, address, preferred_time, comment,
         project_json, source, status, kind, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (int(telegram_id), name, phone, address, time_s, comment,
         project_json, client.get("source"), LEAD_NEW, kind, now_str()))
    lead_id = cur.lastrowid
    conn.commit(); conn.close()
    update_client(telegram_id, status="lead", lead_at=now_str(),
                  name=name, phone=phone, address=address)
    return lead_id


def create_calc_lead_once(telegram_id, name, phone, address, time_s,
                          comment=None, project_json=None,
                          dedupe_seconds: int = 120) -> tuple[int, bool]:
    """Создаёт заявку на расчёт один раз при повторной доставке callback.

    BEGIN IMMEDIATE сериализует параллельные нажатия. Повторный запрос того же
    проекта в коротком окне возвращает существующую заявку, не создавая дубль.
    """
    client = get_client(telegram_id) or {}
    now = now_str()
    try:
        cutoff = (datetime.strptime(now, "%Y-%m-%d %H:%M:%S")
                  - timedelta(seconds=max(1, int(dedupe_seconds))))
        cutoff_s = cutoff.strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        cutoff_s = now

    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            """SELECT id FROM leads
               WHERE telegram_id = ? AND kind = 'calc' AND comment = ?
                 AND project_json = ? AND status NOT IN (?, ?) AND created_at >= ?
               ORDER BY id DESC LIMIT 1""",
            (int(telegram_id), comment, project_json, LEAD_REJECTED, LEAD_DONE, cutoff_s),
        ).fetchone()
        if existing:
            conn.commit()
            return int(existing["id"]), False

        cur = conn.execute(
            """INSERT INTO leads
               (telegram_id, name, phone, address, preferred_time, comment,
                project_json, source, status, kind, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (int(telegram_id), name, phone, address, time_s, comment,
             project_json, client.get("source"), LEAD_NEW, "calc", now),
        )
        lead_id = int(cur.lastrowid)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    update_client(telegram_id, status="lead", lead_at=now,
                  name=name, phone=phone, address=address)
    return lead_id, True


def create_lead_once(telegram_id, name, phone, address, time_s,
                    project_json=None, kind="visit", dedupe_seconds: int = 120) -> tuple[int, bool]:
    """Атомарно создаёт заявку и возвращает существующую при повторном callback."""
    client = get_client(telegram_id) or {}
    now = now_str()
    cutoff = (local_now() - timedelta(seconds=max(1, int(dedupe_seconds)))).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            """SELECT id FROM leads
               WHERE telegram_id = ? AND kind = ? AND name IS ? AND phone IS ?
                 AND address IS ? AND preferred_time IS ? AND project_json IS ?
                 AND status NOT IN (?, ?) AND created_at >= ?
               ORDER BY id DESC LIMIT 1""",
            (int(telegram_id), kind, name, phone, address, time_s, project_json,
             LEAD_REJECTED, LEAD_DONE, cutoff),
        ).fetchone()
        if existing:
            conn.commit()
            return int(existing["id"]), False
        cur = conn.execute(
            """INSERT INTO leads
               (telegram_id, name, phone, address, preferred_time, project_json,
                source, status, kind, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (int(telegram_id), name, phone, address, time_s, project_json,
             client.get("source"), LEAD_NEW, kind, now),
        )
        lead_id = int(cur.lastrowid)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    update_client(telegram_id, status="lead", lead_at=now,
                  name=name, phone=phone, address=address)
    return lead_id, True

def get_lead(lead_id: int):
    conn = get_conn()
    row = conn.execute("SELECT * FROM leads WHERE id = ?", (int(lead_id),)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_lead(lead_id: int, **fields) -> bool:
    allowed = {"status", "kind", "calc_json", "kp_sent_at",
               "contacted_at", "order_id", "comment",
               "install_date", "install_slot", "final_total", "notes",
               "postponed_until", "prepay_amount", "prepay_at",
               "status_changed_at", "last_reminded_at", "crew", "project_json"}
    sets, params = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k} = ?"); params.append(v)
    if not sets: return False
    params.append(int(lead_id))
    conn = get_conn()
    try:
        conn.execute(f"UPDATE leads SET {', '.join(sets)} WHERE id = ?", params)
        conn.commit(); return True
    finally: conn.close()


def list_orders(statuses, limit=100):
    """Список заказов клиентов с указанными статусами."""
    if not statuses:
        return []
    placeholders = ",".join("?" * len(statuses))
    conn = get_conn()
    rows = conn.execute(
        f"""SELECT * FROM leads WHERE status IN ({placeholders})
            ORDER BY COALESCE(install_date, created_at) DESC LIMIT ?""",
        list(statuses) + [limit]
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def list_active_orders(limit=100):
    return list_orders([LEAD_SCHEDULED], limit=limit)


def list_done_orders(limit=100):
    return list_orders([LEAD_DONE], limit=limit)


def transition_lead_status(lead_id: int, expected_status: str, new_status: str) -> bool:
    """Атомарно меняет статус только при ожидаемом текущем статусе."""
    conn = get_conn()
    try:
        cur = conn.execute(
            "UPDATE leads SET status = ?, status_changed_at = ? WHERE id = ? AND status = ?",
            (new_status, now_str(), int(lead_id), expected_status),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def mark_order_done(lead_id: int) -> bool:
    return transition_lead_status(lead_id, LEAD_SCHEDULED, LEAD_DONE)


def count_active_orders() -> int:
    conn = get_conn()
    row = conn.execute("SELECT COUNT(*) FROM leads WHERE status = ?",
                       (LEAD_SCHEDULED,)).fetchone()
    conn.close()
    return int(row[0] or 0) if row else 0


# ======================== SOURCE ========================

def parse_source(args):
    if not args: return None, "direct"
    first = (args[0] or "").strip()
    if first.startswith(QR_PREFIX): return first[:64], "qr"
    if first.startswith(LINK_PREFIX): return first[:64], "link"
    if first.startswith(OFFER_PREFIX): return first[:64], "offer"
    return None, "direct"


# ======================== ПРАЙС ========================

def list_price_items(category: str = None) -> list:
    conn = get_conn()
    if category:
        rows = conn.execute("SELECT * FROM price_items WHERE category = ? "
                            "ORDER BY name COLLATE NOCASE", (category,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM price_items "
                            "ORDER BY category, name COLLATE NOCASE").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_price_item(pid: int):
    conn = get_conn()
    row = conn.execute("SELECT * FROM price_items WHERE id = ?", (int(pid),)).fetchone()
    conn.close()
    return dict(row) if row else None


def create_price_item(category, name, unit, purchase_price=0.0, sale_price=0.0) -> int:
    now = now_str()
    conn = get_conn()
    try:
        cur = conn.execute("""INSERT INTO price_items
            (category, name, unit, purchase_price, sale_price, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?)""",
            (category, name.strip(), unit, float(purchase_price),
             float(sale_price), now, now))
        pid = cur.lastrowid; conn.commit()
        return pid
    finally: conn.close()


def update_price_item_price(pid: int, field: str, value: float) -> bool:
    col = "purchase_price" if field == "purchase" else "sale_price"
    conn = get_conn()
    try:
        cur = conn.execute(f"UPDATE price_items SET {col} = ?, updated_at = ? WHERE id = ?",
                           (float(value), now_str(), int(pid)))
        conn.commit(); return cur.rowcount > 0
    finally: conn.close()


def delete_price_item(pid: int) -> bool:
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM price_items WHERE id = ?", (int(pid),))
        conn.commit(); return cur.rowcount > 0
    finally: conn.close()


def price_names(category: str) -> list:
    return [it["name"] for it in list_price_items(category)]


def price_map(mode: str = "sale") -> dict:
    col = "purchase_price" if mode == "purchase" else "sale_price"
    conn = get_conn()
    rows = conn.execute(f"SELECT category, name, {col} AS p FROM price_items").fetchall()
    conn.close()
    return {(r["category"], r["name"]): float(r["p"] or 0) for r in rows}


def catalog_url_params() -> str:
    """Формирует актуальный каталог ценовых позиций для Draw из БД бота."""
    films = price_names(PRICE_CAT_FILM)
    profiles = price_names(PRICE_CAT_PROFILE)
    cornices = price_names(PRICE_CAT_CORNICE)
    lighting_all = list_price_items(PRICE_CAT_LIGHTING)

    lightings, strips = [], []
    strip_markers = (
        "полос", "световая лини", "лента", "светодиодная лента",
        "led-лен", "led лен", "трек", "track", "strip",
    )
    meter_units = {
        "м", "м.", "пог.м", "пог. м", "м.п.", "м/п",
        "метр", "метры", "погонный метр",
    }

    for it in lighting_all:
        name = str(it.get("name") or "").strip()
        unit = str(it.get("unit") or "").strip().lower().replace("ё", "е")
        low = name.lower().replace("ё", "е")
        is_strip = unit in meter_units or any(marker in low for marker in strip_markers)
        (strips if is_strip else lightings).append(name)

    def _enc(names, limit=80):
        cleaned = []
        seen = set()
        for value in names[:limit]:
            name = str(value or "").strip()
            if not name:
                continue
            # Вертикальная черта является разделителем позиций в Draw.
            name = name.replace("|", "/").replace("&", " ").replace("=", "-")
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(name)
        return "|".join(cleaned)

    parts = []
    for key, names in (
        ("films", films),
        ("profiles", profiles),
        ("lightings", lightings),
        ("strips", strips),
        ("cornices", cornices),
    ):
        value = _enc(names)
        if value:
            # Сохраняем двойное кодирование, которое ожидает текущий draw.html:
            # URLSearchParams декодирует первый слой, decodeURIComponent — второй.
            parts.append(key + "=" + quote(value, safe=""))
    return "&".join(parts)


# ======================== URL ДЛЯ DRAW ========================

_CATALOG_QUERY_KEYS = {"films", "profiles", "lightings", "strips", "cornices"}


def _url_with_catalog(parsed, extra_params=None) -> str:
    """Собирает URL, заменяя устаревший каталог свежими данными из БД."""
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key not in _CATALOG_QUERY_KEYS
    ]

    catalog = catalog_url_params()
    if catalog:
        for item in catalog.split("&"):
            if "=" in item:
                key, value = item.split("=", 1)
                query.append((key, value))

    # Контрольные параметры тоже заменяем, а не дублируем.
    for key, value in (extra_params or []):
        query = [(k, v) for k, v in query if k != key]
        query.append((key, value))

    return urlunparse(parsed._replace(query=urlencode(query)))


def build_webapp_url(open3d: bool = False) -> str:
    if not WEBAPP_URL:
        return ""
    parsed = urlparse(WEBAPP_URL)
    extra = [("open3d", "1")] if open3d else []
    return _url_with_catalog(parsed, extra)


def _compact_ceiling_to_edit(c: dict) -> dict:
    pts_raw = c.get("pts") or c.get("points") or []
    points = []
    for i, p in enumerate(pts_raw):
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            x, y = safe_float(p[0]), safe_float(p[1])
        elif isinstance(p, dict):
            x, y = safe_float(p.get("x")), safe_float(p.get("y"))
        else: continue
        letter = chr(65 + i) if i < 26 else f"P{i}"
        points.append({"x": x, "y": y, "letter": letter})
    sides_cm = [safe_float(s) for s in (c.get("s") or c.get("sides_cm") or [])]
    diagonals = c.get("d") or c.get("diagonals") or []
    material = c.get("m") or c.get("material") or c.get("material_type") or "Мат"
    color = c.get("col") or c.get("color") or c.get("material_color") or "Белый"
    profiles = c.get("pr") or c.get("profiles") or []
    if not isinstance(profiles, list): profiles = []
    profiles = [str(p) for p in profiles]
    while len(profiles) < len(points): profiles.append("Стандартный")
    profiles = profiles[:len(points)]
    fixtures = []
    for fx in (c.get("fx") or c.get("fixtures") or []):
        if not isinstance(fx, dict): continue
        t = str(fx.get("t") or fx.get("type") or "").lower()
        if t in ("s", "spot", "спот"):
            fixtures.append({"type": "spot", "x": safe_float(fx.get("x")), "y": safe_float(fx.get("y")),
                             "offset_wall_a_cm": fx.get("a") if fx.get("a") is not None else fx.get("offset_wall_a_cm"),
                             "offset_wall_b_cm": fx.get("b") if fx.get("b") is not None else fx.get("offset_wall_b_cm"),
                             "material": fx.get("n") or fx.get("material") or "Спот (установка)",
                             "label": fx.get("l") or fx.get("label") or ""})
        elif t in ("t", "lp", "light_point", "point", "точка", "светильник"):
            fixtures.append({"type": "light_point", "x": safe_float(fx.get("x")), "y": safe_float(fx.get("y")),
                             "offset_wall_a_cm": fx.get("a") if fx.get("a") is not None else fx.get("offset_wall_a_cm"),
                             "offset_wall_b_cm": fx.get("b") if fx.get("b") is not None else fx.get("offset_wall_b_cm"),
                             "material": fx.get("n") or fx.get("material") or "Светильник (установка)",
                             "label": fx.get("l") or fx.get("label") or ""})
        elif t in ("c", "chandelier", "люстра"):
            fixtures.append({"type": "chandelier", "x": safe_float(fx.get("x")), "y": safe_float(fx.get("y")),
                             "material": fx.get("n") or fx.get("material") or "Люстра (установка)",
                             "label": fx.get("l") or fx.get("label") or ""})
        elif t in ("k", "cornice", "карниз"):
            fixtures.append({"type": "cornice",
                             "edge_index": int(fx.get("e") if fx.get("e") is not None else fx.get("edge_index", 0)),
                             "offset_cm": safe_float(fx.get("o") if fx.get("o") is not None else fx.get("offset_cm"), 5),
                             "name": fx.get("n") or fx.get("name") or "Карниз",
                             "length_cm": safe_float(fx.get("len") if fx.get("len") is not None else fx.get("length_cm"), 0),
                             "label": fx.get("n") or fx.get("label") or "Карниз",
                             "with_backlight": False, "curtain_color": "#c4b5a0"})
        elif t in ("p", "strip", "tr", "track", "полоса", "трек"):
            is_track = t in ("tr", "track", "трек")
            pts_src = fx.get("pts") or fx.get("points") or []
            strip_points = []
            for p in pts_src:
                if isinstance(p, (list, tuple)) and len(p) >= 2:
                    strip_points.append({"x": safe_float(p[0]), "y": safe_float(p[1])})
                elif isinstance(p, dict):
                    strip_points.append({"x": safe_float(p.get("x")), "y": safe_float(p.get("y"))})
            mat_name = fx.get("n") or fx.get("material") or ("Трековая система" if is_track else "Световая полоса")
            fixture = {
                "type": "track" if is_track else "strip",
                "points": strip_points,
                "length_cm": safe_float(fx.get("len") if fx.get("len") is not None else fx.get("length_cm"), 0),
                "material": mat_name,
                "name": mat_name,
                "label": fx.get("l") or fx.get("label") or "",
                "wall_offsets": fx.get("wo") or fx.get("wall_offsets") or [],
            }
            if is_track:
                # The editor stores magnetic rail modules separately from the rail
                # geometry. Keep them when rebuilding the edit URL from a saved project.
                modules = fx.get("track_modules")
                if modules is None:
                    modules = fx.get("tm")
                fixture["track_modules"] = modules if isinstance(modules, list) else []
                fixture["track_modules_manual_v2"] = bool(
                    fx.get("track_modules_manual_v2", fx.get("modules_manual", False))
                )
                fixture["track_module_type"] = (
                    fx.get("track_module_type") or fx.get("module_type") or "spot"
                )
            fixtures.append(fixture)
    return {"name": c.get("name") or c.get("room_name") or "",
            "room_name": c.get("room_name") or c.get("name") or "",
            "points": points, "sides_cm": sides_cm, "diagonals": diagonals,
            "material_type": material, "material_color": color,
            "profiles": profiles, "fixtures": fixtures, "unit": "m"}


def build_restore_url(project_json_str: str, open3d: bool = False, viewer: bool = False) -> str:
    if not WEBAPP_URL or not project_json_str: return WEBAPP_URL or ""
    try: data = json.loads(project_json_str)
    except Exception: return WEBAPP_URL
    if data.get("type") == "client_multi":
        # Собираем все комнаты из всех проектов, чтобы не терять данные
        projects = data.get("projects") or []
        if not projects: return WEBAPP_URL
        merged_ceilings = []
        for pr in projects:
            inner = pr.get("data") or {}
            if isinstance(inner, str):
                try:
                    inner = json.loads(inner)
                except Exception:
                    inner = {}
            for c in (inner.get("ceilings") or []):
                if isinstance(c, dict):
                    # Помечаем имя комнаты названием проекта, если нет своего
                    if not c.get("name") and pr.get("name"):
                        c = dict(c)
                        c["name"] = pr.get("name")
                    merged_ceilings.append(c)
        data = {"type": "drawing_set", "ceilings": merged_ceilings}
    ceilings_compact = data.get("ceilings") or []
    edit_ceilings = [_compact_ceiling_to_edit(c) for c in ceilings_compact]
    if not edit_ceilings: return WEBAPP_URL
    restore_payload = {"order_id": "client", "ceilings": edit_ceilings}
    raw = json.dumps(restore_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    compressed = zlib.compress(raw, 9)
    b64 = base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")
    parsed = urlparse(WEBAPP_URL)
    extra = [("mode", "edit"), ("oid", "client"), ("d", b64)]
    if open3d or viewer:
        extra.append(("open3d", "1"))
    if viewer:
        extra.append(("viewer", "1"))
    return _url_with_catalog(parsed, extra)


# ======================== РАСЧЁТ ========================

def _polygon_area_m2(points_m):
    n = len(points_m)
    if n < 3: return 0.0
    a = 0.0
    for i in range(n):
        x1, y1 = points_m[i].get("x", 0), points_m[i].get("y", 0)
        x2, y2 = points_m[(i + 1) % n].get("x", 0), points_m[(i + 1) % n].get("y", 0)
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


def _iter_ceilings_with_labels(project_json_str: str) -> list:
    """Список (label, ceiling_dict) — каждый потолок отдельно.

    Поддерживает drawing_set и client_multi.
    """
    try:
        data = json.loads(project_json_str or "{}")
    except Exception:
        data = {}
    result = []
    if data.get("type") == "client_multi":
        for pi, p in enumerate(data.get("projects") or []):
            if not isinstance(p, dict):
                continue
            pname = (p.get("name") or f"Проект {p.get('id') or pi + 1}").strip()
            inner = p.get("data") or {}
            ceilings = inner.get("ceilings") or []
            for ci, c in enumerate(ceilings):
                if not isinstance(c, dict):
                    continue
                rname = (c.get("name") or c.get("room_name") or f"Комната {ci + 1}").strip()
                label = f"{pname} · {rname}" if len(ceilings) > 1 or len(data.get("projects") or []) > 1 else (rname or pname)
                result.append((label, c))
        return result

    ceilings = data.get("ceilings") or []
    for ci, c in enumerate(ceilings):
        if not isinstance(c, dict):
            continue
        rname = (c.get("name") or c.get("room_name") or f"Комната {ci + 1}").strip()
        result.append((rname, c))
    return result


def _aggregates_from_ceiling(c: dict) -> dict:
    """Агрегаты по одному потолку."""
    film_area, profile_len = {}, {}
    lighting_qty, strip_len, cornice_len = {}, {}, {}
    if not isinstance(c, dict):
        return {"film_area": film_area, "profile_len": profile_len,
                "lighting_qty": lighting_qty, "strip_len": strip_len,
                "cornice_len": cornice_len}

    pts = c.get("pts") or c.get("points") or []
    pts_m = []
    for p in pts:
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            pts_m.append({"x": safe_float(p[0]), "y": safe_float(p[1])})
        elif isinstance(p, dict):
            pts_m.append({"x": safe_float(p.get("x")), "y": safe_float(p.get("y"))})
    area = _polygon_area_m2(pts_m)
    mat = c.get("m") or c.get("material") or c.get("material_type") or "Мат"
    if area > 0:
        film_area[mat] = film_area.get(mat, 0.0) + area

    sides_cm = c.get("s") or c.get("sides_cm") or []
    profiles = c.get("pr") or c.get("profiles") or []
    if not isinstance(profiles, list):
        profiles = []
    for i, s_cm in enumerate(sides_cm):
        pname = profiles[i] if i < len(profiles) else "Стандартный"
        profile_len[pname] = profile_len.get(pname, 0.0) + safe_float(s_cm) / 100.0

    for fx in (c.get("fx") or c.get("fixtures") or []):
        if not isinstance(fx, dict):
            continue
        t = str(fx.get("t") or fx.get("type") or "").lower()
        if t in ("s", "spot", "спот"):
            nm = fx.get("n") or fx.get("material") or "Спот (установка)"
            lighting_qty[nm] = lighting_qty.get(nm, 0) + 1
        elif t in ("t", "lp", "light_point", "point", "точка", "светильник"):
            nm = fx.get("n") or fx.get("material") or "Светильник (установка)"
            lighting_qty[nm] = lighting_qty.get(nm, 0) + 1
        elif t in ("c", "chandelier", "люстра"):
            nm = fx.get("n") or fx.get("material") or "Люстра (установка)"
            lighting_qty[nm] = lighting_qty.get(nm, 0) + 1
        elif t in ("k", "cornice", "карниз"):
            nm = fx.get("n") or fx.get("name") or "Карниз стандарт"
            len_m = safe_float(fx.get("len") if fx.get("len") is not None
                               else fx.get("length_cm"), 0) / 100.0
            cornice_len[nm] = cornice_len.get(nm, 0.0) + len_m
        elif t in ("p", "strip", "tr", "track", "полоса", "трек"):
            nm = fx.get("n") or fx.get("material") or "Световая полоса"
            len_m = safe_float(fx.get("len") if fx.get("len") is not None
                               else fx.get("length_cm"), 0) / 100.0
            strip_len[nm] = strip_len.get(nm, 0.0) + len_m

    return {"film_area": film_area, "profile_len": profile_len,
            "lighting_qty": lighting_qty, "strip_len": strip_len,
            "cornice_len": cornice_len}


def _collect_ceiling_aggregates(project_json_str: str) -> dict:
    """Суммарные агрегаты по всем потолкам (обратная совместимость)."""
    film_area, profile_len = {}, {}
    lighting_qty, strip_len, cornice_len = {}, {}, {}
    for _label, c in _iter_ceilings_with_labels(project_json_str):
        agg = _aggregates_from_ceiling(c)
        for k, v in agg["film_area"].items():
            film_area[k] = film_area.get(k, 0.0) + v
        for k, v in agg["profile_len"].items():
            profile_len[k] = profile_len.get(k, 0.0) + v
        for k, v in agg["lighting_qty"].items():
            lighting_qty[k] = lighting_qty.get(k, 0) + v
        for k, v in agg["strip_len"].items():
            strip_len[k] = strip_len.get(k, 0.0) + v
        for k, v in agg["cornice_len"].items():
            cornice_len[k] = cornice_len.get(k, 0.0) + v
    return {"film_area": film_area, "profile_len": profile_len,
            "lighting_qty": lighting_qty, "strip_len": strip_len,
            "cornice_len": cornice_len}


def _lines_from_aggregates(agg: dict, prices: dict) -> list:
    lines = []
    for nm, area in sorted(agg["film_area"].items()):
        if area <= 0:
            continue
        price = prices.get((PRICE_CAT_FILM, nm), 0.0)
        lines.append({"category": "film", "category_label": "🎞 Плёнка",
                      "name": nm, "qty": round(area, 2), "unit": "м²",
                      "price": price, "total": round(area * price, 2)})
    for nm, ln in sorted(agg["profile_len"].items()):
        if ln <= 0:
            continue
        price = prices.get((PRICE_CAT_PROFILE, nm), 0.0)
        lines.append({"category": "profile", "category_label": "📐 Профиль",
                      "name": nm, "qty": round(ln, 2), "unit": "пог.м",
                      "price": price, "total": round(ln * price, 2)})
    for nm, qty in sorted(agg["lighting_qty"].items()):
        if qty <= 0:
            continue
        price = prices.get((PRICE_CAT_LIGHTING, nm), 0.0)
        lines.append({"category": "lighting", "category_label": "💡 Освещение",
                      "name": nm, "qty": qty, "unit": "шт",
                      "price": price, "total": round(qty * price, 2)})
    for nm, ln in sorted(agg["strip_len"].items()):
        if ln <= 0:
            continue
        price = prices.get((PRICE_CAT_LIGHTING, nm), 0.0)
        lines.append({"category": "lighting", "category_label": "💡 Световые полосы",
                      "name": nm, "qty": round(ln, 2), "unit": "м",
                      "price": price, "total": round(ln * price, 2)})
    for nm, ln in sorted(agg["cornice_len"].items()):
        if ln <= 0:
            continue
        price = prices.get((PRICE_CAT_CORNICE, nm), 0.0)
        lines.append({"category": "cornice", "category_label": "🪟 Карнизы",
                      "name": nm, "qty": round(ln, 2), "unit": "пог.м",
                      "price": price, "total": round(ln * price, 2)})
    return lines


def calculate_project_cost(project_json_str: str,
                           discount_pct: float = 0.0,
                           mode: str = "sale") -> dict:
    """Смета с разбивкой по каждому потолку (комнате).

    Возвращает:
      rooms: [{name, lines, subtotal}, ...]
      lines: плоский список всех позиций (совместимость)
      subtotal, discount_pct, discount_amount, total, mode
    """
    prices = price_map(mode)
    rooms = []
    all_lines = []
    for label, ceiling in _iter_ceilings_with_labels(project_json_str):
        agg = _aggregates_from_ceiling(ceiling)
        room_lines = _lines_from_aggregates(agg, prices)
        room_sub = round(sum(l["total"] for l in room_lines), 2)
        if room_lines or True:
            # Всегда добавляем комнату, даже если пустая (видно в КП)
            if room_lines:
                rooms.append({
                    "name": label or "Комната",
                    "lines": room_lines,
                    "subtotal": room_sub,
                })
                for ln in room_lines:
                    # помечаем комнату для отладки/экспорта
                    tagged = dict(ln)
                    tagged["room"] = label
                    all_lines.append(tagged)

    # Если потолков не нашли — fallback на старую агрегацию
    if not rooms:
        agg = _collect_ceiling_aggregates(project_json_str)
        all_lines = _lines_from_aggregates(agg, prices)
        subtotal = round(sum(l["total"] for l in all_lines), 2)
        if all_lines:
            rooms = [{"name": "Потолок", "lines": all_lines, "subtotal": subtotal}]
    else:
        subtotal = round(sum(r["subtotal"] for r in rooms), 2)

    if mode == "purchase":
        return {
            "rooms": rooms,
            "lines": all_lines,
            "subtotal": subtotal,
            "discount_pct": 0.0,
            "discount_amount": 0.0,
            "total": subtotal,
            "mode": mode,
        }
    d_pct = max(0.0, min(100.0, float(discount_pct or 0)))
    discount_amount = round(subtotal * d_pct / 100.0, 2)
    total = round(subtotal - discount_amount, 2)
    return {
        "rooms": rooms,
        "lines": all_lines,
        "subtotal": subtotal,
        "discount_pct": d_pct,
        "discount_amount": discount_amount,
        "total": total,
        "mode": mode,
    }


def _aggregate_order_summary(calc: dict) -> list:
    """Сводка заказа: общие количества по каждой позиции (плёнка, профиль, свет…).

    Склеивает одинаковые name+unit+price из всех комнат.
    """
    from collections import OrderedDict
    merged = OrderedDict()
    rooms = calc.get("rooms") or []
    sources = []
    if rooms:
        for room in rooms:
            sources.extend(room.get("lines") or [])
    if not sources:
        sources = calc.get("lines") or []
    for ln in sources:
        key = (
            ln.get("category") or "",
            ln.get("category_label") or "",
            str(ln.get("name") or "").strip(),
            str(ln.get("unit") or "").strip(),
            round(float(ln.get("price") or 0), 4),
        )
        if key not in merged:
            merged[key] = {
                "category": key[0],
                "category_label": key[1],
                "name": key[2],
                "unit": key[3],
                "price": float(ln.get("price") or 0),
                "qty": 0.0,
                "total": 0.0,
            }
        merged[key]["qty"] += float(ln.get("qty") or 0)
        merged[key]["total"] += float(ln.get("total") or 0)
    result = []
    for v in merged.values():
        v["qty"] = round(v["qty"], 2) if v["unit"] != "шт" else int(round(v["qty"]))
        v["total"] = round(v["total"], 2)
        result.append(v)
    # Порядок категорий как в смете
    order = {"film": 0, "profile": 1, "cornice": 2, "lighting": 3}
    result.sort(key=lambda x: (order.get(x["category"], 9), x["name"]))
    return result


def format_kp_text(lead: dict, calc: dict) -> str:
    name = lead.get("name") or "—"
    created = format_date_ddmmyyyy(lead.get("created_at"))
    out = [
        f"💼 *Коммерческое предложение* ({BRAND_NAME})",
        f"от {created}",
        "",
        f"👤 {md_escape(name)}",
        f"🏠 {md_escape(lead.get('address') or '—')}",
        "",
        "━━━━━━━━━━━━━━━━━━━━━",
    ]

    rooms = calc.get("rooms") or []
    multi = len(rooms) > 1

    if multi:
        out.append("*Смета по потолкам:*")
        out.append("")
        for i, room in enumerate(rooms, 1):
            rname = room.get("name") or f"Потолок {i}"
            out.append(f"🏠 *{i}. {md_escape(rname)}*")
            by_cat = {}
            for l in room.get("lines") or []:
                by_cat.setdefault(l["category_label"], []).append(l)
            if not by_cat:
                out.append("  _Позиции не рассчитаны._")
            else:
                for cat_label, items in by_cat.items():
                    out.append(f"  *{cat_label}*")
                    for it in items:
                        out.append(
                            f"    • {md_escape(it['name'])}: "
                            f"{it['qty']} {it['unit']} × {fmt_money(it['price'])} = "
                            f"*{fmt_money(it['total'])}* BYN"
                        )
            out.append(
                f"  💵 *Итого по потолку: {fmt_money(room.get('subtotal') or 0)} BYN*"
            )
            out.append("")
    else:
        out.append("*Смета:*")
        out.append("")
        if rooms and rooms[0].get("name"):
            out.append(f"🏠 {md_escape(rooms[0]['name'])}")
            out.append("")
        flat = []
        if rooms:
            for room in rooms:
                flat.extend(room.get("lines") or [])
        if not flat:
            flat = calc.get("lines") or []
        by_cat = {}
        for l in flat:
            by_cat.setdefault(l["category_label"], []).append(l)
        if not by_cat:
            out.append("_Позиции не рассчитаны._")
        else:
            for cat_label, items in by_cat.items():
                out.append(f"*{cat_label}*")
                for it in items:
                    out.append(
                        f"  • {md_escape(it['name'])}: "
                        f"{it['qty']} {it['unit']} × {fmt_money(it['price'])} = "
                        f"*{fmt_money(it['total'])}* BYN"
                    )
                out.append("")

    # ---- Сводка по всему заказу — только если потолков больше одного ----
    if multi:
        summary = _aggregate_order_summary(calc)
        if summary:
            out.append("━━━━━━━━━━━━━━━━━━━━━")
            out.append("*📦 Сводка по заказу (всего):*")
            out.append("")
            by_cat = {}
            for it in summary:
                by_cat.setdefault(it["category_label"] or "Прочее", []).append(it)
            for cat_label, items in by_cat.items():
                out.append(f"*{cat_label}*")
                for it in items:
                    out.append(
                        f"  • {md_escape(it['name'])}: "
                        f"*{it['qty']}* {it['unit']} × {fmt_money(it['price'])} = "
                        f"*{fmt_money(it['total'])}* BYN"
                    )
                out.append("")

    out.append("━━━━━━━━━━━━━━━━━━━━━")
    out.append(f"Сумма по смете: *{fmt_money(calc.get('subtotal') or 0)} BYN*")
    if float(calc.get("discount_pct") or 0) > 0:
        out.append(
            f"Скидка {fmt_money(calc['discount_pct'])}%: "
            f"*-{fmt_money(calc.get('discount_amount') or 0)} BYN*"
        )
    out.append(f"💰 *ИТОГО ЗАКАЗА: {fmt_money(calc.get('total') or 0)} BYN*")
    out.append("")
    out.append(f"📞 {BRAND_PHONE}")
    text = "\n".join(out)
    # Telegram limit ~4096; длинные мульти-сметы обрезаем с пометкой
    if len(text) > 3900:
        text = text[:3850] + "\n\n_…смета сокращена. Полная версия — в PDF._"
    return text


# ======================== NOTIFY ========================

async def notify_admin(bot, text: str, reply_markup=None) -> bool:
    """Отправляет сообщение администратору и возвращает факт успешной доставки."""
    if not ADMIN_CHAT_ID:
        return False
    try:
        await bot.send_message(chat_id=ADMIN_CHAT_ID, text=text[:4000],
                               parse_mode=ParseMode.MARKDOWN,
                               reply_markup=reply_markup,
                               disable_web_page_preview=True)
        return True
    except Exception as e:
        err_text = str(e).lower()
        if "can't parse entities" not in err_text and "parse entities" not in err_text:
            logger.warning("notify_admin: %s", e)
            return False
    try:
        await bot.send_message(chat_id=ADMIN_CHAT_ID, text=text[:4000],
                               reply_markup=reply_markup,
                               disable_web_page_preview=True)
        return True
    except Exception as e2:
        logger.warning("notify_admin (no md): %s", e2)
        return False

# ======================== ЗАМЕТКИ К ЗАЯВКЕ ========================

def set_lead_notes(lead_id: int, notes: str) -> bool:
    notes = (notes or "").strip()[:2000]
    return update_lead(lead_id, notes=notes)


def append_lead_note(lead_id: int, note: str, author: str = "admin") -> bool:
    lead = get_lead(lead_id)
    if not lead:
        return False
    old = (lead.get("notes") or "").strip()
    stamp = local_now().strftime("%d.%m.%Y %H:%M")
    line = f"[{stamp} {author}] {(note or '').strip()}"
    new_notes = (old + "\n" + line).strip() if old else line
    return update_lead(lead_id, notes=new_notes[:4000])


# ======================== ФОТО ОБЪЕКТА ========================

def add_object_photo(telegram_id: int, file_id: str, file_unique_id: str = None,
                     caption: str = None, lead_id: int = None,
                     max_count: int = None) -> int | None:
    """Сохраняет фото; max_count проверяется атомарно при конкурентных загрузках."""
    file_id = (file_id or "").strip()
    if not file_id:
        raise ValueError("Не указан Telegram file_id фотографии")
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if max_count is not None:
            count = conn.execute(
                "SELECT COUNT(*) FROM object_photos WHERE telegram_id = ?",
                (int(telegram_id),),
            ).fetchone()[0]
            if int(count) >= max(0, int(max_count)):
                conn.rollback()
                return None
        cur = conn.execute(
            """INSERT INTO object_photos
               (telegram_id, lead_id, file_id, file_unique_id, caption, created_at)
               VALUES (?,?,?,?,?,?)""",
            (int(telegram_id), lead_id, file_id, file_unique_id,
             (caption or "")[:500], now_str()))
        pid = int(cur.lastrowid)
        conn.commit()
        return pid
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_object_photos(telegram_id: int = None, lead_id: int = None, limit: int = 20) -> list:
    conn = get_conn()
    try:
        if lead_id is not None:
            rows = conn.execute(
                "SELECT * FROM object_photos WHERE lead_id = ? ORDER BY id DESC LIMIT ?",
                (int(lead_id), limit)).fetchall()
        elif telegram_id is not None:
            rows = conn.execute(
                "SELECT * FROM object_photos WHERE telegram_id = ? ORDER BY id DESC LIMIT ?",
                (int(telegram_id), limit)).fetchall()
        else:
            rows = []
        return [dict(r) for r in rows]
    finally:
        conn.close()


def count_object_photos(telegram_id: int = None, lead_id: int = None) -> int:
    conn = get_conn()
    try:
        if lead_id is not None:
            row = conn.execute(
                "SELECT COUNT(*) FROM object_photos WHERE lead_id = ?",
                (int(lead_id),)).fetchone()
        elif telegram_id is not None:
            row = conn.execute(
                "SELECT COUNT(*) FROM object_photos WHERE telegram_id = ?",
                (int(telegram_id),)).fetchone()
        else:
            return 0
        return int(row[0] or 0) if row else 0
    finally:
        conn.close()


def delete_object_photo(photo_id: int) -> bool:
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM object_photos WHERE id = ?", (int(photo_id),))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def link_photos_to_lead(telegram_id: int, lead_id: int) -> int:
    """Привязывает фото клиента без lead_id к только что созданной заявке."""
    conn = get_conn()
    try:
        cur = conn.execute(
            "UPDATE object_photos SET lead_id = ? WHERE telegram_id = ? AND lead_id IS NULL",
            (int(lead_id), int(telegram_id)))
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


# ======================== КАЛЕНДАРЬ МОНТАЖЕЙ ========================

def set_calendar_busy(date_str: str, is_busy: bool = True, note: str = None) -> bool:
    """date_str = YYYY-MM-DD. is_busy=True — дата занята/выходной админа."""
    date_str = str(date_str)[:10]
    conn = get_conn()
    try:
        conn.execute(
            """INSERT INTO install_calendar (date, is_busy, note, updated_at)
               VALUES (?,?,?,?)
               ON CONFLICT(date) DO UPDATE SET
                 is_busy=excluded.is_busy,
                 note=COALESCE(excluded.note, install_calendar.note),
                 updated_at=excluded.updated_at""",
            (date_str, 1 if is_busy else 0, (note or "")[:200] or None, now_str()))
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


def get_calendar_entry(date_str: str):
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM install_calendar WHERE date = ?",
            (str(date_str)[:10],)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_calendar_busy(from_date: str = None, to_date: str = None) -> list:
    conn = get_conn()
    try:
        q = "SELECT * FROM install_calendar WHERE is_busy = 1"
        params = []
        if from_date:
            q += " AND date >= ?"
            params.append(str(from_date)[:10])
        if to_date:
            q += " AND date <= ?"
            params.append(str(to_date)[:10])
        q += " ORDER BY date ASC"
        rows = conn.execute(q, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def is_date_available_for_install(date_str: str, slot: str = None) -> bool:
    from services.calendar_svc import is_date_available_for_install as _ida
    return _ida(date_str, slot=slot)



def get_available_install_dates(days_ahead: int = 21, max_dates: int = 14) -> list:
    """Список свободных дат YYYY-MM-DD для выбора клиентом (только будни, свободные)."""
    from datetime import date, timedelta
    today = local_today()
    result = []
    for i in range(0, days_ahead + 1):
        d = today + timedelta(days=i)
        ds = d.strftime("%Y-%m-%d")
        if is_date_available_for_install(ds):
            result.append(ds)
            if len(result) >= max_dates:
                break
    return result


def list_scheduled_installs(from_date: str = None, to_date: str = None) -> list:
    """Прокси к services.calendar_svc (единая реализация со слотами)."""
    from services.calendar_svc import list_scheduled_installs as _list
    return _list(from_date=from_date, to_date=to_date)


# ======================== ГОРЯЧИЕ КЛИЕНТЫ ========================

def find_hot_clients(min_projects: int = 2, days_since_notify: int = 3) -> list:
    """
    Клиенты с project_count >= min_projects, без заявки (lead_at IS NULL),
    не уведомлялись последние days_since_notify дней.
    """
    now = local_now()
    notify_cutoff = (now - timedelta(days=max(0, int(days_since_notify)))).strftime("%Y-%m-%d %H:%M:%S")
    seen_cutoff = (now - timedelta(days=60)).strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT c.telegram_id, c.username, c.full_name, c.name, c.phone,
                   c.source, c.project_count, c.last_seen_at, c.hot_notified_at,
                   (SELECT COUNT(*) FROM client_projects p
                    WHERE p.telegram_id = c.telegram_id) AS projects_n
            FROM clients c
            WHERE c.lead_at IS NULL
              AND c.status NOT IN ('lead', 'customer')
              AND (
                COALESCE(c.project_count, 0) >= ?
                OR (SELECT COUNT(*) FROM client_projects p
                    WHERE p.telegram_id = c.telegram_id) >= ?
              )
              AND (c.hot_notified_at IS NULL OR datetime(c.hot_notified_at) <= datetime(?))
              AND datetime(c.last_seen_at) >= datetime(?)
            ORDER BY projects_n DESC, c.last_seen_at DESC
            LIMIT 30
        """, (min_projects, min_projects, notify_cutoff, seen_cutoff)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def mark_hot_notified(telegram_id: int) -> bool:
    return update_client(telegram_id, hot_notified_at=now_str())


# ======================== ПРОЕКТ: обновление на месте ========================

def update_client_project_json(pid: int, tg_id: int, project_json: str) -> bool:
    """Перезаписывает project_json существующего проекта (редактирование на месте)."""
    from project_normalize import normalize_project_json_str, normalize_project_payload
    project_json = normalize_project_json_str(project_json)
    try:
        payload = json.loads(project_json)
    except Exception:
        payload = {}
    rooms, fixtures = _analyze_payload_for_meta(payload)
    now = now_str()
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            """UPDATE client_projects
               SET project_json=?, rooms_count=?, fixtures_count=?,
                   updated_at=?, version = COALESCE(version,1) + 1
               WHERE id=? AND telegram_id=?""",
            (project_json, rooms, fixtures, now, int(pid), int(tg_id)),
        )
        ok = cur.rowcount > 0
        if ok:
            latest = conn.execute(
                "SELECT project_json FROM client_projects WHERE telegram_id = ? "
                "ORDER BY id DESC LIMIT 1",
                (int(tg_id),),
            ).fetchone()
            count = conn.execute(
                "SELECT COUNT(*) FROM client_projects WHERE telegram_id = ?",
                (int(tg_id),),
            ).fetchone()[0]
            conn.execute(
                "UPDATE clients SET project_json = ?, project_updated_at = ?, "
                "last_project_saved_at = ?, project_count = ? WHERE telegram_id = ?",
                (latest["project_json"] if latest else None, now, now,
                 int(count), int(tg_id)),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if ok:
        log_event(tg_id, "project_updated", {"pid": pid, "rooms": rooms})
    return ok


def set_lead_status(lead_id: int, status: str, **extra) -> bool:
    fields = {"status": status, "status_changed_at": now_str()}
    if status in (LEAD_CONTACTED,):
        fields.setdefault("contacted_at", now_str())
    if status == LEAD_KP_SENT:
        fields.setdefault("kp_sent_at", now_str())
    fields.update(extra)
    return update_lead(lead_id, **fields)


def mark_prepay(lead_id: int, amount: float) -> bool:
    """Фиксирует положительную предоплату, не превышающую сумму заказа."""
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(amount) or amount <= 0:
        return False
    lead = get_lead(int(lead_id))
    if not lead:
        return False
    total = safe_float(lead.get("final_total"), 0)
    if total <= 0 and lead.get("project_json"):
        try:
            total = safe_float(calculate_project_cost(lead["project_json"], mode="sale").get("total"), 0)
        except Exception:
            total = 0
    if total <= 0 or amount > total:
        return False
    return set_lead_status(
        lead_id, LEAD_PREPAY,
        prepay_amount=amount,
        prepay_at=now_str(),
    )


def get_selected_project_json_for_lead(tg_id: int, project_id: int = None) -> str:
    """Один выбранный проект клиента для заявки на расчёт."""
    if project_id:
        p = get_client_project(int(project_id), tg_id=int(tg_id))
        if p and p.get("project_json"):
            return p["project_json"]
    # fallback — последний
    last = get_last_project_json(tg_id)
    return last or json.dumps({"type": "drawing_set", "ceilings": []}, ensure_ascii=False)
