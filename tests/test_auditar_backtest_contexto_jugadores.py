import unittest
from datetime import datetime, timezone

from auditar_backtest_contexto_jugadores import auditar, contextos_prepartido


class PruebasAuditoriaContextoJugadores(unittest.TestCase):
    def fila_base(self):
        return {
            "fixture_id": 101,
            "fecha": "2026-12-20T18:00:00Z",
            "contexto_capturado_en": "2026-12-20T15:00:00Z",
            "modelo_generado_en": "2026-12-20T15:05:00Z",
            "modelo_entrenado_hasta": "2026-12-19T23:00:00Z",
            "snapshot_contexto": {
                "disponible": True,
                "bajas_verificadas": True,
                "local": {"bajas": {"estado": "disponible", "cantidad": 2, "jugadores": [{"id": 1}]}},
            },
            "probabilidades_base": {"Más de 2.5 goles": 65.0},
            "probabilidades_experimentales": {},
            "resultados": {"Más de 2.5 goles": True},
            "observaciones_contexto": [],
        }

    def test_cuenta_par_mercado_resultado_con_contexto_prepartido(self):
        resumen = auditar({"registros": [self.fila_base()]})
        self.assertEqual(resumen["fixtures_cerrados_con_contexto_prepartido"], 1)
        self.assertEqual(resumen["pares_mercado_resultado_con_contexto"], 1)
        self.assertTrue(resumen["listo_para_backtest_de_impacto"])

    def test_acepta_observacion_prepartido_aunque_snapshot_inicial_no_tenga_datos(self):
        fila = self.fila_base()
        fila["snapshot_contexto"] = {"disponible": False}
        fila["resultados"] = {}
        fila["observaciones_contexto"] = [{
            "capturado_en": "2026-12-20T16:00:00Z",
            "modelo_entrenado_hasta": "2026-12-20T15:30:00Z",
            "contexto": {"bajas_verificadas": True},
        }]
        self.assertEqual(len(contextos_prepartido(fila)), 1)

    def test_excluye_contexto_capturado_despues_del_kickoff(self):
        fila = self.fila_base()
        fila["contexto_capturado_en"] = "2026-12-20T18:01:00Z"
        self.assertEqual(contextos_prepartido(fila), [])

    def test_excluye_contexto_con_modelo_entrenado_despues_de_captura(self):
        fila = self.fila_base()
        fila["modelo_entrenado_hasta"] = "2026-12-20T15:10:00Z"
        self.assertEqual(contextos_prepartido(fila), [])

    def test_no_confunde_disponible_sin_datos_con_contexto_util(self):
        fila = self.fila_base()
        fila["snapshot_contexto"] = {"disponible": True}
        self.assertEqual(contextos_prepartido(fila), [])

    def test_no_considera_resultados_no_booleanos_como_cerrados(self):
        fila = self.fila_base()
        fila["resultados"] = {"Más de 2.5 goles": None}
        resumen = auditar({"registros": [fila]})
        self.assertEqual(resumen["fixtures_con_resultado_real"], 0)
        self.assertFalse(resumen["listo_para_backtest_de_impacto"])


if __name__ == "__main__":
    unittest.main()
