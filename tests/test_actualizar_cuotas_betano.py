import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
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

    def test_universo_de_cuotas_nace_de_fixtures_no_de_predicciones(self):
        partidos = [{
            "fixture": {"id": 1, "date": (self.ahora + timedelta(hours=2)).isoformat(),
                        "status": {"short": "NS"}},
            "teams": {"home": {"id": 10, "name": "Local"}, "away": {"id": 20, "name": "Visitante"}},
            "league": {"name": "Liga", "id": 99},
        }, {
            "fixture": {"id": 2, "date": (self.ahora + timedelta(hours=170)).isoformat(),
                        "status": {"short": "NS"}},
            "teams": {"home": {"id": 11, "name": "Local 2"}, "away": {"id": 21, "name": "Visitante 2"}},
        }, {
            "fixture": {"id": 3, "date": (self.ahora + timedelta(hours=3)).isoformat(),
                        "status": {"short": "FT"}},
            "teams": {"home": {"id": 12, "name": "Local 3"}, "away": {"id": 22, "name": "Visitante 3"}},
        }]
        fixtures = cuotas.construir_fixtures_candidatos(partidos, self.ahora, league_ids=[99])
        self.assertEqual(list(fixtures), ["1"])
        mercados = fixtures["1"]["mercados_solicitados"]
        self.assertIn("Más de 2.5 goles", mercados)
        self.assertIn("Más de 5.5 córners del local", mercados)
        self.assertIn("Más de 21.5 tiros totales", mercados)
        self.assertIn("Más de 8.5 disparos a puerta", mercados)
        self.assertGreater(len(mercados), 30)

    def test_rechaza_consultas_sin_ligas_prioritarias(self):
        with self.assertRaises(ValueError):
            cuotas.construir_fixtures_candidatos([], self.ahora, league_ids=[])

    def test_no_depende_del_archivo_de_predicciones_vortex(self):
        self.assertEqual(cuotas.ENTRADA, Path("datos/partidos.json"))

    def test_detecta_betano_en_respuesta_multi_casa(self):
        respuesta = [{"bookmakers": [
            {"id": 8, "name": "Bet365", "bets": []},
            {"id": 32, "name": "Betano", "bets": []},
        ]}]
        self.assertTrue(cuotas.respuesta_contiene_betano(respuesta, 32))

    def test_resume_casas_devuelta_sin_exponer_cuotas(self):
        respuesta = [{"bookmakers": [
            {"id": 8, "name": "Bet365", "bets": [{"name": "Match Winner", "values": [{"odd": "1.9"}]}]},
            {"id": 32, "name": "Betano", "bets": []},
        ]}]
        resumen = cuotas.resumir_bookmakers(respuesta)
        self.assertEqual(resumen, [
            {"id": "32", "nombre": "Betano"},
            {"id": "8", "nombre": "Bet365"},
        ])
        self.assertNotIn("odd", json.dumps(resumen))

    def test_no_confunde_otras_casas_con_betano(self):
        respuesta = [{"bookmakers": [
            {"id": 8, "name": "Bet365", "bets": []},
            {"id": 4, "name": "Pinnacle", "bets": []},
        ]}]
        self.assertFalse(cuotas.respuesta_contiene_betano(respuesta, 32))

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

    def test_no_reconsulta_fixture_sin_cuotas_antes_de_quince_minutos(self):
        meta = {"mercados_solicitados": ["Más de 2.5 goles"]}
        anterior = {"ultima_consulta_en": (self.ahora - timedelta(minutes=5)).isoformat(),
                    "cuotas": {"Más de 2.5 goles": {"estado": "sin_reconfirmar"}}}
        self.assertFalse(cuotas.fixture_necesita_actualizacion(meta, anterior, self.ahora))
        anterior["ultima_consulta_en"] = (self.ahora - timedelta(minutes=16)).isoformat()
        self.assertTrue(cuotas.fixture_necesita_actualizacion(meta, anterior, self.ahora))

    def test_lote_prioriza_ligas_mas_importantes_si_no_hay_snapshots(self):
        fixtures = {
            "baja": {"fixture_id": "baja", "fecha": (self.ahora + timedelta(hours=1)).isoformat(),
                     "prioridad_liga": 8, "mercados_solicitados": ["Más de 2.5 goles"]},
            "alta": {"fixture_id": "alta", "fecha": (self.ahora + timedelta(hours=2)).isoformat(),
                     "prioridad_liga": 0, "mercados_solicitados": ["Más de 2.5 goles"]},
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, {}, self.ahora, limite=1)
        self.assertEqual(list(lote), ["alta"])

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


    def test_guardar_cuotas_no_incluye_referencias_externas(self):
        with tempfile.TemporaryDirectory() as carpeta:
            destino = Path(carpeta) / "cuotas_betano.json"
            datos = {
                "partidos": {"10": {
                    "cuotas": {"Menos de 3.5 goles": {"cuota": 1.91, "estado": "confirmada",
                        "confirmada_en": datetime.now(timezone.utc).isoformat()}},
                    "referencias_mercado": {"Menos de 3.5 goles": [
                        {"casa": "Casa A", "cuota": 1.8}
                    ]},
                    "casas_referencia_consultadas": ["Casa A"],
                }}
            }
            with patch.object(cuotas, "SALIDA", destino):
                cuotas.guardar(datos)
            guardado = json.loads(destino.read_text(encoding="utf-8"))
            partido = guardado["partidos"]["10"]
            self.assertEqual(partido["cuotas"]["Menos de 3.5 goles"]["cuota"], 1.91)
            self.assertNotIn("referencias_mercado", partido)
            self.assertNotIn("casas_referencia_consultadas", partido)
            self.assertNotIn("\\n  ", destino.read_text(encoding="utf-8"))

    def test_guardar_referencias_descarta_snapshots_vencidos(self):
        with tempfile.TemporaryDirectory() as carpeta:
            destino = Path(carpeta) / "referencias_cuotas.json"
            ahora = datetime.now(timezone.utc)
            datos = {"partidos": {"10": {"Victoria local": [
                {"casa": "Casa reciente", "cuota": 1.8, "actualizada_en": ahora.isoformat()},
                {"casa": "Casa antigua", "cuota": 1.9,
                 "actualizada_en": (ahora - timedelta(minutes=25)).isoformat()},
            ]}}}
            with patch.object(cuotas, "SALIDA_REFERENCIAS", destino):
                cuotas.guardar_referencias(datos)
            guardado = json.loads(destino.read_text(encoding="utf-8"))
            refs = guardado["partidos"]["10"]["Victoria local"]
            self.assertEqual([x["casa"] for x in refs], ["Casa reciente"])

    def test_cuota_no_reconfirmada_conserva_precio_historico(self):
        anterior = {
            "Menos de 3.5 goles": {
                "estado": "confirmada", "cuota": 1.91,
                "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat(),
            }
        }
        sello = self.ahora.isoformat()
        resultado = cuotas.marcar_cuotas_no_reconfirmadas(
            anterior, ["Menos de 3.5 goles"], set(), sello, "No apareció"
        )
        dato = resultado["Menos de 3.5 goles"]
        self.assertEqual(dato["estado"], "sin_reconfirmar")
        self.assertEqual(dato["cuota"], 1.91)
        self.assertEqual(dato["confirmada_en"], anterior["Menos de 3.5 goles"]["confirmada_en"])

    def test_cuota_confirmada_en_respuesta_no_se_marca_antigua(self):
        anterior = {"Menos de 3.5 goles": {"estado": "confirmada", "cuota": 1.8}}
        resultado = cuotas.marcar_cuotas_no_reconfirmadas(
            anterior, ["Menos de 3.5 goles"], {"Menos de 3.5 goles"},
            self.ahora.isoformat(), "confirmada"
        )
        self.assertEqual(resultado["Menos de 3.5 goles"]["estado"], "confirmada")


if __name__ == "__main__":
    unittest.main()
