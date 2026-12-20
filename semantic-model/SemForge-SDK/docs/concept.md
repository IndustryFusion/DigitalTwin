# The KMS package

This page explains what a KMS package is and what happens to it on its way from
the first file to the platform: how it is built, tested, versioned, packed,
composed from other packages, compacted and deployed. The other pages and the
help of every `semforge` command use the words this page introduces. Each one
links to its row in the [glossary](#glossary) at the end, which gives an
example.

## What a package is

The IndustryFusion platform watches machines. A machine, or a gateway beside
it, sends its data as [NGSI-LD](#g-ngsi-ld) [entities](#g-entity): one entity
per machine or part, with its [attributes](#g-attribute), such as a
temperature or a state. The platform checks this data continuously against
conditions: a temperature must stay below a limit, a filter must not run while
the cutter is off. These conditions are written in [SHACL](#g-shacl), a W3C
language for conditions on data.

A **KMS package** holds everything the platform needs for that, in one
directory that is versioned and deployed as a unit. KMS stands for its three
parts:

| Part | What it holds | Written in | Files |
|---|---|---|---|
| [Knowledge](#g-knowledge) | the ontology: the [entity types](#g-entity-type) (a machine, a filter), their attributes, and the vocabularies of values (states such as `ON` and `OFF`) | Turtle | `knowledge.ttl`, or the files of `knowledge/` |
| [Model](#g-model) | the machines themselves: the NGSI-LD entities of a plant, with their attribute values | JSON-LD | `model-instance.jsonld`, or the files of `model-instance/`, at the root or under `model/` |
| [Shapes](#g-shapes) | the conditions: each [shape](#g-shape) holds the [constraints](#g-constraint) for one entity type, and some shapes hold [rules](#g-rule) that derive values | Turtle (SHACL) | `shacl.ttl`, or the files of `shacl/` |

A part is either one file or one directory of files, never both; the files of a
directory are read together as one. `semforge add` puts an ontology, SHACL
shapes or entities you already have into a part as a file of their own, and
turns a part's one file into a directory first. Turtle and JSON-LD are two ways to write
the same kind of data, RDF; the next section shows what that means.

Beside the three parts a package holds:

- [`kms.yaml`](#g-kms-yaml), the descriptor: the package's name, its version
  and the rules it follows (see below).
- The [context](#g-context), `context.jsonld`: it maps the short names the
  model uses, such as `demoEntities:hasTemperature`, to full names on the web,
  [IRIs](#g-iri).
- The [NGSI-LD vocabulary](#g-ngsi-ld-vocabulary), `vocabulary/ngsild.ttl`: the
  terms NGSI-LD itself defines, such as `hasValue` and `observedAt`, kept in
  the package so that it needs no network.
- The tests, in `tests/` or `model/tests/`: small sets of entities, each
  with what the shapes must say about it (see
  [Model and test cases](#model-and-test-cases)).

`semforge new` writes a package with all of this that already validates and
has two tests, one on each side of one constraint. The [layout](#g-layout)
says where the model and the tests go: *grouped* (the default) puts both under
`model/`, *flat* keeps them at the root. Every command reads both.

The [format](#g-format) in `kms.yaml` is the version of the package rules a
package follows: format 1 is a plain package, format 2 one that is built on
other packages (see [Components](#components)). The full rules are the
contract
[`contracts/kms-package`](../../../openspec/specs/contracts/kms-package/spec.md).

## How NGSI-LD data meets SHACL

A machine sends its data as JSON-LD, the JSON form of NGSI-LD. A machine with a
temperature of 21.5 °C, measured at 10:00:

```json
{
  "id": "urn:demo:machine:1",
  "type": "demoEntities:Machine",
  "demoEntities:hasTemperature": {
    "type": "Property",
    "value": 21.5,
    "observedAt": "2026-12-20T10:00:00Z"
  },
  "@context": "https://example.org/demo/context.jsonld"
}
```

JSON-LD is one way to write RDF, the W3C model for data on the web. In RDF,
everything is a set of statements of three parts: a thing, a property, and a
value or another thing. The [context](#g-context) named in `@context` turns
every short name into an [IRI](#g-iri), and the document becomes such a set of
statements: a graph. Turtle is another way to write the same graph. It is the
form the knowledge and the shapes are written in, and the form SHACL works on:

```turtle
<urn:demo:machine:1> a demoEntities:Machine ;
    demoEntities:hasTemperature [
        a ngsild:Property ;
        ngsild:hasValue 21.5 ;
        ngsild:observedAt "2026-12-20T10:00:00Z"^^xsd:dateTime
    ] .
```

Both texts are the same data; SemForge reads the one and validates the other.
The graph shows what is special about NGSI-LD: an [attribute](#g-attribute) is
not a plain value but a small node of its own (`[ … ]`), with the value, its
unit, the time it was observed and the dataset it belongs to below it. So a
[shape](#g-shape) speaks about two levels: the attribute (it must be there, at
most once) and its value (a number, at most 120). The getting-started guide
shows such a shape.

When an attribute carries several observations, only the latest of each
dataset (`datasetId`) is validated, the one without a time counting as now:
the platform does the same. How the data is reduced like this before the
shapes see it is the package's [data view](#g-data-view).

## Model and test cases

The [model](#g-model) describes the plant as it is, and it is expected to
comply with the [shapes](#g-shapes). `semforge validate` checks it and reports
every [violation](#g-violation): an entity, the attribute, and the constraint
it breaks, with its [severity](#g-severity). The model is also the place to try
something: change a value and watch what the shapes say.

Whether the shapes themselves are right is what the
[test cases](#g-test-case) show. A test case is a small set of entities in a
directory, with an `expectations.yaml` that says what the shapes must say about
it. Its [expectations](#g-expectations) are:

- `expect: valid` or `expect: invalid`: whether the shapes must accept it;
- `asserts`: the constraints that must fire on it, each named by shape, path
  and constraint, such as
  `demoShacl:MachineShape/hasPressure/MaxInclusiveConstraintComponent`, and the
  entity it fires on.

`semforge test` runs every test case against all constraints of the package and
compares the result with its expectations; a test case that does not show what
it declares fails the run. Everything a test case produces beyond its
assertions is its [residue](#g-residue): violations it was not written for.
The residue is recorded in `expectations.yaml`. When it changes, for example
because a new constraint also fires on an old test case, the test case fails until
you have checked the new result and recorded it with `semforge accept`, so no
change passes unnoticed.

[Coverage](#g-coverage) is the share of the package's constraints that some
test case makes fire as it asserts. A constraint that no test case makes fire
cannot be told apart from one that is always satisfied, so coverage counts
only constraints seen firing. `semforge test --coverage` lists the status of
every constraint; `--shape` shows one shape with the test cases that fire it.

`semforge check` looks for what is broken between the files: a shape whose
path names an attribute the knowledge does not declare, an expectation for a
constraint that no longer exists, a class nothing defines.

## Rules

Besides constraints, shapes can hold [rules](#g-rule) that derive values: a
waste class that escalates, a flag that is set once. Rules are SHACL rules,
usually written in [SPARQL](#g-sparql), the query language of RDF. A rule's
output can be another rule's input, so SemForge applies the rules repeatedly
until nothing changes any more, up to a fixed number of rounds, before it
validates. A rule that keeps firing beyond that is reported as an error of the
package. Rules do not count for coverage.

## Contexts and offline work

A package declares two contexts in `kms.yaml`: the
[local context](#g-local-context), the file `context.jsonld` in the package,
and the [published context](#g-published-context), the URL the platform
fetches. While you work, every command reads the local file, so a new term can
be used as soon as it is written down and nothing needs the network.

Testing a package is offline: contexts come from the package or from the copies
SemForge ships (the NGSI-LD core context, the official NGSI-LD vocabulary),
and anything else fails, named, unless `--allow-network` lets it be fetched.
A SPARQL query of a package may not call a remote endpoint (`SERVICE`).

Each [namespace](#g-namespace), the common start of a group of IRIs, gets one
agreed short name, its [prefix](#g-prefix), such as `demoShacl:`. The context
declares most of them; `kms.yaml` adds the rest. `semforge prefixes` checks
that every file uses the same prefixes.

## Versions, archives and publishing

Every package has a version, `MAJOR.MINOR.PATCH`: raise the patch for a fix,
the minor for an addition, the major for a change that makes models that were
valid invalid (`semforge version`).

Packing writes the package's [archive](#g-archive), `<name>-<version>.kms.zip`.
Inside it, [`SHA256SUMS`](#g-sha256sums) lists the [checksum](#g-checksum) of
every file. Only the package's own files go into it; anything else in the
directory is listed and left out. The [digest](#g-digest) of a package is the
checksum of `SHA256SUMS`: the same content always has the same digest, and one
changed byte changes it. The platform deploys an archive by its digest. Every
command that reads a package also reads its archive, after checking every file
against `SHA256SUMS`.

A version is a [draft](#g-draft) until it is [published](#g-publish).
`semforge publish` tests it: every test case must meet its expectations, and
coverage must reach the package's [threshold](#g-threshold), 80 % unless
`kms.yaml` sets another. Then it packs the version and adds it to the
[release record](#g-release-record) `.kms/releases.yaml`: the version, its
digest, the date and the test results. From then on that version is
immutable: a package whose content changes while its version is listed with
another digest fails `semforge verify` until the version is raised. A draft
can be packed, verified and deployed at any time.

## Components

A package can be built on other packages, its [components](#g-component). For
example, a package generated from an [OPC UA](#g-opc-ua) machine description
(see [From an OPC UA nodeset to a package](opcua-package.md)) can be the base,
with your own constraints and rules on top. A component is kept in the package
as its [archive](#g-archive), [pinned](#g-pinned) by its digest, and is
read-only; the package's own files add to it.

To change one of a component's constraints without editing the component, the
package declares an [override](#g-override) in `kms.yaml`: it names the shape,
the path and the constraint and replaces its value, removes it, or switches the
shape off. Updating a component to a newer patch or minor version checks first
that the package's own files still fit it; another major version is a new
model and is switched to deliberately (`semforge component switch`).

Tools downstream read one plain package. To [assemble](#g-assemble) a package
is to write it with its components and overrides applied, as one format 1
package. `semforge compact` and shacl2flink assemble by themselves, so an
author never needs to.

## Compaction

A package's knowledge usually holds far more than its validation reads: a
package generated from OPC UA, for example, carries every description and node
id of its machine description. Compacting writes the package's
[compacted form](#g-compacted-form), whose knowledge keeps only what the
shapes and rules can read. Before writing, `semforge compact` validates the
model and every test case with the full and with the compacted knowledge and
refuses on any difference. The compacted form is what you deploy; the package
itself is what you test and publish. The
[README's "Compaction"](../README.md#compaction) lists what is kept.

## Deployment

The [archive](#g-archive) of a package is what the platform deploys. The KMS
deployer checks it by its [digest](#g-digest), has
[shacl2flink](#g-shacl2flink) compile the shapes into streaming SQL for Apache
Flink, deploys that, and can import the model into the context broker (the
platform's store of NGSI-LD entities). From then on every change of an entity
is checked against the shapes as it happens, and a violation becomes an alert.
See the [deployer's README](../../../helm/charts/kms-deployer/README.md).

shacl2flink compiles most of SHACL, not all of it. A shape it cannot compile
would never be validated on the platform, so `semforge check` reports it as an
error.

## Glossary

Every technical word the help of a `semforge` command uses is here, and the
help uses it in exactly this sense. The page above links each one to its row.

| Term | Meaning | Example |
|---|---|---|
| <a id="g-archive"></a>archive | The packed package: one file `<name>-<version>.kms.zip`, with `SHA256SUMS` inside. See [Versions, archives and publishing](#versions-archives-and-publishing). | `dist/demo-0.2.0.kms.zip` |
| <a id="g-assemble"></a>assemble | Write a package with its components and overrides applied, as one plain package. See [Components](#components). | `semforge compact line` assembles `line` and its component `demo` first. |
| <a id="g-attribute"></a>attribute | A property of an entity in NGSI-LD; it has a value and may have a unit and a time. | `hasTemperature` of a machine, value 21.5 |
| <a id="g-checksum"></a>checksum | The SHA-256 of one file, as `SHA256SUMS` lists it. | `3f9a…  knowledge.ttl` |
| <a id="g-compacted-form"></a>compacted form | The package with its knowledge reduced to what the shapes and rules read. You deploy it. See [Compaction](#compaction). | `deploy/line-0.1.0` |
| <a id="g-component"></a>component | A package another package is built on, kept inside it as its archive and read-only. See [Components](#components). | `line` has the component `demo-0.2.0.kms.zip`. |
| <a id="g-constraint"></a>constraint | One condition of a shape on one attribute or value. | the maximum of 120 on `hasTemperature` |
| <a id="g-context"></a>context | The JSON-LD file that maps the short names in the model to full IRIs. | `context.jsonld` maps `demoEntities:` to `https://example.org/demo/entities/` |
| <a id="g-coverage"></a>coverage | The share of constraints that some test case makes fire as it asserts. See [Model and test cases](#model-and-test-cases). | 6 of 8 constraints fire in a test case: 75 % |
| <a id="g-data-view"></a>data view | How NGSI-LD data is reduced before the shapes see it. See [How NGSI-LD data meets SHACL](#how-ngsi-ld-data-meets-shacl). | only the latest of three temperature readings is validated |
| <a id="g-digest"></a>digest | `sha256:` and the checksum of `SHA256SUMS`. It identifies a package's content: one changed byte changes it. | `sha256:6705…2b85` |
| <a id="g-draft"></a>draft | A version that is not published yet. It may still change. | `0.2.0` after `semforge version minor`, before `semforge publish` |
| <a id="g-entity"></a>entity | One thing in the model, in NGSI-LD: a machine, a filter. | `urn:demo:machine:1` |
| <a id="g-entity-type"></a>entity type | The class of an entity, declared in the knowledge. | `demoEntities:Machine` |
| <a id="g-expectations"></a>expectations | What a test case declares: valid or invalid, and the constraints that must fire. | `expect: invalid`, asserting the maximum on `hasTemperature` |
| <a id="g-format"></a>format | The version of the package rules a package follows. 1: a plain package. 2: a package with components. | `format: 2` in `kms.yaml` |
| <a id="g-iri"></a>IRI | A full name on the web for a thing or a property; RDF uses them as identifiers. | `https://example.org/demo/entities/Machine` |
| <a id="g-knowledge"></a>knowledge | The ontology part of a package: entity types, attributes, vocabularies. See [What a package is](#what-a-package-is). | `knowledge.ttl` |
| <a id="g-kms-yaml"></a>kms.yaml | The package's descriptor: name, version, format, contexts, namespaces, components. | `name: demo`, `version: 0.1.0` |
| <a id="g-layout"></a>layout | Where model and test cases go: grouped under `model/`, or flat at the root. | `semforge new demo --layout flat` |
| <a id="g-local-context"></a>local context | The context file inside the package. Every command reads it while you work. See [Contexts and offline work](#contexts-and-offline-work). | `context.jsonld` |
| <a id="g-model"></a>model | The entities of the plant, in NGSI-LD. It never fails a test run. | `model/model-instance.jsonld` with one machine |
| <a id="g-namespace"></a>namespace | The common start of a group of IRIs. | `https://example.org/demo/shapes/` |
| <a id="g-ngsi-ld"></a>NGSI-LD | The standard format of the entities the platform receives (ETSI). An attribute is a small node with its value below it. | `{"hasTemperature": {"type": "Property", "value": 21.5}}` |
| <a id="g-ngsi-ld-vocabulary"></a>NGSI-LD vocabulary | The terms NGSI-LD itself defines, kept in the package. | `ngsild:hasValue` in `vocabulary/ngsild.ttl` |
| <a id="g-opc-ua"></a>OPC UA | The industrial standard whose nodesets describe machine types; packages can be generated from them. See [From an OPC UA nodeset to a package](opcua-package.md). | the pump of OPC UA for Pumps |
| <a id="g-override"></a>override | A change to one constraint of a component, stored in `kms.yaml`. See [Components](#components). | the maximum of `hasTemperature` raised to 150 for `line` |
| <a id="g-pinned"></a>pinned | Fixed to exactly one content by its digest. A pinned component cannot change unnoticed. | `line` pins `demo` by `sha256:6705…` |
| <a id="g-prefix"></a>prefix | The short name of a namespace. | `demoShacl:` for `https://example.org/demo/shapes/` |
| <a id="g-publish"></a>publish | Test, pack and record a version. It cannot change afterwards. See [Versions, archives and publishing](#versions-archives-and-publishing). | `semforge publish demo` |
| <a id="g-published-context"></a>published context | The URL of the context, which the platform fetches. See [Contexts and offline work](#contexts-and-offline-work). | `https://example.org/demo/context.jsonld` |
| <a id="g-release-record"></a>release record | `.kms/releases.yaml`: each published version with its digest, date and test results. | `0.2.0: sha256:…, 2026-12-20, 12 of 12 test cases, 83 %` |
| <a id="g-residue"></a>residue | The violations a test case produces beyond what it asserts. A change fails the test case until you accept it. See [Model and test cases](#model-and-test-cases). | a new minimum that also fires on `too-hot.jsonld` |
| <a id="g-rule"></a>rule | A SHACL rule that derives values. See [Rules](#rules). | a waste class that escalates |
| <a id="g-severity"></a>severity | How serious a violation is: violation, warning or info. | `sh:Warning` on a missing serial number |
| <a id="g-shacl"></a>SHACL | The W3C language the shapes are written in. | `sh:maxInclusive 120` |
| <a id="g-shacl2flink"></a>shacl2flink | The platform's compiler from shapes to streaming SQL for Apache Flink. | `make flink-deploy` runs it |
| <a id="g-shape"></a>shape | A SHACL shape: the constraints for one entity type, or a rule. | `demoShacl:MachineShape` |
| <a id="g-shapes"></a>shapes | The SHACL part of a package. | `shacl.ttl` |
| <a id="g-sparql"></a>SPARQL | The RDF query language; constraints and rules may be written in it. | `SELECT $this WHERE { … }` |
| <a id="g-sha256sums"></a>SHA256SUMS | The file in an archive that lists the checksum of every other file. | `3f9a…  knowledge.ttl` per line |
| <a id="g-test-case"></a>test case | A test of the shapes: a few entities in a directory under `tests/`, with an `expectations.yaml` that says what the shapes must say about them. See [Model and test cases](#model-and-test-cases). | `model/tests/test_MachineShape/bad/too-hot.jsonld` must violate the maximum on `hasTemperature` |
| <a id="g-threshold"></a>threshold | The coverage a version needs to be published: `tests.coverage` in `kms.yaml`, 80 % by default. | `tests: {coverage: 70}` |
| <a id="g-violation"></a>violation | A constraint an entity breaks. | `urn:demo:machine:1` has a temperature of 130 |
