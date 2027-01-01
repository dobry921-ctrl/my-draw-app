"""Базовые тесты нормализации проекта и календаря слотов."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

os.environ.setdefault("BOT_TOKEN", "0:TEST")
os.environ.setdefault("ADMIN_CHAT_ID", "1")
os.environ.setdefault("INSTALL_DAY_CAPACITY", "2")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_fd)
os.environ["DB_PATH"] = _db_path


class TestNormalize(unittest.TestCase):
    def test_env_example_does_not_override_legacy_database_detection(self):
        env_example = os.path.join(ROOT, ".env.example")
        with open(env_example, "r", encoding="utf-8") as file:
            active_db_paths = [
                line.strip() for line in file
                if line.strip().startswith("DB_PATH=")
            ]
        self.assertEqual(active_db_paths, [])
    def test_normalize_ceiling(self):
        from project_normalize import normalize_project_payload, validate_project
        raw = {"type": "drawing_set", "ceilings": [{"points": [[0, 0], [4, 0], [4, 3], [0, 3]],
            "sides_cm": [400, 300, 400, 300], "material": "Мат", "color": "Белый",
            "profiles": ["Стандартный"] * 4, "fixtures": [{"type": "spot", "x": 1.0, "y": 1.5},
            {"t": "c", "x": 2.0, "y": 1.5}]}]}
        norm = normalize_project_payload(raw)
        self.assertEqual(norm["type"], "drawing_set")
        self.assertEqual(len(norm["ceilings"]), 1)
        c = norm["ceilings"][0]
        self.assertEqual(len(c["pts"]), 4)
        self.assertEqual(c["m"], "Мат")
        self.assertEqual(len(c["fx"]), 2)
        self.assertEqual(c["fx"][0]["type"], "spot")
        self.assertEqual(c["fx"][1]["type"], "chandelier")
        self.assertEqual(validate_project(norm), [])

    def test_non_finite_coordinates_are_sanitized(self):
        from project_normalize import normalize_project_payload
        normalized = normalize_project_payload({"ceilings": [{
            "pts": [[float("nan"), 0], [1, 0], [1, float("inf")], [0, 1]],
            "s": [1, 1, 1, 1],
        }]})
        points = normalized["ceilings"][0]["pts"]
        self.assertEqual(points[0][0], 0.0)
        self.assertEqual(points[2][1], 0.0)

    def test_oversized_project_arrays_are_bounded(self):
        from project_normalize import normalize_project_payload, MAX_CEILINGS, MAX_POINTS_PER_CEILING
        raw = {"ceilings": [
            {"pts": [[i, i] for i in range(MAX_POINTS_PER_CEILING + 20)]}
            for _ in range(MAX_CEILINGS + 5)
        ]}
        normalized = normalize_project_payload(raw)
        self.assertEqual(len(normalized["ceilings"]), MAX_CEILINGS)
        self.assertEqual(len(normalized["ceilings"][0]["pts"]), MAX_POINTS_PER_CEILING)

    def test_deeply_nested_multi_project_payload_is_bounded(self):
        from project_normalize import normalize_project_payload
        payload = {"type": "drawing_set", "ceilings": []}
        for _ in range(20):
            payload = {"type": "client_multi", "projects": [{"data": payload}]}
        normalized = normalize_project_payload(payload)
        self.assertEqual(normalized["type"], "client_multi")

    def test_track_metadata_survives_normalization(self):
        from project_normalize import normalize_project_payload
        raw = {"ceilings": [{
            "pts": [[0, 0], [4, 0], [4, 3], [0, 3]],
            "fx": [{
                "t": "tr", "pts": [[0.5, 0.5], [3.5, 0.5]],
                "modules": [{"type": "spot", "offset": 35}],
                "module_config": {"color": "graphite"},
                "custom_editor_flag": True,
            }],
            "room_custom_property": "keep-me",
        }]}
        normalized = normalize_project_payload(raw)
        ceiling = normalized["ceilings"][0]
        track = ceiling["fx"][0]
        self.assertEqual(track["type"], "track")
        self.assertEqual(track["modules"][0]["offset"], 35)
        self.assertEqual(track["module_config"]["color"], "graphite")
        self.assertTrue(track["custom_editor_flag"])
        self.assertEqual(ceiling["room_custom_property"], "keep-me")

    def test_track_modules_survive_editor_restore_conversion(self):
        from helpers import _compact_ceiling_to_edit
        ceiling = {
            "pts": [[0, 0], [4, 0], [4, 3], [0, 3]],
            "fx": [{
                "t": "tr",
                "pts": [[0.5, 0.5], [3.5, 0.5]],
                "track_modules": [
                    {"id": 1, "type": "linear", "position": 0.35, "aim": 0},
                    {"id": 2, "type": "spot", "position": 0.7, "aim": 0},
                ],
                "track_modules_manual_v2": True,
                "track_module_type": "linear",
            }],
        }
        restored = _compact_ceiling_to_edit(ceiling)
        track = restored["fixtures"][0]
        self.assertEqual(track["type"], "track")
        self.assertEqual(len(track["track_modules"]), 2)
        self.assertEqual(track["track_modules"][0]["type"], "linear")
        self.assertTrue(track["track_modules_manual_v2"])
        self.assertEqual(track["track_module_type"], "linear")

    def test_preview_contains_all_rooms_and_track(self):
        from drawing import generate_preview_from_payload
        from io import BytesIO
        payload = {"ceilings": [
            {"name": "Комната 1", "pts": [[0, 0], [4, 0], [4, 3], [0, 3]],
             "s": [400, 300, 400, 300], "fx": []},
            {"name": "Комната 2", "pts": [[0, 0], [3, 0], [3, 2], [0, 2]],
             "s": [300, 200, 300, 200],
             "fx": [{"t": "tr", "pts": [[0.5, 0.5], [2.5, 0.5]]}]},
        ]}
        preview = generate_preview_from_payload(payload)
        self.assertIsInstance(preview, BytesIO)
        self.assertTrue(preview.getvalue().startswith(b"\x89PNG\r\n\x1a\n"))


class TestTimezone(unittest.TestCase):
    def test_local_clock_is_timezone_aware(self):
        from config import TIMEZONE, local_now, local_today
        now = local_now()
        self.assertIsNotNone(now.tzinfo)
        self.assertEqual(now.tzinfo.key, TIMEZONE)
        self.assertEqual(local_today(), now.date())


class TestCalendar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from db import init_db
        init_db()

    def test_weekend_blocked(self):
        from datetime import timedelta
        from config import local_today
        from services.calendar_svc import is_date_available_for_install
        today = local_today()
        days_to_saturday = (5 - today.weekday()) % 7
        saturday = today + timedelta(days=days_to_saturday or 7)
        weekday = today + timedelta(days=1)
        while weekday.weekday() >= 5:
            weekday += timedelta(days=1)
        self.assertFalse(is_date_available_for_install(saturday.strftime("%Y-%m-%d")))
        self.assertTrue(is_date_available_for_install(weekday.strftime("%Y-%m-%d")))

    def test_slots_and_busy(self):
        from datetime import timedelta
        from config import local_today
        from services.calendar_svc import get_available_slots, set_calendar_busy, clear_calendar_date, is_date_available_for_install, normalize_slot
        self.assertEqual(normalize_slot("morning"), "09:00")
        self.assertEqual(normalize_slot("day"), "14:00")
        self.assertEqual(normalize_slot("09:00"), "09:00")
        ds_date = local_today() + timedelta(days=1)
        while ds_date.weekday() >= 5:
            ds_date += timedelta(days=1)
        ds = ds_date.strftime("%Y-%m-%d")
        self.assertEqual(get_available_slots(ds), ["09:00", "14:00"])
        set_calendar_busy(ds, is_busy=True)
        self.assertFalse(is_date_available_for_install(ds))
        self.assertEqual(get_available_slots(ds), [])
        clear_calendar_date(ds)
        self.assertTrue(is_date_available_for_install(ds))

    def test_past_installation_date_is_rejected(self):
        from datetime import timedelta
        from config import local_today
        from services.calendar_svc import is_date_available_for_install, reserve_install_slot
        from db import get_conn

        uid = 880095
        conn = get_conn()
        cur = conn.execute(
            "INSERT INTO leads (telegram_id, status, created_at) VALUES (?, 'accepted', ?)",
            (uid, "2027-01-01 00:00:00"),
        )
        lead_id = cur.lastrowid
        conn.commit()
        conn.close()
        past = (local_today() - timedelta(days=1)).strftime("%Y-%m-%d")
        try:
            self.assertFalse(is_date_available_for_install(past))
            self.assertFalse(reserve_install_slot(lead_id, uid, past, "09:00"))
        finally:
            conn = get_conn()
            conn.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
            conn.commit()
            conn.close()

    def test_client_accept_and_reject_are_mutually_exclusive(self):
        from db import get_conn
        from helpers import transition_lead_status
        conn = get_conn()
        cur = conn.execute(
            "INSERT INTO leads (telegram_id, status, created_at) VALUES (?, ?, ?)",
            (880094, "kp_sent", "2026-12-31 12:00:00"),
        )
        lead_id = cur.lastrowid
        conn.commit()
        conn.close()
        try:
            self.assertTrue(transition_lead_status(lead_id, "kp_sent", "accepted"))
            self.assertFalse(transition_lead_status(lead_id, "kp_sent", "rejected"))
        finally:
            conn = get_conn()
            conn.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
            conn.commit()
            conn.close()

    def test_order_status_transition_is_idempotent(self):
        from db import get_conn
        from helpers import transition_lead_status
        conn = get_conn()
        cur = conn.execute(
            "INSERT INTO leads (telegram_id, status, created_at) VALUES (?, ?, ?)",
            (880098, "scheduled", "2026-12-31 12:00:00"),
        )
        lead_id = cur.lastrowid
        conn.commit()
        conn.close()
        try:
            self.assertTrue(transition_lead_status(lead_id, "scheduled", "done"))
            self.assertFalse(transition_lead_status(lead_id, "scheduled", "done"))
        finally:
            conn = get_conn()
            conn.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
            conn.commit()
            conn.close()

    def test_analytics_queries_use_local_cutoff_without_sql_errors(self):
        from services.analytics_svc import conversion_stats, source_ltv
        stats = conversion_stats(days=7)
        self.assertEqual(stats["days"], 7)
        self.assertIn("sum_sales", stats)
        self.assertIsInstance(source_ltv(days=30), list)

    def test_stale_leads_uses_local_business_time(self):
        from datetime import timedelta
        from config import local_now
        from db import get_conn
        from services.analytics_svc import stale_leads
        now = local_now()
        old = (now - timedelta(hours=30)).strftime("%Y-%m-%d %H:%M:%S")
        recent = (now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
        conn = get_conn()
        old_id = conn.execute(
            "INSERT INTO leads (telegram_id, status, created_at) VALUES (?, ?, ?)",
            (880093, "new", old),
        ).lastrowid
        recent_id = conn.execute(
            "INSERT INTO leads (telegram_id, status, created_at) VALUES (?, ?, ?)",
            (880092, "new", recent),
        ).lastrowid
        conn.commit()
        conn.close()
        try:
            stale_ids = {row["id"] for row in stale_leads(hours=24)}
            self.assertIn(old_id, stale_ids)
            self.assertNotIn(recent_id, stale_ids)
        finally:
            conn = get_conn()
            conn.execute("DELETE FROM leads WHERE id IN (?, ?)", (old_id, recent_id))
            conn.commit()
            conn.close()

    def test_prepayment_must_be_positive_and_not_exceed_total(self):
        from db import get_conn
        from helpers import mark_prepay
        conn = get_conn()
        cur = conn.execute(
            "INSERT INTO leads (telegram_id, status, created_at, final_total) VALUES (?, ?, ?, ?)",
            (880094, "accepted", "2026-12-31 12:00:00", 100.0),
        )
        lead_id = cur.lastrowid
        conn.commit()
        conn.close()
        try:
            self.assertFalse(mark_prepay(lead_id, -1))
            self.assertFalse(mark_prepay(lead_id, 0))
            self.assertFalse(mark_prepay(lead_id, 100.01))
            self.assertTrue(mark_prepay(lead_id, 50))
            conn = get_conn()
            row = conn.execute("SELECT prepay_amount, status FROM leads WHERE id = ?", (lead_id,)).fetchone()
            conn.close()
            self.assertEqual(row["prepay_amount"], 50)
            self.assertEqual(row["status"], "prepay")
        finally:
            conn = get_conn()
            conn.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
            conn.commit()
            conn.close()

    def test_install_slot_cannot_be_double_booked(self):
        from db import get_conn
        from services.calendar_svc import reserve_install_slot
        conn = get_conn()
        ids = []
        try:
            for telegram_id in (880001, 880002):
                cur = conn.execute(
                    "INSERT INTO leads (telegram_id, status, created_at) VALUES (?, 'accepted', ?)",
                    (telegram_id, "2026-12-31 12:00:00"),
                )
                ids.append(cur.lastrowid)
            conn.commit()
        finally:
            conn.close()

        try:
            self.assertTrue(reserve_install_slot(ids[0], 880001, "2027-01-05", "09:00"))
            # A stale callback must not move a lead that is already scheduled.
            self.assertFalse(reserve_install_slot(ids[0], 880001, "2027-01-06", "14:00"))
            self.assertFalse(reserve_install_slot(ids[1], 880002, "2027-01-05", "09:00"))
        finally:
            conn = get_conn()
            conn.execute("DELETE FROM leads WHERE id IN (?, ?)", ids)
            conn.commit()
            conn.close()


class TestProjectOwnership(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from db import init_db
        init_db()

    def test_project_cannot_inherit_another_clients_parent(self):
        from helpers import add_client_project
        from db import get_conn
        payload = '{"ceilings":[{"pts":[[0,0],[2,0],[2,2],[0,2]]}]}'
        parent = add_client_project(880081, payload, name="Owner project")
        try:
            with self.assertRaises(ValueError):
                add_client_project(880082, payload, name="Foreign child", parent_id=parent)
        finally:
            conn = get_conn()
            conn.execute("DELETE FROM client_projects WHERE telegram_id IN (?, ?)", (880081, 880082))
            conn.commit()
            conn.close()


class TestProjectMetadataSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from db import init_db
        init_db()

    def test_editing_older_project_keeps_latest_legacy_snapshot(self):
        from db import get_conn
        from helpers import add_client_project, update_client_project_json, delete_client_project
        from project_normalize import normalize_project_json_str

        uid = 880083
        first_json = '{"type":"drawing_set","ceilings":[{"name":"First","points":[{"x":0,"y":0},{"x":2,"y":0},{"x":2,"y":2}]}]}'
        second_json = '{"type":"drawing_set","ceilings":[{"name":"Second","points":[{"x":0,"y":0},{"x":3,"y":0},{"x":3,"y":3}]}]}'
        edited_json = '{"type":"drawing_set","ceilings":[{"name":"First edited","points":[{"x":0,"y":0},{"x":4,"y":0},{"x":4,"y":4}]}]}'

        conn = get_conn()
        conn.execute(
            "INSERT OR REPLACE INTO clients (telegram_id, first_seen_at, project_count) "
            "VALUES (?, '2027-01-01 00:00:00', 0)",
            (uid,),
        )
        conn.commit()
        conn.close()

        try:
            first_id = add_client_project(uid, first_json, name="First")
            second_id = add_client_project(uid, second_json, name="Second")
            self.assertTrue(update_client_project_json(first_id, uid, edited_json))

            conn = get_conn()
            client = conn.execute(
                "SELECT project_json, project_count FROM clients WHERE telegram_id = ?",
                (uid,),
            ).fetchone()
            self.assertEqual(client["project_json"], normalize_project_json_str(second_json))
            self.assertEqual(client["project_count"], 2)
            conn.close()

            self.assertTrue(delete_client_project(second_id, uid))
            conn = get_conn()
            client = conn.execute(
                "SELECT project_json, project_count FROM clients WHERE telegram_id = ?",
                (uid,),
            ).fetchone()
            self.assertEqual(client["project_json"], normalize_project_json_str(edited_json))
            self.assertEqual(client["project_count"], 1)
            conn.close()
        finally:
            conn = get_conn()
            conn.execute("DELETE FROM client_projects WHERE telegram_id = ?", (uid,))
            conn.execute("DELETE FROM clients WHERE telegram_id = ?", (uid,))
            conn.commit()
            conn.close()


class TestObjectPhotoLimit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from db import init_db
        init_db()

    def test_photo_limit_is_enforced_atomically(self):
        from helpers import add_object_photo, count_object_photos
        from db import get_conn

        uid = 880084
        try:
            first = add_object_photo(uid, "test-file-1", max_count=2)
            second = add_object_photo(uid, "test-file-2", max_count=2)
            third = add_object_photo(uid, "test-file-3", max_count=2)
            self.assertIsNotNone(first)
            self.assertIsNotNone(second)
            self.assertIsNone(third)
            self.assertEqual(count_object_photos(telegram_id=uid), 2)
        finally:
            conn = get_conn()
            conn.execute("DELETE FROM object_photos WHERE telegram_id = ?", (uid,))
            conn.commit()
            conn.close()


class TestWebAppPayloadSafety(unittest.TestCase):
    def test_compressed_payload_round_trip(self):
        import base64
        import json
        import zlib
        from handlers.client_flow import _decode_compressed_webapp_payload

        payload = {"type": "drawing_set", "ceilings": [{"name": "Room"}]}
        compressed = zlib.compress(json.dumps(payload).encode("utf-8"))
        encoded = base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")
        self.assertEqual(_decode_compressed_webapp_payload(encoded), payload)

    def test_compressed_payload_expansion_is_limited(self):
        import base64
        import zlib
        from handlers.client_flow import _decode_compressed_webapp_payload

        compressed = zlib.compress(b" " * 4_100_000)
        encoded = base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")
        with self.assertRaises(ValueError):
            _decode_compressed_webapp_payload(encoded)


class TestCalcLeadDeduplication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from db import init_db
        init_db()

    def test_repeated_visit_request_returns_existing_lead(self):
        from helpers import create_lead_once
        uid = 880091
        args = dict(
            telegram_id=uid, name="Тест", phone="+375291234567",
            address="Минск", time_s="утро", project_json=None, kind="visit",
        )
        first_id, first_created = create_lead_once(**args)
        second_id, second_created = create_lead_once(**args)
        try:
            self.assertTrue(first_created)
            self.assertFalse(second_created)
            self.assertEqual(first_id, second_id)
        finally:
            from db import get_conn
            conn = get_conn()
            conn.execute("DELETE FROM leads WHERE id = ?", (first_id,))
            conn.commit()
            conn.close()

    def test_repeated_calc_request_returns_existing_lead(self):
        from helpers import create_calc_lead_once
        uid = 880099
        comment = "project_id=12345"
        project = '{"type":"drawing_set","ceilings":[]}'

        first_id, first_created = create_calc_lead_once(
            uid, "Тест", "не указан", "не указан", "расчёт по 3D",
            comment=comment, project_json=project,
        )
        second_id, second_created = create_calc_lead_once(
            uid, "Тест", "не указан", "не указан", "расчёт по 3D",
            comment=comment, project_json=project,
        )
        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first_id, second_id)

        from db import get_conn
        conn = get_conn()
        try:
            conn.execute("DELETE FROM leads WHERE id = ?", (first_id,))
            conn.commit()
        finally:
            conn.close()


class TestMessaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from db import init_db
        init_db()

    def test_template_claim_prevents_duplicate_send(self):
        from services.messaging_svc import claim_template_send, release_template_send
        first = claim_template_send(880097, "test_before_install_2027-01-05", lead_id=880097)
        second = claim_template_send(880097, "test_before_install_2027-01-05", lead_id=880097)
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        release_template_send(first)

    def test_followup_claim_prevents_duplicate_scheduler_send(self):
        from services.messaging_svc import claim_template_send, release_template_send
        first = claim_template_send(880096, "followup_2")
        second = claim_template_send(880096, "followup_2")
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        release_template_send(first)

    def test_stale_pending_claim_can_be_recovered_and_confirmed_claim_cannot(self):
        from datetime import timedelta
        from config import local_now
        from db import get_conn
        from services.messaging_svc import claim_template_send, confirm_template_send
        uid = 880095
        key = "recover_pending_claim_test"
        first = claim_template_send(uid, key)
        self.assertIsNotNone(first)
        self.assertIsNone(claim_template_send(uid, key))
        conn = get_conn()
        stale = (local_now() - timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE message_log SET created_at = ? WHERE id = ?", (stale, first))
        conn.commit()
        conn.close()
        recovered = claim_template_send(uid, key)
        self.assertEqual(recovered, first)
        confirm_template_send(recovered)
        self.assertIsNone(claim_template_send(uid, key))
        conn = get_conn()
        conn.execute("DELETE FROM message_log WHERE telegram_id = ? AND template_key = ?", (uid, key))
        conn.commit()
        conn.close()

    def test_uncertain_delivery_is_not_retried_after_network_timeout(self):
        from datetime import timedelta
        from config import local_now
        from db import get_conn
        from services.messaging_svc import claim_template_send, hold_template_send
        uid = 880094
        key = "uncertain_delivery_test"
        first = claim_template_send(uid, key)
        self.assertIsNotNone(first)
        hold_template_send(first)
        conn = get_conn()
        stale = (local_now() - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE message_log SET created_at = ? WHERE id = ?", (stale, first))
        conn.commit()
        conn.close()
        # An ambiguous delivery must remain blocked even after the pending lease expires.
        self.assertIsNone(claim_template_send(uid, key))
        conn = get_conn()
        conn.execute("DELETE FROM message_log WHERE id = ?", (first,))
        conn.commit()
        conn.close()

    def test_templates(self):
        from services.messaging_svc import get_template, list_template_keys, template_label
        keys = list_template_keys()
        self.assertIn("before_install", keys)
        self.assertTrue(len(get_template("before_install")) > 10)
        self.assertIn("монтаж", template_label("before_install").lower() or "монтаж")


class TestDatabaseBackup(unittest.TestCase):
    def test_readonly_uri_is_platform_safe(self):
        import db
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "database with spaces.db")
            uri = db._sqlite_readonly_uri(path)
            self.assertTrue(uri.startswith("file:"))
            self.assertTrue(uri.endswith("?mode=ro"))

    def test_application_db_validation_supports_spaces_and_unicode_path(self):
        import sqlite3
        import db
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "папка с пробелами", "резервная база.db")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE clients (telegram_id INTEGER PRIMARY KEY, status TEXT, first_seen_at TEXT NOT NULL)")
            conn.execute("CREATE TABLE leads (id INTEGER PRIMARY KEY, telegram_id INTEGER NOT NULL, status TEXT, created_at TEXT NOT NULL)")
            conn.execute("CREATE TABLE client_projects (id INTEGER PRIMARY KEY, telegram_id INTEGER NOT NULL, project_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
            conn.commit()
            conn.close()
            db._validate_sqlite_file(path)
            db._validate_application_db(path)

    def test_restore_rejects_non_bot_database_without_touching_live_db(self):
        import sqlite3
        import db
        old_db_path, old_backup_dir = db.DB_PATH, db.BACKUP_DIR
        with tempfile.TemporaryDirectory() as tmp:
            try:
                db.DB_PATH = os.path.join(tmp, "live", "bot.db")
                db.BACKUP_DIR = os.path.join(tmp, "backups")
                live = db.get_conn()
                live.execute("CREATE TABLE marker (value TEXT)")
                live.execute("INSERT INTO marker(value) VALUES ('keep')")
                live.commit()
                live.close()
                invalid = os.path.join(tmp, "not_a_bot.db")
                raw = sqlite3.connect(invalid)
                raw.execute("CREATE TABLE unrelated (value TEXT)")
                raw.commit()
                raw.close()
                with self.assertRaises(ValueError):
                    db.restore_db_from_path(invalid)
                check = db.get_conn()
                value = check.execute("SELECT value FROM marker").fetchone()[0]
                check.close()
                self.assertEqual(value, "keep")
            finally:
                db.DB_PATH, db.BACKUP_DIR = old_db_path, old_backup_dir

    def test_restore_rejects_unrelated_sqlite_schema(self):
        import sqlite3
        import db
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "unrelated.db")
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE clients (id INTEGER)")
            conn.execute("CREATE TABLE leads (id INTEGER)")
            conn.execute("CREATE TABLE client_projects (id INTEGER)")
            conn.commit()
            conn.close()
            with self.assertRaises(ValueError):
                db._validate_application_db(path)

    def test_backup_and_restore(self):
        import db
        old_db_path, old_backup_dir = db.DB_PATH, db.BACKUP_DIR
        with tempfile.TemporaryDirectory() as tmp:
            try:
                db.DB_PATH = os.path.join(tmp, "data", "bot.db")
                db.BACKUP_DIR = os.path.join(tmp, "backups")
                conn = db.get_conn()
                conn.execute("CREATE TABLE clients (telegram_id INTEGER PRIMARY KEY, status TEXT, first_seen_at TEXT NOT NULL)")
                conn.execute("CREATE TABLE leads (id INTEGER PRIMARY KEY, telegram_id INTEGER NOT NULL, status TEXT, created_at TEXT NOT NULL)")
                conn.execute("CREATE TABLE client_projects (id INTEGER PRIMARY KEY, telegram_id INTEGER NOT NULL, project_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
                conn.execute("CREATE TABLE sample (value TEXT)")
                conn.execute("INSERT INTO sample(value) VALUES ('before')")
                conn.commit()
                conn.close()

                backup = db.backup_db("unit_test")
                conn = db.get_conn()
                conn.execute("UPDATE sample SET value='after'")
                conn.commit()
                conn.close()

                db.restore_db_from_path(backup)
                conn = db.get_conn()
                value = conn.execute("SELECT value FROM sample").fetchone()[0]
                message_columns = {
                    row[1] for row in conn.execute("PRAGMA table_info(message_log)").fetchall()
                }
                conn.close()
                self.assertEqual(value, "before")
                self.assertIn("send_status", message_columns)
            finally:
                db.DB_PATH, db.BACKUP_DIR = old_db_path, old_backup_dir


class TestAdminDatabaseUploadGuard(unittest.IsolatedAsyncioTestCase):
    async def test_database_upload_requires_explicit_menu_action(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from handlers.admin_cmd import receive_db_upload

        reply_text = AsyncMock()
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=1),
            message=SimpleNamespace(document=SimpleNamespace(file_name="backup.db"),
                                     reply_text=reply_text),
        )
        context = SimpleNamespace(user_data={})

        result = await receive_db_upload(update, context)

        self.assertEqual(result, 0)
        reply_text.assert_awaited_once()
        self.assertIn("сначала нажмите", reply_text.await_args.args[0].lower())
        self.assertNotIn("awaiting_db_upload", context.user_data)



class TestPublicViewerUrl(unittest.TestCase):
    def test_public_viewer_url_opens_read_only_3d_mode(self):
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlparse
        from helpers import build_restore_url

        project_json = (
            '{"type":"drawing_set","ceilings":[{"name":"Гостиная","pts":'
            '[[0,0],[400,0],[400,300],[0,300]],'
            '"s":[400,300,400,300]}]}'
        )
        with patch("helpers.WEBAPP_URL", "https://example.test/draw.html"):
            url = build_restore_url(project_json, viewer=True)

        params = parse_qs(urlparse(url).query)
        self.assertEqual(params.get("viewer"), ["1"])
        self.assertEqual(params.get("open3d"), ["1"])
        self.assertEqual(params.get("mode"), ["edit"])
        import base64
        import json
        import zlib
        restored = json.loads(zlib.decompress(
            base64.urlsafe_b64decode(params["d"][0] + "===")
        ))
        self.assertEqual(restored["ceilings"][0]["name"], "Гостиная")

    def test_regular_restore_url_does_not_enable_public_viewer(self):
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlparse
        from helpers import build_restore_url

        project_json = (
            '{"type":"drawing_set","ceilings":[{"pts":'
            '[[0,0],[400,0],[400,300],[0,300]],'
            '"s":[400,300,400,300]}]}'
        )
        with patch("helpers.WEBAPP_URL", "https://example.test/draw.html"):
            url = build_restore_url(project_json, open3d=True)

        params = parse_qs(urlparse(url).query)
        self.assertEqual(params.get("open3d"), ["1"])
        self.assertNotIn("viewer", params)



if __name__ == "__main__":
    unittest.main()
