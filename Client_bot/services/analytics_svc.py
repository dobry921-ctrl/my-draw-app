"""Аналитика: воронка, конверсия, LTV по источникам, зависшие заявки."""
from __future__ import annotations

import logging
from datetime import timedelta

from config import LEAD_DONE, LEAD_SCHEDULED, LEAD_STATUS_LABELS, local_now
from db import get_conn

logger = logging.getLogger(__name__)


def funnel_counts() -> dict:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT status, COUNT(*) AS c FROM leads GROUP BY status").fetchall()
        out = {st: 0 for st in LEAD_STATUS_LABELS}
        for r in rows:
            out[r["status"] or "new"] = int(r["c"])
        return out
    finally:
        conn.close()


def conversion_stats(days: int = 30) -> dict:
    days = max(1, int(days))
    cutoff = (local_now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        def count(sql, params):
            return conn.execute(sql, params).fetchone()[0]
        starts = count(
            "SELECT COUNT(DISTINCT telegram_id) FROM events "
            "WHERE event_type IN ('start','start_qr','start_link','return') "
            "AND datetime(created_at) >= datetime(?)", (cutoff,),
        )
        trials = count(
            "SELECT COUNT(*) FROM events WHERE event_type='trial_started' "
            "AND datetime(created_at) >= datetime(?)", (cutoff,),
        )
        projects = count(
            "SELECT COUNT(*) FROM events "
            "WHERE event_type IN ('project_saved','project_updated') "
            "AND datetime(created_at) >= datetime(?)", (cutoff,),
        )
        leads = count(
            "SELECT COUNT(*) FROM leads WHERE datetime(created_at) >= datetime(?)",
            (cutoff,),
        )
        scheduled = count(
            "SELECT COUNT(*) FROM leads WHERE status=? "
            "AND datetime(COALESCE(status_changed_at, created_at)) >= datetime(?)",
            (LEAD_SCHEDULED, cutoff),
        )
        done = count(
            "SELECT COUNT(*) FROM leads WHERE status=? "
            "AND datetime(COALESCE(status_changed_at, created_at)) >= datetime(?)",
            (LEAD_DONE, cutoff),
        )
        row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(final_total),0) AS s, "
            "COALESCE(AVG(final_total),0) AS a FROM leads WHERE status=? "
            "AND final_total IS NOT NULL AND final_total>0 "
            "AND datetime(COALESCE(install_date,status_changed_at,created_at)) >= datetime(?)",
            (LEAD_DONE, cutoff),
        ).fetchone()
        sum_sales = float(row["s"] or 0)
        avg_check = float(row["a"] or 0)
        n_paid = int(row["n"] or 0)
    finally:
        conn.close()
    pct = lambda a, b: round(a / b * 100, 1) if b else 0.0
    return {
        "days": days, "starts": int(starts or 0), "trials": int(trials or 0),
        "projects": int(projects or 0), "leads": int(leads or 0),
        "scheduled": int(scheduled or 0), "done": int(done or 0),
        "sum_sales": round(sum_sales, 2), "avg_check": round(avg_check, 2),
        "paid_orders": n_paid,
        "c_start_trial": pct(int(trials or 0), int(starts or 0)),
        "c_project_lead": pct(int(leads or 0), int(projects or 0)),
        "c_lead_schedule": pct(int(scheduled or 0), int(leads or 0)),
        "c_schedule_done": pct(int(done or 0), int(scheduled or 0)),
    }


def source_ltv(days: int = 90) -> list:
    days = max(1, int(days))
    cutoff = (local_now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        clients = {}
        rows = conn.execute(
            "SELECT source, source_type, COUNT(*) AS c FROM clients "
            "WHERE datetime(first_seen_at) >= datetime(?) GROUP BY source, source_type",
            (cutoff,),
        ).fetchall()
        for r in rows:
            src = r["source"] or "direct"
            clients[src] = {
                "source": src, "source_type": r["source_type"] or "direct",
                "clients": int(r["c"]), "leads": 0, "done": 0, "revenue": 0.0,
            }
        rows = conn.execute(
            "SELECT COALESCE(source,'direct') AS src, COUNT(*) AS c FROM leads "
            "WHERE datetime(created_at) >= datetime(?) GROUP BY src",
            (cutoff,),
        ).fetchall()
        for r in rows:
            src = r["src"] or "direct"
            clients.setdefault(src, {
                "source": src, "source_type": "direct", "clients": 0,
                "leads": 0, "done": 0, "revenue": 0.0,
            })["leads"] = int(r["c"])
        rows = conn.execute(
            "SELECT COALESCE(source,'direct') AS src, COUNT(*) AS c, "
            "COALESCE(SUM(final_total),0) AS rev FROM leads WHERE status=? "
            "AND datetime(COALESCE(install_date,status_changed_at,created_at)) >= datetime(?) "
            "GROUP BY src",
            (LEAD_DONE, cutoff),
        ).fetchall()
        for r in rows:
            src = r["src"] or "direct"
            item = clients.setdefault(src, {
                "source": src, "source_type": "direct", "clients": 0,
                "leads": 0, "done": 0, "revenue": 0.0,
            })
            item["done"] = int(r["c"])
            item["revenue"] = float(r["rev"] or 0)
        result = []
        for value in clients.values():
            n = value["clients"]
            value["ltv"] = round(value["revenue"] / n, 2) if n else 0.0
            value["revenue"] = round(value["revenue"], 2)
            result.append(value)
        return sorted(result, key=lambda x: (-x["revenue"], -x["clients"]))
    finally:
        conn.close()


def stale_leads(hours: int = 24) -> list:
    """Возвращает зависшие заявки с учётом локального часового пояса бизнеса."""
    hours = max(1, int(hours))
    terminal = (LEAD_DONE, "rejected", LEAD_SCHEDULED)
    now = local_now()
    cutoff = (now - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        placeholders = ",".join("?" * len(terminal))
        rows = conn.execute(
            f"""SELECT id, telegram_id, name, phone, address, status,
                created_at, status_changed_at, last_reminded_at, kind FROM leads
                WHERE status NOT IN ({placeholders})
                AND datetime(COALESCE(status_changed_at, created_at)) <= datetime(?)
                AND (last_reminded_at IS NULL OR datetime(last_reminded_at) <= datetime(?))
                ORDER BY COALESCE(status_changed_at, created_at) ASC LIMIT 40""",
            [*terminal, cutoff, cutoff],
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
