"""
outfit_generator.py  v2
========================
Genera outfits top+bottom y los guarda en el schema existente.

El catálogo es homogéneo (78% casual/daily), por lo tanto el scoring
usa color RGB como discriminador principal y selección diversificada
por color para evitar que todos los bottoms de un top sean iguales.

Estrategia de selección por top:
  1. Evaluar todos los bottoms y calcular score
  2. Pasar hard filters + threshold mínimo
  3. De los candidatos válidos, tomar top_n usando diversidad de color:
     - Ordenar por score desc
     - Seleccionar siguiente candidato solo si su RGB difiere suficiente
       de todos los ya seleccionados (min_color_distance)
     - Esto garantiza variedad real en el catálogo generado

Score (6 dimensiones):
  color_harmony    40%  distancia RGB real + compatibilidad de paleta
  formality_gap    20%  penaliza diferencia > 1 nivel
  style_coherence  15%  matriz de estilos
  occasion_match   15%  compatibilidad de ocasión
  pattern_clash     5%  veta dos estampados fuertes juntos
  season_compat     5%  temporadas compatibles

Uso:
    python outfit_generator_v2.py                    # genera todos
    python outfit_generator_v2.py --dry-run          # sin guardar
    python outfit_generator_v2.py --gender mujer
    python outfit_generator_v2.py --store-id 1
    python outfit_generator_v2.py --threshold 0.55
    python outfit_generator_v2.py --top-n 6
    python outfit_generator_v2.py --min-color-dist 0.15
    python outfit_generator_v2.py --reset
"""

import os, sys, json, argparse, math
from datetime import datetime
from collections import defaultdict

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

# ══════════════════════════════════════════════════════════════════════
# CONFIG
# ══════════════════════════════════════════════════════════════════════

DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "port":     int(os.getenv("DB_PORT", 5432)),
    "dbname":   os.getenv("DB_NAME"),
    "user":     os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
}

DEFAULT_THRESHOLD       = 0.55   # más bajo porque color es más exigente
DEFAULT_TOP_N           = 6
DEFAULT_MIN_COLOR_DIST  = 0.12   # distancia RGB mínima entre bottoms seleccionados

# ══════════════════════════════════════════════════════════════════════
# TABLAS DE COMPATIBILIDAD
# ══════════════════════════════════════════════════════════════════════

COLOR_PALETTE_COMPAT = {
    ("neutral", "neutral"): 1.00,
    ("neutral", "warm"):    0.85,
    ("neutral", "cool"):    0.85,
    ("warm",    "neutral"): 0.85,
    ("warm",    "warm"):    0.65,
    ("warm",    "cool"):    0.35,
    ("cool",    "neutral"): 0.85,
    ("cool",    "warm"):    0.35,
    ("cool",    "cool"):    0.70,
}

STYLE_COMPAT = {
    "casual":       {"casual":1.0,  "smart-casual":0.75, "streetwear":0.80, "sport":0.45, "bohemian":0.80, "formal":0.20, "workwear":0.40},
    "smart-casual": {"casual":0.75, "smart-casual":1.0,  "streetwear":0.40, "sport":0.20, "bohemian":0.55, "formal":0.70, "workwear":0.85},
    "streetwear":   {"casual":0.80, "smart-casual":0.40, "streetwear":1.0,  "sport":0.65, "bohemian":0.35, "formal":0.05, "workwear":0.20},
    "sport":        {"casual":0.45, "smart-casual":0.20, "streetwear":0.65, "sport":1.0,  "bohemian":0.20, "formal":0.00, "workwear":0.10},
    "bohemian":     {"casual":0.80, "smart-casual":0.55, "streetwear":0.35, "sport":0.20, "bohemian":1.0,  "formal":0.25, "workwear":0.30},
    "formal":       {"casual":0.20, "smart-casual":0.70, "streetwear":0.05, "sport":0.00, "bohemian":0.25, "formal":1.0,  "workwear":0.85},
    "workwear":     {"casual":0.40, "smart-casual":0.85, "streetwear":0.20, "sport":0.10, "bohemian":0.30, "formal":0.85, "workwear":1.0},
}

OCCASION_COMPAT = {
    "daily":   {"daily":1.0,  "work":0.60, "sport":0.30, "outdoor":0.70, "home":0.20, "party":0.55},
    "work":    {"daily":0.60, "work":1.0,  "sport":0.05, "outdoor":0.20, "home":0.05, "party":0.50},
    "sport":   {"daily":0.30, "work":0.05, "sport":1.0,  "outdoor":0.75, "home":0.40, "party":0.10},
    "outdoor": {"daily":0.70, "work":0.20, "sport":0.75, "outdoor":1.0,  "home":0.30, "party":0.30},
    "home":    {"daily":0.20, "work":0.05, "sport":0.40, "outdoor":0.30, "home":1.0,  "party":0.15},
    "party":   {"daily":0.55, "work":0.50, "sport":0.10, "outdoor":0.30, "home":0.15, "party":1.0},
}

SEASON_COMPAT = {
    "all-season": {"all-season":1.0, "spring":1.0,  "summer":1.0,  "autumn":1.0,  "winter":1.0},
    "spring":     {"all-season":1.0, "spring":1.0,  "summer":0.75, "autumn":0.75, "winter":0.30},
    "summer":     {"all-season":1.0, "spring":0.75, "summer":1.0,  "autumn":0.50, "winter":0.10},
    "autumn":     {"all-season":1.0, "spring":0.75, "summer":0.50, "autumn":1.0,  "winter":0.75},
    "winter":     {"all-season":1.0, "spring":0.30, "summer":0.10, "autumn":0.75, "winter":1.0},
}

WEIGHTS = {
    "color_harmony":   0.40,
    "formality_gap":   0.20,
    "style_coherence": 0.15,
    "occasion_match":  0.15,
    "pattern_clash":   0.05,
    "season_compat":   0.05,
}

# ══════════════════════════════════════════════════════════════════════
# SCORING
# ══════════════════════════════════════════════════════════════════════

RGB_MAX_DIST = math.sqrt(3 * 255**2)

def rgb_distance(rgb1: list, rgb2: list) -> float:
    """Distancia euclidiana RGB normalizada 0–1."""
    return math.sqrt(sum((a-b)**2 for a,b in zip(rgb1,rgb2))) / RGB_MAX_DIST


def score_color_harmony(top: dict, bot: dict) -> float:
    """
    Combina compatibilidad de paleta + distancia RGB.
    Curva diseñada para discriminar en catálogos homogéneos:
    - No hay zona plana en 1.0
    - Penaliza colores idénticos (monocromo sin intención)
    - El rango óptimo es contraste moderado (0.12–0.45)
    """
    p1 = (top.get("color_palette") or "neutral").lower()
    p2 = (bot.get("color_palette") or "neutral").lower()
    palette_score = COLOR_PALETTE_COMPAT.get((p1, p2), 0.55)

    rgb1 = top.get("main_color_rgb")
    rgb2 = bot.get("main_color_rgb")

    if not (rgb1 and rgb2 and len(rgb1) == 3 and len(rgb2) == 3):
        return palette_score * 0.75  # sin RGB, penalizar incertidumbre

    dist = rgb_distance(rgb1, rgb2)

    if dist < 0.04:
        rgb_score = 0.50   # idéntico → monocromo no intencionado
    elif dist < 0.12:
        rgb_score = 0.72   # muy similar → análogo, seguro pero no ideal
    elif dist < 0.28:
        rgb_score = 0.92   # contraste suave → combinación clásica
    elif dist < 0.45:
        rgb_score = 1.00   # contraste moderado → zona óptima
    elif dist < 0.62:
        rgb_score = 0.78   # contraste notable → dinámico
    elif dist < 0.78:
        rgb_score = 0.50 if palette_score >= 0.80 else 0.28
    else:
        rgb_score = 0.22   # contraste extremo

    combined = (palette_score * 0.30) + (rgb_score * 0.70)
    return round(min(1.0, combined), 3)


def score_style_coherence(top: dict, bot: dict) -> float:
    s1 = (top.get("style") or "casual").lower()
    s2 = (bot.get("style") or "casual").lower()
    return STYLE_COMPAT.get(s1, {}).get(s2, 0.50)


def score_occasion_match(top: dict, bot: dict) -> float:
    o1 = (top.get("occasion") or "daily").lower()
    o2 = (bot.get("occasion") or "daily").lower()
    return OCCASION_COMPAT.get(o1, {}).get(o2, 0.50)


def score_formality_gap(top: dict, bot: dict) -> float:
    f1 = top.get("formality")
    f2 = bot.get("formality")
    if f1 is None or f2 is None:
        return 0.60
    gap = abs(int(float(f1)) - int(float(f2)))
    return {0: 1.0, 1: 0.80, 2: 0.40, 3: 0.10, 4: 0.0}.get(gap, 0.0)


def score_season_compat(top: dict, bot: dict) -> float:
    s1 = (top.get("season") or "all-season").lower()
    s2 = (bot.get("season") or "all-season").lower()
    return SEASON_COMPAT.get(s1, {}).get(s2, 0.70)


def score_pattern_clash(top: dict, bot: dict) -> float:
    BOLD = {"stripes", "plaid", "floral", "geometric", "animal_print", "abstract", "text"}
    p1 = (top.get("pattern") or "solid").lower()
    p2 = (bot.get("pattern") or "solid").lower()
    if p1 == "solid" and p2 == "solid": return 1.0
    if p1 == "solid" or p2 == "solid":  return 0.90
    if p1 == p2:                         return 0.45
    if p1 in BOLD and p2 in BOLD:        return 0.25
    return 0.65


def compute_score(top: dict, bot: dict) -> tuple[float, dict]:
    details = {
        "color_harmony":   round(score_color_harmony(top, bot), 3),
        "style_coherence": round(score_style_coherence(top, bot), 3),
        "occasion_match":  round(score_occasion_match(top, bot), 3),
        "formality_gap":   round(score_formality_gap(top, bot), 3),
        "season_compat":   round(score_season_compat(top, bot), 3),
        "pattern_clash":   round(score_pattern_clash(top, bot), 3),
    }
    total = sum(details[k] * WEIGHTS[k] for k in WEIGHTS)
    return round(total, 4), details

# ══════════════════════════════════════════════════════════════════════
# HARD FILTERS
# ══════════════════════════════════════════════════════════════════════

def passes_hard_filters(top: dict, bot: dict) -> tuple[bool, str]:
    f1 = top.get("formality")
    f2 = bot.get("formality")
    if f1 is not None and f2 is not None:
        if abs(int(float(f1)) - int(float(f2))) >= 3:
            return False, "formality_extreme_gap"

    s1 = (top.get("style") or "").lower()
    s2 = (bot.get("style") or "").lower()
    if "sport" in (s1, s2) and "formal" in (s1, s2):
        return False, "sport_formal_clash"

    BOLD = {"animal_print", "plaid", "floral", "geometric"}
    p1 = (top.get("pattern") or "solid").lower()
    p2 = (bot.get("pattern") or "solid").lower()
    if p1 in BOLD and p2 in BOLD and p1 != p2:
        return False, "double_bold_pattern"

    o1 = (top.get("occasion") or "daily").lower()
    o2 = (bot.get("occasion") or "daily").lower()
    if "sport" in (o1, o2):
        other = o2 if o1 == "sport" else o1
        if other in {"work", "party", "home"}:
            return False, f"sport_with_{other}"

    return True, ""

# ══════════════════════════════════════════════════════════════════════
# SELECCIÓN DIVERSIFICADA POR COLOR
# ══════════════════════════════════════════════════════════════════════

def diverse_top_n(candidates: list[tuple], top_n: int, min_color_dist: float) -> list[tuple]:
    """
    Selecciona hasta top_n candidatos garantizando diversidad de color.

    Algoritmo:
      1. Tomar el mejor score siempre
      2. Para cada siguiente candidato (orden score desc), incluirlo
         solo si su RGB dista >= min_color_dist de todos los ya seleccionados
      3. Si no tiene RGB, incluir si quedan slots (fallback)
      4. Continuar hasta top_n o agotar candidatos

    Parámetros:
      candidates     : lista de (score, detail, bot) ordenada desc por score
      top_n          : máximo de pares a seleccionar
      min_color_dist : distancia mínima entre RGBs de bottoms seleccionados
    """
    selected = []
    selected_rgbs = []

    for score, detail, bot in candidates:
        if len(selected) >= top_n:
            break

        bot_rgb = bot.get("main_color_rgb")

        if not (bot_rgb and len(bot_rgb) == 3):
            # Sin RGB: incluir solo si no llenamos ya top_n con RGB
            if len(selected) < top_n:
                selected.append((score, detail, bot))
            continue

        # Verificar distancia mínima con todos los ya seleccionados
        too_close = any(
            rgb_distance(bot_rgb, existing_rgb) < min_color_dist
            for existing_rgb in selected_rgbs
            if existing_rgb
        )

        if not too_close:
            selected.append((score, detail, bot))
            selected_rgbs.append(bot_rgb)

    return selected

# ══════════════════════════════════════════════════════════════════════
# BASE DE DATOS
# ══════════════════════════════════════════════════════════════════════

def get_conn():
    return psycopg2.connect(**DB_CONFIG)


def fetch_garments(conn, store_id=None, gender=None) -> list[dict]:
    q = """
        SELECT
            g.id,
            g.store_id,
            g.name,
            g.gender,
            g.garment_type,
            g.main_color,
            g.fit,
            g.style,
            g.in_stock,
            g.attributes->>'color_palette'  AS color_palette,
            g.attributes->>'pattern'        AS pattern,
            g.attributes->>'occasion'       AS occasion,
            g.attributes->>'season'         AS season,
            g.attributes->>'formality'      AS formality,
            g.attributes->'main_color_rgb'  AS main_color_rgb
        FROM garments g
        WHERE g.attributes IS NOT NULL
          AND g.attributes != '{}'::jsonb
          AND g.in_stock = true
    """
    params = []
    if store_id:
        q += " AND g.store_id = %s"
        params.append(store_id)
    if gender:
        q += " AND g.gender = %s"
        params.append(gender)
    q += " ORDER BY g.id"

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(q, params)
        rows = []
        for r in cur.fetchall():
            d = dict(r)
            rgb = d.get("main_color_rgb")
            if isinstance(rgb, str):
                try:    d["main_color_rgb"] = json.loads(rgb)
                except: d["main_color_rgb"] = None
            f = d.get("formality")
            if f is not None:
                try:    d["formality"] = int(float(f))
                except: d["formality"] = None
            rows.append(d)
    return rows


def get_existing_pairs(conn) -> set[tuple]:
    existing = set()
    with conn.cursor() as cur:
        cur.execute("""
            SELECT og_top.garment_id, og_bot.garment_id
            FROM outfits o
            JOIN outfit_garments og_top ON og_top.outfit_id = o.id AND og_top.role = 'top'
            JOIN outfit_garments og_bot ON og_bot.outfit_id = o.id AND og_bot.role = 'bottom'
            WHERE o.user_id IS NULL AND o.origin = 'automatic'
        """)
        for row in cur.fetchall():
            existing.add((row[0], row[1]))
    return existing


def insert_outfit(conn, top_id: int, bottom_id: int, store_id: int,
                  gender: str, score: float, score_detail: dict) -> int:
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO outfits (user_id, origin, generated_at)
            VALUES (NULL, 'automatic', now())
            RETURNING id
        """)
        outfit_id = cur.fetchone()[0]
        cur.execute("""
            INSERT INTO outfit_garments (outfit_id, garment_id, role)
            VALUES (%s, %s, 'top'), (%s, %s, 'bottom')
        """, (outfit_id, top_id, outfit_id, bottom_id))
    conn.commit()
    return outfit_id


def reset_system_outfits(conn):
    with conn.cursor() as cur:
        cur.execute("""
            DELETE FROM outfit_garments
            WHERE outfit_id IN (
                SELECT id FROM outfits WHERE user_id IS NULL AND origin = 'automatic'
            )
        """)
        cur.execute("DELETE FROM outfits WHERE user_id IS NULL AND origin = 'automatic'")
    conn.commit()
    print("🗑️  Outfits del sistema borrados.")

# ══════════════════════════════════════════════════════════════════════
# GENERADOR
# ══════════════════════════════════════════════════════════════════════

TOP_TYPES    = {"top", "outerwear", "activewear_top"}
BOTTOM_TYPES = {"bottom", "activewear_bottom"}


def generate(conn, garments: list[dict], threshold: float, top_n: int,
             min_color_dist: float, dry_run: bool, existing_pairs: set) -> dict:

    stats = {
        "total_tops": 0, "total_bottoms": 0,
        "pairs_evaluated": 0, "pairs_hard_filtered": 0,
        "pairs_score_filtered": 0, "pairs_color_deduped": 0,
        "outfits_created": 0, "outfits_skipped_existing": 0,
        "scores": [],
    }

    groups = defaultdict(lambda: {"tops": [], "bottoms": []})
    for g in garments:
        key = (g["store_id"], g.get("gender"))
        if g.get("garment_type") in TOP_TYPES:
            groups[key]["tops"].append(g)
        if g.get("garment_type") in BOTTOM_TYPES:
            groups[key]["bottoms"].append(g)

    print(f"\n🔍 Grupos (store_id, gender): {list(groups.keys())}\n")

    for (store_id, gender), group in groups.items():
        tops    = group["tops"]
        bottoms = group["bottoms"]

        if not tops or not bottoms:
            print(f"  ⚠️  ({store_id}, {gender}): sin tops o bottoms — saltando")
            continue

        stats["total_tops"]    += len(tops)
        stats["total_bottoms"] += len(bottoms)

        print(f"  📐 ({store_id}, {gender}): {len(tops)} tops × "
              f"{len(bottoms)} bottoms = {len(tops)*len(bottoms):,} pares")

        for top in tops:
            candidates = []

            for bot in bottoms:
                stats["pairs_evaluated"] += 1

                ok, reason = passes_hard_filters(top, bot)
                if not ok:
                    stats["pairs_hard_filtered"] += 1
                    continue

                score, detail = compute_score(top, bot)
                if score < threshold:
                    stats["pairs_score_filtered"] += 1
                    continue

                candidates.append((score, detail, bot))

            # Ordenar desc por score
            candidates.sort(key=lambda x: x[0], reverse=True)

            # Selección diversificada por color
            before = len(candidates)
            selected = diverse_top_n(candidates, top_n, min_color_dist)
            stats["pairs_color_deduped"] += before - len(selected)

            for score, detail, bot in selected:
                pair = (top["id"], bot["id"])

                if pair in existing_pairs:
                    stats["outfits_skipped_existing"] += 1
                    continue

                if not dry_run:
                    insert_outfit(conn, top["id"], bot["id"],
                                  store_id, gender, score, detail)
                    existing_pairs.add(pair)

                stats["outfits_created"] += 1
                stats["scores"].append(score)

    return stats

# ══════════════════════════════════════════════════════════════════════
# ESTADÍSTICAS
# ══════════════════════════════════════════════════════════════════════

def print_stats(stats: dict):
    scores = stats["scores"]
    print(f"\n{'═'*54}")
    print(f"  RESULTADOS")
    print(f"{'═'*54}")
    print(f"  Tops procesados        : {stats['total_tops']:,}")
    print(f"  Bottoms disponibles    : {stats['total_bottoms']:,}")
    print(f"  Pares evaluados        : {stats['pairs_evaluated']:,}")
    print(f"  Filtrados (hard)       : {stats['pairs_hard_filtered']:,}")
    print(f"  Filtrados (score)      : {stats['pairs_score_filtered']:,}")
    print(f"  Filtrados (color dup)  : {stats['pairs_color_deduped']:,}")
    print(f"  Ya existían            : {stats['outfits_skipped_existing']:,}")
    print(f"  Outfits creados        : {stats['outfits_created']:,}")

    if scores:
        avg = sum(scores) / len(scores)
        print(f"\n  Score promedio         : {avg:.3f}")
        print(f"  Score máximo           : {max(scores):.3f}")
        print(f"  Score mínimo           : {min(scores):.3f}")

        buckets = [
            ("≥ 0.80",    sum(1 for s in scores if s >= 0.80)),
            ("0.70–0.79", sum(1 for s in scores if 0.70 <= s < 0.80)),
            ("0.60–0.69", sum(1 for s in scores if 0.60 <= s < 0.70)),
            ("0.55–0.59", sum(1 for s in scores if 0.55 <= s < 0.60)),
        ]
        print(f"\n  Distribución de scores:")
        max_count = max(c for _, c in buckets) or 1
        for label, count in buckets:
            bar = "█" * int(count / max_count * 28)
            print(f"    {label}   {count:>5}  {bar}")
    print(f"{'═'*54}\n")

# ══════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════

def run(threshold, top_n, min_color_dist, dry_run, gender_filter, store_filter, reset):
    print(f"\n{'='*54}")
    print(f"  outfit_generator v2  —  {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"  threshold={threshold}  top_n={top_n}  "
          f"min_color_dist={min_color_dist}  dry_run={dry_run}")
    print(f"{'='*54}")

    conn = get_conn()

    if reset:
        reset_system_outfits(conn)

    garments = fetch_garments(conn, store_id=store_filter, gender=gender_filter)
    tops    = [g for g in garments if g["garment_type"] in TOP_TYPES]
    bottoms = [g for g in garments if g["garment_type"] in BOTTOM_TYPES]
    print(f"\n📦 Garments cargados: {len(garments)} total "
          f"({len(tops)} tops, {len(bottoms)} bottoms)")

    if not garments:
        print("❌ Sin prendas con attributes. Corre garment_enricher_v3.py primero.")
        conn.close()
        return

    existing = get_existing_pairs(conn)
    print(f"📋 Outfits del sistema ya existentes: {len(existing):,}")

    stats = generate(conn, garments, threshold, top_n, min_color_dist, dry_run, existing)
    print_stats(stats)

    if dry_run:
        print("🔍 Modo dry-run: no se guardó nada.")
    else:
        print(f"✅ {stats['outfits_created']:,} outfits guardados en BD.\n")

    conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold",       type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--top-n",           type=int,   default=DEFAULT_TOP_N)
    ap.add_argument("--min-color-dist",  type=float, default=DEFAULT_MIN_COLOR_DIST,
                    help="Distancia RGB mínima entre bottoms seleccionados (0–1, default 0.12)")
    ap.add_argument("--dry-run",   action="store_true")
    ap.add_argument("--gender",    default=None)
    ap.add_argument("--store-id",  type=int, default=None)
    ap.add_argument("--reset",     action="store_true",
                    help="Borra outfits automáticos existentes antes de regenerar")
    args = ap.parse_args()

    run(
        threshold      = args.threshold,
        top_n          = args.top_n,
        min_color_dist = args.min_color_dist,
        dry_run        = args.dry_run,
        gender_filter  = args.gender,
        store_filter   = args.store_id,
        reset          = args.reset,
    )