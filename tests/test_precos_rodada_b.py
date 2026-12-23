"""Regressoes dos erros de preco confirmados em 2026-12-23 (offline).

Os precos sao inventados p/ o teste."""
import pytest

from src.collectors.liga_live import find_code_by_name
from tests.test_revisao_2026_12_22 import STORE, chrome  # noqa: F401
from tests.test_versao_e_colecoes import _one, _set, _umbreon


def _table(*cards):
    return {23821: _set(*[(name, "059/131", subs) for name, subs in cards])}


# ── 1. carta comum nao recebe o preco de uma versao especial ─────────────
@pytest.mark.parametrize("cards", [
    [("Umbreon (Master Ball Pattern)", {"Holofoil": 50.0})],
    [("Umbreon (Energy Symbol Pattern)", {"Holofoil": 50.0})],
    [("Umbreon (Poke Ball Pattern)", {"Holofoil": 20.0}),
     ("Umbreon (Master Ball Pattern)", {"Holofoil": 50.0})],
])
@pytest.mark.parametrize("finish", ["", "Foil", "Reverse Foil"])
def test_so_a_versao_especial_na_tabela_deixa_a_comum_sem_preco(cards, finish):
    assert _one(_umbreon(finish), _table(*cards)) is None


def test_sem_numero_tambem_nao_usa_a_versao_especial():
    tables = {23821: _set(("Umbreon", "059/131", {"Holofoil": None}),
                          ("Umbreon (Master Ball Pattern)", "059/131", {"Holofoil": 50.0}),
                          ("Umbreon", "060/131", {"Holofoil": None}))}
    assert _one(_umbreon(number=""), tables) is None


@pytest.mark.parametrize("product, name, finish", [
    ("Umbreon (Master Ball Pattern)", "Umbreon", "Master Ball"),     # a oferta diz
    ("Umbreon (Master Ball Pattern)", "Umbreon (Masterball)", ""),   # esta no nome
    ("Umbreon (Alternate Art Secret)", "Umbreon", "Foil"),           # carta de numero proprio
])
def test_versao_unica_da_oferta_continua_com_preco(product, name, finish):
    got = _one(_umbreon(finish, name=name), _table((product, {"Holofoil": 50.0})))
    assert (got.ref.price_usd, got.score) == (50.0, 1.0)


# ── 2. acabamento concorrente sem preco no dia ───────────────────────────
@pytest.mark.parametrize("finish, subs", [
    ("", {"Normal": None, "Holofoil": 50.0}),
    ("Foil", {"Normal": None, "Holofoil": 50.0}),
    ("Reverse Foil", {"Normal": None, "Reverse Holofoil": 50.0}),
    ("1st Edition", {"Unlimited Holofoil": None, "1st Edition Holofoil": 50.0}),
])
def test_acabamento_concorrente_sem_preco_pede_conferencia(finish, subs):
    got = _one(_umbreon(finish), _table(("Umbreon", subs)))
    assert (got.ref.price_usd, got.score) == (50.0, 0.9)
    assert "sem preço hoje" in got.note


def test_versao_especial_com_um_acabamento_da_comum_sem_preco():
    got = _one(_umbreon("Master Ball"), _table(
        ("Umbreon", {"Normal": None, "Reverse Holofoil": 60.0}),
        ("Umbreon (Master Ball Pattern)", {"Holofoil": 50.0})))
    assert got.score == 0.9 and "sem preço hoje" in got.note


@pytest.mark.parametrize("subs", [
    {"Holofoil": 5.0, "Reverse Holofoil": None},          # oferta comum nao e Reverse
    {"Unlimited Holofoil": 5.0, "1st Edition Holofoil": None},
    {"Normal": 5.0},
])
def test_oferta_comum_sem_concorrente_continua_exata(subs):
    got = _one(_umbreon(""), _table(("Umbreon", subs)))
    assert (got.ref.price_usd, got.score) == (5.0, 1.0)


# ── 3. Reverse/Foil contra acabamento que nao e ──────────────────────────
@pytest.mark.parametrize("finish, only", [
    ("Reverse Foil", "Normal"), ("Reverse", "Normal"), ("Foil", "Normal"),
    ("Foil", "Unlimited"), ("Reverse Foil", "Holofoil")])
def test_rotulo_que_nao_combina_com_o_unico_acabamento_pede_conferencia(finish, only):
    got = _one(_umbreon(finish), _table(("Umbreon", {only: 50.0})))
    assert (got.ref.price_usd, got.score) == (50.0, 0.9)
    assert finish in got.note and only in got.note


@pytest.mark.parametrize("finish, only", [
    ("", "Normal"), ("Foil", "Holofoil"), ("Reverse Foil", "Reverse Holofoil")])
def test_rotulo_que_combina_com_o_unico_acabamento_continua_exato(finish, only):
    got = _one(_umbreon(finish), _table(("Umbreon", {only: 50.0})))
    assert (got.ref.price_usd, got.score, got.note) == (50.0, 1.0, "")


# ── 4. filtro de Ingles falhou, mas havia uma oferta em Ingles ───────────
def test_oferta_lida_sem_o_filtro_sai_com_aviso_e_e_relida(chrome):  # noqa: F811
    chrome.pages = {"Umbreon": STORE.format("90,00")}
    chrome.en_filter = False
    first = chrome.collect()
    assert [o.price_brl for o in first] == [90.0]          # nao some
    assert len(first.notes) == 1
    assert "sem o filtro" in first.notes[0] and "Umbreon" in first.notes[0]
    assert "NÃO foram lidas" not in first.notes[0]
    # --resume le a mesma carta de novo e, com o filtro, acha a mais barata
    chrome.en_filter = True
    chrome.pages = {"Umbreon": STORE.format("90,00") + STORE.format("60,00")}
    second = chrome.collect(resume=True)
    assert [o.price_brl for o in second] == [60.0] and second.notes == []


def test_filtro_clicado_sem_efeito_tambem_avisa(chrome, monkeypatch):  # noqa: F811
    monkeypatch.setattr("src.collectors.liga_live.EN_FILTER_WAIT_S", 0)
    chrome.pages = {"Umbreon": STORE.format("90,00")
                    + STORE.format("70,00").replace("Inglês", "Português")}
    out = chrome.collect()
    assert [o.price_brl for o in out] == [90.0]
    assert len(out.notes) == 1 and "sem o filtro" in out.notes[0]


def test_filtro_que_funcionou_continua_sem_aviso(chrome):  # noqa: F811
    chrome.pages = {"Umbreon": STORE.format("90,00")}
    out = chrome.collect()
    assert [o.price_brl for o in out] == [90.0] and out.notes == []


# ── 5. nome curto nao casa com outra colecao conhecida ───────────────────
@pytest.mark.parametrize("name, names", [
    ("Base", {"B2": "Base Set 2"}),
    ("Base", {"B2": "Base Set 2 (Coleção Básica 2)"}),
    ("Team Rocket", {"TRR": "Team Rocket Returns"}),
])
def test_nome_curto_nao_devolve_outra_colecao(name, names):
    assert find_code_by_name(name, names) is None


@pytest.mark.parametrize("name, names, code", [
    ("Base", {"B2": "Base Set 2", "BS": "Base"}, "BS"),
    ("Base", {"B2": "Base Set 2", "BS": "Base Set"}, "BS"),
    ("Base Set 2", {"B2": "Base Set 2"}, "B2"),
    ("Pitch Black", {"PBL": "Mega Evolution: Pitch Black"}, "PBL"),
])
def test_nome_certo_continua_achando_o_codigo(name, names, code):
    assert find_code_by_name(name, names) == code
