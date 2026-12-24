import unittest
from datetime import datetime, timezone
import aprendizaje_nebula_v5 as a
import consenso as c

def reg(f, p=70, y=None, version=a.VERSION):
    return {"fixture_id":str(f),"mercado":"Más de 1.5 goles","probabilidad_cerebro":p,"resultado":y,"modelo_version":version,"fecha":"2026-12-20T00:00:00+00:00","capturado_en":"2026-12-19T12:00:00+00:00"}

class TestShadow(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(a.probabilidad(reg(1,0)),0)
        self.assertEqual(a.banda_de_probabilidad(0),"0-5")
    def test_invalid_goals(self):
        self.assertIsNone(a.evaluar_goles("Más de 1.5 goles",1.5))
        self.assertEqual(a.evaluar_goles("Más de 1.5 goles",2),1)
    def test_close_only_final(self):
        rs={"1":{"estado":"1H","goles_local":1,"goles_visitante":1}}
        self.assertIsNone(a.cerrar_registros([reg(1)],rs)[0]["resultado"])
        rs["1"]["estado"]="FT"
        self.assertEqual(a.cerrar_registros([reg(1)],rs)[0]["resultado"],1)
    def test_historical_capture_timestamp_is_used_but_fixture_date_is_not(self):
        fixture = {
            "estado": "FT", "goles_local": 2, "goles_visitante": 0,
            "fecha": "2026-12-19T18:00:00+00:00",
            "capturado_en": "2026-12-19T20:15:00+00:00"
        }
        closed = a.cerrar_registros([reg(1)], {"1": fixture})[0]
        self.assertEqual(closed["fecha_resultado"], fixture["capturado_en"])
        fixture.pop("capturado_en")
        closed_without_capture = a.cerrar_registros([reg(1)], {"1": fixture})[0]
        self.assertNotIn("fecha_resultado", closed_without_capture)

    def test_exclude_legacy_and_duplicates(self):
        rs=[reg(1,70,1),reg(1,70,1),reg(2,70,1,"old")]
        s=a.construir(rs)
        self.assertEqual(s["resumen"]["propios_unicos"],1)
        self.assertEqual(s["resumen"]["mercados"]["mas de 1.5 goles"]["cerrados"],1)
    def test_duplicate_prefers_closed_record_in_learning(self):
        pending = reg(1, 70, None)
        closed = reg(1, 70, 1)
        s = a.construir([pending, closed])
        self.assertEqual(s["resumen"]["propios_unicos"], 1)
        self.assertEqual(s["resumen"]["mercados"]["mas de 1.5 goles"]["cerrados"], 1)
        self.assertEqual(s["pendientes"], [])

    def test_conflicting_duplicate_results_are_excluded_from_learning(self):
        s = a.construir([reg(1, 70, 0), reg(1, 70, 1)])
        self.assertEqual(s["resumen"]["propios_unicos"], 0)
        self.assertEqual(s["resumen"]["duplicados_con_resultados_conflictivos"], 1)
        self.assertEqual(s["resumen"]["mercados"], {})

    def test_conflicting_duplicate_results_are_excluded_from_consensus(self):
        v = [
            {"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":70,"resultado":0},
            {"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":70,"resultado":1}
        ]
        n = [reg(1, 70, 1)]
        s = c.combinar(v, n, {"resumen":{"mercados":{}}})
        self.assertEqual(s["duplicados_conflictivos_vortex"], 1)
        self.assertEqual(s["registros"][0]["probabilidad_vortex"], None)
        self.assertEqual(s["registros"][0]["muestra_pareada"], 0)

    def test_duplicate_prefers_closed_record_in_consensus(self):
        v = [
            {"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":70},
            {"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":70,"resultado":1}
        ]
        n = [reg(1,70,1)]
        s = c.combinar(v,n,{"resumen":{"mercados":{"mas de 1.5 goles":{"listo_para_consenso":True}}}})
        self.assertEqual(s["registros"][0]["muestra_pareada"], 1)

    def test_temporal(self):
        now=datetime(2026,12,23,tzinfo=timezone.utc)
        self.assertGreater(a.peso_temporal("2026-12-22T00:00:00+00:00",now),a.peso_temporal("2025-01-01T00:00:00+00:00",now))
    def test_large_probability_gap_is_disagreement_even_when_both_are_high(self):
        v = [{"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":70}]
        n = [reg(1,99)]
        s = c.combinar(v,n,{"resumen":{"mercados":{}}})
        self.assertEqual(s["registros"][0]["estado"],"DESACUERDO")

    def test_two_present_predictions_are_not_labeled_as_solo(self):
        cases = [
            (66, 69, "CONSENSO_MEDIO"),
            (60, 64, "CONSENSO_BAJO"),
            (70, 78, "DESACUERDO")
        ]
        for pv, pn, expected in cases:
            with self.subTest(vortex=pv, nebula=pn):
                v = [{"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":pv}]
                n = [reg(1, pn)]
                result = c.combinar(v, n, {"resumen":{"mercados":{}}})
                self.assertEqual(result["registros"][0]["estado"], expected)

    def test_single_model_labels_are_reserved_for_single_model(self):
        v_only = c.combinar(
            [{"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":66}],
            [], {"resumen":{"mercados":{}}}
        )
        n_only = c.combinar([], [reg(1, 66)], {"resumen":{"mercados":{}}})
        self.assertEqual(v_only["registros"][0]["estado"], "VORTEX_SOLO")
        self.assertEqual(n_only["registros"][0]["estado"], "NEBULA_SOLO")

    def test_consensus_zero_weight_without_evidence(self):
        v=[{"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":70}]
        n=[{**reg(1),"probabilidad_aprendizaje_v5":80}]
        s=c.combinar(v,n,{"resumen":{"mercados":{}}})
        self.assertEqual(s["registros"][0]["peso_nebula"],0)
        self.assertEqual(s["registros"][0]["probabilidad_consenso"],70)
    def test_readiness_is_enabled_only_by_sufficient_good_walk_forward_data(self):
        forecasts = []
        history = {}
        for i in range(61):
            fixture = str(i)
            prediction_date = datetime(2026, 1, 1, tzinfo=timezone.utc) + __import__("datetime").timedelta(days=2*i)
            result_date = prediction_date + __import__("datetime").timedelta(days=1)
            forecasts.append({
                **reg(fixture, 90, None),
                "fecha": (prediction_date + __import__("datetime").timedelta(days=10)).isoformat(),
                "capturado_en": prediction_date.isoformat()
            })
            history[fixture] = {
                "estado": "FT", "goles_local": 2, "goles_visitante": 0,
                "capturado_en": result_date.isoformat()
            }
        learned = a.construir(
            forecasts, history,
            datetime(2027, 1, 1, tzinfo=timezone.utc)
        )
        market = learned["resumen"]["mercados"]["mas de 1.5 goles"]
        self.assertEqual(market["registros_oos"], 31)
        self.assertIsNotNone(market["brier_calibrado_oos"])
        self.assertTrue(market["listo_para_consenso"])

    def test_walk_forward_uses_prediction_capture_not_match_kickoff(self):
        forecasts = []
        history = {}
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for i in range(31):
            fixture = str(i)
            captured = start + __import__("datetime").timedelta(days=2*i)
            result_available = captured + __import__("datetime").timedelta(days=1)
            # El último resultado llega después de la captura de la predicción 31,
            # aunque antes del kickoff de esa predicción.
            if i == 29:
                result_available = start + __import__("datetime").timedelta(days=61)
            forecasts.append({
                **reg(fixture, 90, None),
                "fecha": (captured + __import__("datetime").timedelta(days=10)).isoformat(),
                "capturado_en": captured.isoformat(),
            })
            history[fixture] = {
                "estado": "FT", "goles_local": 2, "goles_visitante": 0,
                "capturado_en": result_available.isoformat(),
            }
        learned = a.construir(
            forecasts, history,
            start + __import__("datetime").timedelta(days=100)
        )
        market = learned["resumen"]["mercados"]["mas de 1.5 goles"]
        self.assertEqual(market["registros_oos"], 0)

    def test_readiness_remains_disabled_without_walk_forward_records(self):
        s = a.construir([reg(i, 90, 1) for i in range(60)])
        market = s["resumen"]["mercados"]["mas de 1.5 goles"]
        self.assertEqual(market["registros_oos"], 0)
        self.assertFalse(market["listo_para_consenso"])

    def test_readiness_gate(self):
        v=[{"fixture_id":str(i),"mercado":"Más de 1.5 goles","probabilidad":70,"resultado":1} for i in range(40)]
        n=[{**reg(i,80,1),"probabilidad_aprendizaje_v5":80} for i in range(40)]
        n.append({**reg(99),"probabilidad_aprendizaje_v5":80})
        s=c.combinar(v,n,{"resumen":{"mercados":{"mas de 1.5 goles":{"listo_para_consenso":False}}}})
        self.assertTrue(all(r["peso_nebula"]==0 for r in s["registros"]))
    def test_paired_raw_brier_ignores_adjusted_leakage(self):
        v=[{"fixture_id":str(i),"mercado":"Más de 1.5 goles","probabilidad":70,"resultado":1} for i in range(100)]
        n=[{**reg(i,80,1),"probabilidad_aprendizaje_v5":0} for i in range(100)]
        n.append({**reg(999,80),"probabilidad_aprendizaje_v5":75})
        v.append({"fixture_id":"999","mercado":"Más de 1.5 goles","probabilidad":70})
        s=c.combinar(v,n,{"resumen":{"mercados":{"mas de 1.5 goles":{"listo_para_consenso":True}}}})
        r=next(r for r in s["registros"] if r["fixture_id"]=="999")
        self.assertEqual(r["muestra_pareada"],100)
        self.assertEqual(r["muestra_pareada_oos"],0)
        self.assertEqual(r["peso_nebula"],0)
        self.assertEqual(r["probabilidad_consenso"],70)

    def test_weight_requires_paired_walk_forward_oos_evidence(self):
        vortex = [{"fixture_id":str(i),"mercado":"Más de 1.5 goles",
                   "probabilidad":80,"resultado":1} for i in range(31)]
        nebula = [{**reg(i,80,1),"probabilidad_aprendizaje_v5":85}
                  for i in range(31)]
        vortex.append({"fixture_id":"999","mercado":"Más de 1.5 goles","probabilidad":80})
        nebula.append({**reg(999,80),"probabilidad_aprendizaje_v5":85})
        oos = [{"fixture_id":str(i),"mercado":"Más de 1.5 goles","resultado":1,
                "probabilidad_original":.8,"probabilidad_calibrada_oos":.85,
                "fecha_prediccion":"2026-12-20T00:00:00+00:00"}
               for i in range(31)]
        vortex_historico = [{
            "fixture_id":str(i),"mercado":"Más de 1.5 goles","probabilidad":80,
            "resultado":1,"fecha":"2026-12-19T00:00:00+00:00",
            "fecha_resultado":"2026-12-21T00:00:00+00:00"
        } for i in range(31)]
        aprendizaje = {"resumen":{
            "mercados":{"mas de 1.5 goles":{"listo_para_consenso":True}},
            "walk_forward":{"registros_oos":oos}
        }}
        result = c.combinar(vortex,nebula,aprendizaje,vortex_historico=vortex_historico)
        pending = next(r for r in result["registros"] if r["fixture_id"]=="999")
        self.assertEqual(pending["muestra_pareada_oos"],31)
        self.assertGreater(pending["peso_nebula"],0)
    def test_oos_pair_excludes_vortex_forecast_created_after_nebula(self):
        vortex = [{"fixture_id":"pending","mercado":"Más de 1.5 goles","probabilidad":80}]
        nebula = [{**reg("pending",80),"probabilidad_aprendizaje_v5":85}]
        oos = [{
            "fixture_id":str(i),"mercado":"Más de 1.5 goles","resultado":1,
            "probabilidad_original":.8,"probabilidad_calibrada_oos":.85,
            "fecha_prediccion":"2026-12-20T00:00:00+00:00"
        } for i in range(31)]
        vortex_historico = [{
            "fixture_id":str(i),"mercado":"Más de 1.5 goles","probabilidad":80,
            "resultado":1,"fecha":"2026-12-20T01:00:00+00:00",
            "fecha_resultado":"2026-12-21T00:00:00+00:00"
        } for i in range(31)]
        aprendizaje = {"resumen":{
            "mercados":{"mas de 1.5 goles":{"listo_para_consenso":True}},
            "walk_forward":{"registros_oos":oos}
        }}
        result = c.combinar(vortex,nebula,aprendizaje,vortex_historico=vortex_historico)
        pending = result["registros"][0]
        self.assertEqual(pending["muestra_pareada_oos"],0)
        self.assertEqual(pending["peso_nebula"],0)

    def test_missing_fixture_ids_are_ignored_and_boolean_results_rejected(self):
        invalid = {**reg(1, 80, True), "fixture_id": None}
        missing = {k:v for k,v in reg(2, 80, 1).items() if k != "fixture_id"}
        s = a.construir([invalid, missing])
        self.assertEqual(s["resumen"]["propios_unicos"], 0)
        self.assertFalse(a.resultado_binario(True))
        self.assertTrue(a.resultado_binario(1))

    def test_vortex_audit_reader_requires_valid_observed_timestamps(self):
        audit = {"registros":[
            {"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":80,
             "acierto":True,"generada_en":"2026-12-19T00:00:00+00:00",
             "evaluado_en":"2026-12-21T00:00:00+00:00"},
            {"fixture_id":"2","mercado":"Más de 1.5 goles","probabilidad":80,
             "acierto":False,"generada_en":"2026-12-19T00:00:00",
             "evaluado_en":"2026-12-21T00:00:00+00:00"},
            {"fixture_id":"3","mercado":"Más de 1.5 goles","probabilidad":80,
             "acierto":None,"generada_en":"2026-12-19T00:00:00+00:00",
             "evaluado_en":"2026-12-21T00:00:00+00:00"}
        ]}
        rows, conflicts = c.leer_vortex_auditoria(audit)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["resultado"], 1)
        self.assertEqual(conflicts, [])

    def test_vortex_reader_ignores_missing_ids_and_bad_selector_shape(self):
        data = {"predicciones":[
            {"fixture_id":None,"selector_oportunidades":[{"mercado":"Más de 1.5 goles","probabilidad":80}]},
            {"fixture_id":"2","selector_oportunidades":None},
            {"fixture_id":"3","selector_oportunidades":[{"mercado":"Más de 1.5 goles","probabilidad":80}]}
        ]}
        rows = c.leer_vortex(data)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["fixture_id"], "3")

    def test_vortex_reader_accepts_current_flat_opportunities_schema(self):
        data = {"oportunidades":[
            {"fixture_id":1557533,"mercado":"Más de 1.5 goles","probabilidad":72.5},
            {"fixture_id":None,"mercado":"Más de 1.5 goles","probabilidad":80},
            {"fixture_id":1557543,"mercado":"Menos de 3.5 goles","probabilidad":"inválida"}
        ]}
        rows = c.leer_vortex(data)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["fixture_id"], "1557533")
        self.assertEqual(rows[0]["probabilidad"], 72.5)

    def test_boolean_result_does_not_enter_paired_sample(self):
        v = [{"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":70,"resultado":True}]
        n = [reg(1,70,True)]
        s = c.combinar(v,n,{"resumen":{"mercados":{"mas de 1.5 goles":{"listo_para_consenso":True}}}})
        self.assertEqual(s["registros"][0]["muestra_pareada"], 0)


    def test_conflicting_final_scores_in_history_are_excluded(self):
        history = [
            {"fixture_id": "1", "estado": "FT", "goles_local": 2, "goles_visitante": 0},
            {"fixture_id": "1", "estado": "FT", "goles_local": 0, "goles_visitante": 0}
        ]
        results, conflicts = a.construir_mapa_resultados(history)
        self.assertNotIn("1", results)
        self.assertIn("1", conflicts)
        closed = a.cerrar_registros([reg(1)], results, conflicts)
        self.assertNotIn("resultado", closed[0])

    def test_identical_duplicate_final_scores_remain_usable(self):
        history = [
            {"fixture_id": "1", "estado": "FT", "goles_local": 2, "goles_visitante": 0},
            {"fixture_id": "1", "estado": "FT", "goles_local": 2, "goles_visitante": 0}
        ]
        results, conflicts = a.construir_mapa_resultados(history)
        self.assertIn("1", results)
        self.assertEqual(a.cerrar_registros([reg(1)], results, conflicts)[0]["resultado"], 1)

    def test_malformed_history_entry_does_not_break_closure(self):
        pronosticos = [reg(1)]
        resultados = {"1": ["registro-invalido"]}
        cerrados = a.cerrar_registros(pronosticos, resultados)
        self.assertIsNone(cerrados[0]["resultado"])

    def test_non_dict_history_container_is_treated_as_empty(self):
        cerrados = a.cerrar_registros([reg(1)], [])
        self.assertIsNone(cerrados[0]["resultado"])

    def test_malformed_market_metrics_disable_consensus_weight(self):
        v = [{"fixture_id":"1","mercado":"Más de 1.5 goles","probabilidad":70,"resultado":1}]
        n = [reg(1,80,1)]
        s = c.combinar(v,n,{"resumen":{"mercados":[]}})
        self.assertEqual(s["registros"][0]["peso_nebula"],0)

    def test_non_dict_prediction_is_ignored_by_closure(self):
        cerrados = a.cerrar_registros([None, reg(1)], {})
        self.assertEqual(len(cerrados), 1)
        self.assertEqual(cerrados[0]["fixture_id"], "1")

    def test_invalid_structure(self):
        with self.assertRaises(ValueError): c.leer_vortex([])
    def test_real_nebula_v4_schema_keeps_only_current_version(self):
        actuales = [
            {"fixture_id":str(i),"mercado":"Más de 1.5 goles","probabilidad_cerebro":78,
             "modelo_version":a.VERSION,"modo":"PREDICCION_SIN_CUOTAS","resultado":None,
             "fecha":"2026-12-26T10:00:00-05:00"}
            for i in range(12)
        ]
        anteriores = [
            {"fixture_id":str(100+i),"mercado":"Más de 1.5 goles","probabilidad_cerebro":78,
             "modelo_version":"independiente_v3_sin_cuotas",
             "tipo_registro":"VERSION_ANTERIOR_NO_ENTRENABLE","resultado":None}
            for i in range(12)
        ]
        heredados = [
            {"fixture_id":str(200+i),"mercado":"Más de 1.5 goles","probabilidad_cerebro":78,
             "tipo_registro":"LEGADO_NO_INDEPENDIENTE","resultado":1}
            for i in range(20)
        ]
        s=a.construir(actuales+anteriores+heredados)
        self.assertEqual(s["resumen"]["propios_unicos"],12)
        self.assertEqual(len(s["pendientes"]),12)
        self.assertEqual(s["resumen"]["mercados"]["mas de 1.5 goles"]["cerrados"],0)

    def test_real_schema_nebula_pairs_with_vortex_by_fixture_and_market(self):
        nebula={**reg("1557530",77),"modo":"PREDICCION_SIN_CUOTAS"}
        vortex=[{"fixture_id":"1557530","mercado":"Menos de 3.5 goles","probabilidad":75}]
        nebula["mercado"]="Menos de 3.5 goles"
        s=c.combinar(vortex,[nebula],{"resumen":{"mercados":{}}})
        self.assertEqual(len(s["registros"]),1)
        self.assertEqual(s["registros"][0]["estado"],"CONSENSO_ALTO")
        self.assertEqual(s["registros"][0]["peso_nebula"],0)

    def test_vortex_is_closed_before_paired_brier_index(self):
        vortex = [{"fixture_id":str(i),"mercado":"Más de 1.5 goles","probabilidad":70}
                  for i in range(30)]
        nebula = [reg(i,70) for i in range(30)]
        historico = {str(i):{"estado":"FT","goles_local":2,"goles_visitante":0}
                     for i in range(30)}
        aprendizaje = {"resumen":{"mercados":{"mas de 1.5 goles":{"listo_para_consenso":True}}}}
        s = c.combinar(vortex,nebula,aprendizaje,historico)
        self.assertEqual(s["registros"][0]["muestra_pareada"],30)

    def test_consensus_discards_malformed_vortex_probabilities(self):
        v = [
            {"fixture_id":"1","mercado":"Más de 1.5 goles"},
            {"fixture_id":"2","mercado":"Más de 1.5 goles","probabilidad":True},
            {"fixture_id":"3","mercado":"Más de 1.5 goles","probabilidad":float("nan")},
            {"fixture_id":"4","mercado":"Más de 1.5 goles","probabilidad":72}
        ]
        n = [reg(i, 75) for i in range(1, 5)]
        s = c.combinar(v, n, {"resumen":{"mercados":{}}})
        rows = {r["fixture_id"]:r for r in s["registros"]}
        self.assertIsNone(rows["1"]["probabilidad_vortex"])
        self.assertIsNone(rows["2"]["probabilidad_vortex"])
        self.assertIsNone(rows["3"]["probabilidad_vortex"])
        self.assertEqual(rows["4"]["probabilidad_vortex"], 72)

    def test_existing_outcome_is_reconciled_with_authoritative_history(self):
        forecast = reg(1, 70, 0)
        history = [{"fixture_id": "1", "estado": "FT", "goles_local": 2, "goles_visitante": 0}]
        results, conflicts = a.construir_mapa_resultados(history)
        reconciled = a.cerrar_registros([forecast], results, conflicts)
        self.assertEqual(reconciled[0]["resultado"], 1)

    def test_existing_outcome_is_invalidated_when_history_conflicts(self):
        forecast = reg(1, 70, 1)
        history = [
            {"fixture_id": "1", "estado": "FT", "goles_local": 2, "goles_visitante": 0},
            {"fixture_id": "1", "estado": "FT", "goles_local": 0, "goles_visitante": 0}
        ]
        results, conflicts = a.construir_mapa_resultados(history)
        reconciled = a.cerrar_registros([forecast], results, conflicts)
        self.assertNotIn("resultado", reconciled[0])

    def test_consensus_does_not_restore_outcomes_for_conflicting_history(self):
        history = [
            {"fixture_id": "1", "estado": "FT", "goles_local": 2, "goles_visitante": 0},
            {"fixture_id": "1", "estado": "FT", "goles_local": 0, "goles_visitante": 0}
        ]
        results, conflicts = a.construir_mapa_resultados(history)
        vortex = [{"fixture_id": "1", "mercado": "Más de 1.5 goles",
                   "probabilidad": 70, "resultado": 1}]
        nebula = [reg(1, 70, 1)]
        output = c.combinar(vortex, nebula, {"resumen": {"mercados": {}}},
                            results, conflicts)
        self.assertEqual(output["registros"][0]["muestra_pareada"], 0)

    def test_existing_outcome_is_preserved_when_history_has_no_fixture(self):
        forecast = reg(1, 70, 1)
        results, conflicts = a.construir_mapa_resultados([])
        reconciled = a.cerrar_registros([forecast], results, conflicts)
        self.assertEqual(reconciled[0]["resultado"], 1)


if __name__=="__main__": unittest.main()
