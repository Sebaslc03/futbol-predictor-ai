#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas del calendario progresivo de consultas estadísticas."""

import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

import recolector_historico as recolector



class PruebasVentanaHistorica(unittest.TestCase):
    @patch.object(recolector, "llamada_api")
    def test_consulta_veinte_partidos_sin_anadir_llamadas(self, llamada):
        llamada.return_value = ([], None, 100)
        recolector.obtener_partidos_equipo("55", "clave")
        llamada.assert_called_once_with(
            "fixtures",
            {"team": "55", "last": 20, "timezone": "America/Bogota"},
            "clave",
        )


class PruebasReintentosEstadisticas(unittest.TestCase):
    def fecha(self, dias_antes):
        return (datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
                + timedelta(days=dias_antes)).isoformat()

    def test_espera_progresiva_1_7_30_dias(self):
        self.assertEqual(
            [recolector.dias_espera_reintento_estadisticas({"estadisticas_intentos": n})
             for n in (0, 1, 2, 3, 4, 10)],
            [1, 1, 7, 30, 30, 30],
        )

    def test_primer_intento_se_hace_inmediatamente(self):
        self.assertTrue(recolector.necesita_consulta_estadisticas(
            {"estadisticas": None}, self.fecha(0)
        ))

    def test_segundo_intento_espera_un_dia(self):
        registro = {
            "estadisticas": None,
            "estadisticas_consultadas_en": self.fecha(0),
            "estadisticas_intentos": 1,
        }
        self.assertFalse(recolector.necesita_consulta_estadisticas(registro, self.fecha(0)))
        self.assertTrue(recolector.necesita_consulta_estadisticas(registro, self.fecha(1)))

    def test_tercer_intento_espera_siete_dias(self):
        registro = {
            "estadisticas": None,
            "estadisticas_consultadas_en": self.fecha(0),
            "estadisticas_intentos": 2,
        }
        self.assertFalse(recolector.necesita_consulta_estadisticas(registro, self.fecha(6)))
        self.assertTrue(recolector.necesita_consulta_estadisticas(registro, self.fecha(7)))

    def test_intentos_posteriores_esperan_treinta_dias(self):
        registro = {
            "estadisticas": None,
            "estadisticas_consultadas_en": self.fecha(0),
            "estadisticas_intentos": 3,
        }
        self.assertFalse(recolector.necesita_consulta_estadisticas(registro, self.fecha(29)))
        self.assertTrue(recolector.necesita_consulta_estadisticas(registro, self.fecha(30)))

    def test_reintentos_mas_antiguos_no_quedan_atascados_al_final(self):
        candidatos = [
            {"fixture_id": 1, "estadisticas_consultadas_en": self.fecha(-1)},
            {"fixture_id": 2, "estadisticas_consultadas_en": self.fecha(-10)},
            {"fixture_id": 3},
            {"fixture_id": 4, "estadisticas_consultadas_en": self.fecha(-4)},
        ]
        ordenados = recolector.ordenar_por_antiguedad_reintento(candidatos)
        self.assertEqual(
            [x["fixture_id"] for x in ordenados],
            [3, 2, 4, 1],
        )

    def test_prioridad_original_se_conserva_en_empates_de_reintento(self):
        candidatos = [
            {"fixture_id": 10, "estadisticas_consultadas_en": self.fecha(-7)},
            {"fixture_id": 20, "estadisticas_consultadas_en": self.fecha(-7)},
        ]
        ordenados = recolector.ordenar_por_antiguedad_reintento(candidatos)
        self.assertEqual([x["fixture_id"] for x in ordenados], [10, 20])

    def test_prioriza_equipos_con_muestras_pendientes(self):
        completa = {
            "local": {"corners": 4, "amarillas": 1, "tiros_arco": 3, "tiros_totales": 9},
            "visitante": {"corners": 5, "amarillas": 2, "tiros_arco": 4, "tiros_totales": 11},
        }
        candidatos = []
        for i in range(3):
            candidatos.append({
                "fixture_id": i + 1, "liga_id": 100, "fecha": f"2026-12-0{i + 1}",
                "local_id": 10, "visitante_id": 20, "estadisticas": completa,
            })
        candidato_cubierto = {
            "fixture_id": 10, "liga_id": 100, "fecha": "2026-12-09",
            "local_id": 10, "visitante_id": 20, "estadisticas": None,
        }
        candidato_pendiente = {
            "fixture_id": 11, "liga_id": 100, "fecha": "2026-12-08",
            "local_id": 30, "visitante_id": 40, "estadisticas": None,
        }
        ordenados = recolector.ordenar_candidatos_estadisticas(
            candidatos + [candidato_cubierto, candidato_pendiente],
            {"10", "20", "30", "40"},
            {"100"},
        )
        self.assertEqual(ordenados[0]["fixture_id"], 11)

    def test_prioriza_por_mercado_aunque_otro_dato_este_ausente(self):
        parcial = {
            "local": {"corners": 5, "amarillas": None, "tiros_arco": 3, "tiros_totales": 9},
            "visitante": {"corners": 4, "amarillas": None, "tiros_arco": 2, "tiros_totales": 8},
        }
        sin_datos = {
            "local": {"corners": None, "amarillas": None, "tiros_arco": None, "tiros_totales": None},
            "visitante": {"corners": None, "amarillas": None, "tiros_arco": None, "tiros_totales": None},
        }
        candidatos = [
            {"fixture_id": 1, "liga_id": 100, "fecha": "2026-12-09",
             "local_id": 10, "visitante_id": 20, "estadisticas": parcial},
            {"fixture_id": 2, "liga_id": 100, "fecha": "2026-12-08",
             "local_id": 30, "visitante_id": 40, "estadisticas": sin_datos},
        ]
        ordenados = recolector.ordenar_candidatos_estadisticas(
            candidatos, {"10", "20", "30", "40"}, {"100"}, {"100"}
        )
        self.assertEqual(ordenados[0]["fixture_id"], 2)


    def test_liga_con_cobertura_real_supera_liga_sin_muestras(self):
        con_datos = {
            "local": {"corners": 5, "amarillas": 1, "tiros_arco": 3, "tiros_totales": 9},
            "visitante": {"corners": 4, "amarillas": 2, "tiros_arco": 2, "tiros_totales": 8},
        }
        candidatos = [
            {"fixture_id": 100, "liga_id": 100, "fecha": "2026-12-08",
             "local_id": 1, "visitante_id": 2, "estadisticas": con_datos},
            {"fixture_id": 200, "liga_id": 200, "fecha": "2026-12-09",
             "local_id": 3, "visitante_id": 4, "estadisticas": None},
        ]
        ordenados = recolector.ordenar_candidatos_estadisticas(
            candidatos, {"3"}, {"200"}, {"200"}
        )
        self.assertEqual(ordenados[0]["fixture_id"], 100)

    def test_estadisticas_completas_no_se_reconsultan(self):
        completas = {
            "local": {"corners": 0, "amarillas": 1, "tiros_arco": 4, "tiros_totales": 10},
            "visitante": {"corners": 0, "amarillas": 2, "tiros_arco": 3, "tiros_totales": 8},
        }
        registro = {
            "estadisticas": completas,
            "estadisticas_consultadas_en": self.fecha(100),
            "estadisticas_intentos": 10,
        }
        self.assertFalse(recolector.necesita_consulta_estadisticas(registro, self.fecha(0)))

    def test_reserva_una_de_cada_cinco_consultas_para_ligas_exploratorias(self):
        completa = {
            "local": {"corners": 4, "amarillas": 1, "tiros_arco": 3, "tiros_totales": 9},
            "visitante": {"corners": 5, "amarillas": 2, "tiros_arco": 4, "tiros_totales": 11},
        }
        candidatos = [{
            "fixture_id": 1, "liga_id": 100, "fecha": "2026-12-10",
            "local_id": 1, "visitante_id": 2, "estadisticas": completa,
        }]
        candidatos.extend({
            "fixture_id": i, "liga_id": 100, "fecha": f"2026-12-{i:02d}",
            "local_id": 1, "visitante_id": 2, "estadisticas": None,
        } for i in range(2, 7))
        candidatos.extend({
            "fixture_id": 100 + i, "liga_id": 200 + i, "fecha": "2026-12-10",
            "local_id": 30 + i, "visitante_id": 40 + i, "estadisticas": None,
        } for i in range(1, 4))
        ordenados = recolector.ordenar_candidatos_estadisticas(candidatos, set(), set(), set())
        self.assertEqual(ordenados[0]["liga_id"], 100)
        self.assertEqual(ordenados[4]["liga_id"], 201)


    def test_explora_liga_sin_corners_aunque_tenga_otros_mercados(self):
        completa = {
            "local": {"corners": 4, "amarillas": 1, "tiros_arco": 3, "tiros_totales": 9},
            "visitante": {"corners": 5, "amarillas": 2, "tiros_arco": 4, "tiros_totales": 11},
        }
        sin_corners = {
            "local": {"corners": None, "amarillas": 1, "tiros_arco": 3, "tiros_totales": 9},
            "visitante": {"corners": None, "amarillas": 2, "tiros_arco": 4, "tiros_totales": 11},
        }
        candidatos = []
        for i in range(1, 6):
            candidatos.append({
                "fixture_id": i, "liga_id": 100, "fecha": f"2026-12-{i:02d}",
                "local_id": 10 + i, "visitante_id": 20 + i,
                "estadisticas": completa,
            })
        for i in range(6, 10):
            candidatos.append({
                "fixture_id": i, "liga_id": 200, "fecha": f"2026-12-{i:02d}",
                "local_id": 30 + i, "visitante_id": 40 + i,
                "estadisticas": sin_corners,
            })
        candidatos.extend({
            "fixture_id": 100 + i, "liga_id": 100, "fecha": "2026-12-10",
            "local_id": 50 + i, "visitante_id": 60 + i, "estadisticas": None,
        } for i in range(6, 11))
        ordenados = recolector.ordenar_candidatos_estadisticas(
            candidatos, set(), set(), set()
        )
        self.assertEqual(ordenados[4]["liga_id"], 200)

    def test_distribuye_ligas_cubiertas_en_turnos_alternos(self):
        completa = {
            "local": {"corners": 4, "amarillas": 1, "tiros_arco": 3, "tiros_totales": 9},
            "visitante": {"corners": 5, "amarillas": 2, "tiros_arco": 4, "tiros_totales": 11},
        }
        candidatos = []
        for liga in (100, 200):
            candidatos.append({"fixture_id": liga, "liga_id": liga, "fecha": "2026-12-01",
                                "local_id": liga, "visitante_id": liga + 1, "estadisticas": completa})
            for i in range(3):
                candidatos.append({"fixture_id": liga * 10 + i, "liga_id": liga,
                                   "fecha": f"2026-12-0{i + 2}", "local_id": liga,
                                   "visitante_id": liga + 1, "estadisticas": None})
        ordenados = recolector.ordenar_candidatos_estadisticas(candidatos, set())
        self.assertEqual({x["liga_id"] for x in ordenados[:2]}, {100, 200})



class PruebasEstadisticasAmpliadas(unittest.TestCase):
    def fecha(self, dias):
        return (datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
                + timedelta(days=dias)).isoformat()

    def test_extrae_estadisticas_avanzadas_y_decimales(self):
        respuesta = [
            {"team": {"id": 10}, "statistics": [
                {"type": "Expected Goals", "value": "1.37"},
                {"type": "Ball Possession", "value": "62%"},
                {"type": "Passes accurate", "value": "421"},
                {"type": "Passes %", "value": "88%"},
                {"type": "Blocked Shots", "value": "4"},
                {"type": "Shots insidebox", "value": "9"},
                {"type": "Shots outsidebox", "value": "5"},
                {"type": "Goalkeeper Saves", "value": "3"},
                {"type": "Offsides", "value": "2"},
            ]},
            {"team": {"id": 20}, "statistics": [
                {"type": "Expected Goals", "value": "0.82"},
                {"type": "Ball Possession", "value": "38%"},
            ]},
        ]
        datos = recolector.extraer_estadisticas(respuesta, 10, 20)
        self.assertEqual(datos["local"]["xg"], 1.37)
        self.assertEqual(datos["local"]["posesion"], 62.0)
        self.assertEqual(datos["local"]["porcentaje_pases"], 88.0)
        self.assertEqual(datos["local"]["tiros_bloqueados"], 4.0)
        self.assertEqual(datos["local"]["paradas_portero"], 3.0)
        self.assertEqual(datos["visitante"]["xg"], 0.82)

    def test_disponibilidad_se_registra_por_lado_y_campo_y_no_se_reescribe(self):
        registro = {}
        recolector.registrar_disponibilidad_estadisticas(
            registro,
            {"local": {"corners": None, "faltas": None},
             "visitante": {"corners": None, "faltas": None}},
            self.fecha(0),
        )
        self.assertNotIn("estadisticas_disponibilidad", registro)
        recolector.registrar_disponibilidad_estadisticas(
            registro,
            {"local": {"corners": 0, "faltas": None},
             "visitante": {"corners": 0, "faltas": None}},
            self.fecha(1),
        )
        recolector.registrar_disponibilidad_estadisticas(
            registro,
            {"local": {"corners": 5, "faltas": 8},
             "visitante": {"corners": 4, "faltas": 9}},
            self.fecha(5),
        )
        self.assertEqual(registro["estadisticas_disponibilidad"]["local"]["corners"], self.fecha(1))
        self.assertEqual(registro["estadisticas_disponibilidad"]["visitante"]["corners"], self.fecha(1))
        self.assertEqual(registro["estadisticas_disponibilidad"]["local"]["faltas"], self.fecha(5))
        self.assertEqual(registro["estadisticas_disponibilidad"]["visitante"]["faltas"], self.fecha(5))

    def test_combinar_registros_preserva_primera_disponibilidad_por_campo(self):
        anterior = {
            "fixture_id": 77,
            "estadisticas_disponibilidad": {
                "local": {"corners": self.fecha(1)},
                "visitante": {"corners": self.fecha(2)},
            },
            "estadisticas": {"local": {"corners": 3}, "visitante": {"corners": 2}},
        }
        nuevo = {
            "fixture_id": 77,
            "estadisticas_disponibilidad": {
                "local": {"corners": self.fecha(4), "faltas": self.fecha(4)},
                "visitante": {"corners": self.fecha(4), "faltas": self.fecha(5)},
            },
            "estadisticas_consultadas_en": self.fecha(5),
            "estadisticas": {"local": {"corners": 4}, "visitante": {"corners": 2}},
        }
        resultado = recolector.combinar_registros(anterior, nuevo)
        self.assertEqual(resultado["estadisticas_disponibilidad"]["local"]["corners"], self.fecha(1))
        self.assertEqual(resultado["estadisticas_disponibilidad"]["visitante"]["corners"], self.fecha(2))
        self.assertEqual(resultado["estadisticas_disponibilidad"]["local"]["faltas"], self.fecha(4))
        self.assertEqual(resultado["estadisticas_disponibilidad"]["visitante"]["faltas"], self.fecha(5))
        self.assertEqual(resultado["estadisticas_consultadas_en"], self.fecha(5))

    def test_fusiona_campos_nuevos_sin_perder_los_anteriores(self):
        anteriores = {
            "local": {"corners": 5, "xg": None},
            "visitante": {"corners": 3, "xg": None},
        }
        nuevas = {
            "local": {"corners": None, "xg": 1.26, "posesion": 57.5},
            "visitante": {"corners": None, "xg": 0.74, "posesion": 42.5},
        }
        fusionadas = recolector.fusionar_estadisticas(anteriores, nuevas)
        self.assertEqual(fusionadas["local"]["corners"], 5.0)
        self.assertEqual(fusionadas["local"]["xg"], 1.26)
        self.assertEqual(fusionadas["visitante"]["posesion"], 42.5)


if __name__ == "__main__":
    unittest.main()
