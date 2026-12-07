#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
import seguimiento_predicciones as seg
import motor_predicciones as motor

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

    def test_publica_todos_los_mercados_elegibles_por_partido(self):
        partido = {"fixture_id": 123}
        candidatos = [
            {"mercado": "Más de 1.5 goles", "probabilidad": 88.2, "cuota_justa": 1.13},
            {"mercado": "Doble oportunidad 1X", "probabilidad": 86.1, "cuota_justa": 1.16},
            {"mercado": "Más de 2.5 goles", "probabilidad": 81.0, "cuota_justa": 1.23},
        ]
        resultado = motor.construir_oportunidades(partido, candidatos, {}, "Media")
        self.assertEqual(len(resultado), 3)
        self.assertEqual(resultado[0]["mercado"], "Más de 1.5 goles")

    def test_publicar_probabilidad_que_supera_el_75(self):
        resultado = motor.construir_oportunidades(
            {"fixture_id": 124},
            [{"mercado": "Más de 1.5 goles", "probabilidad": 75.0}],
            {}, "Alta"
        )
        self.assertEqual(len(resultado), 1)
        self.assertEqual(resultado[0]["probabilidad"], 75.0)

    def test_no_publicar_con_confianza_baja(self):
        resultado = motor.construir_oportunidades(
            {"fixture_id": 125},
            [{"mercado": "Más de 1.5 goles", "probabilidad": 95.0}],
            {}, "Baja"
        )
        self.assertEqual(resultado, [])

    def test_no_fallar_si_falta_estadistica(self):
        r = {"goles_local": 1, "goles_visitante": 0, "estadisticas": {}}
        self.assertIsNone(seg.evaluar("Más de 8.5 córners", r))

    def test_estado_aplazado_no_queda_pendiente(self):
        self.assertEqual(seg.estado_terminal_sin_resultado("PST"), "Aplazada")
        self.assertEqual(seg.estado_terminal_sin_resultado("CANC"), "Cancelada")
        self.assertEqual(seg.estado_terminal_sin_resultado("ABD"), "Abandonada")
        self.assertIsNone(seg.estado_terminal_sin_resultado("NS"))

if __name__ == "__main__":
    unittest.main()
