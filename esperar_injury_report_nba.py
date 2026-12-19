"""
Espera el injury report OFICIAL de la NBA de hoy antes de armar el reporte.

La NBA publica su injury report cada 15 minutos en official.nba.com (un
PDF por versión). Para cada partido lista a los dos equipos; el equipo que
todavía no envió su parte aparece como "NOT YET SUBMITTED". El reporte de
hoy se considera completo cuando NINGÚN equipo que juega hoy figura así:
recién ahí las bajas del día están informadas por todos los equipos.

Comportamiento (se corre en el workflow antes de actualizar datos y enviar):
- Revisa la última versión cada INTERVALO_MINUTOS.
- Apenas está completo, termina y deja en $GITHUB_ENV la versión usada
  (INJURY_REPORT_VERSION, ej. "2:45 PM ET").
- Si a MINUTOS_LIMITE_ANTES (50 min) del primer partido aún falta algún equipo (o el
  sitio no responde), termina igual para que el reporte no llegue tarde, y
  deja en INJURY_REPORT_PENDIENTES los equipos que faltaban.

Uso: python esperar_injury_report_nba.py [--una-vez]
"""

import io
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pdfplumber
import requests

ZONA_ET = ZoneInfo("America/New_York")
PAGINA_REPORTES = "https://official.nba.com/nba-injury-report-{inicio}-{fin}-season/"
PATRON_PDF = re.compile(
    r"https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_(\d{4}-\d{2}-\d{2})_(\d{2})_(\d{2})(AM|PM)\.pdf"
)
INTERVALO_MINUTOS = 5
# 50 min de límite + ~4 min de armado = reporte en Telegram ~45 min antes
# del primer partido, con tiempo para apostar.
MINUTOS_LIMITE_ANTES = 50
HEADERS = {"User-Agent": "Mozilla/5.0"}


def _primer_partido_hoy(hoy_et) -> datetime | None:
    conn = sqlite3.connect("apuestas.db")
    filas = conn.execute(
        "SELECT date FROM nba_games WHERE date(date) BETWEEN ? AND ? AND status != 'Cancelled' AND home_points IS NULL",
        (hoy_et.isoformat(), (hoy_et + timedelta(days=1)).isoformat()),
    ).fetchall()
    conn.close()
    inicios = [d for (t,) in filas if (d := datetime.fromisoformat(t).astimezone(ZONA_ET)).date() == hoy_et]
    return min(inicios) if inicios else None


def ultima_version(hoy_et) -> tuple[str, datetime] | None:
    """(url, hora de publicación ET) de la última versión del reporte de hoy."""
    inicio = hoy_et.year if hoy_et.month >= 7 else hoy_et.year - 1
    respuesta = requests.get(PAGINA_REPORTES.format(inicio=inicio, fin=str(inicio + 1)[-2:]), headers=HEADERS, timeout=20)
    respuesta.raise_for_status()
    versiones = []
    for fecha, hora, minuto, ampm in set(PATRON_PDF.findall(respuesta.text)):
        if fecha != hoy_et.isoformat():
            continue
        publicado = datetime.strptime(f"{fecha} {hora}:{minuto} {ampm}", "%Y-%m-%d %I:%M %p").replace(tzinfo=ZONA_ET)
        url = f"https://ak-static.cms.nba.com/referee/injury/Injury-Report_{fecha}_{hora}_{minuto}{ampm}.pdf"
        versiones.append((publicado, url))
    if not versiones:
        return None
    publicado, url = max(versiones)
    return url, publicado


def equipos_pendientes(url: str, hoy_et) -> list[str] | None:
    """Equipos que juegan hoy y aún no envían su parte. None si el PDF no
    trae la sección de hoy."""
    contenido = requests.get(url, headers=HEADERS, timeout=30).content
    with pdfplumber.open(io.BytesIO(contenido)) as pdf:
        texto = "\n".join(pagina.extract_text() or "" for pagina in pdf.pages)

    fecha_hoy = hoy_et.strftime("%m/%d/%Y")
    en_hoy, vio_hoy, pendientes = False, False, []
    for linea in texto.splitlines():
        compacta = linea.replace(" ", "")
        fecha = re.match(r"(\d{2}/\d{2}/\d{4})", compacta)
        if fecha:
            en_hoy = fecha.group(1) == fecha_hoy
            vio_hoy = vio_hoy or en_hoy
        if en_hoy and "NOTYETSUBMITTED" in compacta:
            equipo = re.match(
                r"^(?:\d{2}/\d{2}/\d{4})?(?:\d{2}:\d{2}\(ET\))?(?:[A-Z]{2,3}@[A-Z]{2,3})?(.*?)NOTYETSUBMITTED", compacta
            )
            pendientes.append(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", equipo.group(1)) if equipo else compacta)
    return pendientes if vio_hoy else None


def _exportar(clave: str, valor: str) -> None:
    print(f"{clave}={valor}")
    if os.environ.get("GITHUB_ENV"):
        with open(os.environ["GITHUB_ENV"], "a") as archivo:
            archivo.write(f"{clave}={valor}\n")


def main() -> None:
    una_vez = "--una-vez" in sys.argv
    hoy_et = datetime.now(ZONA_ET).date()
    primero = _primer_partido_hoy(hoy_et)
    if primero is None:
        print("Hoy no hay partidos NBA en la base: no se espera el injury report.")
        return
    limite = primero - timedelta(minutes=MINUTOS_LIMITE_ANTES)
    print(f"Primer partido {primero:%H:%M} ET; se espera el injury report completo hasta las {limite:%H:%M} ET.")

    pendientes = ["(sin datos del sitio oficial)"]
    while True:
        try:
            version = ultima_version(hoy_et)
            if version is not None:
                url, publicado = version
                resultado = equipos_pendientes(url, hoy_et)
                if resultado is not None:
                    pendientes = resultado
                    etiqueta = publicado.strftime("%I:%M %p ET").lstrip("0")
                    print(f"Versión {etiqueta}: {len(pendientes)} equipo(s) de hoy sin enviar: {', '.join(pendientes) or '-'}")
                    if not pendientes:
                        _exportar("INJURY_REPORT_VERSION", etiqueta)
                        return
        except Exception as error:  # el sitio puede fallar un rato: se reintenta
            print(f"No se pudo revisar el injury report oficial: {error}")

        if una_vez or datetime.now(ZONA_ET) >= limite:
            break
        time.sleep(INTERVALO_MINUTOS * 60)

    print("Se llegó a la hora límite sin el injury report completo: se envía igual con aviso.")
    _exportar("INJURY_REPORT_PENDIENTES", "; ".join(pendientes))


if __name__ == "__main__":
    main()
