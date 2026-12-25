"""r15: achados da sonda da r14 (checkpoint, função comum, versão sem parênteses, acabamento, ano e sexo)."""
import json
import sys

import pytest

from src.collectors import liga_live
from src.collectors.liga_pokemon import LigaOffer
from src.collectors.tcgcsv import resolve_offers
from src.collectors.tcgplayer import TCGReference
from src.matching.card_matcher import match_cards
from tests.test_versao_e_colecoes import PRE, FakeSource, _set

H, N = {"Holofoil": 20.0}, {"Normal": 20.0}


def _status(name, num, finish, *cards):
    offer = LigaOffer(name, PRE, 55.0, "https://liga/u", card_number=num, finish=finish)
    resolved = resolve_offers([offer], FakeSource({23821: _set(*cards)}))
    got = match_cards([offer], [], 5.2, resolved=resolved.by_offer)
    return got[0].status if got else "sem preço"


def _reserve(name, ref_name, finish="", variant="normal", num="25"):
    offer = LigaOffer(name, PRE, 55.0, "https://liga/u", card_number=num, finish=finish)
    ref = TCGReference(card_name=ref_name, set_name=PRE, price_usd=20.0, url="https://tcg/1",
                       card_number=num, variant=variant, source="pokemontcg", variants=(variant,))
    got, = match_cards([offer], [ref], 5.2)
    return got.status


# 3. versão sem parênteses, nos dois sentidos
VERSIONS = ["Master Ball Pattern", "Poke Ball Pattern", "- Reverse", "Prerelease", "Cosmos Holo"]


@pytest.mark.parametrize("extra", VERSIONS)
@pytest.mark.parametrize("finish", ["", "Foil"])
def test_comum_mais_cara_que_a_versao_sem_parenteses(extra, finish):
    assert _status("Pikachu", "25", finish, ("Pikachu", "025/100", H),
                   (f"Pikachu {extra}", "025/100", {"Holofoil": 10.0})) == "review"


def test_versao_sem_parenteses_mais_cara_que_a_comum():
    assert _status("Pikachu Master Ball Pattern", "25", "", ("Pikachu", "025/100", {"Holofoil": 10.0}),
                   ("Pikachu Master Ball Pattern", "025/100", H)) == "review"


def test_outra_carta_no_mesmo_numero_nao_vira_versao():
    assert _status("Pikachu", "25", "", ("Pikachu", "025/100", H),
                   ("Pikachu V", "025/100", {"Holofoil": 10.0})) == "approved"


# 4. acabamento no nome, sem parênteses
@pytest.mark.parametrize("name", ["Pikachu Reverse Holo", "Pikachu Holo"])
@pytest.mark.parametrize("finish", ["Normal", ""])
def test_nome_e_acabamento_se_contradizem(name, finish):
    assert _status(name, "25", finish, (name, "025/100", N)) == "review"


# 5. ano e sexo, na tabela do dia e na reserva
PAIRS = [("Pikachu - 2019", "Pikachu"), ("Pikachu - SM2019", "Pikachu"), ("Pikachu", "Pikachu - 2019"),
         ("Nidoran (F)", "Nidoran♂"), ("Nidoran♀", "Nidoran♂"), ("Nidoran", "Nidoran♂")]


@pytest.mark.parametrize("offer,product", PAIRS)
def test_ano_e_sexo_na_tabela(offer, product):
    assert _status(offer, "25", "", (product, "025/100", N)) != "approved"


@pytest.mark.parametrize("offer,product", PAIRS)
def test_ano_e_sexo_na_reserva(offer, product):
    assert _reserve(offer, product) == "review"


@pytest.mark.parametrize("offer,product", [("Nidoran♀", "Nidoran F"), ("Nidoran (F)", "Nidoran♀")])
def test_mesmo_sexo_e_a_mesma_carta(offer, product):
    assert _status(offer, "25", "", (product, "025/100", N)) == "approved"


# 2. arte e raridade
def test_pessoa_do_desenho_so_e_neutra_em_professor_e_boss():
    assert _status("Boss's Orders", "25", "", ("Boss's Orders (Ghetsis)", "025/100", N)) == "approved"
    assert _status("Pikachu", "25", "", ("Pikachu (Ghetsis)", "025/100", N)) == "review"


@pytest.mark.parametrize("word", ["Rare", "Common", "Uncommon", "Shiny", "Prime", "Secret", "Full Art", "Alt Art"])
def test_arte_no_anuncio_com_numero_unico_passa(word):
    assert _status(f"Pikachu ({word})", "25", "", ("Pikachu", "025/100", N)) == "approved"


@pytest.mark.parametrize("word", ["Shiny", "Prime", "Secret", "Full Art", "Alt Art"])
def test_arte_no_anuncio_sem_numero_unico_nao_passa(word):
    assert _status(f"Pikachu ({word})", "25", "", ("Pikachu", "025/100", N),
                   ("Pikachu (Staff)", "025/100", N)) == "review"


@pytest.mark.parametrize("word", ["Shiny", "Secret", "Full Art", "Alternate Art"])
def test_arte_so_no_produto(word):
    assert _status("Pikachu", "25", "", (f"Pikachu ({word})", "025/100", N)) == "approved"
    assert _status("Pikachu", "", "", (f"Pikachu ({word})", "025/100", N)) == "review"


@pytest.mark.parametrize("word", ["Staff", "Master Ball Pattern", "1st Edition", "X", "Zorblat"])
def test_padrao_tiragem_e_palavra_desconhecida_sobram(word):
    assert _status("Pikachu", "25", "", (f"Pikachu ({word})", "025/100", N)) != "approved"


@pytest.mark.parametrize("word", ["Shiny", "Prime", "Secret", "Full Art"])
def test_reserva_nao_separa_arte(word):
    assert _reserve(f"Pikachu ({word})", "Pikachu") == "review"


# 1. checkpoint de outra regra
def _old_state(path, rule=None):
    data = {"version": 1, "created": "2026-12-25T00:00:00", "min_price": None, "sets": {}}
    if rule:
        data["rule"] = rule
    path.write_text(json.dumps(data), encoding="utf-8")
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("rule", [None, "r14"])
def test_checkpoint_de_outra_regra_e_recusado_e_guardado(tmp_path, caplog, rule):
    path = tmp_path / "s.json"
    before = _old_state(path, rule)
    state = liga_live.ScanState(path, resume=True)
    state.mark("PRE", "u", "ok")
    old, = tmp_path.glob("s_anterior_*.json")
    assert old.read_text(encoding="utf-8") == before
    assert "refaça a leitura" in caplog.text
    assert json.loads(path.read_text(encoding="utf-8"))["rule"] == liga_live.ScanState.RULE


def test_checkpoint_da_mesma_regra_e_retomado(tmp_path):
    path = tmp_path / "s.json"
    liga_live.ScanState(path).mark("PRE", "u", "ok")
    assert liga_live.ScanState(path, resume=True).is_done("PRE", "u")
    assert not list(tmp_path.glob("s_anterior_*"))


def test_exportar_checkpoint_de_outra_regra_nao_escreve(tmp_path, monkeypatch, capsys):
    from scripts import export_state_offers as E
    path, csv = tmp_path / "s.json", tmp_path / "o.csv"
    before = _old_state(path)
    monkeypatch.setattr(E, "DEFAULT_STATE_PATH", path)
    monkeypatch.setattr(E, "DEFAULT_CSV_PATH", csv)
    assert E.main() == 1
    assert "refaça a leitura" in capsys.readouterr().err
    assert not csv.exists() and path.read_text(encoding="utf-8") == before
