# Knowledge Storage and Retrieval

## Decisions

- **Records:**
  * source of truth, stored in Postgres
  * e.g. machines, assembly groups, instances, CAD files, knowledge items
  * `records` table holds ontology-validated records in a JSONB column, `record_links` table for links between records
- **Ontology-grounded RAG (OG-RAG):**
  * stored in Postgres: `ograg_*` tables
  * hypergraph: backend-derived knowledge graph from stored records
  * hyperedges (facts): edges of the knowledge graph connecting hypernodes
  * hypernode: string `key: value` pairing of property name and property value
  * search picks closest hypernodes to request query and the smallest set of facts that covers them
  * answer generation based on chosen facts only with citations
- **Search:**
  * semantic:
    - `pgvector`, HNSW with cosine similarity
    - all embeddings live in an `ograg_vectors` table
    - returns top-k results by distance metric
  * lexical:
    - `pg_trgm`
    - returns top-k results by similarity score
- **Embedding model:**
  * [Huggingface: `intfloat/multilingual-e5-base`](https://huggingface.co/intfloat/multilingual-e5-base)
  * 768 dimensions
  * multilingual including German, English
  * expects prefixes `query: ` for requests and `passage: ` for texts
  * hosted locally, CPU
  * MIT license
- **LLM:**
  * providers are configured with backend's `LLMService`
  * [`Documentation/architecture/llm-integration.md`](llm-integration.md)

## Approaches / RAG

### Vanilla (pgvector embedding search)

- split text into chunks, embed chunks and store the embeddings
- search results top-k chunks most similar to the request query
- knows nothing about structure of data
  * unless mentioned in text, which is not guaranteed with chunks
- no answer refusal when no chunk actually matches

### Ontology-Grounded RAG (OG-RAG)

- [arXiv:2412.15235](https://arxiv.org/abs/2412.15235), [GitHub: `microsoft/ograg2`](https://github.com/microsoft/ograg2)
- unit of retrieval is an ontology-shaped fact
- facts also carry identity information of what the fact is about
- set cover chooses facts that together cover all the matched keys and values of the request
- **Additions to paper:**
  * **Gate 1:**
    - before LLM inference
    - deterministic refusal to answer if nothing passes a similarity threshold
  * **Gate 2:**
    - after LLM inference
    - answer must cite at least one given fact
    - probabilistic refusal if LLM declares the request not covered, or cites no given fact

### CiteGuard-RAG

- [arXiv:2609.15830](https://arxiv.org/abs/2609.15830)
- retrieval combines embeddings with lexical keyword search, e.g. BM25
- answers must cite chunks and are checked against them
- failing answers are regenerated
- refusal if evidence is too weak

|                     | OG-RAG                                                    | CiteGuard-RAG                           |
|---------------------|-----------------------------------------------------------|-----------------------------------------|
| **Ontology**        | Used for: facts, identity context, anchor, search modes   | None                                    |
| **Records**         | Deterministic mapping onto facts                          | Must be turned into text first          |
| **Embeddings**      | Each unique key, each unique value of semantic properties | Each chunk                              |
| **Refusal**         | None in paper (see **additions** above)                   | Evidence threshold and validation       |
| **Host**            | Postgres, pgvector, pg_trgm                               | Postgres, pgvector, pg_search           |

## Why OG-RAG

- **Ontology as domain-anchor:**
  * annotations define record classes, which properties are copied as context, which are searched by meaning, spelling or as filters
  * new domain class or property: ontology change, no storage and search code change, no database schema change
- **Derived hypergraph:**
  * disposable, not a backup priority
  * rebuildable after ontology change or embedding model switch
  * an embedding model switch only re-embeds unique texts of `key: value` pairs
- **Citable facts:**
  * each fact is a numbered, self-contained block
  * answers point at exactly what they rely on, refusals list what was examined
- **Records as data:**
  * structured domain data instead of chunked text documents, usable in frontend
  * but: documents (e.g. `.md`, `.pdf`) need to be extracted into records first

## Indexing Saved Records

- every record write adds the ids of the written, deleted and unlinked records to `ograg_index_queue` in the transaction of the write, so a save never waits for the embedding model
- one indexer in the worker rebuilds the facts in rounds:
  * claims the oldest queued records, up to `API_INDEXER__BATCH_SIZE` (default 50)
  * reads them and the records linking to them, embeds outside any transaction, writes facts and vectors
  * then deletes exactly the queue rows it read
- a change saved during a round leaves its own queue row, so the next round rewrites the record: facts can lag one round, never stay stale
- search follows a save within about a second (`API_INDEXER__POLL_SECONDS`), each round logs the lag: records waiting and the age of the oldest row
- only the worker holding the PostgreSQL advisory lock `INDEXER_LEADER_KEY` indexes, other workers retry each poll and take over when it stops or its connection drops
- each write of facts first takes a write lock and checks that its worker still leads, so a former leader still in its round writes nothing and leaves its rows
- only the leading worker loads the embedding model, when it takes the lead, and a model that cannot load is an outage
- a failing batch is retried record by record, so one bad record doesn't hold back the others
- parked records:
  * a record failing `API_INDEXER__MAX_ATTEMPTS` times (default 3) is parked, so it is missing from search
  * parking logs an error naming record, class and error, and the parked records are listed in an error every hour while the queue is empty
  * retried on its next save or after `API_INDEXER__RETRY_PARKED_SECONDS` (default 1 h), an info line says when it is searchable again
  * the index counts as complete despite parked records, so one bad record doesn't mark it incomplete forever
- outage: when every record of a round fails or the database fails, nothing is parked, the indexer logs an error at once and every minute, pauses 10 s between rounds and logs when indexing works again

## Changing the Embedding Model

- `ograg_vectors` table: keeps used model name per embedding row
- only current embedding model's vectors are kept
- backend drops vectors and re-embeds everything if configured model differs at startup
- during re-embedding, search uses vectors embedded so far and reports an incomplete index
- change of model to one with a new dimensionality requires:
  * database migration of the vector column in `ograg_vectors` table

## Vector Lifecycle

- vectors are content-addressed: one vector per `key` or `value` text and embedding model, so identical texts are embedded only once and vectors can be shared
- vectors don't cascade with records: after records are deleted or changed, unused hypernodes are pruned first, then vectors no hypernode references
- only the indexer writes and prunes the index, so pruning needs no lock
- pruning runs when the queue is empty, at most every `API_INDEXER__PRUNE_INTERVAL_SECONDS` (default 1 h)
- one partial HNSW index (cosine) per vector kind in `ograg_vectors`

## Changing the Ontology

| Annotation             | Purpose                                                                       |
|------------------------|-------------------------------------------------------------------------------|
| `og:record`            | Marker: class is stored as records                                            |
| `og:anchor`            | The class search results are grouped by                                       |
| `og:identity`          | Marker: property is copied as context into facts of linking records           |
| `og:edgeType` `parent` | Link to the record's parent: which records a fact's context comes from        |
| `og:search`            | Enum: `semantic` (embedded), `lexical` (spelling), `filter` (numbers)         |
| `og:provenance`        | Marker: property holds the document ID a record was extracted from            |

- change of ontology requires:
  * **NO** database schema migration
  * rebuild the hypergraph
- change of ontology class shapes (e.g. renamed or removed properties) requires:
  * migrate records: re-validate every record on new ontology by original input
