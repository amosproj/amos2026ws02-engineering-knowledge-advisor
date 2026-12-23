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
  * search picks closest hypernodes to request query and a small set of facts that covers them
  * facts sharing matched hypernodes, often copied identity pairs, can add related context, up to the context limit
  * answer generation based on chosen facts only with citations
  * knowledge about a group is found through the group's identity pairs copied into facts
- **Search:**
  * semantic:
    - `pgvector`, HNSW with cosine similarity
    - all embeddings live in an `ograg_vectors` table
    - returns top-k results by distance metric
  * lexical:
    - `pg_trgm`
    - returns top-k results by similarity score
    - matches values that appear in the query (`word_similarity(value, query)`), so "knowledge about G02_007" finds the identifier `G02_007`
    - a value named in full drops similar values of the same property, by spelling and by meaning, e.g. `G02_002`
    - scans all lexical values, as a trigram index cannot serve this direction (about 0.1 s for 5000 values)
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
- facts also carry identity information of what the fact is about, copied from parents and grandparents
- set cover chooses facts that together cover all the matched hypernodes of the request
  * each matched hypernode counts by its similarity score, so one close match outweighs several loose ones
- hypernodes are matched by their value only, by meaning or by spelling
  * key vectors are stored but not searched: a key match alone would select every fact with that property, whatever its value
- **Additions to paper:**
  * **Gate 1:**
    - before LLM inference
    - deterministic refusal to answer if neither semantic nor lexical matches pass their similarity thresholds
    - up to `top_k` candidates are taken from each semantic and lexical search, then merged before fact selection
    - semantic value matches must also score within `relative_margin` of the best one, so loose matches don't crowd out the close ones
  * **Confidence:**
    - each returned fact is `confident` if one of its matched values passes `confident_similarity` or `confident_lexical_similarity`, otherwise `partial`
    - levels instead of numbers: similarity values differ between embedding models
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
| **Ontology**        | Used for: facts, identity context, search modes           | None                                    |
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

## Changing the Embedding Model

- `ograg_vectors` table: keeps used model name per embedding row
- only current embedding model's vectors are kept
- indexer drops vectors and re-embeds everything if `EMBEDDING_MODEL` or `EMBEDDING_DIMENSIONS` differs from stored vectors when it takes the lead
- during re-embedding, search uses vectors embedded so far and reports an incomplete index
- a new `EMBEDDING_DIMENSIONS` changes the vector column at the same time, no migration

## Indexer

- a record write only queues the record in its own transaction
- facts are rebuilt asynchronously by one indexer in the worker
- a change saved while its record is being indexed is indexed again
- one indexer at a time writes the facts, hypernodes and vectors
- indexer reads committed data, not a serializable snapshot: a round reads many records, so serializable reads would make most concurrent writes retry
- the embedding model is loaded once, in the `embedding` service. The indexing worker and the API (for search queries) call it over the internal network.
- the indexer sends at most 32 texts per request so searches can run between batches
- each record is indexed in its own write transaction
- a failing record is logged with its id, stays queued and is tried again after `retry_seconds`:
  * logged as an ERROR only when its error changes
  * tried after newly saved records, failing records take turns
  * saving the record again ends the pause
  * index still counts as complete
- a failed round (e.g. db down) is tried again after the poll interval
- stalled index is reported

## Vector Lifecycle

- vectors are content-addressed: one vector per `key` or `value` text and embedding model, so identical texts are embedded only once and vectors can be shared
- vectors don't cascade with records: after records are deleted or changed, unused hypernodes are pruned first, then vectors no hypernode references
- only the indexer writes and prunes the index, so pruning can't remove a hypernode or vector a running index write needs
- pruning starts only while no record waits for its first try
- one partial HNSW index (cosine) per vector kind in `ograg_vectors`

## Changing the Ontology

| Annotation             | Purpose                                                                       |
|------------------------|-------------------------------------------------------------------------------|
| `og:record`            | Marker: class is stored as records                                            |
| `og:identity`          | Marker: property is copied as context into facts up to two parent links below |
| `og:edgeType` `parent` | Link to the record's parent: which records a fact's context comes from        |
| `og:search`            | Enum: `semantic` (embedded), `lexical` (spelling), `filter` (numbers)         |
| `og:provenance`        | Marker: property holds the document ID a record was extracted from            |

- change of ontology requires:
  * **NO** database schema migration
  * rebuild the hypergraph
- change of ontology class shapes (e.g. renamed or removed properties) requires:
  * migrate records: re-validate every record on new ontology by original input
