# Engineering Knowledge Advisor API

FastAPI backend. Requires Python 3.13 and [uv](https://docs.astral.sh/uv/).

## Configuration

| Variable                              | Values                                                                            | Default         |
| ------------------------------------- | --------------------------------------------------------------------------------- | --------------- |
| `API_PROFILE`                         | `dev`, `prod`                                                                     | `dev`           |
| `MAX_UPLOAD_SIZE_BYTES`               | Max CAD file size in bytes; browser/API reject larger files, Nginx 1 MiB overhead | `5368709120`    |
| `API_DATABASE_URL`                    | `postgresql+psycopg://user:pw@host/db`                                            | none (required) |
| `API_ONTOLOGY_PATH`                   | JSON-LD ontology file                                                             | none (required) |
| `API_CAD_QUEUE__MAX_CONCURRENT_JOBS`  | positive integer; maximum concurrent CAD imports across worker processes          | `1`             |
| `API_INDEXER__POLL_SECONDS`           | pause between index rounds while the queue is empty                               | `1.0`           |
| `API_INDEXER__BATCH_SIZE`             | count of records indexed per round                                                | `50`            |
| `API_INDEXER__MAX_ATTEMPTS`           | failed attempts after which a record is parked                                    | `3`             |
| `API_INDEXER__RETRY_PARKED_SECONDS`   | a parked record is retried after this time even if not saved again                | `3600`          |
| `API_INDEXER__PRUNE_INTERVAL_SECONDS` | least time between two prunes of unused hypernodes and vectors                    | `3600`          |
| `API_INDEXER__REPORT_PARKED_SECONDS`  | time between two logs listing the parked records                                  | `3600`          |
| `API_EMBEDDING_MODEL`                 | embedding model loaded by the embedding service                                   | `onnx-community/multilingual-e5-base-ONNX` |
| `API_EMBEDDING_DIMENSIONS`            | embedding model vector dimensionality                                             | `768`           |
| `API_EMBEDDING_SERVICE_URL`           | where the API and the worker reach the embedding service                          | `http://embedding:8001` |
| `API_SEARCH__TOP_K`                   | relevant hypernodes: values (from the candidates) + keys closest in meaning, each | `10`            |
| `API_SEARCH__MAX_EDGES`               | facts given to the LLM as context                                                 | `8`             |
| `API_SEARCH__CANDIDATE_POOL`          | nearest value embeddings fetched per request, >= `TOP_K`                          | `50`            |
| `API_SEARCH__MIN_SIMILARITY`          | semantic similarity a request needs (0 to 1)                                      | `0.72`          |
| `API_SEARCH__LEXICAL_MIN_SIMILARITY`  | spelling similarity of a lexical value (0 to 1)                                   | `0.6`           |
| `API_S3_ENDPOINT_URL`                 | S3 endpoint, e.g. `http://minio:9000`                                             | none (required) |
| `API_S3_BUCKET`                       | bucket of the uploaded files                                                      | none (required) |
| `API_S3_ACCESS_KEY`                   | S3 access key                                                                     | none (required) |
| `API_S3_SECRET_KEY`                   | S3 secret key                                                                     | none (required) |
| `API_S3_REGION`                       | S3 region, e.g. `us-east-1`                                                       | none (required) |
| `API_S3_PUBLIC_URL`                   | where the browser reaches the storage, e.g. `/storage`                            | none (required) |

Settings are read in this order:

1. environment variables (prefix `API_`)
2. `.env`
3. defaults

`.env` is read from the process working directory. The repository-root commands below
use `--project apps/api`, so they read the root `.env`.

## Run

From repository root:

```sh
uv run --project apps/api uvicorn main:app
```

On Windows, async psycopg needs a selector event loop. Add this flag to the command above:

```sh
uv run --project apps/api uvicorn main:app --loop asyncio:SelectorEventLoop
```

## Test & Lint

From repository root:

```sh
uv run --project apps/api pre-commit              # lint + type check + tests
uv run --project apps/api pytest                  # tests only
uv run --project apps/api --env-file .env pytest  # tests only (with env vars)
```

Tests that need Postgres are skipped unless `API_TEST_DATABASE_URL` is set. The test database is wiped on each run.

## Database

Postgres with [pgvector](https://github.com/pgvector/pgvector) and `pg_trgm` extensions. Plugin + table inits and Schema changes are Alembic migrations in `migrations/`:

```sh
uv run --project apps/api alembic -c apps/api/alembic.ini upgrade head                                # apply
uv run --project apps/api alembic -c apps/api/alembic.ini revision --autogenerate -m "what changed"   # review the file
uv run --project apps/api alembic -c apps/api/alembic.ini check                                       # models and migrations agree
```

Table, column, index and constraint names live in `src/db/names.py`. Tables live in `src/db/models.py` with one declarative model per table.
Enums define names for columns, tables, indices, row-dict keys. Model attributes are for queries.

The `ograg_*` tables hold the OG-RAG hypergraph derived from `records`. Their vector size is `API_EMBEDDING_DIMENSIONS` (default 768 for `intfloat/multilingual-e5-base`). Changing it after the table has been created requires a migration of the vector column and its indexes. The hypergraph tables are not a backup priority.

Text columns: `String` (`varchar` without a length) for ids and short values, `Text` for free form text. Postgres stores both the same way. To set a limit, use `varchar(n)`.

To rename a table or column:

1. Change the enum value in `db/names.py`.
2. Rename the model attribute in `db/models.py` and its uses in queries.
3. Add a new revision that renames (`op.alter_column(table, old, new_column_name=new)`, `op.rename_table(old, new)`). Autogenerate writes DROP + ADD, which loses the data.
4. Run `alembic check`.

## Knowledge Records

The API loads the ontology at startup and rejects invalid definitions. JSON fields, query and path parameters are camelCase.

| Route                                              | What                                                                                      |
| -------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| `POST /api/v1/records`                             | Create a record with a generated id                                                       |
| `PUT /api/v1/records/{id}`                         | Upsert a record with client's id, links must be valid                                     |
| `PATCH /api/v1/records/{id}`                       | Change only sent properties (JSON Merge Patch / RFC 7396)                                 |
| `GET /api/v1/records[?cls=&parentId=&include=]`    | All records by id, or those of a class / with a parent link to `parentId`                 |
| `GET /api/v1/records/{id}[?include=]`              | One record                                                                                |
| `GET /api/v1/records/{id}/tree[?depth=]`           | The record with every record below it                                                     |
| `GET /api/v1/records/{id}/ancestors[?depth=]`      | The record with its parents up to the top                                                 |
| `GET /api/v1/records/review`                       | Records that lost their last parent link and await review                                 |
| `DELETE /api/v1/records/{id}[?deleteOrphans=true]` | Delete record, orphan records left without a parent link are marked for review or deleted |
| `POST /api/v1/records/{id}/upload-form`            | Upload form for the file of an `og:file` record                                           |
| `POST /api/v1/records/{id}/complete`               | Confirm the upload, queue the file for processing                                         |
| `GET /api/v1/records/{id}/preview`                 | Preview image (PNG) of the file, `404` without one                                        |
| `GET /api/v1/ontology/schema`                      | Every class with its properties and annotations                                           |
| `GET /api/v1/ontology/buckets`                     | Knowledge buckets in ontology order                                                       |


`include=status,children,upload` wraps each record as `{"record": ..., "status": ..., "children": [...], "upload": ...}`:

- `status`: current most urgent upload status of its files and parents the file records point to
- `children`: records whose parent link points to it, file records included
- `upload`: upload metadata on file records

### Parallel editing (If-Match)

TODO: can become a problem if multiple people want to edit different parts of the same record at the same time

Postgres `xmin`: `ETag` header of `GET /records/{id}`, and a `version` field in write responses, include wrappers, `/tree`, `/ancestors` and `/records/review`.

Send it back as `If-Match: "<version>"` with `PUT`, `PATCH` or `DELETE`. If someone saved the record in between, the answer is `412` and nothing changes. In that case the record should be read again.

`If-Match: *` accepts any existing record. Without `If-Match` the write is not checked (imports, scripts).

## Files

A record of a class marked `og:file` (CadFile) carries one file, upload state in `uploads`, the file in S3 under
`files/{id}/`. A machine has one CAD file (`og:maxPerParent`), a second one answers `409` with `max_per_parent`. The file bytes never pass the API:

1. `POST /records` creates the record without file (status `empty`).
2. `POST /records/{id}/upload-form` with `{"size": ...}` returns a presigned form.
3. Client posts the file straight to S3 based on form, then `POST /records/{id}/complete`.
4. The file waits in the PostgreSQL-backed CAD queue (`queued`), then the worker checks it and imports its assembly tree (`processing`), then `ready` or `failed` with an error code. The API returns a 1-based `queuePosition` for queued jobs; it is omitted for jobs that are not waiting.

`PATCH /records/{id}/upload` with `{"upAxis": "Y"}` sets the axis shown upwards in the 3D view of a `ready` file, for every user (default `Z`).

## Storage and background jobs

Uploaded files are stored in S3 (MinIO in Docker). The `migrate` service applies the migrations, then creates the bucket if it does not exist yet (`python -m services.s3`).

The `worker` service (`python -m worker`, code in `src/worker/`) checks the uploaded STEP files, parses them in a child process and imports their assembly tree under the machine, and, every hour, deletes abandoned uploads and orphan objects, but their records stay. It also runs the indexer, which rebuilds the search facts of saved records from the index queue. It writes its heartbeat asynchronously to a file in a private temporary directory every 10 s, and the container is reported unhealthy when that file is older than one minute.

The `embedding` service (`python -m embedding_server`, code in `src/embedding_server/`) loads the embedding model once and embeds texts for the indexer and for search queries of the API (`POST /embed`). Its port opens only once the model is loaded. The API and the worker start without it: until then searches fail and the indexer waits, while uploads are processed as usual. The model is downloaded on its first start into the `embedding_models` volume.

`API_CAD_QUEUE__MAX_CONCURRENT_JOBS` limits the number of CAD imports running at once. The default `1` processes jobs sequentially; any positive integer greater than `1` permits that many concurrent jobs. PostgreSQL coordinates claims across worker processes and containers, preserves FIFO order, and recovers jobs left `processing` after a worker stops. Set the same value on every worker that uses the database. Workers recognize each other's live connections in `pg_stat_activity`, so all of them must connect as the same database role, or as roles with `pg_read_all_stats`: otherwise a running worker looks gone and its file or indexer lead is taken over. Connect the workers directly, not through a transaction-pooling proxy such as PgBouncer in transaction mode, as a worker's claim lives as long as its connection. For resource-constrained hardware, keep the value at `1` (for example, `API_CAD_QUEUE__MAX_CONCURRENT_JOBS=1` in `.env`).

The indexer logs an ERROR when parking a record and an outage or a stalled leader. Failed attempts are WARNING, the lag, repeated rounds and the recovery INFO.

## LLM integration

Providers are disabled by default. Configure credentials with environment variables or a deployment secret store.

For example, to enable Google Gemini, add the following to the API environment (replace the key with a secret from your secret store):

```dotenv
API_LLM_DEFAULT_PROVIDER=google
API_LLM_GOOGLE__ENABLED=true
API_LLM_GOOGLE__API_KEY=<google-api-key>
API_LLM_GOOGLE__DEFAULT_MODEL=gemini-2.0-flash
```

Then ask the agent harness through the API:

```sh
curl -N http://localhost:8080/api/v1/llm/answers \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Explain a gear train.",
    "provider": "google",
    "model": "gemini-2.0-flash"
  }'
```

See [LLM integration](../../Documentation/architecture/llm-integration.md) for the answers API, supported providers, environment settings, streaming format, error codes, and extension instructions.

## Seed knowledge

`scripts/import_seed_data.py` imports knowledge items onto a machine: one that was already uploaded through the app, or a new one it creates from a STEP file. The file is JSON Lines: one item per line. A seed file in `eka-seed-knowledge/v1` JSON becomes one with `jq -c '.items[]' seed.json > seed.jsonl`.

Keep the seed and STEP files in `private/` at the repository root: they are company-private, and git ignores everything in that folder.

From repository root, with the app running in Docker Compose:

```sh
# new machine: upload the STEP file, wait until it is processed, then import
uv run --project apps/api python scripts/import_seed_data.py private/seed.jsonl --step-file private/machine.stp
# existing machine
uv run --project apps/api python scripts/import_seed_data.py private/seed.jsonl --machine <identifier or name>
```

`--step-file` must resolve to a file under `private/`; it names the machine after the file, or `--machine` if given. If a machine of that name exists, it is used and the file is not uploaded again; otherwise, or with `--force-create`, the script creates the machine, uploads the STEP file and waits until its assembly tree is processed (at most 15 minutes), as the app does. Without `--step-file`, `--machine` is the identifier or name of an uploaded machine. `--dry-run` prints what would be imported and posts no knowledge items. With `--step-file` it still uploads a machine that does not exist yet, so the items are checked against its assembly groups. `--api-url` sets the API (default `http://localhost:8080/api`, the Docker Compose setup; use `http://localhost:8000` for `uvicorn` run directly).

How an item maps onto a record (`POST /records`, one `KnowledgeItem` per line):

| Item field                                              | Record                                                                                                                                                                                                                                  |
| ------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| —                                                       | `@type: KnowledgeItem`.                                                                                                                                                                                                                 |
| `id`                                                    | Not sent, only used in the script's output.                                                                                                                                                                                             |
| `author`                                                | `editorName`. Without it, `--editor-name` and `--editor-email` if given.                                                                                                                                                                |
| any other field (`itemType`, `properties`, `source`, …) | Sent as is. The API validates the values (e.g. `confidence`: `established practice`, `rule of thumb`, `unverified`), drops the fields and values it does not know and reports them as warnings, which the script prints.                |
| `appliesTo: [names]`                                    | `appliesTo: [group ids]`. Each name is an assembly group's CAD definition name (`identifier`).                                                                                                                                          |
| `appliesToMachine: true`                                | `appliesToMachine: [machine id]`.                                                                                                                                                                                                       |
| (from the two above)                                    | Also `appliesToInstance`: every instance placing those groups (`…:1`, `…:2`), plus the machine's root instance if `appliesToMachine` is true. The machine page lists knowledge by instance, so this is what makes the items show there. |

Database IDs are never taken from the file; they are read from the API by name. Without `--step-file` and `--machine`, or if no machine or several machines match, the script lists the uploaded machines and stops before importing. An item whose statement is already on the machine is skipped, so it can run again safely. An item that cannot be imported is printed and the next one is tried. Exit code 0 means no item failed, 1 means some failed, 2 means nothing was imported (including a failed STEP upload or processing).

## Sample data for API tests

`POST /records` is for generated IDs and takes the same bodies.

### Machine

`PUT /records/RC-01`

```json
{
  "@type": "Machine",
  "identifier": "RC-01",
  "name": "Robot cell",
  "description": "Robot cell for loading anodised aluminium housings",
  "customer": "Example GmbH"
}
```

### AssemblyGroup and AssemblyInstance

A group is a design, an instance is one placement of it. The instances form the tree of the machine.

`PUT /records/AG-IT-003`

```json
{
  "@type": "AssemblyGroup",
  "identifier": "AG-IT-003",
  "name": "Input tray",
  "description": "Drawer tray that feeds anodised housings to the robot",
  "definedIn": "RC-01",
  "properties": { "sizeX": 0.8, "sizeY": 0.6, "sizeZ": 0.2 }
}
```

`PUT /records/AG-IT-003-01`

```json
{
  "@type": "AssemblyGroup",
  "identifier": "AG-IT-003-01",
  "name": "Drawer slide",
  "definedIn": "RC-01"
}
```

`PUT /records/AI-1`, the root instance (one per machine)

```json
{
  "@type": "AssemblyInstance",
  "name": "AG-IT-003:1",
  "instanceOf": "AG-IT-003",
  "rootOf": "RC-01",
  "occurrenceId": "0:1:1:1",
  "path": "AG-IT-003:1"
}
```

`PUT /records/AI-2`, for `AI-3` use `AG-IT-003-01:2` in the name and path and `0:1:1:1/0:1:1:1:2` as `occurrenceId`

```json
{
  "@type": "AssemblyInstance",
  "name": "AG-IT-003-01:1",
  "instanceOf": "AG-IT-003-01",
  "partOf": "AI-1",
  "occurrenceId": "0:1:1:1/0:1:1:1:1",
  "path": "AG-IT-003:1/AG-IT-003-01:1"
}
```

### CadFile

`PUT /records/CF-RC-01`

```json
{
  "@type": "CadFile",
  "name": "RC-01.step",
  "format": "STEP",
  "timestamp": "2026-11-06T18:00:00Z",
  "partOf": "RC-01"
}
```

`POST /records/CF-RC-01/upload-form`

```json
{ "size": 1048576 }
```

After upload: `POST /records/CF-RC-01/complete`.

### KnowledgeItem

`PUT /records/KI-1`

```json
{
  "@type": "KnowledgeItem",
  "statement": "Chamfer the nest edges by 0.5 mm to prevent anodised parts from jamming.",
  "buckets": ["process", "problem"],
  "source": "Walkthrough RC-01",
  "appliesTo": ["AG-IT-003-01"]
}
```

`PUT /records/KI-2`

```json
{
  "@type": "KnowledgeItem",
  "statement": "For small batches, the operator refills one drawer while the robot empties the other.",
  "buckets": ["conceptAndTechnology"],
  "appliesTo": ["AG-IT-003"],
  "appliesToMachine": ["RC-01"]
}
```

`PUT /records/KI-3`, about one placement only

```json
{
  "@type": "KnowledgeItem",
  "statement": "The left slide touches the safety fence when fully open.",
  "buckets": ["safety", "problem"],
  "appliesToInstance": ["AI-2"]
}
```

### Guideline

`PUT /records/GL-1`

```json
{
  "@type": "Guideline",
  "statement": "Transport costs increase sharply for loads wider than 3 m.",
  "buckets": ["costAndTime"],
  "reference": "Logistics handbook"
}
```

### Misc

- `PATCH /records/AG-IT-003` JSON Merge Patch with given body. Key by key, links and lists replaced as a whole.
- `GET /records?cls=Machine&include=status,children`: machines with their upload status and direct children.
- `GET /records?parentId=AG-IT-003`: records linking to `AG-IT-003`.
- `GET /records/RC-01/tree`: tree from root.
- `GET /records/KI-1/ancestors`: up to the root.
- `DELETE /records/AI-1`: deletes `AI-1`, `AI-2` and `AI-3`, `KI-3` marked for review.
- `DELETE /records/AG-IT-003-01`: its instances `AI-2` and `AI-3` stay in the tree without `instanceOf`, `KI-1` marked for review.
- `GET /records/review`: every record maker for review.
