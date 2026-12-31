import unittest

import resultados_telegram


class ResultadosTelegramPorComboTests(unittest.TestCase):
    def setUp(self):
        self.selecciones = [
            {
                "id": "a", "combo_id": "combo-1", "combo_numero": 1, "combo_selecciones": 3,
                "combo_cuota_total": 5.40, "local": "Equipo A",
                "visitante": "Equipo B", "liga": "Liga 1",
                "mercado": "Más de 2.5 goles", "cuota_betano": 1.80,
                "estado": "GANADA", "marcador_final": {"local": 2, "visitante": 1},
            },
            {
                "id": "b", "combo_id": "combo-1", "combo_selecciones": 3,
                "combo_cuota_total": 5.40, "local": "Equipo C",
                "visitante": "Equipo D", "liga": "Liga 2",
                "mercado": "Menos de 3.5 goles", "cuota_betano": 1.70,
                "estado": "GANADA", "marcador_final": {"local": 1, "visitante": 0},
            },
            {
                "id": "c", "combo_id": "combo-1", "combo_selecciones": 3,
                "combo_cuota_total": 5.40, "local": "Equipo E",
                "visitante": "Equipo F", "liga": "Liga 3",
                "mercado": "Ambos marcan", "cuota_betano": 1.76,
                "estado": "PERDIDA", "marcador_final": {"local": 1, "visitante": 0},
            },
        ]

    def test_combo_ya_notificado_se_omite_por_marca_de_resultado(self):
        selecciones = [dict(x, combo_resultado_notificado=True) for x in self.selecciones]
        self.assertTrue(resultados_telegram.combo_ya_notificado(selecciones))

    def test_combo_ya_notificado_se_omite_por_marcas_heredadas(self):
        selecciones = [dict(x, notificada=True, notificada_en="2026-12-19T12:00:00Z")
                       for x in self.selecciones]
        self.assertTrue(resultados_telegram.combo_ya_notificado(selecciones))

    def test_combo_no_notificado_no_se_omite(self):
        self.assertFalse(resultados_telegram.combo_ya_notificado(self.selecciones))

    def test_exige_confirmacion_de_un_mismo_mensaje_y_tres_patas(self):
        selecciones = [
            dict(x, telegram_send_confirmed=True, telegram_message_id=777,
                 telegram_chat_id=-100123) for x in self.selecciones
        ]
        ledger = [
            {"id": x["id"], "combo_id": "combo-1",
             "telegram_send_confirmed": True, "telegram_message_id": 777,
             "telegram_chat_id": -100123} for x in self.selecciones
        ]
        self.assertTrue(resultados_telegram.combo_tiene_envio_confirmado(selecciones, ledger))
        self.assertFalse(resultados_telegram.combo_tiene_envio_confirmado(selecciones, ledger[:2]))
        selecciones[2]["telegram_message_id"] = 778
        self.assertFalse(resultados_telegram.combo_tiene_envio_confirmado(selecciones, ledger))

    def test_combo_legacy_sin_message_id_no_autoriza_resultado(self):
        ledger = [{"id": x["id"], "combo_id": "combo-1"} for x in self.selecciones]
        self.assertFalse(resultados_telegram.combo_tiene_envio_confirmado(self.selecciones, ledger))

    def test_un_combo_con_una_perdida_se_cierra_como_perdido(self):
        self.assertEqual(resultados_telegram.estado_global_combo(self.selecciones), "PERDIDO")

    def test_combo_ganado_solo_si_todas_las_selecciones_ganan(self):
        selecciones = [dict(x, estado="GANADA") for x in self.selecciones]
        self.assertEqual(resultados_telegram.estado_global_combo(selecciones), "GANADO")

    def test_combo_no_se_cierra_si_alguna_seleccion_sigue_pendiente(self):
        selecciones = [dict(x) for x in self.selecciones]
        selecciones[2]["estado"] = "PENDIENTE_ESTADISTICA"
        self.assertEqual(resultados_telegram.estado_global_combo(selecciones), "PENDIENTE")

    def test_combo_anulado_si_no_hay_perdidas_y_una_pata_se_anula(self):
        selecciones = [dict(x, estado="GANADA") for x in self.selecciones]
        selecciones[2]["estado"] = "CANCELADA"
        self.assertEqual(resultados_telegram.estado_global_combo(selecciones), "ANULADO")


    def test_no_liquida_resultado_de_otro_kickoff(self):
        registro = {
            "fixture_id": 123,
            "fecha": "2026-12-22T15:00:00+00:00",
            "mercado": "Más de 2.5 goles",
            "estado": "PENDIENTE",
        }
        resultados = {
            "123": {
                "fecha": "2026-12-20T15:00:00+00:00",
                "goles_local": 2,
                "goles_visitante": 1,
                "estadisticas": {},
            }
        }
        self.assertFalse(resultados_telegram.evaluar_seleccion(registro, resultados, {}))
        self.assertEqual(registro["estado"], "PENDIENTE")
        self.assertIn("fecha del encuentro no coincide", registro["detalle_estado"])

    def test_cuotas_de_casas_anteriores_se_muestran_como_historicas(self):
        self.assertEqual(
            resultados_telegram.etiqueta_casa_cuota({"cuota_casa": "Bet365"}),
            "Bet365 · histórica",
        )
        self.assertEqual(
            resultados_telegram.etiqueta_casa_cuota({"cuota_casa": "1xBet"}),
            "1xBet",
        )
        self.assertEqual(
            resultados_telegram.etiqueta_casa_cuota({}),
            "Casa no registrada",
        )

    def test_evalua_mercado_sin_necesitar_cuota(self):
        registro = {
            "fixture_id": 124,
            "fecha": "2026-12-20T15:00:00+00:00",
            "mercado": "Más de 2.5 goles",
            "estado": "PENDIENTE",
        }
        resultados = {
            "124": {
                "fecha": "2026-12-20T15:00:00+00:00",
                "goles_local": 2,
                "goles_visitante": 1,
                "estadisticas": {},
            }
        }
        self.assertTrue(resultados_telegram.evaluar_seleccion(registro, resultados, {}))
        self.assertEqual(registro["estado"], "GANADA")

    def test_formatea_marcadores_enteros_sin_decimal(self):
        selecciones = [dict(x) for x in self.selecciones]
        selecciones[0]["marcador_final"] = {"local": 3.0, "visitante": 0.0}
        mensaje = resultados_telegram.mensaje_resultado_combo(selecciones)
        self.assertIn("⚽ 3-0", mensaje)
        self.assertNotIn("3.0 - 0.0", mensaje)

    def test_mensaje_usa_cuota_y_casa_1xbet_en_combos_nuevos(self):
        selecciones = [
            {
                "id": str(i), "combo_id": "combo-1xbet", "combo_numero": 2,
                "combo_selecciones": 3, "combo_cuota_total": 4.16,
                "local": f"Equipo {i}", "visitante": f"Rival {i}",
                "liga": "Liga", "mercado": "Más de 2.5 goles",
                "cuota_1xbet": cuota, "estado": "GANADA",
                "marcador_final": {"local": 2, "visitante": 1},
            }
            for i, cuota in enumerate((1.73, 1.57, 1.53), 1)
        ]
        mensaje = resultados_telegram.mensaje_resultado_combo(selecciones)
        self.assertIn("Cuota 1xBet: 1.73", mensaje)
        self.assertIn("Cuota 1xBet: 1.57", mensaje)
        self.assertIn("Cuota 1xBet: 1.53", mensaje)
        self.assertNotIn("Cuota Betano", mensaje)

    def test_mensaje_contiene_las_tres_patas_y_no_es_individual(self):
        mensaje = resultados_telegram.mensaje_resultado_combo(self.selecciones)
        self.assertIn("RESULTADO DEL COMBO", mensaje)
        self.assertIn("COMBO #01", mensaje)
        self.assertIn("<b>1. Equipo A vs Equipo B</b>", mensaje)
        self.assertIn("<b>2. Equipo C vs Equipo D</b>", mensaje)
        self.assertIn("<b>3. Equipo E vs Equipo F</b>", mensaje)
        self.assertIn("COMBO PERDIDO", mensaje)
        self.assertIn("Cuota combinada referencial: <b>5.40</b>", mensaje)
        self.assertNotIn("RESULTADO FINAL</b>", mensaje)


if __name__ == "__main__":
    unittest.main()
