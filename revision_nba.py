"""
Revisión de la jornada anterior: compara los picks del reporte de ayer con
los resultados reales y explica, con datos de la base, por qué se acertó o
se falló cada partido (figuras que no jugaron, un jugador que explotó,
racha de triples muy por encima o por debajo de lo normal, forma reciente).

Los picks de cada reporte se guardan en la tabla nba_picks (apuestas.db se
sube al repo en cada corrida). Si una jornada no tiene picks guardados (por
ejemplo, antes de que existiera esta tabla) se reconstruyen con el modelo
usando solo los partidos previos a esa fecha, sin el ajuste por bajas
(el reporte de lesionados de ESPN de ese momento ya no está disponible).
"""

import sqlite3
from datetime import datetime

from modelo_nba import (
    LINEA_PUNTOS_TOTALES,
    HistorialLiga,
    inicio_temporada_regular,
    lean_total,
    nivel_confianza,
    partidos_terminados,
    probabilidad_local,
)

PUNTOS_FIGURA = 15.0  # promedio para considerar a un jugador figura del equipo
TOP_ANOTADORES = 3
MIN_PARTIDOS_FIGURA = 5
EXPLOSION_SOBRE_PROMEDIO = 10  # anotó 10+ por sobre su promedio
EXPLOSION_MINIMA = 25  # y al menos 25 puntos
DIFERENCIA_TRIPLES = 5  # triples del equipo 5+ por sobre/bajo su promedio
SORPRESA_MARGEN = 15  # resultado 15+ puntos lejos del margen esperado


def crear_tabla_picks(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS nba_picks (
            fecha TEXT,
            game_id INTEGER,
            home_team_id INTEGER,
            away_team_id INTEGER,
            pick_team_id INTEGER,
            prob REAL,
            margen REAL,
            total_esperado REAL,
            lean_total TEXT,
            nivel TEXT,
            ajustado_bajas INTEGER,
            PRIMARY KEY (fecha, home_team_id, away_team_id)
        )
        """
    )


def guardar_picks(fecha_et: str, partidos: list[dict]) -> None:
    """Guarda (o reemplaza) los picks del reporte de la jornada."""
    from analizar_basquet import mejor_pick_equipo

    conn = sqlite3.connect("apuestas.db")
    crear_tabla_picks(conn)
    for partido in partidos:
        pronostico = partido["pronostico"]
        pick = mejor_pick_equipo(pronostico)
        conn.execute(
            "INSERT OR REPLACE INTO nba_picks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                fecha_et,
                partido.get("gameId"),
                partido["homeId"],
                partido["awayId"],
                partido["homeId"] if pick["lado"] == "home" else partido["awayId"],
                pick["prob"],
                pick["margen"],
                pronostico["puntosTotales"]["esperado"],
                pronostico["puntosTotales"]["lean"],
                pick["nivel"],
                1 if "margenLocalBase" in pronostico else 0,
            ),
        )
    conn.commit()
    conn.close()


def _partidos_de_la_fecha(season: str, fecha_et: str, zona) -> list[tuple]:
    """Partidos terminados de la jornada `fecha_et` (fecha oficial NBA)."""
    conn = sqlite3.connect("apuestas.db")
    filas = conn.execute(
        """
        SELECT g.id, g.date, g.home_team_id, h.name, g.away_team_id, a.name, g.home_points, g.away_points
        FROM nba_games g
        JOIN nba_teams h ON h.id = g.home_team_id
        JOIN nba_teams a ON a.id = g.away_team_id
        WHERE g.season = ? AND g.home_points IS NOT NULL AND date(g.date) BETWEEN date(?, '-1 day') AND date(?, '+1 day')
        """,
        (season, fecha_et, fecha_et),
    ).fetchall()
    conn.close()
    return [f for f in filas if datetime.fromisoformat(f[1]).astimezone(zona).date().isoformat() == fecha_et]


def _picks_guardados(fecha_et: str) -> dict:
    conn = sqlite3.connect("apuestas.db")
    crear_tabla_picks(conn)
    filas = conn.execute(
        "SELECT home_team_id, away_team_id, pick_team_id, prob, margen, total_esperado, lean_total, nivel, ajustado_bajas FROM nba_picks WHERE fecha = ?",
        (fecha_et,),
    ).fetchall()
    conn.close()
    return {
        (f[0], f[1]): {"pickId": f[2], "prob": f[3], "margen": f[4], "totalEsperado": f[5], "lean": f[6], "nivel": f[7], "ajustadoBajas": f[8]}
        for f in filas
    }


def _promedios_previos(team_id: int, season: str, antes_de: str) -> tuple[list[dict], float | None]:
    """(anotadores con promedio, triples promedio del equipo) en la
    temporada regular hasta antes del partido."""
    conn = sqlite3.connect("apuestas.db")
    anotadores = conn.execute(
        """
        SELECT s.player_id, p.name, AVG(s.points), COUNT(*)
        FROM nba_player_game_stats s
        JOIN nba_games g ON g.id = s.game_id
        JOIN nba_players p ON p.id = s.player_id
        WHERE g.season = ? AND s.team_id = ? AND g.date >= ? AND g.date < ?
        GROUP BY s.player_id
        HAVING COUNT(*) >= ?
        ORDER BY AVG(s.points) DESC
        """,
        (season, team_id, inicio_temporada_regular(season), antes_de, MIN_PARTIDOS_FIGURA),
    ).fetchall()
    triples = conn.execute(
        """
        SELECT AVG(t) FROM (
            SELECT SUM(s.three_made) AS t
            FROM nba_player_game_stats s JOIN nba_games g ON g.id = s.game_id
            WHERE g.season = ? AND s.team_id = ? AND g.date >= ? AND g.date < ?
            GROUP BY s.game_id
        )
        """,
        (season, team_id, inicio_temporada_regular(season), antes_de),
    ).fetchone()[0]
    conn.close()
    return [{"id": a[0], "nombre": a[1], "promedio": a[2]} for a in anotadores], triples


def _jugadores_ultimos_partidos(team_id: int, season: str, antes_de: str, n: int = 5) -> set[int]:
    conn = sqlite3.connect("apuestas.db")
    filas = conn.execute(
        """
        SELECT DISTINCT s.player_id FROM nba_player_game_stats s
        WHERE s.team_id = ? AND s.game_id IN (
            SELECT id FROM nba_games
            WHERE season = ? AND (home_team_id = ? OR away_team_id = ?) AND home_points IS NOT NULL
              AND date >= ? AND date < ?
            ORDER BY date DESC LIMIT ?
        )
        """,
        (team_id, season, team_id, team_id, inicio_temporada_regular(season), antes_de, n),
    ).fetchall()
    conn.close()
    return {f[0] for f in filas}


def _nombre_corto(nombre_db: str) -> str:
    """nba_players.name viene como "Apellido Nombre": se muestra el apellido."""
    if not nombre_db:
        return nombre_db
    primera = nombre_db.split()[0]
    return nombre_db if primera.endswith(".") else primera


def _explicacion(game_id: int, fecha: str, season: str, equipos: list[tuple[int, str]]) -> list[str]:
    """Motivos del resultado, con datos del box score del partido."""
    conn = sqlite3.connect("apuestas.db")
    box = conn.execute(
        "SELECT player_id, team_id, points, three_made FROM nba_player_game_stats WHERE game_id = ?",
        (game_id,),
    ).fetchall()
    conn.close()
    motivos = []
    if not box:
        return motivos

    for team_id, team_name in equipos:
        corto = team_name.split()[-1]
        anotadores, triples_prom = _promedios_previos(team_id, season, fecha)
        jugaron = {b[0]: b for b in box if b[1] == team_id}

        # Solo cuenta como baja "del día" si el jugador venía jugando (al
        # menos uno de los últimos 5 partidos del equipo): un lesionado de
        # hace semanas ya está reflejado en los números recientes.
        recientes = _jugadores_ultimos_partidos(team_id, season, fecha)
        top = anotadores[:TOP_ANOTADORES] + [a for a in anotadores[TOP_ANOTADORES:] if a["promedio"] >= PUNTOS_FIGURA]
        ausentes = [a for a in top if a["promedio"] >= 10 and a["id"] not in jugaron and a["id"] in recientes]
        if ausentes:
            nombres = ", ".join(f"{_nombre_corto(a['nombre'])} ({a['promedio']:.1f} pts)" for a in ausentes)
            motivos.append(f"{corto} sin {nombres}")

        por_id = {a["id"]: a for a in anotadores}
        for player_id, (_, _, puntos, _) in jugaron.items():
            datos = por_id.get(player_id)
            if datos and puntos is not None and puntos >= EXPLOSION_MINIMA and puntos - datos["promedio"] >= EXPLOSION_SOBRE_PROMEDIO:
                motivos.append(f"{_nombre_corto(datos['nombre'])} ({corto}) anotó {puntos} pts (prom. {datos['promedio']:.1f})")

        triples = sum(b[3] or 0 for b in jugaron.values())
        if triples_prom is not None and jugaron:
            if triples - triples_prom >= DIFERENCIA_TRIPLES:
                motivos.append(f"{corto}: {triples} triples (prom. {triples_prom:.1f})")
            elif triples_prom - triples >= DIFERENCIA_TRIPLES:
                motivos.append(f"{corto}: solo {triples} triples (prom. {triples_prom:.1f})")
    return motivos


def revisar_jornada(fecha_et: str, season: str, zona) -> dict | None:
    """Revisión de la jornada `fecha_et`. None si no hubo partidos
    terminados ese día."""
    partidos = _partidos_de_la_fecha(season, fecha_et, zona)
    if not partidos:
        return None
    guardados = _picks_guardados(fecha_et)
    # ajustado_bajas = -1: pick cargado a posteriori desde el reporte que
    # se envió (sin el detalle del ajuste por bajas de ese momento).
    reconstruido = not guardados or all(p["ajustadoBajas"] == -1 for p in guardados.values())

    # Historial y calibración con lo que se sabía ANTES de esa jornada.
    from modelo_nba import calibrar

    primer_inicio = min(p[1] for p in partidos)
    previos = partidos_terminados(season, hasta=primer_inicio)
    historial = HistorialLiga.desde_partidos(previos)
    sigma = calibrar(season, hasta=primer_inicio)["sigma"]

    filas = []
    for game_id, fecha, home_id, home, away_id, away, home_pts, away_pts in sorted(partidos, key=lambda p: p[1]):
        pick = guardados.get((home_id, away_id))
        if pick is None:
            calculo = historial.margen_y_total(home_id, away_id)
            if calculo is None:
                continue
            p_local = probabilidad_local(calculo["margenLocal"], sigma)
            local = p_local >= 0.5
            pick = {
                "pickId": home_id if local else away_id,
                "prob": round(100 * (p_local if local else 1 - p_local), 1),
                "margen": calculo["margenLocal"] if local else -calculo["margenLocal"],
                "totalEsperado": calculo["totalEsperado"],
                "lean": lean_total(calculo["totalEsperado"]),
                "nivel": nivel_confianza(p_local if local else 1 - p_local),
                "ajustadoBajas": 0,
            }

        pick_local = pick["pickId"] == home_id
        pick_nombre, rival_nombre = (home, away) if pick_local else (away, home)
        margen_real = (home_pts - away_pts) if pick_local else (away_pts - home_pts)
        acierto = margen_real > 0
        total_real = home_pts + away_pts
        acierto_total = None
        if pick["lean"]:
            acierto_total = (pick["lean"] == "Over") == (total_real > LINEA_PUNTOS_TOTALES)

        motivos = _explicacion(game_id, fecha, season, [(home_id, home), (away_id, away)])
        ganador_id, ganador = (home_id, home) if home_pts > away_pts else (away_id, away)
        g, p = historial.forma(ganador_id)
        if not acierto:
            motivos.append(f"{ganador.split()[-1]}: {g}-{p} en sus últimos 10")
        if abs(margen_real - pick["margen"]) >= SORPRESA_MARGEN:
            motivos.append(f"margen real {margen_real:+d} vs {pick['margen']:+.1f} esperado")

        filas.append(
            {
                "partido": f"{home} (local) vs {away} (visita)",
                "marcador": f"{home_pts}-{away_pts}",
                "pick": pick_nombre,
                "rival": rival_nombre,
                "prob": pick["prob"],
                "nivel": pick["nivel"],
                "margenEsperado": pick["margen"],
                "margenReal": margen_real,
                "acierto": acierto,
                "lean": pick["lean"],
                "totalEsperado": pick["totalEsperado"],
                "totalReal": total_real,
                "aciertoTotal": acierto_total,
                "motivos": motivos,
            }
        )

    por_nivel = {}
    for fila in filas:
        a, n = por_nivel.get(fila["nivel"], (0, 0))
        por_nivel[fila["nivel"]] = (a + fila["acierto"], n + 1)
    totales = [f for f in filas if f["aciertoTotal"] is not None]

    return {
        "fecha": fecha_et,
        "reconstruido": reconstruido,
        "filas": filas,
        "aciertos": sum(f["acierto"] for f in filas),
        "partidos": len(filas),
        "porNivel": por_nivel,
        "totales": (sum(f["aciertoTotal"] for f in totales), len(totales)),
    }
