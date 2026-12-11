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


