"""Plain text for Telegram watch details and suggestion previews."""

from uirasu.domain.money import format_price
from uirasu.domain.watch_evidence import PriceDropEvidence, PriceSummary


def format_watch_evidence(summary: PriceSummary, drop: PriceDropEvidence | None = None) -> str:
    market = summary.variant.market
    coverage = "parcial" if summary.is_partial else "completa"
    text = f"Histórico do anúncio · {summary.window_days} dias"
    text += f" · cobertura {coverage} ({summary.covered_days}/{summary.window_days})"
    if summary.median is None or summary.minimum is None:
        text += " · sem amostras"
    else:
        text += (
            f" · mediana {format_price(summary.median, market)}"
            f" · mínimo {format_price(summary.minimum, market)} · amostras: {summary.sample_count}"
        )
    if drop:
        percent = f"{drop.drop_percent:.1f}".replace(".", ",")
        text += f" · queda de {percent}% sobre a mediana dos {drop.lookback_days} dias anteriores"
    return text
