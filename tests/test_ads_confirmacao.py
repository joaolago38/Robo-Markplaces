"""
tests/test_ads_confirmacao.py
Testa o fluxo de confirmação antes de acionar ads.
"""
import unittest
from datetime import datetime
from unittest.mock import patch

from agentes.ml.agente_ads_gatilho import avaliar_momento_ads


class _RelogioJunho:
    """Junho fica fora do pico Out-Dez, então a decisão não vira 'escalar'."""

    @staticmethod
    def now(*_args, **_kwargs):
        return datetime(2026, 6, 15)


def _patches_contrato():
    return (
        patch(
            "integracoes.ml.contrato_impulso_ml.ads_pode_ligar",
            return_value=(True, "teste"),
        ),
        patch(
            "integracoes.ml.contrato_impulso_ml.montar_contrato",
            return_value={"ok": True, "skus_liberados": ["IMP-MIMO-003"]},
        ),
    )


@patch("agentes.ml.agente_ads_gatilho.datetime", _RelogioJunho)
class TestAdsConfirmacao(unittest.TestCase):
    def setUp(self):
        # Fora de out–dez a decisão com 25 avaliações é "ligar".
        # Em outubro–dezembro o mesmo caso vira "escalar" e estes testes mudam de sentido.
        self._dt = patch("agentes.ml.agente_ads_gatilho.datetime")
        mock_dt = self._dt.start()
        mock_dt.now.return_value = datetime(2026, 3, 15)

    def tearDown(self):
        self._dt.stop()

    @patch("agentes.ml.agente_ads_gatilho.probe_escrita_product_ads", return_value={"ok": True, "codigo": "ok"})
    @patch("agentes.ml.agente_ads_gatilho.perguntar_gestor_e_aguardar", return_value=True)
    @patch("agentes.ml.agente_ads_gatilho.alertar_gestor")
    @patch("integracoes.ml.contrato_impulso_ml.montar_contrato", return_value={"ok": True, "skus_liberados": ["IMP-MIMO-003"]})
    @patch("integracoes.ml.contrato_impulso_ml.ads_pode_ligar", return_value=(True, "teste"))
    def test_ligar_ads_gestor_aprova(self, *_):
        """Gestor aprova: decisão deve permanecer 'ligar' e confirmado_gestor=True"""
        resultado = avaliar_momento_ads(avaliacoes=25, nota_media=4.9)
        self.assertEqual(resultado["decisao"], "ligar")
        self.assertTrue(resultado["confirmado_gestor"])

    @patch("agentes.ml.agente_ads_gatilho.probe_escrita_product_ads", return_value={"ok": True, "codigo": "ok"})
    @patch("agentes.ml.agente_ads_gatilho.perguntar_gestor_e_aguardar", return_value=False)
    @patch("agentes.ml.agente_ads_gatilho.alertar_gestor")
    @patch("integracoes.ml.contrato_impulso_ml.montar_contrato", return_value={"ok": True, "skus_liberados": ["IMP-MIMO-003"]})
    @patch("integracoes.ml.contrato_impulso_ml.ads_pode_ligar", return_value=(True, "teste"))
    def test_ligar_ads_gestor_recusa(self, *_):
        """Gestor recusa: decisão deve virar 'aguardar' e confirmado_gestor=False"""
        resultado = avaliar_momento_ads(avaliacoes=25, nota_media=4.9)
        self.assertEqual(resultado["decisao"], "aguardar")
        self.assertFalse(resultado["confirmado_gestor"])

    @patch("agentes.ml.agente_ads_gatilho.probe_escrita_product_ads", return_value={"ok": True, "codigo": "ok"})
    @patch("agentes.ml.agente_ads_gatilho.campanhas_acos_acima_limite", return_value=[{"id": "C1"}])
    @patch("agentes.ml.agente_ads_gatilho.aplicar_decisao_campanhas", return_value=[{"ok": True}])
    @patch("agentes.ml.agente_ads_gatilho.perguntar_gestor_e_aguardar")
    @patch("agentes.ml.agente_ads_gatilho.alertar_gestor")
    @patch("integracoes.ml.contrato_impulso_ml.montar_contrato", return_value={"ok": True, "skus_liberados": ["IMP-MIMO-003"]})
    @patch("integracoes.ml.contrato_impulso_ml.ads_pode_ligar", return_value=(True, "teste"))
    def test_pausar_ads_automatico_sem_telegram(self, mock_ads, mock_montar, mock_alerta, mock_pergunta, mock_api, *_):
        """ACOS alto: pausa sozinha, sem perguntar ao gestor."""
        resultado = avaliar_momento_ads(avaliacoes=30, nota_media=4.9, acos_atual=0.30)
        self.assertEqual(resultado["decisao"], "pausar")
        self.assertTrue(resultado["confirmado_gestor"])
        self.assertTrue(resultado.get("auto_pausar_acos"))
        mock_pergunta.assert_not_called()
        mock_api.assert_called_once()
        kwargs = mock_api.call_args.kwargs
        self.assertEqual(kwargs.get("campaign_ids"), ["C1"])

    @patch("agentes.ml.agente_ads_gatilho.perguntar_gestor_e_aguardar")
    def test_aguardar_nao_pergunta(self, mock_pergunta):
        """Quando avaliações insuficientes, não deve perguntar ao gestor"""
        resultado = avaliar_momento_ads(avaliacoes=5, nota_media=4.9)
        self.assertEqual(resultado["decisao"], "aguardar")
        mock_pergunta.assert_not_called()

    @patch("agentes.ml.agente_ads_gatilho.probe_escrita_product_ads", return_value={"ok": False, "codigo": "http_401", "erro": "HTTP 401"})
    @patch("agentes.ml.agente_ads_gatilho.perguntar_gestor_e_aguardar")
    @patch("agentes.ml.agente_ads_gatilho.alertar_gestor")
    @patch("integracoes.ml.contrato_impulso_ml.montar_contrato", return_value={"ok": True, "skus_liberados": ["IMP-PERL-004"]})
    @patch("integracoes.ml.contrato_impulso_ml.ads_pode_ligar", return_value=(True, "teste"))
    def test_probe_401_nao_pergunta_gestor(self, mock_ads, mock_montar, mock_alerta, mock_pergunta, *_):
        resultado = avaliar_momento_ads(avaliacoes=25, nota_media=4.9)
        self.assertEqual(resultado["decisao"], "aguardar")
        mock_pergunta.assert_not_called()
        mock_alerta.assert_called()

    @patch("agentes.ml.agente_ads_gatilho.probe_escrita_product_ads", return_value={"ok": False, "codigo": "http_404", "erro": "Product Ads indisponível (HTTP 404)"})
    @patch("agentes.ml.agente_ads_gatilho.perguntar_gestor_e_aguardar")
    @patch("agentes.ml.agente_ads_gatilho.alertar_gestor")
    @patch("integracoes.ml.contrato_impulso_ml.montar_contrato", return_value={"ok": True, "skus_liberados": ["IMP-PERL-004"]})
    @patch("integracoes.ml.contrato_impulso_ml.ads_pode_ligar", return_value=(True, "teste"))
    def test_probe_404_nao_pergunta_gestor(self, mock_ads, mock_montar, mock_alerta, mock_pergunta, *_):
        resultado = avaliar_momento_ads(avaliacoes=25, nota_media=4.9)
        self.assertEqual(resultado["decisao"], "aguardar")
        mock_pergunta.assert_not_called()
        mock_alerta.assert_called()
        msg = mock_alerta.call_args[0][0]
        self.assertIn("404", msg)
        self.assertIn("Não peço aprovação", msg)


if __name__ == "__main__":
    unittest.main()
