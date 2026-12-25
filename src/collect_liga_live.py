"""CLI do coletor AO VIVO da Liga Pokemon.

Comando unico que faz tudo: abre o Chrome (janela visivel), coleta as
ofertas EN+NM dos sets pedidos, salva o data/liga_offers.csv (formato que
o pipeline e o scanner integrado ja leem) e roda o relatorio completo
(precos do TCGplayer na versao da carta + margem + reports/).

Uso tipico:

    # scan completo de um set (Chrome abre na tela — nao feche a janela):
    .venv\\Scripts\\python.exe src\\collect_liga_live.py --sets PRE

    # varios sets:
    .venv\\Scripts\\python.exe src\\collect_liga_live.py --sets PRE SSP JTG

    # smoke rapido (so as primeiras 25 cartas da listagem):
    .venv\\Scripts\\python.exe src\\collect_liga_live.py --sets PRE --max-cards 25

    # retomar um scan que caiu no meio:
    .venv\\Scripts\\python.exe src\\collect_liga_live.py --sets PRE --resume

    # so coletar (sem rodar o relatorio TCG no final):
    .venv\\Scripts\\python.exe src\\collect_liga_live.py --sets PRE --no-report

Sets fora da lista conhecida: --sets "XYZ=Nome Do Set Em Ingles".
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.collectors.liga_live import (
    DEFAULT_CSV_PATH,
    DEFAULT_STATE_PATH,
    ED_SETS,
    LigaBlockedError,
    LigaDomChangedError,
    collect_live,
    resolve_sets,
    write_offers_csv,
)


def _set_aside_old_csv(path: Path) -> None:
    """Coleta falhou: o CSV padrao que ficou la e de OUTRA coleta, e o relatorio
    (e o scanner integrado) leria como se fosse desta. Sai do caminho, sem apagar.
    CSV em outro endereco, escolhido pelo operador, so e avisado."""
    if not path.exists():
        return
    if path.resolve() != DEFAULT_CSV_PATH.resolve():
        print(f"ATENCAO: {path} e de uma coleta ANTERIOR, nao desta.", file=sys.stderr)
        return
    old = path.with_name(f"{path.stem}_anterior_{datetime.now():%Y%m%d_%H%M%S}{path.suffix}")
    try:
        path.replace(old)
    except OSError as exc:   # aberto no Excel, por exemplo
        print(f"ATENCAO: {path} e de uma coleta ANTERIOR e nao pude tira-lo do "
              f"lugar ({exc}). Nao use este arquivo.", file=sys.stderr)
        return
    print(f"ATENCAO: o CSV que estava em {path} era de uma coleta ANTERIOR; "
          f"foi renomeado para {old.name}.", file=sys.stderr)


def main() -> int:
    # Console Windows pode estar em cp1252; nomes de carta tem acento.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    parser = argparse.ArgumentParser(
        description="Coletor ao vivo da Liga Pokemon (Chrome headful + patchright).",
        epilog="Sets conhecidos: " + ", ".join(sorted(ED_SETS)),
    )
    parser.add_argument(
        "--sets", nargs="+", required=True,
        help="codigos de set da Liga (ex.: PRE SSP), nome em ingles entre aspas "
             "(ex.: \"Pitch Black\") ou CODIGO=Nome Em Ingles",
    )
    parser.add_argument(
        "--max-cards", type=int, default=None,
        help="limita as N primeiras cartas de cada set (smoke/teste)",
    )
    parser.add_argument(
        "--min-price", type=float, default=50.0,
        help="piso de preco em R$ p/ pre-filtro da listagem (default 50)",
    )
    parser.add_argument(
        "--resume", action="store_true",
        help="retoma do checkpoint (ver --state) em vez de recomecar",
    )
    parser.add_argument(
        "--state", type=Path, default=DEFAULT_STATE_PATH,
        help=f"arquivo da retomada (default {DEFAULT_STATE_PATH}); com outro caminho, "
             "a coleta nao mexe na retomada de uma coleta interrompida",
    )
    parser.add_argument(
        "--headless", action="store_true",
        help="Chrome invisivel (AVISO: o Cloudflare costuma barrar headless; "
             "o padrao headful e o que funciona)",
    )
    parser.add_argument(
        "--csv", type=Path, default=DEFAULT_CSV_PATH,
        help=f"onde salvar o CSV de ofertas (default {DEFAULT_CSV_PATH})",
    )
    parser.add_argument(
        "--no-report", action="store_true",
        help="so coleta e salva o CSV; nao roda o relatorio TCG no final",
    )
    args = parser.parse_args()

    try:
        sets = resolve_sets(args.sets)
    except ValueError as exc:
        parser.error(str(exc))

    print(f"Sets: {', '.join(n if c.startswith('?') else f'{c} ({n})' for c, n in sets.items())}")
    print("O Chrome vai abrir numa janela visivel — NAO FECHE a janela.")
    print(f"Checkpoint: {args.state} (use --resume se o scan cair)")

    try:
        offers = collect_live(
            sets,
            min_price=args.min_price,
            max_cards_per_set=args.max_cards,
            headless=args.headless,
            resume=args.resume,
            state_path=args.state,
        )
    except (LigaBlockedError, LigaDomChangedError) as exc:
        print(f"\nFALHA HONESTA: {exc}", file=sys.stderr)
        print("Nenhum preco foi inventado. Veja a evidencia em data/debug/.",
              file=sys.stderr)
        _set_aside_old_csv(args.csv)
        return 2
    except Exception as exc:
        # Queda de rede, tempo esgotado, Chrome fechado: tambem e coleta que
        # falhou, e o CSV antigo nao pode ficar no lugar.
        logging.exception("coleta interrompida")
        print(f"\nFALHA: a coleta parou ({type(exc).__name__}: {exc}). "
              "O que ja foi lido esta salvo; use --resume.", file=sys.stderr)
        _set_aside_old_csv(args.csv)
        return 2

    if not offers:
        print("\nNenhuma oferta EN+NM coletada (nada acima do piso?). "
              "CSV nao atualizado.")
        for note in getattr(offers, "notes", []):
            print(f"ATENCAO: {note}")
        _set_aside_old_csv(args.csv)
        return 1

    csv_path = write_offers_csv(offers, args.csv)
    print(f"\n{len(offers)} ofertas EN+NM salvas em {csv_path}")

    if args.no_report:
        print("(--no-report: pulei o relatorio TCG; rode depois com "
              "LIGA_OFFERS_SOURCE=csv LIGA_TCG_SOURCE=tcgplayer python src/main.py)")
        return 0

    print("\nRodando o relatorio (precos do TCGplayer)...")
    os.environ["LIGA_OFFERS_SOURCE"] = "csv"
    os.environ["LIGA_OFFERS_CSV"] = str(csv_path)
    # oferta real nunca contra preco de exemplo (env vazia ou "mock" esquecida)
    if os.environ.get("LIGA_TCG_SOURCE", "").strip() in ("", "mock"):
        os.environ["LIGA_TCG_SOURCE"] = "tcgplayer"
    # Coleta nova usa cambio do dia (DELIVERY_CHAT.md); taxa fixa so se o
    # operador definir a env. Se a cotacao falhar, a tabela avisa.
    if not os.environ.get("LIGA_USD_BRL_RATE", "").strip():
        os.environ["LIGA_USD_BRL_RATE"] = "auto"
    from src.main import run
    run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
