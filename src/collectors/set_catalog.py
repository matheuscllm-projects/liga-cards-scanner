"""Colecoes que o scanner conhece: codigo da Liga, nome em ingles e tabela(s)
de preco do TCGplayer.

- ``code``: codigo ``ed=`` da pagina de edicoes da Liga. Os 27 primeiros (e CRI)
  foram vistos ao vivo. Os demais sao os codigos OFICIAIS da carta, o mesmo
  esquema que a Liga usa nesses 27; se um deles nao existir la, o set e pulado
  com aviso, e se for de outra colecao os nomes nao batem e nada sai como
  "match exato" (ver tcgcsv.resolve_offers). ``None`` = codigo desconhecido: o
  coletor procura a colecao pelo nome na pagina da Liga.
- ``name``: nome na pokemontcg.io (fonte reserva).
- ``groups``: ids do TCGplayer, tirados da lista real (data/tcgplayer_sets.json);
  o 2o e a galeria/subcolecao, que la e um set a parte.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / "data" / "tcgplayer_sets.json"


@dataclass(frozen=True)
class SetInfo:
    code: str | None
    name: str
    groups: tuple[int, ...]
    aliases: tuple[str, ...] = ()   # nome em portugues, p/ achar na pagina da Liga
    seen_live: bool = False         # codigo confirmado na Liga


def _live(code, name, *groups):
    return SetInfo(code, name, groups, seen_live=True)


def _official(code, name, *groups, aliases=()):
    return SetInfo(code, name, groups, tuple(aliases))


CATALOG: tuple[SetInfo, ...] = (
    # Mega Evolution
    _official(None, "30th Celebration", 24722),
    _official(None, "Pitch Black", 24688, aliases=["Escuridão Absoluta"]),
    _live("CRI", "Chaos Rising", 24655),
    _official("POR", "Perfect Order", 24587, aliases=["Equilíbrio Perfeito"]),
    _official("ASC", "Ascended Heroes", 24541, aliases=["Heróis Excelsos"]),
    _official("PFL", "Phantasmal Flames", 24448, aliases=["Fogo Fantasmagórico"]),
    _official("MEG", "Mega Evolution", 24380),
    # Scarlet & Violet
    _official("BLK", "Black Bolt", 24325),
    _official("WHT", "White Flare", 24326),
    _live("DRI", "Destined Rivals", 24269),
    _live("JTG", "Journey Together", 24073),
    _live("PRE", "Prismatic Evolutions", 23821),
    _live("SSP", "Surging Sparks", 23651),
    _live("SCR", "Stellar Crown", 23537),
    _live("SFA", "Shrouded Fable", 23529),
    _live("TWM", "Twilight Masquerade", 23473),
    _live("TEF", "Temporal Forces", 23381),
    _live("PAF", "Paldean Fates", 23353),
    _live("PAR", "Paradox Rift", 23286),
    _live("MEW", "151", 23237),
    _live("OBF", "Obsidian Flames", 23228),
    _live("PAL", "Paldea Evolved", 23120),
    _live("SV1", "Scarlet & Violet", 22873),   # na Liga e SV1, nao o oficial SVI
    # Sword & Shield
    _live("CRZ", "Crown Zenith", 17688, 17689),
    _live("SIT", "Silver Tempest", 3170, 17674),
    _live("LOR", "Lost Origin", 3118, 3172),
    _live("PGO", "Pokémon GO", 3064),
    _live("ASR", "Astral Radiance", 3040, 3068),
    _live("BRS", "Brilliant Stars", 2948, 3020),
    _live("FST", "Fusion Strike", 2906),
    _live("CEL", "Celebrations", 2867, 2931),
    _live("EVS", "Evolving Skies", 2848),
    _live("CRE", "Chilling Reign", 2807),
    _live("BST", "Battle Styles", 2765),
    _live("SHF", "Shining Fates", 2754, 2781),
    _live("VIV", "Vivid Voltage", 2701),
    _official("CPA", "Champion's Path", 2685),
    _official("DAA", "Darkness Ablaze", 2675),
    _official("RCL", "Rebel Clash", 2626),
    _official("SSH", "Sword & Shield", 2585),
    # Sun & Moon
    _official("CEC", "Cosmic Eclipse", 2534),
    _official("HIF", "Hidden Fates", 2480, 2594),
    _official("UNM", "Unified Minds", 2464),
    _official("UNB", "Unbroken Bonds", 2420),
    _official("DET", "Detective Pikachu", 2409),
    _official("TEU", "Team Up", 2377),
    _official("LOT", "Lost Thunder", 2328),
    _official("DRM", "Dragon Majesty", 2295),
    _official("CES", "Celestial Storm", 2278),
    _official("FLI", "Forbidden Light", 2209),
    _official("UPR", "Ultra Prism", 2178),
    _official("CIN", "Crimson Invasion", 2071),
    _official("SLG", "Shining Legends", 2054),
    _official("BUS", "Burning Shadows", 1957),
    _official("GRI", "Guardians Rising", 1919),
    _official("SUM", "Sun & Moon", 1863),
    # XY
    _official("EVO", "Evolutions", 1842),
    _official("STS", "Steam Siege", 1815),
    _official("FCO", "Fates Collide", 1780),
    _official("GEN", "Generations", 1728, 1729),
    _official("BKP", "BREAKpoint", 1701),
    _official("BKT", "BREAKthrough", 1661),
    _official("AOR", "Ancient Origins", 1576),
    _official("ROS", "Roaring Skies", 1534),
    _official("DCR", "Double Crisis", 1525),
    _official("PRC", "Primal Clash", 1509),
    _official("PHF", "Phantom Forces", 1494),
    _official("FFI", "Furious Fists", 1481),
    _official("FLF", "Flashfire", 1464),
    _official("XY", "XY", 1387),
    # Black & White
    _official("LTR", "Legendary Treasures", 1409, 1465),
    _official("PLB", "Plasma Blast", 1370),
    _official("PLF", "Plasma Freeze", 1382),
    _official("PLS", "Plasma Storm", 1413),
    _official("BCR", "Boundaries Crossed", 1408),
    _official("DRV", "Dragon Vault", 1426),
    _official("DRX", "Dragons Exalted", 1394),
    _official("DEX", "Dark Explorers", 1386),
    _official("NXD", "Next Destinies", 1412),
    _official("NVI", "Noble Victories", 1385),
    _official("EPO", "Emerging Powers", 1424),
    _official("BLW", "Black & White", 1400),
    # HeartGold & SoulSilver, Platinum, Diamond & Pearl
    _official("CL", "Call of Legends", 1415),
    _official("TM", "HS—Triumphant", 1381),
    _official("UD", "HS—Undaunted", 1403),
    _official("UL", "HS—Unleashed", 1399),
    _official("HS", "HeartGold & SoulSilver", 1402),
    _official("AR", "Arceus", 1391),
    _official("SV", "Supreme Victors", 1384),
    _official("RR", "Rising Rivals", 1367),
    _official("PL", "Platinum", 1406),
    _official("SF", "Stormfront", 1369),
    _official("LA", "Legends Awakened", 1417),
    _official("MD", "Majestic Dawn", 1390),
    _official("GE", "Great Encounters", 1405),
    _official("SW", "Secret Wonders", 1380),
    _official("MT", "Mysterious Treasures", 1368),
    _official("DP", "Diamond & Pearl", 1430),
    # EX
    _official("PK", "Power Keepers", 1383),
    _official("DF", "Dragon Frontiers", 1411),
    _official("CG", "Crystal Guardians", 1395),
    _official("HP", "Holon Phantoms", 1379),
    _official("LM", "Legend Maker", 1378),
    _official("DS", "Delta Species", 1429),
    _official("UF", "Unseen Forces", 1398),
    _official("EM", "Emerald", 1410),
    _official("DX", "Deoxys", 1404),
    _official("TRR", "Team Rocket Returns", 1428),
    _official("RG", "FireRed & LeafGreen", 1419),
    _official("HL", "Hidden Legends", 1416),
    _official("MA", "Team Magma vs Team Aqua", 1377),
    _official("DR", "Dragon", 1376),
    _official("SS", "Sandstorm", 1392),
    _official("RS", "Ruby & Sapphire", 1393),
    # WotC
    _official("SK", "Skyridge", 1372),
    _official("AQ", "Aquapolis", 1397),
    _official("EX", "Expedition Base Set", 1375),
    _official("LC", "Legendary Collection", 1374),
    _official("N4", "Neo Destiny", 1444),
    _official("N3", "Neo Revelation", 1389),
    _official("N2", "Neo Discovery", 1434),
    _official("N1", "Neo Genesis", 1396),
    _official("G2", "Gym Challenge", 1440),
    _official("G1", "Gym Heroes", 1441),
    _official("TR", "Team Rocket", 1373),
    _official("B2", "Base Set 2", 605),
    _official("FO", "Fossil", 630),
    _official("JU", "Jungle", 635),
    _official("BS", "Base", 604, aliases=["Base Set"]),
)

BY_CODE = {s.code: s for s in CATALOG if s.code}


def snapshot_groups() -> list[tuple[int, str, str]]:
    """Todas as colecoes do TCGplayer conhecidas quando a lista foi revista."""
    return [tuple(r) for r in json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))]


def find_by_name(name: str) -> SetInfo | None:
    from src.matching.normalization import normalize_set_name
    want = normalize_set_name(name)
    return next((s for s in CATALOG
                 if want in {normalize_set_name(n) for n in (s.name, *s.aliases)}), None)
