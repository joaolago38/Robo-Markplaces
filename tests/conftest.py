"""
tests/conftest.py — fixtures compartilhadas para a suíte pytest.
"""
from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import pytest

# Clientes importam `request` por nome local; patchamos todos os bindings
# para que mock_http funcione independentemente de onde o teste importa.
_HTTP_REQUEST_PATHS = (
    "core.http_client.request",
    "integracoes.ml.ml_client.request",
    "integracoes.bling.bling_client.request",
    "integracoes.magalu.magalu_client.request",
    "integracoes.amazon.amazon_client.request",
    "integracoes.shopee.shopee_client.request",
    "integracoes.lojahub.lojahub_client.request",
    "integracoes.meta.meta_client.request",
    "integracoes.ml.coleta_avaliacoes.request",
)

_ENV_TOKEN_DEFAULTS = {
    "ML_ACCESS_TOKEN": "test-ml-token",
    "ML_SELLER_ID": "123456",
    "ML_CLIENT_ID": "test-ml-client-id",
    "ML_CLIENT_SECRET": "test-ml-client-secret",
    "ML_REFRESH_TOKEN": "test-ml-refresh",
    "BLING_ACCESS_TOKEN": "test-bling-token",
    "BLING_CLIENT_ID": "test-bling-client-id",
    "BLING_CLIENT_SECRET": "test-bling-client-secret",
    "BLING_REFRESH_TOKEN": "test-bling-refresh",
    "MAGALU_ACCESS_TOKEN": "test-magalu-token",
    "MAGALU_MERCHANT_ID": "test-magalu-merchant",
    "MAGALU_CLIENT_ID": "test-magalu-client-id",
    "MAGALU_CLIENT_SECRET": "test-magalu-client-secret",
    "SHOPEE_PARTNER_ID": "1",
    "SHOPEE_PARTNER_KEY": "test-shopee-key",
    "SHOPEE_SHOP_ID": "2",
    "SHOPEE_ACCESS_TOKEN": "test-shopee-token",
    "AMAZON_ACCESS_TOKEN": "test-amazon-token",
    "ANTHROPIC_API_KEY": "test-anthropic-key",
    "TELEGRAM_TOKEN": "test-telegram-token",
}


from tests.http_fixtures import make_http_response


@pytest.fixture(autouse=True)
def _oauth_pode_gravar_secret_nos_testes():
    """CI define GITHUB_ACTIONS=true. Sem PAT de secrets:write, o token_manager
    preserva o refresh e não chama o OAuth. A suíte testa a rotação de propósito;
    o caso sem gravação cobre isso com patch próprio."""
    import core.token_manager as tm

    with patch.object(tm, "github_pode_gravar_secrets", return_value=True):
        yield


@pytest.fixture(autouse=True)
def _reset_telegram_gate():
    """Evita vazamento de circuit breaker entre testes paralelos (xdist)."""
    from core import telegram_gate as tg

    tg.reset()
    yield
    tg.reset()


@pytest.fixture(autouse=True)
def _telegram_explicacao_dia_isolada(tmp_path, monkeypatch):
    """Explicação 1×/dia não pode vazar pelo cooldown real entre testes."""
    from core import telegram_explicacao as te

    monkeypatch.setattr(te, "_DIA_PATH", tmp_path / "alertas_cooldown.json")


@pytest.fixture(autouse=True)
def _magalu_isolamento_credenciais(tmp_path_factory, monkeypatch):
    """Impede JWT/refresh/tenant do .env e cooldown em disco de vazar entre testes (xdist)."""
    import core.config as cfg
    import core.token_manager as tm
    import integracoes.magalu.magalu_client as mag

    mag._PERGUNTAS_SEM_ESCOPO["valor"] = False
    mag._PERGUNTAS_SEM_ESCOPO["avisou"] = False
    mag._AVISO_TENANT["feito"] = False
    mag._TENANT_USERINFO["valor"] = ""
    mag._TENANT_USERINFO["tentou"] = False
    base = tmp_path_factory.mktemp("magalu_cd")
    for chave in (
        "MAGALU_ACCESS_TOKEN",
        "MAGALU_REFRESH_TOKEN",
        "MAGALU_CHANNEL_ID",
        "MAGALU_MERCHANT_ID",
    ):
        monkeypatch.setenv(chave, "")
    with ExitStack() as stack:
        stack.enter_context(patch.object(tm, "_MAGALU_INVALID_GRANT_PATH", base / "invalid_grant.json"))
        stack.enter_context(patch.object(tm, "_refresh_magalu_em_cooldown", return_value=False))
        stack.enter_context(patch.object(mag, "_PERGUNTAS_ESCOPO_PATH", base / "perguntas_escopo.json"))
        stack.enter_context(
            patch.multiple(
                cfg,
                MAGALU_ACCESS_TOKEN="",
                MAGALU_REFRESH_TOKEN="",
                MAGALU_CHANNEL_ID="",
                MAGALU_MERCHANT_ID="",
            )
        )
        yield
    mag._PERGUNTAS_SEM_ESCOPO["valor"] = False
    mag._PERGUNTAS_SEM_ESCOPO["avisou"] = False


@pytest.fixture(autouse=True)
def _claude_ligado_nos_testes(tmp_path_factory):
    """
    Pausa operacional (CLAUDE_ATIVO=0 / logs/claude_toggle.json) não deve quebrar CI.
    Isola também USO_PATH para mocks Claude não poluírem logs/claude_uso_orcamento.json.
    Testes do próprio toggle/orçamento usam patch próprio e sobrescrevem estes caminhos.
    """
    base = tmp_path_factory.mktemp("claude_estado")
    toggle = base / "claude_toggle.json"
    uso = base / "claude_uso_orcamento.json"
    with ExitStack() as stack:
        stack.enter_context(patch("core.config.CLAUDE_ATIVO", True))
        stack.enter_context(patch("core.claude_toggle.TOGGLE_PATH", toggle))
        stack.enter_context(patch("core.claude_orcamento.USO_PATH", uso))
        yield


@pytest.fixture
def mock_http():
    """
    Patch compartilhado de core.http_client.request (e re-exports nos clientes).
    Configure via mock_http.return_value ou mock_http.side_effect.
    """
    shared = MagicMock()
    shared.return_value = make_http_response()
    with ExitStack() as stack:
        for path in _HTTP_REQUEST_PATHS:
            stack.enter_context(patch(path, new=shared))
        yield shared


@pytest.fixture
def env_tokens(monkeypatch):
    """Tokens dummy no ambiente e em core.config para testes sem mock de cliente."""
    for key, value in _ENV_TOKEN_DEFAULTS.items():
        monkeypatch.setenv(key, value)

    import core.config as cfg

    cfg_patch = {k: v for k, v in _ENV_TOKEN_DEFAULTS.items() if hasattr(cfg, k)}
    with patch.multiple(cfg, **cfg_patch):
        yield _ENV_TOKEN_DEFAULTS
