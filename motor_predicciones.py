
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
VORTEX AI - MOTOR DE PREDICCIONES V6

- Combina el historial existente con partidos finalizados guardados.
- Elimina duplicados por fixture_id.
- No realiza llamadas a API-Football.
- No utiliza resultados posteriores al partido analizado.
- Calcula probabilidades individuales mediante Poisson.
- Analiza córners solamente cuando existen estadísticas verificables.
- Clasifica oportunidades sin inventar cuotas Betano.
"""

import json
import math
import sys

from pathlib import Path
from datetime import datetime, timezone


# ==========================================================
# CONFIGURACIÓN
# ==========================================================

CARPETA = Path("datos")

ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"
ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_SALIDA = CARPETA / "predicciones.json"

VERSION = 6

MAX_PARTIDOS_EQUIPO = 10
MIN_PARTIDOS_EQUIPO = 5
MIN_PARTIDOS_REFERENCIA = 15

MIN_PARTIDOS_CORNERS_EQUIPO = 5
MIN_PARTIDOS_CORNERS_GLOBAL = 15

FUERZA_AJUSTE = 4

UMBRAL_INTERESANTE = 70.0
UMBRAL_ALTA = 78.0
UMBRAL_MUY_ALTA = 85.0

LIMITE_LIGAS_DESTACADAS = 50

ESTADOS_FINALIZADOS = {
    "FT",
    "AET",
    "PEN",
}

ESTADOS_EN_DIRECTO = {
    "1H", "HT", "2H", "ET", "BT",
    "P", "LIVE", "INT", "SUSP",
    "SUSPENDED", "BREAK",
}


# ==========================================================
# ARCHIVOS Y CONVERSIONES
# ==========================================================

def cargar_json(ruta):
    if not ruta.exists():
        raise FileNotFoundError(
            f"No existe el archivo: {ruta}"
        )

    with ruta.open("r", encoding="utf-8") as archivo:
        return json.load(archivo)


def convertir_fecha(fecha):
    if not fecha:
        return None

    try:
        resultado = datetime.fromisoformat(
            str(fecha).replace("Z", "+00:00")
        )

        if resultado.tzinfo is None:
            resultado = resultado.replace(
                tzinfo=timezone.utc
            )

        return resultado.astimezone(timezone.utc)

    except (ValueError, TypeError):
        return None


def numero(valor):
    if valor is None or isinstance(valor, bool):
        return None

    try:
        valor = float(valor)

        if not math.isfinite(valor) or valor < 0:
            return None

        return valor

    except (TypeError, ValueError):
        return None


def promedio(valores):
    validos = [
        numero(valor)
        for valor in valores
    ]

    validos = [
        valor
        for valor in validos
        if valor is not None
    ]

    if not validos:
        return 0.0

    return sum(validos) / len(validos)


def clasificar_probabilidad(probabilidad):
    if probabilidad is None:
        return "Sin datos"

    if probabilidad >= UMBRAL_MUY_ALTA:
        return "Muy alta"

    if probabilidad >= UMBRAL_ALTA:
        return "Alta"

    if probabilidad >= UMBRAL_INTERESANTE:
        return "Interesante"

    return "No destacada"


def cuota_justa(probabilidad):
    if probabilidad is None or probabilidad <= 0:
        return None

    return round(1 / probabilidad, 2)


# ==========================================================
# NORMALIZACIÓN DE PARTIDOS
# ==========================================================

def normalizar_partido_historico(partido):
    """
    Formato de historico_resultados.json.
    """

    if not isinstance(partido, dict):
        return None

    fecha = convertir_fecha(
        partido.get("fecha")
    )

    goles_local = numero(
        partido.get("goles_local")
    )

    goles_visitante = numero(
        partido.get("goles_visitante")
    )

    local_id = partido.get("local_id")
    visitante_id = partido.get("visitante_id")

    if (
        fecha is None
        or goles_local is None
        or goles_visitante is None
        or local_id is None
        or visitante_id is None
    ):
        return None

    if str(local_id) == str(visitante_id):
        return None

    estadisticas = partido.get("estadisticas")

    return {
        "fixture_id": partido.get("fixture_id"),
        "fecha": fecha,
        "liga_id": partido.get("liga_id"),
        "local_id": str(local_id),
        "visitante_id": str(visitante_id),
        "local": partido.get("local"),
        "visitante": partido.get("visitante"),
        "goles_local": goles_local,
        "goles_visitante": goles_visitante,
        "estadisticas": estadisticas,
        "origen": "historico_resultados",
    }


def normalizar_partido_api(partido):
    """
    Convierte el formato de partidos.json
    al formato interno del motor.

    Solo incorpora partidos finalizados.
    """

    if not isinstance(partido, dict):
        return None

    fixture = partido.get("fixture") or {}
    liga = partido.get("league") or {}
    equipos = partido.get("teams") or {}
    goles = partido.get("goals") or {}

    estado = (
        (fixture.get("status") or {}).get("short")
        or ""
    ).upper()

    if estado not in ESTADOS_FINALIZADOS:
        return None

    fecha = convertir_fecha(
        fixture.get("date")
    )

    local = equipos.get("home") or {}
    visitante = equipos.get("away") or {}

    local_id = local.get("id")
    visitante_id = visitante.get("id")

    goles_local = numero(
        goles.get("home")
    )

    goles_visitante = numero(
        goles.get("away")
    )

    if (
        fecha is None
        or local_id is None
        or visitante_id is None
        or goles_local is None
        or goles_visitante is None
    ):
        return None

    if str(local_id) == str(visitante_id):
        return None

    return {
        "fixture_id": fixture.get("id"),
        "fecha": fecha,
        "liga_id": liga.get("id"),
        "local_id": str(local_id),
        "visitante_id": str(visitante_id),
        "local": local.get("name"),
        "visitante": visitante.get("name"),
        "goles_local": goles_local,
        "goles_visitante": goles_visitante,
        "estadisticas": None,
        "origen": "partidos_finalizados",
    }


# ==========================================================
# COMBINAR HISTORIALES SIN DUPLICADOS
# ==========================================================

def combinar_historiales(
    partidos_historicos,
    partidos_guardados
):
    """
    Prioriza el historial acumulado porque puede contener
    estadísticas detalladas.

    Los partidos finalizados de partidos.json completan
    los resultados que todavía no estén en el historial.
    """

    combinados = {}
    sin_id = []

    descartados_historico = 0
    descartados_partidos = 0

    for partido in partidos_historicos:

        normalizado = normalizar_partido_historico(
            partido
        )

        if normalizado is None:
            descartados_historico += 1
            continue

        fixture_id = normalizado.get("fixture_id")

        if fixture_id is None:
            sin_id.append(normalizado)
            continue

        clave = str(fixture_id)

        combinados[clave] = normalizado

    nuevos_agregados = 0
    duplicados = 0

    for partido in partidos_guardados:

        normalizado = normalizar_partido_api(
            partido
        )

        if normalizado is None:
            descartados_partidos += 1
            continue

        fixture_id = normalizado.get("fixture_id")

        if fixture_id is None:
            sin_id.append(normalizado)
            continue

        clave = str(fixture_id)

        if clave in combinados:
            duplicados += 1

            # Conserva los datos estadísticos del historial.
            continue

        combinados[clave] = normalizado
        nuevos_agregados += 1

    # Los registros sin fixture_id no se pueden deduplicar
    # con seguridad. Se conservan por separado.
    resultado = list(combinados.values()) + sin_id

    resultado.sort(
        key=lambda partido: partido["fecha"]
    )

    estadisticas = {
        "historico_validos": len(partidos_historicos)
        - descartados_historico,

        "partidos_finalizados_agregados": nuevos_agregados,

        "duplicados_detectados": duplicados,

        "registros_sin_fixture_id": len(sin_id),

        "descartados_historico": descartados_historico,

        "descartados_partidos": descartados_partidos,

        "total_combinado": len(resultado),
    }

    return resultado, estadisticas


# ==========================================================
# MODELO POISSON
# ==========================================================

def poisson(media, max_valor=20):
    media = max(0.001, float(media))

    probabilidades = [
        math.exp(-media)
    ]

    for k in range(1, max_valor + 1):

        siguiente = (
            probabilidades[-1] * media / k
        )

        probabilidades.append(siguiente)

    suma = sum(probabilidades)

    probabilidades[-1] += max(
        0.0,
        1.0 - suma
    )

    return probabilidades


def calcular_over_under(media, linea):
    distribucion = poisson(
        media,
        max(20, int(linea) + 10)
    )

    limite = int(linea)

    prob_under = sum(
        distribucion[:limite + 1]
    )

    prob_over = max(
        0.0,
        1.0 - prob_under
    )

    return prob_over, prob_under


def calcular_probabilidades(
    lambda_local,
    lambda_visitante
):
    local = poisson(lambda_local)
    visitante = poisson(lambda_visitante)

    victoria_local = 0.0
    empate = 0.0
    victoria_visitante = 0.0
    ambos_marcan = 0.0

    totales = [0.0] * 41

    marcador = (0, 0)
    prob_marcador = -1.0

    for goles_local, p_local in enumerate(local):

        for goles_visitante, p_visitante in enumerate(visitante):

            prob = p_local * p_visitante

            if goles_local > goles_visitante:
                victoria_local += prob

            elif goles_local == goles_visitante:
                empate += prob

            else:
                victoria_visitante += prob

            if goles_local > 0 and goles_visitante > 0:
                ambos_marcan += prob

            totales[
                min(goles_local + goles_visitante, 40)
            ] += prob

            if prob > prob_marcador:
                prob_marcador = prob

                marcador = (
                    goles_local,
                    goles_visitante
                )

    def mas(linea):
        return sum(
            totales[int(linea) + 1:]
        )

    mercados = {
        "Victoria local": victoria_local,
        "Empate": empate,
        "Victoria visitante": victoria_visitante,

        "Doble oportunidad 1X":
            victoria_local + empate,

        "Doble oportunidad X2":
            empate + victoria_visitante,

        "Doble oportunidad 12":
            victoria_local + victoria_visitante,

        "Más de 1.5 goles": mas(1),
        "Menos de 1.5 goles": 1 - mas(1),

        "Más de 2.5 goles": mas(2),
        "Menos de 2.5 goles": 1 - mas(2),

        "Más de 3.5 goles": mas(3),
        "Menos de 3.5 goles": 1 - mas(3),

        "Ambos marcan: Sí": ambos_marcan,
        "Ambos marcan: No": 1 - ambos_marcan,
    }

    return marcador, mercados


# ==========================================================
# CONSTRUCCIÓN DEL HISTORIAL DE EQUIPOS
# ==========================================================

def extraer_corners(partido):
    estadisticas = partido.get("estadisticas")

    if not isinstance(estadisticas, dict):
        return None, None

    local = estadisticas.get("local") or {}
    visitante = estadisticas.get("visitante") or {}

    if not isinstance(local, dict):
        return None, None

    if not isinstance(visitante, dict):
        return None, None

    corners_local = numero(
        local.get("corners")
    )

    corners_visitante = numero(
        visitante.get("corners")
    )

    if (
        corners_local is None
        or corners_visitante is None
    ):
        return None, None

    # Algunos recolectores guardan ceros como marcador
    # cuando no pudieron obtener estadísticas.
    # Si todos los indicadores están en cero en ambos
    # equipos, no los consideramos una muestra verificable.
    campos = [
        "corners",
        "amarillas",
        "rojas",
        "tiros_arco",
        "tiros_totales",
    ]

    valores = []

    for equipo in (local, visitante):
        for campo in campos:
            valor = numero(equipo.get(campo))

            if valor is not None:
                valores.append(valor)

    if valores and all(valor == 0 for valor in valores):
        return None, None

    return corners_local, corners_visitante


def construir_historial(partidos):
    historial_equipos = {}
    historial_ligas = {}
    historial_global = []

    historial_corners_equipos = {}
    historial_corners_global = []

    for partido in partidos:

        fecha = partido["fecha"]

        goles_local = partido["goles_local"]
        goles_visitante = partido["goles_visitante"]

        local_id = partido["local_id"]
        visitante_id = partido["visitante_id"]

        liga_id = partido.get("liga_id")

        registro_base = {
            "fecha": fecha,
            "goles_local": goles_local,
            "goles_visitante": goles_visitante,
        }

        historial_global.append(registro_base)

        if liga_id is not None:

            historial_ligas.setdefault(
                str(liga_id), []
            ).append(registro_base)

        historial_equipos.setdefault(
            str(local_id), []
        ).append({
            "fecha": fecha,
            "rol": "local",
            "favor": goles_local,
            "contra": goles_visitante,
        })

        historial_equipos.setdefault(
            str(visitante_id), []
        ).append({
            "fecha": fecha,
            "rol": "visitante",
            "favor": goles_visitante,
            "contra": goles_local,
        })

        corners_local, corners_visitante = extraer_corners(
            partido
        )

        if (
            corners_local is not None
            and corners_visitante is not None
        ):

            historial_corners_global.append({
                "fecha": fecha,
                "total": corners_local + corners_visitante,
            })

            historial_corners_equipos.setdefault(
                str(local_id), []
            ).append({
                "fecha": fecha,
                "rol": "local",
                "favor": corners_local,
                "contra": corners_visitante,
            })

            historial_corners_equipos.setdefault(
                str(visitante_id), []
            ).append({
                "fecha": fecha,
                "rol": "visitante",
                "favor": corners_visitante,
                "contra": corners_local,
            })

    return (
        historial_equipos,
        historial_ligas,
        historial_global,
        historial_corners_equipos,
        historial_corners_global,
    )


# ==========================================================
# MUESTRAS ANTERIORES AL PARTIDO
# ==========================================================

def obtener_muestra(
    historial,
    equipo_id,
    fecha_partido,
    rol
):
    registros = historial.get(
        str(equipo_id), []
    )

    anteriores = [
        registro
        for registro in registros
        if registro["fecha"] < fecha_partido
    ]

    anteriores.sort(
        key=lambda registro: registro["fecha"],
        reverse=True
    )

    recientes = anteriores[:MAX_PARTIDOS_EQUIPO]

    especificos = [
        registro
        for registro in recientes
        if registro["rol"] == rol
    ]

    muestra = (
        especificos
        if len(especificos) >= 2
        else recientes
    )

    return muestra, len(anteriores)


def obtener_base(
    competicion,
    fecha_partido,
    historial_ligas,
    historial_global
):
    partidos_liga = [
        partido
        for partido in historial_ligas.get(
            str(competicion), []
        )
        if partido["fecha"] < fecha_partido
    ]

    partidos_globales = [
        partido
        for partido in historial_global
        if partido["fecha"] < fecha_partido
    ]

    if len(partidos_liga) >= 10:
        referencia = partidos_liga
        origen = "competición"

    elif len(partidos_globales) >= 30:
        referencia = partidos_globales
        origen = "global"

    else:
        referencia = partidos_globales
        origen = "referencia provisional"

    if referencia:

        base_local = promedio([
            partido["goles_local"]
            for partido in referencia
        ])

        base_visitante = promedio([
            partido["goles_visitante"]
            for partido in referencia
        ])

        base_local = max(
            0.4,
            min(base_local, 3.5)
        )

        base_visitante = max(
            0.4,
            min(base_visitante, 3.5)
        )

    else:
        base_local = 1.35
        base_visitante = 1.10

    return (
        base_local,
        base_visitante,
        len(referencia),
        origen,
    )


def media_ajustada(
    registros,
    campo,
    referencia,
):
    valores = [
        numero(registro.get(campo))
        for registro in registros
    ]

    valores = [
        valor
        for valor in valores
        if valor is not None
    ]

    if not valores:
        return referencia

    return (
        sum(valores) + FUERZA_AJUSTE * referencia
    ) / (
        len(valores) + FUERZA_AJUSTE
    )


# ==========================================================
# ANÁLISIS DE CÓRNERS
# ==========================================================

def obtener_corners_previos(
    historial,
    equipo_id,
    fecha_partido,
    rol
):
    registros = [
        registro
        for registro in historial.get(
            str(equipo_id), []
        )
        if registro["fecha"] < fecha_partido
        and registro["rol"] == rol
    ]

    registros.sort(
        key=lambda registro: registro["fecha"],
        reverse=True
    )

    return registros[:MAX_PARTIDOS_EQUIPO]


def analizar_corners(
    local_id,
    visitante_id,
    fecha_partido,
    historial_equipos,
    historial_global,
):
    resultado = {
        "disponible": False,
        "media_esperada": None,

        "muestras": {
            "local": 0,
            "visitante": 0,
            "global": 0,
        },

        "mercados": [],
        "sugerencias": [],

        "motivo": (
            "No hay suficientes estadísticas históricas "
            "verificables de córners."
        ),
    }

    global_previos = [
        registro
        for registro in historial_global
        if registro["fecha"] < fecha_partido
    ]

    muestra_local = obtener_corners_previos(
        historial_equipos,
        local_id,
        fecha_partido,
        "local",
    )

    muestra_visitante = obtener_corners_previos(
        historial_equipos,
        visitante_id,
        fecha_partido,
        "visitante",
    )

    resultado["muestras"] = {
        "local": len(muestra_local),
        "visitante": len(muestra_visitante),
        "global": len(global_previos),
    }

    if (
        len(muestra_local) < MIN_PARTIDOS_CORNERS_EQUIPO
        or len(muestra_visitante) < MIN_PARTIDOS_CORNERS_EQUIPO
        or len(global_previos) < MIN_PARTIDOS_CORNERS_GLOBAL
    ):
        return resultado

    media_global = promedio([
        registro["total"]
        for registro in global_previos
    ])

    referencia_equipo = media_global / 2

    corners_local = media_ajustada(
        muestra_local,
        "favor",
        referencia_equipo,
    )

    corners_visitante = media_ajustada(
        muestra_visitante,
        "favor",
        referencia_equipo,
    )

    media_partido = max(
        1.0,
        min(
            corners_local + corners_visitante,
            20.0
        )
    )

    resultado.update({
        "disponible": True,
        "media_esperada": round(media_partido, 2),

        "motivo": (
            "Estimación basada en estadísticas históricas "
            "verificables de ambos equipos."
        ),
    })

    for linea in [7.5, 8.5, 9.5, 10.5, 11.5]:

        p_over, p_under = calcular_over_under(
            media_partido,
            linea,
        )

        justa_over = cuota_justa(p_over)
        justa_under = cuota_justa(p_under)

        resultado["mercados"].append({
            "linea": linea,
            "prob_over": round(p_over * 100, 1),
            "prob_under": round(p_under * 100, 1),
            "cuota_justa_over": justa_over,
            "cuota_justa_under": justa_under,
        })

        if p_over * 100 >= UMBRAL_INTERESANTE:

            resultado["sugerencias"].append({
                "mercado": f"Más de {linea} córners",
                "probabilidad": round(p_over * 100, 1),
                "cuota_justa": justa_over,
                "clasificacion": clasificar_probabilidad(
                    p_over * 100
                ),
                "requiere_comparar_cuota_real": True,
            })

        if p_under * 100 >= UMBRAL_INTERESANTE:

            resultado["sugerencias"].append({
                "mercado": f"Menos de {linea} córners",
                "probabilidad": round(p_under * 100, 1),
                "cuota_justa": justa_under,
                "clasificacion": clasificar_probabilidad(
                    p_under * 100
                ),
                "requiere_comparar_cuota_real": True,
            })

    return resultado


# ==========================================================
# LIGAS DESTACADAS
# ==========================================================

def construir_prioridad_ligas(historial_ligas):

    ligas_ordenadas = sorted(
        historial_ligas.items(),
        key=lambda item: len(item[1]),
        reverse=True,
    )

    destacadas = {
        str(liga_id)
        for liga_id, registros in ligas_ordenadas[
            :LIMITE_LIGAS_DESTACADAS
        ]
        if registros
    }

    resultado = {}

    for liga_id, registros in ligas_ordenadas:

        cantidad = len(registros)

        if str(liga_id) in destacadas:
            categoria = "Destacada por volumen de datos"

        elif cantidad >= 10:
            categoria = "En observación"

        else:
            categoria = "Datos limitados"

        resultado[str(liga_id)] = {
            "partidos_historicos": cantidad,
            "categoria": categoria,
            "destacada": str(liga_id) in destacadas,
        }

    return resultado


# ==========================================================
# SELECTOR DE OPORTUNIDADES
# ==========================================================

def construir_candidatos(mercados):

    candidatos = []

    for nombre, probabilidad in mercados.items():

        porcentaje = round(
            probabilidad * 100,
            1
        )

        if porcentaje < UMBRAL_INTERESANTE:
            continue

        candidatos.append({
            "mercado": nombre,
            "probabilidad": porcentaje,
            "cuota_justa": cuota_justa(probabilidad),
            "clasificacion": clasificar_probabilidad(
                porcentaje
            ),
            "requiere_cuota": True,
            "cuota_betano": None,
            "valor_confirmado": False,
            "estado": "Pendiente de comparar con cuota Betano",
        })

    candidatos.sort(
        key=lambda item: item["probabilidad"],
        reverse=True,
    )

    return candidatos


def construir_oportunidades_partido(
    partido,
    candidatos,
    prioridad_liga,
    confianza,
):
    oportunidades = []

    if confianza == "Baja":
        return oportunidades

    for candidato in candidatos:

        if candidato["probabilidad"] < UMBRAL_ALTA:
            continue

        oportunidades.append({
            "fixture_id": partido.get("fixture_id"),
            "fecha": partido.get("fecha"),
            "liga": partido.get("liga"),
            "pais": partido.get("pais"),
            "local": partido.get("local"),
            "visitante": partido.get("visitante"),

            "mercado": candidato["mercado"],
            "probabilidad": candidato["probabilidad"],
            "cuota_justa": candidato["cuota_justa"],
            "clasificacion": candidato["clasificacion"],

            "confianza_modelo": confianza,

            "prioridad_liga": prioridad_liga.get(
                "categoria",
                "Sin clasificación",
            ),

            "cuota_betano": None,
            "valor_confirmado": False,

            "estado": (
                "Pendiente de cuota real de Betano"
            ),
        })

    return oportunidades


# ==========================================================
# MOTOR PRINCIPAL
# ==========================================================

def construir_motor():

    historico = cargar_json(
        ARCHIVO_HISTORIAL
    )

    datos_partidos = cargar_json(
        ARCHIVO_PARTIDOS
    )

    partidos_historicos = historico.get(
        "partidos", []
    )

    partidos_guardados = datos_partidos.get(
        "partidos", []
    )

    if not isinstance(partidos_historicos, list):
        raise ValueError(
            "El historial no contiene una lista válida de partidos."
        )

    if not isinstance(partidos_guardados, list):
        raise ValueError(
            "El archivo de partidos no contiene una lista válida."
        )

    # ------------------------------------------------------
    # COMBINACIÓN DE DATOS EXISTENTES
    # ------------------------------------------------------

    partidos_combinados, diagnostico = combinar_historiales(
        partidos_historicos,
        partidos_guardados,
    )

    (
        historial_equipos,
        historial_ligas,
        historial_global,
        historial_corners_equipos,
        historial_corners_global,
    ) = construir_historial(
        partidos_combinados
    )

    prioridad_ligas = construir_prioridad_ligas(
        historial_ligas
    )

    predicciones = []
    oportunidades_globales = []

    partidos_finalizados_ignorados = 0
    partidos_en_directo_ignorados = 0
    partidos_sin_datos_basicos = 0

    # ------------------------------------------------------
    # ANALIZAR PARTIDOS
    # ------------------------------------------------------

    for partido in partidos_guardados:

        fixture = partido.get("fixture") or {}

        estado = (
            (fixture.get("status") or {}).get("short")
            or ""
        ).upper()

        if estado in ESTADOS_FINALIZADOS:
            partidos_finalizados_ignorados += 1
            continue

        if estado in ESTADOS_EN_DIRECTO:
            partidos_en_directo_ignorados += 1
            continue

        equipos = partido.get("teams") or {}

        local = equipos.get("home") or {}
        visitante = equipos.get("away") or {}

        liga = partido.get("league") or {}

        local_id = local.get("id")
        visitante_id = visitante.get("id")

        liga_id = liga.get("id")

        fecha_partido = convertir_fecha(
            fixture.get("date")
        )

        if (
            local_id is None
            or visitante_id is None
            or fecha_partido is None
        ):
            partidos_sin_datos_basicos += 1
            continue

        muestra_local, cantidad_local = obtener_muestra(
            historial_equipos,
            local_id,
            fecha_partido,
            "local",
        )

        muestra_visitante, cantidad_visitante = obtener_muestra(
            historial_equipos,
            visitante_id,
            fecha_partido,
            "visitante",
        )

        (
            base_local,
            base_visitante,
            referencia_n,
            origen,
        ) = obtener_base(
            liga_id,
            fecha_partido,
            historial_ligas,
            historial_global,
        )

        # La suficiencia depende de las muestras realmente
        # utilizadas por el modelo.
        minimo_muestras = min(
            len(muestra_local),
            len(muestra_visitante),
        )

        suficiente = (
            minimo_muestras >= MIN_PARTIDOS_EQUIPO
            and referencia_n >= MIN_PARTIDOS_REFERENCIA
        )

        goles_esperados = None
        marcador_probable = None

        mercados_ordenados = []
        candidatos = []

        confianza = "Baja"
        estado_modelo = "Datos insuficientes"

        explicacion = (
            "No hay suficientes partidos anteriores "
            "de ambos equipos para publicar probabilidades."
        )

        # --------------------------------------------------
        # MODELO DE GOLES
        # --------------------------------------------------

        if suficiente:

            ataque_local = media_ajustada(
                muestra_local,
                "favor",
                base_local,
            )

            defensa_visitante = media_ajustada(
                muestra_visitante,
                "contra",
                base_local,
            )

            ataque_visitante = media_ajustada(
                muestra_visitante,
                "favor",
                base_visitante,
            )

            defensa_local = media_ajustada(
                muestra_local,
                "contra",
                base_visitante,
            )

            lambda_local = max(
                0.15,
                min(
                    base_local * (
                        (
                            ataque_local / base_local
                        ) + (
                            defensa_visitante / base_local
                        )
                    ) / 2,
                    3.5,
                ),
            )

            lambda_visitante = max(
                0.15,
                min(
                    base_visitante * (
                        (
                            ataque_visitante / base_visitante
                        ) + (
                            defensa_local / base_visitante
                        )
                    ) / 2,
                    3.5,
                ),
            )

            marcador, mercados = calcular_probabilidades(
                lambda_local,
                lambda_visitante,
            )

            goles_esperados = {
                "local": round(lambda_local, 2),
                "visitante": round(lambda_visitante, 2),
                "total": round(
                    lambda_local + lambda_visitante,
                    2,
                ),
            }

            marcador_probable = (
                f"{marcador[0]} - {marcador[1]}"
            )

            mercados_ordenados = [
                {
                    "mercado": nombre,
                    "probabilidad": round(
                        probabilidad * 100,
                        1,
                    ),
                    "cuota_justa": cuota_justa(
                        probabilidad
                    ),
                    "clasificacion": clasificar_probabilidad(
                        probabilidad * 100
                    ),
                }

                for nombre, probabilidad in sorted(
                    mercados.items(),
                    key=lambda item: item[1],
                    reverse=True,
                )
            ]

            candidatos = construir_candidatos(
                mercados
            )

            if (
                minimo_muestras >= 8
                and referencia_n >= 30
            ):
                confianza = "Media"

            else:
                confianza = "Limitada"

            estado_modelo = (
                "Muestra suficiente para evaluación"
            )

            explicacion = (
                f"Poisson ajustado con "
                f"{len(muestra_local)} partidos utilizados "
                f"del local, "
                f"{len(muestra_visitante)} del visitante "
                f"y {referencia_n} partidos de referencia "
                f"({origen})."
            )

        # --------------------------------------------------
        # CÓRNERS
        # --------------------------------------------------

        analisis_corners = analizar_corners(
            local_id,
            visitante_id,
            fecha_partido,
            historial_corners_equipos,
            historial_corners_global,
        )

        # --------------------------------------------------
        # INFORMACIÓN DE LA LIGA
        # --------------------------------------------------

        prioridad_liga = prioridad_ligas.get(
            str(liga_id),
            {
                "partidos_historicos": 0,
                "categoria": "Datos limitados",
                "destacada": False,
            },
        )

        # --------------------------------------------------
        # SELECTOR DE OPORTUNIDADES
        # --------------------------------------------------

        datos_partido = {
            "fixture_id": fixture.get("id"),
            "fecha": fixture.get("date"),
            "liga": liga.get("name"),
            "pais": liga.get("country"),
            "local": local.get("name"),
            "visitante": visitante.get("name"),
        }

        oportunidades = construir_oportunidades_partido(
            datos_partido,
            candidatos,
            prioridad_liga,
            confianza,
        )

        oportunidades_globales.extend(
            oportunidades
        )

        # --------------------------------------------------
        # RESULTADO DEL PARTIDO
        # --------------------------------------------------

        predicciones.append({

            "fixture_id": fixture.get("id"),

            "fecha": fixture.get("date"),

            "liga": liga.get("name"),

            "pais": liga.get("country"),

            "local": local.get("name"),

            "visitante": visitante.get("name"),

            "goles_esperados": goles_esperados,

            "marcador_mas_probable": marcador_probable,

            "muestras": {
                "local": cantidad_local,
                "visitante": cantidad_visitante,

                "local_utilizados": len(muestra_local),

                "visitante_utilizados": len(muestra_visitante),

                "referencia": referencia_n,

                "origen_referencia": origen,
            },

            "confianza": confianza,

            "estado_modelo": estado_modelo,

            "explicacion": explicacion,

            "prioridad_liga": prioridad_liga,

            "mercados": mercados_ordenados,

            "candidatos_para_comparar_cuotas": candidatos,

            "selector_oportunidades": oportunidades,

            "analisis_corners": analisis_corners,

            "analisis_tarjetas": {
                "disponible": False,

                "motivo": (
                    "El historial no aporta una muestra "
                    "verificable suficiente de tarjetas."
                ),
            },

            "analisis_tiros": {
                "disponible": False,

                "motivo": (
                    "El historial no aporta una muestra "
                    "verificable suficiente de tiros."
                ),
            },

            "analisis_faltas": {
                "disponible": False,

                "motivo": (
                    "El historial no aporta una muestra "
                    "verificable suficiente de faltas."
                ),
            },
        })

    # ======================================================
    # ESTADÍSTICAS FINALES
    # ======================================================

    oportunidades_globales.sort(
        key=lambda item: item["probabilidad"],
        reverse=True,
    )

    total_ligas = len(prioridad_ligas)

    total_ligas_destacadas = sum(
        1
        for liga in prioridad_ligas.values()
        if liga["destacada"]
    )

    partidos_con_candidatos = sum(
        1
        for partido in predicciones
        if partido["candidatos_para_comparar_cuotas"]
    )

    partidos_con_datos_insuficientes = sum(
        1
        for partido in predicciones
        if partido["confianza"] == "Baja"
    )

    partidos_con_modelo = sum(
        1
        for partido in predicciones
        if partido["confianza"] != "Baja"
    )

    # ======================================================
    # JSON FINAL
    # ======================================================

    resultado = {

        "modelo": (
            "VORTEX AI - Poisson ajustado "
            "+ historial combinado V6 "
            "+ análisis histórico de córners"
        ),

        "version": VERSION,

        "generado_en": datetime.now(
            timezone.utc
        ).isoformat(),

        "partidos_historicos_utilizados": len(
            historial_global
        ),

        "partidos_con_datos_de_corners": len(
            historial_corners_global
        ),

        "diagnostico_historial": diagnostico,

        "partidos_finalizados_ignorados": (
            partidos_finalizados_ignorados
        ),

        "partidos_en_directo_ignorados": (
            partidos_en_directo_ignorados
        ),

        "partidos_sin_datos_basicos": (
            partidos_sin_datos_basicos
        ),

        "partidos_analizados": len(predicciones),

        "partidos_con_modelo": partidos_con_modelo,

        "partidos_con_datos_insuficientes": (
            partidos_con_datos_insuficientes
        ),

        "partidos_con_candidatos": (
            partidos_con_candidatos
        ),

        "total_competiciones_con_historial": total_ligas,

        "competiciones_destacadas_por_datos": (
            total_ligas_destacadas
        ),

        "filtros_selector": {

            "interesante_desde": UMBRAL_INTERESANTE,

            "alta_desde": UMBRAL_ALTA,

            "muy_alta_desde": UMBRAL_MUY_ALTA,

            "ligas_destacadas_maximas": (
                LIMITE_LIGAS_DESTACADAS
            ),
        },

        "oportunidades_pendientes_de_cuota": (
            len(oportunidades_globales)
        ),

        "oportunidades": oportunidades_globales,

        "nota": (
            "Las probabilidades son estimaciones estadísticas "
            "experimentales, no garantías de acierto. "
            "El motor combina el historial acumulado con "
            "partidos finalizados ya guardados. "
            "Los partidos se deduplican por fixture_id. "
            "Solo se utilizan resultados anteriores al encuentro "
            "analizado. Las cuotas justas son referencias "
            "matemáticas del modelo y no representan cuotas "
            "reales de Betano. Una oportunidad de valor solo "
            "puede confirmarse al compararla con una cuota real. "
            "Los mercados sin datos suficientes no se rellenan "
            "con valores inventados."
        ),

        "predicciones": predicciones,
    }

    CARPETA.mkdir(
        parents=True,
        exist_ok=True,
    )

    ARCHIVO_SALIDA.write_text(
        json.dumps(
            resultado,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # ======================================================
    # INFORME DE EJECUCIÓN
    # ======================================================

    print("")
    print("========================================")
    print("       VORTEX AI - MOTOR V6")
    print("========================================")

    print(
        "Historial original:",
        diagnostico["historico_validos"],
    )

    print(
        "Partidos finalizados agregados:",
        diagnostico["partidos_finalizados_agregados"],
    )

    print(
        "Duplicados detectados:",
        diagnostico["duplicados_detectados"],
    )

    print(
        "Historial combinado:",
        len(historial_global),
    )

    print(
        "Partidos con estadísticas de córners:",
        len(historial_corners_global),
    )

    print(
        "Competiciones con historial:",
        total_ligas,
    )

    print(
        "Ligas destacadas por datos:",
        total_ligas_destacadas,
    )

    print(
        "Partidos analizados:",
        len(predicciones),
    )

    print(
        "Partidos con modelo calculado:",
        partidos_con_modelo,
    )

    print(
        "Partidos con datos insuficientes:",
        partidos_con_datos_insuficientes,
    )

    print(
        "Partidos con candidatos:",
        partidos_con_candidatos,
    )

    print(
        "Oportunidades pendientes de cuota:",
        len(oportunidades_globales),
    )

    print("")
    print(
        "Archivo generado:",
        ARCHIVO_SALIDA,
    )

    print("========================================")


# ==========================================================
# EJECUCIÓN
# ==========================================================

if __name__ == "__main__":

    try:
        construir_motor()

    except Exception as error:

        print("")
        print("ERROR EN EL MOTOR VORTEX AI:")
        print(str(error))

        sys.exit(1)
