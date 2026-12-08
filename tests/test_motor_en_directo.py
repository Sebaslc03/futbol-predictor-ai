#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas del modelo conservador de goles en directo."""

import unittest
from datetime import datetime, timedelta, timezone

import motor_en_directo as live


class PruebasMotorEnDirecto(unittest.TestCase):
    def partido(self, estado="2H", minuto=60, goles_local=1, goles_visitante=0):
        return {
            "fixture": {
                "id": 9001,
                "status": {"short": estado, "elapsed": minuto, "extra": None},
            },
            "league": {"id": 39, "name": "Competición de prueba", "country": "Prueba"},
            "teams": {
                "home": {"id": 1, "name": "Local"},
                "away": {"id": 2, "name": "Visitante"},
            },
            "goals": {"home": goles_local, "away": goles_visitante},
        }

    def historiales(self):
        ahora = datetime.now(timezone.utc)
        local = []
        visitante = []
        liga = []
        for i in range(20):
            fecha = ahora - timedelta(days=30 - i)
            local.append({
                "fecha": fecha, "rol": "local", "favor": 2,
                "contra": 1, "liga_id": "39",
            })
            visitante.append({
                "fecha": fecha, "rol": "visitante", "favor": 1,
                "contra": 1, "liga_id": "39",
            })
            liga.append({
                "fecha": fecha, "goles_local": 1.5, "goles_visitante": 1.0,
            })
        return {"1": local}, {"2": visitante}, {"39": liga}, ahora

    def test_rechaza_partidos_finalizados(self):
        equipos_l, equipos_v, ligas, ahora = self.historiales()
        resultado = live.analizar_partido(
            self.partido(estado="FT", minuto=90), {**equipos_l, **equipos_v}, ligas, ahora
        )
        self.assertIsNone(resultado)

    def test_no_publica_con_muestras_insuficientes(self):
        ahora = datetime.now(timezone.utc)
        resultado = live.analizar_partido(
            self.partido(), {"1": [], "2": []}, {"39": []}, ahora
        )
        self.assertFalse(resultado["disponible"])
        self.assertEqual(resultado["mercados"], [])

    def test_probabilidad_respeta_goles_actuales(self):
        # Si ya hay dos goles, más de 1.5 es seguro independientemente de la media restante.
        self.assertEqual(live.probabilidad_over(0.2, 2, 1.5), 100.0)

    def test_probabilidades_over_y_under_suman_cien(self):
        equipos_l, equipos_v, ligas, ahora = self.historiales()
        equipos = {**equipos_l, **equipos_v}
        resultado = live.analizar_partido(self.partido(), equipos, ligas, ahora)
        self.assertTrue(resultado["disponible"])
        for mercado in resultado["mercados"]:
            self.assertAlmostEqual(mercado["mas_de"] + mercado["menos_de"], 100.0, places=1)

    def partido_con_stats(self, sello=None):
        partido = self.partido(minuto=60)
        partido["estadisticas_actualizadas_en"] = sello or datetime.now(timezone.utc).isoformat()
        partido["estadisticas"] = [
            {"team": {"id": 1}, "statistics": [
                {"type": "Corner Kicks", "value": 4},
                {"type": "Yellow Cards", "value": 1},
                {"type": "Total Shots", "value": 10},
                {"type": "Shots on Goal", "value": 3},
                {"type": "Fouls", "value": 12},
            ]},
            {"team": {"id": 2}, "statistics": [
                {"type": "Corner Kicks", "value": 3},
                {"type": "Yellow Cards", "value": 2},
                {"type": "Total Shots", "value": 8},
                {"type": "Shots on Goal", "value": 4},
                {"type": "Fouls", "value": 10},
            ]},
        ]
        return partido

    def historial_stats(self, cantidad=20):
        return [{
            "liga_id": 39,
            "estado": "FT",
            "estadisticas": {
                "local": {"corners": 5, "amarillas": 2, "tiros_totales": 11, "tiros_arco": 4, "faltas": 11},
                "visitante": {"corners": 4, "amarillas": 2, "tiros_totales": 9, "tiros_arco": 3, "faltas": 12},
            },
        } for _ in range(cantidad)]

    def test_calcula_mercados_stats_con_muestra_suficiente(self):
        ahora = datetime.now(timezone.utc)
        partido = self.partido_con_stats()
        refs = live.referencias_stats_competicion(self.historial_stats(20))
        resultado = live.analizar_estadisticas_en_directo(partido, refs, ahora)
        self.assertTrue(resultado["disponible"])
        self.assertEqual({m["campo"] for m in resultado["mercados"]},
                         {"corners", "amarillas", "tiros_totales", "tiros_arco", "faltas"})
        for mercado in resultado["mercados"]:
            self.assertAlmostEqual(mercado["mas_de"] + mercado["menos_de"], 100.0, places=1)

    def test_no_calcula_stats_con_muestra_insuficiente(self):
        ahora = datetime.now(timezone.utc)
        partido = self.partido_con_stats()
        refs = live.referencias_stats_competicion(self.historial_stats(14))
        resultado = live.analizar_estadisticas_en_directo(partido, refs, ahora)
        self.assertFalse(resultado["disponible"])
        self.assertEqual(resultado["mercados"], [])
        self.assertEqual(resultado["actuales"]["corners"], 7)
        self.assertEqual(resultado["actuales"]["amarillas"], 3)

    def test_no_usa_estadisticas_antiguas(self):
        ahora = datetime.now(timezone.utc)
        sello = (ahora - timedelta(minutes=60)).isoformat()
        partido = self.partido_con_stats(sello)
        refs = live.referencias_stats_competicion(self.historial_stats(20))
        resultado = live.analizar_estadisticas_en_directo(partido, refs, ahora)
        self.assertFalse(resultado["disponible"])
        self.assertIn("desactualizadas", resultado["motivo"])

    def test_no_usa_estadisticas_si_no_hay_sello_de_actualizacion(self):
        ahora = datetime.now(timezone.utc)
        partido = self.partido_con_stats()
        partido.pop("estadisticas_actualizadas_en")
        refs = live.referencias_stats_competicion(self.historial_stats(20))
        resultado = live.analizar_estadisticas_en_directo(partido, refs, ahora)
        self.assertFalse(resultado["disponible"])

    def test_cuenta_tarjetas_rojas_desde_eventos_reales(self):
        partido = self.partido()
        partido["events"] = [
            {"type": "Card", "detail": "Yellow Card"},
            {"type": "Card", "detail": "Red Card"},
            {"type": "Card", "detail": "Second Yellow Card"},
            {"type": "subst", "detail": "Substitution"},
        ]
        self.assertEqual(live.contar_tarjetas_rojas_eventos(partido), 2)

    def test_eventos_ausentes_no_se_presentan_como_cero(self):
        partido = self.partido()
        self.assertIsNone(live.contar_tarjetas_rojas_eventos(partido))

    def test_cuenta_cero_si_api_entrega_lista_de_eventos_vacia(self):
        partido = self.partido()
        partido["events"] = []
        self.assertEqual(live.contar_tarjetas_rojas_eventos(partido), 0)

    def test_no_calcula_minuto_90_o_mas(self):
        equipos_l, equipos_v, ligas, ahora = self.historiales()
        resultado = live.analizar_partido(
            self.partido(minuto=90), {**equipos_l, **equipos_v}, ligas, ahora
        )
        self.assertIsNone(resultado)


if __name__ == "__main__":
    unittest.main()
