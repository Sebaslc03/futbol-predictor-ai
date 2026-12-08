#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Auditoría retrospectiva de predicciones VORTEX AI.

Uso:
  python seguimiento_predicciones.py cerrar
  python seguimiento_predicciones.py registrar

Las predicciones guardadas son inmutables: se conserva la probabilidad original
y solo se añade el resultado cuando la fuente registra el partido como finalizado.
"""
import json
import math
import re
import sys
import unicodedata
from pathlib import Path
from datetime import datetime, timezone, date
from zoneinfo import ZoneInfo

DATA = Path("datos")
ARCHIVO_PRED = DATA / "predicciones.json"
ARCHIVO_PARTIDOS = DATA / "partidos.json"
ARCHIVO_HIST = DATA / "historico_resultados.json"
ARCHIVO_AUDITORIA = DATA / "auditoria_predicciones.json"
ARCHIVO_CUOTAS = DATA / "cuotas_betano.json"
FINALES = {"FT", "AET", "PEN", "AWD", "WO"}
# Inicio oficial del seguimiento solicitado por el usuario (fecha de Colombia).
SEGUIMIENTO_DESDE = date(2026, 12, 7)
ZONA_COLOMBIA = ZoneInfo("America/Bogota")
ARCHIVO_AUDITORIA_PRODUCTIVO = Path(__file__).resolve().parent / "datos" / "auditoria_predicciones.json"

def leer(ruta, defecto):
    """Lee JSON sin ocultar corrupción: nunca reemplaza una auditoría dañada por vacío."""
    if not ruta.exists():
        return defecto
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"El archivo {ruta} contiene JSON inválido. Se detiene para proteger los datos: {exc}"
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"No se pudo leer {ruta}: {exc}") from exc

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

    m = re.search(r"(más de|menos de)\\s*(\\d+(?:\\.\\d+)?)\\s*(.*)", nombre)
    if not m:
        return None
    lado, linea, categoria = m.group(1), float(m.group(2)), m.group(3)
    stats = resultado.get("estadisticas", {}) or {}
    por_equipo = stats.get("por_equipo", {}) if isinstance(stats, dict) else {}

    lado_equipo = None
    if re.search(r"\\b(local|equipo local|home)\\b", categoria):
        lado_equipo = "local"
    elif re.search(r"\\b(visitante|equipo visitante|away)\\b", categoria):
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

def normalizar_mercado(valor):
    texto = unicodedata.normalize("NFKD", str(valor or "").strip().casefold())
    return "".join(c for c in texto if not unicodedata.combining(c))


def obtener_cuota_betano(fixture_id, mercado):
    """Devuelve solo una cuota Betano confirmada y su hora real de captura."""
    datos = leer(ARCHIVO_CUOTAS, {})
    partidos = datos.get("partidos", {}) if isinstance(datos, dict) else {}
    partido = partidos.get(str(fixture_id), {}) if isinstance(partidos, dict) else {}
    cuotas = partido.get("cuotas", {}) if isinstance(partido, dict) else {}
    if not isinstance(cuotas, dict):
        return {}
    clave = next((k for k in cuotas if normalizar_mercado(k) == normalizar_mercado(mercado)), None)
    dato = cuotas.get(clave, {}) if clave is not None else {}
    if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
        return {}
    cuota = numero(dato.get("cuota"))
    sello = dato.get("confirmada_en") or dato.get("actualizada_en")
    if cuota is None or cuota <= 1 or not sello:
        return {}
    try:
        fecha_cuota = datetime.fromisoformat(str(sello).replace("Z", "+00:00"))
        if fecha_cuota.tzinfo is None:
            fecha_cuota = fecha_cuota.replace(tzinfo=timezone.utc)
        edad_minutos = (datetime.now(timezone.utc) - fecha_cuota.astimezone(timezone.utc)).total_seconds() / 60
    except (TypeError, ValueError, OverflowError):
        return {}
    # Evita archivar como vigente un precio viejo si la consulta de Betano falló.
    if edad_minutos < -2 or edad_minutos > 20:
        return {}
    return {
        "cuota_betano": round(cuota, 3),
        "cuota_betano_casa": str(datos.get("casa") or "Betano"),
        "cuota_betano_estado": "confirmada",
        "cuota_betano_capturada_en": sello,
        "cuota_betano_mercado_fuente": dato.get("mercado_fuente"),
        "cuota_betano_seleccion": dato.get("seleccion"),
    }


def mercados_partido(p):
    """Devuelve todos los mercados que el motor declaró elegibles."""
    if not isinstance(p, dict):
        return []
    if "selector_oportunidades" in p:
        seleccionadas = p.get("selector_oportunidades") or []
        return [
            (x["mercado"], x["probabilidad"])
            for x in seleccionadas
            if isinstance(x, dict)
            and x.get("mercado")
            and numero(x.get("probabilidad")) is not None
            and float(x["probabilidad"]) >= 75.0
            and x.get("confianza_modelo", "Media") in ("Media", "Alta")
        ]

    # Compatibilidad con archivos antiguos bajo el nuevo umbral de calidad.
    if p.get("confianza") not in ("Media", "Alta"):
        return []
    salida = []
    for m in p.get("mercados", []) or []:
        if m.get("mercado") and numero(m.get("probabilidad")) is not None:
            salida.append((m["mercado"], m["probabilidad"]))
    for clave in ("analisis_corners", "analisis_tarjetas", "analisis_tarjetas_rojas", "analisis_tiros"):
        analisis = p.get(clave) or {}
        for s in analisis.get("sugerencias", []) or []:
            if isinstance(s, dict) and s.get("mercado") and numero(s.get("probabilidad")) is not None:
                salida.append((s["mercado"], s["probabilidad"]))
    return [x for x in salida if float(x[1]) >= 75.0]

def fecha_colombia_registro(registro):
    """Obtiene la fecha local de creación del pronóstico en Colombia."""
    # Usar fecha de generación, nunca la fecha del partido.
    valor = registro.get("generada_en")
    if not valor:
        return None
    try:
        texto = str(valor).replace("Z", "+00:00")
        instante = datetime.fromisoformat(texto)
        if instante.tzinfo is None:
            instante = instante.replace(tzinfo=timezone.utc)
        return instante.astimezone(ZONA_COLOMBIA).date()
    except (TypeError, ValueError, OverflowError):
        return None

def cargar_auditoria():
    datos = leer(ARCHIVO_AUDITORIA, {})
    if not isinstance(datos, dict):
        raise RuntimeError("La auditoría no contiene un objeto JSON válido; se protege el archivo.")
    registros = datos.setdefault("registros", [])
    if not isinstance(registros, list) or any(not isinstance(x, dict) for x in registros):
        raise RuntimeError("La lista de registros de auditoría está dañada; no se sobrescribirá.")
    datos.setdefault("version", 1)
    datos.setdefault("actualizado_en", None)
    # La limpieza por fecha se aplica solo al archivo real del repositorio.
    # Las pruebas unitarias usan archivos temporales y deben poder probar fechas históricas.
    if ARCHIVO_AUDITORIA.resolve() == ARCHIVO_AUDITORIA_PRODUCTIVO:
        antes = len(registros)
        datos["registros"] = [
            r for r in registros
            if fecha_colombia_registro(r) is None
            or fecha_colombia_registro(r) >= SEGUIMIENTO_DESDE
        ]
        eliminados = antes - len(datos["registros"])
        if eliminados:
            print(f"Inicio de seguimiento {SEGUIMIENTO_DESDE}: se retiraron {eliminados} registros anteriores.")
    return datos

def construir_estados_partidos():
    """Lee estados actuales para no dejar aplazados/cancelados como pendientes."""
    datos = leer(ARCHIVO_PARTIDOS, {})
    partidos = datos.get("partidos", []) if isinstance(datos, dict) else []
    estados = {}
    for partido in partidos if isinstance(partidos, list) else []:
        fixture = partido.get("fixture") or {}
        fid = fixture.get("id")
        estado = str((fixture.get("status") or {}).get("short") or "").upper()
        if fid is not None and estado:
            estados[str(fid)] = {
                "estado": estado,
                "fecha": fixture.get("date"),
                "marcador": partido.get("goals") or {},
            }
    return estados


def estado_terminal_sin_resultado(estado):
    """Clasifica estados terminales sin inventar un resultado deportivo."""
    codigo = str(estado or "").upper()
    clasificacion = {
        "PST": "Aplazada",
        "CANC": "Cancelada",
        "ABD": "Abandonada",
    }
    if codigo in clasificacion:
        return clasificacion[codigo]
    if codigo in FINALES:
        return "Sin datos para evaluar"
    return None


def cerrar():
    auditoria = cargar_auditoria()
    resultados = construir_resultados()
    estados_partidos = construir_estados_partidos()
    cerrados = 0
    clasificados = 0
    for r in auditoria["registros"]:
        if r.get("estado") not in ("Pendiente", "Pendiente de estadística"):
            continue
        fid = str(r.get("fixture_id"))
        resultado = resultados.get(fid)
        if not resultado:
            estado_actual = estados_partidos.get(fid, {}).get("estado")
            estado_terminal = estado_terminal_sin_resultado(estado_actual)
            if estado_terminal:
                r["estado"] = estado_terminal
                r["estado_fuente"] = estado_actual
                r["actualizado_en"] = ahora()
                clasificados += 1
            continue
        acierto = evaluar(r.get("mercado"), resultado)
        if acierto is None:
            # No marcar como fallo cuando falta la estadística necesaria.
            r["estado"] = "Pendiente de estadística"
            r["resultado_real"] = {
                "goles_local": resultado["goles_local"],
                "goles_visitante": resultado["goles_visitante"],
            }
            continue
        r["estado"] = "Acertada" if acierto else "Fallida"
        r["acierto"] = bool(acierto)
        r["resultado_real"] = {
            "goles_local": resultado["goles_local"],
            "goles_visitante": resultado["goles_visitante"],
            "estadisticas": resultado.get("estadisticas", {}),
        }
        r["evaluado_en"] = ahora()
        cerrados += 1
    auditoria["actualizado_en"] = ahora()
    guardar(auditoria)
    print(
        f"Auditoría: {cerrados} predicciones evaluadas; "
        f"{clasificados} aplazadas/canceladas clasificadas; "
        f"{len(auditoria['registros'])} registros totales."
    )

def registrar():
    auditoria = cargar_auditoria()
    pred = leer(ARCHIVO_PRED, {})
    if not isinstance(pred, dict):
        raise RuntimeError("datos/predicciones.json no contiene un objeto JSON válido.")
    lista_predicciones = pred.get("predicciones", [])
    if not isinstance(lista_predicciones, list):
        raise RuntimeError("datos/predicciones.json no contiene una lista de predicciones.")
    generada = pred.get("generado_en") or ahora()
    # Una sola captura inicial por partido y mercado. El motor puede
    # recalcularse cada 15 minutos, pero no debe duplicar el mismo pronóstico
    # en la auditoría cada vez que el porcentaje permanece igual.
    existentes = {
        (str(r.get("fixture_id")), str(r.get("mercado")))
        for r in auditoria["registros"]
    }
    # Se registra cada mercado por separado para permitir auditoría multi-mercado.
    nuevas = 0
    for p in lista_predicciones:
        if not isinstance(p, dict):
            continue
        fid = p.get("fixture_id")
        if fid is None:
            continue
        for mercado, prob in mercados_partido(p):
            try:
                prob = float(prob)
            except (TypeError, ValueError):
                continue
            if not 0 < prob < 100:
                continue
            clave = (str(fid), str(mercado))
            if clave in existentes:
                continue
            detalle = next(
                (x for x in (p.get("selector_oportunidades") or [])
                 if x.get("mercado") == mercado),
                None,
            )
            if detalle is None:
                detalle = next(
                    (x for x in (p.get("candidatos_para_comparar_cuotas") or [])
                     if x.get("mercado") == mercado),
                    None,
                )
            cuota_justa = (detalle or {}).get("cuota_justa")
            if cuota_justa is None:
                cuota_justa = next(
                    (m.get("cuota_justa") for m in p.get("mercados", [])
                     if m.get("mercado") == mercado), None
                )
            auditoria["registros"].append({
                "fixture_id": fid, "fecha": p.get("fecha"),
                "liga": p.get("liga"), "local": p.get("local"),
                "visitante": p.get("visitante"), "mercado": mercado,
                "probabilidad": round(prob, 1),
                "confianza": (detalle or {}).get("confianza_modelo", p.get("confianza")),
                "modelo_origen": (detalle or {}).get("modelo_origen", "Goles y resultados"),
                "cuota_justa": cuota_justa,
                **obtener_cuota_betano(fid, mercado),
                "generada_en": generada, "estado": "Pendiente",
            })
            existentes.add(clave)
            nuevas += 1
    auditoria["actualizado_en"] = ahora()
    guardar(auditoria)
    print(f"Auditoría: {nuevas} nuevas predicciones registradas; {len(auditoria['registros'])} registros totales.")

def familia_mercado(mercado):
    """Agrupa mercados por estadística sin mezclar mercados distintos."""
    nombre = str(mercado or "").strip().lower()
    if "gol" in nombre or "marcan" in nombre or "victoria" in nombre or "empate" in nombre or "doble oportunidad" in nombre:
        return "Goles y resultados"
    if "córner" in nombre or "corner" in nombre:
        return "Córners"
    if "amarilla" in nombre or "tarjeta" in nombre and "roja" not in nombre:
        return "Tarjetas amarillas"
    if "roja" in nombre:
        return "Tarjetas rojas"
    if "tiro" in nombre or "disparo" in nombre:
        return "Tiros"
    if "falta" in nombre or "foul" in nombre:
        return "Faltas"
    return "Otros"


def resumen_rendimiento(registros, minimo_muestra=10):
    """Métricas solo con registros evaluados; conserva cada mercado por separado."""
    evaluados = [
        r for r in registros
        if isinstance(r, dict) and r.get("estado") in ("Acertada", "Fallida")
    ]

    def agregar(grupo):
        aciertos = sum(1 for r in grupo if r.get("estado") == "Acertada")
        total = len(grupo)
        return {
            "evaluadas": total,
            "aciertos": aciertos,
            "fallos": total - aciertos,
            "porcentaje_acierto": round(aciertos / total * 100, 1) if total else None,
            "nivel_muestra": "Estable" if total >= minimo_muestra else "Provisional",
        }

    mercados = {}
    familias = {}
    por_mercado = {}
    por_familia = {}
    for registro in evaluados:
        mercado = str(registro.get("mercado") or "Mercado sin nombre").strip()
        familia = familia_mercado(mercado)
        por_mercado.setdefault(mercado, []).append(registro)
        por_familia.setdefault(familia, []).append(registro)

    for nombre, grupo in sorted(por_mercado.items()):
        mercados[nombre] = agregar(grupo)
    for nombre, grupo in sorted(por_familia.items()):
        familias[nombre] = agregar(grupo)

    return {
        "minimo_muestra_estable": minimo_muestra,
        "total_evaluadas": len(evaluados),
        "general": agregar(evaluados),
        "por_mercado": mercados,
        "por_familia": familias,
    }


def guardar(datos):
    """Escritura atómica: evita dejar el histórico truncado si una ejecución se interrumpe."""
    datos["resumen_rendimiento"] = resumen_rendimiento(datos.get("registros", []))
    DATA.mkdir(parents=True, exist_ok=True)
    temporal = ARCHIVO_AUDITORIA.with_suffix(ARCHIVO_AUDITORIA.suffix + ".tmp")
    temporal.write_text(
        json.dumps(datos, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporal.replace(ARCHIVO_AUDITORIA)

def main():
    modo = sys.argv[1] if len(sys.argv) > 1 else ""
    if modo == "cerrar":
        cerrar()
    elif modo == "registrar":
        registrar()
    else:
        raise SystemExit("Uso: python seguimiento_predicciones.py [cerrar|registrar]")

if __name__ == "__main__":
    main()
