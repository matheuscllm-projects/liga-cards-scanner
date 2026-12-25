"""Preco do TCGplayer pela tabela diaria gratuita do tcgcsv.com, na VERSAO da carta.

Por que alem da pokemontcg.io: aquela junta as versoes sob o mesmo numero e nao
tem preco das colecoes novas. Aqui cada versao e um produto ("Umbreon", "Umbreon
(Master Ball Pattern)") e cada acabamento tem seu preco (Normal, Holofoil,
Reverse Holofoil, 1st Edition...). Umas poucas consultas cobrem o set inteiro.

Regras (nunca inflar a referencia):
- A carta e identificada por colecao + numero + nome.
- O acabamento vem do rotulo "Extra" do vendedor da Liga. Sem rotulo = versao
  comum. Rotulo que nao da p/ entender = a versao MAIS BARATA, em "A conferir".
- Se a versao escolhida vale mais que a mais barata da mesma carta, a linha vai
  p/ "A conferir": o ganho depende de o rotulo da Liga estar certo.
- So preco de mercado (vendas). Sem ele, sem referencia (n/d).
"""
from __future__ import annotations

import http.client
import json
import logging
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from palavra_que_sobra import ART, finishes, leftover, words as common_words
from src.collectors import set_catalog
from src.collectors.liga_pokemon import LigaOffer
from src.collectors.tcgplayer import TCGReference
from src.matching.normalization import (
    normalize_card_name, normalize_card_number, normalize_set_name, normalize_text)

logger = logging.getLogger(__name__)

BASE_URL = "https://tcgcsv.com"
CATEGORY = 3   # Pokemon em ingles
USER_AGENT = "price-compare-tool/1.0"
TIMEOUT_S = 30
ATTEMPTS = 3

REVIEW_SCORE = 0.9
# Colecao em que a maioria dos nomes nao bate com os numeros: codigo trocado.
SWAPPED_SET_MIN_OFFERS = 4


class TcgCsvError(RuntimeError):
    """A tabela de precos nao respondeu."""


# ── nomes ────────────────────────────────────────────────────────────────
_NUMBER_IN_NAME_RE = re.compile(r"\s+-\s+#?[A-Za-z]{0,4}\d+\s*(/\s*[A-Za-z]{0,4}\d+)?(?=\s|\(|\[|$)")
_QUALIFIER_RE = re.compile(r"[(\[]([^)\]]*)[)\]]")
_NUMBER_RE = re.compile(r"^#?[A-Za-z]{0,4}\d+\s*/\s*[A-Za-z]{0,4}\d+$")


def _name_key(name: str) -> str:
    """"Charizard-GX" = "Charizard GX"; "Reshiram & X" = "Reshiram and X"."""
    s = normalize_card_name(name.replace("-", " "))
    return "".join(w for w in s.replace("&", " ").split() if w not in {"and", "e"})


# "Nidoran♀", "Nidoran (F)" e "Nidoran F" são a mesma carta; o sexo faz parte do nome.
_SEX = ((re.compile(r"\s*(?:♀|\(\s*[Ff]\s*\))"), " F"), (re.compile(r"\s*(?:♂|\(\s*[Mm]\s*\))"), " M"))


def _sexed(name: str) -> str:
    if "nidoran" in name.lower():
        for rx, to in _SEX:
            name = rx.sub(to, name)
    return name


def split_name(name: str) -> tuple[str, tuple[str, ...]]:
    """"Mew ex - 205/165 (151 Metal Card)" -> ("Mew ex", ("151 Metal Card",))."""
    s = _NUMBER_IN_NAME_RE.sub(" ", _sexed(name))
    quals = tuple(q.strip() for q in _QUALIFIER_RE.findall(s)
                  if q.strip() and not _NUMBER_RE.match(q.strip()))
    return re.sub(r"\s+", " ", _QUALIFIER_RE.sub(" ", s)).strip(), quals


# ── acabamento ───────────────────────────────────────────────────────────
_WORD_ALIASES = {"bola": "ball", "mestre": "master",
                 "stamped": "stamp", "oversized": "oversize",
                 "primeira": "1st", "first": "1st", "1a": "1st", "reversa": "reverse",
                 "reverso": "reverse", "holofoil": "holo", "edition": "", "edicao": "",
                 "pattern": "", "padrao": "", "card": "", "carta": "", "de": "", "da": "",
                 "erro": "error", "misprint": "error",
                 "extra": "", "normal": "", "holografica": "holo", "mirror": ""}


# Qualificador do TCGplayer que diz "outra versao da mesma carta" (as demais, como
# "Alternate Art Secret", sao cartas de numero proprio).
_ALTERNATE_WORDS = {"pattern", "ball", "symbol", "stamp", "stamped", "staff", "prerelease",
                    "metal", "jumbo", "oversize", "oversized", "cosmos", "cracked",
                    "exclusive", "league", "winner"}
_FINISH_WORDS = {"foil", "holo", "reverse", "1st"}


# Quem aparece no desenho de "Boss's Orders" e "Professor's Research" nao e outra versao.
_PEOPLE = frozenset({"ghetsis", "giovanni", "cyrus", "lysandre"})
# Sozinhas, sao neutras no anuncio quando o numero bate; as demais de arte ou raridade pedem numero unico.
_PLAIN_RARITY = frozenset({"rare", "common", "uncommon"})
_ARTS = ART | {"alternate", "alt", "prime"}
_SPLIT_V = re.compile(r"(?i)\bv[\s-]+(max|star|union)\b")   # "V-MAX" = "VMAX"


def _label_text(finish: str) -> str:
    """O rotulo "Extra" da Liga na grafia que a funcao comum le, na ordem em que foi escrito."""
    said = (_WORD_ALIASES.get(w, w) for w in label_words(finish))
    return " ".join("1st edition" if w == "1st" else w for w in said if w)
# Depois do nome, estas fazem OUTRA carta ("Pikachu V"), nao outra versao.
_OTHER_CARD = frozenset("ex gx v vmax vstar vunion x lv break prime star legend delta".split())
_FRACTION_RE = re.compile(r"[A-Za-z]{0,4}\d+\s*/\s*[A-Za-z]{0,4}\d+")
_YEAR_RE = re.compile(r"(?:19[89]|20[0-4])\d")


def _people(*names: str) -> set[str]:
    out = set()
    for name in names:
        base, quals = split_name(name)
        head = normalize_text(base)
        if head.startswith(("professor", "boss")):
            out |= _PEOPLE
            for q in quals:
                if normalize_text(q).startswith("professor "):
                    out |= set(common_words(q))
        if head.startswith("unown"):   # a letra do Unown faz parte da carta
            out |= {w for w in common_words(" ".join(quals)) if len(w) == 1}
    return out


def version_leftover(offer_text: str, product_text: str, set_name: str, numbers: tuple[str, ...],
                     full_number: bool = False, unique: bool = False) -> tuple[list[str], list[str]]:
    """(so na oferta, so na referencia) pela funcao comum, com as excecoes da Liga.
    ``full_number``: o numero da oferta bate com o do produto; ``unique``: e nenhum outro produto
    da colecao tem esse numero."""
    a, b = (_SPLIT_V.sub(r"v\1", _FRACTION_RE.sub(" ", _sexed(t))) for t in (offer_text, product_text))
    neutral = " ".join([set_name, *numbers, "extra", "unlimited", *_people(offer_text, product_text)])
    mine, theirs = leftover(a, b, neutral, only_product=unique)
    known = set(common_words(neutral))
    ya, yb = ({w for w in common_words(t) if _YEAR_RE.fullmatch(w)} - known for t in (a, b))
    mine, theirs = set(mine) | (ya - yb), set(theirs) | (yb - ya)   # ano de um lado so: duvida
    art = mine & _ARTS
    if art and (unique or full_number and art <= _PLAIN_RARITY):
        mine -= art
    if unique:
        theirs -= _ARTS
    return sorted(mine), sorted(theirs)


def _same_card(a: str, b: str) -> bool:
    """Versoes uma da outra pela sobra, com ou sem parenteses; "Pikachu V" e outra carta."""
    x, y = (_NUMBER_IN_NAME_RE.sub(" ", _FRACTION_RE.sub(" ", _sexed(n))) for n in (a, b))
    only_a, only_b = leftover(x, y)
    extra = set(only_a) | set(only_b)
    return bool(set(common_words(x)) - set(only_a)) and not extra & (_OTHER_CARD | {"male", "female"})


# "Deoxys (Normal Forme)": aqui "Normal" e nome da carta. Dito de um lado so, "Forme" sobra e vai a conferir.
_FORME_RE = re.compile(r"\bnormal forme\b", re.I)


def _finish_clash(product_name: str, label: str) -> bool:
    """O nome do produto diz um acabamento e a oferta (ou o preco escolhido) diz o oposto."""
    a, b = (finishes(_FORME_RE.sub(" ", t)) for t in (product_name, label))
    shiny, flat = {"reverse", "holo"}, {"normal", "nonholo", "nonreverse"}
    return bool(a & shiny and b & flat or a & flat and b & shiny)


# Escritas juntas ou separadas: "Masterball", "Pre-Release", "MasterballFoil", "MirrorFoil", "Non-Holo".
_GLUED = [(re.compile(rx), to) for rx, to in (
    (r"mirror", " mirror "), (r"\bfoil(?=\w{3})", "foil "), (r"\b(?!(?:non|nao)?holo)(\w{3,}?)(holofoil|holografica|foil|holo)\b", r"\1 \2"),
    (r"\bbolamestre\b", "bola mestre"), (r"\bsem sombra\b", "shadowless"), (r"\b(\w{2,}?)(?:ball|bola)\b", r"\1 ball"), (r"\bpre ?(?:release|lancamento)\b", "prerelease"),
    (r"\b(?:non|nao|sem) ?(?:holo(?:foil|grafica)?|foil)\b", "nonholo"))]


def label_words(text: str) -> list[str]:
    """A unica separacao em palavras de rotulo e qualificador: qualquer sinal separa ("Mirror-Foil",
    "Mirror/Foil", "Mirror+Foil"), menos o ponto de abreviacao ("1.ª") e o apostrofo."""
    s = normalize_text(re.sub(r"[^\w\s.'’\u0300-\u036f]|_|\.(?=\w{3})", " ", text))
    for rx, to in _GLUED:
        s = rx.sub(to, s)
    return s.split()


def finish_words(label: str) -> set[str]:
    return set(" ".join(_WORD_ALIASES.get(w, w) for w in label_words(label)).split())


def version_label(card_name: str, finish: str) -> frozenset[str]:
    """A versao que a oferta anuncia, igual em qualquer grafia: "Masterball" = "Master Ball Foil".
    "Mirror" e "Pattern" sozinho nao dizem qual e, e por isso nao se misturam com os outros."""
    said = " ".join([*re.findall(r"[(\[]([^)\]]*)", card_name), finish])
    raw, words = set(label_words(said)), finish_words(said) - {"foil", "holo"}
    return frozenset(words | (raw & {"mirror"}) | (set() if words else raw & {"pattern", "padrao"}))


def finish_key(card_name: str, finish: str) -> frozenset[str]:
    """version_label que separa a "Foil" da comum: "Masterball" = "Master Ball", e "Foil" nao e a sem rotulo.
    So o que esta entre parenteses no nome conta: a carta "Ultra Ball" nao diz a estampa."""
    said = " ".join([*split_name(card_name)[1], finish])
    foil = not is_alternate_label(said) and finish_words(said) & {"foil", "holo"}
    return version_label(card_name, finish) | ({"foil"} if foil else set())


_ZEROS_RE = re.compile(r"(?<!\d)0+(?=\d)")


def odd_words(card_name: str, number: str) -> set[str]:
    """Palavras dos qualificadores do nome que podem ser outra impressao da carta. O numero
    da propria carta, a letra ("Unown (A)") e o professor da Professor's Research nao sao."""
    base, quals = split_name(card_name)
    if normalize_text(base).startswith("professor"):
        quals = tuple(q for q in quals if not normalize_text(q).startswith("professor "))
    own = _ZEROS_RE.sub("", number)      # "Umbreon (H30)" e a H30/H32; "(H4)", a H04/H32
    head = normalize_text(base)
    return {w for w in finish_words(" ".join(quals)) - _ARTS - {"full"} - (_PEOPLE if head.startswith(("professor", "boss")) else set())
            if not (len(w) == 1 and w.isalpha())
            and not (any(c.isdigit() for c in w) and _ZEROS_RE.sub("", w) == own)}


def is_alternate_label(label: str) -> bool:
    """"Masterball" conta como "Master Ball"; "Pattern", que finish_words tira, tambem."""
    return bool(_ALTERNATE_WORDS & (set(label_words(label)) | finish_words(label)))


@dataclass
class Product:
    product_id: int
    name: str
    number: str
    url: str
    # acabamento -> preco de mercado (None = existe, mas sem venda)
    prices: dict[str, float | None] = field(default_factory=dict)

    def __post_init__(self):
        self.base, self.qualifiers = split_name(self.name)
        self.keys = {_name_key(self.base),
                     _name_key(" ".join([self.base, *self.qualifiers]))}

    def version_words(self, offer_name: str) -> set[str]:
        """Palavras da versao que o nome da oferta nao traz: "(Ghetsis)" pode ser
        parte do nome; "(Master Ball Pattern)" e outra versao. So conta o que a
        oferta diz ALEM do nome da carta: a carta "Poke Ball" nao diz a estampa."""
        base, quals = split_name(offer_name)
        own = normalize_text(self.base.replace("-", " ")).split()
        told = normalize_text(base.replace("-", " ")).split()
        extra = told[len(own):] if told[:len(own)] == own else []
        said = " ".join([*extra, *quals])
        return (finish_words(" ".join(self.qualifiers))
                - set(label_words(said)) - finish_words(said))

    def is_alternate(self, offer_name: str) -> bool:
        """Versao especial (Master Ball, carimbada...) que o nome da oferta nao diz."""
        return bool(self.version_words(offer_name)
                    and is_alternate_label(" ".join(self.qualifiers)))

    def is_other_version(self, offer_name: str, special: set[str]) -> bool:
        """Versao especial que o rotulo da oferta (``special``) nao descreve:
        "Prerelease Staff" p/ "Prerelease", "Poke Ball" p/ "Master Ball"."""
        if not self.is_alternate(offer_name):
            return False
        words = self.version_words(offer_name)
        if not special:
            return True
        extra, missing = words - special, special - words
        own = _ZEROS_RE.sub("", self.number)
        if any(w in _ALTERNATE_WORDS or any(c.isdigit() for c in w) and _ZEROS_RE.sub("", w) != own for w in missing):
            return True        # a oferta diz "Prerelease Staff", e o produto so "Prerelease"
        return bool(extra & _ALTERNATE_WORDS if special <= words else extra)

    def cheapest(self) -> float | None:
        return min((p for p in self.prices.values() if p), default=None)


@dataclass
class Resolved:
    ref: TCGReference
    score: float = 1.0
    note: str = ""
    pricier: bool = False   # a unica ressalva e custar mais que outra versao da carta
    many: str = ""          # motivo, quando a duvida e haver mais de um acabamento (FOIL_MANY, PLAIN_MANY)


@dataclass
class Resolution:
    """``by_offer[i]``: referencia da oferta i, ou None (a tabela carregou e a
    carta nao tem preco). Oferta fora do dict = colecao que nao carregou
    (``leftover``): vale a fonte reserva."""
    by_offer: dict[int, Resolved | None] = field(default_factory=dict)
    leftover: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    prices_date: str = ""


# ── acesso ───────────────────────────────────────────────────────────────
class TcgCsv:
    """Le a tabela do dia. Guarda so em memoria: nada passa de uma coleta p/ outra."""

    def __init__(self):
        self._groups: list[dict] | None = None
        self._products: dict[int, list[Product]] = {}

    def _read(self, path: str) -> bytes:
        req = urllib.request.Request(BASE_URL + path, headers={
            "User-Agent": USER_AGENT, "Accept": "application/json"})
        for attempt in range(1, ATTEMPTS + 1):
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                    return resp.read()
            except urllib.error.HTTPError as exc:
                final = exc.code < 500 and exc.code != 429
                error: Exception = exc
            except (OSError, http.client.HTTPException) as exc:
                final, error = False, exc
            if final or attempt == ATTEMPTS:
                raise TcgCsvError(f"{path}: {error}") from error
            time.sleep(2 * attempt)
        raise AssertionError("inalcancavel")

    def _results(self, path: str) -> list[dict]:
        try:
            data = json.loads(self._read(path).decode("utf-8"))
            results = data["results"]
        except (ValueError, KeyError, TypeError) as exc:
            raise TcgCsvError(f"{path}: resposta inesperada ({exc})") from exc
        if not isinstance(results, list) or not results:
            raise TcgCsvError(f"{path}: resposta vazia")
        return results

    def prices_date(self) -> str:
        """Dia da tabela ("2026-12-22"), ou "" se nao informado."""
        try:
            m = re.search(rb"\d{4}-\d{2}-\d{2}", self._read("/last-updated.txt"))
        except TcgCsvError:
            return ""
        return m.group(0).decode() if m else ""

    def groups(self) -> list[dict]:
        if self._groups is None:
            self._groups = self._results(f"/tcgplayer/{CATEGORY}/groups")
        return self._groups

    def products(self, group_id: int) -> list[Product]:
        if group_id not in self._products:
            path = f"/tcgplayer/{CATEGORY}/{group_id}"
            self._products[group_id] = parse_products(
                self._results(f"{path}/products"), self._results(f"{path}/prices"))
        return self._products[group_id]


def parse_products(products: list[dict], prices: list[dict]) -> list[Product]:
    """Junta produtos e precos. Sem numero de colecao (booster, deck) fica fora."""
    by_id: dict[int, dict[str, float | None]] = {}
    for row in prices:
        value = row.get("marketPrice")
        ok = (isinstance(value, (int, float)) and not isinstance(value, bool)
              and 0 < value < float("inf"))
        by_id.setdefault(row.get("productId"), {})[
            str(row.get("subTypeName") or "")] = float(value) if ok else None
    out = []
    for p in products:
        number = next((str(d.get("value") or "") for d in p.get("extendedData") or []
                       if d.get("name") == "Number"), "")
        pid = p.get("productId")
        if not number or pid is None:
            continue
        out.append(Product(pid, str(p.get("name") or ""), normalize_card_number(number),
                           p.get("url") or f"https://www.tcgplayer.com/product/{pid}",
                           by_id.get(pid, {})))
    return out


# ── colecao ──────────────────────────────────────────────────────────────
def clean_group_name(name: str) -> str:
    """"SV08: Surging Sparks" -> "Surging Sparks"; "SM - Team Up" -> "Team Up"."""
    return re.sub(r"^(?:(?:SV|SWSH|ME|SVE|MEE)\d*:|(?:SM|XY)\s+-)\s*", "", name).strip()


def group_ids_for(set_name: str, source: TcgCsv) -> tuple[int, ...]:
    """Tabelas da colecao, ou () se nao der p/ saber (nunca chuta entre duas)."""
    info = set_catalog.find_by_name(set_name)
    if info:
        return info.groups
    want = normalize_set_name(set_name)
    found = [g["groupId"] for g in source.groups()
             if want in {normalize_set_name(clean_group_name(g.get("name") or "")),
                         normalize_set_name(g.get("name") or "")}]
    return (found[0],) if len(found) == 1 else ()


def new_groups(groups: list[dict]) -> list[str]:
    """Colecoes do TCGplayer que nao existiam quando a lista foi revista."""
    known = {gid for gid, _, _ in set_catalog.snapshot_groups()}
    return [f"{clean_group_name(g.get('name') or '?')}"
            + (f" ({g['abbreviation']})" if g.get("abbreviation") else "")
            for g in groups if g.get("groupId") not in known]


# ── escolha da versao ────────────────────────────────────────────────────
def _pick_finish(product: Product, words: set[str], versioned: bool
                 ) -> tuple[str, float | None, str]:
    """(acabamento, preco, ressalva) do produto p/ o rotulo da oferta."""
    subs = product.prices
    first = "1st" in words
    if "nonholo" in words:
        fits = {s for s in subs if _finish_matches(words, s, versioned)}
    elif "reverse" in words:
        fits = {s for s in subs if "reverse" in s.lower()}
    elif words & {"foil", "holo"}:
        fits = {s for s in subs if "holofoil" in s.lower() or "1st" in s.lower()}
        if versioned:   # estampa so em Reverse existe; com Holofoil na tabela, vale ele
            fits = {s for s in fits if "reverse" not in s.lower()} or set(subs)
    elif versioned:
        fits = set(subs)
    else:
        fits = {s for s in subs if "reverse" not in s.lower()}
    fits = {s for s in fits if ("1st" in s.lower()) == first}
    note = ""
    if not subs:
        return "", None, ""
    if not fits:
        fits = {s for s in subs if ("1st" in s.lower()) == first} or set(subs)
        # acabamento unico: aqui so a 1a edicao (cara) e ressalva; rotulo que nao
        # combina com o acabamento achado e avisado em resolve_card
        if len(subs) != 1 or first or "1st" in next(iter(subs)).lower():
            note = "o TCGplayer não tem esse acabamento; usei o mais barato"
    priced = {s: subs[s] for s in fits if subs[s]}
    if not priced:
        return "", None, note
    best = min(sorted(priced), key=priced.get)   # empate: sempre o mesmo, Holofoil antes de Reverse
    return best, priced[best], note


# Motivos proprios na lista a conferir, para medir cada um na amostra real (dono, 24/12/2026).
FOIL_MANY = "Foil com mais de um acabamento possível"
PLAIN_MANY = "sem rótulo, mais de um acabamento possível"


def many_finishes(words: set[str], finishes, versioned: bool = False) -> tuple[str, str]:
    """(ressalva, motivo) quando o rotulo serve a mais de um acabamento da carta, mesmo que valha o
    mais barato. "Foil" pode ser a Reverse; sem rotulo, Reverse e 1a edicao ficam fora: viriam ditas."""
    fits = [f for f in finishes if ("1st" in f.lower()) == ("1st" in words)]
    if "nonholo" in words:
        fits = [f for f in fits if not re.search("holo|reverse", f.lower())]
    elif "reverse" in words:
        fits = [f for f in fits if "reverse" in f.lower()]
    elif words & {"foil", "holo"}:
        fits = [f for f in fits if "holo" in f.lower()]
    elif not versioned:
        fits = [f for f in fits if "reverse" not in f.lower()]
    if len(fits) < 2:
        return "", ""
    return ("mais de um acabamento possível: " + ", ".join(sorted(fits)),
            PLAIN_MANY if not words else FOIL_MANY if words & {"foil", "holo"} else "")


def _finish_matches(words: set[str], finish: str, versioned: bool) -> bool:
    """O acabamento do preco achado e o que o rotulo da oferta diz? Na versao
    especial (Master Ball...) sem "Foil" nem "Reverse" no rotulo, vale qualquer um; se houver mais
    de um e o preco for o da Reverse, resolve_card pede conferencia."""
    is_reverse = "reverse" in finish.lower()
    if "nonholo" in words:                      # "Non-Foil": nem a versao "(Non-Holo)" vale o preco de Holofoil
        return "holo" not in finish.lower() and not is_reverse
    if "reverse" in words:
        return is_reverse
    if words & {"foil", "holo"}:
        return "holofoil" in finish.lower() and not is_reverse
    return versioned or not is_reverse


def _offer_label(offer: LigaOffer) -> tuple[set[str], str, str]:
    """(palavras do rotulo, nome p/ comparar, rotulo como esta na oferta). O que o
    nome diz entre parenteses sobre versao ou acabamento vale como rotulo."""
    base, quals = split_name(offer.card_name)
    named = " ".join(quals)
    words, in_name = finish_words(offer.finish), finish_words(named)
    alternate = is_alternate_label(named) or "nonholo" in in_name
    if not alternate and not in_name & _FINISH_WORDS:
        return words, offer.card_name, offer.finish
    words |= in_name if alternate else in_name & _FINISH_WORDS
    return (words, base if alternate else offer.card_name,
            " ".join(filter(None, [f"({named})", offer.finish])))


def _says_mirror(name: str, finish: str = "") -> bool:
    """"Mirror" nao tem significado documentado na Liga: nao escolhe produto, so pede conferencia."""
    return "mirror" in label_words(" ".join([*split_name(name)[1], finish]))


def _vague(name: str, finish: str) -> bool:
    """O rotulo fala de versao sem dizer qual ("Pattern", "Edition", "Card" sem complemento) ou se
    contradiz ("Non-Foil Foil", "Normal Foil", "Unlimited 1st Edition"): so pede conferencia."""
    said = _FORME_RE.sub("forme", " ".join([*split_name(name)[1], finish]))
    raw, words = set(label_words(said)), finish_words(said)
    named = words - _FINISH_WORDS - _ARTS - {"full", "nonholo", "unlimited"}
    empty = {w for w in raw if _WORD_ALIASES.get(w) == ""} - {"normal", "extra", "mirror"}
    if words & {"1st", "unlimited"}:
        empty -= {"edition", "edicao"}
    shiny = words & {"foil", "holo", "reverse"}
    return bool(empty and not named or shiny and ("nonholo" in words or "normal" in raw)
                or {"1st", "unlimited"} <= words)


def reserve_note(offer: LigaOffer, variant: str, ref_name: str = "", where: str = "a fonte reserva",
                 variants=()) -> tuple[str, str]:
    """(ressalva, motivo) da fonte que da um preco so por carta (pokemontcg.io, planilha): a
    variante dele ("reverseHolofoil") e a que a oferta diz, e a unica possivel entre ``variants``? "" = e. Referencia que
    nao informa a versao nunca confirma versao; e se o nome dela diz uma, a duvida fica."""
    words, _, said = _offer_label(offer)
    if odd_words(ref_name, normalize_card_number(offer.card_number)) or _vague(ref_name, ""):
        return f"{where} traz {ref_name}, e não confirma qual é a versão", ""
    if odd_words(offer.card_name, normalize_card_number(offer.card_number)) - words:
        return f"a oferta diz {offer.card_name}, e {where} não separa essa versão", ""
    number = normalize_card_number(offer.card_number)
    mine, theirs = version_leftover(f"{offer.card_name} {_label_text(offer.finish)}",
                                    ref_name or offer.card_name, offer.set_name, (offer.card_number, number))
    mine = [w for w in mine if w != "firstedition"]   # a tiragem é conferida pela variante, abaixo
    if mine or theirs:
        return f"a oferta diz {offer.card_name}, e {where} não separa essa versão ({', '.join(mine + theirs)})", ""
    if _finish_clash(ref_name, f"{offer.card_name} {offer.finish}"):
        return f"a oferta diz {said or offer.card_name}, e {where} traz {ref_name}", ""
    if _says_mirror(offer.card_name, offer.finish):
        return f"a oferta diz Mirror, e {where} não separa essa versão", ""
    if _vague(offer.card_name, offer.finish):
        return f"a oferta diz {said or offer.card_name}, e isso não diz qual é a versão", ""
    finish, *others = (re.sub(r"(?<=[a-z])(?=[A-Z])", " ", v) for v in (variant, *variants))   # "1stEdition" -> "1st Edition"
    got = finish_words(finish)
    if _finish_clash(f"{offer.card_name} {offer.finish}", finish):
        return f"a oferta diz {said or offer.finish or offer.card_name}, mas o preço d{where} é da versão {finish}", ""
    if (not ("unlimited" in words and "unlimited" not in got) and words - _FINISH_WORDS - {"unlimited"} == got - _FINISH_WORDS - {"unlimited"}
            and ("1st" in words) == ("1st" in got) and _finish_matches(words, finish, False)):
        return many_finishes(words, others) if finish else (f"{where} não informa de qual versão é o preço", "")
    return ((f"a oferta diz {said}" if said else "a oferta está sem rótulo de acabamento")
            + f", mas o preço d{where} é da versão {finish or 'não informada'}", "")


def _rival_without_price(words: set[str], product: Product) -> bool:
    """Outro acabamento que a oferta poderia ser existe, mas esta sem preco no dia:
    nao da p/ saber se o preco achado e o maior."""
    if not words:   # oferta comum: Reverse e 1a edicao viriam no rotulo
        return any(price is None and "reverse" not in s.lower() and "1st" not in s.lower()
                   for s, price in product.prices.items())
    return any(price is None and ("1st" in words or "1st" not in s.lower()) for s, price in product.prices.items())


def resolve_card(offer: LigaOffer, products: list[Product]) -> tuple[Resolved | None, bool]:
    """(referencia, nome_bate) de uma oferta dentro das tabelas da colecao."""
    number = normalize_card_number(offer.card_number)
    offer_base, offer_quals = split_name(offer.card_name)
    keys = {_name_key(offer_base), _name_key(" ".join([offer_base, *offer_quals]))}
    pool = [p for p in products if p.number == number] if number else products
    same = [p for p in pool if p.keys & keys]
    notes: list[str] = []
    name_ok = bool(same)
    if not same:
        names = {_name_key(p.base) for p in pool}
        if not number or len(names) != 1:
            return None, False
        same = pool
        notes.append(f"nome diferente no TCGplayer: {pool[0].base}")
    words, text, said = _offer_label(offer)
    special = words - _FINISH_WORDS
    named = special - {"nonholo"}         # "Staff Non-Foil": Staff acha o produto; Non-Foil, o acabamento
    if named and not any("nonholo" in w and named <= w for w in (p.version_words(text) for p in same)):
        special = named
    # Oferta comum nunca vale o preco de Master Ball, carimbada etc.; nem uma versao
    # especial o preco de outra ("Prerelease" x "Prerelease Staff").
    plain = [p for p in same if not p.is_other_version(text, special)]
    # versoes que o rotulo descreve; a de nome exato ganha
    labeled = [p for p in plain if special and special <= p.version_words(text)]
    # tiragem e acabamento ditos desempatam antes do nome exato ("Staff" x "Staff (1st Edition)")
    run = words & {"1st", "reverse"}
    exact = [p for p in plain if run and p.version_words(text) - {"foil", "holo"} == special | run]
    labeled = (exact if special else []) or [p for p in labeled if p.version_words(text) == special] or labeled
    if not plain:
        return None, name_ok
    if not number and len({p.number for p in same}) > 1:
        priced = [p for p in labeled or plain if p.cheapest()]
        if not priced:
            return None, True
        same = plain = labeled = [min(priced, key=Product.cheapest)]
        notes.append("oferta sem número: usei a versão mais barata")

    standard = [p for p in same if not p.version_words(text)]
    versioned = False
    chosen: list[Product]
    if special:
        chosen = labeled
        versioned = len(chosen) == 1
        if not versioned:
            notes.append(f"rótulo da Liga não reconhecido ({said}); "
                         "usei a versão mais barata")
            chosen = plain
        elif chosen[0].version_words(text) - _FINISH_WORDS != special:   # "Cosmos Holo" = "Cosmos Holo"
            notes.append(f"a oferta diz {said}, mas a versão na tabela é "
                         + " ".join(chosen[0].qualifiers))
    else:
        chosen = exact or standard or plain
    if len(chosen) == 1:
        product = chosen[0]
        if product in exact and any(p not in exact and p.version_words(text) - {"foil", "holo"} == special
                                    and any(all(r in s.lower() for r in run) for s in p.prices) for p in plain):
            notes.append(f"dois produtos do TCGplayer servem para {said}")
        finish, price, note = _pick_finish(product, words, versioned)
        if note:
            notes.append(note)
    else:
        priced = [p for p in chosen if p.cheapest()]
        if not priced:
            return None, name_ok
        product = min(priced, key=Product.cheapest)
        price = product.cheapest()
        finish = next(s for s, v in product.prices.items() if v == price)
        if not notes:
            notes.append("mais de uma versão com o mesmo número; usei a mais barata")
    if not price:
        return None, name_ok
    told = finish_words(" ".join(offer_quals)) - _FINISH_WORDS
    # qualificador de um lado so: outra impressao, a menos que faca parte do nome
    full_number = bool(number) and product.number == number
    unique = full_number and sum(p.number == number for p in products) == 1
    mine, theirs = version_leftover(f"{offer.card_name} {_label_text(offer.finish)}", f"{product.name} {finish}",
                                    offer.set_name, (offer.card_number, number, product.number), full_number, unique)
    only_ref = set(theirs) | (product.version_words(text) & odd_words(product.name, product.number) - words)
    only_offer = set(mine) | (odd_words(offer.card_name, product.number) - _FINISH_WORDS
                              - finish_words(f"{product.name} {finish}"))
    if _finish_clash(product.name, f"{offer.card_name} {offer.finish} {finish}"):
        notes.append("o nome do produto diz um acabamento e a oferta diz outro")
    elif _finish_clash(f"{offer.card_name} {offer.finish}", finish):   # "Normal" com preco so de Holofoil
        notes.append(f"a oferta diz {said or offer.finish or offer.card_name}, mas o preço é da versão {finish}")
    if (not special and product.version_words(text)
            and told - finish_words(" ".join(product.qualifiers))):
        notes.append(f"a oferta diz ({' '.join(offer_quals)}), mas a versão na tabela é "
                     + " ".join(product.qualifiers))
    elif not special and only_ref:
        notes.append("a versão na tabela é " + (" ".join(product.qualifiers) or product.name) + ", e a oferta não diz")
    elif only_offer:
        notes.append(f"a oferta diz {said or ' '.join(offer_quals) or offer.card_name}, e a versão na tabela não")
    elif theirs:
        notes.append(f"a versão na tabela é {product.name}, e a oferta não diz")
    if _says_mirror(offer.card_name, offer.finish) or _says_mirror(product.name):
        notes.append("Mirror não diz qual é a versão")
    if _vague(offer.card_name, offer.finish):
        notes.append(f"a oferta diz {said or offer.card_name}, e isso não diz qual é a versão")
    if _vague(product.name, ""):
        notes.append("a versão na tabela é " + " ".join(product.qualifiers) + ", e isso não diz qual é")

    run = (product.version_words(text) & {"1st", "reverse"}) - words
    if special and run:
        notes.append("a versão na tabela é " + " ".join(product.qualifiers) + f", e a oferta não diz {' '.join(sorted(run))}")

    many, reason = many_finishes(words, product.prices, versioned or bool(odd_words(product.name, product.number)))
    if many:
        reason = "" if notes else reason
        notes.append(many)

    if any(not s.strip() for s in product.prices):
        notes.append("a tabela não diz de qual acabamento é o preço")

    # Trava contra referencia inflada: compara com TODAS as versoes da carta.
    relatives = [p for p in pool if p not in same and p.number == product.number and _same_card(product.name, p.name)]
    floor = min((p.cheapest() for p in [*same, *relatives] if p.cheapest()), default=price)
    label = " · ".join([*(product.qualifiers if product.version_words(text) else ()),
                        *([finish] if finish else [])])
    # outra versao da carta com algum preco faltando: nao da p/ saber se a escolhida e a mais cara
    gap = any(p is not product and (not p.prices or None in p.prices.values()) for p in [*same, *relatives])
    unpriced = gap or _rival_without_price(words, product)
    mismatch = not _finish_matches(words, finish, versioned) or (      # versao sem acabamento no rotulo pode ser a Holofoil
        versioned and "reverse" in finish.lower() and not words & {"reverse", "foil", "holo"} and len(product.prices) > 1)
    pricier = price > floor + 0.005 and not (notes or unpriced or mismatch)
    if price > floor + 0.005:
        notes.append(f"preço da versão {label}; a mais barata vale US${floor:,.2f}, "
                     "confira o acabamento na oferta")
    elif gap and not product.version_words(text):
        notes.append("existe versão especial sem preço para comparar")
    elif unpriced:
        notes.append(f"preço da versão {label}; outra versão está sem preço hoje, "
                     "confira o acabamento na oferta")
    elif mismatch:
        notes.append((f"a oferta diz {said}" if said else "a oferta está sem rótulo de acabamento")
                     + f", mas o preço é da versão {label}")
    ref = TCGReference(card_name=product.base, set_name=offer.set_name, price_usd=price,
                       url=product.url, card_number=offer.card_number or product.number,
                       variant=label, source="tcgcsv")
    return Resolved(ref, REVIEW_SCORE if notes else 1.0, "; ".join(notes), pricier, reason), name_ok


def resolve_offers(offers: list[LigaOffer], source: TcgCsv | None = None) -> Resolution:
    source = source or TcgCsv()
    out = Resolution()
    by_set: dict[str, list[int]] = {}
    for i, offer in enumerate(offers):
        by_set.setdefault(offer.set_name, []).append(i)

    not_loaded: list[str] = []
    for set_name, indexes in by_set.items():
        try:
            products = [p for gid in group_ids_for(set_name, source)
                        for p in source.products(gid)]
        except TcgCsvError as exc:
            logger.warning("Precos do TCGplayer (tcgcsv) nao carregaram p/ %s: %s",
                           set_name, exc)
            products = []
        if not products:
            not_loaded.append(set_name)
            out.leftover += indexes
            continue
        found = {i: resolve_card(offers[i], products) for i in indexes}
        numbered = [i for i in indexes if offers[i].card_number]
        wrong = [i for i in numbered if not found[i][1]]
        swapped = (len(numbered) >= SWAPPED_SET_MIN_OFFERS
                   and len(wrong) * 2 > len(numbered))
        if swapped:
            out.notes.append(
                f"{set_name}: {len(wrong)} de {len(numbered)} cartas têm nome diferente "
                "do TCGplayer. O código da Liga pode ser de outra coleção; essas cartas "
                "ficaram sem preço.")
        for i in indexes:
            resolved, name_ok = found[i]
            out.by_offer[i] = None if swapped and not name_ok else resolved
    if not_loaded:
        out.notes.append("Tabela de preços por versão não carregou para: "
                         + ", ".join(not_loaded) + ". Usei a fonte reserva, que compara "
                         "sempre com a versão mais barata.")
    try:
        fresh = new_groups(source.groups())
    except TcgCsvError as exc:
        logger.warning("Lista de colecoes do TCGplayer nao carregou: %s", exc)
        out.notes.append("Não deu para conferir se há coleção nova no TCGplayer.")
    else:
        if fresh:
            shown = ", ".join(fresh[:8]) + (f" e mais {len(fresh) - 8}" if len(fresh) > 8 else "")
            out.notes.append(f"COLEÇÃO NOVA no TCGplayer, fora da lista do scanner: {shown}.")
    out.leftover.sort()
    if out.by_offer:
        out.prices_date = source.prices_date()
    return out
