#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
from analisis_rendimiento import analizar, metricas, cerrados_validos


class PruebasAnalisisRendimiento(unittest.TestCase):
    def test_separa_telegram_y_motor(self):
        datos = {"registros": [
            {"fixture_id": 1, "mercado": "Más de 1.5", "liga": "Liga A",
             "estado": "Acertada", "acierto": True, "probabilidad": 70,
             "origen": "Telegram", "cuota_betano": 1.8},
            {"fixture_id": 2, "mercado": "Más de 1.5", "liga": "Liga B",
             "estado": "Fallida", "acierto": False, "probabilidad": 65,
             "origen": "Motor VORTEX"},
        ]}
        r = analizar(datos)
        self.assertEqual(r["telegram"]["total_cerrados_validos"], 1)
        self.assertEqual(r["motor"]["total_cerrados_validos"], 2)
        self.assertEqual(r["telegram"]["metricas"]["acierto_pct"], 100.0)
        self.assertEqual(r["motor"]["metricas"]["acierto_pct"], 50.0)

    def test_un_pronostico_enviado_cuenta_en_motor_y_en_telegram(self):
        datos = {"registros": [{
            "fixture_id": 9, "mercado": "Más de 1.5 goles", "liga": "Liga A",
            "estado": "Acertada", "acierto": True, "probabilidad": 75,
            "origen": "Motor VORTEX", "telegram_enviado": True,
            "cuota_betano": 1.80, "cuota_betano_estado": "confirmada",
        }]}
        r = analizar(datos)
        self.assertEqual(r["motor"]["total_cerrados_validos"], 1)
        self.assertEqual(r["telegram"]["total_cerrados_validos"], 1)
        self.assertEqual(r["global"]["metricas"]["muestra"], 1)

    def test_ignora_pendientes_y_probabilidades_invalidas(self):
        datos = {"registros": [
            {"fixture_id": 1, "mercado": "X", "estado": "Pendiente",
             "acierto": False, "probabilidad": 80},
            {"fixture_id": 2, "mercado": "X", "estado": "Fallida",
             "acierto": False, "probabilidad": 0},
            {"fixture_id": 3, "mercado": "X", "estado": "Acertada",
             "acierto": True, "probabilidad": 75},
        ]}
        self.assertEqual(len(cerrados_validos(datos)), 1)

    def test_deduplica_fixture_y_mercado(self):
        fila = {"fixture_id": 7, "mercado": "Doble oportunidad 1X",
                "estado": "Acertada", "acierto": True, "probabilidad": 70}
        self.assertEqual(len(cerrados_validos({"registros": [fila, dict(fila)]})), 1)

    def test_muestra_pequena_no_recomienda_bloqueo(self):
        r = analizar({"registros": [
            {"fixture_id": i, "mercado": "Under 3.5", "liga": "Liga",
             "estado": "Fallida", "acierto": False, "probabilidad": 67,
             "origen": "Telegram"}
            for i in range(5)
        ]})
        segmento = r["telegram"]["por_mercado"]["Under 3.5"]
        self.assertFalse(segmento["muestra_suficiente"])
        self.assertFalse(r["politica"]["bloqueo_automatico_por_liga_o_mercado"])

    def test_roi_usa_cuota_real_guardada(self):
        r = metricas([
            {"_prob": 70, "_acierto": 1, "cuota_betano": 2.0, "cuota_betano_estado": "confirmada"},
            {"_prob": 70, "_acierto": 0, "cuota_betano": 2.0, "cuota_betano_estado": "confirmada"},
        ])
        self.assertEqual(r["roi_unidad_pct"], 0.0)
        self.assertEqual(r["muestra_cuotas_roi"], 2)

    def test_roi_excluye_cuotas_no_confirmadas(self):
        r = metricas([
            {"_prob": 70, "_acierto": 1, "cuota_betano": 2.0,
             "cuota_betano_estado": "no_confirmada"},
        ])
        self.assertIsNone(r["roi_unidad_pct"])
        self.assertEqual(r["muestra_cuotas_roi"], 0)


if __name__ == "__main__":
    unittest.main()
