#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Detecta discrepancias entre Bet365, el consenso de otras casas y VORTEX."""
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

PREDICCIONES = Path("datos/predicciones.json")
CUOTAS = Path("datos/cuotas_bet365.json")
REFERENCIAS = Path("datos/referencias_cuotas.json")
SALIDA = Path("datos/alertas_errores_cuota.json")
UMBRAL_DESVIACION = 0.20
ANTIGUEDAD_MAXIMA_ALERTA_MIN = 120
ANTIGUEDAD_MAXIMA_OPERABLE_MIN = 10
ANTIGUEDAD_REFERENCIA_MAXIMA_MIN = 10
MIN_CASAS_REFERENCIA = 2


def fecha_valida(valor):
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def numero(valor):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def referencias_validas(lista, ahora):
    por_casa = {}
    if not isinstance(lista, list):
        return []
    for item in lista:
        if not isinstance(item, dict):
            continue
        casa = str(item.get("casa") or "").strip()
        cuota = numero(item.get("cuota"))
        sello = fecha_valida(item.get("actualizada_en"))
        if not casa or casa.casefold() == "bet365" or cuota is None or cuota <= 1 or not sello:
            continue
        edad = (ahora - sello).total_seconds() / 60
        if edad < -2 or edad > ANTIGUEDAD_REFERENCIA_MAXIMA_MIN:
            continue
        # Una casa cuenta una sola vez por mercado: evita ponderarla por duplicados.
        por_casa[casa.casefold()] = {"casa": casa, "cuota": cuota, "edad_min": max(0, edad)}
    return list(por_casa.values())


def analizar(predicciones, cuotas, ahora=None, referencias=None):
    ahora = (ahora or datetime.now(timezone.utc)).astimezone(timezone.utc)
    oportunidades = predicciones.get("oportunidades", []) if isinstance(predicciones, dict) else []
    partidos = cuotas.get("partidos", {}) if isinstance(cuotas, dict) else {}
    alertas, revisadas = [], 0
    omitidas = {"sin_cuota_confirmada": 0, "cuota_antigua": 0, "datos_invalidos": 0}

    if not isinstance(oportunidades, list):
        oportunidades = []
    if not isinstance(partidos, dict):
        partidos = {}

    for op in oportunidades:
        if not isinstance(op, dict):
            omitidas["datos_invalidos"] += 1
            continue
        fid = str(op.get("fixture_id", "")).strip()
        mercado = str(op.get("mercado", "")).strip()
        partido = partidos.get(fid, {})
        dato = (partido.get("cuotas") or {}).get(mercado, {}) if isinstance(partido, dict) else {}
        if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
            omitidas["sin_cuota_confirmada"] += 1
            continue

        confirmacion = fecha_valida(dato.get("confirmada_en") or dato.get("actualizada_en"))
        prob_pct, cuota = numero(op.get("probabilidad")), numero(dato.get("cuota"))
        if not confirmacion or prob_pct is None or cuota is None or not 0 < prob_pct < 100 or cuota <= 1:
            omitidas["datos_invalidos"] += 1
            continue
        edad = (ahora - confirmacion).total_seconds() / 60
        if edad < -2:
            omitidas["datos_invalidos"] += 1
            continue
        if edad > ANTIGUEDAD_MAXIMA_ALERTA_MIN:
            omitidas["cuota_antigua"] += 1
            continue

        revisadas += 1
        justa = 1 / (prob_pct / 100)
        desviacion_modelo = cuota / justa - 1
        ev = ((prob_pct / 100) * cuota - 1) * 100
        referencias_partido = (
            (referencias or {}).get("partidos", {}).get(fid, {})
            if isinstance(referencias, dict) else {}
        )
        lista_referencias = referencias_partido.get(mercado)
        if lista_referencias is None and isinstance(partido, dict):
            # Compatibilidad temporal con archivos antiguos mientras se migra el JSON.
            lista_referencias = (partido.get("referencias_mercado") or {}).get(mercado, [])
        refs = referencias_validas(lista_referencias or [], ahora)
        consenso = statistics.median(x["cuota"] for x in refs) if refs else None
        desviacion_consenso = cuota / consenso - 1 if consenso else None
        corroborada = (
            len(refs) >= MIN_CASAS_REFERENCIA
            and desviacion_consenso is not None
            and desviacion_consenso >= UMBRAL_DESVIACION
        )

        if desviacion_modelo < UMBRAL_DESVIACION and not corroborada:
            continue
        if corroborada:
            estado = "anomalia_corroborrada_por_mercado"
            nivel = "alta"
            motivo = (
                f"Bet365 ofrece {desviacion_consenso * 100:.1f}% más que la mediana "
                f"de {len(refs)} casas de referencia recientes."
            )
        else:
            estado = "posible_anomalia_modelo"
            nivel = "revisar"
            motivo = (
                "La cuota supera en al menos 20% la cuota justa estimada por VORTEX, "
                "pero el mercado de otras casas no confirma la diferencia."
            )

        reciente = edad <= ANTIGUEDAD_MAXIMA_OPERABLE_MIN
        alertas.append({
            "fixture_id": op.get("fixture_id"), "fecha": op.get("fecha"),
            "liga": op.get("liga"), "local": op.get("local"),
            "visitante": op.get("visitante"), "mercado": mercado,
            "probabilidad_vortex": round(prob_pct, 2),
            "cuota_bet365": round(cuota, 3),
            "cuota_justa_modelo": round(justa, 3),
            "diferencia_vs_justa_pct": round(desviacion_modelo * 100, 1),
            "valor_esperado_estimado_pct": round(ev, 1),
            "cuota_referencia_mediana": round(consenso, 3) if consenso else None,
            "diferencia_vs_referencia_pct": round(desviacion_consenso * 100, 1) if desviacion_consenso is not None else None,
            "casas_referencia": refs,
            "numero_casas_referencia": len(refs),
            "confirmada_en": confirmacion.isoformat(),
            "edad_cuota_minutos": round(max(0, edad), 1),
            "estado": estado, "nivel": nivel,
            "precio_reciente_para_verificacion": reciente,
            # Ni el consenso de mercado permite certificar la política interna de Bet365.
            "error_bet365_confirmado": False,
            "motivo": motivo,
            "siguiente_paso": "Comprueba que el mismo mercado y selección sigan disponibles en Bet365 y confirma el precio en la pantalla de apuesta.",
            "advertencia": "Una anomalía respaldada por otras casas no garantiza que Bet365 acepte la apuesta; puede cambiar el precio, limitarla o anularla.",
        })

    alertas.sort(key=lambda x: (
        x["estado"] == "anomalia_corroborrada_por_mercado",
        x["precio_reciente_para_verificacion"],
        x["diferencia_vs_referencia_pct"] or x["diferencia_vs_justa_pct"],
    ), reverse=True)
    return {
        "fuente": "API-Football: cuotas Bet365 y casas de referencia; modelo VORTEX",
        "generado_en": ahora.isoformat(), "estado": "analisis_completado",
        "cuotas_revisadas": revisadas, "total_posibles_anomalias": len(alertas),
        "total_anomalias_corroborradas": sum(a["estado"] == "anomalia_corroborrada_por_mercado" for a in alertas),
        "total_precios_recientes": sum(a["precio_reciente_para_verificacion"] for a in alertas),
        "omitidas": omitidas,
        "limites": {
            "desviacion_minima_pct": 20,
            "antiguedad_maxima_alerta_minutos": ANTIGUEDAD_MAXIMA_ALERTA_MIN,
            "antiguedad_maxima_referencia_minutos": ANTIGUEDAD_REFERENCIA_MAXIMA_MIN,
            "casas_minimas_para_corroborrar": MIN_CASAS_REFERENCIA,
        },
        "capacidad_confirmacion": {
            "errores_bet365_confirmados": False,
            "razon": "Las cuotas comparadas son referencias de mercado; solo Bet365 puede confirmar aceptación y validez final del precio.",
        },
        "nota": "Corroborada significa que al menos dos casas distintas ofrecen una cuota inferior de referencia reciente. No demuestra un error técnico de Bet365 ni garantiza que la apuesta sea aceptada.",
        "alertas": alertas,
    }


def main():
    if not PREDICCIONES.exists() or not CUOTAS.exists():
        resultado = {"estado": "datos_insuficientes", "total_posibles_anomalias": 0, "alertas": [],
                     "nota": "Se requieren datos/predicciones.json y datos/cuotas_bet365.json."}
    else:
        try:
            pred = json.loads(PREDICCIONES.read_text(encoding="utf-8"))
            odds = json.loads(CUOTAS.read_text(encoding="utf-8"))
            referencias = {}
            if REFERENCIAS.exists():
                try:
                    referencias = json.loads(REFERENCIAS.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    print("ADVERTENCIA: referencias auxiliares ilegibles; detector continuará sin consenso externo.")
            resultado = analizar(pred, odds, referencias=referencias)
        except (OSError, json.JSONDecodeError) as exc:
            resultado = {"estado": "error_lectura_datos", "total_posibles_anomalias": 0,
                         "alertas": [], "detalle": str(exc)}
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    temporal = SALIDA.with_suffix(".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(SALIDA)
    print("VORTEX AI - RADAR DE ANOMALÍAS MULTI-CASA")
    print("Cuotas Bet365 revisadas:", resultado.get("cuotas_revisadas", 0))
    print("Posibles anomalías:", resultado.get("total_posibles_anomalias", 0))
    print("Anomalías corroboradas por mercado:", resultado.get("total_anomalias_corroborradas", 0))
    print("Errores Bet365 confirmados: 0 (requiere aceptación confirmada por Bet365)")


if __name__ == "__main__":
    main()
