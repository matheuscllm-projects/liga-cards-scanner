"""Regressoes da revisao de 2026-12-22 (offline, sem navegador nem rede)."""
import json
import urllib.error
import urllib.parse
from datetime import datetime, timedelta
from io import BytesIO

import pytest

from src.collectors import liga_live, pokemontcg
from src.collectors.liga_live import (
    ScanState, SellerOffer, decode_price_div, parse_listing_cards, pick_buy_offer,
    write_offers_csv)
from src.collectors.liga_pokemon import LigaOffer
from src.collectors.tcgplayer import TCGReference, fetch_reference_prices
from src.matching.card_matcher import match_cards
from src.pricing.margin import calculate_margin, is_approved
from src.reporting.markdown import build_markdown


# ── API falsa ────────────────────────────────────────────────────────────
def _card(name, set_name, number, usd):
    return {"name": name, "number": number, "set": {"name": set_name},
            "tcgplayer": {"url": f"https://tcg/{number}",
                          "prices": {"holofoil": {"market": usd}}}}


@pytest.fixture
def api(monkeypatch):
    """api.answers: lista de (trecho da query | None, cartas | excecao)."""
    class Api:
        answers = []
        queries = []
        sleeps = []
    Api.queries, Api.sleeps = [], []

    def urlopen(req, timeout=None):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)["q"][0]
        Api.queries.append(q)
        ans = Api.answers(q, len(Api.queries))
        if isinstance(ans, Exception):
            raise ans
        body = BytesIO(json.dumps({"data": ans}).encode())
        body.__enter__ = lambda *a: body
        return body
    monkeypatch.setattr(pokemontcg.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(pokemontcg.time, "sleep", Api.sleeps.append)
    return Api


def _http(code, headers=None):
    return urllib.error.HTTPError("u", code, "x", headers or {}, None)


def test_429_espera_e_tenta_de_novo(api):
    api.answers = lambda q, n: _http(429, {"Retry-After": "20"}) if n == 1 else [
        _card("Umbreon ex", "Prismatic Evolutions", "161", 900.0)]
    r = pokemontcg.fetch_price("Umbreon ex", "Prismatic Evolutions", "161", delay_after=0)
    assert r is not None and r.price_usd == 900.0
    assert 20 in api.sleeps


def test_api_fora_do_ar_nao_troca_pela_referencia_de_outra_versao(api):
    # consulta COM numero cai; a sem numero responderia com a versao de US$ 5
    api.answers = lambda q, n: (_http(500) if "number:" in q else
                                [_card("Umbreon ex", "Prismatic Evolutions", "59", 5.0)])
    refs = fetch_reference_prices(
        source="pokemontcg", queries=[("Umbreon ex", "Prismatic Evolutions", "161")])
    assert refs == []
    assert pokemontcg.failed_queries, "a falha precisa chegar na entrega"


def test_referencia_nao_sai_de_outro_set_ou_nome_parecido(api):
    api.answers = lambda q, n: [
        _card("Pikachu V", "Scarlet & Violet", "80", 1.0),
        _card("Pikachu", "Scarlet & Violet Black Star Promos", "27", 2.0),
        _card("Pikachu", "Scarlet & Violet", "62", 40.0)]
    r = pokemontcg.fetch_price("Pikachu", "Scarlet & Violet", delay_after=0)
    assert (r.card_number, r.price_usd) == ("62", 40.0)


def test_nome_diferente_casa_por_set_e_numero_mas_pede_validacao(api):
    api.answers = lambda q, n: [] if "name:\"Pesquisa" in q else [
        _card("Professor's Research", "Paldean Fates", "87", 60.0),
        _card("Outra", "Paldean Fates Promos", "87", 1.0)]
    refs = fetch_reference_prices(
        source="pokemontcg", queries=[("Pesquisa de Professores", "Paldean Fates", "087")])
    offer = LigaOffer("Pesquisa de Professores", "Paldean Fates", 100.0, "u", card_number="087")
    out = match_cards([offer], refs, 5.0)
    assert len(out) == 1 and out[0].price_tcg_usd == 60.0
    assert out[0].match_score < 1.0


# ── matcher ──────────────────────────────────────────────────────────────
def test_galeria_usa_a_propria_referencia_e_nao_a_carta_comum():
    refs = [TCGReference("Pikachu", "Lost Origin", 0.2, "u1", "52"),
            TCGReference("Pikachu", "Lost Origin Trainer Gallery", 40.0, "u2", "TG05", variant="holofoil")]
    out = match_cards([LigaOffer("Pikachu", "Lost Origin", 100.0, "u", card_number="TG05")],
                      refs, 5.0)
    assert (out[0].price_tcg_usd, out[0].match_score, out[0].status) == (40.0, 1.0, "approved")


def test_fuzzy_nao_casa_carta_de_outro_numero():
    refs = [TCGReference("Charizard ex", "Obsidian Flames", 100.0, "u", "125")]
    out = match_cards([LigaOffer("Charizard", "Obsidian Flames", 60.0, "u", card_number="26")],
                      refs, 5.0)
    assert out == [] and out.discards["sem_match"] == 1


def test_sem_numero_vale_a_versao_mais_barata_em_qualquer_ordem():
    a = TCGReference("Umbreon ex", "Prismatic Evolutions", 900.0, "a", "161")
    b = TCGReference("Umbreon ex", "Prismatic Evolutions", 30.0, "b", "59")
    offer = LigaOffer("Umbreon ex", "Prismatic Evolutions", 100.0, "u")
    for refs in ([a, b], [b, a]):
        assert match_cards([offer], refs, 5.0)[0].price_tcg_usd == 30.0


def test_margem_exata_de_30_e_aprovada():
    assert is_approved(50.47, calculate_margin(50.47, 72.10))
    assert not is_approved(50.48, calculate_margin(50.48, 72.10))


# ── coletor ──────────────────────────────────────────────────────────────
def _price(inner):
    return liga_live._soup(f'<div class="new-price">{inner}</div>').select_one("div")


def test_digito_desconhecido_nao_encolhe_o_preco():
    sep = '<div style="background-image:url(/v2.png)"></div>'
    d = '<div class="{} cTnOn"></div>'.format
    # 1.299,90 com o "1" de classe fora do CSS: antes virava R$ 299,90
    html = d("novoo") + sep + d("aaaaa") + d("bbbbb") + d("bbbbb") + sep + d("bbbbb") + d("ccccc")
    cmap = {"aaaaa": "2", "bbbbb": "9", "ccccc": "0"}
    assert decode_price_div(_price(html), cmap) is None
    assert decode_price_div(_price(html), {**cmap, "novoo": "1"}) == 1299.90


@pytest.mark.parametrize("extra", ["Alterada", "Assinada", "Jumbo", "Oversize"])
def test_carta_alterada_assinada_ou_jumbo_nao_e_a_compra(extra):
    def s(price, extras):
        return SellerOffer(price, ["Inglês"], "NM", extras)
    assert pick_buy_offer([s(60.0, [extra]), s(100.0, ["Foil"])]).price_brl == 100.0


def test_nome_com_e_comercial_nao_e_cortado():
    html = ('<div class="card-item"><a class="main-link-card" href="/?view=cards/card'
            '&card=Reshiram%20%26%20Charizard-GX%20(20/214)&ed=UNB&num=020"></a></div>')
    c = parse_listing_cards(html, "UNB")[0]
    assert (c.name, c.number) == ("Reshiram & Charizard-GX", "020")


STORE = ('<div class="store"><div class="new-price">R$ {}</div><div class="lang">'
         '<img title="Inglês"></div><div class="quality quality_nm">NM</div></div>')


class _FakeChrome:
    """Uma listagem com as cartas de `pages` {nome: html da carta}."""
    pages: dict = {}
    listing_max = "R$ 500,00"
    en_filter = True

    def __init__(self, **kw):
        self.page, self.html, self.visited = self, "", type(self).visits

    def content(self):
        return self.html

    def fetch(self, url, wait_selector, scroll_count_selector=None):
        if "edid=" in url:
            self.html = "".join(
                f'<div class="card-item"><a class="main-link-card" href="/?view=cards/card'
                f'&card={n}&ed=PRE&num={i}"></a><div class="avgp-maxprc">{self.listing_max}'
                f'</div></div>' for i, n in enumerate(self.pages, 1))
        elif "cards/search" in url:
            self.html = '<a href="?view=cards/search&card=edid=1%20ed=PRE">x</a>'
        else:
            name = urllib.parse.parse_qs(url.split("?")[1])["card"][0]
            self.visited.append(name)
            page = self.pages[name]
            if isinstance(page, Exception):
                raise page
            self.html = page
        return self.html

    def apply_en_filter(self):
        return self.en_filter

    def _scroll_until_stable(self, sel): return True
    def recycle(self): pass
    def close(self): pass


@pytest.fixture
def chrome(monkeypatch, tmp_path):
    cls = type("Chrome", (_FakeChrome,), {"visits": []})
    monkeypatch.setattr(liga_live, "_ChromeSession", cls)

    def collect(sets=None, **kw):
        cls.visits.clear()
        return liga_live.collect_live(sets or {"PRE": "Prismatic Evolutions"},
                                      state_path=tmp_path / "s.json",
                                      delay_between_cards_s=0, **kw)
    cls.collect = staticmethod(collect)
    cls.state = tmp_path / "s.json"
    return cls


def test_resume_tenta_de_novo_a_carta_que_falhou(chrome):
    chrome.pages = {"A": STORE.format("60,00"), "B": RuntimeError("timeout")}
    first = chrome.collect()
    assert [o.card_name for o in first] == ["A"]
    assert "1 carta(s) da Liga NÃO foram lidas" in first.notes[0]
    chrome.pages = {**chrome.pages, "B": STORE.format("70,00")}
    second = chrome.collect(resume=True)
    assert [o.card_name for o in second] == ["A", "B"] and second.notes == []
    assert chrome.visits == ["B"]


def test_resume_de_coleta_terminada_ou_velha_coleta_tudo_de_novo(chrome):
    chrome.pages = {"A": STORE.format("60,00")}
    chrome.collect()
    chrome.pages = {"A": STORE.format("90,00")}
    assert chrome.collect(resume=True)[0].price_brl == 90.0   # nao os R$60 de antes
    data = json.loads(chrome.state.read_text(encoding="utf-8"))
    data["finished"] = False
    for entry in data["sets"]["PRE"]["cards"].values():
        entry["ts"] = (datetime.now() - timedelta(days=5)).isoformat()
    chrome.state.write_text(json.dumps(data), encoding="utf-8")
    chrome.pages = {"A": STORE.format("95,00")}
    assert chrome.collect(resume=True)[0].price_brl == 95.0


def test_resume_nao_mistura_ofertas_de_outro_set(tmp_path):
    st = ScanState(tmp_path / "s.json")
    st.mark("SSP", "u1", "ok", LigaOffer("X", "Surging Sparks", 60.0, "u1"))
    st.mark("PRE", "u2", "ok", LigaOffer("Y", "Prismatic Evolutions", 60.0, "u2"))
    assert [o.card_name for o in st.offers({"PRE": ""})] == ["Y"]


def test_pagina_vazia_ou_sem_filtro_en_nao_vira_sem_oferta(chrome, monkeypatch):
    chrome.pages = {"A": "<html></html>"}
    assert "NÃO foram lidas" in chrome.collect().notes[0]
    # com o filtro valendo, a Liga esconde quem nao e Ingles (fixture real); sem linha nova, nada prova que acabou
    monkeypatch.setattr(liga_live, "EN_FILTER_WAIT_S", 0)
    chrome.pages = {"A": STORE.format("60,00").replace("Inglês", "Português").replace(
        'class="store"', 'class="store" style="display:none"')}
    assert "NÃO foram lidas" in chrome.collect().notes[0]
    chrome.en_filter = False
    assert "filtro de idioma" in chrome.collect().notes[0]


def test_set_inexistente_aparece_na_entrega(chrome):
    chrome.pages = {"A": STORE.format("60,00")}
    out = chrome.collect({"PRE": "Prismatic Evolutions", "ZZZ": "Nada"})
    assert any("ZZZ" in n for n in out.notes)


# ── entrega ──────────────────────────────────────────────────────────────
def _run_csv(monkeypatch, tmp_path, offers, rate="5.5"):
    from src import main as main_module
    csv_path = tmp_path / "o.csv"
    write_offers_csv(offers, csv_path)
    monkeypatch.setattr(main_module, "REPORTS_DIR", tmp_path / "r")
    monkeypatch.setenv("LIGA_OFFERS_SOURCE", "csv")
    monkeypatch.setenv("LIGA_OFFERS_CSV", str(csv_path))
    monkeypatch.setenv("LIGA_TCG_SOURCE", "mock")
    monkeypatch.setenv("LIGA_USD_BRL_RATE", rate)
    return main_module.run


def test_entrega_mostra_lacunas_e_idade_da_coleta(monkeypatch, tmp_path, capsys):
    offers = liga_live.OfferList([LigaOffer("X", "Y", 60.0, "u")])
    offers.notes = ["3 carta(s) da Liga NÃO foram lidas (3 por bloqueio do Cloudflare)."]
    offers.oldest_price_at = (datetime.now() - timedelta(hours=40)).isoformat()
    _run_csv(monkeypatch, tmp_path, offers)()
    text = capsys.readouterr().out
    assert "3 carta(s) da Liga NÃO foram lidas" in text and "40h atrás" in text


def test_entrega_sem_ressalva_quando_esta_tudo_certo(monkeypatch, tmp_path, capsys):
    run = _run_csv(monkeypatch, tmp_path,
                   liga_live.OfferList([LigaOffer("X", "Y", 60.0, "u")]))
    refs = tmp_path / "refs.csv"
    refs.write_text("card_name,set_name,market_price_usd\nX,Y,30\n", encoding="utf-8")
    monkeypatch.setenv("LIGA_TCG_SOURCE", "csv")
    monkeypatch.setenv("LIGA_TCG_CSV", str(refs))
    run()
    assert "⚠️" not in capsys.readouterr().out.split("## ")[0]


def test_cambio_fixo_por_falta_de_cotacao_e_avisado(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("src.pricing.currency._fetch_live_rate", lambda: None)
    run = _run_csv(monkeypatch, tmp_path, [LigaOffer("X", "Y", 60.0, "u")], rate="auto")
    run()
    assert "Câmbio FIXO de R$5.20" in capsys.readouterr().out
    monkeypatch.setenv("LIGA_USD_BRL_RATE", "5.20")   # escolha do operador: sem aviso
    run()
    assert "Câmbio FIXO" not in capsys.readouterr().out


def test_build_markdown_sem_notas_nao_muda():
    assert "⚠️" not in build_markdown([], 5.2)
