"""Regressoes dos erros de preco confirmados em 2026-12-23 (offline).

Os precos sao inventados p/ o teste."""
import pytest

from src import main as main_module
from src.collectors import liga_live, tcgcsv
from src.collectors.liga_live import LigaOffer, find_code_by_name, write_offers_csv
from src.collectors.liga_pokemon import fetch_offers
from src.collectors.tcgcsv import resolve_offers
from src.collectors.tcgplayer import TCGReference
from src.matching.card_matcher import match_cards
from tests.test_revisao_2026_12_22 import STORE, chrome  # noqa: F401
from tests.test_versao_e_colecoes import FakeSource, _one, _set, _umbreon


def _table(*cards):
    return {23821: _set(*[(name, "059/131", subs) for name, subs in cards])}


# ── 1. carta comum nao recebe o preco de uma versao especial ─────────────
@pytest.mark.parametrize("cards", [
    [("Umbreon (Master Ball Pattern)", {"Holofoil": 50.0})],
    [("Umbreon (Energy Symbol Pattern)", {"Holofoil": 50.0})],
    [("Umbreon (Masterball)", {"Holofoil": 50.0})],
    [("Umbreon (Pokeball)", {"Holofoil": 50.0})],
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


BOTH = (("Umbreon", {"Holofoil": 2.0}), ("Umbreon (Master Ball Pattern)", {"Holofoil": 80.0}))


@pytest.mark.parametrize("name, finish", [
    ("Umbreon (Masterball)", ""), ("Umbreon (Master Ball)", ""),
    ("Umbreon (Master Ball Pattern)", "Foil"), ("Umbreon (Masterball)", "Master Ball")])
def test_versao_dita_no_nome_vale_a_versao_certa(name, finish):
    got = _one(_umbreon(finish, name=name), _table(*BOTH))
    assert (got.ref.price_usd, got.score) == (80.0, 0.9)
    assert "a mais barata vale US$2.00" in got.note


def test_versao_dita_no_nome_sem_numero_na_oferta():
    tables = {23821: _set(*[(n, "059/131", s) for n, s in BOTH],
                          ("Umbreon", "060/131", {"Holofoil": 1.0}))}
    got = _one(_umbreon(name="Umbreon (Masterball)", number=""), tables)
    assert (got.ref.price_usd, got.score) == (80.0, 0.9)


def test_versao_dita_no_nome_que_nao_esta_na_tabela_pede_conferencia():
    got = _one(_umbreon(name="Umbreon (Masterball)"), _table(BOTH[0]))
    assert (got.ref.price_usd, got.score) == (2.0, 0.9)
    assert "(Masterball)" in got.note


def test_nome_exato_ganha_da_versao_com_mais_palavras():
    got = _one(_umbreon(name="Umbreon (Prerelease)"), _table(
        ("Umbreon (Prerelease)", {"Holofoil": 5.0}),
        ("Umbreon (Prerelease) [Staff]", {"Holofoil": 50.0})))
    assert (got.ref.price_usd, got.score) == (5.0, 1.0)


def test_qualificador_que_faz_parte_do_nome_continua_exato():
    got = _one(_umbreon(name="Umbreon (Ghetsis)"), _table(
        ("Umbreon (Ghetsis)", {"Holofoil": 5.0})))
    assert (got.ref.price_usd, got.score) == (5.0, 1.0)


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


@pytest.mark.parametrize("offer", [
    ("Master Ball", "Umbreon"), ("", "Umbreon (Masterball)")])
def test_outra_versao_especial_com_acabamento_sem_preco(offer):
    got = _one(_umbreon(offer[0], name=offer[1]), _table(
        ("Umbreon (Master Ball Pattern)", {"Holofoil": 50.0}),
        ("Umbreon (Poke Ball Pattern)", {"Normal": None, "Reverse Holofoil": 60.0})))
    assert (got.ref.price_usd, got.score) == (50.0, 0.9)
    assert "sem preço hoje" in got.note


@pytest.mark.parametrize("finish", ["", "Foil"])
def test_oferta_comum_ao_lado_de_versao_especial_sem_preco_vai_a_conferir(finish):   # r16 (Diretor, 25/12/2026); antes saia limpa
    got = _one(_umbreon(finish), _table(
        ("Umbreon", {"Holofoil": 5.0}),
        ("Umbreon (Poke Ball Pattern)", {"Normal": None, "Reverse Holofoil": 60.0})))
    assert (got.ref.price_usd, got.score) == (5.0, 0.9)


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
    ("Foil", "Unlimited"), ("Reverse Foil", "Holofoil"), ("Foil", "Reverse Holofoil")])
def test_rotulo_que_nao_combina_com_o_unico_acabamento_pede_conferencia(finish, only):
    got = _one(_umbreon(finish), _table(("Umbreon", {only: 50.0})))
    assert (got.ref.price_usd, got.score) == (50.0, 0.9)
    assert finish in got.note and only in got.note


def test_oferta_comum_contra_so_reverse_pede_conferencia():
    got = _one(_umbreon(""), _table(("Umbreon", {"Reverse Holofoil": 50.0})))
    assert (got.ref.price_usd, got.score) == (50.0, 0.9)
    assert "sem rótulo" in got.note and "Reverse Holofoil" in got.note


@pytest.mark.parametrize("finish, only, exact", [
    ("Foil + Master Ball", "Normal", False), ("Reverse Foil + Master Ball", "Normal", False),
    ("Foil + Master Ball", "Holofoil", True), ("Master Ball", "Normal", True),
    ("Master Ball", "Reverse Holofoil", True),
    ("Reverse Foil + Master Ball", "Reverse Holofoil", True)])
def test_acabamento_e_conferido_tambem_na_versao_especial(finish, only, exact):
    got = _one(_umbreon(finish), _table(("Umbreon (Master Ball Pattern)", {only: 50.0})))
    assert (got.ref.price_usd, got.score) == (50.0, 1.0 if exact else 0.9)
    assert exact or (finish in got.note and only in got.note)


@pytest.mark.parametrize("finish, only", [
    ("", "Normal"), ("Foil", "Holofoil"), ("Reverse Foil", "Reverse Holofoil")])
def test_rotulo_que_combina_com_o_unico_acabamento_continua_exato(finish, only):
    got = _one(_umbreon(finish), _table(("Umbreon", {only: 50.0})))
    assert (got.ref.price_usd, got.score, got.note) == (50.0, 1.0, "")


# ── 4. filtro de Ingles falhou, mas havia uma oferta em Ingles ───────────
def _filter_works_only_for(monkeypatch, chrome, *names):  # noqa: F811
    monkeypatch.setattr(chrome, "apply_en_filter", lambda self: chrome.visits[-1] in names)


def test_oferta_lida_sem_o_filtro_sai_com_aviso_e_so_ela_e_relida(
        chrome, monkeypatch):  # noqa: F811
    chrome.pages = {"Umbreon": STORE.format("90,00"), "Espeon": STORE.format("80,00")}
    _filter_works_only_for(monkeypatch, chrome, "Espeon")
    first = chrome.collect()
    assert chrome.visits == ["Umbreon", "Espeon"]
    assert {o.card_name: o.price_brl for o in first} == {"Umbreon": 90.0, "Espeon": 80.0}
    assert {o.card_name: bool(o.note) for o in first} == {"Umbreon": True, "Espeon": False}
    assert len(first.notes) == 1
    assert "sem o filtro" in first.notes[0] and "Umbreon" in first.notes[0]
    assert "Espeon" not in first.notes[0] and "NÃO foram lidas" not in first.notes[0]
    # --resume le so a Umbreon e, com o filtro, acha a mais barata; Espeon fica como esta
    _filter_works_only_for(monkeypatch, chrome, "Umbreon", "Espeon")
    chrome.pages = {"Umbreon": STORE.format("90,00") + STORE.format("60,00"),
                    "Espeon": STORE.format("10,00")}
    second = chrome.collect(resume=True)
    assert chrome.visits == ["Umbreon"]
    assert {o.card_name: o.price_brl for o in second} == {"Umbreon": 60.0, "Espeon": 80.0}
    assert second.notes == [] and not any(o.note for o in second)


@pytest.mark.parametrize("arrives", [False, True])
def test_pagina_esvaziada_pelo_filtro_nao_vira_sem_oferta(
        chrome, monkeypatch, arrives):  # noqa: F811
    waits, session = [], []

    def click(self):
        if chrome.visits[-1] == "Umbreon":
            session.append(self)
            self.html = "<html></html>"
        return True

    def wait(_):
        waits.append(1)
        if arrives:
            session[0].html = STORE.format("70,00")

    chrome.pages = {"Umbreon": STORE.format("90,00"), "Espeon": STORE.format("80,00")}
    with monkeypatch.context() as m:
        m.setattr(chrome, "apply_en_filter", click)
        m.setattr(liga_live.time, "sleep", wait)
        first = chrome.collect()
    prices = {o.card_name: o.price_brl for o in first}
    if arrives:        # AJAX so estava lento
        assert prices == {"Umbreon": 70.0, "Espeon": 80.0}
        assert first.notes == [] and len(waits) == 1
        return
    assert prices == {"Espeon": 80.0} and "NÃO foram lidas" in first.notes[0]
    # --resume le so a Umbreon: a Espeon mudou de preco no site e fica como estava
    chrome.pages["Espeon"] = STORE.format("10,00")
    second = chrome.collect(resume=True)
    assert chrome.visits == ["Umbreon"]
    assert {o.card_name: o.price_brl for o in second} == {"Umbreon": 90.0, "Espeon": 80.0}


@pytest.mark.parametrize("filter_ok, score", [(False, 0.9), (True, 1.0)])
def test_falha_do_filtro_tira_a_linha_do_verde(
        chrome, monkeypatch, tmp_path, capsys, filter_ok, score):  # noqa: F811
    chrome.pages = {"Umbreon": STORE.format("90,00")}
    chrome.en_filter = filter_ok
    monkeypatch.setattr(tcgcsv, "TcgCsv", lambda: FakeSource({23821: _set(
        ("Umbreon", "1/131", {"Holofoil": 80.0}))}))
    path = write_offers_csv(chrome.collect(), tmp_path / "o.csv")
    for name, value in {"LIGA_OFFERS_SOURCE": "csv", "LIGA_OFFERS_CSV": str(path),
                        "LIGA_TCG_SOURCE": "tcgplayer", "LIGA_USD_BRL_RATE": "5.5"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(main_module, "REPORTS_DIR", tmp_path / "r")
    [item] = main_module.run()
    text = capsys.readouterr().out
    # os precos sao os mesmos; sem o filtro, a linha sai do calculo de arbitragem
    assert (item.price_liga_brl, item.price_tcg_brl, item.status) == (90.0, 440.0, "approved" if filter_ok else "review")
    assert item.margin_percent == (79.55 if filter_ok else None) and item.match_score == score
    assert ("## 🟢 Aprovados (match exato)\n\n> Nenhum" in text) == (not filter_ok)
    assert ("lida sem o filtro de Inglês" in item.match_note) == (not filter_ok)


def test_csv_antigo_sem_a_coluna_de_aviso_continua_lido(tmp_path):
    path = tmp_path / "o.csv"
    path.write_text("card_name,set_name,price_brl,url,condition,seller,card_number,finish\n"
                    "Umbreon,X,90,u,NM,loja,1,Foil\n", encoding="utf-8")
    assert fetch_offers("csv", path) == [
        LigaOffer("Umbreon", "X", 90.0, "u", "NM", "loja", "1", "Foil")]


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
    ("Base", {"B2": "Base Set 2", "SV1": "Scarlet & Violet Base Set"}),
    ("Base Set", {"SV1": "Scarlet & Violet Base Set"}),
    ("Base", {"ZZ": "Base Nova"}),
    ("Team Rocket", {"TRR": "Team Rocket Returns"}),
])
def test_nome_curto_nao_devolve_outra_colecao(name, names):
    assert find_code_by_name(name, names) is None


@pytest.mark.parametrize("name, names, code", [
    ("Base", {"B2": "Base Set 2", "BS": "Base"}, "BS"),
    ("Base", {"B2": "Base Set 2", "BS": "Base Set"}, "BS"),
    ("Base", {"SV1": "Scarlet & Violet Base Set", "BS": "Base Set"}, "BS"),
    ("Base Set", {"BS": "Base"}, "BS"),
    ("Base Set 2", {"B2": "Base Set 2"}, "B2"),
    ("Pitch Black", {"PBL": "Mega Evolution: Pitch Black"}, "PBL"),
])
def test_nome_certo_continua_achando_o_codigo(name, names, code):
    assert find_code_by_name(name, names) == code


# ── 6. segunda revisao: a versao precisa ser provada ─────────────────────
def _rows(offers, tables):
    resolved = resolve_offers(offers, FakeSource(tables)).by_offer
    return match_cards(offers, [], 5.0, resolved=resolved)


def _pair(first, second, note=""):
    return [LigaOffer("Umbreon", "Prismatic Evolutions", price, "https://liga/u",
                      card_number="059", finish=finish, note=note)
            for price, finish in (first, second)]


@pytest.mark.parametrize("note", ["", "lida sem o filtro de Inglês"])
def test_aviso_da_coleta_nao_faz_sumir_outra_versao(note):
    out = _rows(_pair((20.0, ""), (90.0, "Master Ball"), note),
                _table(("Umbreon", {"Holofoil": 50.0})))
    assert sorted((c.price_liga_brl, c.finish) for c in out) == [
        (20.0, ""), (90.0, "Master Ball")]
    assert out.discards["mesma_versao"] == 0


def test_dois_rotulos_nao_reconhecidos_nao_viram_uma_linha():
    out = _rows(_pair((20.0, "Poke Ball"), (90.0, "Master Ball")),
                _table(("Umbreon", {"Holofoil": 50.0})))
    assert sorted(c.price_liga_brl for c in out) == [20.0, 90.0]


def test_mesma_versao_provada_continua_uma_linha_mesmo_com_aviso_da_coleta():
    out = _rows(_pair((60.0, ""), (90.0, "Foil"), "lida sem o filtro de Inglês"),
                _table(("Umbreon", {"Holofoil": 50.0})))
    assert [(c.price_liga_brl, c.match_score) for c in out] == [(60.0, 0.9)]
    assert out.discards["mesma_versao"] == 1


@pytest.mark.parametrize("cheap, rows", [(20.0, [(100.0, "approved"), (20.0, "rejected")]), (60.0, [(60.0, "approved")])])
def test_oferta_abaixo_do_piso_nao_esconde_a_que_passa_dele(cheap, rows):
    out = _rows(_pair((cheap, ""), (100.0, "Foil")), _table(("Umbreon", {"Holofoil": 50.0})))
    assert sorted(((c.price_liga_brl, c.status) for c in out), reverse=True) == rows


@pytest.mark.parametrize("name, finish, product", [
    ("Umbreon (Prerelease)", "", "Umbreon (Prerelease) [Staff]"),
    ("Umbreon", "Prerelease", "Umbreon (Prerelease) [Staff]"),
    ("Umbreon", "Master Ball", "Umbreon (Poke Ball Pattern)"),
    ("Umbreon (Masterball)", "", "Umbreon (Poke Ball Pattern)"),
])
def test_outra_versao_especial_nao_empresta_o_preco(name, finish, product):
    table = _table((product, {"Holofoil": 50.0}))
    assert _one(_umbreon(finish, name=name), table) is None
    # com a comum na tabela, vale a comum, a conferir
    got = _one(_umbreon(finish, name=name),
               _table((product, {"Holofoil": 1.0}), ("Umbreon", {"Holofoil": 2.0})))
    assert (got.ref.price_usd, got.score) == (2.0, 0.9)


@pytest.mark.parametrize("name, finish, product, exact", [
    ("Umbreon (Prerelease) (Staff)", "", "Umbreon (Prerelease) [Staff]", True),
    ("Umbreon (Prerelease Staff)", "", "Umbreon (Prerelease) [Staff]", True),
    ("Umbreon", "Metal", "Umbreon (151 Metal Card)", False),     # palavra a mais: conferir
    ("Umbreon (Cyrus)", "", "Umbreon (Ghetsis)", False),
    ("Umbreon", "", "Umbreon (Ghetsis)", False),   # r15: a pessoa só é neutra em Professor's Research e Boss's Orders
    ("Boss's Orders", "", "Boss's Orders (Ghetsis)", True),
    ("Umbreon (Alternate Art)", "", "Umbreon (Alternate Art Secret)", True),
])
def test_qualificadores_iguais_sao_exatos_e_diferentes_pedem_conferencia(
        name, finish, product, exact):
    got = _one(_umbreon(finish, name=name), _table((product, {"Holofoil": 50.0})))
    assert (got.ref.price_usd, got.score) == (50.0, 1.0 if exact else 0.9)


POKE_BALL = ("Poké Ball (Poke Ball Pattern)", {"Holofoil": 50.0})


@pytest.mark.parametrize("name", ["Poké Ball", "Poke Ball", "Poké Bola"])
def test_nome_da_carta_igual_ao_da_estampa_nao_conta_como_rotulo(name):
    assert _one(_umbreon(name=name), _table(POKE_BALL)) is None


@pytest.mark.parametrize("name, finish", [
    ("Poké Ball", "Poke Ball"), ("Poké Ball (Poke Ball Pattern)", ""),
    ("Poké Ball (Pokeball)", "")])
def test_nome_igual_ao_da_estampa_com_rotulo_acha_a_estampa(name, finish):
    got = _one(_umbreon(finish, name=name), _table(POKE_BALL))
    assert (got.ref.price_usd, got.score) == (50.0, 1.0)
    got = _one(_umbreon(name="Poké Ball"), _table(POKE_BALL, ("Poké Ball", {"Normal": 1.0})))
    assert (got.ref.price_usd, got.score) == (1.0, 1.0)


@pytest.mark.parametrize("name, only, exact", [
    ("Umbreon (Reverse Foil)", "Normal", False), ("Umbreon (Foil)", "Normal", False),
    ("Umbreon (1st Edition)", "Unlimited", False), ("Umbreon (Holo)", "Reverse Holofoil", False),
    ("Umbreon (Reverse Foil)", "Reverse Holofoil", True), ("Umbreon (Foil)", "Holofoil", True),
    ("Umbreon (1st Edition)", "1st Edition Holofoil", True)])
def test_acabamento_dito_no_nome_tambem_e_conferido(name, only, exact):
    got = _one(_umbreon(name=name), _table(("Umbreon", {only: 50.0})))
    assert (got.ref.price_usd, got.score) == (50.0, 1.0 if exact else 0.9)


def test_acabamento_dito_no_nome_escolhe_o_preco_certo():
    subs = {"Normal": 1.0, "Reverse Holofoil": 3.0}
    got = _one(_umbreon(name="Umbreon (Reverse Foil)"), _table(("Umbreon", subs)))
    assert got.ref.price_usd == 3.0
    got = _one(_umbreon(), _table(("Umbreon", subs)))
    assert (got.ref.price_usd, got.score) == (1.0, 1.0)


@pytest.mark.parametrize("finish, subs, price, score", [
    ("Foil + Master Ball", {"Holofoil": 50.0, "Reverse Holofoil": 20.0}, 50.0, 0.9),
    ("Foil + Master Ball", {"Holofoil": 20.0, "Reverse Holofoil": 50.0}, 20.0, 0.9),
    ("Foil + Master Ball", {"Reverse Holofoil": 20.0}, 20.0, 0.9),
    ("Reverse Foil + Master Ball", {"Holofoil": 20.0, "Reverse Holofoil": 50.0}, 50.0, 0.9),
    ("Master Ball", {"Holofoil": 50.0, "Reverse Holofoil": 20.0}, 20.0, 0.9),  # sem acabamento: pode ser a Holofoil
])
def test_foil_na_versao_especial_prefere_holofoil(finish, subs, price, score):
    got = _one(_umbreon(finish), _table(("Umbreon (Master Ball Pattern)", subs)))
    assert (got.ref.price_usd, got.score) == (price, score)


# fonte reserva (pokemontcg.io): a variante e conferida linha por linha
def _reserve(finish, variant, source="pokemontcg", name="Umbreon"):
    offer = _umbreon(finish, name=name)
    ref = TCGReference(name, offer.set_name, 50.0, "https://tcg/r", card_number="59",
                       variant=variant, source=source)
    [row] = match_cards([offer], [ref], 5.0)
    return row


@pytest.mark.parametrize("finish, variant, name", [
    ("Reverse Foil", "normal", "Umbreon"), ("Reverse Foil", "holofoil", "Umbreon"),
    ("Foil", "normal", "Umbreon"), ("", "reverseHolofoil", "Umbreon"),
    ("", "1stEditionHolofoil", "Umbreon"), ("1st Edition", "unlimitedHolofoil", "Umbreon"),
    ("Master Ball", "holofoil", "Umbreon"), ("", "normal", "Umbreon (Reverse Foil)"),
    ("", "holofoil", "Umbreon (Masterball)"), ("Foil", "", "Umbreon"), ("", "", "Umbreon")])
def test_reserva_com_outro_acabamento_pede_conferencia(finish, variant, name):
    row = _reserve(finish, variant, name=name)
    assert (row.price_tcg_usd, row.match_score) == (50.0, 0.9)
    assert "fonte reserva" in row.match_note


@pytest.mark.parametrize("finish, variant, source", [
    ("", "normal", "pokemontcg"), ("", "holofoil", "pokemontcg"),
    ("Foil", "holofoil", "pokemontcg"), ("Foil", "unlimitedHolofoil", "pokemontcg"),
    ("Reverse Foil", "reverseHolofoil", "pokemontcg"),
    ("Unlimited", "unlimitedHolofoil", "pokemontcg"),
    ("1st Edition", "1stEditionNormal", "pokemontcg")])
def test_reserva_com_o_mesmo_acabamento_continua_exata(finish, variant, source):
    row = _reserve(finish, variant, source)
    assert (row.match_score, row.match_note) == (1.0, "")


@pytest.mark.parametrize("html", [
    '<div class="store"></div>',
    '<div class="store"><div class="lang"><img></div></div>',
    STORE.format("9,00") + '<div class="store"></div>'])
def test_linha_visivel_sem_idioma_nao_prova_o_filtro(html):
    assert not liga_live.en_filter_applied(html)


def test_linha_escondida_de_outro_idioma_nao_reprova_o_filtro():
    hidden = STORE.format("9,00").replace("Inglês", "Português").replace(
        'class="store"', 'class="store" style="display: none"')
    assert liga_live.en_filter_applied(hidden)
    assert liga_live.en_filter_applied(hidden + STORE.format("9,00"))


def test_linha_sem_idioma_depois_do_clique_e_relida(chrome, monkeypatch):  # noqa: F811
    def click(self):
        self.html = '<div class="store"></div>'
        return True

    monkeypatch.setattr(liga_live, "EN_FILTER_WAIT_S", 0)
    chrome.pages = {"Umbreon": STORE.format("90,00")}
    with monkeypatch.context() as m:
        m.setattr(chrome, "apply_en_filter", click)
        first = chrome.collect()
    assert first == [] and "NÃO foram lidas" in first.notes[0]
    second = chrome.collect(resume=True)
    assert chrome.visits == ["Umbreon"] and [o.price_brl for o in second] == [90.0]
