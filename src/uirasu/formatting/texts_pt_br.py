"""Alert phrases for the ``pt-BR`` locale (ADR 0032).

Every key in ``uirasu.formatting.catalog.TEXT_KEYS`` must be here; placeholders in braces are
filled by the Formatter.
"""

from __future__ import annotations

from types import MappingProxyType

PT_BR = MappingProxyType(
    {
        "decimal_separator": ",",
        "thousands_separator": ".",
        "coupon": "Cupom: {coupon}",
        "card_median": "Mediana recente: {median}",
        "card_disclosure": "Link de afiliado",
        "seller_verified": "Vendedor verificado",
        "seller_caution": "Atenção: vendedor com reputação abaixo do mínimo",
        "seller_unreported": "Confira o vendedor antes de comprar.",
        "price_bug_warning": "Possível bug de preço: a loja pode cancelar o pedido.",
        "physical_receipt": "Só revenda depois que o produto chegar fisicamente.",
        "resale_item": "Revenda: {item}",
        "resale_margin": "Margem líquida estimada: {amount} ({percent}% sobre a compra)",
        "anomaly_drop": "{percent}% abaixo da mediana dos preços recentes",
        "anomaly_median": "Mediana recente: {median} ({samples} preços)",
        "resale_manual": "Revenda sem alerta automático: confira o vendedor antes de comprar.",
        "watch_match": "Alerta: {rule}",
        "watch_match_max_price": "Alerta: {rule} (até {max_price})",
        "ended": "Encerrada: esgotou ou o preço subiu.",
        "stale_offer": "O preço pode ter mudado; confira na loja.",
        "free_game": "Jogo grátis",
        "subscription": "Benefício de assinatura",
        "app_promotion": "Promoção no aplicativo",
        "coupon_title": "Cupom {store}",
        "coupon_amount": "{amount} OFF",
        "coupon_percent": "{percent}% OFF",
        "coupon_minimum": "Em compras acima de {minimum}",
        "coupon_cap": "Desconto máximo de {cap}",
        "coupon_valid_until": "Válido até {date} às {time}",
        "coupon_ended": "Encerrado: o cupom acabou ou venceu.",
    }
)

# Niche tags shown as ``#tag`` (ADR 0032): one per Niche id of config/examples/niches.toml. A Niche
# missing here gets no tag, never its English id.
NICHE_TAGS_PT_BR = MappingProxyType(
    {
        "collectibles": "colecionaveis",
        "notebooks": "notebooks",
        "tablets": "tablets",
        "phones": "celulares",
        "printing_3d": "impressao3d",
        "games": "games",
        "monitors_tvs": "monitores",
        "hardware": "hardware",
        "audio": "audio",
        "peripherals": "perifericos",
        "networking": "redes",
        "power": "energia",
        "furniture": "moveis",
        "smart_home": "casainteligente",
        "tools": "ferramentas",
        "appliances": "eletrodomesticos",
        "fashion": "moda",
        "supplements": "suplementos",
        "kitchen_home": "casaecozinha",
        "beauty": "beleza",
        "toys_baby": "brinquedos",
        "sports": "esportes",
        "automotive": "automotivo",
        "books": "livros",
        "groceries": "mercado",
        "pets": "pets",
        "store_campaigns": "campanhas",
    }
)
