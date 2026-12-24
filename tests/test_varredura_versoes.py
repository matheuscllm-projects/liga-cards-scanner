"""Varredura (24/12/2026): todo termo de versao que o codigo reconhece, sozinho e em pares, no acabamento
e no nome, contra tabelas com e sem a versao, nas tres fontes (tabela do dia, reserva, planilha) e com o termo
na oferta, na tabela e nos dois lados. So sai aprovada a oferta que diz, sem ambiguidade, a versao do
preco. LIGA_VARREDURA=completa cruza todos os pares com todas as tabelas (minutos). O significado de cada termo esta escrito AQUI, a mao, e nao vem do codigo. Precos inventados."""
import os
import re
import sys
from functools import lru_cache
from itertools import combinations

import pytest

from src.collectors import tcgcsv
from src.collectors.liga_live import LigaOffer
from src.collectors.tcgplayer import TCGReference
from src.matching.card_matcher import match_cards
from tests.test_precos_rodada_b import _table
from tests.test_versao_e_colecoes import _set, _umbreon

VAGUE, FILLER = "vago", "enchimento"      # nunca diz a versao | so vale ao lado de quem diz
FOIL, REVERSE, PLAIN, NORMAL = "foil", "reverse", "nao foil", "normal"
FIRST, UNLIMITED = "1a edicao", "unlimited"

# Palavra solta -> o que ela diz. Palavra de versao solta ("Ball") vale por ela mesma: "Ball" nao e "Master Ball".
WORDS = {
    **{w: {w} for w in ("symbol", "staff", "prerelease", "metal", "jumbo", "cosmos", "cracked", "exclusive",
                        "league", "winner", "master", "ball", "stamp", "oversize", "error")},
    "bola": {"ball"}, "mestre": {"master"}, "stamped": {"stamp"}, "oversized": {"oversize"},
    "erro": {"error"}, "misprint": {"error"},
    "foil": {FOIL}, "holo": {FOIL}, "holofoil": {FOIL}, "holografica": {FOIL},
    "reverse": {REVERSE}, "reversa": {REVERSE}, "reverso": {REVERSE},
    "1st": {FIRST}, "first": {FIRST}, "1a": {FIRST}, "primeira": {FIRST},
    "normal": {NORMAL}, "extra": set(), "mirror": {VAGUE},
    "pattern": {FILLER}, "padrao": {FILLER}, "card": {FILLER}, "carta": {FILLER}, "de": {FILLER}, "da": {FILLER},
    "edition": {"edicao"}, "edicao": {"edicao"}}
# Expressoes como o vendedor escreve, e as que so parecem uma versao.
PHRASES = {
    "": set(), "Master Ball": {"master", "ball"}, "Masterball": {"master", "ball"}, "Bola Mestre": {"master", "ball"},
    "Master Ball Pattern": {"master", "ball"}, "Poke Ball": {"poke", "ball"}, "Pokébola": {"poke", "ball"},
    "Energy Symbol": {"energy", "symbol"}, "Cracked Ice": {"cracked", "ice"}, "Pre-Release": {"prerelease"},
    "Shadowless": {"shadowless"}, "Sem Sombra": {"shadowless"}, "Sombra": {VAGUE}, "Shadow": {VAGUE},
    "Com Sombra": {VAGUE}, "Non-Foil": {PLAIN}, "Sem Foil": {PLAIN}, "Não Holo": {PLAIN}, "Unlimited": {UNLIMITED},
    "1st Edition": {FIRST}, "Primeira Edição": {FIRST}, "Reverse Foil": {REVERSE}, "Promo": {"promo"}}
SAYS = {**WORDS, **PHRASES}
FINISHES = {FOIL, REVERSE, PLAIN, NORMAL, FIRST, UNLIMITED, "edicao", FILLER}

# (qualificador do produto, versao, o que o produto exige que a oferta diga)
VERSIONS = [
    ("Master Ball Pattern", {"master", "ball"}, None), ("Poke Ball Pattern", {"poke", "ball"}, None),
    ("Energy Symbol Pattern", {"energy", "symbol"}, None), ("Shadowless", {"shadowless"}, None),
    ("Staff", {"staff"}, None), ("Prerelease", {"prerelease"}, None), ("Prerelease Staff", {"prerelease", "staff"}, None),
    ("Stamped", {"stamp"}, None), ("Metal Card", {"metal"}, None), ("Jumbo", {"jumbo"}, None), ("Oversize", {"oversize"}, None),
    ("Cosmos Holo", {"cosmos"}, None), ("Cracked Ice Holo", {"cracked", "ice"}, None), ("Error", {"error"}, None),
    ("League Winner", {"league", "winner"}, None), ("Exclusive", {"exclusive"}, None), ("Pattern", {VAGUE}, None),
    ("Reverse Holofoil", set(), REVERSE), ("1st Edition", set(), FIRST), ("Non-Holo", set(), PLAIN)]
SUBS = [{"Holofoil": 50.0}, {"Normal": 50.0}, {"Reverse Holofoil": 50.0}, {"Normal": 50.0, "Reverse Holofoil": 60.0},
        {"Normal": 50.0, "Holofoil": 60.0}, {"Unlimited": 50.0, "1st Edition": 60.0},
        {"Unlimited Holofoil": 60.0, "1st Edition Holofoil": 50.0}]


def _meaning(terms):
    """(versao, acabamento, 1a edicao) que o rotulo diz, ou None se ele nao diz com certeza."""
    said = set().union(*(SAYS[t] for t in terms))
    version = said - FINISHES
    if VAGUE in said or {FIRST, UNLIMITED} <= said or (FILLER in said and not version) or (
            "edicao" in said and not version and not said & {FIRST, UNLIMITED}):
        return None
    if said & {FOIL, REVERSE} and said & {PLAIN, NORMAL}:
        return None
    finish = REVERSE if REVERSE in said else FOIL if FOIL in said else PLAIN if PLAIN in said else ""
    return version, finish, FIRST in said


def _may_be_exact(terms, version, needs, sub, subs):
    """A oferta com estes termos pode sair aprovada com o preco deste produto e acabamento?"""
    said = _meaning(terms)
    if said is None or said[0] != version:
        return False
    _, finish, first = said
    reverse, holo = "Reverse" in sub, "Holofoil" in sub
    if needs == FOIL and finish not in (FOIL, REVERSE):       # "Reverse Foil" tambem diz foil
        return False
    if needs == REVERSE and finish != REVERSE or needs == FIRST and not first or needs == PLAIN and finish != PLAIN:
        return False
    fits = [s for s in subs if ("1st" in s) == first and (
        "Reverse" in s if finish == REVERSE else "Holofoil" in s if finish == FOIL
        else not re.search("Holofoil|Reverse", s) if finish == PLAIN else bool(version) or "Reverse" not in s)]
    if len(fits) > 1:       # o rotulo serve a mais de um acabamento da carta
        return False
    if first != ("1st" in sub) and needs != FIRST:
        return False
    if finish == REVERSE:
        return reverse
    if finish == FOIL:
        return holo and not reverse
    if finish == PLAIN:
        return not holo
    return not reverse or bool(version) and len(subs) == 1


def _labels():
    """(nome, acabamento, termos): cada termo e cada par, no acabamento, no nome e repartido."""
    for t in SAYS:
        yield "Umbreon", t, (t,)
        if t:
            yield f"Umbreon ({t})", "", (t,)
    for a, b in combinations([t for t in SAYS if t], 2):
        yield "Umbreon", f"{a} {b}", (a, b)
        yield f"Umbreon ({a})", b, (a, b)
        if FULL:
            yield "Umbreon", f"{b} {a}", (a, b)
            yield f"Umbreon ({b})", a, (a, b)


FULL = os.environ.get("LIGA_VARREDURA") == "completa"
LABELS = list(_labels())
SINGLES = [x for x in LABELS if len(x[2]) == 1]
PAIRS_ON = {"Master Ball Pattern", "Shadowless", "Staff", "1st Edition"}     # na suite, os pares so nestas


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    """Funcoes puras de texto, chamadas com os mesmos poucos rotulos: guarda a resposta."""
    for name, copy in (("label_words", list), ("finish_words", set), ("split_name", tuple)):
        cached = lru_cache(None)(getattr(tcgcsv, name))
        monkeypatch.setattr(tcgcsv, name, lambda text, f=cached, c=copy: c(f(text)))


def test_todo_termo_do_codigo_esta_na_varredura():
    known = set(tcgcsv._WORD_ALIASES) | tcgcsv._ALTERNATE_WORDS | tcgcsv._FINISH_WORDS
    assert known <= set(WORDS), f"diga o que significa: {sorted(known - set(WORDS))}"


def _tables():
    yield "so a comum", [("Umbreon", set(), None)]
    for qual, version, needs in VERSIONS:
        special = (f"Umbreon ({qual})", version, needs)
        yield f"so {qual}", [special]
        yield f"comum e {qual}", [("Umbreon", set(), None), special]


@pytest.mark.parametrize("title, cards", _tables(), ids=lambda x: x if isinstance(x, str) else "")
def test_nenhum_rotulo_ambiguo_sai_aprovado(title, cards):
    wrong = []
    pairs = FULL or len(cards) == 1 and not cards[0][1] or any(q in title for q in PAIRS_ON)
    for k, subs in enumerate(SUBS):
        # a comum mais cara: sem isso, a trava "mais cara que a mais barata" esconderia o erro
        rows = _set(*[(n, "059/131", {s: v * (1 if i else 3) if len(cards) > 1 else v for s, v in subs.items()})
                      for i, (n, _, _) in enumerate(cards)])
        products = tcgcsv.parse_products(*rows)
        for name, finish, terms in LABELS if pairs and (FULL or k in (3, 4, 6)) else SINGLES:
            got, _ = tcgcsv.resolve_card(_umbreon(finish, name=name), products)
            if got is None or got.score < 1 and not got.pricier:
                continue
            _, version, needs = cards[int(got.ref.url.rsplit("/", 1)[1]) - 1]
            sub = got.ref.variant.split(" · ")[-1]
            if not _may_be_exact(terms, version, needs, sub, subs):
                wrong.append((name, finish, got.ref.variant, sorted(subs)))
    assert not wrong, f"{len(wrong)}: {wrong[:12]}"


def _exact(offer, ref):
    """A oferta sai do matcher sem ressalva com este preco?"""
    rows = match_cards([offer], [ref], 5.0)
    return bool(rows) and rows[0].status != "review"


@pytest.mark.parametrize("term", [t for t in SAYS if t])
def test_termo_na_tabela_ou_nos_dois_lados(term, monkeypatch):
    """Produto chamado "Umbreon (termo)": so vale para a oferta que diz o mesmo, e nunca se o termo e vago."""
    said, name = SAYS[term], f"Umbreon ({term})"
    same = {t: {t} for t in ("Sombra", "Shadow", "Com Sombra", "Unlimited") if t == term}   # o mesmo texto nos dois lados e a mesma versao
    monkeypatch.setattr(sys.modules[__name__], "SAYS", {**SAYS, **same})
    said = same.get(term, said)
    needs = next((n for n in (REVERSE, FIRST, PLAIN, FOIL) if n in said), None)
    version = said - FINISHES | (said & {FILLER, "edicao", UNLIMITED, VAGUE})     # estes nunca viram versao dita
    labels = [("", ()), (term, (term,)), ("Foil", ("foil",)), (f"{term} Foil", (term, "foil")), ("Reverse Foil", ("Reverse Foil",)),
              (f"{term} Reverse", (term, "reverse")), ("1st Edition", ("1st Edition",)), (f"{term} 1st Edition", (term, "1st Edition")),
              (f"{term} Non-Foil", (term, "Non-Foil")), ("Master Ball", ("Master Ball",))]
    offers = [("Umbreon", f, t) for f, t in labels] + [(name, f, (term, *t)) for f, t in labels]
    wrong = []
    for subs in SUBS:
        for cards in ([(name, version, needs)], [("Umbreon", set(), None), (name, version, needs)]):
            products = tcgcsv.parse_products(*_set(*[(n, "059/131", {s: v * (1 if i else 3) if len(cards) > 1 else v for s, v in subs.items()})
                                                     for i, (n, _, _) in enumerate(cards)]))
            for offer_name, finish, terms in offers:
                got, _ = tcgcsv.resolve_card(_umbreon(finish, name=offer_name), products)
                if got is None or got.score < 1 and not got.pricier:
                    continue
                _, v, need = cards[int(got.ref.url.rsplit("/", 1)[1]) - 1]
                if not _may_be_exact(terms, v, need, got.ref.variant.split(" · ")[-1], subs):
                    wrong.append((offer_name, finish, got.ref.variant, sorted(subs), len(cards)))
    for source, variant in (("", ""), ("pokemontcg", "holofoil"), ("pokemontcg", "normal"), ("pokemontcg", "reverseHolofoil")):
        for offer_name, finish, terms in offers:       # preco so por carta, com o termo no nome: nunca prova a versao
            ref = TCGReference(name, "Prismatic Evolutions", 100.0, "https://t/1", card_number="059", variant=variant, source=source)
            if said - {NORMAL} and _exact(_umbreon(finish, name=offer_name), ref):
                wrong.append((offer_name, finish, source or "planilha", variant))
    assert not wrong, f"{len(wrong)}: {wrong[:12]}"


def test_planilha_sem_versao_nunca_confirma_versao():
    ref = TCGReference("Umbreon", "Prismatic Evolutions", 100.0, "https://t/1", card_number="059")
    rows = match_cards([_umbreon(f, name=n) for n, f, _ in LABELS], [ref], 5.0)
    assert rows and {c.status for c in rows} == {"review"}


@pytest.mark.parametrize("variant", ["normal", "holofoil", "reverseHolofoil", "1stEditionHolofoil",
                                     "1stEditionNormal", "unlimitedHolofoil", "unlimited", ""])
def test_fonte_reserva_tambem_nao_aprova_ambiguo(variant):
    sub = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", variant).replace("reverse", "Reverse").replace("holofoil", "Holofoil")
    wrong = [(n, f) for n, f, terms in LABELS if not tcgcsv.reserve_note(_umbreon(f, name=n), variant)[0]
             and not _may_be_exact(terms, set(), None, sub, {sub: 1})]
    assert not wrong, f"{len(wrong)}: {wrong[:12]}"


@pytest.mark.parametrize("subs", SUBS)
def test_nunca_duas_aprovadas_com_a_mesma_referencia(subs):
    products = tcgcsv.parse_products(*_set(("Umbreon", "059/131", subs), ("Umbreon (Master Ball Pattern)", "059/131", subs)))
    offers = [_umbreon(f, name=n) for n, f, terms in LABELS]
    found = {i: tcgcsv.resolve_card(o, products)[0] for i, o in enumerate(offers)}
    rows = [c for c in match_cards(offers, [], 5.0, resolved=found) if c.status != "review"]
    refs = [(c.tcg_url, c.variant) for c in rows]
    assert rows and len(refs) == len(set(refs))


def test_na_reserva_nunca_duas_aprovadas_com_a_mesma_referencia():
    ref = TCGReference("Umbreon", "Prismatic Evolutions", 100.0, "https://t/1", card_number="059",
                       variant="unlimitedHolofoil", source="pokemontcg")
    offers = [_umbreon(f) for n, f, terms in LABELS if n == "Umbreon"]
    rows = [c for c in match_cards(offers, [ref], 5.0) if c.status != "review"]
    assert len(rows) == 1


# ── as duas perguntas que a varredura nao fazia (24/12/2026) ─────────────
def _match(table, *offers):
    products = tcgcsv.parse_products(*table)
    return match_cards(list(offers), [], 5.2, resolved={
        i: tcgcsv.resolve_card(o, products)[0] for i, o in enumerate(offers)})


@pytest.mark.parametrize("subs", [{"": 50.0}, {"Holofoil": 50.0, " ": 40.0}, {"Holofoil": 50.0, "": None}])
@pytest.mark.parametrize("finish", ["", "Foil", "Reverse Foil"])
def test_acabamento_sem_nome_na_tabela_nunca_confirma(subs, finish):
    rows = _match(_set(("Umbreon", "059/131", subs)), _umbreon(finish))
    assert [r.status for r in rows] == ["review"]


@pytest.mark.parametrize("inverte", [False, True])
@pytest.mark.parametrize("preco, rotulo, linhas", [(200.0, "", 1), (190.0, "", 2), (200.0, "Holo", 1)])
def test_mesma_pagina_lida_duas_vezes_a_duvida_vence(inverte, preco, rotulo, linhas):
    table = _set(("Umbreon", "059/131", {"Holofoil": 100.0}))
    clean, doubt = _umbreon(rotulo), _umbreon()
    clean.price_brl, doubt.note = preco, "lista de vendedores incompleta"
    assert [r.status for r in _match(table, clean)] == ["approved"]
    rows = _match(table, *([doubt, clean] if inverte else [clean, doubt]))
    assert [r.status for r in rows] == ["review"] * linhas
    assert all("lista de vendedores incompleta" in r.match_note and r.margin_percent is None for r in rows)


def test_ressalva_vale_tambem_sem_url():
    table = _set(("Umbreon", "059/131", {"Holofoil": 100.0}))
    clean, doubt = _umbreon(), _umbreon()
    clean.url = doubt.url = ""
    doubt.note = "lista de vendedores incompleta"
    assert {r.status for r in _match(table, clean, doubt)} == {"review"}


def test_primeira_edicao_em_dois_produtos_vai_a_conferir():
    table = _set(("Umbreon", "059/131", {"Unlimited": 50.0, "1st Edition": 60.0}), ("Umbreon (1st Edition)", "059/131", {"1st Edition": 50.0}))
    [row] = _match(table, _umbreon("1st Edition"))
    assert row.status == "review" and "dois produtos" in row.match_note
