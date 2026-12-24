"""24/12/2026: acabamento no nome do produto, versoes juntadas, pagina parcial, releitura que falha
e arquivo da retomada proprio. Offline; os precos sao inventados."""
import json
from datetime import datetime, timedelta

import pytest

from src import collect_liga_live
from src.collectors import liga_live, tcgcsv
from src.collectors.liga_live import LigaOffer
from src.collectors.tcgplayer import TCGReference
from src.matching.card_matcher import match_cards
from src.reporting.markdown import build_markdown
from src.reporting.xlsx import write_xlsx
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
    assert (got.ref.variant, got.score) == ("Holofoil", 0.9)      # "Foil" pode ser a Reverse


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
    assert not any(proof for _, _, proof in liga_live._rows(row))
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
    # a releitura so achou linha SP: prova fraca de que a oferta acabou, entao ela fica, com aviso, ate vencer
    _load_after_filter(monkeypatch, chrome, SP)
    chrome.pages = {"Umbreon": PT_HIDDEN}
    assert {o.card_name: bool(o.note) for o in chrome.collect(resume=True)} == {"Umbreon": True, "Espeon": False}
    # leu inteiro e a oferta e outra: a antiga sai
    chrome.pages = {"Umbreon": STORE.format("70,00")}
    monkeypatch.setattr(chrome, "apply_en_filter", lambda self: True)
    assert {o.card_name: (o.price_brl, bool(o.note)) for o in chrome.collect(resume=True)}["Umbreon"] == (70.0, False)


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


# ── 6. revisao automatica de 210d0eb ─────────────────────────────────────
URL = "https://liga/u"


def _offer(finish, price, name="Umbreon"):
    return LigaOffer(name, "Prismatic Evolutions", price, URL, card_number="059", finish=finish)


def _age(path, hours):
    data = json.loads(path.read_text(encoding="utf-8"))
    for entry in data["sets"]["PRE"]["cards"].values():
        entry["ts"] = (datetime.fromisoformat(entry["ts"]) - timedelta(hours=hours)).isoformat()
    path.write_text(json.dumps(data), encoding="utf-8")


GONE = "não apareceram na última"


@pytest.mark.parametrize("status", ["filtro_en_ausente", "ok"])
@pytest.mark.parametrize("finish, again", [("Master Ball", "Masterball"), ("Master Ball Foil", "Foil / Masterball")])
def test_versao_que_faltou_na_releitura_vira_aviso_sem_preco(tmp_path, finish, again, status):
    path = tmp_path / "s.json"
    liga_live.ScanState(path).mark("PRE", URL, "filtro_en_ausente", [_offer("", 10.0), _offer(finish, 200.0)])
    st = liga_live.ScanState(path, resume=True)
    st.mark("PRE", URL, "filtro_en_ausente", [_offer("", 12.0)])
    st.mark("PRE", URL, status, [_offer("", 11.0)])                                    # o aviso segue nas releituras
    got = liga_live.ScanState(path, resume=True).offers()
    assert [(o.finish, o.price_brl) for o in got] == [("", 11.0)] and "não apareceu" not in got[0].note
    [note] = [n for n in got.notes if GONE in n]
    assert f"{finish} de Umbreon 059" in note and "confira no site" in note and "200" not in note
    back = liga_live.ScanState(tmp_path / "b.json")
    back.mark("PRE", URL, "filtro_en_ausente", [_offer("", 10.0), _offer(finish, 200.0)])
    back.mark("PRE", URL, "filtro_en_ausente", [_offer("", 12.0)])
    back.mark("PRE", URL, "ok", [_offer("", 11.0), _offer(again, 90.0)])               # voltou, com outra grafia
    assert sorted(o.price_brl for o in back.offers()) == [11.0, 90.0] and back.offers().notes == []


def test_oferta_antiga_mais_barata_nao_derruba_a_atual(tmp_path):
    """Foil de R$ 25 sumiu e a comum de R$ 100 apareceu: as duas caem na mesma referencia, e so a atual vale."""
    st = liga_live.ScanState(tmp_path / "s.json")
    st.mark("PRE", URL, "filtro_en_ausente", [_offer("Foil", 25.0)])
    st.mark("PRE", URL, "filtro_en_ausente", [_offer("", 100.0)])
    ref = TCGReference("Umbreon", "Prismatic Evolutions", 100.0, "https://t/1", card_number="059", variant="Holofoil")
    assert [c.price_liga_brl for c in match_cards(st.offers(), [ref], 5.0)] == [100.0]


def test_versao_que_caiu_abaixo_do_piso_nao_volta_com_o_preco_antigo(chrome, monkeypatch):  # noqa: F811
    def rows(master):
        return _row(1, price="10,00") + _row(2, price=master, extra='<div class="extras">Master Ball</div>')
    monkeypatch.setattr(chrome, "apply_en_filter", lambda self: False)
    chrome.pages = {"Umbreon": rows("200,00")}
    assert sorted(o.price_brl for o in chrome.collect()) == [10.0, 200.0]
    chrome.pages = {"Umbreon": rows("40,00")}
    second = chrome.collect(resume=True)
    assert [o.price_brl for o in second] == [10.0] and not any(GONE in n for n in second.notes)   # estava la, so barata demais


@pytest.mark.parametrize("name, one, two, warns", [
    ("Umbreon", "", "Foil", True), ("Umbreon", "", "Holo", True), ("Umbreon", "Reverse Foil", "Foil", True), ("Umbreon", "Foil", "Holo", False),
    ("Umbreon", "Holofoil", "Foil", False), ("Umbreon", "Normal", "", False), ("Umbreon", "Master Ball", "Master Ball Foil", False),
    ("Umbreon (059)", "Foil", "", True), ("Umbreon (Full Art)", "", "Foil", True)])
def test_aviso_so_para_versao_diferente(tmp_path, name, one, two, warns):
    st = liga_live.ScanState(tmp_path / "s.json")
    st.mark("PRE", URL, "filtro_en_ausente", [_offer(one, 50.0, name)])
    st.mark("PRE", URL, "ok", [_offer(two, 60.0, name)])
    assert [o.price_brl for o in st.offers()] == [60.0] and bool(st.offers().notes) is warns


def test_loja_que_perdeu_a_master_ball_no_filtro_nao_conta_como_lida():
    shop = '<a href="?view=mp/showcase&id=55"></a>'
    master, plain = _row(7, extra=shop + '<div class="extras">Master Ball</div>'), _row(8, extra=shop)
    assert not liga_live.en_rows_complete(master, plain) and liga_live.en_rows_complete(master, master + plain)
    assert liga_live.en_rows_complete(plain, master)                                    # rotulo que so carregou depois


def test_linha_sem_id_na_primeira_pagina_tambem_e_antiga():
    shop = '<a href="?view=mp/showcase&id=55"></a>'
    first = _row(7, cond="SP", extra=shop).replace(' id="mpline_1_7"', "")
    assert "mpline" not in first
    assert not liga_live.en_rows_complete(PT + first, PT + _row(7, cond="SP", extra=shop))
    assert not liga_live.en_rows_complete(PT, PT + first)                               # linha sem id nao prova nada


def test_sem_oferta_na_releitura_nao_apaga_a_que_foi_lida_em_parte(tmp_path):
    st = liga_live.ScanState(tmp_path / "s.json")
    st.mark("PRE", URL, "filtro_en_ausente", [_offer("Master Ball", 200.0)])
    st.mark("PRE", URL, "sem_oferta_en_nm")
    assert [(o.price_brl, bool(o.note)) for o in st.offers()] == [(200.0, True)] and not st.is_done("PRE", URL)


@pytest.mark.parametrize("status, missed", [("sem_oferta_en_nm", True), ("filtro_en_ausente", True), ("falha", False), ("cf_block", False)])
def test_nota_diz_que_a_oferta_nao_apareceu_na_ultima_leitura(tmp_path, status, missed):
    path = tmp_path / "s.json"
    st = liga_live.ScanState(path)
    st.mark("PRE", URL, "filtro_en_ausente", [_offer("Master Ball", 200.0)])
    st.mark("PRE", URL, status)
    st.mark("PRE", URL, "falha")                                 # a falha seguinte nao apaga o aviso
    [got] = liga_live.ScanState(path, resume=True).offers()
    assert got.note.startswith(liga_live.UNFILTERED_NOTE) and ("não apareceu na última leitura" in got.note) is missed


@pytest.mark.parametrize("finish, subs, price", [
    ("1st Edition + Shadowless", {"Unlimited Holofoil": 20.0, "1st Edition Holofoil": 300.0}, 300.0),
    ("Primeira Edição + Sombra", {"Unlimited": 20.0, "1st Edition": 300.0}, 300.0), ("1st Edition + Promo", {"Unlimited": 20.0, "1st Edition": 300.0}, 300.0),
    ("Reverse Foil + Promo", {"Normal": 10.0, "Reverse Holofoil": 80.0}, 80.0), ("Promo + Foil", {"Normal": 1.0, "Holofoil": 50.0}, 50.0)])
def test_palavra_desconhecida_nao_apaga_o_acabamento_dito(finish, subs, price):
    got = _one(_umbreon(finish), _table(("Umbreon", subs)))
    assert got.ref.price_usd == price and got.score < 1


@pytest.mark.parametrize("finish", ["MasterballFoil", "MasterBallHolo", "MasterballHolofoil", "FoilMasterball", "BolaMestreFoil", "MasterballMirrorFoil"])
def test_bola_colada_no_acabamento_e_reconhecida(finish):
    got = _one(_umbreon(finish), _table(("Umbreon", {"Holofoil": 10.0}), ("Umbreon (Master Ball Pattern)", {"Holofoil": 80.0})))
    assert got.ref.price_usd == 80.0 and got.score < 1
    assert tcgcsv.finish_words("Non-Holo") == tcgcsv.finish_words("NonHolo") == {"nonholo"} and tcgcsv.finish_words("Holofoil") == {"holo"}


SEPARATORS = ["-", " - ", "/", "+", " + ", "_", ",", ", ", ";", "|", "&", " & ", ":", ".", "–", "*", " "]


@pytest.mark.parametrize("sep", SEPARATORS)
def test_separador_do_rotulo_nao_muda_o_resultado(sep):
    table = _table(("Umbreon", {"Holofoil": 10.0}), ("Umbreon (Master Ball Pattern)", {"Holofoil": 80.0}))
    for name, finish, price, exact in [
            ("Umbreon", f"Mirror{sep}Foil", 10.0, False), ("Umbreon", f"Foil{sep}Mirror", 10.0, False),
            (f"Umbreon (Mirror{sep}Foil)", "", 10.0, False), ("Umbreon", f"Master Ball{sep}Mirror", 80.0, False),
            ("Umbreon", f"Masterball{sep}Foil", 80.0, False), (f"Umbreon (Foil{sep}Masterball)", "", 80.0, False)]:
        got = _one(_umbreon(finish, name=name), table)
        assert (got.ref.price_usd, got.score == 1) == (price, exact), (name, finish, got)
        assert "reconhecido" not in got.note and ("Mirror" in got.note or "Mirror" not in name + finish), (name, finish, got.note)
        assert bool(tcgcsv.reserve_note(_umbreon(finish, name=name), "holofoil")), (name, finish)
    assert _one(_umbreon(f"Reverse{sep}Foil"), _table(("Umbreon", {"Reverse Holofoil": 5.0}))).score == 1.0


def test_mirror_colado_ainda_pede_conferencia():
    for finish in ("MirrorFoil", "FoilMirror", "Mirror-foil"):
        got = _one(_umbreon(finish), _table(("Umbreon", {"Holofoil": 10.0})))
        assert got.score < 1 and "Mirror" in got.note and tcgcsv.reserve_note(_umbreon(finish), "holofoil")[0]


SAME = [("Masterball", "Master Ball"), ("Master-Ball", "Master Ball"), ("Bola Mestre", "Master Ball"), ("Pokeball", "Poke Ball"),
        ("Poké Ball", "Poke Ball"), ("Pokébola", "Poke Ball"), ("Loveball", "Love Ball"), ("Friend-Ball", "Friend Ball"),
        ("Pre-Release", "Prerelease"), ("Pré Release", "Prerelease"), ("Stamped", "Stamp"), ("Oversized", "Oversize"),
        ("1ª Edição", "1st Edition"), ("First Edition", "1st Edition"), ("Primeira Edição", "1st Edition"),
        ("Reversa", "Reverse"), ("Reverse Holofoil", "Reverse Holo"), ("Master Ball Pattern", "Master Ball")]


@pytest.mark.parametrize("one, two", SAME)
def test_grafias_da_mesma_versao_dao_uma_linha_e_o_mesmo_preco(one, two):
    name = f"Umbreon ({two})"
    table = _table(("Umbreon", {"Holofoil": 10.0, "1st Edition Holofoil": 60.0, "Reverse Holofoil": 5.0}), (name, {"Holofoil": 80.0}))
    a, b = _one(_umbreon(one), table), _one(_umbreon(two), table)
    assert (a.ref.price_usd, a.ref.url, a.score) == (b.ref.price_usd, b.ref.url, b.score)
    assert tcgcsv.finish_key("Umbreon", one) == tcgcsv.finish_key("Umbreon", two) == tcgcsv.finish_key(name, "") != frozenset()
    assert _rows(("Umbreon", one, 20.0), ("Umbreon", two, 90.0)) == [20.0, 90.0]   # preco sem versao: incertas, nenhuma some


def test_versao_incerta_continua_em_linha_separada():
    offers = [_offer("Masterball", 60.0), _offer("Master Ball", 90.0)]
    ref = TCGReference("Umbreon", "Prismatic Evolutions", 50.0, "https://t/1", card_number="059", variant="Holofoil")
    for score, kept in ((1.0, 1), (0.9, 2)):
        got = match_cards(offers, [ref], 5.0, resolved={i: tcgcsv.Resolved(ref, score, "" if score == 1 else "x") for i in (0, 1)})
        assert len(got) == kept and min(c.price_liga_brl for c in got) == 60.0


@pytest.mark.parametrize("offer, product", [
    ("Prerelease Staff", "Prerelease"), ("Prerelease", "Prerelease Staff"), ("Staff Prerelease", "Staff"), ("League Winner", "League"),
    ("League", "League Winner"), ("Master Ball Stamped", "Master Ball Pattern"), ("Cosmos Staff", "Cosmos Holo"), ("Staff 2019", "Staff 2018"),
    ("Staff 2019", "Staff")])
@pytest.mark.parametrize("in_name", [False, True])
def test_outra_versao_especial_nunca_da_o_preco(offer, product, in_name):
    given = _umbreon(name=f"Umbreon ({offer})") if in_name else _umbreon(offer)
    assert _one(given, _table((f"Umbreon ({product})", {"Holofoil": 80.0}))) is None
    got = _one(given, _table(("Umbreon", {"Holofoil": 10.0}), (f"Umbreon ({product})", {"Holofoil": 5.0})))
    assert got.ref.price_usd == 10.0 and got.score < 1


@pytest.mark.parametrize("extra", ["1st Edition", "Reverse Holofoil", "First Edition", "Reverse"])
@pytest.mark.parametrize("finish", ["Foil", ""])
def test_tiragem_so_no_nome_do_produto_especial_pede_conferencia(extra, finish):
    table = _table((f"Umbreon (Master Ball Pattern) ({extra})", {"Holofoil": 80.0}))
    got = _one(_umbreon(finish, name="Umbreon (Master Ball)"), table)
    assert got.ref.price_usd == 80.0 and got.score < 1 and got.note
    same = _one(_umbreon(f"Master Ball {extra}"), _table((f"Umbreon (Master Ball Pattern) ({extra})", {
        "1st Edition Holofoil" if "Edition" in extra else "Reverse Holofoil": 80.0})))
    assert (same.score, same.note) == (1.0, "")


@pytest.mark.parametrize("first, after", [
    (_row(7, cond=""), _row(7, cond="SP")), (_row(7, "Português"), _row(7, cond="SP")), (_row(7, cond="SP", hidden=True), _row(7, cond="SP"))])
def test_linha_que_so_ficou_legivel_nao_e_linha_nova(first, after):
    assert not liga_live.en_rows_complete(PT + first, PT + after)
    assert liga_live.en_rows_complete(PT + first, PT + after + _row(8, cond="SP"))


def test_linha_antiga_com_id_novo_nao_e_linha_nova():
    def row(sid, seller, cond="SP", extra=""):
        return _row(sid, cond=cond, extra=f'<a href="?view=mp/showcase&id={seller}"></a>' + extra)
    assert not liga_live.en_rows_complete(PT + row(7, 55), PT + row(99, 55))
    assert not liga_live.en_rows_complete(PT + row(7, 55, cond=""), PT + row(99, 55))
    assert liga_live.en_rows_complete(PT + row(7, 55), PT + row(99, 55) + row(100, 56))


@pytest.mark.parametrize("hidden", [False, True])
def test_linha_em_portugues_da_mesma_loja_nao_impede_a_prova(hidden):
    shop = '<a href="?view=mp/showcase&id=55"></a>'
    first = _row(7, "Português", extra=shop)
    after = _row(7, "Português", extra=shop, hidden=hidden)
    assert liga_live.en_rows_complete(first, after + _row(99, cond="SP", extra=shop))
    assert not liga_live.en_rows_complete(first, after + _row(7, cond="SP", extra=shop))


# --- versao sem acabamento no rotulo, "Non-Foil" e "Foil" que so acha a Reverse --------------------

@pytest.mark.parametrize("product, finish, name", [
    ("Umbreon (Master Ball Pattern)", "Master Ball", "Umbreon"), ("Umbreon (Master Ball Pattern)", "", "Umbreon (Master Ball Pattern)"),
    ("Umbreon (Cosmos Holo)", "Cosmos", "Umbreon"), ("Umbreon (Goldenrod Game Corner)", "Goldenrod Game Corner", "Umbreon"),
    ("Umbreon (105 Secret Rare)", "105 Secret Rare", "Umbreon")])
def test_versao_sem_acabamento_com_preco_da_reverse_pede_conferencia(product, finish, name):
    def got(prices):
        return _one(_umbreon(finish, name=name), _table((product, prices)))
    both = got({"Holofoil": 40.0, "Reverse Holofoil": 5.0})
    assert both.ref.price_usd == 5.0 and both.score < 1 and "Reverse" in both.note
    unpriced = got({"Holofoil": None, "Reverse Holofoil": 5.0})
    assert unpriced.score < 1
    for prices, score in (({"Reverse Holofoil": 5.0}, 1.0), ({"Holofoil": 5.0}, 1.0), ({"Holofoil": 5.0, "Reverse Holofoil": 40.0}, 0.9)):
        assert (got(prices).ref.price_usd, got(prices).score) == (5.0, score), prices


@pytest.mark.parametrize("finish", ["Non-Foil", "NonFoil", "Non Foil", "SemFoil", "Sem Foil", "NaoFoil", "Não-Foil", "NonHolo", "Sem Holo",
                                    "Não Holográfica", "NãoHolográfica"])
def test_sem_foil_nunca_pega_o_preco_da_foil(finish):
    got = _one(_umbreon(finish), _table(("Umbreon", {"Normal": 10.0, "Holofoil": 40.0, "Reverse Holofoil": 80.0})))
    assert got.ref.price_usd == 10.0 and got.score < 1


@pytest.mark.parametrize("finish", ["ReverseHolografica", "ReverseHolográfica", "Reverse Holografica", "ReverseFoil"])
def test_reverse_holografica_colada_e_reverse(finish):
    got = _one(_umbreon(finish), _table(("Umbreon", {"Normal": 10.0, "Reverse Holofoil": 80.0})))
    assert got.ref.price_usd == 80.0 and "Reverse" in got.ref.variant


@pytest.mark.parametrize("prices", [{"Holofoil": 40.0, "Reverse Holofoil": 5.0}, {"Normal": 1.0, "Reverse Holofoil": 5.0},
                                    {"Reverse Holofoil": 5.0}, {"Holofoil": None, "Reverse Holofoil": 5.0}])
@pytest.mark.parametrize("finish", ["Foil", "Holo", "Holofoil"])
def test_foil_com_preco_da_reverse_nunca_sai_exato(finish, prices):
    got = _one(_umbreon(finish), _table(("Umbreon", prices)))
    assert "Reverse" in got.ref.variant and got.score < 1 and got.note


@pytest.mark.parametrize("finish", ["Non-Foil", "Non-Holo", "Sem Foil"])
@pytest.mark.parametrize("product", ["Umbreon (Non-Holo)", "Umbreon"])
def test_non_foil_so_vale_acabamento_nao_holografico(finish, product):
    def got(prices, name="Umbreon", label=finish):
        return _one(_umbreon(label, name=name), _table((product, prices)))
    both = got({"Normal": 90.0, "Holofoil": 50.0, "Reverse Holofoil": 5.0})
    assert (both.ref.price_usd, both.ref.variant.split(" · ")[-1]) == (90.0, "Normal")
    for only in ("Holofoil", "Reverse Holofoil", "1st Edition Holofoil", "Unlimited Holofoil"):
        assert got({only: 50.0}).score < 1 and got({only: 50.0, "Normal": None}) is None, only       # sem preco: n/d
    named = got({"Normal": 90.0, "Holofoil": 50.0}, f"Umbreon ({finish})", "")          # dito no nome vale igual
    assert named.ref.price_usd == 90.0 and got({"Holofoil": 50.0}, f"Umbreon ({finish})", "").score < 1
    assert not tcgcsv._finish_matches({"nonholo"}, "Holofoil", True) and tcgcsv._finish_matches({"nonholo"}, "Normal", False)


@pytest.mark.parametrize("finish, price", [("1st Edition Non-Foil", 300.0), ("Non-Foil", 20.0)])
def test_sem_o_acabamento_na_tabela_a_tiragem_dita_ainda_vale(finish, price):
    got = _one(_umbreon(finish), _table(("Umbreon", {"1st Edition Holofoil": 300.0, "Unlimited Holofoil": 20.0})))
    assert got.ref.price_usd == price and got.score < 1


# --- "a conferir" fora do calculo de arbitragem (decisao do Matheus, 24/12/2026) ---------------------
def _conferir_e_certas():
    ref = TCGReference("Umbreon", "Prismatic Evolutions", 100.0, "https://t/1", card_number="059", variant="Holofoil")
    def offer(price, url, note=""):
        return LigaOffer("Umbreon", "Prismatic Evolutions", price, url, card_number="059", finish="Foil", note=note)
    return match_cards([offer(60.0, "https://liga/duvida", "lida sem o filtro"), offer(300.0, "https://liga/certa"),
                        offer(450.0, "https://liga/cara"), offer(10.0, "https://liga/barata", "lida sem o filtro")], [ref], 5.0)


def test_a_conferir_nao_tem_margem_nem_entra_no_ranking():
    out = _conferir_e_certas()
    assert [(c.liga_url[13:], c.status, c.margin_percent) for c in out] == [
        ("certa", "approved", 40.0), ("cara", "rejected", 10.0), ("duvida", "review", None), ("barata", "review", None)]
    assert [c.roi_percent is None for c in out] == [False, False, True, True]
    assert all(c.price_liga_brl and c.price_tcg_usd and c.match_note for c in out[2:])       # o que se precisa para conferir


def test_a_conferir_sai_em_lista_a_parte_sem_lucro_e_fora_do_total():
    text = build_markdown(_conferir_e_certas(), 5.0)
    assert "2 ofertas comparadas, 1 aprovadas" in text and "2 a conferir, fora do cálculo" in text
    before, after = text.split("## ⚠️ A conferir (fora do cálculo de arbitragem)")
    assert "duvida" not in before and "barata" not in before and "certa" in before and "cara" in before
    rows = [line.split(" | ") for line in after.splitlines() if "https://liga/" in line]
    assert len(rows) == 2 and all((r[1], r[2], r[5]) == ("—", "—", "—") for r in rows)       # margem, ROI e diferenca


def test_a_conferir_tem_aba_propria_na_planilha(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    write_xlsx(_conferir_e_certas(), tmp_path / "r.xlsx")
    book = openpyxl.load_workbook(tmp_path / "r.xlsx")
    links = {ws.title: [row[7].value[13:] for row in ws.iter_rows(min_row=2)] for ws in book}
    assert links == {"Deals": ["certa", "cara"], "A conferir": ["duvida", "barata"]}
    assert {row[5].value for row in book["A conferir"].iter_rows(min_row=2)} == {None}


# --- motivo de cada linha a conferir, e a conta por motivo ------------------------------------------
@pytest.mark.parametrize("finish, versao, only", [
    ("Master Ball", {"Holofoil": 40.0}, True),                               # so e mais cara que a comum
    ("Master Ball", {"Holofoil": 40.0, "Reverse Holofoil": 30.0}, False),    # e o acabamento tambem e incerto
    ("Master Ball + Staff", {"Holofoil": 40.0}, False), ("Master Ball", {"Holofoil": 1.0}, None)])
def test_so_a_versao_mais_cara_tem_motivo_proprio(finish, versao, only):
    got = _one(_umbreon(finish), _table(("Umbreon", {"Holofoil": 2.0}), ("Umbreon (Master Ball Pattern)", versao)))
    assert (got.score, got.pricier) == (1.0, False) if only is None else got.score < 1 and got.pricier is only


def test_o_resumo_conta_as_linhas_a_conferir_por_motivo():
    ref = TCGReference("Umbreon", "X", 100.0, "https://t/1", variant="Holofoil")
    offers = [LigaOffer("Umbreon", "X", 60.0 + i, f"https://liga/{i}", note=note) for i, note in enumerate(["", "", "sem filtro", ""])]
    found = {0: tcgcsv.Resolved(ref, 0.9, "preço da versão Y", True), 1: tcgcsv.Resolved(ref, 0.9, "a oferta diz Mirror"),
             2: tcgcsv.Resolved(ref, 0.9, "preço da versão Y", True), 3: tcgcsv.Resolved(ref, 0.9, "preço da versão Y", True)}
    text = build_markdown(match_cards(offers, [], 5.0, resolved=found), 5.0)
    assert ("> Por motivo: versão mais cara que a mais barata da carta: 2 · carta, versão ou acabamento incerto: 1 · "
            "leitura da página incompleta: 1") in text
    assert "0.90 (versão mais cara que a mais barata da carta: preço da versão Y)" in text


# ── 12. rodada 3 da revisao: na duvida, a conferir ───────────────────────
def test_so_sem_sombra_inteiro_e_shadowless():
    table = _table(("Umbreon", {"Holofoil": 20.0}), ("Umbreon (Shadowless)", {"Holofoil": 10.0}))
    only = _table(("Umbreon (Shadowless)", {"Holofoil": 10.0}))
    for said in ("Sem Sombra", "sem sombra", "Shadowless"):
        got = _one(_umbreon(said), table)
        assert (got.ref.price_usd, got.score) == (10.0, 1.0), said
    for said in ("Sombra", "Com Sombra", "Shadow"):
        for cards in (table, only):
            got = _one(_umbreon(said), cards)
            assert got is None or got.score < 1 and got.note, said
        assert tcgcsv.reserve_note(_umbreon(said), "holofoil")[0]


@pytest.mark.parametrize("name, finish", [("Umbreon", "Pattern"), ("Umbreon", "Padrão"), ("Umbreon (Pattern)", ""),
                                          ("Umbreon", "Pattern Foil"), ("Umbreon", "Edition"), ("Umbreon", "Non-Foil Foil")])
def test_rotulo_que_nao_diz_a_versao_vai_a_conferir_nas_duas_fontes(name, finish):
    ref = TCGReference("Umbreon", "Prismatic Evolutions", 100.0, "https://t/1", card_number="059",
                       variant="holofoil", source="pokemontcg")
    offers = [_umbreon(""), _umbreon(finish, name=name)]
    products = _table(("Umbreon", {"Holofoil": 100.0}))
    for rows in (match_cards(offers, [ref], 5.0),
                 match_cards(offers, [], 5.0, resolved={i: _one(o, products) for i, o in enumerate(offers)})):
        assert [c.status for c in rows] == ["approved", "review"] and rows[1].match_note


def test_versao_vaga_na_tabela_nao_da_preco_certo_a_carta_comum():
    got = _one(_umbreon(""), _table(("Umbreon (Pattern)", {"Holofoil": 50.0})))
    assert got is None or got.score < 1


@pytest.mark.parametrize("again, status", [(True, "ok"), (False, "lista_incompleta")])
def test_lista_que_nao_estabilizou_vai_a_conferir_e_e_relida(chrome, monkeypatch, again, status):  # noqa: F811
    monkeypatch.setattr(liga_live.time, "sleep", lambda s: None)
    monkeypatch.setattr(chrome, "_scroll_until_stable", lambda self, sel: False)
    chrome.pages = {"A": STORE.format("60,00")}
    [first] = out = chrome.collect()
    assert "não terminou de carregar" in first.note and any("incompleta" in n for n in out.notes)
    ref = TCGReference("A", "Prismatic Evolutions", 100.0, "https://t/1", card_number=first.card_number, variant="Holofoil")
    [row] = match_cards([first], [ref], 5.0)
    assert (row.status, row.margin_percent, row.review_reason) == ("review", None, "leitura da página incompleta")
    monkeypatch.setattr(chrome, "_scroll_until_stable", lambda self, sel: again)
    [second] = chrome.collect(resume=True)
    assert chrome.visits == ["A"] and (second.note == "") is again
    [card] = json.loads(chrome.state.read_text(encoding="utf-8"))["sets"]["PRE"]["cards"].values()
    assert card["status"] == status


def test_lista_cortada_sem_oferta_nao_vira_sem_oferta(chrome, monkeypatch):  # noqa: F811
    monkeypatch.setattr(liga_live.time, "sleep", lambda s: None)
    monkeypatch.setattr(chrome, "_scroll_until_stable", lambda self, sel: False)
    chrome.pages = {"A": PT}
    _load_after_filter(monkeypatch, chrome, SP)
    out = chrome.collect()
    assert list(out) == [] and "NÃO foram lidas" in out.notes[0] and "não terminou" in out.notes[0]


def test_staff_non_foil_acha_a_staff_e_o_acabamento():
    got = _one(_umbreon("Staff Non-Foil"), _table(("Umbreon", {"Holofoil": 1.0}), ("Umbreon (Staff)", {"Normal": 30.0})))
    assert (got.ref.price_usd, got.pricier) == (30.0, True) and got.score < 1
    got = _one(_umbreon("Staff Non-Foil"), _table(("Umbreon", {"Holofoil": 1.0}), ("Umbreon (Staff)", {"Holofoil": 30.0})))
    assert got.score < 1 and not got.pricier


def test_masterball_e_master_ball_so_mais_caras_contam_uma_vez():
    offers = [LigaOffer("Umbreon", "Prismatic Evolutions", p, "https://liga/u", card_number="059", finish=f)
              for f, p in (("Masterball", 90.0), ("Master Ball", 95.0))]
    table = _table(("Umbreon", {"Holofoil": 10.0}), ("Umbreon (Master Ball Pattern)", {"Holofoil": 80.0}))
    rows = match_cards(offers, [], 5.0, resolved={i: _one(o, table) for i, o in enumerate(offers)})
    assert [(c.price_liga_brl, c.status) for c in rows] == [(90.0, "review")]


@pytest.mark.parametrize("name", ["Umbreon", "Ultra Ball", "Metal Energy"])
def test_nome_da_carta_nao_esconde_a_versao_que_faltou(tmp_path, name):
    state = liga_live.ScanState(tmp_path / "s.json")
    state.mark("PRE", "u", "filtro_en_ausente", [_offer("Foil", 90.0, name)])
    state.mark("PRE", "u", "ok", [_offer("", 70.0, name)])
    assert any("não apareceram" in n and "Foil" in n for n in state.offers().notes)


# ── 13. conferencia da volta unica: referencia que nao diz a versao ──────
def test_planilha_nao_diz_a_versao_e_nunca_aprova():
    ref = TCGReference("Umbreon", "Prismatic Evolutions", 50.0, "https://t/1", card_number="059")
    rows = match_cards([_offer("", 60.0), _offer("Master Ball", 90.0)], [ref], 5.0)
    assert [(c.price_liga_brl, c.status) for c in rows] == [(60.0, "review"), (90.0, "review")]
    assert all("planilha" in c.match_note and c.margin_percent is None for c in rows)


@pytest.mark.parametrize("name, finish", [("Umbreon", "MirrorFoil"), ("Umbreon", "Mirror"), ("Umbreon (Mirror Foil)", ""), ("Umbreon", "")])
def test_mirror_nos_dois_lados_continua_a_conferir(name, finish):
    got = _one(_umbreon(finish, name=name), _table(("Umbreon (Mirror Foil)", {"Holofoil": 50.0})))
    assert got is None or got.score < 1 and got.note


@pytest.mark.parametrize("base", ["Umbreon (Staff)", "Umbreon"])
def test_tiragem_dita_escolhe_o_produto_da_tiragem(base):
    first = base[:-1] + " 1st Edition)" if base.endswith(")") else "Umbreon (1st Edition)"
    said = "Staff 1st Edition" if "Staff" in base else "1st Edition"
    table = _table((base, {"Unlimited": 70.0}), (first, {"1st Edition": 120.0}))
    assert _one(_umbreon(said), table).ref.price_usd == 120.0
    assert _one(_umbreon(said.replace("1st Edition", "").strip()), table).ref.price_usd == 70.0


def test_non_foil_e_resolvido_dentro_da_versao_anunciada():
    got = _one(_umbreon("Staff Non-Foil"), _table(("Umbreon (Non-Holo)", {"Normal": 5.0}), ("Umbreon (Staff)", {"Normal": 80.0})))
    assert got.ref.price_usd == 80.0 and got.pricier


def test_mesma_versao_em_outra_grafia_nao_prova_que_o_filtro_trouxe_o_resto():
    def page(sid, finish):
        shop = '<a href="?view=mp/showcase&id=7"></a>' + f'<div class="extras" title="Extra: {finish}"></div>'
        return ROW.format(sid, "", "90,00", "Inglês", QUALITY.format("SP") + shop)
    assert not liga_live.en_rows_complete(page(1, "Masterball"), page(2, "Master Ball"))
    assert liga_live.en_rows_complete(page(1, "Masterball"), page(2, "Poke Ball"))


# ── 14. o rotulo serve a mais de um acabamento: a conferir, com motivo proprio ──
@pytest.mark.parametrize("finish, subs, reason", [
    ("Foil", {"Holofoil": 9.0, "Reverse Holofoil": 40.0}, tcgcsv.FOIL_MANY), ("Foil", {"Holofoil": 9.0, "Reverse Holofoil": None}, tcgcsv.FOIL_MANY),
    ("", {"Normal": 9.0, "Holofoil": 40.0}, tcgcsv.PLAIN_MANY), ("", {"Normal": 9.0, "Unlimited": 9.0}, tcgcsv.PLAIN_MANY),
    ("Foil", {"Normal": 9.0, "Holofoil": 9.0}, ""), ("", {"Holofoil": 9.0}, ""), ("", {"Normal": 9.0, "Reverse Holofoil": 40.0}, ""),
    ("Reverse Foil", {"Reverse Holofoil": 9.0, "Normal": 9.0}, ""), ("", {"Unlimited": 9.0, "1st Edition": 40.0}, "")])
def test_mais_de_um_acabamento_possivel_vai_a_conferir_nas_duas_fontes(finish, subs, reason):
    offer = _offer(finish, 10.0)
    [table] = match_cards([offer], [], 5.0, resolved={0: _one(offer, _table(("Umbreon", subs)))})
    assert (table.status == "review", table.review_reason) == (bool(reason), reason)
    camel = {"Holofoil": "holofoil", "Reverse Holofoil": "reverseHolofoil", "Normal": "normal", "Unlimited": "unlimited", "1st Edition": "1stEdition"}
    chosen = "reverseHolofoil" if "Reverse" in finish else "holofoil" if finish else camel[next(iter(subs))]
    ref = TCGReference("Umbreon", offer.set_name, 9.0, "https://t/1", card_number="059", variant=chosen, source="pokemontcg",
                       variants=tuple(camel[s] for s in subs))
    [backup] = match_cards([offer], [ref], 5.0)
    assert (backup.status == "review", backup.review_reason) == (bool(reason), reason)


def test_resumo_conta_os_dois_motivos_de_acabamento():
    table = _table(("Umbreon", {"Normal": 9.0, "Holofoil": 40.0, "Reverse Holofoil": 60.0}))
    offers = [LigaOffer("Umbreon", "Prismatic Evolutions", 60.0, f"https://liga/{i}", card_number="059", finish=f) for i, f in enumerate(["", "", "Foil"])]
    text = build_markdown(match_cards(offers, [], 5.0, resolved={i: _one(o, table) for i, o in enumerate(offers)}), 5.0)
    assert f"{tcgcsv.FOIL_MANY}: 1 · {tcgcsv.PLAIN_MANY}: 2" in text
