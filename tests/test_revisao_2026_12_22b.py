"""Regressoes da segunda leva da revisao de 2026-12-22 (offline)."""
import io
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src import collect_liga_live
from src.collectors import liga_live, pokemontcg
from src.collectors.liga_live import (
    LigaBlockedError, SellerOffer, build_class_digit_map, decode_price_div, parse_brl,
    parse_listing_cards, parse_seller_offers)
from src.collectors.liga_pokemon import LigaOffer
from src.collectors.tcgplayer import (
    MAX_CONSECUTIVE_FAILURES, TCGReference, fetch_reference_prices)
from src.matching.card_matcher import match_cards
from src.matching.normalization import normalize_card_number
from src.pricing.currency import exchange_rate_warning, get_exchange_rate
from src.reporting.markdown import build_markdown, carta_label
from tests.test_revisao_2026_12_22 import (  # noqa: F401  (fixtures)
    STORE, _card, _price, _run_csv, api, chrome)

FIXTURES = Path(__file__).parent / "fixtures"
SEP = '<div style="background-image:url(/v2.png)"></div>'


# ── leitura do preco ─────────────────────────────────────────────────────
@pytest.mark.parametrize("text, value", [
    ("R$ 1.089,90", 1089.90), ("R$ 1089,90", 1089.90), ("R$ 90", 90.0),
    ("R$ 1.234.567,00", 1234567.0), ("R$ 1.500", 1500.0),
    ("R$ 1089.90", None), ("R$ 89.9", None), ("R$ 1,089.90", None)])
def test_preco_em_texto_so_no_formato_brasileiro(text, value):
    assert parse_brl(text) == value


def test_preco_por_imagem_sem_centavos_e_ilegivel():
    html = '<div class="aaaaa"></div>' * 4
    assert decode_price_div(_price(html), {"aaaaa": "1"}) is None


def test_dois_sprites_na_pagina_nao_trocam_os_digitos():
    """Duas levas de vendedores, cada uma com o SEU sprite. Ler tudo no primeiro
    dava um numero plausivel e errado."""
    import numpy as np
    from PIL import Image

    raw = (FIXTURES / "liga_digit_sprite.jpg").read_bytes()
    img = np.asarray(Image.open(io.BytesIO(raw)).convert("L"))
    page = (FIXTURES / "liga_card_page_sprite.html").read_text(encoding="utf-8")
    rules = re.findall(r"\.([A-Za-z]{5})\{background-position:-(\d+)px -(\d+)px", page)
    single = build_class_digit_map(page, lambda url: raw)
    # segundo sprite: as mesmas posicoes mostram o digito da regra seguinte
    other = img.copy()
    for (_, x, y), (_, x2, y2) in zip(rules, rules[1:] + rules[:1]):
        x, y, x2, y2 = map(int, (x, y, x2, y2))
        other[y:y + 15, x:x + 7] = img[y2:y2 + 15, x2:x2 + 7]
    buf = io.BytesIO()
    Image.fromarray(other).save(buf, "PNG")

    a, b = rules[0][0], next(
        r[0] for i, r in enumerate(rules)
        if i and single[r[0]] != single[rules[(i + 1) % len(rules)][0]])
    follow = {r[0]: single[rules[(i + 1) % len(rules)][0]] for i, r in enumerate(rules)}
    css = ("<style>.sprA{background-image:url(//x/imgnum/a.jpg)}"
           ".sprB{background-image:url('//x/imgnum/b.jpg')}"
           + "".join(f".{c}{{background-position:-{x}px -{y}px;}}" for c, x, y in rules)
           + "</style>")
    cmap = build_class_digit_map(
        css, lambda url: raw if url.endswith("a.jpg") else buf.getvalue())

    def price(sprite):
        d = '<div class="{} {}"></div>'.format
        return decode_price_div(_price(d(b, sprite) + SEP + d(sprite, a) * 2), cmap)
    assert price("sprA") == float(f"{single[b]}.{single[a] * 2}")
    assert price("sprB") == float(f"{follow[b]}.{follow[a] * 2}")
    assert price("sprA") != price("sprB")
    assert price("semsprite") is None       # nao sabe de qual sprite: ilegivel


def test_duas_bandeiras_e_combo_e_nao_ingles():
    assert not SellerOffer(10.0, ["Português", "Inglês"], "NM").is_en
    assert SellerOffer(10.0, ["Inglês"], "NM").is_en
    assert not SellerOffer(10.0, [], "NM").is_en


# ── listagem ─────────────────────────────────────────────────────────────
def _item(name, ed, num):
    return ('<div class="card-item"><a class="main-link-card" href="/?view=cards/card'
            f'&card={name}&ed={ed}&num={num}"></a></div>')


def test_carta_de_outra_edicao_na_listagem_e_ignorada():
    cards = parse_listing_cards(_item("A", "PRE", 1) + _item("B", "SSP", 2)
                                + _item("C", "pre", 3), "PRE")
    assert [c.name for c in cards] == ["A", "C"]


def test_set_que_nao_abre_nao_derruba_os_outros(chrome, monkeypatch):
    monkeypatch.setattr(liga_live.time, "sleep", lambda s: None)
    chrome.pages = {"A": STORE.format("60,00")}
    real_fetch, tries = chrome.fetch, []

    def fetch(self, url, wait_selector, scroll_count_selector=None):
        if "edid=2" in url:
            tries.append(url)
            raise LigaBlockedError("cf")
        html = real_fetch(self, url, wait_selector, scroll_count_selector)
        if "edid=" not in url and "cards/search" in url:
            html += '<a href="?view=cards/search&card=edid=2%20ed=SSP">x</a>'
        return html
    monkeypatch.setattr(chrome, "fetch", fetch)
    sets = {"SSP": "Surging Sparks", "PRE": "Prismatic Evolutions"}
    out = chrome.collect(sets)
    assert [o.card_name for o in out] == ["A"] and len(tries) == liga_live.LISTING_ATTEMPTS
    assert any("SSP" in n and "--resume" in n for n in out.notes)
    chrome.collect(sets, resume=True)
    assert chrome.visits == []              # a PRE ja lida nao e refeita
    with pytest.raises(LigaBlockedError):   # nenhum set abriu: falha, nao "0 ofertas"
        chrome.collect({"SSP": "Surging Sparks"})


def test_listagem_cortada_e_avisada(chrome):
    chrome.pages = {"A": STORE.format("60,00")}
    chrome.scroll_complete = False
    assert any("cortada" in n for n in chrome.collect().notes)


def test_vendedor_ilegivel_ao_lado_do_escolhido_sobrevive_ao_resume(chrome):
    ilegivel = STORE.format("").replace("R$ ", '<div class="zzzzz"></div>')
    chrome.pages = {"A": STORE.format("60,00") + ilegivel, "B": RuntimeError("x")}
    assert any("A 1" in n and "ilegível" in n for n in chrome.collect().notes)
    chrome.pages = {**chrome.pages, "B": STORE.format("70,00")}
    assert any("A 1" in n and "ilegível" in n for n in chrome.collect(resume=True).notes)


def test_resume_refaz_so_as_cartas_velhas(chrome):
    chrome.pages = {"A": STORE.format("60,00"), "B": STORE.format("70,00")}
    chrome.collect()
    data = json.loads(chrome.state.read_text(encoding="utf-8"))
    data["finished"] = False
    data["created"] = (datetime.now() - timedelta(hours=20)).isoformat()
    first = next(iter(data["sets"]["PRE"]["cards"].values()))
    first["ts"] = data["created"]
    chrome.state.write_text(json.dumps(data), encoding="utf-8")
    out = chrome.collect(resume=True)
    assert chrome.visits == ["A"] and len(out) == 2
    assert datetime.now() - datetime.fromisoformat(out.oldest_price_at) < timedelta(hours=1)


# ── referencia de preco ──────────────────────────────────────────────────
def test_set_antigo_usa_a_unlimited_e_nao_a_primeira_edicao(api):
    card = _card("Vileplume", "Jungle", "15", 0)
    card["tcgplayer"]["prices"] = {"1stEditionHolofoil": {"market": 200.0},
                                   "unlimitedHolofoil": {"market": 25.0}}
    api.answers = lambda q, n: [card]
    assert pokemontcg.fetch_price("Vileplume", "Jungle", "15", delay_after=0).price_usd == 25.0


def test_conexao_cortada_tenta_de_novo(api):
    api.answers = lambda q, n: (ConnectionResetError("x") if n == 1 else
                                [_card("Mew ex", "151", "205", 50.0)])
    assert pokemontcg.fetch_price("Mew ex", "151", "205", delay_after=0).price_usd == 50.0


def test_api_fora_do_ar_para_cedo_e_conta_todas(api):
    api.answers = lambda q, n: OSError("fora")
    queries = [("X", "Y", str(i)) for i in range(1, 51)]
    assert fetch_reference_prices(source="pokemontcg", queries=queries) == []
    assert len(api.queries) == MAX_CONSECUTIVE_FAILURES * pokemontcg.DEFAULT_RETRY_ATTEMPTS
    assert len(pokemontcg.failed_queries) == 50


# ── carta certa ──────────────────────────────────────────────────────────
def test_nome_parecido_nunca_vira_match_exato():
    refs = [TCGReference("Miraidon ex", "Scarlet & Violet Promos", 60.0, "u")]
    out = match_cards([LigaOffer("Miraidon ex", "Scarlet & Violet", 100.0, "u")], refs, 5.0)
    assert out[0].match_score < 1.0


@pytest.mark.parametrize("other", ["Pikachu ex", "Pikachu V", "Pikachu VMAX"])
def test_pikachu_nao_usa_o_preco_de_pikachu_ex(other):
    refs = [TCGReference(other, "Surging Sparks", 60.0, "u")]
    out = match_cards([LigaOffer("Pikachu", "Surging Sparks", 100.0, "u")], refs, 5.0)
    assert out == [] and [o.card_name for o in out.unpriced] == ["Pikachu"]


def test_numero_com_barra_ou_cerquilha():
    assert [normalize_card_number(n) for n in ("161/131", "#161", "009/131", "TG05/TG30")] \
        == ["161", "161", "9", "tg05"]


# ── entrega ──────────────────────────────────────────────────────────────
def test_oferta_sem_referencia_aparece_na_tabela():
    out = match_cards([LigaOffer("Mew ex", "151", 80.0, "https://liga/x", card_number="205")],
                      [], 5.0)
    text = build_markdown(out, 5.0)
    assert "Sem preço de referência" in text
    assert "Mew ex 205" in text and "https://liga/x" in text and "n/d" in text


def test_numero_da_carta_nao_some_no_porygon2():
    assert carta_label("Porygon2", "2") == "Porygon2 2"
    assert carta_label("Umbreon ex (161/131)", "161") == "Umbreon ex (161/131)"


def test_dados_de_exemplo_sao_anunciados(monkeypatch, tmp_path, capsys):
    run = _run_csv(monkeypatch, tmp_path, [LigaOffer("X", "Y", 60.0, "u")])
    run()
    assert "EXEMPLO" in capsys.readouterr().out      # oferta real x preco ficticio
    monkeypatch.setenv("LIGA_OFFERS_SOURCE", "mock")
    run()
    assert "DADOS DE EXEMPLO" in capsys.readouterr().out


def test_cambio_com_virgula(monkeypatch):
    monkeypatch.setenv("LIGA_USD_BRL_RATE", "5,35")
    assert get_exchange_rate() == 5.35
    monkeypatch.setenv("LIGA_USD_BRL_RATE", "5,20")
    assert exchange_rate_warning(get_exchange_rate()) == ""
    monkeypatch.setenv("LIGA_USD_BRL_RATE", "inf")
    assert get_exchange_rate() == 5.20


@pytest.fixture
def cli(monkeypatch, tmp_path):
    default = tmp_path / "liga_offers.csv"
    default.write_text("coleta de ontem", encoding="utf-8")
    monkeypatch.setattr(collect_liga_live, "DEFAULT_CSV_PATH", default)

    def run(result, csv_path=default):
        def collect(*a, **kw):
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(collect_liga_live, "collect_live", collect)
        monkeypatch.setattr("sys.argv", ["x", "--sets", "PRE", "--csv", str(csv_path)])
        return collect_liga_live.main()
    run.default = default
    return run


@pytest.mark.parametrize("result, code", [
    (LigaBlockedError("cf"), 2), (TimeoutError("goto"), 2), ([], 1)])
def test_coleta_que_falhou_nao_deixa_o_csv_antigo_no_lugar(cli, result, code):
    assert cli(result) == code
    assert not cli.default.exists()
    kept = list(cli.default.parent.glob("liga_offers_anterior_*.csv"))
    assert [p.read_text(encoding="utf-8") for p in kept] == ["coleta de ontem"]


def test_csv_escolhido_pelo_operador_nao_e_mexido(cli, tmp_path):
    mine = tmp_path / "meu.csv"
    mine.write_text("meu", encoding="utf-8")
    cli([], mine)
    assert mine.read_text(encoding="utf-8") == "meu"


@pytest.mark.parametrize("env", ["", "mock"])
def test_coleta_ao_vivo_nunca_usa_preco_de_exemplo(cli, monkeypatch, env):
    import os
    seen = []
    monkeypatch.setattr("src.main.run", lambda: seen.append(os.environ["LIGA_TCG_SOURCE"]))
    for name in ("LIGA_OFFERS_SOURCE", "LIGA_OFFERS_CSV", "LIGA_USD_BRL_RATE"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("LIGA_TCG_SOURCE", env)
    assert cli([LigaOffer("X", "Y", 60.0, "u")]) == 0
    assert seen == ["pokemontcg"]


# ── achados da segunda revisao ───────────────────────────────────────────
def test_filtro_ingles_na_pagina_real_foi_aplicado():
    for name in ("liga_card_page.html", "liga_card_page_sprite.html"):
        html = (FIXTURES / name).read_text(encoding="utf-8")
        assert liga_live.en_filter_applied(html)
        assert not liga_live.en_filter_applied(html.replace("display:none", ""))


def test_filtro_clicado_mas_sem_efeito_nao_vira_sem_oferta(chrome, monkeypatch):
    waits = []
    monkeypatch.setattr(liga_live.time, "sleep", waits.append)
    chrome.pages = {"A": STORE.format("40,00").replace("Inglês", "Português")}
    out = chrome.collect()
    assert "filtro de idioma" in out.notes[0] and waits
    chrome.pages = {"A": STORE.format("60,00")}
    assert [o.price_brl for o in chrome.collect(resume=True)] == [60.0]


def test_carta_de_outra_edicao_aparece_nos_avisos(chrome, monkeypatch):
    chrome.pages = {"A": STORE.format("60,00")}
    real_fetch = chrome.fetch

    def fetch(self, url, *a, **kw):
        html = real_fetch(self, url, *a, **kw)
        return html + _item("Z", "PREGG", 9) if "edid=" in url else html
    monkeypatch.setattr(chrome, "fetch", fetch)
    assert any("1 em PRE" in n for n in chrome.collect().notes)


def test_checkpoint_preso_no_windows_nao_derruba_a_coleta(chrome, monkeypatch):
    monkeypatch.setattr(liga_live.time, "sleep", lambda s: None)
    chrome.pages = {"A": STORE.format("60,00"), "B": STORE.format("70,00")}
    real, calls = Path.replace, []

    def replace(self, target):
        calls.append(1)
        if len(calls) <= 5:
            raise PermissionError("em uso")
        return real(self, target)
    monkeypatch.setattr(Path, "replace", replace)
    assert len(chrome.collect()) == 2
    assert len(json.loads(chrome.state.read_text(encoding="utf-8"))
               ["sets"]["PRE"]["cards"]) == 2


def test_exportacao_parcial_leva_os_avisos(monkeypatch, tmp_path):
    from scripts import export_state_offers as export
    st = liga_live.ScanState(tmp_path / "s.json")
    st.mark("PRE", "u1", "ok", LigaOffer("A", "Prismatic Evolutions", 60.0, "u1"))
    st.mark("PRE", "u2", "cf_block")
    monkeypatch.setattr(export, "DEFAULT_STATE_PATH", tmp_path / "s.json")
    monkeypatch.setattr(export, "DEFAULT_CSV_PATH", tmp_path / "o.csv")
    assert export.main() == 0
    notes = json.loads((tmp_path / "o.csv.status.json").read_text(encoding="utf-8"))["notes"]
    assert any("NÃO foram lidas" in n for n in notes) and any("PARCIAL" in n for n in notes)


def test_ponto_de_milhar_escrito_como_texto():
    d = '<div class="{}"></div>'.format
    html = d("aaaaa") + "<div>.</div>" + d("bbbbb") * 3 + SEP + d("bbbbb") * 2
    assert decode_price_div(_price(html), {"aaaaa": "1", "bbbbb": "0"}) == 1000.0


def test_cambio_absurdo_e_avisado(monkeypatch):
    monkeypatch.setenv("LIGA_USD_BRL_RATE", "52")
    assert "digitação" in exchange_rate_warning(get_exchange_rate())
    monkeypatch.setenv("LIGA_USD_BRL_RATE", "5.9")
    assert exchange_rate_warning(get_exchange_rate()) == ""


def test_csv_salvo_pelo_excel(tmp_path):
    from src.collectors.liga_pokemon import fetch_offers
    text = "card_name,set_name,price_brl,url\nPokémon,Y,60,u\n"
    path = tmp_path / "o.csv"
    path.write_text(text, encoding="utf-8-sig")
    assert fetch_offers("csv", path)[0].card_name == "Pokémon"
    path.write_text(text, encoding="cp1252")
    with pytest.raises(ValueError, match="UTF-8"):
        fetch_offers("csv", path)
