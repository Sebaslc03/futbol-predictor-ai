import unittest
from datetime import datetime, timezone, timedelta
from detectar_errores_cuota import analizar
from actualizar_cuotas_bet365 import limpiar_partidos_anteriores


class DetectorErroresCuotaTests(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
        self.pred = {"oportunidades": [{
            "fixture_id": 123, "fecha": "2026-12-08T18:00:00Z",
            "liga": "Liga prueba", "local": "A", "visitante": "B",
            "mercado": "Victoria local", "probabilidad": 70,
        }]}

    def odds(self, cuota, sello=None, refs=None):
        return {"partidos": {"123": {
            "cuotas": {"Victoria local": {
                "cuota": cuota, "estado": "confirmada",
                "confirmada_en": (sello or self.ahora).isoformat(),
            }},
            "referencias_mercado": {"Victoria local": refs or []},
        }}}

    def refs(self, cuota_a=1.5, cuota_b=1.55, sello=None):
        sello = (sello or self.ahora).isoformat()
        return [
            {"casa": "Casa A", "cuota": cuota_a, "actualizada_en": sello},
            {"casa": "Casa B", "cuota": cuota_b, "actualizada_en": sello},
        ]

    def test_limpia_detalle_bruto_de_cuotas_anteriores(self):
        partidos = {
            "123": {
                "estado": "cuotas_confirmadas",
                "cuotas": {"Más de 1.5 goles": {"cuota": 1.4}},
                "referencias_mercado": {"Más de 1.5 goles": []},
                "detalle": [{"mercado_fuente": "Player shots", "seleccion": "Player A"}],
            },
            "456": {"estado": "sin_cuotas", "detalle": [{"dato": "innecesario"}]},
        }
        limpios = limpiar_partidos_anteriores(partidos)
        self.assertEqual(set(limpios), {"123", "456"})
        self.assertNotIn("detalle", limpios["123"])
        self.assertNotIn("detalle", limpios["456"])
        self.assertIn("cuotas", limpios["123"])
        self.assertNotIn("referencias_mercado", limpios["123"])
        self.assertNotIn("casas_referencia_consultadas", limpios["123"])
        self.assertEqual(limpios["123"]["cuotas"]["Más de 1.5 goles"]["cuota"], 1.4)

    def test_detecta_anomalia_modelo_sin_confirmar_error(self):
        r = analizar(self.pred, self.odds(2.2), self.ahora)
        a = r["alertas"][0]
        self.assertEqual(a["estado"], "posible_anomalia_modelo")
        self.assertFalse(a["error_bet365_confirmado"])

    def test_umbral_modelo_20_por_ciento(self):
        r = analizar(self.pred, self.odds(1.72), self.ahora)
        self.assertEqual(r["total_posibles_anomalias"], 1)

    def test_no_alerta_cuota_normal(self):
        self.assertEqual(analizar(self.pred, self.odds(1.4), self.ahora)["total_posibles_anomalias"], 0)

    def test_ignora_cuota_antigua(self):
        vieja = self.ahora - timedelta(hours=3)
        r = analizar(self.pred, self.odds(2.2, vieja), self.ahora)
        self.assertEqual(r["omitidas"]["cuota_antigua"], 1)

    def test_anomalia_antigua_no_es_operable(self):
        sello = self.ahora - timedelta(minutes=45)
        r = analizar(self.pred, self.odds(2.2, sello), self.ahora)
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
        self.assertEqual(r["omitidas"]["datos_invalidos"], 1)

    def test_dos_casas_confirman_discrepancia_y_no_error_tecnico(self):
        r = analizar(self.pred, self.odds(2.2, refs=self.refs()), self.ahora)
        a = r["alertas"][0]
        self.assertEqual(a["estado"], "anomalia_corroborrada_por_mercado")
        self.assertEqual(a["numero_casas_referencia"], 2)
        self.assertAlmostEqual(a["cuota_referencia_mediana"], 1.525)
        self.assertFalse(a["error_bet365_confirmado"])

    def test_usa_referencias_del_archivo_auxiliar_separado(self):
        referencias = {"partidos": {"123": {"Victoria local": self.refs()}}}
        r = analizar(self.pred, self.odds(2.2), self.ahora, referencias=referencias)
        self.assertEqual(r["alertas"][0]["estado"], "anomalia_corroborrada_por_mercado")
        self.assertEqual(r["alertas"][0]["numero_casas_referencia"], 2)

    def test_una_sola_casa_no_corrobora(self):
        r = analizar(self.pred, self.odds(2.2, refs=self.refs()[:1]), self.ahora)
        self.assertEqual(r["alertas"][0]["estado"], "posible_anomalia_modelo")

    def test_referencias_viejas_no_corroborran(self):
        vieja = self.ahora - timedelta(minutes=25)
        r = analizar(self.pred, self.odds(2.2, refs=self.refs(sello=vieja)), self.ahora)
        self.assertEqual(r["alertas"][0]["estado"], "posible_anomalia_modelo")

    def test_no_cuenta_dos_veces_misma_casa(self):
        refs = self.refs() + [{"casa": "Casa A", "cuota": 1.4, "actualizada_en": self.ahora.isoformat()}]
        r = analizar(self.pred, self.odds(2.2, refs=refs), self.ahora)
        self.assertEqual(r["alertas"][0]["numero_casas_referencia"], 2)


if __name__ == "__main__":
    unittest.main()
