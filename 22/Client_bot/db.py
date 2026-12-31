import sqlite3
import logging
import os
import shutil
from pathlib import Path
from datetime import datetime
from config import DB_PATH, BACKUP_DIR, local_now

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 3


def get_conn(timeout=5):
    # SQLite не создаёт родительские каталоги автоматически.
    db_parent = os.path.dirname(os.path.abspath(DB_PATH))
    os.makedirs(db_parent, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=timeout, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
    except sqlite3.Error as e:
        logger.warning("pragma: %s", e)
    return conn


def _ensure_schema_meta(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    row = conn.execute(
        "SELECT value FROM schema_meta WHERE key = 'version'"
    ).fetchone()
    if not row:
        conn.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('version', '0')"
        )
        return 0
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return 0


def _set_schema_version(conn, version: int):
    conn.execute(
        "INSERT INTO schema_meta (key, value) VALUES ('version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(version),),
    )


def _add_column(conn, table, column, typedef):
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {typedef}")
        logger.info("migration: %s.%s added", table, column)
        return True
    except sqlite3.OperationalError:
        return False


def _safe_index(conn, sql: str):
    """CREATE INDEX — не падаем, если колонки ещё нет или индекс уже есть."""
    try:
        conn.execute(sql)
    except sqlite3.OperationalError as e:
        logger.warning("index skip: %s (%s)", e, sql[:80])


def init_db():
    conn = get_conn()
    version = _ensure_schema_meta(conn)

    # 1) Таблицы (без индексов на «новые» колонки — они могут появиться только в миграции)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS clients (
            telegram_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            first_name TEXT,
            language_code TEXT,
            name TEXT,
            phone TEXT,
            address TEXT,
            source TEXT,
            source_type TEXT,
            trial_started_at TEXT,
            trial_ends_at TEXT,
            status TEXT DEFAULT 'new',
            project_json TEXT,
            project_updated_at TEXT,
            project_count INTEGER DEFAULT 0,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT,
            open_count INTEGER DEFAULT 1,
            lead_at TEXT,
            order_id INTEGER,
            followup_count INTEGER DEFAULT 0,
            followup_last_at TEXT,
            snooze_until TEXT,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS client_projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            name TEXT,
            project_json TEXT NOT NULL,
            rooms_count INTEGER DEFAULT 1,
            fixtures_count INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            name TEXT,
            phone TEXT,
            address TEXT,
            preferred_time TEXT,
            comment TEXT,
            project_json TEXT,
            source TEXT,
            status TEXT DEFAULT 'new',
            created_at TEXT NOT NULL,
            contacted_at TEXT,
            order_id INTEGER
        );

        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            payload TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS price_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            name TEXT NOT NULL,
            unit TEXT NOT NULL,
            purchase_price REAL NOT NULL DEFAULT 0,
            sale_price REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS object_photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            lead_id INTEGER,
            file_id TEXT NOT NULL,
            file_unique_id TEXT,
            caption TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS install_calendar (
            date TEXT PRIMARY KEY,
            is_busy INTEGER NOT NULL DEFAULT 1,
            note TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS message_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER,
            template_key TEXT,
            lead_id INTEGER,
            created_at TEXT NOT NULL
        );
    """)

    # 2) Миграции колонок (безопасно для уже существующей БД)
    cols = [
        ("clients", "hot_notified_at", "TEXT"),
        ("clients", "notes", "TEXT"),
        ("clients", "username", "TEXT"),
        ("clients", "full_name", "TEXT"),
        ("clients", "first_name", "TEXT"),
        ("clients", "language_code", "TEXT"),
        ("clients", "name", "TEXT"),
        ("clients", "phone", "TEXT"),
        ("clients", "address", "TEXT"),
        ("clients", "source", "TEXT"),
        ("clients", "source_type", "TEXT"),
        ("clients", "trial_started_at", "TEXT"),
        ("clients", "trial_ends_at", "TEXT"),
        ("clients", "project_json", "TEXT"),
        ("clients", "project_updated_at", "TEXT"),
        ("clients", "project_count", "INTEGER DEFAULT 0"),
        ("clients", "last_seen_at", "TEXT"),
        ("clients", "open_count", "INTEGER DEFAULT 1"),
        ("clients", "lead_at", "TEXT"),
        ("clients", "order_id", "INTEGER"),
        ("clients", "followup_count", "INTEGER DEFAULT 0"),
        ("clients", "followup_last_at", "TEXT"),
        ("clients", "snooze_until", "TEXT"),
        ("clients", "last_project_saved_at", "TEXT"),
        ("clients", "offer_code", "TEXT"),
        ("client_projects", "parent_id", "INTEGER"),
        ("client_projects", "version", "INTEGER DEFAULT 1"),
        ("leads", "kind", "TEXT DEFAULT 'visit'"),
        ("leads", "calc_json", "TEXT"),
        ("leads", "kp_sent_at", "TEXT"),
        ("leads", "install_date", "TEXT"),
        ("leads", "install_slot", "TEXT"),
        ("leads", "final_total", "REAL"),
        ("leads", "prepay_amount", "REAL"),
        ("leads", "prepay_at", "TEXT"),
        ("leads", "notes", "TEXT"),
        ("leads", "postponed_until", "TEXT"),
        ("leads", "status_changed_at", "TEXT"),
        ("leads", "last_reminded_at", "TEXT"),
        ("leads", "crew", "TEXT"),
        ("leads", "comment", "TEXT"),
        ("leads", "project_json", "TEXT"),
        ("leads", "source", "TEXT"),
        ("leads", "contacted_at", "TEXT"),
        ("leads", "order_id", "INTEGER"),
        ("price_items", "purchase_price", "REAL NOT NULL DEFAULT 0"),
        ("price_items", "sale_price", "REAL NOT NULL DEFAULT 0"),
        ("object_photos", "kind", "TEXT DEFAULT 'object'"),
        ("install_calendar", "capacity", "INTEGER"),
        ("message_log", "send_status", "TEXT NOT NULL DEFAULT 'sent'"),
    ]
    for tbl, col, typedef in cols:
        _add_column(conn, tbl, col, typedef)

    # Старый столбец price → sale_price
    try:
        cols_pi = [r[1] for r in conn.execute("PRAGMA table_info(price_items)").fetchall()]
        if "price" in cols_pi:
            conn.execute(
                "UPDATE price_items SET sale_price = price "
                "WHERE sale_price = 0 AND price > 0"
            )
    except Exception:
        pass

    # 3) Индексы — только после миграций колонок
    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_clients_status ON clients(status)",
        "CREATE INDEX IF NOT EXISTS idx_clients_source ON clients(source)",
        "CREATE INDEX IF NOT EXISTS idx_projects_tg ON client_projects(telegram_id)",
        "CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status)",
        "CREATE INDEX IF NOT EXISTS idx_leads_created ON leads(created_at)",
        "CREATE INDEX IF NOT EXISTS idx_leads_install ON leads(install_date)",
        "CREATE INDEX IF NOT EXISTS idx_leads_status_changed ON leads(status_changed_at)",
        "CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type)",
        "CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at)",
        "CREATE INDEX IF NOT EXISTS idx_events_tg ON events(telegram_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_price_cat_name ON price_items(category, name)",
        "CREATE INDEX IF NOT EXISTS idx_price_cat ON price_items(category)",
        "CREATE INDEX IF NOT EXISTS idx_photos_tg ON object_photos(telegram_id)",
        "CREATE INDEX IF NOT EXISTS idx_photos_lead ON object_photos(lead_id)",
        "CREATE INDEX IF NOT EXISTS idx_photos_kind ON object_photos(kind)",
        "CREATE INDEX IF NOT EXISTS idx_calendar_date ON install_calendar(date)",
    ]
    for sql in indexes:
        _safe_index(conn, sql)

    # 4) Дефолтный прайс, если пусто
    from datetime import datetime as _dt
    now = _dt.now().strftime("%Y-%m-%d %H:%M:%S")
    row = conn.execute("SELECT COUNT(*) FROM price_items").fetchone()
    if row and row[0] == 0:
        defaults = [
            ("film", "Мат", "м²", 14, 20),
            ("film", "Глянец", "м²", 17, 25),
            ("film", "Сатин", "м²", 15, 22),
            ("profile", "Стандартный", "пог.м", 3, 5),
            ("profile", "Теневой", "пог.м", 5, 8),
            ("profile", "Парящий", "пог.м", 8, 12),
            ("cornice", "Карниз стандарт", "пог.м", 6, 10),
            ("cornice", "Карниз скрытый", "пог.м", 10, 15),
            ("cornice", "Карниз декоративный", "пог.м", 14, 20),
            ("lighting", "Спот (установка)", "шт", 15, 25),
            ("lighting", "Светильник (установка)", "шт", 15, 25),
            ("lighting", "Люстра (установка)", "шт", 25, 40),
            ("lighting", "Световая полоса", "м", 18, 30),
            ("lighting", "Трековая система", "м", 28, 45),
        ]
        for cat, name, unit, pp, sp in defaults:
            conn.execute(
                """INSERT INTO price_items
                   (category, name, unit, purchase_price, sale_price, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (cat, name, unit, pp, sp, now, now),
            )

    _set_schema_version(conn, SCHEMA_VERSION)
    conn.commit()
    conn.close()
    logger.info("DB initialized: %s (schema v%s)", DB_PATH, SCHEMA_VERSION)


def _sqlite_readonly_uri(path: str) -> str:
    """Формирует корректный SQLite URI и для Windows-путей, и для POSIX."""
    return Path(os.path.abspath(path)).as_uri() + "?mode=ro"

def _validate_sqlite_file(path: str) -> None:
    """Проверяет, что файл является целой SQLite-БД."""
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        raise ValueError(f"Файл базы данных пуст или не существует: {path}")
    check = sqlite3.connect(_sqlite_readonly_uri(path), uri=True)
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise ValueError(f"Повреждённая SQLite-БД: {result[0] if result else 'нет результата'}")
    finally:
        check.close()


def _validate_application_db(path: str) -> None:
    """Проверяет таблицы и обязательные поля базы именно этого бота."""
    conn = sqlite3.connect("file:" + os.path.abspath(path) + "?mode=ro", uri=True)
    try:
        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        required = {
            "clients": {"telegram_id", "status", "first_seen_at"},
            "leads": {"id", "telegram_id", "status", "created_at"},
            "client_projects": {"id", "telegram_id", "project_json", "created_at", "updated_at"},
        }
        for table, required_columns in required.items():
            if table not in tables:
                raise ValueError(f"В базе отсутствует обязательная таблица: {table}")
            actual_columns = {
                row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            missing = sorted(required_columns - actual_columns)
            if missing:
                raise ValueError(
                    f"В таблице {table} отсутствуют обязательные поля: "
                    + ", ".join(missing)
                )
    finally:
        conn.close()

def backup_db(reason: str = "manual", preserve_path: str | None = None) -> str:
    """Создаёт согласованную резервную копию, включая данные из WAL."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = local_now().strftime("%Y%m%d_%H%M%S_%f")
    safe_reason = "".join(c if c.isalnum() or c in "-_" else "_" for c in reason)[:40]
    dest = os.path.join(BACKUP_DIR, f"client_bot_{ts}_{safe_reason}.db")
    temp = dest + ".tmp"
    source = target = None
    try:
        source = get_conn()
        target = sqlite3.connect(temp)
        source.backup(target)
        target.close()
        target = None
        source.close()
        source = None
        _validate_sqlite_file(temp)
        os.replace(temp, dest)
    except Exception:
        if target is not None:
            target.close()
        if source is not None:
            source.close()
        try:
            if os.path.exists(temp):
                os.remove(temp)
        except OSError:
            pass
        raise

    logger.info("DB backup: %s (%s)", dest, reason)
    try:
        files = sorted([
            f for f in os.listdir(BACKUP_DIR)
            if f.startswith("client_bot_") and f.endswith(".db")
        ], reverse=True)
        preserved = os.path.abspath(preserve_path) if preserve_path else None
        for old in files[30:]:
            old_path = os.path.abspath(os.path.join(BACKUP_DIR, old))
            if old_path == preserved:
                continue
            os.remove(old_path)
    except Exception as e:
        logger.warning("cleanup backups: %s", e)
    return dest

def list_backups(limit: int = 15) -> list:
    if not os.path.isdir(BACKUP_DIR):
        return []
    files = []
    for name in sorted(os.listdir(BACKUP_DIR), reverse=True):
        if not (name.startswith("client_bot_") and name.endswith(".db")):
            continue
        path = os.path.join(BACKUP_DIR, name)
        try:
            st = os.stat(path)
            files.append({
                "name": name,
                "path": path,
                "size": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
        except OSError:
            continue
        if len(files) >= limit:
            break
    return files


def restore_db_from_path(src_path: str) -> str:
    """Проверяет резервную копию и восстанавливает данные через SQLite Backup API.

    Не заменяет файл БД через os.replace: при работающем боте это может
    конфликтовать с открытыми соединениями и WAL-файлами, особенно на Windows.
    Backup API обновляет содержимое рабочей БД согласованно.
    """
    src_path = os.path.abspath(src_path)
    if not os.path.isfile(src_path):
        raise FileNotFoundError(src_path)
    _validate_sqlite_file(src_path)
    _validate_application_db(src_path)

    db_path = os.path.abspath(DB_PATH)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    if os.path.exists(db_path) and os.path.samefile(src_path, db_path):
        raise ValueError("Нельзя восстановить базу из того же файла")

    # Сначала сохраняем текущую рабочую БД. Если этот шаг не удался,
    # восстановление не начинается.
    if os.path.isfile(db_path):
        backup_db(reason="before_restore", preserve_path=src_path)

    source = target = None
    try:
        source = sqlite3.connect(
            _sqlite_readonly_uri(src_path), uri=True, timeout=30
        )
        target = sqlite3.connect(db_path, timeout=30)
        target.execute("PRAGMA busy_timeout=30000")
        source.backup(target, pages=256, sleep=0.1)

        result = target.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise ValueError(
                f"Восстановленная БД не прошла проверку: "
                f"{result[0] if result else 'нет результата'}"
            )
        target.commit()
    except Exception:
        if target is not None:
            target.rollback()
        raise
    finally:
        if target is not None:
            target.close()
        if source is not None:
            source.close()

    # Backup may come from an older bot version. Apply schema migrations
    # immediately so the running process can safely use the restored DB.
    init_db()
    logger.info("DB restored from %s", src_path)
    return db_path
