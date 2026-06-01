# baltasar

Proyecto: Enriquecimiento de prendas y generación de outfits

Resumen
- **Propósito:** Enriquecer un catálogo de prendas con atributos visuales (color, estilo, pattern, etc.) usando un sistema de visión/IA y generar outfits automáticos (top+bottom) con scoring basado en color y compatibilidad.
- **Scripts principales:** `garment_enricherv2.py` (enriquecimiento y export CSV) y `outfit_generator_v2.py` (generación de outfits).

Contenido
- **Requisitos y setup rápido**: Instalación de dependencias y variables de entorno.
- **Uso**: ejemplos de ejecución para los scripts principales.
- **Documentación detallada**: ver carpeta `docs/`.

Requisitos
- Python 3.9+ (recomendado)
- PostgreSQL accesible con las credenciales en `.env`
- Clave de Anthropic para el sistema de visión

Instalación rápida
1. Copia las variables de ejemplo a `.env` y rellena los valores:

	 cp env.example .env

2. Instala dependencias:

	 pip install -r requirements.txt

3. Asegúrate de que la base de datos contiene la tabla `garments` usada por los scripts (el proyecto asume un esquema existente).

Uso — resumen rápido
- Enriquecer prendas desde la base de datos y exportar CSV:

	python garment_enricherv2.py --only-csv

- Ejecutar enriquecimiento (batch / Haiku Vision):

	python garment_enricherv2.py
	python garment_enricherv2.py --limit 5 --no-batch

- Generar outfits (modo dry-run o guardando en BD):

	python outfit_generator_v2.py --dry-run --top-n 6
	python outfit_generator_v2.py --threshold 0.6 --store-id 1

Archivos importantes
- [env.example](env.example) — Variables de entorno ejemplo.
- [garment_enricherv2.py](garment_enricherv2.py) — Enriquecimiento de prendas (visón + BD + CSV).
- [outfit_generator_v2.py](outfit_generator_v2.py) — Generador de outfits automático.
- [garments_enriched.csv](garments_enriched.csv) — Ejemplo de salida CSV enriquecido.
- [docs/USAGE.md](docs/USAGE.md) — Instrucciones de uso detalladas.
- [docs/DATA_FORMAT.md](docs/DATA_FORMAT.md) — Formato de columnas y del campo `attributes`.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Explicación de los componentes y flujo.
- [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) — Cómo contribuir y ejecutar en local.

Siguientes pasos recomendados
- Rellenar `.env` con credenciales validas.
- Ejecutar `python garment_enricherv2.py --limit 5 --no-batch` para una prueba rápida.
- Revisar `docs/USAGE.md` para parámetros avanzados.

Licencia
Por defecto sin licencia; añade un archivo `LICENSE` si quieres compartir el proyecto.

Contacto
Abre un issue o contacta al equipo responsable del repositorio.
