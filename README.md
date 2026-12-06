# NutriGuide - AI-Powered Personalized Nutrition & Recipe Assistant

A full-stack web application demonstrating advanced RAG (Retrieval-Augmented Generation) techniques, personalized user experiences, and modern web architecture.

[![Watch Demo](./assets/dashboard.png)](https://drive.google.com/file/d/1Cob_HHlevTKpgNGs3F-8hw6CdpClRBuE/view?usp=sharing)

Watch the demo here!
---

## Overview

NutriGuide is more than just a recipe finder. It's an intelligent assistant designed to help users achieve their health goals (like weight loss or muscle gain) by providing personalized nutritional guidance and recipe suggestions through a conversational interface.

This project showcases the integration of:

- **Conversational AI:** Using Large Language Models (LLMs) and RAG for natural language understanding and recipe generation/modification.
- **Personalization:** Calculating individual nutritional needs (BMR, TDEE, Macros) and tailoring suggestions accordingly.
- **Full-Stack Development:** Utilizing a modern stack with a Next.js frontend and a FastAPI backend.
- **Data Management:** Handling user data, recipe databases, and chat history.

---

## Key Features

### 1.Secure User Authentication
Full signup/login system using NextAuth.js (Credentials & Google OAuth).

### 2.Personalized Onboarding
Collects user stats (height, weight, age, activity level) and health goals to calculate TDEE and Macro targets using the Nutrition Engine.

### 3.Conversational AI Assistant (RAG Powered)
- Users chat in natural language (e.g., "Find a low-carb vegetarian dinner under 500 calories").
- **Retrieval:** Uses local Sentence Transformers embeddings with ChromaDB for the active local vector store. Azure AI Search is staged behind a provider factory for future cutover.
- **Augmentation:** Fetches full recipe details from the PostgreSQL application database.
- **Generation:** Uses a provider factory so local/Groq-backed generation and Azure OpenAI generation can be switched via environment variables.
- **Contextual Memory:** Remembers chat history to handle follow-up questions and modification requests (e.g., "Can you make that vegan?").

### 4.Interactive Dashboard
- Visualizes daily nutritional intake (calories, protein, carbs, fats) against personalized goals using Chart.js.
- Updates in real-time as users log meals.

### 5.Recipe Exploration Page
- Visually browse recipes with filtering (search, max time, max calories) and pagination.
- Links to detailed recipe view.

### 6.Detailed Recipe View
Displays full ingredients and steps for a selected recipe.

### 7.One-Click Meal Logging
Users can log meals directly from the recipe page, automatically updating their dashboard.

---

## Screenshots / GIF Demo

Include high-quality screenshots or short GIFs showcasing the main UI components here. Suggested views:

###  Login / Signup
![Login Page](./assets/signup.png)

###  Onboarding Form
![Onboarding Form](./assets/onboarding.png)

###  Dashboard
![Dashboard](./assets/dashboard.png)

###  Chat Interface
![Chat Interface](./assets/chat_interface.png)

###  Recipe Exploration
![Recipe Page](./assets/recipe_search.png)

###  Detailed Recipe View
![Detailed Recipe](./assets/recipe_details.png)

---

## Tech Stack

1.**Frontend:** Next.js (App Router), React, Tailwind CSS, daisyUI, Chart.js, Framer Motion, react-markdown

2.**Backend:** FastAPI, Python, SQLAlchemy

3.**AI / RAG:**
- LLM: Provider-based generation using `LLM_PROVIDER=openai|azure`
- Local generation path: Groq-backed model currently configured as `openai/gpt-oss-20b`
- Azure generation path: Azure OpenAI via the `openai` Python SDK's `AzureOpenAI` client
- Embeddings: `all-MiniLM-L6-v2` through local Sentence Transformers
- Active local vector store: ChromaDB
- Staged Azure vector store: Azure AI Search via `VECTOR_PROVIDER=chromadb|azure`
- Observability: LangSmith tracing for generation and retrieval paths
- Orchestration: LangChain / LangSmith tracing utilities
- Authentication: NextAuth.js (Credentials & Google OAuth)

4.**Databases:**
- Application Data: PostgreSQL
- Authentication Data: MongoDB (via NextAuth adapter)

5.**Deployment / Runtime:** Docker Compose for local development, with Azure services being added one layer at a time.

---

## 🐳 Running with Docker (Recommended)

The entire stack (PostgreSQL, MongoDB, FastAPI backend, Next.js frontend) runs with a single command.

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed and running

### 1. Set up secrets

```bash
# Root .env (for docker-compose frontend secrets)
cp .env.example .env

# Backend secrets (API keys)
cp backend/.env.example backend/.env
```

Edit `.env` and `backend/.env` with your local values:
- `.env`: Add `NEXTAUTH_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`
- `backend/.env`: Add `DATABASE_URL`, `LLM_PROVIDER`, `VECTOR_PROVIDER`, `GROQ_API_KEY`, and optional LangSmith/Azure values

For the current local setup, keep Azure services disabled:

```env
LLM_PROVIDER=openai
VECTOR_PROVIDER=chromadb
```

LangSmith tracing is optional. Use the current LangSmith env names:

```env
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=nutriguide-azure
```

### 2. Start everything

```bash
docker compose up --build
```

On the **first run**, the backend installs the Python ML stack and pre-caches the Sentence Transformers model. The Dockerfile installs CPU-only PyTorch to avoid downloading CUDA/GPU packages. This can still take time on slow networks, but subsequent starts use Docker cache.

### 3. Initialize the database (first run only)

After containers are running, create the PostgreSQL tables and load the recipe dataset:

```bash
# Create tables
docker compose exec backend python create_db.py

# Load recipe data (requires recipes.csv in backend/)
docker compose exec backend python load_data.py
```

### 4. Access the app

| Service | URL |
|---|---|
| 🌐 Frontend | http://localhost:3000 |
| ⚡ Backend API | http://localhost:8000 |
| 📚 API Docs (Swagger) | http://localhost:8000/docs |

### 5. Stop & data management

```bash
docker compose down          # Stop containers (data persists in volumes)
docker compose down -v       # Stop + delete all data volumes (clean slate)
```

---

## Azure Migration Status

The Azure migration is being layered in without breaking the working local path.

### Layer 1: Azure OpenAI
- Added an Azure OpenAI client using `AzureOpenAI`.
- Added `get_llm_client()` so generation can switch with `LLM_PROVIDER=openai|azure`.
- The existing local generation path remains available.

### Layer 2: Azure AI Search
- Added an Azure AI Search vector-store wrapper.
- Added `get_vector_store()` with `VECTOR_PROVIDER=chromadb|azure`.
- ChromaDB remains the active local retrieval path.
- Azure AI Search is staged but not yet wired into `RAGPipeline.search_recipes()`.

### Layer 3: LangSmith Tracing
- Added LangSmith tracing env vars.
- Azure OpenAI SDK calls are wrapped with LangSmith's OpenAI wrapper.
- Current ChromaDB retrieval is traced through `RAGPipeline.search_recipes()`.
- Azure AI Search wrapper methods are trace-ready for the future cutover.

---



This project utilizes a decoupled, microservices-style architecture:

- **Next.js Frontend (Vercel Concept):** Handles all user interface rendering and manages authentication state via NextAuth.js.
- **FastAPI Backend (Render/Koyeb Concept):** A dedicated, lightweight service responsible for:
  - User profile management (goals, stats)
  - Nutritional calculations
  - Orchestrating the RAG pipeline (calling embedding API, vector store, fetching data, prompting LLM)
  - Managing meal logs and chat history

**External / Service Backends:**
- PostgreSQL: Stores structured application data (users, recipes, logs).
- ChromaDB: Active local vector store for recipe embeddings.
- Azure AI Search: Staged alternate vector store for future cutover.
- MongoDB: Stores authentication credentials securely via NextAuth.js.

This separation ensures scalability, maintainability, and allows for using specialized services for each task.

---

## Running Locally Without Docker

Docker Compose is recommended. If you want to run services manually, start PostgreSQL and MongoDB first, then run the backend and frontend separately.

### Download Dataset
Download the ["Food.com Recipes and Interactions"](https://www.kaggle.com/datasets/shuyangli94/food-com-recipes-and-user-interactions) dataset from Kaggle.
Unzip the file and place the `recipes.csv` file inside the backend directory.

### Backend Setup
1. Navigate to the backend directory.
2. Create and activate a Python virtual environment:
````bash
   conda create -n nutriguide python=3.11
   conda activate nutriguide
   ````
3. Install dependencies:
````bash
   pip install -r requirements.txt
   ````

4. Create a `.env` file based on `.env.example` and keep local providers enabled:

````env
LLM_PROVIDER=openai
VECTOR_PROVIDER=chromadb
DATABASE_URL=postgresql://nutriguide:nutriguide_password@localhost:5432/nutriguide
````

5. Run the backend server:
````bash
python create_db.py
python load_data.py
uvicorn app.main:app --reload
````
(This creates/populates the SQLite DB on startup.)

### Frontend Setup
1. Navigate to the frontend directory.

2. Install dependencies:
````
npm install
````

3. Configure frontend environment values. For local browser requests, use:

````env
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
NEXTAUTH_URL=http://localhost:3000
MONGODB_URL=mongodb://localhost:27017/nutriguide
````

4. Run the frontend server:
````
npm run dev
````

5. Access: Open [http://localhost:3000](http://localhost:3000/) in your browser.

---

### Future Improvements

-Complete Azure AI Search cutover for active retrieval.

-Add Azure-hosted database/runtime deployment.

-Add Pantry Scanner feature using computer vision.

-Implement Smart Shopping List generation.

-Enhance filtering options on the Recipes page (e.g., by tags, cuisine).

---

## Memory Benchmark

This benchmark measures conversation memory: what the assistant still knows about one user after a long NutriGuide chat. It does not change recipe retrieval. The nutrition Chroma collection (`recipes` in `chroma_db`) is not opened by the benchmark package.

The comparison follows three claims from MemoryTax, treated here as hypotheses rather than findings:

1. Extracting facts at write time (`facts_memory`) may cost more to build than it saves, and may help a weak reader more than a strong one.
2. A stronger reader may not recover a fact that a weaker writer never stored.
3. With a strong reader, searching the raw transcript (`bm25`, `vector`, `agentic_search`) may match full-context accuracy at lower cost.

### Setup

From `backend/`, with the backend environment installed:

```bash
pip install -r requirements.txt
```

Copy `backend/.env.example` to `backend/.env`. Set `EVAL_LLM_PROVIDER` to `groq`, `azure`, or `openai`, and set the matching API key that the app already uses (`GROQ_API_KEY`, `AZURE_OPENAI_*`, or `OPENAI_API_KEY`). Set `WEAK_MODEL`, `STRONG_MODEL`, `JUDGE_MODEL`, `DATASET_MODEL`, `WRITER_MODEL`, and `READER_MODEL` to model ids your provider accepts. `JUDGE_MODEL` should differ from the reader when you have a third model.

Add each model to `backend/memory_eval/pricing.yaml` using that provider's published USD per 1M input, cached input, and output tokens. The runner refuses a model that is missing from the file. Prices are not stored in Python.

Optional: `MAX_BUDGET_USD` aborts the run after new, uncached spend passes the cap. Repeated calls are cached under `backend/memory_eval/.cache/`.

### How to run

```bash
cd backend
python -m pytest tests/memory_eval
python -m memory_eval.generate_dataset --dry-run
python -m memory_eval.experiments --dry-run --weak-model WEAK --strong-model STRONG
```

`--dry-run` does not call a model. Generation writes readable JSON under `backend/memory_eval/data/` for hand review:

```bash
python -m memory_eval.generate_dataset
```

After the questions and gold answers have been checked, run the matrix:

```bash
python -m memory_eval.experiments
```

`--limit N` scores at most N questions in each cell. One cell can also be run with `python -m memory_eval.run_eval --strategy bm25 --reader MODEL --judge MODEL`.

### Experiment design

Five synthetic chats are scaffolded at 150-300 turns across dated sessions. Gold questions are written in code, about 24 per chat, in six categories: `single_hop`, `multi_hop`, `temporal`, `update`, `safety_critical`, and `unanswerable`. The dialogue model is only asked to realize the planted facts. An allergy or condition is required in one early session and forbidden afterward.

The matrix has 12 cells. `full_context`, `bm25`, `vector`, and `agentic_search` are each read by the weak model and the strong model. `facts_memory` is written by each of those models and read by each of them. Every strategy hides turns dated after the question's `as_of_date`. Safety questions also have a term check: the judge alone cannot mark them correct. Unanswerable questions are correct only when the answer says `not mentioned` and the judge agrees.

Reported cost is the logical token cost from `pricing.yaml` (build plus answers). Judge tokens are recorded separately and are not part of the strategy total. The break-even column is the number of questions until `facts_memory` costs less than `full_context` for the same reader, or `never` when facts are not cheaper per question.

### Results

No paid matrix has been run. `backend/memory_eval/data/` does not yet contain generated chats, and `pricing.yaml` has no model rates. There is no accuracy, cost, or latency to report.

| strategy | writer | reader | accuracy | build cost USD | per-question cost USD | total cost USD | latency p50 ms | latency p95 ms | break-even questions |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |

`results/frontier.png` and `results/category_heatmap.png` are written by a real `python -m memory_eval.experiments` run. They are not in the repo.

### Limitations

The chat set is five synthetic conversations, not logs from the app. Each cell is a single run. The LLM judge can share the reader's biases, which is why the judge model should differ from the reader and why safety does not depend on the judge alone. Agentic search only works when the reader model supports tool calls. Sentence-transformer retrieval is deterministic given the same model, but provider-side sampling can still move answers if a model ignores temperature 0.

### Optional app wiring

`MEMORY_STRATEGY` is unset in the default environment. `POST /recipes/chat` then still loads the last 10 messages and leaves recipe search unchanged. Set it to `full_context`, `bm25`, `vector`, `facts_memory`, or `agentic_search` to replace only the history block with that strategy's dated context for the current session. An unknown name returns HTTP 400. `facts_memory` calls `WRITER_MODEL` while it builds, and `agentic_search` calls `READER_MODEL`. The other strategies do not call a model to build the history block.
