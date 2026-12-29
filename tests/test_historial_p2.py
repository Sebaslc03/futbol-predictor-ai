import unittest
from auditoria_p2 import hash_payload, contenido_integridad
from historial_p2 import evaluar_historial_p2


class HistorialP2Tests(unittest.TestCase):
    def objetivo(self):
        return dict(fixture_id=100, home_team_id=1, away_team_id=2, league_id=10, family="corners", kickoff_at="2026-01-10T00:00:00Z")

    def registro(self, fid, home=3, away=4, liga=10, **cambios):
        a = dict(fixture_id=fid, home_team_id=home, away_team_id=away, league_id=liga,
                 family="corners", status="available", values=dict(home=0, away=1),
                 kickoff_at="2026-01-01T00:00:00Z", finished_at="2026-01-01T02:00:00Z",
                 retrieved_at="2026-01-02T00:00:00Z", source="synthetic",
                 source_record_id=f"record-{fid}", request_id=f"request-{fid}",
                 payload={"provider_fixture": fid}, observed_at=None,
                 timestamp_quality="retrieval_only", payload_hash="")
        a.update(cambios)
        a["payload_hash"] = hash_payload(contenido_integridad(a))
        return a

    def base(self):
        return [self.registro(i, home=1 if i <= 3 else 3, away=2 if 4 <= i <= 6 else 4) for i in range(1, 9)]

    def test_338(self):
        self.assertEqual(evaluar_historial_p2(self.objetivo(), self.base()), (True, dict(local=3, visitante=3, referencia=8)))

    def test_duplicado_equivalente_con_orden_distinto_no_bloquea(self):
        b = self.base()
        duplicado = dict(b[0])
        duplicado["values"] = {"away": 1, "home": 0}
        duplicado["payload_hash"] = hash_payload(contenido_integridad(duplicado))
        ok, conteos = evaluar_historial_p2(self.objetivo(), b + [duplicado])
        self.assertTrue(ok)
        self.assertEqual(conteos["referencia"], 8)

    def test_duplicados_no_inflan(self):
        b = self.base()
        ok, conteos = evaluar_historial_p2(self.objetivo(), b + b)
        self.assertTrue(ok)
        self.assertEqual(conteos["referencia"], 8)

    def test_rol_y_competicion(self):
        b = [self.registro(i, home=2, away=1, liga=20) for i in range(1, 9)]
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos, dict(local=0, visitante=0, referencia=0))

    def test_equipo_local_incorrecto_no_aporta_muestra_local(self):
        b = [self.registro(i, home=9 if i <= 3 else 3, away=2 if 4 <= i <= 6 else 4) for i in range(1, 9)]
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos, dict(local=0, visitante=3, referencia=8))

    def test_competicion_incorrecta_no_aporta_referencia(self):
        b = [self.registro(i, home=1 if i <= 3 else 3, away=2 if 4 <= i <= 6 else 4, liga=20) for i in range(1, 9)]
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos, dict(local=3, visitante=3, referencia=0))

    def test_objetivo_y_tardio_excluidos(self):
        b = self.base()[:7] + [self.registro(100), self.registro(8, retrieved_at="2026-01-10T00:00:00Z")]
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos["referencia"], 7)

    def test_recuperacion_antes_de_finalizar_se_excluye(self):
        b = self.base()
        b[0]["retrieved_at"] = "2026-01-01T01:00:00Z"
        b[0]["payload_hash"] = hash_payload(contenido_integridad(b[0]))
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos["referencia"], 7)

    def test_conflicto_duplicado_bloquea(self):
        b = self.base() + [self.registro(1, home=5)]
        self.assertEqual(evaluar_historial_p2(self.objetivo(), b), (False, "fixture_duplicado_conflictivo"))

    def test_duplicado_no_disponible_en_conflicto_tambien_bloquea(self):
        b = self.base()
        b.append(self.registro(1, status="error"))
        self.assertEqual(evaluar_historial_p2(self.objetivo(), b), (False, "fixture_duplicado_conflictivo"))

    def test_familia_no_textual_bloquea_sin_excepcion(self):
        for familia in (None, {}, [], 1, True):
            with self.subTest(familia=familia):
                objetivo = self.objetivo()
                objetivo["family"] = familia
                self.assertEqual(evaluar_historial_p2(objetivo, self.base()), (False, "objetivo_invalido"))

    def test_sin_procedencia_no_cuenta(self):
        for campo in ("source", "request_id", "payload", "payload_hash"):
            with self.subTest(campo=campo):
                b = self.base()
                del b[0][campo]
                ok, conteos = evaluar_historial_p2(self.objetivo(), b)
                self.assertFalse(ok)
                self.assertEqual(conteos["referencia"], 7)

    def test_valor_historico_modificado_sin_actualizar_hash_no_cuenta(self):
        b = self.base()
        b[0]["values"]["home"] = 99
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos["referencia"], 7)

    def test_metadato_historico_modificado_sin_actualizar_hash_no_cuenta(self):
        b = self.base()
        b[0]["source"] = "forged-source"
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos["referencia"], 7)


    def test_source_record_id_debe_existir_aunque_pueda_ser_null(self):
        b = self.base()
        del b[0]["source_record_id"]
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos["referencia"], 7)

    def test_source_record_id_null_explicito_es_admisible(self):
        b = self.base()
        b[0]["source_record_id"] = None
        b[0]["payload_hash"] = hash_payload(contenido_integridad(b[0]))
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertTrue(ok)
        self.assertEqual(conteos["referencia"], 8)

    def test_payload_no_diccionario_no_cuenta(self):
        b = self.base()
        b[0]["payload"] = ["respuesta", "no", "estructurada"]
        b[0]["payload_hash"] = hash_payload(contenido_integridad(b[0]))
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos["referencia"], 7)

    def test_calidad_temporal_desconocida_no_cuenta(self):
        b = self.base()
        b[0]["timestamp_quality"] = "inventada"
        b[0]["payload_hash"] = hash_payload(contenido_integridad(b[0]))
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos["referencia"], 7)

    def test_finalizacion_posterior_a_recepcion_no_cuenta(self):
        b = self.base()
        b[0]["finished_at"] = "2026-01-03T00:00:00Z"
        b[0]["payload_hash"] = hash_payload(contenido_integridad(b[0]))
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos["referencia"], 7)

    def test_observacion_fuera_del_intervalo_no_cuenta(self):
        b = self.base()
        b[0]["observed_at"] = "2026-01-01T01:00:00Z"
        b[0]["timestamp_quality"] = "provider_observed"
        b[0]["payload_hash"] = hash_payload(contenido_integridad(b[0]))
        ok, conteos = evaluar_historial_p2(self.objetivo(), b)
        self.assertFalse(ok)
        self.assertEqual(conteos["referencia"], 7)


if __name__ == "__main__":
    unittest.main()
