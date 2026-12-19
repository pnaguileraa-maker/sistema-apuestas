"""
Calendario NBA del día desde la API pública de ESPN (sin key, sin costo),
como RESPALDO de nuestra fuente principal de partidos (API-Basketball).

API-Basketball no trae los partidos de eliminación directa de la NBA Cup
(cuartos, semis y final): se definen sobre la marcha y no aparecen en la
liga NBA de esa API. El 2026-12-04 el reporte salió vacío por eso, con
dos cuartos de final en juego. ESPN sí los lista en su scoreboard.

Se consulta en vivo al armar el reporte (no se guarda en apuestas.db).
"""

import requests

from lesionados_nba import MAPEO_NOMBRES_ESPN

ESPN_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"


def partidos_espn_del_dia(fecha_et: str) -> list[tuple[str, str, str | None]]:
    """[(local, visita, inicio ISO UTC)] con los nombres de nba_teams.name, de los partidos
    que ESPN lista para `fecha_et` (YYYY-MM-DD, fecha oficial NBA en hora
    del Este) y que aún no empiezan. Lista vacía si ESPN no responde: el
    respaldo no debe frenar el reporte."""
    try:
        respuesta = requests.get(
            ESPN_SCOREBOARD_URL,
            params={"dates": fecha_et.replace("-", "")},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        )
    except requests.RequestException as error:
        print(f"No se pudo obtener el calendario de ESPN: {error}")
        return []

    if respuesta.status_code != 200:
        print(f"No se pudo obtener el calendario de ESPN: HTTP {respuesta.status_code}")
        return []

    partidos = []
    for evento in respuesta.json().get("events", []):
        estado = evento.get("status", {}).get("type", {})
        # Igual que el filtro de apuestas.db: solo partidos sin jugar y no
        # suspendidos/cancelados.
        if estado.get("state") != "pre" or estado.get("name") in ("STATUS_POSTPONED", "STATUS_CANCELED"):
            continue
        equipos = {}
        for competidor in evento.get("competitions", [{}])[0].get("competitors", []):
            nombre = competidor["team"]["displayName"]
            equipos[competidor["homeAway"]] = MAPEO_NOMBRES_ESPN.get(nombre, nombre)
        if "home" in equipos and "away" in equipos:
            partidos.append((equipos["home"], equipos["away"], evento.get("date")))
    return partidos
