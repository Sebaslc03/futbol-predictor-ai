import unittest
from auditoria_p2 import hash_payload, contenido_integridad
from puerta_integrada_p2 import evaluar_snapshot_p2


class PuertaIntegradaP2Tests(unittest.TestCase):
    def snapshot(self):
        payload = {"source_data": "synthetic-fixture"}
        snapshot = dict(schema_version=1, fixture_id=100, league_id=10, season=2026,
                        home_team_id=1, away_team_id=2, kickoff_at="2026-01-10T00:00:00Z",
                        family="corners", source="synthetic", source_record_id="x",
                        observed_at="2026-01-09T23:00:00Z", retrieved_at="2026-01-09T23:05:00Z",
                        window="T-1h", status="available", values={"home": 0, "away": 4},
                        timestamp_quality="provider_observed", payload=payload,
                        payload_hash="", request_id="synthetic-1")
        snapshot["payload_hash"] = hash_payload(contenido_integridad(snapshot))
        return snapshot

    def antecedentes(self):
        rows = []
        for i in range(1, 9):
            rows.append(dict(fixture_id=i, home_team_id=1 if i <= 3 else 3,
                away_team_id=2 if 4 <= i <= 6 else 4, league_id=10, family="corners",
                status="available", values={"home": 2, "away": 3},
                kickoff_at="2026-01-01T00:00:00Z", finished_at="2026-01-01T02:00:00Z",
                retrieved_at="2026-01-01T02:05:00Z", source="synthetic",\n                source_record_id=f"record-{i}", request_id=f"request-{i}",\n                payload={"provider_fixture": i}, observed_at=None,\n                timestamp_quality="retrieval_only", payload_hash=""))
        for row in rows:\n            row["payload_hash"] = hash_payload(contenido_integridad(row))\n        return rows

    def test_todas_las_puertas_en_sombra(self):
        r = evaluar_snapshot_p2(self.snapshot(), self.antecedentes())
        self.assertTrue(r["eligible"])
        self.assertEqual(r["gate"], "shadow_only")
        self.assertEqual(r["history_counts"], {"local": 3, "visitante": 3, "referencia": 8})

    def test_auditoria_bloquea_antes_de_otros_filtros(self):
        s = self.snapshot()
        s["payload_hash"] = "sha256:incorrecto"
        r = evaluar_snapshot_p2(s, self.antecedentes())
        self.assertEqual((r["eligible"], r["gate"], r["reason"]), (False, "audit", "hash_payload_invalido"))

    def test_valores_incompletos_bloquean(self):
        s = self.snapshot()
        s["values"]["away"] = None
        s["payload_hash"] = hash_payload(contenido_integridad(s))
        r = evaluar_snapshot_p2(s, self.antecedentes())
        self.assertEqual((r["eligible"], r["gate"], r["reason"]), (False, "values", "valor_ausente:away"))

    def test_historial_insuficiente_bloquea(self):
        r = evaluar_snapshot_p2(self.snapshot(), self.antecedentes()[:7])
        self.assertFalse(r["eligible"])
        self.assertEqual(r["gate"], "history")


if __name__ == "__main__":
    unittest.main()
