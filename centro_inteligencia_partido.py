"""Contrato local y sin red para construir expedientes de inteligencia por partido.

Este módulo NO consulta proveedores, no altera probabilidades y no publica picks.
Solo normaliza evidencias ya obtenidas por los recolectores existentes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

SECCIONES = (
    "equipos", "jugadores", "alineaciones", "bajas", "corners",
    "tarjetas", "faltas", "arbitro", "tiros", "cuotas",
)
ESTADOS = {"disponible", "sin_datos", "no_consultado", "vencido", "invalido"}


def _fecha(valor: Any) -> datetime | None:
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        parsed = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _ahora_utc(valor: datetime | None) -> datetime:
    if valor is None:
        return datetime.now(timezone.utc)
    if valor.tzinfo is None:
        return valor.replace(tzinfo=timezone.utc)
    return valor.astimezone(timezone.utc)


def _normalizar_evidencia(nombre: str, evidencia: Any, ahora: datetime) -> dict[str, Any]:
    if not isinstance(evidencia, Mapping):
        return {
            "estado": "no_consultado",
            "fuente": None,
            "capturado_en": None,
            "dato": None,
            "motivo": "No existe evidencia estructurada para esta sección.",
        }

    estado = str(evidencia.get("estado", "no_consultado")).strip().lower()
    if estado not in ESTADOS:
        estado = "invalido"
    fuente = evidencia.get("fuente")
    capturado = evidencia.get("capturado_en")
    fecha = _fecha(capturado)
    max_edad = evidencia.get("max_edad_minutos")
    dato = evidencia.get("dato")

    if estado == "disponible":
        if not fuente or not fecha or dato is None:
            estado = "invalido"
        elif fecha > ahora:
            estado = "invalido"
        elif isinstance(max_edad, (int, float)) and max_edad >= 0:
            edad = (ahora - fecha).total_seconds() / 60
            if edad > max_edad:
                estado = "vencido"

    motivo = evidencia.get("motivo")
    if estado == "invalido" and not motivo:
        motivo = "La evidencia disponible no cumple los metadatos mínimos."
    elif estado == "vencido" and not motivo:
        motivo = "La evidencia superó su antigüedad máxima declarada."

    return {
        "estado": estado,
        "fuente": str(fuente) if fuente else None,
        "capturado_en": fecha.isoformat() if fecha else None,
        "dato": dato if estado == "disponible" else None,
        "motivo": str(motivo) if motivo else None,
    }


def construir_expediente(
    fixture: Mapping[str, Any],
    evidencias: Mapping[str, Any],
    ahora: datetime | None = None,
) -> dict[str, Any]:
    """Construye una ficha auditable; no completa ni infiere datos ausentes.

    Cada evidencia usa: estado, fuente, capturado_en, dato y, opcionalmente,
    max_edad_minutos/motivo. Las evidencias vencidas o inválidas no se exponen
    como datos utilizables.
    """
    if not isinstance(fixture, Mapping):
        raise TypeError("fixture debe ser un mapping")
    if not isinstance(evidencias, Mapping):
        raise TypeError("evidencias debe ser un mapping")

    instante = _ahora_utc(ahora)
    secciones = {
        nombre: _normalizar_evidencia(nombre, evidencias.get(nombre), instante)
        for nombre in SECCIONES
    }
    estados = [item["estado"] for item in secciones.values()]
    disponibles = sum(estado == "disponible" for estado in estados)
    no_disponibles = [nombre for nombre, item in secciones.items()
                      if item["estado"] != "disponible"]

    return {
        "version_esquema": "1.0",
        "fixture": {
            "id": str(fixture.get("id")) if fixture.get("id") is not None else None,
            "local": fixture.get("local"),
            "visitante": fixture.get("visitante"),
            "competicion": fixture.get("competicion"),
            "inicio": fixture.get("inicio"),
        },
        "generado_en": instante.isoformat(),
        "secciones": secciones,
        "calidad": {
            "total_secciones": len(SECCIONES),
            "secciones_disponibles": disponibles,
            "secciones_no_disponibles": len(SECCIONES) - disponibles,
            "cobertura_pct": round(disponibles / len(SECCIONES) * 100, 2),
            "faltantes_o_no_utilizables": no_disponibles,
            "apto_para_decision_automatica": False,
            "motivo": (
                "La ficha organiza evidencias; la aptitud requiere reglas "
                "predictivas y validación específica por mercado."
            ),
        },
    }
