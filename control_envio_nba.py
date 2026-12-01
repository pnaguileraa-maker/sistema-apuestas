"""
Decide si el workflow del reporte NBA debe enviar el reporte en esta corrida.

El workflow corre cada 15 minutos en una ventana de la tarde (GitHub atrasa
los cron, así que muchas corridas cortas aseguran que una caiga a tiempo),
pero se envía UN SOLO reporte por día: el de la primera corrida después de
que la NBA publica su injury report oficial (HORA_BAJAS_CONFIRMADAS, hora
del Este de EEUU), para que las bajas por equipo ya estén confirmadas.

- Corrida manual (workflow_dispatch): envía siempre.
- Corrida programada: envía solo si ya pasó HORA_BAJAS_CONFIRMADAS ET y
  todavía no se envió el reporte de la jornada de hoy (ARCHIVO_ULTIMO_ENVIO).

Escribe "enviar=true|false" y "jornada=YYYY-MM-DD" a stdout (formato de
$GITHUB_OUTPUT).
"""

import os
from datetime import datetime, time
from zoneinfo import ZoneInfo

ZONA_NBA = ZoneInfo("America/New_York")
HORA_BAJAS_CONFIRMADAS = time(17, 15)  # injury report oficial NBA: 5pm ET (+15 min de margen)
ARCHIVO_ULTIMO_ENVIO = "ultimo_envio_nba.txt"


def main() -> None:
    ahora_et = datetime.now(ZONA_NBA)
    jornada = ahora_et.date().isoformat()

    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        enviar = True
    else:
        try:
            with open(ARCHIVO_ULTIMO_ENVIO) as archivo:
                ultimo = archivo.read().strip()
        except FileNotFoundError:
            ultimo = ""
        enviar = ahora_et.time() >= HORA_BAJAS_CONFIRMADAS and ultimo != jornada

    print(f"enviar={'true' if enviar else 'false'}")
    print(f"jornada={jornada}")


if __name__ == "__main__":
    main()
