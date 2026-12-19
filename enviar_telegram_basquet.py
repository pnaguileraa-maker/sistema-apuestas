"""
Arma el resumen ejecutivo NBA (generar_pdf_basquet.py) de los partidos de
HOY y lo manda por Telegram como documento adjunto — ya no se manda
mensaje de texto, solo el PDF (más completo y sin límite de caracteres).

Mensaje SEPARADO del reporte de fútbol (enviar_telegram.py) — mismo bot y
chat, pero un envío aparte, para no mezclar ambos deportes.

Se calcula 100% desde apuestas.db (analizar_basquet.py /
analizar_jugadores_basquet.py) + el reporte de lesionados en vivo de ESPN
(lesionados_nba.py), sin depender de la API de Claude.

Variables de entorno requeridas (.env):
    TELEGRAM_BOT_TOKEN   Token del bot (de @BotFather)
    TELEGRAM_CHAT_ID     Chat ID del grupo donde se envía el reporte

Ejecutar manualmente:
    python enviar_telegram_basquet.py
"""

import os
import sqlite3
import tempfile
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

from ajuste_bajas_basquet import ajustar_pronostico_por_bajas
from analizar_basquet import mejor_pick_equipo, pronostico_partido
from calendario_espn_nba import partidos_espn_del_dia
from cargar_temporada_nba import temporada_actual_nba
from lesionados_nba import obtener_lesionados
from modelo_nba import HistorialLiga, calibrar, partidos_terminados
from revision_nba import guardar_picks, revisar_jornada

load_dotenv()

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
TELEGRAM_API_BASE = f"https://api.telegram.org/bot{BOT_TOKEN}"

ZONA_NBA = ZoneInfo("America/New_York")

DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES_ES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def formatear_fecha(fecha_iso: str) -> str:
    fecha = date.fromisoformat(fecha_iso)
    return f"{DIAS_ES[fecha.weekday()]} {fecha.day} de {MESES_ES[fecha.month - 1]} de {fecha.year}"


def _orden_partidos(partidos: list[dict]) -> None:
    """Primero los picks con mayor probabilidad; los PAREJOS quedan al
    final, también ordenados de más a menos probable (prioridad)."""
    partidos.sort(key=lambda p: mejor_pick_equipo(p["pronostico"])["prob"], reverse=True)


def partidos_de_hoy() -> tuple[list[dict], str, str, dict]:
    """Partidos de la jornada NBA de HOY: todos los que empiezan hoy según
    la hora del Este de EEUU (la fecha oficial de cada partido para la NBA).
    Así entran tanto los de la tarde (ej. 17:00 ET = 19:00 Chile) como los
    de la madrugada en Chile (22:30 ET = 00:30 Chile del día siguiente),
    sin colar los de mañana.

    Devuelve también la calibración del modelo (recalculada con todos los
    resultados hasta ayer)."""
    season = temporada_actual_nba()
    hoy_et = datetime.now(ZONA_NBA).date()
    hoy = hoy_et.isoformat()

    conn = sqlite3.connect("apuestas.db")
    filas = conn.execute(
        """
        SELECT g.id, g.date, g.home_team_id, h.name, g.away_team_id, a.name
        FROM nba_games g
        JOIN nba_teams h ON h.id = g.home_team_id
        JOIN nba_teams a ON a.id = g.away_team_id
        WHERE g.season = ? AND date(g.date) BETWEEN ? AND ?
          AND g.home_points IS NULL AND g.status != 'Cancelled'
        """,
        (season, hoy, (hoy_et + timedelta(days=1)).isoformat()),
    ).fetchall()
    ids_por_nombre = dict(conn.execute("SELECT name, id FROM nba_teams").fetchall())
    conn.close()
    filas = [
        (game_id, fecha, home_id, home_name, away_id, away_name)
        for game_id, fecha, home_id, home_name, away_id, away_name in filas
        if datetime.fromisoformat(fecha).astimezone(ZONA_NBA).date() == hoy_et
    ]

    # Respaldo ESPN: suma los partidos de hoy que API-Basketball no trae
    # (ej. eliminación directa de la NBA Cup). Se cruza por equipo para no
    # duplicar los que ya están en la base.
    equipos_ya_incluidos = {f[2] for f in filas} | {f[4] for f in filas}
    for home_name, away_name, inicio in partidos_espn_del_dia(hoy):
        home_id, away_id = ids_por_nombre.get(home_name), ids_por_nombre.get(away_name)
        if home_id is None or away_id is None:
            print(f"Equipo ESPN sin equivalente en nba_teams: {away_name} @ {home_name}")
            continue
        if home_id in equipos_ya_incluidos or away_id in equipos_ya_incluidos:
            continue
        print(f"Agregado desde ESPN (no estaba en la base): {away_name} @ {home_name}")
        filas.append((None, inicio, home_id, home_name, away_id, away_name))
        equipos_ya_incluidos |= {home_id, away_id}

    calibracion = calibrar(season)
    historial = HistorialLiga.desde_partidos(partidos_terminados(season))

    partidos = []
    for game_id, inicio, home_id, home_name, away_id, away_name in filas:
        pronostico = pronostico_partido(home_id, away_id, season, historial, calibracion["sigma"])
        if pronostico is None:
            print(f"Sin pronóstico (faltan datos): {away_name} @ {home_name}")
            continue
        partidos.append(
            {
                "gameId": game_id,
                "inicio": inicio,
                "home": home_name,
                "away": away_name,
                "homeId": home_id,
                "awayId": away_id,
                "pronostico": pronostico,
            }
        )

    _orden_partidos(partidos)
    return partidos, hoy, season, calibracion


def enviar_documento_telegram(ruta_archivo: str, caption: str = "") -> None:
    with open(ruta_archivo, "rb") as archivo:
        respuesta = requests.post(
            f"{TELEGRAM_API_BASE}/sendDocument",
            data={"chat_id": CHAT_ID, "caption": caption},
            files={"document": archivo},
            timeout=30,
        )
    if respuesta.status_code != 200:
        # Falla el workflow para que no se marque la jornada como enviada y
        # la siguiente corrida programada lo reintente.
        raise SystemExit(f"Error al enviar el PDF a Telegram: {respuesta.status_code} - {respuesta.text}")
    else:
        print("PDF enviado correctamente a Telegram.")


def main() -> None:
    from generar_pdf_basquet import generar_pdf

    partidos, fecha_hoy, season, calibracion = partidos_de_hoy()
    lesionados = obtener_lesionados()

    # El pick de equipo se ajusta por las figuras Out de cada lado (ver
    # ajuste_bajas_basquet.py) y se reordena con los valores ajustados.
    for partido in partidos:
        ajustar_pronostico_por_bajas(partido, lesionados, season)
    _orden_partidos(partidos)

    # Revisión de ayer: picks vs resultados reales, con el porqué.
    ayer = (date.fromisoformat(fecha_hoy) - timedelta(days=1)).isoformat()
    revision = revisar_jornada(ayer, season, ZONA_NBA)

    with tempfile.TemporaryDirectory() as carpeta_temporal:
        ruta_pdf = f"{carpeta_temporal}/pronosticos_nba_{fecha_hoy}.pdf"
        generar_pdf(ruta_pdf, partidos, fecha_hoy, lesionados, season, calibracion, revision)
        enviar_documento_telegram(ruta_pdf, caption=f"Resumen ejecutivo NBA — {formatear_fecha(fecha_hoy)}")

    # Se guardan los picks enviados para revisarlos mañana.
    guardar_picks(fecha_hoy, partidos)


if __name__ == "__main__":
    main()
