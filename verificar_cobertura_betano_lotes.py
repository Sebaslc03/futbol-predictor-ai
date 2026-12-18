"""Diagnóstico read-only de cobertura Betano por partido y competición."""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://v3.football.api-sports.io"
BOOKMAKER_ID = 32
NOMBRE_CASA = "Betano"
RUTA_PREDICCIONES = Path("datos/predicciones.json")
RUTA_REPORTE = Path("datos/cobertura_betano_lote.json")
VENTANA_HORAS = 168
PROB_MINIMA = 65.0
MERCADOS_EXACTOS = {
    "Victoria local", "Empate", "Victoria visitante",
    "Doble oportunidad 1X", "Doble oportunidad X2", "Doble oportunidad 12",
    "Ambos marcan: Sí", "Ambos marcan: No",
}

def mercado_cotizable(mercado):
    """Solo mercados que actualizar_cuotas_betano.py puede mapear sin ambigüedad."""
    texto = str(mercado or "").strip()
    if texto in MERCADOS_EXACTOS:
        return True
    patrones = (
        r"(?:Más|Menos) de \d+(?:\.\d+)? goles",
        r"(?:Más|Menos) de \d+(?:\.\d+)? córners(?: del (?:local|visitante))?",
        r"(?:Más|Menos) de \d+(?:\.\d+)? tiros totales",
        r"(?:Más|Menos) de \d+(?:\.\d+)? disparos a puerta",
    )
    return any(re.fullmatch(p, texto, re.IGNORECASE) for p in patrones)

def parsear_fecha(valor):
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None

def filtrar_candidatos(oportunidades, ahora, ventana_horas=VENTANA_HORAS, prob_minima=PROB_MINIMA):
    corte = ahora.timestamp() + ventana_horas * 3600
    salida, vistos = [], set()
    for item in oportunidades:
        if not isinstance(item, dict) or item.get("probabilidad_validada") is not True:
            continue
        try:
            prob = float(item.get("probabilidad"))
        except (TypeError, ValueError):
            continue
        fecha = parsear_fecha(item.get("fecha"))
        fixture = str(item.get("fixture_id") or "").strip()
        if (prob < prob_minima or not mercado_cotizable(item.get("mercado"))
                or fecha is None or not ahora.timestamp() <= fecha.timestamp() <= corte
                or not fixture or not fixture.isdigit() or fixture in vistos):
            continue
        vistos.add(fixture)
        salida.append({
            "fixture_id": fixture, "liga": item.get("liga") or "Sin liga",
            "pais": item.get("pais"), "local": item.get("local"),
            "visitante": item.get("visitante"), "fecha": item.get("fecha"),
            "probabilidad": prob, "mercado": item.get("mercado"),
        })
    return salida

def muestra_estratificada(candidatos, limite=12):
    grupos = defaultdict(list)
    for c in candidatos:
        grupos[str(c["liga"])].append(c)
    for items in grupos.values():
        items.sort(key=lambda x: x.get("fecha") or "")
    ligas = sorted(grupos, key=lambda x: (-len(grupos[x]), x))
    muestra, indices = [], {liga: 0 for liga in ligas}
    while len(muestra) < limite:
        avance = False
        for liga in ligas:
            i = indices[liga]
            if i < len(grupos[liga]):
                muestra.append(grupos[liga][i])
                indices[liga] += 1
                avance = True
                if len(muestra) == limite:
                    break
        if not avance:
            break
    return muestra

def betano_en_libros(bookmakers):
    for b in bookmakers or []:
        if not isinstance(b, dict):
            continue
        if str(b.get("id")) == str(BOOKMAKER_ID):
            return True
        if str(b.get("name") or "").strip().casefold() == NOMBRE_CASA.casefold():
            return True
    return False

def llamar_api(params, clave, timeout=15):
    url = BASE_URL + "/odds?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"x-apisports-key": clave})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
            remaining = response.headers.get("x-ratelimit-requests-remaining")
        if not isinstance(data, dict) or data.get("errors") or not isinstance(data.get("response"), list):
            return None, f"Respuesta API inválida o con errores: {data.get('errors') if isinstance(data, dict) else 'formato inesperado'}", remaining
        return data["response"], None, remaining
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            body = {}
        return None, f"HTTP {exc.code}: {body.get('errors') or exc.reason}", None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return None, f"Error de red/respuesta: {exc}", None

def verificar_partido(candidato, clave, pausa=1.2):
    fila = {**candidato, "betano_multi": False, "betano_dirigida": False,
            "casas": [], "estado_consulta": "error", "errores": [],
            "requests_restantes": None, "mercados_betano": []}
    eventos, error, remaining = llamar_api({"fixture": fila["fixture_id"]}, clave)
    fila["requests_restantes"] = remaining
    if error:
        fila["errores"].append({"consulta": "multi_casa", "detalle": error})
        return fila
    evento = next((e for e in eventos if isinstance(e, dict)), None)
    if evento:
        libros = evento.get("bookmakers") or []
        fila["casas"] = [{"id": b.get("id"), "name": b.get("name")}
                         for b in libros if isinstance(b, dict)]
        fila["betano_multi"] = betano_en_libros(libros)
    # Una lista vacía no es un error: consultar también el bookmaker 32.
    if not fila["betano_multi"]:
        time.sleep(pausa)
        eventos, error, remaining = llamar_api(
            {"fixture": fila["fixture_id"], "bookmaker": BOOKMAKER_ID}, clave)
        if remaining is not None:
            fila["requests_restantes"] = remaining
        if error:
            fila["errores"].append({"consulta": "Betano_ID_32", "detalle": error})
        else:
            for evento in eventos:
                if not isinstance(evento, dict):
                    continue
                for libro in evento.get("bookmakers") or []:
                    if betano_en_libros([libro]):
                        fila["betano_dirigida"] = True
                        fila["mercados_betano"].extend(
                            b.get("name") for b in libro.get("bets", []) if isinstance(b, dict))
    fila["estado_consulta"] = (
        "error" if fila["errores"] else
        "betano_encontrado" if fila["betano_multi"] or fila["betano_dirigida"] else
        "sin_betano_en_respuesta")
    time.sleep(pausa)
    return fila

def resumen_verificacion(filas):
    ligas = defaultdict(lambda: {"probados": 0, "consultas_con_error": 0, "con_betano": 0, "fixture_ids": []})
    validas = errores = con_betano = 0
    for f in filas:
        liga = f.get("liga") or "Sin liga"
        ligas[liga]["probados"] += 1
        ligas[liga]["fixture_ids"].append(f.get("fixture_id"))
        if f.get("errores") or f.get("estado_consulta") == "error":
            errores += 1
            ligas[liga]["consultas_con_error"] += 1
            continue
        validas += 1
        if f.get("betano_multi") or f.get("betano_dirigida"):
            con_betano += 1
            ligas[liga]["con_betano"] += 1
    sin_betano = validas - con_betano
    if not filas:
        veredicto = "sin_candidatos_validados"
    elif errores:
        veredicto = "diagnostico_incompleto_por_errores_api"
    elif validas and con_betano == validas:
        veredicto = "betano_presente_en_todos_los_consultados"
    elif con_betano == 0 and validas >= 8:
        veredicto = "sin_betano_en_muestra_de_8_o_mas_partidos"
    elif con_betano == 0:
        veredicto = "sin_betano_en_muestra_pequena"
    else:
        veredicto = "presencia_parcial_betano_por_partido"
    return {"total_probados": len(filas), "consultas_validas": validas,
            "consultas_con_error": errores, "con_betano": con_betano,
            "sin_betano_en_respuesta": sin_betano, "por_liga": dict(ligas),
            "veredicto": veredicto}

def main():
    parser = argparse.ArgumentParser(description="Diagnóstico read-only de cobertura Betano por liga")
    parser.add_argument("--limite", type=int, default=int(os.getenv("LIMITE_PARTIDOS", "12")))
    parser.add_argument("--pausa", type=float, default=1.2)
    parser.add_argument("--predicciones", default=str(RUTA_PREDICCIONES))
    parser.add_argument("--salida", default=str(RUTA_REPORTE))
    args = parser.parse_args()
    if not 1 <= args.limite <= 15:
        parser.error("--limite debe estar entre 1 y 15; máximo absoluto: 15 partidos")
    if not 0.5 <= args.pausa <= 10:
        parser.error("--pausa debe estar entre 0.5 y 10 segundos")
    clave = os.getenv("API_FOOTBALL_KEY", "").strip()
    if not clave:
        print("Falta API_FOOTBALL_KEY.", file=sys.stderr)
        return 2
    try:
        datos = json.loads(Path(args.predicciones).read_text(encoding="utf-8"))
        if not isinstance(datos, dict) or not isinstance(datos.get("oportunidades"), list):
            raise ValueError("Se esperaba un objeto con 'oportunidades' como lista")
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"No se pudieron leer las predicciones: {exc}", file=sys.stderr)
        return 2
    ahora = datetime.now(timezone.utc)
    candidatos = filtrar_candidatos(datos["oportunidades"], ahora)
    muestra = muestra_estratificada(candidatos, args.limite)
    filas = []
    for c in muestra:
        fila = verificar_partido(c, clave, args.pausa)
        filas.append(fila)
        estado = "BETANO" if fila["betano_multi"] or fila["betano_dirigida"] else (
            "ERROR API" if fila["errores"] else "sin Betano en respuesta")
        print(f"{c.get('local')} vs {c.get('visitante')} · {c['liga']}: {estado}")
    resumen = resumen_verificacion(filas)
    reporte = {
        "esquema": "cobertura_betano_lote_v2", "generado_en": ahora.isoformat(),
        "parametros": {"limite": args.limite, "ventana_horas": VENTANA_HORAS,
                       "probabilidad_minima": PROB_MINIMA, "bookmaker_id": BOOKMAKER_ID},
        **resumen, "partidos": filas,
        "notas": "El resultado describe únicamente lo que API-Football entregó para esta muestra; no demuestra ausencia global. No modifica cuotas ni CEREBRO.",
    }
    Path(args.salida).parent.mkdir(parents=True, exist_ok=True)
    Path(args.salida).write_text(json.dumps(reporte, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RESUMEN:", json.dumps({k: resumen[k] for k in
          ("veredicto", "total_probados", "consultas_validas", "consultas_con_error",
           "con_betano", "sin_betano_en_respuesta")}, ensure_ascii=False))
    print("Reporte guardado en", args.salida)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
