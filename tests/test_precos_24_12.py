"""24/12/2026: acabamento no nome do produto, versoes juntadas, pagina parcial, releitura que falha
e arquivo da retomada proprio. Offline; os precos sao inventados."""
import json

import pytest

from src import collect_liga_live
from src.collectors import liga_live, tcgcsv
from src.collectors.liga_live import LigaOffer
from src.collectors.tcgplayer import TCGReference
from src.matching.card_matcher import match_cards
from tests.test_revisao_2026_12_22 import STORE, chrome  # noqa: F401
from tests.test_precos_rodada_b import _table
from tests.test_versao_e_colecoes import _one, _set, _umbreon

SELLER = STORE.replace('<div class="store">', '<div class="store"><a href="?view=mp/showcase&id={}"></a>')


def _seller(price, sid):
    return SELLER.format(sid, price)


# ── 1. acabamento ou tiragem dito no nome, so de um lado ─────────────────
@pytest.mark.parametrize("name, finish, product", [
    ("Umbreon", "", "Umbreon (Reverse Holofoil)"), ("Umbreon", "", "Umbreon (1st Edition)"),
    ("Umbreon", "", "Umbreon (Galaxy Foil)"), ("Umbreon", "", "Umbreon (Gold Foil)"),
    ("Umbreon", "", "Umbreon (Mirage Foil)"), ("Umbreon", "", "Umbreon (Non-Holo)"),
    ("Umbreon", "", "Umbreon (Shadowless)"), ("Umbreon (Shadowless)", "", "Umbreon"),
    ("Umbreon (Sem Sombra)", "", "Umbreon"), ("Umbreon", "Shadowless", "Umbreon"),
    ("Umbreon (Error)", "", "Umbreon")])
def test_tiragem_so_de_um_lado_pede_conferencia(name, finish, product):
    got = _one(_umbreon(finish, name=name), _table((product, {"Holofoil": 50.0})))
    assert got is None or (got.score < 1 and got.note)


@pytest.mark.parametrize("name, finish, product, sub", [
    ("Umbreon", "Foil", "Umbreon", "Holofoil"), ("Umbreon", "", "Umbreon (Alternate Art Secret)", "Holofoil"),
    ("Umbreon", "", "Umbreon (Full Art)", "Holofoil"), ("Umbreon (Cosmos Holo)", "", "Umbreon (Cosmos Holo)", "Holofoil"),
    ("Umbreon (Reverse-Foil)", "", "Umbreon", "Reverse Holofoil"), ("Umbreon (Shadowless)", "", "Umbreon (Shadowless)", "Holofoil")])
def test_mesma_tiragem_dos_dois_lados_continua_exata(name, finish, product, sub):
    got = _one(_umbreon(finish, name=name), _table((product, {sub: 50.0})))
    assert (got.ref.price_usd, got.score, got.note) == (50.0, 1.0, "")


# ── 1b. qualificador de um lado so, fora de qualquer lista ────────────────
ODD = ["Red Cheeks", "Pokemon Center", "No Rarity", "4th Print", "Unlimited", "Prize Pack", "Gold Border", "Delta Species"]


def _review(name, product, finish="", sub="Holofoil"):
    got = _one(_umbreon(finish, name=name), _table((product, {sub: 50.0})))
    return got is None or (got.score < 1 and bool(got.note))


@pytest.mark.parametrize("finish", ["", "Foil"])
@pytest.mark.parametrize("qual", ODD)
def test_qualificador_so_no_produto_pede_conferencia(qual, finish):
    assert _review("Umbreon", f"Umbreon ({qual})", finish)


@pytest.mark.parametrize("qual", [*ODD, "Promo", "Galaxy", "Assinada", "Yellow Cheeks", "1999-2000", "1999", "Qualquer Coisa"])
def test_qualificador_so_na_oferta_pede_conferencia(qual):
    assert _review(f"Umbreon ({qual})", "Umbreon")
    assert tcgcsv.reserve_note(_umbreon(name=f"Umbreon ({qual})"), "holofoil")


@pytest.mark.parametrize("name, product, sub", [
    *[(f"Umbreon ({q})", f"Umbreon ({q})", "Holofoil") for q in ODD],
    *[("Umbreon", f"Umbreon ({q})", "Holofoil") for q in (
        "Alternate Art Secret", "Alternate Full Art", "Secret Rare", "059 Full Art", "059", "A", "Ghetsis")],
    ("Umbreon (Alternate Art)", "Umbreon", "Holofoil"), ("Umbreon (059/131)", "Umbreon", "Holofoil"),
    ("Umbreon (Unlimited)", "Umbreon", "Unlimited Holofoil"), ("Umbreon", "Umbreon", "Holofoil")])
def test_qualificador_igual_da_arte_ou_do_nome_continua_exato(name, product, sub):
    assert not _review(name, product, sub=sub)


def test_numero_da_propria_carta_com_zero_e_empate_de_preco():
    tables = {23821: _set(("Beedrill (H4)", "H04/H32", {"Holofoil": 50.0}))}
    assert _one(_umbreon(name="Beedrill", number="H04"), tables).score == 1.0
    got = _one(_umbreon("Foil"), _table(("Umbreon", {"Reverse Holofoil": 50.0, "Holofoil": 50.0})))
    assert (got.ref.variant, got.score) == ("Holofoil", 1.0)


def test_professor_do_nome_continua_exato_e_numero_de_outra_carta_nao():
    table = _table(("Professor's Research (Professor Magnolia)", {"Holofoil": 50.0}))
    assert _one(_umbreon(name="Professor's Research"), table).score == 1.0
    assert _review("Umbreon", "Umbreon (151)")


# ── 1c. "Mirror" nao tem significado documentado ─────────────────────────
@pytest.mark.parametrize("name, finish", [("Umbreon", "Mirror"), ("Umbreon", "Mirror Foil"), ("Umbreon (Mirror)", "")])
def test_mirror_pede_conferencia(name, finish):
    assert _review(name, "Umbreon", finish)
    assert tcgcsv.reserve_note(_umbreon(finish, name=name), "holofoil")


@pytest.mark.parametrize("name, finish, price", [
    ("Umbreon", "Master Ball Mirror", 80.0), ("Umbreon", "Master Ball Mirror Foil", 80.0), ("Umbreon", "Mirror Masterball", 80.0),
    ("Umbreon (Master Ball Mirror Foil)", "", 80.0), ("Umbreon (Master Ball Pattern)", "Mirror", 80.0), ("Umbreon", "Poke Ball Mirror", 30.0),
    ("Umbreon", "Mirror", 10.0), ("Umbreon", "Mirror Foil", 10.0), ("Umbreon (Mirror)", "", 10.0)])
def test_mirror_nao_muda_a_escolha_do_produto(name, finish, price):
    table = _table(("Umbreon", {"Holofoil": 10.0}), ("Umbreon (Master Ball Pattern)", {"Holofoil": 80.0}),
                   ("Umbreon (Poke Ball Pattern)", {"Holofoil": 30.0}))
    got = _one(_umbreon(finish, name=name), table)
    assert got.ref.price_usd == price and got.score < 1 and "Mirror" in got.note


# ── 2. rotulos diferentes na mesma URL nao viram uma linha ───────────────
def _rows(*offers):
    ref = TCGReference("Umbreon", "Prismatic Evolutions", 100.0, "https://t/1", card_number="059", variant="Holofoil")
    offers = [LigaOffer(n, "Prismatic Evolutions", p, "https://liga/u", card_number="059", finish=f) for n, f, p in offers]
    return sorted(c.price_liga_brl for c in match_cards(offers, [ref], 5.0))


@pytest.mark.parametrize("offers, kept", [
    ([("Umbreon", "Foil", 90.0), ("Umbreon", "Mirror", 70.0)], [70.0, 90.0]),
    ([("Umbreon", "", 90.0), ("Umbreon", "Pattern", 70.0)], [70.0, 90.0]),
    ([("Umbreon (Masterball)", "", 90.0), ("Umbreon (Pokeball)", "", 70.0), ("Umbreon", "Foil", 80.0)], [70.0, 80.0, 90.0]),
    ([("Umbreon", "", 90.0), ("Umbreon", "Foil", 70.0)], [70.0])])           # so "Foil" contra nada e a mesma
def test_rotulos_diferentes_ficam_todos(offers, kept):
    assert _rows(*offers) == kept


# ── 3. AJAX parcial nao prova "sem oferta" ───────────────────────────────
PT_HIDDEN = STORE.format("5,00").replace("Inglês", "Português").replace('class="store"', 'class="store" style="display:none"')
NO_CONDITION = '<div class="store"><div class="new-price">R$ 90,00</div><div class="lang"><img title="Inglês"></div></div>'


ROW = '<div class="store" id="mpline_1_{}"{}><div class="new-price">R$ {}</div><div class="lang"><img title="{}"></div>{}</div>'
QUALITY = '<div class="quality quality_{0}">{0}</div>'


def _row(sid, lang="Inglês", cond="NM", hidden=False, price="90,00", extra=""):
    return ROW.format(sid, ' style="display:none"' if hidden else "", price, lang, (QUALITY.format(cond) if cond else "") + extra)


PT, SP = _row(1, "Português", hidden=True), _row(2, cond="SP")


@pytest.mark.parametrize("first, after, done", [
    (PT, PT, False), (PT + SP, PT + SP, False), (PT, PT + _row(9, "Português", hidden=True), False),     # nada novo em ingles
    (PT, PT + SP, True), (PT + SP, PT + SP + _row(3, cond="MP"), True), (_row(4), _row(4), True)])
def test_sem_prova_de_que_a_lista_acabou_e_incompleta(first, after, done):
    assert liga_live.en_rows_complete(first, after) is done


@pytest.mark.parametrize("row", [
    _row(8, cond="SP", hidden=True), _row(8, cond=""), _row(8, cond="SP", extra='<div class="extras">Leilão</div>'),
    _row(8, cond="SP", extra='<div class="extras" title="Assinada"></div>')], ids=["oculta", "sem condição", "leilão", "outro produto"])
def test_linha_nova_que_nao_prova_que_o_filtro_trouxe_o_resto(row):
    assert not liga_live._en_row_ids(row)
    assert not liga_live.en_rows_complete(PT, PT + row)
    assert liga_live.en_rows_complete(PT, PT + row + SP) is bool(liga_live.parse_seller_offers(row, {})[0].condition)


def test_leilao_e_outro_produto_sem_condicao_nao_deixam_a_carta_incompleta():
    auction = _row(5, cond="", extra='<div class="extras">Leilão</div>')
    signed = _row(6, cond="", extra='<div class="extras" title="Assinada"></div>')
    assert liga_live.parse_seller_offers(auction, {})[0].auction and liga_live.parse_seller_offers(signed, {})[0].other_product
    assert liga_live.en_rows_complete(_row(4), _row(4) + auction + signed)
    assert not liga_live.en_rows_complete(_row(4), _row(4) + _row(7, cond=""))


@pytest.mark.parametrize("after", [PT_HIDDEN, PT_HIDDEN + NO_CONDITION, _seller("80,00", 2)])
def test_oferta_que_some_depois_do_filtro_e_relida(chrome, monkeypatch, after):  # noqa: F811
    def click(self):
        self.html = after
        return True

    monkeypatch.setattr(liga_live, "EN_FILTER_WAIT_S", 0)
    chrome.pages = {"Umbreon": _seller("90,00", 1)}
    with monkeypatch.context() as m:
        m.setattr(chrome, "apply_en_filter", click)
        first = chrome.collect()
    assert first.notes and all(o.note for o in first)
    assert [o.price_brl for o in chrome.collect(resume=True)] == [90.0] and chrome.visits == ["Umbreon"]


def _load_after_filter(monkeypatch, chrome, extra):
    def click(self):
        self.html += extra
        return True
    monkeypatch.setattr(chrome, "apply_en_filter", click)


def test_so_portugues_na_primeira_pagina_so_e_sem_oferta_se_o_filtro_trouxe_linhas(chrome, monkeypatch):  # noqa: F811
    monkeypatch.setattr(liga_live, "EN_FILTER_WAIT_S", 0)
    chrome.pages = {"Umbreon": PT}
    first = chrome.collect()
    assert first == [] and "NÃO foram lidas" in first.notes[0]
    _load_after_filter(monkeypatch, chrome, SP)
    first = chrome.collect()
    assert first == [] and first.notes == []


# ── 4. releitura que falha nao apaga a oferta ja lida ────────────────────
@pytest.mark.parametrize("again", [RuntimeError("timeout"), PT_HIDDEN])
def test_releitura_que_falha_mantem_a_oferta(chrome, monkeypatch, again):  # noqa: F811
    chrome.pages = {"Umbreon": STORE.format("90,00"), "Espeon": STORE.format("80,00")}
    monkeypatch.setattr(chrome, "apply_en_filter", lambda self: chrome.visits[-1] != "Umbreon")
    chrome.collect()
    chrome.pages = {"Umbreon": again, "Espeon": STORE.format("10,00")}
    second = chrome.collect(resume=True)
    assert {o.card_name: (o.price_brl, bool(o.note)) for o in second} == {"Umbreon": (90.0, True), "Espeon": (80.0, False)}
    assert set(chrome.visits) == {"Umbreon"} and "Umbreon" in second.notes[0]
    # leu direito e nao ha mais oferta: ai sim a antiga sai
    _load_after_filter(monkeypatch, chrome, SP)
    chrome.pages = {"Umbreon": PT_HIDDEN}
    assert [o.card_name for o in chrome.collect(resume=True)] == ["Espeon"]


# ── 5. retomada propria ──────────────────────────────────────────────────
def test_state_e_csv_proprios_nao_mexem_na_coleta_anterior(chrome, monkeypatch, tmp_path, capsys):  # noqa: F811
    monkeypatch.chdir(tmp_path)
    old_state, old_csv, run = tmp_path / "velho.json", tmp_path / "velho.csv", tmp_path / "coleta"
    old_state.write_text('{"300": "cartas"}', encoding="utf-8")
    old_csv.write_text("300 linhas", encoding="utf-8")
    monkeypatch.setattr(collect_liga_live, "DEFAULT_STATE_PATH", old_state)
    monkeypatch.setattr(collect_liga_live, "DEFAULT_CSV_PATH", old_csv)
    chrome.pages = {"Umbreon": STORE.format("90,00")}
    args = ["x", "--sets", "PRE", "--no-report"]
    monkeypatch.setattr("sys.argv", [*args, "--csv", str(run / "liga_offers.csv"), "--state", str(run / "estado.json")])
    assert collect_liga_live.main() == 0
    assert f"Checkpoint: {run / 'estado.json'} (use --resume" in capsys.readouterr().out
    assert json.loads((run / "estado.json").read_text(encoding="utf-8"))["finished"]
    assert "Umbreon" in (run / "liga_offers.csv").read_text(encoding="utf-8")
    assert (old_state.read_text(encoding="utf-8"), old_csv.read_text(encoding="utf-8")) == ('{"300": "cartas"}', "300 linhas")
    monkeypatch.setattr("sys.argv", args)                       # sem as opcoes: os arquivos de sempre
    assert collect_liga_live.main() == 0
    assert "Umbreon" in old_csv.read_text(encoding="utf-8") and "PRE" in json.loads(old_state.read_text(encoding="utf-8"))["sets"]
