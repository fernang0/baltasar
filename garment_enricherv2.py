"""
garment_enricher_v3.py
========================
Solo datos REALES. Sin hardcoding.

Fuente         Campo             Cómo se obtiene
─────────────────────────────────────────────────────────────────────
BD (ya existe) category          respetado tal cual (slug de tienda)
BD (ya existe) garment_type      respetado (lo pone el scraper)
BD (ya existe) gender            respetado (lo pone el scraper)
Nombre prenda  fit               regex sobre el nombre del producto
Haiku Vision   main_color        color principal de la prenda
Haiku Vision   secondary_color   segundo color si existe
Haiku Vision   color_palette     warm/cool/neutral
Haiku Vision   style             casual/smart-casual/formal/sport/etc.
Haiku Vision   pattern           solid/stripes/floral/etc.
Haiku Vision   neckline          crew/v-neck/etc.
Haiku Vision   sleeve_length     sleeveless/short/3-4/long/none
Haiku Vision   fabric_texture    smooth/knit/denim/etc.
Haiku Vision   formality         0-4
Haiku Vision   occasion          daily/work/sport/outdoor/home/party
Haiku Vision   season            spring/summer/autumn/winter/all-season
Haiku Vision   has_hood          bool
Haiku Vision   has_zipper        bool
Haiku Vision   has_buttons       bool

Columnas BD actualizadas:
  main_color, fit, style  (solo si están NULL)
  attributes              (JSONB, siempre)

NO se tocan: category, garment_type, gender, price, size, etc.

Uso:
    pip install psycopg2-binary pillow requests anthropic python-dotenv

    python garment_enricher_v3.py               # todas sin attributes
    python garment_enricher_v3.py --limit 5     # prueba rápida (síncrono)
    python garment_enricher_v3.py --no-batch    # síncrono, sin esperar 24h
    python garment_enricher_v3.py --force       # reprocesar todo
    python garment_enricher_v3.py --only-csv    # solo exportar CSV desde BD
"""

import os, sys, json, time, base64, argparse, csv, re
from io import BytesIO
from datetime import datetime

import requests
import psycopg2
import psycopg2.extras
from PIL import Image
from dotenv import load_dotenv
import anthropic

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
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
IMAGE_SIZE        = (200, 200)
BATCH_SIZE        = 50
CSV_OUTPUT        = "garments_enriched.csv"

# ══════════════════════════════════════════════════════════════════════
# FIT DESDE NOMBRE — regex sobre texto real del producto
# ══════════════════════════════════════════════════════════════════════

FIT_PATTERNS = [
    (r"\bslim\s*fit\b",     "slim"),
    (r"\bregular\s*fit\b",  "regular"),
    (r"\brelaxed\s*fit\b",  "relaxed"),
    (r"\brelaxed\b",        "relaxed"),
    (r"\bwide\b",           "relaxed"),
    (r"\boversize[d]?\b",   "oversized"),
    (r"\bstraight\s*fit\b", "straight"),
    (r"\bstraight\b",       "straight"),
    (r"\bskinny\b",         "slim"),
    (r"\btapered\b",        "slim"),
    (r"\bcropped\b",        "cropped"),
    (r"\bbaggy\b",          "oversized"),
    (r"\bwide\s*leg\b",     "relaxed"),
]

def infer_fit_from_name(name: str) -> str | None:
    name_lower = name.lower()
    for pattern, fit_value in FIT_PATTERNS:
        if re.search(pattern, name_lower):
            return fit_value
    return None

# ══════════════════════════════════════════════════════════════════════
# HAIKU VISION — todos los campos visuales incluyendo colores
# ══════════════════════════════════════════════════════════════════════

VISION_SYSTEM = (
    "Eres un experto en moda. Respondes ÚNICAMENTE con JSON válido, "
    "sin texto adicional, sin markdown, sin explicaciones."
)

VISION_PROMPT = """\
Analiza esta prenda de ropa. Responde SOLO con JSON, nada más.

{
  "main_color": "nombre del color principal de la PRENDA (no el fondo), en inglés, ej: black, white, navy, beige, red, olive, pink, burgundy",
  "main_color_rgb": [R, G, B],
  "secondary_color": "segundo color si existe, si no hay escribir null",
  "secondary_color_rgb": [R, G, B],
  "color_palette": "warm|cool|neutral",
  "style": "casual|smart-casual|formal|streetwear|sport|bohemian|workwear",
  "pattern": "solid|stripes|plaid|floral|geometric|animal_print|abstract|logo|text|other",
  "neckline": "crew|v-neck|polo|turtleneck|button-down|hooded|none|other",
  "sleeve_length": "sleeveless|short|3-4|long|none",
  "fabric_texture": "smooth|knit|denim|leather|linen|textured|fleece|technical|other",
  "formality": 1,
  "occasion": "daily|work|sport|outdoor|home|party",
  "season": "spring|summer|autumn|winter|all-season",
  "has_hood": false,
  "has_zipper": false,
  "has_buttons": false
}

Reglas:
- main_color y secondary_color: describe el color de la PRENDA, ignora el fondo blanco/gris
- main_color_rgb y secondary_color_rgb: valores RGB aproximados del color de la prenda, ej: [30, 30, 30] para negro, [255, 255, 255] para blanco
- secondary_color y secondary_color_rgb: null si no hay segundo color relevante
- color_palette: warm=rojos/naranjas/amarillos/beige, cool=azules/verdes/morados, neutral=negro/blanco/gris/beige
- formality: 0=activewear 1=casual 2=smart-casual 3=business 4=formal
- Solo el JSON, sin texto extra."""


def pil_to_b64(img: Image.Image) -> str:
    buf = BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def get_client() -> anthropic.Anthropic:
    if not ANTHROPIC_API_KEY:
        print("❌ ANTHROPIC_API_KEY no configurada.")
        sys.exit(1)
    return anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def vision_single(client, img_b64: str) -> dict | None:
    try:
        resp = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=300,
            system=VISION_SYSTEM,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": img_b64}},
                {"type": "text", "text": VISION_PROMPT},
            ]}],
        )
        text = re.sub(r"```json|```", "", resp.content[0].text).strip()
        return json.loads(text)
    except Exception as e:
        print(f"    ⚠️  Vision error: {e}")
        return None


def vision_batch(client, items: list[dict]) -> dict[int, dict | None]:
    """Batch API — 50% más barato, resultados en <24h."""
    reqs = [
        anthropic.types.message_create_params.MessageCreateParamsNonStreaming(
            custom_id=str(item["id"]),
            params={
                "model":      "claude-haiku-4-5",
                "max_tokens": 300,
                "system":     VISION_SYSTEM,
                "messages": [{"role": "user", "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": item["img_b64"]}},
                    {"type": "text", "text": VISION_PROMPT},
                ]}],
            }
        )
        for item in items
    ]
    print(f"  📤 Enviando batch de {len(items)} imágenes a Haiku...")
    batch = client.messages.batches.create(requests=reqs)
    print(f"  🔄 Batch {batch.id} — esperando resultados...")

    while True:
        batch = client.messages.batches.retrieve(batch.id)
        if batch.processing_status == "ended":
            break
        c = batch.request_counts
        print(f"     ⏳ processing={c.processing} ok={c.succeeded} err={c.errored}")
        time.sleep(10)

    results = {}
    for r in client.messages.batches.results(batch.id):
        gid = int(r.custom_id)
        if r.result.type == "succeeded":
            try:
                text = re.sub(r"```json|```", "", r.result.message.content[0].text).strip()
                results[gid] = json.loads(text)
            except Exception as e:
                print(f"  ⚠️  Parse error id={gid}: {e}")
                results[gid] = None
        else:
            print(f"  ⚠️  Error id={gid}: {r.result.error}")
            results[gid] = None
    return results

# ══════════════════════════════════════════════════════════════════════
# BASE DE DATOS
# ══════════════════════════════════════════════════════════════════════

def get_conn():
    return psycopg2.connect(**DB_CONFIG)


def fetch_garments(conn, limit=None, force=False) -> list[dict]:
    q = """
        SELECT id, name, image_url,
               category, garment_type, gender,
               fit, style, main_color,
               attributes
        FROM garments
        WHERE image_url IS NOT NULL AND image_url != ''
    """
    if not force:
        q += " AND (attributes IS NULL OR attributes = '{}'::jsonb)"
    q += " ORDER BY id"
    if limit:
        q += f" LIMIT {limit}"
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(q)
        return [dict(r) for r in cur.fetchall()]


def ensure_conn(conn):
    """Reconecta si la conexión está caída."""
    try:
        conn.cursor().execute("SELECT 1")
        return conn
    except Exception:
        print("    🔄 Reconectando a BD...")
        try:
            conn.close()
        except Exception:
            pass
        return psycopg2.connect(**DB_CONFIG)


def update_garment(conn, gid: int, updates: dict, attributes: dict):
    set_clauses = ["attributes = %s", "last_updated = now()"]
    params      = [json.dumps(attributes)]

    for col, val in updates.items():
        if val is not None:
            set_clauses.append(f"{col} = %s")
            params.append(val)

    params.append(gid)
    sql = f"UPDATE garments SET {', '.join(set_clauses)} WHERE id = %s"

    conn = ensure_conn(conn)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows_affected = cur.rowcount
        conn.commit()
        if rows_affected == 0:
            print(f"    ⚠️  id={gid}: 0 filas afectadas (¿existe el id?)")
        else:
            print(f"    💾 id={gid}: guardado OK")
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        print(f"    ❌ DB error id={gid}: {e}")
        raise
    return conn

# ══════════════════════════════════════════════════════════════════════
# CSV
# ══════════════════════════════════════════════════════════════════════

CSV_COLS = [
    "id", "name", "image_url", "category", "garment_type", "gender",
    "main_color", "fit", "style",
    "color_palette", "secondary_color",
    "pattern", "neckline", "sleeve_length", "fabric_texture",
    "formality", "occasion", "season",
    "has_hood", "has_zipper", "has_buttons",
]


def export_csv(rows: list[dict], path: str = CSV_OUTPUT):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            attrs = row.get("attributes") or {}
            if isinstance(attrs, str):
                try:
                    attrs = json.loads(attrs)
                except:
                    attrs = {}
            flat = {k: row.get(k) for k in CSV_COLS}
            for key in ["color_palette", "secondary_color", "pattern", "neckline",
                        "sleeve_length", "fabric_texture", "formality", "occasion",
                        "season", "has_hood", "has_zipper", "has_buttons"]:
                flat[key] = attrs.get(key)
            w.writerow(flat)
    print(f"\n💾 CSV: {path} ({len(rows)} filas)")

# ══════════════════════════════════════════════════════════════════════
# PIPELINE PRINCIPAL
# ══════════════════════════════════════════════════════════════════════

def process_garment(g: dict) -> dict | None:
    """Descarga imagen y prepara datos locales (sin llamar a Haiku todavía)."""
    gid  = g["id"]
    name = g["name"]
    url  = g.get("image_url", "")

    if not url:
        return None

    try:
        resp     = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        img_orig = Image.open(BytesIO(resp.content)).convert("RGB")
    except Exception as e:
        print(f"    ⚠️  Descarga fallida: {e}")
        return None

    fit_from_name = infer_fit_from_name(name)

    img_small = img_orig.copy()
    img_small.thumbnail(IMAGE_SIZE, Image.LANCZOS)

    return {
        "id":           gid,
        "name":         name,
        "image_url":    url,
        "img_b64":      pil_to_b64(img_small),
        "category":     g.get("category"),
        "garment_type": g.get("garment_type"),
        "gender":       g.get("gender"),
        "fit_from_name": fit_from_name,
    }


def run(limit, force, use_batch, only_csv):
    print(f"\n{'='*62}")
    print(f"  garment_enricher v3  —  {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"  Colores + atributos visuales 100% por Haiku")
    print(f"{'='*62}\n")

    conn   = get_conn()
    client = None if only_csv else get_client()

    # ── Solo CSV ──────────────────────────────────────────────────────
    if only_csv:
        print("📂 Exportando CSV desde BD...")
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT id, name, image_url, category, garment_type, gender, "
                "       main_color, fit, style, attributes "
                "FROM garments ORDER BY id"
                + (f" LIMIT {limit}" if limit else "")
            )
            rows = [dict(r) for r in cur.fetchall()]
        export_csv(rows)
        conn.close()
        return

    # ── Cargar prendas ────────────────────────────────────────────────
    garments = fetch_garments(conn, limit=limit, force=force)
    total    = len(garments)
    print(f"📦 Prendas a procesar: {total}")
    if total == 0:
        print("✅ Todo procesado. Usa --force para reprocesar.")
        conn.close()
        return

    enriched, failed = [], []
    batches = [garments[i:i+BATCH_SIZE] for i in range(0, total, BATCH_SIZE)]
    print(f"🗂️  {len(batches)} lote(s) × {BATCH_SIZE}\n")

    for b_num, batch in enumerate(batches, 1):
        print(f"\n── Lote {b_num}/{len(batches)} {'─'*44}")
        prepared = []

        for g in batch:
            print(f"  [{g['id']}] {g['name'][:55]}")
            result = process_garment(g)
            if result is None:
                failed.append(g["id"])
                continue
            fit_log = result["fit_from_name"] or "(haiku lo verá)"
            print(f"    fit_nombre={fit_log}")
            prepared.append(result)

        if not prepared:
            continue

        # ── Haiku Vision ──────────────────────────────────────────────
        if use_batch and len(prepared) > 1:
            vis_results = vision_batch(client, prepared)
        else:
            vis_results = {}
            for item in prepared:
                print(f"  👁️  Haiku [{item['id']}]...")
                vis_results[item["id"]] = vision_single(client, item["img_b64"])

        # ── Combinar y persistir ──────────────────────────────────────
        for item in prepared:
            gid = item["id"]
            vis = vis_results.get(gid) or {}

            fit_final = item["fit_from_name"] or None

            attributes = {
                # Colores desde Haiku
                "main_color":           vis.get("main_color"),
                "main_color_rgb":       vis.get("main_color_rgb"),
                "secondary_color":      vis.get("secondary_color"),
                "secondary_color_rgb":  vis.get("secondary_color_rgb"),
                "color_palette":        vis.get("color_palette"),
                # Resto visual desde Haiku
                "style":           vis.get("style"),
                "pattern":         vis.get("pattern"),
                "neckline":        vis.get("neckline"),
                "sleeve_length":   vis.get("sleeve_length"),
                "fabric_texture":  vis.get("fabric_texture"),
                "formality":       vis.get("formality"),
                "occasion":        vis.get("occasion"),
                "season":          vis.get("season"),
                "has_hood":        vis.get("has_hood", False),
                "has_zipper":      vis.get("has_zipper", False),
                "has_buttons":     vis.get("has_buttons", False),
                # Metadata
                "enriched_at":     datetime.utcnow().isoformat(),
                "vision_model":    "claude-haiku-4-5",
            }
            # Limpiar Nones
            attributes = {k: v for k, v in attributes.items() if v is not None}

            updates = {
                "main_color": vis.get("main_color"),
                "fit":        fit_final,
                "style":      vis.get("style"),
            }

            conn = update_garment(conn, gid, updates, attributes)

            enriched.append({
                **item,
                "main_color": vis.get("main_color"),
                "fit":        fit_final,
                "style":      vis.get("style"),
                "attributes": attributes,
            })

            print(f"    ✅ color={vis.get('main_color','?'):<14} "
                  f"style={vis.get('style','?'):<14} "
                  f"pattern={vis.get('pattern','?'):<12} "
                  f"season={vis.get('season','?')}")

        if b_num < len(batches):
            time.sleep(2)

    # ── Resumen ───────────────────────────────────────────────────────
    print(f"\n{'='*62}")
    print(f"  ✅ Enriquecidas : {len(enriched)} / {total}")
    if failed:
        print(f"  ❌ Fallidas    : {failed}")
    print(f"{'='*62}")

    if enriched:
        export_csv(enriched)

    conn.close()


# ══════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit",    type=int, default=None, help="Procesar solo N prendas")
    ap.add_argument("--force",    action="store_true",    help="Reprocesar aunque ya tengan attributes")
    ap.add_argument("--no-batch", action="store_true",    help="Síncrono en vez de Batch API")
    ap.add_argument("--only-csv", action="store_true",    help="Solo exportar CSV desde BD")
    args = ap.parse_args()
    run(args.limit, args.force, not args.no_batch, args.only_csv)