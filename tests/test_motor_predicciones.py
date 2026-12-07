#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas de regresión para las funciones matemáticas y temporales de VORTEX AI."""

import unittest
from datetime import datetime, timezone

import motor_predicciones as motor


class PruebasMotorVortex(unittest.TestCase):
    def test_probabilidades_1x2_suman_uno(self):
        _, mercados = motor.calcular_probabilidades(1.35, 0.95)
        total = sum(mercados[k] for k in (
            "Victoria local", "Empate", "Victoria visitante"
        ))
        self.assertAlmostEqual(total, 1.0, places=9)

    def test_doble_oportunidad_es_suma_correcta(self):
        _, p = motor.calcular_probabilidades(1.4, 1.1)
        self.assertAlmostEqual(
            p["Doble oportunidad 1X"],
            p["Victoria local"] + p["Empate"],
            places=10,
        )
        self.assertAlmostEqual(
            p["Doble oportunidad X2"],
            p["Victoria visitante"] + p["Empate"],
            places=10,
        )

    def test_over_disminuye_al_subir_linea(self):
        _, p = motor.calcular_probabilidades(1.5, 1.0)
        self.assertGreaterEqual(p["Más de 1.5 goles"], p["Más de 2.5 goles"])
        self.assertGreaterEqual(p["Más de 2.5 goles"], p["Más de 3.5 goles"])

    def test_muestras_excluyen_partidos_futuros(self):
        fecha_objetivo = datetime(2026, 12, 10, tzinfo=timezone.utc)
        historial = {
            "10": [
                {"fecha": datetime(2026, 12, 1, tzinfo=timezone.utc),
                 "rol": "local", "favor": 2, "contra": 1},
                {"fecha": datetime(2026, 12, 11, tzinfo=timezone.utc),
                 "rol": "local", "favor": 5, "contra": 0},
            ]
        }
        muestra, total = motor.muestra_rol(
            historial, 10, fecha_objetivo, "local"
        )
        self.assertEqual(total, 1)
        self.assertEqual(len(muestra), 1)
        self.assertEqual(muestra[0]["favor"], 2)

    def test_referencia_competicion_excluye_fecha_posterior(self):
        fecha_objetivo = datetime(2026, 12, 10, tzinfo=timezone.utc)
        historial = {
            "39": [
                {"fecha": datetime(2026, 12, 9, tzinfo=timezone.utc)},
                {"fecha": datetime(2026, 12, 12, tzinfo=timezone.utc)},
            ]
        }
        referencia = motor.referencia_competicion(
            historial, 39, fecha_objetivo
        )
        self.assertEqual(len(referencia), 1)

    def test_poisson_rechaza_media_invalida(self):
        for valor in (None, 0, -1):
            with self.subTest(valor=valor):
                with self.assertRaises(ValueError):
                    motor.poisson(valor)


if __name__ == "__main__":
    unittest.main()
