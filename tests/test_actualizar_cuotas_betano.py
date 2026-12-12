import unittest
from datetime import datetime, timedelta, timezone

import actualizar_cuotas_betano as cuotas


class PruebasLoteCuotasBetano(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)

    def oportunidad(self, fixture_id, horas=2, mercado="Menos de 3.5 goles", validada=True, prob=70):
        return {
            "fixture_id": fixture_id,
            "fecha": (self.ahora + timedelta(hours=horas)).isoformat(),
            "local": f"Local {fixture_id}",
            "visitante": f"Visitante {fixture_id}",
            "mercado": mercado,
            "probabilidad": prob,
            "probabilidad_validada": validada,
        }

    def test_solo_incluye_predicciones_validadas_y_cotizables_en_36_horas(self):
        oportunidades = [
            self.oportunidad(1),
            self.oportunidad(2, validada=False),
            self.oportunidad(3, horas=40),
            self.oportunidad(4, mercado="Menos de 2.5 tarjetas rojas"),
            self.oportunidad(5, prob=64.9),
        ]
        fixtures = cuotas.construir_fixtures_candidatos(oportunidades, self.ahora)
        self.assertEqual(list(fixtures), ["1"])
        self.assertEqual(fixtures["1"]["mercados_solicitados"], ["Menos de 3.5 goles"])

    def test_agrupa_varios_mercados_del_mismo_fixture(self):
        oportunidades = [
            self.oportunidad(10, mercado="Menos de 3.5 goles"),
            self.oportunidad(10, mercado="Más de 2.5 goles"),
        ]
        fixtures = cuotas.construir_fixtures_candidatos(oportunidades, self.ahora)
        self.assertEqual(len(fixtures), 1)
        self.assertEqual(
            set(fixtures["10"]["mercados_solicitados"]),
            {"Menos de 3.5 goles", "Más de 2.5 goles"},
        )

    def test_el_lote_prioriza_fixtures_sin_snapshot(self):
        fixtures = {
            str(i): {
                "fixture_id": i,
                "fecha": (self.ahora + timedelta(hours=i)).isoformat(),
                "mercados_solicitados": ["Menos de 3.5 goles"],
            }
            for i in range(1, 5)
        }
        anteriores = {}
        for i in (1, 2):
            anteriores[str(i)] = {
                "cuotas": {
                    "Menos de 3.5 goles": {
                        "estado": "confirmada",
                        "cuota": 1.8,
                        "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat(),
                    }
                }
            }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, anteriores, self.ahora, limite=2)
        self.assertEqual(list(lote), ["3", "4"])

    def test_el_lote_refresca_primero_el_snapshot_mas_antiguo(self):
        fixtures = {
            str(i): {
                "fixture_id": i,
                "fecha": (self.ahora + timedelta(hours=i)).isoformat(),
                "mercados_solicitados": ["Menos de 3.5 goles"],
            }
            for i in range(1, 4)
        }
        anteriores = {}
        for i, minutos in ((1, 50), (2, 30), (3, 5)):
            anteriores[str(i)] = {
                "cuotas": {
                    "Menos de 3.5 goles": {
                        "estado": "confirmada",
                        "cuota": 1.8,
                        "confirmada_en": (self.ahora - timedelta(minutes=minutos)).isoformat(),
                    }
                }
            }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, anteriores, self.ahora, limite=1)
        self.assertEqual(list(lote), ["1"])

    def test_si_un_mercado_solicitado_no_tiene_cuota_se_reconsulta(self):
        meta = {
            "mercados_solicitados": ["Menos de 3.5 goles", "Más de 2.5 goles"]
        }
        anterior = {
            "cuotas": {
                "Menos de 3.5 goles": {
                    "estado": "confirmada",
                    "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat(),
                }
            }
        }
        self.assertTrue(cuotas.fixture_necesita_actualizacion(meta, anterior, self.ahora))

    def test_snapshot_reciente_no_se_consulta_de_nuevo(self):
        meta = {"mercados_solicitados": ["Menos de 3.5 goles"]}
        anterior = {
            "cuotas": {
                "Menos de 3.5 goles": {
                    "estado": "confirmada",
                    "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat(),
                }
            }
        }
        self.assertFalse(cuotas.fixture_necesita_actualizacion(meta, anterior, self.ahora))


if __name__ == "__main__":
    unittest.main()
