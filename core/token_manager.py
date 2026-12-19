import base64
import hashlib
import hmac
import json
import logging
import os
import time
import urllib.parse
from pathlib import Path

import core.config as cfg
from core.datadog_metrics import incrementar
from core.github_secrets import github_pode_gravar_secrets, sync_secrets_github
from core.http_client import request
from core.log_cooldown import log_com_cooldown
from core.log_opcional import (
    erro_opcional,
    log_erros_bling_ativos,
    log_erros_tokens_ativos,
)

logger = logging.getLogger("token_manager")

_ultimo_erro_token: dict[str, str] = {}


def _registrar_erro_token(provedor: str, texto: str) -> None:
    chave = (provedor or "").strip().lower()
    if not chave:
        return
    _ultimo_erro_token[chave] = str(texto or "").strip()[:500]


def ultimo_erro_token(provedor: str) -> str:
    return _ultimo_erro_token.get((provedor or "").strip().lower(), "")


def _provedor_do_erro_token(texto: str) -> str:
    baixo = str(texto or "").lower()
    if "magalu" in baixo or "magazine luiza" in baixo:
        return "magalu"
    if "shopee" in baixo:
        return "shopee"
    if "amazon" in baixo:
        return "amazon"
    if "mercado livre" in baixo or " token ml" in baixo or baixo.startswith("credenciais ml"):
        return "mercadolivre"
    return ""


def _erro_bling_token(msg: str, *args) -> None:
    # Religar logs Bling (401/403/refresh): LOG_ERROS_BLING=1
    erro_opcional(logger, log_erros_bling_ativos(), msg, *args, flag_hint="LOG_ERROS_BLING")


def _erro_token_mp(msg: str, *args) -> None:
    # Religar Magalu / Shopee / Amazon: LOG_ERROS_TOKENS=1
    # Falhas críticas (invalid_grant / 401) sempre sobem como ERROR
    # O motivo fica guardado mesmo quando o log está silenciado, para o
    # scripts/renovar_tokens.py dizer qual marketplace quebrou.
    texto = msg % args if args else msg
    provedor = _provedor_do_erro_token(texto)
    if provedor:
        _registrar_erro_token(provedor, texto)
    baixo = str(texto).lower()
    if any(x in baixo for x in ("invalid_grant", "401", "403", "unauthorized", "expired")):
        logger.error(texto)
        return
    erro_opcional(logger, log_erros_tokens_ativos(), msg, *args, flag_hint="LOG_ERROS_TOKENS")

_token_cache_ml = {"access_token": None, "expires_at": 0}
_ml_refresh_efetivo = {"valor": None}

_token_cache_shopee = {"access_token": None, "expires_at": 0}
_shopee_refresh_efetivo = {"valor": None}

_token_cache_magalu = {"access_token": None, "expires_at": 0}
_magalu_refresh_efetivo = {"valor": None}
_ultimo_erro_magalu = {"motivo": "", "campo": "", "status": 0, "corpo": ""}


def _payload_jwt(tok: str) -> dict:
    raw = (tok or "").strip()
    if raw.count(".") < 2:
        return {}
    try:
        payload = raw.split(".")[1]
        pad = "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload + pad))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


_CHAVES_TENANT_MAGALU = (
    "tenant",
    "tenant_id",
    "tenantId",
    "channel_id",
    "channelId",
    "channel",
    "tid",
)


def _tenant_em_dict(data: dict, profundidade: int = 0) -> str:
    if profundidade > 4 or not isinstance(data, dict):
        return ""
    for chave in _CHAVES_TENANT_MAGALU:
        valor = data.get(chave)
        if isinstance(valor, dict):
            nested = _tenant_em_dict(valor, profundidade + 1)
            if nested:
                return nested
            continue
        txt = str(valor or "").strip()
        if txt and txt != "...":
            return txt
    for valor in data.values():
        if isinstance(valor, dict):
            nested = _tenant_em_dict(valor, profundidade + 1)
            if nested:
                return nested
    return ""


def tenant_jwt_magalu(tok: str) -> str:
    """Claim Magalu usado em X-Tenant-Id (não é seller id)."""
    return _tenant_em_dict(_payload_jwt(tok))


def tenant_payload_magalu(data: dict) -> str:
    """Mesmas chaves de tenant, a partir de JSON (userinfo / token response)."""
    return _tenant_em_dict(data if isinstance(data, dict) else {})


def escopos_jwt_magalu(tok: str) -> set[str]:
    bruto = str(_payload_jwt(tok).get("scope") or "").strip()
    return {p.strip() for p in bruto.split() if p.strip()}


def _lembrar_tenant_magalu(tok: str = "") -> str:
    """Mantém MAGALU_CHANNEL_ID quando o refresh devolve token opaco/sem claim."""
    atual = tenant_jwt_magalu(tok) or str(getattr(cfg, "MAGALU_CHANNEL_ID", "") or "").strip()
    if atual:
        cfg.MAGALU_CHANNEL_ID = atual
    return atual

_token_cache_bling = {"access_token": None, "expires_at": 0}
_bling_refresh_efetivo = {"valor": None}

_token_cache_meta = {"access_token": None, "expires_at": 0}
_meta_token_efetivo = {"valor": None}

_token_cache_amazon = {"access_token": None, "expires_at": 0}
_amazon_refresh_efetivo = {"valor": None}


def _ml_refresh_disponivel() -> str | None:
    """Prioridade: refresh_token rotacionado em memória > disco (ML_TOKEN_STORE) > .env/secret."""
    if _ml_refresh_efetivo["valor"] is None:
        _hidratar_cache_ml_do_store()
    if _ml_refresh_efetivo["valor"] is None:
        _ml_refresh_efetivo["valor"] = (cfg.ML_REFRESH_TOKEN or "").strip() or None
    return _ml_refresh_efetivo["valor"]


def _ml_store_path() -> Path | None:
    """
    Cofre do token ML em disco, opcional (ativo só quando ML_TOKEN_STORE
    está definido). Resolve o caso de processos efêmeros (Actions) que
    renovam o token mas não tinham como persistir o refresh_token novo.
        ML_TOKEN_STORE=dados/ml_token.json
    """
    p = (os.getenv("ML_TOKEN_STORE") or "").strip()
    return Path(p) if p else None


def _carregar_store_ml() -> dict:
    p = _ml_store_path()
    if not p or not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception as e:
        logger.error("Falha ao ler store ML (%s): %s", p, e)
        return {}


def _salvar_store_ml(access_token: str, refresh_token: str | None, expires_at: float) -> None:
    p = _ml_store_path()
    if not p:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(
                {
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "expires_at": expires_at,
                    "atualizado_em": time.time(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        logger.info("Tokens ML persistidos em %s", p)
    except Exception as e:
        logger.error("Falha ao gravar store ML (%s): %s", p, e)


def _hidratar_cache_ml_do_store() -> None:
    """Na partida de um processo novo, usa o token/refresh do disco em vez do .env estático."""
    if _token_cache_ml["access_token"] is None:
        store = _carregar_store_ml()
        if store.get("access_token"):
            _token_cache_ml["access_token"] = store["access_token"]
            _token_cache_ml["expires_at"] = store.get("expires_at", 0)
        if store.get("refresh_token"):
            _ml_refresh_efetivo["valor"] = store["refresh_token"]


def _pular_rotacao_oauth_sem_secret() -> bool:
    """No Actions, sem PAT que grave Secret, renovar queima refresh de uso único."""
    return os.getenv("GITHUB_ACTIONS") == "true" and not github_pode_gravar_secrets()


def _renovar_token_ml():
    url = "https://api.mercadolibre.com/oauth/token"

    refresh = _ml_refresh_disponivel()

    if _pular_rotacao_oauth_sem_secret():
        logger.error(
            "Não renovou ML: GH_TOKEN não grava Secret — refresh no GitHub preservado. "
            "Corrija secrets.GH_TOKEN (PAT secrets:write)."
        )
        incrementar("token.sync_github_falha", tags=["prefix:ML", "motivo:gh_token_invalido"])
        return cfg.ML_ACCESS_TOKEN or _token_cache_ml.get("access_token") or None

    if not all([cfg.ML_CLIENT_ID, cfg.ML_CLIENT_SECRET, refresh]):
        logger.error("Credenciais ML ausentes para renovação de token.")
        _registrar_erro_token("mercadolivre", "Credenciais ML ausentes para renovação de token.")
        return None

    data = {
        "grant_type": "refresh_token",
        "client_id": cfg.ML_CLIENT_ID,
        "client_secret": cfg.ML_CLIENT_SECRET,
        "refresh_token": refresh,
    }

    try:
        r = request("POST", url, data=data, timeout=15)
        r.raise_for_status()

        tokens = r.json()

        access_token = tokens.get("access_token")
        expires_in = tokens.get("expires_in", 21600)
        novo_refresh = tokens.get("refresh_token")

        _token_cache_ml["access_token"] = access_token
        _token_cache_ml["expires_at"] = time.time() + expires_in - 60

        # ML rotaciona o refresh_token (uso único): guarda o novo, senão a
        # próxima renovação falha com 400 invalid_grant.
        if novo_refresh:
            _ml_refresh_efetivo["valor"] = novo_refresh
            cfg.ML_REFRESH_TOKEN = novo_refresh

        cfg.ML_ACCESS_TOKEN = access_token

        # Persiste em disco (se o cofre estiver ativo) — resolve a rotação fora do Actions.
        _salvar_store_ml(
            access_token,
            novo_refresh or refresh,
            _token_cache_ml["expires_at"],
        )

        # CRÍTICO: o ML invalida o refresh_token a cada uso. Se este renovar
        # rodou fora do renovar_tokens.py (ex.: 401 disparado por monitor_ml.yml),
        # sem este sync o Secret antigo fica órfão e a próxima renovação falha
        # com invalid_grant.
        if os.getenv("GITHUB_ACTIONS") == "true":
            if sync_secrets_github(access_token, novo_refresh or refresh, prefix="ML"):
                logger.info("Secrets ML_* sincronizados no GitHub (rotação automática).")
            else:
                log_com_cooldown(
                    logger,
                    "token_manager:github_sync_ml",
                    "Falha ao sincronizar ML_* no GitHub após rotação — "
                    "a próxima renovação pode falhar até o sync funcionar "
                    "(próximos avisos em cooldown 6h).",
                    cooldown_segundos=6 * 3600,
                )

        logger.info("Token ML renovado com sucesso")
        incrementar("token.renovado", tags=["provider:mercadolivre"])

        return access_token

    except ValueError as e:
        logger.error("Erro de parse da resposta do token ML: %s", e)
        _registrar_erro_token("mercadolivre", f"Erro de parse da resposta do token ML: {e}")
        return None
    except Exception as e:
        incrementar("token.falha", tags=["provider:mercadolivre"])
        logger.error("Erro ao renovar token ML: %s", e)
        _registrar_erro_token("mercadolivre", f"Erro ao renovar token ML: {e}")
        return None


def get_token_ml(forcar: bool = False):
    now = time.time()

    _hidratar_cache_ml_do_store()

    if not forcar:
        if _token_cache_ml["access_token"] and now < _token_cache_ml["expires_at"]:
            return _token_cache_ml["access_token"]

    return _renovar_token_ml()


def tokens_ml_atuais() -> dict:
    """
    Tokens ML mais recentes em memória (após a última renovação), para o
    write-back nos Secrets. NÃO dispara nova renovação (evita consumir o
    refresh_token rotacionado duas vezes).
    """
    return {
        "access_token": _token_cache_ml["access_token"] or cfg.ML_ACCESS_TOKEN,
        "refresh_token": _ml_refresh_efetivo["valor"] or cfg.ML_REFRESH_TOKEN,
    }


def tokens_shopee_atuais() -> dict:
    """Tokens Shopee mais recentes em memória — sem disparar nova renovação."""
    return {
        "access_token": _token_cache_shopee["access_token"] or cfg.SHOPEE_ACCESS_TOKEN,
        "refresh_token": _shopee_refresh_efetivo["valor"] or cfg.SHOPEE_REFRESH_TOKEN,
    }


def tokens_magalu_atuais() -> dict:
    """Tokens Magalu mais recentes em memória — sem disparar nova renovação."""
    return {
        "access_token": _token_cache_magalu["access_token"] or cfg.MAGALU_ACCESS_TOKEN,
        "refresh_token": _magalu_refresh_efetivo["valor"] or cfg.MAGALU_REFRESH_TOKEN,
    }


def _meta_store_path() -> Path | None:
    """
    Cofre do token longo do Meta em disco. Ativo só quando META_TOKEN_STORE
    está definido (assim Actions e testes mantêm o comportamento sem tocar disco).
        META_TOKEN_STORE=dados/meta_token.json
    """
    p = (os.getenv("META_TOKEN_STORE") or "").strip()
    return Path(p) if p else None


def _carregar_store_meta() -> dict:
    p = _meta_store_path()
    if not p or not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception as e:
        logger.error("Falha ao ler store Meta (%s): %s", p, e)
        return {}


def _salvar_store_meta(access_token: str, expires_at: float) -> None:
    p = _meta_store_path()
    if not p:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(
                {
                    "access_token": access_token,
                    "expires_at": expires_at,
                    "atualizado_em": time.time(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        logger.info("Token Meta persistido em %s", p)
    except Exception as e:
        logger.error("Falha ao gravar store Meta (%s): %s", p, e)


def _meta_token_disponivel() -> str | None:
    """Prioridade: token rotacionado em memória > disco > .env/secret."""
    if _meta_token_efetivo["valor"] is None:
        store = _carregar_store_meta()
        _meta_token_efetivo["valor"] = (
            (store.get("access_token") or cfg.META_ACCESS_TOKEN or "").strip() or None
        )
    return _meta_token_efetivo["valor"]


def _renovar_token_meta():
    """
    Estende o token longo do Meta (fb_exchange_token). O token longo dura ~60 dias;
    reexchange antes do vencimento renova por mais ~60 dias. Requer META_APP_ID,
    META_APP_SECRET e um token longo atual válido.
    """
    token_atual = _meta_token_disponivel()

    if not all([cfg.META_APP_ID, cfg.META_APP_SECRET, token_atual]):
        logger.error("Credenciais Meta ausentes para renovação (app_id/secret/token).")
        return None

    version = getattr(cfg, "META_API_VERSION", "v19.0")
    url = f"https://graph.facebook.com/{version}/oauth/access_token"
    params = {
        "grant_type": "fb_exchange_token",
        "client_id": cfg.META_APP_ID,
        "client_secret": cfg.META_APP_SECRET,
        "fb_exchange_token": token_atual,
    }

    try:
        r = request("GET", url, params=params, timeout=15)
        r.raise_for_status()
        tokens = r.json()

        access_token = tokens.get("access_token")
        if not access_token:
            logger.error("Meta refresh sem access_token na resposta.")
            return None

        expires_in = int(tokens.get("expires_in") or 5184000)  # ~60 dias
        _token_cache_meta["access_token"] = access_token
        _token_cache_meta["expires_at"] = time.time() + max(120, expires_in) - 300
        _meta_token_efetivo["valor"] = access_token
        cfg.META_ACCESS_TOKEN = access_token
        _salvar_store_meta(access_token, _token_cache_meta["expires_at"])

        logger.info("Token Meta renovado com sucesso")
        incrementar("token.renovado", tags=["provider:meta"])
        return access_token

    except ValueError as e:
        logger.error("Erro de parse da resposta do token Meta: %s", e)
        return None
    except Exception as e:
        incrementar("token.falha", tags=["provider:meta"])
        logger.error("Erro ao renovar token Meta: %s", e)
        return None


def get_token_meta(forcar: bool = False):
    """Retorna um token Meta válido (renova via fb_exchange_token quando forçado/expirado)."""
    now = time.time()

    if _token_cache_meta["access_token"] is None:
        store = _carregar_store_meta()
        if store.get("access_token"):
            _token_cache_meta["access_token"] = store["access_token"]
            _token_cache_meta["expires_at"] = store.get("expires_at", 0)

    if not forcar:
        if _token_cache_meta["access_token"] and now < _token_cache_meta["expires_at"]:
            return _token_cache_meta["access_token"]
        if not _token_cache_meta["access_token"]:
            return cfg.META_ACCESS_TOKEN or None

    novo = _renovar_token_meta()
    return novo or cfg.META_ACCESS_TOKEN or None


def renovar_token_meta_detalhado() -> dict:
    """Força a renovação do token longo e devolve o novo valor (para write-back nos Secrets)."""
    if not all([cfg.META_APP_ID, cfg.META_APP_SECRET, _meta_token_disponivel()]):
        return {"ok": False, "motivo": "credenciais Meta ausentes"}

    access = _renovar_token_meta()
    if not access:
        return {"ok": False, "motivo": "falha ao renovar (token longo expirado/inválido?)"}

    return {"ok": True, "access_token": access}


def _shopee_refresh_disponivel() -> str | None:
    if _shopee_refresh_efetivo["valor"] is None:
        _shopee_refresh_efetivo["valor"] = (cfg.SHOPEE_REFRESH_TOKEN or "").strip() or None
    return _shopee_refresh_efetivo["valor"]


def _assinar_shopee_auth_sem_acesso(path: str, timestamp: int) -> str:
    """Endpoints /api/v2/auth/* sem access_token no base string."""
    base = f"{cfg.SHOPEE_PARTNER_ID}{path}{timestamp}"
    return hmac.new(
        cfg.SHOPEE_PARTNER_KEY.encode("utf-8"),
        base.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _renovar_token_shopee():
    refresh = _shopee_refresh_disponivel()
    host = "https://partner.shopeemobile.com"
    path = "/api/v2/auth/access_token/get"

    if not all([cfg.SHOPEE_PARTNER_ID, cfg.SHOPEE_PARTNER_KEY, cfg.SHOPEE_SHOP_ID, refresh]):
        _erro_token_mp("Credenciais Shopee ausentes para renovação de token.")
        return None

    pid = (cfg.SHOPEE_PARTNER_ID or "").strip()
    sid = (cfg.SHOPEE_SHOP_ID or "").strip()
    if not pid.isdigit() or not sid.isdigit():
        _erro_token_mp(
            "Shopee mal configurado: SHOPEE_PARTNER_ID/SHOPEE_SHOP_ID devem ser numéricos "
            "(valor atual não é um ID válido)"
        )
        return None

    ts = int(time.time())
    sign = _assinar_shopee_auth_sem_acesso(path, ts)
    qs = urllib.parse.urlencode({"partner_id": int(cfg.SHOPEE_PARTNER_ID), "timestamp": ts, "sign": sign})

    body_json = {
        "refresh_token": refresh,
        "partner_id": int(cfg.SHOPEE_PARTNER_ID),
        "shop_id": int(cfg.SHOPEE_SHOP_ID),
    }

    try:
        r = request(
            "POST",
            f"{host}{path}?{qs}",
            json=body_json,
            headers={"Content-Type": "application/json"},
            timeout=25,
        )
        r.raise_for_status()
        body = r.json()

        err = body.get("error")
        if err not in (None, "", 0):
            _erro_token_mp("Shopee refresh falhou (error=%s message=%s)", err, body.get("message"))
            return None

        tok_payload = body.get("response") if isinstance(body.get("response"), dict) else body
        if not isinstance(tok_payload, dict):
            _erro_token_mp("Shopee refresh resposta inesperada.")
            return None

        access_token = tok_payload.get("access_token")
        expires_in = int(
            tok_payload.get("expire_in")
            or tok_payload.get("expires_in")
            or body.get("expire_in")
            or 14400
        )
        novo_refresh = tok_payload.get("refresh_token") or body.get("refresh_token")

        if not access_token:
            _erro_token_mp("Shopee refresh sem access_token na resposta.")
            return None

        _token_cache_shopee["access_token"] = access_token
        _token_cache_shopee["expires_at"] = time.time() + max(120, expires_in) - 120

        if novo_refresh:
            _shopee_refresh_efetivo["valor"] = novo_refresh

        cfg.SHOPEE_ACCESS_TOKEN = access_token
        if novo_refresh:
            cfg.SHOPEE_REFRESH_TOKEN = novo_refresh

        logger.info("Token Shopee renovado com sucesso")
        incrementar("token.renovado", tags=["provider:shopee"])
        return access_token

    except Exception as e:
        incrementar("token.falha", tags=["provider:shopee"])
        _erro_token_mp("Erro ao renovar token Shopee: %s", e)
        return None


def get_token_shopee():
    if not _canal_marketplace_operando("shopee"):
        logger.info("Token Shopee não renovado — canal fora de operação (spec.inativo).")
        return None

    if not _shopee_refresh_disponivel():
        return cfg.SHOPEE_ACCESS_TOKEN or None

    now = time.time()

    if _token_cache_shopee["access_token"] and now < _token_cache_shopee["expires_at"]:
        return _token_cache_shopee["access_token"]

    novo = _renovar_token_shopee()
    return novo or cfg.SHOPEE_ACCESS_TOKEN or None


def _magalu_store_path() -> Path | None:
    """
    Cofre do token Magalu em disco, opcional (ativo só quando
    MAGALU_TOKEN_STORE está definido). Mesmo papel do ML_TOKEN_STORE:
    sem isso, um refresh feito "fora" do script agendado (ex.: dentro do
    próprio processo da API, quando o cache em memória expira no meio de
    uma chamada) nunca é persistido — na próxima reinicialização o
    processo volta a usar o refresh_token antigo do .env/Secret, que já
    pode ter sido rotacionado, travando a Magalu até reautenticação manual.
        MAGALU_TOKEN_STORE=dados/magalu_token.json
    """
    p = (os.getenv("MAGALU_TOKEN_STORE") or "").strip()
    return Path(p) if p else None


def _carregar_store_magalu() -> dict:
    p = _magalu_store_path()
    if not p or not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception as e:
        logger.error("Falha ao ler store Magalu (%s): %s", p, e)
        return {}


def _salvar_store_magalu(access_token: str, refresh_token: str | None, expires_at: float) -> None:
    p = _magalu_store_path()
    if not p:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tenant = _lembrar_tenant_magalu(access_token)
        corpo = {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "expires_at": expires_at,
            "atualizado_em": time.time(),
        }
        if tenant:
            corpo["tenant"] = tenant
        p.write_text(json.dumps(corpo, indent=2), encoding="utf-8")
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        logger.info("Tokens Magalu persistidos em %s", p)
    except Exception as e:
        logger.error("Falha ao gravar store Magalu (%s): %s", p, e)


def _hidratar_cache_magalu_do_store() -> None:
    """Na partida de um processo novo, usa o token/refresh do disco em vez do .env estático."""
    if _token_cache_magalu["access_token"] is None:
        store = _carregar_store_magalu()
        if store.get("access_token"):
            _token_cache_magalu["access_token"] = store["access_token"]
            _token_cache_magalu["expires_at"] = store.get("expires_at", 0)
            _lembrar_tenant_magalu(store.get("access_token") or "")
        if store.get("refresh_token"):
            _magalu_refresh_efetivo["valor"] = store["refresh_token"]
        tenant_store = str(store.get("tenant") or "").strip()
        if tenant_store:
            cfg.MAGALU_CHANNEL_ID = tenant_store


def _magalu_refresh_disponivel() -> str | None:
    """Prioridade: refresh_token rotacionado em memória > disco (MAGALU_TOKEN_STORE) > .env/secret."""
    if _magalu_refresh_efetivo["valor"] is None:
        _hidratar_cache_magalu_do_store()
    if _magalu_refresh_efetivo["valor"] is None:
        _magalu_refresh_efetivo["valor"] = (cfg.MAGALU_REFRESH_TOKEN or "").strip() or None
    return _magalu_refresh_efetivo["valor"]


def _canal_marketplace_operando(canal: str) -> bool:
    """False quando spec/toggle deixa o canal fora — não renovar token morto."""
    try:
        from core.marketplace_toggle import canal_em_operacao

        return canal_em_operacao(canal)
    except Exception:
        return True


def _magalu_canal_operando() -> bool:
    return _canal_marketplace_operando("magalu")


def _registrar_erro_magalu(motivo: str, campo: str = "", status: int = 0, corpo: str = "") -> None:
    _ultimo_erro_magalu["motivo"] = (motivo or "").strip()
    _ultimo_erro_magalu["campo"] = (campo or "").strip()
    _ultimo_erro_magalu["status"] = int(status or 0)
    _ultimo_erro_magalu["corpo"] = (corpo or "")[:500]
    if _ultimo_erro_magalu["motivo"]:
        _registrar_erro_token("magalu", _ultimo_erro_magalu["motivo"])


def ultimo_erro_magalu() -> dict:
    return dict(_ultimo_erro_magalu)


def _renovar_token_magalu():
    _ultimo_erro_magalu.update({"motivo": "", "campo": "", "status": 0, "corpo": ""})
    if _refresh_magalu_em_cooldown():
        motivo = (
            "Magalu refresh em cooldown após invalid_grant — "
            "rode pegar_token_magalu.py e atualize MAGALU_* / MAGALU_CHANNEL_ID."
        )
        logger.warning(motivo)
        _registrar_erro_magalu(motivo, campo="MAGALU_REFRESH_TOKEN")
        return None

    if _pular_rotacao_oauth_sem_secret():
        motivo = (
            "Não renovou Magalu: GH_TOKEN não grava Secret — refresh preservado. "
            "Corrija secrets.GH_TOKEN (PAT secrets:write)."
        )
        logger.error(motivo)
        incrementar("token.sync_github_falha", tags=["prefix:MAGALU", "motivo:gh_token_invalido"])
        _registrar_erro_magalu(motivo, campo="GH_TOKEN")
        return cfg.MAGALU_ACCESS_TOKEN or _token_cache_magalu.get("access_token") or None

    rt = _magalu_refresh_disponivel()
    faltando = [
        nome
        for nome, valor in (
            ("MAGALU_CLIENT_ID", cfg.MAGALU_CLIENT_ID),
            ("MAGALU_CLIENT_SECRET", cfg.MAGALU_CLIENT_SECRET),
            ("MAGALU_REFRESH_TOKEN", rt),
        )
        if not str(valor or "").strip()
    ]
    if faltando:
        motivo = "Credenciais Magalu ausentes para renovação: " + ", ".join(faltando)
        _erro_token_mp(motivo)
        _registrar_erro_magalu(motivo, campo=", ".join(faltando))
        return None

    body = urllib.parse.urlencode(
        {
            "grant_type": "refresh_token",
            "client_id": cfg.MAGALU_CLIENT_ID,
            "client_secret": cfg.MAGALU_CLIENT_SECRET,
            "refresh_token": rt,
        }
    )

    try:
        r = request(
            "POST",
            "https://id.magalu.com/oauth/token",
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=25,
        )
        if r.status_code >= 400:
            corpo = (r.text or "")[:500]
            motivo = f"Erro ao renovar token Magazine Luiza: HTTP {r.status_code} — {corpo}"
            _erro_token_mp(
                "Erro ao renovar token Magazine Luiza: HTTP %s — %s",
                r.status_code,
                corpo,
            )
            _marcar_refresh_magalu_invalido(r.status_code, r.text or "")
            from core.diagnostico_renovacao import classificar_falha_magalu

            classe = classificar_falha_magalu(r.status_code, corpo, motivo)
            _registrar_erro_magalu(
                classe.get("motivo") or motivo,
                campo=str(classe.get("campo") or ""),
                status=r.status_code,
                corpo=corpo,
            )
            return None
        tokens = r.json()

        access_token = tokens.get("access_token")
        expires_in = int(tokens.get("expires_in") or 3600)
        novo_refresh = tokens.get("refresh_token")

        if not access_token:
            motivo = "Magalu refresh sem access_token na resposta."
            _erro_token_mp(motivo)
            _registrar_erro_magalu(motivo, campo="MAGALU_REFRESH_TOKEN")
            return None

        tenant_antes = tenant_jwt_magalu(cfg.MAGALU_ACCESS_TOKEN) or str(
            getattr(cfg, "MAGALU_CHANNEL_ID", "") or ""
        ).strip()
        tenant = tenant_jwt_magalu(access_token) or tenant_antes
        if tenant:
            cfg.MAGALU_CHANNEL_ID = tenant

        _token_cache_magalu["access_token"] = access_token
        _token_cache_magalu["expires_at"] = time.time() + max(60, expires_in) - 45

        if novo_refresh:
            _magalu_refresh_efetivo["valor"] = novo_refresh

        cfg.MAGALU_ACCESS_TOKEN = access_token
        if novo_refresh:
            cfg.MAGALU_REFRESH_TOKEN = novo_refresh

        # Persiste em disco (se o cofre estiver ativo) — resolve o caso de o
        # processo da API renovar "fora" do scripts/renovar_tokens.py e o
        # refresh_token novo nunca chegar a ser salvo em lugar nenhum.
        _salvar_store_magalu(
            access_token,
            novo_refresh or rt,
            _token_cache_magalu["expires_at"],
        )

        # Mesmo cuidado do ML: se a Magalu rotacionar o refresh_token (uso
        # único) e este renovar rodar dentro do GitHub Actions, sem este
        # sync o Secret antigo fica órfão e a próxima renovação agendada
        # falha com refresh_token inválido.
        if novo_refresh and os.getenv("GITHUB_ACTIONS") == "true":
            tenant_secret = tenant or str(getattr(cfg, "MAGALU_CHANNEL_ID", "") or "").strip()
            extras = {"MAGALU_CHANNEL_ID": tenant_secret} if tenant_secret else None
            if sync_secrets_github(access_token, novo_refresh, prefix="MAGALU", extras=extras):
                logger.info("Secrets MAGALU_* sincronizados no GitHub (rotação automática).")
            else:
                logger.error(
                    "Falha ao sincronizar MAGALU_* no GitHub após rotação — "
                    "a próxima renovação pode falhar até o sync funcionar."
                )

        logger.info("Token Magazine Luiza renovado com sucesso")
        incrementar("token.renovado", tags=["provider:magalu"])
        _ultimo_erro_magalu.update({"motivo": "", "campo": "", "status": 0, "corpo": ""})
        return access_token

    except Exception as e:
        incrementar("token.falha", tags=["provider:magalu"])
        motivo = f"Erro ao renovar token Magazine Luiza (rede/parse): {e}"
        _erro_token_mp("Erro ao renovar token Magazine Luiza (rede/parse): %s", e)
        _registrar_erro_magalu(motivo, campo="rede")
        return None


_MAGALU_INVALID_GRANT_COOLDOWN_SEG = 6 * 3600
_MAGALU_INVALID_GRANT_PATH = cfg.ROOT / "logs" / "magalu_refresh_invalid_grant.json"


def _marcar_refresh_magalu_invalido(status: int, corpo: str) -> None:
    texto = (corpo or "").lower()
    if "invalid_grant" not in texto:
        return
    try:
        from core.atomic_io import escrever_json_atomico

        escrever_json_atomico(
            _MAGALU_INVALID_GRANT_PATH,
            {"ts": time.time(), "status": status, "motivo": "invalid_grant"},
        )
    except Exception:
        pass


def _refresh_magalu_em_cooldown() -> bool:
    try:
        from core.atomic_io import ler_json

        data = ler_json(_MAGALU_INVALID_GRANT_PATH, default={})
        ts = float((data or {}).get("ts") or 0)
        return ts > 0 and (time.time() - ts) < _MAGALU_INVALID_GRANT_COOLDOWN_SEG
    except Exception:
        return False


def get_token_magalu(forcar: bool = False):
    if not _magalu_canal_operando():
        logger.info("Token Magalu não renovado — canal fora de operação (spec.inativo).")
        return None

    _hidratar_cache_magalu_do_store()

    if not _magalu_refresh_disponivel():
        return cfg.MAGALU_ACCESS_TOKEN or None

    now = time.time()

    if not forcar:
        if _token_cache_magalu["access_token"] and now < _token_cache_magalu["expires_at"]:
            return _token_cache_magalu["access_token"]

    if _refresh_magalu_em_cooldown():
        logger.warning(
            "Magalu refresh em cooldown após invalid_grant — "
            "rode pegar_token_magalu.py e atualize MAGALU_* / MAGALU_CHANNEL_ID."
        )
        return cfg.MAGALU_ACCESS_TOKEN or _token_cache_magalu.get("access_token") or None

    novo = _renovar_token_magalu()
    return novo or cfg.MAGALU_ACCESS_TOKEN or None


def _bling_store_path() -> Path | None:
    """
    Caminho do cofre de tokens do Bling em disco. Só fica ATIVO quando a env
    BLING_TOKEN_STORE está definida — assim o GitHub Actions e os testes (que
    não a definem) mantêm exatamente o comportamento antigo, sem tocar em disco.
    Em máquina persistente (servidor/PC com tarefa agendada), defina:
        BLING_TOKEN_STORE=dados/bling_token.json
    """
    p = (os.getenv("BLING_TOKEN_STORE") or "").strip()
    return Path(p) if p else None


def _carregar_store_bling() -> dict:
    p = _bling_store_path()
    if not p or not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception as e:
        logger.error("Falha ao ler store Bling (%s): %s", p, e)
        return {}


def _salvar_store_bling(access_token: str, refresh_token: str | None, expires_at: float) -> None:
    p = _bling_store_path()
    if not p:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(
                {
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "expires_at": expires_at,
                    "atualizado_em": time.time(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        try:
            os.chmod(p, 0o600)  # apenas dono lê/grava (best-effort; ignora no Windows)
        except OSError:
            pass
        logger.info("Tokens Bling persistidos em %s", p)
    except Exception as e:
        logger.error("Falha ao gravar store Bling (%s): %s", p, e)


def _hidratar_cache_bling_do_store() -> None:
    """Na partida de um processo novo, usa o token do disco em vez do .env estático."""
    if _token_cache_bling["access_token"] is None:
        store = _carregar_store_bling()
        if store.get("access_token"):
            _token_cache_bling["access_token"] = store["access_token"]
            _token_cache_bling["expires_at"] = store.get("expires_at", 0)


def _bling_refresh_disponivel() -> str | None:
    if _bling_refresh_efetivo["valor"] is None:
        # Prioridade: refresh_token do disco (mais recente) > .env/secret (bootstrap).
        store = _carregar_store_bling()
        _bling_refresh_efetivo["valor"] = (
            (store.get("refresh_token") or cfg.BLING_REFRESH_TOKEN or "").strip() or None
        )
    return _bling_refresh_efetivo["valor"]


def _dica_erro_refresh_bling(status: int, detalhe: str) -> None:
    d = (detalhe or "").lower()
    if "invalid_grant" in d or "expired" in d or "revoked" in d:
        _erro_bling_token(
            "→ refresh_token invalido/expirado/ja usado. Re-bootstrap com pegar_token_bling.py "
            "e atualize BLING_ACCESS_TOKEN e BLING_REFRESH_TOKEN."
        )
    elif "invalid_client" in d or "client" in d or status in (401, 403):
        _erro_bling_token(
            "→ client_id/client_secret incorretos. Confira BLING_CLIENT_ID e BLING_CLIENT_SECRET "
            "(sem ponto, sem aspas, sem espaco)."
        )
    elif status == 400:
        _erro_bling_token(
            "→ HTTP 400 no /oauth/token: quase sempre refresh_token consumido/expirado OU "
            "BLING_CLIENT_SECRET ausente/errado."
        )


def _renovar_token_bling():
    """
    Renova o access_token do Bling v3 via grant_type=refresh_token.

    IMPORTANTE: o Bling ROTACIONA o refresh_token a cada renovação — o token
    antigo é invalidado e a resposta traz um refresh_token novo. Ele é guardado
    em memória (cfg.BLING_REFRESH_TOKEN) e no cofre em disco (se ativo).
    """
    refresh = _bling_refresh_disponivel()

    if not all([cfg.BLING_CLIENT_ID, cfg.BLING_CLIENT_SECRET, refresh]):
        _erro_bling_token(
            "Credenciais Bling ausentes para renovação "
            "(client_id/secret ou refresh_token)."
        )
        return None

    credenciais = base64.b64encode(
        f"{cfg.BLING_CLIENT_ID}:{cfg.BLING_CLIENT_SECRET}".encode()
    ).decode()

    try:
        r = request(
            "POST",
            "https://www.bling.com.br/Api/v3/oauth/token",
            headers={
                "Authorization": f"Basic {credenciais}",
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
            },
            timeout=25,
        )

        if r.status_code != 200:
            detalhe = ""
            try:
                corpo = r.json()
                detalhe = corpo.get("error_description") or corpo.get("error") or ""
                if isinstance(detalhe, dict):
                    detalhe = detalhe.get("description") or detalhe.get("message") or str(detalhe)
            except Exception:
                detalhe = (getattr(r, "text", "") or "")[:300]
            _erro_bling_token("Bling refresh falhou (HTTP %s): %s", r.status_code, detalhe)
            _dica_erro_refresh_bling(r.status_code, str(detalhe))
            return None

        tokens = r.json()

        access_token = tokens.get("access_token")
        expires_in = int(tokens.get("expires_in") or 21600)
        novo_refresh = tokens.get("refresh_token")

        if not access_token:
            _erro_bling_token("Bling refresh sem access_token na resposta.")
            return None

        _token_cache_bling["access_token"] = access_token
        # margem de 5 min antes do vencimento real
        _token_cache_bling["expires_at"] = time.time() + max(120, expires_in) - 300

        if novo_refresh:
            _bling_refresh_efetivo["valor"] = novo_refresh
            cfg.BLING_REFRESH_TOKEN = novo_refresh

        cfg.BLING_ACCESS_TOKEN = access_token

        # Persiste em disco (se o cofre estiver ativo) — resolve a rotação fora do Actions.
        _salvar_store_bling(
            access_token,
            novo_refresh or refresh,
            _token_cache_bling["expires_at"],
        )

        if os.getenv("GITHUB_ACTIONS") == "true":
            if sync_secrets_github(access_token, novo_refresh or refresh, prefix="BLING"):
                logger.info("Secrets BLING_* sincronizados no GitHub (rotação automática).")
            else:
                logger.error(
                    "Falha ao sincronizar BLING_* no GitHub após rotação — "
                    "o próximo refresh pode falhar até o sync funcionar."
                )

        logger.info("Token Bling renovado com sucesso")
        incrementar("token.renovado", tags=["provider:bling"])
        return access_token

    except ValueError as e:
        _erro_bling_token("Erro de parse da resposta do token Bling: %s", e)
        return None
    except Exception as e:
        incrementar("token.falha", tags=["provider:bling"])
        _erro_bling_token("Erro ao renovar token Bling: %s", e)
        return None


def get_token_bling(forcar: bool = False):
    """
    Retorna um access_token válido do Bling.

    - forcar=True   → tenta renovar imediatamente (usado após um 401).
    - cache válido  → devolve o token em cache.
    - sem cache     → devolve o BLING_ACCESS_TOKEN estático (sem chamada de rede).
    """
    now = time.time()

    _hidratar_cache_bling_do_store()

    if not forcar:
        if _token_cache_bling["access_token"] and now < _token_cache_bling["expires_at"]:
            return _token_cache_bling["access_token"]
        if not _token_cache_bling["access_token"]:
            return cfg.BLING_ACCESS_TOKEN or None

    novo = _renovar_token_bling()
    return novo or cfg.BLING_ACCESS_TOKEN or None


def renovar_token_bling_detalhado() -> dict:
    """
    Força a renovação e devolve os novos tokens (para o CLI/script local
    persistir o refresh_token rotacionado).
    """
    if not all([cfg.BLING_CLIENT_ID, cfg.BLING_CLIENT_SECRET, _bling_refresh_disponivel()]):
        return {"ok": False, "motivo": "credenciais Bling ausentes"}

    access = _renovar_token_bling()
    if not access:
        return {"ok": False, "motivo": "falha ao renovar (refresh expirado/inválido?)"}

    return {
        "ok": True,
        "access_token": access,
        "refresh_token": _bling_refresh_efetivo["valor"],
    }


def _amazon_store_path() -> Path | None:
    """
    Cofre opcional do token Amazon em disco (AMAZON_TOKEN_STORE).
    Mesmo papel do MAGALU_TOKEN_STORE para processos persistentes.
        AMAZON_TOKEN_STORE=dados/amazon_token.json
    """
    p = (os.getenv("AMAZON_TOKEN_STORE") or "").strip()
    return Path(p) if p else None


def _carregar_store_amazon() -> dict:
    p = _amazon_store_path()
    if not p or not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception as e:
        logger.error("Falha ao ler store Amazon (%s): %s", p, e)
        return {}


def _salvar_store_amazon(access_token: str, refresh_token: str | None, expires_at: float) -> None:
    p = _amazon_store_path()
    if not p:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(
                {
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "expires_at": expires_at,
                    "atualizado_em": time.time(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        logger.info("Tokens Amazon persistidos em %s", p)
    except Exception as e:
        logger.error("Falha ao gravar store Amazon (%s): %s", p, e)


def _hidratar_cache_amazon_do_store() -> None:
    if _token_cache_amazon["access_token"] is None:
        store = _carregar_store_amazon()
        if store.get("access_token"):
            _token_cache_amazon["access_token"] = store["access_token"]
            _token_cache_amazon["expires_at"] = store.get("expires_at", 0)
        if store.get("refresh_token"):
            _amazon_refresh_efetivo["valor"] = store["refresh_token"]


def _amazon_refresh_disponivel() -> str | None:
    if _amazon_refresh_efetivo["valor"] is None:
        _hidratar_cache_amazon_do_store()
    if _amazon_refresh_efetivo["valor"] is None:
        _amazon_refresh_efetivo["valor"] = (cfg.AMAZON_REFRESH_TOKEN or "").strip() or None
    return _amazon_refresh_efetivo["valor"]


def _renovar_token_amazon():
    """
    Renova access_token LWA da Amazon SP-API via refresh_token de longa duração.
    """
    refresh = _amazon_refresh_disponivel()
    if not all([cfg.AMAZON_LWA_CLIENT_ID, cfg.AMAZON_LWA_CLIENT_SECRET, refresh]):
        _erro_token_mp(
            "Credenciais Amazon ausentes para renovação "
            "(AMAZON_LWA_CLIENT_ID/SECRET ou AMAZON_REFRESH_TOKEN)."
        )
        return None

    body = urllib.parse.urlencode(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh,
            "client_id": cfg.AMAZON_LWA_CLIENT_ID,
            "client_secret": cfg.AMAZON_LWA_CLIENT_SECRET,
        }
    )

    try:
        r = request(
            "POST",
            "https://api.amazon.com/auth/o2/token",
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=25,
        )
        if r.status_code >= 400:
            _erro_token_mp(
                "Amazon refresh falhou (HTTP %s): %s",
                r.status_code,
                (r.text or "")[:500],
            )
            incrementar("token.falha", tags=["provider:amazon"])
            return None

        tokens = r.json()
        access_token = tokens.get("access_token")
        expires_in = int(tokens.get("expires_in") or 3600)
        novo_refresh = tokens.get("refresh_token")

        if not access_token:
            _erro_token_mp("Amazon refresh sem access_token na resposta.")
            return None

        _token_cache_amazon["access_token"] = access_token
        _token_cache_amazon["expires_at"] = time.time() + max(120, expires_in) - 300

        if novo_refresh:
            _amazon_refresh_efetivo["valor"] = novo_refresh
            cfg.AMAZON_REFRESH_TOKEN = novo_refresh

        cfg.AMAZON_ACCESS_TOKEN = access_token

        _salvar_store_amazon(
            access_token,
            novo_refresh or refresh,
            _token_cache_amazon["expires_at"],
        )

        if os.getenv("GITHUB_ACTIONS") == "true":
            if sync_secrets_github(access_token, novo_refresh or refresh, prefix="AMAZON"):
                logger.info("Secrets AMAZON_* sincronizados no GitHub.")
            else:
                logger.error("Falha ao sincronizar AMAZON_* no GitHub após renovação.")

        logger.info("Token Amazon renovado com sucesso")
        incrementar("token.renovado", tags=["provider:amazon"])
        return access_token

    except Exception as e:
        incrementar("token.falha", tags=["provider:amazon"])
        _erro_token_mp("Erro ao renovar token Amazon: %s", e)
        return None


def get_token_amazon(forcar: bool = False):
    """
    Retorna access_token LWA válido da Amazon.

    - forcar=True → tenta renovar imediatamente (ex.: após 401).
    - cache válido → devolve token em cache.
    - sem refresh configurado → devolve AMAZON_ACCESS_TOKEN estático.
    """
    _hidratar_cache_amazon_do_store()
    if not _canal_marketplace_operando("amazon"):
        logger.info("Token Amazon não renovado — canal fora de operação (spec.inativo).")
        return None

    now = time.time()

    if not forcar:
        if _token_cache_amazon["access_token"] and now < _token_cache_amazon["expires_at"]:
            return _token_cache_amazon["access_token"]
        if not _amazon_refresh_disponivel():
            return cfg.AMAZON_ACCESS_TOKEN or None

    novo = _renovar_token_amazon()
    return novo or cfg.AMAZON_ACCESS_TOKEN or None


def tokens_amazon_atuais() -> dict:
    """Tokens Amazon mais recentes em memória — sem disparar nova renovação."""
    return {
        "access_token": _token_cache_amazon["access_token"] or cfg.AMAZON_ACCESS_TOKEN,
        "refresh_token": _amazon_refresh_efetivo["valor"] or cfg.AMAZON_REFRESH_TOKEN,
    }


def garantir_tokens_marketplaces() -> dict[str, bool]:
    """
    Renova caches em sequência (útil na entrada de agentes longos).
    Retorna mapa marketplace -> conseguiu token válido ou renovou.
    """
    out: dict[str, bool] = {}

    ml = get_token_ml()
    out["mercadolivre"] = bool(ml)

    sp = get_token_shopee()
    out["shopee"] = bool(sp)

    mg = get_token_magalu()
    out["magalu"] = bool(mg)

    bl = get_token_bling()
    out["bling"] = bool(bl)

    amz = get_token_amazon()
    out["amazon"] = bool(amz)

    return out


def renovar_todos_tokens() -> dict[str, dict]:
    """
    Força uma tentativa de renovação para cada marketplace suportado.
    Usado pelo script CLI / Actions para validar credenciais.

    Magalu renova mesmo com spec/toggle inativo: o refresh morre se ficar
    parado, e o canal só liga depois da fase 3 do ML. Chat/API continuam
    bloqueados em skip_se_spec_inativo / canal_em_operacao.
    """
    _ultimo_erro_token.clear()

    ml = _renovar_token_ml()
    if _canal_marketplace_operando("shopee"):
        sp = _renovar_token_shopee()
    else:
        sp = None
        _registrar_erro_token("shopee", "canal fora de operação")
    mg = _renovar_token_magalu()
    if _canal_marketplace_operando("amazon"):
        amz = _renovar_token_amazon()
    else:
        amz = None
        _registrar_erro_token("amazon", "canal fora de operação")
    # Bling NÃO entra aqui: é renovado separadamente (renovar_token_bling_detalhado),
    # pois o refresh_token rotaciona e seria consumido duas vezes.

    def _payload(nome: str, token) -> dict:
        if token:
            return {"ok": True}
        motivo = ultimo_erro_token(nome) or "falha na renovação (sem detalhe do provedor)"
        payload = {"ok": False, "motivo": motivo}
        if nome == "magalu":
            erro_mg = ultimo_erro_magalu()
            if erro_mg.get("motivo"):
                payload["motivo"] = erro_mg["motivo"]
            if erro_mg.get("campo"):
                payload["campo"] = erro_mg["campo"]
        return payload

    return {
        "mercadolivre": _payload("mercadolivre", ml),
        "shopee": _payload("shopee", sp),
        "magalu": _payload("magalu", mg),
        "amazon": _payload("amazon", amz),
    }
