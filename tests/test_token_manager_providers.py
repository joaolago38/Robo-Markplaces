"""
tests/test_token_manager_providers.py — renovação ML/Magalu/Meta/Shopee/Bling.
"""
import os
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core.config as cfg
import core.token_manager as tm


def _resp(status: int, body: dict | None = None, text: str = "") -> MagicMock:
    r = MagicMock()
    r.status_code = status
    r.text = text or str(body or "")
    r.json.return_value = body or {}
    r.raise_for_status = MagicMock()
    return r


class TestTokenManagerProviders(unittest.TestCase):
    def setUp(self):
        tm._token_cache_ml.update({"access_token": None, "expires_at": 0})
        tm._token_cache_magalu.update({"access_token": None, "expires_at": 0})
        tm._token_cache_meta.update({"access_token": None, "expires_at": 0})
        tm._token_cache_shopee.update({"access_token": None, "expires_at": 0})
        tm._ml_refresh_efetivo["valor"] = None
        tm._magalu_refresh_efetivo["valor"] = None
        tm._shopee_refresh_efetivo["valor"] = None
        tm._ultimo_erro_token.clear()
        self._cd_magalu = patch.object(tm, "_refresh_magalu_em_cooldown", return_value=False)
        self._cd_magalu.start()

    def tearDown(self):
        self._cd_magalu.stop()

    @patch.object(tm, "request")
    @patch.multiple(cfg, ML_CLIENT_ID="id", ML_CLIENT_SECRET="sec", ML_REFRESH_TOKEN="rt")
    def test_ml_refresh_sucesso_rotaciona_refresh(self, mock_request):
        tm._ml_refresh_efetivo["valor"] = "rt"
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "expires_in": 3600, "refresh_token": "new_rt"},
        )
        out = tm._renovar_token_ml()
        self.assertEqual(out, "new_at")
        self.assertEqual(tm._ml_refresh_efetivo["valor"], "new_rt")

    @patch.object(tm, "_salvar_store_ml")
    @patch.object(tm, "sync_secrets_github", return_value=True)
    @patch.object(tm, "_ml_refresh_disponivel", return_value="old_rt")
    @patch.object(tm, "request")
    @patch.multiple(cfg, ML_CLIENT_ID="id", ML_CLIENT_SECRET="sec", ML_REFRESH_TOKEN="rt")
    def test_renovar_token_ml_sincroniza_secrets_no_actions(self, mock_request, *_mocks):
        tm._ml_refresh_efetivo["valor"] = "old_rt"
        tm._token_cache_ml.update({"access_token": None, "expires_at": 0})
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 21600},
        )
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False):
            with patch.object(tm, "github_pode_gravar_secrets", return_value=True):
                out = tm._renovar_token_ml()
        self.assertEqual(out, "new_at")
        tm.sync_secrets_github.assert_called_once_with("new_at", "new_rt", prefix="ML")

    @patch.object(tm, "_salvar_store_ml")
    @patch.object(tm, "sync_secrets_github", return_value=False)
    @patch.object(tm, "_ml_refresh_disponivel", return_value="old_rt")
    @patch.object(tm, "request")
    @patch.multiple(cfg, ML_CLIENT_ID="id", ML_CLIENT_SECRET="sec", ML_REFRESH_TOKEN="rt")
    def test_renovar_token_ml_sync_falha_loga_warning_com_cooldown(
        self, mock_request, *_mocks
    ):
        import tempfile
        from pathlib import Path

        from core import log_cooldown

        tm._ml_refresh_efetivo["valor"] = "old_rt"
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 21600},
        )
        with tempfile.TemporaryDirectory() as tmp:
            log_cooldown.reset_para_teste(Path(tmp) / "cd.json")
            with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False):
                with patch.object(tm, "github_pode_gravar_secrets", return_value=True):
                    with self.assertLogs("token_manager", level="WARNING") as logs:
                        out = tm._renovar_token_ml()
                        out2 = tm._renovar_token_ml()
            log_cooldown.reset_para_teste()
        self.assertEqual(out, "new_at")
        self.assertEqual(out2, "new_at")
        avisos = [line for line in logs.output if "Falha ao sincronizar ML_*" in line]
        self.assertEqual(len(avisos), 1)

    @patch.object(tm, "request")
    @patch.multiple(cfg, ML_CLIENT_ID="id", ML_CLIENT_SECRET="sec", ML_REFRESH_TOKEN="rt", ML_ACCESS_TOKEN="at_atual")
    def test_ml_nao_rotaciona_se_pat_nao_grava(self, mock_request):
        tm._ml_refresh_efetivo["valor"] = "rt"
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False):
            with patch.object(tm, "github_pode_gravar_secrets", return_value=False):
                with self.assertLogs("token_manager", level="ERROR") as logs:
                    out = tm._renovar_token_ml()
        self.assertEqual(out, "at_atual")
        mock_request.assert_not_called()
        self.assertTrue(any("não grava Secret" in line for line in logs.output))

    @patch.object(tm, "request")
    @patch.multiple(cfg, MAGALU_CLIENT_ID="id", MAGALU_CLIENT_SECRET="sec", MAGALU_REFRESH_TOKEN="rt")
    def test_magalu_cooldown_nao_chama_http(self, mock_request):
        tm._magalu_refresh_efetivo["valor"] = "rt"
        with patch.object(tm, "_refresh_magalu_em_cooldown", return_value=True):
            with self.assertLogs("token_manager", level="WARNING") as logs:
                self.assertIsNone(tm._renovar_token_magalu())
        mock_request.assert_not_called()
        self.assertTrue(any("cooldown" in line.lower() for line in logs.output))

    @patch.object(tm, "_salvar_store_ml")
    @patch.object(tm, "request")
    @patch.multiple(cfg, ML_CLIENT_ID="id", ML_CLIENT_SECRET="sec", ML_REFRESH_TOKEN="rt")
    def test_renovar_token_ml_persiste_store(self, mock_request, mock_salvar):
        tm._ml_refresh_efetivo["valor"] = "rt"
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 3600},
        )
        out = tm._renovar_token_ml()
        self.assertEqual(out, "new_at")
        mock_salvar.assert_called_once()
        args = mock_salvar.call_args[0]
        self.assertEqual(args[0], "new_at")
        self.assertEqual(args[1], "new_rt")

    @patch.object(tm, "request")
    @patch.multiple(cfg, ML_CLIENT_ID="id", ML_CLIENT_SECRET="sec", ML_REFRESH_TOKEN="rt")
    def test_ml_refresh_401(self, mock_request):
        tm._ml_refresh_efetivo["valor"] = "rt"
        mock_request.return_value = _resp(401, text="invalid_grant")
        mock_request.return_value.raise_for_status.side_effect = RuntimeError("401")
        with self.assertLogs("token_manager", level="ERROR"):
            self.assertIsNone(tm._renovar_token_ml())

    @patch.object(tm, "request")
    def test_ml_sem_credenciais_nao_chama(self, mock_request):
        with patch.multiple(cfg, ML_CLIENT_ID="", ML_CLIENT_SECRET="", ML_REFRESH_TOKEN=""):
            with self.assertLogs("token_manager", level="ERROR"):
                self.assertIsNone(tm._renovar_token_ml())
        mock_request.assert_not_called()

    @patch.object(tm, "_salvar_store_magalu")
    @patch.object(tm, "sync_secrets_github", return_value=True)
    @patch.object(tm, "_magalu_refresh_disponivel", return_value="old_rt")
    @patch.object(tm, "request")
    @patch.multiple(
        cfg,
        MAGALU_CLIENT_ID="id",
        MAGALU_CLIENT_SECRET="sec",
        MAGALU_REFRESH_TOKEN="rt",
        MAGALU_ACCESS_TOKEN="",
        MAGALU_CHANNEL_ID="",
    )
    def test_renovar_token_magalu_sincroniza_secrets_no_actions(self, mock_request, *_mocks):
        tm._magalu_refresh_efetivo["valor"] = "old_rt"
        tm._token_cache_magalu.update({"access_token": None, "expires_at": 0})
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 3600},
        )
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False):
            with patch.object(tm, "github_pode_gravar_secrets", return_value=True):
                with patch.object(tm, "_refresh_magalu_em_cooldown", return_value=False):
                    out = tm._renovar_token_magalu()
        self.assertEqual(out, "new_at")
        tm.sync_secrets_github.assert_called_once_with(
            "new_at", "new_rt", prefix="MAGALU", extras=None
        )

    @patch.object(tm, "_salvar_store_magalu")
    @patch.object(tm, "sync_secrets_github", return_value=True)
    @patch.object(tm, "_magalu_refresh_disponivel", return_value="old_rt")
    @patch.object(tm, "request")
    @patch.multiple(
        cfg,
        MAGALU_CLIENT_ID="id",
        MAGALU_CLIENT_SECRET="sec",
        MAGALU_REFRESH_TOKEN="rt",
        MAGALU_ACCESS_TOKEN="",
        MAGALU_CHANNEL_ID="GENPUB.persistido",
    )
    def test_renovar_token_magalu_sync_preserva_channel_id(self, mock_request, *_mocks):
        tm._magalu_refresh_efetivo["valor"] = "old_rt"
        tm._token_cache_magalu.update({"access_token": None, "expires_at": 0})
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 3600},
        )
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False):
            with patch.object(tm, "github_pode_gravar_secrets", return_value=True):
                with patch.object(tm, "_refresh_magalu_em_cooldown", return_value=False):
                    out = tm._renovar_token_magalu()
        self.assertEqual(out, "new_at")
        tm.sync_secrets_github.assert_called_once_with(
            "new_at",
            "new_rt",
            prefix="MAGALU",
            extras={"MAGALU_CHANNEL_ID": "GENPUB.persistido"},
        )

    @patch.object(tm, "_salvar_store_magalu")
    @patch.object(tm, "request")
    @patch.multiple(cfg, MAGALU_CLIENT_ID="id", MAGALU_CLIENT_SECRET="sec", MAGALU_REFRESH_TOKEN="rt")
    def test_renovar_token_magalu_persiste_store(self, mock_request, mock_salvar):
        tm._magalu_refresh_efetivo["valor"] = "rt"
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 3600},
        )
        out = tm._renovar_token_magalu()
        self.assertEqual(out, "new_at")
        mock_salvar.assert_called_once()
        args = mock_salvar.call_args[0]
        self.assertEqual(args[0], "new_at")
        self.assertEqual(args[1], "new_rt")

    @patch.object(tm, "request")
    @patch.multiple(cfg, MAGALU_CLIENT_ID="id", MAGALU_CLIENT_SECRET="sec", MAGALU_REFRESH_TOKEN="rt")
    def test_renovar_token_magalu_nao_sincroniza_fora_actions(self, mock_request):
        tm._magalu_refresh_efetivo["valor"] = "rt"
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 3600},
        )
        with patch.object(tm, "sync_secrets_github") as mock_sync:
            os.environ.pop("GITHUB_ACTIONS", None)
            out = tm._renovar_token_magalu()
        self.assertEqual(out, "new_at")
        mock_sync.assert_not_called()

    @patch.object(tm, "request")
    @patch.multiple(
        cfg,
        MAGALU_CLIENT_ID="cid",
        MAGALU_CLIENT_SECRET="sec",
        MAGALU_REFRESH_TOKEN="rt",
    )
    def test_magalu_refresh_sucesso(self, mock_request):
        tm._magalu_refresh_efetivo["valor"] = "rt"
        mock_request.return_value = _resp(
            200,
            {"access_token": "mag_at", "expires_in": 3600, "refresh_token": "mag_rt"},
        )
        out = tm._renovar_token_magalu()
        self.assertEqual(out, "mag_at")

    @patch.object(tm, "log_erros_tokens_ativos", return_value=True)
    @patch.object(tm, "request")
    @patch.multiple(
        cfg,
        MAGALU_CLIENT_ID="cid",
        MAGALU_CLIENT_SECRET="sec",
        MAGALU_REFRESH_TOKEN="rt",
    )
    def test_magalu_refresh_400(self, mock_request, _log_on):
        tm._magalu_refresh_efetivo["valor"] = "rt"
        mock_request.return_value = _resp(400, text="bad request")
        with self.assertLogs("token_manager", level="ERROR"):
            self.assertIsNone(tm._renovar_token_magalu())

    @patch.object(tm, "request")
    @patch.multiple(cfg, META_APP_ID="app", META_APP_SECRET="sec", META_ACCESS_TOKEN="long")
    def test_meta_refresh_sucesso(self, mock_request):
        tm._meta_token_efetivo["valor"] = "long"
        mock_request.return_value = _resp(200, {"access_token": "meta_new", "expires_in": 5000})
        out = tm._renovar_token_meta()
        self.assertEqual(out, "meta_new")

    @patch.object(tm, "request")
    @patch.multiple(cfg, META_APP_ID="", META_APP_SECRET="", META_ACCESS_TOKEN="")
    def test_meta_sem_credenciais(self, mock_request):
        tm._meta_token_efetivo["valor"] = None
        with self.assertLogs("token_manager", level="ERROR"):
            self.assertIsNone(tm._renovar_token_meta())
        mock_request.assert_not_called()

    @patch.object(tm, "request")
    @patch.multiple(
        cfg,
        SHOPEE_PARTNER_ID="1",
        SHOPEE_PARTNER_KEY="key",
        SHOPEE_SHOP_ID="2",
        SHOPEE_REFRESH_TOKEN="rt",
    )
    def test_shopee_refresh_sucesso(self, mock_request):
        tm._shopee_refresh_efetivo["valor"] = "rt"
        mock_request.return_value = _resp(
            200,
            {"response": {"access_token": "sp_at", "expire_in": 3600, "refresh_token": "sp_rt"}},
        )
        out = tm._renovar_token_shopee()
        self.assertEqual(out, "sp_at")

    @patch.object(tm, "log_erros_tokens_ativos", return_value=True)
    @patch.object(tm, "request")
    @patch.multiple(
        cfg,
        SHOPEE_PARTNER_ID="...",
        SHOPEE_PARTNER_KEY="key",
        SHOPEE_SHOP_ID="...",
        SHOPEE_REFRESH_TOKEN="rt",
    )
    def test_shopee_ids_nao_numericos(self, mock_request, _log_on):
        tm._shopee_refresh_efetivo["valor"] = "rt"
        with self.assertLogs("token_manager", level="ERROR") as logs:
            out = tm._renovar_token_shopee()
        self.assertIsNone(out)
        mock_request.assert_not_called()
        self.assertIn("numéricos", logs.output[0])

    @patch.object(tm, "get_token_ml", return_value="cached")
    def test_get_token_ml_usa_cache(self, *_):
        tm._token_cache_ml["access_token"] = "cached"
        tm._token_cache_ml["expires_at"] = time.time() + 9999
        self.assertEqual(tm.get_token_ml(), "cached")

    @patch.object(tm, "_renovar_token_bling", return_value="bling_at")
    def test_get_token_bling_forcar(self, mock_renovar):
        out = tm.get_token_bling(forcar=True)
        self.assertEqual(out, "bling_at")
        mock_renovar.assert_called_once()

    @patch.object(tm, "get_token_ml", return_value="ml")
    @patch.object(tm, "get_token_shopee", return_value="sp")
    @patch.object(tm, "get_token_magalu", return_value="mg")
    @patch.object(tm, "get_token_bling", return_value="bl")
    @patch.object(tm, "get_token_amazon", return_value="amz")
    def test_garantir_tokens_marketplaces(self, *_):
        out = tm.garantir_tokens_marketplaces()
        self.assertTrue(all(out.values()))
        self.assertIn("amazon", out)

    @patch.object(tm, "_canal_marketplace_operando", return_value=True)
    @patch.object(tm, "_renovar_token_ml", return_value="ml")
    @patch.object(tm, "_renovar_token_shopee", return_value="sp")
    @patch.object(tm, "_renovar_token_magalu", return_value="mg")
    @patch.object(tm, "_renovar_token_amazon", return_value="amz")
    def test_renovar_todos_tokens(self, *_):
        out = tm.renovar_todos_tokens()
        self.assertTrue(out["mercadolivre"]["ok"])
        self.assertTrue(out["shopee"]["ok"])
        self.assertTrue(out["magalu"]["ok"])
        self.assertTrue(out["amazon"]["ok"])

    @patch.object(tm, "_canal_marketplace_operando", return_value=False)
    @patch.object(tm, "_renovar_token_ml", return_value="ml")
    @patch.object(tm, "_renovar_token_shopee", return_value="sp")
    @patch.object(tm, "_renovar_token_magalu", return_value="mg")
    @patch.object(tm, "_renovar_token_amazon", return_value="amz")
    def test_renovar_todos_tokens_pula_canais_inativos(self, mock_amz, mock_mg, mock_sp, mock_ml, _canal):
        out = tm.renovar_todos_tokens()
        mock_ml.assert_called_once()
        mock_sp.assert_not_called()
        mock_mg.assert_called_once()
        mock_amz.assert_not_called()
        self.assertTrue(out["mercadolivre"]["ok"])
        self.assertFalse(out["shopee"]["ok"])
        self.assertEqual(out["shopee"]["motivo"], "canal fora de operação")
        self.assertTrue(out["magalu"]["ok"])
        self.assertFalse(out["amazon"]["ok"])
        self.assertEqual(out["amazon"]["motivo"], "canal fora de operação")

    @patch.object(tm, "_canal_marketplace_operando", return_value=True)
    @patch.object(tm, "_renovar_token_ml", return_value="ml")
    @patch.object(tm, "_renovar_token_shopee", return_value="sp")
    @patch.object(tm, "_renovar_token_magalu", return_value=None)
    @patch.object(tm, "_renovar_token_amazon", return_value="amz")
    def test_renovar_todos_tokens_devolve_motivo_magalu(self, *_):
        def _falha_magalu():
            tm._registrar_erro_token(
                "magalu",
                "Erro ao renovar token Magazine Luiza: HTTP 400 — invalid_grant",
            )
            return None

        with patch.object(tm, "_renovar_token_magalu", side_effect=_falha_magalu):
            out = tm.renovar_todos_tokens()
        self.assertFalse(out["magalu"]["ok"])
        self.assertIn("invalid_grant", out["magalu"]["motivo"])
        self.assertTrue(out["mercadolivre"]["ok"])

    @patch.object(tm, "_renovar_token_bling", return_value=None)
    @patch.multiple(cfg, BLING_CLIENT_ID="c", BLING_CLIENT_SECRET="s", BLING_REFRESH_TOKEN="r")
    def test_renovar_token_bling_detalhado_falha(self, *_):
        tm._bling_refresh_efetivo["valor"] = "r"
        out = tm.renovar_token_bling_detalhado()
        self.assertFalse(out["ok"])

    @patch.object(tm, "_renovar_token_bling", return_value="at")
    @patch.multiple(cfg, BLING_CLIENT_ID="c", BLING_CLIENT_SECRET="s", BLING_REFRESH_TOKEN="r")
    def test_renovar_token_bling_detalhado_ok(self, *_):
        tm._bling_refresh_efetivo["valor"] = "r"
        out = tm.renovar_token_bling_detalhado()
        self.assertTrue(out["ok"])
        self.assertEqual(out["access_token"], "at")

    @patch.object(tm, "get_token_ml", return_value="cached")
    def test_tokens_ml_atuais(self, *_):
        tm._token_cache_ml["access_token"] = "cached"
        tm._ml_refresh_efetivo["valor"] = "rt"
        out = tm.tokens_ml_atuais()
        self.assertEqual(out["access_token"], "cached")
        self.assertEqual(out["refresh_token"], "rt")



    @patch.object(tm, "_meta_token_disponivel", return_value=None)
    def test_renovar_token_meta_detalhado_sem_cred(self, *_):
        out = tm.renovar_token_meta_detalhado()
        self.assertFalse(out["ok"])

    def test_tokens_shopee_e_magalu_atuais(self):
        tm._token_cache_shopee["access_token"] = "sp_at"
        tm._shopee_refresh_efetivo["valor"] = "sp_rt"
        tm._token_cache_magalu["access_token"] = "mg_at"
        tm._magalu_refresh_efetivo["valor"] = "mg_rt"
        self.assertEqual(tm.tokens_shopee_atuais()["access_token"], "sp_at")
        self.assertEqual(tm.tokens_magalu_atuais()["refresh_token"], "mg_rt")

    @patch.object(tm, "_canal_marketplace_operando", return_value=True)
    @patch.object(tm, "request")
    @patch.multiple(cfg, SHOPEE_PARTNER_ID="1", SHOPEE_PARTNER_KEY="k", SHOPEE_SHOP_ID="2", SHOPEE_REFRESH_TOKEN="")
    def test_get_token_shopee_sem_refresh_retorna_env(self, *_):
        with patch.object(cfg, "SHOPEE_ACCESS_TOKEN", "static"):
            self.assertEqual(tm.get_token_shopee(), "static")

    @patch.object(tm, "log_erros_bling_ativos", return_value=True)
    @patch.object(tm, "request")
    @patch.multiple(cfg, BLING_CLIENT_ID="cid", BLING_CLIENT_SECRET="sec", BLING_REFRESH_TOKEN="rt")
    def test_bling_refresh_401_dica(self, mock_request, _log_on):
        tm._bling_refresh_efetivo["valor"] = "rt"
        mock_request.return_value = _resp(
            401,
            body={"error": "invalid_client", "error_description": "invalid client"},
        )
        with self.assertLogs("token_manager", level="ERROR") as logs:
            self.assertIsNone(tm._renovar_token_bling())
        self.assertTrue(any("BLING_CLIENT" in line for line in logs.output))

    @patch.object(tm, "_salvar_store_bling")
    @patch.object(tm, "sync_secrets_github", return_value=True)
    @patch.object(tm, "_bling_refresh_disponivel", return_value="old_rt")
    @patch.object(tm, "request")
    @patch.multiple(cfg, BLING_CLIENT_ID="cid", BLING_CLIENT_SECRET="sec", BLING_REFRESH_TOKEN="rt")
    def test_renovar_token_bling_sincroniza_secrets_no_actions(
        self, mock_request, *_mocks
    ):
        tm._bling_refresh_efetivo["valor"] = "old_rt"
        tm._token_cache_bling.update({"access_token": None, "expires_at": 0})
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 21600},
        )
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False):
            out = tm._renovar_token_bling()
        self.assertEqual(out, "new_at")
        tm.sync_secrets_github.assert_called_once_with("new_at", "new_rt", prefix="BLING")

    @patch.object(tm, "_salvar_store_bling")
    @patch.object(tm, "sync_secrets_github")
    @patch.object(tm, "_bling_refresh_disponivel", return_value="old_rt")
    @patch.object(tm, "request")
    @patch.multiple(cfg, BLING_CLIENT_ID="cid", BLING_CLIENT_SECRET="sec", BLING_REFRESH_TOKEN="rt")
    def test_renovar_token_bling_nao_sincroniza_fora_actions(
        self, mock_request, *_mocks
    ):
        tm._bling_refresh_efetivo["valor"] = "old_rt"
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 21600},
        )
        with patch.dict(os.environ, {"GITHUB_ACTIONS": ""}, clear=False):
            out = tm._renovar_token_bling()
        self.assertEqual(out, "new_at")
        tm.sync_secrets_github.assert_not_called()

    @patch.object(tm, "_salvar_store_bling")
    @patch.object(tm, "sync_secrets_github", return_value=False)
    @patch.object(tm, "_bling_refresh_disponivel", return_value="old_rt")
    @patch.object(tm, "request")
    @patch.multiple(cfg, BLING_CLIENT_ID="cid", BLING_CLIENT_SECRET="sec", BLING_REFRESH_TOKEN="rt")
    def test_renovar_token_bling_sync_falha_ainda_retorna_token(
        self, mock_request, *_mocks
    ):
        tm._bling_refresh_efetivo["valor"] = "old_rt"
        mock_request.return_value = _resp(
            200,
            {"access_token": "new_at", "refresh_token": "new_rt", "expires_in": 21600},
        )
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False):
            with self.assertLogs("token_manager", level="ERROR") as logs:
                out = tm._renovar_token_bling()
        self.assertEqual(out, "new_at")
        self.assertTrue(any("Falha ao sincronizar BLING_*" in line for line in logs.output))


if __name__ == "__main__":
    unittest.main()
