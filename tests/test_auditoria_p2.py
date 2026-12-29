import unittest
from auditoria_p2 import validar_auditoria_p2, clave_idempotencia, hash_payload, contenido_integridad


class AuditoriaP2Tests(unittest.TestCase):
    def snapshot(self):
        payload = {"statistics": {"corners": {"home": 0, "away": 4}}}
        snapshot = dict(schema_version=1, fixture_id=11, league_id=22, season=2026,
                        home_team_id=1, away_team_id=2, kickoff_at="2027-01-01T18:00:00Z",
                        family="corners", source="api_football", source_record_id=None,
                        observed_at=None, retrieved_at="2026-01-01T18:00:00Z", window="T-24h",
                        status="available", values={"home": 0, "away": 4},
                        timestamp_quality="retrieval_only", payload=payload,
                        payload_hash="", request_id="req-1")
        snapshot["payload_hash"] = hash_payload(contenido_integridad(snapshot))
        return snapshot

    def test_snapshot_valido_y_clave_determinista(self):
        s = self.snapshot()
        self.assertEqual(validar_auditoria_p2(s), (True, "snapshot_auditable"))
        self.assertEqual(clave_idempotencia(s), clave_idempotencia(dict(s)))

    def test_rechaza_payload_que_no_es_objeto(self):
        s = self.snapshot()
        s["payload"] = ["respuesta"]
        s["payload_hash"] = hash_payload(contenido_integridad(s))
        self.assertEqual(validar_auditoria_p2(s), (False, "payload_invalido"))

    def test_payload_alterado_no_pasa(self):
        s = self.snapshot()
        s["payload"]["statistics"]["corners"]["home"] = 1
        self.assertEqual(validar_auditoria_p2(s), (False, "hash_payload_invalido"))

    def test_valor_normalizado_alterado_no_pasa(self):
        s = self.snapshot()
        s["values"]["home"] = 7
        self.assertEqual(validar_auditoria_p2(s), (False, "hash_payload_invalido"))

    def test_metadatos_criticos_alterados_no_pasan(self):
        cambios = {
            "fixture_id": 12, "league_id": 23, "season": 2025,
            "home_team_id": 9, "away_team_id": 8,
            "kickoff_at": "2027-01-02T18:00:00Z", "family": "yellows",
            "source": "otra_fuente", "source_record_id": "registro-2",
            "retrieved_at": "2026-01-02T18:00:00Z",
            "observed_at": "2026-01-01T12:00:00Z", "window": "T-12h",
            "status": "partial", "timestamp_quality": "provider_observed",
            "request_id": "req-2",
        }
        for campo, valor in cambios.items():
            with self.subTest(campo=campo):
                s = self.snapshot()
                s[campo] = valor
                self.assertEqual(validar_auditoria_p2(s), (False, "hash_payload_invalido"))

    def test_timestamp_igual_o_despues_rechazado(self):
        for ts in ("2027-01-01T18:00:00Z", "2027-01-01T18:01:00Z"):
            s = self.snapshot()
            s["retrieved_at"] = ts
            s["payload_hash"] = hash_payload(contenido_integridad(s))
            self.assertEqual(validar_auditoria_p2(s), (False, "reloj_invalido"))

    def test_calidad_temporal_debe_coincidir(self):
        s = self.snapshot()
        s["timestamp_quality"] = "provider_observed"
        s["payload_hash"] = hash_payload(contenido_integridad(s))
        self.assertEqual(validar_auditoria_p2(s), (False, "calidad_temporal_inconsistente"))

    def test_rechaza_version_booleano(self):
        s = self.snapshot()
        s["schema_version"] = True
        self.assertEqual(validar_auditoria_p2(s), (False, "identificador_o_version_invalido"))

    def test_rechaza_familia_de_tipo_incorrecto(self):
        s = self.snapshot()
        s["family"] = []
        self.assertEqual(validar_auditoria_p2(s), (False, "tipo_campo_invalido"))

    def test_rechaza_ventana_y_estado_de_tipo_incorrecto(self):
        for campo in ("window", "status", "timestamp_quality", "payload_hash"):
            s = self.snapshot()
            s[campo] = []
            self.assertEqual(validar_auditoria_p2(s), (False, "tipo_campo_invalido"))

    def test_requiere_campos_aunque_puedan_ser_nulos(self):
        for campo in ("source_record_id", "observed_at", "request_id"):
            s = self.snapshot()
            del s[campo]
            with self.subTest(campo=campo):
                self.assertEqual(validar_auditoria_p2(s), (False, "campo_requerido_ausente"))

    def test_request_id_no_puede_ser_vacio(self):
        s = self.snapshot()
        s["request_id"] = "  "
        self.assertEqual(validar_auditoria_p2(s), (False, "solicitud_invalida"))

    def test_source_record_id_debe_ser_texto_o_nulo(self):
        for valor in ("  ", [], {}, 0):
            s = self.snapshot()
            s["source_record_id"] = valor
            with self.subTest(valor=valor):
                self.assertEqual(validar_auditoria_p2(s), (False, "registro_fuente_invalido"))

    def test_no_acepta_id_booleano(self):
        s = self.snapshot()
        s["fixture_id"] = True
        self.assertEqual(validar_auditoria_p2(s), (False, "identificador_o_version_invalido"))


if __name__ == "__main__":
    unittest.main()
