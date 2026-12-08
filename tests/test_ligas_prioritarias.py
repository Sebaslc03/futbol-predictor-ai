#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest

from descargar_partidos import filtrar_partidos_por_liga


class PruebasLigasPrioritarias(unittest.TestCase):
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
