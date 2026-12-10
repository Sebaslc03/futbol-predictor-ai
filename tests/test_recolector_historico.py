#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas del calendario progresivo de consultas estadísticas."""

import unittest
from datetime import datetime, timedelta, timezone

import recolector_historico as recolector


class PruebasReintentosEstadisticas(unittest.TestCase):
    def fecha(self, dias_antes):
        return (datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
                - timedelta(days=dias_antes)).isoformat()

    def test_espera_progresiva_1_7_30_dias(self):
        self.assertEqual(
            [recolector.dias_espera_reintento_estadisticas({"estadisticas_intentos": n})
             for n in (0, 1, 2, 3, 4, 10)],
            [1, 1, 7, 30, 30, 30],
        )

    def test_primer_intento_se_hace_inmediatamente(self):
        self.assertTrue(recolector.necesita_consulta_estadisticas(
            {"estadisticas": None}, self.fecha(0)
        ))

    def test_segundo_intento_espera_un_dia(self):
        registro = {
            "estadisticas": None,
            "estadisticas_consultadas_en": self.fecha(0),
            "estadisticas_intentos": 1,
        }
        self.assertFalse(recolector.necesita_consulta_estadisticas(registro, self.fecha(0)))
        self.assertTrue(recolector.necesita_consulta_estadisticas(registro, self.fecha(1)))

    def test_tercer_intento_espera_siete_dias(self):
        registro = {
            "estadisticas": None,
            "estadisticas_consultadas_en": self.fecha(0),
            "estadisticas_intentos": 2,
        }
        self.assertFalse(recolector.necesita_consulta_estadisticas(registro, self.fecha(6)))
        self.assertTrue(recolector.necesita_consulta_estadisticas(registro, self.fecha(7)))

    def test_intentos_posteriores_esperan_treinta_dias(self):
        registro = {
            "estadisticas": None,
            "estadisticas_consultadas_en": self.fecha(0),
            "estadisticas_intentos": 3,
        }
        self.assertFalse(recolector.necesita_consulta_estadisticas(registro, self.fecha(29)))
        self.assertTrue(recolector.necesita_consulta_estadisticas(registro, self.fecha(30)))

    def test_estadisticas_completas_no_se_reconsultan(self):
        completas = {
            "local": {"corners": 0, "amarillas": 1, "tiros_arco": 4, "tiros_totales": 10},
            "visitante": {"corners": 0, "amarillas": 2, "tiros_arco": 3, "tiros_totales": 8},
        }
        registro = {
            "estadisticas": completas,
            "estadisticas_consultadas_en": self.fecha(100),
            "estadisticas_intentos": 10,
        }
        self.assertFalse(recolector.necesita_consulta_estadisticas(registro, self.fecha(0)))


if __name__ == "__main__":
    unittest.main()
