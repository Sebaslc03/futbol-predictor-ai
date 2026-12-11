import unittest
from datetime import datetime, timezone, timedelta

import alertas_telegram
import actualizar_cuotas_betano


class AlertasTelegramTests(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        self.base = {
            "fixture_id": 123,
            "fecha": (self.ahora + timedelta(hours=2)).isoformat(),
            "liga": "Liga de prueba",
            "local": "Equipo A",
            "visitante": "Equipo B",
            "mercado": "Más de 1.5 goles",
            "probabilidad": 80,
            "confianza_modelo": "Media",
            "probabilidad_validada": True,
            "cuota_betano": None,
        }
        self.cuotas = {
            "partidos": {
                "123": {
                    "cuotas": {
                        "Más de 1.5 goles": {
                            "cuota": 1.75,
                            "estado": "confirmada",
                            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat(),
                        }
                    }
                }
            }
        }

    def datos(self, oportunidades=None, generado=None):
        return {
            "generado_en": (generado or self.ahora - timedelta(hours=1)).isoformat(),
            "oportunidades": oportunidades if oportunidades is not None else [self.base],
        }

    def seleccionar(self, oportunidades=None, generado=None, cuotas=None):
        datos_cuotas = self.cuotas if cuotas is None else cuotas
        datos_cuotas.setdefault("casa_confirmada_por_api", "Betano")
        datos_cuotas.setdefault("bookmaker_id", 32)
        for fixture_id, partido in datos_cuotas.get("partidos", {}).items():
            for dato in partido.get("cuotas", {}).values():
                dato.setdefault("fixture_id", fixture_id)
                dato.setdefault("bookmaker_id", 32)
        return alertas_telegram.seleccionar_oportunidades(
            self.datos(oportunidades, generado), self.ahora, datos_cuotas
        )

    def test_marcar_cuota_antigua_como_caducada_sin_borrar_precio(self):
        ahora = self.ahora
        resultado = {"partidos": {"123": {"cuotas": {
            "Más de 1.5 goles": {
                "cuota": 1.85, "estado": "confirmada",
                "confirmada_en": (ahora - timedelta(hours=2)).isoformat()
            }
        }}}}
        actualizado = actualizar_cuotas_betano.marcar_cuotas_caducadas(resultado, ahora)
        dato = actualizado["partidos"]["123"]["cuotas"]["Más de 1.5 goles"]
        self.assertEqual(dato["estado"], "caducada")
        self.assertEqual(dato["cuota"], 1.85)
        self.assertIn("caducada_en", dato)

    def test_acepta_cuota_confirmada_superior_al_minimo(self):
        seleccionadas = self.seleccionar()
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_betano"], 1.75)

    def test_acepta_cuota_exacta_de_170(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.70, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        seleccionadas = self.seleccionar(cuotas=cuotas)
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_betano"], 1.70)

    def test_rechaza_cuota_baja_confirmada_de_114(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.14, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_cuota_inferior_a_150(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.49, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_cuota_no_confirmada(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.90, "estado": "guardada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_cuota_antigua(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.90, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(hours=2)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_probabilidad_inferior_al_65(self):
        item = dict(self.base, probabilidad=64.9)
        self.assertEqual(self.seleccionar([item]), [])

    def test_rechaza_probabilidad_no_calibrada(self):
        item = dict(self.base)
        item.pop("probabilidad_validada")
        self.assertEqual(self.seleccionar([item]), [])

    def test_rechaza_probabilidad_marcada_como_no_validada(self):
        item = dict(self.base, probabilidad_validada=False)
        self.assertEqual(self.seleccionar([item]), [])


    def test_rechaza_valor_esperado_insuficiente(self):
        item = dict(self.base, probabilidad=70)
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.40, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar([item], cuotas=cuotas), [])

    def test_acepta_probabilidad_70_con_cuota_y_valor_esperado_validos(self):
        item = dict(self.base, probabilidad=70)
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.70, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        seleccionadas = self.seleccionar([item], cuotas=cuotas)
        self.assertEqual(len(seleccionadas), 1)
        self.assertAlmostEqual(seleccionadas[0]["valor_esperado_pct"], 19.0, places=2)

    def test_rechaza_confianza_baja(self):
        item = dict(self.base, confianza_modelo="Baja")
        self.assertEqual(self.seleccionar([item]), [])

    def test_rechaza_partido_que_ya_inicio(self):
        item = dict(self.base, fecha=(self.ahora - timedelta(minutes=1)).isoformat())
        self.assertEqual(self.seleccionar([item]), [])

    def test_rechaza_archivo_vencido(self):
        self.assertEqual(
            self.seleccionar(generado=self.ahora - timedelta(hours=40)), []
        )

    def test_no_descarta_oportunidades_por_encima_del_limite_antes_de_deduplicar(self):
        items = []
        cuotas = {"partidos": {}}
        for numero in range(12):
            fixture = 1000 + numero
            item = dict(self.base, fixture_id=fixture, local=f"Equipo {numero}",
                        probabilidad=80 + numero / 10)
            items.append(item)
            cuotas["partidos"][str(fixture)] = {"cuotas": {
                item["mercado"]: {
                    "cuota": 1.75, "estado": "confirmada",
                    "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
                }
            }}
        self.assertEqual(len(self.seleccionar(items, cuotas=cuotas)), 12)

    def test_rechaza_cuota_superior_a_220(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 2.21, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_acepta_probabilidad_minima_de_65(self):
        item = dict(self.base, probabilidad=65)
        seleccionadas = self.seleccionar([item])
        self.assertEqual(len(seleccionadas), 1)

    def test_cuenta_envios_del_dia_en_hora_colombia(self):
        historial = [
            {"enviada_en": "2026-12-07T04:30:00+00:00"},
            {"enviada_en": "2026-12-07T16:00:00+00:00"},
            {"enviada_en": "2026-12-08T04:30:00+00:00"},
        ]
        self.assertEqual(alertas_telegram.contar_enviadas_hoy(historial, self.ahora), 2)

    def test_mensaje_muestra_cuota_confirmada(self):
        item = dict(self.base, cuota_betano=1.75, valor_esperado_pct=40.0)
        mensaje = alertas_telegram.construir_mensaje(item)
        self.assertIn("1.75", mensaje)
        self.assertIn("80.0%", mensaje)

    def test_rechaza_cuota_de_otro_fixture(self):
        cuotas = {"casa_confirmada_por_api": "Betano", "bookmaker_id": 32,
                  "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                      "cuota": 1.75, "estado": "confirmada",
                      "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat(),
                      "fixture_id": 999, "bookmaker_id": 32}}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_cuota_de_otra_casa(self):
        cuotas = {"casa_confirmada_por_api": "Betano", "bookmaker_id": 32,
                  "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                      "cuota": 1.75, "estado": "confirmada",
                      "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat(),
                      "fixture_id": 123, "bookmaker_id": 99}}}}}
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_rechaza_archivo_sin_betano_verificado(self):
        cuotas = dict(self.cuotas)
        cuotas["casa_confirmada_por_api"] = "Bet365"
        self.assertEqual(self.seleccionar(cuotas=cuotas), [])

    def test_acepta_id_bookmaker_descubierto_dinamicamente_para_betano(self):
        cuotas = {
            "casa_confirmada_por_api": "Betano",
            "bookmaker_id": 987,
            "partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
                "cuota": 1.90,
                "estado": "confirmada",
                "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat(),
                "fixture_id": 123,
                "bookmaker_id": 987,
            }}}},
        }
        seleccionadas = self.seleccionar(cuotas=cuotas)
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_betano"], 1.90)

    def test_mapea_tiros_totales_y_disparos_a_puerta(self):
        self.assertEqual(actualizar_cuotas_betano.mapear_mercado("Total Shots", "Over 18.5"),
                         "Más de 18.5 tiros totales")
        self.assertEqual(actualizar_cuotas_betano.mapear_mercado("Total ShotOnGoal", "Under 11.5"),
                         "Menos de 11.5 disparos a puerta")

    def test_mapea_corners_al_lado_correcto(self):
        self.assertEqual(actualizar_cuotas_betano.mapear_mercado("Home Corners Over/Under", "Over 2.5"),
                         "Más de 2.5 córners del local")
        self.assertEqual(actualizar_cuotas_betano.mapear_mercado("Away Corners Over/Under", "Under 6.5"),
                         "Menos de 6.5 córners del visitante")

    def test_no_confunde_tiros_de_jugador_con_tiros_del_equipo(self):
        self.assertIsNone(actualizar_cuotas_betano.mapear_mercado("Home Player Shots", "Over 2.5"))

    def test_no_confunde_tarjetas_genericas_con_amarillas(self):
        self.assertIsNone(actualizar_cuotas_betano.mapear_mercado("Cards Over/Under", "Over 3.5"))


    def test_acepta_alias_de_escritura_para_corners_mismo_lado_y_linea(self):
        item = dict(self.base, mercado="Más de 5.5 córners del local")
        cuotas = {"partidos": {"123": {"cuotas": {
            "Más de 5.5 córners local": {
                "cuota": 1.85, "estado": "confirmada",
                "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat()
            }
        }}}}
        seleccionadas = self.seleccionar([item], cuotas=cuotas)
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_betano"], 1.85)

    def test_no_equivale_lineas_distintas_de_corners(self):
        item = dict(self.base, mercado="Más de 5.5 córners del local")
        cuotas = {"partidos": {"123": {"cuotas": {
            "Más de 3.5 córners del local": {
                "cuota": 1.95, "estado": "confirmada",
                "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat()
            }
        }}}}
        self.assertEqual(self.seleccionar([item], cuotas=cuotas), [])

    def test_no_equivale_local_con_visitante(self):
        item = dict(self.base, mercado="Más de 5.5 córners del local")
        cuotas = {"partidos": {"123": {"cuotas": {
            "Más de 5.5 córners del visitante": {
                "cuota": 1.95, "estado": "confirmada",
                "confirmada_en": (self.ahora - timedelta(minutes=5)).isoformat()
            }
        }}}}
        self.assertEqual(self.seleccionar([item], cuotas=cuotas), [])


if __name__ == "__main__":
    unittest.main()
