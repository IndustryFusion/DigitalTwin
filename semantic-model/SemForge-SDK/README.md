# SemForge SDK

Offline authoring and validation of semantic packages: NGSI-LD models and test cases, OWL
ontology, SHACL constraints and SHACL-SPARQL rules, developed and tested
together as one versioned unit.

- [`manifest.md`](./manifest.md) — what SemForge must be, and why
- [`architecture.md`](./architecture.md) — how it is built
- [`implementation-plan.md`](./implementation-plan.md) — how it gets built, in what order

## Documentation

- [Installing SemForge](docs/installation.md): once per machine, with
  `uv tool install` or `pipx install`; also update, uninstall, VS Code, and the
  venv for developing SemForge itself.
- [The KMS package](docs/concept.md): what a package is and what happens to
  it on its way to the platform, with a glossary of the words the commands use.
- [Getting started](docs/getting-started.md): a package end to end, from
  `semforge new` to a compacted `.kms.zip`.
- [From an OPC UA nodeset to a package](docs/opcua-package.md): a package
  generated from OPC UA companion specifications, every Make target explained.
- [Command reference](docs/commands.md): every command, what it reads and
  writes, when you need it, with an example; generated from the CLI's help.

Every command in the guides and on the installation page is run by a test.
[docs/README.md](docs/README.md) lists the pages.

## Quick start

```bash
uv tool install semantic-model/SemForge-SDK   # from the root of a checkout
semforge new demo --namespace https://example.org/demo/
semforge test demo
```

An ontology, SHACL shapes or NGSI-LD entities you already have join a package
with `semforge add <file> --as knowledge|shacl|model`: each part of a package is
one file or one directory of files, and `add` turns the one file into a
directory when it has to.

## Developing SemForge

```bash
make setup                          # venv, pinned dependencies, editable install
make test                           # pytest, 80% coverage gate
make test-e2e                       # the VS Code extension in a real VS Code
make lint                           # flake8
make docs                           # docs/commands.md from the CLI's help
venv/bin/semforge validate tests/corpus/kms
```

The command reference is the CLI's own help: each command's help ends in the
fields `Reads:`, `Writes:`, `When:` and `Example:`, and
`tests/unit/test_command_reference.py` fails when `docs/commands.md` differs
from the CLI. After changing a command, run `make docs`.

Some unit tests run the scripts of the editor's pages (the entity graph, the
violation list, the attribute panel) in headless Chromium. They use the browser
`SEMFORGE_CHROME` names, otherwise Playwright's Chromium under
`~/.cache/ms-playwright`, and are skipped without one (`no headless Chromium
(set SEMFORGE_CHROME)`). With `SEMFORGE_REQUIRE_CHROME=1` they fail instead of
skipping. The `Build` workflow sets both, `SEMFORGE_CHROME` to the runner's
Google Chrome, so in CI the page tests always run.

## Status

**Alpha.** The language, the validator and the editor are in daily use on the
KMS; formats and commands may still change, and the shacl2flink alignment
(constraint identity in alerts, `datasetId`, severity) is still open.

**M0 through M7 are implemented — the plan is complete** (see `implementation-plan.md` section 5).
A package loads, is projected to RDF, has its rules expanded to a bounded
fixpoint under NGSI-LD update semantics, is normalised into the data view its
shapes declare, and is validated with pyshacl. Every applicable constraint gets
a status, residue is pinned by digest, coverage reports which constraints are
actually exercised, and constraints can be edited in place without disturbing
the rest of the file.

On the real KMS: 248 constraints evaluated, 3 violations — all
three known and documented — and the compiled SQL agrees with pyshacl.

```bash
semforge validate tests/corpus/kms
semforge test tests/corpus/kms --coverage
semforge test tests/corpus/kms --shape StateOnFilterShape   # one shape: where declared, which test cases fire it
semforge verify --tests ../kms/default     # the package contract and the test cases, offline
semforge pack ../kms/default -o /tmp/example-1.0.0.kms.zip
semforge validate /tmp/example-1.0.0.kms.zip   # any reading command takes an archive
```

All of them, with what each reads and writes, are in the
[command reference](docs/commands.md).

Every command that reads a package **walks up** to find it, the way `cargo`,
`npm` and `git` do: stand anywhere inside a package and the command means that
package. Each one says which one it resolved, on stderr, so a report stays a
report:

```
$ cd kms/tests/test_FilterShape && semforge validate
package: /home/you/kms  (knowledge, shapes and model beside each other)
...
```

A package declares a **local** and a **published** context. Work resolves the
local one, so a term is usable as soon as it is agreed and no build needs the
network; `export` points the model back at the published url and refuses to
write if the model uses a term that url does not declare.

### Components

A package can be built on other packages, its **components**: a generated OPC
UA package as the base, the package's own rules on top, and the base replaced
by a newer version without touching those rules
(`semforge/package/components.py`).

```bash
semforge component add opcua-pumps-0.1.0.kms.zip --to plant   # vendored, pinned by digest
#  -> plant/kms.yaml (format: 2, components:), plant/components/…kms.zip,
#     empty own knowledge.ttl, shacl.ttl, model-instance.jsonld
#     (a package directory is packed on the way in)
semforge override shacl:DriveMeasurementsTypeShape --path pumps:hasMotorTemperature \
    --constraint sh:minCount --value 1 --in plant            # replace a component constraint
semforge override … --remove | --deactivate                  # drop it, or switch off a shape
semforge component list plant                                # components, overrides, what they replace
semforge test --with-components plant                        # + the components' test cases, report-only
semforge component update opcua-pumps opcua-pumps-0.2.0.kms.zip --in plant [--check]
#  -> a newer patch or minor version, checked first (see below)
semforge component switch opcua-pumps opcua-pumps-1.0.0.kms.zip --in plant   # another major
semforge compact plant -o plant-0.1.0-compact --pack        # assembles first, then compacts
semforge assemble plant -o plant-0.1.0 --pack [--context inline]  # one plain package, for tools
make -C ../shacl2flink build KMS=$PWD/plant                  # assembles it itself (context inline)
```

- Everything of a component is included — knowledge, shapes, model, test cases —
  and none of it is written. It is extracted, verified, to
  `.semforge/components/`, read-only; an edit there is refused, naming the
  component.
- Adding to a component (a constraint, a rule, a subclass, an entity) is the
  package's own files; the union is what the package says.
- **Replacing** one of its constraints is an override in `kms.yaml`, named by
  node shape, path (an attribute, or a chain such as
  `[pumps:hasMotorTemperature, ngsi-ld:hasValue]`) and constraint. It is
  applied to a copy of the component's text, so everything read from the
  files and the assembled package show the replaced value. One that matches
  nothing fails `semforge verify`.
- **Updating** takes a newer patch or minor version of the same package only.
  The same version with other content is refused, an older one is taken only
  with `--downgrade`, and another major version is a new model: a package has
  one major of a model at a time, and `switch` moves to another deliberately.
  Before anything is replaced, the package's own layer is checked against the
  new version — overrides, references, the IRIs its SPARQL rules name, the
  entities it extends — and anything that breaks refuses the replacement with
  a report, unless `--force`.
- Coverage (and `publish`) count the package's own constraints; the
  component's are tested where the component is published.
- shacl2flink's `make build` assembles every package itself: a package with
  components with the context inline unless `kms.yaml` says
  `assemble: {context: published}`; a plain one is only laid out again (its
  roles where shacl2flink reads them, its entities unchanged), so shacl2flink
  never has to know where a package may keep its roles.

Not yet: nested components, a component fetched by URL.

### Compaction

A package's knowledge usually holds far more than its validation reads: a
generated OPC UA package carries the descriptions, node ids and display names
of every type of its companion specifications. `semforge compact` writes the
package's **compacted form**, whose knowledge holds only what validation can
read (`semforge/package/compaction.py`, openspec change
`gh-1153-kms-compaction`). Compact when you package; the deploy path takes the
package as it is and reduces nothing.

```bash
semforge compact opcua-pumps -o out/opcua-pumps-compact --pack
#  -> knowledge 217700 -> 29219 triples; checked 1 model(s): the same validation results
```

A knowledge triple is kept when validation can read it:

- every `rdf:type` and `rdfs:subClassOf` triple: targets and class checks read
  them, and shacl2flink's transitive closure is built from them;
- every triple whose predicate a target (`sh:targetSubjectsOf`,
  `sh:targetObjectsOf`) or a triple rule names, or that is an IRI written in a
  SPARQL query of the shapes (constraints, components, rules, targets,
  functions);
- every triple whose predicate a path or a property-pair constraint names, from
  an IRI or from a blank node another kept triple names: a path starts at a
  focus or value node, never at a blank node nothing kept points at (the cells
  of a list whose owner's predicate is dropped); under `sh:inversePath` the
  same from the object. A predicate the knowledge declares
  `owl:TransitiveProperty` is kept whole;
- the `rdfs:label` of a severity and the `rdfs:domain` of a
  `sh:targetSubjectsOf` predicate, which shacl2flink's compile reads.

What cannot be bounded is refused, nothing written: a SPARQL variable predicate
over the knowledge (the NGSI-LD attribute pattern
`$this ?attribute [ ngsi-ld:hasValue ?v ]` reads entity data and is allowed, as
long as the knowledge holds no NGSI-LD triple; `$PATH` of a constraint
component is the shape's path), a negated property path, a closed shape,
and a query that does not parse. A package with components is assembled first
and compacted as one plain package; the compacted form records the package
with its components as its source.

Where a query or target reads a predicate in every triple (`rdf:first`, say),
all of them stay, also list cells nothing points at; `compact` then warns how
many such blank nodes it kept, since shacl2flink labels the rdf table's blank
nodes canonically, which is slow for many alike ones.

Before it writes anything, `compact` validates the main model and every
test case with the full and the compacted knowledge, and refuses on any
difference. The compacted form keeps the shapes, model, context, vocabulary and
test cases byte for byte, writes the knowledge as one sorted document
(`knowledge/knowledge.ttl`, canonical blank-node labels: the same package
gives the same digest), and records its source in `kms.yaml`:

```yaml
compactedFrom:
  digest: sha256:…          # the source package
  semforge: 0.1.0
  knowledge: {before: 217700, after: 29219}
```

`semforge test` runs on it as on any package; `semforge publish` refuses it:
the source is what is tested, published and recorded. shacl2flink's
`make test-compaction` proves for the e2e KMS, `kms/example` and the generated
OPC UA packages that both forms compile to the same statements and raise the
same alerts.

## VS Code

`vscode/` holds the extension. See [vscode/README.md](./vscode/README.md) for
setup — in short, SemForge itself is the language server
([installation](docs/installation.md)), and the extension is installed
separately, from `vscode/`:
`npm install && npx @vscode/vsce package && code --install-extension semforge-*.vsix`.
It uses the `semforge` on your path, or the SDK's venv when you open a folder
of this repository.

It shows validation and capability errors on the shape that causes them, and
flags constraints no test case ever makes fire — the signal a passing test run
cannot give you, because a constraint that cannot fire looks exactly like one
that is satisfied.

It also carries the **cooked view** — the trees and the pages for entity
types, shapes, test cases, the main-model and the vocabulary — where every
edit rewrites just the text it changes, so comments survive and validation
follows immediately. [vscode/README.md](./vscode/README.md) describes it.

### What is implemented, and what is not

| Area | State | Notes |
| --- | --- | --- |
| Packages, validation (pyshacl), rules, data views | implemented | the per-variable *mixed* view is refused (`SF-CAP-005`); it needs the algebra of H2 step 4 |
| Test cases, expectations, residue, coverage, regression diff | implemented | |
| Cooked editing (types, shapes, attributes, constraints, cases, vocabulary) | implemented | in the VS Code extension; the write layer is `semforge.rdfio` |
| NGSI-LD vocabulary | implemented | declared by the package (`ngsild: {source, sha256}`), never chosen by the SDK: a local file while it is worked on — this repo's is `semantic-model/ontology/ngsild.ttl` — or the official url, pinned. `semforge new` copies the complete vocabulary the SDK ships (`semforge/package/vocabularies/ngsild.ttl`, this repo's file byte for byte) into the package as `vocabulary/ngsild.ttl`, or the file `SEMFORGE_NGSILD` names. Undeclared: the official url, or `SEMFORGE_NGSILD`. The official version still lacks the terms the local copy adds; publishing them is open. A package's test run reads the official url from a pinned copy the SDK ships (`semforge/package/vocabularies/`, checked by its hash) and fetches no other remote one without `--allow-network`; `SEMFORGE_NGSILD` is ignored there |
| NGSI-LD instances: `datasetId`, `observedAt` series, `unitCode` | implemented | only the latest observation per `datasetId` is validated, an unstamped one counting as now — the platform's rule |
| Export | implemented | `compile` keeps every observation; `broker` keeps the one validated per `datasetId` and **refuses** a tie (two unstamped, or the same time) rather than guessing. The `sh:nodeKind sh:BlankNode` it adds to attribute shapes is listed shape by shape, and pinned to change no verdict (`test_export_contract.py`) |
| Target profile (shacl2flink) | implemented, copied | a hand-kept copy of the compiler's facts; `test_profile_drift.py` reads shacl2flink's source and fails when they drift. A descriptor shacl2flink publishes is planned |
| `--cross-check sqlite` | **approximate** | runs the package's **model** (`model-instance.jsonld`, not `tests/`) through shacl2flink's SQLite build and compares (resource, attribute, component) with counts against pyshacl's verdict on the same model. Two constraints of one component on one attribute share a key, so a disagreement between them can hide. Reported as *expected*, each with its reason, and never as a disagreement: what the compiler is known not to compile (units, `sh:node`'s inlining, types outside the profile); a string without a type that the compiled SQL judges by its text (`"80.0"` satisfies `xsd:double`, `"80"` and `"0"` satisfy `xsd:integer`, also inside an `sh:or`; #958) where SHACL rejects every string; and a failing `sh:or` of datatypes, which the compiled SQL names `DatatypeConstraintComponent` and pyshacl `OrConstraintComponent` — one expected difference, not a missed and an extra one. The same divergences are listed for the compiler's own fixtures in `shacl2flink/tests/pyshacl-compare/expected-divergences.txt`. shacl2flink is found beside a package inside this repository; for any other package pass `--shacl2flink <path>`. A courtesy check: its findings are bug reports for the compiler, never reasons to hold up a package whose pyshacl verdict is clean. It needs `requirements-crosscheck.txt` and the `sqlite3` CLI with its PCRE extension |
| Constraint identity | implemented | SHACL's own addressing: the **shape's IRI**, the **path**, the **constraint type** — `MachineShape-3f9a1c2e/hasTemperature/MinCount…`. The shape's IRI is the identity, so every shape the editor names carries a random part (`-3f9a1c2e`) that marks it as an identifier, not a description; Rename… changes the name and keeps it. The path is all of it: an attribute's own sh:minCount and its value's are `hasTemperature/…` and `hasTemperature.hasValue/…`, its unit's `hasTemperature.unitCode/…`. Not yet carried into shacl2flink's alerts, which name a constraint by type and path only (the shacl2flink alignment) |
| Proposed constraints from test cases | **planned** | the `proposed` tier exists and is enforced; no importer populates it |
| Typed literals (doubles) | implemented | every value SemForge writes for an attribute whose one value is an `xsd:double` (`xsd:float`, `xsd:decimal`) -- generated valid and break cases, a new package's test cases, a value set or added on a page -- is declared: `{"@value": 80.0, "@type": "http://www.w3.org/2001/XMLSchema#double"}`. JSON-LD 1.1 makes a plain whole number an integer, `80.0` included, which the shape rejects. The attribute's shape decides, not the number's notation; an `sh:or` of a double and an integer stays plain, an `sh:or` between a value and a list (as the OPC UA tools write) does not. Contract `contracts/typed-literals` (#961) |

## Scope

SemForge validates offline. It does not model Flink, Kafka, streaming state or
the alert projection, and making pyshacl agree with the compiled SQL is not its
job — see `architecture.md` section 7.4.
