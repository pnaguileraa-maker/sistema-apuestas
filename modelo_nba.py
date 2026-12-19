"""
Modelo de partido NBA (v2, 2026-12-19): probabilidad de victoria, margen
esperado y puntos totales esperados, cruzando a los DOS equipos.

Por qué se cambió (revisión de la jornada del 18-12-2026 y backtest de la
temporada, partido a partido, usando solo datos previos a cada partido):

- El modelo anterior miraba el % de victorias de cada equipo en su rol
  (local/visita) por separado y elegía el más alto. Su "confianza" no
  separaba picks buenos de malos: sus picks de 75%+ acertaban ~67%, casi lo
  mismo que los de 55-65%. En partidos parejos elegía por el margen propio
  de cada equipo sin cruzarlo con el rival (ayer: 1 de 5).
- La base incluía la PRETEMPORADA (3-17 oct) como si fueran partidos
  oficiales. Ahora se excluye (ver INICIO_TEMPORADA_REGULAR).

El margen esperado del local combina tres lecturas, cada una ya con la
ventaja de localía de la liga (hca):
    rol     = margen local del local - margen visita de la visita - hca
              (cada margen de rol encogido hacia el general del equipo
              cuando la muestra es chica)
    general = margen general local - margen general visita + hca
    forma   = margen últimos 10 local - margen últimos 10 visita + hca
    margen  = (2*rol + 2*general + 1*forma) / 5
    prob    = Phi(margen / sigma)

sigma se RECALIBRA en cada reporte con todos los resultados hasta ayer
(la que mejor predijo la temporada), y se recalcula también qué tan
seguido acierta cada nivel de confianza: así el reporte se ajusta solo con
lo que va pasando.

Backtest (1-nov al 18-dic, 268 partidos): nivel ALTA (prob >= 75%) acertó
83%; por debajo de 65% la cosa es casi una moneda. Totales: cuando el total
esperado se aleja 5+ puntos de la línea, acierta ~62% (8+ puntos: ~66%).
"""

import math
import sqlite3
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

PESO_ROL, PESO_GENERAL, PESO_FORMA = 2, 2, 1
PARTIDOS_FORMA = 10
K_ENCOGIMIENTO_ROL = 5  # partidos "prestados" del general cuando el rol tiene poca muestra
MIN_PARTIDOS_EQUIPO = 8  # bajo esto el equipo no tiene historia suficiente
HCA_POR_DEFECTO = 2.5  # ventaja de local si aún no hay partidos para medirla

SIGMA_POR_DEFECTO = 17.0
SIGMAS_CANDIDATAS = (13.0, 15.0, 17.0, 19.0, 21.0, 23.0, 25.0)
DIAS_SIN_EVALUAR = 12  # los primeros días de temporada no se usan para calibrar (equipos sin historia)

LINEA_PUNTOS_TOTALES = 220.5
DIFERENCIA_TOTAL_CLARA = 5.0  # total esperado a 5+ puntos de la línea = lean de totales

NIVEL_ALTA = 0.75
NIVEL_MEDIA = 0.65
NIVELES = ("ALTA", "MEDIA", "PAREJO")

# Primer día de temporada regular: antes de eso es pretemporada y no
# cuenta (rotaciones de prueba, titulares descansando). Si falta la
# temporada en el diccionario se asume el 19 de octubre del año de inicio.
INICIO_TEMPORADA_REGULAR = {"2026-2027": "2026-10-20"}


def inicio_temporada_regular(season: str) -> str:
    return INICIO_TEMPORADA_REGULAR.get(str(season), f"{str(season)[:4]}-10-19")


def nivel_confianza(prob: float) -> str:
    if prob >= NIVEL_ALTA:
        return "ALTA"
    if prob >= NIVEL_MEDIA:
        return "MEDIA"
    return "PAREJO"


def _phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def partidos_terminados(season: str, hasta: str | None = None, db: str = "apuestas.db") -> list[tuple]:
    """(id, fecha, local, visita, pts local, pts visita) de temporada regular,
    en orden, con fecha (ISO UTC) < `hasta` si se da."""
    conn = sqlite3.connect(db)
    filas = conn.execute(
        """
        SELECT id, date, home_team_id, away_team_id, home_points, away_points
        FROM nba_games
        WHERE season = ? AND home_points IS NOT NULL AND away_points IS NOT NULL
          AND date >= ? AND (? IS NULL OR date < ?)
        ORDER BY date
        """,
        (season, inicio_temporada_regular(season), hasta, hasta),
    ).fetchall()
    conn.close()
    return filas


class HistorialLiga:
    """Historia acumulada de cada equipo (se le van agregando partidos en
    orden, para poder evaluar cada partido solo con lo previo)."""

    def __init__(self) -> None:
        self.por_equipo = defaultdict(list)  # team_id -> [(es_local, margen, pf, pc)]
        self.margenes_local = []

    def agregar(self, home_id: int, away_id: int, home_pts: int, away_pts: int) -> None:
        self.por_equipo[home_id].append((True, home_pts - away_pts, home_pts, away_pts))
        self.por_equipo[away_id].append((False, away_pts - home_pts, away_pts, home_pts))
        self.margenes_local.append(home_pts - away_pts)

    @classmethod
    def desde_partidos(cls, partidos: list[tuple]) -> "HistorialLiga":
        historial = cls()
        for _id, _fecha, home_id, away_id, home_pts, away_pts in partidos:
            historial.agregar(home_id, away_id, home_pts, away_pts)
        return historial

    def hca(self) -> float:
        return statistics.mean(self.margenes_local) if self.margenes_local else HCA_POR_DEFECTO

    def forma(self, team_id: int, n: int = PARTIDOS_FORMA) -> tuple[int, int]:
        ultimos = self.por_equipo[team_id][-n:]
        ganados = sum(1 for g in ultimos if g[1] > 0)
        return ganados, len(ultimos) - ganados

    def margen_y_total(self, home_id: int, away_id: int) -> dict | None:
        """Margen esperado del local y total esperado, o None si a algún
        equipo le falta historia."""
        H, A = self.por_equipo[home_id], self.por_equipo[away_id]
        if len(H) < MIN_PARTIDOS_EQUIPO or len(A) < MIN_PARTIDOS_EQUIPO:
            return None
        hca = self.hca()
        H_local = [g for g in H if g[0]]
        A_visita = [g for g in A if not g[0]]

        neto_h = statistics.mean(g[1] for g in H)
        neto_a = statistics.mean(g[1] for g in A)

        def encogido(partidos: list, previo: float) -> float:
            return (sum(g[1] for g in partidos) + K_ENCOGIMIENTO_ROL * previo) / (len(partidos) + K_ENCOGIMIENTO_ROL)

        rol = encogido(H_local, neto_h + hca) - encogido(A_visita, neto_a - hca) - hca
        general = neto_h - neto_a + hca
        forma = statistics.mean(g[1] for g in H[-PARTIDOS_FORMA:]) - statistics.mean(g[1] for g in A[-PARTIDOS_FORMA:]) + hca
        margen = (PESO_ROL * rol + PESO_GENERAL * general + PESO_FORMA * forma) / (PESO_ROL + PESO_GENERAL + PESO_FORMA)

        # Total esperado: promedio entre el cruce por rol (lo que anota el
        # local en casa vs lo que recibe la visita afuera, y viceversa) y
        # el promedio general de puntos totales de cada equipo.
        def media(partidos: list, idx: int, respaldo: list) -> float:
            return statistics.mean(g[idx] for g in partidos) if partidos else statistics.mean(g[idx] for g in respaldo)

        cruce = (media(H_local, 2, H) + media(A_visita, 3, A)) / 2 + (media(A_visita, 2, A) + media(H_local, 3, H)) / 2
        promedio_general = (statistics.mean(g[2] + g[3] for g in H) + statistics.mean(g[2] + g[3] for g in A)) / 2
        total = (cruce + promedio_general) / 2

        return {
            "margenLocal": round(margen, 1),
            "totalEsperado": round(total, 1),
            "detalle": {"rol": round(rol, 1), "general": round(general, 1), "forma": round(forma, 1), "hca": round(hca, 1)},
        }


def lean_total(total_esperado: float, linea: float = LINEA_PUNTOS_TOTALES) -> str | None:
    if total_esperado - linea >= DIFERENCIA_TOTAL_CLARA:
        return "Over"
    if linea - total_esperado >= DIFERENCIA_TOTAL_CLARA:
        return "Under"
    return None


def calibrar(season: str, hasta: str | None = None, db: str = "apuestas.db") -> dict:
    """Backtest partido a partido de la temporada (cada partido evaluado
    solo con los anteriores) para elegir sigma y medir qué tan seguido
    acierta cada nivel. Se corre en cada reporte, así incorpora los
    resultados de ayer."""
    partidos = partidos_terminados(season, hasta, db)
    if not partidos:
        return {"sigma": SIGMA_POR_DEFECTO, "niveles": {}, "totales": None, "evaluados": 0}

    primer_dia = date.fromisoformat(partidos[0][1][:10])
    desde_eval = (primer_dia + timedelta(days=DIAS_SIN_EVALUAR)).isoformat()

    historial = HistorialLiga()
    evaluados = []  # (margen esperado, gano local, total esperado, total real)
    for _id, fecha, home_id, away_id, home_pts, away_pts in partidos:
        if fecha[:10] >= desde_eval:
            calculo = historial.margen_y_total(home_id, away_id)
            if calculo is not None:
                evaluados.append((calculo["margenLocal"], home_pts > away_pts, calculo["totalEsperado"], home_pts + away_pts))
        historial.agregar(home_id, away_id, home_pts, away_pts)

    if len(evaluados) < 40:
        sigma = SIGMA_POR_DEFECTO
    else:
        def perdida(s: float) -> float:
            return -statistics.mean(
                math.log(max(1e-6, _phi(m / s) if gano else 1 - _phi(m / s))) for m, gano, _, _ in evaluados
            )
        sigma = min(SIGMAS_CANDIDATAS, key=perdida)

    niveles = {n: [0, 0] for n in NIVELES}  # nivel -> [aciertos, partidos]
    for margen, gano_local, _, _ in evaluados:
        prob_local = _phi(margen / sigma)
        prob_pick = max(prob_local, 1 - prob_local)
        acierto = (prob_local >= 0.5) == gano_local
        nivel = nivel_confianza(prob_pick)
        niveles[nivel][0] += acierto
        niveles[nivel][1] += 1

    totales = [0, 0]
    for _, _, total_esp, total_real in evaluados:
        lean = lean_total(total_esp)
        if lean is not None and total_real != LINEA_PUNTOS_TOTALES:
            totales[0] += (lean == "Over") == (total_real > LINEA_PUNTOS_TOTALES)
            totales[1] += 1

    return {
        "sigma": sigma,
        "niveles": {n: {"aciertos": a, "partidos": p} for n, (a, p) in niveles.items()},
        "totales": {"aciertos": totales[0], "partidos": totales[1]},
        "evaluados": len(evaluados),
    }


def probabilidad_local(margen_local: float, sigma: float) -> float:
    return _phi(margen_local / sigma)


def fecha_et_de(fecha_iso: str, zona) -> str:
    return datetime.fromisoformat(fecha_iso).astimezone(zona).date().isoformat()
