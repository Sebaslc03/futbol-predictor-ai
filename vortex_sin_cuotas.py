#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Registro sombra VORTEX sin cuotas; no modifica predicciones oficiales ni envía alertas."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import seguimiento_predicciones as seguimiento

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



ESTADOS_FINALIZADOS = {"FT", "AET", "PEN", "AWD", "WO"}


def evaluar_mercado(mercado, partido):
    """Devuelve 1/0 si el mercado puede comprobarse con el resultado real; None si faltan datos."""
    import re
    nombre = str(mercado or "").strip()
    estado = str(partido.get("estado") or "").upper()
    if estado not in ESTADOS_FINALIZADOS:
        return None, "PARTIDO_NO_FINALIZADO"
    gh, ga = partido.get("goles_local"), partido.get("goles_visitante")
    if gh is None or ga is None:
        return None, "RESULTADO_NO_DISPONIBLE"
    gh, ga = int(gh), int(ga)
    if nombre == "Victoria local":
        return int(gh > ga), "EVALUADO"
    if nombre.startswith("Doble oportunidad "):
        signo = nombre.split()[-1].upper()
        ok = {"1X": gh >= ga, "X2": ga >= gh, "12": gh != ga}.get(signo)
        return (int(ok), "EVALUADO") if ok is not None else (None, "MERCADO_NO_SOPORTADO")
    if nombre.startswith("Ambos marcan:"):
        opcion = nombre.split(":", 1)[1].strip().casefold()
        ambos = gh > 0 and ga > 0
        if opcion in {"sí", "si"}:
            return int(ambos), "EVALUADO"
        if opcion == "no":
            return int(not ambos), "EVALUADO"
        return None, "MERCADO_NO_SOPORTADO"

    match = re.match(r"^(Más|Menos) de ([0-9]+(?:\.[0-9]+)?) (.+)$", nombre, re.IGNORECASE)
    if not match:
        return None, "MERCADO_NO_SOPORTADO"
    lado, linea_txt, categoria = match.groups()
    linea = float(linea_txt)
    categoria = categoria.casefold().strip()
    stats = partido.get("estadisticas")
    if categoria == "goles":
        total = gh + ga
    else:
        if not isinstance(stats, dict):
            return None, "SIN_ESTADISTICAS"
        lados = stats.get("por_equipo") or {}
        local = stats.get("local") or lados.get("local") or {}
        visitante = stats.get("visitante") or lados.get("visitante") or {}
        sufijo = ""
        for s in (" del local", " del visitante"):
            if categoria.endswith(s):
                sufijo = s
                categoria = categoria[:-len(s)].strip()
                break
        campos = {
            "córners": "corners", "faltas": "faltas",
            "tiros totales": "tiros_totales", "disparos a puerta": "tiros_arco",
            "tarjetas amarillas": "amarillas", "tarjetas rojas": "rojas",
        }
        campo = campos.get(categoria)
        if not campo:
            return None, "MERCADO_NO_SOPORTADO"
        if sufijo == " del local":
            total = local.get(campo)
        elif sufijo == " del visitante":
            total = visitante.get(campo)
        else:
            a, b = local.get(campo), visitante.get(campo)
            total = a + b if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
        if not isinstance(total, (int, float)):
            return None, "SIN_ESTADISTICAS"
    acierto = total > linea if lado.casefold() == "más" else total < linea
    return int(acierto), "EVALUADO"


def resolver_resultados(pronosticos, historico, ahora):
    partidos = historico.get("partidos", []) if isinstance(historico, dict) else []
    por_fixture = {str(p.get("fixture_id")): p for p in partidos if isinstance(p, dict) and p.get("fixture_id") is not None}
    evaluados = 0
    sin_datos = 0
    for p in pronosticos:
        if p.get("resultado") in (0, 1):
            continue
        real = por_fixture.get(str(p.get("fixture_id")))
        if not real:
            continue
        estado = str(real.get("estado") or "").upper()
        p["estado_partido"] = estado or None
        if estado not in ESTADOS_FINALIZADOS:
            continue
        resultado, motivo = evaluar_mercado(p.get("mercado"), real)
        p["resultado_estado"] = motivo
        if resultado in (0, 1):
            p["resultado"] = resultado
            p["evaluado_en"] = ahora.isoformat()
            p["fuente_resultado"] = "historico_resultados.json · resultado real API-Football"
            p["resultado_real"] = {
                "goles_local": real.get("goles_local"),
                "goles_visitante": real.get("goles_visitante"),
                "estadisticas": real.get("estadisticas"),
                "estado": estado,
            }
            evaluados += 1
        elif motivo == "SIN_ESTADISTICAS":
            sin_datos += 1
    return evaluados, sin_datos


def construir_registro(fuente, anterior=None, ahora=None, historico=None):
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
                fila["resultado_real"] = previo.get("resultado_real")
                fila["resultado_estado"] = previo.get("resultado_estado")
                fila["fuente_resultado"] = previo.get("fuente_resultado")
                fila["estado_partido"] = previo.get("estado_partido")
            else:
                nuevos += 1
            por_id[pid] = fila

    pronosticos = sorted(
        por_id.values(),
        key=lambda p: (str(p.get("fecha") or ""), str(p.get("id") or "")),
    )
    evaluados_ejecucion, sin_datos = resolver_resultados(pronosticos, historico or {}, ahora)
    cerrados = [p for p in pronosticos if p.get("resultado") in (0, 1)]
    aciertos = sum(p.get("resultado") == 1 for p in cerrados)
    pendientes = sum(
        p.get("resultado") not in (0, 1) and fecha_futura(p.get("fecha"), ahora)
        for p in pronosticos
    )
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
            "pendientes": pendientes,
            "partidos_finalizados_sin_datos": sin_datos,
            "evaluados_en_ejecucion": evaluados_ejecucion,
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
    # La misma unión de resultados verificados que utiliza la auditoría oficial:
    # incluye finales recientes de partidos.json y el histórico consolidado.
    historico = {"partidos": list(seguimiento.construir_resultados().values())}
    resultado = construir_registro(fuente, anterior, historico=historico)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(destino.suffix + ".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporal, destino)
    print(json.dumps(resultado["resumen"], ensure_ascii=False))
    return resultado


if __name__ == "__main__":
    ejecutar()
