# Benchmark capabilities

A benchmark's `okg:evaluatesCapability` describes what it evaluates. It is separate
from its domain (`okg:category`), its Wikidata subject, and an activity performed by
a tool (`okg:hasActivity`). Capability assignments do not admit resources into OKG.

## Maintained inputs

- `vocabularies/benchmark-capabilities.ttl` defines the controlled concepts and
  seven editorial SKOS collections. Exact matches reuse activity concept IRIs;
  narrower tasks have their own concepts. Collection membership is not exclusive.
- `curation/benchmark-capabilities.ttl` contains 59 resource reviews keyed by
  Wikidata identity, with capabilities, primary sources, a rationale, review date
  and responsible organization. BERGEN and IGUANA are evaluation software and are
  intentionally not assigned benchmark-dataset capabilities.
- `scripts/benchmark_capabilities.py` validates and projects current reviews into
  imported resource records. It does not create catalog records or modify Wikidata.

When reviewing an addition, choose the most precise supported capability. A
benchmark may have several. Do not infer that it evaluates a capability merely
because a system using that capability could be tested with it. Separate evaluated
capabilities from metrics such as latency or accuracy. For example, question
answering over existing graph relationships and predicting missing links are
separate capabilities.

Reused activity concepts retain their existing label, definition and slug. They
are targets of a different predicate; this does not make the benchmark a tool
performing the activity. Do not automatically traverse broader topics to assign
additional capabilities or change admission rules.

## Publication and discovery

Fresh imports apply current reviews before recommending resources. Publication
also reapplies them to retained resource snapshots, clearing stale assignments,
then recomputes recommendations and JSON projections. Capability-only edits do
not require a fresh upstream query for records already present in the snapshot.
New resource identities still require import before they can receive a page.

JSON exposes `evaluatesCapabilities` as `{id, iri, label}` entries. The controlled
vocabulary payload exposes `benchmarkCapabilities`. Detail pages display an
**Evaluates** section, with links such as `/?tab=ontologies&capability=alignment`.
The resource catalog combines that filter with domain and text search; it does
not constrain the software or jobs tabs.

Shared exact capabilities provide a recommendation reason, for example
“Both evaluate: Ontology alignment.” Direct uses/part-of links still rank first.
Capability recommendations only compare resources with reviewed capabilities;
no new software-to-benchmark mapping is inferred. Existing page eligibility,
identity deduplication and five-recommendation limits remain in force.

Editorial collections organize concepts for communication; they do not replace
precise capability filters. The same concept can belong to several collections.

## Verification

Run the benchmark capability, related-resource, dataset snapshot and classification
Python tests, plus `node --test tests/catalog_browser.test.js`. Public validation
checks source-backed capability evidence and RDF/JSON projection parity. Changes
to capability vocabulary or curation invalidate generated-page reuse.

A successful local test or Wikidata edit is not publication. Verify the deployed
filter, representative pages and recommendation explanations before closing #727.
Missing Wikidata subjects are a separate, source-backed enrichment task; never
replace existing subjects with editorial bucket names.
