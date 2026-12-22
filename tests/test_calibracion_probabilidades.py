#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
from datetime import datetime, timedelta, timezone
from calibrar_probabilidades import analizar, fit_isotonic, apply_nodes


class PruebasCalibracionVortex(unittest.TestCase):
    def test_muestra_pequena_no_activa_calibracion(self):
        datos={"registros":[
            {"estado":"Acertada","acierto":True,"probabilidad":80,
             "mercado":"Más de 1.5 goles","evaluado_en":f"2026-12-{i:02d}T00:00:00Z"}
            for i in range(1,7)
        ]}
        resultado=analizar(datos)
        self.assertFalse(resultado["calibracion_global_activa"])
        self.assertEqual(resultado["total_pronosticos_cerrados_validos"],6)
        self.assertFalse(resultado["mercados"]["Más de 1.5 goles"]["calibracion_activa"])
        self.assertEqual(resultado["progreso_global_pct"], 3.0)
        self.assertEqual(resultado["pronosticos_faltantes_para_minimo_global"], 194)
        self.assertEqual(resultado["mercados"]["Más de 1.5 goles"]["pronosticos_faltantes_para_validar"], 144)

    def test_calibracion_de_mercado_no_depende_del_minimo_global(self):
        registros=[]
        for i in range(150):
            registros.append({
                "estado":"Fallida","acierto":False,"probabilidad":80,
                "mercado":"Más de 2.5 goles",
                "evaluado_en":f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T00:00:00Z"
            })
        resultado=analizar({"registros":registros})
        mercado=resultado["mercados"]["Más de 2.5 goles"]
        self.assertEqual(mercado["muestra_entrenamiento"],120)
        self.assertEqual(mercado["muestra_prueba_temporal"],30)
        self.assertTrue(mercado["calibracion_activa"])
        self.assertTrue(resultado["calibracion_global_activa"])
        self.assertEqual(resultado["mercados_calibrados"],1)

    def test_prioriza_backtest_walk_forward_y_no_mezcla_auditoria(self):
        registros=[]
        for i in range(150):
            fecha=f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T12:00:00Z"
            registros.append({
                "fixture_id":str(1000+i),
                "fecha":fecha,
                "probabilidades":{
                    "Más de 1.5 goles":80,
                    "Más de 2.5 goles":80,
                    "Menos de 3.5 goles":80,
                    "Ambos marcan: Sí":80,
                },
                "resultados":{
                    "Más de 1.5 goles":False,
                    "Más de 2.5 goles":False,
                    "Menos de 3.5 goles":False,
                    "Ambos marcan: Sí":False,
                },
            })
        backtest={"metodo":"walk-forward cronológico; sin fuga temporal","registros":registros}
        auditoria={"registros":[{
            "estado":"Acertada","acierto":True,"probabilidad":99,
            "mercado":"Más de 1.5 goles","evaluado_en":"2026-12-10T00:00:00Z"
        }]}
        resultado=analizar(auditoria,backtest)
        mercado=resultado["mercados"]["Más de 1.5 goles"]
        self.assertEqual(resultado["fuente_calibracion"],"backtest_walk_forward")
        self.assertEqual(resultado["total_pronosticos_cerrados_validos"],600)
        self.assertEqual(mercado["muestra_total"],150)
        self.assertEqual(mercado["muestra_entrenamiento"],120)
        self.assertEqual(mercado["muestra_prueba_temporal"],30)
        self.assertTrue(mercado["calibracion_activa"])

    def test_backtest_sin_metodo_walk_forward_no_se_usa(self):
        datos={"registros":[]}
        backtest={"metodo":"evaluacion aleatoria","registros":[{
            "fixture_id":"1","fecha":"2026-12-01T00:00:00Z",
            "probabilidades":{"Más de 1.5 goles":80},
            "resultados":{"Más de 1.5 goles":False},
        }]}
        resultado=analizar(datos,backtest)
        self.assertEqual(resultado["fuente_calibracion"],"auditoria_real")
        self.assertEqual(resultado["total_pronosticos_cerrados_validos"],0)

    def test_muestra_suficiente_sin_mejora_no_se_confunde_con_falta_de_datos(self):
        registros=[]
        for i in range(150):
            registros.append({
                "estado":"Acertada" if i % 2 == 0 else "Fallida",
                "acierto":i % 2 == 0,
                "probabilidad":50,
                "mercado":"Más de 1.5 goles",
                "evaluado_en":f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T12:00:00Z",
            })
        resultado=analizar({"registros":registros})
        mercado=resultado["mercados"]["Más de 1.5 goles"]
        self.assertEqual(mercado["muestra_entrenamiento"],120)
        self.assertEqual(mercado["muestra_prueba_temporal"],30)
        self.assertFalse(mercado["calibracion_activa"])
        self.assertEqual(resultado["estado"],"calibracion_no_validada")
        self.assertEqual(resultado["mercados_evaluados_con_muestra_suficiente"],1)
        self.assertIn("ningún mercado mejoró",resultado["motivo_global"])

    def test_amplia_holdout_predictivo_sin_rebajar_umbrales(self):
        registros = []
        inicio = datetime(2025, 1, 1, tzinfo=timezone.utc)
        for i in range(400):
            if i < 150:
                probabilidad = 60
                acierto = i < 90
            elif i < 300:
                probabilidad = 80
                acierto = i < 270
            elif i < 350:
                probabilidad = 60
                acierto = i < 330
            else:
                probabilidad = 80
                acierto = i < 390
            fecha_registro = (inicio + timedelta(days=i)).isoformat()
            mercado = "Mercado estadístico de prueba"
            registros.append({
                "fixture_id": str(i),
                "fecha": fecha_registro,
                "probabilidades": {mercado: probabilidad},
                "resultados": {mercado: acierto},
                "elegibilidad_publicacion": {
                    mercado: {
                        "elegible_publicacion": True,
                        "probabilidad_conservadora": probabilidad,
                    }
                },
            })
        backtest = {
            "metodo": "walk-forward cronológico",
            "registros": registros,
        }
        resultado = analizar({"registros": []}, backtest)
        mercado = resultado["mercados"]["Mercado estadístico de prueba"]
        self.assertTrue(mercado["prueba_predictiva_ampliada"])
        self.assertEqual(mercado["fraccion_prueba_predictiva"], 0.25)
        self.assertEqual(mercado["muestra_prueba_temporal"], 80)
        self.assertEqual(mercado["muestra_prueba_elegible_publicacion"], 100)
        self.assertTrue(mercado["validacion_predictiva_activa"])
        self.assertGreaterEqual(mercado["skill_brier_vs_tasa_base"], 0.02)
        self.assertLessEqual(mercado["ece_prueba_original"], 0.08)

    def test_registros_pendientes_se_ignoran(self):
        resultado=analizar({"registros":[
            {"estado":"Pendiente","probabilidad":90,"acierto":False,"mercado":"X"}
        ]})
        self.assertEqual(resultado["total_pronosticos_cerrados_validos"],0)

    def test_isotonic_es_monotona(self):
        rs=[
            {"probabilidad":50,"acierto":True},
            {"probabilidad":60,"acierto":False},
            {"probabilidad":70,"acierto":False},
            {"probabilidad":80,"acierto":True},
        ]
        nodos=fit_isotonic(rs)
        valores=[n[1] for n in nodos]
        self.assertEqual(valores,sorted(valores))

    def test_aplicacion_respeta_rango_y_monotonia(self):
        nodos=[[0.5,0.4,10],[0.8,0.7,10]]
        a=apply_nodes(60,nodos)
        b=apply_nodes(75,nodos)
        self.assertGreaterEqual(a,1)
        self.assertLessEqual(b,99)
        self.assertLessEqual(a,b)


    def test_valida_modelo_original_si_supera_referencia_temporal_y_filtros(self):
        registros=[]
        for i in range(500):
            acierto = (i % 20 != 0) if i % 2 == 0 else (i % 20 in (1,3,5,7,9,11))
            probabilidad = 90 if i % 2 == 0 else 60
            registros.append({
                "fixture_id":str(i),
                "fecha":(datetime(2024,1,1,tzinfo=timezone.utc)+timedelta(days=i)).isoformat(),
                "probabilidades":{"Más de 2.5 goles":probabilidad},
                "resultados":{"Más de 2.5 goles":acierto},
            })
        backtest={"metodo":"walk-forward cronológico","registros":registros}
        resultado=analizar({"registros":[]},backtest)
        mercado=resultado["mercados"]["Más de 2.5 goles"]
        self.assertTrue(mercado["validacion_predictiva_activa"])
        self.assertFalse(mercado["calibracion_activa"])
        self.assertIn("Más de 2.5 goles",resultado["mercados_validados_predictivamente"])

    def test_referencia_brier_usa_tasa_base_del_entrenamiento(self):
        registros = []
        for i in range(150):
            registros.append({
                "fixture_id": str(i),
                "fecha": (datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)).isoformat(),
                "probabilidades": {"Mercado de prueba": 70},
                "resultados": {"Mercado de prueba": i < 120},
            })
        backtest = {"metodo": "walk-forward cronológico", "registros": registros}
        resultado = analizar({"registros": []}, backtest)
        mercado = resultado["mercados"]["Mercado de prueba"]
        self.assertEqual(mercado["muestra_entrenamiento"], 120)
        self.assertEqual(mercado["muestra_prueba_temporal"], 30)
        self.assertEqual(mercado["tasa_base_entrenamiento_pct"], 100.0)
        self.assertEqual(mercado["brier_referencia_tasa_base"], 1.0)

    def test_no_valida_modelo_sin_habilidad_frente_a_tasa_base(self):
        registros=[]
        for i in range(500):
            registros.append({
                "fixture_id":str(i),
                "fecha":(datetime(2024,1,1,tzinfo=timezone.utc)+timedelta(days=i)).isoformat(),
                "probabilidades":{"Ambos marcan: Sí":75},
                "resultados":{"Ambos marcan: Sí":i % 2 == 0},
            })
        backtest={"metodo":"walk-forward cronológico","registros":registros}
        resultado=analizar({"registros":[]},backtest)
        self.assertFalse(resultado["mercados"]["Ambos marcan: Sí"]["validacion_predictiva_activa"])

    def test_integra_backtests_independientes_por_mercado(self):
        def registros(mercado, prefijo):
            return [{
                "fixture_id": f"{prefijo}-{i}",
                "fecha": (datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)).isoformat(),
                "probabilidades": {mercado: 80},
                "resultados": {mercado: i % 10 != 0},
            } for i in range(150)]

        goles = {"metodo": "walk-forward cronológico", "registros": registros("Más de 2.5 goles", "g")}
        stats = {"metodo": "walk-forward cronológico", "registros": registros("Más de 8.5 córners", "c")}
        resultado = analizar({"registros": []}, [goles, stats])
        self.assertEqual(resultado["total_pronosticos_cerrados_validos"], 300)
        self.assertEqual(set(resultado["mercados"]), {"Más de 2.5 goles", "Más de 8.5 córners"})
        self.assertEqual(resultado["mercados"]["Más de 2.5 goles"]["muestra_total"], 150)
        self.assertEqual(resultado["mercados"]["Más de 8.5 córners"]["muestra_total"], 150)

    def test_deduplica_fixture_mercado_entre_fuentes(self):
        registro = {
            "fixture_id": "mismo-fixture", "fecha": "2026-12-01T12:00:00Z",
            "probabilidades": {"Más de 8.5 córners": 70},
            "resultados": {"Más de 8.5 córners": True},
        }
        a = {"metodo": "walk-forward", "registros": [registro]}
        b = {"metodo": "walk-forward", "registros": [registro]}
        resultado = analizar({"registros": []}, [a, b])
        self.assertEqual(resultado["total_pronosticos_cerrados_validos"], 1)
        self.assertEqual(resultado["mercados"]["Más de 8.5 córners"]["muestra_total"], 1)


if __name__=="__main__":
    unittest.main()
