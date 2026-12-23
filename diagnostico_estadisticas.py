#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Diagnóstico de cobertura sobre la misma base combinada que usa VORTEX V17."""

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from motor_predicciones import cargar_json, obtener_lista, combinar_historiales

CARPETA = Path("datos")
RUTA_HISTORIAL = CARPETA / "historico_resultados.json"
RUTA_PARTIDOS = CARPETA / "partidos.json"
RUTA_SALIDA = CARPETA / "diagnostico_estadisticas.json"

CAMPOS = {
    "corners": "Córners",
    "amarillas": "Tarjetas amarillas",
    "rojas": "Tarjetas rojas",
    "tiros_arco": "Tiros a puerta",
    "tiros_totales": "Tiros totales",
    "faltas": "Faltas",
}


def es_numero_presente(valor):
    """Cero es válido; ausencias, booleanos y números no finitos no cuentan."""
    if valor is None or valor == "" or isinstance(valor, bool):
        return False
    try:
        return math.isfinite(float(str(valor).replace("%", "").strip()))
    except (TypeError, ValueError):
        return False


def cargar_base_combinada():
    historico_bruto = cargar_json(RUTA_HISTORIAL)
    partidos_brutos = cargar_json(RUTA_PARTIDOS)
    historicos = obtener_lista(historico_bruto)
    guardados = obtener_lista(partidos_brutos)
    combinados, diagnostico = combinar_historiales(historicos, guardados)
    return combinados, diagnostico, historico_bruto, partidos_brutos



def contar_estados_deduplicados(fuentes):
    """Cuenta estados una sola vez por fixture, combinando ambas fuentes."""
    por_fixture = {}
    sin_id = 0
    for fuente in fuentes:
        for partido in obtener_lista(fuente):
            if not isinstance(partido, dict):
                continue
            fixture = partido.get("fixture") or {}
            estado_fixture = (fixture.get("status") or {}).get("short")
            estado = estado_fixture or partido.get("estadisticas_estado")
            fid = fixture.get("id", partido.get("fixture_id"))
            if fid is None:
                sin_id += 1
                por_fixture[f"__sin_id_{sin_id}"] = str(estado or "sin_estado")
                continue
            clave = str(fid)
            if clave not in por_fixture or estado_fixture:
                por_fixture[clave] = str(estado or "sin_estado")
    return Counter(por_fixture.values())


def main():
    partidos, diagnostico_motor, historico_bruto, partidos_brutos = cargar_base_combinada()
    estados = contar_estados_deduplicados((historico_bruto, partidos_brutos))

    presentes = Counter()
    no_cero = Counter()
    ambos_lados = Counter()
    por_liga = defaultdict(lambda: {
        "total": 0, "corners": 0, "con_datos": 0,
        "mercados": {campo: 0 for campo in CAMPOS},
    })
    nombres_ligas = {}
    for fuente in (historico_bruto, partidos_brutos):
        for bruto in obtener_lista(fuente):
            if not isinstance(bruto, dict):
                continue
            liga_id = bruto.get("liga_id")
            liga_nombre = bruto.get("liga")
            if liga_id is None:
                liga = bruto.get("league") or {}
                liga_id = liga.get("id")
                liga_nombre = liga.get("name")
            if liga_id is not None and liga_nombre:
                nombres_ligas.setdefault(str(liga_id), str(liga_nombre))
    con_estadisticas = 0
    corners_modelo = 0
    corners_completos_excluidos_cero = 0
    ids = []

    for partido in partidos:
        fid = partido.get("fixture_id")
        if fid is not None:
            ids.append(str(fid))

        stats = partido.get("estadisticas")
        stats = stats if isinstance(stats, dict) else {}
        local = stats.get("local") if isinstance(stats.get("local"), dict) else {}
        visitante = stats.get("visitante") if isinstance(stats.get("visitante"), dict) else {}

        tiene_alguna = False
        for campo in CAMPOS:
            v_local = local.get(campo)
            v_visitante = visitante.get(campo)
            ok_local = es_numero_presente(v_local)
            ok_visitante = es_numero_presente(v_visitante)

            if ok_local:
                presentes[campo] += 1
                tiene_alguna = True
                if float(v_local) != 0:
                    no_cero[campo] += 1
            if ok_visitante:
                presentes[campo] += 1
                tiene_alguna = True
                if float(v_visitante) != 0:
                    no_cero[campo] += 1
            if ok_local and ok_visitante:
                ambos_lados[campo] += 1
                # Cobertura por competición y mercado: cuenta solo cuando
                # ambos equipos tienen un valor numérico real (incluido cero).
                liga_registro = str(partido.get("liga_id") or "sin_id")
                por_liga[liga_registro]["mercados"][campo] += 1

        if tiene_alguna:
            con_estadisticas += 1

        liga_id = str(partido.get("liga_id") or "sin_id")
        por_liga[liga_id]["total"] += 1
        if tiene_alguna:
            por_liga[liga_id]["con_datos"] += 1

        cl = local.get("corners")
        cv = visitante.get("corners")
        if es_numero_presente(cl) and es_numero_presente(cv):
            por_liga[liga_id]["corners"] += 1
            # Un 0-0 de córners es un resultado estadístico válido.
            # El motor cuenta el partido si ambos lados tienen un valor numérico,
            # incluso cuando todos los indicadores disponibles son cero.
            corners_modelo += 1

    total = len(partidos)
    cobertura_mercados = {}
    for campo, etiqueta in CAMPOS.items():
        completos = ambos_lados[campo]
        cobertura_mercados[campo] = {
            "nombre": etiqueta,
            "partidos_completos": completos,
            "partidos_totales": total,
            "cobertura_pct": round(completos / total * 100, 1) if total else 0.0,
            "valores_por_equipo": presentes[campo],
            "valores_distintos_de_cero": no_cero[campo],
        }

    resumen_ligas = []
    for liga_id, conteo in sorted(
        por_liga.items(),
        key=lambda item: (item[1]["corners"], item[1]["total"]),
        reverse=True,
    ):
        resumen_ligas.append({
            "liga_id": liga_id,
            "liga": nombres_ligas.get(liga_id, f"Competición {liga_id}"),
            **conteo,
            "cobertura_corners_pct": round(
                conteo["corners"] / conteo["total"] * 100, 1
            ) if conteo["total"] else 0.0,
            "cobertura_mercados": {
                campo: {
                    "nombre": CAMPOS[campo],
                    "partidos_completos": cantidad,
                    "cobertura_pct": round(cantidad / conteo["total"] * 100, 1)
                    if conteo["total"] else 0.0,
                }
                for campo, cantidad in conteo["mercados"].items()
            },
        })

    # Trazabilidad desde las fuentes originales; el combinador elimina estos metadatos.
    recoleccion_por_liga = defaultdict(lambda: {
        "liga_id": "", "liga": "", "partidos_registrados": 0,
        "consultas_api_acumuladas": 0, "fixtures_ultima_consulta_vacia": 0,
        "fixtures_ultima_consulta_sin_bloques": 0, "fixtures_ultima_consulta_con_datos": 0,
        "fixtures_ultima_consulta_completa": 0, "fixtures_ultima_consulta_parcial": 0,
        "valores_nuevos_registrados_por_fixture": 0,
    })

    def numero_no_negativo(valor):
        try:
            return max(0, int(valor or 0))
        except (TypeError, ValueError):
            return 0

    def clave_actualizacion(registro):
        return (
            str(registro.get("estadisticas_consultadas_en") or ""),
            numero_no_negativo(registro.get("estadisticas_intentos")),
            numero_no_negativo(registro.get("estadisticas_valores_nuevos_ultima_consulta")),
            1 if registro.get("estadisticas_resultado_ultima_consulta") else 0,
        )

    registros_por_fixture = {}
    for fuente in (historico_bruto, partidos_brutos):
        for registro in obtener_lista(fuente):
            if not isinstance(registro, dict):
                continue
            fixture = registro.get("fixture") or {}
            fixture_id = registro.get("fixture_id")
            if fixture_id is None:
                fixture_id = fixture.get("id")
            if fixture_id is None:
                continue
            liga = registro.get("league") or {}
            liga_id = registro.get("liga_id")
            if liga_id is None:
                liga_id = liga.get("id")
            if liga_id is None:
                continue
            clave = str(fixture_id)
            anterior = registros_por_fixture.get(clave)
            if anterior is None or clave_actualizacion(registro) > clave_actualizacion(anterior):
                registros_por_fixture[clave] = registro

    for partido in registros_por_fixture.values():
        liga = partido.get("league") or {}
        liga_id = str(partido.get("liga_id") or liga.get("id") or "sin_id")
        fila = recoleccion_por_liga[liga_id]
        fila["liga_id"] = liga_id
        nombre_liga = partido.get("liga") or liga.get("name")
        fila["liga"] = nombres_ligas.get(liga_id, str(nombre_liga or f"Competición {liga_id}"))
        fila["partidos_registrados"] += 1
        fila["consultas_api_acumuladas"] += numero_no_negativo(partido.get("estadisticas_intentos"))
        resultado = partido.get("estadisticas_resultado_ultima_consulta")
        if resultado == "vacia":
            fila["fixtures_ultima_consulta_vacia"] += 1
        elif resultado == "sin_bloques_equipos":
            fila["fixtures_ultima_consulta_sin_bloques"] += 1
        elif resultado in ("completas", "parciales"):
            fila["fixtures_ultima_consulta_con_datos"] += 1
            fila["fixtures_ultima_consulta_completa" if resultado == "completas" else "fixtures_ultima_consulta_parcial"] += 1
        fila["valores_nuevos_registrados_por_fixture"] += numero_no_negativo(
            partido.get("estadisticas_valores_nuevos_ultima_consulta")
        )

    resumen_recoleccion_ligas = sorted(
        recoleccion_por_liga.values(),
        key=lambda x: (x["consultas_api_acumuladas"], x["partidos_registrados"]),
        reverse=True,
    )

    informe = {
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "fuentes": [str(RUTA_HISTORIAL), str(RUTA_PARTIDOS)],
        "universo_analizado": "partidos_finalizados_validos",
        "partidos_finalizados_validos": total,
        "total_partidos": total,
        "partidos_con_estadisticas": con_estadisticas,
        "partidos_sin_estadisticas": total - con_estadisticas,
        "ids_duplicados": diagnostico_motor.get("duplicados_detectados", 0),
        "diagnostico_combinacion": diagnostico_motor,
        "estados": dict(estados),
        "partidos_con_datos_de_corners": corners_modelo,
        "mercados": cobertura_mercados,
        "ligas": resumen_ligas,
        "recoleccion_estadisticas_por_liga": resumen_recoleccion_ligas,
        "nota": (
            "El universo analizado es el historial de partidos finalizados válidos: "
            "historico_resultados.json (el recolector sólo incorpora FT, AET, PEN, AWD y WO) "
            "más partidos.json filtrado por esos mismos estados, deduplicados por fixture. "
            "Las estadísticas por mercado exigen valores numéricos en ambos equipos; cero es válido. "
            "En recolección_estadisticas_por_liga, consultas_api_acumuladas suma intentos guardados, "
            "mientras que fixtures_ultima_consulta_* cuenta fixtures según el resultado de su última "
            "consulta, no el total histórico de respuestas de todos sus intentos. "
            "No se debe dividir fixtures_ultima_consulta_vacia entre consultas_api_acumuladas "
            "para estimar una tasa histórica de respuestas vacías."
        ),
    }

    CARPETA.mkdir(parents=True, exist_ok=True)
    temporal = RUTA_SALIDA.with_suffix(".tmp")
    temporal.write_text(json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(RUTA_SALIDA)

    print("=" * 58)
    print("VORTEX AI - DIAGNÓSTICO COMBINADO DE ESTADÍSTICAS")
    print("=" * 58)
    print("Historial combinado:", total)
    print("Partidos con al menos un dato estadístico:", con_estadisticas)
    print("Partidos sin datos estadísticos:", total - con_estadisticas)
    print("IDs duplicados fusionados:", diagnostico_motor.get("duplicados_detectados", 0))
    print("Partidos con córners válidos para el modelo (incluye ceros):", corners_modelo)
    print("-" * 58)
    print("COBERTURA POR MERCADO")
    for campo, etiqueta in CAMPOS.items():
        completos = ambos_lados[campo]
        pct = completos / total * 100 if total else 0
        print(f"{etiqueta}: {completos}/{total} ({pct:.1f}%)")
    print("-" * 58)
    print("COBERTURA POR COMPETICIÓN Y MERCADO (primeras 15 ligas)")
    for liga in resumen_ligas[:15]:
        mercados = ", ".join(
            f"{CAMPOS[campo]}={dato['partidos_completos']}/{liga['total']} ({dato['cobertura_pct']:.1f}%)"
            for campo, dato in liga["cobertura_mercados"].items()
        )
        print(f"{liga['liga']} [{liga['liga_id']}]: {mercados}")
    print("-" * 58)
    print("INTENTOS ACUMULADOS Y RESULTADO DE LA ÚLTIMA CONSULTA POR COMPETICIÓN")
    for liga in resumen_recoleccion_ligas[:20]:
        print(
            f"{liga['liga']} [{liga['liga_id']}]: "
            f"intentos={liga['consultas_api_acumuladas']}, "
            f"fixtures_ultima_vacia={liga['fixtures_ultima_consulta_vacia']}, "
            f"ultima_sin_bloques={liga['fixtures_ultima_consulta_sin_bloques']}, "
            f"ultima_completa={liga['fixtures_ultima_consulta_completa']}, "
            f"ultima_parcial={liga['fixtures_ultima_consulta_parcial']}, "
            f"valores_nuevos_registrados={liga['valores_nuevos_registrados_por_fixture']}"
        )
    print("=" * 58)
    print("Informe guardado:", RUTA_SALIDA)


if __name__ == "__main__":
    main()
