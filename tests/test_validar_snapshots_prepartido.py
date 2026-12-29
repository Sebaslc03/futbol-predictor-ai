import unittest

from validar_snapshots_prepartido import validar_snapshot, validar_lote


class ValidarSnapshotsPrepartidoTests(unittest.TestCase):
    def snapshot(self, **updates):
        value = {
            "schema_version": 1,
            "fixture_id": 77,
            "fixture_kickoff_utc": "2027-01-10T20:00:00Z",
            "captured_at_utc": "2027-01-10T19:50:00Z",
            "source_observed_at_utc": "2027-01-10T19:49:30Z",
            "source": "api_football",
            "data_type": "team_statistics",
            "status": "available",
            "payload": {"home": {"corners": 4}, "away": {"corners": 5}},
        }
        value.update(updates)
        return value

    def test_acepta_captura_prepartido(self):
        self.assertEqual(validar_snapshot(self.snapshot(), 77), (True, "valido_prepartido"))

    def test_rechaza_captura_igual_al_kickoff(self):
        value = self.snapshot(captured_at_utc="2027-01-10T20:00:00+00:00")
        self.assertEqual(validar_snapshot(value, 77)[1], "captura_igual_o_posterior_al_kickoff")

    def test_rechaza_captura_posterior(self):
        value = self.snapshot(captured_at_utc="2027-01-10T20:01:00Z")
        self.assertEqual(validar_snapshot(value, 77)[1], "captura_igual_o_posterior_al_kickoff")

    def test_rechaza_timestamp_ausente_invalido_o_sin_zona(self):
        for value in (None, "fecha-mala", "2027-01-10T19:50:00"):
            with self.subTest(value=value):
                item = self.snapshot(captured_at_utc=value)
                self.assertFalse(validar_snapshot(item, 77)[0])

    def test_compara_zonas_horarias_equivalentes_en_utc(self):
        item = self.snapshot(
            fixture_kickoff_utc="2027-01-10T15:00:00-05:00",
            captured_at_utc="2027-01-10T14:50:00-05:00",
            source_observed_at_utc="2027-01-10T19:49:00Z",
        )
        self.assertTrue(validar_snapshot(item, 77)[0])

    def test_rechaza_fixture_distinto(self):
        self.assertEqual(validar_snapshot(self.snapshot(), 78)[1], "fixture_no_coincide")

    def test_rechaza_observacion_de_fuente_posterior_a_captura(self):
        item = self.snapshot(source_observed_at_utc="2027-01-10T19:51:00Z")
        self.assertEqual(validar_snapshot(item, 77)[1], "fuente_observada_despues_de_captura")

    def test_rechaza_payload_vacio_y_estados_no_disponibles(self):
        self.assertEqual(validar_snapshot(self.snapshot(payload={}), 77)[1], "payload_vacio_o_no_estructurado")
        self.assertEqual(
            validar_snapshot(self.snapshot(status="no_data", payload=None), 77)[1],
            "estado_no_utilizable:no_data",
        )

    def test_rechaza_payloads_no_estructurados(self):
        for payload in (None, "", "   ", True, False, 0, 4.5, b"datos"):
            with self.subTest(payload=payload):
                self.assertEqual(
                    validar_snapshot(self.snapshot(payload=payload), 77),
                    (False, "payload_vacio_o_no_estructurado"),
                )

    def test_acepta_lista_o_mapeo_no_vacio(self):
        self.assertTrue(validar_snapshot(self.snapshot(payload=[{"corners": 4}]), 77)[0])
        self.assertTrue(validar_snapshot(self.snapshot(payload={"home": [4]}), 77)[0])

    def test_rechaza_estado_con_tipo_no_valido_sin_lanzar_error(self):
        for value in (None, [], {}, 7):
            with self.subTest(value=value):
                self.assertEqual(
                    validar_snapshot(self.snapshot(status=value), 77),
                    (False, "estado_no_reconocido"),
                )

    def test_rechaza_version_boolean_como_version_1(self):
        self.assertEqual(
            validar_snapshot(self.snapshot(schema_version=True), 77),
            (False, "version_esquema_no_soportada"),
        )

    def test_rechaza_campos_obligatorios_ausentes(self):
        item = self.snapshot()
        item.pop("source")
        self.assertTrue(validar_snapshot(item, 77)[1].startswith("campos_obligatorios_ausentes:"))

    def test_lote_reporta_metricas_y_no_habilita_decision(self):
        result = validar_lote([self.snapshot(), self.snapshot(captured_at_utc="2027-01-10T20:00:00Z")], 77)
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["validos_prepartido"], 1)
        self.assertEqual(result["rechazados"], 1)
        self.assertFalse(result["decision_automatica_habilitada"])


if __name__ == "__main__":
    unittest.main()
