#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seguimiento autónomo de CEREBRO. Solo lee fuentes comunes y no escribe VORTEX."""
import json
import math
import re
from pathlib import Path
from datetime import datetime, timezone

DATA = Path("datos")
ARCHIVO_PARTIDOS = DATA / "partidos.json"
ARCHIVO_HIST = DATA / "historico_resultados.json"
FINALES = {"FT", "AET", "PEN", "AWD", "WO"}

def ahora():
    return datetime.now(timezone.utc).isoformat()

def numero(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        n = float(v)
        return n if math.isfinite(n) and n >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None

def estadisticas_api(partido):
    """Normaliza estadísticas conservando cada equipo y el total del partido.

    API-Football entrega una lista de dos equipos; el histórico propio guarda
    un diccionario local/visitante. No se descarta el dato de un equipo solo
    porque el proveedor no haya publicado el dato del rival.
    """
    campos = ("corners", "amarillas", "rojas", "tiros_arco", "tiros_totales", "faltas")
    salida = {campo: None for campo in campos}
    por_equipo = {"local": {campo: None for campo in campos},
                  "visitante": {campo: None for campo in campos}}
    alias = {
        "corners": ("corners", "corner kicks", "corner"),
        "amarillas": ("amarillas", "yellow cards", "yellow card"),
        "rojas": ("rojas", "red cards", "red card"),
        "tiros_arco": ("tiros_arco", "shots on goal", "shots on target", "tiros a puerta", "tiros al arco"),
        "tiros_totales": ("tiros_totales", "total shots", "shots total", "tiros totales"),
        "faltas": ("faltas", "fouls", "fouls committed"),
    }

    bloques = partido.get("statistics") or partido.get("estadisticas")
    if isinstance(bloques, dict):
        lados = (bloques.get("local") or bloques.get("home") or {},
                 bloques.get("visitante") or bloques.get("away") or {})
        for lado, fuente in zip(("local", "visitante"), lados):
            if not isinstance(fuente, dict):
                continue
            normalizados = {str(k).strip().lower(): v for k, v in fuente.items()}
            for campo, nombres in alias.items():
                valor = next((numero(normalizados[n]) for n in nombres
                              if n in normalizados and numero(normalizados[n]) is not None), None)
                por_equipo[lado][campo] = valor

    elif isinstance(bloques, list):
        # API-Football ordena los bloques por equipo local y visitante.
        for indice, equipo in enumerate(bloques[:2]):
            if not isinstance(equipo, dict):
                continue
            lado = "local" if indice == 0 else "visitante"
            lista = equipo.get("statistics") or []
            for stat in lista:
                if not isinstance(stat, dict):
                    continue
                tipo = str(stat.get("type", "")).strip().lower()
                valor = numero(stat.get("value"))
                if valor is None:
                    continue
                for campo, nombres in alias.items():
                    if tipo in {n.lower() for n in nombres}:
                        por_equipo[lado][campo] = valor
                        break

    for campo in campos:
        a = por_equipo["local"].get(campo)
        b = por_equipo["visitante"].get(campo)
        if a is not None and b is not None:
            salida[campo] = a + b
    salida["por_equipo"] = por_equipo
    return salida

def construir_resultados():
    """Une resultados recientes e históricos sin perder estadísticas por equipo."""
    mapa = {}

    def combinar_estadisticas(base, nuevas):
        campos = ("corners", "amarillas", "rojas", "tiros_arco", "tiros_totales", "faltas")
        base = base if isinstance(base, dict) else {}
        nuevas = nuevas if isinstance(nuevas, dict) else {}
        lados = {}
        for lado in ("local", "visitante"):
            lados[lado] = {}
            for campo in campos:
                viejo = numero((base.get("por_equipo") or {}).get(lado, {}).get(campo))
                nuevo = numero((nuevas.get("por_equipo") or {}).get(lado, {}).get(campo))
                lados[lado][campo] = nuevo if nuevo is not None else viejo
        totales = {}
        for campo in campos:
            a, b = lados["local"][campo], lados["visitante"][campo]
            anterior_total = numero(base.get(campo))
            nuevo_total = numero(nuevas.get(campo))
            totales[campo] = nuevo_total if nuevo_total is not None else (
                a + b if a is not None and b is not None else anterior_total
            )
        totales["por_equipo"] = lados
        return totales

    partidos = leer(ARCHIVO_PARTIDOS, {}).get("partidos", [])
    for p in partidos if isinstance(partidos, list) else []:
        if not isinstance(p, dict):
            continue
        f = p.get("fixture") or {}
        estado = str((f.get("status") or {}).get("short") or "").upper()
        if estado not in FINALES:
            continue
        g = p.get("goals") or {}
        gl, gv = numero(g.get("home")), numero(g.get("away"))
        fid = f.get("id")
        if fid is not None and gl is not None and gv is not None:
            mapa[str(fid)] = {
                "fixture_id": fid, "goles_local": gl, "goles_visitante": gv,
                "estado": estado, "finalizado_en": ahora(),
                "estadisticas": estadisticas_api(p),
            }

    historico = leer(ARCHIVO_HIST, {})
    lista = historico if isinstance(historico, list) else historico.get("partidos", [])
    for p in lista if isinstance(lista, list) else []:
        if not isinstance(p, dict):
            continue
        fid = p.get("fixture_id")
        gl, gv = numero(p.get("goles_local")), numero(p.get("goles_visitante"))
        if fid is None or gl is None or gv is None:
            continue
        anterior = mapa.get(str(fid), {})
        stats_historicas = estadisticas_api(p)
        stats_combinadas = combinar_estadisticas(
            anterior.get("estadisticas"), stats_historicas
        )
        mapa[str(fid)] = {
            **anterior, "fixture_id": fid, "goles_local": gl,
            "goles_visitante": gv, "estadisticas": stats_combinadas,
            "estado": anterior.get("estado", p.get("estado", "FT")),
        }
    return mapa

def evaluar(mercado, resultado):
    nombre = str(mercado or "").strip().lower()
    gl, gv = resultado["goles_local"], resultado["goles_visitante"]
    total_goles = gl + gv
    if nombre in {"victoria local", "empate", "victoria visitante",
                  "doble oportunidad 1x", "doble oportunidad x2", "doble oportunidad 12"}:
        if nombre == "victoria local": return gl > gv
        if nombre == "empate": return gl == gv
        if nombre == "victoria visitante": return gl < gv
        if nombre == "doble oportunidad 1x": return gl >= gv
        if nombre == "doble oportunidad x2": return gv >= gl
        return gl != gv

    if "ambos" in nombre and "marcan" in nombre:
        ambos_marcan = gl > 0 and gv > 0
        if any(x in nombre for x in (" no", ": no", "no marcan")):
            return not ambos_marcan
        if any(x in nombre for x in (" sí", ": sí", " si", ": si", "yes")):
            return ambos_marcan
        return None

    m = re.search(r"(más de|menos de)\s*(\d+(?:\.\d+)?)\s*(.*)", nombre)
    if not m:
        return None
    lado, linea, categoria = m.group(1), float(m.group(2)), m.group(3)
    stats = resultado.get("estadisticas", {}) or {}
    por_equipo = stats.get("por_equipo", {}) if isinstance(stats, dict) else {}

    lado_equipo = None
    if re.search(r"\b(local|equipo local|home)\b", categoria):
        lado_equipo = "local"
    elif re.search(r"\b(visitante|equipo visitante|away)\b", categoria):
        lado_equipo = "visitante"

    if "gol" in categoria:
        valor = total_goles
    else:
        if "córner" in categoria or "corner" in categoria:
            campo = "corners"
        elif "amarilla" in categoria:
            campo = "amarillas"
        elif "roja" in categoria:
            campo = "rojas"
        elif "a puerta" in categoria or "al arco" in categoria or "shots on" in categoria or "tiro al arco" in categoria:
            campo = "tiros_arco"
        elif "falta" in categoria or "fouls" in categoria:
            campo = "faltas"
        elif "tiro" in categoria or "disparo" in categoria or "total shots" in categoria:
            campo = "tiros_totales"
        else:
            return None
        if lado_equipo:
            valor = (por_equipo.get(lado_equipo) or {}).get(campo)
        else:
            valor = stats.get(campo)
    if valor is None:
        return None
    return valor > linea if lado == "más de" else valor < linea


def leer(ruta, defecto):
    """Lee JSON de entrada sin modificar el archivo de origen."""
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defecto
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"JSON inválido en {ruta}; se detiene sin alterar datos: {exc}")
