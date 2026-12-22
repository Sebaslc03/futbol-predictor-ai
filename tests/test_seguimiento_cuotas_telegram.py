import unittest
from seguimiento_cuotas_telegram import construir_seguimiento

class SeguimientoCuotasTelegramTests(unittest.TestCase):
    def setUp(self):
        self.ahora = '2026-12-22T18:10:00+00:00'
        self.pick = {'id':'pick-1','fixture_id':123,'local':'Local','visitante':'Visitante','liga':'Liga','mercado':'Más de 2.5 goles','cuota':2.0,'cuota_casa':'1xBet','cuota_bookmaker_id':11,'cuota_capturada_en':'2026-12-22T17:00:00+00:00','enviada_en':'2026-12-22T17:01:00+00:00','probabilidad':68.5,'valor_esperado_pct':12.3,'estado':'PENDIENTE'}
        self.estado = {'predicciones':[self.pick]}
        self.cuotas = {'partidos':{'123':{'cuotas':{'Más de 2.5 goles':{'cuota':2.2,'estado':'confirmada','bookmaker_id':11,'confirmada_en':'2026-12-22T18:09:00+00:00'}}}}}

    def test_precio_y_variacion_sin_alterar_original(self):
        r = construir_seguimiento(self.estado,self.cuotas,ahora=self.ahora)['selecciones']['pick-1']
        self.assertEqual(r['cuota_original'],2.0)
        self.assertEqual(r['cuota_actual_confirmada'],2.2)
        self.assertEqual(r['variacion_vs_original_pct'],10.0)
        self.assertEqual(r['probabilidad_original'],68.5)
        self.assertEqual(r['ev_original_pct'],12.3)
        self.assertEqual(len(r['historial']),1)

    def test_no_duplica_snapshot_igual(self):
        primero=construir_seguimiento(self.estado,self.cuotas,ahora=self.ahora)
        segundo=construir_seguimiento(self.estado,self.cuotas,primero,ahora=self.ahora)
        self.assertEqual(len(segundo['selecciones']['pick-1']['historial']),1)

    def test_no_duplica_si_solo_cambia_hora_de_confirmacion(self):
        primero=construir_seguimiento(self.estado,self.cuotas,ahora=self.ahora)
        refrescada={'partidos':{'123':{'cuotas':{'Más de 2.5 goles':{'cuota':2.2,'estado':'confirmada','bookmaker_id':11,'confirmada_en':'2026-12-22T18:20:00+00:00'}}}}}
        segundo=construir_seguimiento(self.estado,refrescada,primero,ahora='2026-12-22T18:21:00+00:00')
        self.assertEqual(len(segundo['selecciones']['pick-1']['historial']),1)
        self.assertEqual(segundo['selecciones']['pick-1']['cuota_actual_confirmada_en'],'2026-12-22T18:20:00+00:00')

    def test_registra_cambio_de_precio(self):
        primero=construir_seguimiento(self.estado,self.cuotas,ahora=self.ahora)
        nuevas={'partidos':{'123':{'cuotas':{'Más de 2.5 goles':{'cuota':1.9,'estado':'confirmada','bookmaker_id':11,'confirmada_en':'2026-12-22T18:15:00+00:00'}}}}}
        r=construir_seguimiento(self.estado,nuevas,primero,ahora='2026-12-22T18:16:00+00:00')['selecciones']['pick-1']
        self.assertEqual(len(r['historial']),2)
        self.assertEqual(r['cuota_original'],2.0)
        self.assertEqual(r['cuota_actual_confirmada'],1.9)
        self.assertEqual(r['variacion_vs_original_pct'],-5.0)

    def test_caducada_no_se_muestra_confirmada(self):
        datos={'partidos':{'123':{'cuotas':{'Más de 2.5 goles':{'cuota':2.2,'estado':'caducada','bookmaker_id':11,'confirmada_en':'2026-12-22T18:09:00+00:00'}}}}}
        r=construir_seguimiento(self.estado,datos,ahora=self.ahora)['selecciones']['pick-1']
        self.assertEqual(r['estado_actual'],'caducada')
        self.assertIsNone(r['cuota_actual_confirmada'])

    def test_ignora_otras_casas(self):
        self.pick['cuota_casa']='Bet365'
        self.assertEqual(construir_seguimiento(self.estado,self.cuotas,ahora=self.ahora)['selecciones'],{})

if __name__ == '__main__':
    unittest.main()
