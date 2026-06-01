Formato de datos
===============

CSV de ejemplo: `garments_enriched.csv`

Columnas principales (orden en el CSV):

- `id` — identificador interno de la prenda.
- `name` — nombre/título del producto.
- `image_url` — URL de la imagen principal.
- `category` — categoría de producto (ej: jeans, poleras).
- `garment_type` — tipo (top, bottom, outerwear, etc.).
- `gender` — género objetivo (hombre, mujer, unisex).
- `main_color` — nombre del color principal (ej: blue, black).
- `fit` — tipo de fit detectado o inferido (slim, relaxed, etc.).
- `style` — estilo principal (casual, formal, sport, etc.).
- `color_palette` — `warm|cool|neutral`.
- `secondary_color` — color secundario o vacío.
- `pattern` — `solid|stripes|plaid|floral|...`.
- `neckline`, `sleeve_length`, `fabric_texture`, `formality`, `occasion`, `season` — atributos visuales.
- `has_hood`, `has_zipper`, `has_buttons` — booleanos.

Campo `attributes` en la BD (JSONB)
----------------------------------
En la base de datos los datos visuales se guardan en `attributes` (JSONB). Ejemplo de estructura:

```
{
  "main_color": "navy",
  "main_color_rgb": [34, 45, 78],
  "secondary_color": null,
  "color_palette": "cool",
  "style": "casual",
  "pattern": "solid",
  "neckline": "crew",
  "sleeve_length": "short",
  "fabric_texture": "knit",
  "formality": 1,
  "occasion": "daily",
  "season": "all-season",
  "has_hood": false,
  "has_zipper": false,
  "has_buttons": false
}
```

Notas
- `main_color_rgb` es un array [R,G,B] con valores enteros 0–255.
- El CSV exportado aplana algunos campos (extraídos desde `attributes`) para facilitar análisis/visualización fuera de la BD.
