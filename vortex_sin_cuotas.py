#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Registro sombra VORTEX sin cuotas; no modifica predicciones oficiales ni envía alertas."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ARCHIVO_ENTRADA = Path("datos/predicciones.json")
ARCHIVO_SALIDA = Path("datos/predicciones_sin_cuotas_vortex.json")
VERSION = "vortex_sombra_sin_cuotas_v1"
PROBABILIDAD_MINIMA = 65.0
CONFIANZAS_PERMITIDAS = {"Media", "Alta"}


def fecha_futura(valor, ahora):
    """Solo admite partidos con fecha/hora verificable posterior al momento de captura."""
    if not valor:
        return False
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        referencia = ahora if ahora.tzinfo else ahora.replace(tzinfo=timezone.utc)
        return fecha > referencia
    except (TypeError, ValueError, OverflowError):
        return False


def construir_registro(fuente, anterior=None, ahora=None):
    """Copia únicamente oportunidades ya elegibles por el selector VORTEX."""
    ahora = ahora or datetime.now(timezone.utc)
    anterior = anterior if isinstance(anterior, dict) else {}
    existentes = anterior.get("pronosticos", [])
    existentes = existentes if isinstance(existentes, list) else []
    contextos = anterior.get("contexto_jugadores_por_fixture", {})
    contextos = dict(contextos) if isinstance(contextos, dict) else {}
    por_id = {}
    for previo in existentes:
        if not isinstance(previo, dict) or not previo.get("id"):
            continue
        previo = dict(previo)
        contexto_legacy = previo.pop("contexto_jugadores", None)
        fixture_legacy = previo.get("fixture_id")
        if contexto_legacy and fixture_legacy is not None:
            contextos.setdefault(str(fixture_legacy), contexto_legacy)
        por_id[previo["id"]] = previo
    nuevos = 0
    descartados = 0
    partidos = fuente.get("predicciones", []) if isinstance(fuente, dict) else []
    if not isinstance(partidos, list):
        partidos = []

    for partido in partidos:
        if not isinstance(partido, dict):
            continue
        candidatos = partido.get("selector_oportunidades", [])
        if not isinstance(candidatos, list):
            continue
        for candidato in candidatos:
            if not isinstance(candidato, dict):
                continue
            try:
                prob = float(candidato.get("probabilidad"))
            except (TypeError, ValueError):
                descartados += 1
                continue
            confianza = candidato.get("confianza_modelo", partido.get("confianza"))
            fecha_partido = partido.get("fecha", candidato.get("fecha"))
            if not fecha_futura(fecha_partido, ahora):
                descartados += 1
                continue
            if (prob < PROBABILIDAD_MINIMA or prob > 100
                    or confianza not in CONFIANZAS_PERMITIDAS):
                descartados += 1
                continue
            fixture_id = partido.get("fixture_id", candidato.get("fixture_id"))
            mercado = str(candidato.get("mercado") or "").strip()
            if fixture_id is None or not mercado:
                descartados += 1
                continue
            contexto = partido.get("contexto_jugadores", {})
            if contexto:
                contextos[str(fixture_id)] = contexto
            pid = f"{VERSION}:{fixture_id}:{mercado.casefold()}"
            fila = {
                "id": pid,
                "modelo_version": VERSION,
                "fixture_id": str(fixture_id),
                "fecha": fecha_partido,
                "liga": partido.get("liga", candidato.get("liga")),
                "pais": partido.get("pais", candidato.get("pais")),
                "local": partido.get("local", candidato.get("local")),
                "visitante": partido.get("visitante", candidato.get("visitante")),
                "mercado": mercado,
                "probabilidad": round(prob, 1),
                "confianza_modelo": confianza,
                "estado_probabilidad": candidato.get("estado_probabilidad"),
                "metodo_probabilidad": candidato.get("metodo_probabilidad"),
                "modelo_origen": candidato.get("modelo_origen"),
                "contexto_jugadores_ref": str(fixture_id) if contexto else None,
                "cuota_casa": None,
                "cuota_1xbet": None,
                "valor_esperado_pct": None,
                "cuota_confirmada_en": None,
                "modo": "PREDICCION_SIN_CUOTAS",
                "capturado_en": ahora.isoformat(),
                "resultado": None,
                "evaluado_en": None,
                "fuente_probabilidad": "selector_oportunidades VORTEX; sin recalcular ni modificar filtros",
            }
            previo = por_id.get(pid)
            if previo:
                # No sobrescribir cierres históricos ni su captura original.
                if previo.get("resultado") in (0, 1):
                    continue
                fila["capturado_en"] = previo.get("capturado_en") or fila["capturado_en"]
                fila["resultado"] = previo.get("resultado")
                fila["evaluado_en"] = previo.get("evaluado_en")
            else:
                nuevos += 1
            por_id[pid] = fila

    pronosticos = sorted(
        por_id.values(),
        key=lambda p: (str(p.get("fecha") or ""), str(p.get("id") or "")),
    )
    cerrados = [p for p in pronosticos if p.get("resultado") in (0, 1)]
    aciertos = sum(p.get("resultado") == 1 for p in cerrados)
    return {
        "version": 1,
        "modelo": VERSION,
        "modo": "sombra_estadistica_sin_cuotas",
        "generado_en": ahora.isoformat(),
        "interviene_en_predicciones_oficiales": False,
        "modifica_historial_oficial": False,
        "envia_telegram": False,
        "utiliza_cuotas": False,
        "fuente_vortex_generada_en": fuente.get("generado_en") if isinstance(fuente, dict) else None,
        "resumen": {
            "partidos_fuente": len(partidos),
            "pronosticos_registrados": len(pronosticos),
            "nuevos_en_ejecucion": nuevos,
            "descartados_por_validacion": descartados,
            "pendientes": len(pronosticos) - len(cerrados),
            "evaluados": len(cerrados),
            "aciertos": aciertos,
            "fallos": len(cerrados) - aciertos,
            "acierto_pct": round(aciertos / len(cerrados) * 100, 2) if cerrados else None,
            "probabilidad_minima_pct": PROBABILIDAD_MINIMA,
            "confianzas_permitidas": sorted(CONFIANZAS_PERMITIDAS),
        },
        "contexto_jugadores_por_fixture": contextos,
        "pronosticos": pronosticos,
    }


def ejecutar(entrada=ARCHIVO_ENTRADA, salida=ARCHIVO_SALIDA):
    fuente = json.loads(Path(entrada).read_text(encoding="utf-8"))
    anterior = {}
    destino = Path(salida)
    if destino.exists():
        anterior = json.loads(destino.read_text(encoding="utf-8"))
    resultado = construir_registro(fuente, anterior)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(destino.suffix + ".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporal, destino)
    print(json.dumps(resultado["resumen"], ensure_ascii=False))
    return resultado


if __name__ == "__main__":
    ejecutar()
