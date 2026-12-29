#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest

from auditoria_cobertura_estadisticas import audit, as_number, unique_matches


class CoverageAuditTests(unittest.TestCase):
    def setUp(self):
        self.matches = [
            {
                "fixture_id": 1, "liga_id": 10, "local_id": 100, "local": "Alpha",
                "visitante_id": 200, "visitante": "Beta", "capturado_en": "2026-12-01",
                "estadisticas": {
                    "local": {"corners": 0, "amarillas": "2", "faltas": None},
                    "visitante": {"corners": 4, "amarillas": "1", "faltas": 12},
                },
            },
            {
                "fixture_id": 2, "liga_id": 10, "local_id": 100, "local": "Alpha",
                "visitante_id": 300, "visitante": "Gamma", "capturado_en": "2026-12-02",
                "estadisticas": {
                    "local": {"corners": 5, "amarillas": None},
                    "visitante": {"corners": 3, "amarillas": 0},
                },
            },
        ]

    def test_zero_is_valid_but_missing_is_not_zero(self):
        self.assertEqual(as_number(0), 0.0)
        self.assertIsNone(as_number(None))
        self.assertIsNone(as_number("n/d"))

    def test_market_counts_are_by_side_and_both_sides(self):
        report = audit(self.matches)
        self.assertEqual(report["mercados"]["corners"]["ambos_lados"], 2)
        self.assertEqual(report["mercados"]["amarillas"]["local"], 1)
        self.assertEqual(report["mercados"]["amarillas"]["visitante"], 2)
        self.assertEqual(report["mercados"]["faltas"]["ambos_lados"], 0)

    def test_team_role_samples_are_not_mixed(self):
        report = audit(self.matches)
        alpha_home = next(x for x in report["equipos_por_rol"] if x["equipo"] == "Alpha" and x["rol"] == "local")
        self.assertEqual(alpha_home["mercados"]["corners"]["muestras"], 2)
        self.assertEqual(alpha_home["mercados"]["corners"]["promedio"], 2.5)

    def test_duplicate_fixture_keeps_latest_capture(self):
        newer = dict(self.matches[0], capturado_en="2026-12-03", estadisticas={
            "local": {"corners": 7}, "visitante": {"corners": 8}
        })
        deduped = unique_matches(self.matches + [newer])
        self.assertEqual(len(deduped), 2)
        self.assertEqual(next(x for x in deduped if x["fixture_id"] == 1)["estadisticas"]["local"]["corners"], 7)

    def test_report_is_explicitly_read_only(self):
        report = audit(self.matches)
        self.assertEqual(report["modo"], "solo_lectura_sin_api")
        self.assertEqual(report["partidos_analizados"], 2)


if __name__ == "__main__":
    unittest.main()
