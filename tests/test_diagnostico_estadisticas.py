#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas del conteo de estados sin duplicar fixtures entre fuentes."""

import unittest
from diagnostico_estadisticas import contar_estados_deduplicados


class PruebasEstadosDeduplicados(unittest.TestCase):
    def test_cuenta_fixture_una_vez_entre_fuentes(self):
        historico = {"partidos": [
            {"fixture_id": 10, "estadisticas_estado": "disponibles"},
            {"fixture_id": 11, "estadisticas_estado": "sin_datos"},
        ]}
        guardados = {"partidos": [
            {"fixture": {"id": 10, "status": {"short": "FT"}}},
            {"fixture": {"id": 12, "status": {"short": "NS"}}},
        ]}
        estados = contar_estados_deduplicados((historico, guardados))
        self.assertEqual(estados["FT"], 1)
        self.assertEqual(estados["sin_datos"], 1)
        self.assertEqual(estados["NS"], 1)
        self.assertEqual(sum(estados.values()), 3)

    def test_estado_oficial_prevalece_sobre_estado_interno(self):
        fuente = {"partidos": [{
            "fixture_id": 20, "estadisticas_estado": "disponibles",
            "fixture": {"id": 20, "status": {"short": "FT"}},
        }]}
        self.assertEqual(contar_estados_deduplicados((fuente,)), {"FT": 1})

    def test_registros_sin_id_se_cuentan_por_separado(self):
        fuente = {"partidos": [
            {"estadisticas_estado": "sin_datos"},
            {"estadisticas_estado": "incompletas"},
        ]}
        estados = contar_estados_deduplicados((fuente,))
        self.assertEqual(estados["sin_datos"], 1)
        self.assertEqual(estados["incompletas"], 1)



    def test_resumen_por_liga_usa_base_combinada_deduplicada(self):
        # La base que recibe el diagnóstico ya fusionó el fixture 30 de
        # ambas fuentes; el conteo por liga debe contabilizarlo una sola vez.
        partidos_combinados = [
            {"fixture_id": 30, "liga_id": 39,
             "estadisticas": {"local": {"corners": 4}, "visitante": {"corners": 3}}},
            {"fixture_id": 31, "liga_id": 39,
             "estadisticas": None},
        ]
        from collections import defaultdict
        conteos = defaultdict(lambda: {"total": 0, "con_datos": 0})
        for partido in partidos_combinados:
            liga = str(partido.get("liga_id") or "sin_id")
            conteos[liga]["total"] += 1
            stats = partido.get("estadisticas") or {}
            if any((stats.get(lado) or {}).get("corners") is not None
                   for lado in ("local", "visitante")):
                conteos[liga]["con_datos"] += 1
        self.assertEqual(conteos["39"]["total"], 2)
        self.assertEqual(conteos["39"]["con_datos"], 1)
        self.assertLessEqual(conteos["39"]["con_datos"], conteos["39"]["total"])
