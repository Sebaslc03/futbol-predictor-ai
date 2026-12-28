import unittest
from validar_valores_p2 import validar_valores_p2


class ValoresP2Tests(unittest.TestCase):
    def caso(self, home=0, away=0, status="available"):
        return {"status": status, "values": {"home": home, "away": away}}

    def test_cero_es_valido(self):
        self.assertEqual(validar_valores_p2(self.caso()), (True, "valores_completos"))

    def test_nulo_y_ausente_no_son_cero(self):
        self.assertEqual(validar_valores_p2(self.caso(home=None)), (False, "valor_ausente:home"))
        self.assertEqual(validar_valores_p2({"status": "available", "values": {"home": 0}}),
                         (False, "valor_ausente:away"))

    def test_parcial_y_empty_no_son_evidencia(self):
        for estado in ("partial", "empty", "not_queried", "error", "invalid"):
            with self.subTest(estado=estado):
                self.assertEqual(validar_valores_p2(self.caso(status=estado)),
                                 (False, "estado_no_elegible:" + estado))

    def test_rechaza_booleanos_y_numeros_invalidos(self):
        for valor in (True, False, -1, float("nan"), float("inf"), float("-inf"), "0"):
            with self.subTest(valor=valor):
                self.assertEqual(validar_valores_p2(self.caso(home=valor)),
                                 (False, "valor_invalido:home"))

    def test_rechaza_estado_desconocido(self):
        self.assertEqual(validar_valores_p2(self.caso(status="stale")),
                         (False, "estado_invalido"))

    def test_rechaza_estado_no_textual_sin_excepcion(self):
        for estado in (None, {}, [], 1, True):
            with self.subTest(estado=estado):
                self.assertEqual(validar_valores_p2(self.caso(status=estado)),
                                 (False, "estado_invalido"))

    def test_acepta_valores_positivos(self):
        self.assertEqual(validar_valores_p2(self.caso(4, 5)), (True, "valores_completos"))


if __name__ == "__main__":
    unittest.main()
