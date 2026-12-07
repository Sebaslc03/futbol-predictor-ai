import unittest
from datetime import datetime, timezone, timedelta
from detectar_errores_cuota import analizar

class DetectorErroresCuotaTests(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
        self.pred = {"oportunidades": [{"fixture_id": 123, "fecha": "2026-12-08T18:00:00Z", "liga": "Liga prueba", "local": "A", "visitante": "B", "mercado": "Victoria local", "probabilidad": 70}]}

    def odds(self, cuota, sello=None):
        return {"partidos": {"123": {"cuotas": {"Victoria local": {"cuota": cuota, "estado": "confirmada", "confirmada_en": (sello or self.ahora).isoformat()}}}}}

    def test_detecta_posible_anomalia_sin_confirmar_error(self):
        r = analizar(self.pred, self.odds(2.2), self.ahora)
        self.assertEqual(r["total_posibles_anomalias"], 1)
        self.assertEqual(r["alertas"][0]["estado"], "posible_anomalia")
        self.assertIn("No es prueba", r["alertas"][0]["advertencia"])

    def test_no_alerta_cuota_normal(self):
        self.assertEqual(analizar(self.pred, self.odds(1.4), self.ahora)["total_posibles_anomalias"], 0)

    def test_ignora_cuota_antigua(self):
        vieja = self.ahora - timedelta(hours=3)
        r = analizar(self.pred, self.odds(2.2, vieja), self.ahora)
        self.assertEqual(r["cuotas_revisadas"], 0)

    def test_ignora_cuota_no_confirmada(self):
        odds = self.odds(2.2)
        odds["partidos"]["123"]["cuotas"]["Victoria local"]["estado"] = "pendiente"
        self.assertEqual(analizar(self.pred, odds, self.ahora)["total_posibles_anomalias"], 0)

if __name__ == "__main__":
    unittest.main()
