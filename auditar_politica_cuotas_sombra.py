#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Auditor offline de oportunidades y cuotas reales; solo lectura, sin API ni Telegram."""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from politica_cuotas_sombra import evaluar_oportunidad, construir_combos_sombra

ROOT = Path(__file__).resolve().parent
PREDICCIONES = ROOT / "datos" / "predicciones.json"
CUOTAS = ROOT / "datos" / "cuotas_1xbet.json"


def leer_json(path):
    with path.open("r", encoding="utf-8") as archivo:
        return json.load(archivo)


def adaptar_oportunidades(predicciones, cuotas):
    """Une por fixture + nombre exacto de mercado; jamás usa cuota justa como precio."""
    mapa = cuotas.get("partidos") or {}
    casa = str(cuotas.get("casa") or "")
    resultado = []
    sin_precio = 0
    for oportunidad in predicciones.get("oportunidades") or []:
        if not isinstance(oportunidad, dict):
            continue
        partido = mapa.get(str(oportunidad.get("fixture_id"))) or {}
        precio = (partido.get("cuotas") or {}).get(oportunidad.get("mercado"))
        if not isinstance(precio, dict):
            sin_precio += 1
            continue
        resultado.append({
            "fixture_id": str(oportunidad.get("fixture_id") or ""),
            "fecha": oportunidad.get("fecha"),
            "mercado": oportunidad.get("mercado"),
            "probabilidad": oportunidad.get("probabilidad"),
            "probabilidad_validada": oportunidad.get("probabilidad_validada") is True,
            "confianza_modelo": oportunidad.get("confianza_modelo"),
            "cuota": precio.get("cuota"),
            "casa": casa,
            "bookmaker_id": precio.get("bookmaker_id", cuotas.get("bookmaker_id")),
            "estado_cuota": precio.get("estado"),
            "cuota_capturada_en": precio.get("confirmada_en") or precio.get("actualizada_en"),
        })
    return resultado, sin_precio


def generar_reporte(predicciones, cuotas, ahora=None):
    oportunidades, sin_precio = adaptar_oportunidades(predicciones, cuotas)
    evaluadas = [evaluar_oportunidad(x, ahora=ahora) for x in oportunidades]
    combos = construir_combos_sombra(evaluadas)
    resumen = {
        "oportunidades_modelo": len(predicciones.get("oportunidades") or []),
        "oportunidades_con_precio_en_snapshot": len(oportunidades),
        "sin_precio_mapeado": sin_precio,
        "preferentes_aptas": sum(x.get("estado") == "PREFERENTE_APTA" for x in evaluadas),
        "secundarias_no_combinables": sum(x.get("estado") == "SECUNDARIA_NO_COMBINABLE" for x in evaluadas),
        "solo_registro_no_publicables": sum(x.get("estado") == "REGISTRADA_NO_PUBLICABLE" for x in evaluadas),
        "descartadas": sum(x.get("estado") == "DESCARTADA" for x in evaluadas),
        "combos_sombra_completos": len(combos),
    }
    return {
        "version": "auditoria_offline_cuotas_sombra_v1",
        "generado_en": (ahora or datetime.now(timezone.utc).isoformat()),
        "modo": "SOLO_LECTURA_SOMBRA_NO_PUBLICAR",
        "fuentes": {
            "predicciones_generado_en": predicciones.get("generado_en"),
            "cuotas_actualizado_en": cuotas.get("actualizado_en"),
            "casa": cuotas.get("casa"),
        },
        "garantias": {
            "consulta_api": False,
            "escritura_archivos_produccion": False,
            "modifica_vortex": False,
            "modifica_nebula": False,
            "modifica_historial": False,
            "envia_telegram": False,
        },
        "resumen": resumen,
        "oportunidades": evaluadas,
        "combos_sombra": combos,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predicciones", type=Path, default=PREDICCIONES)
    parser.add_argument("--cuotas", type=Path, default=CUOTAS)
    parser.add_argument("--ahora", help="Fecha ISO-8601 opcional para auditoría reproducible.")
    args = parser.parse_args()
    reporte = generar_reporte(leer_json(args.predicciones), leer_json(args.cuotas), args.ahora)
    json.dump(reporte, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
