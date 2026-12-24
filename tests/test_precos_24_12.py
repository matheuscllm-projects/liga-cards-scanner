"""24/12/2026: acabamento no nome do produto, versoes juntadas, pagina parcial, releitura que falha
e arquivo da retomada proprio. Offline; os precos sao inventados."""
import json

import pytest

from src import collect_liga_live
from src.collectors import liga_live
from src.collectors.liga_live import LigaOffer
from src.collectors.tcgplayer import TCGReference
from src.matching.card_matcher import match_cards
from tests.test_revisao_2026_12_22 import STORE, chrome  # noqa: F401
from tests.test_precos_rodada_b import _table
from tests.test_versao_e_colecoes import _one, _umbreon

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


def test_pagina_so_com_portugues_continua_sem_oferta(chrome):  # noqa: F811
    chrome.pages = {"Umbreon": PT_HIDDEN}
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
    monkeypatch.setattr(chrome, "apply_en_filter", lambda self: True)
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
