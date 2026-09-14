import os

from azure.core.credentials import AzureKeyCredential
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SearchableField,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

load_dotenv()


EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"


class AzureSearchIndexConfigError(RuntimeError):
    pass


def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise AzureSearchIndexConfigError(
            f"Missing required environment variable: {name}"
        )
    return value


def get_embedding_dimensions() -> int:
    model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return model.get_sentence_embedding_dimension()


def build_index(index_name: str, embedding_dimensions: int) -> SearchIndex:
    vector_profile_name = "nutriguide-vector-profile"
    vector_algorithm_name = "nutriguide-hnsw"

    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SearchableField(name="content", type=SearchFieldDataType.String),
        SearchableField(name="metadata", type=SearchFieldDataType.String),
        SearchField(
            name="embedding",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=embedding_dimensions,
            vector_search_profile_name=vector_profile_name,
        ),
    ]

    vector_search = VectorSearch(
        algorithms=[
            HnswAlgorithmConfiguration(name=vector_algorithm_name),
        ],
        profiles=[
            VectorSearchProfile(
                name=vector_profile_name,
                algorithm_configuration_name=vector_algorithm_name,
            ),
        ],
    )

    return SearchIndex(
        name=index_name,
        fields=fields,
        vector_search=vector_search,
    )


def main():
    endpoint = required_env("AZURE_SEARCH_ENDPOINT")
    api_key = required_env("AZURE_SEARCH_API_KEY")
    index_name = required_env("AZURE_SEARCH_INDEX_NAME")

    client = SearchIndexClient(
        endpoint=endpoint,
        credential=AzureKeyCredential(api_key),
    )

    dimensions = get_embedding_dimensions()
    index = build_index(index_name, dimensions)
    client.create_or_update_index(index)


if __name__ == "__main__":
    main()
