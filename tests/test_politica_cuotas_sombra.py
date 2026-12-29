import unittest
from datetime import datetime, timezone, timedelta

import politica_cuotas_sombra as politica


class PoliticaCuotasSombraTests(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
        self.base = {
            "fixture_id": 100,
            "fecha": (self.ahora + timedelta(hours=3)).isoformat(),
            "mercado": "Más de 1.5 goles",
            "cuota": 1.75,
            "estado_cuota": "confirmada",
            "cuota_capturada_en": (self.ahora - timedelta(minutes=4)).isoformat(),
            "probabilidad": 75,
            "probabilidad_validada": True,
            "confianza_modelo": "Alta",
            "casa": "1xBet",
            "bookmaker_id": 11,
        }

    def evaluar(self, **cambios):
        return politica.evaluar_oportunidad(
            {**self.base, **cambios}, ahora=self.ahora
        )

    def test_clasifica_tres_bandas_y_no_define_techo(self):
        self.assertEqual(politica.clasificar_cuota(1.29), "SOLO_REGISTRO")
        self.assertEqual(politica.clasificar_cuota(1.30), "SECUNDARIA")
        self.assertEqual(politica.clasificar_cuota(1.49), "SECUNDARIA")
        self.assertEqual(politica.clasificar_cuota(1.50), "PREFERENTE")
        self.assertEqual(politica.clasificar_cuota(8.75), "PREFERENTE")

    def test_cuota_baja_se_registra_pero_no_es_publicable(self):
        r = self.evaluar(cuota=1.29, probabilidad=90)
        self.assertEqual(r["estado"], "REGISTRADA_NO_PUBLICABLE")

    def test_cuota_secundaria_no_se_convierte_en_combo(self):
        r = self.evaluar(cuota=1.40, probabilidad=80)
        self.assertEqual(r["estado"], "SECUNDARIA_NO_COMBINABLE")

    def test_cuota_preferente_pasa_si_ev_es_suficiente(self):
        r = self.evaluar(cuota=1.75, probabilidad=65)
        self.assertEqual(r["estado"], "PREFERENTE_APTA")
        self.assertGreaterEqual(r["valor_esperado_pct"], 3)

    def test_rechaza_proveedor_no_autorizado(self):
        self.assertEqual(self.evaluar(casa="Bet365", bookmaker_id=3)["motivo"],
                         "PROVEEDOR_NO_ADMITIDO")

    def test_rechaza_cuota_no_confirmada(self):
        self.assertEqual(self.evaluar(estado_cuota="guardada")["motivo"],
                         "CUOTA_NO_CONFIRMADA")

    def test_rechaza_cuota_vencida(self):
        r = self.evaluar(cuota_capturada_en=(self.ahora - timedelta(minutes=11)).isoformat())
        self.assertEqual(r["motivo"], "CUOTA_VENCIDA_O_FUTURA")

    def test_rechaza_probabilidad_no_validada(self):
        self.assertEqual(self.evaluar(probabilidad_validada=False)["motivo"],
                         "PROBABILIDAD_NO_VALIDADA")

    def test_rechaza_ev_insuficiente(self):
        self.assertEqual(self.evaluar(cuota=1.50, probabilidad=65)["motivo"],
                         "VALOR_ESPERADO_INSUFICIENTE")

    def test_rechaza_partido_iniciado(self):
        self.assertEqual(self.evaluar(fecha=(self.ahora - timedelta(minutes=1)).isoformat())["motivo"],
                         "PARTIDO_NO_PREPARTIDO")

    def test_combo_solo_con_tres_partidos_distintos_y_misma_casa(self):
        items = []
        for fixture in (1, 2, 3):
            items.append({
                "estado": "PREFERENTE_APTA", "fixture_id": str(fixture),
                "cuota": 1.60, "probabilidad": 75, "valor_esperado_pct": 20,
                "casa": "1xBet", "bookmaker_id": "11",
            })
        combos = politica.construir_combos_sombra(items)
        self.assertEqual(len(combos), 1)
        self.assertEqual(len(combos[0]["selecciones"]), 3)
        self.assertAlmostEqual(combos[0]["cuota_total"], 4.096)

    def test_limite_cero_no_genera_combos(self):
        items = [{"estado": "PREFERENTE_APTA", "fixture_id": str(i),
                  "cuota": 1.7, "casa": "1xBet", "bookmaker_id": "11"}
                 for i in (1, 2, 3)]
        self.assertEqual(politica.construir_combos_sombra(items, max_combos=0), [])

    def test_no_combo_con_dos_partidos(self):
        items = [{"estado": "PREFERENTE_APTA", "fixture_id": str(i),
                  "cuota": 1.7, "casa": "1xBet", "bookmaker_id": "11"}
                 for i in (1, 2)]
        self.assertEqual(politica.construir_combos_sombra(items), [])

    def test_no_mezcla_bookmakers(self):
        items = [{"estado": "PREFERENTE_APTA", "fixture_id": str(i),
                  "cuota": 1.7, "casa": "1xBet" if i < 3 else "Betano",
                  "bookmaker_id": "11" if i < 3 else "32"}
                 for i in (1, 2, 3)]
        self.assertEqual(politica.construir_combos_sombra(items), [])

    def test_nan_infinito_y_cuota_invalida_se_rechazan(self):
        for value in (float("nan"), float("inf"), 1.0, None, "no-numero"):
            self.assertEqual(politica.clasificar_cuota(value), "INVALIDA")


if __name__ == "__main__":
    unittest.main()
