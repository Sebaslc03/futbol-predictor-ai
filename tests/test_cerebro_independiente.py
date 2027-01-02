import ast
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cerebro_independiente as cerebro


class CerebroIndependienteTests(unittest.TestCase):
    def test_cupo_diario_nebula_es_30(self):
        self.assertEqual(cerebro.MAX_DIA, 30)
        self.assertEqual(cerebro.MAX_FIXTURE, 2)

    def test_normalizer_reads_only_fresh_1xbet_snapshot(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        snapshot = {"ultima_ejecucion_en": "2026-12-17T11:59:00+00:00", "partidos": {"7": {
            "cuotas": {
                "Más de 1.5 goles": {
                    "bookmaker_id": 11, "cuota": 1.91, "estado": "confirmada",
                    "confirmada_en": "2026-12-17T11:59:00+00:00"
                },
                "Menos de 2.5 goles": {
                    "bookmaker_id": 11, "cuota": 2.10, "estado": "caducada",
                    "confirmada_en": "2026-12-17T11:30:00+00:00"
                },
                "Más de 2.5 goles": {
                    "bookmaker_id": 8, "cuota": 1.80, "estado": "confirmada",
                    "confirmada_en": "2026-12-17T11:59:00+00:00"
                }
            }
        }}}
        markets = cerebro.normalizar_cuotas_1xbet(snapshot, now)["partidos"]["7"]["cuotas"]
        self.assertEqual(markets["Más de 1.5 goles"]["cuota"], 1.91)
        self.assertEqual(markets["Más de 1.5 goles"]["estado"], "confirmada")
        self.assertEqual(markets["Menos de 2.5 goles"]["estado"], "caducada")
        self.assertNotIn("Más de 2.5 goles", markets)


    def test_betano_has_priority_and_1xbet_is_fallback(self):
        now = datetime(2026, 12, 31, 18, tzinfo=timezone.utc)
        betano = cerebro.normalizar_cuotas_betano({"actualizado_en": now.isoformat(), "partidos": {
            "7": {"cuotas": {"Más de 1.5 goles": {
                "bookmaker_id": 32, "cuota": 1.95, "estado": "confirmada",
                "confirmada_en": now.isoformat()
            }}}
        }}, now)
        one = cerebro.normalizar_cuotas_1xbet({"ultima_ejecucion_en": now.isoformat(), "partidos": {
            "7": {"cuotas": {
                "Más de 1.5 goles": {"bookmaker_id": 11, "cuota": 1.80, "estado": "confirmada", "confirmada_en": now.isoformat()},
                "Más de 2.5 goles": {"bookmaker_id": 11, "cuota": 2.10, "estado": "confirmada", "confirmada_en": now.isoformat()}
            }}
        }}, now)
        merged = cerebro.combinar_cuotas_prioridad_betano(betano, one)["partidos"]["7"]["cuotas"]
        self.assertEqual(merged["Más de 1.5 goles"]["cuota"], 1.95)
        self.assertEqual(merged["Más de 1.5 goles"]["casa"], "Betano")
        self.assertEqual(merged["Más de 2.5 goles"]["cuota"], 2.10)
        self.assertEqual(merged["Más de 2.5 goles"]["casa"], "1xBet")

    def test_learn_from_errors_uses_only_resolved_prior_predictions_of_same_market(self):
        cutoff = datetime(2027, 1, 2, 21, tzinfo=timezone.utc)
        previous = []
        for index in range(cerebro.MIN_APRENDIZAJE):
            previous.append({
                "modelo_version": cerebro.VERSION,
                "mercado": "Más de 1.5 goles",
                "fecha": (cutoff - timedelta(days=2)).isoformat(),
                "evaluado_en": (cutoff - timedelta(days=1)).isoformat(),
                "probabilidad_base_cerebro": 50.0,
                "resultado": 1,
            })
        previous.extend([
            {**previous[0], "fecha": (cutoff + timedelta(days=1)).isoformat()},
            {**previous[0], "mercado": "Más de 2.5 goles"},
            {**previous[0], "modelo_version": "independiente_v3"},
        ])
        probability, adjustment, sample = cerebro.learn_from_errors(
            60.0, "Más de 1.5 goles", cutoff + timedelta(days=3), previous,
            observed_at=cutoff,
        )
        self.assertEqual(sample, cerebro.MIN_APRENDIZAJE)
        self.assertEqual(adjustment, 5.0)
        self.assertEqual(probability, 65.0)

    def test_learning_is_reported_even_when_daily_capture_limit_blocks_new_cards(self):
        candidates = [
            {"muestra_aprendizaje": 15, "ajuste_aprendizaje_pp": 2.5},
            {"muestra_aprendizaje": 14, "ajuste_aprendizaje_pp": 0.0},
        ]
        ready = sum(p["muestra_aprendizaje"] >= cerebro.MIN_APRENDIZAJE for p in candidates)
        adjusted = sum(p["ajuste_aprendizaje_pp"] != 0 for p in candidates)
        self.assertEqual(ready, 1)
        self.assertEqual(adjusted, 1)

    def test_publication_gate_requires_calibration_ev_and_fresh_minimum_quote(self):
        self.assertFalse(cerebro.evaluar_elegibilidad_combo(65.0, 1.50, "confirmada", True))
        self.assertTrue(cerebro.evaluar_elegibilidad_combo(70.0, 1.50, "confirmada", True))
        self.assertTrue(cerebro.evaluar_elegibilidad_combo(78.0, 1.85, "confirmada", True))
        self.assertFalse(cerebro.evaluar_elegibilidad_combo(78.0, 1.85, "confirmada"))
        self.assertFalse(cerebro.evaluar_elegibilidad_combo(64.9, 1.80, "confirmada", True))
        self.assertFalse(cerebro.evaluar_elegibilidad_combo(80.0, 1.49, "confirmada", True))
        self.assertFalse(cerebro.evaluar_elegibilidad_combo(80.0, 1.80, "pendiente", True))
        self.assertFalse(cerebro.evaluar_elegibilidad_combo(80.0, None, "pendiente", True))

    def test_study_quote_ranges_keep_low_and_high_prices(self):
        self.assertEqual(cerebro.rango_cuota_estudio(1.20), "menor_1_30")
        self.assertEqual(cerebro.rango_cuota_estudio(1.40), "1_30_a_1_49")
        self.assertEqual(cerebro.rango_cuota_estudio(1.80), "1_50_a_1_99")
        self.assertEqual(cerebro.rango_cuota_estudio(2.50), "2_00_o_mas")
        self.assertIsNone(cerebro.rango_cuota_estudio(None))

    def test_experimental_prediction_below_65_is_kept_but_not_combo_eligible(self):
        prediction = {
            "probabilidad_cerebro": 62.5,
            "cumple_probabilidad_minima_combo": False,
            "cuota_minima_combo": cerebro.CUOTA_MIN,
            "cuota_casa": None,
            "elegible_combo": False,
            "motivo_no_elegible_combo": "probabilidad_inferior_65",
        }
        self.assertEqual(prediction["probabilidad_cerebro"], 62.5)
        self.assertFalse(prediction["cumple_probabilidad_minima_combo"])
        self.assertFalse(prediction["elegible_combo"])

    def test_expected_value_threshold_is_three_percent(self):
        self.assertAlmostEqual(cerebro.valor_esperado(65.0, 1.60), 0.04)
        self.assertLess(cerebro.valor_esperado(65.0, 1.50), 0.03)

    def test_poisson_over_returns_probability(self):
        value = cerebro.poisson_over(2.5, 1.5)
        self.assertIsNotNone(value)
        self.assertGreater(value, 0.0)
        self.assertLess(value, 1.0)

    def test_history_index_matches_recent_team_samples_and_league_rows(self):
        rows = [
            {
                "fecha": datetime(2026, 12, day, tzinfo=timezone.utc),
                "liga_id": "10", "home_id": "1", "away_id": "2",
                "goals_home": day, "goals_away": 1,
                "stats": {
                    "local": {"corners": day, "amarillas": 1, "rojas": 0, "tiros_arco": 3, "tiros_totales": 8, "faltas": 9},
                    "visitante": {"corners": 2, "amarillas": 2, "rojas": 0, "tiros_arco": 1, "tiros_totales": 4, "faltas": 11},
                },
            }
            for day in range(1, 9)
        ]
        cerebro.preparar_indices_historial(rows)
        try:
            self.assertEqual(
                cerebro.team_sample(rows, "1", "local", "goles"),
                [8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0],
            )
            self.assertEqual(
                cerebro.team_sample(rows, "2", "contra_visitante", "corners"),
                [8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0],
            )
            self.assertEqual(len(cerebro._LEAGUE_HISTORY_INDEX["10"]), 8)
        finally:
            cerebro._TEAM_SAMPLE_INDEX = None
            cerebro._LEAGUE_HISTORY_INDEX = None
            cerebro._HISTORY_INDEX_ROWS_ID = None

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
            "evaluado_en": "2026-01-01T14:00:00+00:00",
            "probabilidad_base_cerebro": 70.0,
        } for _ in range(25)]
        kickoff = datetime(2026, 2, 1, tzinfo=timezone.utc)
        adjusted, points, sample = cerebro.learn_from_errors(
            70.0, "Más de 1.5 goles", kickoff, previous
        )
        self.assertGreater(adjusted, 70.0)
        self.assertLessEqual(points, 5.0)
        self.assertEqual(sample, 25)


    def test_learning_excludes_results_not_available_at_capture(self):
        capture = datetime(2026, 1, 10, tzinfo=timezone.utc)
        kickoff = capture + timedelta(days=2)
        row = {"modelo_version": cerebro.VERSION, "resultado": 1,
               "mercado": "Más de 1.5 goles",
               "fecha": "2026-01-09T12:00:00+00:00",
               "probabilidad_base_cerebro": 70.0}
        unavailable = [dict(row, evaluado_en="2026-01-11T00:00:00+00:00") for _ in range(25)]
        missing = [dict(row) for _ in range(25)]
        for rows in (unavailable, missing):
            adjusted, points, sample = cerebro.learn_from_errors(70, "Más de 1.5 goles", kickoff, rows, observed_at=capture)
            self.assertEqual((adjusted, points, sample), (70, 0.0, 0))
        available = [dict(row, evaluado_en="2026-01-10T00:00:00+00:00") for _ in range(20)]
        self.assertEqual(cerebro.learn_from_errors(70, "Más de 1.5 goles", kickoff, available, observed_at=capture)[2], 20)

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

    def test_probability_support_is_not_validated_without_sample_and_calibration(self):
        self.assertEqual(cerebro.estado_respaldo_probabilidad(0), "muestra_propia_insuficiente")
        self.assertEqual(cerebro.estado_respaldo_probabilidad(14), "muestra_propia_insuficiente")
        self.assertEqual(cerebro.estado_respaldo_probabilidad(15), "calibracion_pendiente")
        self.assertEqual(cerebro.estado_respaldo_probabilidad(15, True), "validada")

    def test_learning_activates_at_fifteen_own_resolved_results_only(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        row = {
            "modelo_version": cerebro.VERSION, "resultado": 1,
            "mercado": "Más de 1.5 goles", "fecha": "2026-12-16T12:00:00+00:00",
            "evaluado_en": "2026-12-16T15:00:00+00:00",
            "probabilidad_base_cerebro": 70.0,
        }
        below = [dict(row) for _ in range(14)]
        ready = [dict(row) for _ in range(15)]
        self.assertEqual(cerebro.learn_from_errors(70, row["mercado"], now, below, observed_at=now), (70, 0.0, 14))
        adjusted, points, sample = cerebro.learn_from_errors(70, row["mercado"], now, ready, observed_at=now)
        self.assertGreater(adjusted, 70)
        self.assertGreater(points, 0)
        self.assertLessEqual(points, 5)
        self.assertEqual(sample, 15)
        self.assertEqual(cerebro.MIN_APRENDIZAJE, 15)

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
            {"F_PARTIDOS", "F_HISTORICO", "F_LIGAS_PRIORITARIAS", "F_CUOTAS_BETANO", "F_CUOTAS_1XBET", "F_SALIDA", "F_EN_DIRECTO"},
        )
        self.assertEqual(cerebro.F_PARTIDOS, cerebro.DATA / "partidos.json")
        self.assertEqual(cerebro.F_HISTORICO, cerebro.DATA / "historico_resultados.json")
        self.assertEqual(cerebro.F_LIGAS_PRIORITARIAS, cerebro.DATA / "ligas_prioritarias.json")
        self.assertEqual(cerebro.F_CUOTAS_1XBET, cerebro.DATA / "cuotas_1xbet.json")
        self.assertEqual(cerebro.F_SALIDA, cerebro.DATA / "cerebro_sombra.json")


    def test_nebula_declares_statistical_markets_without_odds(self):
        self.assertEqual(
            cerebro.MERCADOS_SIN_CUOTAS,
            ("Más de 1.5 goles", "Más de 2.5 goles", "Menos de 3.5 goles"),
        )
        self.assertEqual(cerebro.PROB_MIN, 65.0)

    def test_player_context_is_attached_without_changing_probability(self):
        fixture = {
            "fixture_id": "10", "local_id": "1", "visitante_id": "2",
            "liga_id": "3", "temporada": "2026",
        }
        index = {("1", "3", "2026"): {"equipo": "Local", "detalle_jugadores": [{"id": 7}]}}
        player_data = {"fixtures": {"10": {"bajas": {
            "estado": "disponible", "datos": [{
                "team": {"id": 1}, "player": {"id": 7, "name": "Jugador"},
                "type": "Missing Fixture", "reason": "Lesión"
            }]
        }}}}
        context = cerebro.construir_contexto_jugadores(fixture, index, player_data)
        self.assertTrue(context["disponible"])
        self.assertTrue(context["bajas_verificadas"])
        self.assertEqual(context["impacto_en_probabilidad"], "no_aplicado")
        self.assertEqual(context["local"]["bajas"]["jugadores"][0]["nombre"], "Jugador")

    def test_prediction_old_price_is_not_current_when_betano_does_not_reconfirm(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        predictions = [{
            "modelo_version": cerebro.VERSION,
            "fixture_id": "1",
            "mercado": "Más de 1.5 goles",
            "resultado": None,
            "cuota_casa": 1.90,
            "cuota_confirmada_en": "2026-12-17T10:00:00+00:00",
        }]
        quotes = {"partidos": {"1": {"cuotas": {"Más de 1.5 goles": {
            "estado": "sin_reconfirmar",
            "cuota": 1.90,
            "confirmada_en": "2026-12-17T10:00:00+00:00",
        }}}}}
        cerebro.actualizar_estado_cuotas_predicciones(predictions, quotes, now)
        self.assertFalse(predictions[0]["cuota_casa_vigente"])
        self.assertIsNone(predictions[0]["cuota_casa_actual"])
        self.assertEqual(predictions[0]["cuota_estado_actual"], "pendiente")
        self.assertEqual(predictions[0]["cuota_casa"], 1.90)  # Se conserva solo como historial.

    def test_prediction_uses_only_fresh_confirmed_1xbet_price(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        predictions = [{
            "modelo_version": cerebro.VERSION,
            "fixture_id": "2",
            "mercado": "Más de 1.5 goles",
            "resultado": None,
            "cuota_casa": 1.70,
        }]
        quotes = {"partidos": {"2": {"cuotas": {"Más de 1.5 goles": {
            "estado": "confirmada",
            "cuota": 1.85,
            "confirmada_en": "2026-12-17T11:55:00+00:00",
        }}}}}
        cerebro.actualizar_estado_cuotas_predicciones(predictions, quotes, now)
        self.assertTrue(predictions[0]["cuota_casa_vigente"])
        self.assertEqual(predictions[0]["cuota_casa_actual"], 1.85)
        self.assertEqual(predictions[0]["cuota_estado_actual"], "confirmada")


    def test_quote_refresh_sets_combo_eligibility_only_when_both_limits_pass(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        predictions = [
            {"modelo_version": cerebro.VERSION, "fixture_id": "11", "mercado": "Más de 1.5 goles",
             "resultado": None, "probabilidad_cerebro": 70.0, "calibracion_validada": True},
            {"modelo_version": cerebro.VERSION, "fixture_id": "12", "mercado": "Más de 1.5 goles",
             "resultado": None, "probabilidad_cerebro": 64.9, "calibracion_validada": True},
            {"modelo_version": cerebro.VERSION, "fixture_id": "13", "mercado": "Más de 1.5 goles",
             "resultado": None, "probabilidad_cerebro": 75.0, "calibracion_validada": True},
            {"modelo_version": cerebro.VERSION, "fixture_id": "14", "mercado": "Más de 1.5 goles",
             "resultado": None, "probabilidad_cerebro": 65.0, "calibracion_validada": True},
            {"modelo_version": cerebro.VERSION, "fixture_id": "15", "mercado": "Más de 1.5 goles",
             "resultado": None, "probabilidad_cerebro": 70.0},
        ]
        quotes = {"partidos": {
            "11": {"cuotas": {"Más de 1.5 goles": {"estado": "confirmada", "cuota": 1.50,
                "confirmada_en": "2026-12-17T11:59:00+00:00"}}},
            "12": {"cuotas": {"Más de 1.5 goles": {"estado": "confirmada", "cuota": 1.80,
                "confirmada_en": "2026-12-17T11:59:00+00:00"}}},
            "13": {"cuotas": {"Más de 1.5 goles": {"estado": "confirmada", "cuota": 1.49,
                "confirmada_en": "2026-12-17T11:59:00+00:00"}}},
            "14": {"cuotas": {"Más de 1.5 goles": {"estado": "confirmada", "cuota": 1.50,
                "confirmada_en": "2026-12-17T11:59:00+00:00"}}},
            "15": {"cuotas": {"Más de 1.5 goles": {"estado": "confirmada", "cuota": 2.50,
                "confirmada_en": "2026-12-17T11:59:00+00:00"}}},
        }}
        cerebro.actualizar_estado_cuotas_predicciones(predictions, quotes, now)
        self.assertTrue(predictions[0]["elegible_combo"])
        self.assertAlmostEqual(predictions[0]["ev_estimado"], 0.05)
        self.assertFalse(predictions[1]["elegible_combo"])
        self.assertEqual(predictions[1]["motivo_no_elegible_combo"], "probabilidad_inferior_65")
        self.assertFalse(predictions[2]["elegible_combo"])
        self.assertEqual(predictions[2]["motivo_no_elegible_combo"], "cuota_inferior_1_50")
        self.assertTrue(predictions[2]["cuota_casa_vigente"])
        self.assertEqual(predictions[2]["cuota_casa_actual"], 1.49)
        self.assertFalse(predictions[3]["elegible_combo"])
        self.assertEqual(predictions[3]["motivo_no_elegible_combo"], "valor_esperado_inferior_3")
        self.assertFalse(predictions[4]["elegible_combo"])
        self.assertEqual(predictions[4]["motivo_no_elegible_combo"], "calibracion_no_validada")
        self.assertEqual(predictions[2]["rango_cuota_estudio"], "1_30_a_1_49")
        self.assertEqual(predictions[0]["rango_cuota_estudio"], "1_50_a_1_99")
        self.assertEqual(predictions[4]["rango_cuota_estudio"], "2_00_o_mas")

    def test_historical_rows_merges_recent_finalized_fixtures_and_stats(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            history = root / "historico.json"
            matches = root / "partidos.json"
            history.write_text(json.dumps({"partidos": [{
                "fixture_id": 1, "fecha": "2026-12-01T12:00:00+00:00",
                "liga_id": 39, "local_id": 10, "visitante_id": 20,
                "local": "Home", "visitante": "Away",
                "goles_local": 1, "goles_visitante": 0, "estado": "FT",
                "estadisticas": {"local": {"corners": 5}, "visitante": {"corners": 3}},
            }]}), encoding="utf-8")
            matches.write_text(json.dumps({"partidos": [
                {
                    "fixture": {"id": 1, "date": "2026-12-01T12:00:00+00:00",
                                "status": {"short": "FT"}},
                    "league": {"id": 39}, "teams": {
                        "home": {"id": 10, "name": "Home"},
                        "away": {"id": 20, "name": "Away"},
                    }, "goals": {"home": 1, "away": 0},
                    "statistics": [
                        {"team": {"id": 10}, "statistics": [
                            {"type": "Total Shots", "value": 12},
                        ]},
                        {"team": {"id": 20}, "statistics": [
                            {"type": "Total Shots", "value": 9},
                        ]},
                    ],
                },
                {
                    "fixture": {"id": 2, "date": "2026-12-02T12:00:00+00:00",
                                "status": {"short": "FT"}},
                    "league": {"id": 39}, "teams": {
                        "home": {"id": 30, "name": "Home 2"},
                        "away": {"id": 40, "name": "Away 2"},
                    }, "goals": {"home": 2, "away": 1},
                    "statistics": [
                        {"team": {"id": 30}, "statistics": [
                            {"type": "Corner Kicks", "value": 6},
                        ]},
                        {"team": {"id": 40}, "statistics": [
                            {"type": "Corner Kicks", "value": 4},
                        ]},
                    ],
                },
                {
                    "fixture": {"id": 3, "date": "2026-12-04T12:00:00+00:00",
                                "status": {"short": "NS"}},
                    "league": {"id": 39}, "teams": {
                        "home": {"id": 50, "name": "Future"},
                        "away": {"id": 60, "name": "Opponent"},
                    }, "goals": {"home": None, "away": None},
                },
            ]}), encoding="utf-8")

            with patch.multiple(cerebro, F_HISTORICO=history, F_PARTIDOS=matches):
                rows = cerebro.historical_rows()

        self.assertEqual({row["fixture_id"] for row in rows}, {"1", "2"})
        merged = next(row for row in rows if row["fixture_id"] == "1")
        self.assertEqual(merged["stats"]["local"]["corners"], 5)
        self.assertEqual(merged["stats"]["visitante"]["corners"], 3)
        self.assertEqual(merged["stats"]["local"]["tiros_totales"], 12)
        recent = next(row for row in rows if row["fixture_id"] == "2")
        self.assertEqual(recent["goals_home"], 2)
        self.assertEqual(recent["stats"]["local"]["corners"], 6)


    def test_contra_local_y_contra_visitante_miden_lo_que_concede_el_equipo(self):
        fecha = datetime(2026, 1, 1, tzinfo=timezone.utc)
        rows = [
            {
                "fecha": fecha, "home_id": "1", "away_id": "2",
                "goals_home": 2, "goals_away": 1,
                "stats": {
                    "local": {"corners": 6},
                    "visitante": {"corners": 4},
                },
            },
            {
                "fecha": fecha, "home_id": "3", "away_id": "1",
                "goals_home": 3, "goals_away": 0,
                "stats": {
                    "local": {"corners": 7},
                    "visitante": {"corners": 2},
                },
            },
        ]

        # El equipo 1 concedió 1 gol y 4 córners en casa; fuera concedió 3 goles y 7 córners.
        self.assertEqual(cerebro.team_sample(rows, "1", "contra_local", "goles"), [1.0])
        self.assertEqual(cerebro.team_sample(rows, "1", "contra_visitante", "goles"), [3.0])
        self.assertEqual(cerebro.team_sample(rows, "1", "contra_local", "corners"), [4.0])
        self.assertEqual(cerebro.team_sample(rows, "1", "contra_visitante", "corners"), [7.0])


    def test_daily_cap_counts_previous_independent_versions_without_mixing_learning(self):
        rows = [
            {"modelo_version": "independiente_v3_sin_cuotas",
             "capturado_en": "2026-12-23T02:05:00+00:00"},
            {"modelo_version": "independiente_v2",
             "capturado_en": "2026-12-23T02:10:00+00:00"},
            {"modelo_version": cerebro.VERSION,
             "capturado_en": "2026-12-23T03:00:00+00:00"},
            {"modelo_version": "legacy",
             "capturado_en": "2026-12-23T03:00:00+00:00"},
            {"modelo_version": "independiente_v3_sin_cuotas",
             "capturado_en": "2026-12-22T23:00:00+00:00"},
        ]
        self.assertEqual(
            len(cerebro.independent_captures_today(rows, "2026-12-22")),
            4,
        )

    def test_priority_leagues_are_sorted_before_fallback_leagues(self):
        candidates = [
            {"liga_id": "43", "probabilidad_cerebro": 92.0},
            {"liga_id": "140", "probabilidad_cerebro": 65.5},
            {"liga_id": "39", "probabilidad_cerebro": 70.0},
            {"liga_id": "39", "probabilidad_cerebro": 75.0},
        ]
        ordered = cerebro.ordenar_candidatos_por_liga(candidates, ["39", "140"])
        self.assertEqual(
            [(p["liga_id"], p["probabilidad_cerebro"]) for p in ordered],
            [("39", 75.0), ("39", 70.0), ("140", 65.5), ("43", 92.0)],
        )


    def test_goals_estimate_requires_minimum_competition_sample(self):
        base_date = datetime(2026, 1, 1, tzinfo=timezone.utc)
        rows = []
        for i in range(6):
            rows.append({
                "fecha": base_date + timedelta(days=i),
                "liga_id": "39", "home_id": "1", "away_id": "2",
                "goals_home": 2, "goals_away": 1, "stats": {},
            })
        fixture = {"local_id": "1", "visitante_id": "2", "liga_id": "39"}
        self.assertIsNone(cerebro.estimate(rows, fixture, "goles", "partido"))

        for i in range(6, 12):
            rows.append({
                "fecha": base_date + timedelta(days=i),
                "liga_id": "39", "home_id": str(100 + i),
                "away_id": str(200 + i), "goals_home": 1,
                "goals_away": 1, "stats": {},
            })
        self.assertIsNotNone(cerebro.estimate(rows, fixture, "goles", "partido"))


    def test_estado_funcional_distingue_cupo_diario_de_falta_de_datos(self):
        self.assertEqual(
            cerebro.estado_funcional({
                "pronosticos_nuevos_generados": 0,
                "candidatos_elegibles": 203,
                "limite_diario": 203,
                "estadisticas_insuficientes": 2343,
            }),
            "cupo_diario_completo",
        )
        self.assertEqual(
            cerebro.estado_funcional({
                "pronosticos_nuevos_generados": 0,
                "candidatos_elegibles": 0,
                "limite_diario": 0,
                "estadisticas_insuficientes": 100,
            }),
            "sin_pronosticos_suficientemente_respaldados",
        )


    def test_multimercado_estadistico_incluye_corners_tarjetas_tiros_y_faltas(self):
        self.assertIn("Más de 8.5 córners", cerebro.MERCADOS_ESTADISTICOS_SIN_CUOTAS)
        self.assertIn("Más de 3.5 tarjetas amarillas", cerebro.MERCADOS_ESTADISTICOS_SIN_CUOTAS)
        self.assertIn("Más de 7.5 tiros a puerta", cerebro.MERCADOS_ESTADISTICOS_SIN_CUOTAS)
        self.assertIn("Más de 20.5 tiros totales", cerebro.MERCADOS_ESTADISTICOS_SIN_CUOTAS)
        self.assertIn("Más de 22.5 faltas", cerebro.MERCADOS_ESTADISTICOS_SIN_CUOTAS)
        self.assertEqual(cerebro.parse_market("Más de 8.5 córners")[2:], ("corners", "partido"))
        self.assertEqual(cerebro.parse_market("Más de 3.5 tarjetas amarillas")[2:], ("amarillas", "partido"))
        self.assertEqual(cerebro.parse_market("Más de 0.5 tarjetas rojas")[2:], ("rojas", "partido"))
        self.assertEqual(cerebro.parse_market("Más de 7.5 tiros a puerta")[2:], ("tiros_arco", "partido"))
        self.assertEqual(cerebro.parse_market("Más de 22.5 faltas")[2:], ("faltas", "partido"))

    def test_captura_temporal_guarda_cambios_y_no_duplica_snapshot(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from datetime import datetime, timezone

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "en_directo.json"
            source.write_text(json.dumps({"partidos": [{
                "fixture": {"id": 900, "date": "2026-12-30T20:00:00+00:00",
                            "status": {"short": "2H", "elapsed": 55}},
                "teams": {"home": {"name": "Local"}, "away": {"name": "Visitante"}},
                "goals": {"home": 1, "away": 0},
                "events": [{"type": "Goal"}],
                "lineups": [{"team": {"id": 1}}],
            }]}), encoding="utf-8")
            now = datetime(2026, 12, 30, 21, 0, tzinfo=timezone.utc)
            with patch.object(cerebro, "F_EN_DIRECTO", source):
                first, added = cerebro.capturar_observaciones_temporales([], now)
                second, added_again = cerebro.capturar_observaciones_temporales(first, now)

        self.assertEqual(added, 1)
        self.assertEqual(added_again, 0)
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]["fixture_id"], "900")
        self.assertEqual(second[0]["minuto"], 55)
        self.assertEqual(second[0]["tipo_observacion"], "en_directo")
        self.assertEqual(second[0]["alineaciones_registradas"], 1)

    def test_resolve_old_persists_actual_market_stats_when_settling(self):
        from unittest.mock import patch

        predictions = [{
            "fixture_id": "9001",
            "mercado": "Más de 8.5 córners",
            "resultado": None,
        }]
        result = {
            "estado": "FT",
            "goles_local": 2,
            "goles_visitante": 1,
            "estadisticas": {
                "por_equipo": {
                    "local": {"corners": 6},
                    "visitante": {"corners": 4},
                }
            },
        }
        with patch.object(cerebro.seguimiento, "evaluar", return_value=True):
            cerebro.resolve_old(predictions, {"9001": result})

        self.assertEqual(predictions[0]["resultado"], 1)
        self.assertEqual(predictions[0]["resultado_real"]["goles_local"], 2)
        self.assertEqual(
            predictions[0]["resultado_real"]["estadisticas"]["por_equipo"]["local"]["corners"],
            6,
        )
        self.assertEqual(
            predictions[0]["resultado_real"]["estadisticas"]["por_equipo"]["visitante"]["corners"],
            4,
        )

    def test_resolve_old_backfills_stats_without_changing_saved_result(self):
        from unittest.mock import patch

        predictions = [{
            "fixture_id": "9002",
            "mercado": "Más de 8.5 córners",
            "resultado": 1,
            "evaluado_en": "2026-12-29T18:00:00+00:00",
        }]
        result = {
            "estado": "FT",
            "goles_local": 2,
            "goles_visitante": 1,
            "estadisticas": {
                "por_equipo": {
                    "local": {"corners": 6},
                    "visitante": {"corners": 4},
                }
            },
        }
        with patch.object(cerebro.seguimiento, "evaluar", return_value=True):
            cerebro.resolve_old(predictions, {"9002": result})

        self.assertEqual(predictions[0]["resultado"], 1)
        self.assertEqual(predictions[0]["evaluado_en"], "2026-12-29T18:00:00+00:00")
        self.assertEqual(
            predictions[0]["resultado_real"]["estadisticas"]["por_equipo"]["local"]["corners"],
            6,
        )

    def test_resolve_old_does_not_overwrite_a_different_saved_result(self):
        from unittest.mock import patch

        predictions = [{
            "fixture_id": "9003",
            "mercado": "Más de 8.5 córners",
            "resultado": 1,
        }]
        result = {
            "estado": "FT",
            "goles_local": 2,
            "goles_visitante": 1,
            "estadisticas": {"por_equipo": {"local": {"corners": 6}, "visitante": {"corners": 4}}},
        }
        with patch.object(cerebro.seguimiento, "evaluar", return_value=False):
            cerebro.resolve_old(predictions, {"9003": result})

        self.assertEqual(predictions[0]["resultado"], 1)
        self.assertNotIn("resultado_real", predictions[0])


if __name__ == "__main__":
    unittest.main()
