# Design

## Context

Profiling `make build` on the `opcua-pumps` package that `make kms-packages` generates from the public Pumps companion specification shows that the time goes into rdflib: parsing, copying graphs, its SPARQL engine and its Turtle serialiser. Two steps are also quadratic in the size of the package. The translation logic itself is cheap. The change therefore keeps every algorithm that decides the output and replaces only how intermediate results are computed, and proves that by comparing the outputs byte for byte.

There is no conflict with an existing spec. `contracts/kms-package` and `opcua/kms-packaging` run `make build` on packages and are unaffected, since the outputs stay the same.

## Decisions

### D1. Build the shapes graph once

The rules translation only reads the shapes, so it and the properties translation can share one graph with the knowledge added. The rules translation makes its own copy only when it has to add the RDFS closure.

Alternatives: cache the parsed graph on disk (more state, and the copy is still made twice); leave it as it is (about a quarter of the check generation time).

### D2. Count-only and inverse-path shape queries as graph walks

The other shape queries already are walks in the shape-rows code; these two were the last ones on rdflib's SPARQL engine. A test runs every walk and its SPARQL query over every fixture shape set and compares the rows.

Alternatives: run the queries on Oxigraph (the shapes are an rdflib graph here, and copying them costs as much as the query saves); keep SPARQL (dominates the check generation on large shape sets).

### D3. An index of checks by constraint id

The circuit code scanned the whole check list for every member of a constraint, quadratic in the number of shapes. An index kept incrementally over the list returns the same checks in the same order.

Alternative: a dict rebuilt per lookup (still linear per member).

### D4. The model queries on one Oxigraph store

`create_ngsild_models.py` copied model, shapes and knowledge into an rdflib memory graph. The graphs are already Oxigraph-backed, so the union is copied inside Oxigraph and Oxigraph answers both queries. The attributes query no longer joins `?a a ?subclass` with the union of the four attribute kinds; each branch finds the attribute first and tests its subject's type with `FILTER EXISTS`. A test keeps the old query verbatim and compares it on rdflib with the new one on Oxigraph, term by term, on a model that covers every value form. The only differing column is a computed node type (`"@value"` vs `"@value"^^xsd:string`), which is written into the SQL as the same text.

Alternatives: keep rdflib and only rewrite the query (rdflib's engine stays the bottleneck); query Fuseki (a running service in the build).

### D5. Statement sets joined once

String `+=` copied the whole set per row; the rows are collected and joined once.

### D6. The knowledge merge with Oxigraph, in rdfpipe's lexical forms

`merge_rdf.py` parses each file with Oxigraph, with its own location as base, and writes Turtle with Oxigraph. Since every later step reads the merged file, it must give them what rdfpipe gave them:

- typed literals in the lexical form rdflib wrote (rdflib normalises the types it knows: `"042"^^xsd:integer` became `42`, a `Z` dateTime `+00:00`); the form is computed once per distinct literal with rdflib itself, so it follows rdflib's rules exactly;
- blank nodes numbered per file in order of first appearance, so equal input gives equal bytes;
- a triple in several files written once;
- prefixes as the files declare them, the first binding winning.

What remains different is what RDF 1.1 defines as equal: `"x"^^xsd:string` written as `"x"`, language tags in lower case. Jena's `rdfcompare` checks the old and new merged knowledge as equal.

Alternatives: rdflib with a faster serialiser (the parser alone takes about half the time); N-Triples output (Fuseki reads it, but the merged file would grow and lose its prefixes); Oxigraph without the lexical forms (changes the RDF table and with it the SQL outputs).

### D7. The shapes merge stays on rdfpipe

The constraint numbering follows the order of the blank nodes in rdfpipe's output of the shapes. Moving that merge would renumber every constraint of every package, an output change this change does not make. `ontology2kms` stays on rdfpipe for the same reason.

### D8. A faster YAML emitter

The ConfigMaps hold megabytes of SQL, and ruamel's pure-Python emitter analyses and writes long scalars character by character. A subclass of its emitter replaces the scalar analysis and the plain and double-quoted writers with versions that jump between the characters that matter, and writes the same bytes. A test compares it with ruamel's emitter over random documents and the SQL shapes the ConfigMaps hold.

Alternative: the C emitter (folds long lines differently, so every ConfigMap changes).

## Risks / Trade-offs

- **Byte equality is the safety net.** Every step's output is compared with `main` on seven packages and on every SQL test fixture; a difference is a bug of this change.
- **pyoxigraph version.** The canonical blank-node labels of the RDF table depend on Oxigraph's version, which is already pinned.
- **Prefix declarations of the merged knowledge differ.** Nothing reads Fuseki's prefix map; the triples are the same.
- **The fast YAML emitter overrides ruamel internals.** A ruamel upgrade could break it; its test compares with ruamel's own emitter and fails then. Reverting its commit restores ruamel's emitter without any output change.
