"""Referencia na versao certa da carta (tcgcsv), colecoes e aviso de colecao nova.

Nomes de produto, numeros e acabamentos seguem o formato real do tcgcsv; os
precos sao inventados p/ o teste."""
import io
import json
import urllib.error

import pytest

from src import main as main_module
from src.collectors import liga_live, set_catalog, tcgcsv
from src.collectors.liga_live import (
    ED_SETS, LigaOffer, SellerOffer, ScanState, find_code_by_name, newer_editions,
    parse_edition_names, parse_editions, pick_buy_offers, resolve_sets, write_offers_csv)
from src.collectors.liga_pokemon import fetch_offers
from src.collectors.tcgcsv import (
    TcgCsv, TcgCsvError, clean_group_name, group_ids_for, new_groups, parse_products,
    resolve_offers, split_name)
from src.matching.card_matcher import match_cards
from src.reporting.markdown import build_markdown
from tests.test_revisao_2026_12_22 import STORE, chrome  # noqa: F401

PRE = "Prismatic Evolutions"


def _set(*cards):
    """cards: (nome, numero, {acabamento: preco})"""
    products, prices = [], []
    for pid, (name, number, subs) in enumerate(cards, 1):
        products.append({"productId": pid, "name": name, "url": f"https://tcg/{pid}",
                         "extendedData": [{"name": "Number", "value": number}] if number else []})
        prices += [{"productId": pid, "subTypeName": s, "marketPrice": v}
                   for s, v in subs.items()]
    return products, prices


UMBREON = _set(
    ("Umbreon", "059/131", {"Holofoil": 2.0, "Reverse Holofoil": 3.0}),
    ("Umbreon (Poke Ball Pattern)", "059/131", {"Holofoil": 10.0}),
    ("Umbreon (Master Ball Pattern)", "059/131", {"Holofoil": 80.0}),
    ("Umbreon ex - 161/131", "161/131", {"Holofoil": 900.0}),
    ("Elite Trainer Box", "", {"Normal": 70.0}))


class FakeSource(TcgCsv):
    """Rede falsa: {grupo: (produtos, precos)}."""
    def __init__(self, tables, groups=None, down=()):
        super().__init__()
        self.tables, self.down = tables, set(down)
        self._groups = groups if groups is not None else [
            {"groupId": g, "name": n, "abbreviation": a}
            for g, n, a in set_catalog.snapshot_groups()]

    def _read(self, path):
        if path == "/last-updated.txt":
            return b"2026-12-22T20:00:00+0000"
        group = int(path.split("/")[3])
        if group in self.down or group not in self.tables:
            raise TcgCsvError("fora")
        rows = self.tables[group][path.endswith("/prices")]
        return json.dumps({"results": rows}).encode()


def _one(offer, tables=None):
    res = resolve_offers([offer], FakeSource(tables or {23821: UMBREON}))
    assert 0 in res.by_offer
    return res.by_offer[0]


def _umbreon(finish="", number="059", name="Umbreon"):
    return LigaOffer(name, PRE, 200.0, "https://liga/u", card_number=number, finish=finish)


# ── versao certa ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("finish, usd, score, variant", [
    ("", 2.0, 1.0, "Holofoil"),
    ("Foil", 2.0, 0.9, "Holofoil"),          # pode ser a Reverse
    ("Reverse Foil", 3.0, 0.9, "Reverse Holofoil"),
    ("Master Ball", 80.0, 0.9, "Master Ball Pattern · Holofoil"),
    ("Foil + Masterball", 80.0, 0.9, "Master Ball Pattern · Holofoil"),
    ("Pokébola", 10.0, 0.9, "Poke Ball Pattern · Holofoil"),
    ("Galáxia", 2.0, 0.9, "Holofoil"),       # rotulo desconhecido: a mais barata
])
def test_acabamento_da_oferta_escolhe_a_versao(finish, usd, score, variant):
    got = _one(_umbreon(finish))
    assert (got.ref.price_usd, got.score, got.ref.variant) == (usd, score, variant)
    assert bool(got.note) == (score < 1.0)
    assert got.ref.source == "tcgcsv" and got.ref.url.startswith("https://tcg/")


@pytest.mark.parametrize("finish, cards", [
    # a comum sem preco hoje: a Poke Ball barata ainda segura a Master Ball
    ("Master Ball", [("Umbreon", {"Holofoil": None}),
                     ("Umbreon (Poke Ball Pattern)", {"Holofoil": 10.0}),
                     ("Umbreon (Master Ball Pattern)", {"Holofoil": 80.0})]),
    # nenhuma outra versao com preco: nao ha com que comparar
    ("Master Ball", [("Umbreon", {"Holofoil": None}),
                     ("Umbreon (Master Ball Pattern)", {"Holofoil": 80.0})]),
    # a versao especial vale MENOS que a comum
    ("", [("Umbreon", {"Holofoil": 28.0}), ("Umbreon (Metal Card)", {"Holofoil": 22.0})]),
    # o reverse e um produto a parte e a comum so tem "Normal"
    ("Reverse Foil", [("Umbreon", {"Normal": 1.0}),
                      ("Umbreon (Poke Ball)", {"Reverse Holofoil": 5.0})]),
    ("Foil", [("Umbreon", {"Normal": 1.0}),
              ("Umbreon (Poke Ball)", {"Reverse Holofoil": 5.0})]),
])
def test_na_duvida_da_versao_nunca_vira_match_exato(finish, cards):
    table = _set(*[(n, "059/131", subs) for n, subs in cards])
    got = _one(_umbreon(finish), {23821: table})
    assert got.score == 0.9 and got.note


def test_mesmo_nome_com_ex_nao_se_mistura():
    assert _one(_umbreon(number="161", name="Umbreon ex")).ref.price_usd == 900.0
    assert _one(_umbreon(number="999")) is None


def test_primeira_edicao_so_quando_a_oferta_diz():
    jungle = {635: _set(("Vileplume", "15/64", {"1st Edition Holofoil": 200.0,
                                                "Unlimited Holofoil": 25.0}),
                        ("Scyther", "10/64", {"1st Edition Holofoil": 300.0}))}

    def card(name, number, finish=""):
        return _one(LigaOffer(name, "Jungle", 100.0, "u", card_number=number, finish=finish),
                    jungle)
    assert (card("Vileplume", "15").ref.price_usd, card("Vileplume", "15").score) == (25.0, 1.0)
    first = card("Vileplume", "15", "1ª Edição")
    assert (first.ref.price_usd, first.score) == (200.0, 0.9)
    assert card("Scyther", "10").score == 0.9   # so ha preco da 1a edicao: conferir


def test_sem_preco_de_venda_nao_vira_o_preco_de_outra_versao():
    tables = {23821: _set(("Umbreon", "059/131", {"Holofoil": None, "Reverse Holofoil": 30.0}))}
    assert _one(_umbreon(), tables) is None


def test_galeria_e_nome_com_parenteses():
    tables = {3118: _set(("Pikachu", "052/196", {"Normal": 0.2}),
                         ("Boss's Orders (Ghetsis)", "172/193", {"Holofoil": 5.0})),
              3172: _set(("Pikachu VMAX", "TG17/TG30", {"Holofoil": 40.0}))}
    got = _one(LigaOffer("Pikachu VMAX", "Lost Origin", 100.0, "u", card_number="TG17"), tables)
    assert (got.ref.price_usd, got.score) == (40.0, 1.0)
    got = _one(LigaOffer("Boss's Orders", "Lost Origin", 100.0, "u", card_number="172"), tables)
    assert (got.ref.price_usd, got.score) == (5.0, 1.0)


def test_nome_escrito_diferente_pede_conferencia():
    got = _one(LigaOffer("Umbrion", PRE, 100.0, "u", card_number="161"))
    assert got.score == 0.9 and "nome diferente" in got.note


def test_sem_numero_usa_a_mais_barata():
    tables = {23821: _set(("Umbreon ex - 060/131", "060/131", {"Holofoil": 8.0}),
                          ("Umbreon ex - 161/131", "161/131", {"Holofoil": 900.0}))}
    got = _one(LigaOffer("Umbreon ex", PRE, 100.0, "u"), tables)
    assert (got.ref.price_usd, got.score) == (8.0, 0.9)


@pytest.mark.parametrize("name, base, quals", [
    ("Mew ex - 205/165 (151 Metal Card)", "Mew ex", ("151 Metal Card",)),
    ("Umbreon ex - 161/131", "Umbreon ex", ()),
    ("Charizard-GX (9/68)", "Charizard-GX", ()),
    ("Porygon-Z", "Porygon-Z", ()),
    ("Pikachu - SM98", "Pikachu", ())])
def test_nome_do_produto(name, base, quals):
    assert split_name(name) == (base, quals)


# ── colecao trocada, tabela fora do ar ───────────────────────────────────
def test_codigo_de_outra_colecao_nao_gera_preco():
    offers = [LigaOffer(f"Carta {n}", PRE, 100.0, "u", card_number="161") for n in range(5)]
    res = resolve_offers(offers, FakeSource({23821: UMBREON}))
    assert all(r is None for r in res.by_offer.values())
    assert any("outra coleção" in n for n in res.notes)


def test_tabela_fora_do_ar_usa_a_reserva_e_avisa(monkeypatch):
    offers = [_umbreon("Master Ball"),
              LigaOffer("Mew ex", "151", 100.0, "https://liga/m", card_number="205")]
    source = FakeSource({23821: UMBREON, 23237: ([], [])}, down=[23237])
    monkeypatch.setattr(tcgcsv, "TcgCsv", lambda: source)
    asked = []

    def backup(source, queries):
        asked.append((source, queries))
        from src.collectors.tcgplayer import TCGReference
        return [TCGReference("Mew ex", "151", 50.0, "t", "205", "holofoil", "pokemontcg")]
    monkeypatch.setattr(main_module, "fetch_reference_prices", backup)
    out = main_module._match_by_version(offers, 5.0)
    assert asked == [("pokemontcg", [("Mew ex", "151", "205")])]
    assert {(c.card_name, c.price_source) for c in out} == {
        ("Umbreon", "tcgcsv"), ("Mew ex", "pokemontcg")}
    assert any("151" in n and "reserva" in n for n in out.notes)
    assert "22/12/2026" in out.reference_info


def test_rede_tenta_de_novo_e_desiste_com_erro_claro(monkeypatch):
    calls = []
    monkeypatch.setattr(tcgcsv.time, "sleep", lambda s: None)

    def urlopen(req, timeout):
        calls.append(req.full_url)
        if len(calls) < 3:
            raise ConnectionResetError("x")
        return io.BytesIO(json.dumps({"results": [{"groupId": 1}]}).encode())
    monkeypatch.setattr(tcgcsv.urllib.request, "urlopen", urlopen)
    assert TcgCsv().groups() == [{"groupId": 1}] and len(calls) == 3

    def forbidden(req, timeout):
        calls.append(1)
        raise urllib.error.HTTPError("u", 403, "x", {}, None)
    calls.clear()
    monkeypatch.setattr(tcgcsv.urllib.request, "urlopen", forbidden)
    with pytest.raises(TcgCsvError):
        TcgCsv().groups()
    assert len(calls) == 1


def test_preco_invalido_e_ignorado():
    products, prices = _set(("A", "1/9", {"Normal": 0, "Holofoil": float("nan"),
                                          "Reverse Holofoil": 5.0}))
    assert parse_products(products, prices)[0].cheapest() == 5.0


# ── uma oferta por acabamento ────────────────────────────────────────────
def _s(price, *extras):
    return SellerOffer(price, ["Inglês"], "NM", list(extras))


def test_versao_cara_nao_some_atras_da_comum():
    got = pick_buy_offers([_s(5.0), _s(220.0, "Master Ball"), _s(200.0, "Master Ball"),
                           _s(8.0, "Reverse Foil"), _s(150.0, "Alterada")], min_price=50.0)
    assert [(o.price_brl, o.finish) for o in got] == [(5.0, ""), (200.0, "Master Ball")]
    assert pick_buy_offers([]) == []


def test_da_pagina_ate_a_tabela(chrome, monkeypatch, tmp_path, capsys):
    ball = STORE.format("200,00") + '<div class="extras" title="Extra: Master Ball">x</div>'
    ball = ball.replace('NM</div></div><div class="extras"', 'NM</div><div class="extras"') + "</div>"
    chrome.pages = {"Umbreon": STORE.format("5,00") + ball}
    monkeypatch.setattr(tcgcsv, "TcgCsv", lambda: FakeSource({23821: _set(
        ("Umbreon", "1/131", {"Holofoil": 2.0}),
        ("Umbreon (Master Ball Pattern)", "1/131", {"Holofoil": 80.0}))}))
    offers = chrome.collect()
    path = write_offers_csv(offers, tmp_path / "o.csv")
    assert [o.finish for o in fetch_offers("csv", path)] == ["", "Master Ball"]
    for name, value in {"LIGA_OFFERS_SOURCE": "csv", "LIGA_OFFERS_CSV": str(path),
                        "LIGA_TCG_SOURCE": "tcgplayer", "LIGA_USD_BRL_RATE": "5.5"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(main_module, "REPORTS_DIR", tmp_path / "r")
    items = main_module.run()
    text = capsys.readouterr().out
    # a comum tem margem, mas custa menos que o piso de R$50
    assert {c.finish: c.status for c in items} == {"Master Ball": "review", "": "rejected"}
    assert "Umbreon 1 [Master Ball]" in text and "confira o acabamento" in text
    assert "## 🟢 Aprovados (match exato)\n\n> Nenhum" in text      # vai p/ validar
    assert "tabela diária de 22/12/2026" in text


def test_dois_rotulos_da_mesma_versao_viram_uma_linha():
    offers = [LigaOffer("Umbreon ex", PRE, p, "https://liga/x", card_number="161", finish=f)
              for p, f in ((3000.0, "Foil"), (2500.0, ""), (2800.0, "Foil + Foil"))]
    res = resolve_offers(offers, FakeSource({23821: UMBREON}))
    out = match_cards(offers, [], 5.0, resolved=res.by_offer)
    assert [c.price_liga_brl for c in out] == [2500.0] and out.discards["mesma_versao"] == 2
    assert "repetidas da mesma versão, iguais ou mais caras: 2" in build_markdown(out, 5.0)
    assert build_markdown(out, 5.0).count("Preço de referência sem checagem de vendas recentes") == 1


def test_linha_certa_nao_some_atras_da_que_pede_conferencia():
    offers = [LigaOffer("Umbreon ex", PRE, p, "https://liga/x", card_number="161", finish=f)
              for p, f in ((3000.0, ""), (2500.0, "Galáxia"))]
    res = resolve_offers(offers, FakeSource({23821: UMBREON}))
    out = match_cards(offers, [], 5.0, resolved=res.by_offer)
    assert {(c.price_liga_brl, c.match_score) for c in out} == {(3000.0, 1.0), (2500.0, 0.9)}


@pytest.mark.parametrize("day, warns", [("2020-01-01", True), (None, False)])
def test_tabela_parada_avisa(monkeypatch, day, warns):
    from datetime import datetime
    day = day or datetime.now().strftime("%Y-%m-%d")
    source = FakeSource({23821: UMBREON})
    source.prices_date = lambda: day
    monkeypatch.setattr(tcgcsv, "TcgCsv", lambda: source)
    out = main_module._match_by_version([_umbreon()], 5.0)
    assert any("parada desde" in n for n in out.notes) == warns


def test_checkpoint_antigo_com_uma_oferta_continua_valendo(tmp_path):
    st = ScanState(tmp_path / "s.json")
    st.mark("PRE", "u", "ok", LigaOffer("A", PRE, 60.0, "u"))
    entry = st.cards("PRE")["u"]
    old = entry.pop("offers")[0]
    old.pop("finish")
    entry["offer"] = old
    assert [o.card_name for o in st.offers()] == ["A"]


# ── colecoes ─────────────────────────────────────────────────────────────
def test_lista_de_colecoes_confere_com_o_tcgplayer():
    ids = {gid for gid, _, _ in set_catalog.snapshot_groups()}
    codes = [s.code for s in set_catalog.CATALOG if s.code]
    groups = [g for s in set_catalog.CATALOG for g in s.groups]
    assert set(groups) <= ids and len(set(groups)) == len(groups)
    assert len(set(codes)) == len(codes) and len(ED_SETS) > 100
    for code in ("BLK", "WHT", "MEG", "PFL", "ASC", "POR", "CRI", "SSH", "BS"):
        assert code in ED_SETS


@pytest.mark.parametrize("name, clean", [
    ("SV08: Surging Sparks", "Surging Sparks"), ("ME: Ascended Heroes", "Ascended Heroes"),
    ("SM - Team Up", "Team Up"), ("XY - Evolutions", "Evolutions"),
    ("Celebrations: Classic Collection", "Celebrations: Classic Collection")])
def test_nome_da_colecao_sem_prefixo(name, clean):
    assert clean_group_name(name) == clean


def test_colecao_fora_da_lista_e_achada_pelo_nome_sem_chutar():
    source = FakeSource({}, groups=[
        {"groupId": 1, "name": "ME06: Nova", "abbreviation": "NOV"},
        {"groupId": 2, "name": "Dupla"}, {"groupId": 3, "name": "SV: Dupla"}])
    assert group_ids_for("Nova", source) == (1,)
    assert group_ids_for("Dupla", source) == ()
    assert group_ids_for("Crown Zenith", source) == (17688, 17689)


def test_aviso_de_colecao_nova_no_tcgplayer():
    known = [{"groupId": g, "name": n} for g, n, _ in set_catalog.snapshot_groups()]
    assert new_groups(known) == []
    source = FakeSource({23821: UMBREON}, groups=known + [
        {"groupId": 99999, "name": "ME06: Nova Era", "abbreviation": "NVE"}])
    notes = resolve_offers([_umbreon()], source).notes
    assert any("COLEÇÃO NOVA" in n and "Nova Era (NVE)" in n for n in notes)


EDITIONS = ('<a href="/?view=cards/search&card=edid=773%20ed=CRI">Chaos Rising</a>'
            '<a href="/?view=cards/search&card=edid=790%20ed=ESA">Escuridão Absoluta</a>'
            '<a href="/?view=cards/search&card=edid=801%20ed=NVE">Nova Era</a>'
            '<a href="/?view=cards/search&card=edid=700%20ed=PRX">Promos</a>'
            '<a href="/?view=cards/search&card=edid=649%20ed=PRE">Evoluções Prismáticas</a>')


def test_aviso_de_edicao_nova_na_liga():
    got = newer_editions(parse_editions(EDITIONS), parse_edition_names(EDITIONS))
    assert got == ["NVE (Nova Era)"]   # Escuridão Absoluta já está na lista, pelo nome
    assert newer_editions({"ZZZ": "9"}, {}) == []      # sem ponto de comparacao


def test_set_pedido_pelo_nome():
    assert resolve_sets(["Black Bolt", "blk"]) == {"BLK": "Black Bolt"}
    assert resolve_sets(["Pitch Black"]) == {"?Pitch Black": "Pitch Black"}
    names = parse_edition_names(EDITIONS)
    assert find_code_by_name("Pitch Black", names) == "ESA"
    assert find_code_by_name("Nova Era", names) == "NVE"
    assert find_code_by_name("Inexistente", names) is None
    assert find_code_by_name("Mega Evolution", {"MEP": "Promos Mega Evolution"}) is None


def test_coleta_pelo_nome_e_com_aviso_no_topo(chrome, monkeypatch):
    chrome.pages = {"A": STORE.format("60,00")}
    real_fetch = chrome.fetch

    def fetch(self, url, *a, **kw):
        html = real_fetch(self, url, *a, **kw)
        if "edid=" in url:
            return html.replace("ed=PRE", "ed=ESA")
        return EDITIONS if "cards/search" in url else html
    monkeypatch.setattr(chrome, "fetch", fetch)
    out = chrome.collect(resolve_sets(["Pitch Black"]))
    assert [(o.card_name, o.set_name) for o in out] == [("A", "Pitch Black")]
    assert any("EDIÇÃO NOVA na Liga" in n and "NVE" in n for n in out.notes)
    assert any("ainda não confirmado" in n and "Pitch Black (ESA)" in n for n in out.notes)
    out = chrome.collect(resolve_sets(["30th Celebration", "Pitch Black"]))
    assert any("não encontrados" in n and "30th Celebration" in n for n in out.notes)
