import unittest
from adaptador_reloj_p2 import reloj_p2


class RelojP2Tests(unittest.TestCase):
    def caso(self, retrieved="2027-01-10T19:59:59Z", observed=None):
        return {"kickoff_at": "2027-01-10T20:00:00Z",
                "retrieved_at": retrieved, "observed_at": observed}

    def test_un_segundo_antes(self):
        self.assertEqual(reloj_p2(self.caso()), ("retrieval_only", "prepartido"))

    def test_igualdad_y_posterior(self):
        for value in ("2027-01-10T20:00:00Z", "2027-01-10T20:00:01Z"):
            with self.subTest(value=value):
                self.assertEqual(reloj_p2(self.caso(value)), ("invalid", "no_prepartido"))

    def test_zona_ausente(self):
        self.assertEqual(reloj_p2(self.caso("2027-01-10T19:59:59"))[0], "invalid")

    def test_observacion_posterior(self):
        self.assertEqual(reloj_p2(self.caso(observed="2027-01-10T20:00:00Z")),
                         ("invalid", "observacion_posterior_recuperacion"))

    def test_zona_equivalente(self):
        self.assertEqual(reloj_p2(self.caso("2027-01-10T14:59:59-05:00",
                                           "2027-01-10T19:59:58Z")),
                         ("provider_observed", "prepartido"))

    def test_observacion_invalida(self):
        self.assertEqual(reloj_p2(self.caso(observed=""))[0], "invalid")


if __name__ == "__main__":
    unittest.main()
