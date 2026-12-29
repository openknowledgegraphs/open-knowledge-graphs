# Agent memory review, 29 December 2026

The [admission policy](adding-resources-through-wikidata.md#ai-agent-memory-software)
was applied to all 18 direct members of Q140639670 in catalog generation
`20261229T125151Z-7ad253af68a4`. Five already qualify as semantic web software.
Eleven have individual reviewed inclusions in [sources.ttl](../sources.ttl).
Two lack qualifying evidence. Their Wikidata classifications remain valid.
Revisit those decisions if the software gains documented semantic functionality.

Project links lead to the evidence used for each decision.

| Software | Wikidata | Decision | Evidence |
| --- | --- | --- | --- |
| [Cognee](https://github.com/topoteretes/cognee) | [Q140639987](https://www.wikidata.org/wiki/Q140639987) | Semantic web software | Builds searchable knowledge graphs from documents, code and conversations. |
| [funes](https://github.com/huggingface/funes/blob/main/docs/RATIONALE.md) | [Q143234258](https://www.wikidata.org/wiki/Q143234258) | Outside scope | Indexes transcripts in Lance and combines vector and BM25 retrieval. Its design leaves graph synthesis to other systems. |
| [Graphiti](https://github.com/getzep/graphiti) | [Q140639972](https://www.wikidata.org/wiki/Q140639972) | Reviewed inclusion | Builds temporal knowledge graphs from incoming episodes and queries entities and relationships over time. |
| [Hindsight](https://github.com/hindsightai/hindsight) | [Q142686668](https://www.wikidata.org/wiki/Q142686668) | Reviewed inclusion | Retrieves facts along entity, temporal and causal links alongside semantic and keyword search. |
| [Komplyt Zero](https://github.com/Komplyzen/komplyt-zero) | [Q142555993](https://www.wikidata.org/wiki/Q142555993) | Reviewed inclusion | Spreads activation along stored memory edges after scoring candidate nodes. |
| [Linked Open Agent Memory](https://github.com/OpenLinkSoftware/ai-agent-skills/tree/main/agent-rdf-memory) | [Q142385441](https://www.wikidata.org/wiki/Q142385441) | Reviewed inclusion | Stores agent memory as queryable RDF and supports Turtle and JSON-LD serialization. |
| [Mem0](https://github.com/mem0ai/mem0/blob/v2.2.1/mem0/memory/main.py) | [Q140639966](https://www.wikidata.org/wiki/Q140639966) | Reviewed inclusion | The open-source 2.2.1 memory store persists entity-to-memory links and follows them to score recall. This decision does not depend on hosted graph features or the retired graph store. |
| [Mnemoverse](https://github.com/mnemoverse/mcp-memory-server) | [Q141108527](https://www.wikidata.org/wiki/Q141108527) | Reviewed inclusion | The memory_graph tool traverses weighted concept associations and reports co-activation counts. |
| [ndoli](https://github.com/SteveHedden/ndoli) | [Q140443554](https://www.wikidata.org/wiki/Q140443554) | Semantic web software | Represents people, projects, opportunities and observations in a personal knowledge graph. |
| [Ontofelia](https://github.com/semantification-org/Ontofelia) | [Q140431948](https://www.wikidata.org/wiki/Q140431948) | Semantic web software | Uses OWL ontologies to structure persistent agent memory. |
| [OriginTrail DKG V10 node](https://github.com/OriginTrail/dkg) | [Q140639914](https://www.wikidata.org/wiki/Q140639914) | Semantic web software | Lets agents share and query facts in a decentralized knowledge graph. |
| [Repo Mind Light](https://githubnext.com/projects/repo-mind-light/) | [Q142208317](https://www.wikidata.org/wiki/Q142208317) | Outside scope | GitHub documents GraphRAG Zero for chunk selection. [Microsoft](https://www.microsoft.com/en-us/research/story/the-evolution-of-graphrag-advancing-systems-and-evaluation-together/) describes an embedding-derived retrieval graph. Neither establishes a graph of domain facts or explicit semantic relationships in this tool. |
| [SEAM](https://github.com/Canticle-AI-Research/Seam) | [Q141291089](https://www.wikidata.org/wiki/Q141291089) | Reviewed inclusion | Stores entities and claims in a temporal knowledge graph and supports traversal of typed edges. |
| [Supermemory](https://supermemory.ai/blog/memory-graph-relationship-semantics/) | [Q142043035](https://www.wikidata.org/wiki/Q142043035) | Reviewed inclusion | Connects memories with update, extension and inference relations used to track changing facts. |
| [TrustGraph](https://github.com/trustgraph-ai/trustgraph) | [Q140432086](https://www.wikidata.org/wiki/Q140432086) | Semantic web software | Extracts knowledge into RDF and checks classes and properties using OWL and RDFS. |
| [Unity Ontology](https://www.databricks.com/product/unity-ontology) | [Q142136593](https://www.wikidata.org/wiki/Q142136593) | Reviewed inclusion | Extracts concepts and relationships from enterprise assets into a graph of reusable ontology fragments. |
| [Worlds](https://github.com/wazootech/worlds-sdk-ts) | [Q142842954](https://www.wikidata.org/wiki/Q142842954) | Reviewed inclusion | Persists agent knowledge in a graph with a SPARQL query interface. |
| [Zep](https://www.getzep.com/) | [Q140639984](https://www.wikidata.org/wiki/Q140639984) | Reviewed inclusion | Combines conversations and business data in a temporal knowledge graph for context retrieval. |
