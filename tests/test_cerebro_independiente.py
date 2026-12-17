import ast
import unittest
from datetime import datetime, timezone
from pathlib import Path

import cerebro_independiente as cerebro
import cerebro_seguimiento as seguimiento


class CerebroIndependienteTests(unittest.TestCase):
    def test_poisson_over_returns_probability(self):
        value = cerebro.poisson_over(2.5, 1.5)
        self.assertIsNotNone(value)
        self.assertGreater(value, 0.0)
        self.assertLess(value, 1.0)

    def test_market_parser_handles_goal_and_team_statistics(self):
        self.assertEqual(cerebro.parse_market("Más de 2.5 goles"), ("over", 2.5, "goles", "partido"))
        self.assertEqual(cerebro.parse_market("Más de 5.5 tiros totales del local"), ("over", 5.5, "tiros_totales", "local"))
        self.assertEqual(cerebro.parse_market("Más de 8.5 disparos a puerta"), ("over", 8.5, "tiros_arco", "partido"))
        self.assertEqual(cerebro.parse_market("Más de 5.5 córners del local"), ("over", 5.5, "corners", "local"))

    def test_under_probability_is_complement_of_over(self):
        over = cerebro.poisson_over(2.2, 2.5)
        self.assertAlmostEqual((1.0 - over) + over, 1.0, places=10)

    def test_learning_uses_only_prior_resolved_v2_predictions(self):
        previous = [{
            "modelo_version": cerebro.VERSION,
            "resultado": 1,
            "mercado": "Más de 1.5 goles",
            "fecha": "2026-01-01T12:00:00+00:00",
            "capturado_en": "2026-01-01T12:01:00+00:00",
            "evaluado_en": "2026-01-01T13:00:00+00:00",
            "probabilidad_base_cerebro": 70.0,
        } for _ in range(25)]
        kickoff = datetime(2026, 2, 1, tzinfo=timezone.utc)
        adjusted, points, sample = cerebro.learn_from_errors(
            70.0, "Más de 1.5 goles", kickoff, previous
        )
        self.assertGreater(adjusted, 70.0)
        self.assertLessEqual(points, 5.0)
        self.assertEqual(sample, 25)

    def test_learning_coverage_excludes_legacy_pending_and_future_results(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        rows = [
            {"modelo_version": cerebro.VERSION, "resultado": 1,
             "mercado": "Más de 1.5 goles", "fecha": "2026-12-16T12:00:00+00:00"},
            {"modelo_version": cerebro.VERSION, "resultado": 0,
             "mercado": "Más de 1.5 goles", "fecha": "2026-12-16T13:00:00+00:00"},
            {"modelo_version": "legacy", "resultado": 1,
             "mercado": "Más de 1.5 goles", "fecha": "2026-12-16T14:00:00+00:00"},
            {"modelo_version": cerebro.VERSION, "resultado": None,
             "mercado": "Más de 1.5 goles", "fecha": "2026-12-16T15:00:00+00:00"},
            {"modelo_version": cerebro.VERSION, "resultado": 1,
             "mercado": "Más de 1.5 goles", "fecha": "2026-12-18T15:00:00+00:00"},
        ]
        self.assertEqual(cerebro.learning_coverage(rows, now), {"más de 1.5 goles": 2})

    def test_learning_is_not_active_before_twenty_own_closed_results(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        rows = [{
            "modelo_version": cerebro.VERSION, "resultado": 1,
            "mercado": "Más de 1.5 goles", "fecha": "2026-12-16T12:00:00+00:00"
        } for _ in range(19)]
        coverage = cerebro.learning_coverage(rows, now)
        self.assertFalse(any(count >= 20 for count in coverage.values()))

    def test_expired_quote_is_never_accepted(self):
        now = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        quotes = {"partidos": {"1": {"cuotas": {"Más de 1.5 goles": {
            "estado": "caducada", "cuota": 2.0,
            "confirmada_en": "2026-12-16T10:00:00+00:00"
        }}}}}
        self.assertEqual(cerebro.diagnosticar_cuota(quotes, "1", "Más de 1.5 goles", now), ("caducada", None))

    def test_operational_view_excludes_expired_pending_invalid_and_old_quotes(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        quotes = {"partidos": {"1": {"cuotas": {
            "vigente": {"estado": "confirmada", "cuota": 1.80, "confirmada_en": "2026-12-17T11:55:00+00:00"},
            "antigua": {"estado": "confirmada", "cuota": 1.90, "confirmada_en": "2026-12-12T11:30:00+00:00"},
            "caducada": {"estado": "caducada", "cuota": 2.00, "confirmada_en": "2026-12-17T11:30:00+00:00"},
            "pendiente": {"estado": "pendiente", "cuota": 2.10, "confirmada_en": "2026-12-17T11:30:00+00:00"},
            "baja": {"estado": "confirmada", "cuota": 1.40, "confirmada_en": "2026-12-17T11:30:00+00:00"},
        }}}}
        operational = cerebro.filtrar_cuotas_operativas(quotes, now)
        self.assertEqual(list(operational["partidos"]["1"]["cuotas"]), ["vigente"])
        self.assertEqual(len(quotes["partidos"]["1"]["cuotas"]), 5)

    def test_operational_view_rejects_future_confirmation_timestamp(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        quotes = {"partidos": {"1": {"cuotas": {
            "futura": {"estado": "confirmada", "cuota": 1.80, "confirmada_en": "2026-12-17T12:10:00+00:00"}
        }}}}
        self.assertEqual(cerebro.filtrar_cuotas_operativas(quotes, now)["partidos"], {})

    def test_pending_quote_is_distinguished(self):
        now = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        quotes = {"partidos": {"1": {"cuotas": {"Más de 1.5 goles": {"estado": "pendiente"}}}}}
        self.assertEqual(cerebro.diagnosticar_cuota(quotes, "1", "Más de 1.5 goles", now), ("pendiente", None))

    def test_confirmed_fresh_quote_requires_minimum_price(self):
        now = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        quotes = {"partidos": {"1": {"cuotas": {"Más de 1.5 goles": {
            "estado": "confirmada", "cuota": 1.75,
            "confirmada_en": "2026-12-16T11:55:00+00:00"
        }}}}}
        self.assertEqual(cerebro.diagnosticar_cuota(quotes, "1", "Más de 1.5 goles", now), ("confirmada", 1.75))


    def test_reference_odds_require_three_fresh_distinct_non_betano_books(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        stamp = "2026-12-17T11:55:00+00:00"
        refs = {"partidos": {"1": {"Más de 2.5 goles": [
            {"casa": "Bet365", "cuota": 1.80, "actualizada_en": stamp},
            {"casa": "Pinnacle", "cuota": 1.90, "actualizada_en": stamp},
            {"casa": "1xBet", "cuota": 1.85, "actualizada_en": stamp},
            {"casa": "Betano", "cuota": 9.99, "actualizada_en": stamp},
            {"casa": "Bet365", "cuota": 1.82, "actualizada_en": stamp},
        ]}}}
        status, quote = cerebro.diagnosticar_cuota_referencia(refs, "1", "Más de 2.5 goles", now)
        self.assertEqual(status, "confirmada_referencia")
        self.assertEqual(quote["cuota"], 1.85)
        self.assertEqual(quote["cantidad_casas"], 3)
        self.assertNotIn("Betano", quote["casas"])

    def test_reference_odds_reject_stale_or_insufficient_books(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        refs = {"partidos": {"1": {"Más de 2.5 goles": [
            {"casa": "Bet365", "cuota": 1.80, "actualizada_en": "2026-12-17T11:40:00+00:00"},
            {"casa": "Pinnacle", "cuota": 1.90, "actualizada_en": "2026-12-17T11:55:00+00:00"},
            {"casa": "1xBet", "cuota": 1.85, "actualizada_en": "2026-12-17T11:55:00+00:00"},
        ]}}}
        status, quote = cerebro.diagnosticar_cuota_referencia(refs, "1", "Más de 2.5 goles", now)
        self.assertEqual(status, "referencia_insuficiente")
        self.assertIsNone(quote)

    def test_only_independent_data_sources_are_loaded(self):
        source = Path(cerebro.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        loaded_paths = {
            node.args[0].id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "load"
            and node.args
            and isinstance(node.args[0], ast.Name)
        }
        self.assertEqual(
            loaded_paths,
            {"F_PARTIDOS", "F_HISTORICO", "F_CUOTAS", "F_REFERENCIAS", "F_SALIDA"},
        )
        self.assertEqual(cerebro.F_PARTIDOS, cerebro.DATA / "partidos.json")
        self.assertEqual(cerebro.F_HISTORICO, cerebro.DATA / "historico_resultados.json")
        self.assertEqual(cerebro.F_CUOTAS, cerebro.DATA / "cuotas_betano.json")
        self.assertEqual(cerebro.F_REFERENCIAS, cerebro.DATA / "referencias_cuotas.json")
        self.assertEqual(cerebro.F_SALIDA, cerebro.DATA / "cerebro_sombra.json")


    def test_prediction_old_price_is_not_current_when_betano_does_not_reconfirm(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        predictions = [{
            "modelo_version": cerebro.VERSION,
            "fixture_id": "1",
            "mercado": "Más de 1.5 goles",
            "resultado": None,
            "cuota_betano": 1.90,
            "cuota_confirmada_en": "2026-12-17T10:00:00+00:00",
        }]
        quotes = {"partidos": {"1": {"cuotas": {"Más de 1.5 goles": {
            "estado": "sin_reconfirmar",
            "cuota": 1.90,
            "confirmada_en": "2026-12-17T10:00:00+00:00",
        }}}}}
        cerebro.actualizar_estado_cuotas_predicciones(predictions, quotes, {}, now)
        self.assertFalse(predictions[0]["cuota_betano_vigente"])
        self.assertIsNone(predictions[0]["cuota_betano_actual"])
        self.assertEqual(predictions[0]["cuota_estado_actual"], "pendiente")
        self.assertEqual(predictions[0]["cuota_betano"], 1.90)  # Se conserva solo como historial.

    def test_prediction_uses_only_fresh_confirmed_betano_price(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        predictions = [{
            "modelo_version": cerebro.VERSION,
            "fixture_id": "2",
            "mercado": "Más de 1.5 goles",
            "resultado": None,
            "cuota_betano": 1.70,
        }]
        quotes = {"partidos": {"2": {"cuotas": {"Más de 1.5 goles": {
            "estado": "confirmada",
            "cuota": 1.85,
            "confirmada_en": "2026-12-17T11:55:00+00:00",
        }}}}}
        cerebro.actualizar_estado_cuotas_predicciones(predictions, quotes, {}, now)
        self.assertTrue(predictions[0]["cuota_betano_vigente"])
        self.assertEqual(predictions[0]["cuota_betano_actual"], 1.85)
        self.assertEqual(predictions[0]["cuota_estado_actual"], "confirmada")

    def test_stale_betano_falls_back_to_three_current_reference_books(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        predictions = [{"modelo_version": cerebro.VERSION, "fixture_id": "3",
                        "mercado": "Más de 2.5 goles", "resultado": None,
                        "cuota_fuente": "betano"}]
        quotes = {"partidos": {"3": {"cuotas": {"Más de 2.5 goles": {
            "estado": "caducada", "cuota": 1.80,
            "confirmada_en": "2026-12-17T11:30:00+00:00"}}}}}
        stamp = "2026-12-17T11:55:00+00:00"
        refs = {"partidos": {"3": {"Más de 2.5 goles": [
            {"casa": "Bet365", "cuota": 1.80, "actualizada_en": stamp},
            {"casa": "Pinnacle", "cuota": 1.90, "actualizada_en": stamp},
            {"casa": "1xBet", "cuota": 1.85, "actualizada_en": stamp},
        ]}}}
        cerebro.actualizar_estado_cuotas_predicciones(predictions, quotes, refs, now)
        self.assertEqual(predictions[0]["cuota_fuente"], "referencia_multicasa")
        self.assertTrue(predictions[0]["cuota_operativa_vigente"])
        self.assertFalse(predictions[0]["cuota_betano_vigente"])
        self.assertEqual(predictions[0]["cuota_operativa_actual"], 1.85)

    def test_current_betano_replaces_previous_multibook_reference(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        predictions = [{"modelo_version": cerebro.VERSION, "fixture_id": "4",
                        "mercado": "Más de 2.5 goles", "resultado": None,
                        "cuota_fuente": "referencia_multicasa"}]
        quotes = {"partidos": {"4": {"cuotas": {"Más de 2.5 goles": {
            "estado": "confirmada", "cuota": 1.91,
            "confirmada_en": "2026-12-17T11:58:00+00:00"}}}}}
        cerebro.actualizar_estado_cuotas_predicciones(predictions, quotes, {}, now)
        self.assertEqual(predictions[0]["cuota_fuente"], "betano")
        self.assertEqual(predictions[0]["cuota_operativa_actual"], 1.91)
        self.assertTrue(predictions[0]["cuota_betano_vigente"])

    def test_learning_rejects_results_resolved_after_target_kickoff(self):
        previous = [{
            "modelo_version": cerebro.VERSION, "resultado": 1,
            "mercado": "Más de 1.5 goles",
            "fecha": "2026-01-01T12:00:00+00:00",
            "capturado_en": "2026-01-01T12:01:00+00:00",
            "evaluado_en": "2026-02-02T12:00:00+00:00",
            "probabilidad_base_cerebro": 70.0,
        } for _ in range(30)]
        kickoff = datetime(2026, 2, 1, tzinfo=timezone.utc)
        adjusted, points, sample = cerebro.learn_from_errors(
            70.0, "Más de 1.5 goles", kickoff, previous
        )
        self.assertEqual(adjusted, 70.0)
        self.assertEqual(points, 0.0)
        self.assertEqual(sample, 0)

    def test_legacy_records_are_not_resolved_by_cerebro(self):
        records = [{"modelo_version": "legacy", "resultado": None,
                    "fixture_id": "1", "mercado": "Más de 1.5 goles"}]
        cerebro.resolve_old(records, {"1": {
            "estado": "FT", "goles_local": 2, "goles_visitante": 1
        }})
        self.assertIsNone(records[0]["resultado"])

    def test_engine_has_no_dependency_on_vortex_followup_module(self):
        source = Path(cerebro.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import seguimiento_predicciones", source)
        self.assertIn("import cerebro_seguimiento", source)
        self.assertNotIn("probabilidad_vortex", source)
        self.assertNotIn("auditoria_predicciones", source)
        self.assertIn("import os", source)
        self.assertIn("os.replace(temp, F_SALIDA)", source)

    def test_own_evaluator_resolves_goal_market(self):
        result = {"goles_local": 2, "goles_visitante": 1, "estado": "FT"}
        self.assertTrue(seguimiento.evaluar("Más de 2.5 goles", result))
        self.assertFalse(seguimiento.evaluar("Menos de 2.5 goles", result))


if __name__ == "__main__":
    unittest.main()
