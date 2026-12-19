"""
Decide a qué hora mandar el reporte NBA de hoy, según el primer partido.

- Normalmente: HORA_REPORTE_OFICIAL ET (17:20 = 19:20 Chile en verano
  austral), después del injury report oficial de la NBA (5pm ET).
- Si hay partidos más temprano (fines de semana, feriados): se adelanta a
  MINUTOS_ANTES_PRIMER_PARTIDO antes del primero, para que el reporte
  llegue antes de que empiece, con las bajas confirmadas a esa hora.

Lo usa la tarea programada de la mañana para agendar el envío del día.
Solo lee apuestas.db (sin red). Imprime un JSON:
    {"fecha_et", "partidos", "primer_partido_et", "primer_partido_chile",
     "envio_et", "envio_chile", "envio_utc", "adelantado"}
"partidos" = 0 si hoy no hay NBA (no se manda reporte).

Uso: python herramientas/hora_envio_nba.py [YYYY-MM-DD]
"""

import json
import os
import sqlite3
import sys
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

ZONA_ET = ZoneInfo("America/New_York")
ZONA_CHILE = ZoneInfo("America/Santiago")
HORA_REPORTE_OFICIAL = time(17, 20)  # ET
MINUTOS_ANTES_PRIMER_PARTIDO = 90

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    fecha_et = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else datetime.now(ZONA_ET).date()

    conn = sqlite3.connect(os.path.join(RAIZ, "apuestas.db"))
    filas = conn.execute(
        """
        SELECT date FROM nba_games
        WHERE date(date) BETWEEN ? AND ? AND status != 'Cancelled' AND home_points IS NULL
        """,
        (fecha_et.isoformat(), (fecha_et + timedelta(days=1)).isoformat()),
    ).fetchall()
    conn.close()

    inicios = sorted(
        inicio
        for (texto,) in filas
        if (inicio := datetime.fromisoformat(texto).astimezone(ZONA_ET)).date() == fecha_et
    )

    resultado = {"fecha_et": fecha_et.isoformat(), "partidos": len(inicios)}
    if inicios:
        primero = inicios[0]
        oficial = datetime.combine(fecha_et, HORA_REPORTE_OFICIAL, tzinfo=ZONA_ET)
        temprano = primero - timedelta(minutes=MINUTOS_ANTES_PRIMER_PARTIDO)
        envio = min(oficial, temprano)
        resultado.update(
            {
                "primer_partido_et": primero.strftime("%H:%M"),
                "primer_partido_chile": primero.astimezone(ZONA_CHILE).strftime("%H:%M"),
                "envio_et": envio.isoformat(),
                "envio_chile": envio.astimezone(ZONA_CHILE).strftime("%H:%M"),
                "envio_utc": envio.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "adelantado": envio < oficial,
            }
        )
    print(json.dumps(resultado, ensure_ascii=False))


if __name__ == "__main__":
    main()
