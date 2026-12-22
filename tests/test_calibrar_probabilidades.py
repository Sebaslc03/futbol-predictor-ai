import unittest
import calibrar_probabilidades as calibrador


class CalibradorElegibilidadTests(unittest.TestCase):
    def test_backtest_preserva_elegibilidad_y_probabilidad_conservadora(self):
        mercado = "Más de 7.5 córners"
        fuente = {
            "metodo": "walk-forward cronológico",
            "fuente": "backtest_estadisticas",
            "registros": [{
                "fixture_id": 101,
                "fecha": "2026-01-01T00:00:00+00:00",
                "probabilidades": {mercado: 72.0},
                "resultados": {mercado: True},
                "elegibilidad_publicacion": {
                    mercado: {"elegible_publicacion": True,
                              "confianza_modelo": "Media",
                              "probabilidad_conservadora": 66.5}
                }
            }]
        }
        rows = calibrador.registros_backtest([fuente])
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["elegible_publicacion"])
        self.assertEqual(rows[0]["probabilidad_conservadora"], 66.5)
        self.assertEqual(rows[0]["confianza_modelo"], "Media")

    def test_backtest_antiguo_no_se_marca_publicable_sin_metadata(self):
        mercado = "Más de 2.5 goles"
        fuente = {
            "metodo": "walk-forward cronológico",
            "registros": [{
                "fixture_id": 102,
                "fecha": "2026-01-02T00:00:00+00:00",
                "probabilidades": {mercado: 70.0},
                "resultados": {mercado: False}
            }]
        }
        rows = calibrador.registros_backtest([fuente])
        self.assertIsNone(rows[0]["elegible_publicacion"])


if __name__ == "__main__":
    unittest.main()
