"""Load model prices and convert token counts into USD.

Prices live only in ``pricing.yaml``. Callers pass a path or a table so
tests can use fixture rates without editing that file.
"""

from dataclasses import dataclass
from pathlib import Path

import yaml

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_PRICING_PATH = PACKAGE_DIR / "pricing.yaml"


class PricingError(RuntimeError):
    """Raised when a model has no row in the price table."""

    def __init__(self, model: str):
        super().__init__(
            f"No price for model {model!r}. Add it to pricing.yaml before a paid run."
        )
        self.model = model


@dataclass(frozen=True)
class ModelPrice:
    """USD per 1,000,000 tokens."""

    input_per_million: float
    cached_input_per_million: float
    output_per_million: float


class PriceTable:
    """Lookup and cost helper backed by a model map."""

    def __init__(self, models: dict[str, ModelPrice]):
        self.models = models

    def assert_priced(self, model: str) -> None:
        if model not in self.models:
            raise PricingError(model)

    def cost(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cached_tokens: int,
    ) -> float:
        """Return USD for one call.

        ``cached_tokens`` is the portion of ``input_tokens`` billed at the
        cached-input rate. Uncached input is ``input_tokens - cached_tokens``.
        """
        self.assert_priced(model)
        price = self.models[model]
        cached = min(max(int(cached_tokens), 0), max(int(input_tokens), 0))
        uncached = max(int(input_tokens) - cached, 0)
        return (
            uncached * price.input_per_million
            + cached * price.cached_input_per_million
            + int(output_tokens) * price.output_per_million
        ) / 1_000_000


def load_prices(path: Path | None = None) -> PriceTable:
    """Load ``models`` from a YAML price table."""
    pricing_path = path or DEFAULT_PRICING_PATH
    raw = yaml.safe_load(pricing_path.read_text(encoding="utf-8")) or {}
    models_raw = raw.get("models") or {}
    if not isinstance(models_raw, dict):
        raise PricingError("pricing.yaml 'models' must be a mapping")
    models: dict[str, ModelPrice] = {}
    for name, row in models_raw.items():
        if not isinstance(row, dict):
            raise PricingError(str(name))
        try:
            models[str(name)] = ModelPrice(
                input_per_million=float(row["input_per_million"]),
                cached_input_per_million=float(row["cached_input_per_million"]),
                output_per_million=float(row["output_per_million"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise PricingError(str(name)) from exc
    return PriceTable(models)
