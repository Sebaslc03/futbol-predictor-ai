#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest

from descargar_partidos import filtrar_partidos_por_liga
from motor_predicciones import filtrar_historial_prioritario


class PruebasLigasPrioritarias(unittest.TestCase):
    def test_motor_filtra_historico_y_partidos_sin_modificar_fuentes(self):
        historicos = [
            {"fixture_id": 1, "liga_id": 39},
            {"fixture_id": 2, "liga_id": 999},
        ]
        guardados = [
            {"fixture": {"id": 3}, "league": {"id": 39}},
            {"fixture": {"id": 4}, "league": {"id": 999}},
        ]
        h, g = filtrar_historial_prioritario(historicos, guardados, [39])
        self.assertEqual([x["fixture_id"] for x in h], [1])
        self.assertEqual([x["fixture"]["id"] for x in g], [3])
        self.assertEqual(len(historicos), 2)
        self.assertEqual(len(guardados), 2)

    def test_motor_falla_cerrado_si_no_hay_ligas(self):
        with self.assertRaises(ValueError):
            filtrar_historial_prioritario([], [], [])

    def test_conserva_solo_competiciones_prioritarias(self):
        partidos = [
            {"fixture": {"id": 1}, "league": {"id": 39}},
            {"fixture": {"id": 2}, "league": {"id": 239}},
            {"fixture": {"id": 3}, "league": {"id": 999}},
        ]
        filtrados = filtrar_partidos_por_liga(partidos, [39, 239])
        self.assertEqual([p["fixture"]["id"] for p in filtrados], [1, 2])

    def test_acepta_ids_como_cadenas_o_enteros(self):
        partidos = [{"league": {"id": "39"}}, {"league": {"id": 140}}]
        self.assertEqual(len(filtrar_partidos_por_liga(partidos, [39])), 1)

    def test_lista_vacia_no_publica_todas_las_ligas_por_accidente(self):
        partidos = [{"league": {"id": 39}}]
        self.assertEqual(filtrar_partidos_por_liga(partidos, []), [])


if __name__ == "__main__":
    unittest.main()
