# Engineering Knowledge Advisor - Software Architecture

AMOS WS 2026/27, Team 02 - Sprint 02

## 1. Runtime Overview

Components at runtime and who calls whom. **Solid** boxes are decided
components, **dotted grey**
boxes are options the team has not decided yet.

```mermaid
flowchart TB
    creator(["Creator<br/>uploads documents, CAD files, parts"])
    reader(["Reader<br/>asks questions"])
    agent(["AI agent<br/>(MCP client)"])

    subgraph webc["web container"]
        nginx["Nginx<br/>serves React frontend, proxies /api/"]
    end

    subgraph apic["api container (FastAPI)"]
        rest["REST API /api<br/>contract: openapi.json"]
        mcp["MCP endpoint /mcp"]
        rag["RAG layer<br/>OG-RAG: hypergraph over records"]
        llm["LLM adapter<br/>one interface: resolve, complete"]
    end

    subgraph workerc["worker container"]
        cad["worker<br/>STEP check, parse, GLB<br/>(parser in a child process)<br/>indexer: facts of saved records"]
    end

    subgraph embeddingc["embedding container"]
        embed["embedding service<br/>local embedding model, loaded once"]
    end

    subgraph datac["data layer"]
        db[("db container<br/>PostgreSQL + pgvector<br/>relational data + vectors<br/>volume on disk")]
        s3[("minio container<br/>S3 object storage<br/>CAD files, documents<br/>volume on disk")]
    end

    subgraph prov["LLM models"]
        hosted(["Hosted: GPT, Claude"])
        oss(["Open-source LLMs<br/>e.g. Qwen, self-hosted"])
    end

    creator -- "HTTPS" --> nginx
    reader -- "HTTPS" --> nginx
    nginx -- "/api/*" --> rest
    agent -- "MCP over HTTP" --> mcp
    mcp --> rest
    cad -- "pick queued uploads, store assembly tree" --> db
    cad -- "read STEP file, store GLB" --> s3
    cad -- "index queued records: facts, vectors" --> db
    cad -- "embed facts" --> embed
    
    rest -- "SQL" --> db
    rest -- "store / load files" --> s3
    rest -- "ask" --> rag
    rag -- "retrieve facts" --> db
    rag -- "embed query" --> embed
    rag -- "generate" --> llm
    llm --> hosted
    llm --> oss

    classDef open stroke-dasharray: 2 3,fill:#e6e6e6,color:#444;
    class mcp,agent,hosted,oss open
```

**Main flows**

- **Upload (Creator):** frontend → `/api` registers CAD file and signs an upload form → browser uploads file straight to MinIO → worker checks and parses it in the background → assembly tree stored as records in PostgreSQL, 3D model (GLB) in MinIO → each record write queues the record, and the worker's indexer rebuilds its facts in the OG-RAG hypergraph with the local embedding model, about a second later.
- **Question (Reader or Agent):** frontend or MCP → `/api` → RAG layer finds the closest facts in the hypergraph (pgvector, pg_trgm) → LLM adapter sends question + facts to the selected model → answer citing its facts, or a refusal.

<div class="page-break"></div>

## 2. Code Overview

Repository folders and backend modules. **Solid** boxes exist in the code
today, **dashed** boxes are decided modules that are not created yet (planned
location), **dotted grey** boxes depend on open decisions. Arrows inside the
backend show which module calls which.

```mermaid
flowchart LR
    subgraph web["apps/web (React)"]
        direction TB
        wpages["src/pages<br/>home, settings, router"]
        wcomp["src/components<br/>atomic, forms, hooks, providers"]
        wq["src/queries<br/>API client, TanStack Query"]
        wutil["src/utils, src/styles"]
        wpages ~~~ wcomp ~~~ wq ~~~ wutil
    end

    subgraph api["apps/api (FastAPI)"]
        direction TB

        arouter["src/main.py, src/api<br/>app entry, routers /api"]
        abase["src/model, config,<br/>handler, logger"]
        amcp["src/api/mcp<br/>MCP endpoint"]

        aworker["src/worker<br/>queue, conversion, cleanup, indexer"]

        acad["src/services/cad<br/>STEP parser, GLB, to records"]
        acat["src/services/catalog<br/>records, tree, uploads, files"]
        aogg["src/services/ograg<br/>ontology, record validation"]
        arag["src/services/hypergraph, search<br/>OG-RAG retrieval"]
        allm["src/services/llm<br/>adapter + providers"]
        adb["src/db, src/services/postgres, s3<br/>SQLAlchemy, S3 client"]

        amig["migrations/ (Alembic)"]
        atest["tests/ (pytest)"]

        arouter --> acat
        arouter --> aogg
        arouter --> arag
        arouter --> allm
        amcp --> arouter
        aworker --> acad
        aworker --> acat
        acat --> aogg
        acat --> adb
        aogg --> adb
        arag --> allm
        arag --> adb

        adb ~~~ abase ~~~ amig ~~~ atest
    end

    subgraph root["repository root"]
        direction TB
        infra["infra/<br/>nginx, postgres init"]
        compose["compose.yaml, .env.example"]
        docs["Documentation/<br/>architecture, openapi.json"]
        deliv["Deliverables/sprint-XX"]
        ci[".github/workflows, scripts/"]
        infra ~~~ compose ~~~ docs ~~~ deliv ~~~ ci
    end

    web -- "HTTP /api" --> api
    api ~~~ root

    classDef planned stroke-dasharray: 6 4,fill:#ffffff;
    classDef open stroke-dasharray: 2 3,fill:#e6e6e6,color:#444;
    class arag planned
    class amcp open
```

| Folder          | Content                                                                                             |
|-----------------|-----------------------------------------------------------------------------------------------------|
| `apps/web`      | React single-page app, built by Vite, served by Nginx                                               |
| `apps/api`      | FastAPI service and worker: routers, CAD parser, RAG, LLM adapter, data access, migrations          |
| `infra`         | Nginx and PostgreSQL configuration used by Docker Compose                                           |
| `Documentation` | Architecture, API conventions, OpenAPI contract                                                     |
| `Deliverables`  | Sprint deliverables (PDFs, images)                                                                  |

<div class="page-break"></div>

## 3. Technology Stack

Language and framework per component. Exact versions are deliberately not
listed here so this page does not go out of date; they are pinned in
`package-lock.json`, `uv.lock`, the Dockerfiles and `compose.yaml`. *In use*
means part of the current setup, *planned* means decided but not implemented,
*open* means not decided yet.

| Component               | Language   | Framework / Product                                                                 | Status    |
|-------------------------|------------|-------------------------------------------------------------------------------------|-----------|
| Frontend                | TypeScript | React                                                                               | in use    |
| Frontend build          | TypeScript | Vite                                                                                | in use    |
| Frontend styling        | CSS        | Tailwind CSS                                                                        | in use    |
| UI components           | TypeScript | shadcn components (copied into the repo) on Base UI                                 | in use    |
| Frontend data / routing | TypeScript | TanStack Query / Router / Form, Zod                                                 | in use    |
| Frontend tests          | TypeScript | Vitest                                                                              | in use    |
| Web server              | -          | Nginx                                                                               | in use    |
| Backend                 | Python     | FastAPI, Uvicorn                                                                    | in use    |
| Validation / config     | Python     | Pydantic, pydantic-settings                                                         | in use    |
| Data access             | Python     | SQLAlchemy, psycopg                                                                 | in use    |
| DB migrations           | Python     | Alembic                                                                             | in use    |
| Object storage client   | Python     | boto3                                                                               | in use    |
| Backend tests           | Python     | pytest                                                                              | in use    |
| Python packaging        | -          | uv                                                                                  | in use    |
| Relational + vector DB  | SQL        | PostgreSQL + pgvector                                                               | in use    |
| Object storage          | -          | MinIO (S3 API)                                                                      | in use    |
| API contract            | JSON       | OpenAPI (`Documentation/openapi.json`), exported from FastAPI                       | in use    |
| LLM adapter             | Python     | provider-neutral chat interface, used by the agent harness                          | in use    |
| LLM model               | -          | configured per provider and request                                                 | in use    |
| CAD parser              | Python     | Open CASCADE (`cadquery-ocp`)                                                       | in use    |
| RAG approach            | Python     | ontology-grounded RAG, [`knowledge-retrieval.md`](knowledge-retrieval.md)           | *planned* |
| Embedding model         | -          | `multilingual-e5-base` (ONNX), embedding service, [`knowledge-retrieval.md`](knowledge-retrieval.md) | in use    |
| Agent access            | Python     | MCP endpoint `/mcp`                                                                 | *open*    |
| Containers / CI         | -          | Docker Compose, GitHub Actions                                                      | in use    |

<div class="page-break"></div>

## 4. Explanation and Design Decisions

**Runtime (page 1).** Creators and Readers use the React frontend in the
browser. Nginx serves the frontend and forwards `/api/*` to the backend, so
both share one origin and no CORS setup is needed. The FastAPI backend is the
single entry point for all business logic: it stores files in MinIO, reads and
writes PostgreSQL directly, queues uploaded CAD files for the worker,
and answers questions through the RAG layer and the LLM adapter. AI agents may later use the same
functions through an MCP endpoint, which reuses the REST services instead of
duplicating them. The REST API is described by an OpenAPI file exported from
FastAPI; it is the contract between frontend and backend.

**Code (page 2).** The repository is a monorepo with one folder per deployable
app under `apps/`. Inside the backend each concern has its own module
(routers, CAD parsing, RAG, LLM adapter, data access), so a module can be
replaced or tested on its own. Deployment configuration lives in
`compose.yaml` and `infra/`, documentation and deliverables in their own
folders.

**Main choices**

- **pgvector instead of a separate vector database.** Embeddings live in the
  same PostgreSQL database as the parts and documents they belong to. One query
  can combine filters (part, project, document type) with similarity search,
  data stays consistent in one transaction, and there is one database to run
  and back up. LanceDB was considered; we can switch later if vector volume or
  speed requires it.
- **LLM adapter so end-user can switch providers.** The backend calls one internal
  interface instead of a vendor SDK. Each provider - hosted
  models such as GPT or Claude, or open-source models such as Qwen running on
  end-user's own hardware - is one implementation selected by configuration.
  End-user can change the model for cost, data-protection or quality reasons
  without changing the rest of the code, and tests can use a fake provider.
  Embeddings do not go through it: the embedding model runs locally in the
  `embedding` container, loaded once at its start and called by the API and the
  worker over the internal network.
- **OG-RAG on a knowledge hypergraph over generic domain records.**
  [`knowledge-retrieval.md`](knowledge-retrieval.md). The layer sits behind its
  own module, so it does not affect the frontend or the API.
- **CAD files processed by a worker, STEP first.** A separate `worker`
  container picks uploaded files from a queue in PostgreSQL, so large files
  never block the API. It parses each file with Open CASCADE in a child process,
  so a crash or hang of the C++ library does not kill the worker, imports the
  assembly tree as records and stores a 3D model (GLB) for the viewer.
  The positive-integer setting `API_CAD_QUEUE__MAX_CONCURRENT_JOBS` limits
  parallel imports across workers; its default of `1` is suitable for
  resource-constrained hardware. PostgreSQL coordinates claims and recovery,
  while the API reports `queued` separately from `processing` and includes a
  1-based position for waiting uploads.
  STEP (ISO 10303) is the vendor-neutral format all major CAD tools
  export, with open-source parsers. Other formats can be added as further
  parsers.
- **Search facts rebuilt by one indexer in the worker.** A record write only
  adds the record to the `ograg_index_queue` table in its own transaction. The
  worker holding the indexer lead rebuilds facts and vectors from that queue,
  and each of its writes checks the lead first.
  When it takes the lead and the stored vectors come from another embedding
  model or vector size, it deletes them, changes the vector column if needed
  and queues all records.
  Each record is written in its own transaction. A failing record stays
  queued and is tried again after a pause. Reasons in
  [`knowledge-retrieval.md`](knowledge-retrieval.md), logs and settings in
  [`apps/api/README.md`](../../apps/api/README.md).
- **Serializable transactions instead of row locks.** Each write request is
  one serializable transaction. When two concurrent writes would break a rule
  together, such as a parent loop or a parent limit, PostgreSQL aborts one and
  the API runs it again, up to 3 tries, then answers 409. A deadlock on the
  locks PostgreSQL takes for each write is detected by PostgreSQL and retried
  the same way. GET requests and the worker's cleanup read committed data in
  read-only transactions. No code takes explicit row locks. The worker
  converts a CAD file outside any transaction and imports it in a short one. A
  file the worker processes can't be deleted (409). Workers take no explicit
  locks either: a CAD file claim and the indexer lead are rows that name the
  worker's database connection and lapse when it ends. So the file of a
  crashed worker is queued again and its lead taken over. Concurrent claims
  are serializable and retried. Each write of the indexer updates its lead
  row, so a takeover waits for that write. The indexer reads committed data,
  as serializable reads over its many records would make most writes retry.
- **MinIO for files.** CAD files and documents are large binaries and do not
  belong in the database. MinIO speaks the S3 API, so the same code works with
  any S3-compatible storage. All data lives in Docker volumes on disk.
- **FastAPI + React.** Python gives direct access to CAD, embedding and LLM
  libraries; FastAPI validates requests and generates the OpenAPI contract.
  React with TypeScript gives a typed, component-based UI.
- **Nginx instead of a Node.js server for the frontend.** The React app is a
  single-page app without server-side rendering, so the Vite build produces
  only static files. Node.js is used only in the build stage of the Docker
  image; the running container is Nginx, which serves static files fast,
  needs little memory and has a small attack surface. The same Nginx also
  forwards `/api/*` to the backend, so no extra proxy is needed.
