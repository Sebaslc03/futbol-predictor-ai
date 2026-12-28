import unittest
from validar_contrato_p2 import validar

class ContratoP2(unittest.TestCase):
    def snapshot(self, **kw):
        s = dict(kickoff_at="2027-01-01T18:00:00Z", retrieved_at="2027-01-01T17:00:00Z", observed_at=None, timestamp_quality="retrieval_only", status="available", values={"home": 0, "away": 0})
        s.update(kw)
        return s

    def test_cero_real(self):
        self.assertEqual(validar(self.snapshot()), (True, "valido_prepartido"))

    def test_igual_y_posterior(self):
        for t in ("2027-01-01T18:00:00Z", "2027-01-01T18:01:00Z"):
            self.assertEqual(validar(self.snapshot(retrieved_at=t))[1], "captura_no_prepartido")

    def test_sin_zona(self):
        self.assertEqual(validar(self.snapshot(retrieved_at="2027-01-01T17:00:00"))[1], "timestamp_invalido")

    def test_dos_relojes(self):
        s = self.snapshot(observed_at="2027-01-01T16:00:00Z", timestamp_quality="provider_observed")
        self.assertTrue(validar(s)[0])
        self.assertEqual(validar(self.snapshot(observed_at="2027-01-01T17:01:00Z", timestamp_quality="provider_observed"))[1], "observacion_invalida")
        self.assertEqual(validar(self.snapshot(timestamp_quality="provider_observed"))[1], "calidad_temporal_invalida")

    def test_estados(self):
        for estado in ("partial", "empty", "not_queried", "error", "invalid"):
            self.assertEqual(validar(self.snapshot(status=estado, values=None))[1], "estado_no_utilizable:" + estado)

    def test_ausencia_no_es_cero(self):
        for valores in (None, {}, {"home": 0}, {"home": None, "away": 0}, {"home": True, "away": 0}, {"home": float("nan"), "away": 0}):
            self.assertEqual(validar(self.snapshot(values=valores))[1], "valores_incompletos")

    def test_zona_equivalente(self):
        self.assertTrue(validar(self.snapshot(retrieved_at="2027-01-01T11:59:59-06:00"))[0])

if __name__ == "__main__":
    unittest.main()
