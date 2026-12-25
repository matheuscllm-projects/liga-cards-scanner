"""Casamento entre ofertas Liga e precos de referencia TCGplayer.

Estrategia em tres camadas:
1. Match exato por (card_name, set_name, card_number) normalizados —
   so quando AMBOS os lados informam o numero da carta. E o match mais
   forte: distingue versoes diferentes do mesmo nome no mesmo set
   (ex.: Umbreon ex regular vs Special Illustration Rare na PRE).
2. Match exato pelo par (card_name, set_name) ja normalizado.
3. Match fuzzy via difflib.SequenceMatcher, ponderando nome (0.7) e set
   (0.3). Aceita se o score combinado >= FUZZY_MATCH_THRESHOLD.

`Comparison.match_score` registra a confianca (1.0 = match exato).
"""
from __future__ import annotations

import difflib
import logging
import re
from dataclasses import dataclass

from src.collectors.liga_pokemon import LigaOffer
from src.collectors.tcgcsv import FOIL_MANY, PLAIN_MANY, reserve_note
from src.collectors.tcgplayer import TCGReference
from src.matching.normalization import (
    normalize_card_name,
    normalize_card_number,
    normalize_set_name,
)
from src.pricing.currency import convert_usd_to_brl
from src.pricing.margin import (
    MIN_MARGIN_PERCENT,
    MIN_PRICE_BRL,
    calculate_margin,
    calculate_roi,
    is_approved,
)

logger = logging.getLogger(__name__)

FUZZY_MATCH_THRESHOLD = 0.82
NAME_WEIGHT = 0.7
SET_WEIGHT = 0.3
# Score do match por nome quando AMBOS os lados tem numero e eles divergem:
# a ref e de OUTRA versao do mesmo nome (regular vs SIR) — margem pode estar
# inflada/deflacionada. < 1.0 manda a linha pro bucket "A conferir".
CROSS_NUMBER_SCORE = 0.8
# Mesmo set e mesmo numero, nome escrito diferente: e a mesma carta, mas o nome
# pede conferencia — bucket "A conferir".
SET_NUMBER_SCORE = 0.9


# Motivos da lista "A conferir", na ordem do resumo.
PRICIER = "versão mais cara que a mais barata da carta"
UNCERTAIN = "carta, versão ou acabamento incerto"
PARTIAL_READ = "leitura da página incompleta"
REASONS = (PRICIER, FOIL_MANY, PLAIN_MANY, UNCERTAIN, PARTIAL_READ)


class MatchResult(list):
    """Lista de Comparison + `discards`: ofertas recebidas que NAO viraram
    linha, por motivo. len(self) + sum(discards.values()) == ofertas recebidas."""

    def __init__(self, *a):
        super().__init__(*a)
        self.discards = {"sem_preco_liga": 0, "sem_match": 0,
                         "sem_referencia_valida": 0, "mesma_versao": 0}
        self.notes: list[str] = []   # ressalvas da coleta, no topo da entrega
        self.reference_info = ""     # fonte e data dos precos de referencia
        self.unpriced: list[LigaOffer] = []   # ofertas reais sem preco de referencia


@dataclass
class Comparison:
    card_name: str
    set_name: str
    price_liga_brl: float
    price_tcg_usd: float
    price_tcg_brl: float
    margin_percent: float | None  # None = a conferir: fora do calculo de arbitragem
    exchange_rate: float
    liga_url: str
    tcg_url: str
    status: str
    match_score: float = 1.0
    card_number: str = ""  # numero da carta no set (ex. "156"); p/ a coluna Carta
    roi_percent: float | None = None  # (ref-compra)/compra; so informativo
    finish: str = ""        # acabamento anunciado na Liga ("Foil", "Master Ball")
    variant: str = ""       # versao do preco de referencia ("Reverse Holofoil")
    price_source: str = ""  # "tcgcsv" | "pokemontcg" | ""
    match_note: str = ""    # por que a linha pede conferencia
    review_reason: str = "" # um de REASONS; "" = linha certa


# Palavras que mudam a CARTA, nao a grafia: Pikachu, Pikachu V e Pikachu VMAX
# sao tres cartas com precos muito diferentes.
_CARD_KIND_TOKENS = {"ex", "gx", "v", "vmax", "vstar", "vunion", "break", "prime"}
# Nome parecido nunca e "match exato", por maior que seja a nota.
FUZZY_MAX_SCORE = 0.99


def _normalized_key(card_name: str, set_name: str) -> tuple[str, str]:
    return (normalize_card_name(card_name), normalize_set_name(set_name))


def _token_set_similarity(a: str, b: str) -> float:
    """Similaridade por conjunto de tokens (palavras): |interseccao| / max(|A|,|B|).

    Robusta a reordenacao e a um lado ser subconjunto do outro — onde o difflib
    de caracteres falha (ex.: "151" vs "scarlet & violet 151", ou "scarlet violet"
    sem o "&")."""
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


def _containment_bonus(a: str, b: str) -> float:
    """Bonus pequeno quando os tokens de um lado sao subconjunto do outro
    (codigo curto contido no nome completo)."""
    ta, tb = set(a.split()), set(b.split())
    if ta and tb and (ta <= tb or tb <= ta):
        return 0.1
    return 0.0


def _field_score(a: str, b: str) -> float:
    """Score de um campo (nome ou set) em [0,~1.1]: media de difflib (erro de
    digitacao) com token-set (reordenacao/subconjunto), mais o bonus de
    containment. Misturar os dois generaliza melhor que difflib puro."""
    diff = difflib.SequenceMatcher(None, a, b).ratio()
    token = _token_set_similarity(a, b)
    return (diff + token) / 2 + _containment_bonus(a, b)


def _combined_score(
    offer_key: tuple[str, str], cand_key: tuple[str, str]
) -> float:
    name_score = _field_score(offer_key[0], cand_key[0])
    set_score = _field_score(offer_key[1], cand_key[1])
    return min(1.0, NAME_WEIGHT * name_score + SET_WEIGHT * set_score)


def _find_best_fuzzy(
    offer_key: tuple[str, str],
    offer_number: str,
    refs: list[tuple[tuple[str, str], TCGReference]],
    threshold: float,
) -> tuple[TCGReference | None, float]:
    best_ref: TCGReference | None = None
    best_score = 0.0
    for cand_key, ref in refs:
        # Nome parecido + numero diferente = OUTRA carta ("Charizard 4" x
        # "Charizard ex 125"): nao serve de referencia nem p/ "A conferir".
        ref_number = normalize_card_number(ref.card_number)
        if offer_number and ref_number and offer_number != ref_number:
            continue
        if (_CARD_KIND_TOKENS & set(offer_key[0].split())
                != _CARD_KIND_TOKENS & set(cand_key[0].split())):
            continue
        score = min(FUZZY_MAX_SCORE, _combined_score(offer_key, cand_key))
        if score > best_score:
            best_score = score
            best_ref = ref
    if best_score >= threshold:
        return best_ref, best_score
    return None, best_score


def _gallery_ref(
    offer_key: tuple[str, str], offer_number: str,
    refs: list[tuple[tuple[str, str], TCGReference]],
) -> TCGReference | None:
    """Galerias (TG05, GG44, SV049): a Liga lista dentro do set principal, a API
    como set proprio ("Crown Zenith Galarian Gallery"). Mesmo nome + mesmo numero
    com prefixo + set contido no outro = a mesma carta. Antes caia na carta comum
    de mesmo nome (outro preco) ou em fuzzy."""
    if not offer_number[:1].isalpha():
        return None
    want = set(offer_key[1].split())
    found = [ref for key, ref in refs
             if key[0] == offer_key[0]
             and normalize_card_number(ref.card_number) == offer_number
             and want and want <= set(key[1].split())]
    return found[0] if found else None


def _drop_repeated(items: MatchResult, unproven: set[int], min_price: float) -> None:
    """A mesma carta chega uma vez por acabamento anunciado. Quando dois rotulos
    dao na MESMA versao (uns vendedores marcam "Foil", outros nada), fica so a
    oferta mais barata. Linha certa e linha a conferir nao se substituem.
    ``unproven``: id() das linhas cuja VERSAO e incerta (a ressalva da coleta nao
    conta): rotulos diferentes podem ser cartas diferentes e ficam todos. Versao
    provada: a mesma referencia nunca da duas aprovadas. Oferta abaixo do piso nao esconde a
    que passa dele."""
    def key_of(c: Comparison) -> tuple:
        return (c.liga_url, c.card_number, c.tcg_url, c.variant, c.match_score < 1, c.price_liga_brl >= min_price,
                (c.card_name, c.finish) if id(c) in unproven else None)

    best: dict[tuple, Comparison] = {}
    for c in items:
        key = key_of(c)
        if c.liga_url and (key not in best or c.price_liga_brl < best[key].price_liga_brl):
            best[key] = c
    labels: dict[str, set[tuple[str, str]]] = {}
    for c in items:
        labels.setdefault(c.liga_url, set()).add((c.card_name, c.finish))
    kept = [c for c in items if len(labels[c.liga_url]) == 1 or not c.liga_url
            or best[key_of(c)] is c]
    items.discards["mesma_versao"] += len(items) - len(kept)
    items[:] = kept


def match_cards(
    liga_offers: list[LigaOffer],
    tcg_references: list[TCGReference],
    exchange_rate: float,
    min_price: float = MIN_PRICE_BRL,
    min_margin: float = MIN_MARGIN_PERCENT,
    fuzzy_threshold: float = FUZZY_MATCH_THRESHOLD,
    resolved: dict | None = None,
) -> MatchResult:
    """``resolved`` {indice da oferta: tcgcsv.Resolved | None}: referencia ja
    achada carta a carta; None = carta sem preco, e nao se procura parecida."""
    keyed_refs = [(_normalized_key(ref.card_name, ref.set_name), ref)
                  for ref in tcg_references]
    # Varias versoes do mesmo nome: vale a MAIS BARATA (conservador). Antes
    # valia a ultima da lista, ou seja, a ordem das ofertas mudava a margem.
    index: dict[tuple[str, str], TCGReference] = {}
    for key, ref in keyed_refs:
        if key not in index or 0 < ref.price_usd < index[key].price_usd:
            index[key] = ref
    index_by_set_number = {
        (key[1], normalize_card_number(ref.card_number)): ref
        for key, ref in keyed_refs if ref.card_number
    }
    # Indice por numero (camada 1): so refs que informam card_number.
    # Numero NORMALIZADO ("009" -> "9"): Liga zero-padda, pokemontcg.io nao —
    # comparar cru nunca casa e tudo caia no match por nome (FP de variante).
    index_by_number: dict[tuple[str, str, str], TCGReference] = {
        (*_normalized_key(ref.card_name, ref.set_name),
         normalize_card_number(getattr(ref, "card_number", ""))): ref
        for ref in tcg_references
        if getattr(ref, "card_number", "")
    }

    comparisons = MatchResult()
    unproven: set[int] = set()
    resolved = resolved or {}
    def reading(o: LigaOffer) -> tuple:
        return (o.url, o.card_name, o.set_name, o.card_number, o.finish)
    def page(o: LigaOffer) -> object:
        return o.url or (o.card_name, o.set_name, o.card_number)
    doubted = {page(o): o.note for o in liga_offers if o.note}
    seen: set[tuple] = set()
    for i, offer in enumerate(liga_offers):
        # a ressalva da coleta e da pagina: vale p/ toda oferta dela, mesmo lida limpa antes; repetida sai uma vez so
        offer_note = offer.note or doubted.get(page(offer), "")
        if offer.price_brl <= 0:
            # Margem exige preco Liga positivo (ver calculate_margin). Pula
            # em vez de deixar a excecao abortar o pipeline inteiro.
            logger.warning(
                "Oferta %r ignorada: preco Liga nao positivo (%s).",
                offer.card_name,
                offer.price_brl,
            )
            comparisons.discards["sem_preco_liga"] += 1
            continue
        if offer.url and (*reading(offer), offer.price_brl) in seen:
            comparisons.discards["mesma_versao"] += 1
            continue
        seen.add((*reading(offer), offer.price_brl))
        offer_key = _normalized_key(offer.card_name, offer.set_name)
        score = 1.0
        ref = None
        note = many = ""
        if i in resolved:
            if resolved[i] is None:
                comparisons.discards["sem_match"] += 1
                comparisons.unpriced.append(offer)
                continue
            ref, score, note, many = resolved[i].ref, resolved[i].score, resolved[i].note, resolved[i].many
        offer_number = getattr(offer, "card_number", "")
        offer_number_norm = normalize_card_number(offer_number)
        if ref is None and offer_number_norm:
            ref = index_by_number.get((*offer_key, offer_number_norm))
            if ref is None:
                ref = _gallery_ref(offer_key, offer_number_norm, keyed_refs)
            if ref is None:
                ref = index_by_set_number.get((offer_key[1], offer_number_norm))
                score = SET_NUMBER_SCORE if ref is not None else 1.0
        if ref is None:
            ref = index.get(offer_key)
            if (
                ref is not None
                and offer_number_norm
                and normalize_card_number(getattr(ref, "card_number", ""))
                and normalize_card_number(getattr(ref, "card_number", ""))
                != offer_number_norm
            ):
                # Ref de OUTRO numero do mesmo nome (regular vs full art/SIR):
                # nao e match exato — preco pode ser de versao mais cara.
                score = CROSS_NUMBER_SCORE
        if ref is None:
            ref, score = _find_best_fuzzy(
                offer_key, offer_number_norm, keyed_refs, fuzzy_threshold)
            if ref is None:
                comparisons.discards["sem_match"] += 1
                comparisons.unpriced.append(offer)
                continue

        if i not in resolved:   # um preco so por carta: ele e da versao que a oferta diz?
            note, many = reserve_note(offer, ref.variant, ref.card_name,
                                      "a fonte reserva" if ref.source == "pokemontcg" else "a planilha de preços", ref.variants)
            many = many if score == 1 else ""
            if note:
                score = min(score, SET_NUMBER_SCORE)
        version_score = score
        pricier = i in resolved and resolved[i].pricier
        if offer_note:   # ressalva da coleta: a linha pede conferencia
            score = min(score, SET_NUMBER_SCORE)
            note = "; ".join(filter(None, [note, offer_note]))

        price_tcg_brl = convert_usd_to_brl(ref.price_usd, exchange_rate)
        margin = calculate_margin(offer.price_brl, price_tcg_brl)
        if margin is None:  # ref <= 0: sem preco de referencia utilizavel
            logger.warning("Oferta %r ignorada: referencia TCG nao positiva.",
                           offer.card_name)
            comparisons.discards["sem_referencia_valida"] += 1
            comparisons.unpriced.append(offer)
            continue
        # na duvida, a oferta sai do calculo de arbitragem: sem margem, ROI nem aprovacao (dono, 24/12/2026)
        review = score < 1
        approved = is_approved(offer.price_brl, margin, min_price, min_margin)
        comparisons.append(
            Comparison(
                card_name=offer.card_name,
                set_name=offer.set_name,
                price_liga_brl=offer.price_brl,
                price_tcg_usd=ref.price_usd,
                price_tcg_brl=price_tcg_brl,
                margin_percent=None if review else round(margin, 2),
                roi_percent=None if review else round(calculate_roi(offer.price_brl, price_tcg_brl), 2),
                exchange_rate=exchange_rate,
                liga_url=offer.url,
                tcg_url=ref.url,
                status="review" if review else "approved" if approved else "rejected",
                match_score=round(score, 3),
                # Numero da carta: prefere o da oferta Liga; cai pro da ref TCG.
                card_number=offer_number or getattr(ref, "card_number", ""),
                finish=offer.finish,
                variant=ref.variant,
                price_source=ref.source,
                match_note=note,
                review_reason=("" if not review else UNCERTAIN if version_score < 1 and not (pricier or many)
                               else PARTIAL_READ if offer_note else many or PRICIER),
            )
        )
        if version_score < 1 and not pricier:   # so mais cara: a versao esta provada
            unproven.add(id(comparisons[-1]))

    _drop_repeated(comparisons, unproven, min_price)
    # ordena pela margem bruta (nao a arredondada); a conferir vai no fim, na ordem da coleta
    comparisons.sort(
        key=lambda c: (c.status != "review",
                       0 if c.status == "review" else calculate_margin(c.price_liga_brl, c.price_tcg_brl)),
        reverse=True)
    return comparisons
