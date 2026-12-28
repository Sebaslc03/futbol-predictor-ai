#!/usr/bin/env python3
"""Integra snapshots ya guardados: Betano principal y 1xBet de respaldo.

No consulta API-Football, no modifica los archivos fuente y no publica Telegram.
Solo selecciona cuotas confirmadas y recientes de los JSON de ambos colectores.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from proveedores import seleccionar_cuotas

FUENTES = (
    ("Betano", "32", Path("datos/cuotas_betano.json")),
    ("1xBet", "11", Path("datos/cuotas_1xbet.json")),
)
SALIDA_PREDETERMINADA = Path("datos/cuotas_seleccionadas_sombra.json")


def cargar_json(ruta: Path) -> dict[str, Any]:
    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"No se pudo leer {ruta}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"El archivo {ruta} no contiene un objeto JSON.")
    return data


def extraer_capturas(snapshot: dict[str, Any], casa_esperada: str,
                      bookmaker_esperado: str) -> list[dict[str, Any]]:
    """Convierte el formato real de los colectores al formato del selector."""
    casa_archivo = str(snapshot.get("casa") or "").strip()
    if casa_archivo.casefold() != casa_esperada.casefold():
        return []
    id_archivo = str(snapshot.get("bookmaker_id") or "").strip()
    if id_archivo and id_archivo != bookmaker_esperado:
        return []

    capturas = []
    partidos = snapshot.get("partidos", {})
    if not isinstance(partidos, dict):
        return capturas

    for fixture_id, partido in partidos.items():
        if not isinstance(partido, dict):
            continue
        cuotas = partido.get("cuotas", {})
        if not isinstance(cuotas, dict):
            continue
        for mercado, dato in cuotas.items():
            if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
                continue
            if str(dato.get("bookmaker_id") or "").strip() != bookmaker_esperado:
                continue
            sello = dato.get("confirmada_en") or dato.get("actualizada_en")
            capturas.append({
                "fixture_id": str(dato.get("fixture_id") or fixture_id),
                "mercado": str(mercado),
                "casa": casa_esperada,
                "estado": "confirmada",
                "cuota": dato.get("cuota"),
                "capturada_en": sello,
                "bookmaker_id": bookmaker_esperado,
                "fecha": partido.get("fecha"),
                "local": partido.get("local"),
                "visitante": partido.get("visitante"),
                "liga": partido.get("liga"),
                "pais_liga": partido.get("pais_liga"),
                "mercado_fuente": dato.get("mercado_fuente"),
                "seleccion": dato.get("seleccion"),
            })
    return capturas


def integrar_snapshots(betano: dict[str, Any], uno_x_bet: dict[str, Any],
                       ahora: datetime | None = None,
                       max_edad_min: int = 15) -> dict[str, Any]:
    ahora = ahora or datetime.now(timezone.utc)
    capturas = (
        extraer_capturas(betano, "Betano", "32")
        + extraer_capturas(uno_x_bet, "1xBet", "11")
    )
    elegidas = seleccionar_cuotas(capturas, ahora=ahora, max_edad_min=max_edad_min)

    partidos: dict[str, dict[str, Any]] = {}
    conteo = {"Betano": 0, "1xBet": 0}
    for (fixture_id, mercado), dato in sorted(elegidas.items()):
        partido = partidos.setdefault(fixture_id, {
            "fixture_id": fixture_id,
            "fecha": dato.get("fecha"),
            "local": dato.get("local"),
            "visitante": dato.get("visitante"),
            "liga": dato.get("liga"),
            "pais_liga": dato.get("pais_liga"),
            "cuotas": {},
        })
        partido["cuotas"][mercado] = dato
        conteo[dato["casa"]] += 1

    return {
        "actualizado_en": ahora.astimezone(timezone.utc).isoformat(),
        "estado": "cuotas_vigentes_disponibles" if elegidas else "sin_cuotas_vigentes",
        "proveedor_principal": "Betano",
        "proveedor_respaldo": "1xBet",
        "antiguedad_maxima_minutos": max_edad_min,
        "total_cuotas_seleccionadas": len(elegidas),
        "cuotas_seleccionadas_por_casa": conteo,
        "total_partidos": len(partidos),
        "partidos": partidos,
        "modo": "sombra_sin_consultas_api_ni_publicacion",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--betano", type=Path, default=FUENTES[0][2])
    parser.add_argument("--1xbet", dest="uno_x_bet", type=Path, default=FUENTES[1][2])
    parser.add_argument("--salida", type=Path, default=SALIDA_PREDETERMINADA)
    parser.add_argument("--max-edad-min", type=int, default=15)
    args = parser.parse_args()

    resultado = integrar_snapshots(
        cargar_json(args.betano),
        cargar_json(args.uno_x_bet),
        max_edad_min=args.max_edad_min,
    )
    args.salida.parent.mkdir(parents=True, exist_ok=True)
    temporal = args.salida.with_suffix(args.salida.suffix + ".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(args.salida)
    print(json.dumps({
        "estado": resultado["estado"],
        "total_cuotas_seleccionadas": resultado["total_cuotas_seleccionadas"],
        "cuotas_seleccionadas_por_casa": resultado["cuotas_seleccionadas_por_casa"],
        "total_partidos": resultado["total_partidos"],
        "salida": str(args.salida),
        "modo": resultado["modo"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
