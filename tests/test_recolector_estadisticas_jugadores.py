#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import recolector_estadisticas_jugadores as r

TZ = ZoneInfo("America/Bogota")

def partido(fid, fecha, team_home=10, team_away=20, league=39, season=2026):
    return {
        "fixture": {"id": fid, "date": fecha.isoformat()},
        "league": {"id": league, "name": "Liga", "season": season},
        "teams": {"home": {"id": team_home, "name": "Local"}, "away": {"id": team_away, "name": "Visitante"}},
    }

class PruebasTemporadaJugadores(unittest.TestCase):
    def test_normaliza_completo_sin_jugadores_a_estado_reintentable(self):
        estado = {"competiciones": {
            "1136:241:2026": {
                "estado": "completo", "jugadores": [],
                "jugadores_capturados": 0,
                "ultima_consulta": "2026-12-18T09:00:00-05:00",
            },
            "10:39:2026": {
                "estado": "completo", "jugadores": [{"player": {"id": 1}}],
                "jugadores_capturados": 1,
            },
        }}
        corregidos = r.normalizar_estados_sin_datos(estado)
        self.assertEqual(corregidos, 1)
        self.assertEqual(estado["competiciones"]["1136:241:2026"]["estado"], "sin_datos_reintentable")
        self.assertEqual(estado["competiciones"]["1136:241:2026"]["ultima_consulta"], "2026-12-18T09:00:00-05:00")
        self.assertEqual(estado["competiciones"]["10:39:2026"]["estado"], "completo")


    def test_planifica_los_dos_equipos_de_partido_proximo(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p = partido(1, ahora + timedelta(days=1))
        tareas = r.planificar_paginas([p], {"competiciones": {}}, ahora)
        self.assertEqual(len(tareas), 2)
        self.assertEqual(tareas[0][2], 1)

    def test_prioriza_estadisticas_de_equipos_con_cuota_1xbet_confirmada(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p1 = partido(1, ahora + timedelta(days=1), team_home=10, team_away=20, league=39)
        p2 = partido(2, ahora + timedelta(days=1), team_home=30, team_away=40, league=1000)
        snapshot = {"partidos": {"2": {"cuotas": {"Más de 2.5 goles": {
            "bookmaker_id": 11, "estado": "confirmada", "cuota": 1.85,
            "confirmada_en": ahora.isoformat()
        }}}}}
        prioritarios = r.fixtures_prioritarios_1xbet([p1, p2], snapshot, ahora)
        tareas = r.planificar_paginas([p1, p2], {"competiciones": {}}, ahora, limite=1, prioritarios_1xbet=prioritarios)
        self.assertEqual(tareas[0][1]["team_id"], 30)
        self.assertEqual(tareas[0][1]["proximo_fixture"], 2)

    def test_ignora_cuotas_que_no_son_1xbet_o_estan_caducadas(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p = partido(2, ahora + timedelta(days=1))
        snapshot = {"partidos": {"2": {"cuotas": {
            "otra": {"bookmaker_id": 8, "estado": "confirmada", "cuota": 1.8, "confirmada_en": ahora.isoformat()},
            "vieja": {"bookmaker_id": 11, "estado": "caducada", "cuota": 1.8, "confirmada_en": ahora.isoformat()},
        }}}}
        self.assertEqual(r.fixtures_prioritarios_1xbet([p], snapshot, ahora), set())

    def test_omite_temporada_completa(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p = partido(1, ahora + timedelta(days=1))
        estado = {"competiciones": {"10:39:2026": {
            "team_id": 10, "league_id": 39, "season": 2026,
            "estado": "completo", "jugadores": [{"id": 1}], "jugadores_capturados": 1,
        }}}
        tareas = r.planificar_paginas([p], estado, ahora)
        self.assertEqual(len(tareas), 1)
        self.assertEqual(tareas[0][1]["team_id"], 20)

    def test_respeta_espera_de_24_horas(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p = partido(1, ahora + timedelta(days=1))
        estado = {"competiciones": {"10:39:2026": {"ultima_consulta": (ahora - timedelta(hours=2)).isoformat()}}}
        tareas = r.planificar_paginas([p], estado, ahora)
        self.assertFalse(any(x[1]["team_id"] == 10 for x in tareas))

    def test_reanuda_pagina_pendiente(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p = partido(1, ahora + timedelta(days=1))
        estado = {"competiciones": {"10:39:2026": {"siguiente_pagina": 3, "ultima_consulta": (ahora - timedelta(hours=25)).isoformat()}}}
        tareas = r.planificar_paginas([p], estado, ahora)
        self.assertEqual(tareas[0][2], 3)

    def test_continua_pagina_pendiente_sin_esperar_24_horas(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p = partido(1, ahora + timedelta(days=1))
        estado = {"competiciones": {"10:39:2026": {
            "team_id": 10, "league_id": 39, "season": 2026,
            "estado": "pendiente", "siguiente_pagina": 2,
            "ultima_consulta": (ahora - timedelta(minutes=5)).isoformat(),
        }}}
        tareas = r.planificar_paginas([p], estado, ahora)
        tarea_local = next(x for x in tareas if x[1]["team_id"] == 10)
        self.assertEqual(tarea_local[2], 2)

    def test_sin_datos_o_consulta_completa_sigue_respetando_24_horas(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p = partido(1, ahora + timedelta(days=1))
        estado = {"competiciones": {"10:39:2026": {
            "team_id": 10, "league_id": 39, "season": 2026,
            "estado": "sin_datos_reintentable", "siguiente_pagina": None,
            "ultima_consulta": (ahora - timedelta(minutes=5)).isoformat(),
        }}}
        tareas = r.planificar_paginas([p], estado, ahora)
        self.assertFalse(any(x[1]["team_id"] == 10 for x in tareas))

    def test_conserva_tarea_pendiente_sin_fixture_en_ventana(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        estado = {"competiciones": {
            "10:39:2026": {
                "team_id": 10, "league_id": 39, "season": 2026,
                "team_name": "Local", "league_name": "Liga",
                "estado": "pendiente", "siguiente_pagina": 4,
                "ultima_consulta": (ahora - timedelta(hours=25)).isoformat(),
            }
        }}
        tareas = r.planificar_paginas([], estado, ahora)
        self.assertEqual(len(tareas), 1)
        self.assertEqual(tareas[0][0], "10:39:2026")
        self.assertEqual(tareas[0][2], 4)

    def test_reintenta_temporada_completa_sin_jugadores(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p = partido(1, ahora + timedelta(days=1), team_home=10, team_away=20)
        estado = {"competiciones": {
            "10:39:2026": {
                "team_id": 10, "league_id": 39, "season": 2026,
                "team_name": "Local", "league_name": "Liga", "country": "Colombia",
                "estado": "completo", "jugadores": [], "jugadores_capturados": 0,
                "ultima_consulta": (ahora - timedelta(hours=25)).isoformat(),
            }
        }}
        tareas = r.planificar_paginas([p], estado, ahora)
        self.assertTrue(any(t[1]["team_id"] == 10 for t in tareas))

    def test_prioriza_competicion_mas_antigua_dentro_de_misma_prioridad(self):
        ahora = datetime(2026, 12, 19, 12, 0, tzinfo=TZ)
        p = partido(1, ahora + timedelta(days=1), team_home=10, team_away=20)
        estado = {"competiciones": {
            "10:39:2026": {
                "team_id": 10, "league_id": 39, "season": 2026,
                "estado": "sin_datos_reintentable", "jugadores": [],
                "ultima_consulta": (ahora - timedelta(hours=48)).isoformat(),
            },
            "20:39:2026": {
                "team_id": 20, "league_id": 39, "season": 2026,
                "estado": "sin_datos_reintentable", "jugadores": [],
                "ultima_consulta": (ahora - timedelta(hours=25)).isoformat(),
            },
        }}
        tareas = r.planificar_paginas([p], estado, ahora, limite=1)
        self.assertEqual(tareas[0][1]["team_id"], 10)

    def test_limite_cero_no_programa_tareas(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        p = partido(1, ahora + timedelta(days=1))
        tareas = r.planificar_paginas([p], {"competiciones": {}}, ahora, limite=0)
        self.assertEqual(tareas, [])


    def test_persiste_cada_pagina_antes_de_continuar(self):
        from pathlib import Path
        from unittest.mock import patch
        from copy import deepcopy

        snapshots = []
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        tareas = [
            ("10:39:2026", {"team_id": 10, "league_id": 39, "season": 2026}, 1),
            ("20:39:2026", {"team_id": 20, "league_id": 39, "season": 2026}, 1),
        ]
        respuesta = {"response": [], "paging": {"total": 2}}
        with patch.object(r, "ENTRADA", Path("partidos-test.json")), \
             patch.object(r, "SALIDA", Path("jugadores-test.json")), \
             patch.object(Path, "exists", return_value=True), \
             patch.object(r, "leer_json", side_effect=[{"partidos": []}, {"version": 1, "competiciones": {}}, {"partidos": {}}]), \
             patch.object(r, "ahora", return_value=ahora), \
             patch.object(r, "planificar_paginas", return_value=tareas), \
             patch.object(r, "llamada_api", side_effect=[
                 ([], {"total": 2}, "100"),
                 ([], {"total": 2}, "99"),
             ]), \
             patch.object(r, "guardar_json_seguro", side_effect=lambda ruta, datos: snapshots.append(deepcopy(datos))) as guardar, \
             patch.dict("os.environ", {"API_FOOTBALL_KEY": "clave-prueba"}):
            r.ejecutar()

        # Dos checkpoints (uno por página) y un guardado final.
        self.assertEqual(guardar.call_count, 3)
        primer_checkpoint = snapshots[0]
        segundo_checkpoint = snapshots[1]
        self.assertEqual(primer_checkpoint["ultima_ejecucion"]["solicitudes"], 1)
        self.assertEqual(segundo_checkpoint["ultima_ejecucion"]["solicitudes"], 2)
        self.assertIn("10:39:2026", primer_checkpoint["competiciones"])
        self.assertIn("20:39:2026", segundo_checkpoint["competiciones"])


    def test_prioriza_colombia_sobre_otros_paises(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        colombia = partido(1, ahora + timedelta(days=3), team_home=10, team_away=20, league=241)
        colombia["league"]["name"] = "Copa Colombia"
        colombia["league"]["country"] = "Colombia"
        inglaterra = partido(2, ahora + timedelta(hours=1), team_home=30, team_away=40, league=39)
        inglaterra["league"]["name"] = "Premier League"
        inglaterra["league"]["country"] = "England"
        tareas = r.planificar_paginas([inglaterra, colombia], {"competiciones": {}}, ahora, limite=1)
        self.assertEqual(tareas[0][1]["team_id"], 10)

    def test_prioriza_liga_principal_sobre_division_inferior(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        segunda = partido(1, ahora + timedelta(hours=1), team_home=10, team_away=20, league=40)
        segunda["league"]["name"] = "Championship"
        segunda["league"]["country"] = "England"
        premier = partido(2, ahora + timedelta(days=2), team_home=30, team_away=40, league=39)
        premier["league"]["name"] = "Premier League"
        premier["league"]["country"] = "England"
        tareas = r.planificar_paginas([segunda, premier], {"competiciones": {}}, ahora, limite=1)
        self.assertEqual(tareas[0][1]["team_id"], 30)

    def test_limita_paginas_por_ejecucion(self):
        ahora = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
        partidos = [partido(i, ahora + timedelta(days=1), team_home=i*2, team_away=i*2+1) for i in range(1, 8)]
        tareas = r.planificar_paginas(partidos, {"competiciones": {}}, ahora, limite=3)
        self.assertEqual(len(tareas), 3)


    def test_modo_final_colombia_solo_incluye_los_dos_equipos_autorizados(self):
        ahora = datetime(2026, 12, 19, 5, 0, tzinfo=TZ)
        estado = {"competiciones": {
            "1136:241:2026": {"team_id": 1136, "league_id": 241, "season": 2026, "team_name": "Once Caldas", "estado": "completo", "jugadores": [], "jugadores_capturados": 0, "ultima_consulta": (ahora - timedelta(hours=25)).isoformat()},
            "1138:241:2026": {"team_id": 1138, "league_id": 241, "season": 2026, "team_name": "America de Cali", "estado": "completo", "jugadores": [], "jugadores_capturados": 0, "ultima_consulta": (ahora - timedelta(hours=25)).isoformat()},
            "55:39:2026": {"team_id": 55, "league_id": 39, "season": 2026, "team_name": "Brentford", "estado": "pendiente", "jugadores": [], "ultima_consulta": (ahora - timedelta(hours=25)).isoformat()},
        }}
        tareas = r.planificar_final_colombia(estado, ahora)
        self.assertEqual({t[1]["team_id"] for t in tareas}, {1136, 1138})

    def test_modo_final_colombia_respeta_cooldown_de_24_horas(self):
        ahora = datetime(2026, 12, 19, 3, 0, tzinfo=TZ)
        estado = {"competiciones": {
            "1136:241:2026": {"team_id": 1136, "league_id": 241, "season": 2026, "jugadores": [], "ultima_consulta": "2026-12-18T04:24:50.129827-05:00"},
            "1138:241:2026": {"team_id": 1138, "league_id": 241, "season": 2026, "jugadores": [], "ultima_consulta": "2026-12-18T04:24:50.129827-05:00"},
        }}
        self.assertEqual(r.planificar_final_colombia(estado, ahora), [])

    def test_modo_final_colombia_limita_a_diez_consultas(self):
        ahora = datetime(2026, 12, 19, 5, 0, tzinfo=TZ)
        estado = {"competiciones": {}}
        for team_id in (1136, 1138):
            key = f"{team_id}:241:2026"
            estado["competiciones"][key] = {
                "team_id": team_id, "league_id": 241, "season": 2026,
                "jugadores": [], "ultima_consulta": (ahora - timedelta(hours=25)).isoformat(),
                "paginas_totales": 20, "siguiente_pagina": 1,
            }
        self.assertEqual(len(r.planificar_final_colombia(estado, ahora)), 2)
        self.assertEqual(r.MAX_CONSULTAS_FINAL_COLOMBIA, 10)

if __name__ == "__main__":
    unittest.main()
