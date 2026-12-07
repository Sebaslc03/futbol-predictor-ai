#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
import seguimiento_predicciones as seg

class PruebasAuditoria(unittest.TestCase):
    def setUp(self):
        self.resultado = {
            "goles_local": 2, "goles_visitante": 1,
            "estadisticas": {"corners": 10, "amarillas": 4, "rojas": 0, "tiros_arco": 8}
        }

    def test_mas_de_goles_acertado(self):
        self.assertTrue(seg.evaluar("Más de 1.5 goles", self.resultado))

    def test_menos_de_goles_fallido(self):
        self.assertFalse(seg.evaluar("Menos de 1.5 goles", self.resultado))

    def test_doble_oportunidad(self):
        self.assertTrue(seg.evaluar("Doble oportunidad 1X", self.resultado))
        self.assertFalse(seg.evaluar("Doble oportunidad X2", self.resultado))

    def test_corners_y_tarjetas(self):
        self.assertTrue(seg.evaluar("Más de 8.5 córners", self.resultado))
        self.assertFalse(seg.evaluar("Más de 4.5 tarjetas amarillas", self.resultado))

    def test_no_fallar_si_falta_estadistica(self):
        r = {"goles_local": 1, "goles_visitante": 0, "estadisticas": {}}
        self.assertIsNone(seg.evaluar("Más de 8.5 córners", r))

if __name__ == "__main__":
    unittest.main()
