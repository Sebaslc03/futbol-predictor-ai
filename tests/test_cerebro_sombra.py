import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import json

import cerebro_sombra as cs


class CerebroSombraTests(unittest.TestCase):
    def test_ajuste_solo_usa_partidos_anteriores_y_muestra_minima(self):
        fecha_futura = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        registros = []
        for i in range(40):
            registros.append({
                "fixture_id": str(i), "fecha": "2026-01-01T00:00:00+00:00",
                "mercado": "más de 2.5 goles", "liga": "liga a",
                "probabilidad": 0.60, "acierto": True
            })
        p, evidencia = cs.ajustar_probabilidad(60, "Más de 2.5 goles", "Liga A",
                                               fecha_futura, "999", registros)
        self.assertGreater(p, 60)
        self.assertEqual(evidencia["muestra_mercado"], 40)

    def test_sin_muestra_no_modifica_probabilidad(self):
        futuro = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        p, ev = cs.ajustar_probabilidad(71.5, "Córners", "Liga X", futuro, 1, [])
        self.assertEqual(p, 71.5)
        self.assertEqual(ev["ajuste_pp"], 0.0)

    def test_cerebro_aprende_de_su_propio_error_sin_duplicar_partido(self):
        base = [{
            "fixture_id": "55", "fecha": cs.fecha("2026-01-01T00:00:00+00:00"),
            "mercado": "más de 2.5 goles", "liga": "liga a",
            "probabilidad": 0.8, "acierto": 1, "fuente": "auditoria_real"
        }]
        sombra = [{
            "fixture_id": "55", "fecha": "2026-01-01T00:00:00+00:00",
            "mercado": "Más de 2.5 goles", "liga": "Liga A",
            "probabilidad_cerebro": 40.0, "resultado": 0
        }]
        entreno, usados = cs.incorporar_aprendizaje_sombra(base, sombra)
        self.assertEqual(usados, 1)
        self.assertEqual(len(entreno), 1)
        self.assertEqual(entreno[0]["probabilidad"], 0.4)
        self.assertEqual(entreno[0]["acierto"], 0)
        self.assertEqual(entreno[0]["fuente"], "cerebro_sombra_resuelto")

    def test_backtests_walk_forward_se_agregan_sin_duplicar(self):
        fuente = {
            "metodo": "Backtest walk-forward",
            "fuente": "backtest_demo",
            "registros": [{
                "fixture_id": 77, "fecha": "2026-01-01T00:00:00+00:00",
                "probabilidades": {"Más de 1.5 goles": 75},
                "resultados": {"Más de 1.5 goles": True}
            }]
        }
        datos = cs.registros_backtest([fuente], set())
        self.assertEqual(len(datos), 1)
        self.assertEqual(datos[0]["probabilidad"], 0.75)
        duplicado = cs.registros_backtest([fuente], {("77", "más de 1.5 goles")})
        self.assertEqual(duplicado, [])

    def test_metricas_comparan_mismos_pronosticos(self):
        datos = [
            {"resultado": 1, "probabilidad_vortex": 70, "probabilidad_cerebro": 80},
            {"resultado": 0, "probabilidad_vortex": 60, "probabilidad_cerebro": 40},
        ]
        m = cs.metricas(datos)
        self.assertEqual(m["evaluados"], 2)
        self.assertLess(m["brier_cerebro"], m["brier_vortex"])


    def test_resuelve_mas_de_15_goles_con_marcador_real(self):
        pronosticos = [
            {"fixture_id": "100", "mercado": "Más de 1.5 goles", "resultado": None},
            {"fixture_id": "101", "mercado": "Más de 1.5 goles", "resultado": None},
        ]
        resultados = {
            "100": {"estado": "FT", "goles_local": 2, "goles_visitante": 2},
            "101": {"estado": "FT", "goles_local": 1, "goles_visitante": 0},
        }
        n = cs.resolver_resultados_historicos(
            pronosticos, resultados, "2026-12-16T18:00:00+00:00"
        )
        self.assertEqual(n, 2)
        self.assertEqual(pronosticos[0]["resultado"], 1)
        self.assertEqual(pronosticos[1]["resultado"], 0)
        self.assertEqual(pronosticos[0]["resultado_real"]["goles_local"], 2)
        self.assertEqual(pronosticos[1]["fuente_resultado"], "historico_resultados/partidos")

    def test_no_resuelve_si_partido_no_termino_o_faltan_estadisticas(self):
        pronosticos = [
            {"fixture_id": "200", "mercado": "Más de 1.5 goles", "resultado": None},
            {"fixture_id": "201", "mercado": "Más de 2.5 córners", "resultado": None},
        ]
        resultados = {
            "200": {"estado": "2H", "goles_local": 2, "goles_visitante": 1},
            "201": {"estado": "FT", "goles_local": 1, "goles_visitante": 0, "estadisticas": {}},
        }
        n = cs.resolver_resultados_historicos(pronosticos, resultados)
        self.assertEqual(n, 0)
        self.assertIsNone(pronosticos[0]["resultado"])
        self.assertIsNone(pronosticos[1]["resultado"])

    def test_actualizar_no_escribe_fuentes_oficiales(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = {
                "ARCHIVO_PREDICCIONES": root / "predicciones.json",
                "ARCHIVO_AUDITORIA": root / "auditoria.json",
                "ARCHIVO_HISTORICO": root / "historico.json",
                "ARCHIVO_PARTIDOS": root / "partidos.json",
                "ARCHIVO_BACKTEST_HISTORICO": root / "backtest_historico.json",
                "ARCHIVO_BACKTEST_ESTADISTICAS": root / "backtest_estadisticas.json",
                "ARCHIVO_CUOTAS_BETANO": root / "cuotas_betano.json",
                "ARCHIVO_REFERENCIAS_CUOTAS": root / "referencias_cuotas.json",
                "ARCHIVO_CALIBRACION": root / "calibracion.json",
                "ARCHIVO_LIGAS": root / "ligas.json",
                "ARCHIVO_CEREBRO": root / "cerebro_sombra.json",
            }
            for key, value in {
                "ARCHIVO_PREDICCIONES": {"oportunidades": []},
                "ARCHIVO_AUDITORIA": {"registros": []},
                "ARCHIVO_HISTORICO": {"partidos": [{"fixture_id": 1}]},
                "ARCHIVO_PARTIDOS": {"partidos": [{"fixture": {"id": 2}}]},
                "ARCHIVO_BACKTEST_HISTORICO": {"registros": []},
                "ARCHIVO_BACKTEST_ESTADISTICAS": {"registros": []},
                "ARCHIVO_CUOTAS_BETANO": {"partidos": {}},
                "ARCHIVO_REFERENCIAS_CUOTAS": {"partidos": {}},
                "ARCHIVO_CALIBRACION": {},
                "ARCHIVO_LIGAS": {"league_ids": []},
            }.items():
                paths[key].write_text(json.dumps(value), encoding="utf-8")
            before = {k: paths[k].read_bytes() for k in paths if k != "ARCHIVO_CEREBRO"}
            with patch.multiple(cs, **paths), patch.multiple(
                cs.seguimiento,
                ARCHIVO_PARTIDOS=paths["ARCHIVO_PARTIDOS"],
                ARCHIVO_HIST=paths["ARCHIVO_HISTORICO"],
            ):
                cs.actualizar()
            after = {k: paths[k].read_bytes() for k in paths if k != "ARCHIVO_CEREBRO"}
            self.assertEqual(before, after)
            self.assertTrue(paths["ARCHIVO_CEREBRO"].exists())


if __name__ == "__main__":
    unittest.main()
