"""Entrada do scanner. Roda o pipeline e gera CSV + JSON em reports/."""
from __future__ import annotations

import csv
import json
import os
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

# Permite executar diretamente com `python src/main.py` sem instalar como pacote.
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.collectors.liga_pokemon import fetch_offers
from src.collectors.tcgplayer import fetch_reference_prices
from src.matching.card_matcher import Comparison, match_cards
from src.pricing.currency import exchange_rate_warning, get_exchange_rate

MAX_TABLE_AGE_DAYS = 3   # a tabela e diaria; mais velha que isso, avisa
REPORTS_DIR = _PROJECT_ROOT / "reports"


def run() -> list[Comparison]:
    rate = get_exchange_rate()
    liga_source = os.environ.get("LIGA_OFFERS_SOURCE", "mock")
    liga = fetch_offers(source=liga_source)
    tcg_source = os.environ.get("LIGA_TCG_SOURCE", "mock")
    queries = (
        [(o.card_name, o.set_name, o.card_number) for o in liga]
        if tcg_source == "pokemontcg"
        else None
    )
    if tcg_source == "tcgplayer":
        comparisons = _match_by_version(liga, rate)
    else:
        tcg = fetch_reference_prices(source=tcg_source, queries=queries)
        comparisons = match_cards(liga, tcg, rate)
    comparisons.notes = (_run_notes(liga, liga_source, tcg_source, rate)
                         + comparisons.notes)

    REPORTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    _write_json(comparisons, REPORTS_DIR / f"report_{stamp}.json")
    _write_csv(comparisons, REPORTS_DIR / f"report_{stamp}.csv")
    _write_xlsx(comparisons, REPORTS_DIR / f"report_{stamp}.xlsx")
    _print_summary(comparisons, rate)
    return comparisons


def _match_by_version(liga, rate: float):
    """Referencia na versao certa da carta (tcgcsv); colecao que nao carregar la
    usa a pokemontcg.io, como antes."""
    from src.collectors.tcgcsv import resolve_offers

    found = resolve_offers(liga)
    backup = [(liga[i].card_name, liga[i].set_name, liga[i].card_number)
              for i in found.leftover]
    refs = (fetch_reference_prices(source="pokemontcg", queries=list(dict.fromkeys(backup)))
            if backup else [])
    comparisons = match_cards(liga, refs, rate, resolved=found.by_offer)
    comparisons.notes = found.notes
    if found.by_offer:
        day = (datetime.strptime(found.prices_date, "%Y-%m-%d").strftime("%d/%m/%Y")
               if found.prices_date else "data não informada")
        comparisons.reference_info = (
            f"Preço de referência: valor de mercado do TCGplayer, tabela diária de {day}.")
        if found.prices_date and (datetime.now() - datetime.strptime(
                found.prices_date, "%Y-%m-%d")).days > MAX_TABLE_AGE_DAYS:
            comparisons.notes.append(
                f"A tabela de preços do TCGplayer está parada desde {day}: as margens "
                "podem não valer hoje.")
    return comparisons


def _run_notes(offers, liga_source: str, tcg_source: str, rate: float) -> list[str]:
    """Ressalvas que mudam a leitura da tabela: o que nao foi lido, ofertas
    velhas, referencia fora do ar e cambio fixo. Vazio = nada a ressalvar."""
    if liga_source == "mock":
        return ["DADOS DE EXEMPLO: ofertas e preços fictícios, só para testar o "
                "programa. Nenhuma linha abaixo existe na Liga."]
    notes = list(getattr(offers, "notes", []))
    if tcg_source == "mock":
        notes.append("Preços de referência de EXEMPLO (fictícios): as margens não "
                     "valem. Rode com LIGA_TCG_SOURCE=tcgplayer.")
    if liga_source == "csv":
        from src.collectors.liga_pokemon import csv_notes
        notes += csv_notes()
    if tcg_source in ("pokemontcg", "tcgplayer"):
        from src.collectors.pokemontcg import failed_queries
        if failed_queries:
            notes.append(f"{len(failed_queries)} consulta(s) de preço ao TCGplayer "
                         "falharam (rede/limite): essas cartas estão sem o preço "
                         "próprio; confira se aparecerem em \"A conferir\" ou \"sem "
                         "preço de referência\".")
    fx = exchange_rate_warning(rate)
    return notes + ([fx] if fx else [])


def _write_json(items: list[Comparison], path: Path) -> None:
    payload = [asdict(item) for item in items]
    with path.open("w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=2)


def _write_csv(items: list[Comparison], path: Path) -> None:
    if not items:
        path.write_text("", encoding="utf-8")
        return
    fieldnames = list(asdict(items[0]).keys())
    with path.open("w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fieldnames)
        writer.writeheader()
        for item in items:
            writer.writerow(asdict(item))


def _write_xlsx(items: list[Comparison], path: Path) -> None:
    try:
        from src.reporting.xlsx import write_xlsx
        write_xlsx(items, path)
    except ImportError:
        print("[aviso] openpyxl ausente; pulando geracao do XLSX. Rode: pip install openpyxl")


def _print_summary(items: list[Comparison], rate: float) -> None:
    """Imprime a ENTREGA canonica: a tabela markdown (terminal/chat).

    A entrega de um scan e SEMPRE esta tabela markdown — formato canonico
    da frota (espelho do myp_summary.py): 3 buckets, links clicaveis
    `[oferta](url) · [TCG](url)`, Carta = nome + numero, e TODOS os deals
    (nao amostra). NUNCA montar a mao; usar sempre este gerador. Os
    arquivos em reports/ sao subproduto local.
    """
    from src.reporting.markdown import build_markdown
    print(build_markdown(items, rate))


if __name__ == "__main__":
    # Console Windows pode estar em cp1252; a tabela de entrega tem emoji e
    # "≥" (mesmo guard do collect_liga_live.py — sem ele o print final crasha).
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    run()
