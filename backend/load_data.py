import ast
import os
from pathlib import Path

import chromadb
import pandas as pd
from sentence_transformers import SentenceTransformer
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from tqdm import tqdm

from app.db.models import Recipe
from app.db.session import SessionLocal


DATA_FILE_PATH = Path(os.getenv("RECIPES_CSV_PATH", "recipes.csv"))
MODEL_NAME = os.getenv("EMBEDDING_MODEL_NAME", "all-MiniLM-L6-v2")
CHROMA_PATH = os.getenv("CHROMA_PATH", "chroma_db")
CHROMA_COLLECTION_NAME = os.getenv("CHROMA_COLLECTION_NAME", "recipes")
CHROMA_BATCH_SIZE = int(os.getenv("CHROMA_BATCH_SIZE", os.getenv("INGEST_BATCH_SIZE", "512")))
DB_BATCH_SIZE = int(os.getenv("INGEST_DB_BATCH_SIZE", "1000"))
EMBEDDING_BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "64"))

REQUIRED_COLUMNS = {
    "id",
    "name",
    "minutes",
    "tags",
    "n_steps",
    "n_ingredients",
    "description",
    "ingredients",
    "nutrition",
    "steps",
}

NUTRITION_COLUMNS = [
    "calories",
    "total_fat_pdv",
    "sugar_pdv",
    "sodium_pdv",
    "protein_pdv",
    "saturated_fat_pdv",
    "carbohydrates_pdv",
]


def parse_nutrition(nutrition_str):
    try:
        values = ast.literal_eval(nutrition_str)
    except (ValueError, SyntaxError):
        values = []

    values = list(values) if isinstance(values, (list, tuple)) else []
    values = values[: len(NUTRITION_COLUMNS)]
    values.extend([None] * (len(NUTRITION_COLUMNS) - len(values)))
    return pd.Series(values, index=NUTRITION_COLUMNS)


def clean_tags(tags_str):
    try:
        return tags_str.replace("[", "").replace("]", "").replace("'", "").replace("-", " ").replace(", ", " ")
    except AttributeError:
        return ""


def normalize_optional(value):
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        return value.item()
    return value


def load_recipes() -> pd.DataFrame:
    if not DATA_FILE_PATH.exists():
        raise FileNotFoundError(f"Recipe dataset not found: {DATA_FILE_PATH}")

    print(f"Loading data from {DATA_FILE_PATH}...")
    df = pd.read_csv(DATA_FILE_PATH)

    missing_columns = REQUIRED_COLUMNS.difference(df.columns)
    if missing_columns:
        missing = ", ".join(sorted(missing_columns))
        raise ValueError(f"recipes.csv is missing required columns: {missing}")

    df = df[list(REQUIRED_COLUMNS)].copy()
    nutrition_df = df["nutrition"].apply(parse_nutrition)
    df = pd.concat([df.drop("nutrition", axis=1), nutrition_df], axis=1)

    df["id"] = pd.to_numeric(df["id"], errors="coerce")
    df = df.dropna(subset=["id", "name"])
    df["id"] = df["id"].astype(int)
    df = df.drop_duplicates(subset=["id"], keep="last")

    df["embedding_text"] = (
        df["name"].fillna("")
        + ". Tags: "
        + df["tags"].apply(clean_tags).fillna("")
        + ". Description: "
        + df["description"].fillna("")
        + ". Ingredients: "
        + df["ingredients"].str.replace(r"[\[\]']", "", regex=True).fillna("")
    )
    df["chroma_document"] = (
        df["name"].fillna("")
        + ". "
        + df["description"].fillna("").str.slice(0, 500)
    )

    print(f"Prepared {len(df)} unique recipes.")
    return df


def recipe_record(row: pd.Series) -> dict:
    return {
        "id": int(row["id"]),
        "name": normalize_optional(row["name"]),
        "minutes": normalize_optional(row["minutes"]),
        "tags": normalize_optional(row["tags"]),
        "n_steps": normalize_optional(row["n_steps"]),
        "n_ingredients": normalize_optional(row["n_ingredients"]),
        "ingredients": normalize_optional(row["ingredients"]),
        "description": normalize_optional(row["description"]),
        "steps": normalize_optional(row["steps"]),
        "calories": normalize_optional(row["calories"]),
        "total_fat_pdv": normalize_optional(row["total_fat_pdv"]),
        "sugar_pdv": normalize_optional(row["sugar_pdv"]),
        "sodium_pdv": normalize_optional(row["sodium_pdv"]),
        "protein_pdv": normalize_optional(row["protein_pdv"]),
        "saturated_fat_pdv": normalize_optional(row["saturated_fat_pdv"]),
        "carbohydrates_pdv": normalize_optional(row["carbohydrates_pdv"]),
    }


def upsert_postgres(df: pd.DataFrame, db: Session) -> None:
    print(f"Bulk upserting recipes into PostgreSQL in batches of {DB_BATCH_SIZE}...")
    records = [recipe_record(row) for _, row in df.iterrows()]

    update_columns = {
        column.name: getattr(insert(Recipe).excluded, column.name)
        for column in Recipe.__table__.columns
        if column.name != "id"
    }

    for start in tqdm(range(0, len(records), DB_BATCH_SIZE), desc="PostgreSQL"):
        batch = records[start : start + DB_BATCH_SIZE]
        statement = insert(Recipe).values(batch)
        statement = statement.on_conflict_do_update(
            index_elements=[Recipe.id],
            set_=update_columns,
        )
        db.execute(statement)
        db.commit()

    print("PostgreSQL bulk upsert complete.")


def upsert_chromadb(df: pd.DataFrame) -> None:
    print(f"Loading embedding model: {MODEL_NAME}")
    model = SentenceTransformer(MODEL_NAME)

    print(f"Opening ChromaDB collection: {CHROMA_COLLECTION_NAME}")
    chroma_client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = chroma_client.get_or_create_collection(name=CHROMA_COLLECTION_NAME)

    records = df.to_dict("records")
    print(f"Upserting ChromaDB embeddings in batches of {CHROMA_BATCH_SIZE}...")
    for start in tqdm(range(0, len(records), CHROMA_BATCH_SIZE), desc="ChromaDB"):
        batch = records[start : start + CHROMA_BATCH_SIZE]
        embedding_inputs = [record["embedding_text"] for record in batch]
        documents = [record["chroma_document"] for record in batch]
        embeddings = model.encode(
            embedding_inputs,
            batch_size=EMBEDDING_BATCH_SIZE,
            show_progress_bar=False,
        ).tolist()
        ids = [str(record["id"]) for record in batch]
        metadatas = [
            {
                "recipe_id": int(record["id"]),
                "name": normalize_optional(record["name"]) or "",
            }
            for record in batch
        ]

        collection.upsert(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
        )

    print(f"ChromaDB upsert complete. Collection count: {collection.count()}")


def main() -> None:
    df = load_recipes()
    db = SessionLocal()
    try:
        upsert_postgres(df, db)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    upsert_chromadb(df)
    print("\n--- Recipe ingestion complete. ---")


if __name__ == "__main__":
    main()