"""Conversao cambial USD -> BRL.

Modos:
- ``LIGA_USD_BRL_RATE=<float>`` (default 5.20): taxa fixa.
- ``LIGA_USD_BRL_RATE=auto``: busca cotacao ao vivo na AwesomeAPI
  (https://economia.awesomeapi.com.br/json/last/USD-BRL). Fallback
  silencioso para DEFAULT_USD_BRL_RATE se a API falhar.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.request

logger = logging.getLogger(__name__)

DEFAULT_USD_BRL_RATE = 5.20
# Fora disto a entrega avisa (ex.: "52" no lugar de "5.2" aprovaria tudo).
PLAUSIBLE_RATE = (3.0, 10.0)
LIVE_RATE_URL = "https://economia.awesomeapi.com.br/json/last/USD-BRL"
LIVE_RATE_TIMEOUT = 8
USER_AGENT = "liga-pokemon-scanner/0.1"


def _parse_rate(raw: str) -> float:
    """Aceita "5.35" e "5,35" (como se escreve aqui): a virgula era tratada como
    erro e a margem saia no cambio fixo."""
    return float(raw.replace(",", "."))


def get_exchange_rate() -> float:
    raw = os.environ.get("LIGA_USD_BRL_RATE", "").strip()
    if not raw:
        return DEFAULT_USD_BRL_RATE
    if raw.lower() == "auto":
        rate = _fetch_live_rate()
        if rate is not None:
            return rate
        logger.warning("AwesomeAPI indisponivel; usando fallback %.2f", DEFAULT_USD_BRL_RATE)
        return DEFAULT_USD_BRL_RATE
    try:
        rate = _parse_rate(raw)
    except ValueError:
        logger.warning("LIGA_USD_BRL_RATE=%r invalido; usando fallback %.2f", raw, DEFAULT_USD_BRL_RATE)
        return DEFAULT_USD_BRL_RATE
    if not 0 < rate < float("inf"):  # rejeita 0, negativo, NaN e infinito — cambio nao positivo corromperia toda margem
        logger.warning("LIGA_USD_BRL_RATE=%r nao positivo; usando fallback %.2f", raw, DEFAULT_USD_BRL_RATE)
        return DEFAULT_USD_BRL_RATE
    return rate


def exchange_rate_warning(rate: float) -> str:
    """Aviso p/ a entrega quando a margem saiu do cambio fixo 5.20 sem ninguem
    ter pedido: env ausente/invalida ou cotacao ao vivo fora do ar. '' se ok."""
    raw = os.environ.get("LIGA_USD_BRL_RATE", "").strip()
    if not PLAUSIBLE_RATE[0] <= rate <= PLAUSIBLE_RATE[1]:
        return (f"Câmbio de R${rate:.2f} por dólar parece erro de digitação: confira "
                "antes de usar as margens.")
    if rate != DEFAULT_USD_BRL_RATE:
        return ""
    if raw.lower() == "auto":
        why = "a cotação ao vivo falhou"
    else:
        try:
            if _parse_rate(raw) == rate:
                return ""       # taxa escolhida pelo operador
        except ValueError:
            pass
        why = "nenhuma cotação foi definida"
    return (f"Câmbio FIXO de R${rate:.2f} por dólar ({why}): não é a cotação de "
            "hoje e muda todas as margens.")


def _fetch_live_rate() -> float | None:
    try:
        req = urllib.request.Request(LIVE_RATE_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=LIVE_RATE_TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        # Best-effort: qualquer falha (timeout, conexao resetada no meio do
        # read, payload nao-UTF8/JSON invalido) cai no fallback silencioso.
        logger.warning("AwesomeAPI falhou: %s", exc)
        return None
    entry = payload.get("USDBRL") if isinstance(payload, dict) else None
    if not entry:
        return None
    bid = entry.get("bid")
    try:
        rate = float(bid)
    except (TypeError, ValueError):
        return None
    # Cotacao nao positiva (ou NaN) e dado quebrado da API — cai no fallback.
    return rate if rate > 0 else None


def convert_usd_to_brl(amount_usd: float, rate: float | None = None) -> float:
    if rate is None:
        rate = get_exchange_rate()
    return round(amount_usd * rate, 2)
