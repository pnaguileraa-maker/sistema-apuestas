"""
Decide a qué hora LANZAR el workflow del reporte NBA de hoy, según el
primer partido: HORAS_ANTES_PRIMER_PARTIDO antes del primero. El workflow
después espera solo (esperar_injury_report_nba.py) a que el injury report
oficial de la NBA esté completo y recién ahí manda el reporte; si a 50 min
del primer partido sigue incompleto, lo manda igual con aviso.

Lo usa la tarea programada de la mañana para agendar el lanzamiento.
Solo lee apuestas.db (sin red). Imprime un JSON:
    {"fecha_et", "partidos", "primer_partido_et", "primer_partido_chile",
     "lanzar_et", "lanzar_chile", "lanzar_utc"}
"partidos" = 0 si hoy no hay NBA (no se manda reporte).

Uso: python herramientas/hora_envio_nba.py [YYYY-MM-DD]
"""

import json
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ZONA_ET = ZoneInfo("America/New_York")
ZONA_CHILE = ZoneInfo("America/Santiago")
HORAS_ANTES_PRIMER_PARTIDO = 4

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
        envio = primero - timedelta(hours=HORAS_ANTES_PRIMER_PARTIDO)
        resultado.update(
            {
                "primer_partido_et": primero.strftime("%H:%M"),
                "primer_partido_chile": primero.astimezone(ZONA_CHILE).strftime("%H:%M"),
                "lanzar_et": envio.isoformat(),
                "lanzar_chile": envio.astimezone(ZONA_CHILE).strftime("%H:%M"),
                "lanzar_utc": envio.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
    print(json.dumps(resultado, ensure_ascii=False))


if __name__ == "__main__":
    main()
