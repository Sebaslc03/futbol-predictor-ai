#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas del conteo de estados sin duplicar fixtures entre fuentes."""

import unittest
from datetime import datetime, timezone, timedelta
from diagnostico_estadisticas import contar_estados_deduplicados, resumir_consultas_por_liga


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




class PruebasCoberturaConsultasPorLiga(unittest.TestCase):
    def test_separa_completos_parciales_sin_datos_y_no_consultados(self):
        ahora = datetime(2026, 12, 11, tzinfo=timezone.utc)
        partidos = [
            {"liga_id": 39, "liga": "Premier League", "estadisticas_estado": "disponibles",
             "estadisticas": {"local": {"corners": 4}, "visitante": {"corners": 3}}},
            {"liga_id": 39, "liga": "Premier League", "estadisticas_estado": "incompletas",
             "estadisticas": {"local": {"corners": 2}}, "estadisticas_consultadas_en": ahora.isoformat(),
             "estadisticas_intentos": 1},
            {"liga_id": 39, "liga": "Premier League", "estadisticas_estado": "sin_datos",
             "estadisticas_consultadas_en": (ahora - timedelta(days=2)).isoformat(),
             "estadisticas_intentos": 1},
            {"liga_id": 39, "liga": "Premier League", "estadisticas_estado": "sin_datos"},
        ]
        resultado = resumir_consultas_por_liga(partidos, ahora)[0]
        self.assertEqual(resultado["total"], 4)
        self.assertEqual(resultado["con_estadisticas_completas"], 1)
        self.assertEqual(resultado["con_estadisticas_parciales"], 1)
        self.assertEqual(resultado["consultados_sin_datos"], 1)
        self.assertEqual(resultado["nunca_consultados"], 1)
        self.assertEqual(resultado["reintento_pendiente"], 1)
        self.assertEqual(resultado["reintento_vencido"], 1)

    def test_reintentos_respetan_espera_progresiva(self):
        ahora = datetime(2026, 12, 11, tzinfo=timezone.utc)
        partidos = [
            {"liga_id": 1, "estadisticas_consultadas_en":
             (ahora - timedelta(days=3)).isoformat(), "estadisticas_intentos": 2},
            {"liga_id": 1, "estadisticas_consultadas_en":
             (ahora - timedelta(days=8)).isoformat(), "estadisticas_intentos": 2},
        ]
        resultado = resumir_consultas_por_liga(partidos, ahora)[0]
        self.assertEqual(resultado["reintento_pendiente"], 1)
        self.assertEqual(resultado["reintento_vencido"], 1)
