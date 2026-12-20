import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.marketplace_algorithm import avaliar_marketplace


class MarketplaceAlgorithmTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._history = Path(self._tmpdir) / "marketplace_algorithm_history.json"
        self._patch = patch("core.marketplace_algorithm.HISTORY_FILE", self._history)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_marketplace_nao_configurado_vira_inativo_sem_alerta(self):
        out = avaliar_marketplace(
            "market_x_test",
            {"configurado": False, "pendencias": 0, "claims_rate": 0.0, "dias_sem_acesso": 0},
        )
        self.assertEqual(out["score"], 0)
        self.assertEqual(out["status"], "inativo")
        self.assertFalse(self._history.exists())  # não polui histórico

    def test_marketplace_api_falha_nao_vira_critico_score_zero(self):
        out = avaliar_marketplace(
            "magalu_api_fail",
            {
                "configurado": True,
                "api_ok": False,
                "pendencias": 0,
                "claims_rate": 0.0,
                "dias_sem_acesso": 0,
            },
        )
        self.assertGreater(out["score"], 0)
        self.assertEqual(out["status"], "atencao")

    def test_marketplace_saudavel(self):
        out = avaliar_marketplace(
            "market_ok_test",
            {"configurado": True, "pendencias": 1, "claims_rate": 0.0, "dias_sem_acesso": 0},
        )
        self.assertGreaterEqual(out["score"], 80)
        self.assertEqual(out["status"], "saudavel")

    def test_marketplace_atencao_com_pendencias(self):
        out = avaliar_marketplace(
            "market_mid_test",
            {"configurado": True, "pendencias": 20, "claims_rate": 0.0, "dias_sem_acesso": 3},
        )
        self.assertTrue(60 <= out["score"] < 80)
        self.assertEqual(out["status"], "atencao")

    def test_detecta_variacao_de_5_porcento(self):
        nome = f"market_var_{uuid4().hex[:8]}"
        avaliar_marketplace(
            nome,
            {"configurado": True, "pendencias": 10, "claims_rate": 0.01, "dias_sem_acesso": 0},
        )
        out = avaliar_marketplace(
            nome,
            {"configurado": True, "pendencias": 11, "claims_rate": 0.0106, "dias_sem_acesso": 0},
        )
        variacoes = out.get("variacoes_relevantes", [])
        self.assertTrue(any(v["metrica"] == "pendencias" and abs(v["variacao_pct"]) >= 5 for v in variacoes))

    def test_ml_listagem_403_nao_fica_score_100(self):
        out = avaliar_marketplace(
            "mercadolivre",
            {
                "configurado": True,
                "api_ok": True,
                "pendencias": 0,
                "claims_rate": 0.0,
                "claims_conhecido": True,
                "catalogo_ok": False,
                "catalogo_motivo": "search_http_403",
                "dias_sem_acesso": 0,
            },
        )
        self.assertLess(out["score"], 80)
        self.assertEqual(out["status"], "atencao")
        self.assertTrue(any("listar os anúncios" in p for p in out["penalidades"]))
        self.assertFalse(any("Queda de performance: reduzir preço" in a for a in out["acoes_recomendadas"]))
        self.assertTrue(any("PolicyAgent" in a or "items/search" in a for a in out["acoes_recomendadas"]))

    def test_queda_score_por_403_nao_pede_corte_de_preco(self):
        avaliar_marketplace(
            "mercadolivre",
            {
                "configurado": True,
                "api_ok": True,
                "pendencias": 0,
                "claims_rate": 0.0,
                "claims_conhecido": True,
                "catalogo_ok": True,
                "dias_sem_acesso": 0,
            },
        )
        out = avaliar_marketplace(
            "mercadolivre",
            {
                "configurado": True,
                "api_ok": True,
                "pendencias": 0,
                "claims_rate": 0.0,
                "claims_conhecido": True,
                "catalogo_ok": False,
                "catalogo_motivo": "search_http_403",
                "dias_sem_acesso": 0,
            },
        )
        self.assertFalse(any("Queda de performance: reduzir preço" in a for a in out["acoes_recomendadas"]))
        self.assertTrue(any("não reduzir preço" in a or "listagem" in a.lower() for a in out["acoes_recomendadas"]))

    def test_magalu_chat_falho_nao_fica_saudavel(self):
        out = avaliar_marketplace(
            "magalu",
            {
                "configurado": True,
                "api_ok": True,
                "chat_ok": False,
                "pendencias": 0,
                "claims_rate": None,
                "claims_conhecido": False,
                "conta_id": "seller-1",
                "dias_sem_acesso": 0,
            },
        )
        self.assertLess(out["score"], 80)
        self.assertEqual(out["status"], "atencao")

    def test_segunda_avaliacao_com_claims_none_nao_quebra(self):
        metrics = {
            "configurado": True,
            "api_ok": True,
            "pendencias": 4,
            "claims_rate": None,
            "claims_conhecido": False,
            "dias_sem_acesso": 0,
        }
        avaliar_marketplace("shopee", metrics)
        out = avaliar_marketplace("shopee", {**metrics, "pendencias": 5})
        self.assertIn(out["status"], {"saudavel", "atencao", "critico"})
        self.assertFalse(any(v.get("metrica") == "claims_rate" for v in out.get("variacoes_relevantes", [])))


if __name__ == "__main__":
    unittest.main()
