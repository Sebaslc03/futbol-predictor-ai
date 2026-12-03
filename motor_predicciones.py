
import json
import math
import sys
from pathlib import Path
from datetime import datetime, timezone

CARPETA = Path("datos")
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"
ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_SALIDA = CARPETA / "predicciones.json"

MAX_PARTIDOS_EQUIPO = 10
MIN_PARTIDOS_EQUIPO = 5
MIN_PARTIDOS_REFERENCIA = 15
UMBRAL_PROBABILIDAD = 0.70

def cargar_json(ruta):
    if not ruta.exists():
        raise FileNotFoundError(f"No existe el archivo: {ruta}")
    with ruta.open("r", encoding="utf-8") as archivo:
        return json.load(archivo)

def convertir_fecha(fecha):
    if not fecha:
        return None
    try:
        return datetime.fromisoformat(fecha.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None

def promedio(valores):
    return sum(valores) / len(valores) if valores else 0.0

def poisson(lam, max_goles=10):
    probabilidades = []
    for goles in range(max_goles):
        prob = math.exp(-lam) * (lam ** goles) / math.factorial(goles)
        probabilidades.append(prob)
    probabilidades.append(max(0.0, 1.0 - sum(probabilidades)))
    return probabilidades

def calcular_probabilidad_over_under(media_esperada, linea):
    prob_menor_o_igual = 0.0
    limite = int(linea)
    for i in range(limite + 1):
        prob_menor_o_igual += math.exp(-media_esperada) * (media_esperada ** i) / math.factorial(i)
    
    prob_over = max(0.0, 1.0 - prob_menor_o_igual)
    prob_under = prob_menor_o_igual
    
    return prob_over, prob_under

def media_ajustada(registros, campo, referencia, fuerza=4):
    valores = [
        r[campo] for r in registros
        if r.get(campo) is not None
    ]
    return (
        sum(valores) + fuerza * referencia
    ) / (len(valores) + fuerza)

def obtener_muestra(historial_equipos, equipo_id, fecha_partido, rol):
    registros = historial_equipos.get(str(equipo_id), [])
    anteriores = [
        r for r in registros
        if r["fecha"] is not None and r["fecha"] < fecha_partido
    ]
    anteriores.sort(key=lambda r: r["fecha"], reverse=True)
    recientes = anteriores[:MAX_PARTIDOS_EQUIPO]
    especificos = [r for r in recientes if r["rol"] == rol]
    muestra = especificos if len(especificos) >= 2 else recientes
    return muestra, len(anteriores)

def obtener_base(competicion, fecha_partido, historial_ligas, historial_global):
    partidos_liga = [
        p for p in historial_ligas.get(str(competicion), [])
        if p["fecha"] is not None and p["fecha"] < fecha_partido
    ]
    partidos_globales = [
        p for p in historial_global
        if p["fecha"] is not None and p["fecha"] < fecha_partido
    ]
    if len(partidos_liga) >= 10:
        referencia = partidos_liga
        origen = "competición"
    elif len(partidos_globales) >= 30:
        referencia = partidos_globales
        origen = "global"
    else:
        referencia = partidos_globales
        origen = "referencia provisional"

    if referencia:
        base_local = promedio([p["goles_local"] for p in referencia])
        base_visitante = promedio([p["goles_visitante"] for p in referencia])
        base_local = max(0.4, min(base_local, 3.5))
        base_visitante = max(0.4, min(base_visitante, 3.5))
    else:
        base_local = 1.35
        base_visitante = 1.10

    return base_local, base_visitante, len(referencia), origen

def calcular_probabilidades(lambda_local, lambda_visitante):
    local = poisson(lambda_local)
    visitante = poisson(lambda_visitante)
    victoria_local, empate, victoria_visitante, ambos_marcan = 0.0, 0.0, 0.0, 0.0
    totales = [0.0] * 21
    marcador = (0, 0)
    prob_marcador = -1.0

    for goles_local, p_local in enumerate(local):
        for goles_visitante, p_visitante in enumerate(visitante):
            prob = p_local * p_visitante
            if goles_local > goles_visitante: victoria_local += prob
            elif goles_local == goles_visitante: empate += prob
            else: victoria_visitante += prob
            if goles_local > 0 and goles_visitante > 0: ambos_marcan += prob
            total = goles_local + goles_visitante
            totales[min(total, 20)] += prob
            if prob > prob_marcador:
                prob_marcador = prob
                marcador = (goles_local, goles_visitante)

    def prob_mas(linea): return sum(totales[int(linea) + 1:])

    mercados = {
        "Victoria local": victoria_local, "Empate": empate, "Victoria visitante": victoria_visitante,
        "Doble oportunidad 1X": victoria_local + empate, "Doble oportunidad X2": empate + victoria_visitante, "Doble oportunidad 12": victoria_local + victoria_visitante,
        "Más de 1.5 goles": prob_mas(1), "Menos de 1.5 goles": 1 - prob_mas(1),
        "Más de 2.5 goles": prob_mas(2), "Menos de 2.5 goles": 1 - prob_mas(2),
        "Más de 3.5 goles": prob_mas(3), "Menos de 3.5 goles": 1 - prob_mas(3),
        "Ambos marcan: Sí": ambos_marcan, "Ambos marcan: No": 1 - ambos_marcan
    }
    return marcador, mercados

def construir_motor():
    historico = cargar_json(ARCHIVO_HISTORIAL)
    datos_partidos = cargar_json(ARCHIVO_PARTIDOS)

    partidos_historicos = historico.get("partidos", [])
    partidos_futuros = datos_partidos.get("partidos", [])

    historial_equipos = {}
    historial_ligas = {}
    historial_global = []
    historial_corners_equipos = {}
    historial_corners_global = []

    for p in partidos_historicos:
        fecha = convertir_fecha(p.get("fecha"))
        try:
            goles_local = int(p["goles_local"])
            goles_visitante = int(p["goles_visitante"])
        except (KeyError, TypeError, ValueError):
            continue
        if fecha is None: continue

        local_id = p.get("local_id")
        visitante_id = p.get("visitante_id")
        liga_id = p.get("liga_id")

        registro_base = {"fecha": fecha, "goles_local": goles_local, "goles_visitante": goles_visitante}
        historial_global.append(registro_base)
        if liga_id is not None: historial_ligas.setdefault(str(liga_id), []).append(registro_base)
        if local_id is not None: historial_equipos.setdefault(str(local_id), []).append({"fecha": fecha, "rol": "local", "favor": goles_local, "contra": goles_visitante})
        if visitante_id is not None: historial_equipos.setdefault(str(visitante_id), []).append({"fecha": fecha, "rol": "visitante", "favor": goles_visitante, "contra": goles_local})

        stats = p.get("estadisticas")
        if stats and "local" in stats and "visitante" in stats:
            corners_local = stats["local"].get("corners", 0)
            corners_visitante = stats["visitante"].get("corners", 0)
            total_corners = corners_local + corners_visitante
            
            historial_corners_global.append(total_corners)
            
            if local_id is not None:
                historial_corners_equipos.setdefault(str(local_id), []).append({
                    "fecha": fecha, "rol": "local", "favor": corners_local, "contra": corners_visitante
                })
            if visitante_id is not None:
                historial_corners_equipos.setdefault(str(visitante_id), []).append({
                    "fecha": fecha, "rol": "visitante", "favor": corners_visitante, "contra": corners_local
                })

    predicciones = []
    estados_no_analizables = {"FT", "AET", "PEN", "CANC", "ABD", "AWD", "WO", "1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT"}
    promedio_global_corners = promedio(historial_corners_global) if historial_corners_global else 9.5

    for partido in partidos_futuros:
        fixture = partido.get("fixture", {})
        estado = (fixture.get("status") or {}).get("short", "")
        if estado in estados_no_analizables: continue

        local = partido.get("teams", {}).get("home") or {}
        visitante = partido.get("teams", {}).get("away") or {}
        liga = partido.get("league") or {}
        local_id = local.get("id")
        visitante_id = visitante.get("id")
        liga_id = liga.get("id")
        fecha_partido = convertir_fecha(fixture.get("date"))

        if local_id is None or visitante_id is None or fecha_partido is None: continue

        muestra_local, cantidad_local = obtener_muestra(historial_equipos, local_id, fecha_partido, "local")
        muestra_visitante, cantidad_visitante = obtener_muestra(historial_equipos, visitante_id, fecha_partido, "visitante")
        base_local, base_visitante, referencia_n, origen = obtener_base(liga_id, fecha_partido, historial_ligas, historial_global)
        minimo_muestras = min(cantidad_local, cantidad_visitante)
        suficiente = (minimo_muestras >= MIN_PARTIDOS_EQUIPO and referencia_n >= MIN_PARTIDOS_REFERENCIA)

        goles_esperados, marcador_probable, mercados_ordenados, candidatos = None, None, [], []
        confianza, estado_modelo = "Baja", "Datos insuficientes"

        if suficiente:
            ataque_local = media_ajustada(muestra_local, "favor", base_local)
            defensa_visitante = media_ajustada(muestra_visitante, "contra", base_local)
            ataque_visitante = media_ajustada(muestra_visitante, "favor", base_visitante)
            defensa_local = media_ajustada(muestra_local, "contra", base_visitante)

            lambda_local = max(0.15, min(base_local * ((ataque_local / base_local) + (defensa_visitante / base_local)) / 2, 3.5))
            lambda_visitante = max(0.15, min(base_visitante * ((ataque_visitante / base_visitante) + (defensa_local / base_visitante)) / 2, 3.5))

            marcador, mercados = calcular_probabilidades(lambda_local, lambda_visitante)
            goles_esperados = {"local": round(lambda_local, 2), "visitante": round(lambda_visitante, 2)}
            marcador_probable = f"{marcador[0]} - {marcador[1]}"
            mercados_ordenados = [{"mercado": n, "probabilidad": round(p * 100, 1)} for n, p in sorted(mercados.items(), key=lambda x: x[1], reverse=True)]
            candidatos = [{"mercado": n, "probabilidad": round(p * 100, 1), "requiere_cuota": True} for n, p in mercados.items() if p >= UMBRAL_PROBABILIDAD]
            candidatos.sort(key=lambda x: x["probabilidad"], reverse=True)
            confianza = "Media" if (minimo_muestras >= 8 and referencia_n >= 30) else "Limitada"
            estado_modelo = "Muestra suficiente para evaluación"

        mercados_corners = []
        sugerencias_corners = []
        
        if historial_corners_global:
            corn_local_favor = promedio([r["favor"] for r in historial_corners_equipos.get(str(local_id), []) if r["rol"] == "local"])
            corn_visit_favor = promedio([r["favor"] for r in historial_corners_equipos.get(str(visitante_id), []) if r["rol"] == "visitante"])
            
            if corn_local_favor == 0: corn_local_favor = promedio_global_corners / 2
            if corn_visit_favor == 0: corn_visit_favor = promedio_global_corners / 2
            
            media_corners_partido = corn_local_favor + corn_visit_favor
            
            lineas_corners = [7.5, 8.5, 9.5, 10.5, 11.5]
            for linea in lineas_corners:
                p_over, p_under = calcular_probabilidad_over_under(media_corners_partido, linea)
                
                cuota_justa_over = round(1 / p_over, 2) if p_over > 0 else 0
                cuota_justa_under = round(1 / p_under, 2) if p_under > 0 else 0
                
                mercados_corners.append({
                    "linea": linea,
                    "prob_over": round(p_over * 100, 1),
                    "prob_under": round(p_under * 100, 1),
                    "cuota_justa_over": cuota_justa_over,
                    "cuota_justa_under": cuota_justa_under
                })
                
                if p_over >= UMBRAL_PROBABILIDAD:
                    sugerencias_corners.append({
                        "mercado": f"Más de {linea} córners",
                        "probabilidad": round(p_over * 100, 1),
                        "cuota_justa": cuota_justa_over
                    })
                if p_under >= UMBRAL_PROBABILIDAD:
                    sugerencias_corners.append({
                        "mercado": f"Menos de {linea} córners",
                        "probabilidad": round(p_under * 100, 1),
                        "cuota_justa": cuota_justa_under
                    })

        predicciones.append({
            "fixture_id": fixture.get("id"),
            "fecha": fixture.get("date"),
            "liga": liga.get("name"),
            "pais": liga.get("country"),
            "local": local.get("name"),
            "visitante": visitante.get("name"),
            "goles_esperados": goles_esperados,
            "marcador_mas_probable": marcador_probable,
            "muestras": {"local": cantidad_local, "visitante": cantidad_visitante, "referencia": referencia_n, "origen_referencia": origen},
            "confianza": confianza,
            "estado_modelo": estado_modelo,
            "mercados": mercados_ordenados,
            "candidatos_para_comparar_cuotas": candidatos,
            "analisis_corners": {
                "media_esperada": round(media_corners_partido, 2) if historial_corners_global else None,
                "mercados": mercados_corners,
                "sugerencias": sugerencias_corners
            }
        })

    resultado = {
        "modelo": "Poisson ajustado + Predicción de Córners",
        "version": 3,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "partidos_historicos_utilizados": len(partidos_historicos),
        "partidos_analizados": len(predicciones),
        "partidos_con_datos_insuficientes": sum(p["confianza"] == "Baja" for p in predicciones),
        "partidos_con_candidatos": sum(bool(p["candidatos_para_comparar_cuotas"]) for p in predicciones),
        "nota": "Probabilidades estadísticas experimentales. Solo se publican cuando hay suficientes antecedentes.",
        "predicciones": predicciones
    }

    ARCHIVO_SALIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")

    print("MOTOR DE PREDICCIONES EJECUTADO (V3 - CÓRNERS)")
    print("Resultados historicos:", len(partidos_historicos))
    print("Partidos con datos de córners:", len(historial_corners_global))
    print("Partidos analizados hoy:", len(predicciones))
    print("Archivo generado:", ARCHIVO_SALIDA)

if __name__ == "__main__":
    try:
        construir_motor()
    except Exception as error:
        print("ERROR EN EL MOTOR:", error)
        sys.exit(1): goles_esperados,
            "marcador_mas_probable": marcador_probable,
            "muestras": {"local": cantidad_local, "visitante": cantidad_visitante, "referencia": referencia_n, "origen_referencia": origen},
            "confianza": confianza,
            "estado_modelo": estado_modelo,
            "mercados": mercados_ordenados,
            "candidatos_para_comparar_cuotas": candidatos,
            
            # NUEVO: Agregamos los datos de córners a la salida
            "analisis_corners": {
                "media_esperada": round(media_corners_partido, 2) if historial_corners_global else None,
                "mercados": mercados_corners,
                "sugerencias": sugerencias_corners
            }
        })

    resultado = {
        "modelo": "Poisson ajustado + Predicción de Córners",
        "version": 3,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "partidos_historicos_utilizados": len(partidos_historicos),
        "partidos_analizados": len(predicciones),
        "partidos_con_datos_insuficientes": sum(p["confianza"] == "Baja" for p in predicciones),
        "partidos_con_candidatos": sum(bool(p["candidatos_para_comparar_cuotas"]) for p in predicciones),
        "nota": "Probabilidades estadísticas experimentales. Solo se publican cuando hay suficientes antecedentes.",
        "predicciones": predicciones
    }

    ARCHIVO_SALIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")

    print("MOTOR DE PREDICCIONES EJECUTADO (V3 - CÓRNERS)")
    print("Resultados historicos:", len(partidos_historicos))
    print("Partidos con datos de córners:", len(historial_corners_global))
    print("Partidos analizados hoy:", len(predicciones))
    print("Archivo generado:", ARCHIVO_SALIDA)

if __name__ == "__main__":
    try:
        construir_motor()
    except Exception as error:
        print("ERROR EN EL MOTOR:", error)
        sys.exit(1)1)
