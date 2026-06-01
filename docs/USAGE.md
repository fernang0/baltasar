Uso detallado
=================

En este repositorio hay dos scripts principales:

- `garment_enricherv2.py` — Enriquecimiento visual de prendas y export CSV.
- `outfit_generator_v2.py` — Generador automático de outfits (top+bottom).

Preparación
-----------
1. Copia `env.example` a `.env` y rellena las variables (`DB_*`, `ANTHROPIC_API_KEY`).
2. Instala dependencias: `pip install -r requirements.txt`.
3. Asegúrate de que la base de datos Postgres está accesible y contiene la tabla `garments` con los campos básicos (id, name, image_url, category, garment_type, gender, in_stock, attributes, etc.).

`garment_enricherv2.py` — opciones y ejemplos
------------------------------------------------
Descripción: descarga imágenes desde `image_url`, llama al sistema de visión (Anthropic Haiku), infiere atributos adicionales y rellena la columna `attributes` (JSONB) en la BD. También puede exportar un CSV con columnas planas.

Parámetros comunes (ver cabecera del script):

- `--limit N` : procesa solo N prendas (útil para pruebas).
- `--no-batch` : procesa síncronamente (sin usar batches/cola).
- `--force` : re-procesar prendas aunque tengan `attributes`.
- `--only-csv` : no llama a la API ni modifica BD; exporta CSV desde la BD.

Ejemplos:

```
python garment_enricherv2.py --limit 5 --no-batch
python garment_enricherv2.py --only-csv
```

Salida:
- Archivo CSV por defecto: `garments_enriched.csv`.

`outfit_generator_v2.py` — opciones y ejemplos
------------------------------------------------
Descripción: carga prendas con `attributes` desde la BD, calcula scores entre tops y bottoms y guarda outfits automáticos en la BD.

Parámetros destacables:

- `--dry-run` : no guarda outfits en la BD (solo imprime estadísticas).
- `--threshold FLOAT` : score mínimo para considerar un par (default ~0.55).
- `--top-n N` : número máximo de bottoms por top (default 6).
- `--min-color-dist FLOAT` : distancia RGB mínima entre bottoms seleccionados (0–1).
- `--gender` : filtrar por género.
- `--store-id` : filtrar por tienda.
- `--reset` : eliminar outfits automáticos existentes antes de generar.

Ejemplos:

```
python outfit_generator_v2.py --dry-run
python outfit_generator_v2.py --threshold 0.6 --top-n 4 --min-color-dist 0.15
python outfit_generator_v2.py --store-id 1 --gender mujer
```

Solución de problemas rápida
----------------------------
- Si `ANTHROPIC_API_KEY` no está configurada, `garment_enricherv2.py` saldrá con error.
- Si `outfit_generator_v2.py` muestra "Sin prendas con attributes", corre primero `garment_enricherv2.py`.
- Para pruebas locales sin Anthropic, usa `--only-csv` y/o crea `garments_enriched.csv` manualmente con formato apropiado.
