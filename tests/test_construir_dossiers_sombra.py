import unittest
from datetime import datetime, timezone

from construir_dossiers_sombra import construir_dossier_sombra


class DossierSombraTests(unittest.TestCase):
    def setUp(self):
        self.fixture = {
            "id": 900, "local_id": 10, "visitante_id": 20,
            "local": "Local", "visitante": "Visitante",
            "competicion": "Liga", "inicio": "2026-12-30T20:00:00Z",
            "capturado_en": "2026-12-28T12:00:00Z",
        }
        self.historico = {"partidos": [
            {
                "fixture_id": 1, "fecha": "2026-12-20T18:00:00Z",
                "capturado_en": "2026-12-20T20:00:00Z", "estado": "FT",
                "local_id": 10, "local": "Local", "visitante_id": 11,
                "visitante": "Rival", "estadisticas": {
                    "local": {"corners": 5, "amarillas": 2, "faltas": 9,
                              "tiros_totales": 12, "tiros_arco": 4},
                    "visitante": {"corners": 3, "amarillas": 1, "faltas": 8,
                                  "tiros_totales": 8, "tiros_arco": 2},
                },
            },
            {
                "fixture_id": 2, "fecha": "2026-12-31T18:00:00Z",
                "capturado_en": "2026-12-31T20:00:00Z", "estado": "FT",
                "local_id": 10, "local": "Local", "visitante_id": 12,
                "visitante": "Futuro", "estadisticas": {
                    "local": {"corners": 99}, "visitante": {},
                },
            },
        ]}
        self.players = {"fixtures": {}}
        self.now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)

    def test_usa_solo_historial_capturado_antes_del_inicio(self):
        dossier = construir_dossier_sombra(
            self.fixture, self.historico, self.players, self.now
        )
        local = dossier["secciones"]["equipos"]["dato"]["historial_local"]
        self.assertEqual([row["fixture_id"] for row in local], [1])
        self.assertEqual(dossier["modo"], "sombra_solo_lectura")
        self.assertFalse(dossier["decision_automatica_habilitada"])

    def test_no_convierte_faltantes_en_cero_ni_inventa_cuotas(self):
        dossier = construir_dossier_sombra(
            self.fixture, {"partidos": []}, self.players, self.now
        )
        self.assertEqual(dossier["secciones"]["corners"]["estado"], "sin_datos")
        self.assertIsNone(dossier["secciones"]["corners"]["dato"])
        self.assertEqual(dossier["secciones"]["cuotas"]["estado"], "no_consultado")
        self.assertFalse(dossier["calidad"]["apto_para_decision_automatica"])

    def test_excluye_captura_de_jugadores_posterior_al_partido(self):
        players = {"fixtures": {"900": {
            "alineacion": {"estado": "disponible", "datos": [{"titular": "X"}]},
            "alineacion_consultada_en": "2026-12-30T21:00:00Z",
        }}}
        dossier = construir_dossier_sombra(
            self.fixture, self.historico, players, self.now
        )
        self.assertEqual(dossier["secciones"]["alineaciones"]["estado"], "invalido")
        self.assertIsNone(dossier["secciones"]["alineaciones"]["dato"])


    def test_excluye_capturas_posteriores_al_momento_de_generacion(self):
        historico = {"partidos": [{
            "fixture_id": 3, "fecha": "2026-12-20T18:00:00Z",
            "capturado_en": "2026-12-30T19:00:00Z", "estado": "FT",
            "local_id": 10, "local": "Local", "visitante_id": 11,
            "visitante": "Rival", "estadisticas": {
                "local": {"corners": 5}, "visitante": {"corners": 3},
            },
        }]}
        dossier = construir_dossier_sombra(
            self.fixture, historico, self.players, self.now
        )
        local = dossier["secciones"]["equipos"]["dato"]["historial_local"]
        self.assertEqual(local, [])

    def test_consulta_sin_datos_futura_no_se_presenta_como_consultada(self):
        players = {"fixtures": {"900": {
            "bajas": {"estado": "sin_datos", "datos": []},
            "bajas_consultadas_en": "2026-12-30T19:00:00Z",
        }}}
        dossier = construir_dossier_sombra(
            self.fixture, self.historico, players, self.now
        )
        self.assertEqual(dossier["secciones"]["bajas"]["estado"], "invalido")
        self.assertIsNone(dossier["secciones"]["bajas"]["dato"])


    def test_reconoce_claves_reales_del_historico(self):
        dossier = construir_dossier_sombra(
            self.fixture, self.historico, self.players, self.now
        )
        for section in ("corners", "tarjetas", "faltas", "tiros"):
            self.assertEqual(dossier["secciones"][section]["estado"], "disponible")
        local = dossier["secciones"]["tiros"]["dato"]["local"][0]["estadisticas"]
        self.assertEqual(local["tiros_totales"], 12)
        self.assertEqual(local["tiros_arco"], 4)

    def test_rechaza_generacion_despues_del_inicio(self):
        after_kickoff = datetime(2026, 12, 30, 21, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            construir_dossier_sombra(
                self.fixture, self.historico, self.players, after_kickoff
            )

    def test_no_inventa_captura_del_fixture(self):
        fixture = dict(self.fixture)
        fixture.pop("capturado_en")
        dossier = construir_dossier_sombra(
            fixture, self.historico, self.players, self.now
        )
        self.assertEqual(dossier["secciones"]["equipos"]["estado"], "invalido")
        self.assertIsNone(dossier["secciones"]["equipos"]["dato"])

    def test_tolera_bloques_de_jugadores_mal_formados(self):
        players = {"fixtures": {"900": {"alineacion": "dato-corrupto", "bajas": []}}}
        dossier = construir_dossier_sombra(
            self.fixture, self.historico, players, self.now
        )
        self.assertEqual(dossier["secciones"]["alineaciones"]["estado"], "no_consultado")
        self.assertEqual(dossier["secciones"]["bajas"]["estado"], "no_consultado")

    def test_rechaza_inicio_invalido(self):
        with self.assertRaises(ValueError):
            construir_dossier_sombra(
                {"id": 1}, self.historico, self.players, self.now
            )


if __name__ == "__main__":
    unittest.main()
