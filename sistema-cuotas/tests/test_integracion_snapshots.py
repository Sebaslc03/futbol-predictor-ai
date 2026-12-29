import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from integrar_snapshots import integrar_snapshots


class TestIntegracionSnapshots(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime.now(timezone.utc)

    def snapshot(self, casa, bookmaker_id, cuota, minutos=0, estado="confirmada"):
        sello = (self.ahora - timedelta(minutes=minutos)).isoformat()
        return {
            "casa": casa,
            "bookmaker_id": bookmaker_id,
            "partidos": {
                "9001": {
                    "fixture_id": 9001,
                    "fecha": "2027-01-02T18:00:00+00:00",
                    "local": "Equipo A",
                    "visitante": "Equipo B",
                    "cuotas": {
                        "Más de 1.5 goles": {
                            "cuota": cuota,
                            "estado": estado,
                            "confirmada_en": sello,
                            "bookmaker_id": bookmaker_id,
                            "fixture_id": 9001,
                        }
                    },
                }
            },
        }

    def elegir(self, betano, uno_x_bet):
        return integrar_snapshots(betano, uno_x_bet, ahora=self.ahora)

    def test_betano_gana_aunque_1xbet_tenga_cuota_mayor(self):
        resultado = self.elegir(
            self.snapshot("Betano", 32, 1.80),
            self.snapshot("1xBet", 11, 2.10),
        )
        elegida = resultado["partidos"]["9001"]["cuotas"]["Más de 1.5 goles"]
        self.assertEqual(elegida["casa"], "Betano")
        self.assertEqual(elegida["cuota"], 1.80)

    def test_1xbet_respalda_si_betano_esta_viejo(self):
        resultado = self.elegir(
            self.snapshot("Betano", 32, 1.80, minutos=25),
            self.snapshot("1xBet", 11, 1.95),
        )
        elegida = resultado["partidos"]["9001"]["cuotas"]["Más de 1.5 goles"]
        self.assertEqual(elegida["casa"], "1xBet")

    def test_no_usa_cuotas_caducadas_o_no_confirmadas(self):
        resultado = self.elegir(
            self.snapshot("Betano", 32, 1.80, estado="caducada"),
            self.snapshot("1xBet", 11, 1.95, estado="sin_reconfirmar"),
        )
        self.assertEqual(resultado["estado"], "sin_cuotas_vigentes")
        self.assertEqual(resultado["total_cuotas_seleccionadas"], 0)

    def test_rechaza_ids_de_casa_incorrectos(self):
        resultado = self.elegir(
            self.snapshot("Betano", 99, 1.80),
            self.snapshot("1xBet", 88, 1.95),
        )
        self.assertEqual(resultado["total_cuotas_seleccionadas"], 0)

    def test_1xbet_respalda_si_betano_no_alcanza_cuota_minima(self):
        resultado = self.elegir(
            self.snapshot("Betano", 32, 1.30),
            self.snapshot("1xBet", 11, 1.70),
        )
        elegida = resultado["partidos"]["9001"]["cuotas"]["Más de 1.5 goles"]
        self.assertEqual(elegida["casa"], "1xBet")
        self.assertEqual(elegida["cuota"], 1.70)

    def test_sin_respaldo_no_publica_cuota_inferior_a_150(self):
        resultado = self.elegir(
            self.snapshot("Betano", 32, 1.49),
            self.snapshot("1xBet", 11, 1.30),
        )
        self.assertEqual(resultado["estado"], "sin_cuotas_vigentes")
        self.assertEqual(resultado["total_cuotas_seleccionadas"], 0)

    def test_no_modifica_archivos_fuente(self):
        # La integración recibe estructuras y solo devuelve un resultado nuevo.
        betano = self.snapshot("Betano", 32, 1.80)
        uno_x_bet = self.snapshot("1xBet", 11, 1.95)
        original_betano = repr(betano)
        original_1xbet = repr(uno_x_bet)
        self.elegir(betano, uno_x_bet)
        self.assertEqual(repr(betano), original_betano)
        self.assertEqual(repr(uno_x_bet), original_1xbet)


if __name__ == "__main__":
    unittest.main()
