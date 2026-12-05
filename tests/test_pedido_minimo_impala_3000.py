"""Leitura do pedido mínimo Impala de R$ 3.000."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PEDIDO = ROOT / "catalogo" / "pedido_minimo_impala_3000.json"
PRODUTOS = ROOT / "catalogo" / "produtos.json"
DOUTRINA = ROOT / "catalogo" / "doutrina_guerra_impala.json"


class TestPedidoMinimoImpala3000(unittest.TestCase):
    def setUp(self):
        self.pedido = json.loads(PEDIDO.read_text(encoding="utf-8"))
        self.produtos = {
            p["sku"]: p
            for p in json.loads(PRODUTOS.read_text(encoding="utf-8"))
            if isinstance(p, dict) and p.get("sku")
        }
        self.doutrina = json.loads(DOUTRINA.read_text(encoding="utf-8"))

    def test_pedido_fecha_174_caixas_e_o_valor(self):
        linhas = self.pedido["linhas"]
        self.assertEqual(self.pedido["caixas"], 174)
        self.assertEqual(self.pedido["preco_cx6"], 17.22)
        self.assertEqual([linha["sku"] for linha in linhas], ["IMP-MIMO-003", "IMP-PERL-004"])
        self.assertEqual(sum(linha["caixas"] for linha in linhas), 174)
        self.assertEqual(round(sum(linha["valor"] for linha in linhas), 2), 2996.28)
        self.assertEqual(self.pedido["valor_pedido"], 2996.28)
        for linha in linhas:
            self.assertEqual(linha["quantidade_visivel"], 30)
            self.assertEqual(
                round(linha["caixas"] * self.pedido["preco_cx6"], 2),
                linha["valor"],
            )

    def test_precos_ficam_no_piso_e_iguais_ao_catalogo(self):
        por_sku = {linha["sku"]: linha for linha in self.pedido["linhas"]}
        self.assertGreaterEqual(por_sku["IMP-MIMO-003"]["preco"], 41.99)
        self.assertGreaterEqual(por_sku["IMP-MIMO-003"]["preco"], por_sku["IMP-MIMO-003"]["piso"])
        self.assertGreaterEqual(por_sku["IMP-PERL-004"]["preco"], 39.15)
        self.assertGreaterEqual(por_sku["IMP-PERL-004"]["preco"], por_sku["IMP-PERL-004"]["piso"])
        self.assertEqual(self.produtos["IMP-MIMO-003"]["preco"], 44.9)
        self.assertEqual(self.produtos["IMP-PERL-004"]["preco"], 39.9)
        self.assertEqual(self.produtos["IMP-MIMO-003"]["frete_estimado"], 9.0)
        self.assertEqual(self.produtos["IMP-PERL-004"]["frete_estimado"], 11.0)
        self.assertEqual(self.produtos["IMP-MIMO-003"]["custo_total"], 28.13)
        self.assertEqual(self.produtos["IMP-PERL-004"]["custo_total"], 26.23)

    def test_catalogo_separa_comprado_de_visivel_e_nao_finge_estoque(self):
        mimo = self.produtos["IMP-MIMO-003"]["pedido_minimo"]
        perl = self.produtos["IMP-PERL-004"]["pedido_minimo"]
        self.assertEqual(mimo["quantidade_comprada"], 36)
        self.assertEqual(perl["quantidade_comprada"], 234)
        self.assertEqual(mimo["quantidade_visivel"], 30)
        self.assertEqual(perl["quantidade_visivel"], 30)
        for sku in ("IMP-MIMO-003", "IMP-PERL-004"):
            produto = self.produtos[sku]
            self.assertEqual(produto["estoque_total"], 0)
            ml = produto["canais"]["mercadolivre"]
            self.assertEqual(ml["estoque"], 0)
            self.assertEqual(ml["item_id"], "MLB_PREENCHER")

    def test_doutrina_sobe_os_dois_no_mesmo_dia_sem_apagar_gatilhos(self):
        self.assertEqual(self.doutrina["piso_margem_pct"], 15)
        self.assertEqual(self.doutrina["taxa_ml"], 0.18)
        gatilhos = self.doutrina["gatilhos"]
        self.assertEqual(gatilhos["estoque_ideal"], 60)
        self.assertEqual(gatilhos["meta_estoque_no_ar"], 30)
        self.assertEqual(gatilhos["estoque_validacao_papel"], "nao_e_meta_da_ruptura")
        self.assertEqual(gatilhos["reviews_ads"], 20)
        self.assertEqual(gatilhos["nota_ads"], 4.8)
        self.assertEqual(gatilhos["acos_max"], 0.2)
        fase0 = self.doutrina["fases"][0]["fazer"]
        fase1 = self.doutrina["fases"][1]["fazer"]
        self.assertIn("Publicar MIMO", fase0)
        self.assertIn("mesmo dia", fase0)
        self.assertIn("mesmo dia", fase1)
        self.assertIn("30", fase0)
        self.assertIn("30", fase1)
        self.assertIn("depósito", fase1.casefold())
        gates = self.pedido["gates_ruptura"]
        self.assertEqual(gates["avaliacoes"], 20)
        self.assertEqual(gates["nota"], 4.8)
        self.assertEqual(gates["estoque"], 30)
        self.assertEqual(gates["acos_max"], 0.2)
        self.assertEqual(gates["claims"], "< 2")
        self.assertEqual(gates["skus_estoque"], ["IMP-MIMO-003", "IMP-PERL-004"])

    def test_pendencias_sem_numero_inventado(self):
        pendencias = self.pedido["pendencias"]
        for campo in (
            "frete_cotado",
            "aliquota_simples",
            "prazo_pagamento",
            "sold_quantity_ao_vivo",
        ):
            self.assertIsNone(pendencias[campo])
        self.assertIn("Ju Paes", self.pedido["nao_compra"])
        self.assertIn("aba Mundial", self.pedido["nao_compra"])
        self.assertEqual(self.pedido["ads"]["gasto_ate_gate"], 0)
