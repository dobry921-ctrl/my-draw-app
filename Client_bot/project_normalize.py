"""Единая нормализация project_json из WebApp / БД."""
from __future__ import annotations

import json
import logging
import math
from typing import Any

logger = logging.getLogger(__name__)

# Жёсткие пределы защищают обработку проектов от чрезмерных массивов и рекурсии.
MAX_PROJECT_DEPTH = 4
MAX_PROJECTS = 50
MAX_CEILINGS = 100
MAX_POINTS_PER_CEILING = 500
MAX_FIXTURES_PER_CEILING = 1000
MAX_COORDINATE = 100_000.0


def safe_float(v, default=0.0) -> float:
    try:
        if v is None:
            return float(default)
        if isinstance(v, str):
            v = v.strip().replace(",", ".")
            if not v:
                return float(default)
        result = float(v)
        return result if math.isfinite(result) else float(default)
    except (TypeError, ValueError, OverflowError):
        return float(default)


def _point_m(p) -> dict | None:
    if isinstance(p, (list, tuple)) and len(p) >= 2:
        x, y = safe_float(p[0]), safe_float(p[1])
        if abs(x) > MAX_COORDINATE or abs(y) > MAX_COORDINATE:
            return None
        return {"x": x, "y": y}
    if isinstance(p, dict):
        x, y = safe_float(p.get("x")), safe_float(p.get("y"))
        if abs(x) > MAX_COORDINATE or abs(y) > MAX_COORDINATE:
            return None
        return {"x": x, "y": y}
    return None


def _normalize_fixture(fx: dict) -> dict | None:
    if not isinstance(fx, dict):
        return None
    t_raw = str(fx.get("t") or fx.get("type") or "").lower().strip()
    mapping = {
        "s": "spot", "spot": "spot", "спот": "spot",
        "t": "light_point", "lp": "light_point", "light_point": "light_point",
        "point": "light_point", "точка": "light_point", "светильник": "light_point",
        "c": "chandelier", "chandelier": "chandelier", "люстра": "chandelier",
        "k": "cornice", "cornice": "cornice", "карниз": "cornice",
        "p": "strip", "strip": "strip", "полоса": "strip",
        "tr": "track", "track": "track", "трек": "track",
    }
    t = mapping.get(t_raw, t_raw or "spot")

    # Preserve WebApp fields such as track modules and future fixture properties.
    # Canonical fields below take precedence over aliases.
    base = dict(fx)
    base.update({"type": t, "t": {
        "spot": "s", "light_point": "t", "chandelier": "c",
        "cornice": "k", "strip": "p", "track": "tr",
    }.get(t, "s")})

    if t in ("spot", "light_point", "chandelier"):
        base["x"] = safe_float(fx.get("x"))
        base["y"] = safe_float(fx.get("y"))
        base["n"] = fx.get("n") or fx.get("material") or fx.get("name") or ""
        base["l"] = fx.get("l") or fx.get("label") or ""
        if fx.get("a") is not None or fx.get("offset_wall_a_cm") is not None:
            base["a"] = safe_float(fx.get("a", fx.get("offset_wall_a_cm")))
        if fx.get("b") is not None or fx.get("offset_wall_b_cm") is not None:
            base["b"] = safe_float(fx.get("b", fx.get("offset_wall_b_cm")))
        return base

    if t == "cornice":
        base["e"] = int(fx.get("e") if fx.get("e") is not None else fx.get("edge_index", 0) or 0)
        base["o"] = safe_float(fx.get("o") if fx.get("o") is not None else fx.get("offset_cm"), 5)
        base["n"] = fx.get("n") or fx.get("name") or "Карниз"
        base["len"] = safe_float(fx.get("len") if fx.get("len") is not None else fx.get("length_cm"), 0)
        return base

    if t in ("strip", "track"):
        pts_src = fx.get("pts") or fx.get("points") or []
        pts = []
        for p in (pts_src[:MAX_POINTS_PER_CEILING] if isinstance(pts_src, list) else []):
            pm = _point_m(p)
            if pm:
                pts.append([pm["x"], pm["y"]])
        base["pts"] = pts
        base["n"] = fx.get("n") or fx.get("material") or (
            "Трековая система" if t == "track" else "Световая полоса"
        )
        base["len"] = safe_float(fx.get("len") if fx.get("len") is not None else fx.get("length_cm"), 0)
        base["l"] = fx.get("l") or fx.get("label") or ""
        return base

    return base


def _normalize_ceiling(c: dict) -> dict | None:
    if not isinstance(c, dict):
        return None
    pts_raw = c.get("pts") or c.get("points") or []
    pts = []
    for p in (pts_raw[:MAX_POINTS_PER_CEILING] if isinstance(pts_raw, list) else []):
        pm = _point_m(p)
        if pm:
            pts.append([pm["x"], pm["y"]])
    if len(pts) < 3:
        return None

    sides = [safe_float(s) for s in (c.get("s") or c.get("sides_cm") or [])]
    while len(sides) < len(pts):
        sides.append(0.0)
    sides = sides[:len(pts)]

    profiles = c.get("pr") or c.get("profiles") or []
    if not isinstance(profiles, list):
        profiles = []
    profiles = [str(p) for p in profiles]
    while len(profiles) < len(pts):
        profiles.append("Стандартный")
    profiles = profiles[:len(pts)]

    fixtures = []
    fx_raw = c.get("fx") or c.get("fixtures") or []
    for fx in (fx_raw[:MAX_FIXTURES_PER_CEILING] if isinstance(fx_raw, list) else []):
        nf = _normalize_fixture(fx)
        if nf:
            fixtures.append(nf)

    name = c.get("name") or c.get("room_name") or ""
    material = c.get("m") or c.get("material") or c.get("material_type") or "Мат"
    color = c.get("col") or c.get("color") or c.get("material_color") or "Белый"
    diagonals = c.get("d") or c.get("diagonals") or []

    # Preserve extra room properties introduced by newer editor versions.
    normalized = dict(c)
    normalized.update({
        "pts": pts,
        "s": sides,
        "pr": profiles,
        "fx": fixtures,
        "m": material,
        "col": color,
        "d": diagonals,
        "name": name,
    })
    return normalized


def normalize_project_payload(data: Any, _depth: int = 0) -> dict:
    """
    Приводит любой payload к каноническому виду:
    { "type": "drawing_set", "ceilings": [ {...}, ... ] }
    или multi: { "type": "client_multi", "projects": [...] }
    """
    if _depth > MAX_PROJECT_DEPTH:
        return {"type": "drawing_set", "ceilings": []}

    if isinstance(data, str):
        try:
            data = json.loads(data)
        except Exception:
            return {"type": "drawing_set", "ceilings": []}

    if not isinstance(data, dict):
        return {"type": "drawing_set", "ceilings": []}

    if data.get("type") == "client_multi":
        projects = []
        projects_raw = data.get("projects") or []
        for p in (projects_raw[:MAX_PROJECTS] if isinstance(projects_raw, list) else []):
            if not isinstance(p, dict):
                continue
            inner = p.get("data") or {}
            norm = normalize_project_payload(inner, _depth + 1)
            projects.append({
                "id": p.get("id"),
                "name": p.get("name") or "",
                "created_at": p.get("created_at"),
                "data": norm,
            })
        return {"type": "client_multi", "projects": projects}

    ceilings_raw = data.get("ceilings") or []
    ceilings = []
    for i, c in enumerate(ceilings_raw[:MAX_CEILINGS] if isinstance(ceilings_raw, list) else []):
        nc = _normalize_ceiling(c)
        if nc:
            if not nc.get("name"):
                nc["name"] = f"Комната {i + 1}"
            ceilings.append(nc)

    return {"type": "drawing_set", "ceilings": ceilings}


def normalize_project_json_str(project_json_str: str) -> str:
    try:
        data = json.loads(project_json_str or "{}")
    except Exception:
        data = {}
    norm = normalize_project_payload(data)
    return json.dumps(norm, ensure_ascii=False)


def validate_project(data: dict) -> list[str]:
    """Возвращает список предупреждений (пустой = ок)."""
    warnings = []
    norm = normalize_project_payload(data)
    if norm.get("type") == "client_multi":
        if not norm.get("projects"):
            warnings.append("Нет проектов")
        return warnings
    ceilings = norm.get("ceilings") or []
    if not ceilings:
        warnings.append("Нет комнат (ceilings)")
    for i, c in enumerate(ceilings):
        if len(c.get("pts") or []) < 3:
            warnings.append(f"Комната {i + 1}: мало точек")
        if not any(s > 0 for s in (c.get("s") or [])):
            warnings.append(f"Комната {i + 1}: нет размеров сторон")
    return warnings
