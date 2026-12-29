import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone, timedelta

import alertas_telegram
import actualizar_cuotas_1xbet


class AlertasTelegramTests(unittest.TestCase):
    def test_hashes_archivados_no_reaparecen_como_envios_activos(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "alertas.json"
            ruta.write_text(json.dumps({
                "enviadas_archivadas": ["hash-antiguo"],
                "historial_envios_archivado": [{"fixture_id": 1}],
            }), encoding="utf-8")
            with patch.object(alertas_telegram, "ARCHIVO_ESTADO", ruta):
                alertas_telegram.guardar_estado({"hash-antiguo"}, [], None)
            estado = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertEqual(estado["enviadas"], [])
            self.assertEqual(estado["enviadas_archivadas"], ["hash-antiguo"])


    def test_archivadas_solas_no_bloquean_el_cupo_legacy(self):
        enviadas_activas = set()
        enviadas_archivadas = {"hash-antiguo-1", "hash-antiguo-2"}
        self.assertTrue(enviadas_archivadas)
        self.assertFalse(alertas_telegram.debe_bloquear_cupo_legacy(
            enviadas_activas, [], None
        ))

    def test_envios_activos_sin_historial_si_bloquean_por_seguridad(self):
        self.assertTrue(alertas_telegram.debe_bloquear_cupo_legacy(
            {"hash-activo"}, [], None
        ))

    def test_historial_con_fecha_evitable_no_activa_bloqueo_legacy(self):
        self.assertFalse(alertas_telegram.debe_bloquear_cupo_legacy(
            {"hash-activo"}, [{"enviada_en": "2026-12-20T10:00:00+00:00"}], None
        ))

    def setUp(self):
        self.ahora = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        self.base = {
            "fixture_id": 123,
            "fecha": (self.ahora + timedelta(hours=2)).isoformat(),
            "liga": "Liga de prueba",
            "local": "Equipo A",
            "visitante": "Equipo B",
            "mercado": "Más de 1.5 goles",
            "probabilidad": 80,
            "confianza_modelo": "Media",
            "probabilidad_validada": True,
            "cuota_1xbet": None,
        }
        self.cuotas = {
            "partidos": {
                "123": {
                    "cuotas": {
                        "Más de 1.5 goles": {
                            "cuota": 1.75,
                            "estado": "confirmada",
                            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat(),
                        }
                    }
                }
            }
        }

    def datos(self, oportunidades=None, generado=None):
        return {
            "generado_en": (generado or self.ahora - timedelta(hours=1)).isoformat(),
            "oportunidades": oportunidades if oportunidades is not None else [self.base],
        }

    def seleccionar(self, oportunidades=None, generado=None, cuotas=None):
        datos_cuotas = self.cuotas if cuotas is None else cuotas
        datos_cuotas.setdefault("casa_confirmada_por_api", "1xBet")
        datos_cuotas.setdefault("bookmaker_id", 8)
        for fixture_id, partido in datos_cuotas.get("partidos", {}).items():
            for dato in partido.get("cuotas", {}).values():
                dato.setdefault("fixture_id", fixture_id)
                dato.setdefault("bookmaker_id", 8)
        return alertas_telegram.seleccionar_oportunidades(
            self.datos(oportunidades, generado), self.ahora, datos_cuotas
        )

    def test_bono_liga_popular_influye_sin_superar_los_filtros(self):
        base = {
            **self.base,
            "valor_esperado_pct": 8.0,
            "probabilidad": 80.0,
            "confianza_modelo": "media",
        }
        liga_popular = {
            **base, "fixture_id": 101, "bono_prioridad_liga": 5.0
        }
        liga_sin_prioridad = {
            **base, "fixture_id": 102, "bono_prioridad_liga": 0.0
        }
        resultado = alertas_telegram.aplicar_filtro_elite(
            [liga_sin_prioridad, liga_popular]
        )
        self.assertEqual(resultado[0]["fixture_id"], 101)
        self.assertEqual(resultado[0]["bono_prioridad_liga_aplicado"], 5.0)
        self.assertEqual(resultado[1]["bono_prioridad_liga_aplicado"], 0.0)

    def test_marcar_cuota_antigua_como_caducada_sin_borrar_precio(self):
        ahora = self.ahora
        resultado = {"partidos": {"123": {"cuotas": {
            "Más de 1.5 goles": {
                "cuota": 1.85, "estado": "confirmada",
                "confirmada_en": (ahora - timedelta(hours=2)).isoformat()
            }
        }}}}
        actualizado = actualizar_cuotas_1xbet.marcar_cuotas_caducadas(resultado, ahora)
        dato = actualizado["partidos"]["123"]["cuotas"]["Más de 1.5 goles"]
        self.assertEqual(dato["estado"], "caducada")
        self.assertEqual(dato["cuota"], 1.85)
        self.assertIn("caducada_en", dato)

    def test_no_usa_1xbet_como_cuota_oficial(self):
        datos_sin_1xbet = {
            "casa_confirmada_por_api": "1xBet",
            "bookmaker_id": 8,
            "partidos": {},
        }
        with patch.object(alertas_telegram, "_cuota_1xbet_referencia") as fallback:
            seleccionadas = self.seleccionar(cuotas=datos_sin_1xbet)
        self.assertEqual(seleccionadas, [])
        fallback.assert_not_called()

    def snapshot_seleccionado(self, casa, cuota, minutos=0, bookmaker_id=None):
        sello = (self.ahora - timedelta(minutes=minutos)).isoformat()
        bookmaker_id = bookmaker_id or (32 if casa == "Betano" else 11)
        return {
            "proveedor_principal": "Betano",
            "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                "cuota": cuota, "estado": "confirmada", "casa": casa,
                "bookmaker_id": bookmaker_id, "fixture_id": 123, "capturada_en": sello,
            }}}},
        }

    def test_construye_snapshot_unificado_con_betano_principal(self):
        sello = (self.ahora - timedelta(minutes=2)).isoformat()
        betano = {
            "casa_confirmada_por_api": "Betano", "bookmaker_id": 32,
            "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                "cuota": 1.72, "estado": "confirmada",
                "confirmada_en": sello, "bookmaker_id": 32, "fixture_id": "123",
            }}}},
        }
        xbet = {
            "casa_confirmada_por_api": "1xBet", "bookmaker_id": 11,
            "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                "cuota": 1.91, "estado": "confirmada",
                "confirmada_en": sello, "bookmaker_id": 11, "fixture_id": "123",
            }}}},
        }
        snapshot = alertas_telegram.construir_snapshot_cuotas_unificado(
            betano, xbet, ahora=self.ahora
        )
        dato = snapshot["partidos"]["123"]["cuotas"]["Más de 1.5 goles"]
        self.assertEqual(dato["casa"], "Betano")
        self.assertEqual(dato["bookmaker_id"], 32)
        self.assertEqual(dato["cuota"], 1.72)

    def test_snapshot_unificado_usa_1xbet_si_betano_no_reconfirma(self):
        sello = (self.ahora - timedelta(minutes=2)).isoformat()
        betano = {
            "casa_confirmada_por_api": "Betano", "bookmaker_id": 32,
            "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                "cuota": 1.72, "estado": "caducada",
                "confirmada_en": sello, "bookmaker_id": 32, "fixture_id": "123",
            }}}},
        }
        xbet = {
            "casa_confirmada_por_api": "1xBet", "bookmaker_id": 11,
            "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                "cuota": 1.91, "estado": "confirmada",
                "confirmada_en": sello, "bookmaker_id": 11, "fixture_id": "123",
            }}}},
        }
        snapshot = alertas_telegram.construir_snapshot_cuotas_unificado(
            betano, xbet, ahora=self.ahora
        )
        dato = snapshot["partidos"]["123"]["cuotas"]["Más de 1.5 goles"]
        self.assertEqual(dato["casa"], "1xBet")
        self.assertEqual(dato["bookmaker_id"], 11)
        self.assertEqual(dato["cuota"], 1.91)

    def test_snapshot_unificado_rechaza_bookmaker_no_verificado(self):
        sello = (self.ahora - timedelta(minutes=2)).isoformat()
        betano = {
            "casa_confirmada_por_api": "Betano", "bookmaker_id": 11,
            "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                "cuota": 1.72, "estado": "confirmada",
                "confirmada_en": sello, "bookmaker_id": 11, "fixture_id": "123",
            }}}},
        }
        snapshot = alertas_telegram.construir_snapshot_cuotas_unificado(
            betano, {}, ahora=self.ahora
        )
        self.assertEqual(snapshot["partidos"], {})

    def test_betano_principal_se_usa_desde_snapshot_unificado(self):
        datos = self.snapshot_seleccionado("Betano", 1.72)
        seleccionadas = self.seleccionar(cuotas=datos)
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_casa"], "Betano")
        self.assertEqual(seleccionadas[0]["cuota_bookmaker_id"], 32)

    def test_1xbet_solo_se_usa_como_respaldo_unificado(self):
        datos = self.snapshot_seleccionado("1xBet", 1.91)
        seleccionadas = self.seleccionar(cuotas=datos)
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_casa"], "1xBet")

    def test_snapshot_unificado_vacio_no_recurre_a_cuota_legacy_antigua(self):
        datos = {"proveedor_principal": "Betano", "partidos": {}}
        self.assertEqual(self.seleccionar(cuotas=datos), [])

    def test_snapshot_unificado_conserva_cuota_minima_configurada(self):
        datos = self.snapshot_seleccionado("Betano", 1.49)
        self.assertEqual(self.seleccionar(cuotas=datos), [])
    def test_snapshot_unificado_rechaza_captura_vencida(self):
        datos = self.snapshot_seleccionado("Betano", 1.72, minutos=11)
        self.assertEqual(self.seleccionar(cuotas=datos), [])

    def test_snapshot_unificado_rechaza_id_de_bookmaker_incorrecto(self):
        datos = self.snapshot_seleccionado("Betano", 1.72, bookmaker_id=11)
        self.assertEqual(self.seleccionar(cuotas=datos), [])

    def test_1xbet_tiene_prioridad_sobre_referencia_1xbet(self):
        with patch.object(alertas_telegram, "_cuota_1xbet_referencia") as fallback:
            seleccionadas = self.seleccionar()
        self.assertEqual(seleccionadas[0]["cuota_casa"], "1xBet")
        fallback.assert_not_called()

    def test_no_mezcla_casas_de_apuestas_en_un_mismo_combo(self):
        items = [
            dict(self.base, fixture_id=i, cuota=1.80, cuota_casa="1xBet")
            for i in (1, 2, 3)
        ] + [
            dict(self.base, fixture_id=i, cuota=1.80, cuota_casa="1xBet")
            for i in (4, 5, 6)
        ]
        combos = alertas_telegram.construir_combos(items)
        self.assertEqual(len(combos), 2)
        self.assertEqual({c["casa"] for c in combos}, {"1xBet", "1xBet"})
        for combo in combos:
            self.assertEqual(len({x["cuota_casa"] for x in combo["selecciones"]}), 1)

    def test_acepta_cuota_confirmada_superior_al_minimo(self):
        seleccionadas = self.seleccionar()
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_1xbet"], 1.75)
        sello_esperado = self.cuotas["partidos"]["123"]["cuotas"]["Más de 1.5 goles"]["confirmada_en"]
        self.assertEqual(seleccionadas[0]["cuota_1xbet_capturada_en"], sello_esperado)
        self.assertEqual(seleccionadas[0]["cuota_1xbet_confirmada_en"], sello_esperado)

    def test_acepta_cuota_exacta_de_170(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.70, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        seleccionadas = self.seleccionar(cuotas=cuotas)
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_1xbet"], 1.70)

    def test_rechaza_cuota_baja_confirmada_de_114(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.14, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_cuota_inferior_a_150(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.49, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_cuota_no_confirmada(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.90, "estado": "guardada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_cuota_antigua(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.90, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(hours=2)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_probabilidad_no_finita_o_fuera_de_rango(self):
        self.assertTrue(self.seleccionar([dict(self.base, probabilidad=100)]))
        for probabilidad in (float("nan"), float("inf"), float("-inf"), 101):
            with self.subTest(probabilidad=probabilidad):
                self.assertEqual(self.seleccionar([dict(self.base, probabilidad=probabilidad)]), [])

    def test_rechaza_cuota_no_finita(self):
        for precio in (float("nan"), float("inf"), float("-inf")):
            cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                "cuota": precio, "estado": "confirmada",
                "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
            }}}}}
            with self.subTest(precio=precio):
                self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_probabilidad_inferior_al_65(self):
        item = dict(self.base, probabilidad=64.9)
        self.assertEqual(self.seleccionar([item]), [])

    def test_rechaza_probabilidad_no_calibrada(self):
        item = dict(self.base)
        item.pop("probabilidad_validada")
        self.assertEqual(self.seleccionar([item]), [])

    def test_rechaza_probabilidad_marcada_como_no_validada(self):
        item = dict(self.base, probabilidad_validada=False)
        self.assertEqual(self.seleccionar([item]), [])


    def test_rechaza_valor_esperado_insuficiente(self):
        item = dict(self.base, probabilidad=70)
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.40, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar([item], cuotas=cuotas), [])

    def test_acepta_probabilidad_70_con_cuota_y_valor_esperado_validos(self):
        item = dict(self.base, probabilidad=70)
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.70, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        seleccionadas = self.seleccionar([item], cuotas=cuotas)
        self.assertEqual(len(seleccionadas), 1)
        self.assertAlmostEqual(seleccionadas[0]["valor_esperado_pct"], 19.0, places=2)

    def test_rechaza_confianza_baja(self):
        item = dict(self.base, confianza_modelo="Baja")
        self.assertEqual(self.seleccionar([item]), [])

    def test_rechaza_partido_que_ya_inicio(self):
        item = dict(self.base, fecha=(self.ahora - timedelta(minutes=1)).isoformat())
        self.assertEqual(self.seleccionar([item]), [])

    def test_acepta_partido_dentro_de_72_horas(self):
        item = dict(self.base, fecha=(self.ahora + timedelta(hours=48)).isoformat())
        seleccionadas = self.seleccionar([item])
        self.assertEqual(len(seleccionadas), 1)

    def test_rechaza_partido_a_mas_de_72_horas(self):
        item = dict(self.base, fecha=(self.ahora + timedelta(hours=72, minutes=1)).isoformat())
        self.assertEqual(self.seleccionar([item]), [])

    def test_prioriza_partidos_de_hoy_sobre_manana(self):
        hoy = dict(self.base, fixture_id=123, fecha=(self.ahora + timedelta(hours=4)).isoformat())
        manana = dict(self.base, fixture_id=124, fecha=(self.ahora + timedelta(hours=20)).isoformat())
        cuotas = {"partidos": {}}
        for fixture, precio in ((123, 1.70), (124, 2.20)):
            cuotas["partidos"][str(fixture)] = {"cuotas": {
                "Más de 1.5 goles": {
                    "cuota": precio, "estado": "confirmada",
                    "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat(),
                }
            }}
        resultado = self.seleccionar([manana, hoy], cuotas=cuotas)
        self.assertEqual([x["fixture_id"] for x in resultado], [123, 124])

    def test_filtro_elite_mantiene_hoy_antes_de_manana_aunque_manana_tenga_mas_ev(self):
        hoy = dict(self.base, fixture_id=701,
                   fecha=(self.ahora + timedelta(hours=4)).isoformat(),
                   valor_esperado_pct=5.0)
        manana = dict(self.base, fixture_id=702,
                      fecha=(self.ahora + timedelta(hours=20)).isoformat(),
                      valor_esperado_pct=25.0)
        resultado = alertas_telegram.aplicar_filtro_elite(
            [manana, hoy], ahora=self.ahora
        )
        self.assertEqual([x["fixture_id"] for x in resultado], [701, 702])

    def test_rechaza_archivo_vencido(self):
        self.assertEqual(
            self.seleccionar(generado=self.ahora - timedelta(hours=40)), []
        )

    def test_no_descarta_oportunidades_por_encima_del_limite_antes_de_deduplicar(self):
        items = []
        cuotas = {"partidos": {}}
        for numero in range(12):
            fixture = 1000 + numero
            item = dict(self.base, fixture_id=fixture, local=f"Equipo {numero}",
                        probabilidad=80 + numero / 10)
            items.append(item)
            cuotas["partidos"][str(fixture)] = {"cuotas": {
                item["mercado"]: {
                    "cuota": 1.75, "estado": "confirmada",
                    "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
                }
            }}
        self.assertEqual(len(self.seleccionar(items, cuotas=cuotas)), 12)

    def test_acepta_cuota_superior_a_220(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 2.21, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(len(self.seleccionar(cuotas=cuotas)), 1)

    def test_acepta_probabilidad_minima_de_65(self):
        item = dict(self.base, probabilidad=65)
        seleccionadas = self.seleccionar([item])
        self.assertEqual(len(seleccionadas), 1)

    def test_cuenta_envios_del_dia_en_hora_colombia(self):
        historial = [
            {"enviada_en": "2026-12-07T04:30:00+00:00"},
            {"enviada_en": "2026-12-07T16:00:00+00:00"},
            {"enviada_en": "2026-12-08T04:30:00+00:00"},
        ]
        self.assertEqual(alertas_telegram.contar_enviadas_hoy(historial, self.ahora), 2)

    def test_numera_combos_seguidos_entre_ciclos_del_mismo_dia(self):
        historial = [
            {"combo_id": "combo-a", "version_filtro": alertas_telegram.VERSION_FILTRO_ALERTAS,
             "enviada_en": "2026-12-07T06:30:00+00:00"},
            {"combo_id": "combo-a", "version_filtro": alertas_telegram.VERSION_FILTRO_ALERTAS,
             "enviada_en": "2026-12-07T06:30:01+00:00"},
            {"combo_id": "combo-b", "version_filtro": alertas_telegram.VERSION_FILTRO_ALERTAS,
             "enviada_en": "2026-12-07T16:00:00+00:00"},
            {"combo_id": "combo-anterior", "version_filtro": alertas_telegram.VERSION_FILTRO_ALERTAS,
             "enviada_en": "2026-12-06T16:00:00+00:00"},
            {"combo_id": "legacy", "enviada_en": "2026-12-07T17:00:00+00:00"},
        ]
        self.assertEqual(alertas_telegram.contar_combos_hoy(historial, self.ahora), 2)

    def test_mensaje_muestra_cuota_confirmada(self):
        item = dict(self.base, cuota_1xbet=1.75, valor_esperado_pct=40.0)
        mensaje = alertas_telegram.construir_mensaje(item)
        self.assertIn("1.75", mensaje)
        self.assertIn("80.0%", mensaje)

    def test_rechaza_cuota_de_otro_fixture(self):
        cuotas = {"casa_confirmada_por_api": "1xBet", "bookmaker_id": 8,
                  "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                      "cuota": 1.75, "estado": "confirmada",
                      "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat(),
                      "fixture_id": 999, "bookmaker_id": 8}}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_cuota_de_otra_casa(self):
        cuotas = {"casa_confirmada_por_api": "1xBet", "bookmaker_id": 8,
                  "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                      "cuota": 1.75, "estado": "confirmada",
                      "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat(),
                      "fixture_id": 123, "bookmaker_id": 99}}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_archivo_sin_1xbet_verificado(self):
        cuotas = dict(self.cuotas)
        cuotas["casa_confirmada_por_api"] = "Betano"
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_acepta_id_bookmaker_descubierto_dinamicamente_para_1xbet(self):
        cuotas = {
            "casa_confirmada_por_api": "1xBet",
            "bookmaker_id": 987,
            "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                "cuota": 1.90,
                "estado": "confirmada",
                "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat(),
                "fixture_id": 123,
                "bookmaker_id": 987,
            }}}},
        }
        seleccionadas = self.seleccionar(cuotas=cuotas)
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_1xbet"], 1.90)

    def test_mapea_tiros_totales_y_disparos_a_puerta(self):
        self.assertEqual(actualizar_cuotas_1xbet.mapear_mercado("Total Shots", "Over 18.5"),
                         "Más de 18.5 tiros totales")
        self.assertEqual(actualizar_cuotas_1xbet.mapear_mercado("Total ShotOnGoal", "Under 11.5"),
                         "Menos de 11.5 disparos a puerta")

    def test_mapea_corners_al_lado_correcto(self):
        self.assertEqual(actualizar_cuotas_1xbet.mapear_mercado("Home Corners Over/Under", "Over 2.5"),
                         "Más de 2.5 córners del local")
        self.assertEqual(actualizar_cuotas_1xbet.mapear_mercado("Away Corners Over/Under", "Under 6.5"),
                         "Menos de 6.5 córners del visitante")

    def test_no_confunde_tiros_de_jugador_con_tiros_del_equipo(self):
        self.assertIsNone(actualizar_cuotas_1xbet.mapear_mercado("Home Player Shots", "Over 2.5"))

    def test_no_confunde_tarjetas_genericas_con_amarillas(self):
        self.assertIsNone(actualizar_cuotas_1xbet.mapear_mercado("Cards Over/Under", "Over 3.5"))


    def test_acepta_alias_de_escritura_para_corners_mismo_lado_y_linea(self):
        item = dict(self.base, mercado="Más de 5.5 córners del local")
        cuotas = {"partidos": {"123": {"cuotas": {
            "Más de 5.5 córners local": {
                "cuota": 1.85, "estado": "confirmada",
                "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat()
            }
        }}}}
        seleccionadas = self.seleccionar([item], cuotas=cuotas)
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_1xbet"], 1.85)

    def test_no_equivale_lineas_distintas_de_corners(self):
        item = dict(self.base, mercado="Más de 5.5 córners del local")
        cuotas = {"partidos": {"123": {"cuotas": {
            "Más de 3.5 córners del local": {
                "cuota": 1.95, "estado": "confirmada",
                "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat()
            }
        }}}}
        self.assertEqual(self.seleccionar([item], cuotas=cuotas), [])

    def test_no_equivale_local_con_visitante(self):
        item = dict(self.base, mercado="Más de 5.5 córners del local")
        cuotas = {"partidos": {"123": {"cuotas": {
            "Más de 5.5 córners del visitante": {
                "cuota": 1.95, "estado": "confirmada",
                "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat()
            }
        }}}}
        self.assertEqual(self.seleccionar([item], cuotas=cuotas), [])


    def test_filtro_elite_prioriza_mayor_valor_esperado(self):
        baja = {
            "fixture_id": 201, "probabilidad": 80, "valor_esperado_pct": 8,
            "confianza_modelo": "Alta", "fecha": "2026-12-08T12:00:00+00:00",
        }
        alta = {
            "fixture_id": 202, "probabilidad": 80, "valor_esperado_pct": 25,
            "confianza_modelo": "Alta", "fecha": "2026-12-08T13:00:00+00:00",
        }
        resultado = alertas_telegram.aplicar_filtro_elite([baja, alta])
        self.assertEqual([x["fixture_id"] for x in resultado], [202, 201])
        self.assertGreater(resultado[0]["puntuacion_calidad"], resultado[1]["puntuacion_calidad"])

    def test_filtro_elite_prioriza_confianza_y_probabilidad(self):
        media = {
            "fixture_id": 301, "probabilidad": 75, "valor_esperado_pct": 15,
            "confianza_modelo": "Media",
        }
        alta = {
            "fixture_id": 302, "probabilidad": 85, "valor_esperado_pct": 15,
            "confianza_modelo": "Muy alta",
        }
        resultado = alertas_telegram.aplicar_filtro_elite([media, alta])
        self.assertEqual(resultado[0]["fixture_id"], 302)
        self.assertIn("criterios_calidad", resultado[0])
        self.assertEqual(resultado[0]["criterios_calidad"]["ponderacion"],
                         "EV 45% + probabilidad 35% + confianza 20% + bono de liga popular 0-5 puntos")

    def test_filtro_elite_deja_una_sola_oportunidad_por_partido(self):
        items = [
            {"fixture_id": 401, "probabilidad": 80, "valor_esperado_pct": 10,
             "confianza_modelo": "Alta", "mercado": "Más de 1.5 goles"},
            {"fixture_id": 401, "probabilidad": 85, "valor_esperado_pct": 20,
             "confianza_modelo": "Muy alta", "mercado": "Ambos marcan"},
            {"fixture_id": 402, "probabilidad": 75, "valor_esperado_pct": 12,
             "confianza_modelo": "Alta", "mercado": "Doble oportunidad"},
        ]
        resultado = alertas_telegram.aplicar_filtro_elite(items)
        self.assertEqual(len(resultado), 2)
        self.assertEqual(len({x["fixture_id"] for x in resultado}), 2)
        self.assertEqual(resultado[0]["mercado"], "Ambos marcan")

    def test_filtro_elite_ignora_oportunidades_sin_fixture_id(self):
        items = [
            {"probabilidad": 90, "valor_esperado_pct": 25, "confianza_modelo": "Muy alta"},
            {"fixture_id": 502, "probabilidad": 75, "valor_esperado_pct": 12,
             "confianza_modelo": "Alta"},
        ]
        resultado = alertas_telegram.aplicar_filtro_elite(items)
        self.assertEqual([x["fixture_id"] for x in resultado], [502])


    def test_rechaza_cuota_de_25_minutos_aunque_este_confirmada(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.90, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=25)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])


    def test_combo_agrupa_tres_partidos_y_multiplica_cuotas(self):
        items = [
            dict(self.base, fixture_id=i, local=f"Local {i}", visitante=f"Visitante {i}",
                 cuota_1xbet=1.50 + (i * 0.10), valor_esperado_pct=20)
            for i in (1, 2, 3)
        ]
        combos = alertas_telegram.construir_combos(items)
        self.assertEqual(len(combos), 1)
        self.assertEqual(len(combos[0]["selecciones"]), 3)
        self.assertAlmostEqual(combos[0]["cuota_total"], 1.6 * 1.7 * 1.8, places=2)

    def test_no_crea_combo_incompleto_con_menos_de_tres(self):
        items = [dict(self.base, fixture_id=i, cuota_1xbet=1.80) for i in (1, 2)]
        self.assertEqual(alertas_telegram.construir_combos(items), [])

    def test_prioriza_combos_completos_del_mismo_dia_antes_de_mezclar(self):
        hoy = "2026-12-07T18:00:00+00:00"
        manana = "2026-12-08T18:00:00+00:00"
        items = [
            dict(self.base, fixture_id=i, fecha=hoy, cuota_1xbet=1.80)
            for i in (1, 2, 3)
        ] + [
            dict(self.base, fixture_id=i, fecha=manana, cuota_1xbet=1.80)
            for i in (4, 5, 6)
        ]
        combos = alertas_telegram.construir_combos(items)
        self.assertEqual(len(combos), 2)
        self.assertEqual(
            [[x["fixture_id"] for x in c["selecciones"]] for c in combos],
            [[1, 2, 3], [4, 5, 6]],
        )

    def test_si_solo_hay_dos_hoy_completa_con_uno_de_manana(self):
        hoy = "2026-12-07T18:00:00+00:00"
        manana = "2026-12-08T18:00:00+00:00"
        items = [
            dict(self.base, fixture_id=i, fecha=hoy, cuota_1xbet=1.80)
            for i in (1, 2)
        ] + [
            dict(self.base, fixture_id=3, fecha=manana, cuota_1xbet=1.80)
        ]
        combos = alertas_telegram.construir_combos(items)
        self.assertEqual(len(combos), 1)
        self.assertEqual(
            [x["fixture_id"] for x in combos[0]["selecciones"]],
            [1, 2, 3],
        )

    def test_cuatro_hoy_y_dos_manana_agrupa_primero_los_tres_de_hoy(self):
        hoy = "2026-12-07T18:00:00+00:00"
        manana = "2026-12-08T18:00:00+00:00"
        items = [
            dict(self.base, fixture_id=i, fecha=hoy, cuota_1xbet=1.80)
            for i in (1, 2, 3, 4)
        ] + [
            dict(self.base, fixture_id=i, fecha=manana, cuota_1xbet=1.80)
            for i in (5, 6)
        ]
        combos = alertas_telegram.construir_combos(items)
        self.assertEqual(len(combos), 2)
        self.assertEqual(
            [[x["fixture_id"] for x in c["selecciones"]] for c in combos],
            [[1, 2, 3], [4, 5, 6]],
        )

    def test_no_crea_combo_con_dos_selecciones_del_mismo_partido(self):
        items = [
            dict(self.base, fixture_id=777, mercado="Mercado A", cuota_1xbet=1.80),
            dict(self.base, fixture_id=777, mercado="Mercado B", cuota_1xbet=1.90),
            dict(self.base, fixture_id=778, mercado="Mercado C", cuota_1xbet=1.70),
        ]
        self.assertEqual(alertas_telegram.construir_combos(items), [])

    def test_mensaje_combo_muestra_cuota_total_y_tres_selecciones(self):
        items = [
            dict(self.base, fixture_id=i, local=f"Local {i}", visitante=f"Visitante {i}",
                 cuota_1xbet=1.80, probabilidad=75)
            for i in (11, 12, 13)
        ]
        combo = alertas_telegram.construir_combos(items)[0]
        mensaje = alertas_telegram.construir_mensaje_combo(combo, 1)
        self.assertIn("COMBO 1", mensaje)
        self.assertIn("3 selecciones", mensaje)
        self.assertIn("5.83", mensaje)
        self.assertIn("Local 11 vs Visitante 11", mensaje)
        self.assertNotIn("COP", mensaje)
        self.assertNotIn("Apuesta por combo", mensaje)

    def test_limite_diario_es_doce_selecciones_en_cuatro_combos_de_tres(self):
        self.assertEqual(alertas_telegram.MAX_SELECCIONES_DIARIAS, 12)
        self.assertEqual(alertas_telegram.MAX_COMBOS_DIARIOS, 4)
        self.assertEqual(
            alertas_telegram.MAX_COMBOS_DIARIOS * alertas_telegram.SELECCIONES_POR_COMBO,
            12,
        )

    def test_configuracion_permite_cuatro_combos_y_doce_selecciones_diarias(self):
        self.assertEqual(alertas_telegram.SELECCIONES_POR_COMBO, 3)
        self.assertEqual(alertas_telegram.MAX_SELECCIONES_DIARIAS, 12)
        self.assertEqual(alertas_telegram.MAX_COMBOS_DIARIOS, 4)

if __name__ == "__main__":
    unittest.main()
