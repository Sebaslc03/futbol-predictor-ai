import unittest
from datetime import datetime, timedelta, timezone

import backtest_historico


class BacktestCronologicoTests(unittest.TestCase):
    def crear_partido(self, fixture_id, fecha, local_id, visitante_id, gl=1, gv=0):
        return {
            "fixture_id": fixture_id,
            "fecha": fecha.isoformat(),
            "liga_id": 10,
            "local_id": local_id,
            "visitante_id": visitante_id,
            "local": f"Equipo {local_id}",
            "visitante": f"Equipo {visitante_id}",
            "goles_local": gl,
            "goles_visitante": gv,
        }

    def historial_base(self):
        inicio = datetime(2025, 1, 1, tzinfo=timezone.utc)
        partidos = []
        # Cuatro partidos previos de A como local.
        for i in range(4):
            partidos.append(self.crear_partido(i + 1, inicio + timedelta(days=i),
                                               1, 100 + i, 2, 0))
        # Cuatro partidos previos de B como visitante.
        for i in range(4):
            partidos.append(self.crear_partido(i + 5, inicio + timedelta(days=4 + i),
                                               200 + i, 2, 0, 1))
        return partidos, inicio + timedelta(days=8)

    def test_usa_solo_muestras_anteriores_y_genera_mercados(self):
        partidos, fecha_objetivo = self.historial_base()
        partidos.append(self.crear_partido(999, fecha_objetivo, 1, 2, 2, 1))

        resultado = backtest_historico.ejecutar_backtest(partidos)
        objetivo = next(r for r in resultado["registros"] if r["fixture_id"] == 999)

        self.assertEqual(objetivo["muestras_previas"], {
            "local": 4, "visitante": 4, "referencia": 8
        })
        self.assertEqual(set(objetivo["probabilidades"]), set(backtest_historico.MERCADOS))
        self.assertTrue(objetivo["resultados"]["Más de 2.5 goles"])

    def test_no_usa_otro_partido_de_la_misma_fecha(self):
        partidos, fecha_objetivo = self.historial_base()
        # Este partido comparte fecha con el objetivo y no debe sumar como antecedente.
        partidos.append(self.crear_partido(998, fecha_objetivo, 1, 300, 5, 0))
        partidos.append(self.crear_partido(999, fecha_objetivo, 1, 2, 2, 1))

        resultado = backtest_historico.ejecutar_backtest(partidos)
        objetivo = next(r for r in resultado["registros"] if r["fixture_id"] == 999)

        self.assertEqual(objetivo["muestras_previas"]["local"], 4)
        self.assertEqual(objetivo["muestras_previas"]["referencia"], 8)

    def test_backtest_no_declara_roi_ni_mezcla_auditorias(self):
        partidos, fecha_objetivo = self.historial_base()
        partidos.append(self.crear_partido(999, fecha_objetivo, 1, 2, 2, 1))

        resultado = backtest_historico.ejecutar_backtest(partidos)

        self.assertIn("No se calcula ROI: no hay cuotas históricas prepartido verificadas.",
                      resultado["limitaciones"])
        self.assertEqual(resultado["pronosticos_backtest_generados"], 1)
        self.assertNotIn("telegram", resultado)
        self.assertNotIn("auditoria_predicciones", resultado)


if __name__ == "__main__":
    unittest.main()
