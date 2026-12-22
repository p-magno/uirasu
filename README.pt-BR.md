# Uirasu

[English](README.md) | Português (Brasil)

[![CI](https://github.com/p-magno/uirasu/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/p-magno/uirasu/actions/workflows/ci.yml)
[![Quality Gate](https://sonarcloud.io/api/project_badges/measure?project=p-magno_uirasu&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=p-magno_uirasu)
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=p-magno_uirasu&metric=coverage)](https://sonarcloud.io/component_measures?id=p-magno_uirasu&metric=coverage)
[![Mutation](https://github.com/p-magno/uirasu/actions/workflows/mutation.yml/badge.svg?branch=main)](https://github.com/p-magno/uirasu/actions/workflows/mutation.yml)
[![DORA metrics](https://github.com/p-magno/uirasu/actions/workflows/dora.yml/badge.svg)](https://p-magno.github.io/uirasu/metrics/dora/)
[![License: All Rights Reserved](https://img.shields.io/badge/License-All%20Rights%20Reserved-374151)](./LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)](./docs/adr/0011-packaging-hatchling-and-uv.md)
[![Release](https://img.shields.io/github/v/release/p-magno/uirasu)](https://github.com/p-magno/uirasu/releases/latest)
[![Docs](https://github.com/p-magno/uirasu/actions/workflows/docs.yml/badge.svg?branch=main)](https://p-magno.github.io/uirasu/)

**Uirasu** (*Uiraçu*, o nome tupi-guarani do gavião-real brasileiro, *Harpia harpyja*) é um motor de inteligência de ofertas, radar de revenda e publicação para vários mercados, projetado em Python 3.11+.

Ele ingere **Offers** de **Sources** permitidas, normaliza preços em várias moedas e **Canonical URLs**, avalia a **Seller Reliability**, separa **Promotions** de **Possible Price Bugs**, calcula a **Net Margin** exata para o acompanhamento curado de revenda e encaminha alertas a **Destinations** pessoais ou públicos, com a conformidade garantida desde o projeto.

> **Situação atual e origem:** um protótipo inicial de coletor/encaminhador foi construído em um repositório privado separado em **2026-12-07 – 2026-12-08**. Este repositório público do motor começou em **2026-12-09** e está sendo construído de forma limpa, **issue por issue**, a partir do glossário do domínio, dos Architecture Decision Records e das especificações dos marcos.
>
> Hoje, a `main` contém o glossário do domínio, os Architecture Decision Records em [`docs/adr/`](./docs/adr/), especificações, planos e tarefas de todos os marcos, a governança do repositório, as travas de qualidade do CI (Ruff, `pytest` com 100% de cobertura de linhas e de ramos, `pip-audit`, SonarQube Cloud, testes de mutação semanais, uma suíte de sabotagem), todo o núcleo puro do domínio, as portas com seus testes de contrato, os adaptadores offline e a demo, o executor resiliente com Docker, o Egress HTTP Gateway, o histórico de preços em SQLite com o radar híbrido de revenda e a primeira Source real (feeds RSS/Atom). A `v0.1.0`, lançada em 2026-12-12, é a primeira versão.

---

## Sugestões de acompanhamento para assinantes

A API de aplicação em `uirasu.app.watch_suggestions` compara variantes de cor curadas
ao longo de 45 dias. Ela exige 14 dias cobertos em comum e pelo menos três dias de
promoção verificados, com mais do que a original nesses dias. Até três alternativas
podem ser selecionadas explicitamente para um acompanhamento. O cliente de comandos
fornece o catálogo de apelidos e evidências recentes. A configuração manual continua
disponível sem nenhuma dessas entradas.

Rode `uv run pytest -k "watch_suggestions or subscriber_watch"` com o módulo de evidências da #211.

## Ação do comprador: abrir a loja, nunca fazer o pedido

Todo alerta carrega uma **ação do comprador** (`AlertMessage.action`, [ADR 0088](./docs/adr/0088-shopper-action-on-alerts.md), #212): a URL que o botão abre, seu tipo (`product` ou `cart`) e o motivo. `link` é sempre igual a `action.url`, então um Publisher que não conhece o campo continua funcionando; um que o conhece rotula o botão como "Abrir na loja" ou "Abrir carrinho". O Uirasu apenas monta uma URL: quem compra revisa, finaliza e paga na loja. Ele nunca faz um pedido, envia credenciais ou marca uma compra.

- **Links de carrinho só com fonte oficial.** Um varejista entra em `CART_BUILDERS` (`domain/shopper_action.py`) somente com um documento oficial atual linkado aqui e um teste. O construtor dele precisa manter a atribuição do link publicável.
- **Ofertas velhas.** Uma oferta vista mais de 6 horas antes da montagem do alerta abre a página do produto e avisa "O preço pode ter mudado; confira na loja."

A pesquisa de 2026-12-17 sobre os 28 varejistas reconhecidos **não encontrou nenhum link de carrinho oficial utilizável**, então toda ação abre a página do produto:

| Varejista(s) | Achado |
|---|---|
| Amazon | A página "Add to Cart form" da PA-API 5 ([link](https://webservices.amazon.com/paapi5/documentation/add-to-cart-form.html)) agora redireciona para o aviso de descontinuação da PA-API 5, que não menciona o formulário; a cobertura do Brasil não pode ser confirmada, e a Amazon não leva tag ([ADR 0064](./docs/adr/0064-amazon-offers-untagged-until-the-product-api.md)). |
| Lojas VTEX (Copag, Época, Amobeleza, Pague Menos, Telhanorte) | A VTEX documenta `/checkout/cart/add?sku=&qty=&seller=&sc=` no nível da plataforma ([link](https://newhelp.vtex.com/docs/tutorials/how-to-assemble-the-cart-url)); isso exige o id do SKU e o canal de vendas de cada loja, que uma página de produto não nos dá. URLs de carrinho que já chegam assim são rotuladas como carrinho; passadas 6 horas, elas mantêm o carrinho com o aviso, já que não existe página de produto. |
| Mercado Livre, Shopee, Magalu, AliExpress | A documentação oficial para desenvolvedores cobre apenas pedidos e vendas, sem link de carrinho. |
| Kabum, Terabyte, Pichau, Nike, Adidas, Netshoes, Centauro, Dafiti, Zattini, Drogasil, Droga Raia, Casas Bahia, Ponto, Extra, Vivo, Asus, Loja do Mecânico, Nuuvem | Nenhuma documentação pública de carrinho encontrada. |

O Publisher privado do Telegram deve ler `message.action` para rotular o botão; até lá, ele continua mostrando "Ver oferta" com a mesma URL.

## Princípios centrais de design

Cada conceito abaixo corresponde diretamente ao [`GLOSSARY.md`](./GLOSSARY.md) e a um ADR aceito em [`docs/adr/`](./docs/adr/):

- [Classificadores offline do Estágio 2](./docs/ml-classifier.md) permitem treinar e avaliar nichos e sinais de comentários com `uirasu[ml]`.
- [Regras x ML treinado x LLM](./docs/ml-benchmark.md): um benchmark reproduzível nos mesmos títulos sintéticos, com F1, matrizes de confusão, latência e custo.
- **Modelo de domínio exato para várias moedas:** preços e **Net Margins** usam `Money(amount: Decimal, currency: str)` (ISO 4217) e a interpretação de `Market` / `Locale` — nunca aritmética de ponto flutuante ([ADR 0004](./docs/adr/0004-resale-before-affiliates-and-hybrid-radar.md), [ADR 0010](./docs/adr/0010-incremental-release-cuts-and-international-expansion.md)).
- **Identidade limpa e deduplicação:** a **Canonical URL** remove parâmetros de rastreamento e de afiliados terceiros; a **Product Key** em cascata resolve primeiro os IDs nativos do varejista e recorre a assinaturas de título normalizadas, com EAN/GTIN planejado para a `v0.3.0` ([ADR 0006](./docs/adr/0006-canonical-url-and-affiliator-self-referral-guard.md), [ADR 0007](./docs/adr/0007-cascading-product-key-and-ean-evolution.md)).
- **Incerteza honesta:** a **Seller Reliability** distingue explicitamente `verified`, `caution` e `unreported`, em vez de confundir metadados ausentes com verificações de confiança reprovadas. **Possible Price Bugs** são sinalizados com avisos de cancelamento/recebimento e excluídos das linhas de base históricas ([ADR 0005](./docs/adr/0005-promotion-vs-price-bug-and-seller-reliability.md)).
- **Conformidade desde o projeto:** somente fontes permitidas — nenhuma burla de HTTP 403, anti-bot ou CAPTCHA ([ADR 0003](./docs/adr/0003-permitted-sources-and-legitimate-egress-gateway.md)). Uma trava estrutural de autoindicação garante que **Destinations** `personal` sempre recebam **Canonical URLs** limpas e nunca passem por um **Affiliator** ([ADR 0006](./docs/adr/0006-canonical-url-and-affiliator-self-referral-guard.md)).
- **Publicação em duas fases e baixa latência:** a fase 1 publica imediatamente o essencial determinístico (`Publisher.publish`); a fase 2 atualiza a mensagem no lugar (`Publisher.edit`) quando o enriquecimento mais lento termina ([ADR 0008](./docs/adr/0008-niches-two-phase-publication-and-ai-training-track.md)).
- **Separação estrita entre público e privado:** todas as listas privadas de canais, credenciais, sessões, histórico real de ofertas e listas pessoais de revenda ficam exclusivamente em um repositório privado separado de fontes, que se integra ao `uirasu` por meio de `entry_points` padrão do Python ([ADR 0001](./docs/adr/0001-public-private-boundary-and-entry-points.md)).

---

## Links de afiliado da Shopee

Desligado por padrão. Defina `SHOPEE_AFFILIATE_ID` (só dígitos), dê a cada destino `third_party` do
`routing.toml` a sua `attribution_tag` (letras minúsculas e dígitos) e rode com
`--affiliator shopee`. Os links de produto do `shopee.com.br` passam a sair pelo redirecionamento
documentado pela Shopee, com a etiqueta no `sub_id`; destinos pessoais e outras lojas não mudam
([ADR 0095](./docs/adr/0095-shopee-links-built-from-the-affiliate-id.md)). O link é só texto: não o
abra para testar, porque isso conta como clique.

## Visão geral da arquitetura

O Uirasu usa uma arquitetura hexagonal (portas e adaptadores), com um núcleo puro de dataclasses da biblioteca padrão e zero I/O (`src/uirasu/domain/`) e adaptadores validados nas bordas ([ADR 0013](./docs/adr/0013-dataclass-core-and-pydantic-at-the-edges.md)):

```text
Permitted Sources (official APIs, RSS/Atom feeds, ExampleSource, or private entry_points plugins)
        │
        ▼
┌──────────────────────────────────────────────────────────────────────┐
│                      Pure Domain Core (v0.1.0)                       │
│                                                                      │
│  OfferNormalizer ──► CanonicalUrl + ProductKey ──► Deduplicator      │
│         │                                                            │
│         ├──► NicheClassifier (TOML rules; ML in v0.3.0)              │
│         ├──► SellerReliability (verified | caution | unreported)     │
│         ├──► Promotion vs. PossiblePriceBug                          │
│         └──► NetMargin Resale Radar (CuratedItem -> ResaleOpportunity)│
└──────────────────────────────────────────────────────────────────────┘
        │
        ▼
  Routing Rules (Market, Niche, Kind) + Self-Referral Guard (ADR 0006)
        │
        ├──► personal Destination    ──► CanonicalUrl ONLY ──► Publisher (publish / edit)
        └──► third_party Destination ──► Optional Affiliator ─► Publisher (publish / edit)
```

As regras externas do domínio (nichos, limiares de vendedor, itens curados de exemplo, roteamento) são carregadas de arquivos TOML comentados usando o `tomllib` nativo do Python 3.11+ ([ADR 0001](./docs/adr/0001-public-private-boundary-and-entry-points.md)).

---

### Filas de entrega opcionais

Injete uma `DeliveryQueues` por bot em `Engine.delivery`, com intervalos explícitos, em
segundos, por bot e por destino. Envios editoriais e pessoais prontos se alternam. Os
Publishers podem lançar `RetryAfterError(seconds, bot_wide=...)` para adiar um destino ou o
bot inteiro. O Engine padrão mantém a entrega direta.

Para alertas ao dono, injete `SubscriberDelivery` em `Engine.subscribers` com um
`SubscriberWatchMatcher` e um mapeamento confiável de IDs de donos autenticados para
destinos pessoais. O ID de cada destino precisa ser igual ao ID do seu dono, e o alvo
precisa ser privado e único. Quem chama verifica a posse do transporte. O Engine
confere o acompanhamento de novo antes de cada tentativa. Aguarde `subscribers.drain()`
antes de fechar o loop de eventos, os repositórios ou os publishers. As tarefas pendentes
vivem em memória. Os recibos salvos suprimem a repetição, mas uma confirmação perdida ainda
pode causar duplicata. Edições do operador ignoram os recibos de assinantes.

Rode `uv run pytest tests/integration/test_delivery.py` para a simulação offline de rajada.

### Chat de acompanhamento no Telegram (piloto)

`uirasu.app.watch_chat_intake.attach_watch_chat(engine, token=..., invite_code=...,
watch_database=..., state_dir=..., flags=...)` conecta o chat de acompanhamento ao único
leitor de long polling do bot e dá ao Engine a entrega exclusiva ao dono a partir da tabela
`subscribers` do repositório de acompanhamentos (ADR 0086 e
[ADR 0087](./docs/adr/0087-pilot-intake-wiring-blocks-and-subscriber-ids.md)). O núcleo não lê
nenhum segredo: o motor privado passa o token, o código de convite e as flags, e então roda
`intake.run()` ao lado das Sources. As pessoas entram com `/start <code>` em um chat privado,
param com `/parar` (os acompanhamentos permanecem) e voltam com `/start`. O intake só lê
atualizações enquanto a flag `enable_watch_chat` está ligada; ela fica desligada por padrão e
enquanto o PostHog falha. Um Publisher lança `RecipientBlockedError` quando uma pessoa
bloqueou o bot, e as atualizações `my_chat_member` registram bloqueios e desbloqueios. Passar
`aliases=` e `evidence=` (critérios -> snapshot recente da #208) faz os resumos de
acompanhamentos novos e editados oferecerem variantes apoiadas em evidências
(`EvidenceWatchChat`).

Rode `uv run pytest tests/integration/test_watch_chat_intake.py tests/integration/test_telegram_watch_chat.py`
para o fluxo offline de ponta a ponta com tráfego sintético do Telegram.

### Offer Score

Para canais que aceitam só algumas Offers por dia, `score_offer` dá a cada Offer um total de
0 a 100 e o explica critério por critério: a subnota, o peso e os pontos
(ADR 0048). Cada critério tem uma escala fixa vinda de `scoring.toml` (ADR 0059), e um
critério sem dados fica de fora, com os outros pesos renormalizados, de modo que ter poucos
dados nunca é penalidade. O canal geral ainda usa Great Deal.

```python
from decimal import Decimal
from uirasu.config.scoring import load_score_rules
from uirasu.domain.offer_score import Criterion, ScoreInputs, score_offer
from uirasu.domain.seller import ReliabilityLevel

rules = load_score_rules("config/examples")
inputs = ScoreInputs(
    discount_percent=Decimal(25),  # abaixo do preço habitual do Product
    seller_reliability=ReliabilityLevel.VERIFIED,
    commission_percent=Decimal(5),
    purchase_comments=1,
    store="amazon",
)
score = score_offer(inputs, rules)
assert score.total == Decimal("64.75")
assert score.of(Criterion.DISCOUNT).points == 20
```

Rode `uv run pytest tests/unit/test_offer_score.py` para conferir as escalas e as propriedades.

## Roteiro de versões

O Uirasu é organizado em cinco marcos incrementais ([ADR 0010](./docs/adr/0010-incremental-release-cuts-and-international-expansion.md)):

| Marco | Foco | Situação | Especificação |
| --- | --- | --- | --- |
| **`v0.1.0`** | Esteira de qualidade, núcleo puro do domínio (`Money`, `Market`, `CanonicalUrl`, `ProductKey`, `Niche`, `SellerReliability`, radar de `NetMargin`, trava de autoindicação), portas, `entry_points` e demo offline sem credenciais | Lançada como `v0.1.0` | [spec 001](./specs/001-v0-1-domain-core-and-quality-pipeline/spec.md) |
| **`v0.2.0`** | Histórico de preços em SQLite (migrações via `PRAGMA user_version`), acompanhamento contínuo de `Discovered Product`, detecção de anomalias históricas e Egress HTTP Gateway legítimo (`aiohttp` + `protego`) | Núcleo pronto (na `v0.1.0`); embeddings pendentes; gateway documentado em [`docs/egress-gateway.md`](./docs/egress-gateway.md) | [spec 002](./specs/002-v0-2-price-history-anomaly-egress-gateway/spec.md) |
| **`v0.3.0`** | APIs oficiais de varejo/afiliados, identidade por EAN/GTIN, embeddings locais opcionais, ML supervisionado (`scikit-learn` + `skops`), enriquecimento assíncrono com LLM + roteador de modelos/trava de orçamento, assistente MCP somente leitura, telemetria OpenTelemetry e `Affiliator` com trava | Em andamento (identidade por EAN/GTIN pronta) | [spec 003](./specs/003-v0-3-official-apis-ai-ml-and-affiliates/spec.md) |
| **`v0.4.0`** | Distribuição no Brasil: mais programas de afiliados, fontes do Telegram com procedência, Perks, Storefront e Tracked Links, comissão por canal, painel privado, Offer Score, Offer Cards, Buffer | Especificada e planejada | [spec 004](./specs/004-v0-4-distribution-in-brazil/spec.md) |
| **`v0.5.0`** | Expansão internacional (`PT`, `EU`, `US`), publishers fora do Telegram (webhooks do Discord primeiro, X API v2 com trava) e roteamento `(Market, Niche)` com vários perfis | Em andamento (Source de feeds RSS/Atom pronta) | [spec 005](./specs/005-v0-5-international-expansion-and-routing/spec.md) |

---

## Documentação

| Recurso | Para que serve |
| --- | --- |
| [`enrichment.md`](./docs/enrichment.md) | Roteamento opcional na fase 2, cache de respostas e teto diário em USD |
| [`telemetry.md`](./docs/telemetry.md) | Rastreamento opcional com OpenTelemetry para latência por oferta, tokens e custo estimado |
| [`GLOSSARY.md`](./GLOSSARY.md) | Linguagem ubíqua canônica, compartilhada entre documentos, specs e código |
| [`docs/mcp-server.md`](./docs/mcp-server.md) | Histórico de preços e margem de revenda em modo de leitura e assistente local com `uirasu[mcp]` |
| [`docs/agent-plugin.md`](./docs/agent-plugin.md) | Plugin instalável, só de leitura: o servidor MCP e a skill `uirasu-deals` para Claude Code, Antigravity e Orca |
| [`docs/adr/`](./docs/adr/) | Architecture Decision Records aceitos, com as opções e a justificativa do dono ([índice](./docs/adr/index.md)) |
| [`specs/`](./specs/) | Especificações de funcionalidades, planos de implementação e tarefas de TDD em fatias verticais para `v0.1.0–v0.5.0` |
| [`SECURITY.md`](./SECURITY.md) | Política de relato privado de vulnerabilidades e limites de segurança |
| [`AI-USAGE.md`](./AI-USAGE.md) | Registro transparente do trabalho assistido por IA e da revisão do dono |
| [`CHANGELOG.md`](./CHANGELOG.md) | Histórico de versões lançadas e não lançadas (Keep a Changelog + SemVer) |
| [`LICENSE`](./LICENSE) | Aviso de All Rights Reserved (código visível) |

### Decisões de arquitetura selecionadas

- **Fronteiras e governança:** [ADR 0001 (fronteira público/privado)](./docs/adr/0001-public-private-boundary-and-entry-points.md) · [ADR 0002 (All Rights Reserved)](./docs/adr/0002-all-rights-reserved-source-available-license.md) · [ADR 0009 (inglês e marca Uirasu)](./docs/adr/0009-english-ubiquitous-language-and-uirasu-brand.md)
- **Domínio e conformidade:** [ADR 0003 (fontes permitidas e Egress Gateway)](./docs/adr/0003-permitted-sources-and-legitimate-egress-gateway.md) · [ADR 0004 (radar de revenda)](./docs/adr/0004-resale-before-affiliates-and-hybrid-radar.md) · [ADR 0005 (bug x promoção e confiança no vendedor)](./docs/adr/0005-promotion-vs-price-bug-and-seller-reliability.md) · [ADR 0006 (trava de autoindicação)](./docs/adr/0006-canonical-url-and-affiliator-self-referral-guard.md) · [ADR 0007 (Product Key)](./docs/adr/0007-cascading-product-key-and-ean-evolution.md) · [ADR 0008 (nichos e publicação em duas fases)](./docs/adr/0008-niches-two-phase-publication-and-ai-training-track.md)
- **Ferramentas de engenharia:** [ADR 0011 (`hatchling` + `uv`)](./docs/adr/0011-packaging-hatchling-and-uv.md) · [ADR 0012 (métricas DORA mensais)](./docs/adr/0012-monthly-dora-metrics-from-github.md) · [ADR 0013 (núcleo com dataclasses + Pydantic nas bordas)](./docs/adr/0013-dataclass-core-and-pydantic-at-the-edges.md)

---

## Esteira de qualidade (implantação na `v0.1.0`)

O Uirasu aplica uma esteira de qualidade de engenharia desde os primeiros pull requests de código (veja [`specs/001-v0-1-domain-core-and-quality-pipeline/plan.md`](./specs/001-v0-1-domain-core-and-quality-pipeline/plan.md)):

- **Empacotamento e ferramentas:** Python 3.11+, `hatchling` e `uv` ([ADR 0011](./docs/adr/0011-packaging-hatchling-and-uv.md)).
- **Verificações automáticas no CI:** `Ruff` (lint + formatação), `pytest`, relatórios XML do `coverage.py`, `pip-audit` e Dependabot.
- **Análise estática e verificação avançada:** porta de qualidade do SonarQube Cloud (escopo em `src/uirasu`), testes de propriedade com `Hypothesis`, testes de mutação com `mutmut` (>=70% no domínio / >=50% fora do domínio) e testes de sabotagem curados sobre as invariantes mais críticas.
- **Documentação e métricas de entrega:** o [site de documentação](https://p-magno.github.io/uirasu/) (MkDocs Material, em inglês) e métricas DORA mensais do GitHub na [página de métricas DORA](https://p-magno.github.io/uirasu/metrics/dora/) ([ADR 0012](./docs/adr/0012-monthly-dora-metrics-from-github.md)).

> **Política de selos verdadeiros:** um selo só é adicionado quando o que ele mostra é real e verificável publicamente: CI, a porta de qualidade e a cobertura do SonarQube Cloud, testes de mutação, o build da documentação, métricas DORA e a última versão.

---

## Experimente a demo offline

A demo passa a configuração de exemplo (`config/examples/`) por todo o pipeline, com a Source `example` e o Publisher `terminal`, ambos carregados como plugins de `entry_points`, sem credenciais e sem rede:

```bash
git clone https://github.com/p-magno/uirasu.git
cd uirasu
uv sync
uv run python -m uirasu.demo
```

O mesmo exemplo roda no contêiner endurecido (multi-stage, sem root, sem rede):

```bash
docker compose up --build
```

Ele imprime uma Resale Opportunity curada enviada ao radar pessoal com o link limpo, um Possible Price Bug, uma Resale Opportunity suprimida por causa de um vendedor `caution`, o lembrete para um vendedor `unreported`, um Great Deal confirmado por comentários de compra e outro no preço-alvo chegando ao canal geral, e uma edição de fase 2. Comece pelo [`GLOSSARY.md`](./GLOSSARY.md) e pelas decisões em [`docs/adr/`](./docs/adr/).

### Perks

A tabela opcional `[perks]` em [classification.toml](config/examples/classification.toml) casa frases inteiras no título extraído, ignorando maiúsculas e acentos. O primeiro tipo que casar vence. Uma publicação que casa precisa de um link e pode deixar o preço bruto vazio. O motor pula benefícios expirados e qualquer Perk cujo link canônico ele já tenha publicado dentro da janela de deduplicação desta execução, e encaminha o resto pelas regras `perk` em [routing.toml](config/examples/routing.toml). Use um curinga para o canal geral e um Niche nomeado para cada canal relacionado. As permissões de republicação da Source continuam valendo.

Rode `uv run pytest tests/unit/test_perk_routing.py` para exemplos offline.

---

## Comparar as regras de produto principal offline

Depois de instalar o projeto, rode `python scripts/evaluate_primary.py` para comparar o
classificador atual com um avaliador experimental em títulos sintéticos em português. O
relatório JSON traz as explicações, os ids ambíguos, precisão, revocação, mudanças nas rotas
de exemplo e latência. Veja a [ADR 0089](docs/adr/0089-offline-primary-product-scoring.md)
para as limitações. O experimento nunca publica alertas.

## Licença

Copyright (c) 2026 Pedro Magno. **All Rights Reserved** (código visível, "source-available").

Este repositório pode ser visto publicamente para leitura, estudo e avaliação de portfólio, sem nenhuma licença de código aberto concedida para cópia, modificação, redistribuição ou uso em produção/comercial. Como todos os direitos são reservados, pull requests de terceiros não podem ser aceitos sem um acordo explícito de contribuição ou um futuro relicenciamento. Veja [`LICENSE`](./LICENSE) e a [ADR 0002](./docs/adr/0002-all-rights-reserved-source-available-license.md) para os detalhes completos.
