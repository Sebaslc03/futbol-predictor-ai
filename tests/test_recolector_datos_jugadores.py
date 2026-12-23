#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import recolector_datos_jugadores as r

TZ = ZoneInfo("America/Bogota")

def fixture(fid, fecha, estado="NS", pais=None):
    partido = {
        "fixture": {"id": fid, "date": fecha.isoformat(), "status": {"short": estado}},
        "teams": {"home": {"name": "Local"}, "away": {"name": "Visitante"}},
    }
    if pais:
        partido["league"] = {"country": pais}
    return partido

class PruebasPlanificadorJugadores(unittest.TestCase):
    def test_selecciona_alineacion_solo_cerca_del_inicio(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partido = fixture(1, ahora + timedelta(minutes=60))
        tareas = r.planificar([partido], {"fixtures": {}}, ahora)
        self.assertEqual([(t, p["fixture"]["id"]) for t, p in tareas], [("alineacion", 1)])

    def test_no_repite_alineacion_antes_de_quince_minutos(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partido = fixture(1, ahora + timedelta(minutes=60))
        estado = {"fixtures": {"1": {"alineacion_consultada_en": (ahora - timedelta(minutes=5)).isoformat()}}}
        self.assertEqual(r.planificar([partido], estado, ahora), [])

    def test_reintenta_alineacion_despues_de_quince_minutos(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partido = fixture(1, ahora + timedelta(minutes=60))
        estado = {"fixtures": {"1": {"alineacion_consultada_en": (ahora - timedelta(minutes=16)).isoformat()}}}
        self.assertEqual(len(r.planificar([partido], estado, ahora)), 1)

    def test_no_repite_alineacion_que_ya_esta_disponible(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partido = fixture(1, ahora + timedelta(minutes=60))
        estado = {
            "fixtures": {
                "1": {
                    "alineacion": {"estado": "disponible", "datos": [{"team": {"id": 10}}]},
                    "alineacion_consultada_en": (ahora - timedelta(hours=1)).isoformat(),
                }
            }
        }
        self.assertEqual(r.planificar([partido], estado, ahora), [])

    def test_finalizado_programa_estadisticas_individuales_una_vez(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partido = fixture(2, ahora - timedelta(hours=2), "FT")
        tareas = r.planificar([partido], {"fixtures": {}}, ahora)
        self.assertEqual(tareas[0][0], "rendimiento_individual")
        estado = {"fixtures": {"2": {"rendimiento_individual_estado": "disponible"}}}
        self.assertEqual(r.planificar([partido], estado, ahora), [])

    def test_equilibra_rendimiento_y_alineaciones(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(i, ahora + timedelta(minutes=60)) for i in range(1, 5)]
        partidos.append(fixture(98, ahora - timedelta(hours=3), "FT"))
        partidos.append(fixture(99, ahora - timedelta(hours=2), "FT"))
        tareas = r.planificar(partidos, {"fixtures": {}}, ahora)
        tipos = [tipo for tipo, _ in tareas]
        self.assertEqual(tipos.count("rendimiento_individual"), 2)
        self.assertEqual(tipos.count("alineacion"), 2)

    def test_reintenta_captura_de_alineacion_durante_el_primer_tiempo(self):
        ahora = datetime(2026, 12, 18, 12, 30, tzinfo=TZ)
        partido = fixture(7, ahora - timedelta(minutes=30), "1H")
        tareas = r.planificar([partido], {"fixtures": {}}, ahora)
        self.assertEqual([(tipo, p["fixture"]["id"]) for tipo, p in tareas], [("alineacion", 7)])

    def test_bajas_agrupadas_hasta_veinte_fixtures(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(i, ahora + timedelta(days=1)) for i in range(1, 26)]
        self.assertEqual(len(r.fixtures_para_bajas(partidos, ahora)), 20)

    def test_no_consulta_bajas_de_partidos_fuera_de_ventana(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(1, ahora + timedelta(days=10))]
        self.assertEqual(r.fixtures_para_bajas(partidos, ahora), [])

    def test_prioriza_colombia_en_lote_de_bajas_de_mas_de_veinte_partidos(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(i, ahora + timedelta(days=1), pais="England") for i in range(1, 26)]
        partidos.append(fixture(1656656, ahora + timedelta(days=1), pais="Colombia"))
        ids = r.fixtures_para_bajas(partidos, ahora)
        self.assertEqual(len(ids), 20)
        self.assertEqual(ids[0], "1656656")

    def test_prioriza_fixture_con_cuota_1xbet_confirmada_en_bajas(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(i, ahora + timedelta(days=1), pais="Colombia") for i in range(1, 23)]
        snapshot = {"partidos": {"22": {"cuotas": {"Más de 1.5 goles": {
            "bookmaker_id": 11, "estado": "confirmada", "cuota": 1.80,
            "confirmada_en": ahora.isoformat()
        }}}}}
        prioritarios = r.fixtures_prioritarios_1xbet(partidos, snapshot, ahora)
        ids = r.fixtures_para_bajas(partidos, ahora, prioritarios_1xbet=prioritarios)
        self.assertEqual(ids[0], "22")

    def test_no_prioriza_cuota_de_otra_casa_ni_caducada(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(1, ahora + timedelta(days=1))]
        snapshot = {"partidos": {"1": {"cuotas": {
            "otra_casa": {"bookmaker_id": 8, "estado": "confirmada", "cuota": 1.8, "confirmada_en": ahora.isoformat()},
            "caducada": {"bookmaker_id": 11, "estado": "caducada", "cuota": 1.8, "confirmada_en": ahora.isoformat()},
        }}}}
        self.assertEqual(r.fixtures_prioritarios_1xbet(partidos, snapshot, ahora), set())

    def test_fixture_unico_de_bajas_acepta_solo_fixture_colombiano_elegible(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partido = fixture(1656656, ahora + timedelta(hours=24), pais="Colombia")
        elegido = r.fixture_para_baja_unica([partido], 1656656, ahora, {"fixtures": {}})
        self.assertEqual(elegido["fixture"]["id"], 1656656)

    def test_fixture_unico_rechaza_otro_pais(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partido = fixture(1656656, ahora + timedelta(hours=24), pais="England")
        with self.assertRaisesRegex(RuntimeError, "no pertenece a Colombia"):
            r.fixture_para_baja_unica([partido], 1656656, ahora, {"fixtures": {}})

    def test_fixture_unico_respeta_cooldown_24_horas(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partido = fixture(1656656, ahora + timedelta(hours=24), pais="Colombia")
        estado = {"fixtures": {"1656656": {"bajas_consultadas_en": (ahora - timedelta(hours=2)).isoformat()}}}
        with self.assertRaisesRegex(RuntimeError, "cooldown de 24 horas"):
            r.fixture_para_baja_unica([partido], 1656656, ahora, estado)

    def test_fixture_unico_no_amplia_la_consulta_a_otros_partidos(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        colombia = fixture(1656656, ahora + timedelta(hours=24), pais="Colombia")
        inglaterra = fixture(99, ahora + timedelta(hours=24), pais="England")
        elegido = r.fixture_para_baja_unica([colombia, inglaterra], 1656656, ahora, {"fixtures": {}})
        self.assertEqual(elegido["fixture"]["id"], 1656656)

    def test_cooldown_de_bajas_es_independiente_por_fixture(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(1, ahora + timedelta(days=1)), fixture(2, ahora + timedelta(days=1))]
        estado = {"fixtures": {"1": {"bajas_consultadas_en": (ahora - timedelta(hours=2)).isoformat()}}}
        self.assertEqual(r.fixtures_para_bajas(partidos, ahora, estado), ["2"])

    def test_reintenta_bajas_del_mismo_fixture_tras_24_horas(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(1, ahora + timedelta(days=1))]
        estado = {"fixtures": {"1": {"bajas_consultadas_en": (ahora - timedelta(hours=25)).isoformat()}}}
        self.assertEqual(r.fixtures_para_bajas(partidos, ahora, estado), ["1"])


    def test_modo_solo_alineaciones_excluye_bajas_y_rendimiento_individual(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        proximo = fixture(501, ahora + timedelta(minutes=60), "NS")
        finalizado = fixture(502, ahora - timedelta(hours=2), "FT")
        tareas = r.planificar(
            [proximo, finalizado], {"fixtures": {}}, ahora,
            solo_alineaciones=True,
        )
        self.assertEqual(
            [(tipo, partido["fixture"]["id"]) for tipo, partido in tareas],
            [("alineacion", 501)],
        )

    def test_modo_solo_alineaciones_respeta_limite_por_ejecucion(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(i, ahora + timedelta(minutes=60)) for i in range(1, 6)]
        with patch.object(r, "MAX_FIXTURES_POR_EJECUCION", 2):
            tareas = r.planificar(partidos, {"fixtures": {}}, ahora, solo_alineaciones=True)
        ids = [p["fixture"]["id"] for _, p in tareas]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)
        self.assertTrue(set(ids).issubset({1, 2, 3, 4, 5}))


    def test_solo_alineaciones_no_persiste_respuesta_vacia(self):
        import json
        import os
        import tempfile
        from pathlib import Path

        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entrada = root / "partidos.json"
            salida = root / "datos_jugadores.json"
            cuotas = root / "cuotas.json"
            entrada.write_text(json.dumps({
                "partidos": [fixture(503, ahora + timedelta(minutes=60))]
            }), encoding="utf-8")
            salida.write_text(json.dumps({"version": 1, "fixtures": {}}), encoding="utf-8")
            original = salida.read_bytes()
            with patch.multiple(
                r, ENTRADA=entrada, SALIDA=salida, ARCHIVO_CUOTAS=cuotas,
                MAX_FIXTURES_POR_EJECUCION=2,
            ), patch.object(r, "ahora", return_value=ahora), \
                 patch.object(r, "llamada_api", return_value=([], "6900")) as api, \
                 patch.dict(os.environ, {"API_FOOTBALL_KEY": "test"}):
                r.ejecutar(solo_alineaciones=True)
                self.assertEqual(api.call_args.args[0], "fixtures/lineups")
            self.assertEqual(salida.read_bytes(), original)


    def test_solo_alineaciones_rota_fixtures_entre_ciclos(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [fixture(i, ahora + timedelta(minutes=60)) for i in range(1, 6)]
        with patch.object(r, "MAX_FIXTURES_POR_EJECUCION", 2):
            primera = r.planificar(partidos, {"fixtures": {}}, ahora, solo_alineaciones=True)
            segunda = r.planificar(
                partidos, {"fixtures": {}}, ahora + timedelta(minutes=15),
                solo_alineaciones=True,
            )
        ids_primera = {p["fixture"]["id"] for _, p in primera}
        ids_segunda = {p["fixture"]["id"] for _, p in segunda}
        self.assertEqual(len(ids_primera), 2)
        self.assertEqual(len(ids_segunda), 2)
        self.assertTrue(ids_primera.isdisjoint(ids_segunda))

if __name__ == "__main__":
    unittest.main()
