"""
Resumen ejecutivo NBA en PDF. Arranca con una tabla resumen de la jornada
(horario Chile/ET, pick, probabilidad, margen y total esperado, nivel de
confianza) ordenada por prioridad: primero los picks más probables y al
final los partidos PAREJOS. Luego la revisión de ayer (pick vs resultado
real y por qué se acertó o se falló) y después el detalle POR PARTIDO, en
el mismo orden: un pick de equipo, los mejores picks de
jugador por indicador (puntos, triples, asistencias, rebotes, doble/
triple-doble) filtrados por probabilidad real y producción real — no el
plantel completo — y, para cada baja confirmada, qué aportaba ese
jugador y quién lo absorbe en cada categoría donde era pieza clave.

Es el ÚNICO formato que se manda por Telegram (ver
enviar_telegram_basquet.py) — ya no se manda un mensaje de texto aparte.
"""

import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fpdf import FPDF

from analizar_basquet import MIN_PARTIDOS_PERFIL, mejor_pick_equipo
from analizar_jugadores_basquet import analizar_impacto_baja, mejores_picks_partido

ETIQUETAS_STAT = {
    "points": "Puntos",
    "three_made": "Triples",
    "assists": "Asistencias",
    "rebounds_tot": "Rebotes",
    "doble_doble": "Doble-doble",
    "triple_doble": "Triple-doble",
}

# Un color de fondo por indicador, para diferenciarlos de un vistazo en la
# tabla de picks (todas igual de claras para no tapar el texto negro).
COLOR_POR_INDICADOR = {
    "Puntos": (217, 235, 255),
    "Triples": (221, 245, 221),
    "Asistencias": (255, 245, 204),
    "Rebotes": (255, 228, 214),
    "Doble-doble": (233, 222, 247),
    "Triple-doble": (247, 222, 237),
}

ZONA_CHILE = ZoneInfo("America/Santiago")
ZONA_ET = ZoneInfo("America/New_York")

COLOR_NIVEL = {
    "ALTA": (198, 239, 206),  # verde: los que más conviene apuntar
    "MEDIA": (255, 235, 156),  # amarillo
    "PAREJO": (225, 225, 225),  # gris: prioridad baja, referencia
}
ETIQUETA_NIVEL = {"ALTA": "ALTA (mejor)", "MEDIA": "MEDIA", "PAREJO": "PAREJO"}

DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES_ES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def formatear_fecha(fecha_iso: str) -> str:
    fecha = date.fromisoformat(fecha_iso)
    return f"{DIAS_ES[fecha.weekday()]} {fecha.day} de {MESES_ES[fecha.month - 1]} de {fecha.year}"


class ReportePDF(FPDF):
    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("helvetica", "I", 8)
        self.cell(0, 8, f"Página {self.page_no()}", align="C")


def _titulo(pdf: FPDF, texto: str, tamano: int = 14) -> None:
    pdf.set_font("helvetica", "B", tamano)
    pdf.set_fill_color(230, 230, 230)
    pdf.cell(0, 8, texto, new_x="LMARGIN", new_y="NEXT", fill=True)
    pdf.ln(1)


def _tabla(pdf: FPDF, encabezados: list[str], anchos: list[float], filas: list[list[str]]) -> None:
    pdf.set_font("helvetica", "B", 9)
    pdf.set_fill_color(245, 245, 245)
    for encabezado, ancho in zip(encabezados, anchos):
        pdf.cell(ancho, 6.5, encabezado, border=1, fill=True, align="C")
    pdf.ln()

    pdf.set_font("helvetica", "", 9)
    for fila in filas:
        for valor, ancho in zip(fila, anchos):
            pdf.cell(ancho, 6, str(valor), border=1, align="C")
        pdf.ln()
    pdf.ln(3)


def _tabla_coloreada_por_indicador(pdf: FPDF, encabezados: list[str], anchos: list[float], filas: list[list[str]]) -> None:
    """Igual que _tabla, pero pinta cada fila según su columna 0
    (Indicador) usando COLOR_POR_INDICADOR — así se distinguen puntos,
    triples, asistencias y rebotes de un vistazo."""
    pdf.set_font("helvetica", "B", 9)
    pdf.set_fill_color(245, 245, 245)
    for encabezado, ancho in zip(encabezados, anchos):
        pdf.cell(ancho, 6.5, encabezado, border=1, fill=True, align="C")
    pdf.ln()

    pdf.set_font("helvetica", "", 9)
    for fila in filas:
        color = COLOR_POR_INDICADOR.get(fila[0], (255, 255, 255))
        pdf.set_fill_color(*color)
        for valor, ancho in zip(fila, anchos):
            pdf.cell(ancho, 6, str(valor), border=1, align="C", fill=True)
        pdf.ln()
    pdf.ln(3)


def _hora(inicio: str | None) -> tuple[str, str]:
    """(hora Chile, hora ET) del inicio del partido."""
    if not inicio:
        return "s/h", "s/h"
    momento = datetime.fromisoformat(inicio)
    return momento.astimezone(ZONA_CHILE).strftime("%H:%M"), momento.astimezone(ZONA_ET).strftime("%H:%M")


def _corto(nombre: str) -> str:
    return nombre.split()[-1]


def _texto_pick_equipo(pick: dict) -> str:
    return (
        f"Pick: {pick['equipo']} gana - Probabilidad {pick['prob']:.0f}% | "
        f"Margen esperado {pick['margen']:+.1f} pts | Nivel {pick['nivel']}"
    )


def _texto_total(pronostico: dict) -> str:
    totales = pronostico["puntosTotales"]
    if totales["lean"]:
        return f"Total esperado {totales['esperado']:.1f} pts -> {totales['lean']} {totales['linea']} (diferencia clara)"
    return f"Total esperado {totales['esperado']:.1f} pts vs línea {totales['linea']} - sin lean claro de totales"


def _texto_numeros(partido: dict) -> str:
    pron = partido["pronostico"]
    fh, fa = pron["forma"]["home"], pron["forma"]["away"]
    return (
        f"{_corto(partido['home'])} de local: {pron['home']['moneyline']:.0f}% victorias, margen {pron['home']['margen']:+.1f} | "
        f"{_corto(partido['away'])} de visita: {pron['away']['moneyline']:.0f}%, margen {pron['away']['margen']:+.1f} | "
        f"Últimos 10: {_corto(partido['home'])} {fh[0]}-{fh[1]}, {_corto(partido['away'])} {fa[0]}-{fa[1]}"
    )


def _tasa(datos: dict | tuple | None) -> str:
    if not datos:
        return "s/d"
    aciertos, partidos = (datos["aciertos"], datos["partidos"]) if isinstance(datos, dict) else datos
    if not partidos:
        return "s/d"
    return f"{100 * aciertos / partidos:.0f}% ({aciertos}/{partidos})"


def _seccion_resumen(pdf: FPDF, partidos: list[dict], calibracion: dict | None) -> None:
    _titulo(pdf, "Resumen de la jornada - ordenado por prioridad")
    encabezados = ["#", "Chile", "ET", "LOCAL", "VISITA", "Pick", "Prob.", "Margen esp.", "Total esp.", "Nivel"]
    anchos = [9, 16, 14, 40, 40, 38, 17, 24, 37, 38]
    pdf.set_font("helvetica", "B", 9)
    pdf.set_fill_color(245, 245, 245)
    for encabezado, ancho in zip(encabezados, anchos):
        pdf.cell(ancho, 6.5, encabezado, border=1, fill=True, align="C")
    pdf.ln()

    for numero, partido in enumerate(partidos, start=1):
        pick = mejor_pick_equipo(partido["pronostico"])
        totales = partido["pronostico"]["puntosTotales"]
        chile, et = _hora(partido.get("inicio"))
        fila = [
            str(numero),
            chile,
            et,
            partido["home"],
            partido["away"],
            _corto(pick["equipo"]),
            f"{pick['prob']:.0f}%",
            f"{pick['margen']:+.1f}",
            f"{totales['esperado']:.0f}" + (f" ({totales['lean']})" if totales["lean"] else ""),
            ETIQUETA_NIVEL[pick["nivel"]],
        ]
        pdf.set_fill_color(*COLOR_NIVEL[pick["nivel"]])
        pdf.set_font("helvetica", "B" if pick["nivel"] == "ALTA" else "", 9)
        for valor, ancho in zip(fila, anchos):
            pdf.cell(ancho, 6, valor, border=1, align="C", fill=True)
        pdf.ln()
    pdf.ln(2)

    pdf.set_font("helvetica", "I", 8.5)
    if calibracion and calibracion.get("evaluados"):
        niveles = calibracion["niveles"]
        pdf.multi_cell(
            0, 4.5,
            f"Cómo le ha ido al modelo esta temporada (cada partido evaluado solo con datos previos, "
            f"{calibracion['evaluados']} partidos, recalculado hoy con los resultados de ayer): "
            f"ALTA {_tasa(niveles.get('ALTA'))} | MEDIA {_tasa(niveles.get('MEDIA'))} | "
            f"PAREJO {_tasa(niveles.get('PAREJO'))} | Totales con lean claro {_tasa(calibracion.get('totales'))}.",
            new_x="LMARGIN", new_y="NEXT",
        )
    pdf.multi_cell(
        0, 4.5,
        "Verde = mayor probabilidad de éxito, los que conviene apuntar. Amarillo = señal moderada. "
        "Gris = PAREJO: prioridad baja, van al final y sirven como referencia, no como apuesta recomendada.",
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.ln(3)


def _seccion_revision(pdf: FPDF, revision: dict | None) -> None:
    if not revision or not revision["filas"]:
        return
    _titulo(pdf, f"Revisión de ayer ({formatear_fecha(revision['fecha'])}): pronóstico vs resultado real")

    por_nivel = " | ".join(f"{nivel} {_tasa(revision['porNivel'][nivel])}" for nivel in ("ALTA", "MEDIA", "PAREJO") if nivel in revision["porNivel"])
    pdf.set_font("helvetica", "B", 10)
    pdf.multi_cell(
        0, 5.5,
        f"Ganadores: {revision['aciertos']} de {revision['partidos']} ({por_nivel})."
        + (f" Totales con lean claro: {_tasa(revision['totales'])}." if revision["totales"][1] else ""),
        new_x="LMARGIN", new_y="NEXT",
    )
    if revision["reconstruido"]:
        pdf.set_font("helvetica", "I", 8.5)
        pdf.multi_cell(
            0, 4.5,
            "Picks de ayer reconstruidos con los datos previos a esa jornada, sin el ajuste por bajas de ese momento.",
            new_x="LMARGIN", new_y="NEXT",
        )
    pdf.ln(1)

    for fila in revision["filas"]:
        ok = fila["acierto"]
        pdf.set_text_color(0, 120, 0) if ok else pdf.set_text_color(190, 0, 0)
        pdf.set_font("helvetica", "B", 9.5)
        total = ""
        if fila["lean"]:
            total = f" | Total {fila['lean']} -> {fila['totalReal']} {'acierto' if fila['aciertoTotal'] else 'falla'}"
        pdf.multi_cell(
            0, 5,
            f"{'ACIERTO' if ok else 'FALLA'} - {fila['partido']} {fila['marcador']}: pick {_corto(fila['pick'])} "
            f"({fila['nivel']} {fila['prob']:.0f}%), margen real {fila['margenReal']:+d} vs {fila['margenEsperado']:+.1f} esperado{total}",
            new_x="LMARGIN", new_y="NEXT",
        )
        pdf.set_text_color(0, 0, 0)
        pdf.set_font("helvetica", "", 8.5)
        motivos = "; ".join(fila["motivos"]) if fila["motivos"] else "resultado dentro de lo esperado, sin bajas ni actuaciones fuera de lo normal"
        pdf.multi_cell(0, 4.5, f"   Por qué: {motivos}.", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)


def _filas_impacto_bajas(partido: dict, lesionados: dict, season: int) -> list[list[str]]:
    filas = []
    for team_id, team_name in ((partido["homeId"], partido["home"]), (partido["awayId"], partido["away"])):
        for baja in lesionados.get(team_name, []):
            if baja["estado"] != "Out":
                continue
            impacto = analizar_impacto_baja(team_id, team_name, baja["jugador"], season)
            if impacto is None or not impacto["impactos"]:
                continue
            for item in impacto["impactos"]:
                companero = item["companero"]
                filas.append(
                    [
                        baja["jugador"],
                        f"{item['etiqueta']}: {item['propioPromedio']:.1f}",
                        companero["playerName"],
                        f"{companero['promedioCon']} -> {companero['promedioSin']} ({companero['diferencia']:+.1f})",
                    ]
                )
    return filas


def _lineas_ajuste_bajas(partido: dict) -> list[str]:
    """Una línea por equipo con figuras Out: quiénes faltan y cómo se
    ajustó (o por qué no se pudo ajustar) su moneyline/hándicap."""
    lineas = []
    for lado in ("home", "away"):
        detalle = partido["pronostico"].get("bajas", {}).get(lado)
        if not detalle:
            continue
        equipo = partido[lado]
        nombres = ", ".join(f"{f['nombre']} ({f['puntos']:.1f} pts)" for f in detalle["figuras"])
        if detalle["ajustado"]:
            sin = detalle["sin"]
            lado_pron = partido["pronostico"][lado]
            lineas.append(
                f"Bajas clave {equipo}: {nombres}. Sin ellos va {sin['winPct']:.0f}% de victorias "
                f"en {sin['jugados']} partidos -> Moneyline {lado_pron['moneylineBase']:.0f}% a {lado_pron['moneyline']:.0f}%, "
                f"Hándicap {lado_pron['margenBase']:+.1f} a {lado_pron['margen']:+.1f}."
            )
        else:
            jugados_sin = detalle["sin"]["jugados"] if detalle["sin"] else 0
            lineas.append(
                f"ALERTA bajas clave {equipo}: {nombres}. Solo {jugados_sin} partido(s) sin ellos esta temporada, "
                f"no se puede medir el efecto: el pick no está ajustado, revisar antes de apostar."
            )
    return lineas


def _seccion_partido(pdf: FPDF, partido: dict, season: int, lesionados: dict, numero: int) -> None:
    pronostico = partido["pronostico"]
    pick = mejor_pick_equipo(pronostico)
    chile, et = _hora(partido.get("inicio"))

    pdf.set_font("helvetica", "B", 11)
    pdf.set_fill_color(*COLOR_NIVEL[pick["nivel"]])
    prioridad = " - prioridad baja" if pick["nivel"] == "PAREJO" else ""
    pdf.cell(
        0, 8,
        f"{numero}. {partido['home']} (LOCAL) vs {partido['away']} (VISITA)  |  {chile} Chile ({et} ET)  |  {ETIQUETA_NIVEL[pick['nivel']]}{prioridad}",
        new_x="LMARGIN", new_y="NEXT", fill=True,
    )
    pdf.ln(1)

    pdf.set_font("helvetica", "B", 11)
    pdf.cell(0, 6.5, _texto_pick_equipo(pick), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 9)
    pdf.cell(0, 5, _texto_total(pronostico), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, _texto_numeros(partido), new_x="LMARGIN", new_y="NEXT")
    if "probLocalBase" in pronostico:
        base = pronostico["probLocalBase"]
        base_pick = base if pick["lado"] == "home" else 1 - base
        pdf.cell(0, 5, f"Sin considerar las bajas, la probabilidad del pick era {100 * base_pick:.0f}%.", new_x="LMARGIN", new_y="NEXT")
    for linea in _lineas_ajuste_bajas(partido):
        pdf.set_font("helvetica", "I", 9)
        pdf.multi_cell(0, 5, linea, new_x="LMARGIN", new_y="NEXT")
    if pronostico.get("muestraChica"):
        muestra = pronostico["muestra"]
        pdf.set_font("helvetica", "I", 9)
        pdf.cell(
            0, 6,
            f"Ojo, muestra chica: {partido['home']} {muestra['home']} partidos de local, "
            f"{partido['away']} {muestra['away']} de visita (mínimo recomendado: {MIN_PARTIDOS_PERFIL}).",
            new_x="LMARGIN", new_y="NEXT",
        )
    pdf.ln(2)

    equipos = [(partido["homeId"], partido["home"]), (partido["awayId"], partido["away"])]
    picks = mejores_picks_partido(equipos, season, lesionados)

    filas_picks = []
    for stat_key in ("points", "three_made", "assists", "rebounds_tot"):
        for candidato in picks.get(stat_key, []):
            nombre = candidato["jugador"] + (f" ({candidato['alerta']})" if candidato.get("alerta") else "")
            filas_picks.append(
                [
                    ETIQUETAS_STAT[stat_key],
                    nombre,
                    candidato["equipo"].split()[-1],
                    f"{candidato['promedio']:.1f}",
                    f"{candidato['linea']:.1f}",
                    f"{candidato['probabilidad']:.0f}%",
                ]
            )
    if filas_picks:
        _tabla_coloreada_por_indicador(pdf, ["Indicador", "Jugador", "Equipo", "Promedio", "Línea", "Prob."], [40, 55, 35, 30, 30, 25], filas_picks)

    filas_dobles = []
    for clave in ("doble_doble", "triple_doble"):
        for candidato in picks.get(clave, []):
            nombre = candidato["jugador"] + (f" ({candidato['alerta']})" if candidato.get("alerta") else "")
            filas_dobles.append([ETIQUETAS_STAT[clave], nombre, candidato["equipo"].split()[-1], f"{candidato['probabilidad']:.0f}%"])
    if filas_dobles:
        _tabla_coloreada_por_indicador(pdf, ["Indicador", "Jugador", "Equipo", "Prob."], [40, 70, 50, 55], filas_dobles)

    filas_bajas = []
    for team_name in (partido["home"], partido["away"]):
        for baja in lesionados.get(team_name, []):
            filas_bajas.append([team_name, baja["jugador"], baja["estado"]])
    if filas_bajas:
        _tabla(pdf, ["Equipo", "Jugador", "Estado"], [100, 100, 73], filas_bajas)

    filas_impacto = _filas_impacto_bajas(partido, lesionados, season)
    if filas_impacto:
        pdf.set_font("helvetica", "I", 8)
        pdf.cell(0, 5, "Impacto de las bajas Out - qué aportaba y quién lo absorbe en cada categoría:", new_x="LMARGIN", new_y="NEXT")
        _tabla(pdf, ["Jugador Out", "Su aporte", "Compañero a vigilar", "Prom. con/sin él"], [50, 50, 55, 78], filas_impacto)

    pdf.ln(4)


def generar_pdf(
    ruta: str,
    partidos: list[dict],
    fecha_hoy: str,
    lesionados: dict,
    season: int,
    calibracion: dict | None = None,
    revision: dict | None = None,
) -> str:
    pdf = ReportePDF(orientation="L", unit="mm", format="A4")
    pdf.set_margin(12)
    pdf.add_page()

    pdf.set_font("helvetica", "B", 18)
    pdf.cell(0, 12, "Pronósticos NBA de hoy", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 11)
    pdf.cell(0, 8, formatear_fecha(fecha_hoy), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "I", 9)
    pdf.set_font("helvetica", "B", 9)
    pdf.cell(0, 5, "Partidos y marcadores: siempre el LOCAL primero y la VISITA segundo.", new_x="LMARGIN", new_y="NEXT")
    version_oficial = os.environ.get("INJURY_REPORT_VERSION")
    pendientes = os.environ.get("INJURY_REPORT_PENDIENTES")
    if version_oficial:
        pdf.cell(
            0, 5,
            f"Injury report oficial NBA incluido: versión de las {version_oficial}, con todos los equipos de hoy ya informados.",
            new_x="LMARGIN", new_y="NEXT",
        )
    elif pendientes:
        pdf.set_text_color(190, 0, 0)
        pdf.multi_cell(
            0, 5,
            f"ATENCIÓN: a 30 min del primer partido el injury report oficial seguía incompleto. Faltaban: {pendientes}. "
            "Las bajas de esos equipos pueden no estar reflejadas.",
            new_x="LMARGIN", new_y="NEXT",
        )
        pdf.set_text_color(0, 0, 0)
    pdf.set_font("helvetica", "I", 9)
    pdf.cell(0, 5, "Probabilidad: cruza a los dos equipos (local/visita, récord general y últimos 10), ajustada por bajas Out confirmadas.", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, "Margen esperado: por cuántos puntos debería ganar el pick. Para hándicap conviene cuando la línea de la casa es menor que ese margen.", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, "Out = confirmado afuera (excluido de los picks). Day-To-Day = podría jugar, aparece marcado junto al nombre. DD/TD = puntos + rebotes + asistencias.", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    if not partidos:
        pdf.set_font("helvetica", "", 11)
        pdf.cell(0, 8, "No encontramos partidos NBA con datos suficientes para hoy.", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)
        _seccion_revision(pdf, revision)
        pdf.output(ruta)
        return ruta

    _seccion_resumen(pdf, partidos, calibracion)
    _seccion_revision(pdf, revision)

    pdf.add_page()
    for numero, partido in enumerate(partidos, start=1):
        _seccion_partido(pdf, partido, season, lesionados, numero)

    pdf.output(ruta)
    return ruta
