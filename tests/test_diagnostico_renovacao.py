"""Diagnóstico seguro da renovação: origem, fingerprint e campo errado."""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.diagnostico_renovacao import (
    CANAL_MAGALU_MARKETPLACE,
    classificar_falha_magalu,
    diagnostico_magalu,
    fingerprint,
    linhas_diagnostico,
    origem_execucao,
)


def _jwt(payload: dict) -> str:
    import base64
    import json

    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"h.{raw}.s"


class TestDiagnosticoRenovacao(unittest.TestCase):
    def test_fingerprint_nao_expoe_valor(self):
        secreto = "refresh-super-secreto-xyz"
        fp = fingerprint(secreto)
        self.assertNotIn(secreto, fp)
        self.assertIn("tam=", fp)
        self.assertIn("fp=", fp)
        self.assertEqual(fingerprint(""), "vazio")

    def test_origem_actions_e_local(self):
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertIn("Secrets", origem_execucao())
        with patch.dict(os.environ, {"GITHUB_ACTIONS": ""}, clear=False):
            os.environ.pop("GITHUB_ACTIONS", None)
            texto = origem_execucao()
            self.assertTrue(texto.startswith("local"))

    def test_classifica_invalid_client_e_invalid_grant(self):
        env = {
            "MAGALU_CLIENT_ID": "cid",
            "MAGALU_CLIENT_SECRET": "sec",
            "MAGALU_REFRESH_TOKEN": "ref",
        }
        with patch.dict(os.environ, env):
            client = classificar_falha_magalu(401, '{"error":"invalid_client"}')
            grant = classificar_falha_magalu(400, '{"error":"invalid_grant"}')
        # HTTP da Magalu manda no diagnóstico mesmo se o teste só mockou cfg.
        client_sem_env = classificar_falha_magalu(401, '{"error":"invalid_client"}')
        self.assertEqual(client_sem_env["campo"], "MAGALU_CLIENT_ID ou MAGALU_CLIENT_SECRET")
        self.assertEqual(client["campo"], "MAGALU_CLIENT_ID ou MAGALU_CLIENT_SECRET")
        self.assertEqual(grant["campo"], "MAGALU_REFRESH_TOKEN")

    def test_classifica_credencial_vazia(self):
        env = {
            "MAGALU_CLIENT_ID": "cid",
            "MAGALU_CLIENT_SECRET": "",
            "MAGALU_REFRESH_TOKEN": "ref",
        }
        with patch.dict(os.environ, env):
            out = classificar_falha_magalu(
                motivo="Credenciais Magalu ausentes para renovação: MAGALU_CLIENT_SECRET"
            )
        self.assertIn("MAGALU_CLIENT_SECRET", out["campo"])

    def test_diagnostico_aponta_jwt_e_channel_errado(self):
        tok = _jwt(
            {
                "azp": "outro-client",
                "tenant": "GENPUB.abc",
                "tenant_title": "person",
                "exp": 1,
            }
        )
        env = {
            "MAGALU_CLIENT_ID": "cid-certo",
            "MAGALU_CLIENT_SECRET": "sec",
            "MAGALU_REFRESH_TOKEN": "ref",
            "MAGALU_ACCESS_TOKEN": tok,
            "MAGALU_CHANNEL_ID": CANAL_MAGALU_MARKETPLACE,
            "MAGALU_MERCHANT_ID": CANAL_MAGALU_MARKETPLACE,
            "MAGALU_SELLER_ID": "",
        }
        with patch.dict(os.environ, env):
            diag = diagnostico_magalu()
            linhas = "\n".join(linhas_diagnostico())
        avisos = " ".join(diag["avisos"])
        self.assertIn("outro Client ID", avisos)
        self.assertIn("expirado", avisos)
        self.assertIn("UUID fixo", avisos)
        self.assertIn("MAGALU_SELLER_ID vazio", avisos)
        self.assertNotIn(tok, linhas)
        self.assertNotIn("MAGALU_CLIENT_SECRET: sec", linhas)
        self.assertIn("MAGALU_REFRESH_TOKEN: preenchido", linhas)

    def test_linhas_nao_imprimem_secret(self):
        env = {
            "GITHUB_ACTIONS": "true",
            "MAGALU_CLIENT_ID": "cid-visivel-nao",
            "MAGALU_CLIENT_SECRET": "secret-nao-pode-aparecer",
            "MAGALU_REFRESH_TOKEN": "refresh-nao-pode-aparecer",
            "MAGALU_ACCESS_TOKEN": "access-nao-pode-aparecer",
        }
        with patch.dict(os.environ, env):
            texto = "\n".join(linhas_diagnostico())
        self.assertIn("Secrets", texto)
        self.assertNotIn("secret-nao-pode-aparecer", texto)
        self.assertNotIn("refresh-nao-pode-aparecer", texto)
        self.assertNotIn("access-nao-pode-aparecer", texto)
        self.assertNotIn("cid-visivel-nao", texto)


if __name__ == "__main__":
    unittest.main()
