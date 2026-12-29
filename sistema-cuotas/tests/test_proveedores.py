import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proveedores import seleccionar_cuotas


class TestPrioridadProveedores(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime.now(timezone.utc)

    def cuota(self, casa, valor, minutos=0):
        return {
            "fixture_id": 123,
            "mercado": "Más de 1.5 goles",
            "casa": casa,
            "cuota": valor,
            "capturada_en": (self.ahora - timedelta(minutes=minutos)).isoformat(),
        }

    def test_betano_es_principal_aunque_1xbet_pague_mas(self):
        datos = [self.cuota("1xBet", 2.10), self.cuota("Betano", 1.80)]
        elegida = seleccionar_cuotas(datos, ahora=self.ahora)
        self.assertEqual(elegida[("123", "Más de 1.5 goles")]["casa"], "Betano")

    def test_1xbet_es_respaldo_si_betano_esta_desactualizado(self):
        datos = [self.cuota("Betano", 1.80, minutos=30),
                 self.cuota("1xBet", 1.95)]
        elegida = seleccionar_cuotas(datos, ahora=self.ahora)
        self.assertEqual(elegida[("123", "Más de 1.5 goles")]["casa"], "1xBet")

    def test_1xbet_respalda_si_betano_esta_por_debajo_de_150(self):
        datos = [self.cuota("Betano", 1.30), self.cuota("1xBet", 1.70)]
        elegida = seleccionar_cuotas(datos, ahora=self.ahora)
        self.assertEqual(elegida[("123", "Más de 1.5 goles")]["casa"], "1xBet")
        self.assertEqual(elegida[("123", "Más de 1.5 goles")]["cuota"], 1.70)

    def test_rechaza_cuota_inferior_a_150_si_no_hay_respaldo(self):
        self.assertEqual(
            seleccionar_cuotas([self.cuota("Betano", 1.49)], ahora=self.ahora),
            {},
        )

    def test_acepta_cuota_exacta_de_150(self):
        elegida = seleccionar_cuotas([self.cuota("Betano", 1.50)], ahora=self.ahora)
        self.assertEqual(elegida[("123", "Más de 1.5 goles")]["cuota"], 1.50)

    def test_rechaza_captura_sin_zona_horaria(self):
        dato = self.cuota("Betano", 1.80)
        dato["capturada_en"] = "2026-12-28T12:00:00"
        self.assertEqual(seleccionar_cuotas([dato], ahora=self.ahora), {})

    def test_rechaza_cuota_invalida_y_proveedor_no_autorizado(self):
        datos = [self.cuota("Betano", "NaN"),
                 self.cuota("Bet365", 2.20)]
        self.assertEqual(seleccionar_cuotas(datos, ahora=self.ahora), {})

    def test_captura_futura_fuera_de_tolerancia(self):
        dato = self.cuota("Betano", 1.80)
        dato["capturada_en"] = (self.ahora + timedelta(minutes=5)).isoformat()
        self.assertEqual(seleccionar_cuotas([dato], ahora=self.ahora), {})


if __name__ == "__main__":
    unittest.main()
