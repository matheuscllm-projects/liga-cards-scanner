"""r16: versão especial sem preço ao lado da comum, e "Normal Forme", que é nome de carta e não acabamento."""
import pytest

from src.collectors.liga_pokemon import LigaOffer
from src.collectors.tcgcsv import resolve_offers
from tests.test_r15_2026_12_25 import H, N, _reserve, _status
from tests.test_versao_e_colecoes import PRE, FakeSource, _set

WHY = "existe versão especial sem preço para comparar"
COMMON = ("Pikachu", "025/100", H)


def _note(*cards):
    offer = LigaOffer("Pikachu", PRE, 55.0, "https://liga/u", card_number="25")
    return resolve_offers([offer], FakeSource({23821: _set(*cards)})).by_offer[0].note


@pytest.mark.parametrize("special", ["Pikachu (Staff)", "Pikachu [Staff]", "Pikachu Staff", "Pikachu - Staff",
                                     "Pikachu Master Ball Pattern", "Pikachu (Master Ball Pattern)"])
@pytest.mark.parametrize("subs", [{"Holofoil": None}, {}, {"Holofoil": 90.0, "Reverse Holofoil": None}])
def test_especial_sem_preco_manda_a_comum_a_conferir(special, subs):
    cards = COMMON, (special, "025/100", subs)
    for finish in ("", "Foil"):
        assert _status("Pikachu", "25", finish, *cards) == "review"
    assert WHY in _note(*cards)


@pytest.mark.parametrize("other", [("Pikachu V", "025/100", {"Holofoil": None}),       # outra carta
                                   ("Pikachu (Staff)", "026/100", {"Holofoil": None}),  # outro número
                                   ("Pikachu (Staff)", "025/100", {"Holofoil": 90.0})])  # especial com preço
def test_comum_segue_limpa(other):
    assert _status("Pikachu", "25", "", COMMON, other) == "approved"


@pytest.mark.parametrize("name", ["Deoxys Normal Forme", "Deoxys (Normal Forme)", "Deoxys ex (Normal Forme)",
                                  "Deoxys (Delta Species - Normal Forme)"])
def test_normal_forme_e_nome_da_carta(name):
    for finish in ("", "Foil"):
        assert _status(name, "25", finish, (name, "025/100", H)) == "approved"
    assert _reserve(name.replace("(", "").replace(")", ""), name.replace("(", "").replace(")", ""), variant="holofoil") == "approved"


@pytest.mark.parametrize("name, finish, product, subs", [
    ("Deoxys", "", "Deoxys (Normal Forme)", H), ("Deoxys (Normal Forme)", "", "Deoxys", H),   # só um lado diz
    ("Deoxys (Normal Forme)", "Normal", "Deoxys (Normal Forme)", H),                          # o rótulo contradiz o preço
    ("Deoxys (Normal Forme)", "Foil", "Deoxys (Normal Forme)", N),
    ("Pikachu Reverse Holo", "Normal", "Pikachu Reverse Holo", N)])
def test_normal_que_e_acabamento_continua_valendo(name, finish, product, subs):
    assert _status(name, "25", finish, (product, "025/100", subs)) in ("review", "sem preço")


@pytest.mark.parametrize("name, finish", [("Pikachu", "Normal"), ("Pikachu (Normal)", "")])
def test_rotulo_normal_nao_aceita_preco_de_holofoil(name, finish):
    assert _status(name, "25", finish, COMMON) == "review"
    assert _reserve(name, "Pikachu", finish, "holofoil") == "review"
    assert _status(name, "25", finish, ("Pikachu", "025/100", N)) == "approved"


def test_rotulo_normal_com_preco_normal_da_reserva_segue_limpo():
    assert _reserve("Pikachu", "Pikachu", "Normal") == "approved"
