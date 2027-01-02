import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

import actualizar_cuotas_1xbet as cuotas


class PruebasDiagnosticoLineas1xBet(unittest.TestCase):
    def test_extrae_lineas_solo_de_1xbet_y_mercados_de_partido(self):
        respuesta = [{
            "bookmakers": [
                {"id": 8, "name": "1xBet", "bets": [
                    {"name": "Total Shots", "values": [
                        {"value": "Over 18.5", "odd": "1.80"},
                        {"value": "Under 18.5", "odd": "2.00"},
                    ]},
                    {"name": "Total ShotOnGoal", "values": [
                        {"value": "Under 11.5", "odd": "1.75"},
                    ]},
                    {"name": "Away Player Shots", "values": [
                        {"value": "Over 2.5", "odd": "1.90"},
                    ]},
                    {"name": "Cards Over/Under", "values": [
                        {"value": "Over 4.5", "odd": "1.85"},
                    ]},
                ]},
                {"id": 4, "name": "Pinnacle", "bets": [
                    {"name": "Total Shots", "values": [
                        {"value": "Over 18.5", "odd": "1.70"},
                    ]},
                ]},
            ]
        }]
        lineas = cuotas.extraer_lineas_diagnostico_1xbet(respuesta, 8)
        self.assertEqual(lineas["Total Shots"], ["Over 18.5", "Under 18.5"])
        self.assertEqual(lineas["Total ShotOnGoal"], ["Under 11.5"])
        self.assertEqual(lineas["Cards Over/Under"], ["Over 4.5"])
        self.assertNotIn("Away Player Shots", lineas)
        self.assertEqual(len(lineas), 3)

    def test_diagnostico_no_confirma_cuotas_ni_mercados(self):
        respuesta = [{
            "bookmakers": [{
                "id": 8, "name": "1xBet",
                "bets": [{"name": "Corners Over Under", "values": [
                    {"value": "Over 9.5", "odd": "1.90"},
                ]}],
            }]
        }]
        lineas = cuotas.extraer_lineas_diagnostico_1xbet(respuesta, 8)
        self.assertEqual(lineas, {"Corners Over Under": ["Over 9.5"]})
        self.assertIsNone(cuotas.mapear_mercado("Cards Over/Under", "Over 4.5"))

    def test_diagnostica_lineas_de_faltas_solo_en_1xbet(self):
        respuesta = [{
            "bookmakers": [
                {"id": 8, "name": "1xBet", "bets": [
                    {"name": "Fouls Over/Under", "values": [
                        {"value": "Over 20.5", "odd": "1.90"},
                        {"value": "Under 20.5", "odd": "1.90"},
                    ]},
                    {"name": "Player Fouls", "values": [
                        {"value": "Over 1.5", "odd": "1.80"},
                    ]},
                ]},
                {"id": 4, "name": "Pinnacle", "bets": [
                    {"name": "Fouls Over/Under", "values": [
                        {"value": "Over 20.5", "odd": "1.70"},
                    ]},
                ]},
            ]
        }]
        lineas = cuotas.extraer_lineas_diagnostico_1xbet(respuesta, 8)
        self.assertEqual(lineas, {
            "Fouls Over/Under": ["Over 20.5", "Under 20.5"]
        })
        self.assertEqual(
            cuotas.mapear_mercado("Fouls Over/Under", "Over 20.5"),
            "Más de 20.5 faltas",
        )
        self.assertEqual(
            cuotas.mapear_mercado("Total Fouls Over/Under", "Under 20.5"),
            "Menos de 20.5 faltas",
        )
        self.assertIsNone(cuotas.mapear_mercado("Player Fouls", "Over 1.5"))


class PruebasLoteCuotas1xBet(unittest.TestCase):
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

    def test_incluye_goles_y_corners_pero_omite_tiros_sin_cobertura_demostrada(self):
        oportunidades = [
            self.oportunidad(1, mercado="Más de 18.5 tiros totales"),
            self.oportunidad(2, mercado="Más de 2.5 goles"),
            self.oportunidad(3, mercado="Más de 8.5 córners"),
            self.oportunidad(4, mercado="Más de 2.5 córners del local"),
            self.oportunidad(5, mercado="Más de 20.5 faltas"),
            self.oportunidad(6, mercado="Más de 18.5 tiros totales"),
        ]
        fixtures = cuotas.construir_fixtures_candidatos(oportunidades, self.ahora)
        self.assertEqual(list(fixtures), ["2", "3", "4", "5"])
        self.assertEqual(fixtures["2"]["mercados_solicitados"], ["Más de 2.5 goles"])
        self.assertEqual(fixtures["3"]["mercados_solicitados"], ["Más de 8.5 córners"])
        self.assertEqual(fixtures["4"]["mercados_solicitados"], ["Más de 2.5 córners del local"])
        self.assertEqual(fixtures["5"]["mercados_solicitados"], ["Más de 20.5 faltas"])

    def test_solo_incluye_predicciones_validadas_y_cotizables_en_setenta_y_dos_horas(self):
        oportunidades = [
            self.oportunidad(1),
            self.oportunidad(2, validada=False),
            self.oportunidad(3, horas=73),
            self.oportunidad(6, horas=70),
            self.oportunidad(7, horas=169),
            self.oportunidad(4, mercado="Menos de 2.5 tarjetas rojas"),
            self.oportunidad(5, prob=64.9),
        ]
        fixtures = cuotas.construir_fixtures_candidatos(oportunidades, self.ahora)
        self.assertEqual(list(fixtures), ["1", "6"])
        self.assertEqual(fixtures["1"]["mercados_solicitados"], ["Menos de 3.5 goles"])

    def test_pool_prioriza_ligas_con_cobertura_historica_1xbet_antes_del_recorte(self):
        sin_cobertura = [
            self.oportunidad(i, horas=1 + i, prob=99 - (i % 20))
            for i in range(1, 81)
        ]
        for item in sin_cobertura:
            item.update({"pais": "País X", "liga": "Liga sin cobertura"})
        cubierta = self.oportunidad(1000, horas=2, prob=70)
        cubierta.update({"pais": "Inglaterra", "liga": "Premier League"})
        anteriores = {
            "900": {
                "liga": "Premier League",
                "pais_liga": "Inglaterra",
                "cuotas": {
                    "Menos de 3.5 goles": {
                        "casa": "1xBet",
                        "bookmaker_id": 11,
                        "estado": "caducada",
                        "cuota": 1.8,
                    }
                },
            }
        }
        fixtures = cuotas.construir_fixtures_candidatos(
            sin_cobertura + [cubierta], self.ahora, anteriores=anteriores
        )
        self.assertIn("1000", fixtures)
        self.assertEqual(
            list(fixtures)[0], "1000",
            "Una liga con cobertura demostrada de 1xBet debe entrar al pool antes que ligas sin historial.",
        )

    def test_pool_prioriza_cuota_justa_compatible_con_minimo_150(self):
        oportunidades = []
        for i in range(1, 81):
            item = self.oportunidad(i, horas=1 + i, prob=99 - (i % 20))
            item.update({"liga": "Liga de cuota baja", "pais": "País X", "cuota_justa": 1.10})
            oportunidades.append(item)
        valor = self.oportunidad(1000, horas=2, prob=65.5)
        valor.update({"liga": "Liga de valor", "pais": "País Y", "cuota_justa": 1.53})
        oportunidades.append(valor)
        fixtures = cuotas.construir_fixtures_candidatos(oportunidades, self.ahora)
        self.assertIn("1000", fixtures)
        self.assertEqual(
            list(fixtures)[0], "1000",
            "La cuota justa cercana o superior a 1.50 debe pesar más que una probabilidad muy alta con precio justo bajo.",
        )

    def test_lote_reparte_consultas_entre_goles_corners_y_faltas(self):
        fixtures = {
            "1": {"fixture_id": 1, "fecha": (self.ahora + timedelta(hours=1)).isoformat(),
                  "mercados_solicitados": ["Más de 2.5 goles"],
                  "prioridad_probabilidad": 99, "prioridad_cuota_justa": 1.20},
            "2": {"fixture_id": 2, "fecha": (self.ahora + timedelta(hours=2)).isoformat(),
                  "mercados_solicitados": ["Más de 2.5 córners del visitante"],
                  "prioridad_probabilidad": 70, "prioridad_cuota_justa": 1.55},
            "3": {"fixture_id": 3, "fecha": (self.ahora + timedelta(hours=3)).isoformat(),
                  "mercados_solicitados": ["Menos de 3.5 goles"],
                  "prioridad_probabilidad": 98, "prioridad_cuota_justa": 1.30},
            "4": {"fixture_id": 4, "fecha": (self.ahora + timedelta(hours=4)).isoformat(),
                  "mercados_solicitados": ["Más de 2.5 córners del visitante"],
                  "prioridad_probabilidad": 69, "prioridad_cuota_justa": 1.60},
            "5": {"fixture_id": 5, "fecha": (self.ahora + timedelta(hours=5)).isoformat(),
                  "mercados_solicitados": ["Más de 20.5 faltas"],
                  "prioridad_probabilidad": 68, "prioridad_cuota_justa": 1.58},
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, {}, self.ahora, limite=3)
        self.assertEqual(len(lote), 3)
        categorias = {
            "faltas" if any("faltas" in m for m in meta["mercados_solicitados"])
            else "corners" if any("córners" in m or "corners" in m for m in meta["mercados_solicitados"])
            else "goles"
            for meta in lote.values()
        }
        self.assertEqual(categorias, {"goles", "corners", "faltas"})

    def test_lote_prioriza_cuota_justa_sin_bajar_probabilidad_minima(self):
        fixtures = {
            "1": {
                "fixture_id": 1,
                "fecha": (self.ahora + timedelta(hours=1)).isoformat(),
                "mercados_solicitados": ["Menos de 3.5 goles"],
                "prioridad_probabilidad": 95.0,
                "prioridad_cuota_justa": 1.05,
            },
            "2": {
                "fixture_id": 2,
                "fecha": (self.ahora + timedelta(hours=2)).isoformat(),
                "mercados_solicitados": ["Más de 2.5 goles"],
                "prioridad_probabilidad": 65.5,
                "prioridad_cuota_justa": 1.53,
            },
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, {}, self.ahora, limite=1)
        self.assertEqual(list(lote), ["2"])

    def test_historial_de_otra_casa_no_cuenta_como_cobertura_1xbet(self):
        meta = {"liga": "Premier League", "pais_liga": "Inglaterra"}
        otras_casas = {
            "900": {
                "liga": "Premier League",
                "pais_liga": "Inglaterra",
                "cuotas": {
                    "Menos de 3.5 goles": {
                        "casa": "Bet365",
                        "bookmaker_id": 8,
                        "estado": "caducada",
                        "cuota": 1.8,
                    }
                },
            }
        }
        self.assertEqual(cuotas.puntuacion_historica_liga(meta, otras_casas), 0)

    def test_radar_prepara_hasta_36_candidatos_de_mayor_probabilidad(self):
        oportunidades = [
            self.oportunidad(i, prob=55 + i, mercado="Menos de 3.5 goles")
            for i in range(1, 46)
        ]
        # Desordenar para comprobar que el radar ordena por probabilidad y no
        # depende del orden de llegada del JSON.
        oportunidades = list(reversed(oportunidades))
        fixtures = cuotas.construir_fixtures_candidatos(oportunidades, self.ahora)
        self.assertEqual(len(fixtures), 36)
        probabilidades = sorted(
            (o["probabilidad"] for meta in fixtures.values()
             for o in meta["oportunidades_prioritarias"]),
            reverse=True,
        )
        self.assertEqual(probabilidades, list(range(100, 64, -1)))

    def test_colombia_entra_en_pool_aunque_haya_mas_de_72_oportunidades_europeas(self):
        europa = [
            self.oportunidad(i, horas=1 + i, prob=99 - (i % 20))
            for i in range(1, 90)
        ]
        for item in europa:
            item.update({"pais": "Inglaterra", "liga": "Premier League"})
        colombia = self.oportunidad(1656656, horas=3, prob=70)
        colombia.update({"pais": "Colombia", "liga": "Copa Colombia"})
        fixtures = cuotas.construir_fixtures_candidatos(
            europa + [colombia], self.ahora
        )
        self.assertLessEqual(len(fixtures), cuotas.MAX_CANDIDATOS_PRIORITARIOS)
        self.assertIn("1656656", fixtures)
        self.assertEqual(
            list(fixtures)[0], "1656656",
            "Colombia debe entrar antes del recorte del pool, sin depender de su probabilidad relativa.",
        )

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

    def test_no_reconsulta_mercado_sin_cuota_antes_del_cooldown(self):
        meta = {"mercados_solicitados": ["Menos de 3.5 goles"]}
        anterior = {
            "ultima_consulta_en": (self.ahora - timedelta(minutes=10)).isoformat(),
            "estado_mercados": {"Menos de 3.5 goles": "sin_cuota_real_en_ultima_consulta"},
            "cuotas": {},
        }
        self.assertFalse(cuotas.fixture_necesita_actualizacion(meta, anterior, self.ahora))

    def test_reconsulta_mercado_sin_cuota_al_vencer_el_cooldown(self):
        meta = {"mercados_solicitados": ["Menos de 3.5 goles"]}
        anterior = {
            "ultima_consulta_en": (self.ahora - timedelta(minutes=16)).isoformat(),
            "estado_mercados": {"Menos de 3.5 goles": "sin_cuota_real_en_ultima_consulta"},
            "cuotas": {},
        }
        self.assertTrue(cuotas.fixture_necesita_actualizacion(meta, anterior, self.ahora))

    def test_cuota_confirmada_vencida_se_actualiza_aunque_otro_mercado_no_tenga_cuota(self):
        meta = {"mercados_solicitados": ["Menos de 3.5 goles", "Más de 2.5 goles"]}
        anterior = {
            "ultima_consulta_en": (self.ahora - timedelta(minutes=2)).isoformat(),
            "cuotas": {
                "Menos de 3.5 goles": {
                    "estado": "confirmada",
                    "confirmada_en": (self.ahora - timedelta(minutes=20)).isoformat(),
                }
            },
        }
        self.assertTrue(cuotas.fixture_necesita_actualizacion(meta, anterior, self.ahora))

    def test_respuesta_contiene_1xbet_por_id_o_nombre(self):
        self.assertTrue(cuotas.respuesta_contiene_1xbet(
            [{"bookmakers": [{"id": 8, "name": "1xBet"}]}], 8
        ))
        self.assertTrue(cuotas.respuesta_contiene_1xbet(
            [{"bookmakers": [{"id": 999, "name": "1xBet"}]}], 8
        ))
        self.assertFalse(cuotas.respuesta_contiene_1xbet(
            [{"bookmakers": [{"id": 32, "name": "Betano"}]}], 8
        ))

    def test_consulta_dirigida_a_1xbet_si_no_aparece_en_multi_casa(self):
        multi = [{"bookmakers": [{"id": 32, "name": "Betano"}]}]
        directa = [{"bookmakers": [{"id": 8, "name": "1xBet"}]}]
        with patch.object(cuotas, "consultar", side_effect=[(multi, "4000"), (directa, "3999")]) as mock:
            respuesta, restantes, diagnostico = cuotas.consultar_odds_con_fallback_1xbet(123, 8, "key")
        self.assertEqual(mock.call_count, 2)
        self.assertEqual(mock.call_args_list[1].args[0], "/odds")
        self.assertEqual(mock.call_args_list[1].args[1], {"fixture": 123, "bookmaker": 8})
        self.assertTrue(diagnostico["consulta_dirigida_1xbet"])
        self.assertTrue(diagnostico["1xbet_en_respuesta_dirigida"])
        self.assertEqual(restantes, "3999")
        self.assertTrue(cuotas.respuesta_contiene_1xbet(respuesta, 8))

    def test_no_repite_consulta_dirigida_si_1xbet_ya_esta_en_multi(self):
        multi = [{"bookmakers": [{"id": 8, "name": "1xBet"}]}]
        with patch.object(cuotas, "consultar", return_value=(multi, "4000")) as mock:
            _, _, diagnostico = cuotas.consultar_odds_con_fallback_1xbet(123, 8, "key")
        self.assertEqual(mock.call_count, 1)
        self.assertFalse(diagnostico["consulta_dirigida_1xbet"])

    def test_prioriza_liga_con_historial_real_1xbet_sin_mezclar_paises(self):
        fixtures = {
            "101": {"fixture_id": 101, "fecha": (self.ahora + timedelta(hours=1)).isoformat(),
                    "liga": "Premier League", "pais_liga": "Inglaterra",
                    "mercados_solicitados": ["Menos de 3.5 goles"]},
            "202": {"fixture_id": 202, "fecha": (self.ahora + timedelta(hours=2)).isoformat(),
                    "liga": "Premier League", "pais_liga": "Otro país",
                    "mercados_solicitados": ["Menos de 3.5 goles"]},
        }
        anteriores = {
            "900": {"liga": "Premier League", "pais_liga": "Inglaterra",
                    "cuotas": {"Menos de 3.5 goles": {"estado": "caducada",
                    "casa": "1xBet", "bookmaker_id": 11, "cuota": 1.8}}},
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, anteriores, self.ahora, limite=1)
        self.assertEqual(list(lote), ["101"])

    def test_prioriza_colombia_sin_eliminar_filtros_ni_historial(self):
        fixtures = {
            "101": {"fixture_id": 101, "fecha": (self.ahora + timedelta(hours=1)).isoformat(),
                    "liga": "Premier League", "pais_liga": "Inglaterra",
                    "mercados_solicitados": ["Menos de 3.5 goles"]},
            "1656656": {"fixture_id": 1656656, "fecha": (self.ahora + timedelta(hours=2)).isoformat(),
                        "liga": "Copa Colombia", "pais_liga": "Colombia",
                        "mercados_solicitados": ["Menos de 3.5 goles"]},
        }
        anteriores = {
            "900": {"liga": "Premier League", "pais_liga": "Inglaterra",
                    "cuotas": {"Menos de 3.5 goles": {"estado": "caducada",
                    "bookmaker_id": 8, "cuota": 1.8}}},
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, anteriores, self.ahora, limite=1)
        self.assertEqual(list(lote), ["1656656"])

    def test_limite_del_selector_nunca_supera_doce(self):
        fixtures = {
            str(i): {"fixture_id": i, "fecha": (self.ahora + timedelta(hours=i)).isoformat(),
                     "mercados_solicitados": ["Menos de 3.5 goles"]}
            for i in range(1, 15)
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, {}, self.ahora, limite=50)
        self.assertEqual(len(lote), 12)

    def test_cobertura_distingue_una_deteccion_de_recuperacion_confirmada(self):
        primera = cuotas.actualizar_estado_cobertura({}, [
            {"1xbet_en_respuesta": True, "mercados_1xbet_mapeados": []}
        ])
        self.assertEqual(primera["estado"], "1xbet_detectado_pendiente_segunda_confirmacion")
        segunda = cuotas.actualizar_estado_cobertura({"cobertura_1xbet": primera}, [
            {"1xbet_en_respuesta": True, "mercados_1xbet_mapeados": ["Más de 2.5 goles"]}
        ])
        self.assertEqual(segunda["estado"], "recuperada_confirmada")
        self.assertEqual(segunda["cuotas_nuevas_1xbet_en_ejecucion"], 1)

    def test_ejecucion_sin_1xbet_reinicia_racha_positiva(self):
        estado = cuotas.actualizar_estado_cobertura({"cobertura_1xbet": {
            "ejecuciones_con_1xbet_consecutivas": 1,
            "ejecuciones_sin_1xbet_consecutivas": 0,
        }}, [{"1xbet_en_respuesta": False, "mercados_1xbet_mapeados": []}])
        self.assertEqual(estado["estado"], "sin_cobertura_1xbet_en_muestra")
        self.assertEqual(estado["ejecuciones_con_1xbet_consecutivas"], 0)
        self.assertEqual(estado["ejecuciones_sin_1xbet_consecutivas"], 1)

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


    def test_estado_distingue_1xbet_de_referencias(self):
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(0, 12),
            "solo_referencias_actualizadas_sin_1xbet",
        )
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(3, 12),
            "cuotas_1xbet_y_referencias_actualizadas",
        )
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(2, 0),
            "cuotas_1xbet_actualizadas",
        )
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(0, 0),
            "sin_cuotas_1xbet_nuevas_memoria_conservada",
        )
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(0, 0, True),
            "limite_api_429_cuotas_conservadas",
        )

    def test_fixtures_sin_1xbet_rotan_por_ultima_consulta(self):
        fixtures = {
            str(i): {
                "fixture_id": i,
                "fecha": (self.ahora + timedelta(hours=i)).isoformat(),
                "mercados_solicitados": ["Menos de 3.5 goles"],
            }
            for i in range(1, 4)
        }
        anteriores = {
            "1": {"ultima_consulta_en": (self.ahora - timedelta(minutes=2)).isoformat()},
            "2": {"ultima_consulta_en": (self.ahora - timedelta(minutes=20)).isoformat()},
            "3": {"ultima_consulta_en": (self.ahora - timedelta(minutes=1)).isoformat()},
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, anteriores, self.ahora, limite=1)
        self.assertEqual(list(lote), ["2"])

    def test_cuota_confirmada_caduca_despues_de_diez_minutos(self):
        ahora = self.ahora
        payload = {"partidos": {"1": {"cuotas": {
            "Menos de 3.5 goles": {
                "estado": "confirmada",
                "cuota": 1.85,
                "confirmada_en": (ahora - timedelta(minutes=11)).isoformat(),
            }
        }}}}
        resultado = cuotas.marcar_cuotas_caducadas(payload, ahora)
        dato = resultado["partidos"]["1"]["cuotas"]["Menos de 3.5 goles"]
        self.assertEqual(dato["estado"], "caducada")
        self.assertEqual(dato["cuota"], 1.85)


    def test_guardar_cuotas_no_incluye_referencias_externas(self):
        with tempfile.TemporaryDirectory() as carpeta:
            destino = Path(carpeta) / "cuotas_1xbet.json"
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


    def test_prioriza_colombia_desde_campo_pais_del_motor_y_conserva_filtros(self):
        colombia = self.oportunidad(1656656, horas=2, prob=82.6)
        colombia.update({"pais": "Colombia", "liga": "Copa Colombia"})
        europa = self.oportunidad(101, horas=1, prob=75)
        europa.update({"pais": "Francia", "liga": "Ligue 1"})
        no_validada = self.oportunidad(102, validada=False)
        no_validada.update({"pais": "Colombia"})
        baja_probabilidad = self.oportunidad(103, prob=64.9)
        baja_probabilidad.update({"pais": "Colombia"})
        mercado_no_cotizable = self.oportunidad(104, mercado="Más de 2.5 tarjetas")
        mercado_no_cotizable.update({"pais": "Colombia"})
        fuera_horizonte = self.oportunidad(105, horas=169)
        fuera_horizonte.update({"pais": "Colombia"})

        fixtures = cuotas.construir_fixtures_candidatos(
            [europa, colombia, no_validada, baja_probabilidad,
             mercado_no_cotizable, fuera_horizonte],
            self.ahora,
        )
        self.assertEqual(fixtures["1656656"]["pais_liga"], "Colombia")
        self.assertEqual(set(fixtures), {"101", "1656656"})
        lote = cuotas.seleccionar_lote_cuotas(
            fixtures, {}, self.ahora, limite=1
        )
        self.assertEqual(list(lote), ["1656656"])



class PruebasSeguimientoTelegramPendiente(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc)

    def test_recupera_selecciones_1xbet_pendientes_y_omite_cerradas_o_fuera_horizonte(self):
        with tempfile.TemporaryDirectory() as carpeta:
            archivo = Path(carpeta) / "estado.json"
            datos = {"predicciones": [
                {"fixture_id": 101, "fecha": "2026-12-23T14:45:00-05:00",
                 "local": "Ross County", "visitante": "Montrose",
                 "mercado": "Menos de 3.5 goles", "probabilidad": 66.8,
                 "cuota_casa": "1xBet", "cuota_bookmaker_id": 11, "estado": "PENDIENTE"},
                {"fixture_id": 102, "fecha": "2026-12-23T14:45:00-05:00",
                 "mercado": "Más de 2.5 goles", "cuota_casa": "1xBet",
                 "cuota_bookmaker_id": 11, "estado": "GANADA"},
                {"fixture_id": 103, "fecha": "2027-01-01T14:45:00-05:00",
                 "mercado": "Más de 2.5 goles", "cuota_casa": "1xBet",
                 "cuota_bookmaker_id": 11, "estado": "PENDIENTE"},
                {"fixture_id": 104, "fecha": "2026-12-23T14:45:00-05:00",
                 "mercado": "Más de 2.5 goles", "cuota_casa": "Bet365",
                 "cuota_bookmaker_id": 8, "estado": "PENDIENTE"},
            ]}
            archivo.write_text(json.dumps(datos), encoding="utf-8")
            seguimiento = cuotas.construir_fixtures_seguimiento_telegram(archivo, self.ahora)
        self.assertEqual(list(seguimiento), ["101"])
        self.assertEqual(seguimiento["101"]["mercados_solicitados"], ["Menos de 3.5 goles"])
        self.assertTrue(seguimiento["101"]["prioridad_seguimiento"])

    def test_seguimiento_telegram_tiene_prioridad_sobre_nuevas_oportunidades(self):
        enviada = {
            "101": {"fixture_id": 101, "fecha": (self.ahora + timedelta(hours=4)).isoformat(),
                    "mercados_solicitados": ["Menos de 3.5 goles"],
                    "prioridad_seguimiento": True},
        }
        nuevas = {
            str(i): {"fixture_id": i, "fecha": (self.ahora + timedelta(hours=i)).isoformat(),
                     "mercados_solicitados": ["Más de 2.5 goles"],
                     "prioridad_probabilidad": 99}
            for i in range(1, 15)
        }
        lote = cuotas.seleccionar_lote_cuotas(
            {**nuevas, **enviada}, {}, self.ahora, limite=1
        )
        self.assertEqual(list(lote), ["101"])

    def test_integracion_conserva_otros_mercados_del_mismo_partido(self):
        existentes = {"101": {"mercados_solicitados": ["Más de 2.5 goles"],
                              "oportunidades_prioritarias": []}}
        seguimiento = {"101": {"mercados_solicitados": ["Menos de 3.5 goles"],
                               "oportunidades_prioritarias": [],
                               "prioridad_seguimiento": True,
                               "selecciones_telegram_pendientes": 1}}
        unido = cuotas.integrar_fixtures_seguimiento(existentes, seguimiento)
        self.assertEqual(unido["101"]["mercados_solicitados"],
                         ["Más de 2.5 goles", "Menos de 3.5 goles"])
        self.assertTrue(unido["101"]["prioridad_seguimiento"])


    def test_cargar_oportunidades_nebula_solo_para_cuotas_y_sin_resultados_cerrados(self):
        ahora = datetime(2027, 1, 2, 20, 0, tzinfo=timezone.utc)
        datos = {"pronosticos": [
            {"modelo_version": "independiente_v4_sin_cuotas", "fixture_id": "1",
             "fecha": "2027-01-03T12:00:00+00:00", "local": "Local", "visitante": "Visita",
             "mercado": "Más de 1.5 goles", "probabilidad_cerebro": 72.0, "resultado": None},
            {"modelo_version": "independiente_v4_sin_cuotas", "fixture_id": "2",
             "fecha": "2027-01-03T12:00:00+00:00", "mercado": "Más de 1.5 goles",
             "probabilidad_cerebro": 72.0, "resultado": 1},
            {"modelo_version": "independiente_v4_sin_cuotas", "fixture_id": "3",
             "fecha": "2027-01-03T12:00:00+00:00", "mercado": "Más de 1.5 goles",
             "probabilidad_cerebro": 60.0, "resultado": None},
        ]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cerebro_sombra.json"
            path.write_text(json.dumps(datos), encoding="utf-8")
            with patch.object(cuotas, "ENTRADA_NEBULA", path):
                found = cuotas.cargar_oportunidades_nebula(ahora, horizonte_horas=72)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["fixture_id"], "1")
        self.assertEqual(found[0]["origen_modelo"], "NEBULA_SOMBRA")
        self.assertFalse(found[0]["probabilidad_validada"])
        self.assertTrue(found[0]["solo_investigacion_cuotas"])

    def test_nebula_sombra_puede_consultar_tiros_solo_en_modo_investigacion(self):
        ahora = datetime(2027, 1, 2, 20, 0, tzinfo=timezone.utc)
        candidatos = [{
            "fixture_id": "999", "fecha": "2027-01-03T12:00:00+00:00",
            "local": "Local", "visitante": "Visita", "mercado": "Más de 18.5 tiros totales",
            "probabilidad": 70.0, "origen_modelo": "NEBULA_SOMBRA",
            "solo_investigacion_cuotas": True, "probabilidad_validada": False,
        }]
        fixtures = cuotas.construir_fixtures_candidatos(candidatos, ahora, horizonte_horas=72)
        self.assertIn("999", fixtures)
        self.assertIn("Más de 18.5 tiros totales", fixtures["999"]["mercados_solicitados"])


if __name__ == "__main__":
    unittest.main()
