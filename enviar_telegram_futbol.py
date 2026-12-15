"""
Arma el resumen ejecutivo de fútbol (generar_pdf_futbol.py) de los
partidos de MAÑANA en todas las ligas y copas configuradas (las copas se
pronostican con el historial de cada equipo en su liga local) y lo manda por
Telegram como documento adjunto — igual que el de NBA
(enviar_telegram_basquet.py), solo el PDF, sin mensaje de texto.

Mensaje SEPARADO del reporte de NBA — mismo bot y chat, envío aparte.

Se calcula 100% desde apuestas.db (analizar_futbol.py, que reutiliza el
motor de backend/app.py), sin depender de la API de Claude.

Variables de entorno requeridas (.env):
    TELEGRAM_BOT_TOKEN   Token del bot (de @BotFather)
    TELEGRAM_CHAT_ID     Chat ID del grupo donde se envía el reporte

Ejecutar manualmente:
    python enviar_telegram_futbol.py
"""

import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend.app import COMPETICIONES, COPAS, NOMBRE_LIGA, partidos_calendario, temporada_por_defecto
from analizar_futbol import contexto_liga_equipo, pronostico_partido_futbol

load_dotenv()

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
TELEGRAM_API_BASE = f"https://api.telegram.org/bot{BOT_TOKEN}"

MAX_PARTIDOS = 60  # tope alto: la idea es cubrir todas las ligas configuradas
ZONA_CHILE = ZoneInfo("America/Santiago")

DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES_ES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def formatear_fecha(fecha_iso: str) -> str:
    fecha = date.fromisoformat(fecha_iso)
    return f"{DIAS_ES[fecha.weekday()]} {fecha.day} de {MESES_ES[fecha.month - 1]} de {fecha.year}"


def partidos_de_manana() -> tuple[list[dict], str]:
    """Partidos de la fecha del reporte, en hora de CHILE (quien lo lee).

    Por defecto es MAÑANA en Chile; con la variable de entorno
    FECHA_REPORTE=YYYY-MM-DD se puede pedir otro día (ej. el de hoy).
    Las fechas de la base están en UTC, así que se consulta un rango de
    dos días UTC y se filtra por la fecha local de Chile de cada partido
    (un partido a las 21:30 de Chile ya es el día siguiente en UTC)."""
    fecha_env = os.environ.get("FECHA_REPORTE", "").strip()
    if fecha_env:
        dia = date.fromisoformat(fecha_env)
    else:
        dia = datetime.now(ZONA_CHILE).date() + timedelta(days=1)
    manana = dia.isoformat()
    partidos = []

    ids_copas = {c["id"] for c in COPAS}

    for liga in COMPETICIONES + COPAS:
        league_id = liga["id"]
        es_copa = league_id in ids_copas
        season = temporada_por_defecto(league_id)
        filas = [
            fila
            for fila in partidos_calendario(season, league_id, manana, (dia + timedelta(days=1)).isoformat())
            if datetime.fromisoformat(fila[1]).astimezone(ZONA_CHILE).date() == dia
        ]

        for (
            _fixture_id, _fecha, _status, home_id, home_name, _home_logo,
            away_id, away_name, _away_logo, _home_goals, _away_goals,
        ) in filas:
            aviso = None
            if es_copa:
                # En copa cada equipo se mira con su historial en su liga
                # local; si alguno no tiene liga cargada, se omite.
                ctx_home = contexto_liga_equipo(home_id, True)
                ctx_away = contexto_liga_equipo(away_id, False)
                if ctx_home is None or ctx_away is None:
                    print(f"Sin liga local con historial: {home_name} vs {away_name} ({liga['nombre']}), se omite.")
                    continue
                pronostico = pronostico_partido_futbol(
                    home_id, away_id, season, league_id, ctx_home=ctx_home, ctx_away=ctx_away
                )
                if ctx_home[1] != ctx_away[1]:
                    aviso = (
                        f"Equipos de ligas distintas: {home_name} con datos de "
                        f"{NOMBRE_LIGA.get(ctx_home[1], ctx_home[1])}, {away_name} con datos de "
                        f"{NOMBRE_LIGA.get(ctx_away[1], ctx_away[1])}. Las cifras no son comparables "
                        "entre sí: tomar con cautela."
                    )
            else:
                pronostico = pronostico_partido_futbol(home_id, away_id, season, league_id)
            if pronostico is None:
                continue
            mejor_prob = max(pronostico["resultado"]["homePct"], pronostico["resultado"]["drawPct"], pronostico["resultado"]["awayPct"])
            partidos.append(
                {
                    "liga": liga["nombre"],
                    "home": home_name,
                    "away": away_name,
                    "pronostico": pronostico,
                    "mejorProbabilidad": mejor_prob,
                    "aviso": aviso,
                }
            )

    partidos.sort(key=lambda p: p["mejorProbabilidad"], reverse=True)
    return partidos[:MAX_PARTIDOS], manana


def enviar_documento_telegram(ruta_archivo: str, caption: str = "") -> None:
    with open(ruta_archivo, "rb") as archivo:
        respuesta = requests.post(
            f"{TELEGRAM_API_BASE}/sendDocument",
            data={"chat_id": CHAT_ID, "caption": caption},
            files={"document": archivo},
            timeout=30,
        )
    if respuesta.status_code != 200:
        raise SystemExit(f"Error al enviar el PDF a Telegram: {respuesta.status_code} - {respuesta.text}")
    else:
        print("PDF enviado correctamente a Telegram.")


def main() -> None:
    from generar_pdf_futbol import generar_pdf

    partidos, fecha_manana = partidos_de_manana()

    with tempfile.TemporaryDirectory() as carpeta_temporal:
        ruta_pdf = f"{carpeta_temporal}/pronosticos_futbol_{fecha_manana}.pdf"
        generar_pdf(ruta_pdf, partidos, fecha_manana)
        enviar_documento_telegram(ruta_pdf, caption=f"Resumen ejecutivo fútbol — {formatear_fecha(fecha_manana)}")


if __name__ == "__main__":
    main()
