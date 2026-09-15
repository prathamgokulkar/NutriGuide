import json
import os

from dotenv import load_dotenv
from .langsmith_tracing import traceable_if_enabled

load_dotenv()


class VectorStoreConfigError(RuntimeError):
    pass


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise VectorStoreConfigError(f"Missing required environment variable: {name}")
    return value


def _trace_upsert_inputs(inputs: dict) -> dict:
    docs = inputs.get("docs") or []
    embeddings = inputs.get("embeddings") or []
    return {
        "document_count": len(docs),
        "embedding_count": len(embeddings),
    }


def _trace_query_inputs(inputs: dict) -> dict:
    embedding = inputs.get("embedding") or []
    return {
        "top_k": inputs.get("top_k"),
        "embedding_dimensions": len(embedding),
    }


def _trace_query_outputs(output: dict) -> dict:
    ids = output.get("ids", [[]])[0]
    return {
        "retrieved_count": len(ids),
        "ids": ids,
    }


class AzureVectorStore:
    def __init__(self):
        try:
            from azure.core.credentials import AzureKeyCredential
            from azure.search.documents import SearchClient
        except ImportError as exc:
            raise VectorStoreConfigError(
                "Missing Azure AI Search SDK. Install azure-search-documents."
            ) from exc

        self.client = SearchClient(
            endpoint=_required_env("AZURE_SEARCH_ENDPOINT"),
            index_name=_required_env("AZURE_SEARCH_INDEX_NAME"),
            credential=AzureKeyCredential(_required_env("AZURE_SEARCH_API_KEY")),
        )

    @traceable_if_enabled(
        name="azure_search_upsert",
        run_type="retriever",
        process_inputs=_trace_upsert_inputs,
    )
    def upsert_documents(self, docs, embeddings):
        if len(docs) != len(embeddings):
            raise ValueError("docs and embeddings must have the same length")

        documents = [
            self._build_search_document(doc, embedding)
            for doc, embedding in zip(docs, embeddings)
        ]
        return self.client.merge_or_upload_documents(documents=documents)

    @traceable_if_enabled(
        name="azure_search_retrieval",
        run_type="retriever",
        process_inputs=_trace_query_inputs,
        process_outputs=_trace_query_outputs,
    )
    def query_vector_store(self, embedding, top_k):
        try:
            from azure.search.documents.models import VectorizedQuery
        except ImportError as exc:
            raise VectorStoreConfigError(
                "Missing Azure AI Search SDK. Install azure-search-documents."
            ) from exc

        vector_query = VectorizedQuery(
            vector=embedding,
            k_nearest_neighbors=top_k,
            fields="embedding",
        )

        results = self.client.search(
            search_text=None,
            vector_queries=[vector_query],
            select=["id", "content", "metadata"],
        )

        ids = []
        documents = []
        metadatas = []

        for result in results:
            ids.append(result["id"])
            documents.append(result.get("content"))
            metadata = result.get("metadata")
            metadatas.append(json.loads(metadata) if metadata else {})

        return {
            "ids": [ids],
            "documents": [documents],
            "metadatas": [metadatas],
        }

    def _build_search_document(self, doc, embedding):
        if isinstance(doc, dict):
            doc_id = doc.get("id")
            content = (
                doc.get("content")
                or doc.get("text")
                or doc.get("document")
                or doc.get("name")
                or ""
            )
            metadata = doc.get("metadata", {})
        else:
            doc_id = getattr(doc, "id", None)
            content = getattr(doc, "content", None) or getattr(doc, "name", "")
            metadata = getattr(doc, "metadata", {})

        if doc_id is None:
            raise ValueError("Each document must include an id")

        return {
            "id": str(doc_id),
            "content": content,
            "metadata": json.dumps(metadata),
            "embedding": embedding,
        }


class ChromaVectorStore:
    def __init__(self):
        import chromadb

        chroma_path = os.getenv("CHROMA_PATH", "chroma_db")
        collection_name = os.getenv("CHROMA_COLLECTION_NAME", "recipes")
        self.client = chromadb.PersistentClient(path=chroma_path)
        self.collection = self.client.get_collection(name=collection_name)

    def upsert_documents(self, docs, embeddings):
        ids = [
            str(doc["id"] if isinstance(doc, dict) else getattr(doc, "id"))
            for doc in docs
        ]
        documents = [
            doc.get("content", "") if isinstance(doc, dict) else getattr(doc, "content", "")
            for doc in docs
        ]
        metadatas = [
            doc.get("metadata", {}) if isinstance(doc, dict) else getattr(doc, "metadata", {})
            for doc in docs
        ]

        return self.collection.upsert(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
        )

    def query_vector_store(self, embedding, top_k):
        return self.collection.query(query_embeddings=[embedding], n_results=top_k)


# TODO: Staged for Azure Search cutover; search_recipes() still calls ChromaDB directly.
def get_vector_store():
    provider = os.getenv("VECTOR_PROVIDER", "chromadb").lower()

    if provider == "azure":
        return AzureVectorStore()

    if provider == "chromadb":
        return ChromaVectorStore()

    raise VectorStoreConfigError(
        f"Unsupported VECTOR_PROVIDER '{provider}'. Expected 'chromadb' or 'azure'."
    )


def upsert_documents(docs, embeddings):
    return get_vector_store().upsert_documents(docs, embeddings)


def query_vector_store(embedding, top_k):
    return get_vector_store().query_vector_store(embedding, top_k)
