"""Exporta as ofertas do checkpoint (data/liga_live_state.json) pro CSV canonico.

Uso: entrega PARCIAL de um scan pausado — o collect_liga_live.py so escreve o
CSV no fim do run; quando o operador pede resultados parciais, as ofertas ja
coletadas moram no checkpoint. Reusa LigaOffer + write_offers_csv do proprio
coletor (mesmo formato, mesmo header), nunca monta formato proprio.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.collectors.liga_live import (
    DEFAULT_CSV_PATH, DEFAULT_STATE_PATH, ScanState, write_offers_csv)


def main() -> int:
    state = ScanState(DEFAULT_STATE_PATH)
    state.data = json.loads(Path(DEFAULT_STATE_PATH).read_text(encoding="utf-8"))
    if state.data.get("rule") != ScanState.RULE:
        print("Checkpoint gravado por outra regra de versão: refaça a leitura. Nada exportado, "
              "e o checkpoint fica como está.", file=sys.stderr)
        return 1
    offers = state.offers()   # traz junto os avisos do que nao foi lido
    if not offers:
        print("Nenhuma oferta 'ok' no checkpoint — nada exportado.", file=sys.stderr)
        return 1
    if not state.data.get("finished"):
        offers.notes.append("COLETA PARCIAL: scan interrompido, faltam cartas da Liga.")
    path = write_offers_csv(offers, DEFAULT_CSV_PATH)
    print(f"{len(offers)} ofertas exportadas do checkpoint para {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
