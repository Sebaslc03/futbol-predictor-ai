#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
from datetime import datetime, timezone

from registrar_resultados_contexto_jugadores import enriquecer
from seguimiento_predicciones import evaluar


class PruebasRegistroResultadosContexto(unittest.TestCase):
    def setUp(self):
        self.fila = {
            "fixture_id": 123,
            "fecha": "2026-12-20T18:00:00Z",
            "contexto_capturado_en": "2026-12-20T15:00:00Z",
            "modelo_generado_en": "2026-12-20T15:05:00Z",
            "modelo_entrenado_hasta": "2026-12-19T23:00:00Z",
            "probabilidades_base": {
                "Más de 2.5 goles": 65.0,
                "Menos de 3.5 goles": 80.0,
            },
            "probabilidades_experimentales": {},
            "resultados": {},
        }

    def evaluar(self, mercado, resultado):
        if mercado == "Más de 2.5 goles":
            return resultado["goles_local"] + resultado["goles_visitante"] > 2.5
        if mercado == "Menos de 3.5 goles":
            return resultado["goles_local"] + resultado["goles_visitante"] < 3.5
        return None

    def test_vincula_por_fixture_y_guarda_booleanos_reales(self):
        datos = {"registros": [self.fila]}
        resultado = {"123": {"goles_local": 2, "goles_visitante": 1}}
        resumen = enriquecer(datos, resultado, self.evaluar,
                             datetime(2026, 12, 21, tzinfo=timezone.utc))
        guardados = datos["registros"][0]["resultados"]
        self.assertEqual(guardados, {
            "Más de 2.5 goles": True,
            "Menos de 3.5 goles": True,
        })
        self.assertEqual(resumen["resultados_mercado_agregados"], 2)
        self.assertEqual(datos["registros"][0]["probabilidades_experimentales"], {})

    def test_no_sobrescribe_resultados_existentes(self):
        self.fila["resultados"] = {"Más de 2.5 goles": False}
        datos = {"registros": [self.fila]}
        enriquecer(datos, {"123": {"goles_local": 2, "goles_visitante": 1}},
                   self.evaluar)
        self.assertFalse(datos["registros"][0]["resultados"]["Más de 2.5 goles"])
        self.assertTrue(datos["registros"][0]["resultados"]["Menos de 3.5 goles"])

    def test_no_inventa_resultados_ni_cierra_sin_fuente(self):
        datos = {"registros": [self.fila]}
        resumen = enriquecer(datos, {}, self.evaluar)
        self.assertEqual(datos["registros"][0]["resultados"], {})
        self.assertEqual(resumen["fixtures_sin_resultado"], 1)

    def test_rechaza_captura_posterior_al_inicio(self):
        self.fila["contexto_capturado_en"] = "2026-12-20T18:00:00Z"
        datos = {"registros": [self.fila]}
        resumen = enriquecer(
            datos, {"123": {"goles_local": 2, "goles_visitante": 1}}, self.evaluar
        )
        self.assertEqual(datos["registros"][0]["resultados"], {})
        self.assertEqual(resumen["snapshots_omitidos"], 1)

    def test_linea_entera_exacta_se_considera_nula_y_no_fallo(self):
        resultado = {"goles_local": 1, "goles_visitante": 1,
                     "estadisticas": {"corners": 8}}
        self.assertIsNone(evaluar("Más de 8 córners", resultado))
        self.assertIsNone(evaluar("Menos de 8 córners", resultado))

    def test_no_registra_mercado_si_no_hay_estadistica_suficiente(self):
        datos = {"registros": [self.fila]}
        evaluar_parcial = lambda mercado, resultado: None
        enriquecer(datos, {"123": {"goles_local": 1, "goles_visitante": 0}},
                   evaluar_parcial)
        self.assertEqual(datos["registros"][0]["resultados"], {})


if __name__ == "__main__":
    unittest.main()
