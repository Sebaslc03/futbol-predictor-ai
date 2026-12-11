#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Diagnóstico de cobertura sobre la misma base combinada que usa VORTEX V17."""

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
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



def resumir_consultas_por_liga(partidos, ahora=None):
    """Clasifica la cobertura y el estado de consulta por liga sin llamar a la API."""
    ahora = ahora or datetime.now(timezone.utc)
    if isinstance(ahora, str):
        ahora = datetime.fromisoformat(ahora)
    if ahora.tzinfo is None:
        ahora = ahora.replace(tzinfo=timezone.utc)

    resumen = {}
    for partido in partidos:
        if not isinstance(partido, dict):
            continue
        liga_id = str(partido.get("liga_id") or "sin_id")
        liga_nombre = str(partido.get("liga") or f"Competición {liga_id}")
        item = resumen.setdefault(liga_id, {
            "liga_id": liga_id, "liga": liga_nombre, "total": 0,
            "con_estadisticas_completas": 0, "con_estadisticas_parciales": 0,
            "consultados_sin_datos": 0, "nunca_consultados": 0,
            "reintento_pendiente": 0, "reintento_vencido": 0,
            "intentos_acumulados": 0, "ultima_consulta": None,
        })
        item["total"] += 1
        stats = partido.get("estadisticas")
        stats = stats if isinstance(stats, dict) else {}
        bloques = [stats.get("local") or {}, stats.get("visitante") or {}]
        tiene_datos = any(
            es_numero_presente(bloque.get(campo))
            for bloque in bloques if isinstance(bloque, dict)
            for campo in CAMPOS
        )
        estado = partido.get("estadisticas_estado")
        if estado == "disponibles":
            item["con_estadisticas_completas"] += 1
        elif tiene_datos:
            item["con_estadisticas_parciales"] += 1

        consultada = partido.get("estadisticas_consultadas_en")
        try:
            intentos = max(0, int(partido.get("estadisticas_intentos") or 0))
        except (TypeError, ValueError):
            intentos = 0
        item["intentos_acumulados"] += intentos
        if not consultada:
            item["nunca_consultados"] += 1
            continue

        if not tiene_datos:
            item["consultados_sin_datos"] += 1
        if not item["ultima_consulta"] or str(consultada) > item["ultima_consulta"]:
            item["ultima_consulta"] = str(consultada)

        try:
            fecha = datetime.fromisoformat(str(consultada))
            if fecha.tzinfo is None:
                fecha = fecha.replace(tzinfo=timezone.utc)
            espera = (1, 7, 30)[min(max(intentos, 1) - 1, 2)]
            if ahora - fecha >= timedelta(days=espera):
                item["reintento_vencido"] += 1
            else:
                item["reintento_pendiente"] += 1
        except (TypeError, ValueError):
            item["reintento_vencido"] += 1

    return sorted(
        resumen.values(),
        key=lambda item: (
            item["con_estadisticas_completas"],
            item["reintento_vencido"],
            item["nunca_consultados"],
            item["total"],
        ),
        reverse=True,
    )


def main():
    partidos, diagnostico_motor, historico_bruto, partidos_brutos = cargar_base_combinada()
    estados = contar_estados_deduplicados((historico_bruto, partidos_brutos))
    consultas_por_liga = resumir_consultas_por_liga(partidos)

    presentes = Counter()
    no_cero = Counter()
    ambos_lados = Counter()
    por_liga = defaultdict(lambda: {"total": 0, "corners": 0, "con_datos": 0})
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
        })

    informe = {
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "fuentes": [str(RUTA_HISTORIAL), str(RUTA_PARTIDOS)],
        "total_partidos": total,
        "partidos_con_estadisticas": con_estadisticas,
        "partidos_sin_estadisticas": total - con_estadisticas,
        "ids_duplicados": diagnostico_motor.get("duplicados_detectados", 0),
        "diagnostico_combinacion": diagnostico_motor,
        "estados": dict(estados),
        "partidos_con_datos_de_corners": corners_modelo,
        "mercados": cobertura_mercados,
        "ligas": resumen_ligas,
        "cobertura_consultas_ligas": consultas_por_liga,
        "nota": (
            "El diagnóstico usa la misma combinación y deduplicación que el motor V17: "
            "histórico_resultados.json más partidos finalizados de partidos.json. "
            "Cero cuenta como dato válido. Para córners se exige un valor numérico "
            "en ambos equipos, incluidos los resultados 0-0."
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
    print("=" * 58)
    print("Competiciones clasificadas por estado de consulta:", len(consultas_por_liga))
    print("Informe guardado:", RUTA_SALIDA)


if __name__ == "__main__":
    main()
