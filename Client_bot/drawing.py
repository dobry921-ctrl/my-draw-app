import logging
from io import BytesIO

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

logger = logging.getLogger(__name__)


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _extract_ceiling(payload: dict):
    """
    Возвращает первый потолок из payload в удобоваримом виде:
    {
      'points_cm': [{'x': см, 'y': см}, ...],
      'sides_cm':  [...],
      'fixtures_cm': [{'type': 'spot'|'chandelier'|'strip', ...}],
      'material': str,
      'color':    str,
    }
    """
    ceilings = payload.get("ceilings") or []
    if not ceilings:
        return None
    c = ceilings[0]
    if not isinstance(c, dict):
        return None

    # точки
    pts_raw = c.get("pts") or c.get("points") or []
    points_cm = []
    for p in pts_raw:
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            x_m, y_m = _f(p[0]), _f(p[1])
        elif isinstance(p, dict):
            x_m, y_m = _f(p.get("x")), _f(p.get("y"))
        else:
            continue
        points_cm.append({"x": x_m * 100, "y": y_m * 100})

    sides_cm = [_f(s) for s in (c.get("s") or c.get("sides_cm") or [])]
    material = c.get("m") or c.get("material") or c.get("material_type") or ""
    color = c.get("col") or c.get("color") or c.get("material_color") or ""

    # светильники
    fixtures_cm = []
    for fx in (c.get("fx") or c.get("fixtures") or []):
        if not isinstance(fx, dict):
            continue
        t = str(fx.get("t") or fx.get("type") or "").lower()

        if t in ("s", "spot", "спот"):
            fixtures_cm.append({
                "type": "spot",
                "x": _f(fx.get("x")) * 100,
                "y": _f(fx.get("y")) * 100,
            })
        elif t in ("t", "lp", "light_point", "point", "точка", "светильник"):
            fixtures_cm.append({
                "type": "spot",  # рисуем как точку
                "x": _f(fx.get("x")) * 100,
                "y": _f(fx.get("y")) * 100,
            })
        elif t in ("c", "chandelier", "люстра"):
            fixtures_cm.append({
                "type": "chandelier",
                "x": _f(fx.get("x")) * 100,
                "y": _f(fx.get("y")) * 100,
            })
        elif t in ("p", "strip", "tr", "track", "полоса", "трек"):
            pts_src = fx.get("pts") or fx.get("points") or []
            strip_pts = []
            for p in pts_src:
                if isinstance(p, (list, tuple)) and len(p) >= 2:
                    strip_pts.append({"x": _f(p[0]) * 100, "y": _f(p[1]) * 100})
                elif isinstance(p, dict):
                    strip_pts.append({"x": _f(p.get("x")) * 100, "y": _f(p.get("y")) * 100})
            if strip_pts:
                fixtures_cm.append({"type": "strip", "points": strip_pts})

    return {
        "points_cm": points_cm,
        "sides_cm": sides_cm,
        "fixtures_cm": fixtures_cm,
        "material": material,
        "color": color,
    }


def generate_preview_from_payload(payload: dict) -> BytesIO:
    """Строит PNG-превью по данным из draw.html (drawing_set)."""
    data = _extract_ceiling(payload)
    if not data or len(data["points_cm"]) < 3:
        raise ValueError("Мало данных для превью")

    coords = [(p["x"], p["y"]) for p in data["points_cm"]]
    sides = data["sides_cm"]
    fixtures = data["fixtures_cm"]

    fig, ax = plt.subplots(figsize=(10, 10))

    xs = [p[0] for p in coords] + [coords[0][0]]
    ys = [p[1] for p in coords] + [coords[0][1]]
    ax.plot(xs, ys, "o-", color="#1a73e8", linewidth=2.5, markersize=8, zorder=3)
    ax.fill(xs, ys, alpha=0.12, color="#1a73e8", zorder=1)

    n = len(coords)
    for i in range(n):
        x1, y1 = coords[i]
        x2, y2 = coords[(i + 1) % n]
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        label = f"{int(sides[i])}" if i < len(sides) else ""
        if label:
            ax.text(mx, my, label, ha="center", va="center", fontsize=10,
                    fontweight="bold", color="#c0392b",
                    bbox=dict(boxstyle="round,pad=0.2", facecolor="white",
                              edgecolor="#c0392b", alpha=0.95), zorder=5)

    for fx in fixtures:
        t = fx.get("type")
        if t == "spot":
            ax.plot(fx["x"], fx["y"], "o", color="#f39c12", markersize=12,
                    markeredgecolor="#b9770e", markeredgewidth=1.5, zorder=6)
            ax.plot(fx["x"], fx["y"], "+", color="white", markersize=9,
                    markeredgewidth=2, zorder=7)
        elif t == "chandelier":
            ax.plot(fx["x"], fx["y"], "o", color="#c0392b", markersize=16,
                    markeredgecolor="#7b241c", markeredgewidth=1.5, zorder=6)
            ax.plot(fx["x"], fx["y"], "x", color="white", markersize=10,
                    markeredgewidth=2.5, zorder=7)
        elif t == "strip":
            pts = fx.get("points") or []
            if len(pts) >= 2:
                sxs = [p["x"] for p in pts]
                sys_ = [p["y"] for p in pts]
                ax.plot(sxs, sys_, "-", color="#f1c40f", linewidth=5,
                        solid_capstyle="round", zorder=4)

    ax.invert_yaxis()
    ax.set_aspect("equal", adjustable="datalim")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)

    material = data.get("material") or ""
    color = data.get("color") or ""
    title_bits = [b for b in (material, color) if b]
    if title_bits:
        ax.set_title(" · ".join(title_bits), fontsize=13,
                     fontweight="bold", color="#1a73e8", pad=12)

    fig.tight_layout()
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    buf.seek(0)
    return buf