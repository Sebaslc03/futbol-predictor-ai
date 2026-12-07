import unittest
from datetime import datetime, timezone, timedelta
from detectar_errores_cuota import analizar


class DetectorErroresCuotaTests(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
        self.pred = {
            "oportunidades": [{
                "fixture_id": 123,
                "fecha": "2026-12-08T18:00:00Z",
                "liga": "Liga prueba",
                "local": "A",
                "visitante": "B",
                "mercado": "Victoria local",
                "probabilidad": 70,
            }]
        }

    def odds(self, cuota, sello=None):
        return {
            "partidos": {
                "123": {
                    "cuotas": {
                        "Victoria local": {
                            "cuota": cuota,
                            "estado": "confirmada",
                            "confirmada_en": (sello or self.ahora).isoformat(),
                        }
                    }
                }
            }
        }

    def test_detecta_posible_anomalia_sin_confirmar_error(self):
        r = analizar(self.pred, self.odds(2.2), self.ahora)
        self.assertEqual(r["total_posibles_anomalias"], 1)
        alerta = r["alertas"][0]
        self.assertEqual(alerta["estado"], "posible_anomalia")
        self.assertFalse(alerta["puede_confirmarse_como_error"])
        self.assertTrue(alerta["precio_reciente_para_verificacion"])
        self.assertIn("No equivale", r["nota"])

    def test_umbral_menos_restrictivo_detecta_desviacion_20_pct(self):
        # Con probabilidad 70%, cuota justa 1.429; cuota 1.72 implica +20.4%.
        r = analizar(self.pred, self.odds(1.72), self.ahora)
        self.assertEqual(r["total_posibles_anomalias"], 1)

    def test_no_alerta_cuota_normal(self):
        self.assertEqual(
            analizar(self.pred, self.odds(1.4), self.ahora)["total_posibles_anomalias"],
            0,
        )

    def test_ignora_cuota_antigua_para_alertas(self):
        vieja = self.ahora - timedelta(hours=3)
        r = analizar(self.pred, self.odds(2.2, vieja), self.ahora)
        self.assertEqual(r["cuotas_revisadas"], 0)
        self.assertEqual(r["omitidas"]["cuota_antigua"], 1)

    def test_anomalia_antigua_no_se_marca_como_precio_reciente(self):
        sello = self.ahora - timedelta(minutes=45)
        r = analizar(self.pred, self.odds(2.2, sello), self.ahora)
        self.assertEqual(r["total_posibles_anomalias"], 1)
        self.assertFalse(r["alertas"][0]["precio_reciente_para_verificacion"])

    def test_ignora_cuota_no_confirmada(self):
        odds = self.odds(2.2)
        odds["partidos"]["123"]["cuotas"]["Victoria local"]["estado"] = "pendiente"
        r = analizar(self.pred, odds, self.ahora)
        self.assertEqual(r["total_posibles_anomalias"], 0)
        self.assertEqual(r["omitidas"]["sin_cuota_confirmada"], 1)

    def test_rechaza_sello_futuro(self):
        futuro = self.ahora + timedelta(minutes=10)
        r = analizar(self.pred, self.odds(2.2, futuro), self.ahora)
        self.assertEqual(r["total_posibles_anomalias"], 0)
        self.assertEqual(r["omitidas"]["datos_invalidos"], 1)


if __name__ == "__main__":
    unittest.main()
