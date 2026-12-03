"""
Lista las ligas que tienen partidos en una fecha (hora de Chile), según
api-football, ordenadas por cantidad de partidos. Marca con * las que ya
están en COMPETICIONES. Sirve para decidir qué ligas agregar al reporte.

    python herramientas/ligas_por_fecha.py 2026-12-03
"""

import os
import sys
from collections import Counter

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.app import COMPETICIONES  # noqa: E402
from crear_db_y_partidos import API_KEY, BASE_URL  # noqa: E402

fecha = sys.argv[1]
respuesta = requests.get(
    f"{BASE_URL}/fixtures",
    headers={"x-apisports-key": API_KEY},
    params={"date": fecha, "timezone": "America/Santiago"},
    timeout=30,
)
fixtures = respuesta.json().get("response", [])
ya = {c["id"] for c in COMPETICIONES}
conteo = Counter()
nombres = {}
for f in fixtures:
    liga = f["league"]
    conteo[liga["id"]] += 1
    nombres[liga["id"]] = f"{liga['country']} - {liga['name']} (season {liga['season']})"
print(f"{len(fixtures)} partidos el {fecha} en {len(conteo)} ligas")
for league_id, n in conteo.most_common():
    print(f"{'*' if league_id in ya else ' '} {league_id:>5} {n:>3}  {nombres[league_id]}")
