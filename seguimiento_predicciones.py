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
ARCHIVO_SEGUIMIENTO_TELEGRAM = DATA / "predicciones_telegram_enviadas.json"
ARCHIVO_CUOTAS = DATA / "cuotas_1xbet.json"
FINALES = {"FT", "AET", "PEN", "AWD", "WO"}
# Inicio oficial del seguimiento solicitado por el usuario (fecha de Colombia).
SEGUIMIENTO_DESDE = date(2026, 12, 20)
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


def fechas_resultado_compatibles(fecha_a, fecha_b):
    """Comprueba que dos fuentes se refieren al mismo kickoff (tolerancia de 6 h)."""
    if not fecha_a or not fecha_b:
        return True
    try:
        a = datetime.fromisoformat(str(fecha_a).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(fecha_b).replace("Z", "+00:00"))
        if a.tzinfo is None:
            a = a.replace(tzinfo=timezone.utc)
        if b.tzinfo is None:
            b = b.replace(tzinfo=timezone.utc)
        diferencia = abs((a.astimezone(timezone.utc) - b.astimezone(timezone.utc)).total_seconds())
        return diferencia <= 6 * 3600
    except (TypeError, ValueError, OverflowError):
        return False

def numero(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        n = float(v)
        return n if math.isfinite(n) and n >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None

def snapshot_cuota_verificable(sello, referencia):
    """Valida que el timestamp de captura sea real y cercano al envío/generación."""
    if not sello or not referencia:
        return False
    try:
        captura = datetime.fromisoformat(str(sello).replace("Z", "+00:00"))
        referencia_dt = datetime.fromisoformat(str(referencia).replace("Z", "+00:00"))
        if captura.tzinfo is None:
            captura = captura.replace(tzinfo=timezone.utc)
        if referencia_dt.tzinfo is None:
            referencia_dt = referencia_dt.replace(tzinfo=timezone.utc)
        diferencia = (captura.astimezone(timezone.utc) -
                      referencia_dt.astimezone(timezone.utc)).total_seconds() / 60
        return -2 <= diferencia <= 20
    except (TypeError, ValueError, OverflowError):
        return False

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
                "fixture_id": fid, "fecha": f.get("date"), "goles_local": gl, "goles_visitante": gv,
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
        if anterior and not fechas_resultado_compatibles(anterior.get("fecha"), p.get("fecha")):
            # El mismo ID con fechas incompatibles no debe fusionar marcadores.
            continue
        stats_historicas = estadisticas_api(p)
        stats_combinadas = combinar_estadisticas(
            anterior.get("estadisticas"), stats_historicas
        )
        mapa[str(fid)] = {
            **anterior, "fixture_id": fid, "goles_local": gl,
            "goles_visitante": gv, "estadisticas": stats_combinadas,
            "estado": anterior.get("estado", p.get("estado", "FT")),
            "fecha": anterior.get("fecha") or p.get("fecha"),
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
    # En líneas enteras, la igualdad es push/anulación, no una derrota.
    # Se deja sin evaluar para no contaminar métricas binarias de acierto/fallo.
    if valor == linea:
        return None
    return valor > linea if lado == "más de" else valor < linea

def normalizar_mercado(valor):
    texto = unicodedata.normalize("NFKD", str(valor or "").strip().casefold())
    return "".join(c for c in texto if not unicodedata.combining(c))


def obtener_cuota_1xbet(fixture_id, mercado, datos_cuotas=None):
    """Devuelve solo una cuota 1xBet confirmada y su hora real de captura."""
    datos = datos_cuotas if isinstance(datos_cuotas, dict) else leer(ARCHIVO_CUOTAS, {})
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
    # Evita archivar como vigente un precio viejo si la consulta de 1xBet falló.
    if edad_minutos < -2 or edad_minutos > 10:
        return {}
    return {
        "cuota_1xbet": round(cuota, 3),
        "cuota_1xbet_casa": str(datos.get("casa") or "1xBet"),
        "cuota_1xbet_estado": "confirmada",
        "cuota_1xbet_capturada_en": sello,
        "cuota_1xbet_mercado_fuente": dato.get("mercado_fuente"),
        "cuota_1xbet_seleccion": dato.get("seleccion"),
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
            and float(x["probabilidad"]) >= 50.0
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
    return [x for x in salida if float(x[1]) >= 50.0]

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
    # PST es un aplazamiento provisional: el fixture puede recibir una nueva
    # fecha y volver a NS. No se cierra ni se notifica como resultado definitivo.
    clasificacion = {
        "CANC": "Cancelada",
        "ABD": "Abandonada",
    }
    if codigo in clasificacion:
        return clasificacion[codigo]
    if codigo in FINALES:
        return "Sin datos para evaluar"
    return None


def resultado_corresponde_a_pronostico(registro, resultado, ahora_dt=None):
    """Evita evaluar un pronóstico con un resultado de otro kickoff o antes del partido."""
    if not isinstance(registro, dict) or not isinstance(resultado, dict):
        return False
    fecha_pronostico = registro.get("fecha")
    fecha_resultado = resultado.get("fecha")
    if fecha_pronostico and fecha_resultado:
        if not fechas_resultado_compatibles(fecha_pronostico, fecha_resultado):
            return False
    if fecha_pronostico:
        try:
            kickoff = datetime.fromisoformat(str(fecha_pronostico).replace("Z", "+00:00"))
            if kickoff.tzinfo is None:
                kickoff = kickoff.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError, OverflowError):
            return False
        instante = ahora_dt or datetime.now(timezone.utc)
        if instante.tzinfo is None:
            instante = instante.replace(tzinfo=timezone.utc)
        if instante.astimezone(timezone.utc) < kickoff.astimezone(timezone.utc):
            return False
    return True


def cerrar():
    auditoria = cargar_auditoria()
    resultados = construir_resultados()
    estados_partidos = construir_estados_partidos()
    cerrados = 0
    clasificados = 0
    omitidas_temporales = 0
    for r in auditoria["registros"]:
        if r.get("estado") not in ("Pendiente", "Pendiente de estadística"):
            continue
        fid = str(r.get("fixture_id"))
        resultado = resultados.get(fid)
        if resultado and not resultado_corresponde_a_pronostico(r, resultado):
            # No cerrar si el ID apunta a otro kickoff o el partido aún no comenzó.
            omitidas_temporales += 1
            continue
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
        f"{omitidas_temporales} resultados omitidos por control temporal; "
        f"{len(auditoria['registros'])} registros totales."
    )

def registrar():
    """Archiva oportunidades del motor para medir su rendimiento real.

    La auditoría no puede depender de Telegram: si solo se guardan alertas
    enviadas, la falta de calibración impide enviar alertas y, por tanto,
    impide reunir la muestra necesaria para calibrar. Se registran todas las
    oportunidades elegibles generadas por el motor, aunque no tengan cuota o
    no sean seleccionadas por Telegram. Los envíos reales se incorporan como
    origen Telegram solo cuando no existe ya el mismo fixture/mercado.
    """
    auditoria = cargar_auditoria()
    predicciones = leer(ARCHIVO_PRED, {})
    if not isinstance(predicciones, dict):
        raise RuntimeError("predicciones.json no contiene un objeto JSON válido.")
    # No reincorporar el archivo de predicciones que existía antes del reinicio.
    # El motor debe generar un snapshot nuevo posterior al sello de reinicio.
    reinicio = auditoria.get("reinicio_historial", {})
    sello_reinicio = reinicio.get("fecha_reinicio") if isinstance(reinicio, dict) else None
    sello_predicciones = predicciones.get("generado_en")
    if sello_reinicio and sello_predicciones:
        try:
            dt_reinicio = datetime.fromisoformat(str(sello_reinicio).replace("Z", "+00:00"))
            dt_predicciones = datetime.fromisoformat(str(sello_predicciones).replace("Z", "+00:00"))
            if dt_reinicio.tzinfo is None:
                dt_reinicio = dt_reinicio.replace(tzinfo=timezone.utc)
            if dt_predicciones.tzinfo is None:
                dt_predicciones = dt_predicciones.replace(tzinfo=timezone.utc)
            if dt_predicciones.astimezone(timezone.utc) < dt_reinicio.astimezone(timezone.utc):
                print("REINICIO ACTIVO: se omite el snapshot anterior; esperando una nueva ejecución del motor.")
                return
        except (TypeError, ValueError, OverflowError):
            raise RuntimeError("No se pudo validar la fecha del snapshot frente al reinicio; se protege la auditoría.")
    oportunidades = predicciones.get("oportunidades", [])
    if not isinstance(oportunidades, list):
        raise RuntimeError("predicciones.json no contiene una lista de oportunidades.")

    seguimiento = leer(ARCHIVO_SEGUIMIENTO_TELEGRAM, {"predicciones": []})
    if not isinstance(seguimiento, dict):
        raise RuntimeError("El seguimiento de Telegram no contiene un objeto JSON válido.")
    lista_enviadas = seguimiento.get("predicciones", [])
    if not isinstance(lista_enviadas, list):
        raise RuntimeError("El seguimiento de Telegram no contiene una lista de predicciones.")

    # Índice por fixture/mercado: evita recorrer toda la auditoría por cada
    # oportunidad (el coste anterior crecía de forma cuadrática con el histórico).
    existentes = set()
    registros_por_clave = {}
    for registro_existente in auditoria["registros"]:
        clave_existente = (
            str(registro_existente.get("fixture_id")),
            normalizar_mercado(registro_existente.get("mercado")),
        )
        existentes.add(clave_existente)
        registros_por_clave.setdefault(clave_existente, registro_existente)
    sello_generacion = predicciones.get("generado_en") or ahora()
    # Leer una sola vez el archivo de cuotas: hay miles de oportunidades y
    # no debe releerse/parsearse el JSON completo para cada registro.
    datos_cuotas_1xbet = leer(ARCHIVO_CUOTAS, {})
    nuevas_motor = 0
    nuevas_telegram = 0

    def archivar(p, origen, generada_en):
        nonlocal nuevas_motor, nuevas_telegram
        if not isinstance(p, dict):
            return
        fid = p.get("fixture_id")
        mercado = p.get("mercado")
        prob = numero(p.get("probabilidad"))
        if fid is None or not mercado or prob is None or not 0 < prob < 100:
            return
        clave = (str(fid), normalizar_mercado(mercado))
        # Las cuotas de 1xBet se capturan en un proceso independiente.
        # Vincular aquí el snapshot real al pronóstico del motor, sin usar
        # precios de otras casas ni alterar la probabilidad original.
        snapshot_1xbet = {}
        if origen == "Motor VORTEX" and p.get("cuota_1xbet") is None:
            snapshot_1xbet = obtener_cuota_1xbet(fid, mercado, datos_cuotas_1xbet)
            if snapshot_1xbet:
                p = {**p, **snapshot_1xbet}
                p["cuota_casa"] = "1xBet"
                p["cuota_fuente"] = "API-Football / 1xBet"
                p["cuota_1xbet_elegible_minimo"] = (
                    float(snapshot_1xbet["cuota_1xbet"]) >= 1.50
                )
        if clave in existentes:
            existente = registros_por_clave.get(clave)
            if snapshot_1xbet and existente is not None:
                # Completa snapshots ausentes de registros previos sin cambiar
                # su probabilidad, fecha de generación ni estado deportivo.
                existente.update(snapshot_1xbet)
                existente["cuota"] = snapshot_1xbet["cuota_1xbet"]
                existente["cuota_casa"] = "1xBet"
                existente["cuota_fuente"] = "API-Football / 1xBet"
                existente["cuota_estado"] = "confirmada"
                existente["cuota_1xbet_estado"] = "confirmada"
                existente["cuota_1xbet_elegible_minimo"] = (
                    float(snapshot_1xbet["cuota_1xbet"]) >= 1.50
                )
            # Una selección del motor que luego fue enviada por Telegram sigue
            # siendo un único pronóstico; se marca como subconjunto Telegram.
            if origen == "Telegram":
                if existente is not None:
                    existente["telegram_enviado"] = True
                    existente["telegram_enviado_en"] = (
                        p.get("enviada_en") or p.get("generada_en") or ahora()
                    )
                    cuota_telegram = numero(p.get("cuota", p.get("cuota_1xbet", p.get("cuota_betano"))))
                    casa_telegram = str(
                        p.get("cuota_casa")
                        or ("1xBet" if p.get("cuota_1xbet") is not None
                            else ("Betano" if p.get("cuota_betano") is not None else ""))
                    )
                    if casa_telegram.casefold() == "1xbet":
                        sello_telegram = (
                            p.get("cuota_capturada_en")
                            or p.get("cuota_1xbet_capturada_en")
                            or p.get("cuota_1xbet_confirmada_en")
                        )
                    elif casa_telegram.casefold() == "betano":
                        sello_telegram = (
                            p.get("cuota_betano_capturada_en")
                            or p.get("cuota_betano_confirmada_en")
                        )
                    else:
                        sello_telegram = p.get("cuota_capturada_en")
                    envio_telegram = p.get("enviada_en")
                    snapshot_valido = (
                        cuota_telegram is not None and cuota_telegram > 1
                        and snapshot_cuota_verificable(sello_telegram, envio_telegram)
                    )
                    if snapshot_valido and casa_telegram.casefold() == "1xbet":
                        existente["telegram_cuota"] = round(cuota_telegram, 3)
                        existente["telegram_cuota_casa"] = "1xBet"
                        existente["telegram_cuota_fuente"] = p.get("cuota_fuente") or "API-Football / 1xBet"
                        existente["telegram_cuota_confirmada_en"] = sello_telegram
                        existente["telegram_valor_esperado_pct"] = p.get("valor_esperado_pct")
                        existente["telegram_cuota_1xbet"] = round(cuota_telegram, 3)
                        existente["telegram_cuota_1xbet_estado"] = "confirmada"
                        if (existente.get("cuota_1xbet_estado") != "confirmada"
                                or not (numero(existente.get("cuota_1xbet")) or 0) > 1):
                            existente["cuota_1xbet"] = round(cuota_telegram, 3)
                            existente["cuota_1xbet_estado"] = "confirmada"
                            existente["cuota_1xbet_capturada_en"] = sello_telegram
                    elif snapshot_valido and casa_telegram.casefold() == "betano":
                        # Betano se conserva únicamente como evidencia histórica.
                        # Nunca se eleva a cuota oficial ni se marca como confirmada.
                        existente["telegram_cuota_betano"] = round(cuota_telegram, 3)
                        existente["telegram_cuota_betano_estado"] = "historica_no_operativa"
                        existente["telegram_cuota_betano_capturada_en"] = sello_telegram
                        if (existente.get("cuota_1xbet") is None):
                            existente["cuota"] = round(cuota_telegram, 3)
                            existente["cuota_casa"] = "Betano"
                            existente["cuota_estado"] = "historica_no_operativa"
                            existente["cuota_betano"] = round(cuota_telegram, 3)
                            existente["cuota_betano_estado"] = "historica_no_operativa"
                            existente["cuota_betano_capturada_en"] = sello_telegram
                    existente["telegram_probabilidad"] = numero(p.get("probabilidad"))
            return
        fecha_partido = p.get("fecha")
        if not fecha_partido:
            return
        registro = {
            "fixture_id": fid,
            "fecha": fecha_partido,
            "liga": p.get("liga"),
            "local": p.get("local"),
            "visitante": p.get("visitante"),
            "mercado": mercado,
            "probabilidad": round(prob, 1),
            "confianza": p.get("confianza_modelo", p.get("confianza")),
            "modelo_origen": p.get("modelo_origen", "VORTEX AI V17"),
            "generada_en": generada_en or sello_generacion,
            "estado": "Pendiente",
            "origen": origen,
            "telegram_enviado": origen == "Telegram",
            "telegram_enviado_en": (
                p.get("enviada_en") if origen == "Telegram" else None
            ),
            "probabilidad_validada": p.get("probabilidad_validada") is True,
            "estado_probabilidad": p.get(
                "estado_probabilidad", "Experimental: pendiente de validación histórica"
            ),
        }
        cuota = numero(p.get("cuota", p.get("cuota_1xbet", p.get("cuota_betano"))))
        casa_cuota = str(
            p.get("cuota_casa")
            or ("1xBet" if p.get("cuota_1xbet") is not None
                else ("Betano" if p.get("cuota_betano") is not None else ""))
        )
        sello_cuota = (
            p.get("cuota_capturada_en")
            or (
                p.get("cuota_1xbet_confirmada_en") or p.get("cuota_1xbet_capturada_en")
                if casa_cuota.casefold() == "1xbet"
                else p.get("cuota_betano_confirmada_en") or p.get("cuota_betano_capturada_en")
            )
        )
        referencia_cuota = (
            p.get("enviada_en") if origen == "Telegram"
            else (generada_en or sello_generacion)
        )
        snapshot_valido = (
            cuota is not None and cuota > 1 and bool(sello_cuota)
            and snapshot_cuota_verificable(sello_cuota, referencia_cuota)
        )
        if cuota is not None and cuota > 1 and casa_cuota.casefold() == "1xbet":
            registro["cuota"] = round(cuota, 3)
            registro["cuota_casa"] = "1xBet"
            registro["cuota_fuente"] = p.get("cuota_fuente") or "API-Football / 1xBet"
            # Confirmación de precio y elegibilidad son estados distintos:
            # una cuota real 1.42 sigue siendo confirmada, pero no es apostable.
            registro["cuota_estado"] = "confirmada" if snapshot_valido else "no_confirmada"
            registro["cuota_1xbet_elegible_minimo"] = cuota >= 1.50
            if snapshot_valido:
                registro["cuota_capturada_en"] = sello_cuota
                registro["cuota_1xbet_capturada_en"] = sello_cuota
            registro["cuota_1xbet"] = round(cuota, 3)
            registro["cuota_1xbet_estado"] = "confirmada" if snapshot_valido else "no_confirmada"
            if origen == "Telegram":
                registro["telegram_probabilidad"] = round(prob, 1)
                if snapshot_valido:
                    registro["telegram_cuota"] = round(cuota, 3)
                    registro["telegram_cuota_casa"] = "1xBet"
                    registro["telegram_cuota_fuente"] = registro["cuota_fuente"]
                    registro["telegram_cuota_confirmada_en"] = sello_cuota
                    registro["telegram_cuota_1xbet"] = round(cuota, 3)
        elif cuota is not None and cuota > 1 and casa_cuota.casefold() == "betano":
            # Compatibilidad de solo lectura: conserva los datos antiguos sin
            # tratarlos como precios operativos, ni mezclarlos con 1xBet.
            estado_historico = (
                "historica_no_operativa" if snapshot_valido
                else "historica_sin_confirmacion"
            )
            registro["cuota"] = round(cuota, 3)
            registro["cuota_casa"] = "Betano"
            registro["cuota_fuente"] = p.get("cuota_fuente") or "Registro histórico Betano"
            registro["cuota_estado"] = estado_historico
            registro["cuota_betano"] = round(cuota, 3)
            registro["cuota_betano_estado"] = estado_historico
            if snapshot_valido:
                registro["cuota_betano_capturada_en"] = sello_cuota
            if origen == "Telegram":
                registro["telegram_probabilidad"] = round(prob, 1)
                if snapshot_valido:
                    registro["telegram_cuota_betano"] = round(cuota, 3)
                    registro["telegram_cuota_betano_estado"] = "historica_no_operativa"
                    registro["telegram_cuota_betano_capturada_en"] = sello_cuota
        if p.get("valor_esperado_pct") is not None:
            registro["valor_esperado_pct"] = p.get("valor_esperado_pct")
        auditoria["registros"].append(registro)
        existentes.add(clave)
        registros_por_clave[clave] = registro
        if origen == "Telegram":
            nuevas_telegram += 1
        else:
            nuevas_motor += 1

    # El archivo de oportunidades contiene los mercados elegibles del motor,
    # incluidos los no enviados por Telegram y los que aún no tienen cuota.
    for oportunidad in oportunidades:
        archivar(oportunidad, "Motor VORTEX", sello_generacion)

    # Compatibilidad: incorpora envíos históricos de Telegram que todavía no
    # estuvieran en la auditoría, sin duplicar los ya archivados desde el motor.
    for enviada in lista_enviadas:
        archivar(
            enviada, "Telegram",
            enviada.get("enviada_en") or enviada.get("generada_en") or sello_generacion
            if isinstance(enviada, dict) else sello_generacion
        )

    auditoria["actualizado_en"] = ahora()
    guardar(auditoria)
    print(
        f"Auditoría: {nuevas_motor} oportunidades del motor y "
        f"{nuevas_telegram} envíos Telegram archivados; "
        f"{len(auditoria['registros'])} registros totales."
    )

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
