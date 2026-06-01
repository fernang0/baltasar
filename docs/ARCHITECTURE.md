Arquitectura y flujo
====================

Componentes principales

- Base de datos (Postgres): tabla `garments` y tablas `outfits`, `outfit_garments`.
- `garment_enricherv2.py`: pipeline de enriquecimiento visual.
  - Descarga imágenes desde `image_url`.
  - Reduce tamaño y codifica en base64.
  - Llama a Anthropic Haiku para obtener atributos visuales (JSON puro).
  - Actualiza columnas individuales si están vacías y siempre actualiza `attributes` (JSONB).
  - Permite exportar CSV plano (`garments_enriched.csv`).
- `outfit_generator_v2.py`: genera combinaciones top+bottom.
  - Carga prendas con `attributes` desde la BD.
  - Aplica filtros duros y scoring por color/estilo/ocasión/temporada.
  - Selecciona `top_n` bottoms por top con diversidad de color.
  - Inserta outfits en BD o ejecuta en `--dry-run`.

Flujo típico
1. Ejecutar `garment_enricherv2.py` para poblar `attributes`.
2. Ejecutar `outfit_generator_v2.py` para generar outfits automáticos.

Consideraciones operativas
- El servicio de visión puede devolver resultados en batch (procesamiento asíncrono) o en single-call. Revisa flags `--no-batch` y comportamiento por defecto.
- El scoring del generador está calibrado para catálogos mayoritariamente casual; ajusta `DEFAULT_THRESHOLD`, `DEFAULT_TOP_N` y `DEFAULT_MIN_COLOR_DIST` si tu catálogo difiere.
