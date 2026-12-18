"""Pruebas del verificador de cobertura Betano."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import verificar_cobertura_betano_lotes as ver

class TestVerificador(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

    def test_mercados_que_el_recolector_mapea(self):
        for market in ("Más de 2.5 goles", "Menos de 3.5 córners",
                       "Más de 9.5 tiros totales", "Menos de 4.5 disparos a puerta",
                       "Victoria local"):
            self.assertTrue(ver.mercado_cotizable(market), market)
        for market in ("Más de 5.5 tiros totales del local", "Menos de 4.0 faltas",
                       "Menos de 5.5 tarjetas amarillas"):
            self.assertFalse(ver.mercado_cotizable(market), market)

    def test_solo_selecciones_validadas_y_futuras(self):
        future = (self.now + timedelta(hours=4)).isoformat()
        rows = [
            {"fixture_id": "1", "liga": "Liga A", "mercado": "Más de 2.5 goles",
             "probabilidad": 80, "probabilidad_validada": True, "fecha": future},
            {"fixture_id": "2", "liga": "Liga A", "mercado": "Más de 2.5 goles",
             "probabilidad": 80, "probabilidad_validada": False, "fecha": future},
            {"fixture_id": "3", "liga": "Liga A", "mercado": "Más de 2.5 goles",
             "probabilidad": 80, "probabilidad_validada": True, "fecha": "fecha-invalida"},
        ]
        self.assertEqual([x["fixture_id"] for x in ver.filtrar_candidatos(rows, self.now)], ["1"])

    def test_muestra_distribuye_ligas(self):
        rows = [{"fixture_id": str(i), "liga": liga, "fecha": f"2026-12-{18+i:02}T10:00:00+00:00"}
                for i, liga in enumerate(("A", "A", "A", "B", "C"), 1)]
        sample = ver.muestra_estratificada(rows, 3)
        self.assertEqual(len(sample), 3)
        self.assertEqual(len({x["liga"] for x in sample}), 3)

    def test_limite_duro(self):
        with patch("sys.argv", ["verificador", "--limite", "16"]):
            with patch.dict("os.environ", {"API_FOOTBALL_KEY": "test"}):
                with self.assertRaises(SystemExit):
                    ver.main()

    def test_error_no_se_cuenta_como_ausencia(self):
        rows = [
            {"fixture_id": "1", "liga": "A", "errores": [{"detalle": "HTTP 429"}],
             "estado_consulta": "error", "betano_multi": False, "betano_dirigida": False},
            {"fixture_id": "2", "liga": "A", "errores": [], "estado_consulta": "sin_betano_en_respuesta",
             "betano_multi": False, "betano_dirigida": False},
        ]
        result = ver.resumen_verificacion(rows)
        self.assertEqual(result["veredicto"], "diagnostico_incompleto_por_errores_api")
        self.assertEqual(result["consultas_con_error"], 1)
        self.assertEqual(result["sin_betano_en_respuesta"], 1)

    def test_ausencia_general_requiere_ocho_consultas_validas(self):
        rows = [{"fixture_id": str(i), "liga": "A", "errores": [],
                 "estado_consulta": "sin_betano_en_respuesta",
                 "betano_multi": False, "betano_dirigida": False} for i in range(8)]
        self.assertEqual(ver.resumen_verificacion(rows)["veredicto"],
                         "sin_betano_en_muestra_de_8_o_mas_partidos")

    def test_api_http200_con_errors_es_error(self):
        with patch.object(ver.urllib.request, "urlopen") as urlopen:
            response = urlopen.return_value.__enter__.return_value
            response.read.return_value = b'{"errors":{"token":"invalid"},"response":[]}'
            response.headers = {}
            events, error, _ = ver.llamar_api({}, "key")
        self.assertIsNone(events)
        self.assertIn("Respuesta API inválida", error)

if __name__ == "__main__":
    unittest.main()
