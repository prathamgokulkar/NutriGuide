import os

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langsmith.wrappers import wrap_openai
from openai import AzureOpenAI

load_dotenv()


class LLMConfigError(RuntimeError):
    pass


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise LLMConfigError(f"Missing required environment variable: {name}")
    return value


class AzureLLMClient:
    def __init__(self):
        self.deployment = _required_env("AZURE_OPENAI_DEPLOYMENT")
        self.client = wrap_openai(AzureOpenAI(
            azure_endpoint=_required_env("AZURE_OPENAI_ENDPOINT"),
            api_key=_required_env("AZURE_OPENAI_API_KEY"),
            api_version=_required_env("AZURE_OPENAI_API_VERSION"),
        ))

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
        self.client = ChatGroq(
            model="openai/gpt-oss-20b",
            api_key=_required_env("GROQ_API_KEY"),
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
