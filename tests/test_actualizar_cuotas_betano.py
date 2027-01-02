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

    def test_mapear_tarjetas_y_faltas_solo_en_mercados_generales_inequivocos(self):
        self.assertEqual(cuotas.mapear_mercado("Total Cards", "Over 3.5"), "Más de 3.5 tarjetas totales")
        self.assertEqual(cuotas.mapear_mercado("Total Yellow Cards", "Under 4.5"), "Menos de 4.5 tarjetas amarillas")
        self.assertEqual(cuotas.mapear_mercado("Total Fouls", "Over 21.5"), "Más de 21.5 faltas totales")
        self.assertIsNone(cuotas.mapear_mercado("Team Total Cards", "Over 1.5"))
        self.assertIsNone(cuotas.mapear_mercado("Fouls Committed Interval", "Over 4.5"))
        self.assertEqual(cuotas.mapear_mercado("Total Offsides", "Over 2.5"), "Más de 2.5 fueras de juego")
        self.assertEqual(cuotas.mapear_mercado("Goalkeeper Saves", "Over 3.5"), "Más de 3.5 paradas de portero")
        self.assertIsNone(cuotas.mapear_mercado("Player Offsides", "Over 1.5"))
        self.assertIsNone(cuotas.mapear_mercado("Home Goalkeeper Saves", "Over 2.5"))

    def test_tarjetas_y_faltas_genericas_son_cotizables_sin_mezclar_subtipos(self):
        self.assertTrue(cuotas.mercado_cotizable("Más de 3.5 tarjetas totales"))
        self.assertTrue(cuotas.mercado_cotizable("Menos de 4.5 tarjetas amarillas"))
        self.assertTrue(cuotas.mercado_cotizable("Más de 21.5 faltas totales"))
        self.assertFalse(cuotas.mercado_cotizable("Más de 2.5 tarjetas rojas"))
        self.assertTrue(cuotas.mercado_cotizable("Más de 2.5 fueras de juego"))
        self.assertTrue(cuotas.mercado_cotizable("Más de 3.5 paradas de portero"))

    def test_radar_guarda_mercados_reconocidos_aunque_no_estuvieran_solicitados_por_el_modelo(self):
        solicitados = ["Menos de 3.5 goles"]
        self.assertTrue(cuotas.mercado_debe_guardarse_en_radar("Más de 8.5 córners", solicitados))
        self.assertTrue(cuotas.mercado_debe_guardarse_en_radar("Más de 3.5 tarjetas totales", solicitados))
        self.assertTrue(cuotas.mercado_debe_guardarse_en_radar("Más de 20.5 tiros totales", solicitados))
        self.assertTrue(cuotas.mercado_debe_guardarse_en_radar("Más de 21.5 faltas totales", solicitados))
        self.assertFalse(cuotas.mercado_debe_guardarse_en_radar("Más de 2.5 tarjetas rojas", solicitados))

    def test_incluye_analisis_no_validado_sin_habilitar_publicacion(self):
        oportunidades = [
            self.oportunidad(1),
            self.oportunidad(2, validada=False),
            self.oportunidad(3, horas=170),
            self.oportunidad(6, horas=167),
            self.oportunidad(4, mercado="Menos de 2.5 tarjetas rojas"),
            self.oportunidad(5, prob=64.9),
        ]
        fixtures = cuotas.construir_fixtures_candidatos(oportunidades, self.ahora)
        self.assertEqual(list(fixtures), ["1", "2", "6"])
        self.assertEqual(fixtures["2"]["mercados_validados_para_publicacion"], [])
        self.assertEqual(fixtures["1"]["mercados_solicitados"], ["Menos de 3.5 goles"])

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

    def test_radar_agrupa_todas_las_familias_sin_validarlas_automaticamente(self):
        mercados = [
            "Más de 2.5 goles", "Ambos marcan: Sí", "Doble oportunidad 1X",
            "Más de 8.5 córners", "Más de 3.5 tarjetas amarillas",
            "Más de 20.5 tiros totales", "Más de 7.5 disparos a puerta",
            "Más de 24.5 faltas",
        ]
        oportunidades = [self.oportunidad(30, mercado=m, validada=False) for m in mercados]
        oportunidades[0]["probabilidad_validada"] = True
        oportunidades[0]["validacion_predictiva_activa"] = True
        fixtures = cuotas.construir_fixtures_candidatos(oportunidades, self.ahora)
        meta = fixtures["30"]
        self.assertEqual(set(meta["mercados_solicitados"]), set(mercados) - {mercados[7]})
        self.assertIn(mercados[4], meta["mercados_solicitados"])
        self.assertNotIn(mercados[7], meta["mercados_solicitados"])
        self.assertEqual(set(meta["familias_mercado"]), {
            "goles", "ambos_marcan", "resultado", "corners", "disparos", "tarjetas",
        })
        self.assertEqual(meta["mercados_validados_para_publicacion"], [mercados[0]])

    def test_prioriza_ventana_telegram_y_cuota_justa_compatible(self):
        cercano_compatible = self.oportunidad(11, horas=20, prob=76)
        cercano_compatible["cuota_justa"] = 1.72
        cercano_no_compatible = self.oportunidad(12, horas=10, prob=88)
        cercano_no_compatible["cuota_justa"] = 1.32
        referencia = self.oportunidad(13, horas=100, prob=95)
        referencia["cuota_justa"] = 1.90
        fixtures = cuotas.construir_fixtures_candidatos(
            [cercano_no_compatible, referencia, cercano_compatible], self.ahora
        )
        lote = cuotas.seleccionar_lote_cuotas(fixtures, {}, self.ahora, limite=1)
        self.assertEqual(list(lote), ["11"])
        self.assertTrue(fixtures["11"]["elegible_telegram"])
        self.assertEqual(fixtures["11"]["modo_captura"], "telegram_0_72h")

    def test_prioriza_partidos_mas_proximos_antes_de_los_de_48_a_72_horas(self):
        cercano = self.oportunidad(21, horas=12)
        cercano["cuota_justa"] = 1.60
        posterior = self.oportunidad(22, horas=50)
        posterior["cuota_justa"] = 2.10
        fixtures = cuotas.construir_fixtures_candidatos(
            [posterior, cercano], self.ahora
        )
        lote = cuotas.seleccionar_lote_cuotas(
            fixtures, {}, self.ahora, limite=1
        )
        self.assertEqual(list(lote), ["21"])
        self.assertEqual(fixtures["21"]["prioridad_horizonte_cuota"], 0)
        self.assertEqual(fixtures["22"]["prioridad_horizonte_cuota"], 2)

    def test_entre_72_y_168_horas_solo_es_referencia(self):
        oportunidad = self.oportunidad(14, horas=100)
        oportunidad["cuota_justa"] = 1.90
        fixtures = cuotas.construir_fixtures_candidatos([oportunidad], self.ahora)
        self.assertFalse(fixtures["14"]["elegible_telegram"])
        self.assertEqual(fixtures["14"]["modo_captura"], "solo_referencia_72_168h")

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

    def test_respuesta_contiene_betano_por_id_o_nombre(self):
        self.assertTrue(cuotas.respuesta_contiene_betano(
            [{"bookmakers": [{"id": 32, "name": "Betano"}]}], 32
        ))
        self.assertTrue(cuotas.respuesta_contiene_betano(
            [{"bookmakers": [{"id": 999, "name": "Betano"}]}], 32
        ))
        self.assertFalse(cuotas.respuesta_contiene_betano(
            [{"bookmakers": [{"id": 8, "name": "Bet365"}]}], 32
        ))

    def test_consulta_dirigida_a_betano_si_no_aparece_en_multi_casa(self):
        multi = [{"bookmakers": [{"id": 8, "name": "Bet365"}]}]
        directa = [{"bookmakers": [{"id": 32, "name": "Betano"}]}]
        with patch.object(cuotas, "consultar", side_effect=[(multi, "4000"), (directa, "3999")]) as mock:
            respuesta, restantes, diagnostico = cuotas.consultar_odds_con_fallback_betano(123, 32, "key")
        self.assertEqual(mock.call_count, 2)
        self.assertEqual(mock.call_args_list[1].args[0], "/odds")
        self.assertEqual(mock.call_args_list[1].args[1], {"fixture": 123, "bookmaker": 32})
        self.assertTrue(diagnostico["consulta_dirigida_betano"])
        self.assertTrue(diagnostico["betano_en_respuesta_dirigida"])
        self.assertEqual(restantes, "3999")
        self.assertTrue(cuotas.respuesta_contiene_betano(respuesta, 32))

    def test_no_repite_consulta_dirigida_si_betano_ya_esta_en_multi(self):
        multi = [{"bookmakers": [{"id": 32, "name": "Betano"}]}]
        with patch.object(cuotas, "consultar", return_value=(multi, "4000")) as mock:
            _, _, diagnostico = cuotas.consultar_odds_con_fallback_betano(123, 32, "key")
        self.assertEqual(mock.call_count, 1)
        self.assertFalse(diagnostico["consulta_dirigida_betano"])

    def test_prioriza_liga_con_historial_real_betano_sin_mezclar_paises(self):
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
                    "bookmaker_id": 32, "cuota": 1.8}}},
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, anteriores, self.ahora, limite=1)
        self.assertEqual(list(lote), ["101"])

    def test_limite_del_selector_nunca_supera_diez(self):
        fixtures = {
            str(i): {"fixture_id": i, "fecha": (self.ahora + timedelta(hours=i)).isoformat(),
                     "mercados_solicitados": ["Menos de 3.5 goles"]}
            for i in range(1, 15)
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, {}, self.ahora, limite=50)
        self.assertEqual(len(lote), 10)

    def test_diagnostico_refleja_solo_partidos_de_la_ejecucion_actual(self):
        muestra_actual = [
            {"fixture_id": "nuevo", "betano_en_respuesta": True,
             "mercados_betano_mapeados": ["Más de 1.5 goles"]}
        ]
        diagnostico = cuotas.construir_diagnostico_ejecucion(
            muestra_actual, self.ahora.isoformat(), 32
        )
        self.assertEqual(diagnostico["partidos_muestreados"], 1)
        self.assertEqual(diagnostico["partidos_con_betano"], 1)
        self.assertEqual([x["fixture_id"] for x in diagnostico["partidos"]], ["nuevo"])

    def test_cobertura_distingue_una_deteccion_de_recuperacion_confirmada(self):
        primera = cuotas.actualizar_estado_cobertura({}, [
            {"betano_en_respuesta": True, "mercados_betano_mapeados": []}
        ])
        self.assertEqual(primera["estado"], "betano_detectado_pendiente_segunda_confirmacion")
        segunda = cuotas.actualizar_estado_cobertura({"cobertura_betano": primera}, [
            {"betano_en_respuesta": True, "mercados_betano_mapeados": ["Más de 2.5 goles"]}
        ])
        self.assertEqual(segunda["estado"], "recuperada_confirmada")
        self.assertEqual(segunda["cuotas_nuevas_betano_en_ejecucion"], 1)

    def test_ejecucion_sin_betano_reinicia_racha_positiva(self):
        estado = cuotas.actualizar_estado_cobertura({"cobertura_betano": {
            "ejecuciones_con_betano_consecutivas": 1,
            "ejecuciones_sin_betano_consecutivas": 0,
        }}, [{"betano_en_respuesta": False, "mercados_betano_mapeados": []}])
        self.assertEqual(estado["estado"], "sin_cobertura_betano_en_muestra")
        self.assertEqual(estado["ejecuciones_con_betano_consecutivas"], 0)
        self.assertEqual(estado["ejecuciones_sin_betano_consecutivas"], 1)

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


    def test_estado_distingue_betano_de_referencias(self):
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(0, 12),
            "solo_referencias_actualizadas_sin_betano",
        )
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(3, 12),
            "cuotas_betano_y_referencias_actualizadas",
        )
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(2, 0),
            "cuotas_betano_actualizadas",
        )
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(0, 0),
            "sin_cuotas_betano_nuevas_memoria_conservada",
        )
        self.assertEqual(
            cuotas.estado_actualizacion_cuotas(0, 0, True),
            "limite_api_429_cuotas_conservadas",
        )

    def test_fixtures_sin_betano_rotan_por_ultima_consulta(self):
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
            "2": {"ultima_consulta_en": (self.ahora - timedelta(minutes=8)).isoformat()},
            "3": {"ultima_consulta_en": (self.ahora - timedelta(minutes=1)).isoformat()},
        }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, anteriores, self.ahora, limite=1)
        self.assertEqual(list(lote), ["2"])

    def test_cuota_confirmada_sigue_vigente_hasta_sesenta_minutos(self):
        ahora = self.ahora
        payload = {"partidos": {"1": {"cuotas": {
            "Menos de 3.5 goles": {
                "estado": "confirmada",
                "cuota": 1.85,
                "confirmada_en": (ahora - timedelta(minutes=59)).isoformat(),
            }
        }}}}
        resultado = cuotas.marcar_cuotas_caducadas(payload, ahora)
        dato = resultado["partidos"]["1"]["cuotas"]["Menos de 3.5 goles"]
        self.assertEqual(dato["estado"], "confirmada")
        self.assertEqual(dato["cuota"], 1.85)

    def test_cuota_confirmada_caduca_despues_de_sesenta_minutos(self):
        ahora = self.ahora
        payload = {"partidos": {"1": {"cuotas": {
            "Menos de 3.5 goles": {
                "estado": "confirmada",
                "cuota": 1.85,
                "confirmada_en": (ahora - timedelta(minutes=61)).isoformat(),
            }
        }}}}
        resultado = cuotas.marcar_cuotas_caducadas(payload, ahora)
        dato = resultado["partidos"]["1"]["cuotas"]["Menos de 3.5 goles"]
        self.assertEqual(dato["estado"], "en_cuarentena")
        self.assertEqual(dato["cuota"], 1.85)
        self.assertEqual(dato["vigencia"], "requiere_reconfirmacion")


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



    def test_cuota_confirmada_pasa_a_cuarentena_despues_de_sesenta_minutos(self):
        payload = {"partidos": {"1": {"cuotas": {
            "Menos de 3.5 goles": {
                "estado": "confirmada", "cuota": 1.85,
                "confirmada_en": (self.ahora - timedelta(minutes=61)).isoformat(),
            }
        }}}}
        resultado = cuotas.marcar_cuotas_caducadas(payload, self.ahora)
        dato = resultado["partidos"]["1"]["cuotas"]["Menos de 3.5 goles"]
        self.assertEqual(dato["estado"], "en_cuarentena")
        self.assertEqual(dato["cuota"], 1.85)
        self.assertEqual(dato["vigencia"], "requiere_reconfirmacion")

    def test_cuota_en_cuarentena_pasa_a_sin_reconfirmar_si_no_aparece(self):
        anterior = {"Menos de 3.5 goles": {
            "estado": "en_cuarentena", "cuota": 1.91,
            "confirmada_en": (self.ahora - timedelta(hours=2)).isoformat(),
        }}
        resultado = cuotas.marcar_cuotas_no_reconfirmadas(
            anterior, ["Menos de 3.5 goles"], set(),
            self.ahora.isoformat(), "Betano no devolvió el mercado",
        )
        self.assertEqual(resultado["Menos de 3.5 goles"]["estado"], "sin_reconfirmar")
        self.assertEqual(resultado["Menos de 3.5 goles"]["cuota"], 1.91)

    def test_cambio_de_cuota_conserva_precio_anterior(self):
        anterior = {"Menos de 3.5 goles": {
            "estado": "confirmada", "cuota": 1.91,
            "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat(),
        }}
        nueva = {"Menos de 3.5 goles": {
            "estado": "confirmada", "cuota": 1.75,
            "confirmada_en": self.ahora.isoformat(),
        }}
        fusionadas = cuotas.fusionar_cuotas_con_historial(anterior, nueva)
        dato = fusionadas["Menos de 3.5 goles"]
        self.assertEqual(dato["cuota"], 1.75)
        self.assertEqual(dato["historial_cuotas"][0]["cuota"], 1.91)

    def test_rotacion_atiende_snapshot_mas_antiguo_antes_de_cuota_justa(self):
        ahora = self.ahora
        fixtures = {
            "1": {"fixture_id": 1, "fecha": (ahora + timedelta(hours=4)).isoformat(),
                  "prioridad_horizonte_cuota": 1, "prioridad_cuota_compatible": True,
                  "prioridad_cuota_justa": 2.20,
                  "mercados_solicitados": ["Menos de 3.5 goles"]},
            "2": {"fixture_id": 2, "fecha": (ahora + timedelta(hours=5)).isoformat(),
                  "prioridad_horizonte_cuota": 1, "prioridad_cuota_compatible": True,
                  "prioridad_cuota_justa": 1.70,
                  "mercados_solicitados": ["Menos de 3.5 goles"]},
        }
        anteriores = {}
        for fixture_id, minutos in (("1", 20), ("2", 50)):
            anteriores[fixture_id] = {
                "cuotas": {"Menos de 3.5 goles": {
                    "cuota": 1.8, "bookmaker_id": 32, "estado": "confirmada",
                    "confirmada_en": (ahora - timedelta(minutes=minutos)).isoformat(),
                }}
            }
        lote = cuotas.seleccionar_lote_cuotas(fixtures, anteriores, ahora, limite=1)
        self.assertEqual(list(lote), ["2"])

    def test_selector_prioriza_partidos_con_cuotas_guardadas_en_misma_ventana(self):
        ahora = self.ahora
        fixtures = {
            "1": {"fixture_id": 1, "fecha": (ahora + timedelta(hours=3)).isoformat(),
                  "prioridad_horizonte_cuota": 1, "prioridad_cuota_compatible": True,
                  "mercados_solicitados": ["Menos de 3.5 goles"]},
            "2": {"fixture_id": 2, "fecha": (ahora + timedelta(hours=4)).isoformat(),
                  "prioridad_horizonte_cuota": 1, "prioridad_cuota_compatible": True,
                  "mercados_solicitados": ["Menos de 3.5 goles"]},
        }
        anteriores = {"2": {"cuotas": {"Menos de 3.5 goles": {
            "cuota": 1.8, "bookmaker_id": 32, "estado": "en_cuarentena"
        }}}}
        lote = cuotas.seleccionar_lote_cuotas(fixtures, anteriores, ahora, limite=1)
        self.assertEqual(list(lote), ["2"])


    def test_archivo_central_acepta_sello_de_cuota_un_segundo_despues_del_inicio(self):
        oportunidad = {
            "fixture_id": 78,
            "fecha": (self.ahora + timedelta(hours=4)).isoformat(),
            "local": "Local 78", "visitante": "Visitante 78", "liga": "Liga",
            "mercado": "Menos de 3.5 goles", "probabilidad": 70.0,
            "validacion_predictiva_activa": True, "probabilidad_validada": True,
        }
        cuota = {
            "cuota": 1.80, "estado": "confirmada",
            "confirmada_en": (self.ahora + timedelta(seconds=1)).isoformat(),
        }
        resultado = cuotas.construir_archivo_oportunidades_confirmadas(
            [oportunidad], ["Menos de 3.5 goles"],
            {"partidos": {"78": {"cuotas": {"Menos de 3.5 goles": cuota}}}},
            {}, self.ahora
        )
        self.assertEqual(resultado["total"], 1)
        self.assertTrue(resultado["oportunidades"][0]["vigente"])

    def test_archivo_central_rechaza_sello_mas_de_dos_minutos_en_el_futuro(self):
        oportunidad = {
            "fixture_id": 79,
            "fecha": (self.ahora + timedelta(hours=4)).isoformat(),
            "local": "Local 79", "visitante": "Visitante 79", "liga": "Liga",
            "mercado": "Menos de 3.5 goles", "probabilidad": 70.0,
            "validacion_predictiva_activa": True, "probabilidad_validada": True,
        }
        cuota = {
            "cuota": 1.80, "estado": "confirmada",
            "confirmada_en": (self.ahora + timedelta(minutes=3)).isoformat(),
        }
        resultado = cuotas.construir_archivo_oportunidades_confirmadas(
            [oportunidad], ["Menos de 3.5 goles"],
            {"partidos": {"79": {"cuotas": {"Menos de 3.5 goles": cuota}}}},
            {}, self.ahora
        )
        self.assertEqual(resultado["total"], 0)

    def test_archivo_central_persiste_oportunidad_confirmada_y_caduca_sin_borrarla(self):
        oportunidad = {
            "fixture_id": 77,
            "fecha": (self.ahora + timedelta(hours=4)).isoformat(),
            "local": "Local 77", "visitante": "Visitante 77", "liga": "Liga",
            "mercado": "Menos de 3.5 goles", "probabilidad": 70.0,
            "validacion_predictiva_activa": True, "probabilidad_validada": True,
        }
        cuota = {
            "cuota": 1.80, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat(),
        }
        cuotas_resultado = {"partidos": {"77": {"cuotas": {"Menos de 3.5 goles": cuota}}}}
        archivo = cuotas.construir_archivo_oportunidades_confirmadas(
            [oportunidad], ["Menos de 3.5 goles"], cuotas_resultado, {}, self.ahora
        )
        self.assertEqual(archivo["total"], 1)
        self.assertTrue(archivo["oportunidades"][0]["vigente"])
        self.assertEqual(archivo["oportunidades"][0]["precio"], 1.80)

        registro_guardado = archivo["oportunidades"][0]
        archivo_vencido = cuotas.construir_archivo_oportunidades_confirmadas(
            [], ["Menos de 3.5 goles"], {"partidos": {}},
            {registro_guardado["clave"]: registro_guardado},
            self.ahora + timedelta(minutes=70)
        )
        self.assertEqual(archivo_vencido["total"], 1)
        self.assertFalse(archivo_vencido["oportunidades"][0]["vigente"])
        self.assertTrue(archivo_vencido["oportunidades"][0]["requiere_reconfirmacion"])
        self.assertEqual(archivo_vencido["oportunidades"][0]["precio"], 1.80)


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

if __name__ == "__main__":
    unittest.main()
