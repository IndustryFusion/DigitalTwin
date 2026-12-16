# Design

## Context

The knowledge of a package is read in three places:

1. **SemForge** validates with pySHACL, the knowledge in the data graph,
   SHACL-AF on (`sh:rule`, `sh:sparql`), no RDFS inference. A knowledge node
   can therefore be a focus node, and every path, target and SPARQL query
   sees the knowledge.
2. **The shacl2flink compile** builds its statements from the shapes merged
   with the knowledge. Beside the shapes it reads `rdfs:subClassOf` and
   `rdf:type`, the `rdfs:label` of the IRI a shape names as `sh:severity`, and
   the `rdfs:domain` of a `sh:targetSubjectsOf` predicate (to refuse a SPARQL
   target pySHACL would read differently).
3. **The `rdf` table** (SQLite and Flink) holds the knowledge, transitively
   closed: `rdfs:subClassOf` and every property declared
   `owl:TransitiveProperty`, `rdfs:subClassOf` made reflexive for every class
   (`create_rdf_table.py`, guarded by `tests/test_rdf_table_closure.py`).
   The classic `rdfs:subClassOf*` (#1397) relies on that closure. The
   statements read the table only through the predicates of their paths, of
   their SPARQL queries and of the class checks.

The issue's decision: compaction is a SemForge command at packaging time; the
deploy path takes the package as it is.

## Goals / Non-Goals

**Goals:** a reduction that is derived from the package, documented, and
provably without effect on validation: same SemForge results, same compiled
statements, same SQLite verdicts. A reduction it cannot prove is refused.

**Non-goals:** the smallest possible knowledge; a reduction in the deploy
path; compacting shapes or models.

## Decisions

### D1. Where: a SemForge command at packaging time

Fixed by #1153. `semforge compact` writes a new directory; the source package
stays as it is.

Alternatives: in `owl2kms.py` (only OPC UA packages would profit, and the
OPC UA package's requirement that it holds the whole type system would have
to go); when shacl2flink loads a package (validates one knowledge and deploys
another, rejected in the issue).

### D2. What is kept: every triple of a predicate the package reads

A knowledge triple `(s, p, o)` is kept when:

- `p` is `rdf:type` or `rdfs:subClassOf`; or
- `p` is named by `sh:targetSubjectsOf`, `sh:targetObjectsOf` or as a triple
  rule's `sh:predicate`; or
- `p` is named by a path of a shape (`sh:path` with any path expression,
  inverse, sequence, alternative, `*`, `+`, `?`) or by `sh:equals`,
  `sh:disjoint`, `sh:lessThan` or `sh:lessThanOrEquals`, and `s` is an IRI or a
  blank node another kept triple names -- or, for `p` under `sh:inversePath`,
  `o` is such a node, and `s` then counts as named (all of `p` when the
  knowledge declares it `owl:TransitiveProperty`); or
- `p` is an IRI in a SPARQL query of the shapes graph (`sh:select`,
  `sh:ask`, `sh:construct`: constraints, constraint components, rules,
  SPARQL targets and functions), with the query's declared prefixes; or
- `p` is `rdfs:label` and `s` is named by `sh:severity`; or
- `p` is `rdfs:domain` and `s` is named by `sh:targetSubjectsOf`.

Every `rdf:type` triple is kept, so the `owl:TransitiveProperty` and class
declarations that the closure reads stay, and so does every type a target or
a class check reads. All triples of a kept predicate stay, so the closure of
each kept transitive property is the same. Triples of the dropped predicates
are read by nothing.

Taking every IRI of a query, not only those in predicate position, keeps more
than necessary and is simpler to prove.

A path is followed from a focus node or a value node. A focus node comes from
a target, through `rdf:type`, a target predicate or a SPARQL query, all kept
whole; a value node is the object of a kept triple. So a triple of a path
predicate whose subject is a blank node no kept triple names can never be
read. This matters for lists: the OPC UA shapes read list members with
`( [ sh:zeroOrMorePath rdf:rest ] rdf:first )`, and keeping every list cell of
the knowledge kept thousands of lists (array dimensions, enumeration values)
whose owning predicate is dropped. Those orphaned, mostly identical lists
added 7,600 triples and made Oxigraph's blank-node canonicalisation in
`create_rdf_table.py` run for more than 30 minutes, where the source takes a
second (found while implementing; amended with the maintainer's agreement).
An inverse path is followed from a triple's object, so a predicate under
`sh:inversePath` keeps the triples whose object is reached and marks their
subject reached (review). The fixpoint runs over both directions at once.

The cost comes back where a predicate is read in every triple: a SPARQL query
that names `rdf:first` or `rdf:rest`, or a target such as
`sh:targetSubjectsOf rdf:first`, keeps every list cell, including those whose
owner's predicate is dropped. That is necessary, since such a query reads
them. `semforge compact` then warns how many kept blank nodes no IRI and no
typed blank node points at; none of the packages in this repository triggers
it.

Alternatives:

- *Only `rdf:type` and `rdfs:subClassOf`.* Smaller, but wrong as soon as a
  SPARQL constraint or a path reads a knowledge predicate (the kms example
  reads `isValidFor`, `hasWasteclass`, `higherHazardLevel` from the knowledge).
- *Keep only the types and subclass rows of the classes the shapes and data
  reach.* Smaller again, but the data is not known at packaging time (live
  entities refer to any class of the model's type system), and the
  reachability rule is far harder to prove. Can follow later (Out of Scope).
- *Record what the compiled queries read on sample data.* Depends on the
  data, needs instrumentation of two engines, and proves nothing for data
  that comes later.

### D3. Variable predicates

A triple pattern with a variable predicate, `?s ?p ?o`, can match any
knowledge triple, and then nothing can be dropped. The NGSI-LD attribute
pattern of the ladder (#1182) reads entity data:
`$this ?attribute [ ngsi-ld:hasValue ?v ]`. Its object must be the subject of
an `ngsi-ld:` triple; in the platform those are the attribute nodes of
entities, which the knowledge does not hold. So:

- A variable-predicate pattern whose object is, in the same group, the
  subject of a pattern with a constant predicate in the NGSI-LD namespace is
  *anchored* and does not block compaction, provided the knowledge holds no
  triple whose predicate is in the NGSI-LD namespace. If it does, the package
  is refused, naming the triple.
- `$PATH` in the validator of a SPARQL-based constraint component is no
  variable predicate: pySHACL replaces it by the path of the shape that uses
  the component, and the predicates of that path are kept (D2).
- Any other variable predicate, and any negated property path (`!p`), blocks
  compaction; the command names the shape and the query.

Alternatives: refuse every variable predicate (would refuse every package
using the ladder's attribute patterns, which #1182 makes common); keep the
whole knowledge silently (the user would believe the package compacted).

### D4. Closed shapes and components

A closed shape (`sh:closed true`) reports every predicate of its focus nodes
that it does not name; dropping a triple of a knowledge node could hide a
violation. No package shape or generator uses `sh:closed` today, so the
command refuses such a package. A package with components is compacted from
its assembled form: the command refuses it and says to run `semforge
assemble` first.

### D5. The self-check

Before writing anything, `semforge compact` validates the main model and
every example of the suite with the full and with the compacted knowledge,
and refuses when one validation report differs (by focus node, constraint
component, path, shape, value and severity). The rule of D2 is the design,
the self-check is the guard against an implementation mistake or a construct
D2 overlooked. Its cost is two validations per model: about one minute for
the pumps package (43 s full, 18 s compacted).

Alternatives: trust the rule (an overlooked construct would show only on the
platform); check only in CI (a user's own package would not be checked).

### D6. The compacted form and its record

The compacted form is a valid format 1 package with the source's name and
version, its shapes, model, context, vocabulary and examples suite byte for
byte, and one knowledge document `knowledge/knowledge.ttl` holding the kept
triples, written deterministically (sorted N-Triples-style Turtle, blank
nodes labelled canonically), so compacting the same package twice gives the
same digest. `kms.yaml` gains:

```yaml
compactedFrom:
  digest: sha256:…        # the source package's digest
  semforge: 0.x.y         # the SDK version that compacted it
  knowledge: {before: 217700, after: 29219}
```

The digest changes (the knowledge and the descriptor are members), so a
deploy or a review sees from the descriptor alone that the package is
compacted and from what. `semforge publish` refuses a compacted form: the
source is what is tested, published and recorded in `.kms/releases.yaml`,
and the compacted form names its digest. The examples stay, so `semforge
test` runs again on the compacted form and must give the source's results.

Same name and version as the source, with another digest, is what the
assembled form (`assembledFrom`) already does for packages with components.
The immutability of published versions is about the source in its directory
of packages; a compacted form is written elsewhere and has no release record.

Alternatives: a new name (`<name>-compact`) or a build suffix on the version
(the deployer and the alerts name the package; a new name would make the
same model look like two); recording compaction only in the release record
(the deployer reads the descriptor, not the record, and an archive carries
no record).

### D7. Makefile examples

Each OPC UA example makefile (`translate_pumpExample.make`,
`translate_laserExample.make`, `translate_simpleExample.make`) gets a
`compact` target after `package`: `semforge compact $(KMS_OUT)/opcua-pumps -o
$(KMS_OUT)/opcua-pumps-compact`. The `package` target is unchanged: the
OPC UA requirement that a generated package holds its whole type system
stays true of the source. `make kms-packages` also compacts, and `make
kms-packages-check` verifies the compacted packages; the CI job
`opcua-kms-packages` runs both. `opcua-*` is already git-ignored.

### D8. Proof in CI

A shacl2flink test, `make test-compaction`, takes a package, compacts it,
builds both, and requires:

- every output file except the `rdf` table's (`rdf.sqlite`, `rdf.postgres`)
  byte-identical: the compiled statements do not depend on what was dropped;
  identical statements are also what the Flink plan check plans, so it
  plans the same for both;
- the `rdfs:subClassOf` rows of the `rdf` table identical;
- the same SQLite verdicts on the main model and on every example.

`Build` runs it on the e2e KMS and `kms/example`; the CI job
`opcua-kms-packages` on the generated OPC UA packages. The SemForge unit
tests check SemForge's results on both forms.

Measured while preparing this change (`opcua-pumps` with the rule as amended in D2):

| Package | Knowledge triples | Kept | Factor |
|---|---|---|---|
| `kms/example` | 495 | 237 | 2.1 |
| e2e KMS | 227 | 142 | 1.6 |
| generated `opcua-pumps` (with `uarules-core`) | 217,700 | 29,219 | 7.5 |

`kms/example`: compiled statements byte-identical; its 11 models (main
model and 10 examples) give the same SQLite verdicts and the same `semforge
test` and `semforge validate` results. `opcua-pumps`: the same `semforge
validate` result, in 18 s and 0.49 GB instead of 43 s and 1.06 GB. Of the
kept pumps triples, 20,773 (71 %) are `rdf:type`. The e2e KMS has three
variable-predicate patterns, all NGSI-LD attribute patterns (D3).

### D9. Measuring the effect

The pumps package's `rdf` table rows are counted before and after (CI can
do this). The deploy time of the pumps package before and after needs a
cluster. It was planned on a local one with the KMS deployer, as in #1153's
comment, but was not made for this change. The sizes CI measured are in
`tasks.md` (5.2).

## Risks / Trade-offs

- **A construct D2 overlooks.** Covered by the self-check (D5) and the CI
  proof (D8); a new construct shows as a refused compaction, not as a wrong
  verdict.
- **The anchoring assumption of D3** (entity attribute nodes are not in the
  knowledge) is checked on the knowledge's side; entity data that attached
  NGSI-LD attributes to a knowledge node would break it. Live data reaches
  the platform through the broker, whose attributes are nodes of their own.
- **Deploy-time gain unknown until measured.** The `rdf` table of the pumps
  package shrinks about sevenfold; what that saves in deploy time and state was
  not measured (D9). More than half of what stays is `rdf:type`;
  the numbers decide whether a finer rule (Out of Scope) is worth it.

## Conflicts with existing specs

None. `opcua/kms-packaging` "The package holds the model and its whole type
system" stays true of the generated package; the compacted form is a second,
derived package. `contracts/kms-package` "Published versions are immutable"
is not touched (D6).
