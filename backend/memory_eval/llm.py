"""Usage-aware chat client for the memory benchmark.

Production ``get_llm_client()`` is unchanged. This client records token
usage, caches responses on disk, and stops when ``MAX_BUDGET_USD`` is spent.
A cache hit still reports the stored token counts so a rerun keeps the same
logical cost, and it adds nothing to the budget.
"""

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .pricing import PriceTable


class BudgetExceeded(RuntimeError):
    """Raised when new spend would pass ``MAX_BUDGET_USD``."""

    def __init__(self, spent: float, limit: float):
        super().__init__(
            f"MAX_BUDGET_USD exceeded: spent {spent:.6f} of limit {limit:.6f}"
        )
        self.spent = spent
        self.limit = limit


@dataclass
class Budget:
    """Tracks uncached spend. ``max_usd`` of None disables the cap."""

    max_usd: float | None
    spent: float = 0.0

    def exhausted(self) -> bool:
        return self.max_usd is not None and self.spent >= self.max_usd

    def charge(self, amount: float) -> None:
        """Add ``amount`` after a live call. Raise if the cap is passed."""
        self.spent += amount
        if self.max_usd is not None and self.spent > self.max_usd:
            raise BudgetExceeded(self.spent, self.max_usd)


@dataclass
class ToolCallRequest:
    """A tool call requested by the model."""

    id: str
    name: str
    arguments: dict


@dataclass
class Completion:
    """One chat completion, live or replayed from disk."""

    text: str
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    latency_ms: float = 0.0
    cache_hit: bool = False


def cache_key(
    model: str,
    messages: list[dict],
    tools: list[dict] | None,
    *,
    temperature: float = 0.0,
    seed: int = 0,
) -> str:
    """Hash the model, messages, tools, temperature, and seed.

    Tools and seed are part of the key so an agent step cannot reuse a plain
    answer, and a dataset retry with a seed offset cannot reuse a failed draft.
    """
    payload = json.dumps(
        {
            "model": model,
            "messages": messages,
            "tools": tools,
            "temperature": temperature,
            "seed": seed,
        },
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def budget_from_env() -> Budget:
    """Read ``MAX_BUDGET_USD``. An empty value means no cap."""
    raw = os.getenv("MAX_BUDGET_USD", "").strip()
    if not raw:
        return Budget(max_usd=None)
    return Budget(max_usd=float(raw))


class EvalClient:
    """OpenAI-compatible client with a disk cache and a spend cap."""

    def __init__(
        self,
        *,
        transport,
        pricer: PriceTable,
        cache_dir: Path,
        budget: Budget | None = None,
        temperature: float = 0.0,
        seed: int = 0,
    ):
        self.transport = transport
        self.pricer = pricer
        self.cache_dir = Path(cache_dir)
        self.budget = budget if budget is not None else Budget(max_usd=None)
        self.temperature = temperature
        self.seed = seed
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def complete(
        self,
        *,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        seed: int | None = None,
    ) -> Completion:
        """Return a completion. Replay the disk cache before spending.

        ``seed`` overrides the client seed for one call. Dataset retries pass
        ``base_seed + attempt`` so a failed draft is not reused.
        """
        self.pricer.assert_priced(model)
        used_seed = self.seed if seed is None else seed
        key = cache_key(
            model,
            messages,
            tools,
            temperature=self.temperature,
            seed=used_seed,
        )
        cached = self._load(key)
        if cached is not None:
            cached.cache_hit = True
            return cached
        if self.budget.exhausted():
            raise BudgetExceeded(self.budget.spent, self.budget.max_usd or 0.0)
        started = time.perf_counter()
        completion = self.transport(
            model=model,
            messages=messages,
            tools=tools,
            temperature=self.temperature,
            seed=used_seed,
        )
        completion.latency_ms = (time.perf_counter() - started) * 1000.0
        completion.cache_hit = False
        self._save(key, completion)
        cost = self.pricer.cost(
            model,
            completion.input_tokens,
            completion.output_tokens,
            completion.cached_tokens,
        )
        self.budget.charge(cost)
        return completion

    def _path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _load(self, key: str) -> Completion | None:
        path = self._path(key)
        if not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        tool_calls = [ToolCallRequest(**item) for item in payload.get("tool_calls", [])]
        return Completion(
            text=payload.get("text") or "",
            tool_calls=tool_calls,
            input_tokens=int(payload.get("input_tokens") or 0),
            output_tokens=int(payload.get("output_tokens") or 0),
            cached_tokens=int(payload.get("cached_tokens") or 0),
            latency_ms=float(payload.get("latency_ms") or 0.0),
            cache_hit=True,
        )

    def _save(self, key: str, completion: Completion) -> None:
        payload = asdict(completion)
        payload["cache_hit"] = False
        self._path(key).write_text(json.dumps(payload), encoding="utf-8")


def _cached_tokens(usage: object) -> int:
    details = getattr(usage, "prompt_tokens_details", None)
    if details is None:
        return 0
    cached = getattr(details, "cached_tokens", None)
    if cached is None and isinstance(details, dict):
        cached = details.get("cached_tokens")
    return int(cached or 0)


def completion_from_response(response: object, latency_ms: float) -> Completion:
    """Map an OpenAI SDK chat response onto ``Completion``."""
    choice = response.choices[0]
    message = choice.message
    tool_calls: list[ToolCallRequest] = []
    for call in message.tool_calls or []:
        raw_arguments = call.function.arguments
        if isinstance(raw_arguments, str):
            try:
                arguments = json.loads(raw_arguments) if raw_arguments else {}
            except json.JSONDecodeError:
                arguments = {"_raw": raw_arguments}
        elif isinstance(raw_arguments, dict):
            arguments = raw_arguments
        else:
            arguments = {}
        if not isinstance(arguments, dict):
            arguments = {"_raw": arguments}
        tool_calls.append(
            ToolCallRequest(id=call.id, name=call.function.name, arguments=arguments)
        )
    usage = response.usage
    return Completion(
        text=message.content or "",
        tool_calls=tool_calls,
        input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        cached_tokens=_cached_tokens(usage) if usage is not None else 0,
        latency_ms=latency_ms,
        cache_hit=False,
    )


def build_openai_client():
    """Construct the SDK client selected by ``EVAL_LLM_PROVIDER``.

    ``groq`` uses the existing ``GROQ_API_KEY`` and Groq's OpenAI-compatible
    endpoint. ``azure`` uses the existing Azure OpenAI settings. ``openai``
    uses ``OPENAI_API_KEY``. The deployment or model id is passed per call
    so the writer and the reader can differ.
    """
    from dotenv import load_dotenv

    load_dotenv()
    provider = os.getenv("EVAL_LLM_PROVIDER", "groq").strip().lower()
    base_url = os.getenv("EVAL_LLM_BASE_URL", "").strip() or None
    if provider == "groq":
        from openai import OpenAI

        return OpenAI(
            api_key=_required("GROQ_API_KEY"),
            base_url=base_url or "https://api.groq.com/openai/v1",
        )
    if provider == "azure":
        from openai import AzureOpenAI

        return AzureOpenAI(
            azure_endpoint=_required("AZURE_OPENAI_ENDPOINT"),
            api_key=_required("AZURE_OPENAI_API_KEY"),
            api_version=_required("AZURE_OPENAI_API_VERSION"),
        )
    if provider == "openai":
        from openai import OpenAI

        return OpenAI(api_key=_required("OPENAI_API_KEY"), base_url=base_url)
    raise RuntimeError(
        "EVAL_LLM_PROVIDER must be 'groq', 'azure', or 'openai'. "
        f"Got {provider!r}."
    )


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def openai_transport(client):
    """Return a transport that calls ``client.chat.completions.create``."""

    def transport(*, model: str, messages: list[dict], tools, temperature: float, seed: int):
        kwargs = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "seed": seed,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        started = time.perf_counter()
        response = client.chat.completions.create(**kwargs)
        latency_ms = (time.perf_counter() - started) * 1000.0
        return completion_from_response(response, latency_ms)

    return transport


def eval_client_from_env(*, cache_dir: Path, pricing_path: Path | None = None) -> EvalClient:
    """Build a client from the environment. Used by the CLI, not by tests."""
    from .pricing import load_prices

    return EvalClient(
        transport=openai_transport(build_openai_client()),
        pricer=load_prices(pricing_path),
        cache_dir=cache_dir,
        budget=budget_from_env(),
    )
