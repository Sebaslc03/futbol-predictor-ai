#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas del contexto individual incorporado al motor VORTEX."""

import unittest

import contexto_jugadores as contexto


class PruebasContextoJugadores(unittest.TestCase):
    def setUp(self):
        self.temporada = {
            "competiciones": {
                "10:39:2026": {
                    "team_id": 10, "league_id": 39, "season": 2026,
                    "team_name": "Local", "league_name": "Liga",
                    "jugadores": [
                        {"player": {"id": 1}, "statistics": [{
                            "games": {"minutes": 900, "appearences": 10, "rating": "7.2"},
                            "goals": {"total": 4, "assists": 2},
                            "shots": {"total": 20, "on": 8},
                            "cards": {"yellow": 2, "red": 0},
                        }]},
                        {"player": {"id": 2}, "statistics": [{
                            "games": {"minutes": 450, "appearences": 5, "rating": "6.8"},
                            "goals": {"total": 1, "assists": 1},
                            "shots": {"total": 5, "on": 2},
                            "cards": {"yellow": 1, "red": 1},
                        }]},
                    ],
                }
            }
        }

    def test_agrega_estadisticas_individuales_por_equipo_liga_temporada(self):
        indice = contexto.construir_indice_temporada(self.temporada)
        resumen = indice[("10", "39", "2026")]
        self.assertEqual(resumen["jugadores_con_estadisticas"], 2)
        self.assertEqual(resumen["minutos_totales"], 1350)
        self.assertEqual(resumen["goles"], 5)
        self.assertEqual(resumen["asistencias"], 3)
        self.assertEqual(resumen["tiros_a_puerta"], 10)
        self.assertEqual(resumen["tarjetas_rojas"], 1)
        self.assertEqual(resumen["valoracion_media"], 7.0)

    def test_no_mezcla_competiciones_ni_temporadas(self):
        indice = contexto.construir_indice_temporada(self.temporada)
        self.assertNotIn(("10", "241", "2026"), indice)
        self.assertNotIn(("10", "39", "2025"), indice)

    def test_bajas_y_alineacion_se_asocian_al_equipo_correcto(self):
        indice = contexto.construir_indice_temporada(self.temporada)
        fixtures = {"fixtures": {"123": {
            "bajas": {"estado": "disponible", "datos": [
                {"team": {"id": 10}, "player": {"id": 7, "name": "Lesionado"}, "type": "Missing Fixture", "reason": "Lesión"},
                {"team": {"id": 20}, "player": {"id": 8, "name": "Rival"}},
            ]},
            "alineacion": {"estado": "disponible", "datos": [
                {"team": {"id": 10}, "formation": "4-3-3",
                 "startXI": [{"player": {"id": 1, "name": "Titular", "pos": "F"}}],
                 "substitutes": [{"player": {"id": 2, "name": "Suplente", "pos": "M"}}]},
            ]},
        }}}
        resultado = contexto.contexto_para_partido(123, 10, 20, 39, 2026, indice, fixtures)
        self.assertEqual(resultado["local"]["bajas"]["cantidad"], 1)
        self.assertEqual(resultado["visitante"]["bajas"]["cantidad"], 1)
        self.assertEqual(resultado["visitante"]["bajas"]["jugadores"][0]["nombre"], "Rival")
        self.assertEqual(resultado["local"]["alineacion"]["titulares"], 1)
        self.assertEqual(resultado["local"]["alineacion"]["suplentes"], 1)
        self.assertEqual(resultado["local"]["alineacion"]["formacion"], "4-3-3")

    def test_sin_consulta_no_inventa_cero_bajas_ni_alineacion(self):
        indice = contexto.construir_indice_temporada({})
        resultado = contexto.contexto_para_partido(999, 10, 20, 39, 2026, indice, {})
        self.assertEqual(resultado["local"]["bajas"]["cantidad"], None)
        self.assertEqual(resultado["local"]["bajas"]["estado"], "no_consultado")
        self.assertIsNone(resultado["local"]["alineacion"]["titulares"])
        self.assertFalse(resultado["disponible"])

    def test_conserva_metricas_individuales_y_nivel_de_disponibilidad(self):
        indice = contexto.construir_indice_temporada(self.temporada)
        jugador = indice[("10", "39", "2026")]["detalle_jugadores"][0]
        self.assertEqual(jugador["id"], 1)
        self.assertEqual(jugador["minutos"], 900)
        self.assertEqual(jugador["goles"], 4)
        self.assertEqual(jugador["asistencias"], 2)
        self.assertEqual(jugador["tiros_a_puerta"], 8)
        self.assertEqual(jugador["rojas"], 0)
        resultado = contexto.contexto_para_partido(123, 10, 20, 39, 2026, indice, {})
        self.assertTrue(resultado["estadisticas_individuales_disponibles"])
        self.assertFalse(resultado["bajas_verificadas"])
        self.assertFalse(resultado["alineacion_verificada"])
        self.assertEqual(resultado["nivel_datos"], "estadisticas_individuales_temporada")

    def test_contexto_no_modifica_probabilidades_sin_calibracion(self):
        resultado = contexto.contexto_para_partido(999, 10, 20, 39, 2026, {}, {})
        self.assertFalse(resultado["ajuste_probabilidades"]["aplicado"])
        self.assertIn("Sin calibración", resultado["ajuste_probabilidades"]["motivo"])


if __name__ == "__main__":
    unittest.main()
