# Chronel

A student productivity app with a RAG pipeline: upload PDF notes, chat with
them, and turn them into a study plan of tasks.

- **Tasks:** create, filter, and track tasks with due dates and priorities
- **Notes:** upload PDFs (stored in S3) and preview them in the browser
- **Chat with a note:** answers grounded in the note's content, with sources
- **Generate tasks:** turn a note into 5–7 study tasks spread over a week

> **Status:** active portfolio project. An evaluation harness is in progress,
> and the [Results](#results) section stays empty until it produces numbers.

## Architecture

```mermaid
flowchart LR
    U[Browser<br/>React + Vite] -->|Clerk session token| B[Backend<br/>Express]
    U -.->|sign in| C[Clerk]
    B -->|verify token| C
    B --> PG[(PostgreSQL)]
    B -->|files| S3[(AWS S3)]
    B -->|shared service token| A[AI service<br/>FastAPI]
    A -->|download PDF via<br/>presigned URL| S3
    A --> PG
    A -->|embed + search| PC[(Pinecone<br/>llama-text-embed-v2)]
    A -->|decompose + answer| G[Groq<br/>gpt-oss-120b]
    A -->|task generation| GM[Gemini<br/>2.5 Flash]
    A -.->|traces| LF[LangFuse]
```

The browser only talks to the Express backend. The backend checks the Clerk
session and note ownership, then calls the AI service with a shared secret
(`AI_SERVICE_TOKEN`). The AI service rejects any request without that token.

### How a PDF is indexed

1. The backend uploads the file to S3 and creates a `notes` row.
2. The AI service downloads the PDF and extracts text with `pdfminer.six`.
   Scanned PDFs (almost no text) are rejected, because there's no OCR.
3. Text is cleaned. By default, paragraph breaks are kept and line wraps are
   joined (`CHUNK_PRESERVE_PARAGRAPHS`).
4. A recursive splitter cuts it into **400-character chunks with 100
   characters of overlap**, preferring paragraph, then sentence, then word
   boundaries.
5. Chunks are upserted to Pinecone, which embeds them with its hosted
   `llama-text-embed-v2` model, and copied to Postgres `notes_chunks`.

Only PDFs are indexed. Images can be uploaded and previewed, but not chatted
with.

### How a question is answered

1. **Decompose:** one LLM call (Groq, `openai/gpt-oss-120b`) splits
   multi-part questions into sub-questions and labels the question as a
   lookup or a complex one.
2. **Retrieve:** for each sub-question, Pinecone returns the nearest chunks
   from that note only.
3. **Rerank (optional):** with `RERANK_ENABLED=true`, 10 chunks are fetched
   and the `BAAI/bge-reranker-base` cross-encoder keeps the best 5. When it's
   off, the top 5 from Pinecone are used directly.
4. **Generate:** the merged, deduplicated chunks go to `gpt-oss-120b` with
   instructions to answer only from the note. Complex questions get higher
   reasoning effort. The top 3 chunks are returned as sources.

Retrieval and generation are traced in LangFuse when keys are set.

**Task generation** reads up to 16,000 characters of the note's chunks from
Postgres and asks Gemini 2.5 Flash for a JSON list of tasks.

## Tech stack

| Layer | Tools |
|---|---|
| Frontend | React 18, TypeScript, Vite, Tailwind, shadcn/ui, Clerk |
| Backend | Node.js, Express 5, `pg`, AWS SDK v3, Clerk |
| AI service | Python 3.11, FastAPI, pdfminer.six, sentence-transformers |
| Data | PostgreSQL 16, Pinecone, AWS S3 |
| LLMs | Groq (`openai/gpt-oss-120b`), Gemini 2.5 Flash |
| Observability | LangFuse |
| CI | GitHub Actions, ESLint, ruff, `node:test`, `unittest` |
| Hosting | Render (3 web services) |

## Local setup

**You'll need:** Node.js 22+, Python 3.11+, Docker, and accounts for
[Clerk](https://clerk.com), [Pinecone](https://www.pinecone.io),
[Groq](https://console.groq.com) and an AWS S3 bucket. Gemini and LangFuse
are optional: without them, task generation and tracing are off.

```bash
# 1. Database (Postgres on localhost:5433)
docker compose up -d postgres

# 2. Dependencies
npm install
python3 -m venv ai-service/.venv
ai-service/.venv/bin/pip install -r ai-service/requirements-dev.txt

# 3. Config: fill in both files (see the table below)
cp .env.example .env
cp ai-service/.env.example ai-service/.env
openssl rand -hex 32   # paste into AI_SERVICE_TOKEN in BOTH files

# 4. Run everything
npm run dev:all
```

| Service | URL |
|---|---|
| Frontend | http://localhost:8080 |
| Backend | http://localhost:5000 |
| AI service | http://localhost:8000 |

The backend creates its tables on startup. docker-compose also starts pgAdmin
on http://localhost:5050.

## Environment variables

The frontend and backend share the root `.env`. The AI service reads
`ai-service/.env`.

| Variable | Service | Required | Purpose |
|---|---|---|---|
| `VITE_API_URL` | frontend | yes | Backend URL |
| `VITE_CLERK_PUBLISHABLE_KEY` | frontend | yes | Clerk publishable key (public) |
| `PORT` | backend | no | Default `5000` |
| `DATABASE_URL` | backend, AI | yes | Postgres connection string |
| `CLERK_SECRET_KEY` | backend | yes | Verifies sessions, reads user profiles |
| `CLERK_PUBLISHABLE_KEY` | backend | on Render | Locally falls back to `VITE_CLERK_PUBLISHABLE_KEY` |
| `AI_SERVICE_URL` | backend | yes | AI service URL |
| `AI_SERVICE_TOKEN` | backend, AI | yes | Shared secret; must match in both |
| `AWS_REGION` | backend | yes | e.g. `ap-south-1` |
| `AWS_BUCKET_NAME` | backend | yes | S3 bucket for uploads |
| `AWS_ACCESS_KEY_ID` | backend | yes | Use an IAM user limited to this bucket |
| `AWS_SECRET_ACCESS_KEY` | backend | yes | |
| `PINECONE_API_KEY` | AI | yes | |
| `PINECONE_INDEX` | AI | no | Default `chronel`; created if missing |
| `GROQ_API_KEY` | AI | yes | Chat answers |
| `GEMINI_API_KEY` | AI | no | Task generation |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | AI | no | Tracing |
| `LANGFUSE_HOST` | AI | no | Default `https://cloud.langfuse.com` |

**Never put secrets in `VITE_*` variables:** Vite bundles them into public
JavaScript.

RAG settings (chunk size, overlap, top-k, reranker, models) can be overridden
with env vars too. See [`ai-service/config.py`](ai-service/config.py) for the
names and defaults.

## Deploy

[`render.yaml`](render.yaml) defines all three services as a Render Blueprint.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/meManish47/chronel)

1. Create a Postgres database (Render, Supabase, or any provider) and an S3
   bucket.
2. Click the button above, or in Render choose **New → Blueprint** and pick
   this repo.
3. Fill in the variables marked `sync: false` when Render asks. Use the same
   `AI_SERVICE_TOKEN` for the backend and the AI service.
4. In Clerk, add the frontend URL to the allowed origins.

`main` is deployed. Changes go through PRs (see
[CONTRIBUTING.md](CONTRIBUTING.md)).

**Free plan note:** the reranker needs more memory than Render's 512 MB free
instance has ([measurement](ai-service/measurements/reranker_memory.json)),
so `render.yaml` sets `RERANK_ENABLED=false`. Free services also sleep when
idle, so the first request after a while is slow.

## Testing

```bash
npm run lint && npx tsc --noEmit -p tsconfig.app.json
cd ai-service && ruff check . && python -m unittest discover tests
```

The backend auth tests need a disposable local database. See
[CONTRIBUTING.md](CONTRIBUTING.md#before-you-push). CI runs all of this on
every pull request.

## Results

*No results yet.* The evaluation harness (golden question set, recall@k, MRR,
faithfulness, and comparisons of chunking, reranking and hybrid search) is in
progress. Every number that appears here will come from a script in this repo,
with its raw output committed next to it.

## Security

See [SECURITY.md](SECURITY.md) to report a vulnerability privately.

## License

[MIT](LICENSE)
