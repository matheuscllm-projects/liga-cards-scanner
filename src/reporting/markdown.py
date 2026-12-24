"""Gerador da tabela markdown de ENTREGA (a saida canonica do scanner).

O resultado de um scan da Liga e entregue ao operador como tabela markdown
no chat (terminal ou app) — NUNCA como arquivo .xlsx/.csv por padrao (regra
cross-scanner do operador, 2026-06-06). Esta tabela e a fonte unica de
verdade da entrega: ela NUNCA deve ser montada a mao.

Formato canonico da frota (2026-07-02): espelho do bucket limpo do
`myp_summary.py` (repo myp-arbitrage-scanner), em 3 listas:

- 🟢 Aprovados (match exato)
- ❌ Reprovados (margem < minima ou preco < piso) — mantem o invariante da
  frota de mostrar TODAS as linhas, nao amostra curada
- ⚠️ A conferir (match < 1.00) — fora do calculo de arbitragem: sem margem,
  ROI, diferenca, ranking nem total (dono, 24/12/2026); coluna `Match` com o motivo

Colunas (identicas ao MYP, adaptadas a Liga):

    | # | Margem venda % | ROI aquisição % | Liga R$ | TCG US$ | Dif | Carta | Set | Raridade |
    | Cond | Qtd | Links |

- **Carta**: nome + numero SEM `#` (ex. ``Umbreon ex 161``), estilo MYP.
- **Dif**: lucro bruto em R$ (`TCG R$ − Liga R$`).
- **Raridade** / **Qtd**: `—` (a Liga nao expoe raridade nem estoque).
- **Cond**: `NM` literal (invariante NM-only do coletor).
- **Links**: ``[oferta](url) · [TCG](url)`` — clicaveis, SEMPRE os dois
  lados quando existirem (oferta na Liga + referencia TCGplayer).

Piso de preco (R$50) e um filtro de relevancia que vale SO para cartas
avulsas — produtos selados NAO tem piso (e nem sao escopo deste scanner;
selados moram no repo sealed-scanner).
"""
from __future__ import annotations

from .chat_format import reference_price

from collections import Counter
from typing import TYPE_CHECKING
from urllib.parse import quote

if TYPE_CHECKING:  # evita import circular em runtime
    from src.matching.card_matcher import Comparison

_HEADER = (
    "| # | Margem venda % | ROI aquisição % | Liga R$ | TCG US$ | Dif | Carta | Set | "
    "Raridade | Cond | Qtd | Links |"
)
_SEP = "|---|---:|---:|---:|---:|---:|---|---|---|---|---:|---|"
_HEADER_MATCH = _HEADER + " Match |"
_SEP_MATCH = _SEP + "---:|"


def fmt_brl(v: float | None) -> str:
    """Formata valor BRL pra display (R$1.234,56). '—' se ausente.

    Truque de replace portado do myp_summary.py — independe de locale
    (locale.setlocale quebraria no CI ubuntu)."""
    if v is None:
        return "—"
    try:
        return f"R${float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (ValueError, TypeError):
        return "—"


def fmt_usd(v: float | None) -> str:
    """Formata valor USD pra display (US$1,234.56). '—' se ausente."""
    if v is None:
        return "—"
    try:
        return f"US${float(v):,.2f}"
    except (ValueError, TypeError):
        return "—"


def fmt_pct(v: float | None) -> str:
    """Formata margem pra display (95.0%). '—' se ausente.

    ATENCAO: `Comparison.margin_percent` JA E percentual (95.0) — diferente
    do MYP, onde a margem e fracao e o fmt_pct multiplica por 100. NAO
    adicionar `*100` aqui (inflaria a margem 100x)."""
    if v is None:
        return "—"
    try:
        return f"{float(v):.1f}%"
    except (ValueError, TypeError):
        return "—"


def carta_label(name: str, number: str = "") -> str:
    """Coluna `Carta` = nome + numero numa string so ('Umbreon ex 161').

    Estilo MYP: sem `#`. Se o numero ja esta contido no nome, nao duplica."""
    name = (name or "").strip()
    num = (number or "").strip()
    # palavra inteira: "2" esta em "Porygon2" mas nao e o numero da carta
    if num and num not in name.replace("(", " ").replace(")", " ").replace("/", " ").replace("#", " ").split():
        return f"{name} {num}"
    return name


def _md_url(url: str) -> str:
    """Percent-encoda a URL pra ser clicavel em `[label](url)`: espacos, aspas
    e PARENTESES crus ((ING), (Kit Pre-Lancamento)) viram %XX sem re-encodar
    %XX existentes. Em markdown o `)` cru fecha o link no primeiro parentese e
    o wrap `<url>` nao e respeitado por todo renderizador (oferta truncada no
    remote-control, operador 2026-08-04 — mesmo fix do sealed snapshot.md_link)."""
    return quote(url, safe="%/?&=:+,*")


def _links(c: "Comparison") -> str:
    """Celula de links clicaveis: oferta na Liga + referencia TCGplayer.

    Formato canonico cross-scanner: `[oferta](url) · [TCG](url)`. Emite so
    os links que existirem; '—' se nenhum. NUNCA inventa URL."""
    parts = []
    if c.liga_url:
        parts.append(f"[oferta]({_md_url(c.liga_url)})")
    if c.tcg_url:
        parts.append(f"[TCG]({_md_url(c.tcg_url)})")
    return " · ".join(parts) if parts else "—"


def _escape(text: str) -> str:
    """Neutraliza o pipe pra nao quebrar a coluna do markdown."""
    return text.replace("|", "\\|")


def _with_finish(label: str, offer) -> str:
    """"Umbreon 059 [Master Ball]": o rotulo do vendedor diz qual versao comprar."""
    finish = getattr(offer, "finish", "")
    return f"{label} [{finish}]" if finish else label


def _row(idx: int, c: "Comparison", *, bold_margin: bool,
         with_match: bool) -> str:
    margin = fmt_pct(c.margin_percent)
    if bold_margin:
        margin = f"**{margin}**"
    cells = [
        str(idx),
        margin,
        fmt_pct(c.roi_percent),
        fmt_brl(c.price_liga_brl),
        reference_price(fmt_usd(c.price_tcg_usd), c.tcg_url),
        fmt_brl(None if c.margin_percent is None else c.price_tcg_brl - c.price_liga_brl),
        _escape(_with_finish(carta_label(c.card_name, c.card_number), c)),
        _escape(c.set_name),
        "—",   # Raridade: a Liga nao expoe
        "NM",  # invariante NM-only
        "—",   # Qtd: a Liga nao expoe estoque por oferta
        _links(c),
    ]
    if with_match:
        note = ": ".join(filter(None, [c.review_reason, c.match_note]))
        cells.append(f"{c.match_score:.2f}" + (f" ({_escape(note)})" if note else ""))
    return "| " + " | ".join(cells) + " |"


def _bucket(rows: list["Comparison"], *, bold_margin: bool,
            with_match: bool) -> list[str]:
    lines = [_HEADER_MATCH if with_match else _HEADER,
             _SEP_MATCH if with_match else _SEP]
    for i, c in enumerate(rows, 1):
        lines.append(_row(i, c, bold_margin=bold_margin,
                          with_match=with_match))
    return lines


NO_SALES_CHECK = "Preço de referência sem checagem de vendas recentes"


def build_markdown(items: list["Comparison"], rate: float) -> str:
    """Monta a tabela markdown de entrega (string pronta pra imprimir)."""
    from src.matching.card_matcher import REASONS
    from src.pricing.margin import MIN_MARGIN_PERCENT, MIN_PRICE_BRL

    approved = [c for c in items if c.status == "approved"]
    rejected = [c for c in items if c.status == "rejected"]
    review = [c for c in items if c.status == "review"]

    lines: list[str] = []
    lines.append(
        f"**Liga Pokémon — {len(approved) + len(rejected)} ofertas comparadas, "
        f"{len(approved)} aprovadas** "
        f"(margem sobre a venda ≥ {MIN_MARGIN_PERCENT:.0f}% e piso R${MIN_PRICE_BRL:.0f} — "
        f"piso vale SÓ para cartas; câmbio USD→BRL {rate:.4f})"
        + (f" · {len(review)} a conferir, fora do cálculo" if review else "")
    )
    d = getattr(items, "discards", None) or {}
    if any(d.values()):
        lines.append("")
        lines.append(
            f"> Ofertas sem linha: sem referência válida: "
            f"{d.get('sem_referencia_valida', 0)} · sem preço Liga válido: "
            f"{d.get('sem_preco_liga', 0)} · sem match: {d.get('sem_match', 0)}"
            + (f" · repetidas da mesma versão, iguais ou mais caras: {d['mesma_versao']}"
               if d.get("mesma_versao") else "")
        )
    lines += ["", "> " + NO_SALES_CHECK]
    if getattr(items, "reference_info", ""):
        lines.append("")
        lines.append("> " + items.reference_info)
    for note in getattr(items, "notes", None) or []:
        lines.append("")
        lines.append("> ⚠️ " + str(note).replace("\n", " "))
    lines.append("")

    unpriced = getattr(items, "unpriced", None) or []
    if not items:
        lines.append("_Nenhuma oferta comparada._")
        return "\n".join(lines + _unpriced_section(unpriced))

    lines.append("## 🟢 Aprovados (match exato)")
    lines.append("")
    if approved:
        lines.extend(_bucket(approved, bold_margin=True, with_match=False))
    else:
        lines.append("> Nenhum deal limpo nesta run.")

    if rejected:
        lines.append("")
        lines.append(
            f"## ❌ Reprovados (margem < {MIN_MARGIN_PERCENT:.0f}% "
            f"ou preço < R${MIN_PRICE_BRL:.0f})"
        )
        lines.append("")
        lines.extend(_bucket(rejected, bold_margin=False, with_match=True))

    if review:
        lines.append("")
        lines.append("## ⚠️ A conferir (fora do cálculo de arbitragem)")
        lines.append("")
        lines.append(
            "> Match score < 1.00 — a versão, a edição ou a leitura é incerta: sem margem "
            "nem lucro. Confira nos dois links; o motivo está na coluna Match."
        )
        count = Counter(c.review_reason for c in review)
        lines.append("> Por motivo: " + " · ".join(
            f"{reason}: {count[reason]}" for reason in REASONS if count[reason]))
        lines.append("")
        lines.extend(_bucket(review, bold_margin=False, with_match=True))

    return "\n".join(lines + _unpriced_section(unpriced))


def _unpriced_section(offers: list) -> list[str]:
    """Ofertas reais sem preco de referencia: sem margem calculavel, mas visiveis
    (antes sumiam numa contagem e uma carta barata passava despercebida)."""
    if not offers:
        return []
    lines = ["", "## ❔ Sem preço de referência (margem não calculada)", "",
             _HEADER, _SEP]
    for i, o in enumerate(sorted(offers, key=lambda o: o.price_brl), 1):
        link = f"[oferta]({_md_url(o.url)})" if o.url else "—"
        lines.append("| " + " | ".join([
            str(i), "n/d", "n/d", fmt_brl(o.price_brl), "n/d", "n/d",
            _escape(_with_finish(carta_label(o.card_name, o.card_number), o)),
            _escape(o.set_name),
            "—", "NM", "—", link]) + " |")
    return lines
