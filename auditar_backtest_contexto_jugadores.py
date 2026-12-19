#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Auditoría de solo lectura para el backtest de contexto de jugadores.

No consulta APIs, no escribe archivos y no modifica probabilidades ni resultados.
Cuenta únicamente contextos cuya captura y entrenamiento son anteriores al kickoff.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARCHIVO = ROOT / "datos" / "backtest_contexto_jugadores.json"


def fecha(valor):
    try:
        dato = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if dato.tzinfo is None:
            dato = dato.replace(tzinfo=timezone.utc)
        return dato.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def contexto_con_datos(contexto):
    """Exige señales verificables de datos; 'disponible' por sí solo no basta."""
    if not isinstance(contexto, dict):
        return False
    if any(contexto.get(k) is True for k in (
        "estadisticas_individuales_disponibles",
        "bajas_verificadas",
        "alineacion_verificada",
    )):
        return True
    for lado in ("local", "visitante"):
        equipo = contexto.get(lado)
        if not isinstance(equipo, dict):
            continue
        stats = equipo.get("estadisticas_temporada")
        if isinstance(stats, dict) and any(v not in (None, "", [], {}) for v in stats.values()):
            return True
        for bloque in ("bajas", "alineacion"):
            dato = equipo.get(bloque)
            if isinstance(dato, dict) and dato.get("estado") == "disponible":
                jugadores = dato.get("jugadores")
                if dato.get("cantidad") not in (None, 0) or dato.get("titulares") not in (None, 0) or dato.get("suplentes") not in (None, 0) or (isinstance(jugadores, list) and bool(jugadores)):
                    return True
    return False


def contextos_prepartido(fila):
    """Devuelve los contextos útiles cuya captura y modelo son estrictamente prepartido."""
    kickoff = fecha(fila.get("fecha"))
    generado = fecha(fila.get("modelo_generado_en"))
    if not kickoff or not generado or generado >= kickoff:
        return []
    candidatos = []
    inicial = fila.get("snapshot_contexto")
    if isinstance(inicial, dict):
        candidatos.append((
            fila.get("contexto_capturado_en"),
            fila.get("modelo_entrenado_hasta"),
            inicial,
        ))
    for observacion in fila.get("observaciones_contexto") or []:
        if isinstance(observacion, dict):
            candidatos.append((
                observacion.get("capturado_en"),
                observacion.get("modelo_entrenado_hasta"),
                observacion.get("contexto"),
            ))
    validos = []
    for capturado_raw, entrenado_raw, contexto in candidatos:
        capturado, entrenado = fecha(capturado_raw), fecha(entrenado_raw)
        if (capturado and entrenado and capturado < kickoff
                and entrenado < kickoff and entrenado <= capturado
                and contexto_con_datos(contexto)):
            validos.append(contexto)
    return validos


def auditar(datos):
    if not isinstance(datos, dict) or not isinstance(datos.get("registros"), list):
        raise ValueError("El histórico no contiene una lista válida de registros.")
    registros = datos["registros"]
    cerrados = 0
    mercados_cerrados = 0
    cerrados_con_contexto = 0
    pares_evaluables_con_contexto = 0
    pendientes_con_contexto = 0
    con_contexto_prepartido = 0
    contextos_tardios_o_invalidos = 0
    probabilidades_experimentales = 0

    for fila in registros:
        if not isinstance(fila, dict):
            continue
        contextos = contextos_prepartido(fila)
        tiene_contexto = bool(contextos)
        if tiene_contexto:
            con_contexto_prepartido += 1
        elif fila.get("snapshot_contexto") or fila.get("observaciones_contexto"):
            contextos_tardios_o_invalidos += 1

        resultados = fila.get("resultados")
        resultados = resultados if isinstance(resultados, dict) else {}
        resultados_validos = {k: v for k, v in resultados.items() if isinstance(v, bool)}
        if resultados_validos:
            cerrados += 1
            mercados_cerrados += len(resultados_validos)
            if tiene_contexto:
                cerrados_con_contexto += 1
                base = fila.get("probabilidades_base")
                if isinstance(base, dict):
                    pares_evaluables_con_contexto += sum(
                        1 for mercado in resultados_validos
                        if mercado in base and isinstance(base[mercado], (int, float))
                    )
        elif tiene_contexto:
            pendientes_con_contexto += 1

        experimentales = fila.get("probabilidades_experimentales")
        if isinstance(experimentales, dict):
            probabilidades_experimentales += sum(
                1 for v in experimentales.values() if isinstance(v, (int, float))
            )

    return {
        "snapshots_totales": len(registros),
        "fixtures_con_resultado_real": cerrados,
        "mercados_con_resultado_real": mercados_cerrados,
        "fixtures_con_contexto_prepartido_valido": con_contexto_prepartido,
        "fixtures_cerrados_con_contexto_prepartido": cerrados_con_contexto,
        "pares_mercado_resultado_con_contexto": pares_evaluables_con_contexto,
        "fixtures_pendientes_con_contexto_prepartido": pendientes_con_contexto,
        "fixtures_con_contexto_tardio_o_invalido": contextos_tardios_o_invalidos,
        "probabilidades_experimentales_existentes": probabilidades_experimentales,
        "listo_para_backtest_de_impacto": pares_evaluables_con_contexto > 0,
        "modo": "solo_lectura",
    }


def main():
    if not ARCHIVO.exists():
        raise SystemExit(f"No existe {ARCHIVO}; no se crea un histórico vacío.")
    try:
        datos = json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"No se puede leer el histórico: {exc}") from exc
    print(json.dumps(auditar(datos), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
