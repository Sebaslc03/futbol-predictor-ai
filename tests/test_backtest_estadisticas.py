import unittest
from datetime import datetime, timedelta, timezone
import backtest_estadisticas

class BacktestEstadisticasTests(unittest.TestCase):
    def partido(self, fid, fecha, local_id, visitante_id, rojas=(0, 0)):
        valores = {"corners": (4, 4), "amarillas": (2, 2), "rojas": rojas,
                   "tiros_arco": (5, 4), "tiros_totales": (12, 10), "faltas": (10, 9)}
        return {"fixture_id": fid, "fecha": fecha.isoformat(), "liga_id": 10,
                "local_id": local_id, "visitante_id": visitante_id,
                "local": f"Equipo {local_id}", "visitante": f"Equipo {visitante_id}",
                "goles_local": 1, "goles_visitante": 0,
                "estadisticas": {"local": {k:v[0] for k,v in valores.items()},
                                 "visitante": {k:v[1] for k,v in valores.items()}}}

    def historial(self):
        start=datetime(2026,1,1,tzinfo=timezone.utc);ps=[]
        for i in range(4):ps.append(self.partido(i+1,start+timedelta(days=i),1,100+i))
        for i in range(4):ps.append(self.partido(i+5,start+timedelta(days=4+i),200+i,2))
        return ps,start+timedelta(days=8)

    def test_genera_mercados_con_datos_previos(self):
        ps,fecha=self.historial();ps.append(self.partido(999,fecha,1,2))
        out=backtest_estadisticas.ejecutar_backtest(ps)
        target=next(x for x in out["registros"] if x["fixture_id"]==999)
        for name in ("Más de 8.5 córners","Más de 4.5 tarjetas amarillas",
                     "Más de 8.5 disparos a puerta","Más de 20.5 tiros totales",
                     "Más de 20.5 faltas"):
            self.assertIn(name,target["probabilidades"])
        self.assertEqual(target["muestras_previas"]["corners"]["local"],4)
        self.assertEqual(target["muestras_previas"]["corners"]["visitante"],4)

    def test_no_usa_partidos_de_la_misma_fecha(self):
        ps,fecha=self.historial()
        ps.extend([self.partido(998,fecha,1,300),self.partido(999,fecha,1,2)])
        out=backtest_estadisticas.ejecutar_backtest(ps)
        target=next(x for x in out["registros"] if x["fixture_id"]==999)
        self.assertEqual(target["muestras_previas"]["corners"]["local"],4)
        self.assertEqual(target["muestras_previas"]["corners"]["referencia"],8)

    def test_metricas_vacias_no_inventan_resultados(self):
        out=backtest_estadisticas.metricas([])
        self.assertEqual(out["muestra"],0)
        self.assertIsNone(out["acierto_pct"])
        self.assertIsNone(out["brier"])

if __name__=="__main__":unittest.main()
