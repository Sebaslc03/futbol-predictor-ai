#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas de regresión para las funciones matemáticas y temporales de VORTEX AI."""

import unittest
from datetime import datetime, timezone

import motor_predicciones as motor
import recolector_historico as recolector


class PruebasMotorVortex(unittest.TestCase):
    def test_cobertura_cuenta_solo_oportunidades_publicadas(self):
        cobertura = {
            "goles_resultados": {"mercados_elegibles": 0},
            "tiros_a_puerta": {"mercados_elegibles": 0},
            "corners": {"mercados_elegibles": 0},
        }
        motor.contar_oportunidades_publicadas(cobertura, [
            {"mercado": "Más de 2.5 goles", "modelo_origen": "Goles y resultados"},
            {"mercado": "Más de 8.5 tiros", "modelo_origen": "Disparos a puerta"},
            {"mercado": "Más de 2.5 córners", "modelo_origen": "corners"},
        ])
        self.assertEqual(cobertura["goles_resultados"]["mercados_elegibles"], 1)
        self.assertEqual(cobertura["tiros_a_puerta"]["mercados_elegibles"], 1)
        self.assertEqual(cobertura["corners"]["mercados_elegibles"], 1)

    def test_probabilidades_1x2_suman_uno(self):
        _, mercados = motor.calcular_probabilidades(1.35, 0.95)
        total = sum(mercados[k] for k in (
            "Victoria local", "Empate", "Victoria visitante"
        ))
        self.assertAlmostEqual(total, 1.0, places=9)

    def test_doble_oportunidad_es_suma_correcta(self):
        _, p = motor.calcular_probabilidades(1.4, 1.1)
        self.assertAlmostEqual(
            p["Doble oportunidad 1X"],
            p["Victoria local"] + p["Empate"],
            places=10,
        )
        self.assertAlmostEqual(
            p["Doble oportunidad X2"],
            p["Victoria visitante"] + p["Empate"],
            places=10,
        )

    def test_over_disminuye_al_subir_linea(self):
        _, p = motor.calcular_probabilidades(1.5, 1.0)
        self.assertGreaterEqual(p["Más de 1.5 goles"], p["Más de 2.5 goles"])
        self.assertGreaterEqual(p["Más de 2.5 goles"], p["Más de 3.5 goles"])

    def test_muestras_excluyen_partidos_futuros(self):
        fecha_objetivo = datetime(2026, 12, 10, tzinfo=timezone.utc)
        historial = {
            "10": [
                {"fecha": datetime(2026, 12, 1, tzinfo=timezone.utc),
                 "rol": "local", "favor": 2, "contra": 1},
                {"fecha": datetime(2026, 12, 11, tzinfo=timezone.utc),
                 "rol": "local", "favor": 5, "contra": 0},
            ]
        }
        muestra, total = motor.muestra_rol(
            historial, 10, fecha_objetivo, "local"
        )
        self.assertEqual(total, 1)
        self.assertEqual(len(muestra), 1)
        self.assertEqual(muestra[0]["favor"], 2)

    def test_referencia_competicion_excluye_fecha_posterior(self):
        fecha_objetivo = datetime(2026, 12, 10, tzinfo=timezone.utc)
        historial = {
            "39": [
                {"fecha": datetime(2026, 12, 9, tzinfo=timezone.utc)},
                {"fecha": datetime(2026, 12, 12, tzinfo=timezone.utc)},
            ]
        }
        referencia = motor.referencia_competicion(
            historial, 39, fecha_objetivo
        )
        self.assertEqual(len(referencia), 1)

    def test_poisson_rechaza_media_invalida(self):
        for valor in (None, 0, -1):
            with self.subTest(valor=valor):
                with self.assertRaises(ValueError):
                    motor.poisson(valor)

    def test_historial_conteos_no_depende_de_corners(self):
        fecha = datetime(2026, 12, 1, tzinfo=timezone.utc)
        partidos = [{
            "fecha": fecha, "liga_id": "39", "local_id": "1", "visitante_id": "2",
            "goles_local": 1, "goles_visitante": 0,
            "estadisticas": {
                "local": {"amarillas": 2, "rojas": 0, "tiros_arco": 5},
                "visitante": {"amarillas": 1, "rojas": 0, "tiros_arco": 3}
            }
        }]
        equipos, ligas = motor.construir_historial_conteos(partidos, "amarillas")
        self.assertEqual(len(equipos["1"]), 1)
        self.assertEqual(len(ligas["39"]), 1)
        self.assertEqual(equipos["1"][0]["favor"], 2)

    def test_conteos_excluyen_partidos_futuros_y_exigen_muestras(self):
        fecha = datetime(2026, 12, 10, tzinfo=timezone.utc)
        historial = {"1": [
            {"fecha": datetime(2026, 12, 1, tzinfo=timezone.utc), "rol": "local",
             "favor": 2, "contra": 1, "liga_id": "39"},
            {"fecha": datetime(2026, 12, 11, tzinfo=timezone.utc), "rol": "local",
             "favor": 8, "contra": 0, "liga_id": "39"},
        ]}
        liga = {"39": [{"fecha": datetime(2026, 12, 1, tzinfo=timezone.utc),
                        "local": 2, "visitante": 1, "total": 3}]}
        resultado = motor.analizar_conteo(
            "1", "2", fecha, "39", "amarillas", "Tarjetas amarillas",
            historial, liga, (2.5, 3.5)
        )
        self.assertFalse(resultado["disponible"])
        self.assertEqual(resultado["muestras"]["local"], 1)


    def test_selector_publica_todos_los_mercados_elegibles(self):
        partido = {"fixture_id": 123}
        candidatos = [
            {"mercado": "Más de 1.5 goles", "probabilidad": 86.0, "cuota_justa": 1.16},
            {"mercado": "Doble oportunidad 1X", "probabilidad": 78.0, "cuota_justa": 1.28},
            {"mercado": "Menos de 3.5 goles", "probabilidad": 70.0, "cuota_justa": 1.43},
        ]
        oportunidades = motor.construir_oportunidades(
            partido, candidatos, {"categoria": "En observación"}, "Media"
        )
        self.assertEqual(
            [o["mercado"] for o in oportunidades],
            ["Más de 1.5 goles", "Doble oportunidad 1X", "Menos de 3.5 goles"],
        )

    def test_selector_exige_confianza_minima(self):
        oportunidades = motor.construir_oportunidades(
            {"fixture_id": 123},
            [{"mercado": "Más de 1.5 goles", "probabilidad": 90.0}],
            {}, "Baja"
        )
        self.assertEqual(oportunidades, [])

    def test_modelo_independiente_puede_publicar_con_goles_no_disponibles(self):
        oportunidades = motor.construir_oportunidades(
            {"fixture_id": 123},
            [{
                "mercado": "Más de 8.5 tiros a puerta",
                "probabilidad": 78.0,
                "confianza_modelo": "Media",
                "modelo_origen": "Disparos a puerta",
            }],
            {}, "Baja"
        )
        self.assertEqual(len(oportunidades), 1)
        self.assertEqual(oportunidades[0]["modelo_origen"], "Disparos a puerta")



    def test_historial_independiente_de_tiros_totales(self):
        fecha = datetime(2026, 12, 1, tzinfo=timezone.utc)
        partidos = [{
            "fecha": fecha, "liga_id": "39", "local_id": "1", "visitante_id": "2",
            "goles_local": 1, "goles_visitante": 0,
            "estadisticas": {
                "local": {"tiros_totales": 12},
                "visitante": {"tiros_totales": 8},
            },
        }]
        equipos, ligas = motor.construir_historial_conteos(partidos, "tiros_totales")
        self.assertEqual(equipos["1"][0]["favor"], 12)
        self.assertEqual(equipos["2"][0]["favor"], 8)
        self.assertEqual(ligas["39"][0]["total"], 20)

    def test_modelo_tiros_totales_exige_muestras_y_genera_mercados(self):
        fecha_objetivo = datetime(2026, 12, 20, tzinfo=timezone.utc)
        equipos = {"1": [], "2": []}
        liga = {"39": []}
        for i in range(15):
            fecha = datetime(2026, 11, 1 + i, tzinfo=timezone.utc)
            liga["39"].append({
                "fecha": fecha, "local": 11.0, "visitante": 9.0, "total": 20.0
            })
            if i < 5:
                equipos["1"].append({
                    "fecha": fecha, "rol": "local", "favor": 12.0,
                    "contra": 8.0, "liga_id": "39"
                })
                equipos["2"].append({
                    "fecha": fecha, "rol": "visitante", "favor": 9.0,
                    "contra": 11.0, "liga_id": "39"
                })
        resultado = motor.analizar_conteo(
            "1", "2", fecha_objetivo, "39", "tiros_totales", "Tiros totales",
            equipos, liga, (18.5, 20.5, 22.5)
        )
        self.assertTrue(resultado["disponible"])
        self.assertEqual(resultado["muestras"], {
            "local": 5, "visitante": 5, "referencia": 15
        })
        self.assertEqual(len(resultado["mercados"]), 3)
        self.assertTrue(all("prob_over" in m and "prob_under" in m
                            for m in resultado["mercados"]))
        self.assertEqual({m["equipo"] for m in resultado["mercados_por_equipo"]}, {"Local", "Visitante"})
        self.assertTrue(all("cuota_justa_over" in m and "cuota_justa_under" in m for m in resultado["mercados_por_equipo"]))

    def test_modelo_tiros_totales_no_se_habilita_con_muestra_insuficiente(self):
        fecha_objetivo = datetime(2026, 12, 20, tzinfo=timezone.utc)
        equipos = {
            "1": [{"fecha": datetime(2026, 12, 1, tzinfo=timezone.utc),
                   "rol": "local", "favor": 12, "contra": 8, "liga_id": "39"} ] * 2,
            "2": [{"fecha": datetime(2026, 12, 1, tzinfo=timezone.utc),
                   "rol": "visitante", "favor": 9, "contra": 11, "liga_id": "39"}] * 5,
        }
        liga = {"39": [
            {"fecha": datetime(2026, 11, 1 + i, tzinfo=timezone.utc),
             "local": 11, "visitante": 9, "total": 20}
            for i in range(15)
        ]}
        resultado = motor.analizar_conteo(
            "1", "2", fecha_objetivo, "39", "tiros_totales", "Tiros totales",
            equipos, liga, (18.5, 20.5)
        )
        self.assertFalse(resultado["disponible"])
        self.assertEqual(resultado["muestras"]["local"], 2)

    def test_estadisticas_solo_completas_con_todos_los_mercados(self):
        completos = {
            "local": {"corners": 0, "amarillas": 1, "rojas": 0, "tiros_arco": 4, "tiros_totales": 9, "faltas": 12},
            "visitante": {"corners": 3, "amarillas": 2, "rojas": 0, "tiros_arco": 2, "tiros_totales": 7, "faltas": 10},
        }
        self.assertEqual(recolector.estado_estadisticas(completos), "disponibles")

        parciales = {
            "local": {"corners": 0, "amarillas": 1, "rojas": 0, "tiros_arco": 4},
            "visitante": {"corners": 3, "amarillas": 2, "rojas": 0, "tiros_arco": 2},
        }
        self.assertEqual(recolector.estado_estadisticas(parciales), "incompletas")

    def test_recolector_prioriza_estadisticas_de_equipos_proximos(self):
        candidatos = [
            {"fixture_id": 1, "fecha": "2026-12-07T12:00:00Z",
             "local_id": 10, "visitante_id": 20},
            {"fixture_id": 2, "fecha": "2026-12-06T12:00:00Z",
             "local_id": 30, "visitante_id": 40},
            {"fixture_id": 3, "fecha": "2026-12-07T13:00:00Z",
             "local_id": 50, "visitante_id": 60},
        ]
        ordenados = recolector.ordenar_candidatos_estadisticas(
            candidatos, {"40", "50"}
        )
        self.assertEqual(
            [p["fixture_id"] for p in ordenados],
            [3, 2, 1],
        )

    def test_estadisticas_parciales_se_pueden_reintentar(self):
        parcial = {
            "local": {"corners": 0, "amarillas": 1},
            "visitante": {"corners": 2, "amarillas": 0},
        }
        self.assertTrue(
            recolector.necesita_consulta_estadisticas(
                {**parcial, "estadisticas_consultadas_en": "2026-11-20T00:00:00+00:00"},
                "2026-12-07T00:00:00+00:00"
            )
        )


    def test_recolector_reintenta_estadisticas_incompletas_al_dia_siguiente(self):
        registro = {
            "estadisticas": {
                "local": {"corners": 2},
                "visitante": {"corners": 3},
            },
            "estadisticas_consultadas_en": "2026-12-06T10:00:00+00:00",
        }
        self.assertFalse(
            recolector.necesita_consulta_estadisticas(
                registro, "2026-12-06T23:59:00+00:00"
            )
        )
        self.assertTrue(
            recolector.necesita_consulta_estadisticas(
                registro, "2026-12-07T10:00:00+00:00"
            )
        )

    def test_tarjetas_rojas_sin_cobertura_no_bloquean_estadisticas_principales(self):
        estadisticas = {
            "local": {"corners": 3, "amarillas": 1, "tiros_arco": 4, "tiros_totales": 9, "faltas": 12, "rojas": None},
            "visitante": {"corners": 2, "amarillas": 2, "tiros_arco": 3, "tiros_totales": 8, "faltas": 11, "rojas": None},
        }
        self.assertEqual(recolector.estado_estadisticas(estadisticas), "disponibles")

    def test_recolector_no_reconsulta_estadisticas_completas(self):
        registro = {
            "estadisticas": {
                "local": {"corners": 2, "amarillas": 1, "rojas": 0, "tiros_arco": 4, "tiros_totales": 8, "faltas": 11},
                "visitante": {"corners": 3, "amarillas": 2, "rojas": 0, "tiros_arco": 3, "tiros_totales": 7, "faltas": 13},
            },
            "estadisticas_consultadas_en": "2026-01-01T00:00:00+00:00",
        }
        self.assertFalse(
            recolector.necesita_consulta_estadisticas(
                registro, "2026-12-07T10:00:00+00:00"
            )
        )


    def test_modelo_faltas_genera_mercados_con_muestras_suficientes(self):
        fecha_objetivo = datetime(2026, 12, 20, tzinfo=timezone.utc)
        equipos = {"1": [], "2": []}
        liga = {"39": []}
        for i in range(15):
            fecha = datetime(2026, 11, 1 + i, tzinfo=timezone.utc)
            liga["39"].append({
                "fecha": fecha, "local": 12.0, "visitante": 11.0, "total": 23.0
            })
            if i < 5:
                equipos["1"].append({
                    "fecha": fecha, "rol": "local", "favor": 12.0,
                    "contra": 11.0, "liga_id": "39"
                })
                equipos["2"].append({
                    "fecha": fecha, "rol": "visitante", "favor": 11.0,
                    "contra": 12.0, "liga_id": "39"
                })
        resultado = motor.analizar_conteo(
            "1", "2", fecha_objetivo, "39", "faltas", "Faltas",
            equipos, liga, (18.5, 20.5, 22.5, 24.5, 26.5)
        )
        self.assertTrue(resultado["disponible"])
        self.assertEqual(len(resultado["mercados"]), 5)
        self.assertTrue(resultado["sugerencias"])


    def test_probabilidad_calibrada_interpela_nodos_isotonicos(self):
        nodos = [[0.5, 0.4, 20], [0.8, 0.7, 30]]
        self.assertEqual(motor.probabilidad_calibrada(65, nodos), 55.0)

    def test_probabilidad_calibrada_sin_nodos_conserva_original(self):
        self.assertEqual(motor.probabilidad_calibrada(82.4, []), 82.4)


    def test_modelo_conteos_separa_medias_ofensivas_de_lambda_esperado(self):
        fecha_objetivo = datetime(2026, 12, 20, tzinfo=timezone.utc)
        equipos = {"1": [], "2": []}
        liga = {"39": []}
        for i in range(15):
            fecha = datetime(2026, 11, 1 + i, tzinfo=timezone.utc)
            liga["39"].append({
                "fecha": fecha, "local": 2.0, "visitante": 2.0, "total": 4.0
            })
            if i < 5:
                equipos["1"].append({
                    "fecha": fecha, "rol": "local", "favor": 4.0,
                    "contra": 1.0, "liga_id": "39"
                })
                equipos["2"].append({
                    "fecha": fecha, "rol": "visitante", "favor": 2.0,
                    "contra": 3.0, "liga_id": "39"
                })
        resultado = motor.analizar_conteo(
            "1", "2", fecha_objetivo, "39", "amarillas", "Tarjetas amarillas",
            equipos, liga, (3.5, 4.5)
        )
        self.assertTrue(resultado["disponible"])
        self.assertNotEqual(resultado["media_local"], resultado["lambda_local"])
        self.assertNotEqual(resultado["media_visitante"], resultado["lambda_visitante"])
        self.assertAlmostEqual(resultado["media_local"], 3.11, places=2)
        self.assertAlmostEqual(resultado["lambda_local"], 2.83, places=2)



    def test_conteos_amplian_muestra_a_otras_competiciones_sin_mezclar_roles(self):
        fecha_objetivo = datetime(2026, 12, 20, tzinfo=timezone.utc)
        equipos = {"1": [], "2": []}
        liga = {"39": []}
        for i in range(8):
            fecha = datetime(2026, 11, 1 + i, tzinfo=timezone.utc)
            liga["39"].append({
                "fecha": fecha, "local": 2.0, "visitante": 1.5, "total": 3.5
            })
        # El local solo tiene dos antecedentes en la competición objetivo;
        # el tercero procede de otra competición, pero sigue siendo local en casa.
        for i, lid in enumerate(("39", "39", "140")):
            equipos["1"].append({
                "fecha": datetime(2026, 11, 1 + i, tzinfo=timezone.utc),
                "rol": "local", "favor": 2.0, "contra": 1.0, "liga_id": lid
            })
        # El visitante también completa tres muestras manteniendo el rol visitante.
        for i, lid in enumerate(("39", "39", "140")):
            equipos["2"].append({
                "fecha": datetime(2026, 11, 1 + i, tzinfo=timezone.utc),
                "rol": "visitante", "favor": 1.5, "contra": 2.0, "liga_id": lid
            })
        resultado = motor.analizar_conteo(
            "1", "2", fecha_objetivo, "39", "amarillas", "Tarjetas amarillas",
            equipos, liga, (3.5, 4.5)
        )
        self.assertTrue(resultado["disponible"])
        self.assertEqual(resultado["muestras"]["origen_equipo"],
                         "otras_competiciones_mismo_rol")
        self.assertEqual(resultado["muestras"]["referencia"], 8)


    def test_historial_corners_con_todos_los_valores_en_cero_es_valido(self):
        fecha = datetime(2026, 12, 1, tzinfo=timezone.utc)
        partido = {
            "fecha": fecha, "liga_id": "39", "local_id": "1", "visitante_id": "2",
            "goles_local": 0, "goles_visitante": 0,
            "estadisticas": {
                "local": {
                    "corners": 0, "amarillas": 0, "rojas": 0,
                    "tiros_arco": 0, "tiros_totales": 0, "faltas": 0
                },
                "visitante": {
                    "corners": 0, "amarillas": 0, "rojas": 0,
                    "tiros_arco": 0, "tiros_totales": 0, "faltas": 0
                },
            },
        }
        _, _, equipos_corners, ligas_corners = motor.construir_historial([partido])
        self.assertEqual(len(equipos_corners["1"]), 1)
        self.assertEqual(len(equipos_corners["2"]), 1)
        self.assertEqual(equipos_corners["1"][0]["favor"], 0)
        self.assertEqual(equipos_corners["2"][0]["favor"], 0)
        self.assertEqual(ligas_corners["39"][0]["total"], 0)

    def test_calibracion_isotonica_sin_validacion_predictiva_no_habilita_alertas(self):
        from unittest.mock import patch
        nodos = [[0.6, 0.7, 100], [0.8, 0.82, 100]]
        with patch.object(motor, "cargar_calibracion_activa",
                          return_value={"Más de 8.5 córners": nodos}):
            with patch.object(motor, "cargar_validaciones_predictivas", return_value=set()):
                oportunidades = motor.construir_oportunidades(
                    {"fixture_id": 1001},
                    [{"mercado": "Más de 8.5 córners", "probabilidad": 80.0,
                      "confianza_modelo": "Media"}],
                    {}, "Media"
                )
        self.assertEqual(len(oportunidades), 1)
        self.assertFalse(oportunidades[0]["probabilidad_validada"])
        self.assertFalse(oportunidades[0]["validacion_predictiva_activa"])
        self.assertFalse(oportunidades[0]["calibracion_aplicada"])
        self.assertIn("pendiente de validación", oportunidades[0]["metodo_probabilidad"])

    def test_mercado_predictivamente_validado_no_se_marca_como_isotonico(self):
        from unittest.mock import patch
        with patch.object(motor, "cargar_calibracion_activa", return_value={}):
            with patch.object(motor, "cargar_validaciones_predictivas",
                              return_value={"Más de 2.5 goles"}):
                oportunidades = motor.construir_oportunidades(
                    {"fixture_id": 999},
                    [{"mercado":"Más de 2.5 goles","probabilidad":72.0}],
                    {}, "Media"
                )
        self.assertEqual(len(oportunidades), 1)
        self.assertTrue(oportunidades[0]["probabilidad_validada"])
        self.assertFalse(oportunidades[0]["calibracion_aplicada"])
        self.assertIn("walk-forward",oportunidades[0]["estado_probabilidad"])


    def test_candidatos_nuevos_quedan_pendientes_de_cuota_bet365(self):
        candidatos = motor.construir_candidatos({"Más de 2.5 goles": 0.75})
        self.assertEqual(len(candidatos), 1)
        self.assertIn("cuota_bet365", candidatos[0])
        self.assertNotIn("cuota_betano", candidatos[0])
        self.assertEqual(
            candidatos[0]["estado"],
            "Pendiente de comparar con cuota real de Bet365",
        )

if __name__ == "__main__":
    unittest.main()
