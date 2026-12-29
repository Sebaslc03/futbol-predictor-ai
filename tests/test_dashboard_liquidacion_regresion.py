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


if __name__ == "__main__":
    unittest.main()
