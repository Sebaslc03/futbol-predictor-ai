#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
from datetime import datetime, timezone

import vortex_sin_cuotas as sombra


class PruebasVortexSinCuotas(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)

    def test_registra_solo_oportunidades_con_filtros_existentes(self):
        fuente = {"generado_en": "2026-12-22T11:00:00+00:00", "predicciones": [{
            "fixture_id": 10, "fecha": "2026-12-23T18:00:00+00:00",
            "liga": "Liga", "local": "A", "visitante": "B", "confianza": "Media",
            "selector_oportunidades": [
                {"mercado": "Más de 1.5 goles", "probabilidad": 72.5, "confianza_modelo": "Media"},
                {"mercado": "Más de 2.5 goles", "probabilidad": 64.9, "confianza_modelo": "Alta"},
                {"mercado": "Mercado experimental", "probabilidad": 80, "confianza_modelo": "Baja"},
            ],
            "contexto_jugadores": {"disponible": True, "alineacion_verificada": False},
        }]}
        salida = sombra.construir_registro(fuente, ahora=self.ahora)
        self.assertEqual(len(salida["pronosticos"]), 1)
        fila = salida["pronosticos"][0]
        self.assertEqual(fila["probabilidad"], 72.5)
        self.assertIsNone(fila["cuota_casa"])
        self.assertEqual(fila["contexto_jugadores_ref"], "10")
        self.assertTrue(salida["contexto_jugadores_por_fixture"]["10"]["disponible"])
        self.assertFalse(salida["envia_telegram"])
        self.assertFalse(salida["modifica_historial_oficial"])


    def test_descarta_partidos_pasados_o_sin_fecha_verificable(self):
        fuente = {"predicciones": [{
            "fixture_id": 20, "fecha": "2026-12-21T18:00:00+00:00", "confianza": "Alta",
            "selector_oportunidades": [{"mercado": "Más de 1.5 goles", "probabilidad": 80, "confianza_modelo": "Alta"}],
        }, {
            "fixture_id": 21, "confianza": "Alta",
            "selector_oportunidades": [{"mercado": "Más de 1.5 goles", "probabilidad": 80, "confianza_modelo": "Alta"}],
        }]}
        salida = sombra.construir_registro(fuente, ahora=self.ahora)
        self.assertEqual(salida["pronosticos"], [])
        self.assertEqual(salida["resumen"]["descartados_por_validacion"], 2)

    def test_no_duplica_y_conserva_resultados_cerrados(self):
        fuente = {"predicciones": [{
            "fixture_id": 10, "fecha": "2026-12-23T18:00:00+00:00", "confianza": "Alta",
            "selector_oportunidades": [{"mercado": "Más de 1.5 goles", "probabilidad": 80, "confianza_modelo": "Alta"}],
        }]}
        first = sombra.construir_registro(fuente, ahora=self.ahora)
        first["pronosticos"][0]["resultado"] = 1
        first["pronosticos"][0]["evaluado_en"] = "2026-12-24T00:00:00+00:00"
        second = sombra.construir_registro(fuente, first, self.ahora)
        self.assertEqual(len(second["pronosticos"]), 1)
        self.assertEqual(second["pronosticos"][0]["resultado"], 1)
        self.assertEqual(second["resumen"]["aciertos"], 1)
        self.assertEqual(second["resumen"]["nuevos_en_ejecucion"], 0)


if __name__ == "__main__":
    unittest.main()
