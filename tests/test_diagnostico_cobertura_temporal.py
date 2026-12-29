import unittest

from diagnostico_cobertura_temporal import diagnosticar


class DiagnosticoCoberturaTemporalTests(unittest.TestCase):
    def partido(self, fixture, kickoff, captured, league=10, home=1, away=2, stats=True):
        value = {
            "fixture_id": fixture,
            "fecha": kickoff,
            "capturado_en": captured,
            "estadisticas_consultadas_en": captured,
            "estadisticas_disponibilidad": {
                "local": {campo: captured for campo in ("corners", "amarillas", "tiros_arco", "tiros_totales", "faltas")},
                "visitante": {campo: captured for campo in ("corners", "amarillas", "tiros_arco", "tiros_totales", "faltas")},
            } if captured else {},
            "liga_id": league,
            "local_id": home,
            "visitante_id": away,
        }
        if stats:
            value["estadisticas"] = {
                "local": {"corners": 4, "amarillas": 1, "tiros_arco": 3, "tiros_totales": 9, "faltas": 8},
                "visitante": {"corners": 5, "amarillas": 2, "tiros_arco": 4, "tiros_totales": 10, "faltas": 9},
            }
        return value

    def test_captura_resumen_no_cuenta_timestamp_si_el_valor_es_invalido(self):
        objetivo = self.partido(1, "2026-01-05T10:00:00Z", "2026-01-04T10:00:00Z")
        for campo in ("corners", "amarillas", "tiros_arco", "tiros_totales", "faltas"):
            objetivo["estadisticas"]["local"][campo] = float("nan")
        result = diagnosticar({"partidos": [objetivo]}, {"league_ids": [10], "ligas": []})
        self.assertEqual(result["objetivos_con_captura_propia_valida"], 0)
        self.assertEqual(result["objetivos_con_captura_propia_ausente_o_invalida"], 1)

    def test_mapa_parcial_no_usa_timestamp_generico(self):
        kickoff = "2026-01-05T10:00:00Z"
        antecedente = self.partido(1, "2026-01-04T10:00:00Z", "2026-01-03T10:00:00Z")
        antecedente["estadisticas_disponibilidad"]["visitante"].pop("corners")
        antecedente["estadisticas_consultadas_en"] = "2026-01-03T10:00:00Z"
        target = self.partido(2, kickoff, "2026-01-06T10:00:00Z")
        result = diagnosticar({"partidos": [antecedente, target]}, {"league_ids": [10], "ligas": []})
        self.assertEqual(result["familias"]["corners"]["resumen"]["ambos_equipos_minimo"], 0)

    def test_rechaza_bool_nan_e_infinito_como_estadisticas(self):
        for valor in (True, float("nan"), float("inf"), float("-inf")):
            with self.subTest(valor=valor):
                p = self.partido(1, "2026-01-01T10:00:00Z", "2026-01-01T09:00:00Z")
                p["estadisticas"]["local"]["corners"] = valor
                result = diagnosticar({"partidos": [p]}, {"league_ids": [10], "ligas": []})
                self.assertEqual(result["familias"]["corners"]["resumen"]["dato_completo_objetivo"], 0)

    def test_cuenta_objetivos_y_exige_minimos_de_equipo_y_liga(self):
        partidos = [
            self.partido(i, f"2026-01-{i:02d}T12:00:00Z", f"2026-01-{i:02d}T11:00:00Z")
            for i in range(1, 5)
        ]
        result = diagnosticar(
            {"partidos": partidos},
            {"league_ids": [10], "ligas": [{"id": 10, "nombre": "Liga prueba"}]},
        )
        family = result["familias"]["corners"]["resumen"]
        self.assertEqual(family["objetivos"], 4)
        self.assertEqual(family["cumplen_todos_los_minimos"], 0)
        self.assertEqual(family["falla_local"], 3)
        self.assertEqual(family["falla_visitante"], 3)
        self.assertEqual(family["ambos_equipos_minimo"], 1)
        self.assertEqual(family["falla_referencia"], 4)
        self.assertEqual(family["dato_completo_objetivo"], 4)
        self.assertEqual(result["fixtures_prioritarios_con_estadisticas_objetivo"], 4)
        self.assertFalse(result["decision_automatica_habilitada"])

    def test_no_cuenta_captura_igual_al_kickoff_objetivo(self):
        partidos = [
            self.partido(1, "2026-01-01T10:00:00Z", "2026-01-02T10:00:00Z"),
            self.partido(2, "2026-01-02T10:00:00Z", "2026-01-01T09:00:00Z"),
        ]
        result = diagnosticar({"partidos": partidos}, {"league_ids": [10], "ligas": []})
        family = result["familias"]["corners"]["resumen"]
        self.assertEqual(family["objetivos"], 2)
        self.assertEqual(family["sin_historial_local"], 2)
        self.assertEqual(family["falla_local"], 2)

    def test_rechaza_timestamps_sin_zona_y_deduplica_fixture(self):
        partidos = [
            self.partido(1, "2026-01-01T10:00:00", "2026-01-01T09:00:00Z"),
            self.partido(2, "2026-01-02T10:00:00Z", "2026-01-02T09:00:00Z"),
            self.partido(2, "2026-01-02T10:00:00Z", "2026-01-02T09:30:00Z"),
        ]
        result = diagnosticar({"partidos": partidos}, {"league_ids": [10], "ligas": []})
        self.assertEqual(result["partidos_unicos_con_estadisticas_y_timestamps_validos"], 1)
        self.assertEqual(result["objetivos_prioritarios_con_estadisticas_y_kickoff_valido"], 1)

    def test_exige_estadisticas_numericas_en_ambos_lados(self):
        bad = self.partido(1, "2026-01-01T10:00:00Z", "2026-01-01T09:00:00Z")
        bad["estadisticas"]["visitante"]["faltas"] = None
        target = self.partido(2, "2026-01-02T10:00:00Z", "2026-01-02T09:00:00Z")
        result = diagnosticar({"partidos": [bad, target]}, {"league_ids": [10], "ligas": []})
        family = result["familias"]["faltas"]["resumen"]
        self.assertEqual(family["sin_historial_local"], 2)


    def test_captura_del_objetivo_puede_ser_posterior_o_ausente(self):
        objetivo = self.partido(
            10, "2026-01-10T10:00:00Z", "2026-01-11T10:00:00Z"
        )
        objetivo_sin_captura = self.partido(
            11, "2026-01-11T10:00:00Z", None
        )
        result = diagnosticar(
            {"partidos": [objetivo, objetivo_sin_captura]},
            {"league_ids": [10], "ligas": []},
        )
        self.assertEqual(
            result["objetivos_prioritarios_con_estadisticas_y_kickoff_valido"], 2
        )
        self.assertEqual(result["objetivos_con_captura_propia_posterior_al_kickoff"], 1)
        self.assertEqual(result["objetivos_con_captura_propia_ausente_o_invalida"], 1)
        self.assertIn("puede ser posterior", result["nota_temporal"])



    def test_no_usa_capturado_en_como_disponibilidad_de_estadisticas(self):
        antecedente = self.partido(
            1, "2026-01-01T10:00:00Z", "2026-01-01T09:00:00Z"
        )
        antecedente.pop("estadisticas_consultadas_en")
        antecedente.pop("estadisticas_disponibilidad")
        objetivo = self.partido(
            2, "2026-01-10T10:00:00Z", "2026-01-10T11:00:00Z"
        )
        result = diagnosticar(
            {"partidos": [antecedente, objetivo]},
            {"league_ids": [10], "ligas": []},
        )
        family = result["familias"]["corners"]["resumen"]
        self.assertEqual(family["sin_historial_local"], 2)

    def test_prioriza_primera_disponibilidad_sobre_ultima_consulta(self):
        antecedente = self.partido(
            1, "2026-01-01T10:00:00Z", "2026-01-02T10:00:00Z"
        )
        antecedente["estadisticas_disponibilidad"] = {
            "local": {"corners": "2026-01-02T10:00:00Z"},
            "visitante": {"corners": "2026-01-02T10:00:00Z"},
        }
        antecedente["estadisticas_consultadas_en"] = "2026-01-11T10:00:00Z"
        objetivo = self.partido(
            2, "2026-01-10T10:00:00Z", "2026-01-10T11:00:00Z"
        )
        result = diagnosticar(
            {"partidos": [antecedente, objetivo]},
            {"league_ids": [10], "ligas": []},
        )
        family = result["familias"]["corners"]["resumen"]
        self.assertEqual(family["local_muestras_misma_competicion"], 1)

    def test_disponibilidad_de_corners_no_habilita_faltas(self):
        antecedente = self.partido(
            1, "2026-01-01T10:00:00Z", "2026-01-02T10:00:00Z"
        )
        antecedente["estadisticas_disponibilidad"] = {
            "local": {"corners": "2026-01-02T10:00:00Z"},
            "visitante": {"corners": "2026-01-02T10:00:00Z"},
        }
        antecedente["estadisticas_consultadas_en"] = "2026-01-11T10:00:00Z"
        objetivo = self.partido(
            2, "2026-01-10T10:00:00Z", "2026-01-10T11:00:00Z"
        )
        result = diagnosticar(
            {"partidos": [antecedente, objetivo]},
            {"league_ids": [10], "ligas": []},
        )
        family = result["familias"]["faltas"]["resumen"]
        self.assertEqual(family["sin_historial_local"], 2)

    def test_informe_no_falla_si_no_hay_capturas_temporales_validas(self):
        objetivo = self.partido(20, "2026-01-20T10:00:00Z", None)
        result = diagnosticar(
            {"partidos": [objetivo]},
            {"league_ids": [10], "ligas": []},
        )
        self.assertIsNone(result["primera_captura_estadistica_utc"])
        self.assertEqual(result["partidos_unicos_con_estadisticas_y_timestamps_validos"], 0)
        self.assertEqual(result["objetivos_prioritarios_con_estadisticas_y_kickoff_valido"], 1)
        family = result["familias"]["corners"]["resumen"]
        self.assertEqual(family["cumplen_todos_los_minimos"], 0)
        self.assertEqual(family["sin_historial_local"], 1)


    def test_identifica_apoyo_del_equipo_desde_otra_competicion(self):
        antecedentes = [
            self.partido(
                i, f"2026-01-0{i}T10:00:00Z", f"2026-01-0{i}T09:00:00Z",
                league=20, home=1, away=100 + i
            )
            for i in range(1, 4)
        ]
        objetivo = self.partido(
            10, "2026-01-10T10:00:00Z", "2026-01-10T11:00:00Z",
            league=10, home=1, away=2
        )
        result = diagnosticar(
            {"partidos": antecedentes + [objetivo]},
            {"league_ids": [10], "ligas": []},
        )
        family = result["familias"]["corners"]["resumen"]
        self.assertEqual(family["local_muestras_otra_competicion_mismo_rol"], 3)
        self.assertEqual(family["objetivos_local_con_apoyo_otra_competicion"], 1)
        self.assertEqual(
            family["objetivos_local_que_solo_alcanzan_minimo_con_otra_competicion"], 1
        )
        self.assertEqual(family["referencia_minimo"], 0)


    def test_denominador_prioritario_deduplica_fixtures_con_registros_mixtos(self):
        sin_stats = self.partido(
            30, "2026-01-30T10:00:00Z", None, stats=False
        )
        con_stats = self.partido(
            30, "2026-01-30T10:00:00Z", "2026-01-30T11:00:00Z", stats=True
        )
        result = diagnosticar(
            {"partidos": [sin_stats, con_stats]},
            {"league_ids": [10], "ligas": []},
        )
        self.assertEqual(result["fixtures_prioritarios_unicos_con_kickoff_valido"], 1)
        self.assertEqual(result["fixtures_prioritarios_con_estadisticas_objetivo"], 1)
        self.assertEqual(result["fixtures_prioritarios_sin_estadisticas_objetivo"], 0)


if __name__ == "__main__":
    unittest.main()
