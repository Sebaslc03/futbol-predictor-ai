#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Envía por Telegram oportunidades prepartido ya calculadas por VORTEX AI.

Lee datos/predicciones.json y mantiene un registro idempotente para no repetir
alertas. Las oportunidades nuevas se filtran antes de aplicar el límite por
ejecución, para que las que queden pendientes puedan enviarse en ciclos futuros.
"""
import hashlib
import html
import json
import math
import os
import sys
import time
import unicodedata
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent
ARCHIVO_PRED = ROOT / "datos" / "predicciones.json"
ARCHIVO_CUOTAS = ROOT / "datos" / "cuotas_1xbet.json"
ARCHIVO_CUOTAS_BETANO = ROOT / "datos" / "cuotas_betano.json"
ARCHIVO_CUOTAS_SELECCIONADAS = ROOT / "datos" / "cuotas_seleccionadas_sombra.json"
ARCHIVO_REFERENCIAS = ROOT / "datos" / "referencias_cuotas_1xbet.json"
ARCHIVO_ESTADO = ROOT / "datos" / "alertas_telegram_enviadas.json"
ARCHIVO_SEGUIMIENTO_TELEGRAM = ROOT / "datos" / "predicciones_telegram_enviadas.json"
UMBRAL_PROBABILIDAD = float(os.getenv("VORTEX_ALERTA_MIN_PROBABILIDAD", "65"))
CUOTA_MINIMA = float(os.getenv("VORTEX_ALERTA_CUOTA_MINIMA", "1.50"))
SELECCIONES_POR_COMBO = 3
# Límite operativo: hasta cuatro combos completos de tres selecciones.
# Las variables de entorno pueden reducir el cupo, pero nunca ampliarlo.
MAX_SELECCIONES_DIARIAS = max(
    0, min(12, int(os.getenv("VORTEX_ALERTA_MAX_DIARIAS", "12")))
)
MAX_COMBOS_DIARIOS = max(
    0,
    min(
        4,
        MAX_SELECCIONES_DIARIAS // SELECCIONES_POR_COMBO,
        int(os.getenv("VORTEX_MAX_COMBOS_DIARIOS", "4")),
    ),
)
VALOR_ESPERADO_MINIMO = float(os.getenv("VORTEX_ALERTA_VALOR_ESPERADO_MINIMO", "0.03"))
MAX_EDAD_CUOTA_MINUTOS = float(os.getenv("VORTEX_ALERTA_MAX_EDAD_CUOTA_MINUTOS", "10"))
MAX_EDAD_HORAS = float(os.getenv("VORTEX_ALERTA_MAX_EDAD_HORAS", "36"))
MAX_ANTICIPACION_HORAS = float(os.getenv("VORTEX_ALERTA_MAX_ANTICIPACION_HORAS", "72"))
VERSION_FILTRO_ALERTAS = "hoy_72h_v1"
MAX_ALERTAS_POR_EJECUCION = int(os.getenv("VORTEX_ALERTA_MAX_POR_EJECUCION", "0"))
CONFIANZAS_VALIDAS = {"media", "alta", "muy alta", "media-alta"}


def leer_json(ruta, defecto):
    if not ruta.exists():
        return defecto
    with ruta.open("r", encoding="utf-8") as archivo:
        return json.load(archivo)


def guardar_estado(enviadas, historial_envios=None, bloqueo_legacy_dia=None):
    """Guarda hashes, historial diario y bloqueo temporal de estados antiguos sin fecha."""
    ARCHIVO_ESTADO.parent.mkdir(parents=True, exist_ok=True)
    estado_previo = leer_json(ARCHIVO_ESTADO, {})
    archivadas = set(estado_previo.get("enviadas_archivadas", []))
    # Los hashes archivados siguen bloqueando duplicados, pero no reaparecen
    # en el contador de envíos activos del nuevo seguimiento.
    activas = set(enviadas) - archivadas
    estado = {
        "enviadas": sorted(activas)[-5000:],
        "historial_envios": (historial_envios or [])[-5000:],
        "bloqueo_legacy_dia": bloqueo_legacy_dia,
        "enviadas_archivadas": estado_previo.get("enviadas_archivadas", []),
        "historial_envios_archivado": estado_previo.get("historial_envios_archivado", []),
        "actualizado_en": datetime.now(timezone.utc).isoformat(),
    }
    temporal = ARCHIVO_ESTADO.with_suffix(".tmp")
    temporal.write_text(
        json.dumps(estado, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporal.replace(ARCHIVO_ESTADO)


def debe_bloquear_cupo_legacy(enviadas_activas, historial_envios, bloqueo_legacy_dia):
    """Bloquea solo si existen envíos activos antiguos sin fecha verificable."""
    return bool(enviadas_activas) and not historial_envios and not bloqueo_legacy_dia


def fecha_iso(valor):
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def construir_snapshot_cuotas_unificado(datos_betano, datos_1xbet, ahora=None):
    """Combina cuotas confirmadas: Betano principal y 1xBet como respaldo.

    Solo incorpora precios con bookmaker verificado, fixture/mercado exactos,
    cuota mínima y captura fresca. No consulta APIs ni modifica archivos.
    """
    ahora = ahora or datetime.now(timezone.utc)
    proveedores = (
        ("Betano", "32", datos_betano),
        ("1xBet", "11", datos_1xbet),
    )
    partidos = {}
    for casa, bookmaker_esperado, snapshot in proveedores:
        if not isinstance(snapshot, dict):
            continue
        casa_api = str(snapshot.get("casa_confirmada_por_api") or snapshot.get("casa") or "").strip()
        bookmaker_global = str(snapshot.get("bookmaker_id") or "")
        if casa_api.casefold() != casa.casefold() or bookmaker_global != bookmaker_esperado:
            continue
        for fixture_id, partido in (snapshot.get("partidos") or {}).items():
            if not isinstance(partido, dict):
                continue
            for mercado, dato in (partido.get("cuotas") or {}).items():
                if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
                    continue
                if str(dato.get("bookmaker_id") or bookmaker_global) != bookmaker_esperado:
                    continue
                if dato.get("fixture_id") is not None and str(dato.get("fixture_id")) != str(fixture_id):
                    continue
                try:
                    cuota = float(dato.get("cuota"))
                except (TypeError, ValueError, OverflowError):
                    continue
                sello = dato.get("capturada_en") or dato.get("confirmada_en") or dato.get("actualizada_en")
                capturada = fecha_iso(sello)
                if not math.isfinite(cuota) or cuota < CUOTA_MINIMA or capturada is None:
                    continue
                edad = (ahora - capturada).total_seconds() / 60
                if edad < -2 or edad > MAX_EDAD_CUOTA_MINUTOS:
                    continue
                # Betano se procesa primero. Solo se usa 1xBet si Betano no
                # tiene una cuota confirmada, fresca y admisible para ese mercado.
                destino = partidos.setdefault(str(fixture_id), {"cuotas": {}})
                if mercado in destino["cuotas"]:
                    continue
                normalizado = dict(dato)
                normalizado.update({
                    "cuota": cuota,
                    "casa": casa,
                    "bookmaker_id": int(bookmaker_esperado),
                    "fixture_id": str(fixture_id),
                    "capturada_en": sello,
                })
                destino["cuotas"][mercado] = normalizado
    return {"proveedor_principal": "Betano", "partidos": partidos}


def clave_oportunidad(item):
    base = "|".join(str(item.get(k, "")) for k in (
        "fixture_id", "fecha", "local", "visitante", "mercado"
    ))
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def clave_mercado_equivalente(valor):
    """Normaliza solo diferencias de escritura; nunca cambia línea, lado o tipo."""
    texto = unicodedata.normalize("NFKD", str(valor or "").casefold())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    texto = " ".join(texto.replace("_", " ").split())
    # API-Football puede etiquetar el mismo mercado como 'corners local'
    # o 'corners del local'. Esta equivalencia no altera la selección ni la línea.
    texto = texto.replace("córners", "corners")
    texto = __import__("re").sub(r"\bcorners\s+(local|visitante)\b", r"corners del \1", texto)
    return texto


def _cuota_1xbet_confirmada(item, datos_cuotas, ahora):
    if not isinstance(datos_cuotas, dict):
        return None
    casa = str(datos_cuotas.get("casa_confirmada_por_api") or datos_cuotas.get("casa") or "").strip().casefold()
    bookmaker_global = datos_cuotas.get("bookmaker_id")
    if casa != "1xbet" or bookmaker_global is None:
        return None
    partidos = datos_cuotas.get("partidos", {})
    partido = partidos.get(str(item.get("fixture_id")), {}) if isinstance(partidos, dict) else {}
    cuotas = partido.get("cuotas", {}) if isinstance(partido, dict) else {}
    if not isinstance(cuotas, dict):
        return None
    mercado = item.get("mercado")
    dato = cuotas.get(mercado)
    if dato is None:
        clave = clave_mercado_equivalente(mercado)
        coincidencias = [v for k, v in cuotas.items() if clave_mercado_equivalente(k) == clave]
        if len(coincidencias) != 1:
            return None
        dato = coincidencias[0]
    if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
        return None
    if dato.get("fixture_id") is not None and str(dato.get("fixture_id")) != str(item.get("fixture_id")):
        return None
    if dato.get("bookmaker_id") is None or str(dato.get("bookmaker_id")) != str(bookmaker_global):
        return None
    try:
        cuota = float(dato.get("cuota"))
    except (TypeError, ValueError):
        return None
    sello = dato.get("confirmada_en") or dato.get("actualizada_en")
    confirmada = fecha_iso(sello)
    if not math.isfinite(cuota) or cuota < CUOTA_MINIMA or confirmada is None:
        return None
    edad = (ahora - confirmada).total_seconds() / 60
    if edad < -2 or edad > MAX_EDAD_CUOTA_MINUTOS:
        return None
    return {"cuota": cuota, "casa": "1xBet", "fuente": "API-Football / 1xBet",
            "bookmaker_id": bookmaker_global, "capturada_en": sello}


def _cuota_1xbet_referencia(item, ahora):
    datos = leer_json(ARCHIVO_REFERENCIAS, {})
    partidos = datos.get("partidos", {}) if isinstance(datos, dict) else {}
    mercados = partidos.get(str(item.get("fixture_id")), {}) if isinstance(partidos, dict) else {}
    if not isinstance(mercados, dict):
        return None
    mercado = item.get("mercado")
    lista = mercados.get(mercado)
    if lista is None:
        clave = clave_mercado_equivalente(mercado)
        coincidencias = [v for k, v in mercados.items() if clave_mercado_equivalente(k) == clave]
        if len(coincidencias) != 1:
            return None
        lista = coincidencias[0]
    if not isinstance(lista, list):
        return None
    candidatas = [x for x in lista if isinstance(x, dict)
                  and str(x.get("casa", "")).strip().casefold() == "1xbet"
                  and str(x.get("bookmaker_id")) == "11"]
    if len(candidatas) != 1:
        return None
    dato = candidatas[0]
    try:
        cuota = float(dato.get("cuota"))
    except (TypeError, ValueError):
        return None
    sello = dato.get("actualizada_en")
    capturada = fecha_iso(sello)
    if not math.isfinite(cuota) or cuota < CUOTA_MINIMA or capturada is None:
        return None
    edad = (ahora - capturada).total_seconds() / 60
    if edad < -2 or edad > MAX_EDAD_CUOTA_MINUTOS:
        return None
    return {"cuota": cuota, "casa": "1xBet", "fuente": "API-Football / referencia 1xBet",
            "bookmaker_id": 11, "capturada_en": sello}


def _cuota_proveedor_seleccionado(item, datos_cuotas, ahora):
    """Lee el snapshot unificado: Betano principal y 1xBet solo como respaldo."""
    if not isinstance(datos_cuotas, dict) or datos_cuotas.get("proveedor_principal") != "Betano":
        return None
    partidos = datos_cuotas.get("partidos", {})
    partido = partidos.get(str(item.get("fixture_id")), {}) if isinstance(partidos, dict) else {}
    cuotas = partido.get("cuotas", {}) if isinstance(partido, dict) else {}
    if not isinstance(cuotas, dict):
        return None
    mercado = item.get("mercado")
    dato = cuotas.get(mercado)
    if dato is None:
        clave = clave_mercado_equivalente(mercado)
        coincidencias = [v for k, v in cuotas.items() if clave_mercado_equivalente(k) == clave]
        if len(coincidencias) != 1:
            return None
        dato = coincidencias[0]
    if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
        return None
    casa = str(dato.get("casa") or "").strip()
    esperado = {"Betano": "32", "1xBet": "11"}.get(casa)
    if esperado is None or str(dato.get("bookmaker_id")) != esperado:
        return None
    if dato.get("fixture_id") is not None and str(dato.get("fixture_id")) != str(item.get("fixture_id")):
        return None
    try:
        cuota = float(dato.get("cuota"))
    except (TypeError, ValueError):
        return None
    sello = dato.get("capturada_en") or dato.get("confirmada_en") or dato.get("actualizada_en")
    capturada = fecha_iso(sello)
    if not math.isfinite(cuota) or cuota < CUOTA_MINIMA or capturada is None:
        return None
    edad = (ahora - capturada).total_seconds() / 60
    if edad < -2 or edad > MAX_EDAD_CUOTA_MINUTOS:
        return None
    return {"cuota": cuota, "casa": casa, "fuente": "API-Football / " + casa,
            "bookmaker_id": int(esperado), "capturada_en": sello}


def obtener_cuota_confirmada(item, datos_cuotas, ahora):
    """Usa el selector unificado cuando existe; conserva compatibilidad legacy."""
    if isinstance(datos_cuotas, dict) and datos_cuotas.get("proveedor_principal") == "Betano":
        return _cuota_proveedor_seleccionado(item, datos_cuotas, ahora)
    return _cuota_1xbet_confirmada(item, datos_cuotas, ahora)

def seleccionar_oportunidades(datos, ahora=None, datos_cuotas=None):
    ahora = ahora or datetime.now(timezone.utc)
    if datos_cuotas is None:
        # El snapshot unificado es oficial cuando existe; no recurrir a cuotas antiguas.
        if ARCHIVO_CUOTAS_SELECCIONADAS.exists():
            datos_cuotas = leer_json(ARCHIVO_CUOTAS_SELECCIONADAS, {})
        else:
            datos_betano = leer_json(ARCHIVO_CUOTAS_BETANO, {})
            datos_1xbet = leer_json(ARCHIVO_CUOTAS, {})
            datos_cuotas = construir_snapshot_cuotas_unificado(
                datos_betano, datos_1xbet, ahora=ahora
            )
    generado = fecha_iso(datos.get("generado_en"))
    if generado is None:
        raise ValueError("predicciones.json no contiene generado_en válido.")
    edad_horas = (ahora - generado).total_seconds() / 3600
    if edad_horas < -1 or edad_horas > MAX_EDAD_HORAS:
        print(
            "Datos de predicción vencidos o con fecha futura "
            f"({edad_horas:.1f} h); no se envían alertas."
        )
        return []

    oportunidades = datos.get("oportunidades", [])
    if not isinstance(oportunidades, list):
        raise ValueError("El campo oportunidades no es una lista.")

    salida = []
    descartadas_probabilidad = 0
    descartadas_calibracion = 0
    descartadas_confianza = 0
    descartadas_fecha = 0
    descartadas_datos = 0
    descartadas_cuota = 0
    descartadas_valor = 0

    for item in oportunidades:
        if not isinstance(item, dict):
            descartadas_datos += 1
            continue
        # Por defecto solo se alertan probabilidades validadas.
        # El modo experimental solo se habilita explícitamente desde el workflow:
        # conserva filtros de probabilidad, confianza, fecha, cuota fresca y EV.
        permitir_experimentales = os.getenv(
            "VORTEX_ALERTA_PERMITIR_EXPERIMENTALES", "0"
        ).strip().lower() in {"1", "true", "si", "sí"}
        if item.get("probabilidad_validada") is not True and not permitir_experimentales:
            descartadas_calibracion += 1
            continue
        try:
            prob = float(item.get("probabilidad"))
        except (TypeError, ValueError):
            descartadas_probabilidad += 1
            continue
        if not math.isfinite(prob) or not 0 <= prob <= 100 or prob < UMBRAL_PROBABILIDAD:
            descartadas_probabilidad += 1
            continue

        confianza = str(
            item.get("confianza_modelo", item.get("confianza", ""))
        ).strip().lower()
        if confianza not in CONFIANZAS_VALIDAS:
            descartadas_confianza += 1
            continue

        inicio = fecha_iso(item.get("fecha"))
        # Solo se avisa antes del inicio: no se presenta un pronóstico
        # prepartido como si fuera un análisis actualizado en directo.
        if inicio is None or inicio <= ahora:
            descartadas_fecha += 1
            continue
        horas_hasta_inicio = (inicio - ahora).total_seconds() / 3600
        if horas_hasta_inicio > MAX_ANTICIPACION_HORAS:
            descartadas_fecha += 1
            continue

        if not item.get("fixture_id") or not item.get("mercado"):
            descartadas_datos += 1
            continue

        cuota = obtener_cuota_confirmada(item, datos_cuotas, ahora)
        if cuota is None:
            descartadas_cuota += 1
            continue

        # Valor esperado neto por unidad apostada: (probabilidad x cuota) - 1.
        # Se exige un margen mínimo adicional para evitar alertas sin ventaja estimada.
        valor_esperado = (prob / 100.0) * cuota["cuota"] - 1.0
        if valor_esperado < VALOR_ESPERADO_MINIMO:
            descartadas_valor += 1
            continue

        oportunidad = dict(item)
        sello_captura = cuota.get("capturada_en")
        if not sello_captura:
            descartadas_cuota += 1
            continue
        oportunidad["cuota"] = cuota["cuota"]
        oportunidad["cuota_casa"] = cuota["casa"]
        oportunidad["cuota_fuente"] = cuota["fuente"]
        oportunidad["cuota_bookmaker_id"] = cuota["bookmaker_id"]
        oportunidad["cuota_capturada_en"] = sello_captura
        if cuota["casa"] == "1xBet":
            oportunidad["cuota_1xbet"] = cuota["cuota"]
            oportunidad["cuota_1xbet_confirmada_en"] = sello_captura
            oportunidad["cuota_1xbet_capturada_en"] = sello_captura
        else:
            oportunidad.pop("cuota_1xbet", None)
            oportunidad.pop("cuota_1xbet_confirmada_en", None)
            oportunidad.pop("cuota_1xbet_capturada_en", None)
        oportunidad["valor_esperado_pct"] = round(valor_esperado * 100, 2)
        salida.append(oportunidad)

    # Primero partidos de hoy en Colombia; después los próximos partidos dentro de la ventana de 72 horas.
    hoy_colombia = ahora.astimezone(ZoneInfo("America/Bogota")).date()
    salida.sort(key=lambda x: (
        0 if fecha_iso(x.get("fecha")).astimezone(ZoneInfo("America/Bogota")).date() == hoy_colombia else 1,
        -float(x.get("valor_esperado_pct", 0)),
        -float(x.get("probabilidad", 0)),
        fecha_iso(x.get("fecha")) or datetime.max.replace(tzinfo=timezone.utc)
    ))

    print(
        "Diagnóstico de filtros: "
        f"oportunidades={len(oportunidades)}, "
        f"válidas={len(salida)}, "
        f"descartadas_probabilidad={descartadas_probabilidad}, "
        f"descartadas_calibracion={descartadas_calibracion}, "
        f"descartadas_confianza={descartadas_confianza}, "
        f"descartadas_fecha={descartadas_fecha}, "
        f"descartadas_datos={descartadas_datos}, "
        f"descartadas_cuota={descartadas_cuota}, "
        f"descartadas_valor={descartadas_valor} "
        f"(probabilidad mínima {UMBRAL_PROBABILIDAD:.1f}%, cuota mínima {CUOTA_MINIMA:.2f} sin máximo, valor esperado mínimo {VALOR_ESPERADO_MINIMO:.1%}, confirmada en los últimos "
        f"{MAX_EDAD_CUOTA_MINUTOS:.0f} min)."
    )
    # No aplicar aquí el límite: primero se eliminan las ya enviadas.
    # Así, las oportunidades 11 en adelante no quedan bloqueadas para siempre.
    return salida


def aplicar_filtro_elite(oportunidades, ahora=None):
    """Ordena por calidad cuantificable y evita concentrar alertas en un solo partido.

    Ponderación: valor esperado 45%, probabilidad 35%, confianza 20%.
    No modifica ni sustituye los filtros de calibración, cuota o probabilidad.
    """
    pesos_confianza = {
        "muy alta": 1.0,
        "alta": 0.85,
        "media-alta": 0.75,
        "media": 0.60,
    }
    puntuadas = []
    for item in oportunidades:
        oportunidad = dict(item)
        prob = float(oportunidad.get("probabilidad", 0))
        ev = float(oportunidad.get("valor_esperado_pct", 0))
        confianza = str(
            oportunidad.get("confianza_modelo", oportunidad.get("confianza", ""))
        ).strip().lower()

        # Escalas acotadas: valores extremos no dominan indefinidamente el ranking.
        score_ev = min(30.0, max(3.0, ev)) / 30.0 * 45.0
        score_prob = min(90.0, max(65.0, prob))
        score_prob = (score_prob - 65.0) / 25.0 * 35.0
        score_confianza = pesos_confianza.get(confianza, 0.0) * 20.0
        # Bono acotado de popularidad: impulsa ligas preferidas sin compensar
        # una cuota no confirmada, un modelo inválido o una probabilidad insuficiente.
        try:
            bono_liga = min(5.0, max(0.0, float(
                oportunidad.get("bono_prioridad_liga", 0)
            )))
        except (TypeError, ValueError):
            bono_liga = 0.0
        puntuacion = round(score_ev + score_prob + score_confianza + bono_liga, 2)

        oportunidad["puntuacion_calidad"] = puntuacion
        oportunidad["bono_prioridad_liga_aplicado"] = bono_liga
        oportunidad["criterios_calidad"] = {
            "valor_esperado_pct": round(ev, 2),
            "probabilidad_pct": round(prob, 2),
            "confianza": confianza,
            "ponderacion": "EV 45% + probabilidad 35% + confianza 20% + bono de liga popular 0-5 puntos",
        }
        puntuadas.append(oportunidad)

    ahora = ahora or datetime.now(timezone.utc)
    hoy_colombia = ahora.astimezone(ZoneInfo("America/Bogota")).date()
    puntuadas.sort(key=lambda x: (
        0 if fecha_iso(x.get("fecha")) and fecha_iso(x.get("fecha")).astimezone(ZoneInfo("America/Bogota")).date() == hoy_colombia else 1,
        -float(x.get("puntuacion_calidad", 0)),
        -float(x.get("valor_esperado_pct", 0)),
        -float(x.get("probabilidad", 0)),
        fecha_iso(x.get("fecha")) or datetime.max.replace(tzinfo=timezone.utc),
    ))

    # Una sola selección por partido: evita enviar varias apuestas correlacionadas
    # del mismo encuentro dentro del cupo diario.
    mejores = []
    fixtures_usados = set()
    for item in puntuadas:
        fixture = str(item.get("fixture_id", ""))
        if not fixture or fixture in fixtures_usados:
            continue
        fixtures_usados.add(fixture)
        mejores.append(item)

    print(
        f"Filtro élite: {len(oportunidades)} candidatas aptas, "
        f"{len(mejores)} partidos únicos tras priorizar calidad."
    )
    return mejores


def contar_enviadas_hoy(historial_envios, ahora=None):
    """Cuenta alertas ya confirmadas durante el día calendario de Colombia."""
    ahora = ahora or datetime.now(timezone.utc)
    hoy = ahora.astimezone(ZoneInfo("America/Bogota")).date()
    total = 0
    for registro in historial_envios if isinstance(historial_envios, list) else []:
        if not isinstance(registro, dict):
            continue
        sello = fecha_iso(registro.get("enviada_en"))
        if sello and sello.astimezone(ZoneInfo("America/Bogota")).date() == hoy:
            total += 1
    return total


def contar_combos_hoy(historial_envios, ahora=None):
    """Cuenta combos de la configuración vigente enviados hoy en Colombia."""
    ahora = ahora or datetime.now(timezone.utc)
    hoy = ahora.astimezone(ZoneInfo("America/Bogota")).date()
    combos = set()
    for registro in historial_envios if isinstance(historial_envios, list) else []:
        if not isinstance(registro, dict) or not registro.get("combo_id"):
            continue
        if registro.get("version_filtro") != VERSION_FILTRO_ALERTAS:
            continue
        sello = fecha_iso(registro.get("enviada_en"))
        if sello and sello.astimezone(ZoneInfo("America/Bogota")).date() == hoy:
            combos.add(str(registro["combo_id"]))
    return len(combos)


def construir_combos(oportunidades, tamano=SELECCIONES_POR_COMBO):
    """Agrupa primero por fecha local; solo mezcla días para completar un combo."""
    if tamano < 2:
        raise ValueError("Un combo debe contener al menos dos selecciones.")

    zona = ZoneInfo("America/Bogota")
    grupos_por_dia = {}
    fixtures_vistos = set()
    for item in oportunidades:
        inicio = fecha_iso(item.get("fecha"))
        fixture_id = item.get("fixture_id")
        if inicio is None or fixture_id in (None, ""):
            continue
        # Un partido solo puede ocupar una plaza del combo, aunque el motor
        # haya generado varios mercados para el mismo fixture. Se conserva
        # la primera oportunidad, que ya llega ordenada por calidad.
        fixture_id = str(fixture_id)
        if fixture_id in fixtures_vistos:
            continue
        fixtures_vistos.add(fixture_id)
        dia = inicio.astimezone(zona).date()
        grupos_por_dia.setdefault((str(item.get("cuota_casa") or "1xBet"), dia), []).append(item)

    # Mantiene el orden de calidad ya calculado dentro de cada día.
    dias = sorted(grupos_por_dia, key=lambda x: (x[1], x[0]))
    pendientes_por_casa = {}
    combos = []

    def agregar_combo(grupo):
        fixtures = [str(x.get("fixture_id")) for x in grupo]
        if len(set(fixtures)) != tamano:
            raise ValueError("Combo contiene partidos repetidos.")
        ids = sorted(clave_oportunidad(x) for x in grupo)
        combo_id = hashlib.sha256("|".join(ids).encode("utf-8")).hexdigest()
        cuota_total = 1.0
        for item in grupo:
            cuota = float(item.get("cuota", item.get("cuota_1xbet", 0)))
            if not math.isfinite(cuota) or cuota <= 1:
                raise ValueError("Combo contiene una cuota inválida.")
            cuota_total *= cuota
        combos.append({
            "id": combo_id,
            "selecciones": list(grupo),
            "cuota_total": round(cuota_total, 2),
            "casa": str(grupo[0].get("cuota_casa") or "1xBet"),
        })

    for clave_grupo in dias:
        casa, dia = clave_grupo
        pendientes = pendientes_por_casa.setdefault(casa, [])
        pendientes.extend(grupos_por_dia[clave_grupo])
        while len(pendientes) >= tamano:
            grupo = pendientes[:tamano]
            del pendientes[:tamano]
            agregar_combo(grupo)

    # Si quedaron menos de tres, no se envía un combo incompleto.
    return combos


def construir_mensaje_combo(combo, numero):
    partes = [
        f"⚡ <b>VORTEX AI | COMBO {numero}</b>",
        f"🎯 <b>{len(combo['selecciones'])} selecciones | Cuota combinada referencial ({html.escape(combo.get('casa', '1xBet'))}): {combo['cuota_total']:.2f}</b>",
        "",
    ]
    for indice, item in enumerate(combo["selecciones"], 1):
        local = html.escape(str(item.get("local", "Local")))
        visitante = html.escape(str(item.get("visitante", "Visitante")))
        liga = html.escape(str(item.get("liga", "Liga no especificada")))
        mercado = html.escape(str(item.get("mercado", "Mercado")))
        fecha = fecha_iso(item.get("fecha"))
        fecha_txt = fecha.astimezone(timezone.utc).strftime("%d/%m %H:%M UTC") if fecha else "No disponible"
        partes.extend([
            f"<b>{indice}. {local} vs {visitante}</b>",
            f"🏆 {liga}",
            f"🎯 {mercado}",
            f"📊 Probabilidad: {float(item.get('probabilidad', 0)):.1f}%",
            ("⚠️ Probabilidad EXPERIMENTAL · aún sin validación histórica" if item.get("probabilidad_validada") is not True else "✅ Probabilidad validada fuera de muestra"),
            f"💹 Cuota {html.escape(str(item.get('cuota_casa') or '1xBet'))}: {float(item.get('cuota', item.get('cuota_1xbet', 0))):.2f}",
            f"🕒 Inicio: {fecha_txt}",
            "",
        ])
    partes.append("⚠️ Cuota combinada calculada multiplicando cuotas individuales confirmadas. No se presenta una probabilidad conjunta como calibrada. Verifica disponibilidad antes de apostar.")
    return "\n".join(partes)


def construir_mensaje(item):
    local = html.escape(str(item.get("local", "Local")))
    visitante = html.escape(str(item.get("visitante", "Visitante")))
    liga = html.escape(str(item.get("liga", "Liga no especificada")))
    mercado = html.escape(str(item.get("mercado", "Mercado")))
    fecha = fecha_iso(item.get("fecha"))
    fecha_txt = fecha.astimezone(timezone.utc).strftime("%d/%m/%Y %H:%M UTC") if fecha else "No disponible"
    prob = float(item.get("probabilidad", 0))
    confianza = html.escape(str(
        item.get("confianza_modelo", item.get("confianza", "No especificada"))
    ))
    cuota = item.get("cuota", item.get("cuota_1xbet"))
    casa_cuota = html.escape(str(item.get("cuota_casa") or "1xBet"))
    valor_esperado = item.get("valor_esperado_pct")
    valor_esperado_txt = f"{float(valor_esperado):+.1f}%" if isinstance(valor_esperado, (int, float)) else "No disponible"
    if isinstance(cuota, (int, float)) and cuota > 1:
        cuota_txt = f"{cuota:.2f}"
    else:
        cuota_txt = "Pendiente de confirmar"
    estado = html.escape(
        str(item.get("estado", "")) or "Oportunidad calculada por VORTEX AI"
    )
    return (
        "⚡ <b>VORTEX AI | OPORTUNIDAD DETECTADA</b>\n\n"
        f"⚽ <b>{local} vs {visitante}</b>\n"
        f"🏆 {liga}\n"
        f"🎯 <b>Mercado:</b> {mercado}\n"
        f"📊 <b>Probabilidad estimada:</b> {prob:.1f}%\n"
        f"{'⚠️ PROVISIONAL: sin validación histórica' if item.get('probabilidad_validada') is not True else '✅ Validada fuera de muestra'}\n"
        f"🧠 <b>Confianza del modelo:</b> {confianza}\n"
        f"💹 <b>Cuota {casa_cuota}:</b> {cuota_txt}\n"
        f"📈 <b>Valor esperado estimado:</b> {valor_esperado_txt}\n"
        f"🏅 <b>Puntuación élite:</b> {float(item.get('puntuacion_calidad', 0)):.1f}/100\n"
        f"🕒 <b>Inicio:</b> {fecha_txt}\n\n"
        f"ℹ️ {estado}\n"
        "⚠️ Estimación estadística, no garantía de acierto. Verifica que el mercado "
        "y la cuota sigan disponibles antes de decidir."
    )


def enviar_telegram(token, chat_id, mensaje):
    """Reintenta fallos transitorios de red/Telegram sin duplicar envíos confirmados."""
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    cuerpo = urlencode({
        "chat_id": chat_id,
        "text": mensaje,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true"
    }).encode("utf-8")
    ultimo_error = None
    for intento in range(1, 4):
        solicitud = Request(url, data=cuerpo, headers={
            "Content-Type": "application/x-www-form-urlencoded"
        }, method="POST")
        try:
            with urlopen(solicitud, timeout=25) as respuesta:
                resultado = json.loads(respuesta.read().decode("utf-8"))
            if not resultado.get("ok"):
                raise RuntimeError(f"Telegram no confirmó el envío: {resultado}")
            mensaje = resultado.get("result") or {}
            chat = mensaje.get("chat") or {}
            return {
                "ok": True,
                "message_id": mensaje.get("message_id"),
                "chat_id": chat.get("id", chat_id),
                "date": mensaje.get("date"),
            }
        except HTTPError as exc:
            detalle = exc.read().decode("utf-8", errors="replace")
            # Reintentar solo rate limit y errores temporales del servidor.
            if exc.code == 429 or 500 <= exc.code < 600:
                espera = min(30, 2 ** intento)
                try:
                    payload = json.loads(detalle)
                    espera = min(60, max(1, int((payload.get("parameters") or {}).get("retry_after", espera))))
                except (ValueError, TypeError):
                    pass
                ultimo_error = RuntimeError(f"Telegram respondió HTTP {exc.code}: {detalle[:500]}")
                if intento < 3:
                    print(f"Telegram temporalmente no disponible (HTTP {exc.code}); reintento {intento + 1}/3 en {espera}s.")
                    time.sleep(espera)
                    continue
            raise RuntimeError(
                f"Telegram respondió HTTP {exc.code}: {detalle[:500]}"
            ) from exc
        except (URLError, TimeoutError, ConnectionError, OSError) as exc:
            ultimo_error = RuntimeError(f"No se pudo conectar con Telegram: {exc}")
            if intento < 3:
                espera = 2 ** intento
                print(f"Fallo transitorio de conexión con Telegram; reintento {intento + 1}/3 en {espera}s.")
                time.sleep(espera)
                continue
            raise ultimo_error from exc
    raise ultimo_error or RuntimeError("Telegram no confirmó el envío.")


def registrar_prediccion_enviada(item, combo=None, entrega=None):
    """Conserva selección y prueba de entrega devuelta por Telegram."""
    ARCHIVO_SEGUIMIENTO_TELEGRAM.parent.mkdir(parents=True, exist_ok=True)
    datos = leer_json(ARCHIVO_SEGUIMIENTO_TELEGRAM, {"predicciones": []})
    registros = datos.setdefault("predicciones", [])
    clave = clave_oportunidad(item)
    existente = next((r for r in registros if isinstance(r, dict) and r.get("id") == clave), None)
    if existente is not None:
        # Si una selección anterior se reenvía bajo el filtro vigente, asociarla
        # al combo nuevo sin duplicar el registro de seguimiento.
        existente.update({
            "combo_id": combo.get("id") if combo else None,
            "combo_cuota_total": combo.get("cuota_total") if combo else None,
            "combo_casa": combo.get("casa") if combo else None,
            "combo_selecciones": len(combo.get("selecciones", [])) if combo else 1,
            "cuota": item.get("cuota", item.get("cuota_1xbet")),
            "cuota_casa": item.get("cuota_casa", "1xBet"),
            "cuota_fuente": item.get("cuota_fuente", "API-Football / 1xBet"),
            "cuota_bookmaker_id": item.get("cuota_bookmaker_id"),
            "cuota_capturada_en": item.get("cuota_capturada_en") or item.get("cuota_1xbet_capturada_en") or item.get("cuota_1xbet_confirmada_en"),
            "cuota_1xbet": item.get("cuota_1xbet"),
            "enviada_en": datetime.now(timezone.utc).isoformat(),
            "version_filtro": VERSION_FILTRO_ALERTAS,
            "telegram_send_confirmed": bool(entrega and entrega.get("ok")),
            "telegram_message_id": entrega.get("message_id") if entrega else None,
            "telegram_chat_id": entrega.get("chat_id") if entrega else None,
        })
        datos["actualizado_en"] = datetime.now(timezone.utc).isoformat()
        temporal = ARCHIVO_SEGUIMIENTO_TELEGRAM.with_suffix(".tmp")
        temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
        temporal.replace(ARCHIVO_SEGUIMIENTO_TELEGRAM)
        return
    registros.append({
        "id": clave,
        "combo_id": combo.get("id") if combo else None,
        "combo_cuota_total": combo.get("cuota_total") if combo else None,
        "combo_casa": combo.get("casa") if combo else None,
        "combo_selecciones": len(combo.get("selecciones", [])) if combo else 1,
        "fixture_id": item.get("fixture_id"),
        "fecha": item.get("fecha"),
        "liga": item.get("liga"),
        "local": item.get("local"),
        "visitante": item.get("visitante"),
        "mercado": item.get("mercado"),
        "probabilidad": float(item.get("probabilidad", 0)),
        "confianza": item.get("confianza_modelo", item.get("confianza")),
        "cuota": item.get("cuota", item.get("cuota_1xbet")),
        "cuota_casa": item.get("cuota_casa", "1xBet"),
        "cuota_fuente": item.get("cuota_fuente", "API-Football / 1xBet"),
        "cuota_bookmaker_id": item.get("cuota_bookmaker_id"),
        "cuota_capturada_en": item.get("cuota_capturada_en") or item.get("cuota_1xbet_capturada_en") or item.get("cuota_1xbet_confirmada_en"),
        "cuota_1xbet": item.get("cuota_1xbet"),
        "cuota_1xbet_confirmada_en": item.get("cuota_1xbet_confirmada_en"),
        "cuota_1xbet_capturada_en": item.get("cuota_1xbet_capturada_en"),
        "valor_esperado_pct": item.get("valor_esperado_pct"),
        "puntuacion_calidad": item.get("puntuacion_calidad"),
        "criterios_calidad": item.get("criterios_calidad"),
        "enviada_en": datetime.now(timezone.utc).isoformat(),
        "estado": "PENDIENTE",
        "notificada": False,
        "version_filtro": VERSION_FILTRO_ALERTAS,
        "telegram_send_confirmed": bool(entrega and entrega.get("ok")),
        "telegram_message_id": entrega.get("message_id") if entrega else None,
        "telegram_chat_id": entrega.get("chat_id") if entrega else None,
    })
    datos["actualizado_en"] = datetime.now(timezone.utc).isoformat()
    temporal = ARCHIVO_SEGUIMIENTO_TELEGRAM.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(ARCHIVO_SEGUIMIENTO_TELEGRAM)


def main():
    if os.getenv("VORTEX_ALERTAS_PAUSADAS", "0").strip().lower() in {"1", "true", "si", "sí"}:
        print("ALERTAS PAUSADAS: no se enviarán combos hasta validar una casa de apuestas disponible en Colombia.")
        return 0

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError(
            "Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en GitHub Secrets."
        )

    # La ejecución manual comprueba conexión. Las ejecuciones schedule
    # siempre procesan oportunidades reales.
    if os.getenv("VORTEX_TELEGRAM_TEST", "0").strip() == "1":
        prueba = (
            "✅ <b>VORTEX AI | CONEXIÓN TELEGRAM CONFIRMADA</b>\n\n"
            "El bot pudo enviar este mensaje y GitHub recibió confirmación de Telegram.\n"
            "🔔 Las alertas automáticas revisan oportunidades cada 15 minutos.\n\n"
            "Este es un mensaje técnico de prueba; no representa una apuesta ni una predicción."
        )
        enviar_telegram(token, chat_id, prueba)
        print("Telegram confirmó el envío del mensaje de prueba.")
        return 0

    if not ARCHIVO_PRED.exists():
        raise RuntimeError("No existe datos/predicciones.json.")

    datos = leer_json(ARCHIVO_PRED, {})
    estado = leer_json(ARCHIVO_ESTADO, {"enviadas": [], "historial_envios": []})
    enviadas_activas = set(estado.get("enviadas", []))
    enviadas_archivadas = set(estado.get("enviadas_archivadas", []))
    # Los hashes archivados siguen evitando duplicados, pero no consumen el cupo actual.
    enviadas = enviadas_activas | enviadas_archivadas
    historial_envios = estado.get("historial_envios", [])
    historial_archivado = estado.get("historial_envios_archivado", [])
    if not isinstance(historial_archivado, list):
        historial_archivado = []
    if not isinstance(historial_envios, list):
        historial_envios = []
    # Los envíos hechos hoy con la configuración anterior se consideran
    # sustituidos: se conservan en historial, pero se permite recalcularlos.
    hoy_reset = datetime.now(ZoneInfo("America/Bogota")).date()
    hashes_a_recalcular = {
        str(r.get("id")) for r in historial_envios
        if isinstance(r, dict)
        and r.get("id")
        and fecha_iso(r.get("enviada_en")) is not None
        and fecha_iso(r.get("enviada_en")).astimezone(ZoneInfo("America/Bogota")).date() == hoy_reset
        and r.get("version_filtro") != VERSION_FILTRO_ALERTAS
    }
    enviadas.difference_update(hashes_a_recalcular)
    fecha_hoy_local = datetime.now(ZoneInfo("America/Bogota")).date().isoformat()
    bloqueo_legacy_dia = estado.get("bloqueo_legacy_dia")
    # El registro antiguo solo guardaba hashes, sin fecha de envío.
    # Para no superar el límite el día del cambio, se bloquea ese día por seguridad.
    if debe_bloquear_cupo_legacy(enviadas_activas, historial_envios, bloqueo_legacy_dia):
        bloqueo_legacy_dia = fecha_hoy_local
        guardar_estado(enviadas, historial_envios, bloqueo_legacy_dia)
        print("Registro antiguo sin fechas: se reserva el cupo de hoy para evitar superar 12 envíos.")

    candidatas = seleccionar_oportunidades(datos)
    nuevas = [
        item for item in candidatas
        if clave_oportunidad(item) not in enviadas
    ]

    # No volver a alertar otro mercado del mismo partido en días posteriores.
    fixtures_ya_alertados = {
        str(registro.get("fixture_id"))
        for registro in historial_envios + historial_archivado
        if isinstance(registro, dict)
        and registro.get("fixture_id") is not None
        and registro.get("version_filtro") == VERSION_FILTRO_ALERTAS
    }
    seguimiento_telegram = leer_json(
        ARCHIVO_SEGUIMIENTO_TELEGRAM, {"predicciones": []}
    )
    registros_telegram = seguimiento_telegram.get("predicciones", [])
    if isinstance(registros_telegram, list):
        fixtures_ya_alertados.update(
            str(registro.get("fixture_id"))
            for registro in registros_telegram
            if isinstance(registro, dict)
            and registro.get("fixture_id") is not None
            and registro.get("version_filtro") == VERSION_FILTRO_ALERTAS
        )
    nuevas = [
        item for item in nuevas
        if str(item.get("fixture_id")) not in fixtures_ya_alertados
    ]
    nuevas = aplicar_filtro_elite(nuevas)
    # Límite conservador por combos completos; la auditoría histórica se conserva.
    combos_enviados_hoy = contar_combos_hoy(historial_envios)
    bloqueo_activo = bloqueo_legacy_dia == fecha_hoy_local
    cupos_combos = 0 if bloqueo_activo else max(0, MAX_COMBOS_DIARIOS - combos_enviados_hoy)
    seleccionadas = nuevas[:cupos_combos * SELECCIONES_POR_COMBO]
    combos = construir_combos(seleccionadas)[:cupos_combos]

    print(
        f"Resumen Telegram: candidatas_validas={len(candidatas)}, "
        f"nuevas_pendientes={len(nuevas)}, combos_enviados_hoy={combos_enviados_hoy}, "
        f"cupo_diario_combos={MAX_COMBOS_DIARIOS}, "
        f"selecciones_por_combo={SELECCIONES_POR_COMBO}, combos_listos={len(combos)}, "
        f"selecciones_sin_combo={len(nuevas) - len(seleccionadas)}, "
        f"bloqueo_legacy_hoy={bloqueo_activo}."
    )
    if not combos:
        print("No hay suficientes selecciones nuevas aptas para formar un combo completo de tres.")
        return 0

    total_combos = 0
    total_selecciones = 0
    combos_anteriores_hoy = contar_combos_hoy(historial_envios)
    for numero, combo in enumerate(combos, combos_anteriores_hoy + 1):
        entrega = enviar_telegram(token, chat_id, construir_mensaje_combo(combo, numero))
        if not entrega.get("ok") or entrega.get("message_id") is None:
            raise RuntimeError("Telegram aceptó el envío sin devolver message_id; no se registrará el combo como trazable.")
        sello_envio = datetime.now(timezone.utc).isoformat()
        for item in combo["selecciones"]:
            clave = clave_oportunidad(item)
            enviadas.add(clave)
            historial_envios.append({
                "id": clave,
                "combo_id": combo["id"],
                "combo_cuota_total": combo["cuota_total"],
                "enviada_en": sello_envio,
                "fixture_id": item.get("fixture_id"),
                "mercado": item.get("mercado"),
                "version_filtro": VERSION_FILTRO_ALERTAS,
                "telegram_send_confirmed": True,
                "telegram_message_id": entrega["message_id"],
                "telegram_chat_id": entrega["chat_id"],
            })
            registrar_prediccion_enviada(item, combo, entrega)
            total_selecciones += 1
        guardar_estado(enviadas, historial_envios, bloqueo_legacy_dia)
        total_combos += 1
        print(f"Combo {numero} enviado: {len(combo['selecciones'])} selecciones | cuota total {combo['cuota_total']:.2f}.")
    print(f"Total: {total_combos} combos enviados, {total_selecciones} selecciones registradas.")



if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"ERROR alertas Telegram: {error}", file=sys.stderr)
        sys.exit(1)
