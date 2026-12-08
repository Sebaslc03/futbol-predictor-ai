#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Diagnóstico verificable de cobertura estadística del historial VORTEX AI."""

import json
from collections import Counter, defaultdict
from pathlib import Path

RUTA = Path("datos/historico_resultados.json")

CAMPOS = {
    "corners": "Córners",
    "amarillas": "Tarjetas amarillas",
    "rojas": "Tarjetas rojas",
    "tiros_arco": "Tiros a puerta",
    "tiros_totales": "Tiros totales",
    "faltas": "Faltas",
}


def es_numero_presente(valor):
    """Cero es un dato válido; None y cadenas vacías significan ausencia."""
    if valor is None or valor == "" or isinstance(valor, bool):
        return False
    try:
        float(str(valor).replace("%", "").strip())
        return True
    except (TypeError, ValueError):
        return False


def cargar_partidos():
    if not RUTA.exists():
        raise SystemExit("ERROR: No existe " + str(RUTA))
    try:
        datos = json.loads(RUTA.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit("ERROR leyendo el historial: " + str(error))
    partidos = datos.get("partidos", []) if isinstance(datos, dict) else datos
    if not isinstance(partidos, list):
        raise SystemExit("ERROR: el historial no contiene una lista de partidos.")
    return datos, [p for p in partidos if isinstance(p, dict)]


def main():
    datos, partidos = cargar_partidos()
    estados = Counter(str(p.get("estadisticas_estado") or "sin_estado") for p in partidos)
    presentes = Counter()
    no_cero = Counter()
    ambos_lados = Counter()
    por_liga = defaultdict(lambda: {"total": 0, "corners": 0, "con_datos": 0})
    ids = []
    con_estadisticas = 0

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
                if float(str(v_local).replace("%", "").strip()) != 0:
                    no_cero[campo] += 1
            if ok_visitante:
                presentes[campo] += 1
                tiene_alguna = True
                if float(str(v_visitante).replace("%", "").strip()) != 0:
                    no_cero[campo] += 1
            if ok_local and ok_visitante:
                ambos_lados[campo] += 1

        if tiene_alguna:
            con_estadisticas += 1

        liga = str(partido.get("liga") or "Sin competición")
        por_liga[liga]["total"] += 1
        if tiene_alguna:
            por_liga[liga]["con_datos"] += 1
        if es_numero_presente(local.get("corners")) and es_numero_presente(visitante.get("corners")):
            por_liga[liga]["corners"] += 1

    total = len(partidos)
    duplicados = len(ids) - len(set(ids))
    actualizado = datos.get("actualizado_en", "No disponible") if isinstance(datos, dict) else "No disponible"

    print("=" * 58)
    print("VORTEX AI - DIAGNÓSTICO DE ESTADÍSTICAS HISTÓRICAS")
    print("=" * 58)
    print("Archivo:", RUTA)
    print("Última actualización:", actualizado)
    print("Registros revisados:", total)
    print("Registros con al menos un dato estadístico:", con_estadisticas)
    print("Registros sin ningún dato estadístico:", total - con_estadisticas)
    print("IDs duplicados:", duplicados)
    print("-" * 58)
    print("ESTADOS REGISTRADOS")
    for estado, cantidad in sorted(estados.items()):
        print(f"{estado}: {cantidad}")
    print("-" * 58)
    print("COBERTURA POR MERCADO")
    print("El conteo considera cero como valor real, no como dato ausente.")
    for campo, etiqueta in CAMPOS.items():
        valores = presentes[campo]
        equipos_esperados = total * 2
        partidos_completos = ambos_lados[campo]
        porcentaje = (partidos_completos / total * 100) if total else 0
        print(
            f"{etiqueta}: {partidos_completos}/{total} partidos completos "
            f"({porcentaje:.1f}%) | valores presentes {valores}/{equipos_esperados} "
            f"| valores distintos de cero: {no_cero[campo]}"
        )
    print("-" * 58)
    print("COMPETICIONES CON MAYOR COBERTURA DE CÓRNERS")
    ordenadas = sorted(
        por_liga.items(),
        key=lambda item: (item[1]["corners"], item[1]["total"]),
        reverse=True,
    )
    for liga, conteo in ordenadas[:25]:
        pct = conteo["corners"] / conteo["total"] * 100 if conteo["total"] else 0
        print(
            f"{liga}: {conteo['corners']}/{conteo['total']} "
            f"({pct:.1f}%) con córners completos"
        )
    print("=" * 58)


if __name__ == "__main__":
    main()
