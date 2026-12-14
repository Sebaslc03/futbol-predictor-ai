import unittest
from datetime import date, timedelta

from descargar_partidos import fechas_consulta


class PruebasFechasFixtures(unittest.TestCase):
    def test_descarga_ayer_y_siete_dias_futuros(self):
        hoy = date(2026, 12, 13)
        fechas = fechas_consulta(hoy)
        self.assertEqual(len(fechas), 9)
        self.assertEqual(fechas[0], hoy - timedelta(days=1))
        self.assertEqual(fechas[-1], hoy + timedelta(days=7))

    def test_limita_horizonte_configurable(self):
        hoy = date(2026, 12, 13)
        fechas = fechas_consulta(hoy, dias_futuros=30, dias_pasados=0)
        self.assertEqual(len(fechas), 15)
        self.assertEqual(fechas[0], hoy)
        self.assertEqual(fechas[-1], hoy + timedelta(days=14))


if __name__ == "__main__":
    unittest.main()
