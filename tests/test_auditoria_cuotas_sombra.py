import unittest
from auditar_politica_cuotas_sombra import adaptar_oportunidades, generar_reporte


AHORA = "2026-12-29T14:00:00+00:00"


def snapshots(cuota=1.80, estado="confirmada", fecha="2026-12-30T12:00:00+00:00"):
    pred = {
        "generado_en": AHORA,
        "oportunidades": [{
            "fixture_id": 101, "fecha": fecha, "mercado": "Más de 1.5 goles",
            "probabilidad": 70.0, "probabilidad_validada": True,
            "confianza_modelo": "Alta",
        }],
    }
    odds = {
        "casa": "1xBet", "bookmaker_id": 11, "actualizado_en": AHORA,
        "partidos": {"101": {"cuotas": {"Más de 1.5 goles": {
            "cuota": cuota, "estado": estado, "bookmaker_id": 11,
            "confirmada_en": AHORA,
        }}}},
    }
    return pred, odds


class AuditoriaOfflineTests(unittest.TestCase):
    def test_adapta_cuota_confirmada_sin_usar_cuota_justa(self):
        pred, odds = snapshots()
        oportunidades, sin_precio = adaptar_oportunidades(pred, odds)
        self.assertEqual(sin_precio, 0)
        self.assertEqual(oportunidades[0]["cuota"], 1.80)
        self.assertEqual(oportunidades[0]["casa"], "1xBet")
        self.assertTrue(oportunidades[0]["probabilidad_validada"])

    def test_cuota_caducada_no_es_apta(self):
        pred, odds = snapshots(estado="caducada")
        reporte = generar_reporte(pred, odds, AHORA)
        self.assertEqual(reporte["resumen"]["preferentes_aptas"], 0)
        self.assertEqual(reporte["resumen"]["descartadas"], 1)

    def test_cuota_baja_no_se_convierte_en_combo(self):
        pred, odds = snapshots(cuota=1.23)
        pred["oportunidades"][0]["probabilidad"] = 100.0
        reporte = generar_reporte(pred, odds, AHORA)
        self.assertEqual(reporte["resumen"]["solo_registro_no_publicables"], 1)
        self.assertEqual(reporte["resumen"]["combos_sombra_completos"], 0)

    def test_sin_precio_no_inventa_cuota(self):
        pred, odds = snapshots()
        odds["partidos"]["101"]["cuotas"] = {}
        reporte = generar_reporte(pred, odds, AHORA)
        self.assertEqual(reporte["resumen"]["sin_precio_mapeado"], 1)
        self.assertEqual(reporte["resumen"]["oportunidades_con_precio_en_snapshot"], 0)

    def test_reporte_no_toca_produccion_ni_telegram(self):
        pred, odds = snapshots()
        reporte = generar_reporte(pred, odds, AHORA)
        self.assertFalse(reporte["garantias"]["consulta_api"])
        self.assertFalse(reporte["garantias"]["escritura_archivos_produccion"])
        self.assertFalse(reporte["garantias"]["envia_telegram"])


if __name__ == "__main__":
    unittest.main()
