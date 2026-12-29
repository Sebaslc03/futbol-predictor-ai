import unittest
from datetime import datetime, timedelta, timezone
import backtest_estadisticas

class BacktestEstadisticasTests(unittest.TestCase):
    def partido(self, fid, fecha, local_id, visitante_id, rojas=(0, 0)):
        valores = {"corners": (4, 4), "amarillas": (2, 2), "rojas": rojas,
                   "tiros_arco": (5, 4), "tiros_totales": (12, 10), "faltas": (10, 9)}
        return {"fixture_id": fid, "fecha": fecha.isoformat(), "liga_id": 10,
                "local_id": local_id, "visitante_id": visitante_id,
                "local": f"Equipo {local_id}", "visitante": f"Equipo {visitante_id}",
                "goles_local": 1, "goles_visitante": 0,
                "capturado_en": (fecha + timedelta(hours=1)).isoformat(),
                "estadisticas_consultadas_en": (fecha + timedelta(minutes=30)).isoformat(),
                "estadisticas_disponibilidad": {
                    lado: {campo: (fecha + timedelta(minutes=30)).isoformat()
                           for campo in valores}
                    for lado in ("local", "visitante")
                },
                "estadisticas": {"local": {k:v[0] for k,v in valores.items()},
                                 "visitante": {k:v[1] for k,v in valores.items()}}}

    def historial(self):
        start=datetime(2026,1,1,tzinfo=timezone.utc);ps=[]
        for i in range(4):ps.append(self.partido(i+1,start+timedelta(days=i),1,100+i))
        for i in range(4):ps.append(self.partido(i+5,start+timedelta(days=4+i),200+i,2))
        return ps,start+timedelta(days=8)

    def test_historial_prepartido_excluye_capturas_tardias_o_ausentes(self):
        kickoff = datetime(2026, 1, 5, tzinfo=timezone.utc)
        filas = [
            {"fixture_id": 1, "estadisticas_disponibilidad": {
                "local": {"corners": "2026-01-04T20:00:00Z"},
                "visitante": {"corners": "2026-01-04T20:30:00Z"}}},
            {"fixture_id": 2, "estadisticas_disponibilidad": {
                "local": {"corners": "2026-01-04T20:00:00Z"},
                "visitante": {"corners": "2026-01-05T00:00:00Z"}}},
            {"fixture_id": 3},
            {"fixture_id": 4, "estadisticas_disponibilidad": {
                "local": {"corners": "2026-01-04T20:00:00Z"},
                "visitante": {"corners": "2026-01-06T00:00:00Z"}}},
            {"fixture_id": 5, "estadisticas_disponibilidad": {
                "local": {"corners": "2026-01-04T20:00:00"},
                "visitante": {"corners": "2026-01-04T20:30:00"}}},
        ]
        validas = backtest_estadisticas.historial_prepartido(filas, kickoff, "corners")
        self.assertEqual([x["fixture_id"] for x in validas], [1])

    def test_usa_fecha_de_disponibilidad_de_estadisticas_no_primera_ingesta(self):
        kickoff = datetime(2026, 1, 5, tzinfo=timezone.utc)
        filas = [
            {
                "fixture_id": 10,
                "estadisticas_disponibilidad": {
                    "local": {"corners": "2026-01-06T10:00:00Z"},
                    "visitante": {"corners": "2026-01-06T10:00:00Z"},
                },
            },
            {
                "fixture_id": 11,
                "estadisticas_disponibilidad": {
                    "local": {"corners": "2026-01-04T10:00:00Z"},
                    "visitante": {"corners": "2026-01-04T10:30:00Z"},
                },
            },
            {"fixture_id": 12, "estadisticas_consultadas_en": "2026-01-04T10:00:00Z"},
        ]
        validas = backtest_estadisticas.historial_prepartido(filas, kickoff, "corners")
        self.assertEqual([x["fixture_id"] for x in validas], [11])

    def test_prioriza_primera_disponibilidad_sobre_ultima_consulta(self):
        kickoff = datetime(2026, 1, 5, tzinfo=timezone.utc)
        filas = [{
            "fixture_id": 30,
            "estadisticas_disponibilidad": {
                "local": {"corners": "2026-01-02T10:00:00Z"},
                "visitante": {"corners": "2026-01-03T10:00:00Z"},
            },
            "estadisticas_consultadas_en": "2026-01-06T10:00:00Z",
        }]
        validas = backtest_estadisticas.historial_prepartido(filas, kickoff, "corners")
        self.assertEqual([x["fixture_id"] for x in validas], [30])

    def test_no_reutiliza_timestamp_de_corners_para_otro_mercado(self):
        kickoff = datetime(2026, 1, 5, tzinfo=timezone.utc)
        filas = [{
            "fixture_id": 31,
            "estadisticas_disponibilidad": {
                "local": {"corners": "2026-01-02T10:00:00Z"},
                "visitante": {"corners": "2026-01-02T10:00:00Z"},
            },
            "estadisticas_consultadas_en": "2026-01-06T10:00:00Z",
        }]
        validas = backtest_estadisticas.historial_prepartido(filas, kickoff, "faltas")
        self.assertEqual(validas, [])

    def test_mapa_parcial_no_usa_fecha_generica_como_respaldo(self):
        kickoff = datetime(2026, 1, 5, tzinfo=timezone.utc)
        filas = [{
            "fixture_id": 40,
            "estadisticas_disponibilidad": {
                "local": {"corners": "2026-01-02T10:00:00Z"},
                "visitante": {},
            },
            "estadisticas_consultadas_en": "2026-01-03T10:00:00Z",
        }]
        self.assertEqual(backtest_estadisticas.historial_prepartido(filas, kickoff, "corners"), [])

    def test_registro_heredado_sin_mapa_no_usa_timestamp_generico(self):
        kickoff = datetime(2026, 1, 5, tzinfo=timezone.utc)
        filas = [{"fixture_id": 41, "estadisticas_consultadas_en": "2026-01-03T10:00:00Z"}]
        self.assertEqual(backtest_estadisticas.historial_prepartido(filas, kickoff, "corners"), [])

    def test_excluye_estadisticas_sin_timestamp_de_disponibilidad(self):
        kickoff = datetime(2026, 1, 5, tzinfo=timezone.utc)
        filas = [
            {"fixture_id": 20, "capturado_en": "2026-01-04T10:00:00Z"},
        ]
        validas = backtest_estadisticas.historial_prepartido(filas, kickoff)
        self.assertEqual(validas, [])

    def test_genera_mercados_con_datos_previos(self):
        ps,fecha=self.historial();ps.append(self.partido(999,fecha,1,2))
        out=backtest_estadisticas.ejecutar_backtest(ps)
        target=next(x for x in out["registros"] if x["fixture_id"]==999)
        for name in ("Más de 8.5 córners","Más de 4.5 Tarjetas amarillas",
                     "Más de 8.5 disparos a puerta","Más de 20.5 tiros totales",
                     "Más de 20.5 faltas"):
            self.assertIn(name,target["probabilidades"])
        self.assertEqual(target["muestras_previas"]["corners"]["local"],4)
        self.assertEqual(target["muestras_previas"]["corners"]["visitante"],4)

    def test_no_usa_partidos_de_la_misma_fecha(self):
        ps,fecha=self.historial()
        ps.extend([self.partido(998,fecha,1,300),self.partido(999,fecha,1,2)])
        out=backtest_estadisticas.ejecutar_backtest(ps)
        target=next(x for x in out["registros"] if x["fixture_id"]==999)
        self.assertEqual(target["muestras_previas"]["corners"]["local"],4)
        self.assertEqual(target["muestras_previas"]["corners"]["referencia"],8)

    def test_metadata_publicacion_aplica_confianza_y_ajuste_conservador(self):
        media = backtest_estadisticas.metadata_publicacion(
            {"local": 4, "visitante": 5, "referencia": 12}, 72.0
        )
        self.assertEqual(media["confianza_modelo"], "Media")
        self.assertEqual(media["probabilidad_conservadora"], 66.5)
        self.assertTrue(media["cumple_umbral_individual"])
        fallback = backtest_estadisticas.metadata_publicacion(
            {"local": 8, "visitante": 9, "referencia": 35,
             "origen_equipo": "otras_competiciones_mismo_rol"}, 90.0
        )
        self.assertEqual(fallback["confianza_modelo"], "Baja")
        self.assertFalse(fallback["cumple_umbral_individual"])

    def test_probabilidad_bajo_umbral_no_es_publicable(self):
        dato = backtest_estadisticas.metadata_publicacion(
            {"local": 4, "visitante": 4, "referencia": 10}, 68.0
        )
        self.assertEqual(dato["probabilidad_conservadora"], 63.5)
        self.assertFalse(dato["cumple_umbral_individual"])

    def test_incluye_mercados_de_corners_por_equipo(self):
        ps,fecha=self.historial();ps.append(self.partido(999,fecha,1,2))
        out=backtest_estadisticas.ejecutar_backtest(ps)
        target=next(x for x in out["registros"] if x["fixture_id"]==999)
        mercado="Más de 2.5 córners del local"
        self.assertIn(mercado,target["probabilidades"])
        self.assertIn(mercado,target["resultados"])
        self.assertIn(mercado,target["elegibilidad_publicacion"])

    def test_evalua_corners_por_equipo_si_falta_el_dato_del_otro_lado(self):
        ps, fecha = self.historial()
        objetivo = self.partido(999, fecha, 1, 2)
        objetivo["estadisticas"]["visitante"]["corners"] = None
        ps.append(objetivo)
        out = backtest_estadisticas.ejecutar_backtest(ps)
        target = next(x for x in out["registros"] if x["fixture_id"] == 999)
        mercado_local = "Más de 2.5 córners del local"
        self.assertIn(mercado_local, target["probabilidades"])
        self.assertIn(mercado_local, target["resultados"])
        self.assertNotIn("Más de 8.5 córners", target["probabilidades"])

    def test_metricas_vacias_no_inventan_resultados(self):
        out=backtest_estadisticas.metricas([])
        self.assertEqual(out["muestra"],0)
        self.assertIsNone(out["acierto_pct"])
        self.assertIsNone(out["brier"])

    def test_mercado_no_validado_impide_publicacion_aunque_umbral_individual_cumpla(self):
        validacion = backtest_estadisticas.validar_mercado({"muestra": 46, "brier": 0.15, "error_calibracion_ece": 0.04})
        self.assertFalse(validacion["validado"])
        self.assertIn("muestra 46 < 100", validacion["motivo"])

    def test_mercado_se_valida_solo_con_muestra_brier_y_ece(self):
        validacion = backtest_estadisticas.validar_mercado({"muestra": 100, "brier": 0.20, "error_calibracion_ece": 0.08})
        self.assertTrue(validacion["validado"])

    def test_umbral_individual_no_se_confunde_con_validacion_del_mercado(self):
        ps,fecha=self.historial();ps.append(self.partido(999,fecha,1,2))
        out=backtest_estadisticas.ejecutar_backtest(ps)
        target=next(x for x in out["registros"] if x["fixture_id"]==999)
        dato=target["elegibilidad_publicacion"]["Más de 2.5 córners del local"]
        self.assertTrue(dato["cumple_umbral_individual"])
        self.assertFalse(dato["mercado_validado"])
        self.assertFalse(dato["elegible_publicacion"])
        self.assertEqual(out["version"],3)
    def test_mercado_rechaza_brier_o_ece_fuera_de_limite(self):
        brier_alto = backtest_estadisticas.validar_mercado({"muestra": 120, "brier": 0.21, "error_calibracion_ece": 0.05})
        ece_alto = backtest_estadisticas.validar_mercado({"muestra": 120, "brier": 0.19, "error_calibracion_ece": 0.081})
        self.assertFalse(brier_alto["validado"])
        self.assertFalse(ece_alto["validado"])
if __name__=="__main__":unittest.main()
