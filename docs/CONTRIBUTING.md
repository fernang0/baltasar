Contribuir
==========

Pequeña guía para desarrollar y contribuir al proyecto.

Configuración local
--------------------
1. Clona el repositorio y crea un entorno virtual: `python -m venv .venv && .venv\Scripts\activate` (Windows).
2. Rellena `.env` a partir de `env.example`.
3. Instala dependencias: `pip install -r requirements.txt`.

Desarrollo
----------
- Para probar el pipeline de enriquecimiento en local, ejecuta:

  python garment_enricherv2.py --limit 5 --no-batch

- Para generar outfits en modo prueba:

  python outfit_generator_v2.py --dry-run

Buenas prácticas
---------------
- Mantén cambios pequeños y atómicos.
- Añade tests si introduces lógica compleja de scoring o filtros.
- Documenta cualquier cambio en `docs/`.

Pull requests
-------------
- Crea una rama con nombre descriptivo.
- Incluye una descripción clara y pasos para reproducir.
- Ejecuta linters/tests antes de enviar la PR.
