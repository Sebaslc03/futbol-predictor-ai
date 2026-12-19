#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
from datetime import datetime, timezone

from registrar_resultados_contexto_jugadores import enriquecer


class PruebasRegistroResultadosContexto(unittest.TestCase):
    def setUp(self):
        self.fila = {
            "fixture_id": 123,
            "fecha": "2026-12-20T18:00:00Z",
            "modelo_generado_en": "2026-12-20T15:05:00Z",
            "contexto_capturado_en": "2026-12-20T15:00:00Z",
            "modelo_entrenado_hasta": "2026-12-19T23:00:00Z",
            "snapshot_contexto": {},
            "observaciones_contexto": [{
                "capturado_en": "2026-12-20T15:00:00Z",
                "modelo_entrenado_hasta": "2026-12-19T23:00:00Z",
                "contexto": {
                    "bajas_verificadas": True,
                    "local": {
                        "bajas": {
                            "estado": "disponible",
                            "cantidad": 1,
                            "jugadores": [{"id": 10, "nombre": "Jugador"}],
                        }
                    },
                },
            }],
            "probabilidades_base": {
                "Más de 2.5 goles": 65.0,
                "Menos de 3.5 goles": 80.0,
            },
            "probabilidades_experimentales": {},
            "resultados": {},
        }

    def evaluar(self, mercado, resultado):
        total = resultado["goles_local"] + resultado["goles_visitante"]
        if mercado == "Más de 2.5 goles":
            return total > 2.5
        if mercado == "Menos de 3.5 goles":
            return total < 3.5
        return None

    def registrar(self, fila=None, resultados=None):
        datos = {"registros": [fila or self.fila]}
        resumen = enriquecer(
            datos,
            resultados if resultados is not None else {
                "123": {"fecha": "2026-12-20T18:00:00Z", "goles_local": 2, "goles_visitante": 1}
            },
            self.evaluar,
            datetime(2026, 12, 21, tzinfo=timezone.utc),
        )
        return datos, resumen

    def test_vincula_resultado_a_observacion_real_prepartido(self):
        datos, resumen = self.registrar()
        guardados = datos["registros"][0]["resultados"]
        self.assertEqual(guardados, {
            "Más de 2.5 goles": True,
            "Menos de 3.5 goles": True,
        })
        self.assertEqual(resumen["resultados_mercado_agregados"], 2)
        self.assertEqual(datos["registros"][0]["probabilidades_experimentales"], {})

    def test_no_sobrescribe_resultados_existentes(self):
        self.fila["resultados"] = {"Más de 2.5 goles": False}
        datos, _ = self.registrar()
        self.assertFalse(datos["registros"][0]["resultados"]["Más de 2.5 goles"])
        self.assertTrue(datos["registros"][0]["resultados"]["Menos de 3.5 goles"])

    def test_no_inventa_resultados_ni_cierra_sin_fuente(self):
        datos, resumen = self.registrar(resultados={})
        self.assertEqual(datos["registros"][0]["resultados"], {})
        self.assertEqual(resumen["fixtures_sin_resultado"], 1)

    def test_registra_resultado_base_aunque_la_captura_sea_posterior_al_inicio(self):
        self.fila["observaciones_contexto"][0]["capturado_en"] = "2026-12-20T18:00:00Z"
        datos, resumen = self.registrar()
        self.assertEqual(datos["registros"][0]["resultados"]["Más de 2.5 goles"], True)
        self.assertEqual(resumen["snapshots_sin_contexto_prepartido_valido"], 1)

    def test_registra_resultado_base_aunque_el_contexto_no_tenga_datos(self):
        self.fila["observaciones_contexto"][0]["contexto"] = {
            "disponible": True,
            "local": {"bajas": {"estado": "no_consultado", "cantidad": None, "jugadores": []}},
        }
        datos, resumen = self.registrar()
        self.assertEqual(datos["registros"][0]["resultados"]["Más de 2.5 goles"], True)
        self.assertEqual(resumen["snapshots_sin_contexto_prepartido_valido"], 1)

    def test_registra_resultado_base_aunque_entrenamiento_sea_posterior_a_captura(self):
        self.fila["observaciones_contexto"][0]["modelo_entrenado_hasta"] = "2026-12-20T15:01:00Z"
        datos, resumen = self.registrar()
        self.assertEqual(datos["registros"][0]["resultados"]["Más de 2.5 goles"], True)
        self.assertEqual(resumen["snapshots_sin_contexto_prepartido_valido"], 1)

    def test_no_registra_mercado_si_no_hay_estadistica_suficiente(self):
        datos = {"registros": [self.fila]}
        resumen = enriquecer(
            datos, {"123": {"fecha": "2026-12-20T18:00:00Z", "goles_local": 1, "goles_visitante": 0}},
            lambda mercado, resultado: None,
        )
        self.assertEqual(datos["registros"][0]["resultados"], {})
        self.assertEqual(resumen["resultados_mercado_agregados"], 0)

    def test_bloquea_resultado_con_fecha_de_otro_partido(self):
        datos, resumen = self.registrar(resultados={
            "123": {"fecha": "2026-12-05T17:15:00Z", "goles_local": 1, "goles_visitante": 2}
        })
        fila = datos["registros"][0]
        self.assertEqual(fila["estado"], "cuarentena_fecha_incompatible")
        self.assertEqual(fila["resultados"], {})
        self.assertEqual(resumen["fixtures_fecha_incompatible"], 1)

    def test_cuarentena_conserva_resultados_previos_sin_validarlos(self):
        self.fila["resultados"] = {"Más de 2.5 goles": True}
        self.fila["resultados_detalle"] = {"Más de 2.5 goles": {
            "fixture_id": "123", "goles_local": 2, "goles_visitante": 1
        }}
        datos, _ = self.registrar(resultados={
            "123": {"fecha": "2026-12-05T17:15:00Z", "goles_local": 1, "goles_visitante": 2}
        })
        fila = datos["registros"][0]
        self.assertEqual(fila["resultados"], {})
        self.assertIn("Más de 2.5 goles", fila["resultados_en_cuarentena"]["resultados"])

    def test_bloquea_resultado_si_falta_fecha_de_la_fuente(self):
        datos, resumen = self.registrar(resultados={
            "123": {"goles_local": 2, "goles_visitante": 1}
        })
        self.assertEqual(datos["registros"][0]["resultados"], {})
        self.assertEqual(resumen["fixtures_fecha_incompatible"], 1)


if __name__ == "__main__":
    unittest.main()
