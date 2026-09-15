import os

from dotenv import load_dotenv

load_dotenv()


def langsmith_enabled() -> bool:
    tracing = os.getenv("LANGSMITH_TRACING", "").lower() in {"1", "true", "yes", "on"}
    return tracing and bool(os.getenv("LANGSMITH_API_KEY"))


def traceable_if_enabled(name: str, run_type: str = "chain", **kwargs):
    def decorator(func):
        if not langsmith_enabled():
            return func

        try:
            from langsmith import traceable
        except ImportError:
            return func

        try:
            return traceable(name=name, run_type=run_type, **kwargs)(func)
        except TypeError:
            return traceable(name=name, run_type=run_type)(func)

    return decorator


def wrap_openai_if_enabled(client):
    if not langsmith_enabled():
        return client

    try:
        from langsmith.wrappers import wrap_openai
    except ImportError:
        return client

    return wrap_openai(client)
