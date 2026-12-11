#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
from analisis_valor_cuotas import analizar, registros_cerrados, metricas


class PruebasAnalisisValorCuotas(unittest.TestCase):
    SELLO = "2026-12-10T12:00:00+00:00"

    def registro(self, fid, cuota=2.0, prob=60, acierto=True, estado_cuota="confirmada"):
        return {
            "fixture_id": fid, "mercado": "Más de 1.5 goles",
            "estado": "Acertada" if acierto else "Fallida",
            "acierto": acierto, "probabilidad": prob,
            "cuota_betano": cuota, "cuota_betano_estado": estado_cuota,
            "origen": "Telegram", "telegram_enviado": True,
            "telegram_cuota_betano": cuota,
            "telegram_cuota_confirmada_en": self.SELLO,
            "telegram_enviado_en": self.SELLO,
        }

    def test_solo_usa_cuotas_confirmadas(self):
        datos = {"registros": [
            self.registro(1, estado_cuota="caducada"),
            self.registro(2, estado_cuota="confirmada"),
        ]}
        self.assertEqual(len(registros_cerrados(datos)), 1)

    def test_excluye_snapshot_sin_hora_o_lejano_del_envio(self):
        sin_hora = self.registro(1)
        sin_hora["telegram_cuota_confirmada_en"] = None
        lejano = self.registro(2)
        lejano["telegram_cuota_confirmada_en"] = "2026-12-10T10:00:00+00:00"
        self.assertEqual(len(registros_cerrados({"registros": [sin_hora, lejano]})), 0)

    def test_roi_y_valor_esperado_se_calculan_por_separado(self):
        r = metricas([
            {"_p": 0.6, "_cuota": 2.0, "_y": 1},
            {"_p": 0.6, "_cuota": 2.0, "_y": 0},
        ])
        self.assertEqual(r["roi_unidad_pct"], 0.0)
        self.assertEqual(r["valor_esperado_medio_pct"], 20.0)

    def test_rangos_de_cuota_y_cruce(self):
        datos = {"registros": [
            self.registro(1, cuota=1.7, prob=78, acierto=True),
            self.registro(2, cuota=2.2, prob=82, acierto=False),
        ]}
        r = analizar(datos)
        self.assertEqual(r["por_rango_cuota"]["1.50–1.79"]["muestra"], 1)
        self.assertEqual(r["por_rango_cuota"]["2.10–2.49"]["muestra"], 1)
        self.assertEqual(r["cruce_probabilidad_cuota"]["75–79.9%"]["1.50–1.79"]["muestra"], 1)
        self.assertEqual(r["cruce_probabilidad_cuota"]["80–89.9%"]["2.10–2.49"]["muestra"], 1)

    def test_separa_rendimiento_por_mercado_y_rango_de_cuota(self):
        primero = self.registro(11, cuota=1.7, prob=78, acierto=True)
        segundo = self.registro(12, cuota=2.2, prob=82, acierto=False)
        segundo["mercado"] = "Ambos marcan: Sí"
        resultado = analizar({"registros": [primero, segundo]})
        self.assertEqual(
            resultado["por_mercado"]["Más de 1.5 goles"]["global"]["muestra"], 1
        )
        self.assertEqual(
            resultado["por_mercado"]["Ambos marcan: Sí"]["por_rango_cuota"]["2.10–2.49"]["muestra"], 1
        )
        self.assertEqual(
            resultado["por_mercado"]["Ambos marcan: Sí"]["global"]["roi_unidad_pct"], -100.0
        )

    def test_no_habilita_decisiones_con_muestra_pequena(self):
        r = analizar({"registros": [self.registro(1)]})
        self.assertFalse(r["politica"]["muestra_global_suficiente"])
        self.assertFalse(r["politica"]["decision_automatica_habilitada"])
        self.assertFalse(r["politica"]["modifica_filtros_telegram"])
        self.assertFalse(r["politica"]["activa_mercados_nuevos"])

    def test_deduplica_fixture_y_mercado(self):
        fila = self.registro(5)
        self.assertEqual(len(registros_cerrados({"registros": [fila, dict(fila)]})), 1)

    def test_usa_probabilidad_y_cuota_snapshot_de_telegram(self):
        fila = self.registro(6, cuota=1.8, prob=65)
        fila["probabilidad"] = 52
        fila["telegram_probabilidad"] = 76
        salida = registros_cerrados({"registros": [fila]})
        self.assertEqual(salida[0]["_p"], 0.76)
        self.assertEqual(salida[0]["_cuota"], 1.8)


if __name__ == "__main__":
    unittest.main()
