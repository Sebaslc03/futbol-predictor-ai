import unittest
from pathlib import Path


class DashboardLiquidacionRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")

    def test_over_under_regex_uses_real_digit_and_whitespace_classes(self):
        self.assertIn(r"match(/(?:mas de|over)\s*(\d+(?:[.,]\d+)?)/)", self.html)
        self.assertIn(r"match(/(?:menos de|under)\s*(\d+(?:[.,]\d+)?)/)", self.html)
        self.assertNotIn(r"match(/(?:mas de|over)\\s*", self.html)
        self.assertNotIn(r"match(/(?:menos de|under)\\s*", self.html)

    def test_double_chance_markets_are_settled_from_final_score(self):
        self.assertIn('if(/doble oportunidad 1x|double chance 1x/.test(mercado))return local>=visitante?', self.html)
        self.assertIn('if(/doble oportunidad x2|double chance x2/.test(mercado))return visitante>=local?', self.html)
        self.assertIn('if(/doble oportunidad 12|double chance 12/.test(mercado))return local!==visitante?', self.html)

    def test_stale_live_feed_is_not_labelled_as_confirmed_live(self):
        self.assertIn('tipo==="desactualizados"', self.html)
        self.assertIn("ESTADO DESACTUALIZADO · ESPERANDO CONFIRMACIÓN", self.html)

    def test_archived_cards_do_not_inherit_unverified_telegram_flags(self):
        self.assertIn("_seguimientoTelegram:Boolean(actual._seguimientoTelegram)", self.html)
        self.assertIn("_seguimientoTelegram:false", self.html)
        self.assertIn("_auditoriaMotor:false", self.html)

    def test_archived_live_state_requires_a_current_feed(self):
        self.assertIn("_estadoFeedNoConfirmado:estadoVivoAnterior||Boolean(guardada?._enVivo)", self.html)
        self.assertIn('o._estadoFeedNoConfirmado?"desactualizados":tipoEstado(codigo,fixture.date)', self.html)


    def test_unpriced_pending_opportunities_are_hidden_from_main_panel(self):
        start = self.html.index("const auxiliaresPlegados=")
        end = self.html.index(";\n  if(!totalTarjetas)", start)
        panel = self.html[start:end]
        self.assertNotIn("Oportunidades sin cuota válida ·", panel)
        self.assertIn("Oportunidades confirmadas ·", panel)
        self.assertIn("bloqueOportunidadesConfirmadas", panel)

    def test_active_cards_exclude_old_archives_and_keep_them_only_for_history(self):
        self.assertIn("No rehidratar el archivo local en el panel activo", self.html)
        self.assertNotIn("[...tarjetasArchivadasLocales,...tarjetasTelegramOficiales", self.html)

    def test_active_cards_are_limited_to_live_or_next_72_hours(self):
        self.assertIn('fechaActual<=ahora+72*60*60*1000', self.html)
        self.assertIn('fechaActiva<=ahora+72*60*60*1000', self.html)

    def test_combo_cards_require_three_distinct_fixtures(self):
        self.assertIn("items.length===3&&fixtures.size===3", self.html)
        self.assertIn("combosActivos.has(String(id))", self.html)

    def test_standalone_selections_are_not_rendered_as_combo_cards(self):
        self.assertIn("const entradasTarjetas=tarjetasCombos", self.html)
        self.assertIn("No hay combos activos para mostrar", self.html)

    def test_finished_results_are_not_added_to_active_audit_cards(self):
        self.assertIn("if(enVivo){", self.html)
        self.assertIn('if(tipo==="finalizados"||tipo==="desactualizados")return false;', self.html)


if __name__ == "__main__":
    unittest.main()
