"""
tests/test_ml_client.py — ML01–ML13
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from integracoes.ml import ml_client


def _mock_resp(body: dict) -> MagicMock:
    r = MagicMock()
    r.status_code = 200
    r.raise_for_status = MagicMock()
    r.json.return_value = body
    return r


class TestMlClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._patch = patch.multiple(
            ml_client,
            ML_ACCESS_TOKEN="tok",
            ML_SELLER_ID="111",
        )
        cls._patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._patch.stop()

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML01_listar_perguntas_sucesso(self, _mock_en, mock_request):
        mock_request.return_value = _mock_resp({"questions": [{"id": "q1", "text": "Tem frete?"}]})
        out = ml_client.listar_perguntas_nao_respondidas()
        self.assertEqual(out, [{"id": "q1", "text": "Tem frete?"}])

    @patch.object(ml_client, "_enabled", return_value=False)
    def test_ML02_listar_perguntas_nao_configurado(self, *_patches):
        self.assertEqual(ml_client.listar_perguntas_nao_respondidas(), [])

    @patch.object(ml_client, "_request_ml", side_effect=Exception("boom"))
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML03_listar_perguntas_excecao(self, *_patches):
        self.assertEqual(ml_client.listar_perguntas_nao_respondidas(), [])

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML04_responder_pergunta_sucesso(self, _mock_en, mock_request):
        mock_request.return_value = _mock_resp({})
        self.assertTrue(ml_client.responder_pergunta("q1", "Sim, temos!"))

    @patch.object(ml_client, "_request_ml", side_effect=Exception("boom"))
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML05_responder_pergunta_excecao(self, *_patches):
        self.assertFalse(ml_client.responder_pergunta("q1", "texto"))

    @patch.object(ml_client, "_enabled", return_value=False)
    def test_ML06_responder_pergunta_nao_configurado(self, *_patches):
        self.assertFalse(ml_client.responder_pergunta("q1", "texto"))

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML07_buscar_reputacao(self, _mock_en, mock_request):
        mock_request.return_value = _mock_resp({"seller_reputation": {"level_id": "5_green"}})
        rep = ml_client.buscar_reputacao_vendedor()
        self.assertEqual(rep.get("level_id"), "5_green")

    @patch.object(ml_client, "_request_ml", side_effect=Exception("boom"))
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML08_buscar_reputacao_excecao(self, *_patches):
        self.assertEqual(ml_client.buscar_reputacao_vendedor(), {})

    @patch.object(ml_client, "listar_meus_anuncios", return_value=[])
    @patch.object(ml_client, "ultima_listagem_anuncios", return_value={"ok": False, "motivo": "search_http_403"})
    @patch.object(ml_client, "dias_sem_acesso", return_value=0)
    @patch.object(ml_client, "registrar_acesso")
    @patch.object(ml_client, "_listar_perguntas_nao_respondidas_detalhado", return_value=([], True))
    @patch.object(ml_client, "buscar_reputacao_vendedor", return_value={})
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML09_obter_saude_conta(self, *_patches):
        saude = ml_client.obter_saude_conta()
        self.assertIn("configurado", saude)
        self.assertTrue(saude["configurado"])
        self.assertFalse(saude["catalogo_ok"])
        self.assertEqual(saude["catalogo_motivo"], "search_http_403")
        self.assertFalse(saude["claims_conhecido"])

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML10_atualizar_preco_sucesso(self, _mock_en, mock_request):
        mock_request.return_value = _mock_resp({})
        self.assertTrue(ml_client.atualizar_preco_item("MLB123", 59.90))

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML11_atualizar_estoque_sucesso(self, _mock_en, mock_request):
        mock_request.return_value = _mock_resp({})
        self.assertTrue(ml_client.atualizar_estoque_item("MLB123", 50))

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML12_listar_pedidos(self, _mock_en, mock_request):
        mock_request.return_value = _mock_resp({"results": [{"id": "1", "status": "paid"}]})
        pedidos = ml_client.listar_pedidos()
        self.assertGreaterEqual(len(pedidos), 1)

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML13_buscar_menor_preco_concorrente_float(self, _mock_en, mock_request):
        item_body = {"catalog_product_id": "CAT1"}
        concorrentes = {
            "results": [
                {"seller_id": 999, "price": 45.90},
                {"seller_id": 888, "price": 50.0},
            ]
        }
        mock_request.side_effect = [
            _mock_resp(item_body),
            _mock_resp(concorrentes),
        ]
        preco = ml_client.buscar_menor_preco_concorrente("MLB123")
        self.assertIsInstance(preco, float)

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML13b_buscar_detalhes_concorrentes(self, _mock_en, mock_request):
        item_body = {"catalog_product_id": "CAT1"}
        concorrentes = {
            "results": [
                {
                    "id": "MLB999",
                    "seller_id": 999,
                    "title": "Kit Concorrente",
                    "price": 45.90,
                    "condition": "new",
                    "sold_quantity": 12,
                    "shipping": {"free_shipping": True},
                },
            ]
        }
        mock_request.side_effect = [
            _mock_resp(item_body),
            _mock_resp(concorrentes),
        ]
        detalhes = ml_client.buscar_detalhes_concorrentes("MLB123", limite=5)
        self.assertEqual(len(detalhes), 1)
        self.assertEqual(detalhes[0]["titulo"], "Kit Concorrente")
        self.assertTrue(detalhes[0]["frete_gratis"])
        self.assertEqual(detalhes[0]["quantidade_vendida"], 12)

    def setUp(self):
        ml_client._cache_concorrentes.clear()
        ml_client._cache_item_tipo.clear()

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_cache_concorrentes_reutiliza_entre_detalhes_e_menor_preco(self, _mock_en, mock_request):
        item_body = {"catalog_product_id": "CAT1"}
        concorrentes = {
            "results": [
                {
                    "id": "MLB999",
                    "seller_id": 999,
                    "title": "Kit Concorrente",
                    "price": 45.90,
                    "condition": "new",
                    "sold_quantity": 12,
                    "shipping": {"free_shipping": True},
                },
            ]
        }
        mock_request.side_effect = [
            _mock_resp(item_body),
            _mock_resp(concorrentes),
        ]
        ml_client.buscar_detalhes_concorrentes("MLB123", limite=5)
        ml_client.buscar_menor_preco_concorrente("MLB123")
        self.assertEqual(mock_request.call_count, 2)

    @patch.object(ml_client, "time")
    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_cache_concorrentes_expira_apos_ttl(self, _mock_en, mock_request, mock_time):
        item_body = {"catalog_product_id": "CAT1"}
        concorrentes = {
            "results": [
                {"seller_id": 999, "price": 45.90},
            ]
        }
        mock_request.side_effect = [
            _mock_resp(item_body),
            _mock_resp(concorrentes),
        ]
        mock_time.monotonic.return_value = 100.0
        ml_client._cache_concorrentes["MLB123"] = (0.0, [{"seller_id": 999, "price": 45.90}])
        ml_client.buscar_menor_preco_concorrente("MLB123")
        self.assertEqual(mock_request.call_count, 2)


class TestMlAnuncioStatus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._patch = patch.multiple(ml_client, ML_ACCESS_TOKEN="tok", ML_SELLER_ID="111")
        cls._patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._patch.stop()

    def test_ML14_pausar_dry_run(self):
        out = ml_client.pausar_anuncio("MLB1", dry_run=True)
        self.assertTrue(out["ok"])
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["status"], "paused")

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML15_pausar_confirmado(self, _en, mock_req):
        mock_req.return_value = _mock_resp({"status": "paused"})
        out = ml_client.pausar_anuncio("MLB1", dry_run=False, confirmar=True)
        self.assertTrue(out["ok"])
        self.assertFalse(out["dry_run"])
        mock_req.assert_called_once()

    def test_ML16_sem_confirmar_bloqueia(self):
        out = ml_client.encerrar_anuncio("MLB1", dry_run=False, confirmar=False)
        self.assertFalse(out["ok"])
        self.assertIn("confirmar", out["erro"])

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML17_encerrar_confirmado(self, _en, mock_req):
        mock_req.return_value = _mock_resp({"status": "closed"})
        out = ml_client.encerrar_anuncio("MLB1", dry_run=False, confirmar=True)
        self.assertTrue(out["ok"])
        self.assertEqual(out["status"], "closed")

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML18_obter_status(self, _en, mock_req):
        mock_req.return_value = _mock_resp({"status": "active", "title": "Esmalte"})
        out = ml_client.obter_status_anuncio("MLB1")
        self.assertTrue(out["ok"])
        self.assertEqual(out["status"], "active")

    @patch.object(ml_client, "get_token_ml", return_value="novo_tok")
    @patch.object(ml_client, "request")
    def test_ML19_request_ml_retry_401(self, mock_request, _gt):
        r401 = MagicMock()
        r401.status_code = 401
        r200 = MagicMock()
        r200.status_code = 200
        mock_request.side_effect = [r401, r200]
        out = ml_client._request_ml("GET", f"{ml_client.BASE}/items/MLB1")
        self.assertEqual(out.status_code, 200)
        self.assertEqual(mock_request.call_count, 2)

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML20_funcoes_autenticadas_usam_request_ml(self, _en, mock_req):
        mock_req.return_value = _mock_resp({})
        ml_client.atualizar_preco_item("MLB1", 9.9)
        ml_client.atualizar_estoque_item("MLB1", 5)
        mock_req.return_value = _mock_resp({"results": []})
        ml_client.listar_pedidos(dias=1)
        mock_req.side_effect = [
            _mock_resp({"title": "Kit", "status": "active", "price": 10, "available_quantity": 1}),
            _mock_resp({"total_visits": 1}),
            _mock_resp({"total_visits": 2}),
        ]
        ml_client.buscar_metricas_item("MLB1")
        self.assertGreaterEqual(mock_req.call_count, 5)

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML20b_visitas_sem_item_publico(self, _en, mock_req):
        """Rivais: /items 403, mas /visits pode responder."""
        r403 = MagicMock()
        r403.status_code = 403
        r403.raise_for_status.side_effect = Exception("403")
        r403.json.return_value = {"message": "forbidden"}
        r_vis = _mock_resp({"total_visits": 158})
        mock_req.side_effect = [r403, r_vis, r_vis]
        out = ml_client.buscar_metricas_item("MLB7196424420")
        self.assertEqual(out.get("visitas_7d"), 158)
        self.assertEqual(out.get("visitas_30d"), 158)
        self.assertEqual(out.get("item_id"), "MLB7196424420")

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML20c_buscar_visitas_item(self, _en, mock_req):
        mock_req.side_effect = [
            _mock_resp({"total_visits": 10}),
            _mock_resp({"total_visits": 40}),
        ]
        out = ml_client.buscar_visitas_item("MLB1")
        self.assertTrue(out.get("disponivel"))
        self.assertEqual(out.get("visitas_7d"), 10)
        self.assertEqual(out.get("visitas_30d"), 40)

    @patch("integracoes.ml.ml_client.request")
    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML20d_visitas_403_tenta_sem_token(self, _en, mock_auth, mock_pub):
        negado = MagicMock()
        negado.status_code = 403
        negado.raise_for_status.side_effect = Exception("403")
        mock_auth.return_value = negado
        mock_pub.side_effect = [
            _mock_resp({"total_visits": 3}),
            _mock_resp({"total_visits": 9}),
        ]
        out = ml_client.buscar_visitas_item("MLB9")
        self.assertTrue(out.get("disponivel"))
        self.assertEqual(out.get("visitas_7d"), 3)
        self.assertEqual(out.get("visitas_30d"), 9)
        self.assertEqual(mock_pub.call_count, 2)

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML21_atualizar_preco_bloqueado_kill_switch(self, _en, mock_req):
        with patch("core.guardrails.bloqueio_escrita_global", return_value={"ok": False, "erro": "ROBO_PAUSAR_ESCRITA"}):
            self.assertFalse(ml_client.atualizar_preco_item("MLB1", 10.0))
        mock_req.assert_not_called()

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML22_buscar_descricao_sucesso(self, _en, mock_req):
        mock_req.return_value = _mock_resp({"plain_text": "Descrição do kit Impala"})
        self.assertEqual(ml_client.buscar_descricao_item("MLB1"), "Descrição do kit Impala")

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML23_buscar_descricao_404(self, _en, mock_req):
        r = _mock_resp({})
        r.status_code = 404
        mock_req.return_value = r
        self.assertEqual(ml_client.buscar_descricao_item("MLB1"), "")

    @patch.object(ml_client, "_request_ml", side_effect=RuntimeError("rede"))
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML24_buscar_descricao_excecao(self, *_):
        self.assertEqual(ml_client.buscar_descricao_item("MLB1"), "")

    @patch.object(ml_client, "_enabled", return_value=False)
    def test_ML25_buscar_descricao_nao_configurado(self, *_):
        self.assertEqual(ml_client.buscar_descricao_item("MLB1"), "")

    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML26_buscar_descricao_item_id_vazio(self, *_):
        self.assertEqual(ml_client.buscar_descricao_item(""), "")
        self.assertEqual(ml_client.buscar_descricao_item("   "), "")

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML27_buscar_descricao_sem_plain_text(self, _en, mock_req):
        mock_req.return_value = _mock_resp({"plain_text": None})
        self.assertEqual(ml_client.buscar_descricao_item("MLB1"), "")

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML28_buscar_descricao_chama_endpoint_correto(self, _en, mock_req):
        mock_req.return_value = _mock_resp({"plain_text": "ok"})
        ml_client.buscar_descricao_item("MLB99")
        mock_req.assert_called_once_with(
            "GET",
            f"{ml_client.BASE}/items/MLB99/description",
            timeout=20,
        )

    @patch.object(ml_client, "_request_ml", side_effect=Exception("404 Client Error: Not Found"))
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML29_leitura_item_404_nao_e_error(self, _en, _req):
        with self.assertLogs("ml_client", level="INFO") as cm:
            out = ml_client.buscar_menor_preco_concorrente("MLB404")
        self.assertEqual(out, 0.0)
        self.assertTrue(any("HTTP 404" in m for m in cm.output))
        self.assertFalse(any("ERROR" in m for m in cm.output))
        self.assertFalse(any("WARNING" in m for m in cm.output))

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML30_buscar_perfil_vendedor(self, _en, mock_req):
        mock_req.return_value = _mock_resp(
            {"id": 111, "nickname": "LOJA", "seller_reputation": {"level_id": "5_green"}, "points": 10}
        )
        out = ml_client.buscar_perfil_vendedor()
        self.assertEqual(out["nickname"], "LOJA")
        self.assertEqual(ml_client.buscar_reputacao_vendedor().get("level_id"), "5_green")

    @patch.object(ml_client, "_enabled", return_value=False)
    def test_ML31_buscar_perfil_nao_configurado(self, *_):
        self.assertEqual(ml_client.buscar_perfil_vendedor(), {})

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML32_buscar_performance_item(self, _en, mock_req):
        mock_req.return_value = _mock_resp(
            {
                "entity_id": "MLB1",
                "score": 50,
                "level": "Basic",
                "level_wording": "Básica",
                "status": "PENDING",
                "buckets": [
                    {
                        "variables": [
                            {
                                "rules": [
                                    {
                                        "key": "PICTURES",
                                        "status": "PENDING",
                                        "mode": "OPPORTUNITY",
                                        "wordings": {"label": "Adicionar fotos"},
                                    }
                                ]
                            }
                        ]
                    }
                ],
            }
        )
        out = ml_client.buscar_performance_item("MLB1")
        self.assertTrue(out.get("a_melhorar"))
        self.assertEqual(out.get("score"), 50.0)
        self.assertIn("Adicionar fotos", out["regras_pendentes"][0]["titulo"])

    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML33_buscar_performance_sem_id(self, *_):
        self.assertEqual(ml_client.buscar_performance_item(""), {})

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML33b_performance_400_suspenso_silencioso(self, _en, mock_req):
        r = MagicMock()
        r.status_code = 400
        r.text = (
            '{"message":"Entity not calculated: Suspended status is not supported",'
            '"error":"bad_request","status":400}'
        )
        r.json.return_value = {"message": "Entity not calculated: Suspended status is not supported"}
        mock_req.return_value = r
        with patch.object(ml_client.logger, "error") as mock_err:
            out = ml_client.buscar_performance_item("MLB999")
        self.assertEqual(out, {})
        mock_err.assert_not_called()

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML33c_performance_400_product_items_silencioso(self, _en, mock_req):
        r = MagicMock()
        r.status_code = 400
        r.text = (
            '{"message":"Entity not calculated: Product items are not supported",'
            '"error":"bad_request","status":400}'
        )
        mock_req.return_value = r
        with patch.object(ml_client.logger, "error") as mock_err:
            out = ml_client.buscar_performance_item("MLB888")
        self.assertEqual(out, {})
        mock_err.assert_not_called()

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML34_contar_envios_pendentes(self, _en, mock_req):
        mock_req.return_value = _mock_resp(
            {
                "results": [
                    {"shipping": {"status": "ready_to_ship"}},
                    {"shipping": {"status": "shipped"}},
                ]
            }
        )
        out = ml_client.contar_envios_pendentes()
        self.assertTrue(out["ok"])
        self.assertEqual(out["total"], 1)

    @patch.object(ml_client, "_enabled", return_value=False)
    def test_ML35_contar_envios_nao_configurado(self, *_):
        out = ml_client.contar_envios_pendentes()
        self.assertFalse(out["ok"])

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML36_contar_claims_abertos(self, _en, mock_req):
        mock_req.return_value = _mock_resp({"paging": {"total": 2}, "data": []})
        out = ml_client.contar_claims_abertos()
        self.assertTrue(out["ok"])
        self.assertEqual(out["total"], 2)

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_ML37_contar_claims_404(self, _en, mock_req):
        r = MagicMock()
        r.status_code = 404
        mock_req.return_value = r
        out = ml_client.contar_claims_abertos()
        self.assertFalse(out["ok"])
        self.assertEqual(out["motivo"], "claims_indisponivel")

    def test_item_id_norm_ignora_preencher(self):
        self.assertEqual(ml_client._item_id_ml_norm("MLB_PREENCHER"), "")
        self.assertEqual(ml_client._item_id_ml_norm("MLB-1234567"), "MLB1234567")

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_hidratar_itens_multiget(self, _en, mock_req):
        mock_req.return_value = _mock_resp(
            [
                {
                    "code": 200,
                    "body": {
                        "id": "MLB1234567",
                        "title": "Kit Impala",
                        "price": 44.9,
                        "sold_quantity": 3,
                        "seller_id": "99",
                        "permalink": "https://mlb/MLB1234567",
                    },
                },
                {"code": 403, "body": {"message": "forbidden"}},
            ]
        )
        out = ml_client.hidratar_itens(["MLB1234567", "MLB_PREENCHER", "MLB999888777"])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["item_id"], "MLB1234567")
        self.assertEqual(out[0]["preco"], 44.9)
        self.assertEqual(out[0]["fonte_busca"], "items_ids")
        params = mock_req.call_args.kwargs.get("params") or {}
        self.assertIn("MLB1234567", params.get("ids", ""))
        self.assertNotIn("PREENCHER", params.get("ids", ""))

    @patch.object(ml_client, "_enabled", return_value=True)
    def test_buscar_concorrentes_prioriza_item_ids(self, _en):
        with patch.object(
            ml_client,
            "hidratar_itens",
            return_value=[{"item_id": "MLB1234567", "preco": 40.0, "titulo": "X"}],
        ) as mock_hid:
            out = ml_client.buscar_concorrentes_por_termo(
                "kit esmalte",
                limite=5,
                item_ids=["MLB1234567"],
            )
        self.assertEqual(len(out), 1)
        mock_hid.assert_called_once()

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_listar_ids_vendedor_403(self, _en, mock_req):
        r = MagicMock()
        r.status_code = 403
        mock_req.return_value = r
        self.assertEqual(ml_client.listar_ids_anuncios_vendedor("1666381510"), [])

    @patch.object(ml_client, "_request_ml")
    @patch.object(ml_client, "_enabled", return_value=True)
    def test_listar_ids_vendedor_ok(self, _en, mock_req):
        mock_req.return_value = _mock_resp({"results": ["MLB1234567", {"id": "MLB7654321"}]})
        self.assertEqual(
            ml_client.listar_ids_anuncios_vendedor("111"),
            ["MLB1234567", "MLB7654321"],
        )


if __name__ == "__main__":
    unittest.main()
