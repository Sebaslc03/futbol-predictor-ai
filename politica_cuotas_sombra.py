#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Política experimental de cuotas en sombra.

No importa ni modifica el selector oficial, no lee archivos, no consulta APIs y
no envía mensajes. Recibe snapshots ya capturados y devuelve clasificación
auditable. Solo las cuotas preferentes pueden formar combos de prueba.
"""
from datetime import datetime, timezone
from itertools import combinations
import math

CUOTA_REGISTRO_MAXIMA = 1.30
CUOTA_PREFERENTE_MINIMA = 1.50
PROBABILIDAD_MINIMA = 65.0
VALOR_ESPERADO_MINIMO = 0.03
EDAD_MAXIMA_CUOTA_MINUTOS = 10.0
ANTICIPACION_MAXIMA_HORAS = 72.0
SELECCIONES_POR_COMBO = 3


def _fecha(valor):
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _numero(valor):
    try:
        numero = float(valor)
    except (TypeError, ValueError, OverflowError):
        return None
    return numero if math.isfinite(numero) else None


def clasificar_cuota(cuota):
    """Clasifica el precio sin imponer un techo máximo."""
    valor = _numero(cuota)
    if valor is None or valor <= 1.0:
        return "INVALIDA"
    if valor < CUOTA_REGISTRO_MAXIMA:
        return "SOLO_REGISTRO"
    if valor < CUOTA_PREFERENTE_MINIMA:
        return "SECUNDARIA"
    return "PREFERENTE"


def evaluar_oportunidad(item, ahora=None, edad_maxima_minutos=EDAD_MAXIMA_CUOTA_MINUTOS):
    """Evalúa una oportunidad y conserva el motivo exacto de cualquier descarte."""
    ahora = _fecha(ahora or datetime.now(timezone.utc).isoformat())
    if ahora is None or not isinstance(item, dict):
        return {"estado": "DESCARTADA", "motivo": "ENTRADA_INVALIDA"}

    cuota = _numero(item.get("cuota"))
    categoria = clasificar_cuota(cuota)
    if categoria == "INVALIDA":
        return {"estado": "DESCARTADA", "motivo": "CUOTA_INVALIDA"}

    casa = str(item.get("casa") or "").strip()
    bookmaker_id = str(item.get("bookmaker_id") or "")
    proveedores = {"betano": "32", "1xbet": "11"}
    if proveedores.get(casa.casefold()) != bookmaker_id:
        return {"estado": "DESCARTADA", "motivo": "PROVEEDOR_NO_ADMITIDO",
                "categoria_cuota": categoria}
    if not item.get("fixture_id") or not item.get("mercado"):
        return {"estado": "DESCARTADA", "motivo": "IDENTIDAD_MERCADO_INCOMPLETA",
                "categoria_cuota": categoria}

    if item.get("estado_cuota") != "confirmada":
        return {"estado": "DESCARTADA", "motivo": "CUOTA_NO_CONFIRMADA",
                "categoria_cuota": categoria}

    capturada = _fecha(item.get("cuota_capturada_en"))
    if capturada is None:
        return {"estado": "DESCARTADA", "motivo": "SIN_FECHA_CUOTA",
                "categoria_cuota": categoria}
    edad = (ahora - capturada).total_seconds() / 60
    if edad < -2 or edad > float(edad_maxima_minutos):
        return {"estado": "DESCARTADA", "motivo": "CUOTA_VENCIDA_O_FUTURA",
                "categoria_cuota": categoria}

    inicio = _fecha(item.get("fecha"))
    if inicio is None or inicio <= ahora:
        return {"estado": "DESCARTADA", "motivo": "PARTIDO_NO_PREPARTIDO",
                "categoria_cuota": categoria}
    if (inicio - ahora).total_seconds() / 3600 > ANTICIPACION_MAXIMA_HORAS:
        return {"estado": "DESCARTADA", "motivo": "PARTIDO_FUERA_DE_VENTANA",
                "categoria_cuota": categoria}

    if item.get("probabilidad_validada") is not True:
        return {"estado": "DESCARTADA", "motivo": "PROBABILIDAD_NO_VALIDADA",
                "categoria_cuota": categoria}
    prob = _numero(item.get("probabilidad"))
    if prob is None or not PROBABILIDAD_MINIMA <= prob <= 100:
        return {"estado": "DESCARTADA", "motivo": "PROBABILIDAD_FUERA_DE_RANGO",
                "categoria_cuota": categoria}
    if str(item.get("confianza_modelo", "")).strip().casefold() not in {
        "media", "alta", "muy alta", "media-alta"
    }:
        return {"estado": "DESCARTADA", "motivo": "CONFIANZA_NO_APTA",
                "categoria_cuota": categoria}

    ev = (prob / 100.0) * cuota - 1.0
    if ev < VALOR_ESPERADO_MINIMO:
        return {"estado": "DESCARTADA", "motivo": "VALOR_ESPERADO_INSUFICIENTE",
                "categoria_cuota": categoria, "valor_esperado_pct": round(ev * 100, 2)}

    if categoria == "SOLO_REGISTRO":
        estado, motivo = "REGISTRADA_NO_PUBLICABLE", "CUOTA_INFERIOR_A_1_30"
    elif categoria == "SECUNDARIA":
        estado, motivo = "SECUNDARIA_NO_COMBINABLE", "CUOTA_ENTRE_1_30_Y_1_49"
    else:
        estado, motivo = "PREFERENTE_APTA", "VALIDACIONES_COMPLETAS"

    return {
        "estado": estado,
        "motivo": motivo,
        "categoria_cuota": categoria,
        "cuota": cuota,
        "probabilidad": prob,
        "valor_esperado_pct": round(ev * 100, 2),
        "fixture_id": str(item.get("fixture_id") or ""),
        "casa": casa,
        "bookmaker_id": bookmaker_id,
        "mercado": str(item.get("mercado") or ""),
        "cuota_capturada_en": capturada.isoformat(),
    }


def construir_combos_sombra(evaluadas, max_combos=4):
    """Crea combos de tres preferentes, fixtures distintos y misma casa/bookmaker."""
    limite = max(0, int(max_combos))
    if limite == 0:
        return []
    aptas = [
        dict(x) for x in evaluadas
        if isinstance(x, dict) and x.get("estado") == "PREFERENTE_APTA"
        and x.get("fixture_id") and x.get("casa") and x.get("bookmaker_id")
    ]
    aptas.sort(key=lambda x: (
        -float(x.get("valor_esperado_pct", 0)),
        -float(x.get("probabilidad", 0)),
    ))
    combos = []
    usados = set()
    for grupo in combinations(aptas, SELECCIONES_POR_COMBO):
        fixtures = [str(x["fixture_id"]) for x in grupo]
        casas = {(str(x["casa"]).casefold(), str(x["bookmaker_id"])) for x in grupo}
        if len(set(fixtures)) != 3 or len(casas) != 1:
            continue
        if usados.intersection(fixtures):
            continue
        combos.append({
            "modo": "SOMBRA_NO_PUBLICAR",
            "selecciones": list(grupo),
            "fixtures": fixtures,
            "casa": grupo[0]["casa"],
            "bookmaker_id": grupo[0]["bookmaker_id"],
            "cuota_total": round(math.prod(float(x["cuota"]) for x in grupo), 4),
        })
        usados.update(fixtures)
        if len(combos) >= limite:
            break
    return combos


def generar_informe(oportunidades, ahora=None):
    evaluadas = [evaluar_oportunidad(x, ahora=ahora) for x in oportunidades]
    conteos = {
        "preferentes_aptas": sum(x.get("estado") == "PREFERENTE_APTA" for x in evaluadas),
        "secundarias": sum(x.get("estado") == "SECUNDARIA_NO_COMBINABLE" for x in evaluadas),
        "solo_registro": sum(x.get("estado") == "REGISTRADA_NO_PUBLICABLE" for x in evaluadas),
        "descartadas": sum(x.get("estado") == "DESCARTADA" for x in evaluadas),
    }
    combos = construir_combos_sombra(evaluadas)
    return {
        "version": "politica_cuotas_sombra_v1",
        "modo": "SOMBRA_NO_PUBLICAR",
        "interviene_en_vortex": False,
        "modifica_historial_oficial": False,
        "envia_telegram": False,
        "consulta_api": False,
        "resumen": {**conteos, "combos_sombra_completos": len(combos)},
        "oportunidades": evaluadas,
        "combos_sombra": combos,
    }
