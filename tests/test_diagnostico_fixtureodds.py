import unittest
from unittest.mock import patch

import diagnostico_fixtureodds
from diagnostico_fixtureodds import consultar, resumir_stats, seleccionar_muestra


class FakeResponse:
    headers = {"X-FixtureOdds-Demo": "true", "X-RateLimit-Remaining": "91"}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return b'{"data": [{"id": "ev_1"}], "meta": {"count": 1}}'


class DiagnosticoFixtureOddsTests(unittest.TestCase):
    def test_consultar_usa_auth_demo_y_lee_respuesta(self):
        seen = {}

        def opener(request, timeout):
            seen["url"] = request.full_url
            seen["authorization"] = request.get_header("Authorization")
            seen["timeout"] = timeout
            return FakeResponse()

        payload, meta = consultar("/fixtures?family=fouls", opener=opener)
        self.assertEqual(payload["data"][0]["id"], "ev_1")
        self.assertEqual(meta, {"remaining": "91", "demo": True})
        self.assertEqual(seen["authorization"], "Bearer demo")
        self.assertIn("family=fouls", seen["url"])

    def test_muestra_prioriza_fixtures_con_mas_familias(self):
        source = {
            "fouls": [{"id": "ev_a", "families": ["fouls"]}, {"id": "ev_b"}],
            "corners": [{"id": "ev_a"}, {"id": "ev_c"}],
            "shots": [{"id": "ev_a"}],
        }
        selected = seleccionar_muestra(source, limit=2)
        self.assertEqual([item["id"] for item in selected], ["ev_a", "ev_b"])
        self.assertEqual(selected[0]["familias_detectadas"], ["fouls", "corners", "shots"])

    def test_ejecucion_completa_no_falla_y_respeta_limite_de_muestra(self):
        calls = []

        def fake_consultar(path, api_key="demo", opener=None):
            calls.append(path)
            if path.startswith("/fixtures?"):
                family = path.split("family=")[1]
                data = [{"id": "ev_1", "home": "Local", "away": "Visitante",
                         "league": "Liga X", "startsAt": "2026-12-23T18:00:00Z",
                         "families": [family], "pricedAt": "2026-12-23T17:50:00Z"}] if family == "fouls" else []
                return {"data": data}, {"remaining": "90", "demo": api_key == "demo"}
            return {"data": []}, {"remaining": "89", "demo": api_key == "demo"}

        with patch.object(diagnostico_fixtureodds, "consultar", side_effect=fake_consultar):
            result = diagnostico_fixtureodds.ejecutar("demo")

        self.assertEqual(result["modo"], "demo")
        self.assertEqual(result["fixtures_unicos_muestreados"], 1)
        self.assertEqual(result["limite_peticiones_estimado"], 7)
        self.assertEqual(len(calls), 7)
        self.assertEqual(result["resultados"][0]["fixture"]["liga"], "Liga X")
        self.assertTrue(result["resultados"][0]["demo"])

    def test_resumen_solo_cuenta_precios_abiertos_validos(self):
        data = [{
            "family": "fouls",
            "periods": [{
                "period": 0,
                "markets": [{
                    "name": "Fouls. Total",
                    "selections": [
                        {"name": "Over", "line": 22.5, "price": 1.9, "blocked": False},
                        {"name": "Under", "line": 22.5, "price": None, "blocked": False},
                        {"name": "Over", "line": 23.5, "price": 1.8, "blocked": True},
                    ],
                }],
            }],
        }]
        summary = resumir_stats(data)
        self.assertEqual(len(summary), 1)
        self.assertEqual(summary[0]["precios_abiertos"], 1)
        self.assertEqual(summary[0]["precios"][0]["cuota"], 1.9)


if __name__ == "__main__":
    unittest.main()
