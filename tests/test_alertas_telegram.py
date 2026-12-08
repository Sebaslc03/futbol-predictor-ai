import unittest
from datetime import datetime, timezone, timedelta

import alertas_telegram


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
        return alertas_telegram.seleccionar_oportunidades(
            self.datos(oportunidades, generado), self.ahora,
            self.cuotas if cuotas is None else cuotas
        )

    def test_acepta_cuota_confirmada_superior_al_minimo(self):
        seleccionadas = self.seleccionar()
        self.assertEqual(len(seleccionadas), 1)
        self.assertEqual(seleccionadas[0]["cuota_betano"], 1.75)

    def test_acepta_cuota_exactamente_150(self):
        cuotas = {"partidos": {"123": {"cuotas": {"Más de 1.5 goles": {
            "cuota": 1.50, "estado": "confirmada",
            "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
        }}}}}
        self.assertEqual(len(self.seleccionar(cuotas=cuotas)), 1)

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

    def test_rechaza_probabilidad_inferior_al_75(self):
        item = dict(self.base, probabilidad=74.9)
        self.assertEqual(self.seleccionar([item]), [])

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
                    "cuota": 1.65, "estado": "confirmada",
                    "confirmada_en": (self.ahora - timedelta(minutes=10)).isoformat()
                }
            }}
        self.assertEqual(len(self.seleccionar(items, cuotas=cuotas)), 12)

    def test_mensaje_muestra_cuota_confirmada(self):
        item = dict(self.base, cuota_betano=1.75)
        mensaje = alertas_telegram.construir_mensaje(item)
        self.assertIn("1.75", mensaje)
        self.assertIn("80.0%", mensaje)


if __name__ == "__main__":
    unittest.main()
