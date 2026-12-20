# Getting started: build a KMS package

This guide builds a small KMS package end to end with the SemForge SDK: create
it, extend it, test it, version and pack it, build a second package on top of
it, and get it ready for the platform. Every command below is run by a test
(`tests/unit/test_getting_started.py`, and once more with SemForge installed
by `uv tool install`), in this order, in an empty directory,
so the guide cannot drift from the CLI.

A **KMS package** (Knowledge, Model, Shapes) is the unit the platform deploys;
[The KMS package](concept.md) explains it as a whole, with a glossary. In short:

| Role | What it holds | File, or directory of files |
|---|---|---|
| knowledge | the ontology: classes, attributes, vocabularies | `knowledge.ttl` or `knowledge/*.ttl` |
| shacl | the SHACL constraints and rules | `shacl.ttl` or `shacl/*.ttl` |
| model-instance | the NGSI-LD entities of the machine park | `model-instance.jsonld`, `model-instance/*.jsonld`, or the same under `model/` |

Beside them: `kms.yaml` (name, version, format, contexts, namespaces), the
local JSON-LD context `context.jsonld`, and the **test cases** in `tests/`,
which say which constraints a model must make fire and which it must satisfy.
The format is the contract `contracts/kms-package` in
[`openspec/specs`](../../../openspec/specs/contracts/kms-package/spec.md).

Install SemForge first, so that `semforge` is on your path:
[installation.md](installation.md). Every command is described in the
[command reference](commands.md).

## 1. Create a package

```bash
semforge new demo --namespace https://example.org/demo/
```

This writes `demo/` and validates it right away. The scaffold is a working
package, commented throughout:

- `kms.yaml`: name `demo`, version `0.1.0`, format `1`, the local and the
  published context, one prefix per namespace;
- `knowledge.ttl`: the entity class `Machine` and its attributes `hasState` and
  `hasTemperature`, and the vocabulary `MachineState` with `ON` and `OFF`;
- `shacl.ttl`: `MachineShape`, which requires both attributes and bounds the
  temperature to 0–120;
- `vocabulary/ngsild.ttl`: the NGSI-LD terms (`hasValue`, `observedAt`, …), a
  copy inside the package, so it needs no network;
- `model/model-instance.jsonld`: one machine;
- `model/tests/`: a good case and a bad one, each with its
  `expectations.yaml`.

Run the model and the test cases:

```bash
semforge validate demo
semforge test demo
```

`validate` checks the model, `model/model-instance.jsonld`. `test` runs the
test cases and compares each with what its `expectations.yaml` declares:
`too-hot.jsonld` must violate the temperature's maximum, and `running.jsonld`
must conform.

## 2. Extend it

A machine may report its pressure: at most one value, a number up to 10 bar.
First declare the attribute in the knowledge. A shape's `sh:path` only means
something if the knowledge declares what it names:

<!-- append: demo/knowledge.ttl -->
```turtle

demoEntities:hasPressure a owl:DatatypeProperty ;
    rdfs:domain demoEntities:Machine ;
    rdfs:range ngsild:Property ;
    rdfs:label "bar" .
```

Then the constraint. An NGSI-LD attribute is a node of its own, with its value
below it, so the outer property shape is about the attribute, and the inner one
about its value:

<!-- append: demo/shacl.ttl -->
```turtle

demoShacl:MachineShape sh:property [ sh:path demoEntities:hasPressure ;
        sh:maxCount 1 ;
        sh:nodeKind sh:BlankNode ;
        sh:property [ sh:path ngsild:hasValue ;
                sh:minCount 1 ;
                sh:maxCount 1 ;
                sh:datatype xsd:double ;
                sh:maxInclusive 10.0 ] ] .
```

A constraint no test case makes fire cannot be told apart from one that is
always satisfied, so add a case that breaks it:

<!-- file: demo/model/tests/test_MachineShape/bad/too-much-pressure.jsonld -->
```json
[
  {
    "id": "urn:demo:machine:1",
    "type": "demoEntities:Machine",
    "demoEntities:hasState": {"type": "Property", "value": {"@id": "demoKnowledge:state_ON"}},
    "demoEntities:hasTemperature": {"type": "Property",
      "value": {"@value": 21.5, "@type": "http://www.w3.org/2001/XMLSchema#double"}},
    "demoEntities:hasPressure": {"type": "Property",
      "value": {"@value": 12.5, "@type": "http://www.w3.org/2001/XMLSchema#double"}},
    "@context": "https://example.org/demo/context.jsonld"
  }
]
```

and declare what it must show: the maximum fires on the machine.

<!-- append: demo/model/tests/test_MachineShape/bad/expectations.yaml -->
```yaml
  - path: too-much-pressure.jsonld
    description: 12.5 bar against a maximum of 10.
    expect: invalid
    asserts:
      - constraint: demoShacl:MachineShape/hasPressure/MaxInclusiveConstraintComponent
        resource: urn:demo:machine:1
```

## 3. Bring in what you already have

An ontology, a set of rules or entities you already have join a package as
files of their own, with `semforge add`. Say this is the ontology you have:

<!-- file: plant.ttl -->
```turtle
@prefix plant: <https://example.org/plant/> .
@prefix demoEntities: <https://example.org/demo/entities/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

plant:Press a owl:Class ;
    rdfs:subClassOf demoEntities:Machine ;
    rdfs:label "Press" .

plant:hasForce a owl:DatatypeProperty ;
    rdfs:domain plant:Press ;
    rdfs:label "kN" .
```

```bash
semforge add plant.ttl --as knowledge --to demo
```

A role is one file or one directory of files, so `add` turns
`demo/knowledge.ttl` into the directory `demo/knowledge/`, keeps the old file in
it as `knowledge.ttl`, and puts `plant.ttl` beside it. It lists what the file
declares (`plant:Press`, `plant:hasForce`), the errors `semforge check` finds
and the violations of the model that are new. A file it cannot add, because the
name is taken, it is not Turtle or the package does not load with it, changes
nothing. `--dry-run` shows the same report and writes nothing.

A press is now a machine, so everything `MachineShape` asks of a machine it
asks of a press as well. Existing SHACL goes the same way, with `--as shacl`,
and further NGSI-LD entities with `--as model`.

An ontology says what exists, not what must hold: the constraints for the new
attribute `plant:hasForce` are written as shapes, as in step 2.

## 4. Check and test

```bash
semforge check demo
semforge test demo
semforge test demo --coverage
```

- `check` finds references that point at nothing: a path the knowledge does not
  declare, a class no one defines, a term a SPARQL query reads but nothing
  writes.
- `test` runs every test case against its expectations; a case that does not
  show what it declares fails the run.
- `--coverage` lists, for every constraint, whether some test case makes it fire
  and some test case satisfies it. Coverage is the share of constraints that
  fire as a test case asserts.

`semforge verify` checks the package against the format, and with `--tests`
runs the test cases as well, offline:

```bash
semforge verify demo --tests
```

## 5. Version, pack and publish

Raise the version for the change you made, and pack the package into its
distribution form, a `.kms.zip` with a `SHA256SUMS` and a digest that
identifies the content:

```bash
semforge version minor demo
mkdir -p dist
semforge pack demo -o dist/demo-0.2.0.kms.zip
semforge verify dist/demo-0.2.0.kms.zip
```

`semforge publish` tests, packs and records a version in `.kms/releases.yaml`,
and from then on that version is immutable. It publishes only a **tested**
version: every test case meets its expectations, and coverage reaches the
package's threshold (`tests.coverage` in `kms.yaml`, 80 % by default). The
demo is far from it, so publishing is refused, and nothing is written:

```bash
semforge publish demo  # exits 2
```

Raise coverage with test cases, one that fires and one that holds for each
constraint, until `semforge test demo --coverage` reaches the threshold; then
`semforge publish demo` writes `demo-0.2.0.kms.zip` and records it. A draft
can be packed, verified, built and deployed at any time, but only published
versions are immutable.

## 6. Build on another package

A package can be built on other packages, its **components**: a generated OPC
UA package as the base and your own rules on top, for example. Create a second
package and add the packed demo as a component. The component is vendored into
the package as an archive, pinned by its digest:

```bash
semforge new line --namespace https://example.org/line/
semforge component add dist/demo-0.2.0.kms.zip --to line
```

Replace one of the component's constraints without editing it: an
**override**, named by node shape, path and constraint. Here the line allows
two temperature readings where the demo allows one:

```bash
semforge override demoShacl:MachineShape --path demoEntities:hasTemperature --constraint sh:maxCount --value 2 --in line
semforge component list line
semforge verify line
```

## 7. Compact before you deploy

A package's knowledge usually holds far more than its validation reads: a
generated OPC UA package carries the descriptions and node ids of every type
of its companion specifications. `semforge compact` writes the package's
**compacted form**, whose knowledge holds only what the shapes, rules and
queries can read. A package with components, like `line`, is assembled first:
its components and overrides become one plain package. `compact` validates the
main model and every test case with both knowledges and refuses on any
difference. It records the source under `compactedFrom` in `kms.yaml`:

```bash
mkdir -p deploy
semforge compact line -o deploy/line-0.1.0 --pack
semforge verify deploy/line-0.1.0.kms.zip
```

The compacted form keeps the source's name and version, so write it into
another directory than the source's archive: `--pack` never replaces an
archive that exists. A compacted form is deployed, not published; the source
is what you test and publish. What compaction keeps, and when it refuses, is
in [README.md, "Compaction"](../README.md#compaction).

## 8. Reach the platform

The archive, `deploy/line-0.1.0.kms.zip`, is what the platform deploys. The KMS
deployer verifies it by its digest, builds the validation with shacl2flink and
deploys it to Flink, and can import the main model into the context broker; see
[its README](../../../helm/charts/kms-deployer/README.md).

With a checkout, cluster access and shacl2flink set up
([README](../../shacl2flink/README.md)), you can also deploy a package directory
from `semantic-model/shacl2flink`:

<!-- not run: needs a cluster -->
```console
make flink-deploy KMS=/path/to/deploy/line-0.1.0
```

## Where next

- [From an OPC UA nodeset to a package](opcua-package.md): the second path,
  a package generated from OPC UA companion specifications and a nodeset.
- [The command reference](commands.md): every command, what it reads and
  writes, and when you need it.
- [README.md](../README.md): components and compaction in detail.
- [`semantic-model/kms/README.md`](../../kms/README.md): the packages in this
  repository, and the generated OPC UA packages.
- In VS Code, the SemForge extension (`vscode/`) shows the package's
  constraints, model and knowledge, and runs the test cases as you edit.
