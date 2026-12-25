<!-- FLEET:ESTILO-RESPOSTA v2 (2026-11-27) — cópia-mestra: scanners-commons/08-ESTILO-RESPOSTA.md. Editar LÁ e replicar; não divergir nesta cópia. -->
> **Estilo de resposta obrigatório (operador, 2026-09-14): CONCISO — teto de 200 palavras.**
> Toda resposta no chat, nesta ordem: **1) Objetivo** — 1 linha do que foi pedido · **2) O que foi feito** — bullets curtos, cada um com o *porquê* da decisão · **3) Dependências/pendências** — o que falta, o que bloqueia, de quem depende (`nenhuma` quando não houver).
> O teto conta **só prosa**. **Fora do teto** (nunca resumir, cortar nem "amostrar" pra caber): a tabela de entrega gerada pela ferramenta do repo (colada VERBATIM), blocos de comando/código, saída de teste colada como prova e artefato canônico do repo (brief, relatório, análise).
> Sem preâmbulo, sem repetir o pedido, sem recapitular o que já foi dito. Não cabe em 200 palavras? Entregue o essencial dentro do teto e ofereça o detalhe ("quer o detalhe de X?") — nunca estoure em silêncio.
> **Entendi antes de executar (v2):** pedido longo (mais de 3 frases), brain dump ou várias tarefas misturadas → antes de executar, devolva em até 3 linhas `Entendi: …` e espere o ok. Pedido curto e claro vai direto. Sem o operador presente (rotina, thread autônoma): escreva o `Entendi` no topo e siga na leitura mais provável.

> **Regra vigente de entrega:** [DELIVERY_CHAT.md](DELIVERY_CHAT.md). Resultados somente no chat, referência clicável e coleta nova por solicitação; substitui orientações antigas de entrega via GitHub ou preços reutilizados.

# CLAUDE.md — liga-cards-scanner

Scanner de **arbitragem de cards Pokémon (singles)**: compara o preço de oferta
na **Liga Pokémon** (marketplace BR, em R$) com o preço de referência do
**TCGplayer** (USD, tabela pública tcgcsv.com, na versão certa da carta) e lista os cards com margem
bruta ≥ 30% e preço ≥ R$50. Orientação para qualquer sessão Claude Code
(local ou nuvem) que trabalhe neste repositório.

> 🔄 **Retomando uma conversa?** As notas de handoff/sessão são mantidas
> **localmente** (fora do repositório, por higiene de release público). Este
> `CLAUDE.md` é o manual técnico canônico do repo.

> 🗂️ **Nomes:** o repo no GitHub chama-se **`liga-cards-scanner`**
> (org `matheuscllm-lgtm`); a pasta local no **PC do operador** é
> **`C:\Users\mathe\tcg\liga-pokemon-scanner`**. É o mesmo projeto.

## Sobre a Eli

Preferências de interação da operadora (destino do balde 1 do `/reflect`; uma
linha por preferência, no imperativo, com data/fonte). Regra de negócio NÃO
fica aqui — vai em `## Decisões`.

- **Resposta concisa, com o porquê de cada decisão e exemplo prático/real** —
  não narrar opções que não vai seguir. (preferência declarada no perfil,
  2026-09-12)
- **Pendência vai pra lista "Pendências vivas" deste `CLAUDE.md`**, não pra
  issue — o repo tem issues DESABILITADAS (a API responde 410). (pedido de
  2026-09-12)

## 🛰️ Convenções da frota (cross-scanner)

> **Manual completo** (repo público): https://github.com/matheus-tcg/scanners-commons — erros comuns, referências de preço, chaves, GitHub Actions e modelo de entrega de TODOS os scanners. Cópia-mestra local (PC do operador): `C:\Users\mathe\tcg\scanners-commons\`.

Invariantes que valem para TODOS os scanners:

- **Margem BRUTA SOBRE A VENDA, mínimo 30%** — `(ref − compra)/ref`, sem nenhuma taxa embutida (frete, cartão, IOF — o operador calcula por fora).
- **Piso de relevância R$50 (~US$10) — SÓ para cartas avulsas (singles).** Produtos SELADOS não têm piso (decisão do operador, 2026-06-27); lá o único critério é a margem ≥30%.
- **Só Near Mint** — condição por match EXATO `== "NM"`, nunca substring (já vazou SP).
- **Nunca inventar preço** — fonte falhou → marca fallback/erro e segue; jamais fabrica número.
- **Nunca recomendar compra** — o scanner reporta margem, flags e fontes; a decisão de capital é do operador.
- **Entrega = tabela markdown no chat** (nunca XLSX/CSV por padrão), gerada pela ferramenta do repo — nunca montada à mão —, mostrando TODAS as linhas (aprovadas + rejeitadas). Coluna `Carta` = nome + número; coluna `Links` combinada = `[oferta](url) · [TCG/referência](url)`.
- ⚠️ **Convenção de threshold:** percentual inteiro (`30`) = MYP, Liga, eBay; fração (`0.30`) = CardTrader, Selados (COMC também é inteiro).

Erros recorrentes (3 famílias — detalhe no manual):

1. **Segredo/ambiente:** BOM/zero-width numa chave → crash latin-1 no header → scan "verde mas vazio". Setar sem BOM (`printf '%s' 'KEY' | gh secret set`) **e** sanitizar ao ler no código (`.strip()` NÃO tira BOM).
2. **Git:** branch ou `main` local defasado por squash-merge PARECE pendência. O teste real de "já mergeado" é `git diff --stat origin/main <branch>` estar vazio (não `git merge-base`).
3. **Honestidade de preço:** inflação de referência, fallback tratado como real, NM frouxo → sempre validar versão/condição e rotular fallback.

**Este scanner:** referência de preço = TCGplayer pela tabela diária gratuita **tcgcsv.com**, na versão da carta (`LIGA_TCG_SOURCE=tcgplayer`; ver § Referência na versão certa); **pokemontcg.io** é a reserva por coleção (**usa `POKEMONTCG_API_KEY` quando presente**; menor `market` entre as variantes; cache 24h em disco); chaves = `POKEMONTCG_API_KEY` (CI mock/offline; coleta ao vivo é local, navegador headful).

## Propósito do repositório

Compara o preço de oferta na Liga Pokémon (BR, R$) com o preço de referência do
TCGplayer (USD, tcgcsv.com), converte tudo para BRL e lista os cards
aprovados ordenados por maior margem:

```
Margem venda % = ((TCG_BRL − Liga_BRL) / TCG_BRL) × 100   (BRUTA, sobre a venda, sem taxas)
ROI aquisição % = ((TCG_BRL − Liga_BRL) / Liga_BRL) × 100   (só informativo: nunca filtra, classifica nem ordena)
Aprovado  ⇔  match exato  E  preço_liga ≥ R$50  E  margem ≥ 30%
```

> **Margem é BRUTA e sobre a VENDA** (decisão do dono, 2026-11-24; corte 30 inalterado, agora sobre a venda; compra ou ref ≤ 0 → `None`): só a diferença de preço entre os dois produtos. O scanner
> NÃO embute frete, taxa de cartão, IOF nem qualquer outra taxa — o operador
> calcula isso por fora, manualmente. O piso de R$50 é filtro de relevância
> (não é taxa). Regra cross-scanner do operador (2026-06-06): 30% bruta, todos
> os scanners de TCG. Os limiares moram em `src/pricing/margin.py`
> (`MIN_MARGIN=30%`, `MIN_PRICE=R$50`).

## Como rodar

```bash
pip install -r requirements.txt
python -m pytest -q       # suíte de testes (1061 testes verificados em 2026-12-25)
python src/main.py        # roda o scanner (default: tudo mock, sem internet)
                          # -> reports/report_<timestamp>.{json,csv,xlsx}

# SCAN AO VIVO (coleta o site de verdade + relatório completo, um comando):
python src/collect_liga_live.py --sets PRE          # 1 set
python src/collect_liga_live.py --sets PRE SSP JTG  # vários sets
python src/collect_liga_live.py --sets PRE --resume # retoma scan que caiu
```

Flags do `collect_liga_live.py` (verificadas no argparse):

- `--sets` (obrigatória) — códigos de set (ex.: `PRE SSP`; lista em
  `src/collectors/set_catalog.py`) ou o nome em inglês entre aspas (`"Pitch Black"`);
  aceita também `CODIGO=Nome Em Ingles` para set fora da lista.
- `--resume` — retoma a coleta EM ANDAMENTO (`data/liga_live_state.json`): tenta de
  novo as cartas não lidas e as lidas há mais de 12h; checkpoint de outro piso ou de
  coleta já terminada recomeça do zero (nunca preço velho como atual).
- `--max-cards N` — limita às N primeiras cartas de cada set (smoke/teste).
- `--min-price` — piso em R$ do pré-filtro da listagem (default `50.0`).
- `--headless` — Chrome invisível (AVISO: o Cloudflare costuma barrar headless;
  o padrão headful é o que funciona).
- `--csv PATH` — onde salvar o CSV de ofertas (default `data/liga_offers.csv`).
- `--state PATH` — arquivo da retomada (default `data/liga_live_state.json`). Com `--csv` e
  `--state` numa pasta própria, uma coleta de teste não mexe na retomada nem na planilha da anterior.
- `--no-report` — só coleta e salva o CSV; não roda o relatório TCG no final.

Windows (PC do operador): `01_setup.ps1` → `02_scan_liga.ps1` → `03_scan_real.ps1`
(ver `INSTALL_WINDOWS.md`; existem também os equivalentes `.bat`). Nos comandos
Python do Windows use `.venv\Scripts\python.exe`.

> 🎯 **Skill `scan-liga`** (`.claude/skills/scan-liga/SKILL.md`): fixa o
> procedimento único de scan + a entrega obrigatória no formato padrão MYP +
> a regra do piso (R$50 só para cartas; selados sem piso — ver seção 📤).
> **Todo scan/entrega da Liga passa por ele.** Há também o comando `/auto`
> (`.claude/commands/auto.md`), o modo autônomo padrão da frota.

## 📤 Entrega de resultados — tabela markdown no chat, NUNCA arquivo (MANDATÓRIO)

**Regra dura (operador, 2026-06-06). Vale para TODOS os scanners (CardTrader / MYP / Liga / sealed / PSA).**

O resultado de um scan é entregue ao operador **como tabela markdown no chat do
Claude Code** — no **terminal ou no app**. **NÃO** entregar como arquivo
`.xlsx`/`.csv` para download por padrão.

### A entrega é SEMPRE gerada pela ferramenta do repo — nunca montada à mão

A tabela de entrega é produzida por **`src/reporting/markdown.py`
(`build_markdown`)**, que o `src/main.py` imprime automaticamente no fim de
todo scan. **NÃO** transcrever números do CSV/JSON/XLSX para uma tabela escrita
na mão — isso introduz erro e perde colunas. Sempre rode o pipeline e copie a
tabela que ele imprime:

```bash
# scan ao vivo (coleta + relatório + imprime a tabela markdown):
python src/collect_liga_live.py --sets PRE

# a partir de um CSV de ofertas já coletado (imprime a mesma tabela):
LIGA_OFFERS_SOURCE=csv LIGA_TCG_SOURCE=tcgplayer python src/main.py
```

(`python src/main.py` em modo mock também imprime a tabela.)

### Formato canônico da tabela (o que `build_markdown` emite) — padrão MYP

Desde 2026-07-02 a entrega é o **formato padrão da frota** (espelho do
`myp_summary.py` do repo `myp-arbitrage-scanner`), em **3 buckets**:

1. **🟢 Aprovados (match exato)** — margem em **negrito**:
   `| # | Margem venda % | ROI aquisição % | Liga R$ | TCG US$ | Dif | Carta | Set | Raridade | Cond | Qtd | Links |`
2. **❌ Reprovados (margem < 30% ou preço < R$50)** — mesmas colunas + `Match`; garante o invariante da frota de mostrar **TODAS** as linhas comparadas (não amostra curada).
3. **⚠️ A conferir (fora do cálculo de arbitragem)** — `match_score` < 1: status `review`, margem, ROI e Dif em `—`, fora do ranking e dos totais; os dois preços, os dois links e o motivo ficam (`review_reason`: só mais cara que outra versão da carta; "Foil" ou sem rótulo com mais de um acabamento possível; carta, versão ou acabamento incerto; leitura incompleta), com a conta por motivo no topo da lista. Regra do dono (24/12/2026): "Na dúvida, excluir a oferta do cálculo de arbitragem." No XLSX, aba própria.
4. **❔ Sem preço de referência** (no fim da tabela, só quando houver) — oferta real sem margem calculável: `n/d`, nunca zero.

- **Carta** = nome **+ número**, SEM `#` (ex. `Umbreon ex 161`, estilo MYP). O número vem de `Comparison.card_number`; sem número, só o nome; não duplica se já está no nome.
- **Dif** = lucro bruto em R$ (`TCG R$ − Liga R$`).
- **Raridade** / **Qtd** = `—` (a Liga não expõe raridade nem estoque por oferta); **Cond** = `NM` (invariante NM-only).
- **Links** = `[oferta](url) · [TCG](url)` — **clicáveis e verificáveis**, SEMPRE os dois lados quando existirem (a oferta na Liga e a referência de preço no TCGplayer). Nunca inventar URL.
- Formatação: `R$800,00` / `US$300.00` / `95.0%`; `—` para valor ausente. ⚠️ **Gotcha do `fmt_pct`:** a margem e o ROI da Liga já são percentuais — o `fmt_pct` local NÃO multiplica por 100 (diferente do MYP, onde a margem é fração).
- Colunas `Status`/`Nota` NÃO existem (saíram em 2026-07-02 — o bucket codifica o status).
- O procedimento completo de scan + entrega está fixado no skill **`.claude/skills/scan-liga/SKILL.md`**.

### Piso de preço — SÓ para cartas

O piso de **R$50** (`MIN_PRICE_BRL` em `src/pricing/margin.py`) é filtro de
relevância que vale **apenas para cartas avulsas**. **Produtos selados (ETB,
booster box, bundle, tin etc.) NÃO têm piso de preço** — regra do operador
(2026-07-02). Selados nem são escopo deste scanner (a Liga aqui é
singles-only); eles moram no repo `sealed-scanner`. Se um dia este scanner
cobrir selados, o piso NÃO se aplica a eles.

### Arquivo só sob pedido explícito

- O scanner **pode escrever** `reports/report_*.{json,csv,xlsx}` como subproduto local (gitignorado/efêmero) — tudo bem. O ponto é a **ENTREGA**: ela é a tabela markdown no chat, não um anexo.
- Gerar/anexar arquivo (`SendUserFile`) **só quando o operador pedir explicitamente** (ex.: "me manda o XLSX pra importar em lote"). Sem pedido = sem arquivo.

## Coletor ao vivo (src/collectors/liga_live.py)

A Liga bloqueia clientes não-browser (403/Cloudflare). O coletor ao vivo
usa **patchright + Google Chrome HEADFUL** (janela visível — headless é
barrado pelo Cloudflare). Pontos-chave:

- **Perfil próprio e isolado**: `~/.pw_profile_liga_singles` — não briga
  com o Chrome do dia a dia nem com outros scanners headful (COMC, sealed).
- **NM-only é invariante dura**: condição lida da célula dedicada
  (`div.quality` com classe `quality_nm`) com match EXATO `== "NM"`.
  NUNCA substring na linha (já vazou SP no passado).
- **EN estrito**: `div.lang img[title] == "Inglês"` — combo "Português /
  Inglês" NÃO conta.
- **Filtro "Inglês" é OBRIGATÓRIO** (armadilha nº 1, descoberta no smoke
  2026-06-10): a página da carta só carrega ~16 vendedores no load
  inicial, ordenados por preço — em carta dominada por PT, NENHUM EN
  aparece. O coletor clica o checkbox `input#field_5_1` pra o site
  carregar as ofertas EN via AJAX.
- **Preço anti-scraping** (armadilha nº 2): as linhas carregadas via AJAX
  NÃO têm o preço como texto — cada dígito é um `<div>` com classe
  ofuscada apontando pra um sprite JPG. O coletor decodifica por template
  matching (pillow+numpy, templates em `data/liga_digit_templates/`,
  herdados do scanner de selados; ground truth validado por screenshot).
  Se um dígito não decodificar, a carta é pulada com aviso
  (`preco_nao_decodificado`) — preço NUNCA é inventado.
- **URL de listagem exige `edid`** (armadilha nº 3, fix #39): a Liga mudou o
  roteamento (2026-06) e a URL de listagem passou a **exigir o `edid` numérico**
  além do código do set — a URL antiga (`?view=cards/search&card=ed=CODE`) cai
  na home SEM cartas. O coletor extrai o mapa `{CODIGO: edid}` da página de
  edições e monta a URL com os dois (`edid` + `ed` no mesmo parâmetro `card=`).
- **"Extra: Foil" NÃO exclui**: em carta chase (SIR/secret) todos os
  vendedores marcam Foil (a carta só existe em foil). O lado TCG já casa a
  versão certa (busca por número + prioridade holofoil).
- **Pré-filtro do piso**: a listagem mostra a faixa de preço de cada carta
  (`avgp-minprc`/`avgp-maxprc`); se o máximo < R$50 a página da carta nem
  é visitada.
- **Infinite scroll** (listagem e vendedores): rola até a contagem de
  elementos estabilizar por 3 rodadas. Se a lista de vendedores não estabiliza, a carta fica
  `lista_incompleta`: a oferta sai em "A conferir" e o `--resume` lê a carta de novo.
- **Recycle**: o Chrome é fechado/reaberto a cada ~40 páginas de carta
  (sessões longas degradam — lição do protótipo).
- **Checkpoint**: progresso em `data/liga_live_state.json`; `--resume`
  continua de onde parou.
- **Coletor honesto**: bloqueio/DOM mudado → salva HTML+screenshot em
  `data/debug/` e levanta `LigaBlockedError`/`LigaDomChangedError`.
  NUNCA inventa preço.

## Modos (variáveis de ambiente)

| Variável | Default | Valores |
|---|---|---|
| `LIGA_USD_BRL_RATE` | `5.20` | float / `auto` (cotação ao vivo AwesomeAPI, fallback 5.20) |
| `LIGA_OFFERS_SOURCE` | `mock` | `mock` / `csv` / `live` (coleta ao vivo) / `http` (stub) |
| `LIGA_OFFERS_CSV` | `data/liga_offers.csv` | path — header `card_name,set_name,price_brl,url[,condition,seller,card_number,finish,note]`; `note` = ressalva da coleta, leva a linha para "A conferir"; linha com `condition` explícita ≠ `NM` (match EXATO) é pulada com aviso (invariante NM-only; coluna ausente/vazia = NM) |
| `LIGA_SETS` | — | códigos de set p/ `live` via env (ex. `PRE,SSP`); a CLI `collect_liga_live.py` é o caminho preferido |
| `LIGA_LIVE_HEADLESS` | — | `1` = Chrome headless no modo `live` via env (mesmo aviso da flag `--headless`) |
| `LIGA_LIVE_RESUME` | — | `1` = retoma do checkpoint no modo `live` via env (equivale a `--resume`) |
| `LIGA_TCG_SOURCE` | `mock` | `mock` / `csv` / `tcgplayer` (tabela do dia, na versão certa; reserva pokemontcg.io) / `pokemontcg` (menor versão) / `api` (stub). O scan ao vivo já usa `tcgplayer` |
| `LIGA_TCG_CSV` | `data/tcgplayer_prices.csv` | path — header `card_name,set_name,market_price_usd[,url]`; não diz a versão, então tudo sai "A conferir" |
| `LIGA_POKEMONTCG_CACHE_DIR` | `data/cache/pokemontcg` | path / vazio (desabilita cache) |

Caminho de produção manual (você fornece só as ofertas; o preço TCG vem automático):

```bash
LIGA_OFFERS_SOURCE=csv LIGA_TCG_SOURCE=tcgplayer python src/main.py
```

O scanner integrado (repo `integrated-scanner`; pasta local no PC do operador
`C:\Users\mathe\tcg\integrated-scanner`) consome exatamente esse caminho: ele roda
`src/main.py` com `LIGA_OFFERS_SOURCE=csv` se existir `data/liga_offers.csv`
real — que é o arquivo que `collect_liga_live.py` gera. Fluxo: coletar ao vivo
aqui → integrado lê sozinho.

Os CSVs reais (`liga_offers.csv`, `tcgplayer_prices.csv`) estão no
`.gitignore`. Para os modos `csv`/`mock` há dados de exemplo versionados:
`data/liga_offers.example.csv`, `data/tcgplayer_prices.example.csv`,
`data/liga_offers_mock.json`, `data/tcgplayer_prices_mock.json`.

## Testes

```bash
python -m pytest -q    # pytest.ini na raiz (testpaths=tests, pythonpath=.)
```

1061 testes (contagem verificada por `pytest -q` em 2026-12-25 —
se divergir, o número real vence). Suíte offline: os testes exercitam
parsers/helpers puros; o browser é importado lazy e nunca é lançado.

**CI — UM workflow** (Python 3.11, dispara em push na `main` e em todo PR):

- `.github/workflows/ci.yml` ("CI"): `pytest -q` + smoke do scanner com dados
  mock (`python src/main.py` com `LIGA_USD_BRL_RATE=5.20`).
- (O antigo `tests.yml`, redundante, foi removido no PR #46, 2026-07-07.)

## 🧠 graphify — grafo de conhecimento do repo

Ferramenta de **desenvolvimento** (não entra no pipeline do scanner): transforma
o repo num grafo consultável — parsing AST determinístico, 100% local, sem vector
store e sem API key. Serve pra responder "quem chama o quê" sem varrer arquivo
por arquivo. Vale a pena aqui porque o fluxo é espalhado
(`liga_live` → `card_matcher` → `margin` → `markdown`) e a pergunta típica
("o que quebra se eu mexer em `Comparison`?") hoje custa vários greps.

**Instalação (uma vez por máquina):** o próprio pacote instala a skill em
`.claude/skills/graphify/`. Os arquivos da skill **não** são versionados aqui —
são ~50 KB de instruções de terceiro que envelhecem a cada release do graphify, e
`install --project` regenera em segundos. O pacote também **não** entra no
`requirements.txt`: regra do repo é não adicionar dependência sem uso real no
pipeline, e ele puxa ~25 parsers tree-sitter.

```bash
pip install graphifyy         # no PyPI o nome é graphifyy (o `graphify` está sendo reavido)
graphify install --project    # grava .claude/skills/graphify/ + hooks em .claude/settings.json
graphify --version            # confere (validado aqui na 0.9.58)
```

No Windows (PC do operador): instale fora do `.venv` **ou** garanta
`.venv\Scripts\` no PATH — o hook opcional abaixo chama `graphify` puro.

Uso:

```bash
/graphify .                                        # constrói o grafo -> graphify-out/
/graphify query "quem consome Comparison.card_number?"
/graphify path "fetch_offers" "build_markdown"     # caminho mais curto entre dois nós
/graphify . --update                               # reindexa só o que mudou
```

A saída (`graphify-out/graph.json`, `graph.html`, `GRAPH_REPORT.md`) é
**gitignorada**: é artefato de build e, por higiene de release público, um mapa
da arquitetura não deve ir pro repo público (mesma razão do README minimalista).

### Hooks "always-on" — por que ficam locais

`install --project` também grava um `PreToolUse` em `.claude/settings.json` que
empurra o agente pro grafo antes de cada grep/read. Esse arquivo **não** é
versionado de propósito: o hook roda um comando a **cada** tool call e, em
máquina sem `graphify` no PATH (sessão na nuvem, CI, clone novo), vira erro em
toda chamada. O guard falha aberto — sem `graphify-out/graph.json` ele não
imprime nada e sai 0 —, então o custo é só o processo por chamada.

`.claude/skills/graphify/` está no `.gitignore`; `.claude/settings.json` (onde os
hooks caem) **não** está — se rodar `install --project` e não quiser os hooks no
repo, deixe o arquivo sem commitar.

```bash
graphify uninstall    # remove skill + hooks de todas as plataformas detectadas
```

## Arquitetura

```
src/main.py              Pipeline: rate -> ofertas Liga -> refs TCG -> match -> reports (JSON+CSV+XLSX) -> resumo no stdout
src/collect_liga_live.py CLI do scan ao vivo: coleta -> data/liga_offers.csv -> relatório completo
src/collectors/
  liga_pokemon.py        fetch_offers(source) -> LigaOffer.  mock | csv | live | http(stub 403)
  liga_live.py           coletor AO VIVO (patchright + Chrome headful): parsers puros + sessão com recycle + checkpoint
  tcgplayer.py           fetch_reference_prices(source, queries) -> TCGReference.  mock | csv | pokemontcg | api(stub)
  tcgcsv.py              resolve_offers() — fonte `tcgplayer`: tabela diária do tcgcsv.com, preço da versão da oferta; new_groups() = alarme de coleção nova
  set_catalog.py         CATALOG: coleções (código da Liga, nome, tabelas do TCGplayer). `seen_live` = código já visto na Liga
  pokemontcg.py          fetch_price() — cliente pokemontcg.io: cache em disco 24h + retry backoff (1/2/4s); escolhe a variante de menor market price
src/matching/
  card_matcher.py        match_cards() -> Comparison.  exato por número -> exato (chave normalizada) -> fuzzy difflib (nome .7 / set .3, thr .82); ordena por margem. Comparison carrega card_number (p/ a coluna Carta) + match_score (fuzzy => "validar manualmente")
  normalization.py       lowercase, remove acento, aliases de set (obf -> obsidian flames...), VMAX/VSTAR/VUNION
src/pricing/
  currency.py            get_exchange_rate() (fixo / auto via AwesomeAPI); convert_usd_to_brl()
  margin.py              calculate_margin() (sobre a venda); calculate_roi() (informativo); is_approved().  MIN_MARGIN=30% (bruta sobre a venda, sem taxa), MIN_PRICE=R$50
src/reporting/
  markdown.py            build_markdown() — a ENTREGA canonica (tabela markdown formato MYP, 3 buckets, links clicaveis). main.py imprime isto no fim.
  xlsx.py                write_xlsx() — header colorido, formato moeda/%, tinta por status, hyperlinks, freeze panes, autofilter (subproduto local)
```

## Referência na versão certa da carta (`LIGA_TCG_SOURCE=tcgplayer`)

- **De onde vem:** `tcgcsv.com`, cópia diária e gratuita dos preços do TCGplayer. Só o
  preço de mercado (vendas) conta; sem ele, `n/d`. O topo da entrega diz o dia da tabela.
- **Como escolhe:** coleção + número + nome acham a carta; o campo "Extra" do vendedor
  (coluna `finish` do CSV) escolhe a versão. Sem "Extra" = versão comum. "Extra" que não
  dá para entender = a versão **mais barata**.
- **Trava:** versão mais cara que a mais barata da mesma carta vai sempre para "A conferir",
  com o motivo ao lado. O verde nunca depende só do rótulo.
  Também vai para "A conferir" quando o rótulo não combina com o preço achado ou outra
  versão ou acabamento possível está sem preço no dia.
- **Rótulo que não diz a versão** ("Pattern", "Padrão", "Edition" ou "Card" sozinhos, "Sombra" sem "Sem",
  "Mirror") ou que se contradiz ("Non-Foil Foil", "Normal Foil"): "A conferir", na tabela do dia e na
  reserva. Só "Sem Sombra" inteiro é Shadowless. Termo novo no código exige dizer o que ele significa em
  `tests/test_varredura_versoes.py` (`LIGA_VARREDURA=completa` cruza todos os pares com todas as tabelas).
- **Mais de um acabamento possível** vai para "A conferir", mesmo valendo o mais barato (dono, 24/12/2026):
  (A) "Foil" com Holofoil e Reverse na carta; (B) sem rótulo com Normal e Holofoil, ou Normal e Unlimited.
  Reverse e 1ª edição não contam no B, porque viriam ditas no rótulo; carta de um acabamento só segue limpa.
  Vale na tabela do dia e na reserva (`tcgcsv.many_finishes`).
- **Preço que não informa a versão** nunca confirma versão. A planilha (`LIGA_TCG_SOURCE=csv`) não tem essa
  coluna: tudo o que vier dela vai para "A conferir", até a oferta sem rótulo (Diretor, 24/12/2026). "Mirror" vai sempre, mesmo se a tabela disser Mirror.
- **Leitura com ressalva** (página incompleta ou sem o filtro de Inglês) vale para todas as ofertas daquela página: se uma leitura
  tem ressalva e outra não, a dúvida vence, e a oferta repetida sai uma vez só. Acabamento sem nome na tabela não confirma versão.
- **Palavra que sobra = conferir (r15, 25/12/2026):** oferta e produto são comparados pela função comum
  (`palavra_que_sobra.py`, igual em todos os scanners; não editar aqui). Arte ou raridade só no produto é neutra
  quando o número é único na coleção (número da oferta = número do produto; a Liga não dá o total); no anúncio,
  "Rare/Common/Uncommon" são neutras quando o número bate e as demais só com número único. Versões da mesma carta
  valem sem parênteses; ano de um lado só, sexo (Nidoran) e acabamento contraditório no nome vão a conferir.
  "Ghetsis" e outros desenhados só são neutros em Professor's Research e Boss's Orders.
- **Versão especial sem preço (r16, Diretor, 25/12/2026):** carta comum ao lado de outra versão dela com algum preço
  faltando no dia vai a conferir ("existe versão especial sem preço para comparar"), como em COMC e CardTrader.
  "Normal Forme" (Deoxys) é nome de carta, não acabamento; o rótulo "Normal" não aceita preço de Holofoil.
- **Checkpoint:** leva a regra de versão (`ScanState.RULE`); de outra regra não é retomado nem exportado, e fica
  guardado como `liga_live_state_anterior_*`. Mudou a regra de leitura ou versão: suba `RULE`.
- **Só a versão especial na tabela:** carta comum fica `n/d`; nunca recebe o preço de
  Master Ball, carimbada etc. Nem uma versão especial recebe o preço de outra
  ("Prerelease" x "Prerelease Staff").
- **Fonte reserva:** a variante do pokemontcg.io também é conferida; se não é a que a
  oferta diz, a linha vai para "A conferir".
- **Vendas não são checadas:** o topo da entrega diz "Preço de referência sem checagem de vendas recentes".
- **Uma linha por versão:** a oferta mais barata de cada versão da carta vira linha, e duas
  aprovadas nunca usam a mesma referência; oferta abaixo do piso não esconde a que passa dele;
  versão especial só entra a partir do piso.
- **Coleção trocada:** se a maioria dos nomes não bate com os números, essas cartas ficam
  sem preço e a entrega avisa.
- **Coleção nova:** a entrega avisa quando a Liga mostra edição mais nova que a mais
  recente da lista, ou quando o TCGplayer tem coleção fora de `data/tcgplayer_sets.json`.
  Para silenciar: incluir a coleção em `set_catalog.py` e em `data/tcgplayer_sets.json`.
- **Reserva:** coleção cuja tabela não carrega usa pokemontcg.io (menor versão), com aviso.

## Convenções e gotchas

- **Dependências (requirements.txt):** o pipeline de relatório usa `urllib`
  (stdlib) para HTTP + `openpyxl` para o XLSX; o coletor ao vivo trouxe
  `patchright` (Chrome real anti-detect), `beautifulsoup4` (parser HTML, com o
  `html.parser` da stdlib — **não** precisa de `lxml`) e `pillow`+`numpy`
  (template matching do preço). `requests` e `lxml` seguem fora — **não
  readicionar dependência sem uso real**.
- **Coletores nunca abortam o pipeline por dado ruim**: pulam a linha inválida com `logger.warning` e seguem.
- **`http` (Liga) e `api` (TCGplayer) são stubs propositais** — Liga bloqueia clientes não-browser (403) e o TCGplayer oficial exige credenciais. O brief proíbe burlar bloqueios; use `csv`, `tcgplayer` ou `pokemontcg`.
- **pokemontcg.io** (reserva): para cards com várias versões no mesmo set, escolhe a de **menor `market`** (assume que a Liga lista a versão regular).

## Fluxo de desenvolvimento e segurança

- **Branch + PR, nunca push direto em `main`** (padrão da frota; o estado real
  do projeto mora no código mergeado em `main` — branches/PRs são propostas).
- **Nunca monitorar PR; só criar o PR e avisar** (operador, 2026-09-12).
  Depois de abrir o PR, a sessão reporta o link no chat e **para**: não chama
  `subscribe_pr_activity`, não agenda check-in (`send_later`/routine) nem faz
  poll de CI/review. Motivo: cada acordar relê o contexto inteiro (centenas de
  milhares de tokens) pra, quase sempre, confirmar "nada mudou" — 4 check-ins
  no PR #52 sem nenhuma ação; CI e review o GitHub já notifica. Vale em todos os
  modos, inclusive `/auto`. Exceção única: o operador pedir **explicitamente**
  ("acompanha esse PR").
- **Sem CHANGELOG.md nem marcador de versão** neste repo: a fonte de verdade de
  "estado atual" é o `main` + o histórico de PRs (ver seção Estado abaixo).
- **Dados de scan ficam FORA do repo público**: CSVs reais e
  `reports/report_*.{json,csv,xlsx}` são gitignorados. Chaves/segredos
  (`POKEMONTCG_API_KEY`) nunca versionados.
- **README.md é minimalista DE PROPÓSITO** (release público discreto — espelha
  o template do CardTrader/COMC): título neutro `price-compare-tool`, sem
  Pokémon/Liga/TCG/arbitragem nem árvore de arquitetura. **NÃO "consertar"
  re-adicionando seções "Estrutura"/"Próximos passos"** — isso reexporia o caso
  de uso e regrediria a discrição do release público. A doc técnica canônica
  (arquitetura, módulos, fluxo) é **este `CLAUDE.md`**, não o README. *(A antiga
  pendência de "doc drift no README" foi resolvida por essa sanitização — as
  seções desatualizadas deixaram de existir.)* Ver também
  `PUBLIC-RELEASE-CHECKLIST.md` e `SECURITY.md` na raiz.

## 🔌 Plugins do Claude Code (setup do operador, todos os repos)

Decisão do operador (2026-09-11): plugins instalados **globalmente** (scope `user`,
que é o default do CLI — grava em `C:\Users\mathe\.claude\settings.json` e vale em
qualquer repo). **NÃO declarar em `.claude/settings.json` do repo**: seria uma
segunda fonte de verdade (project scope) e ainda dependeria do prompt de
workspace trust. Rodar **uma vez** no PowerShell do PC — ou o script equivalente
`scripts/setup_claude_plugins.ps1`, que faz tudo abaixo (e o Headroom) de uma vez:

```powershell
# 1) marketplaces-fonte — nenhum dos tres vive em anthropics/claude-code (repo de DEMOS)
claude plugin marketplace add anthropics/claude-plugins-official
claude plugin marketplace add thedotmack/claude-mem
claude plugin marketplace add kingbootoshi/cartographer

# 2) install — sem --scope de proposito: default 'user' = todos os repos
claude plugin install claude-code-setup@claude-plugins-official
claude plugin install claude-mem@thedotmack
claude plugin install cartographer@cartographer-marketplace

claude plugin list   # conferir; depois reabrir o Claude (ou /reload-plugins)
```

> ✅ Comandos **validados de ponta a ponta** em sessão remota (2026-09-14, Claude
> Code 2.1.270): os 3 marketplaces clonam, os 3 plugins instalam em scope `user`
> (`claude-code-setup` 1.0.0, `claude-mem` 13.24.23, `cartographer` 1.4.0) e
> gravam `enabledPlugins` + `extraKnownMarketplaces` no `settings.json`. Sessão
> remota é efêmera — a instalação que vale é a do PC.

| Plugin | Origem | O que traz |
|---|---|---|
| `claude-code-setup` | **Anthropic (oficial)** | 1 skill: analisa o codebase e sugere hooks/skills/MCP/subagents sob medida |
| `claude-mem` | terceiro (`thedotmack`) | memória persistente entre sessões: 20 skills, 6 hooks, 1 MCP (`mcp-search`) |
| `cartographer` | terceiro (`kingbootoshi`) | 1 skill: mapeia o codebase com subagents em paralelo → `docs/CODEBASE_MAP.md` |

Todas as skills são *model-invoked* (nenhuma tem `disable-model-invocation`): o
Claude dispara sozinho quando a tarefa casa com a descrição. Os hooks do
`claude-mem` rodam em toda sessão sem pedir.

Ressalvas:

- **`claude-mem` é o caro dos três**: ~2.000 tokens *always-on* + hook `PostToolUse`
  disparando um worker node a cada chamada de ferramenta. Em scan ao vivo da Liga
  (centenas de páginas, Chrome headful) isso pesa — `claude plugin disable claude-mem`
  antes do scan se atrapalhar. Depende de disco persistente (`~/.claude-mem`) e de
  `node` no PATH: em sessão remota (container efêmero) a memória morre junto; o
  valor dele é no PC.
- **Podar skills fora de escopo** (opcional), em `C:\Users\mathe\.claude\settings.json`
  → `"skillOverrides": { "claude-mem:<skill>": "off" }` para `wowerpoint`,
  `design-is`, `standup`, `weekly-digests`, `timeline-report`, `oh-my-issues`,
  `version-bump`, `mode-creator`, `ccs-align`. `"off"` some do contexto e do menu
  `/`; `"user-invocable-only"` some do contexto mas ainda responde ao `/`. Mantém o
  núcleo de memória (`mem-search`, `pathfinder`, `smart-explore`, `learn-codebase`,
  `make-plan`).
- **Dois são de terceiros** e registram hooks que executam comandos locais;
  `claude plugin update <nome>` puxa código novo desses repos — atualizar de forma
  consciente.
- **`cartographer` gasta tokens de verdade** (subagents em paralelo sobre o codebase
  inteiro): rodar sob demanda, não em loop.

### Os "5 plugins" do reel (@99hud, 2026-08-05) — status e como cada um se instala

O reel lista 5 ferramentas; **só duas são plugins de verdade** no sentido do CLI
(`claude plugin install`). As outras três são gateway, proxy Python e skill —
cada uma se instala por um canal diferente, e é o canal que decide se ela vale
"em todo o Claude Code e no Cowork":

| # do reel | Ferramenta | O que é de fato | Como instala (global) | Vale no Cowork? |
|---|---|---|---|---|
| 1 | **OmniRoute** | gateway local (porta 20128) | `npm i -g omniroute` + `ANTHROPIC_BASE_URL` no shell — ver `OMNIROUTE.md` | Não (o Cowork não lê `ANTHROPIC_BASE_URL`) |
| 2 | **Claude Mem** | plugin do CLI | `claude plugin install claude-mem@thedotmack` (acima) | Não automaticamente — plugins do CLI e do Cowork são catálogos separados |
| 3 | **Headroom** | proxy local Python (Apache 2.0) | `pip install "headroom-ai[proxy]"` → `headroom wrap claude` | Não (mesmo motivo do OmniRoute) |
| 4 | **Claude Code Setup** | plugin **oficial** da Anthropic | `claude plugin install claude-code-setup@claude-plugins-official` (acima) | Não automaticamente (idem nº 2) |
| 5 | **Task Observer** | **skill** (CC BY 4.0, Eoghan Henn / rebelytics.com) | upload de `task-observer.skill` em claude.ai → Settings → Capabilities → Skills | **Sim** — é o único que fica global de verdade (claude.ai + Cowork + Claude Code) |

Regras que saem daí (verificadas nas docs oficiais em 2026-09-14):

- **Plugins do CLI ≠ plugins do Cowork.** `claude plugin install` grava em
  `~/.claude/settings.json` e vale em todo repo do Claude Code (terminal, VS Code,
  sessão web). O Cowork tem catálogo próprio (Customize → Plugins no app) e **não
  lê** esse arquivo — se quiser `claude-mem`/`cartographer` lá, tem que instalar
  pelo app (se o catálogo dele oferecer). Não há sincronização entre os dois.
- **Skills sincronizam, plugins não.** Skill enviada em claude.ai → Settings →
  Capabilities → Skills aparece em *todas* as superfícies: chat, Cowork e Claude
  Code (chega em `~/.claude/skills/synced/`, inclusive na sessão remota — as skills
  `reel`, `reflect`, `myp-scanner` etc. já chegam por esse canal). Sentido único:
  claude.ai → Claude Code. Skill colocada só em `~/.claude/skills/` do PC **não**
  sobe pro Cowork nem pro claude.ai.
- **Headroom + OmniRoute encadeiam** (Headroom na frente, OmniRoute atrás): o
  `headroom wrap claude` seta `ANTHROPIC_BASE_URL=http://127.0.0.1:8787` sozinho,
  e o *upstream* do proxy vem de `ANTHROPIC_TARGET_API_URL` (default
  `api.anthropic.com`; lido em `headroom/providers/registry.py`). Para manter o
  fallback de modelo do OmniRoute:
  `$env:ANTHROPIC_TARGET_API_URL = "http://127.0.0.1:20128"; headroom wrap claude`.
  Nunca exportar `ANTHROPIC_BASE_URL` fixo pro Headroom no perfil do shell — ele
  gerencia isso por sessão e `headroom unwrap claude` desfaz.
- **Headroom: efeito colateral documentado pelo próprio projeto** — com
  `ANTHROPIC_BASE_URL` custom, o Claude Code ≥ 2.1.196 **desliga o Remote Control**
  (`/rc`) e, sem `--1m`, cai pra janela de 200k. Se o operador usa `/rc` pra
  espelhar a sessão no celular, rodar o Claude sem o wrap nesses dias.
- **Task Observer precisa de ativação, não só de upload.** A descrição da skill
  sozinha dispara pouco; o próprio projeto manda colar um bloco de ativação onde o
  Claude sempre lê. Para valer global (Cowork + Claude Code), o lugar é o campo de
  **preferências pessoais do claude.ai** (não o CLAUDE.md de um repo). O texto
  completo do bloco está em `references/environments.md` dentro do bundle
  (seção "The activation block"); o essencial é: invocar `task-observer` antes da
  primeira chamada de ferramenta de qualquer sessão e antes de propor plano, e
  fixar um **workspace absoluto** para o log de observações, p. ex.
  `C:\Users\mathe\task-observer-workspace`. O workspace fica **fora** de qualquer
  repo (o log é do operador, não do projeto) e num caminho fixo — o projeto avisa
  que workspace derivado do cwd se perde em worktree/clone temporário.
- **Bundle do Task Observer**: o repo canônico
  <https://github.com/rebelytics/one-skill-to-rule-them-all> **não publica
  release** (checado em 2026-09-14), então o `.skill` é gerado por nós a partir do
  clone (commit `7518a85`, 2026-09-11) com o validador do próprio projeto:
  `python3 scripts/validate-skill-bundle.py <pasta> --pack task-observer.skill`.
  O bundle **não é versionado aqui** (conteúdo de terceiro, CC BY 4.0, e o repo é
  público e minimalista de propósito) — regerar do clone quando quiser atualizar.

## Ambiente do operador — OmniRoute (fora do pipeline)

`OMNIROUTE.md` na raiz documenta como ligar o **Claude Code** a um gateway
OmniRoute local para que, **quando a cota de um modelo acaba, a cadeia (combo)
troque de modelo sozinha**. É manual de ambiente: o scanner é Python puro e
**não chama LLM nenhum** — nada ali muda scan, margem, piso ou entrega.

Duas decisões que valem como regra: (1) **nunca** versionar
`.claude/settings.json` com `ANTHROPIC_BASE_URL` apontando pro gateway — settings
de projeto também valem nas sessões do Claude Code na nuvem, que não enxergam
`127.0.0.1:20128`, e isso quebraria toda sessão remota; o ambiente entra no shell
que abre o Claude Code. (2) Token `oma_live_...` **nunca** versionado, e salvo
**sem BOM** (erro recorrente nº 1 da frota).

## Decisões

Martelos batidos pela operadora (destino do balde 2 do `/reflect`). Uma linha
por decisão: **decisão + data + motivo**; quando a regra tem seção própria, o
item aponta pra ela (fonte única, sem cópia).

- **Margem BRUTA sobre a VENDA, mínimo 30%, em todos os scanners de TCG** (2026-06-06; base = venda desde 2026-11-24) —
  taxas o operador calcula por fora. → § Propósito do repositório.
- **Entrega = tabela markdown no chat, nunca arquivo por padrão** (2026-06-06)
  — arquivo só sob pedido explícito. → § 📤 Entrega de resultados.
- **Selados não têm piso de preço** (2026-06-27) — o piso é filtro de
  relevância de single. → § Convenções da frota.
- **Piso R$50 só para cartas + formato padrão MYP na entrega** (2026-07-02,
  PR #41). → § 📤 Entrega de resultados.
- **Coleta nova a cada solicitação; nenhum resultado no GitHub** (2026-09-06)
  — nunca reutilizar preço de outro scan. → `DELIVERY_CHAT.md`.
- **Nunca versionar `.claude/settings.json` com `ANTHROPIC_BASE_URL`; token do
  gateway sem BOM** — quebraria toda sessão de nuvem. → § OmniRoute.
- **`/reflect` grava em `CLAUDE.md` + `scanners-commons`, não em memória, e
  mostra antes de salvar** (2026-09-12, PR #53) — memória não viaja pra sessão
  de nuvem. → skill `reflect-scanners` no repo privado `claude-skills` (saiu daqui em 30/11/2026).

## Estado, pendências e histórico

Histórico condensado (mais recente primeiro; detalhes normativos nas seções próprias):

- **2026-12-23 (erros de preço)** — carta comum não recebe mais o preço de Master Ball
  quando só ela está na tabela (`n/d`); acabamento concorrente sem preço e Reverse/Foil
  contra Normal vão para "validar"; carta lida sem o filtro de Inglês sai com aviso no
  topo e o `--resume` relê; "Base" não abre mais Base Set 2. Depois da revisão: versão
  dita no nome da oferta ("Umbreon (Masterball)") acha o produto certo; o acabamento é
  conferido também na versão especial; oferta lida sem o filtro de Inglês vai para
  "validar" (coluna `note` do CSV); página que o filtro deixou vazia é relida; "Base" só
  casa com o nome inteiro. Terceira leva: o aviso da coleta não junta mais versões
  diferentes numa linha só; acabamento dito no nome ("(Reverse Foil)") vale como rótulo;
  carta de nome igual ao da estampa ("Poké Ball") não pega o preço dela; vendedor visível
  sem idioma não prova que o filtro de Inglês funcionou.
  Quarta leva (24/12): qualificador de um lado só ("Red Cheeks", "Prize Pack", "Delta
  Species"...) vai para "validar", exceto arte, número e nome; "Mirror" também, sem mudar a
  escolha do produto; carta sem EN+NM só é "sem oferta" se o filtro trouxe linha nova visível, só em
  inglês, com condição, sem leilão nem outro produto; senão conta como não lida. Linha que já
  estava na página, com o mesmo id ou em inglês da mesma loja, não é nova. Quando a releitura traz
  oferta, só ela vale: a versão que faltou vira aviso no topo, sem preço nem linha na tabela.
  "Non-Foil" só vale acabamento não holográfico. Rótulo e qualificador
  têm uma separação de palavras só (`tcgcsv.label_words`), e `version_label` diz se duas ofertas
  são da mesma versão. Versão especial diferente não dá preço em nenhum dos sentidos.
  Regressões em `tests/test_precos_rodada_b.py` e `tests/test_precos_24_12.py`.

- **2026-12-22 (versão certa e mais coleções)** — referência passou a ser a versão da
  oferta (Master Ball, Reverse, 1ª edição...) pela tabela do tcgcsv.com, com
  pokemontcg.io de reserva; de 27 para 129 coleções; alarme de coleção nova na Liga e no
  TCGplayer. Regressões em `tests/test_versao_e_colecoes.py`.

- **2026-12-22 (revisão)** — dígito de preço não reconhecido → carta pulada (antes o
  dígito sumia e o preço encolhia); alterada/assinada/jumbo fora da compra; `--resume`
  refaz as cartas que falharam e não devolve coleta velha; 429 da pokemontcg.io espera e
  tenta de novo; API fora do ar não troca a referência por outra versão; galerias
  (TG/GG/SV) casam com o preço próprio; nome divergente casa por set+número (vai pra
  "validar"); o topo da entrega lista o que NÃO foi lido, idade da coleta e câmbio fixo.
  `collect_liga_live.py` sem `LIGA_USD_BRL_RATE` usa o câmbio do dia (`DELIVERY_CHAT.md`).
  Mesma revisão, 2ª leva: preço em texto só no formato brasileiro (`1089.90` virava
  R$ 108.990) e por imagem só com centavos; página com 2 sprites decodifica cada vendedor
  no seu; set antigo considera a variante unlimited (antes só a 1ª edição, inflada); nome
  parecido nunca é "match exato" e Pikachu ≠ Pikachu ex/V/VMAX; um set que não abre não
  derruba os outros; oferta sem referência aparece numa seção própria (`n/d`); coleta que
  falha tira o CSV antigo do caminho (`liga_offers_anterior_*.csv`, sem apagar); modo de
  exemplo é anunciado no topo da tabela.
  Segunda revisão independente: filtro Inglês clicado mas sem efeito conta como carta não lida
  (vendedor de outro idioma ainda visível); qualquer queda da coleta tira o CSV antigo do
  lugar; checkpoint preso no Windows não derruba o scan; exportação parcial leva os avisos;
  câmbio fora de 3 a 10 é avisado; CSV do Excel (BOM) é aceito.
  Regressões em `tests/test_revisao_2026_12_22.py` e `tests/test_revisao_2026_12_22b.py`.

- **#44 (2026-07-06)** — honestidade de câmbio/preço (guard contra câmbio
  não-positivo) + fix de crash cp1252 no Windows.
- **#42** — sync do skill `/auto` v3.2 da frota (execução segura de runs longos).
- **#39 (fix liga-live)** — a Liga mudou o roteamento: URL de listagem passou a
  exigir `edid` (ver armadilha nº 3 na seção do coletor ao vivo).
- **#41 (2026-07-02)** — entrega alinhada ao **formato padrão MYP** + skill
  `scan-liga` + regra do piso só-cartas: `build_markdown` reescrito no formato
  canônico da frota (3 buckets, colunas padrão, links `[oferta] · [TCG]`,
  saíram as colunas `Status`/`Nota`). Formato completo + gotcha do `fmt_pct` na
  seção 📤 (fonte única — não duplicar aqui).
- **2026-06-17** — entrega canônica em tabela markdown: `build_markdown` virou a
  saída de entrega, impressa pelo `main.py` no fim de todo scan (substituiu a
  tabela de texto fixo); `Comparison` ganhou `card_number` e links clicáveis;
  match fuzzy → "validar manualmente".
- PRs #15 e #16 mergeados (histórico); `main` funcional, CI verde.

Pendências vivas:

- **Medir o caso B na amostra real** ("sem rótulo, mais de um acabamento possível"), com pelo menos 10 cartas.
  Se ela provar que oferta sem rótulo é mesmo a comum, afrouxar só o B em `tcgcsv.many_finishes`, com essa
  prova. No catálogo guardado, o B tira cerca de um terço das ofertas sem rótulo; o A, 16% das "Foil".
- **"Reverse Foil" contra produto "(Reverse Holofoil)"** vai para "A conferir" só pela grafia: perde
  oportunidade, não aprova errado (revisão de 24/12/2026, deixado para depois).

- **Conferir ao vivo no PC (a nuvem não abre a Liga nem as tabelas de preço):**
  - códigos de coleção sem `seen_live` em `set_catalog.py` (são os códigos oficiais das
    cartas, ainda não vistos na Liga). Código que não existe na página dá erro naquela
    coleção; código que é de outra coleção deixa as cartas sem preço, com aviso. A
    entrega lista os códigos não confirmados usados; confirmado, trocar `_official` por
    `_live`;
  - rótulos reais de "Extra": alterada/assinada/jumbo e as versões (Master Ball, Reverse);
  - número das galerias (TG/GG/SV).

- **🔌 Setup global do Claude Code — RETOMAR NO PC (aberto em 2026-09-14).**
  A receita está mergeada (PR #55 aqui + PR #18 no `scanners-commons`,
  `07-PLUGINS-CLAUDE-CODE.md`), mas a instalação em si é manual e ainda
  **não foi feita**. Ao retomar uma sessão no PC do operador, lembrar e
  conduzir, nesta ordem:
  1. Rodar `scripts/setup_claude_plugins.ps1` no PowerShell (3 marketplaces +
     `claude-code-setup`, `claude-mem`, `cartographer` em scope `user` +
     `pip install "headroom-ai[proxy]"`). Conferir com `claude plugin list`.
  2. Task Observer: regerar o bundle do clone de
     `rebelytics/one-skill-to-rule-them-all` (receita no doc 07), fazer upload
     em claude.ai → Settings → Capabilities → Skills e colar o bloco de
     ativação nas **preferências pessoais do claude.ai** com o workspace
     `C:\Users\mathe\task-observer-workspace`. Validar numa sessão **nova**: a
     skill deve disparar antes da primeira ferramenta.
  3. Decidir se usa Headroom no dia a dia (`headroom wrap claude`, com
     `$env:ANTHROPIC_TARGET_API_URL = "http://127.0.0.1:20128"` quando o
     OmniRoute estiver ligado). Lembrete: base URL custom desliga o `/rc`.
  Ao concluir, remover este item daqui e do doc 07 do commons.
- **Apagar branches órfãs** (era a "issue #17" — o repo tem issues
  DESABILITADAS, a API responde 410; a tarefa vive só aqui). Bloqueio real,
  confirmado 2026-09-12 **mesmo com a operadora autorizando o delete**: o
  proxy git da sessão de nuvem responde **HTTP 403** a `git push --delete`
  (o classificador de permissão também nega por padrão), e o GitHub MCP não
  apaga branch — só sai do PC do operador. Auditoria de 2026-09-12
  (`git merge-tree` contra `origin/main`): **5 branches são no-op** (mergear
  não muda nada na `main`), a operadora já autorizou apagá-las —
  `claude/plugin-installation-setup-cb94ve`,
  `claude/pokemon-cards-scanner-review-yqm1vy`,
  `claude/pokemon-scanner-singles-dyzu9a`,
  `claude/self-evolving-agent-integration-budf77`,
  `feat/chat-only-delivery`.
  As demais **têm conteúdo fora da `main`** (proposta não mergeada) e pedem
  decisão, não limpeza. (#52 graphify e #54 sync-auto já foram mergeados em
  2026-09-14; as branches deles e as `claude/install-model-skills-mlx4u6`,
  `claude/skill-reflect-r95lbn` também são só lixo pós-merge.)
  Comando (PC do operador, uma linha):
  `git push origin --delete claude/plugin-installation-setup-cb94ve claude/pokemon-cards-scanner-review-yqm1vy claude/pokemon-scanner-singles-dyzu9a claude/self-evolving-agent-integration-budf77 feat/chat-only-delivery`
- **Arquivar o repositório duplicado `liga-arbitrage-scanner`** — em
  2026-09-12 ele **não aparece** na lista de repos acessíveis à conta na nuvem
  (`list_repos` com "liga"/"arbitrage" só devolve este repo, `myp-` e `ebay-`).
  `add_repo` também responde "não encontrado ou sem acesso". Ou já foi
  apagado, ou é privado sem grant pro conector do Claude: conferir no GitHub
  logado; se existir, arquivar em Settings → Danger Zone (não há ferramenta
  MCP pra isso — é clique manual).
- **Os 4 baldes do `/reflect` foram definidos neste repo** — o anexo com a
  estrutura da versão de chat do skill (que grava na memória) não chegou na
  sessão, e o `scanners-commons` não tem nenhum `/reflect` pra comparar
  (verificado 2026-09-12). Conferir com a versão do chat antes de tratar o
  formato como padrão da frota.
- **(proposta) Levar o `/reflect` pra frota pelo `scanners-commons`**. Hoje o skill só existe aqui; sem isso cada scanner terá a sua
  cópia divergente.


## Autonomia do Claude (operador, 30/11/2026)

**Clique final:** quando o Claude não puder concluir uma ação sozinho, ele prepara tudo e preenche os dados necessários, deixando só o clique final de confirmação para o operador, que é a decisão final.

**PR e merge:** abrir PR e fazer merge estão autorizados sem pedir, desde que o teste passe e a varredura de dados sensíveis esteja limpa. Parar e perguntar só se achar dado de paciente, chave ou token, se o teste falhar, ou se a mudança apagar arquivo importante.
