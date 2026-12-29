#!/usr/bin/env python3
"""Selección determinista de cuotas: Betano principal y 1xBet de respaldo.

No consulta proveedores ni llama a API-Football. Recibe capturas ya obtenidas
por el colector y devuelve una cuota válida por fixture/mercado.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

PRIORIDAD = {"betano": 0, "1xbet": 1}
CUOTA_MINIMA_COMBINABLE = 1.50


def _normalizar_casa(valor: object) -> str:
    return str(valor or "").strip().casefold().replace(" ", "")


def _captura_valida(valor: object, ahora: datetime, max_edad_min: int) -> bool:
    if not isinstance(valor, str) or not valor.strip():
        return False
    try:
        captura = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    if captura.tzinfo is None or captura.utcoffset() is None:
        return False
    edad = (ahora.astimezone(timezone.utc) -
            captura.astimezone(timezone.utc)).total_seconds()
    return -60 <= edad <= max_edad_min * 60


def seleccionar_cuotas(cuotas: list[dict], *, ahora: datetime | None = None,
                       max_edad_min: int = 15) -> dict[tuple[str, str], dict]:
    """Retorna {(fixture_id, mercado): captura}; Betano gana ante 1xBet.

    Una captura inválida, inferior a 1.50 o desactualizada se descarta antes
    de aplicar prioridad, permitiendo que 1xBet respalde a Betano cuando el
    precio principal no alcanza el mínimo operativo.
    """
    ahora = ahora or datetime.now(timezone.utc)
    if ahora.tzinfo is None or ahora.utcoffset() is None:
        raise ValueError("ahora debe incluir zona horaria")
    grupos: dict[tuple[str, str], list[dict]] = {}
    for item in cuotas or []:
        if not isinstance(item, dict):
            continue
        casa = _normalizar_casa(item.get("casa"))
        if casa not in PRIORIDAD:
            continue
        try:
            valor = float(item.get("cuota"))
        except (TypeError, ValueError):
            continue
        # Aplicar el mínimo antes de priorizar la casa: una cuota Betano
        # inferior a 1.50 no debe bloquear una 1xBet admisible.
        if not math.isfinite(valor) or valor < CUOTA_MINIMA_COMBINABLE:
            continue
        if not _captura_valida(item.get("capturada_en"), ahora, max_edad_min):
            continue
        if item.get("fixture_id") is None or not item.get("mercado"):
            continue
        clave = (str(item["fixture_id"]), str(item["mercado"]))
        grupos.setdefault(clave, []).append(item)

    elegidas = {}
    for clave, opciones in grupos.items():
        def orden(item: dict) -> tuple[int, float]:
            captura = datetime.fromisoformat(
                str(item["capturada_en"]).replace("Z", "+00:00")
            ).astimezone(timezone.utc)
            return (PRIORIDAD[_normalizar_casa(item.get("casa"))],
                    -captura.timestamp())
        elegidas[clave] = dict(sorted(opciones, key=orden)[0])
    return elegidas
