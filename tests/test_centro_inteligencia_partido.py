import unittest
from datetime import datetime, timezone, timedelta

from centro_inteligencia_partido import construir_expediente, SECCIONES


class CentroInteligenciaPartidoTests(unittest.TestCase):
    def setUp(self):
        self.ahora = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
        self.fixture = {
            "id": 123, "local": "Local FC", "visitante": "Visitante FC",
            "competicion": "Liga", "inicio": "2026-12-29T20:00:00Z",
        }

    def test_no_inventa_datos_ausentes(self):
        ficha = construir_expediente(self.fixture, {}, self.ahora)
        self.assertEqual(ficha["calidad"]["secciones_disponibles"], 0)
        self.assertEqual(ficha["secciones"]["alineaciones"]["estado"], "no_consultado")
        self.assertIsNone(ficha["secciones"]["alineaciones"]["dato"])
        self.assertFalse(ficha["calidad"]["apto_para_decision_automatica"])

    def test_evidencia_vigente_se_conserva_con_fuente(self):
        evidencia = {
            "corners": {
                "estado": "disponible", "fuente": "API-Football",
                "capturado_en": "2026-12-28T14:50:00Z",
                "max_edad_minutos": 30, "dato": {"promedio_local": 5.2},
            }
        }
        ficha = construir_expediente(self.fixture, evidencia, self.ahora)
        self.assertEqual(ficha["secciones"]["corners"]["estado"], "disponible")
        self.assertEqual(ficha["secciones"]["corners"]["dato"]["promedio_local"], 5.2)
        self.assertEqual(ficha["secciones"]["corners"]["fuente"], "API-Football")

    def test_evidencia_antigua_se_marca_vencida_y_se_oculta(self):
        evidencia = {
            "alineaciones": {
                "estado": "disponible", "fuente": "API-Football",
                "capturado_en": "2026-12-28T13:00:00Z",
                "max_edad_minutos": 30, "dato": {"titulares": 11},
            }
        }
        ficha = construir_expediente(self.fixture, evidencia, self.ahora)
        self.assertEqual(ficha["secciones"]["alineaciones"]["estado"], "vencido")
        self.assertIsNone(ficha["secciones"]["alineaciones"]["dato"])

    def test_evidencia_sin_fuente_o_fecha_es_invalida(self):
        evidencia = {"arbitro": {"estado": "disponible", "dato": {"nombre": "X"}}}
        ficha = construir_expediente(self.fixture, evidencia, self.ahora)
        self.assertEqual(ficha["secciones"]["arbitro"]["estado"], "invalido")
        self.assertIsNone(ficha["secciones"]["arbitro"]["dato"])

    def test_fecha_futura_es_invalida(self):
        evidencia = {
            "cuotas": {
                "estado": "disponible", "fuente": "Betano",
                "capturado_en": (self.ahora + timedelta(minutes=1)).isoformat(),
                "dato": {"cuota": 1.8},
            }
        }
        ficha = construir_expediente(self.fixture, evidencia, self.ahora)
        self.assertEqual(ficha["secciones"]["cuotas"]["estado"], "invalido")

    def test_cobertura_tiene_once_secciones_declaradas(self):
        ficha = construir_expediente(self.fixture, {}, self.ahora)
        self.assertEqual(len(ficha["secciones"]), len(SECCIONES))
        self.assertEqual(ficha["calidad"]["total_secciones"], 10)


if __name__ == "__main__":
    unittest.main()
