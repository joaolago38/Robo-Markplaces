"""
Diagnóstico seguro da renovação de tokens.

Imprime origem (Secrets do Actions ou .env local), presença e impressão
digital de cada credencial. Nunca imprime o valor completo.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

CANAL_MAGALU_MARKETPLACE = "9fe0d853-732b-4e4a-a0b0-cff988ed043d"

GRUPOS_CREDENCIAIS: dict[str, list[str]] = {
    "mercadolivre": [
        "ML_CLIENT_ID",
        "ML_CLIENT_SECRET",
        "ML_REFRESH_TOKEN",
        "ML_ACCESS_TOKEN",
        "ML_SELLER_ID",
    ],
    "magalu": [
        "MAGALU_CLIENT_ID",
        "MAGALU_CLIENT_SECRET",
        "MAGALU_REFRESH_TOKEN",
        "MAGALU_ACCESS_TOKEN",
        "MAGALU_CHANNEL_ID",
        "MAGALU_MERCHANT_ID",
        "MAGALU_SELLER_ID",
    ],
    "shopee": [
        "SHOPEE_PARTNER_ID",
        "SHOPEE_PARTNER_KEY",
        "SHOPEE_SHOP_ID",
        "SHOPEE_REFRESH_TOKEN",
        "SHOPEE_ACCESS_TOKEN",
    ],
    "amazon": [
        "AMAZON_LWA_CLIENT_ID",
        "AMAZON_LWA_CLIENT_SECRET",
        "AMAZON_REFRESH_TOKEN",
        "AMAZON_ACCESS_TOKEN",
    ],
    "meta": ["META_APP_ID", "META_APP_SECRET", "META_ACCESS_TOKEN"],
    "bling": [
        "BLING_CLIENT_ID",
        "BLING_CLIENT_SECRET",
        "BLING_REFRESH_TOKEN",
        "BLING_ACCESS_TOKEN",
    ],
}

_OBRIGATORIAS = {
    "mercadolivre": ["ML_CLIENT_ID", "ML_CLIENT_SECRET", "ML_REFRESH_TOKEN"],
    "magalu": ["MAGALU_CLIENT_ID", "MAGALU_CLIENT_SECRET", "MAGALU_REFRESH_TOKEN"],
    "shopee": ["SHOPEE_PARTNER_ID", "SHOPEE_PARTNER_KEY", "SHOPEE_SHOP_ID"],
    "amazon": ["AMAZON_LWA_CLIENT_ID", "AMAZON_LWA_CLIENT_SECRET", "AMAZON_REFRESH_TOKEN"],
    "meta": ["META_APP_ID", "META_APP_SECRET", "META_ACCESS_TOKEN"],
    "bling": ["BLING_CLIENT_ID", "BLING_CLIENT_SECRET", "BLING_REFRESH_TOKEN"],
}


def origem_execucao(root: Path | None = None) -> str:
    if os.getenv("GITHUB_ACTIONS") == "true":
        return "GitHub Actions — esta execução leu os Secrets do repositório"
    base = root or Path(__file__).resolve().parent.parent
    if (base / ".env").exists():
        return "local — esta execução leu o arquivo .env"
    return "local — arquivo .env ausente; valores lidos do ambiente"


def fingerprint(valor: str) -> str:
    texto = (valor or "").strip()
    if not texto:
        return "vazio"
    digest = hashlib.sha256(texto.encode("utf-8")).hexdigest()[:10]
    return f"tam={len(texto)} fp={digest}"


def _problemas_valor(bruto: str | None) -> list[str]:
    if bruto is None:
        return ["ausente"]
    if bruto != bruto.strip():
        problemas = ["espaco_nas_pontas"]
    else:
        problemas = []
    texto = bruto.strip()
    if not texto:
        problemas.append("vazio")
        return problemas
    if texto == "...":
        problemas.append("placeholder")
    if len(texto) >= 2 and texto[0] == texto[-1] and texto[0] in {"'", '"'}:
        problemas.append("aspas")
    return problemas


def estado_variavel(nome: str) -> dict:
    bruto = os.environ.get(nome)
    problemas = _problemas_valor(bruto)
    texto = (bruto or "").strip()
    if "ausente" in problemas:
        status = "ausente"
    elif "vazio" in problemas:
        status = "vazio"
    elif "placeholder" in problemas:
        status = "placeholder"
    else:
        status = "preenchido"
    return {
        "nome": nome,
        "status": status,
        "fingerprint": fingerprint(texto),
        "problemas": problemas,
    }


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


def _jwt_magalu(tok: str) -> dict:
    payload = _payload_jwt(tok)
    if not payload:
        return {"jwt": False}
    exp = payload.get("exp")
    expirado = None
    exp_iso = ""
    if isinstance(exp, (int, float)):
        expirado = datetime.now(timezone.utc).timestamp() >= float(exp)
        exp_iso = datetime.fromtimestamp(float(exp), timezone.utc).isoformat()
    return {
        "jwt": True,
        "azp": str(payload.get("azp") or "").strip(),
        "tenant": str(payload.get("tenant") or "").strip(),
        "tenant_title": str(payload.get("tenant_title") or "").strip(),
        "exp_utc": exp_iso,
        "expirado": expirado,
    }


def diagnostico_magalu() -> dict:
    client_id = (os.getenv("MAGALU_CLIENT_ID") or "").strip()
    access = (os.getenv("MAGALU_ACCESS_TOKEN") or "").strip()
    channel = (os.getenv("MAGALU_CHANNEL_ID") or "").strip()
    merchant = (os.getenv("MAGALU_MERCHANT_ID") or "").strip()
    seller = (os.getenv("MAGALU_SELLER_ID") or "").strip()
    jwt = _jwt_magalu(access)
    avisos: list[str] = []

    if jwt.get("jwt") and jwt.get("azp") and client_id and jwt["azp"] != client_id:
        avisos.append(
            "MAGALU_ACCESS_TOKEN foi emitido para outro Client ID "
            "(claim azp diferente de MAGALU_CLIENT_ID)"
        )
    if jwt.get("expirado") is True:
        avisos.append("MAGALU_ACCESS_TOKEN expirado")
    tenant = str(jwt.get("tenant") or "")
    if channel and channel == CANAL_MAGALU_MARKETPLACE:
        avisos.append(
            "MAGALU_CHANNEL_ID está com o UUID fixo do canal Magazine Luiza; "
            "o valor esperado é o tenant GENPUB..."
        )
    if merchant and merchant == CANAL_MAGALU_MARKETPLACE:
        avisos.append(
            "MAGALU_MERCHANT_ID está com o UUID fixo do canal Magazine Luiza; "
            "use o mesmo GENPUB... de MAGALU_CHANNEL_ID"
        )
    if tenant and channel and channel != tenant and channel != CANAL_MAGALU_MARKETPLACE:
        avisos.append("MAGALU_CHANNEL_ID diferente do tenant do MAGALU_ACCESS_TOKEN")
    if tenant and merchant and merchant != tenant and merchant != CANAL_MAGALU_MARKETPLACE:
        avisos.append("MAGALU_MERCHANT_ID diferente do tenant do MAGALU_ACCESS_TOKEN")
    if not seller or seller == "...":
        avisos.append("MAGALU_SELLER_ID vazio")

    return {
        "variaveis": [estado_variavel(nome) for nome in GRUPOS_CREDENCIAIS["magalu"]],
        "jwt": jwt,
        "avisos": avisos,
        "client_id_fp": fingerprint(client_id),
    }


def classificar_falha_magalu(status: int = 0, corpo: str = "", motivo: str = "") -> dict:
    texto = f"{corpo} {motivo}".lower()
    if "invalid_client" in texto or status == 401:
        return {
            "item": "magalu",
            "campo": "MAGALU_CLIENT_ID ou MAGALU_CLIENT_SECRET",
            "motivo": (
                "Magalu recusou o client (invalid_client). "
                "O Client ID ou o Client Secret do Secret/ambiente não confere com a aplicação."
            ),
        }
    if "invalid_grant" in texto:
        return {
            "item": "magalu",
            "campo": "MAGALU_REFRESH_TOKEN",
            "motivo": (
                "Magalu recusou o refresh token (invalid_grant). "
                "O MAGALU_REFRESH_TOKEN está expirado, revogado ou já foi usado."
            ),
        }
    if "cooldown" in texto:
        return {
            "item": "magalu",
            "campo": "MAGALU_REFRESH_TOKEN",
            "motivo": motivo or "refresh Magalu em cooldown após invalid_grant",
        }
    if "gh_token" in texto or "não grava secret" in texto or "nao grava secret" in texto:
        return {
            "item": "magalu",
            "campo": "GH_TOKEN",
            "motivo": motivo or "GH_TOKEN sem permissão secrets:write",
        }
    vazios = [
        nome
        for nome in _OBRIGATORIAS["magalu"]
        if estado_variavel(nome)["status"] != "preenchido"
    ]
    if vazios or "ausentes" in texto:
        campos = vazios or ["MAGALU_CLIENT_ID", "MAGALU_CLIENT_SECRET", "MAGALU_REFRESH_TOKEN"]
        return {
            "item": "magalu",
            "campo": ", ".join(campos),
            "motivo": motivo or ("credencial Magalu ausente ou vazia: " + ", ".join(campos)),
        }
    return {
        "item": "magalu",
        "campo": "MAGALU_*",
        "motivo": motivo or (f"HTTP {status}" if status else "falha na renovação Magalu"),
    }


def linhas_diagnostico(root: Path | None = None) -> list[str]:
    linhas = [
        "",
        "[Diagnóstico de credenciais]",
        f"  origem: {origem_execucao(root)}",
        "  valores secretos não são impressos; fp é a impressão digital para comparar local e Actions",
    ]
    for item, nomes in GRUPOS_CREDENCIAIS.items():
        linhas.append(f"  [{item}]")
        obrigatorias = set(_OBRIGATORIAS.get(item, []))
        for nome in nomes:
            estado = estado_variavel(nome)
            extra = ""
            if estado["problemas"] and estado["status"] == "preenchido":
                extra = " problemas=" + ",".join(estado["problemas"])
            marca = "obrigatoria" if nome in obrigatorias else "opcional"
            linhas.append(
                f"    {nome}: {estado['status']} {estado['fingerprint']} ({marca}){extra}"
            )
        if item == "magalu":
            diag = diagnostico_magalu()
            jwt = diag["jwt"]
            if jwt.get("jwt"):
                linhas.append(
                    "    JWT access: "
                    f"azp_fp={fingerprint(str(jwt.get('azp') or ''))} "
                    f"tenant={jwt.get('tenant') or '-'} "
                    f"titulo={jwt.get('tenant_title') or '-'} "
                    f"exp_utc={jwt.get('exp_utc') or '-'} "
                    f"expirado={jwt.get('expirado')}"
                )
            elif (os.getenv("MAGALU_ACCESS_TOKEN") or "").strip():
                linhas.append("    JWT access: token presente, mas não é um JWT legível")
            for aviso in diag["avisos"]:
                linhas.append(f"    AVISO: {aviso}")
    return linhas
