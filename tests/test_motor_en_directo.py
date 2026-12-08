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

    def test_no_calcula_minuto_90_o_mas(self):
        equipos_l, equipos_v, ligas, ahora = self.historiales()
        resultado = live.analizar_partido(
            self.partido(minuto=90), {**equipos_l, **equipos_v}, ligas, ahora
        )
        self.assertIsNone(resultado)


if __name__ == "__main__":
    unittest.main()
