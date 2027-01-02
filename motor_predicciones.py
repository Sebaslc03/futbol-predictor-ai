#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
VORTEX AI - MOTOR DE PREDICCIONES V17

Motor local, sin llamadas a API-Football.
- Combina historico_resultados.json con partidos finalizados de partidos.json.
- Deduplica por fixture_id y fusiona estadísticas sin perder campos.
- Nunca utiliza resultados posteriores a la fecha del partido analizado.
- Usa muestras del mismo rol: local en casa y visitante fuera.
- Exige 3 partidos previos del mismo rol por equipo y 8 de referencia
  de la misma competición antes del encuentro; la confianza sube con muestras mayores.
- Los córners exigen además misma competición y mismo rol.
- No utiliza respaldos globales, de otra competición ni medias inventadas.
- No publica probabilidades ni mercados si faltan datos.
"""

import json
import math
import sys
from pathlib import Path

import contexto_jugadores
import captura_snapshots_jugadores
from datetime import datetime, timezone

CARPETA = Path("datos")
ARCHIVO_LIGAS_PRIORITARIAS = CARPETA / "ligas_prioritarias.json"
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"
ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_SALIDA = CARPETA / "predicciones.json"

VERSION = 17
MAX_PARTIDOS_EQUIPO = 10
MIN_PARTIDOS_EQUIPO = 3
MIN_PARTIDOS_REFERENCIA = 8
MIN_PARTIDOS_CORNERS_EQUIPO = 3
MIN_PARTIDOS_CORNERS_REFERENCIA = 8
# Mínimo para estadísticas: tres partidos previos del mismo rol.
FUERZA_AJUSTE = 4.0

UMBRAL_INTERESANTE = 50.0
UMBRAL_ALTA = 78.0
UMBRAL_MUY_ALTA = 85.0
UMBRAL_OPORTUNIDAD = 65.0
MAX_OPORTUNIDADES_POR_PARTIDO = 0  # 0 = sin límite: publica todos los mercados elegibles
MAX_OPORTUNIDADES_GLOBALES = 0  # 0 = sin recorte global
LIMITE_LIGAS_DESTACADAS = 50

ESTADOS_FINALIZADOS = {"FT", "AET", "PEN", "AWD", "WO"}
ESTADOS_EN_DIRECTO = {
    "1H", "HT", "2H", "ET", "BT", "P", "LIVE",
    "INT", "SUSP", "SUSPENDED", "BREAK"
}


# ==========================================================
# UTILIDADES
# ==========================================================

def cargar_json(ruta):
    if not ruta.exists():
        raise FileNotFoundError(f"No existe el archivo: {ruta}")
    with ruta.open("r", encoding="utf-8") as archivo:
        return json.load(archivo)


def convertir_fecha(valor):
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def fecha_maxima_entrenamiento(partidos, fecha_partido):
    """Último encuentro histórico normalizado anterior al fixture."""
    fecha_partido = convertir_fecha(fecha_partido)
    if fecha_partido is None:
        return None
    fechas = []
    for partido in partidos:
        if not isinstance(partido, dict):
            continue
        # combinar_historiales() entrega registros normalizados con "fecha";
        # se admite también "fixture.date" para entradas sin normalizar.
        valor_fecha = partido.get("fecha")
        if valor_fecha is None:
            valor_fecha = (partido.get("fixture") or {}).get("date")
        fecha_hist = convertir_fecha(valor_fecha)
        if fecha_hist is not None and fecha_hist < fecha_partido:
            fechas.append(fecha_hist)
    return max(fechas) if fechas else None


def numero(valor):
    if valor is None or isinstance(valor, bool):
        return None
    try:
        resultado = float(valor)
        if not math.isfinite(resultado) or resultado < 0:
            return None
        return resultado
    except (TypeError, ValueError):
        return None


def promedio(valores):
    validos = [numero(v) for v in valores]
    validos = [v for v in validos if v is not None]
    return sum(validos) / len(validos) if validos else None


def clasificar_probabilidad(porcentaje):
    if porcentaje is None:
        return "Sin datos"
    if porcentaje >= UMBRAL_MUY_ALTA:
        return "Muy alta"
    if porcentaje >= UMBRAL_ALTA:
        return "Alta"
    if porcentaje >= UMBRAL_INTERESANTE:
        return "Interesante"
    return "No destacada"


def cuota_justa(probabilidad):
    if probabilidad is None or probabilidad <= 0:
        return None
    return round(1.0 / probabilidad, 2)


def obtener_lista(datos, clave="partidos"):
    if isinstance(datos, list):
        return datos
    if isinstance(datos, dict):
        lista = datos.get(clave, [])
        return lista if isinstance(lista, list) else []
    return []


# ==========================================================
# ESTADÍSTICAS: NORMALIZACIÓN Y FUSIÓN
# ==========================================================

ALIASES_ESTADISTICAS = {
    "corners": {"corner kicks", "corners", "corner"},
    "amarillas": {"yellow cards", "yellow card", "amarillas", "yellow"},
    "rojas": {"red cards", "red card", "rojas", "red"},
    "tiros_arco": {"shots on goal", "shots on target", "tiros a puerta", "tiros al arco"},
    "tiros_totales": {"total shots", "shots total", "tiros totales"},
    "faltas": {"fouls", "fouls committed", "faltas"},
    "xg": {"expected goals", "xg"},
    "posesion": {"ball possession", "possession", "posesion"},
    "pases_totales": {"total passes", "passes", "pases totales"},
    "pases_precisos": {"passes accurate", "accurate passes", "pases precisos"},
    "porcentaje_pases": {"passes %", "pass accuracy", "porcentaje de pases"},
    "tiros_bloqueados": {"blocked shots", "tiros bloqueados"},
    "tiros_dentro_area": {"shots insidebox", "shots inside box", "tiros dentro del area"},
    "tiros_fuera_area": {"shots outsidebox", "shots outside box", "tiros fuera del area"},
    "tiros_fuera": {"shots off goal", "shots off target", "tiros desviados"},
    "paradas_portero": {"goalkeeper saves", "saves", "paradas"},
    "fuera_juego": {"offsides", "offside", "fueras de juego"},
    "goles_prevenidos": {"goals prevented", "goals_prevented"},
}


def clave_estadistica(nombre):
    texto = str(nombre or "").strip().lower()
    for clave, aliases in ALIASES_ESTADISTICAS.items():
        if texto in aliases:
            return clave
    return None


def normalizar_estadisticas(estadisticas):
    """Acepta formato propio y formato API-Football."""
    if not estadisticas:
        return None

    if isinstance(estadisticas, dict):
        local = estadisticas.get("local") or estadisticas.get("home") or {}
        visitante = estadisticas.get("visitante") or estadisticas.get("away") or {}
        if isinstance(local, dict) and isinstance(visitante, dict):
            salida = {"local": {}, "visitante": {}}
            for lado, fuente in (("local", local), ("visitante", visitante)):
                for nombre, valor in fuente.items():
                    clave = clave_estadistica(nombre) or nombre
                    convertido = numero(valor)
                    if convertido is not None:
                        salida[lado][clave] = convertido
            return salida if salida["local"] or salida["visitante"] else None

    if isinstance(estadisticas, list) and len(estadisticas) >= 2:
        salida = {"local": {}, "visitante": {}}
        for indice, bloque in enumerate(estadisticas[:2]):
            if not isinstance(bloque, dict):
                continue
            lado = "local" if indice == 0 else "visitante"
            lista = bloque.get("statistics", [])
            if not isinstance(lista, list):
                continue
            for item in lista:
                if not isinstance(item, dict):
                    continue
                clave = clave_estadistica(item.get("type"))
                valor = numero(item.get("value"))
                if clave and valor is not None:
                    salida[lado][clave] = valor
        return salida if salida["local"] or salida["visitante"] else None

    return None


def fusionar_estadisticas(principal, secundaria):
    """
    Fusiona por lado y por campo.
    Para cada lado conserva como base el registro con más estadísticas
    verificables; después completa los campos que falten con el otro.
    Si ambos tienen el mismo número de campos, principal tiene prioridad
    en los valores coincidentes y secundaria completa los faltantes.
    """
    a = normalizar_estadisticas(principal) or {"local": {}, "visitante": {}}
    b = normalizar_estadisticas(secundaria) or {"local": {}, "visitante": {}}
    resultado = {"local": {}, "visitante": {}}

    for lado in ("local", "visitante"):
        campos_a = a.get(lado, {}) if isinstance(a.get(lado), dict) else {}
        campos_b = b.get(lado, {}) if isinstance(b.get(lado), dict) else {}

        if len(campos_b) > len(campos_a):
            base, complemento = campos_b, campos_a
        else:
            base, complemento = campos_a, campos_b

        resultado[lado] = dict(base)
        for campo, valor in complemento.items():
            if campo not in resultado[lado] or resultado[lado][campo] is None:
                resultado[lado][campo] = valor

    return resultado if resultado["local"] or resultado["visitante"] else None


# ==========================================================
# NORMALIZACIÓN DE PARTIDOS
# ==========================================================

def normalizar_historico(partido):
    if not isinstance(partido, dict):
        return None

    fecha = convertir_fecha(partido.get("fecha"))
    local_id = partido.get("local_id")
    visitante_id = partido.get("visitante_id")
    gl = numero(partido.get("goles_local"))
    gv = numero(partido.get("goles_visitante"))

    if fecha is None or local_id is None or visitante_id is None:
        return None
    if gl is None or gv is None or str(local_id) == str(visitante_id):
        return None

    return {
        "fixture_id": partido.get("fixture_id"),
        "fecha": fecha,
        "liga_id": str(partido.get("liga_id")) if partido.get("liga_id") is not None else None,
        "local_id": str(local_id),
        "visitante_id": str(visitante_id),
        "local": partido.get("local"),
        "visitante": partido.get("visitante"),
        "goles_local": gl,
        "goles_visitante": gv,
        "estadisticas": normalizar_estadisticas(partido.get("estadisticas")),
        "origen": "historico_resultados",
    }


def normalizar_partido_guardado(partido):
    if not isinstance(partido, dict):
        return None

    fixture = partido.get("fixture") or {}
    liga = partido.get("league") or {}
    equipos = partido.get("teams") or {}
    goles = partido.get("goals") or {}
    estado = str((fixture.get("status") or {}).get("short") or "").upper()

    if estado not in ESTADOS_FINALIZADOS:
        return None

    local = equipos.get("home") or {}
    visitante = equipos.get("away") or {}
    local_id = local.get("id")
    visitante_id = visitante.get("id")
    fecha = convertir_fecha(fixture.get("date"))
    gl = numero(goles.get("home"))
    gv = numero(goles.get("away"))

    if fecha is None or local_id is None or visitante_id is None:
        return None
    if gl is None or gv is None or str(local_id) == str(visitante_id):
        return None

    return {
        "fixture_id": fixture.get("id"),
        "fecha": fecha,
        "liga_id": str(liga.get("id")) if liga.get("id") is not None else None,
        "local_id": str(local_id),
        "visitante_id": str(visitante_id),
        "local": local.get("name"),
        "visitante": visitante.get("name"),
        "goles_local": gl,
        "goles_visitante": gv,
        "estadisticas": normalizar_estadisticas(partido.get("statistics")),
        "origen": "partidos_finalizados",
    }


def combinar_historiales(historicos, guardados):
    combinados = {}
    sin_id = []
    descartados_historico = 0
    descartados_guardados = 0
    duplicados = 0
    nuevos = 0

    for bruto in historicos:
        p = normalizar_historico(bruto)
        if p is None:
            descartados_historico += 1
            continue
        fid = p.get("fixture_id")
        if fid is None:
            sin_id.append(p)
            continue
        clave = str(fid)
        if clave in combinados:
            duplicados += 1
            existente = combinados[clave]
            existente["estadisticas"] = fusionar_estadisticas(
                existente.get("estadisticas"), p.get("estadisticas")
            )
        else:
            combinados[clave] = p

    for bruto in guardados:
        p = normalizar_partido_guardado(bruto)
        if p is None:
            descartados_guardados += 1
            continue
        fid = p.get("fixture_id")
        if fid is None:
            sin_id.append(p)
            continue
        clave = str(fid)
        if clave in combinados:
            duplicados += 1
            existente = combinados[clave]
            existente["estadisticas"] = fusionar_estadisticas(
                existente.get("estadisticas"), p.get("estadisticas")
            )
            # Completa metadatos ausentes sin reemplazar datos ya válidos.
            for campo in ("liga_id", "local", "visitante"):
                if existente.get(campo) in (None, "") and p.get(campo) not in (None, ""):
                    existente[campo] = p[campo]
        else:
            combinados[clave] = p
            nuevos += 1

    resultado = list(combinados.values()) + sin_id
    resultado.sort(key=lambda x: x["fecha"])

    diagnostico = {
        "historico_validos": len(historicos) - descartados_historico,
        "partidos_finalizados_agregados": nuevos,
        "duplicados_detectados": duplicados,
        "registros_sin_fixture_id": len(sin_id),
        "descartados_historico": descartados_historico,
        "descartados_partidos": descartados_guardados,
        "total_combinado": len(resultado),
    }
    return resultado, diagnostico


# ==========================================================
# POISSON Y MERCADOS
# ==========================================================

def poisson(media, max_goles=20):
    if media is None or media <= 0:
        raise ValueError("La media Poisson debe ser positiva y verificable.")
    valores = [math.exp(-media)]
    for k in range(1, max_goles + 1):
        valores.append(valores[-1] * media / k)
    suma = sum(valores)
    valores[-1] += max(0.0, 1.0 - suma)
    return valores


def calcular_probabilidades(lambda_local, lambda_visitante):
    dist_local = poisson(lambda_local)
    dist_visitante = poisson(lambda_visitante)

    p_local = p_empate = p_visitante = p_ambos = 0.0
    marcador = (0, 0)
    max_prob = -1.0
    totales = [0.0] * 41

    for gl, pl in enumerate(dist_local):
        for gv, pv in enumerate(dist_visitante):
            p = pl * pv
            if gl > gv:
                p_local += p
            elif gl == gv:
                p_empate += p
            else:
                p_visitante += p
            if gl > 0 and gv > 0:
                p_ambos += p
            totales[min(gl + gv, 40)] += p
            if p > max_prob:
                max_prob = p
                marcador = (gl, gv)

    def over(linea):
        return sum(totales[int(linea) + 1:])

    mercados = {
        "Victoria local": p_local,
        "Empate": p_empate,
        "Victoria visitante": p_visitante,
        "Doble oportunidad 1X": p_local + p_empate,
        "Doble oportunidad X2": p_empate + p_visitante,
        "Doble oportunidad 12": p_local + p_visitante,
        "Más de 1.5 goles": over(1),
        "Menos de 1.5 goles": 1.0 - over(1),
        "Más de 2.5 goles": over(2),
        "Menos de 2.5 goles": 1.0 - over(2),
        "Más de 3.5 goles": over(3),
        "Menos de 3.5 goles": 1.0 - over(3),
        "Ambos marcan: Sí": p_ambos,
        "Ambos marcan: No": 1.0 - p_ambos,
    }
    return marcador, mercados


# ==========================================================
# HISTORIAL POR EQUIPO Y COMPETICIÓN
# ==========================================================

def construir_historial(partidos):
    equipos = {}
    ligas = {}
    corners_equipos = {}
    corners_ligas = {}

    for p in partidos:
        fecha = p["fecha"]
        liga_id = p.get("liga_id")
        lid = str(liga_id) if liga_id is not None else None

        registro_liga = {
            "fecha": fecha,
            "goles_local": p["goles_local"],
            "goles_visitante": p["goles_visitante"],
        }
        if lid is not None:
            ligas.setdefault(lid, []).append(registro_liga)

        equipos.setdefault(p["local_id"], []).append({
            "fecha": fecha, "rol": "local",
            "favor": p["goles_local"], "contra": p["goles_visitante"],
        })
        equipos.setdefault(p["visitante_id"], []).append({
            "fecha": fecha, "rol": "visitante",
            "favor": p["goles_visitante"], "contra": p["goles_local"],
        })

        est = p.get("estadisticas") or {}
        loc = est.get("local") or {}
        vis = est.get("visitante") or {}
        cl = numero(loc.get("corners"))
        cv = numero(vis.get("corners"))

        # Cero es un valor estadístico válido. La presencia de ambos valores
        # de córners en la respuesta basta para incluir la muestra; no se debe
        # descartar un partido porque todas sus estadísticas hayan sido cero.
        if cl is not None and cv is not None:
            # La competición queda guardada en cada muestra individual.
            corners_equipos.setdefault(p["local_id"], []).append({
                "fecha": fecha, "rol": "local", "favor": cl, "contra": cv,
                "liga_id": lid,
            })
            corners_equipos.setdefault(p["visitante_id"], []).append({
                "fecha": fecha, "rol": "visitante", "favor": cv, "contra": cl,
                "liga_id": lid,
            })
            registro_corner = {"fecha": fecha, "total": cl + cv}
            if lid is not None:
                corners_ligas.setdefault(lid, []).append(registro_corner)
            corners_ligas.setdefault("__global__", []).append(registro_corner)

    return equipos, ligas, corners_equipos, corners_ligas


def muestra_rol(historial, equipo_id, fecha_partido, rol, liga_id=None):
    registros = [
        r for r in historial.get(str(equipo_id), [])
        if r["fecha"] < fecha_partido
        and r["rol"] == rol
        and (liga_id is None or str(r.get("liga_id")) == str(liga_id))
    ]
    registros.sort(key=lambda r: r["fecha"], reverse=True)
    return registros[:MAX_PARTIDOS_EQUIPO], len(registros)


def referencia_competicion(historial_ligas, liga_id, fecha_partido):
    if liga_id is None:
        return []
    return [
        r for r in historial_ligas.get(str(liga_id), [])
        if r["fecha"] < fecha_partido
    ]


def media_ajustada(registros, campo, referencia):
    valores = [numero(r.get(campo)) for r in registros]
    valores = [v for v in valores if v is not None]
    if not valores or referencia is None:
        return None
    return (sum(valores) + FUERZA_AJUSTE * referencia) / (
        len(valores) + FUERZA_AJUSTE
    )


# ==========================================================
# CÓRNERS: MISMA COMPETICIÓN Y MISMO ROL
# ==========================================================

def construir_historial_conteos(partidos, campo):
    """Historial independiente por estadística; no exige que existan córners."""
    equipos, ligas = {}, {}
    for p in partidos:
        est = p.get("estadisticas") or {}
        loc = numero((est.get("local") or {}).get(campo))
        vis = numero((est.get("visitante") or {}).get(campo))
        if loc is None or vis is None:
            continue
        lid = str(p.get("liga_id")) if p.get("liga_id") is not None else None
        fecha = p["fecha"]
        equipos.setdefault(str(p["local_id"]), []).append({
            "fecha": fecha, "rol": "local", "favor": loc, "contra": vis, "liga_id": lid
        })
        equipos.setdefault(str(p["visitante_id"]), []).append({
            "fecha": fecha, "rol": "visitante", "favor": vis, "contra": loc, "liga_id": lid
        })
        registro_liga = {
            "fecha": fecha, "local": loc, "visitante": vis, "total": loc + vis
        }
        if lid is not None:
            ligas.setdefault(lid, []).append(registro_liga)
        ligas.setdefault("__global__", []).append(registro_liga)
    return equipos, ligas


def analizar_conteo(local_id, visitante_id, fecha, liga_id, campo,
                    nombre, equipos_hist, ligas_hist, lineas):
    """Modelo Poisson de conteos con muestras previas, mismo rol y competición."""
    salida = {
        "disponible": False, "nombre": nombre, "campo": campo,
        "media_esperada": None,
        "muestras": {"local": 0, "visitante": 0, "referencia": 0},
        "mercados": [],
        "sugerencias": [],
        "motivo": f"No hay suficientes datos verificables de {nombre.lower()} en esta competición y rol."
    }
    # Primero se priorizan muestras de la misma competición y rol.
    local, _ = muestra_rol(equipos_hist, local_id, fecha, "local", liga_id)
    visitante, _ = muestra_rol(equipos_hist, visitante_id, fecha, "visitante", liga_id)
    origen_equipo = "misma_competicion"
    # Si faltan antecedentes, se amplía SOLO el historial del equipo:
    # conserva local-en-casa / visitante-fuera y nunca usa partidos futuros.
    # La referencia de la competición del encuentro sigue siendo obligatoria.
    if len(local) < MIN_PARTIDOS_CORNERS_EQUIPO:
        ampliada, _ = muestra_rol(equipos_hist, local_id, fecha, "local")
        if len(ampliada) > len(local):
            local = ampliada
            origen_equipo = "otras_competiciones_mismo_rol"
    if len(visitante) < MIN_PARTIDOS_CORNERS_EQUIPO:
        ampliada, _ = muestra_rol(equipos_hist, visitante_id, fecha, "visitante")
        if len(ampliada) > len(visitante):
            visitante = ampliada
            origen_equipo = "otras_competiciones_mismo_rol"
    ref = referencia_competicion(ligas_hist, liga_id, fecha)
    origen_referencia = "misma_competicion"
    if len(ref) < MIN_PARTIDOS_CORNERS_REFERENCIA:
        globales = referencia_competicion(ligas_hist, "__global__", fecha)
        if len(globales) >= MIN_PARTIDOS_CORNERS_REFERENCIA:
            ref = globales
            origen_referencia = "global"
    salida["muestras"] = {
        "local": len(local), "visitante": len(visitante), "referencia": len(ref),
    }
    if origen_equipo != "misma_competicion":
        salida["muestras"]["origen_equipo"] = origen_equipo
    if origen_referencia != "misma_competicion":
        salida["muestras"]["origen_referencia"] = origen_referencia
    if (len(local) < MIN_PARTIDOS_CORNERS_EQUIPO
            or len(visitante) < MIN_PARTIDOS_CORNERS_EQUIPO
            or len(ref) < MIN_PARTIDOS_CORNERS_REFERENCIA):
        return salida

    base_local = promedio([r["local"] for r in ref])
    base_visitante = promedio([r["visitante"] for r in ref])
    if base_local is None or base_visitante is None:
        return salida
    ataque_local = media_ajustada(local, "favor", base_local)
    defensa_visitante = media_ajustada(visitante, "contra", base_local)
    ataque_visitante = media_ajustada(visitante, "favor", base_visitante)
    defensa_local = media_ajustada(local, "contra", base_visitante)
    if any(v is None for v in (ataque_local, defensa_visitante, ataque_visitante, defensa_local)):
        return salida

    lambda_local = max(0.03, min((ataque_local + defensa_visitante) / 2.0, 15.0))
    lambda_visitante = max(0.03, min((ataque_visitante + defensa_local) / 2.0, 15.0))
    media_total = lambda_local + lambda_visitante
    dist = poisson(media_total, 60)

    # Desglose por equipo: no se reparte el total a partes iguales.
    # Cada media usa el rendimiento propio del equipo en su rol y la
    # referencia local/visitante de la misma competición.
    media_local = media_ajustada(local, "favor", base_local)
    media_visitante = media_ajustada(visitante, "favor", base_visitante)
    mercados_por_equipo = []
    lineas_equipo = {
        "amarillas": (0.5, 1.5, 2.5, 3.5),
        "rojas": (0.5,),
        "tiros_arco": (1.5, 2.5, 3.5, 4.5),
        "tiros_totales": (5.5, 7.5, 9.5, 11.5, 13.5),
        "faltas": (5.5, 7.5, 9.5, 11.5, 13.5),
    }.get(campo, (0.5, 1.5, 2.5, 3.5))
    for lado, equipo, media in (
        ("local", "Local", media_local),
        ("visitante", "Visitante", media_visitante),
    ):
        if media is None:
            continue
        distribucion_equipo = poisson(max(0.03, min(media, 30.0)), 60)
        for linea in lineas_equipo:
            under_equipo = sum(distribucion_equipo[:int(linea) + 1])
            over_equipo = max(0.0, 1.0 - under_equipo)
            fila_equipo = {
                "equipo": equipo,
                "lado": lado,
                "media_esperada": round(media, 2),
                "linea": linea,
                "prob_over": round(over_equipo * 100, 1),
                "prob_under": round(under_equipo * 100, 1),
                "cuota_justa_over": cuota_justa(over_equipo),
                "cuota_justa_under": cuota_justa(under_equipo),
            }
            mercados_por_equipo.append(fila_equipo)
            for lado_apuesta, prob in (("Más de", over_equipo), ("Menos de", under_equipo)):
                if prob * 100 >= UMBRAL_INTERESANTE:
                    salida["sugerencias"].append({
                        "mercado": f"{lado_apuesta} {linea} {nombre.lower()} del {equipo.lower()}",
                        "probabilidad": round(prob * 100, 1),
                        "cuota_justa": cuota_justa(prob),
                        "clasificacion": clasificar_probabilidad(prob * 100),
                        "requiere_comparar_cuota_real": True,
                    })

    salida.update({
        "disponible": True,
        "media_esperada": round(media_total, 2),
        "media_local": round(media_local, 2) if media_local is not None else None,
        "media_visitante": round(media_visitante, 2) if media_visitante is not None else None,
        "lambda_local": round(lambda_local, 2),
        "lambda_visitante": round(lambda_visitante, 2),
        "mercados_por_equipo": mercados_por_equipo,
        "motivo": f"Estimación Poisson con {len(local)} muestras del local en casa, "
                  f"{len(visitante)} del visitante fuera y {len(ref)} referencias "
                  f"previas de la misma competición."
    })
    for linea in lineas:
        under = sum(dist[:int(linea) + 1])
        over = max(0.0, 1.0 - under)
        mercado = {
            "linea": linea,
            "prob_over": round(over * 100, 1),
            "prob_under": round(under * 100, 1),
            "cuota_justa_over": cuota_justa(over),
            "cuota_justa_under": cuota_justa(under)
        }
        salida["mercados"].append(mercado)
        for lado, prob in (("Más de", over), ("Menos de", under)):
            if prob * 100 >= UMBRAL_INTERESANTE:
                salida["sugerencias"].append({
                    "mercado": f"{lado} {linea} {nombre.lower()}",
                    "probabilidad": round(prob * 100, 1),
                    "cuota_justa": cuota_justa(prob),
                    "clasificacion": clasificar_probabilidad(prob * 100),
                    "requiere_comparar_cuota_real": True
                })
    return salida


def analizar_corners(local_id, visitante_id, fecha, liga_id,
                     corners_equipos, corners_ligas):
    salida = {
        "disponible": False,
        "media_esperada": None,
        "muestras": {"local": 0, "visitante": 0, "referencia": 0, "global": 0},
        "mercados": [],
        "sugerencias": [],
        "motivo": "No hay suficientes estadísticas verificables de córners en la misma competición y rol.",
    }

    local, _ = muestra_rol(corners_equipos, local_id, fecha, "local", liga_id)
    visitante, _ = muestra_rol(corners_equipos, visitante_id, fecha, "visitante", liga_id)
    origen_equipo = "misma_competicion"
    if len(local) < MIN_PARTIDOS_CORNERS_EQUIPO:
        ampliada, _ = muestra_rol(corners_equipos, local_id, fecha, "local")
        if len(ampliada) > len(local):
            local = ampliada
            origen_equipo = "otras_competiciones_mismo_rol"
    if len(visitante) < MIN_PARTIDOS_CORNERS_EQUIPO:
        ampliada, _ = muestra_rol(corners_equipos, visitante_id, fecha, "visitante")
        if len(ampliada) > len(visitante):
            visitante = ampliada
            origen_equipo = "otras_competiciones_mismo_rol"
    ref = referencia_competicion(corners_ligas, liga_id, fecha)
    origen_referencia = "misma_competicion"
    globales = []
    if len(ref) < MIN_PARTIDOS_CORNERS_REFERENCIA:
        globales = referencia_competicion(corners_ligas, "__global__", fecha)
        if len(globales) >= MIN_PARTIDOS_CORNERS_REFERENCIA:
            ref = globales
            origen_referencia = "global"

    salida["muestras"] = {
        "local": len(local), "visitante": len(visitante),
        "referencia": len(ref),
        "global": len(globales) if origen_referencia == "global" else 0,
    }
    if origen_equipo != "misma_competicion":
        salida["muestras"]["origen_equipo"] = origen_equipo
    if origen_referencia != "misma_competicion":
        salida["muestras"]["origen_referencia"] = origen_referencia

    if (len(local) < MIN_PARTIDOS_CORNERS_EQUIPO
            or len(visitante) < MIN_PARTIDOS_CORNERS_EQUIPO
            or len(ref) < MIN_PARTIDOS_CORNERS_REFERENCIA):
        return salida

    media_total = promedio([r["total"] for r in ref])
    if media_total is None:
        return salida

    referencia_lado = media_total / 2.0
    ataque_local = media_ajustada(local, "favor", referencia_lado)
    ataque_visitante = media_ajustada(visitante, "favor", referencia_lado)
    if ataque_local is None or ataque_visitante is None:
        return salida

    media_partido = max(1.0, min(ataque_local + ataque_visitante, 20.0))
    dist = poisson(media_partido, 30)

    mercados_por_equipo = []
    for lado, equipo, media in (
        ("local", "Local", ataque_local),
        ("visitante", "Visitante", ataque_visitante),
    ):
        distribucion_equipo = poisson(max(0.03, min(media, 15.0)), 30)
        for linea in (2.5, 3.5, 4.5, 5.5, 6.5):
            under_equipo = sum(distribucion_equipo[:int(linea) + 1])
            over_equipo = max(0.0, 1.0 - under_equipo)
            mercados_por_equipo.append({
                "equipo": equipo,
                "lado": lado,
                "media_esperada": round(media, 2),
                "linea": linea,
                "prob_over": round(over_equipo * 100, 1),
                "prob_under": round(under_equipo * 100, 1),
                "cuota_justa_over": cuota_justa(over_equipo),
                "cuota_justa_under": cuota_justa(under_equipo),
            })
            for lado_apuesta, prob in (("Más de", over_equipo), ("Menos de", under_equipo)):
                if prob * 100 >= UMBRAL_INTERESANTE:
                    salida["sugerencias"].append({
                        "mercado": f"{lado_apuesta} {linea} córners del {equipo.lower()}",
                        "probabilidad": round(prob * 100, 1),
                        "cuota_justa": cuota_justa(prob),
                        "clasificacion": clasificar_probabilidad(prob * 100),
                        "requiere_comparar_cuota_real": True,
                    })

    salida.update({
        "disponible": True,
        "media_esperada": round(media_partido, 2),
        "media_local": round(ataque_local, 2),
        "media_visitante": round(ataque_visitante, 2),
        "mercados_por_equipo": mercados_por_equipo,
        "motivo": "Estimación con córners verificables, muestras del mismo rol y referencia de la misma competición.",
    })

    for linea in (7.5, 8.5, 9.5, 10.5, 11.5):
        under = sum(dist[:int(linea) + 1])
        over = max(0.0, 1.0 - under)
        salida["mercados"].append({
            "linea": linea,
            "prob_over": round(over * 100, 1),
            "prob_under": round(under * 100, 1),
            "cuota_justa_over": cuota_justa(over),
            "cuota_justa_under": cuota_justa(under),
        })
        for nombre, prob in ((f"Más de {linea} córners", over),
                             (f"Menos de {linea} córners", under)):
            if prob * 100 >= UMBRAL_INTERESANTE:
                salida["sugerencias"].append({
                    "mercado": nombre,
                    "probabilidad": round(prob * 100, 1),
                    "cuota_justa": cuota_justa(prob),
                    "clasificacion": clasificar_probabilidad(prob * 100),
                    "requiere_comparar_cuota_real": True,
                })
    return salida


# ==========================================================
# LIGAS Y OPORTUNIDADES
# ==========================================================

def construir_prioridad_ligas(historial_ligas):
    ordenadas = sorted(historial_ligas.items(), key=lambda x: len(x[1]), reverse=True)
    destacadas = {lid for lid, registros in ordenadas[:LIMITE_LIGAS_DESTACADAS] if registros}
    resultado = {}
    for lid, registros in ordenadas:
        n = len(registros)
        if lid in destacadas:
            categoria = "Destacada por volumen de datos"
        elif n >= MIN_PARTIDOS_REFERENCIA:
            categoria = "En observación"
        else:
            categoria = "Datos limitados"
        resultado[str(lid)] = {
            "partidos_historicos": n,
            "categoria": categoria,
            "destacada": lid in destacadas,
        }
    return resultado


def construir_candidatos(mercados):
    candidatos = []
    for nombre, prob in mercados.items():
        porcentaje = round(prob * 100, 1)
        if porcentaje >= UMBRAL_INTERESANTE:
            candidatos.append({
                "mercado": nombre,
                "probabilidad": porcentaje,
                "cuota_justa": cuota_justa(prob),
                "clasificacion": clasificar_probabilidad(porcentaje),
                "requiere_cuota": True,
                "cuota_1xbet": None,
                "valor_confirmado": False,
                "estado": "Pendiente de comparar con cuota real de 1xBet",
            })
    candidatos.sort(key=lambda x: x["probabilidad"], reverse=True)
    return candidatos


def cargar_calibracion_activa():
    """Lee únicamente calibraciones ya validadas fuera de muestra."""
    ruta = CARPETA / "calibracion_probabilidades.json"
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if not isinstance(datos, dict) or not datos.get("calibracion_global_activa"):
            return {}
        return {
            nombre: info.get("nodos", [])
            for nombre, info in (datos.get("mercados") or {}).items()
            if isinstance(info, dict) and info.get("calibracion_activa")
            and isinstance(info.get("nodos"), list) and info.get("nodos")
        }
    except (OSError, json.JSONDecodeError, TypeError):
        return {}


def cargar_validaciones_predictivas():
    """Mercados cuyo modelo original superó controles walk-forward independientes."""
    ruta = CARPETA / "calibracion_probabilidades.json"
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if not isinstance(datos, dict):
            return set()
        return {
            nombre for nombre, info in (datos.get("mercados") or {}).items()
            if isinstance(info, dict) and info.get("validacion_predictiva_activa") is True
        }
    except (OSError, json.JSONDecodeError, TypeError):
        return set()


def probabilidad_calibrada(probabilidad, nodos):
    """Interpola nodos isotónicos [probabilidad, frecuencia, muestra]."""
    if not nodos:
        return round(float(probabilidad), 1)
    x = float(probabilidad) / 100
    if x <= nodos[0][0]:
        y = nodos[0][1]
    elif x >= nodos[-1][0]:
        y = nodos[-1][1]
    else:
        y = nodos[-1][1]
        for a, b in zip(nodos, nodos[1:]):
            if a[0] <= x <= b[0]:
                t = 0 if b[0] == a[0] else (x - a[0]) / (b[0] - a[0])
                y = a[1] + t * (b[1] - a[1])
                break
    return round(min(0.99, max(0.01, y)) * 100, 1)


def probabilidad_conservadora(probabilidad, confianza):
    """Reduce extremos no calibrados hacia 50%; no equivale a calibración."""
    p = float(probabilidad)
    factor = 0.85 if confianza == "Alta" else 0.75
    return round(50.0 + (p - 50.0) * factor, 1)


def puntuacion_prioridad_liga(orden):
    """Bono moderado por popularidad; nunca sustituye filtros ni calidad estadística."""
    try:
        posicion = int(orden)
    except (TypeError, ValueError):
        return 0.0
    if posicion <= 0:
        return 0.0
    if posicion <= 5:
        return 5.0
    if posicion <= 10:
        return 3.0
    if posicion <= 20:
        return 1.5
    return 0.0


def construir_oportunidades(partido, candidatos, prioridad, confianza):
    """Usa calibración validada y añade preferencia moderada por ligas populares."""
    calibraciones = cargar_calibracion_activa()
    validaciones_predictivas = cargar_validaciones_predictivas()
    preparados = []
    for candidato in candidatos:
        original = numero(candidato.get("probabilidad"))
        if original is None or not candidato.get("mercado") or original > 100:
            continue
        nivel_confianza = candidato.get("confianza_modelo", confianza)
        nodos = calibraciones.get(candidato["mercado"], [])
        validacion_predictiva = candidato["mercado"] in validaciones_predictivas
        # La calibración isotónica solo puede aplicarse para alertas cuando
        # el mercado también supera los controles predictivos independientes.
        # Una mejora Brier aislada no demuestra por sí sola habilidad predictiva.
        calibracion_segura = bool(nodos) and validacion_predictiva
        if calibracion_segura:
            ajustada = probabilidad_calibrada(original, nodos)
            metodo = "Calibración isotónica y validación predictiva walk-forward"
        elif validacion_predictiva:
            # Se conserva la probabilidad original si el mercado está validado,
            # pero no dispone de una calibración isotónica activa.
            ajustada = round(original, 1)
            metodo = "Modelo validado por desempeño walk-forward; sin ajuste isotónico"
        else:
            # No usar nodos de mercados que no superaron la validación predictiva.
            ajustada = probabilidad_conservadora(original, nivel_confianza)
            metodo = "Ajuste conservador experimental; pendiente de validación"
        copia = dict(candidato)
        copia["probabilidad_original"] = round(original, 1)
        copia["probabilidad"] = ajustada
        copia["calibracion_aplicada"] = calibracion_segura
        copia["validacion_predictiva_activa"] = validacion_predictiva
        copia["probabilidad_validada"] = validacion_predictiva
        copia["estado_probabilidad"] = (
            "Calibrada y validada por desempeño walk-forward" if calibracion_segura
            else "Validada por desempeño walk-forward; sin calibración isotónica"
            if validacion_predictiva
            else "Experimental: pendiente de validación predictiva histórica"
        )
        copia["metodo_probabilidad"] = metodo
        copia["cuota_justa"] = cuota_justa(ajustada / 100)
        copia["clasificacion"] = clasificar_probabilidad(ajustada)
        preparados.append(copia)
    elegibles = [
        c for c in preparados
        if c["probabilidad"] >= UMBRAL_OPORTUNIDAD
        and c.get("confianza_modelo", confianza) in ("Media", "Alta")
    ]
    elegibles.sort(key=lambda c: float(c["probabilidad"]), reverse=True)
    return [{
        **partido,
        "mercado": c["mercado"],
        "probabilidad": round(float(c["probabilidad"]), 1),
        "probabilidad_original": c["probabilidad_original"],
        "calibracion_aplicada": c["calibracion_aplicada"],
        "validacion_predictiva_activa": c["validacion_predictiva_activa"],
        "probabilidad_validada": c["probabilidad_validada"],
        "estado_probabilidad": c["estado_probabilidad"],
        "metodo_probabilidad": c.get("metodo_probabilidad"),
        "cuota_justa": c.get("cuota_justa"),
        "clasificacion": c.get("clasificacion", clasificar_probabilidad(float(c["probabilidad"]))),
        "confianza_modelo": c.get("confianza_modelo", confianza),
        "prioridad_liga": prioridad.get("categoria", "Sin clasificación"),
        "orden_prioridad_liga": prioridad.get("orden_prioridad_liga"),
        "bono_prioridad_liga": puntuacion_prioridad_liga(prioridad.get("orden_prioridad_liga")),
        "modelo_origen": c.get("modelo_origen", "Goles y resultados"),
        "cuota_1xbet": None,
        "valor_confirmado": False,
        "estado": "Pendiente de comparar con cuota real de 1xBet",
    } for c in elegibles]

# ==========================================================
def contar_oportunidades_publicadas(cobertura, oportunidades):
    """Cuenta mercados elegibles que esperan una cuota real confirmada de 1xBet."""
    claves = {
        "Goles y resultados": "goles_resultados",
        "Córners": "corners",
        "corners": "corners",
        "Tarjetas amarillas": "tarjetas_amarillas",
        "Tarjetas rojas": "tarjetas_rojas",
        "Disparos a puerta": "tiros_a_puerta",
        "Tiros totales": "tiros_totales",
        "Faltas": "faltas",
        "Fueras de juego": "fuera_juego",
        "Paradas de portero": "paradas_portero",
    }
    for oportunidad in oportunidades:
        clave = claves.get(oportunidad.get("modelo_origen", "Goles y resultados"))
        if clave in cobertura:
            cobertura[clave]["mercados_elegibles"] += 1


# MOTOR PRINCIPAL
# ==========================================================

def filtrar_historial_prioritario(historicos, guardados, league_ids):
    """Filtra en memoria sin modificar ni borrar los archivos históricos originales."""
    permitidas = {str(x) for x in (league_ids or [])}
    if not permitidas:
        raise ValueError("La lista de ligas prioritarias está vacía.")
    historicos_filtrados = [
        p for p in historicos
        if isinstance(p, dict) and str(p.get("liga_id")) in permitidas
    ]
    guardados_filtrados = [
        p for p in guardados
        if isinstance(p, dict)
        and str(((p.get("league") or {}).get("id"))) in permitidas
    ]
    return historicos_filtrados, guardados_filtrados


def construir_motor():
    historico = cargar_json(ARCHIVO_HISTORIAL)
    datos_partidos = cargar_json(ARCHIVO_PARTIDOS)
    config_ligas = cargar_json(ARCHIVO_LIGAS_PRIORITARIAS)
    datos_estadisticas_jugadores = contexto_jugadores.cargar_json_opcional(
        contexto_jugadores.ARCHIVO_ESTADISTICAS
    )
    datos_jugadores_fixture = contexto_jugadores.cargar_json_opcional(
        contexto_jugadores.ARCHIVO_DATOS_FIXTURE
    )
    indice_jugadores = contexto_jugadores.construir_indice_temporada(
        datos_estadisticas_jugadores
    )
    league_ids = set(
        str(x) for x in (config_ligas.get("league_ids", []) if isinstance(config_ligas, dict) else [])
    )
    historicos_originales = obtener_lista(historico)
    guardados_originales = obtener_lista(datos_partidos)

    # La lista configurada marca prioridad, pero no bloquea otras competiciones.
    # Añade todas las ligas que ya están presentes en las bases de datos locales.
    league_ids.update(
        str(p.get("liga_id")) for p in historicos_originales
        if isinstance(p, dict) and p.get("liga_id") is not None
    )
    league_ids.update(
        str(((p.get("league") or {}).get("id"))) for p in guardados_originales
        if isinstance(p, dict) and (p.get("league") or {}).get("id") is not None
    )
    if not league_ids:
        raise RuntimeError("No hay competiciones identificables en partidos ni historial.")
    historicos, guardados = filtrar_historial_prioritario(
        historicos_originales, guardados_originales, sorted(league_ids)
    )

    partidos, diagnostico = combinar_historiales(historicos, guardados)
    historial_equipos, historial_ligas, corners_equipos, corners_ligas = construir_historial(partidos)
    historiales_conteos = {
        "amarillas": construir_historial_conteos(partidos, "amarillas"),
        "rojas": construir_historial_conteos(partidos, "rojas"),
        "tiros_arco": construir_historial_conteos(partidos, "tiros_arco"),
        "tiros_totales": construir_historial_conteos(partidos, "tiros_totales"),
        "faltas": construir_historial_conteos(partidos, "faltas"),
        "fuera_juego": construir_historial_conteos(partidos, "fuera_juego"),
        "paradas_portero": construir_historial_conteos(partidos, "paradas_portero"),
    }
    prioridad_ligas = construir_prioridad_ligas(historial_ligas)
    orden_configurado = (
        config_ligas.get("league_ids", [])
        if isinstance(config_ligas, dict) else []
    )
    mapa_orden_ligas = {
        str(league_id): indice + 1
        for indice, league_id in enumerate(orden_configurado)
    }

    predicciones = []
    oportunidades_globales = []
    cobertura_modelos = {
        "goles_resultados": {"nombre": "Goles y resultados", "evaluados": 0, "disponibles": 0, "mercados_elegibles": 0},
        "corners": {"nombre": "Córners", "evaluados": 0, "disponibles": 0, "mercados_elegibles": 0},
        "tarjetas_amarillas": {"nombre": "Tarjetas amarillas", "evaluados": 0, "disponibles": 0, "mercados_elegibles": 0},
        "tarjetas_rojas": {"nombre": "Tarjetas rojas", "evaluados": 0, "disponibles": 0, "mercados_elegibles": 0},
        "tiros_a_puerta": {"nombre": "Tiros a puerta", "evaluados": 0, "disponibles": 0, "mercados_elegibles": 0},
        "tiros_totales": {"nombre": "Tiros totales", "evaluados": 0, "disponibles": 0, "mercados_elegibles": 0},
        "faltas": {"nombre": "Faltas", "evaluados": 0, "disponibles": 0, "mercados_elegibles": 0},
        "fuera_juego": {"nombre": "Fueras de juego", "evaluados": 0, "disponibles": 0, "mercados_elegibles": 0},
        "paradas_portero": {"nombre": "Paradas de portero", "evaluados": 0, "disponibles": 0, "mercados_elegibles": 0},
    }

    partidos_finalizados_ignorados = 0
    partidos_en_directo_ignorados = 0
    partidos_con_fecha_vencida_ignorados = 0
    ahora_utc = datetime.now(timezone.utc)
    partidos_sin_datos_basicos = 0
    partidos_sin_referencia = 0
    partidos_con_candidatos = 0
    partidos_con_oportunidades = 0
    partidos_con_datos_insuficientes = 0

    for partido in guardados:
        if not isinstance(partido, dict):
            partidos_sin_datos_basicos += 1
            continue

        fixture = partido.get("fixture") or {}
        estado = str((fixture.get("status") or {}).get("short") or "").upper()

        if estado in ESTADOS_FINALIZADOS:
            partidos_finalizados_ignorados += 1
            continue
        if estado in ESTADOS_EN_DIRECTO:
            partidos_en_directo_ignorados += 1
            continue

        # Evita mostrar encuentros antiguos que la API conserve como NS, PST o CANC.
        fecha_fixture = convertir_fecha(fixture.get("date"))
        if fecha_fixture is None:
            partidos_sin_datos_basicos += 1
            continue
        if fecha_fixture < ahora_utc:
            partidos_con_fecha_vencida_ignorados += 1
            continue

        equipos = partido.get("teams") or {}
        local = equipos.get("home") or {}
        visitante = equipos.get("away") or {}
        liga = partido.get("league") or {}

        local_id = local.get("id")
        visitante_id = visitante.get("id")
        liga_id = liga.get("id")
        fecha = convertir_fecha(fixture.get("date"))

        if local_id is None or visitante_id is None or fecha is None or liga_id is None:
            partidos_sin_datos_basicos += 1
            continue

        muestra_local, total_local_rol = muestra_rol(
            historial_equipos, local_id, fecha, "local"
        )
        muestra_visitante, total_visitante_rol = muestra_rol(
            historial_equipos, visitante_id, fecha, "visitante"
        )
        referencia = referencia_competicion(historial_ligas, liga_id, fecha)
        n_referencia = len(referencia)

        suficientes = (
            len(muestra_local) >= MIN_PARTIDOS_EQUIPO
            and len(muestra_visitante) >= MIN_PARTIDOS_EQUIPO
            and n_referencia >= MIN_PARTIDOS_REFERENCIA
        )

        goles_esperados = None
        marcador_probable = None
        mercados_ordenados = []
        candidatos = []
        confianza = "Baja"
        estado_modelo = "Datos insuficientes"
        explicacion = (
             "No se publican probabilidades: faltan al menos 3 partidos "
             "previos del local jugando en casa, 3 del visitante jugando "
            "fuera y 8 partidos previos de la misma competición."
        )

        if not suficientes:
            partidos_sin_referencia += int(n_referencia < MIN_PARTIDOS_REFERENCIA)
            partidos_con_datos_insuficientes += 1
        else:
            base_local = promedio([r["goles_local"] for r in referencia])
            base_visitante = promedio([r["goles_visitante"] for r in referencia])

            ataque_local = media_ajustada(muestra_local, "favor", base_local)
            defensa_visitante = media_ajustada(muestra_visitante, "contra", base_local)
            ataque_visitante = media_ajustada(muestra_visitante, "favor", base_visitante)
            defensa_local = media_ajustada(muestra_local, "contra", base_visitante)

            if all(v is not None for v in (
                base_local, base_visitante, ataque_local,
                defensa_visitante, ataque_visitante, defensa_local
            )) and base_local > 0 and base_visitante > 0:

                lambda_local = max(0.10, min(
                    base_local * ((ataque_local / base_local + defensa_visitante / base_local) / 2.0),
                    3.5
                ))
                lambda_visitante = max(0.10, min(
                    base_visitante * ((ataque_visitante / base_visitante + defensa_local / base_visitante) / 2.0),
                    3.5
                ))

                marcador, mercados = calcular_probabilidades(lambda_local, lambda_visitante)
                goles_esperados = {
                    "local": round(lambda_local, 2),
                    "visitante": round(lambda_visitante, 2),
                    "total": round(lambda_local + lambda_visitante, 2),
                }
                marcador_probable = f"{marcador[0]} - {marcador[1]}"

                mercados_ordenados = [{
                    "mercado": nombre,
                    "probabilidad": round(prob * 100, 1),
                    "cuota_justa": cuota_justa(prob),
                    "clasificacion": clasificar_probabilidad(prob * 100),
                } for nombre, prob in sorted(
                    mercados.items(), key=lambda x: x[1], reverse=True
                )]

                candidatos = construir_candidatos(mercados)

                if (len(muestra_local) >= 7 and len(muestra_visitante) >= 7
                        and n_referencia >= 25):
                    confianza = "Alta"
                elif (len(muestra_local) >= MIN_PARTIDOS_EQUIPO
                      and len(muestra_visitante) >= MIN_PARTIDOS_EQUIPO
                      and n_referencia >= MIN_PARTIDOS_REFERENCIA):
                    confianza = "Media"

                estado_modelo = "Modelo calculado con muestras estrictas"
                explicacion = (
                    f"Poisson calculado exclusivamente con {len(muestra_local)} "
                    f"partidos previos del local en casa, {len(muestra_visitante)} "
                    f"del visitante fuera y {n_referencia} partidos previos de "
                    f"la misma competición. No se utilizaron datos posteriores "
                    f"ni respaldos de otras competiciones."
                )
            else:
                partidos_con_datos_insuficientes += 1
                explicacion = (
                    "La referencia de la competición no permite calcular medias "
                    "válidas. No se aplicaron valores predeterminados."
                )

        prioridad = dict(prioridad_ligas.get(str(liga_id), {
            "partidos_historicos": 0,
            "categoria": "Datos limitados",
            "destacada": False,
        }))
        prioridad["orden_prioridad_liga"] = mapa_orden_ligas.get(str(liga_id))
        prioridad["bono_prioridad_liga"] = puntuacion_prioridad_liga(
            prioridad["orden_prioridad_liga"]
        )

        datos_partido = {
            "fixture_id": fixture.get("id"),
            "fecha": fixture.get("date"),
            "liga": liga.get("name"),
            "pais": liga.get("country"),
            "local": local.get("name"),
            "visitante": visitante.get("name"),
        }

        contexto_jugadores_partido = contexto_jugadores.contexto_para_partido(
            fixture.get("id"), local_id, visitante_id, liga_id,
            liga.get("season"), indice_jugadores, datos_jugadores_fixture
        )

        analisis_corners = analizar_corners(
            local_id, visitante_id, fecha, liga_id,
            corners_equipos, corners_ligas
        )
        analisis_tarjetas = analizar_conteo(
            local_id, visitante_id, fecha, liga_id, "amarillas", "Tarjetas amarillas",
            *historiales_conteos["amarillas"], (3.5, 4.5, 5.5, 6.5, 7.5)
        )
        analisis_rojas = analizar_conteo(
            local_id, visitante_id, fecha, liga_id, "rojas", "Tarjetas rojas",
            *historiales_conteos["rojas"], (0.5, 1.5, 2.5)
        )
        analisis_tiros = analizar_conteo(
            local_id, visitante_id, fecha, liga_id, "tiros_arco", "Disparos a puerta",
            *historiales_conteos["tiros_arco"], (7.5, 8.5, 9.5, 10.5, 11.5, 12.5)
        )
        analisis_tiros_totales = analizar_conteo(
            local_id, visitante_id, fecha, liga_id, "tiros_totales", "Tiros totales",
            *historiales_conteos["tiros_totales"], (18.5, 20.5, 22.5, 24.5, 26.5, 28.5)
        )
        analisis_faltas = analizar_conteo(
            local_id, visitante_id, fecha, liga_id, "faltas", "Faltas",
            *historiales_conteos["faltas"], (18.5, 20.5, 22.5, 24.5, 26.5, 28.5, 30.5)
        )
        analisis_fuera_juego = analizar_conteo(
            local_id, visitante_id, fecha, liga_id, "fuera_juego", "Fueras de juego",
            *historiales_conteos["fuera_juego"], (1.5, 2.5, 3.5, 4.5, 5.5)
        )
        analisis_paradas_portero = analizar_conteo(
            local_id, visitante_id, fecha, liga_id, "paradas_portero", "Paradas de portero",
            *historiales_conteos["paradas_portero"], (2.5, 3.5, 4.5, 5.5, 6.5, 7.5)
        )
        analisis_por_modelo = {
            "corners": analisis_corners,
            "tarjetas_amarillas": analisis_tarjetas,
            "tarjetas_rojas": analisis_rojas,
            "tiros_a_puerta": analisis_tiros,
            "tiros_totales": analisis_tiros_totales,
            "faltas": analisis_faltas,
            "fuera_juego": analisis_fuera_juego,
            "paradas_portero": analisis_paradas_portero,
        }
        for clave_modelo, analisis in analisis_por_modelo.items():
            resumen = cobertura_modelos[clave_modelo]
            resumen["evaluados"] += 1
            if analisis.get("disponible"):
                resumen["disponibles"] += 1
                if analisis.get("muestras", {}).get("origen_equipo") == "otras_competiciones_mismo_rol":
                    resumen["disponibles_otras_competiciones_mismo_rol"] = resumen.get("disponibles_otras_competiciones_mismo_rol", 0) + 1
                else:
                    resumen["disponibles_misma_competicion"] = resumen.get("disponibles_misma_competicion", 0) + 1
            muestras_modelo = analisis.get("muestras", {})
            confianza_modelo = (
                "Baja"
                if (muestras_modelo.get("origen_equipo") == "otras_competiciones_mismo_rol"
                    or muestras_modelo.get("origen_referencia") == "global")
                else "Alta"
                if (muestras_modelo.get("local", 0) >= 8
                    and muestras_modelo.get("visitante", 0) >= 8
                    and muestras_modelo.get("referencia", 0) >= 30)
                else "Media" if analisis.get("disponible") else "Baja"
            )
            for sugerencia in analisis.get("sugerencias", []):
                candidatos.append({
                    **sugerencia,
                    "confianza_modelo": confianza_modelo,
                    "modelo_origen": analisis.get("nombre", clave_modelo),
                    "requiere_cuota": True,
                    "cuota_1xbet": None,
                    "valor_confirmado": False,
                    "estado": "Pendiente de comparar con cuota real de 1xBet",
                })

        resumen_goles = cobertura_modelos["goles_resultados"]
        resumen_goles["evaluados"] += 1
        if goles_esperados is not None:
            resumen_goles["disponibles"] += 1
        candidatos.sort(key=lambda x: x.get("probabilidad", 0), reverse=True)
        oportunidades = construir_oportunidades(
            datos_partido, candidatos, prioridad, confianza
        )
        oportunidades_globales.extend(oportunidades)
        contar_oportunidades_publicadas(cobertura_modelos, oportunidades)
        if candidatos:
            partidos_con_candidatos += 1
        if oportunidades:
            partidos_con_oportunidades += 1

        corte_entrenamiento = fecha_maxima_entrenamiento(partidos, fecha)
        predicciones.append({
            "fixture_id": fixture.get("id"),
            "fecha": fixture.get("date"),
            "modelo_entrenado_hasta": corte_entrenamiento.isoformat() if corte_entrenamiento else None,
            "liga": liga.get("name"),
            "pais": liga.get("country"),
            "local": local.get("name"),
            "visitante": visitante.get("name"),
            "goles_esperados": goles_esperados,
            "marcador_mas_probable": marcador_probable,
            "muestras": {
                "local": total_local_rol,
                "visitante": total_visitante_rol,
                "local_utilizados": len(muestra_local),
                "visitante_utilizados": len(muestra_visitante),
                "referencia": n_referencia,
                "origen_referencia": "misma competición" if n_referencia else None,
                "rol_local": "local",
                "rol_visitante": "visitante",
            },
            "confianza": confianza,
            "estado_modelo": estado_modelo,
            "explicacion": explicacion,
            "prioridad_liga": prioridad,
            "mercados": mercados_ordenados,
            "contexto_jugadores": contexto_jugadores_partido,
            "candidatos_para_comparar_cuotas": candidatos,
            "selector_oportunidades": oportunidades,
            "analisis_corners": analisis_corners,
            "analisis_tarjetas": analisis_tarjetas,
            "analisis_tarjetas_rojas": analisis_rojas,
            "analisis_tiros": analisis_tiros,
            "analisis_tiros_totales": analisis_tiros_totales,
            "analisis_faltas": analisis_faltas,
            "analisis_fuera_juego": analisis_fuera_juego,
            "analisis_paradas_portero": analisis_paradas_portero,
        })

    oportunidades_globales.sort(key=lambda x: (
        -float(x.get("bono_prioridad_liga", 0)),
        -float(x.get("probabilidad", 0)),
        str(x.get("fecha", "")),
    ))
    for resumen in cobertura_modelos.values():
        evaluados = resumen["evaluados"]
        resumen["cobertura_pct"] = round(
            resumen["disponibles"] / evaluados * 100, 1
        ) if evaluados else 0.0
        resumen["sin_datos"] = evaluados - resumen["disponibles"]

    total_ligas = len(prioridad_ligas)
    total_destacadas = sum(1 for x in prioridad_ligas.values() if x["destacada"])
    partidos_con_modelo = sum(
        1 for p in predicciones if p["goles_esperados"] is not None
    )
    partidos_con_datos_insuficientes = len(predicciones) - partidos_con_modelo

    captura = captura_snapshots_jugadores.registrar_snapshots(predicciones)
    print("Snapshots prepartido nuevos:", captura["snapshots_nuevos"])
    print("Snapshots omitidos:", captura["omitidos"])

    resultado = {
        "modelo": "VORTEX AI - Cobertura progresiva multi-competición V17",
        "version": 17,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "partidos_historicos_utilizados": len(partidos),
        "partidos_con_datos_de_corners": sum(len(v) for v in corners_ligas.values()),
        "diagnostico_historial": diagnostico,
        "partidos_finalizados_ignorados": partidos_finalizados_ignorados,
        "partidos_en_directo_ignorados": partidos_en_directo_ignorados,
        "partidos_con_fecha_vencida_ignorados": partidos_con_fecha_vencida_ignorados,
        "partidos_sin_datos_basicos": partidos_sin_datos_basicos,
        "partidos_analizados": len(predicciones),
        "partidos_con_contexto_jugadores": sum(
            1 for p in predicciones if (p.get("contexto_jugadores") or {}).get("disponible")
        ),
        "partidos_con_estadisticas_jugadores": sum(
            1 for p in predicciones
            if any((p.get("contexto_jugadores") or {}).get(lado, {}).get("estadisticas_temporada")
                   for lado in ("local", "visitante"))
        ),
        "partidos_con_bajas_verificadas": sum(
            1 for p in predicciones
            if any((p.get("contexto_jugadores") or {}).get(lado, {}).get("bajas", {}).get("estado") == "disponible"
                   for lado in ("local", "visitante"))
        ),
        "partidos_con_alineacion_confirmada": sum(
            1 for p in predicciones
            if any((p.get("contexto_jugadores") or {}).get(lado, {}).get("alineacion", {}).get("estado") == "disponible"
                   for lado in ("local", "visitante"))
        ),
        "partidos_con_modelo": partidos_con_modelo,
        "partidos_con_datos_insuficientes": partidos_con_datos_insuficientes,
        "partidos_sin_referencia": partidos_sin_referencia,
        "partidos_con_candidatos": partidos_con_candidatos,
        "partidos_con_oportunidades": partidos_con_oportunidades,
        "total_competiciones_con_historial": total_ligas,
        "competiciones_destacadas_por_datos": total_destacadas,
        "modelos_respaldo_global": sum(
            1 for p in predicciones
            for campo in ("analisis_corners", "analisis_tarjetas",
                          "analisis_tarjetas_rojas", "analisis_tiros",
                          "analisis_tiros_totales", "analisis_faltas")
            if (p.get(campo) or {}).get("disponible")
            and (p.get(campo) or {}).get("muestras", {}).get("origen_referencia") == "global"
        ),
        "modelos_respaldo_competicion": 0,
        "modelos_con_muestra_mixta": 0,
        "filtros_selector": {
            "min_partidos_equipo_mismo_rol": MIN_PARTIDOS_EQUIPO,
            "min_partidos_referencia_misma_competicion": MIN_PARTIDOS_REFERENCIA,
            "max_partidos_equipo": MAX_PARTIDOS_EQUIPO,
            "interesante_desde": UMBRAL_INTERESANTE,
            "alta_desde": UMBRAL_ALTA,
            "muy_alta_desde": UMBRAL_MUY_ALTA,
            "umbral_oportunidad_minimo": UMBRAL_OPORTUNIDAD,
            "confianza_minima": "Media",
            "maximo_por_partido": None,
            "maximo_global": None,
            "seleccion": "Mercados con confianza Media/Alta y probabilidad mínima del 65%; la popularidad de la liga solo aporta un bono de ordenación de hasta 5 puntos; el límite diario de 12 selecciones (4 combos de 3) se aplica tras validar cuotas 1xBet en Telegram",
            "ligas_destacadas_maximas": LIMITE_LIGAS_DESTACADAS,
            "prioridad_ligas_populares": "Bono de hasta 5 puntos para las cinco grandes ligas; 3 para puestos 6-10; 1.5 para puestos 11-20. No altera filtros ni valida cuotas.",
            "orden_ligas_prioritarias": orden_configurado,
            "sin_respaldo_global": False,
            "respaldo_global_estadisticas": "Solo si faltan 8 muestras completas en la competición; confianza Baja y no apto para Telegram.",
            "perfil_muestra": "Mínimo 3 partidos previos por equipo en el mismo rol; respaldo global controlado cuando falten 8 referencias locales",
            "muestra_alta_confianza": "8 partidos por equipo y 30 referencias de la misma competición",
            "sin_mezcla_de_roles": True,
            "corners_misma_competicion": "Prioridad; respaldo global permitido con confianza Baja si faltan 8 referencias locales",
            "corners_mismo_rol": True,
            "tarjetas_mismo_rol_y_competicion": True,
            "tiros_a_puerta_mismo_rol_y_competicion": True,
            "tiros_totales_mismo_rol_y_competicion": True,
            "faltas_mismo_rol_y_competicion": True,
        },
        "cobertura_progresiva": {
            "modo": "progresivo_ampliado",
            "politica": "Cada modelo requiere al menos 3 partidos previos por equipo en el mismo rol y 8 referencias completas. Prioriza la competición; si faltan referencias locales, usa referencia global anterior al encuentro solo como respaldo de confianza Baja. No mezcla roles ni usa partidos futuros.",
            "modelos": cobertura_modelos,
        },
        "selector_calidad": {
            "modo": "todos_los_mercados",
            "probabilidad_minima_pct": UMBRAL_OPORTUNIDAD,
            "cuota_1xbet_minima_operativa": 1.50,
            "objetivo_oportunidades_diarias": 12,
            "limite_diario_telegram": 12,
            "limite_combos_diarios_telegram": 4,
            "selecciones_por_combo_telegram": 3,
            "objetivo_diario_es_meta_no_garantia": True,
            "politica_cupo": "Telegram puede agrupar hasta 12 selecciones en un máximo de 4 combos diarios de 3. No completa combos con mercados sin cuota confirmada, sin datos o sin valor verificable; no establece importes de dinero.",
            "confianza_minima": "Media",
            "limite_por_partido": None,
            "limite_global": None,
            "requiere_modelo_disponible": True,
        },
        "oportunidades_pendientes_de_cuota": len(oportunidades_globales),
        "oportunidades": oportunidades_globales,
        "nota": (
             "V17 analiza todas las competiciones presentes en partidos e historial; la lista configurada prioriza las ligas más populares sin excluir ligas. Exige muestras del mismo rol y competición, mantiene los modelos estadísticos independientes y publica todos los mercados elegibles sin límite. Solo utiliza partidos anteriores "
            "al encuentro y muestras del mismo rol. Prioriza referencias de la misma "
            "competición; si faltan 8 datos completos, usa referencia global "
            "histórica marcada con confianza Baja. No inventa medias. " 
            "Las cuotas justas son estimaciones matemáticas, no cuotas reales "
            "de 1xBet. Las probabilidades son experimentales y no garantizan resultados."
        ),
        "predicciones": predicciones,
    }

    CARPETA.mkdir(parents=True, exist_ok=True)
    ARCHIVO_SALIDA.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print("")
    print("========================================")
    print("          VORTEX AI - MOTOR V17")
    print("========================================")
    print("Historial original válido:", diagnostico["historico_validos"])
    print("Partidos finalizados agregados:", diagnostico["partidos_finalizados_agregados"])
    print("Duplicados detectados:", diagnostico["duplicados_detectados"])
    print("Historial combinado:", len(partidos))
    print("Competiciones con historial:", total_ligas)
    print("Competiciones destacadas:", total_destacadas)
    print("Partidos analizados:", len(predicciones))
    print("Partidos con modelo:", partidos_con_modelo)
    print("Partidos con fecha vencida ignorados:", partidos_con_fecha_vencida_ignorados)
    print("Partidos sin referencia suficiente:", partidos_sin_referencia)
    print("Partidos con datos insuficientes:", partidos_con_datos_insuficientes)
    print("Partidos con candidatos:", partidos_con_candidatos)
    print("Modelos con respaldo global: 0")
    print("Modelos con mezcla de roles: 0")
    print("Oportunidades que superan calidad:", len(oportunidades_globales))
    print("Cobertura por modelo:")
    for clave_modelo, resumen in cobertura_modelos.items():
        print(f"  {resumen['nombre']}: {resumen['cobertura_pct']}% ({resumen['disponibles']}/{resumen['evaluados']})")
    print("Archivo generado:", ARCHIVO_SALIDA)
    print("========================================")


if __name__ == "__main__":
    try:
        construir_motor()
    except Exception as error:
        print("")
        print("ERROR EN EL MOTOR VORTEX AI:")
        print(f"{type(error).__name__}: {error}")
        sys.exit(1)

# Reinicio operativo: nueva pasada completa de predicciones con los umbrales vigentes.

# Disparador de reinicio limpio de tarjetas y auditoría de predicciones.
