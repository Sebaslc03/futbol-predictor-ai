#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
import seguimiento_predicciones as seg
import motor_predicciones as motor

class PruebasAuditoria(unittest.TestCase):
    def setUp(self):
        self.resultado = {
            "goles_local": 2, "goles_visitante": 1,
            "estadisticas": {"corners": 10, "amarillas": 4, "rojas": 0, "tiros_arco": 8, "faltas": 25}
        }

    def test_mas_de_goles_acertado(self):
        self.assertTrue(seg.evaluar("Más de 1.5 goles", self.resultado))

    def test_menos_de_goles_fallido(self):
        self.assertFalse(seg.evaluar("Menos de 1.5 goles", self.resultado))

    def test_doble_oportunidad(self):
        self.assertTrue(seg.evaluar("Doble oportunidad 1X", self.resultado))
        self.assertFalse(seg.evaluar("Doble oportunidad X2", self.resultado))

    def test_corners_y_tarjetas(self):
        self.assertTrue(seg.evaluar("Más de 8.5 córners", self.resultado))
        self.assertFalse(seg.evaluar("Más de 4.5 tarjetas amarillas", self.resultado))

    def test_publica_todos_los_mercados_elegibles_por_partido(self):
        partido = {"fixture_id": 123}
        candidatos = [
            {"mercado": "Más de 1.5 goles", "probabilidad": 88.2, "cuota_justa": 1.13},
            {"mercado": "Doble oportunidad 1X", "probabilidad": 86.1, "cuota_justa": 1.16},
            {"mercado": "Más de 2.5 goles", "probabilidad": 81.0, "cuota_justa": 1.23},
        ]
        from unittest.mock import patch
        with patch.object(motor, "cargar_calibracion_activa", return_value={}):
            with patch.object(motor, "cargar_validaciones_predictivas", return_value=set()):
                resultado = motor.construir_oportunidades(partido, candidatos, {}, "Media")
        self.assertEqual(len(resultado), 3)
        self.assertEqual(resultado[0]["mercado"], "Más de 1.5 goles")

    def test_inicio_de_nueva_auditoria_es_9_de_diciembre(self):
        self.assertEqual(seg.SEGUIMIENTO_DESDE.isoformat(), "2026-12-20")

    def test_publicar_probabilidad_desde_el_50(self):
        # Aísla la ruta experimental: la calibración/validación activa del
        # repositorio puede cambiar legítimamente la salida de este mercado.
        with patch.object(motor, "cargar_calibracion_activa", return_value={}):
            with patch.object(motor, "cargar_validaciones_predictivas", return_value=set()):
                resultado = motor.construir_oportunidades(
                    {"fixture_id": 124},
                    [{"mercado": "Más de 1.5 goles", "probabilidad": 70.0}],
                    {}, "Alta"
                )
        self.assertEqual(len(resultado), 1)
        self.assertEqual(resultado[0]["probabilidad"], 67.0)
        self.assertFalse(resultado[0]["calibracion_aplicada"])
        self.assertIn("experimental", resultado[0]["metodo_probabilidad"])

    def test_auditoria_incluye_pronosticos_nuevos_desde_50_por_ciento(self):
        partido = {"selector_oportunidades": [
            {"mercado": "Más de 1.5 goles", "probabilidad": 70.0, "confianza_modelo": "Media"},
            {"mercado": "Más de 2.5 goles", "probabilidad": 69.9, "confianza_modelo": "Alta"},
        ]}
        self.assertEqual(
            seg.mercados_partido(partido),
            [("Más de 1.5 goles", 70.0), ("Más de 2.5 goles", 69.9)]
        )

    def test_no_publicar_con_confianza_baja(self):
        resultado = motor.construir_oportunidades(
            {"fixture_id": 125},
            [{"mercado": "Más de 1.5 goles", "probabilidad": 95.0}],
            {}, "Baja"
        )
        self.assertEqual(resultado, [])

    def test_faltas_se_evalua_con_estadistica_correcta(self):
        self.assertTrue(seg.evaluar("Más de 22.5 faltas totales", self.resultado))
        self.assertFalse(seg.evaluar("Más de 25.5 faltas", self.resultado))

    def test_tiros_totales_se_evalua_con_estadistica_correcta(self):
        resultado = {
            "goles_local": 1, "goles_visitante": 0,
            "estadisticas": {"tiros_arco": 5, "tiros_totales": 27}
        }
        self.assertTrue(seg.evaluar("Más de 24.5 tiros totales", resultado))
        self.assertFalse(seg.evaluar("Más de 28.5 tiros totales", resultado))
        self.assertTrue(seg.evaluar("Más de 4.5 tiros a puerta", resultado))

    def test_estadisticas_api_extrae_tiros_totales(self):
        partido = {"statistics": [
            {"team": {"name": "Local"}, "statistics": [
                {"type": "Total Shots", "value": 15},
                {"type": "Shots on Goal", "value": 5},
                {"type": "Fouls", "value": 12},
            ]},
            {"team": {"name": "Visitante"}, "statistics": [
                {"type": "Total Shots", "value": 12},
                {"type": "Shots on Goal", "value": 4},
                {"type": "Fouls", "value": 11},
            ]},
        ]}
        self.assertEqual(seg.estadisticas_api(partido)["tiros_totales"], 27)
        self.assertEqual(seg.estadisticas_api(partido)["tiros_arco"], 9)
        self.assertEqual(seg.estadisticas_api(partido)["faltas"], 23)

    def test_construir_resultados_completa_faltas_desde_partidos_si_falta_en_historial(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            partidos = base / "partidos.json"
            historial = base / "historico.json"
            partidos.write_text(json.dumps({"partidos": [{
                "fixture": {"id": 778, "status": {"short": "FT"}},
                "goals": {"home": 1, "away": 0},
                "statistics": [
                    {"team": {"id": 1}, "statistics": [{"type": "Fouls", "value": 13}]},
                    {"team": {"id": 2}, "statistics": [{"type": "Fouls", "value": 12}]},
                ],
            }]}), encoding="utf-8")
            historial.write_text(json.dumps({"partidos": [{
                "fixture_id": 778, "goles_local": 1, "goles_visitante": 0,
                "estadisticas": {"local": {"corners": 3}, "visitante": {"corners": 4}},
            }]}), encoding="utf-8")
            with patch.multiple(seg, ARCHIVO_PARTIDOS=partidos, ARCHIVO_HIST=historial):
                resultado = seg.construir_resultados()["778"]
            self.assertEqual(resultado["estadisticas"]["corners"], 7)
            self.assertEqual(resultado["estadisticas"]["faltas"], 25)

    def test_ambos_marcan_si_y_no_se_evalua_con_goles_reales(self):
        con_goles_de_ambos = {
            "goles_local": 2, "goles_visitante": 1,
            "estadisticas": {}
        }
        solo_un_equipo_marca = {
            "goles_local": 2, "goles_visitante": 0,
            "estadisticas": {}
        }
        self.assertTrue(seg.evaluar("Ambos marcan: Sí", con_goles_de_ambos))
        self.assertFalse(seg.evaluar("Ambos marcan: No", con_goles_de_ambos))
        self.assertFalse(seg.evaluar("Ambos marcan: Sí", solo_un_equipo_marca))
        self.assertTrue(seg.evaluar("Ambos marcan: No", solo_un_equipo_marca))

    def test_no_fallar_si_falta_estadistica(self):
        r = {"goles_local": 1, "goles_visitante": 0, "estadisticas": {}}
        self.assertIsNone(seg.evaluar("Más de 8.5 córners", r))

    def test_partido_aplazado_permanece_pendiente_hasta_reprogramacion(self):
        self.assertIsNone(seg.estado_terminal_sin_resultado("PST"))
        self.assertEqual(seg.estado_terminal_sin_resultado("CANC"), "Cancelada")
        self.assertEqual(seg.estado_terminal_sin_resultado("ABD"), "Abandonada")
        self.assertIsNone(seg.estado_terminal_sin_resultado("NS"))
        self.assertEqual(seg.estado_terminal_sin_resultado("FT"), "Sin datos para evaluar")
        self.assertEqual(seg.estado_terminal_sin_resultado("AWD"), "Sin datos para evaluar")

    def test_numero_rechaza_booleanos_y_no_finitos(self):
        self.assertIsNone(seg.numero(True))
        self.assertIsNone(seg.numero(float('inf')))
        self.assertIsNone(seg.numero(float('nan')))
        self.assertEqual(seg.numero('2.5'), 2.5)

    def test_json_corrupto_no_se_convierte_en_archivo_vacio(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'auditoria.json'
            ruta.write_text('{ JSON roto', encoding='utf-8')
            with self.assertRaises(RuntimeError):
                seg.leer(ruta, {})
            self.assertEqual(ruta.read_text(encoding='utf-8'), '{ JSON roto')

    def test_cierre_evalua_y_conserva_pronostico_original(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit, partidos, historial = base/'auditoria.json', base/'partidos.json', base/'historico.json'
            audit.write_text(json.dumps({'registros': [{'fixture_id': 777, 'mercado': 'Más de 1.5 goles', 'probabilidad': 81.5, 'generada_en': '2026-12-01T10:00:00+00:00', 'estado': 'Pendiente'}]}), encoding='utf-8')
            partidos.write_text(json.dumps({'partidos': [{'fixture': {'id': 777, 'status': {'short': 'FT'}}, 'goals': {'home': 2, 'away': 1}}]}), encoding='utf-8')
            historial.write_text(json.dumps({'partidos': []}), encoding='utf-8')
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit, ARCHIVO_PARTIDOS=partidos, ARCHIVO_HIST=historial):
                seg.cerrar()
            registro = json.loads(audit.read_text(encoding='utf-8'))['registros'][0]
            self.assertEqual(registro['estado'], 'Acertada')
            self.assertEqual(registro['probabilidad'], 81.5)
            self.assertTrue(registro['acierto'])

    def test_resumen_separa_cada_mercado_y_calcula_solo_evaluados(self):
        registros = [
            {"mercado": "Más de 1.5 goles", "estado": "Acertada"},
            {"mercado": "Más de 1.5 goles", "estado": "Fallida"},
            {"mercado": "Más de 2.5 goles", "estado": "Acertada"},
            {"mercado": "Más de 8.5 córners", "estado": "Pendiente"},
            {"mercado": "Más de 8.5 córners", "estado": "Aplazada"},
        ]
        resumen = seg.resumen_rendimiento(registros)
        self.assertEqual(resumen["total_evaluadas"], 3)
        self.assertEqual(resumen["por_mercado"]["Más de 1.5 goles"]["evaluadas"], 2)
        self.assertEqual(resumen["por_mercado"]["Más de 1.5 goles"]["porcentaje_acierto"], 50.0)
        self.assertEqual(resumen["por_mercado"]["Más de 2.5 goles"]["porcentaje_acierto"], 100.0)
        self.assertNotIn("Más de 8.5 córners", resumen["por_mercado"])

    def test_resumen_marca_muestra_provisional_y_estable(self):
        registros = [
            {"mercado": "Más de 1.5 goles", "estado": "Acertada"}
            for _ in range(10)
        ]
        resumen = seg.resumen_rendimiento(registros)
        self.assertEqual(resumen["general"]["nivel_muestra"], "Estable")
        self.assertEqual(resumen["por_mercado"]["Más de 1.5 goles"]["evaluadas"], 10)
        self.assertEqual(resumen["por_mercado"]["Más de 1.5 goles"]["nivel_muestra"], "Estable")
        provisional = seg.resumen_rendimiento(registros[:9])
        self.assertEqual(provisional["general"]["nivel_muestra"], "Provisional")

    def test_resumen_agrupa_familias_sin_reemplazar_detalle(self):
        registros = [
            {"mercado": "Más de 1.5 goles", "estado": "Acertada"},
            {"mercado": "Doble oportunidad 1X", "estado": "Fallida"},
            {"mercado": "Más de 8.5 córners", "estado": "Acertada"},
        ]
        resumen = seg.resumen_rendimiento(registros)
        self.assertEqual(resumen["por_familia"]["Goles y resultados"]["evaluadas"], 2)
        self.assertEqual(resumen["por_familia"]["Córners"]["evaluadas"], 1)
        self.assertEqual(len(resumen["por_mercado"]), 3)

    def test_registro_archiva_solo_selecciones_enviadas_por_telegram(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit = base/'auditoria.json'
            seguimiento = base/'telegram.json'
            seguimiento.write_text(json.dumps({'predicciones': [{
                'fixture_id': 889, 'fecha': '2026-12-10T15:00:00+00:00',
                'local': 'Local', 'visitante': 'Visitante',
                'mercado': 'Más de 1.5 goles', 'probabilidad': 80,
                'confianza': 'Media', 'cuota_betano': 1.91,
                'valor_esperado_pct': 12.5,
                'cuota_betano_confirmada_en': '2026-12-09T10:00:00+00:00',
                'enviada_en': '2026-12-09T10:00:00+00:00'
            }]}), encoding='utf-8')
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit,
                                ARCHIVO_PRED=base/'predicciones.json',
                                ARCHIVO_SEGUIMIENTO_TELEGRAM=seguimiento):
                seg.registrar()
            registro = json.loads(audit.read_text(encoding='utf-8'))['registros'][0]
            self.assertEqual(registro['origen'], 'Telegram')
            self.assertEqual(registro['estado'], 'Pendiente')
            self.assertEqual(registro['cuota_betano'], 1.91)
            self.assertEqual(registro['cuota_betano_estado'], 'historica_no_operativa')
            self.assertEqual(registro['cuota_estado'], 'historica_no_operativa')
            self.assertEqual(registro['telegram_cuota_betano'], 1.91)
            self.assertEqual(registro['telegram_cuota_betano_estado'], 'historica_no_operativa')
            self.assertNotIn('telegram_cuota_confirmada_en', registro)
            self.assertEqual(registro['valor_esperado_pct'], 12.5)


    def test_registro_archiva_cuota_1xbet_con_casa_y_hora_verificadas(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit = base / "auditoria.json"
            seguimiento = base / "telegram.json"
            sello = "2026-12-09T10:00:00+00:00"
            seguimiento.write_text(json.dumps({"predicciones": [{
                "fixture_id": 2889, "fecha": "2026-12-10T15:00:00+00:00",
                "local": "Local", "visitante": "Visitante",
                "mercado": "Más de 1.5 goles", "probabilidad": 80,
                "cuota": 2.05, "cuota_1xbet": 2.05,
                "cuota_casa": "1xBet", "cuota_fuente": "API-Football / 1xBet",
                "cuota_1xbet_confirmada_en": sello,
                "cuota_1xbet_capturada_en": sello,
                "enviada_en": sello
            }]}), encoding="utf-8")
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit,
                                ARCHIVO_PRED=base / "predicciones.json",
                                ARCHIVO_SEGUIMIENTO_TELEGRAM=seguimiento):
                seg.registrar()
            registro = json.loads(audit.read_text(encoding="utf-8"))["registros"][0]
            self.assertEqual(registro["cuota_casa"], "1xBet")
            self.assertEqual(registro["cuota_1xbet"], 2.05)
            self.assertEqual(registro["cuota_1xbet_estado"], "confirmada")
            self.assertEqual(registro["cuota_1xbet_capturada_en"], sello)
            self.assertEqual(registro["telegram_cuota_1xbet"], 2.05)

    def test_registro_no_confirma_cuota_telegram_sin_timestamp_verificable(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit = base/'auditoria.json'
            seguimiento = base/'telegram.json'
            seguimiento.write_text(json.dumps({'predicciones': [{
                'fixture_id': 1889, 'fecha': '2026-12-10T15:00:00+00:00',
                'local': 'Local', 'visitante': 'Visitante',
                'mercado': 'Más de 1.5 goles', 'probabilidad': 80,
                'cuota_betano': 1.91,
                'enviada_en': '2026-12-09T10:00:00+00:00'
            }]}), encoding='utf-8')
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit,
                                ARCHIVO_PRED=base/'predicciones.json',
                                ARCHIVO_SEGUIMIENTO_TELEGRAM=seguimiento):
                seg.registrar()
            registro = json.loads(audit.read_text(encoding='utf-8'))['registros'][0]
            self.assertEqual(registro['cuota_betano'], 1.91)
            self.assertEqual(registro['cuota_betano_estado'], 'historica_sin_confirmacion')
            self.assertEqual(registro['cuota_estado'], 'historica_sin_confirmacion')
            self.assertNotIn('telegram_cuota_betano', registro)
            self.assertNotIn('telegram_cuota_confirmada_en', registro)


    def test_registro_archiva_oportunidades_del_motor_aunque_no_vayan_a_telegram(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit = base/'auditoria.json'
            seguimiento = base/'telegram.json'
            seguimiento.write_text(json.dumps({'predicciones': []}), encoding='utf-8')
            (base/'predicciones.json').write_text(json.dumps({
                'generado_en': '2026-12-10T10:00:00-05:00',
                'oportunidades': [
                    {'fixture_id': 890, 'fecha': '2026-12-11T15:00:00-05:00',
                     'local': 'Local', 'visitante': 'Visitante',
                     'mercado': 'Más de 1.5 goles', 'probabilidad': 75,
                     'confianza_modelo': 'Media', 'probabilidad_validada': False},
                    {'fixture_id': 891, 'fecha': '2026-12-11T16:00:00-05:00',
                     'local': 'Local B', 'visitante': 'Visitante B',
                     'mercado': 'Más de 8.5 córners', 'probabilidad': 68,
                     'confianza_modelo': 'Alta', 'probabilidad_validada': False}
                ]
            }), encoding='utf-8')
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit,
                                ARCHIVO_PRED=base/'predicciones.json',
                                ARCHIVO_SEGUIMIENTO_TELEGRAM=seguimiento):
                seg.registrar()
                seg.registrar()
            registros = json.loads(audit.read_text(encoding='utf-8'))['registros']
            self.assertEqual(len(registros), 2)
            self.assertEqual({r['origen'] for r in registros}, {'Motor VORTEX'})
            self.assertEqual(registros[0]['generada_en'], '2026-12-10T10:00:00-05:00')
            self.assertFalse(registros[0]['probabilidad_validada'])
            self.assertTrue(all(r['estado'] == 'Pendiente' for r in registros))


    def test_registro_motor_vincula_snapshot_1xbet_y_separa_minimo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit = base / "auditoria.json"
            seguimiento = base / "telegram.json"
            pred = base / "predicciones.json"
            cuotas = base / "cuotas_1xbet.json"
            sello = datetime.now(timezone.utc).isoformat()
            pred.write_text(json.dumps({
                "generado_en": sello,
                "oportunidades": [
                    {"fixture_id": 2901, "fecha": "2026-12-23T15:00:00+00:00",
                     "local": "Local A", "visitante": "Visitante A",
                     "mercado": "Más de 2.5 goles", "probabilidad": 80,
                     "probabilidad_validada": True},
                    {"fixture_id": 2902, "fecha": "2026-12-23T16:00:00+00:00",
                     "local": "Local B", "visitante": "Visitante B",
                     "mercado": "Más de 1.5 goles", "probabilidad": 75,
                     "probabilidad_validada": True}
                ]
            }), encoding="utf-8")
            audit.write_text(json.dumps({"registros": [{
                "fixture_id": 2901, "mercado": "Más de 2.5 goles",
                "probabilidad": 80, "estado": "Pendiente",
                "generada_en": sello, "origen": "Motor VORTEX"
            }]}), encoding="utf-8")
            cuotas.write_text(json.dumps({
                "casa": "1xBet",
                "partidos": {
                    "2901": {"cuotas": {"Más de 2.5 goles": {
                        "cuota": 1.60, "estado": "confirmada", "confirmada_en": sello
                    }}},
                    "2902": {"cuotas": {"Más de 1.5 goles": {
                        "cuota": 1.42, "estado": "confirmada", "confirmada_en": sello
                    }}}
                }
            }), encoding="utf-8")
            seguimiento.write_text(json.dumps({"predicciones": []}), encoding="utf-8")
            with patch.multiple(
                seg, DATA=base, ARCHIVO_AUDITORIA=audit, ARCHIVO_PRED=pred,
                ARCHIVO_SEGUIMIENTO_TELEGRAM=seguimiento, ARCHIVO_CUOTAS=cuotas
            ):
                seg.registrar()
            registros = json.loads(audit.read_text(encoding="utf-8"))["registros"]
            por_id = {str(r["fixture_id"]): r for r in registros}
            self.assertEqual(por_id["2901"]["cuota_1xbet"], 1.60)
            self.assertEqual(por_id["2901"]["cuota_1xbet_estado"], "confirmada")
            self.assertTrue(por_id["2901"]["cuota_1xbet_elegible_minimo"])
            self.assertEqual(por_id["2901"]["cuota_1xbet_capturada_en"], sello)
            self.assertEqual(por_id["2902"]["cuota_1xbet"], 1.42)
            self.assertEqual(por_id["2902"]["cuota_1xbet_estado"], "confirmada")
            self.assertFalse(por_id["2902"]["cuota_1xbet_elegible_minimo"])

    def test_registro_es_idempotente(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit, seguimiento = base/'auditoria.json', base/'telegram.json'
            seguimiento.write_text(json.dumps({'predicciones': [{
                'fixture_id': 888, 'fecha': '2026-12-10T15:00:00+00:00',
                'mercado': 'Más de 1.5 goles', 'probabilidad': 80, 'local': 'Local', 'visitante': 'Visitante',
                'enviada_en': '2026-12-09T10:00:00+00:00'
            }]}), encoding='utf-8')
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit,
                                ARCHIVO_PRED=base/'predicciones.json',
                                ARCHIVO_SEGUIMIENTO_TELEGRAM=seguimiento):
                seg.registrar()
                seg.registrar()
            datos = json.loads(audit.read_text(encoding='utf-8'))
            self.assertEqual(len(datos['registros']), 1)


    def test_finalizado_sin_marcador_no_permanece_pendiente(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit, partidos, historial = base/'auditoria.json', base/'partidos.json', base/'historico.json'
            audit.write_text(json.dumps({'registros': [{'fixture_id': 779, 'mercado': 'Más de 1.5 goles', 'probabilidad': 80, 'estado': 'Pendiente'}]}), encoding='utf-8')
            partidos.write_text(json.dumps({'partidos': [{'fixture': {'id': 779, 'status': {'short': 'FT'}}, 'goals': {'home': None, 'away': None}}]}), encoding='utf-8')
            historial.write_text(json.dumps({'partidos': []}), encoding='utf-8')
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit, ARCHIVO_PARTIDOS=partidos, ARCHIVO_HIST=historial):
                seg.cerrar()
            registro = json.loads(audit.read_text(encoding='utf-8'))['registros'][0]
            self.assertEqual(registro['estado'], 'Sin datos para evaluar')


    def test_estadisticas_api_conserva_datos_de_un_equipo_si_el_otro_no_tiene(self):
        partido = {"statistics": [
            {"team": {"id": 1}, "statistics": [
                {"type": "Shots on Goal", "value": 6},
                {"type": "Corner Kicks", "value": 4},
            ]},
            {"team": {"id": 2}, "statistics": []},
        ]}
        stats = seg.estadisticas_api(partido)
        self.assertEqual(stats["por_equipo"]["local"]["tiros_arco"], 6)
        self.assertEqual(stats["por_equipo"]["local"]["corners"], 4)
        self.assertIsNone(stats["tiros_arco"])
        self.assertIsNone(stats["corners"])

    def test_evaluar_mercado_estadistico_por_equipo(self):
        resultado = {
            "goles_local": 1, "goles_visitante": 0,
            "estadisticas": {
                "corners": 7, "tiros_arco": 9,
                "por_equipo": {
                    "local": {"corners": 5, "tiros_arco": 6},
                    "visitante": {"corners": 2, "tiros_arco": 3},
                },
            },
        }
        self.assertTrue(seg.evaluar("Más de 4.5 tiros a puerta local", resultado))
        self.assertFalse(seg.evaluar("Más de 4.5 tiros a puerta visitante", resultado))
        self.assertTrue(seg.evaluar("Más de 6.5 córners totales", resultado))

    def test_construir_resultados_fusiona_estadisticas_por_equipo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            partidos = base / "partidos.json"
            historial = base / "historico.json"
            partidos.write_text(json.dumps({"partidos": [{
                "fixture": {"id": 7791, "status": {"short": "FT"}},
                "goals": {"home": 1, "away": 0},
                "statistics": [
                    {"team": {"id": 1}, "statistics": [{"type": "Shots on Goal", "value": 6}]},
                    {"team": {"id": 2}, "statistics": [{"type": "Shots on Goal", "value": 3}]},
                ],
            }]}), encoding="utf-8")
            historial.write_text(json.dumps({"partidos": [{
                "fixture_id": 7791, "goles_local": 1, "goles_visitante": 0,
                "estadisticas": {
                    "local": {"corners": 4}, "visitante": {"corners": 2}
                },
            }]}), encoding="utf-8")
            with patch.multiple(seg, ARCHIVO_PARTIDOS=partidos, ARCHIVO_HIST=historial):
                resultado = seg.construir_resultados()["7791"]
            stats = resultado["estadisticas"]
            self.assertEqual(stats["corners"], 6)
            self.assertEqual(stats["tiros_arco"], 9)
            self.assertEqual(stats["por_equipo"]["local"]["corners"], 4)
            self.assertEqual(stats["por_equipo"]["visitante"]["tiros_arco"], 3)

    def test_envio_telegram_se_marca_en_registro_motor_sin_duplicarlo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit = base / "auditoria.json"
            pred = base / "predicciones.json"
            seguimiento = base / "telegram.json"
            audit.write_text(json.dumps({"registros": [{
                "fixture_id": 990, "mercado": "Más de 1.5 goles",
                "probabilidad": 76, "estado": "Pendiente",
                "origen": "Motor VORTEX", "cuota_betano_estado": "no_confirmada"
            }]}), encoding="utf-8")
            pred.write_text(json.dumps({"generado_en": "2026-12-10T10:00:00+00:00",
                                        "oportunidades": []}), encoding="utf-8")
            seguimiento.write_text(json.dumps({"predicciones": [{
                "fixture_id": 990, "fecha": "2026-12-11T15:00:00+00:00",
                "local": "Local", "visitante": "Visitante",
                "mercado": "Más de 1.5 goles", "probabilidad": 76,
                "cuota_betano": 1.85,
                "cuota_betano_confirmada_en": "2026-12-10T10:05:00+00:00",
                "valor_esperado_pct": 40,
                "enviada_en": "2026-12-10T10:06:00+00:00"
            }]}), encoding="utf-8")
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit,
                                ARCHIVO_PRED=pred,
                                ARCHIVO_SEGUIMIENTO_TELEGRAM=seguimiento):
                seg.registrar()
            registros = json.loads(audit.read_text(encoding="utf-8"))["registros"]
            self.assertEqual(len(registros), 1)
            self.assertTrue(registros[0]["telegram_enviado"])
            self.assertEqual(registros[0]["cuota_betano"], 1.85)
            self.assertEqual(registros[0]["cuota_betano_estado"], "historica_no_operativa")
            self.assertEqual(registros[0]["cuota_estado"], "historica_no_operativa")
            self.assertEqual(registros[0]["cuota_casa"], "Betano")
            self.assertEqual(registros[0]["telegram_cuota_betano_estado"], "historica_no_operativa")
            self.assertNotIn("telegram_cuota_confirmada_en", registros[0])

    def test_construir_resultados_no_fusiona_marcadores_con_fecha_incompatible(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            partidos = base / "partidos.json"
            historial = base / "historico.json"
            partidos.write_text(json.dumps({"partidos": [{
                "fixture": {"id": 1576031, "date": "2026-12-22T19:45:00+00:00",
                            "status": {"short": "FT"}},
                "goals": {"home": 2, "away": 0},
            }]}), encoding="utf-8")
            historial.write_text(json.dumps({"partidos": [{
                "fixture_id": 1576031, "fecha": "2026-12-05T12:15:00-05:00",
                "goles_local": 1, "goles_visitante": 2,
            }]}), encoding="utf-8")
            with patch.multiple(seg, ARCHIVO_PARTIDOS=partidos, ARCHIVO_HIST=historial):
                resultado = seg.construir_resultados()["1576031"]
            self.assertEqual(resultado["goles_local"], 2)
            self.assertEqual(resultado["goles_visitante"], 0)
            self.assertEqual(resultado["fecha"], "2026-12-22T19:45:00+00:00")

    def test_no_cierra_prediccion_si_fecha_resultado_no_coincide(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit, partidos, historial = base/'auditoria.json', base/'partidos.json', base/'historico.json'
            audit.write_text(json.dumps({'registros': [{
                'fixture_id': 780, 'fecha': '2026-12-20T12:00:00-05:00',
                'mercado': 'Más de 1.5 goles', 'probabilidad': 80, 'estado': 'Pendiente'
            }]}), encoding='utf-8')
            partidos.write_text(json.dumps({'partidos': []}), encoding='utf-8')
            historial.write_text(json.dumps({'partidos': [{
                'fixture_id': 780, 'fecha': '2026-12-05T12:00:00-05:00',
                'goles_local': 2, 'goles_visitante': 1
            }]}), encoding='utf-8')
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit,
                                ARCHIVO_PARTIDOS=partidos, ARCHIVO_HIST=historial):
                seg.cerrar()
            registro = json.loads(audit.read_text(encoding='utf-8'))['registros'][0]
            self.assertEqual(registro['estado'], 'Pendiente')
            self.assertNotIn('acierto', registro)

    def test_no_cierra_prediccion_antes_del_kickoff_aunque_haya_resultado(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            audit, partidos, historial = base/'auditoria.json', base/'partidos.json', base/'historico.json'
            fecha_futura = '2099-12-20T12:00:00+00:00'
            audit.write_text(json.dumps({'registros': [{
                'fixture_id': 781, 'fecha': fecha_futura,
                'mercado': 'Más de 1.5 goles', 'probabilidad': 80, 'estado': 'Pendiente'
            }]}), encoding='utf-8')
            partidos.write_text(json.dumps({'partidos': []}), encoding='utf-8')
            historial.write_text(json.dumps({'partidos': [{
                'fixture_id': 781, 'fecha': fecha_futura,
                'goles_local': 2, 'goles_visitante': 1
            }]}), encoding='utf-8')
            with patch.multiple(seg, DATA=base, ARCHIVO_AUDITORIA=audit,
                                ARCHIVO_PARTIDOS=partidos, ARCHIVO_HIST=historial):
                seg.cerrar()
            registro = json.loads(audit.read_text(encoding='utf-8'))['registros'][0]
            self.assertEqual(registro['estado'], 'Pendiente')
            self.assertNotIn('evaluado_en', registro)

if __name__ == "__main__":
    unittest.main()
