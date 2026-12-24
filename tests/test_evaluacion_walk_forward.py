import unittest
from evaluacion_walk_forward import evaluar
from consenso import combinar

class WalkForwardTests(unittest.TestCase):
    def test_sin_fecha_resultado_no_evalua(self):
        r = {"fixture_id":1,"mercado":"goles","fecha":"2026-01-01T00:00:00Z","probabilidad":70,"resultado":1}
        s = evaluar([r], minimo=0)
        self.assertEqual(s["excluidos_sin_tiempos_validos"],1)
        self.assertEqual(s["mercados"],{})

    def test_resultado_futuro_no_entrena(self):
        def fila(i, fecha, fin, y):
            return {"fixture_id":i,"mercado":"goles","fecha":fecha,"fecha_resultado":fin,"probabilidad":70,"resultado":y}
        a = fila(1,"2026-01-01T00:00:00Z","2026-01-03T00:00:00Z",1)
        b = fila(2,"2026-01-02T00:00:00Z","2026-01-04T00:00:00Z",0)
        self.assertEqual(evaluar([a,b],minimo=1)["mercados"]["goles"]["evaluados"],0)

    def test_orden_y_resultados_futuros_no_alteran_pasado(self):
        filas = [{"fixture_id":i,"mercado":"goles","fecha":f"2026-01-0{i}T00:00:00Z","fecha_resultado":f"2026-01-0{i}T12:00:00Z","probabilidad":70,"resultado":i%2} for i in range(1,5)]
        s = evaluar(filas,minimo=1,banda_minima=1)
        self.assertEqual(s,evaluar(list(reversed(filas)),minimo=1,banda_minima=1))
        self.assertEqual(s["mercados"]["goles"]["evaluados"],3)

    def test_pareado_oos_misma_muestra(self):
        vortex = [{"fixture_id":"1","mercado":"mas de 1.5 goles","probabilidad":80,"resultado":1}]
        aprendizaje = {"resumen":{"walk_forward":{"registros_oos":[{
            "fixture_id":"1","mercado":"mas de 1.5 goles","resultado":1,
            "probabilidad_original":.7,"probabilidad_calibrada_oos":.75,
            "fecha_prediccion":"2026-01-01T00:00:00+00:00",
        }]}}}
        vortex_historico = [{
            "fixture_id":"1","mercado":"mas de 1.5 goles","probabilidad":80,
            "resultado":1,"fecha":"2025-12-31T00:00:00+00:00",
            "fecha_resultado":"2026-01-02T00:00:00+00:00",
        }]
        d = combinar(vortex,[],aprendizaje,vortex_historico=vortex_historico)["diagnostico_pareado_oos"]["mas de 1.5 goles"]
        self.assertEqual(d["muestra"],1)
        self.assertAlmostEqual(d["vortex"]["brier"],.04)
        self.assertAlmostEqual(d["nebula_calibrada_oos"]["brier"],.0625)
        self.assertGreater(d["nebula_original"]["log_loss"],d["nebula_calibrada_oos"]["log_loss"])

    def test_oos_rows_include_prediction_and_result_availability_times(self):
        rows = [
            {"fixture_id": "1", "mercado": "goles", "fecha": "2026-01-01T12:00:00+00:00",
             "fecha_resultado": "2026-01-02T12:00:00+00:00", "probabilidad": 70, "resultado": 1}
        ]
        out = evaluar(rows, minimo=0)["registros_oos"][0]
        self.assertEqual(out["fecha_prediccion"], rows[0]["fecha"])
        self.assertEqual(out["fecha_resultado"], rows[0]["fecha_resultado"])

    def test_no_autoriza_peso(self):
        self.assertFalse(evaluar([])["autoriza_peso_nebula"])

if __name__ == "__main__":
    unittest.main()
