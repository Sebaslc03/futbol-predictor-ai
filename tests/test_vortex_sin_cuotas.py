#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
from datetime import datetime, timezone

import vortex_sin_cuotas as sombra


class PruebasVortexSinCuotas(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)

    def test_registra_solo_oportunidades_con_filtros_existentes(self):
        fuente = {"generado_en": "2026-12-22T11:00:00+00:00", "predicciones": [{
            "fixture_id": 10, "fecha": "2026-12-23T18:00:00+00:00",
            "liga": "Liga", "local": "A", "visitante": "B", "confianza": "Media",
            "selector_oportunidades": [
                {"mercado": "Más de 1.5 goles", "probabilidad": 72.5, "confianza_modelo": "Media"},
                {"mercado": "Más de 2.5 goles", "probabilidad": 64.9, "confianza_modelo": "Alta"},
                {"mercado": "Mercado experimental", "probabilidad": 80, "confianza_modelo": "Baja"},
            ],
            "contexto_jugadores": {"disponible": True, "alineacion_verificada": False},
        }]}
        salida = sombra.construir_registro(fuente, ahora=self.ahora)
        self.assertEqual(len(salida["pronosticos"]), 1)
        fila = salida["pronosticos"][0]
        self.assertEqual(fila["probabilidad"], 72.5)
        self.assertIsNone(fila["cuota_casa"])
        self.assertEqual(fila["contexto_jugadores_ref"], "10")
        self.assertTrue(salida["contexto_jugadores_por_fixture"]["10"]["disponible"])
        self.assertFalse(salida["envia_telegram"])
        self.assertFalse(salida["modifica_historial_oficial"])


    def test_descarta_partidos_pasados_o_sin_fecha_verificable(self):
        fuente = {"predicciones": [{
            "fixture_id": 20, "fecha": "2026-12-21T18:00:00+00:00", "confianza": "Alta",
            "selector_oportunidades": [{"mercado": "Más de 1.5 goles", "probabilidad": 80, "confianza_modelo": "Alta"}],
        }, {
            "fixture_id": 21, "confianza": "Alta",
            "selector_oportunidades": [{"mercado": "Más de 1.5 goles", "probabilidad": 80, "confianza_modelo": "Alta"}],
        }]}
        salida = sombra.construir_registro(fuente, ahora=self.ahora)
        self.assertEqual(salida["pronosticos"], [])
        self.assertEqual(salida["resumen"]["descartados_por_validacion"], 2)


    def test_evalua_goles_y_doble_oportunidad_con_resultado_real(self):
        fuente = {"predicciones": []}
        anterior = {"pronosticos": [
            {"id": "p1", "fixture_id": "30", "fecha": "2026-12-20T18:00:00+00:00", "mercado": "Más de 1.5 goles", "resultado": None},
            {"id": "p2", "fixture_id": "30", "fecha": "2026-12-20T18:00:00+00:00", "mercado": "Doble oportunidad 1X", "resultado": None},
            {"id": "p3", "fixture_id": "30", "fecha": "2026-12-20T18:00:00+00:00", "mercado": "Ambos marcan: Sí", "resultado": None},
        ]}
        historico = {"partidos": [{
            "fixture_id": 30, "estado": "FT", "goles_local": 2, "goles_visitante": 1,
            "estadisticas": None,
        }]}
        salida = sombra.construir_registro(fuente, anterior, ahora=self.ahora, historico=historico)
        filas = {p["mercado"]: p for p in salida["pronosticos"]}
        self.assertEqual(filas["Más de 1.5 goles"]["resultado"], 1)
        self.assertEqual(filas["Doble oportunidad 1X"]["resultado"], 1)
        self.assertEqual(filas["Ambos marcan: Sí"]["resultado"], 1)
        self.assertEqual(salida["resumen"]["evaluados"], 3)

    def test_evalua_estadisticas_solo_si_hay_datos_reales(self):
        fuente = {"predicciones": []}
        anterior = {"pronosticos": [
            {"id": "p4", "fixture_id": "31", "fecha": "2026-12-20T18:00:00+00:00", "mercado": "Más de 8.5 córners", "resultado": None},
            {"id": "p5", "fixture_id": "31", "fecha": "2026-12-20T18:00:00+00:00", "mercado": "Más de 20.5 tiros totales", "resultado": None},
        ]}
        historico = {"partidos": [{
            "fixture_id": 31, "estado": "FT", "goles_local": 1, "goles_visitante": 0,
            "estadisticas": {
                "local": {"corners": 6, "tiros_totales": 12},
                "visitante": {"corners": 4, "tiros_totales": 9},
            },
        }]}
        salida = sombra.construir_registro(fuente, anterior, ahora=self.ahora, historico=historico)
        filas = {p["mercado"]: p for p in salida["pronosticos"]}
        self.assertEqual(filas["Más de 8.5 córners"]["resultado"], 1)
        self.assertEqual(filas["Más de 20.5 tiros totales"]["resultado"], 1)
        self.assertEqual(filas["Más de 8.5 córners"]["resultado_real"]["estadisticas"]["local"]["corners"], 6)
        self.assertEqual(filas["Más de 8.5 córners"]["resultado_real"]["estadisticas"]["visitante"]["corners"], 4)
        self.assertEqual(salida["resumen"]["evaluados"], 2)

    def test_no_duplica_y_conserva_resultados_cerrados(self):
        fuente = {"predicciones": [{
            "fixture_id": 10, "fecha": "2026-12-23T18:00:00+00:00", "confianza": "Alta",
            "selector_oportunidades": [{"mercado": "Más de 1.5 goles", "probabilidad": 80, "confianza_modelo": "Alta"}],
        }]}
        first = sombra.construir_registro(fuente, ahora=self.ahora)
        first["pronosticos"][0]["resultado"] = 1
        first["pronosticos"][0]["evaluado_en"] = "2026-12-24T00:00:00+00:00"
        second = sombra.construir_registro(fuente, first, self.ahora)
        self.assertEqual(len(second["pronosticos"]), 1)
        self.assertEqual(second["pronosticos"][0]["resultado"], 1)
        self.assertEqual(second["pronosticos"][0].get("resultado_real"), first["pronosticos"][0].get("resultado_real"))
        self.assertEqual(second["resumen"]["aciertos"], 1)
        self.assertEqual(second["resumen"]["nuevos_en_ejecucion"], 0)


    def test_ejecutar_cierra_con_resultados_combinados_de_fuentes_verificadas(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entrada = root / "entrada.json"
            salida = root / "salida.json"
            entrada.write_text(json.dumps({"predicciones": []}), encoding="utf-8")
            salida.write_text(json.dumps({"pronosticos": [{
                "id": "p9", "fixture_id": "9",
                "fecha": "2026-12-20T12:00:00+00:00",
                "mercado": "Más de 8.5 córners", "resultado": None,
            }]}), encoding="utf-8")
            resultados = {"9": {
                "fixture_id": 9, "estado": "FT",
                "goles_local": 1, "goles_visitante": 0,
                "estadisticas": {"por_equipo": {
                    "local": {"corners": 6},
                    "visitante": {"corners": 4},
                }},
            }}
            with patch.object(sombra.seguimiento, "construir_resultados", return_value=resultados):
                resultado = sombra.ejecutar(entrada, salida)

        self.assertEqual(resultado["pronosticos"][0]["resultado"], 1)
        self.assertEqual(resultado["resumen"]["evaluados"], 1)


if __name__ == "__main__":
    unittest.main()
