#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Captura inmutable de snapshots prepartido para evaluar contexto de jugadores.
No consulta APIs, no calcula ajustes y no modifica predicciones ni resultados.
La primera captura y sus probabilidades base son inmutables. Las mejoras de contexto
se añaden como observaciones separadas, siempre antes del inicio del partido.
"""
import json
import math
from datetime import datetime, timezone
from pathlib import Path

ARCHIVO = Path("datos/backtest_contexto_jugadores.json")


def _fecha(valor):
    try:
        dato = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        return dato.replace(tzinfo=timezone.utc) if dato.tzinfo is None else dato.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _probabilidades(mercados):
    salida = {}
    if not isinstance(mercados, list):
        return salida
    for fila in mercados:
        if not isinstance(fila, dict):
            continue
        nombre = str(fila.get("mercado") or "").strip()
        valor = fila.get("probabilidad")
        if (nombre and isinstance(valor, (int, float)) and not isinstance(valor, bool)
                and math.isfinite(float(valor)) and 0 < float(valor) < 100):
            salida[nombre] = round(float(valor), 4)
    return salida


def _contexto_con_datos(contexto):
    if not isinstance(contexto, dict):
        return False
    if any(contexto.get(k) is True for k in (
        "estadisticas_individuales_disponibles", "bajas_verificadas",
        "alineacion_verificada"
    )):
        return True
    for lado in ("local", "visitante"):
        bloque = contexto.get(lado)
        if not isinstance(bloque, dict):
            continue
        if bloque.get("estadisticas_temporada"):
            return True
        for clave in ("bajas", "alineacion"):
            dato = bloque.get(clave)
            if isinstance(dato, dict) and dato.get("estado") == "disponible":
                return True
    return False


def registrar_snapshots(predicciones, ahora=None, ruta=ARCHIVO):
    """Crea snapshots y añade observaciones nuevas solo antes del kickoff."""
    ahora = ahora or datetime.now(timezone.utc)
    if ahora.tzinfo is None:
        ahora = ahora.replace(tzinfo=timezone.utc)
    ahora = ahora.astimezone(timezone.utc)
    ruta = Path(ruta)
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    except (OSError, ValueError):
        raise ValueError(f"No se puede leer el histórico de snapshots: {ruta}")
    if not isinstance(datos, dict):
        datos = {}
    registros = datos.get("registros")
    if not isinstance(registros, list):
        registros = []
    existentes = {str(x.get("fixture_id")) for x in registros
                  if isinstance(x, dict) and x.get("fixture_id") is not None}
    agregados = observaciones = omitidos = 0
    for prediccion in predicciones if isinstance(predicciones, list) else []:
        if not isinstance(prediccion, dict):
            continue
        fixture = str(prediccion.get("fixture_id") or "").strip()
        kickoff = _fecha(prediccion.get("fecha"))
        if not fixture or not kickoff or kickoff <= ahora:
            omitidos += 1
            continue
        entrenado = _fecha(prediccion.get("modelo_entrenado_hasta"))
        if entrenado is None or entrenado >= kickoff or entrenado >= ahora:
            omitidos += 1
            continue
        contexto = prediccion.get("contexto_jugadores")
        contexto = contexto if isinstance(contexto, dict) else {}
        if fixture in existentes:
            anterior = next(
                x for x in registros
                if isinstance(x, dict) and str(x.get("fixture_id")) == fixture
            )
            if not _contexto_con_datos(contexto):
                omitidos += 1
                continue
            observaciones_previas = anterior.get("observaciones_contexto")
            if not isinstance(observaciones_previas, list):
                observaciones_previas = []
                anterior["observaciones_contexto"] = observaciones_previas
            contexto_anterior = (
                observaciones_previas[-1].get("contexto")
                if observaciones_previas and isinstance(observaciones_previas[-1], dict)
                else anterior.get("snapshot_contexto", {})
            )
            if contexto == contexto_anterior:
                omitidos += 1
                continue
            observaciones_previas.append({
                "capturado_en": ahora.isoformat(),
                "modelo_entrenado_hasta": entrenado.isoformat(),
                "contexto": contexto,
            })
            observaciones += 1
            continue
        base = _probabilidades(prediccion.get("mercados"))
        if not base:
            omitidos += 1
            continue
        registros.append({
            "fixture_id": fixture, "fecha": kickoff.isoformat(),
            "contexto_capturado_en": ahora.isoformat(),
            "modelo_generado_en": ahora.isoformat(),
            "modelo_entrenado_hasta": entrenado.isoformat(),
            "snapshot_contexto": contexto,
            "observaciones_contexto": [],
            "probabilidades_base": base, "probabilidades_experimentales": {},
            "resultados": {}, "estado": "pendiente_resultado_y_modelo_experimental",
        })
        existentes.add(fixture)
        agregados += 1
    datos.update({"version": 1,
                  "metodo": "captura prepartido inmutable de contexto de jugadores y probabilidades base",
                  "registros": registros})
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(ruta.suffix + ".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(ruta)
    return {"snapshots_nuevos": agregados, "observaciones_nuevas": observaciones, "omitidos": omitidos, "total_registros": len(registros)}
