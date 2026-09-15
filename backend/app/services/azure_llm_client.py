import os

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from openai import AzureOpenAI
from .langsmith_tracing import traceable_if_enabled, wrap_openai_if_enabled

load_dotenv()


class LLMConfigError(RuntimeError):
    pass


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise LLMConfigError(f"Missing required environment variable: {name}")
    return value


def _trace_llm_inputs(inputs: dict) -> dict:
    client = inputs.get("self")
    prompt = inputs.get("prompt", "")
    return {
        "provider": getattr(client, "provider", None),
        "model": getattr(client, "model", None),
        "prompt_preview": prompt[:500],
    }


def _trace_llm_outputs(output: str) -> dict:
    return {"response_preview": output[:500]}


class AzureLLMClient:
    def __init__(self):
        self.deployment = _required_env("AZURE_OPENAI_DEPLOYMENT")
        self.provider = "azure"
        self.model = self.deployment
        client = AzureOpenAI(
            azure_endpoint=_required_env("AZURE_OPENAI_ENDPOINT"),
            api_key=_required_env("AZURE_OPENAI_API_KEY"),
            api_version=_required_env("AZURE_OPENAI_API_VERSION"),
        )
        self.client = wrap_openai_if_enabled(client)

    @traceable_if_enabled(
        name="llm_generate",
        run_type="llm",
        process_inputs=_trace_llm_inputs,
        process_outputs=_trace_llm_outputs,
    )
    def generate(self, prompt: str) -> str:
        try:
            response = self.client.chat.completions.create(
                model=self.deployment,
                messages=[
                    {"role": "user", "content": prompt},
                ],
            )
            return response.choices[0].message.content
        except Exception as exc:
            raise LLMConfigError(
                "Azure OpenAI request failed. Check "
                "AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, "
                "AZURE_OPENAI_DEPLOYMENT, and AZURE_OPENAI_API_VERSION."
            ) from exc


class OpenAILLMClient:
    def __init__(self):
        self.provider = "openai"
        self.model = "openai/gpt-oss-20b"
        self.client = ChatGroq(
            model=self.model,
            api_key=_required_env("GROQ_API_KEY"),
        )

    @traceable_if_enabled(
        name="llm_generate",
        run_type="llm",
        process_inputs=_trace_llm_inputs,
        process_outputs=_trace_llm_outputs,
    )
    def generate(self, prompt: str) -> str:
        response = self.client.invoke(prompt)
        return response.content


def get_llm_client():
    provider = os.getenv("LLM_PROVIDER", "openai").lower()

    if provider == "azure":
        return AzureLLMClient()

    if provider == "openai":
        return OpenAILLMClient()

    raise LLMConfigError(
        f"Unsupported LLM_PROVIDER '{provider}'. Expected 'openai' or 'azure'."
    )
