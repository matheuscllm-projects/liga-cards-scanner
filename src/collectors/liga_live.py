"""Coletor AO VIVO de ofertas da Liga Pokemon (cartas avulsas / singles).

Como funciona (em linguagem simples):

- A Liga bloqueia programas que tentam baixar paginas "por fora" (erro 403,
  via Cloudflare — o "porteiro" anti-robo do site). A unica rota que passa
  e usar um NAVEGADOR DE VERDADE: este coletor abre o Google Chrome na sua
  tela (modo "headful", janela visivel) controlado pela biblioteca
  ``patchright`` (uma variacao do Playwright que nao e detectada como robo).
- O Chrome usa um PERFIL PROPRIO e isolado (pasta ``.pw_profile_liga_singles``
  na sua pasta de usuario), entao nao briga com o seu Chrome do dia a dia
  nem com outros scanners headful (COMC, selados).
- Para cada SET pedido (ex.: PRE = Evolucoes Prismaticas), o coletor:
    1. Abre a pagina de busca do set e rola ate o fim (a Liga usa
       "infinite scroll": as cartas vao aparecendo conforme se rola).
    2. Le a faixa de preco de cada carta na propria listagem; se o preco
       MAXIMO entre todos os vendedores ja e menor que o piso (R$50),
       nem visita a pagina da carta (economia grande de tempo).
    3. Visita a pagina de cada carta restante, rola para carregar todos
       os vendedores, e escolhe a oferta mais barata que seja:
       INGLES + NM exato + sem extra (ex.: "Foil" reverso) + nao-leilao.
- NM e checado na CELULA DEDICADA de condicao (``div.quality`` com classe
  ``quality_nm`` E texto exatamente igual a "NM"). NUNCA por substring da
  linha — substring ja vazou SP no passado (invariante do operador).
- CHECKPOINT: o progresso fica em ``data/liga_live_state.json``. Se o scan
  cair no meio (queda de luz, crash do Chrome), rode de novo com
  ``--resume`` e ele continua de onde parou.
- RECICLAGEM: o Chrome e fechado e reaberto a cada ~40 cartas (licao do
  prototipo antigo: sessoes longas degradam e acabam travando).
- HONESTIDADE: se o Cloudflare nao liberar ou o site mudar, o coletor
  salva a pagina (HTML + screenshot) em ``data/debug/`` e levanta um erro
  claro. Ele NUNCA inventa preco.

Conhecimento de DOM (de onde vem cada dado — confirmado ao vivo 2026-06):

- Listagem do set:  /?view=cards/search&card=ed=<CODIGO>
    * cada carta = ``div.card-item``
    * link = ``a.main-link-card`` (href tem nome, numero e set)
    * faixa de preco = ``div.avgp-minprc`` / ``div.avgp-maxprc``
- Pagina da carta:  /?view=cards/card&card=...&ed=...&num=...
    * cada vendedor = ``div.store``
    * preco = ``div.new-price``. DOIS formatos coexistem:
        - linhas renderizadas no load inicial: TEXTO ("R$ 1.089,90")
        - linhas carregadas via AJAX (ex.: depois do filtro de idioma):
          ANTI-SCRAPING — cada digito e um <div> com classe ofuscada de
          5 letras cujo CSS aponta um sprite JPG (background-position);
          o separador decimal e um <div> com imagem v2.png. Decodificamos
          por template matching (templates fixos dos 10 digitos em
          data/liga_digit_templates/, herdados do scanner de selados —
          a fonte do sprite e estavel, correlacao ~1.0).
    * idioma = ``div.lang img`` atributo ``title`` (match exato "Ingles")
    * condicao = ``div.quality`` (classe ``quality_nm`` + texto "NM")
    * extras = ``div.extras`` (ex.: title="Extra: Foil")

ARMADILHA CRITICA (descoberta no smoke 2026-06-10): a pagina da carta SO
carrega ~16 vendedores no load inicial, ordenados por preco — em carta
dominada por PT, NENHUM vendedor EN aparece. E OBRIGATORIO clicar o
checkbox de filtro "Ingles" (``input#field_5_1``) para o site carregar
as ofertas EN via AJAX (que chegam com o preco anti-scraping acima).
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.parse
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from src.collectors.liga_pokemon import MAX_OFFER_AGE_HOURS, LigaOffer, status_path
from src.collectors.set_catalog import BY_CODE, CATALOG, find_by_name
from src.collectors.tcgcsv import finish_key
from src.matching.normalization import normalize_text

logger = logging.getLogger(__name__)

LIGA_BASE = "https://www.ligapokemon.com.br"
DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DEFAULT_STATE_PATH = DATA_DIR / "liga_live_state.json"
DEFAULT_CSV_PATH = DATA_DIR / "liga_offers.csv"
DEBUG_DIR = DATA_DIR / "debug"
DEFAULT_PROFILE_DIR = Path.home() / ".pw_profile_liga_singles"
DIGIT_TEMPLATES_DIR = DATA_DIR / "liga_digit_templates"

# Checkbox do filtro de idioma "Ingles" na pagina da carta (DOM da Liga).
EN_FILTER_SELECTOR = "input#field_5_1"

# Quantas paginas de carta antes de reciclar (fechar e reabrir) o Chrome.
RECYCLE_EVERY = 40
# Scroll do infinite-scroll: pausa entre rolagens e rodadas estaveis p/ parar.
SCROLL_PAUSE_S = 1.5
SCROLL_STABLE_ROUNDS = 3
SCROLL_MAX_ROUNDS = 60
# Espera maxima pelo Cloudflare liberar a pagina.
CF_MAX_WAIT_S = 90
# Resiliencia a bloqueio de CF em sessao longa (degradacao apos ~40-45min):
# em vez de abortar o scan inteiro numa carta bloqueada, recicla o Chrome +
# espera (cooldown escalonado) e re-tenta a MESMA carta ate CF_CARD_RETRIES
# vezes; se ainda assim nao passar, PULA a carta. So aborta (IP provavelmente
# banido) se CF_MAX_CONSECUTIVE_BLOCKS cartas seguidas forem puladas por CF.
CF_CARD_RETRIES = 3
CF_COOLDOWN_BASE_S = 45
CF_MAX_CONSECUTIVE_BLOCKS = 6
LISTING_ATTEMPTS = 2
# Esperas extras quando o filtro Ingles foi clicado mas ainda nao pegou.
EN_FILTER_EXTRA_WAITS = 2
EN_FILTER_WAIT_S = 4


def _cf_cooldown_seconds(cf_hits: int, base: int = CF_COOLDOWN_BASE_S) -> int:
    """Cooldown escalonado apos bloqueio de CF: base, 2*base, 3*base... (puro)."""
    return base * max(1, cf_hits)

# Codigo de set da Liga (?ed=XXX) -> nome em ingles. A lista mora em
# set_catalog.py. Para um set fora dela, use --sets "CODIGO=Nome Em Ingles".
ED_SETS: dict[str, str] = {s.code: s.name for s in CATALOG if s.code}

# Titulos de bandeira que contam como "Ingles" (match EXATO, nao substring:
# "Portugues / Ingles" e combo e NAO conta como oferta EN).
EN_TITLES = {"Inglês", "Ingles", "Inglés"}

_AUCTION_RE = re.compile(r"leil[aã]o|\blance\b", re.IGNORECASE)


# Extras que fazem da carta OUTRO produto (o preco do TCGplayer e da normal).
# "Foil" nao entra aqui de proposito — ver pick_buy_offer.
_OTHER_PRODUCT_RE = re.compile(
    r"alterad|altered|assinad|autografad|signed|jumbo|over\s*size", re.IGNORECASE)


class LigaBlockedError(RuntimeError):
    """Cloudflare nao liberou / site bloqueou. Evidencia salva em data/debug/."""


class LigaDomChangedError(RuntimeError):
    """A pagina carregou mas o DOM esperado nao esta la (site mudou?)."""


# ──────────────────────────────────────────────────────────────────────────
# Parsers puros (testaveis sem navegador)
# ──────────────────────────────────────────────────────────────────────────

@dataclass
class ListingCard:
    """Uma carta como aparece na listagem do set (antes de abrir a pagina)."""
    name: str
    number: str          # "156" (so o numero da carta)
    ed_code: str         # "PRE"
    url: str             # URL absoluta da pagina da carta
    min_brl: float | None = None   # menor preco entre TODOS vendedores/idiomas
    max_brl: float | None = None   # maior preco — se < piso, da pra pular


@dataclass
class SellerOffer:
    """Uma oferta de UM vendedor na pagina da carta."""
    price_brl: float | None
    languages: list[str] = field(default_factory=list)
    condition: str = ""            # texto da celula dedicada (ex. "NM", "SP")
    extras: list[str] = field(default_factory=list)
    seller: str = ""
    auction: bool = False

    @property
    def is_en(self) -> bool:
        # TODAS as bandeiras: duas (PT + EN) e combo, igual a "Português / Inglês".
        return bool(self.languages) and all(t in EN_TITLES for t in self.languages)

    @property
    def is_nm(self) -> bool:
        # Invariante dura: match EXATO no texto da celula dedicada.
        return self.condition == "NM"

    @property
    def finish(self) -> str:
        return " + ".join(self.extras)

    @property
    def other_product(self) -> bool:
        return any(_OTHER_PRODUCT_RE.search(e) for e in self.extras)


def parse_brl(text: str | None) -> float | None:
    """'R$ 1.089,90' -> 1089.90. Devolve None se nao parsear."""
    if not text:
        return None
    cleaned = re.sub(r"[R$\s\xa0]", "", text.strip())
    if not cleaned:
        return None
    # So formato brasileiro: "1.089,90", "1089,90", "90". Um "1089.90" lido
    # sem conferir viraria R$ 108.990 (100x) — na duvida, None.
    if not re.fullmatch(r"(\d{1,3}(\.\d{3})+|\d+)(,\d{1,2})?", cleaned):
        return None
    value = float(cleaned.replace(".", "").replace(",", "."))
    return value if value > 0 else None


def _soup(html: str):
    from bs4 import BeautifulSoup
    return BeautifulSoup(html, "html.parser")


# ──────────────────────────────────────────────────────────────────────────
# Decoder do preco anti-scraping (sprite de digitos)
#
# As linhas de vendedor carregadas via AJAX nao tem o preco como texto:
# cada digito e um <div> com classe ofuscada de 5 letras; uma regra CSS
# inline da pagina mapeia a classe para um background-position dentro de
# um sprite JPG (pasta /imgnum/ no CDN). Classe e URL do sprite mudam a
# cada render, mas a FONTE dos glifos e estavel — entao 10 templates
# fixos (data/liga_digit_templates/{0..9}.png, 7x15 px) decodificam
# qualquer render por correlacao normalizada (mesma tecnica validada em
# producao no scanner de selados; score ~1.0 quando casa).
# ──────────────────────────────────────────────────────────────────────────

_SPRITE_URL_RE = re.compile(
    r"background-image\s*:\s*url\(\s*['\"]?([^)'\"]+/imgnum/[^)'\"]+)['\"]?\s*\)")
_SPRITE_CLASS_RE = re.compile(
    r"\.([\w-]+)\s*\{[^{}]*?" + _SPRITE_URL_RE.pattern)
_DIGIT_CLASS_RE = re.compile(
    r"\.([A-Za-z]{5})\s*\{\s*background-position\s*:\s*(-?\d+)px\s+(-?\d+)px"
)
_SEPARATOR_IMG_RE = re.compile(r"/v\d+\.png")
DIGIT_MATCH_THRESHOLD = 0.85


def _load_digit_templates() -> dict[str, list]:
    """Carrega os templates {digito: [arrays 15x7]} (variantes opcionais
    {d}b.png..{d}e.png cobrem pequenas diferencas de anti-aliasing)."""
    import numpy as np
    from PIL import Image

    out: dict[str, list] = {}
    for d in "0123456789":
        arrs = []
        for suffix in ("", "b", "c", "d", "e"):
            p = DIGIT_TEMPLATES_DIR / f"{d}{suffix}.png"
            if p.exists():
                arrs.append(np.asarray(Image.open(p).convert("L"), dtype=float))
        if not arrs:
            raise RuntimeError(
                f"Template de digito ausente: {DIGIT_TEMPLATES_DIR / (d + '.png')}"
            )
        out[d] = arrs
    return out


def _normalized_correlation(a, b) -> float:
    """Equivalente ao cv2.TM_CCOEFF_NORMED para imagens do MESMO tamanho."""
    import numpy as np

    a = a - a.mean()
    b = b - b.mean()
    denom = float(np.sqrt((a * a).sum() * (b * b).sum()))
    if denom == 0:
        return -1.0
    return float((a * b).sum() / denom)


def _decode_sprite_cell(sprite, x: int, y: int, templates) -> str:
    cell = sprite[y:y + 15, x:x + 7]
    if cell.shape != (15, 7):
        return "?"
    best_digit, best_score = "?", -1.0
    for digit, tpl_list in templates.items():
        for tpl in tpl_list:
            score = _normalized_correlation(cell, tpl)
            if score > best_score:
                best_score, best_digit = score, digit
    return best_digit if best_score >= DIGIT_MATCH_THRESHOLD else "?"


def build_class_digit_map(html: str, fetch_binary) -> dict:
    """Le as regras CSS inline da pagina e devolve {classe_ofuscada: digito}.

    ``fetch_binary(url) -> bytes`` baixa o sprite (na sessao Chrome, para
    herdar cookies do Cloudflare). Devolve {} se a pagina nao usa sprite.

    Se a pagina tiver MAIS DE UM sprite, a mesma posicao vale digitos
    diferentes em cada um: as chaves viram ``(classe_do_sprite, classe)`` e so
    decodifica quem declara de qual sprite saiu (senao, preco ilegivel).
    """
    import io

    import numpy as np
    from PIL import Image

    urls = list(dict.fromkeys(u.strip() for u in _SPRITE_URL_RE.findall(html)))
    if not urls:
        return {}
    if len(urls) == 1:
        sources = [(None, urls[0])]
    else:
        sources = [(cls, url.strip()) for cls, url in _SPRITE_CLASS_RE.findall(html)]
    templates = _load_digit_templates()
    sprites: dict = {}
    out: dict = {}
    for sprite_cls, url in dict.fromkeys(sources):
        if url not in sprites:
            full = "https:" + url if url.startswith("//") else url
            sprites[url] = np.asarray(
                Image.open(io.BytesIO(fetch_binary(full))).convert("L"), dtype=float)
        for cm in _DIGIT_CLASS_RE.finditer(html):
            x, y = -int(cm.group(2)), -int(cm.group(3))
            digit = _decode_sprite_cell(sprites[url], x, y, templates)
            key = cm.group(1) if sprite_cls is None else (sprite_cls, cm.group(1))
            # mesma chave com dois digitos = ambigua, nunca chutar
            out[key] = digit if out.get(key, digit) == digit else "?"
    return out


def decode_price_div(price_div, class_digit_map: dict) -> float | None:
    """Reconstroi o preco de um ``div.new-price`` em formato sprite.

    Filho que nao e digito conhecido, separador nem o "R$" → None: pular um
    digito em silencio transformaria R$ 1.299,90 em R$ 199,90 (deal falso).

    Caminha pelos <div> filhos: classe ofuscada -> digito; imagem v*.png
    -> separador. O ULTIMO separador e o decimal; anteriores sao de
    milhar (robusto para "1.299,90" independente da imagem usada)."""
    tokens: list[str] = []
    for child in price_div.find_all("div", recursive=False):
        classes = child.get("class") or []
        if "imgnum-monet" in classes:  # label "R$"
            continue
        style = child.get("style") or ""
        if _SEPARATOR_IMG_RE.search(style):
            tokens.append(",")
            continue
        if child.get_text(strip=True) in (".", ","):
            tokens.append(",")
            continue
        found = [class_digit_map[k]
                 for k in [*classes, *((a, b) for a in classes for b in classes)]
                 if k in class_digit_map]
        if not found or len(set(found)) > 1:
            return None
        tokens.append(found[0])
    if not tokens or "?" in tokens:
        return None
    # ultimo separador = decimal; demais = milhar (descartados)
    # Sem separador de centavos nao da p/ saber se "4250" e R$ 42,50 ou
    # R$ 4.250: ilegivel, nao chute.
    if "," not in tokens:
        return None
    last = len(tokens) - 1 - tokens[::-1].index(",")
    digits_int = [t for t in tokens[:last] if t != ","]
    digits_dec = tokens[last + 1:]
    if not digits_int or len(digits_dec) != 2:
        return None
    value = float("".join(digits_int) + "." + "".join(digits_dec))
    return value if value > 0 else None


class ListingCards(list):
    """Lista de ListingCard + quantas cartas de OUTRA edicao foram ignoradas."""
    other_set = 0


def parse_listing_cards(html: str, ed_code: str, base: str = LIGA_BASE) -> ListingCards:
    """Extrai as cartas de uma pagina de listagem de set (apos o scroll)."""
    soup = _soup(html)
    out = ListingCards()
    seen: set[str] = set()
    for item in soup.select("div.card-item"):
        link = item.select_one("a.main-link-card") or item.select_one(
            'a[href*="view=cards/card"]'
        )
        if link is None:
            continue
        href = link.get("href") or ""
        if not href or href in seen:
            continue
        seen.add(href)
        # parse_qs decodifica DEPOIS de separar os campos: o "&" do nome
        # ("Reshiram %26 Charizard-GX") nao corta mais a carta em "Reshiram".
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(href).query)
        card_ed = params.get("ed", [""])[0].strip()
        if card_ed and card_ed.upper() != ed_code.upper():
            # Carta de outra edicao receberia o nome do set errado e seria
            # comparada com o preco de outra carta.
            out.other_set += 1
            continue
        num_m = re.match(r"\w+", params.get("num", [""])[0].strip())
        number = num_m.group(0) if num_m else ""
        # Nome: do parametro card=Nome (156/131) — remove o sufixo (n/total).
        raw_name = params.get("card", [""])[0]
        name = re.sub(r"\s*\(\w+\s*/\s*\w+\)\s*$", "", raw_name).strip()
        if not name:
            label = item.select_one("span.invisible-label b")
            name = label.get_text(strip=True) if label else ""
        if not name:
            continue
        min_el = item.select_one("div.avgp-minprc")
        max_el = item.select_one("div.avgp-maxprc")
        out.append(
            ListingCard(
                name=name,
                number=number,
                ed_code=ed_code,
                url=base + href if href.startswith("/") else href,
                min_brl=parse_brl(min_el.get_text() if min_el else None),
                max_brl=parse_brl(max_el.get_text() if max_el else None),
            )
        )
    if out.other_set:
        logger.warning("Listagem do set %s trouxe %d carta(s) de outra edicao "
                       "(ignoradas).", ed_code, out.other_set)
    return out


def parse_seller_offers(
    html: str, class_digit_map: dict[str, str] | None = None
) -> list[SellerOffer]:
    """Extrai as ofertas de vendedores (``div.store``) da pagina da carta.

    Cada ``div.store`` tem blocos duplicados (mobile/desktop) com os MESMOS
    valores — usamos ``select_one``/sets para nao duplicar dados.

    ``class_digit_map`` (de ``build_class_digit_map``) decodifica precos em
    formato sprite (linhas AJAX). Sem o mapa, essas linhas ficam com
    ``price_brl=None`` — nunca um preco inventado.
    """
    soup = _soup(html)
    offers: list[SellerOffer] = []
    for store in soup.select("div.store"):
        price_el = store.select_one("div.new-price")
        price = parse_brl(price_el.get_text() if price_el else None)
        if price is None and price_el is not None and class_digit_map:
            price = decode_price_div(price_el, class_digit_map)

        languages: list[str] = []
        for img in store.select("div.lang img"):
            title = (img.get("title") or "").strip()
            if title and title not in languages:
                languages.append(title)

        condition = ""
        for q in store.select("div.quality"):
            classes = q.get("class") or []
            # So a celula de condicao do vendedor (quality_nm, quality_sp...),
            # nunca o controle de filtro da pagina (quality-list).
            if any(c.startswith("quality_") for c in classes):
                condition = q.get_text(strip=True)
                break

        extras: list[str] = []
        for ex in store.select("div.extras"):
            label = (ex.get("title") or ex.get_text(strip=True) or "").strip()
            label = re.sub(r"^Extra:\s*", "", label)
            if label and label not in extras:
                extras.append(label)

        seller = ""
        seller_link = store.select_one('a[href*="mp/showcase"]')
        if seller_link:
            m = re.search(r"[?&]id=(\d+)", seller_link.get("href") or "")
            if m:
                seller = f"loja#{m.group(1)}"

        store_classes = " ".join(store.get("class") or [])
        auction = bool(
            _AUCTION_RE.search(store_classes)
            or _AUCTION_RE.search(store.get_text(" ", strip=True))
        )

        offers.append(
            SellerOffer(
                price_brl=price,
                languages=languages,
                condition=condition,
                extras=extras,
                seller=seller,
                auction=auction,
            )
        )
    return offers


def en_filter_applied(html: str) -> bool:
    """O filtro Ingles pegou? Quando pega, a Liga ESCONDE (display:none) os
    vendedores de outros idiomas; vendedor visivel sem Ingles, ou sem idioma
    nenhum = as linhas ainda nao chegaram, e "nao tem oferta EN" seria conclusao
    falsa."""
    for store in _soup(html).select("div.store"):
        if "display:none" in (store.get("style") or "").replace(" ", "").lower():
            continue
        titles = [(i.get("title") or "").lower() for i in store.select("div.lang img")]
        if not any("ingl" in t for t in titles):
            return False
    return True


def _en_nm(html: str) -> list[SellerOffer]:
    return [o for o in parse_seller_offers(html, {})
            if o.is_en and o.is_nm and not o.auction and not o.other_product]


def en_rows_complete(first_html: str, html: str) -> bool:
    """As linhas da Liga chegaram inteiras depois do filtro? Nao, se um vendedor
    EN+NM que ja estava na pagina sumiu, ou se ha vendedor EN ainda sem a condicao:
    "nao tem oferta EN" seria conclusao falsa. Sem nenhuma oferta EN+NM, a unica prova
    de que o filtro trouxe o resto e uma linha em ingles que a primeira pagina nao tinha."""
    if any(o.is_en and not o.condition and not o.auction and not o.other_product
           for o in parse_seller_offers(html, {})):
        return False
    # por loja e tambem por acabamento: a Master Ball da loja pode sumir e a comum dela ficar
    before, now = (Counter(k for o in _en_nm(page) for k in ([o.seller, (o.seller, finish_key("", o.finish))] if o.finish else [o.seller]))
                   for page in (first_html, html))
    if before - now:
        return False
    # nova = nem o id nem a loja com o mesmo acabamento, em ingles ou sem idioma lido, estavam la
    old = _rows(first_html)
    ids = {i for i, _, _ in old}
    sellers = {(o.seller, finish_key("", o.finish)) for _, o, _ in old if o.seller and (o.is_en or not o.languages)}
    return bool(now) or any(proof and i and i not in ids and (o.seller, finish_key("", o.finish)) not in sellers
                            for i, o, proof in _rows(html))


def _rows(html: str) -> list[tuple[str, SellerOffer, bool]]:
    """(id ou "", oferta, serve de prova de que o filtro trouxe ofertas?) de cada linha. Serve a
    visivel, so em ingles, com a condicao lida, que nao seja leilao nem outro produto."""
    out = []
    for store in _soup(html).select("div.store"):
        shown = "display:none" not in (store.get("style") or "").replace(" ", "").lower()
        o = parse_seller_offers(str(store), {})[0]
        out.append((str(store.get("id") or ""), o, shown and o.is_en and bool(o.condition)
                    and not o.auction and not o.other_product))
    return out


def pick_buy_offer(offers: list[SellerOffer]) -> SellerOffer | None:
    """Escolhe a oferta de COMPRA: a mais barata que seja EN + NM exato e
    nao-leilao.

    Sobre "Extra: Foil": NAO e criterio de exclusao. Em cartas chase
    (SIR/secret), TODOS os vendedores marcam Foil porque a carta so existe
    em foil — excluir mataria exatamente as cartas que interessam. O lado
    do preco de referencia ja casa a versao certa (busca por numero +
    prioridade holofoil no pokemontcg.io).

    Alterada, assinada e jumbo/oversize ficam de fora: sao outro produto, e o
    preco baixo delas viraria deal falso contra a referencia da carta normal."""
    eligible = [
        o for o in offers
        if o.price_brl is not None
        and o.is_en
        and o.is_nm
        and not o.auction
        and not o.other_product
    ]
    if not eligible:
        return None
    return min(eligible, key=lambda o: o.price_brl)


def pick_buy_offers(offers: list[SellerOffer], min_price: float = 0.0) -> list[SellerOffer]:
    """A mais barata de CADA acabamento anunciado, a partir da mais barata de todas.

    So a mais barata escondia oferta boa: uma "Master Ball" de R$ 200 some atras
    da comum de R$ 5. As outras versoes so entram a partir do piso, porque abaixo
    dele nao passariam."""
    best = pick_buy_offer(offers)
    if best is None:
        return []
    out = [best]
    for finish in dict.fromkeys(o.finish for o in offers):
        if finish.lower() == best.finish.lower():
            continue
        other = pick_buy_offer([o for o in offers if o.finish.lower() == finish.lower()])
        if other and other.price_brl >= min_price and other not in out:
            out.append(other)
    return out


# ──────────────────────────────────────────────────────────────────────────
# Sessao Chrome (patchright) com reciclagem
# ──────────────────────────────────────────────────────────────────────────

class _ChromeSession:
    """Chrome real via patchright, perfil persistente proprio e isolado."""

    def __init__(self, profile_dir: Path | None = None, headless: bool = False):
        self.profile_dir = Path(profile_dir or DEFAULT_PROFILE_DIR)
        self.headless = headless
        self._pw = None
        self._ctx = None
        self._page = None
        self.scroll_complete = True   # a ultima lista rolada chegou ao fim?

    def _ensure(self):
        if self._ctx is not None:
            return
        try:
            from patchright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover - depende do ambiente
            raise RuntimeError(
                "patchright nao instalado. Rode: pip install patchright "
                "(e tenha o Google Chrome instalado)."
            ) from exc
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            channel="chrome",
            headless=self.headless,
            no_viewport=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-quic",  # evita ERR_QUIC_PROTOCOL_ERROR com Cloudflare
            ],
        )
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()

    @property
    def page(self):
        self._ensure()
        return self._page

    def close(self):
        for closer in (lambda: self._ctx.close(), lambda: self._pw.stop()):
            try:
                closer()
            except Exception:
                pass
        self._ctx = self._page = self._pw = None

    def fetch_binary(self, url: str, timeout_s: float = 60) -> bytes:
        """Baixa um arquivo (ex.: sprite de digitos) DENTRO da sessao
        Chrome — herda os cookies do Cloudflare automaticamente."""
        self._ensure()
        resp = self._ctx.request.get(url, timeout=timeout_s * 1000)
        return resp.body()

    def apply_en_filter(self) -> bool:
        """Clica o checkbox de filtro 'Ingles' na pagina da carta.

        OBRIGATORIO: sem ele a pagina so mostra os ~16 vendedores mais
        baratos (quase sempre PT) e as ofertas EN nem sao carregadas.
        Devolve False (com warning) se o checkbox sumiu do DOM."""
        result = self.page.evaluate(
            """(sel) => {
                const cb = document.querySelector(sel);
                if (!cb) return 'no-checkbox';
                if (!cb.checked) cb.click();
                return 'ok';
            }""",
            EN_FILTER_SELECTOR,
        )
        if result == "no-checkbox":
            logger.warning(
                "Checkbox do filtro Ingles (%s) nao encontrado — DOM mudou? "
                "Ofertas EN podem ficar de fora.", EN_FILTER_SELECTOR,
            )
            return False
        time.sleep(3)  # AJAX das linhas EN
        try:
            self.page.wait_for_load_state("networkidle", timeout=15_000)
        except Exception:
            pass
        return True

    def recycle(self):
        logger.info("Reciclando o Chrome (fecha e reabre — anti-degradacao)...")
        self.close()
        self._ensure()

    # -- navegacao -------------------------------------------------------

    def _wait_cloudflare(self, max_wait: float = CF_MAX_WAIT_S) -> bool:
        deadline = time.time() + max_wait
        while time.time() < deadline:
            try:
                title = (self._page.title() or "").lower()
            except Exception:
                title = ""
            if not any(s in title for s in ("momento", "just a moment", "access denied", "attention required")):
                return True
            time.sleep(1.5)
        return False

    def _save_debug(self, tag: str) -> Path:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        html_path = DEBUG_DIR / f"{tag}_{stamp}.html"
        try:
            html_path.write_text(self._page.content(), encoding="utf-8")
        except Exception:
            pass
        try:
            self._page.screenshot(path=str(DEBUG_DIR / f"{tag}_{stamp}.png"))
        except Exception:
            pass
        return html_path

    def fetch(
        self,
        url: str,
        wait_selector: str,
        scroll_count_selector: str | None = None,
        goto_timeout_s: float = 120,
    ) -> str:
        """Abre a URL, espera o Cloudflare, espera o seletor e (opcional)
        rola ate o numero de elementos estabilizar. Devolve o HTML final."""
        page = self.page
        page.goto(url, wait_until="domcontentloaded", timeout=goto_timeout_s * 1000)
        if not self._wait_cloudflare():
            evidence = self._save_debug("cf_block")
            raise LigaBlockedError(
                f"Cloudflare nao liberou {url} em {CF_MAX_WAIT_S}s. "
                f"Evidencia salva em {evidence}. Tente de novo mais tarde; "
                "se persistir, o IP pode estar bloqueado."
            )
        selector_ok = True
        try:
            page.wait_for_selector(wait_selector, state="attached", timeout=30_000)
        except Exception:
            selector_ok = False
        self.scroll_complete = (
            self._scroll_until_stable(scroll_count_selector)
            if scroll_count_selector else True)
        if not selector_ok:
            # Pode ser legitimo (carta sem vendedor) — quem chamou decide.
            logger.debug("Seletor %r nao apareceu em %s", wait_selector, url)
        return page.content()

    def _scroll_until_stable(self, count_selector: str) -> bool:
        """Rola ate o fim repetidamente ate a contagem de elementos parar de
        crescer por SCROLL_STABLE_ROUNDS rodadas (padrao do infinite-scroll).
        False = parou antes de estabilizar: a lista pode estar cortada."""
        page = self.page
        prev = -1
        stable = 0
        for _ in range(SCROLL_MAX_ROUNDS):
            try:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            except Exception:
                return False
            time.sleep(SCROLL_PAUSE_S)
            try:
                cur = page.locator(count_selector).count()
            except Exception:
                return False
            if cur == prev:
                stable += 1
                if stable >= SCROLL_STABLE_ROUNDS:
                    return True
            else:
                stable = 0
            prev = cur
        return False


# ──────────────────────────────────────────────────────────────────────────
# Checkpoint (retomar scan interrompido)
# ──────────────────────────────────────────────────────────────────────────

class ScanState:
    """Estado do scan em data/liga_live_state.json.

    Estrutura: {"sets": {"PRE": {"cards": {url: {"status": ..., "offers": [{...}]}}}}}
    status: "ok" | "sem_oferta_en_nm" | "abaixo_piso" (definitivos) ou um dos
    RETRY_STATUSES (carta NAO lida: o --resume tenta de novo). "filtro_en_ausente"
    ou "lista_incompleta" com ofertas = lida so em parte: a oferta sai com aviso e a carta e relida.

    O resume so vale p/ a coleta em andamento: checkpoint de outro piso ou de
    coleta ja terminada recomeca do zero, e carta lida ha mais de
    MAX_OFFER_AGE_HOURS e lida de novo — senao o --resume devolveria os precos
    da semana passada como atuais.
    """

    RETRY_STATUSES = {
        "falha": "erro ao abrir a página",
        "cf_block": "bloqueio do Cloudflare",
        "preco_nao_decodificado": "preço ilegível",
        "filtro_en_ausente": "filtro de idioma Inglês não funcionou",
        "lista_incompleta": "lista de vendedores que não terminou de carregar",
    }

    # Regra de leitura e de versão: checkpoint de outra regra não é retomado nem exportado.
    RULE = "r15"

    def __init__(self, path: Path = DEFAULT_STATE_PATH, resume: bool = False,
                 min_price: float | None = None):
        self.path = Path(path)
        self.data: dict = {"version": 1, "rule": self.RULE, "created": datetime.now().isoformat(),
                           "min_price": min_price, "sets": {}}
        if resume and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                reason = self._why_not_resume(data, min_price)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                logger.warning("Checkpoint ilegivel (%s); comecando do zero.", exc)
                self._set_aside()
                return
            if reason:
                logger.warning("Checkpoint ignorado (%s): coleta nova, do zero.", reason)
                self._set_aside()
                return
            self.data = data
            self.data["finished"] = False
            logger.info("Checkpoint carregado de %s (resume).", self.path)
            stale = self._drop_stale()
            if stale:
                logger.warning("%d carta(s) lidas ha mais de %.0fh serao lidas de "
                               "novo (preco velho).", stale, MAX_OFFER_AGE_HOURS)

    def _set_aside(self):
        """O checkpoint recusado fica guardado com outro nome: o save() da coleta nova não o apaga.
        Se não der para renomear, o erro sobe (melhor parar que gravar por cima)."""
        old = self.path.with_name(f"{self.path.stem}_anterior_{datetime.now():%Y%m%d_%H%M%S_%f}{self.path.suffix}")
        self.path.replace(old)
        logger.warning("O checkpoint anterior foi guardado como %s.", old.name)

    def _drop_stale(self) -> int:
        stale = 0
        for set_entry in self.data["sets"].values():
            for url, entry in list(set_entry["cards"].items()):
                age = datetime.now() - datetime.fromisoformat(entry["ts"])
                if age.total_seconds() / 3600 > MAX_OFFER_AGE_HOURS:
                    del set_entry["cards"][url]
                    stale += 1
        return stale

    @classmethod
    def _why_not_resume(cls, data: dict, min_price: float | None) -> str:
        if data.get("rule") != cls.RULE:
            return "gravado por outra regra de versão; refaça a leitura"
        if min_price is not None and data.get("min_price") not in (None, min_price):
            return "piso de preco diferente"
        entries = [e for s in data["sets"].values() for e in s["cards"].values()]
        for e in entries:
            e["status"], datetime.fromisoformat(e["ts"])   # valida o formato
        if data.get("finished") and not any(
                e["status"] in cls.RETRY_STATUSES for e in entries):
            return "a coleta anterior ja tinha terminado"
        return ""

    def cards(self, ed_code: str) -> dict:
        return self.data["sets"].setdefault(ed_code, {"cards": {}})["cards"]

    def is_done(self, ed_code: str, url: str) -> bool:
        entry = self.cards(ed_code).get(url)
        return entry is not None and entry["status"] not in self.RETRY_STATUSES

    def mark(self, ed_code: str, url: str, status: str,
             offer: LigaOffer | list[LigaOffer] | None = None, unreadable: int = 0,
             seen: list[str] | None = None):
        """``seen``: rotulos EN+NM da pagina, antes do piso (sem ele, os das ofertas gravadas)."""
        old = self.cards(ed_code).get(url)
        before = (old.get("offers") or ([old["offer"]] if old.get("offer") else [])) if old else []
        if not offer and before and (status in self.RETRY_STATUSES or (
                status == "sem_oferta_en_nm" and old["status"] in self.RETRY_STATUSES)):
            # releitura que falhou, ou que nao achou o que ja tinha sido lido, nao apaga a
            # oferta: segue com a data e o aviso dela, e o proximo --resume tenta de novo
            logger.warning("%s: a releitura nao trouxe oferta (%s); mantida a anterior.",
                           url, self.RETRY_STATUSES.get(status, "nenhuma EN+NM na página"))
            if status in ("sem_oferta_en_nm", *PARTIAL_NOTES):   # leu a pagina, e a oferta nao estava la
                old["missed"] = True
                self.save()
            return
        entry: dict = {"status": status, "ts": datetime.now().isoformat()}
        if unreadable:   # ofertas EN+NM ilegiveis ao lado da escolhida
            entry["unreadable"] = unreadable
        if offer:
            entry["offers"] = [asdict(o) for o in
                               (offer if isinstance(offer, list) else [offer])]
            if old and old["status"] in self.RETRY_STATUSES:
                # so valem as ofertas de agora; a versao que faltou vira aviso, sem preco: mesmo a
                # leitura dada como inteira pode ter parado antes de todas as linhas carregarem
                name = entry["offers"][0]["card_name"]
                now = {finish_key(name, f) for f in (seen if seen is not None else [o["finish"] for o in entry["offers"]])}
                earlier = [o.get("finish", "") for o in before] + old.get("gone", [])
                if gone := [f for f in dict.fromkeys(earlier) if finish_key(name, f) not in now]:
                    entry["gone"] = gone
        self.cards(ed_code)[url] = entry
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # atomico: morrer no meio da escrita corrompia o checkpoint inteiro
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        # Windows recusa a troca enquanto antivirus/indexador segura o arquivo:
        # insiste um pouco e segue (a proxima carta grava tudo de novo).
        for attempt in range(5):
            try:
                tmp.replace(self.path)
                return
            except PermissionError as exc:
                if attempt == 4:
                    logger.warning("Checkpoint nao gravado agora (%s); tento de novo "
                                   "na proxima carta.", exc)
                else:
                    time.sleep(0.2)

    def finish(self):
        self.data["finished"] = True
        self.save()

    def offers(self, ed_codes=None) -> "OfferList":
        """Ofertas dos sets pedidos (None = todos do checkpoint), com as
        ressalvas da coleta em ``.notes``."""
        out = OfferList()
        read_at: list[str] = []
        maybe_cheaper: list[str] = []
        unfiltered: list[str] = []
        cut: list[str] = []
        gone: list[str] = []
        unread: dict[str, int] = {}
        for code, set_entry in self.data["sets"].items():
            if ed_codes is not None and code not in ed_codes:
                continue
            for entry in set_entry["cards"].values():
                # "offer": checkpoint gravado antes de haver um por acabamento
                found = entry.get("offers") or ([entry["offer"]] if entry.get("offer") else [])
                if found:
                    o = found[0]
                    # pelo status, e nao na coleta: vale p/ checkpoint antigo
                    note = PARTIAL_NOTES.get(entry["status"], "")
                    if entry.get("missed"):
                        note = f"{note}; {_missed_note(entry['ts'])}"
                    out.extend(LigaOffer(**{**x, "note": note}) for x in found)
                    read_at.append(entry["ts"])
                    card = f"{o['card_name']} {o.get('card_number', '')}".strip()
                    gone += [f"{finish or 'sem rótulo'} de {card}" for finish in entry.get("gone", [])]
                    if entry.get("unreadable"):
                        maybe_cheaper.append(card)
                if found and entry["status"] == "filtro_en_ausente":
                    unfiltered.append(card)
                elif found and entry["status"] == "lista_incompleta":
                    cut.append(card)
                elif entry["status"] in self.RETRY_STATUSES:
                    unread[entry["status"]] = unread.get(entry["status"], 0) + 1
        if unread:
            detail = ", ".join(f"{n} por {self.RETRY_STATUSES[s]}"
                               for s, n in sorted(unread.items()))
            out.notes.append(f"{sum(unread.values())} carta(s) da Liga NÃO foram lidas "
                             f"({detail}). Rode de novo com --resume para tentar só elas.")
        if unfiltered:
            more = len(unfiltered) - 10
            out.notes.append(
                f"{len(unfiltered)} carta(s) lidas sem o filtro de Inglês; pode haver "
                f"oferta mais barata que a mostrada: {', '.join(unfiltered[:10])}"
                + (f" e mais {more}" if more > 0 else "")
                + ". Rode de novo com --resume para reler só elas.")
        if cut:
            more = len(cut) - 10
            out.notes.append(
                f"{len(cut)} carta(s) com a lista de vendedores incompleta; pode haver "
                f"oferta mais barata ou outra versão: {', '.join(cut[:10])}"
                + (f" e mais {more}" if more > 0 else "")
                + ". Rode de novo com --resume para reler só elas.")
        if gone:
            more = len(gone) - 10
            out.notes.append(
                f"{len(gone)} versão(ões) da leitura anterior não apareceram na última e ficaram fora da "
                f"tabela; confira no site: {', '.join(gone[:10])}" + (f" e mais {more}." if more > 0 else "."))
        if maybe_cheaper:
            shown = ", ".join(maybe_cheaper[:10])
            more = len(maybe_cheaper) - 10
            out.notes.append(
                f"{len(maybe_cheaper)} carta(s) têm vendedor com preço ilegível, que pode "
                f"ser mais barato que o mostrado: {shown}"
                + (f" e mais {more}." if more > 0 else "."))
        out.oldest_price_at = min(read_at, default=self.data.get("created"))
        return out


# Acompanha a oferta ate a tabela e a manda p/ "A conferir".
UNFILTERED_NOTE = "carta lida sem o filtro de Inglês; pode haver oferta mais barata"
PARTIAL_NOTES = {
    "filtro_en_ausente": UNFILTERED_NOTE,
    "lista_incompleta": "a lista de vendedores não terminou de carregar; pode haver oferta mais barata ou outra versão"}


def _missed_note(ts: str) -> str:
    return f"vista em {ts[:16].replace('T', ' ')}, não apareceu na última leitura; confira se ainda existe"


class OfferList(list):
    """Lista de LigaOffer + ressalvas da coleta (vao p/ o topo da entrega)."""

    def __init__(self, *a):
        super().__init__(*a)
        self.notes: list[str] = []
        self.oldest_price_at: str | None = None


# ──────────────────────────────────────────────────────────────────────────
# Orquestracao
# ──────────────────────────────────────────────────────────────────────────

# Marca o set pedido pelo nome, cujo codigo da Liga ainda nao e conhecido.
BY_NAME_PREFIX = "?"


def resolve_sets(specs: list[str]) -> dict[str, str]:
    """['PRE', 'XYZ=Custom Set'] -> {'PRE': 'Prismatic Evolutions', 'XYZ': 'Custom Set'}."""
    out: dict[str, str] = {}
    for spec in specs:
        spec = spec.strip()
        if not spec:
            continue
        if "=" in spec:
            code, _, name = spec.partition("=")
            out[code.strip().upper()] = name.strip()
            continue
        code = spec.upper()
        if code not in ED_SETS:
            info = find_by_name(spec)
            if info:   # pediu pelo nome; sem codigo conhecido, acha na pagina
                out[info.code or BY_NAME_PREFIX + info.name] = info.name
                continue
            known = ", ".join(sorted(ED_SETS))
            raise ValueError(
                f"Set {code!r} desconhecido. Conhecidos: {known}. "
                f"Para outro set use o formato CODIGO=Nome Em Ingles "
                f"(ex.: --sets \"{code}=Nome Do Set\")."
            )
        out[code] = ED_SETS[code]
    return out


# A pagina de edicoes linka cada set como card=edid=<num>%20ed=<CODE>. A Liga
# passou a EXIGIR o edid numerico na URL de listagem (mudanca 2026-06): sem ele
# a URL antiga (?view=cards/search&card=ed=CODE) cai na home SEM cartas. O edid e
# separado do ed por um espaco (encodado %20 ou literal) DENTRO do mesmo param card=.
_EDICAO_RE = re.compile(
    r"edid=(\d+)(?:%20|\+|\s|&#0?32;)ed=([A-Za-z0-9]+)",
    re.IGNORECASE,
)


def parse_editions(html: str) -> dict[str, str]:
    """Extrai o mapa {CODIGO_UPPER: edid} da pagina de edicoes da Liga.

    Pura/testavel sem navegador. Chaves normalizadas p/ UPPER (casam com
    ``resolve_sets``, que tambem faz upper). Ultima ocorrencia vence.
    """
    out: dict[str, str] = {}
    for edid, code in _EDICAO_RE.findall(html or ""):
        out[code.upper()] = edid
    return out


def parse_edition_names(html: str) -> dict[str, str]:
    """{CODIGO_UPPER: texto do link} da pagina de edicoes."""
    out: dict[str, str] = {}
    for a in _soup(html or "").select('a[href*="edid="]'):
        m = _EDICAO_RE.search(a.get("href") or "")
        text = a.get_text(" ", strip=True)
        if m and text:
            out[m.group(2).upper()] = text
    return out


def find_code_by_name(name: str, edition_names: dict[str, str]) -> str | None:
    """Codigo da Liga cujo link traz o nome do set (ingles ou portugues). So vale
    se for um unico: "Mega Evolution" tambem aparece em promos."""
    info = find_by_name(name)
    wanted = {normalize_text(n) for n in ((info.name, *info.aliases) if info else (name,))}
    # "Base" tambem aparece em "Base Set 2": nome maior de outra colecao nao serve
    others = {normalize_text(n) for s in CATALOG for n in (s.name, *s.aliases)} - wanted
    longer = [n for n in others if any(f" {w} " in f" {n} " for w in wanted)]
    exact = [c for c, text in edition_names.items() if normalize_text(text) in wanted]
    if len(exact) == 1:
        return exact[0]
    if "base" in wanted:   # generico demais ("Scarlet & Violet Base Set"): so nome inteiro
        return None
    loose = [c for c, text in edition_names.items()
             if "promo" not in normalize_text(text) and any(f" {w} " in f" {normalize_text(text)} " for w in wanted)
             and not any(f" {n} " in f" {normalize_text(text)} " for n in longer)]
    return loose[0] if len(loose) == 1 else None


def newer_editions(editions: dict[str, str], edition_names: dict[str, str]) -> list[str]:
    """Edicoes da Liga mais novas que a ultima que o scanner conhece e fora da
    lista. O edid cresce com o tempo, entao maior = cadastrada depois."""
    last = max((int(editions[s.code]) for s in CATALOG
                if s.seen_live and s.code in editions), default=None)
    if last is None:
        return []
    fresh = sorted(((int(edid), code) for code, edid in editions.items()
                    if int(edid) > last and code not in ED_SETS
                    and not find_by_name(edition_names.get(code, ""))), reverse=True)
    return [f"{code} ({edition_names[code]})" if edition_names.get(code) else code
            for _, code in fresh]


def _listing_url(edid: str, ed_code: str) -> str:
    # edid e ed vao no MESMO parametro card=, separados por espaco encodado.
    return f"{LIGA_BASE}/?view=cards/search&card=edid={edid}%20ed={ed_code}"


def _editions_url() -> str:
    return f"{LIGA_BASE}/?view=cards/search"


def _list_set_cards(session, edid: str, ed_code: str) -> ListingCards:
    """Lista as cartas do set; tenta de novo (com espera) antes de desistir."""
    for attempt in range(1, LISTING_ATTEMPTS + 1):
        try:
            html = session.fetch(
                _listing_url(edid, ed_code),
                wait_selector='a[href*="view=cards/card"]',
                scroll_count_selector="div.card-item",
            )
            cards = parse_listing_cards(html, ed_code)
            if cards:
                return cards
            evidence = session._save_debug(f"listing_vazia_{ed_code}")
            raise LigaDomChangedError(
                f"Listagem do set {ed_code} carregou mas nenhuma carta foi "
                f"encontrada (DOM mudou?). Evidencia: {evidence}"
            )
        except Exception as exc:
            if attempt == LISTING_ATTEMPTS:
                raise
            logger.warning("Set %s: listagem falhou (%s), tentando de novo.",
                           ed_code, type(exc).__name__)
            session.recycle()
            time.sleep(_cf_cooldown_seconds(attempt)
                       if isinstance(exc, LigaBlockedError) else 3)
    raise AssertionError("inalcancavel")


def collect_live(
    sets: dict[str, str],
    min_price: float = 50.0,
    max_cards_per_set: int | None = None,
    headless: bool = False,
    resume: bool = False,
    state_path: Path = DEFAULT_STATE_PATH,
    profile_dir: Path | None = None,
    recycle_every: int = RECYCLE_EVERY,
    delay_between_cards_s: float = 1.0,
) -> list[LigaOffer]:
    """Coleta ao vivo: para cada set, lista as cartas e extrai a melhor
    oferta EN+NM de cada uma. Devolve a lista de LigaOffer (1 por carta).

    ``sets`` e um dict codigo->nome EN (ver ``resolve_sets``).
    """
    state = ScanState(state_path, resume=resume, min_price=min_price)
    missing_sets: list[str] = []
    failed_sets: list[str] = []
    cut_sets: list[str] = []
    other_edition: list[str] = []
    session = _ChromeSession(profile_dir=profile_dir, headless=headless)
    pages_fetched = 0

    try:
        # A Liga exige o edid numerico na URL de listagem (mudanca 2026-06).
        # Resolve o mapa codigo->edid UMA vez, da pagina de edicoes.
        logger.info("Resolvendo edids da pagina de edicoes da Liga...")
        editions_html = session.fetch(
            _editions_url(),
            wait_selector='a[href*="edid="]',
        )
        pages_fetched += 1
        editions = parse_editions(editions_html)
        if not editions:
            evidence = session._save_debug("edicoes_vazia")
            raise LigaDomChangedError(
                "Pagina de edicoes carregou mas nenhum edid foi encontrado "
                f"(DOM mudou?). Evidencia: {evidence}"
            )
        logger.info("%d edicoes mapeadas (codigo->edid).", len(editions))
        edition_names = parse_edition_names(editions_html)
        fresh_editions = newer_editions(editions, edition_names)
        # Codigo que a Liga nao tem (ou que nao conhecemos): procura pelo nome.
        sets = {code if code in editions
                else find_code_by_name(name, edition_names) or code: name
                for code, name in sets.items()}

        consecutive_cf = 0  # cartas seguidas puladas por bloqueio de CF

        for ed_code, set_name in sets.items():
            edid = editions.get(ed_code.upper())
            if not edid:
                # Codigo de set ruim/stale: pula e segue (nao aborta os demais
                # sets do scan). So a pagina de edicoes TODA vazia e que aborta
                # (guard acima). Filosofia do repo: nunca aborta por dado ruim.
                logger.warning(
                    "Set %r nao encontrado na pagina de edicoes da Liga "
                    "(edid ausente) — pulando. Confirme o codigo ed= na Liga.",
                    ed_code,
                )
                missing_sets.append(set_name if ed_code.startswith(BY_NAME_PREFIX)
                                    else ed_code)
                continue
            logger.info("=== Set %s (%s) [edid=%s] — listando cartas (infinite scroll)...", ed_code, set_name, edid)
            try:
                cards = _list_set_cards(session, edid, ed_code)
            except Exception as exc:
                # Um set que nao abre nao derruba os outros: antes a coleta
                # inteira morria aqui e nada era entregue.
                logger.warning("Set %s: listagem falhou (%s: %s) — seguindo para o "
                               "proximo set.", ed_code, type(exc).__name__, exc)
                failed_sets.append(ed_code)
                last_listing_error = exc
                session.recycle()
                continue
            pages_fetched += 1
            if not getattr(session, "scroll_complete", True):
                cut_sets.append(ed_code)
            if cards.other_set:
                other_edition.append(f"{cards.other_set} em {ed_code}")
            if max_cards_per_set:
                cards = cards[:max_cards_per_set]
            logger.info("Set %s: %d cartas na listagem.", ed_code, len(cards))

            skipped_floor = 0
            for i, card in enumerate(cards, 1):
                if state.is_done(ed_code, card.url):
                    continue
                # Pre-filtro do piso: se NEM o vendedor mais caro chega a
                # R$50, nenhuma oferta pode passar — pula sem visitar.
                if card.max_brl is not None and card.max_brl < min_price:
                    state.mark(ed_code, card.url, "abaixo_piso")
                    skipped_floor += 1
                    continue

                offer: list[LigaOffer] = []
                undecoded: list[SellerOffer] = []
                seen: list[str] = []
                status = "falha"
                err_hits = 0   # falhas genericas (2 tentativas)
                cf_hits = 0    # bloqueios de CF (CF_CARD_RETRIES c/ cooldown)
                while True:
                    try:
                        if pages_fetched and pages_fetched % recycle_every == 0:
                            session.recycle()
                        first_html = session.fetch(
                            card.url,
                            wait_selector="div.store",
                            scroll_count_selector="div.store",
                        )
                        pages_fetched += 1
                        if (card.max_brl is not None
                                and _soup(first_html).select_one("div.store") is None):
                            # A listagem mostra preco, logo ha vendedor: pagina
                            # vazia e carga que falhou, nao "sem oferta EN+NM".
                            raise LigaDomChangedError(
                                "pagina da carta veio sem nenhum vendedor")
                        # Filtro 'Ingles' OBRIGATORIO: surfa as ofertas EN
                        # (AJAX) que o load inicial nao traz.
                        had_stores = _soup(first_html).select_one("div.store") is not None

                        def filter_applied(html: str) -> bool:
                            # Tinha vendedores e ficou sem nenhum: o AJAX nao
                            # trouxe as linhas, e isso nao prova "sem oferta EN".
                            return (en_filter_applied(html)
                                    and en_rows_complete(first_html, html)
                                    and not (had_stores and _soup(html).select_one(
                                        "div.store") is None))

                        en_filter_ok = session.apply_en_filter()
                        scrolled = session._scroll_until_stable("div.store")
                        card_html = session.page.content()
                        for _ in range(EN_FILTER_EXTRA_WAITS):
                            if not en_filter_ok or (scrolled and filter_applied(card_html)):
                                break
                            time.sleep(EN_FILTER_WAIT_S)   # AJAX lento
                            scrolled = session._scroll_until_stable("div.store")
                            card_html = session.page.content()
                        en_filter_ok = en_filter_ok and filter_applied(card_html)
                        # Linhas AJAX usam preco anti-scraping → decoder.
                        class_map: dict[str, str] = {}
                        if "price-with-image" in card_html:
                            class_map = build_class_digit_map(
                                card_html, session.fetch_binary
                            )
                        seller_offers = parse_seller_offers(card_html, class_map)
                        best = pick_buy_offer(seller_offers)
                        seen = [o.finish for o in seller_offers
                                if o.is_en and o.is_nm and not o.auction and not o.other_product]
                        undecoded = [
                            o for o in seller_offers
                            if o.is_en and o.is_nm and o.price_brl is None
                            and not o.auction and not o.other_product
                        ]
                        if best is None:
                            if not en_filter_ok:
                                # sem o filtro a pagina so traz ~16 vendedores
                                # (quase todos PT): "sem EN" nao e conclusao.
                                status = "filtro_en_ausente"
                            elif undecoded:
                                status = "preco_nao_decodificado"
                                logger.warning(
                                    "[%d/%d] %s (#%s): %d oferta(s) EN+NM com preco "
                                    "NAO decodificado (sprite) — carta pulada, preco "
                                    "nao inventado.",
                                    i, len(cards), card.name, card.number, len(undecoded),
                                )
                            elif not scrolled:
                                status = "lista_incompleta"
                            else:
                                status = "sem_oferta_en_nm"
                                logger.info(
                                    "[%d/%d] %s (#%s): %d vendedores, nenhum EN+NM elegivel.",
                                    i, len(cards), card.name, card.number, len(seller_offers),
                                )
                        else:
                            offer = [LigaOffer(
                                card_name=card.name,
                                set_name=set_name,
                                price_brl=o.price_brl,
                                url=card.url,
                                condition="NM",
                                seller=o.seller,
                                card_number=card.number,
                                finish=o.finish,
                            ) for o in pick_buy_offers(seller_offers, min_price)]
                            # sem o filtro so vieram ~16 vendedores: a oferta vale,
                            # mas pode haver outra mais barata -> aviso e releitura
                            status = ("filtro_en_ausente" if not en_filter_ok
                                      else "ok" if scrolled else "lista_incompleta")
                            logger.info(
                                "[%d/%d] %s (#%s): EN+NM R$ %.2f (%s)",
                                i, len(cards), card.name, card.number,
                                best.price_brl, best.seller or "loja?",
                            )
                        break
                    except LigaBlockedError:
                        # Bloqueio de CF NAO aborta o scan: recicla + espera
                        # (cooldown escalonado) e re-tenta a MESMA carta. So
                        # depois de CF_CARD_RETRIES a carta e pulada.
                        cf_hits += 1
                        if cf_hits > CF_CARD_RETRIES:
                            status = "cf_block"
                            logger.warning(
                                "[%d/%d] %s (#%s): CF bloqueou apos %d tentativas "
                                "— pulando a carta (preco nao inventado).",
                                i, len(cards), card.name, card.number, CF_CARD_RETRIES,
                            )
                            break
                        cooldown = _cf_cooldown_seconds(cf_hits)
                        logger.warning(
                            "[%d/%d] %s (#%s): CF bloqueou (cf %d/%d) — reciclando "
                            "e esperando %ds antes de re-tentar.",
                            i, len(cards), card.name, card.number,
                            cf_hits, CF_CARD_RETRIES, cooldown,
                        )
                        session.recycle()
                        time.sleep(cooldown)
                    except Exception as exc:
                        err_hits += 1
                        logger.warning(
                            "[%d/%d] %s: tentativa %d falhou (%s: %s)%s",
                            i, len(cards), card.name, err_hits,
                            type(exc).__name__, exc,
                            " — reciclando e tentando de novo" if err_hits == 1 else "",
                        )
                        if err_hits >= 2:
                            break
                        session.recycle()
                # Aborta so se o CF bloquear MUITAS cartas seguidas (IP banido).
                if status == "cf_block":
                    consecutive_cf += 1
                    if consecutive_cf >= CF_MAX_CONSECUTIVE_BLOCKS:
                        evidence = session._save_debug("cf_block_persistente")
                        raise LigaBlockedError(
                            f"Cloudflare bloqueou {consecutive_cf} cartas seguidas "
                            f"mesmo apos recycle+cooldown — IP provavelmente banido. "
                            f"Evidencia: {evidence}. Progresso salvo no checkpoint; "
                            f"use --resume mais tarde."
                        )
                else:
                    consecutive_cf = 0
                state.mark(ed_code, card.url, status, offer,
                           unreadable=len(undecoded) if offer else 0, seen=seen)
                if delay_between_cards_s:
                    time.sleep(delay_between_cards_s)

            if skipped_floor:
                logger.info(
                    "Set %s: %d cartas puladas pelo pre-filtro do piso "
                    "(maior vendedor < R$ %.0f).", ed_code, skipped_floor, min_price,
                )
    finally:
        session.close()

    if failed_sets and len(failed_sets) + len(missing_sets) == len(sets):
        # nenhum set abriu: isso e falha, nao "nenhuma oferta"
        raise last_listing_error
    if not failed_sets:   # com set por ler, o --resume continua desta coleta
        state.finish()
    offers = state.offers(sets)
    if failed_sets:
        offers.notes.append("Set(s) que não abriram na Liga, fora desta tabela: "
                            + ", ".join(failed_sets) + ". Rode de novo com --resume.")
    if other_edition:
        offers.notes.append("Carta(s) listadas no set mas com código de outra edição, "
                            "ignoradas: " + ", ".join(other_edition) + ".")
    if cut_sets:
        offers.notes.append("A lista de cartas pode ter vindo cortada em: "
                            + ", ".join(cut_sets) + ".")
    unconfirmed = [f"{name} ({code})" for code, name in sets.items()
                   if code in editions
                   and not (code in BY_CODE and BY_CODE[code].seen_live)]
    if unconfirmed:
        offers.notes.append(
            "Código da Liga ainda não confirmado para: " + ", ".join(unconfirmed)
            + ". Abra um link de oferta e confira se a coleção é essa.")
    if fresh_editions:
        shown = ", ".join(fresh_editions[:8])
        more = len(fresh_editions) - 8
        offers.notes.append(
            f"EDIÇÃO NOVA na Liga, fora da lista do scanner: {shown}"
            + (f" e mais {more}" if more > 0 else "")
            + ". Para incluir uma: --sets \"CODIGO=Nome em inglês\".")
    if missing_sets:
        offers.notes.append("Set(s) não encontrados na Liga, fora desta tabela: "
                            + ", ".join(missing_sets) + ".")
    logger.info("Coleta concluida: %d ofertas EN+NM no total.", len(offers))
    return offers


def write_offers_csv(offers: list[LigaOffer], path: Path = DEFAULT_CSV_PATH) -> Path:
    """Escreve o CSV no formato que o pipeline (e o scanner integrado) le."""
    import csv

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fp:
        writer = csv.writer(fp)
        writer.writerow(
            ["card_name", "set_name", "price_brl", "url", "condition", "seller", "card_number",
             "finish", "note"]
        )
        for o in offers:
            writer.writerow(
                [o.card_name, o.set_name, f"{o.price_brl:.2f}", o.url,
                 o.condition, o.seller, o.card_number, o.finish, o.note]
            )
    status_path(path).write_text(json.dumps({
        "oldest_price_at": (getattr(offers, "oldest_price_at", None)
                            or datetime.now().isoformat()),
        "notes": list(getattr(offers, "notes", [])),
    }, ensure_ascii=False), encoding="utf-8")
    return path
