# Proposal

Issue: #1332

## Why

`make build` in `semantic-model/shacl2flink` spends minutes on a large package, and almost all of it in rdflib rather than in the translation: the shapes are parsed and joined with the knowledge twice, a few shape queries and the two model queries run on rdflib's SPARQL engine, one model query is a cross product, the statement sets of the RDF table and the circuit's lookup of checks by constraint id are quadratic, and the knowledge merge (`rdfpipe`) and the YAML writer are pure Python. Every redeploy of a package pays for it again.

## What Changes

- **Shapes built once.** The rules translation and the properties translation share one shapes graph with the knowledge; a copy is made only when the RDFS closure has to be added.
- **Shape queries as graph walks.** The count-only and inverse-path shape queries are answered by walking the shapes graph, like the other shape queries already are.
- **Checks by constraint id from an index** kept up to date as checks are added, instead of a scan per member.
- **Model queries on Oxigraph.** Model, shapes and knowledge are copied into one Oxigraph store, which answers the attributes and tables queries. The attributes query tests the subject's type per attribute kind with `FILTER EXISTS` instead of joining it with the union of the kinds.
- **RDF table statement sets in linear time**: the rows of a set are collected and joined once.
- **The knowledge merge with Oxigraph.** A new `merge_rdf.py` merges a package's knowledge files; the Makefile uses it instead of `rdfpipe` for the knowledge. Typed literals keep the lexical forms rdfpipe wrote, blank nodes are numbered per file, and the output is deterministic.
- **A faster YAML writer** for the ConfigMaps, which writes the same bytes as ruamel's emitter.

The outputs of `make build` (SQL, YAML, SQLite) stay byte-identical. The merged knowledge holds the same triples as before, up to what RDF 1.1 defines as equal.

## Capabilities

### New Capabilities

- `shacl2flink/package-build`: how `make build` merges a package's knowledge and shapes, that its outputs do not depend on how the translation computes them, and how long a large package may take.

### Modified Capabilities

None.

## Impact

- Component: `semantic-model/shacl2flink` only (`Makefile`, `merge_rdf.py`, `create_ngsild_models.py`, `create_rdf_table.py`, `create_sql_checks_from_shacl.py`, `lib/`).
- No contract between components changes: the deployed SQL, ConfigMaps and the Fuseki knowledge are the same. Only the prefix declarations of the merged `knowledge.ttl` differ, and nothing reads Fuseki's prefix map.
- Dependencies: none added; `pyoxigraph` is already a pinned dependency of shacl2flink.

## Out of Scope

- The merge of the shapes (`shacl.ttl`) and `ontology2kms`, which stay on `rdfpipe`: the constraint numbering follows the blank-node order of rdfpipe's output.
- Any change to the generated SQL, the Flink jobs or the deployment.
- The speed of the SPARQL ladder and of the opcua tools.
