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

    def datos(self, oportunidades=None, generado=None):
        return {
            "generado_en": (generado or self.ahora - timedelta(hours=1)).isoformat(),
            "oportunidades": oportunidades if oportunidades is not None else [self.base],
        }

    def test_acepta_oportunidad_75_o_mas_con_confianza_media(self):
        self.assertEqual(
            len(alertas_telegram.seleccionar_oportunidades(self.datos(), self.ahora)),
            1
        )

    def test_rechaza_probabilidad_inferior_al_75(self):
        item = dict(self.base, probabilidad=74.9)
        self.assertEqual(alertas_telegram.seleccionar_oportunidades(
            self.datos([item]), self.ahora
        ), [])

    def test_rechaza_confianza_baja(self):
        item = dict(self.base, confianza_modelo="Baja")
        self.assertEqual(alertas_telegram.seleccionar_oportunidades(
            self.datos([item]), self.ahora
        ), [])

    def test_rechaza_partido_que_ya_inicio(self):
        item = dict(self.base, fecha=(self.ahora - timedelta(minutes=1)).isoformat())
        self.assertEqual(alertas_telegram.seleccionar_oportunidades(
            self.datos([item]), self.ahora
        ), [])

    def test_rechaza_archivo_vencido(self):
        datos = self.datos(generado=self.ahora - timedelta(hours=40))
        self.assertEqual(alertas_telegram.seleccionar_oportunidades(datos, self.ahora), [])


    def test_no_descarta_oportunidades_por_encima_del_limite_antes_de_deduplicar(self):
        items = []
        for numero in range(12):
            item = dict(
                self.base,
                fixture_id=1000 + numero,
                local=f"Equipo {numero}",
                probabilidad=80 + numero / 10,
            )
            items.append(item)
        seleccionadas = alertas_telegram.seleccionar_oportunidades(
            self.datos(items), self.ahora
        )
        self.assertEqual(len(seleccionadas), 12)

    def test_mensaje_indica_cuota_no_confirmada(self):
        mensaje = alertas_telegram.construir_mensaje(self.base)
        self.assertIn("Pendiente de confirmar en Betano", mensaje)
        self.assertIn("80.0%", mensaje)


if __name__ == "__main__":
    unittest.main()
