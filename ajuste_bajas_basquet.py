"""
Ajusta el pick de equipo (moneyline y hándicap) de un partido NBA según las
bajas confirmadas (estado "Out" en ESPN) de jugadores importantes.

Idea: el pronóstico base sale del historial del equipo en su rol
(local/visita). Si hoy falta una figura, se mide cómo le fue al equipo esta
temporada en los partidos SIN esa(s) figura(s) versus CON ella(s), y esa
diferencia se aplica sobre el número base:

    moneyline ajustado = moneyline rol + peso * (win% sin figuras - win% con figuras)
    margen ajustado    = margen rol   + peso * (margen sin figuras - margen con figuras)

donde peso = n / (n + K_PRUDENCIA) y n = partidos sin las figuras.

Si el equipo casi no ha jugado sin esas figuras (menos de
MIN_PARTIDOS_SIN_FIGURA partidos), no hay cómo medir el efecto: el número no
se toca y el partido queda marcado con una alerta para revisar a mano.

Los Day-To-Day no ajustan nada (podrían jugar); ya aparecen marcados en la
tabla de bajas del PDF.
"""

import sqlite3

from analizar_jugadores_basquet import _resolver_jugador_id
from modelo_nba import inicio_temporada_regular, probabilidad_local

MIN_PARTIDOS_JUGADOR_FIGURA = 5  # partidos jugados para evaluar si es figura
PROMEDIO_PUNTOS_FIGURA = 15.0  # sobre esto es figura sí o sí
TOP_ANOTADORES_FIGURA = 3  # o uno de los 3 máximos anotadores del equipo...
PROMEDIO_MINIMO_TOP = 10.0  # ...siempre que promedie al menos esto
MIN_PARTIDOS_SIN_FIGURA = 3  # muestra mínima sin la(s) figura(s) para medir el efecto
# Con pocos partidos sin la figura el efecto medido es muy ruidoso (ej. 0 de
# 3 = -50%), así que se aplica solo una parte: n / (n + K). Con 3 partidos
# se aplica ~38% del efecto, con 10 partidos ~67%, con 20 ~80%.
K_PRUDENCIA = 5


def _anotadores_del_equipo(team_id: int, season: int) -> list[dict]:
    """Jugadores del equipo con su promedio de puntos esta temporada,
    ordenados de mayor a menor."""
    conn = sqlite3.connect("apuestas.db")
    filas = conn.execute(
        """
        SELECT s.player_id, p.name, AVG(s.points), COUNT(*)
        FROM nba_player_game_stats s
        JOIN nba_games g ON g.id = s.game_id
        JOIN nba_players p ON p.id = s.player_id
        WHERE g.season = ? AND s.team_id = ? AND g.date >= ?
        GROUP BY s.player_id
        HAVING COUNT(*) >= ?
        ORDER BY AVG(s.points) DESC
        """,
        (season, team_id, inicio_temporada_regular(season), MIN_PARTIDOS_JUGADOR_FIGURA),
    ).fetchall()
    conn.close()
    return [{"id": f[0], "nombre": f[1], "puntos": round(f[2], 1), "jugados": f[3]} for f in filas]


def figuras_out(team_id: int, team_name: str, lesionados: dict, season: int) -> list[dict]:
    """Bajas Out del equipo que son figuras (ver constantes)."""
    anotadores = _anotadores_del_equipo(team_id, season)
    top_ids = {a["id"] for a in anotadores[:TOP_ANOTADORES_FIGURA] if a["puntos"] >= PROMEDIO_MINIMO_TOP}
    por_id = {a["id"]: a for a in anotadores}

    figuras = []
    for baja in lesionados.get(team_name, []):
        if baja["estado"] != "Out":
            continue
        jugador_id = _resolver_jugador_id(team_id, baja["jugador"])
        datos = por_id.get(jugador_id)
        if datos is None:
            continue
        if datos["puntos"] >= PROMEDIO_PUNTOS_FIGURA or jugador_id in top_ids:
            figuras.append(datos)
    return figuras


def _rendimiento_con_y_sin(team_id: int, jugador_ids: set[int], season: int) -> tuple[dict | None, dict | None]:
    """(con, sin): win% y margen promedio del equipo en partidos terminados
    donde jugó al menos una de las figuras (con) y donde no jugó ninguna (sin)."""
    conn = sqlite3.connect("apuestas.db")
    partidos = conn.execute(
        """
        SELECT id, home_team_id, home_points, away_points
        FROM nba_games
        WHERE season = ? AND (home_team_id = ? OR away_team_id = ?) AND home_points IS NOT NULL
          AND date >= ?
        """,
        (season, team_id, team_id, inicio_temporada_regular(season)),
    ).fetchall()
    marcadores = ",".join("?" * len(jugador_ids))
    jugaron = {
        f[0]
        for f in conn.execute(
            f"SELECT DISTINCT game_id FROM nba_player_game_stats WHERE player_id IN ({marcadores})",
            tuple(jugador_ids),
        ).fetchall()
    }
    conn.close()

    con, sin = [], []
    for game_id, home_id, home_pts, away_pts in partidos:
        margen = (home_pts - away_pts) if home_id == team_id else (away_pts - home_pts)
        (con if game_id in jugaron else sin).append(margen)

    def resumen(margenes: list[int]) -> dict | None:
        if not margenes:
            return None
        return {
            "jugados": len(margenes),
            "winPct": 100.0 * sum(1 for m in margenes if m > 0) / len(margenes),
            "margen": sum(margenes) / len(margenes),
        }

    return resumen(con), resumen(sin)


def ajustar_pronostico_por_bajas(partido: dict, lesionados: dict, season: int) -> None:
    """Modifica partido["pronostico"] en el lugar: ajusta moneyline/margen
    de cada lado según sus figuras Out y deja el detalle en
    pronostico["bajas"][lado] para mostrarlo en el PDF. Guarda los valores
    originales en "moneylineBase"/"margenBase"."""
    pronostico = partido["pronostico"]
    pronostico["bajas"] = {}

    for lado, team_id, team_name in (("home", partido["homeId"], partido["home"]), ("away", partido["awayId"], partido["away"])):
        figuras = figuras_out(team_id, team_name, lesionados, season)
        if not figuras:
            continue

        lado_pron = pronostico[lado]
        lado_pron["moneylineBase"] = lado_pron["moneyline"]
        lado_pron["margenBase"] = lado_pron["margen"]

        con, sin = _rendimiento_con_y_sin(team_id, {f["id"] for f in figuras}, season)
        detalle = {"figuras": figuras, "con": con, "sin": sin, "ajustado": False}

        if con is not None and sin is not None and sin["jugados"] >= MIN_PARTIDOS_SIN_FIGURA:
            peso = sin["jugados"] / (sin["jugados"] + K_PRUDENCIA)
            delta_ml = peso * (sin["winPct"] - con["winPct"])
            delta_margen = peso * (sin["margen"] - con["margen"])
            lado_pron["moneyline"] = round(min(100.0, max(0.0, lado_pron["moneyline"] + delta_ml)), 1)
            lado_pron["margen"] = round(lado_pron["margen"] + delta_margen, 1)
            detalle.update({"ajustado": True, "deltaMoneyline": round(delta_ml, 1), "deltaMargen": round(delta_margen, 1)})

            # El pick lo decide el margen esperado del cruce (modelo_nba):
            # el efecto de la baja se le suma al local o se le resta si es
            # de la visita, y se recalcula la probabilidad.
            if "margenLocal" in pronostico:
                pronostico.setdefault("margenLocalBase", pronostico["margenLocal"])
                pronostico.setdefault("probLocalBase", pronostico["probLocal"])
                signo = 1 if lado == "home" else -1
                pronostico["margenLocal"] = round(pronostico["margenLocal"] + signo * delta_margen, 1)
                pronostico["probLocal"] = round(probabilidad_local(pronostico["margenLocal"], pronostico["sigma"]), 3)

        pronostico["bajas"][lado] = detalle
