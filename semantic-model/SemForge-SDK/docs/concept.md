# The KMS package

This page explains what a KMS package is and what happens to it on its way from
the first file to the platform: how it is built, tested, versioned, packed,
composed from other packages, compacted and deployed. The other pages and the
help of every `semforge` command use the words defined here; the
[glossary](#glossary) at the end lists them.

## What a package is

The platform watches machines. Their data arrives as NGSI-LD entities, and the
platform checks it continuously against rules: a temperature must stay below a
limit, a filter must not run while the cutter is off. A **KMS package** holds
everything the platform needs for that, in one directory that is versioned and
deployed as a unit. KMS stands for its three parts:

| Part | What it holds | Written in | Files |
|---|---|---|---|
| **Knowledge** | the ontology: the types of things (a machine, a filter), their attributes, and the vocabularies of values (states such as `ON` and `OFF`) | Turtle (OWL, RDFS) | `knowledge.ttl`, or the files of `knowledge/` |
| **Shapes** | the constraints the data must meet, and rules that derive new values | Turtle (SHACL) | `shacl.ttl`, or the files of `shacl/` |
| **Model** | the machines themselves: the NGSI-LD entities of a plant, with their attribute values | JSON-LD (NGSI-LD) | `model-instance.jsonld`, or the files of `model-instance/`, at the root or under `model/` |

A part is either one file or one directory of files, never both; the files of a
directory are read together as one.

Beside the three parts a package holds:

- **`kms.yaml`**, the descriptor: the package's name, its version, the format
  it follows, its contexts and the names it gives to namespaces (see
  [Contexts and offline work](#contexts-and-offline-work)).
- **The context**, `context.jsonld`: the JSON-LD context that maps the short
  names in the model (`demoEntities:hasTemperature`) to full IRIs.
- **The NGSI-LD vocabulary**, `vocabulary/ngsild.ttl`: the terms NGSI-LD
  itself defines (`hasValue`, `observedAt`, …), kept in the package so that it
  needs no network.
- **Examples**, in `examples/` or `model/examples/`: the package's tests (see
  [Model and examples](#model-and-examples)).

`semforge new` writes a package with all of this that already validates and
has one example on each side of one constraint. The
**layout** says where the model and the examples go: *grouped* (the default)
puts both under `model/`, *flat* keeps them at the root. Every command reads
both.

The **format** is the version of these rules that a package follows: format 1
is a plain package, format 2 one that is built on other packages (see
[Components](#components)). The full rules are the contract
[`contracts/kms-package`](../../../openspec/specs/contracts/kms-package/spec.md).

## How NGSI-LD data meets SHACL

An NGSI-LD attribute is not a plain value: it is a small node of its own,
with the value, its unit, the time it was observed and the dataset it belongs
to below it. A machine's temperature of 21.5 °C is, in RDF:

```text
urn:demo:machine:1  demoEntities:hasTemperature  _:attribute .
_:attribute         ngsild:hasValue              21.5 ;
                    ngsild:observedAt            "2026-12-20T10:00:00Z" .
```

So a shape speaks about two levels: the attribute (it must be there, at most
once) and its value (a number, at most 120). The getting-started guide shows
such a shape. When an attribute carries several observations, only the latest
of each dataset (`datasetId`) is validated, the one without a time counting as
now: the platform does the same. How the data is reduced like this before the
shapes see it is the package's **data view**.

## Model and examples

The package is tested in two ways that answer different questions.

The **model** describes the plant as it is. `semforge validate` checks it
against the shapes and reports every **violation**: an entity, the attribute,
and the constraint it breaks. The model carries no expectations; it is the
place to try something and watch what the shapes say, and it never fails a
test run. That is why it is also called the scratchpad.

The **examples** are the package's test suite. Each example is a small set of
entities in a directory with an **`expectations.yaml`** that says what the
example is for:

- `expect: valid` or `expect: invalid`: whether the shapes must accept it;
- `asserts`: the constraints that must fire on it, each named by its
  **constraint identity** (shape, path and constraint, such as
  `demoShacl:MachineShape/hasPressure/MaxInclusiveConstraintComponent`) and
  the entity it fires on.

`semforge test` runs every example against all constraints of the package and
compares the result with the expectations; an example that does not show what
it declares fails the run. Everything an example produces beyond its assertions
is its **residue**: violations it was not written for. The residue is recorded
in `expectations.yaml`. When it changes, for example because a new constraint
also fires on an old example, the example fails until you have checked the new
result and recorded it with `semforge accept`, so no change passes unnoticed.

**Coverage** is the share of the package's constraints that some example makes
fire as it asserts. A constraint that no example makes fire cannot be told
apart from one that is always satisfied, so coverage counts only constraints
seen firing. `semforge test --coverage` lists the status of every constraint.

`semforge check` looks for what is broken between the files: a shape whose
path names an attribute the knowledge does not declare, an expectation for a
constraint that no longer exists, a class nothing defines.

## Rules

Besides constraints, shapes can hold **rules** (SHACL rules, usually written in
SPARQL) that derive values: a waste class that escalates, a flag that is set
once. A rule's output can be another rule's input, so SemForge applies the
rules repeatedly until nothing changes any more, up to a fixed number of
rounds, before it validates. A rule that keeps firing beyond that is reported
as an error of the package. Rules do not count for coverage.

## Contexts and offline work

A package declares two contexts in `kms.yaml`: the **local** one, the file
`context.jsonld` in the package, and the **published** one, the URL the
platform resolves. While you work, every command reads the local file, so a new
term can be used as soon as it is written down and nothing needs the network.

Testing a package is offline: contexts come from the package or from the copies
SemForge ships (the NGSI-LD core context, the official NGSI-LD vocabulary),
and anything else fails, named, unless `--allow-network` lets it be fetched.
A SPARQL query of a package may not call a remote endpoint (`SERVICE`).

The **namespaces** a package uses get one agreed short name each (a prefix,
such as `demoShacl:`). The context declares most of them; `kms.yaml` adds the
rest. `semforge prefixes` checks that every file uses the same names.

## Versions, archives and publishing

Every package has a version, `MAJOR.MINOR.PATCH`: raise the patch for a fix,
the minor for an addition, the major for a change that makes models that were
valid invalid (`semforge version`).

**Packing** writes the package's **archive**, `<name>-<version>.kms.zip`,
with a list of the SHA-256 checksum of every file (`SHA256SUMS`). Only the
package's own files go into it; anything else in the directory is listed and
left out. The **digest** of a package is the SHA-256 of that list: the same
content always has the same digest, and one changed byte changes it. The
platform deploys an archive by its digest. Every command that reads a package
also reads its archive, after checking every file against `SHA256SUMS`.

A version is a **draft** until it is **published**. `semforge publish` tests
it (every example must meet its expectations, and coverage must reach the
package's threshold, 80 % unless `kms.yaml` sets another), packs it and adds
it to the **release record** `.kms/releases.yaml`: the version, its digest,
the date and the test results. From then on that version is immutable: a
package whose content changes while its version is listed with another digest
fails `semforge verify` until the version is raised. A draft can be packed,
verified and deployed at any time.

## Components

A package can be built on other packages, its **components**: a package
generated from OPC UA as the base, your own rules on top. A component is kept
in the package as its archive, pinned by its digest, and is read-only; the
package's own files add to it.

To change one of a component's constraints without editing the component, the
package declares an **override** in `kms.yaml`: it names the shape, the path
and the constraint and replaces its value, removes it, or switches the shape
off. Updating a component to a newer patch or minor version checks first that
the package's own files still fit it; another major version is a new model and
is switched to deliberately (`semforge component switch`).

Tools downstream read one plain package. **Assembling** writes the package
with its components and overrides applied as one format 1 package.
`semforge compact` and shacl2flink assemble by themselves, so an author never
needs to.

## Compaction

A package's knowledge usually holds far more than its validation reads: a
package generated from OPC UA carries every description and node id of its
companion specifications. **Compacting** writes the package's **compacted
form**, whose knowledge keeps only what the shapes, rules and queries can read.
Before writing, `semforge compact` validates the model and every example with
the full and with the compacted knowledge and refuses on any difference. The
compacted form is what you deploy; the package itself is what you test and
publish. The [README's "Compaction"](../README.md#compaction) lists what is
kept.

## Deployment

The archive of a package is what the platform deploys. The **KMS deployer**
checks it by its digest, has shacl2flink compile the shapes into streaming SQL
for Apache Flink, deploys that, and can import the model into the context
broker (the platform's store of NGSI-LD entities). From then on every change of
an entity is checked against the shapes as it happens, and a violation becomes
an alert. See the [deployer's README](../../../helm/charts/kms-deployer/README.md).

shacl2flink compiles most of SHACL, not all of it. A shape it cannot compile
would never be validated on the platform, so `semforge check` reports it as an
error.

## Glossary

Every technical word the help of a `semforge` command uses is here, and the
help uses it in exactly this sense.

| Term | Meaning | Example |
|---|---|---|
| archive | The packed package: one file `<name>-<version>.kms.zip`, with `SHA256SUMS` inside. See [Versions, archives and publishing](#versions-archives-and-publishing). | `dist/demo-0.2.0.kms.zip` |
| assemble | Write a package with its components and overrides applied, as one plain package. See [Components](#components). | `semforge compact line` assembles `line` and its component `demo` first. |
| attribute | A property of an entity in NGSI-LD; it has a value and may have a unit and a time. | `hasTemperature` of a machine, value 21.5 |
| checksum | The SHA-256 of one file, as `SHA256SUMS` lists it. | `3f9a…  knowledge.ttl` |
| compacted form | The package with its knowledge reduced to what the shapes and rules read. You deploy it. See [Compaction](#compaction). | `deploy/line-0.1.0` |
| component | A package another package is built on, kept inside it as its archive and read-only. See [Components](#components). | `line` has the component `demo-0.2.0.kms.zip`. |
| constraint | One condition of a shape on one attribute or value. | the maximum of 120 on `hasTemperature` |
| context | The JSON-LD file that maps the short names in the model to full IRIs. | `context.jsonld` maps `demoEntities:` to `https://example.org/demo/entities/` |
| coverage | The share of constraints that some example makes fire as it asserts. See [Model and examples](#model-and-examples). | 6 of 8 constraints fire in an example: 75 % |
| data view | How NGSI-LD data is reduced before the shapes see it. See [How NGSI-LD data meets SHACL](#how-ngsi-ld-data-meets-shacl). | only the latest of three temperature readings is validated |
| digest | `sha256:` and the checksum of `SHA256SUMS`. It identifies a package's content: one changed byte changes it. | `sha256:6705…2b85` |
| draft | A version that is not published yet. It may still change. | `0.2.0` after `semforge version minor`, before `semforge publish` |
| entity | One thing in the model, in NGSI-LD: a machine, a filter. | `urn:demo:machine:1` |
| entity type | The class of an entity, declared in the knowledge. | `demoEntities:Machine` |
| IRI | A full name on the web for a thing or a property; RDF uses them as identifiers. | `https://example.org/demo/entities/Machine` |
| example | A test case: a few entities in a directory with an `expectations.yaml`. See [Model and examples](#model-and-examples). | `model/examples/test_MachineShape/bad/too-hot.jsonld` |
| expectations | What an example declares: valid or invalid, and the constraints that must fire. | `expect: invalid`, asserting the maximum on `hasTemperature` |
| format | The version of the package rules a package follows. 1: a plain package. 2: a package with components. | `format: 2` in `kms.yaml` |
| knowledge | The ontology part of a package: entity types, attributes, vocabularies. See [What a package is](#what-a-package-is). | `knowledge.ttl` |
| kms.yaml | The package's descriptor: name, version, format, contexts, namespaces, components. | `name: demo`, `version: 0.1.0` |
| layout | Where model and examples go: grouped under `model/`, or flat at the root. | `semforge new demo --layout flat` |
| local context | The context file inside the package. Every command reads it while you work. See [Contexts and offline work](#contexts-and-offline-work). | `context.jsonld` |
| model | The entities of the plant, in NGSI-LD. It never fails a test run. | `model/model-instance.jsonld` with one machine |
| namespace | The common start of a group of IRIs. | `https://example.org/demo/shapes/` |
| NGSI-LD | The standard format of the entities the platform receives (ETSI). An attribute is a small node with its value below it. | `{"hasTemperature": {"type": "Property", "value": 21.5}}` |
| NGSI-LD vocabulary | The terms NGSI-LD itself defines, kept in the package. | `ngsild:hasValue` in `vocabulary/ngsild.ttl` |
| OPC UA | The industrial standard whose nodesets describe machine types; packages can be generated from them. See [From an OPC UA nodeset to a package](opcua-package.md). | the pump of OPC UA for Pumps |
| override | A change to one constraint of a component, stored in `kms.yaml`. See [Components](#components). | the maximum of `hasTemperature` raised to 150 for `line` |
| pinned | Fixed to exactly one content by its digest. A pinned component cannot change unnoticed. | `line` pins `demo` by `sha256:6705…` |
| prefix | The short name of a namespace. | `demoShacl:` for `https://example.org/demo/shapes/` |
| publish | Test, pack and record a version. It cannot change afterwards. See [Versions, archives and publishing](#versions-archives-and-publishing). | `semforge publish demo` |
| published context | The URL of the context, which the platform fetches. See [Contexts and offline work](#contexts-and-offline-work). | `https://example.org/demo/context.jsonld` |
| release record | `.kms/releases.yaml`: each published version with its digest, date and test results. | `0.2.0: sha256:…, 2026-12-20, 12 of 12 examples, 83 %` |
| residue | The violations an example produces beyond what it asserts. A change fails the example until you accept it. See [Model and examples](#model-and-examples). | a new minimum that also fires on `too-hot.jsonld` |
| rule | A SHACL rule that derives values. See [Rules](#rules). | a waste class that escalates |
| severity | How serious a violation is: violation, warning or info. | `sh:Warning` on a missing serial number |
| SHACL | The W3C language the shapes are written in. | `sh:maxInclusive 120` |
| shacl2flink | The platform's compiler from shapes to streaming SQL for Apache Flink. | `make flink-deploy` runs it |
| shape | A SHACL shape: the constraints for one entity type, or a rule. | `demoShacl:MachineShape` |
| shapes | The SHACL part of a package. | `shacl.ttl` |
| SPARQL | The RDF query language; constraints and rules may be written in it. | `SELECT $this WHERE { … }` |
| SHA256SUMS | The file in an archive that lists the checksum of every other file. | `3f9a…  knowledge.ttl` per line |
| threshold | The coverage a version needs to be published: `tests.coverage` in `kms.yaml`, 80 % by default. | `tests: {coverage: 70}` |
| violation | A constraint an entity breaks. | `urn:demo:machine:1` has a temperature of 130 |
