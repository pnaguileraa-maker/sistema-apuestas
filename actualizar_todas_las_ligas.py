"""
Refresca partidos, escudos y estadísticas (córners/tarjetas/tiros al arco)
de TODAS las ligas y copas configuradas en backend/app.py (COMPETICIONES y
COPAS) — una corrida que deja apuestas.db al día antes de generar cualquier
reporte.

Pensado para correr cada noche desde GitHub Actions (ver
.github/workflows/reporte_telegram.yml) antes de enviar_telegram.py, pero
también sirve para refrescar todo a mano:
    python actualizar_todas_las_ligas.py

Si una competición falla (id inexistente, sin temporada vigente, API caída
para esa liga), se registra y se sigue con las demás: una liga rota no debe
dejar sin reporte al resto.
"""

import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend.app import COMPETICIONES, COPAS  # noqa: E402
from cargar_liga import cargar_liga  # noqa: E402

if __name__ == "__main__":
    fallidas = []
    for liga in COMPETICIONES + COPAS:
        print(f"\n=== {liga['nombre']} (league_id={liga['id']}) ===")
        try:
            cargar_liga(liga["id"])
        except Exception:  # noqa: BLE001 — seguir con las demás ligas
            traceback.print_exc()
            fallidas.append(f"{liga['nombre']} ({liga['id']})")

    if fallidas:
        print(f"\nCompeticiones que fallaron ({len(fallidas)}): {', '.join(fallidas)}")
