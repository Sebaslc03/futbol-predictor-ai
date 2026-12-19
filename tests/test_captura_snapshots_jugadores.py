#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas de captura prepartido inmutable."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import captura_snapshots_jugadores as modulo
import motor_predicciones


class PruebasCapturaSnapshots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ruta = Path(self.tmp.name) / "snapshots.json"
        self.ahora = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
        self.fila = {
            "fixture_id": 123, "fecha": "2026-12-19T18:00:00Z",
            "modelo_entrenado_hasta": "2026-12-17T23:00:00Z",
            "mercados": [{"mercado": "Más de 2.5 goles", "probabilidad": 64.2},
                         {"mercado": "Inválido", "probabilidad": 100}],
            "contexto_jugadores": {"local": {"bajas": {"estado": "no_consultado"}}},
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_corte_entrenamiento_usa_fecha_de_historial_normalizado(self):
        partidos = [
            {"fecha": datetime(2026, 12, 16, tzinfo=timezone.utc)},
            {"fecha": datetime(2026, 12, 17, tzinfo=timezone.utc)},
            {"fecha": datetime(2026, 12, 20, tzinfo=timezone.utc)},
        ]
        corte = motor_predicciones.fecha_maxima_entrenamiento(
            partidos, datetime(2026, 12, 19, tzinfo=timezone.utc)
        )
        self.assertEqual(corte, datetime(2026, 12, 17, tzinfo=timezone.utc))

    def test_guarda_snapshot_prepartido_sin_inventar_experimental_ni_resultado(self):
        r = modulo.registrar_snapshots([self.fila], self.ahora, self.ruta)
        fila = json.loads(self.ruta.read_text(encoding="utf-8"))["registros"][0]
        self.assertEqual(r["snapshots_nuevos"], 1)
        self.assertEqual(fila["probabilidades_base"]["Más de 2.5 goles"], 64.2)
        self.assertEqual(fila["probabilidades_experimentales"], {})
        self.assertEqual(fila["resultados"], {})
        self.assertEqual(fila["snapshot_contexto"], self.fila["contexto_jugadores"])

    def test_no_sobrescribe_snapshot_existente(self):
        modulo.registrar_snapshots([self.fila], self.ahora, self.ruta)
        modificada = dict(self.fila, contexto_jugadores={"local": {"bajas": {"cantidad": 99}}})
        r = modulo.registrar_snapshots([modificada], self.ahora, self.ruta)
        datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        self.assertEqual(r["snapshots_nuevos"], 0)
        self.assertEqual(datos["registros"][0]["snapshot_contexto"], self.fila["contexto_jugadores"])

    def test_rechaza_fixture_iniciado_o_entrenamiento_no_anterior(self):
        iniciado = dict(self.fila, fecha="2026-12-18T11:00:00Z")
        entrenamiento_futuro = dict(self.fila, modelo_entrenado_hasta="2026-12-18T13:00:00Z")
        r = modulo.registrar_snapshots([iniciado, entrenamiento_futuro], self.ahora, self.ruta)
        self.assertEqual(r["snapshots_nuevos"], 0)
        self.assertFalse(self.ruta.exists() and json.loads(self.ruta.read_text()).get("registros"))

    def test_anade_contexto_nuevo_sin_sobrescribir_snapshot_base(self):
        modulo.registrar_snapshots([self.fila], self.ahora, self.ruta)
        contexto = {
            "disponible": True, "estadisticas_individuales_disponibles": True,
            "bajas_verificadas": False, "alineacion_verificada": False,
            "local": {"estadisticas_temporada": {"jugadores_con_estadisticas": 20}},
            "visitante": {},
        }
        enriquecida = dict(self.fila, contexto_jugadores=contexto)
        despues = self.ahora.replace(hour=13)
        r = modulo.registrar_snapshots([enriquecida], despues, self.ruta)
        datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        fila = datos["registros"][0]
        self.assertEqual(r["snapshots_nuevos"], 0)
        self.assertEqual(r["observaciones_nuevas"], 1)
        self.assertEqual(fila["snapshot_contexto"], self.fila["contexto_jugadores"])
        self.assertEqual(fila["observaciones_contexto"][0]["contexto"], contexto)
        self.assertEqual(fila["probabilidades_base"]["Más de 2.5 goles"], 64.2)

    def test_no_anade_contexto_despues_del_inicio(self):
        modulo.registrar_snapshots([self.fila], self.ahora, self.ruta)
        contexto = {
            "disponible": True, "bajas_verificadas": True,
            "local": {"bajas": {"estado": "disponible", "cantidad": 1}},
        }
        enriquecida = dict(self.fila, contexto_jugadores=contexto)
        despues_del_inicio = datetime(2026, 12, 19, 19, tzinfo=timezone.utc)
        r = modulo.registrar_snapshots([enriquecida], despues_del_inicio, self.ruta)
        fila = json.loads(self.ruta.read_text(encoding="utf-8"))["registros"][0]
        self.assertEqual(r["observaciones_nuevas"], 0)
        self.assertEqual(fila.get("observaciones_contexto", []), [])

    def test_no_duplica_observacion_igual(self):
        modulo.registrar_snapshots([self.fila], self.ahora, self.ruta)
        contexto = {
            "disponible": True, "bajas_verificadas": True,
            "local": {"bajas": {"estado": "disponible", "cantidad": 1}},
        }
        enriquecida = dict(self.fila, contexto_jugadores=contexto)
        modulo.registrar_snapshots([enriquecida], self.ahora.replace(hour=13), self.ruta)
        r = modulo.registrar_snapshots([enriquecida], self.ahora.replace(hour=14), self.ruta)
        fila = json.loads(self.ruta.read_text(encoding="utf-8"))["registros"][0]
        self.assertEqual(r["observaciones_nuevas"], 0)
        self.assertEqual(len(fila["observaciones_contexto"]), 1)

    def test_preserva_registros_previos(self):
        self.ruta.write_text(json.dumps({"registros": [{"fixture_id": "anterior"}]}))
        modulo.registrar_snapshots([self.fila], self.ahora, self.ruta)
        self.assertEqual(len(json.loads(self.ruta.read_text())["registros"]), 2)


if __name__ == "__main__":
    unittest.main()
