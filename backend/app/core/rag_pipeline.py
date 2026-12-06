# Logic for the RAG system (VectorDB + LLM)
import re
from time import perf_counter

import chromadb
from sentence_transformers import SentenceTransformer
from sqlalchemy.orm import Session
from ..db.models import Recipe
from ..services.azure_llm_client import get_llm_client
from ..services.langsmith_tracing import traceable_if_enabled


OFF_TOPIC_RESPONSE = (
    "I'm here to help with recipes, nutrition, meal ideas, and diet goals. "
    "Please ask me something food or nutrition related."
)

NUTRITION_QUERY_KEYWORDS = {
    "recipe",
    "recipes",
    "meal",
    "meals",
    "food",
    "foods",
    "cook",
    "cooking",
    "bake",
    "breakfast",
    "lunch",
    "dinner",
    "snack",
    "ingredient",
    "ingredients",
    "calorie",
    "calories",
    "protein",
    "carb",
    "carbs",
    
    "fat",
    "fiber",
    "nutrition",
    "nutrient",
    "diet",
    "healthy",
    "health",
    "weight",
    "vegan",
    "vegetarian",
    "keto",
    "low-carb",
    "gluten",
    "allergy",
    "substitute",
    "substitution",
    "sugar",
    "sodium",
    "cholesterol",
    "serving",
    "portion",
    "plan",
    "hungry",
    "eat",
    "eating",
    "drink",
    "beverage",
    "beverages",
    "egg",
    "eggs",
    "onion",
    "onions",
    "veggie",
    "veggies",
    "vegetable",
    "vegetables",
    "fruit",
    "fruits",
    "chicken",
    "fish",
    "meat",
    "beef",
    "pork",
    "turkey",
    "seafood",
    "shrimp",
    "rice",
    "pasta",
    "noodle",
    "noodles",
    "bread",
    "oats",
    "oatmeal",
    "salad",
    "soup",
    "cheese",
    "milk",
    "yogurt",
    "tomato",
    "tomatoes",
    "potato",
    "potatoes",
    "bean",
    "beans",
    "lentil",
    "lentils",
    "tofu",
    "paneer",
    "idli",
    "idlis",
    "dosa",
    "sambar",
    "chutney",
    "dairy",
    "lactose",
    "intolerant",
    "intolerance",
    "allergic",
    "allergen",
    "restriction",
    "restrictions",
    "dietary",
    "diabetic",
    "diabetes",
    "celiac",
    "gluten-free",
    "dairy-free",
    "lactose-free",
    "nut",
    "nuts",
    "peanut",
    "peanuts",
    "soy",
}

CONVERSATIONAL_QUERY_KEYWORDS = {
    "hi",
    "hello",
    "hey",
    "help",
    "thanks",
    "thank",
}

FOLLOW_UP_QUERY_KEYWORDS = {
    "it",
    "that",
    "this",
    "they",
    "them",
    "make",
    "add",
    "adding",
    "also",
    "option",
    "options",
    "based",
    "only",
    "with",
    "without",
    "modify",
    "change",
    "replace",
    "instead",
    "spicy",
    "spicier",
    "sweet",
    "healthier",
    "less",
    "more",
    "allergic",
    "intolerant",
    "cannot",
    "cant",
    "don't",
    "dont",
}


def is_food_or_nutrition_query(query: str, chat_history: list | None = None) -> bool:
    normalized_query = query.lower().strip()
    words = set(re.findall(r"[a-z]+(?:-[a-z]+)?", normalized_query))

    if words & NUTRITION_QUERY_KEYWORDS:
        return True

    if len(words) <= 3 and words & CONVERSATIONAL_QUERY_KEYWORDS:
        return True

    has_prior_bot_context = any(
        getattr(message, "sender", None) == "bot" for message in (chat_history or [])
    )
    return has_prior_bot_context and bool(words & FOLLOW_UP_QUERY_KEYWORDS)


def _recipe_trace_payload(recipe: Recipe) -> dict:
    return {
        "id": recipe.id,
        "name": recipe.name,
        "calories": recipe.calories,
        "minutes": recipe.minutes,
    }


def _trace_retrieval_inputs(inputs: dict) -> dict:
    return {
        "query": inputs.get("query"),
        "top_k": inputs.get("top_k", 5),
    }


def _trace_retrieval_outputs(outputs: list[Recipe]) -> dict:
    return {
        "retrieved_count": len(outputs),
        "recipes": [_recipe_trace_payload(recipe) for recipe in outputs],
    }


def _trace_direct_lookup_inputs(inputs: dict) -> dict:
    return {"query": inputs.get("query")}


def _trace_direct_lookup_outputs(output: Recipe | None) -> dict:
    return {
        "found": output is not None,
        "recipe": _recipe_trace_payload(output) if output else None,
    }


def _trace_direct_pattern_inputs(inputs: dict) -> dict:
    return {"query": inputs.get("query")}


def _trace_direct_pattern_outputs(output: str) -> dict:
    return {"search_pattern": output}


def _trace_connection_checkout_inputs(inputs: dict) -> dict:
    return {"operation": "db_connection_checkout"}


def _trace_connection_checkout_outputs(output: str) -> dict:
    return {"status": output}


def _trace_direct_query_build_inputs(inputs: dict) -> dict:
    return {"search_pattern": inputs.get("search_pattern")}


def _trace_direct_query_build_outputs(output) -> dict:
    try:
        statement_preview = str(
            output.statement.compile(compile_kwargs={"literal_binds": False})
        )
    except Exception as exc:
        statement_preview = f"Unable to compile statement preview: {exc}"

    return {
        "query_type": type(output).__name__,
        "statement_preview": statement_preview[:500],
    }


def _trace_direct_query_execute_inputs(inputs: dict) -> dict:
    return {"operation": "query.first"}


def _trace_direct_query_execute_outputs(output: Recipe | None) -> dict:
    return {
        "found": output is not None,
        "recipe": _recipe_trace_payload(output) if output else None,
    }


def _trace_embedding_inputs(inputs: dict) -> dict:
    return {"query": inputs.get("query")}


def _trace_embedding_outputs(output: list[float]) -> dict:
    return {"embedding_dimensions": len(output)}


def _trace_chroma_query_inputs(inputs: dict) -> dict:
    query_embedding = inputs.get("query_embedding") or []
    return {
        "embedding_dimensions": len(query_embedding),
        "top_k": inputs.get("top_k"),
    }


def _trace_chroma_query_outputs(output: dict) -> dict:
    ids = output.get("ids", [[]])[0]
    distances = output.get("distances", [[]])[0]
    return {
        "matched_count": len(ids),
        "recipe_ids": ids,
        "distances": distances,
    }


def _trace_parse_ids_inputs(inputs: dict) -> dict:
    results = inputs.get("results") or {}
    return {"raw_ids": results.get("ids", [[]])[0]}


def _trace_parse_ids_outputs(output: list[int]) -> dict:
    return {
        "parsed_count": len(output),
        "recipe_ids": output,
    }


def _trace_db_fetch_inputs(inputs: dict) -> dict:
    recipe_ids = inputs.get("recipe_ids") or []
    return {
        "recipe_count": len(recipe_ids),
        "recipe_ids": recipe_ids,
    }


def _trace_db_fetch_outputs(outputs: list[Recipe]) -> dict:
    return {
        "fetched_count": len(outputs),
        "recipes": [_recipe_trace_payload(recipe) for recipe in outputs],
    }


def _trace_generation_inputs(inputs: dict) -> dict:
    recipes = inputs.get("context_recipes") or []
    return {
        "query": inputs.get("query"),
        "user_goal": inputs.get("user_goal"),
        "context_recipe_count": len(recipes),
        "context_recipes": [_recipe_trace_payload(recipe) for recipe in recipes],
    }


def _trace_generation_outputs(output: str) -> dict:
    return {"response_preview": output[:500]}

class RAGPipeline:
    def __init__(self, model_name: str = "all-MiniLM-L6-v2", device: str = "cpu", chroma_collection_name: str = "recipes", chroma_path: str = "chroma_db"):
        print("Initializing RAG Pipeline...")

        self.model = SentenceTransformer(model_name, device=device)

        self.chroma_client = chromadb.PersistentClient(path=chroma_path)
        self.collection = self.chroma_client.get_or_create_collection(name=chroma_collection_name)

        self.llm = get_llm_client()
        print("RAG Pipeline initialized.")


    # Perform embedding -> query -> retrieve
    @traceable_if_enabled(
        name="retrieval",
        run_type="retriever",
        process_inputs=_trace_retrieval_inputs,
        process_outputs=_trace_retrieval_outputs,
    )
    def search_recipes(self, query: str, db: Session, top_k: int = 5):
        direct_hit = self._find_direct_hit(query, db)
        if direct_hit:
            print(f"Direct hit found for query: {query}")
            return [direct_hit]
        
        print(f"No direct hit. Performing vector search for query: {query}")
        query_embedding = self._embed_query(query)
        results = self._query_chroma(query_embedding, top_k)
        recipe_ids = self._parse_chroma_recipe_ids(results)
        if not recipe_ids:
            return []

        return self._fetch_recipes_by_ids(recipe_ids, db)

    @traceable_if_enabled(
        name="retrieval_direct_lookup",
        run_type="retriever",
        process_inputs=_trace_direct_lookup_inputs,
        process_outputs=_trace_direct_lookup_outputs,
    )
    def _find_direct_hit(self, query: str, db: Session) -> Recipe | None:
        start_time = perf_counter()
        search_pattern = self._build_direct_lookup_pattern(query)
        self._checkout_direct_lookup_connection(db)
        lookup_query = self._build_direct_lookup_query(db, search_pattern)
        result = self._execute_direct_lookup_query(lookup_query)
        elapsed_ms = (perf_counter() - start_time) * 1000
        print(
            f"RETRIEVAL_TIMING step=direct_lookup elapsed_ms={elapsed_ms:.2f} "
            f"found={result is not None}"
        )
        return result

    @traceable_if_enabled(
        name="retrieval_direct_lookup_pattern",
        run_type="chain",
        process_inputs=_trace_direct_pattern_inputs,
        process_outputs=_trace_direct_pattern_outputs,
    )
    def _build_direct_lookup_pattern(self, query: str) -> str:
        return f'%{query}%'

    @traceable_if_enabled(
        name="retrieval_direct_lookup_connection_checkout",
        run_type="tool",
        process_inputs=_trace_connection_checkout_inputs,
        process_outputs=_trace_connection_checkout_outputs,
    )
    def _checkout_direct_lookup_connection(self, db: Session) -> str:
        start_time = perf_counter()
        db.connection()
        elapsed_ms = (perf_counter() - start_time) * 1000
        print(
            "RETRIEVAL_TIMING step=direct_lookup_connection_checkout "
            f"elapsed_ms={elapsed_ms:.2f}"
        )
        return "checked_out"

    @traceable_if_enabled(
        name="retrieval_direct_lookup_query_build",
        run_type="chain",
        process_inputs=_trace_direct_query_build_inputs,
        process_outputs=_trace_direct_query_build_outputs,
    )
    def _build_direct_lookup_query(self, db: Session, search_pattern: str):
        return db.query(Recipe).filter(Recipe.name.ilike(search_pattern))

    @traceable_if_enabled(
        name="retrieval_direct_lookup_query_execute",
        run_type="retriever",
        process_inputs=_trace_direct_query_execute_inputs,
        process_outputs=_trace_direct_query_execute_outputs,
    )
    def _execute_direct_lookup_query(self, lookup_query) -> Recipe | None:
        start_time = perf_counter()
        result = lookup_query.first()
        elapsed_ms = (perf_counter() - start_time) * 1000
        print(
            f"RETRIEVAL_TIMING step=direct_lookup_query_execute elapsed_ms={elapsed_ms:.2f} "
            f"found={result is not None}"
        )
        return result

    @traceable_if_enabled(
        name="retrieval_query_embedding",
        run_type="embedding",
        process_inputs=_trace_embedding_inputs,
        process_outputs=_trace_embedding_outputs,
    )
    def _embed_query(self, query: str) -> list[float]:
        return self.model.encode(query).tolist()

    @traceable_if_enabled(
        name="retrieval_chroma_query",
        run_type="retriever",
        process_inputs=_trace_chroma_query_inputs,
        process_outputs=_trace_chroma_query_outputs,
    )
    def _query_chroma(self, query_embedding: list[float], top_k: int) -> dict:
        start_time = perf_counter()
        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=top_k,
        )
        elapsed_ms = (perf_counter() - start_time) * 1000
        matched_count = len(results.get("ids", [[]])[0])
        print(
            f"RETRIEVAL_TIMING step=chroma_query elapsed_ms={elapsed_ms:.2f} "
            f"matched_count={matched_count}"
        )
        return results

    @traceable_if_enabled(
        name="retrieval_parse_ids",
        run_type="parser",
        process_inputs=_trace_parse_ids_inputs,
        process_outputs=_trace_parse_ids_outputs,
    )
    def _parse_chroma_recipe_ids(self, results: dict) -> list[int]:
        recipe_ids_str = results.get('ids', [[]])[0]
        return [int(id_str) for id_str in recipe_ids_str]

    @traceable_if_enabled(
        name="retrieval_db_fetch",
        run_type="retriever",
        process_inputs=_trace_db_fetch_inputs,
        process_outputs=_trace_db_fetch_outputs,
    )
    def _fetch_recipes_by_ids(self, recipe_ids: list[int], db: Session) -> list[Recipe]:
        return db.query(Recipe).filter(Recipe.id.in_(recipe_ids)).all()

    @traceable_if_enabled(
        name="generation",
        run_type="chain",
        process_inputs=_trace_generation_inputs,
        process_outputs=_trace_generation_outputs,
    )
    def generate_response(self, query: str, context_recipes: list, user_goal: str, chat_history: list, history_override: str | None = None) -> str:
        context_str = ""
        for recipe in context_recipes:
            context_str += f"--- Recipe: {recipe.name} ---\n"
            context_str += f"Minutes: {recipe.minutes}\n"
            context_str += f"Calories: {recipe.calories}\n"
            context_str += f"Description: {recipe.description}\n\n"

        if history_override is None:
            history_str = "\n".join([f"{msg.sender}: {msg.message}" for msg in chat_history])
        else:
            history_str = history_override


        prompt = f"""
        You are NutriGuide, a friendly and expert nutrition assistant. Your goal is to help the user achieve their health objectives.

        **User's Health Goal:** {user_goal.replace('_', ' ')}

        **Instructions:**
        1.  Analyze the user's latest question in the context of the entire CHAT HISTORY.
        2.  **General Search:** If the user is asking for a new type of recipe, use the retrieved RECIPE CONTEXT to suggest the best options that align with the user's health goal.
        3.  **Modification Request:** If the user asks to **modify** the most recently discussed recipe (e.g., "make it vegan," "what can I use instead of chicken?"), use the CHAT HISTORY to identify that recipe and its ingredients. Then, use your general culinary knowledge to suggest a suitable substitution and explain how to adapt the recipe.
        4.  If the user asks about anything outside recipes, food, nutrition, meal planning, or diet goals, politely say you can only help with food and nutrition topics.
        5.  Format your response clearly using Markdown.

        **CHAT HISTORY (for context):**
        {history_str}

        **RECIPE CONTEXT (from a new search, may be empty if this is a follow-up question):**
        {context_str}

        **User's Latest Question:**
        {query}

        **ASSISTANT'S RESPONSE:
        """
        return self.llm.generate(prompt)

rag_system = RAGPipeline()