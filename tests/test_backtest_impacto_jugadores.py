#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas del evaluador experimental de impacto de jugadores."""
import unittest
from datetime import datetime, timedelta, timezone

import backtest_impacto_jugadores as modulo


class PruebasBacktestImpactoJugadores(unittest.TestCase):
    def fila(self, indice, base=60.0, experimental=65.0, acierto=True):
        kickoff = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=indice)
        antes = (kickoff - timedelta(hours=3)).isoformat()
        return {
            "fixture_id": str(indice),
            "fecha": kickoff.isoformat(),
            "contexto_capturado_en": antes,
            "modelo_generado_en": (kickoff - timedelta(hours=2)).isoformat(),
            "modelo_entrenado_hasta": (kickoff - timedelta(days=1)).isoformat(),
            "probabilidades_base": {"Más de 2.5 goles": base},
            "probabilidades_experimentales": {"Más de 2.5 goles": experimental},
            "resultados": {"Más de 2.5 goles": acierto},
        }

    def test_rechaza_contexto_capturado_despues_del_inicio(self):
        fila = self.fila(1)
        fila["contexto_capturado_en"] = fila["fecha"]
        self.assertEqual(modulo.validar_registros({"registros": [fila]}), [])

    def test_rechaza_modelo_entrenado_con_fecha_futura(self):
        fila = self.fila(1)
        fila["modelo_entrenado_hasta"] = (datetime.fromisoformat(fila["fecha"].replace("Z", "+00:00")) + timedelta(days=1)).isoformat()
        self.assertEqual(modulo.validar_registros({"registros": [fila]}), [])

    def test_omite_probabilidades_invalidas_y_resultados_no_booleanos(self):
        fila = self.fila(1)
        fila["probabilidades_experimentales"]["Más de 2.5 goles"] = float("nan")
        self.assertEqual(modulo.validar_registros({"registros": [fila]}), [])

    def test_deduplica_fixture_y_mercado(self):
        fila = self.fila(1)
        self.assertEqual(len(modulo.validar_registros({"registros": [fila, fila]})), 1)

    def test_muestra_insuficiente_nunca_activa(self):
        resultado = modulo.evaluar({"registros": [self.fila(i) for i in range(20)]})
        mercado = resultado["mercados"]["Más de 2.5 goles"]
        self.assertFalse(mercado["validacion_superada"])
        self.assertFalse(resultado["ajuste_en_vivo_activado"])

    def test_mejora_temporal_supera_umbral_sin_activar_motor(self):
        filas = []
        for i in range(200):
            # 160 entrenamiento, 40 prueba: no alcanza el mínimo de prueba.
            filas.append(self.fila(i, base=50, experimental=70, acierto=(i % 2 == 0)))
        resultado = modulo.evaluar({"registros": filas})
        mercado = resultado["mercados"]["Más de 2.5 goles"]
        self.assertEqual(mercado["muestra_prueba_temporal"], 40)
        self.assertFalse(mercado["validacion_superada"])
        self.assertFalse(mercado["ajuste_en_vivo_activado"])

    def test_superar_umbral_requiere_100_entrenamiento_y_50_prueba(self):
        filas = []
        for i in range(200):
            acierto = i % 2 == 0
            filas.append(self.fila(i, base=50, experimental=(50 if acierto else 1), acierto=acierto))
        resultado = modulo.evaluar({"registros": filas})
        mercado = resultado["mercados"]["Más de 2.5 goles"]
        self.assertGreaterEqual(mercado["muestra_entrenamiento"], 100)
        self.assertGreaterEqual(mercado["muestra_prueba_temporal"], 50)
        self.assertTrue(mercado["validacion_superada"])
        self.assertFalse(mercado["ajuste_en_vivo_activado"])


if __name__ == "__main__":
    unittest.main()
