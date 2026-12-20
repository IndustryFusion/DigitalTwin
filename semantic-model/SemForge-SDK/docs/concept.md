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

`semforge new` and `semforge init` write a package with all of this that
already validates and has one example on each side of one constraint. The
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
`semforge retarget` points the model at either one.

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
with its components and overrides applied as one format 1 package
(`semforge assemble`).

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

shacl2flink compiles most of SHACL, not all of it. `semforge export` checks a
package against what shacl2flink can compile and writes the three parts as the
platform reads them, for a tool that reads no packages.

## Glossary

| Term | Meaning |
|---|---|
| archive | the packed package, `<name>-<version>.kms.zip`, with `SHA256SUMS` ([Versions, archives and publishing](#versions-archives-and-publishing)) |
| assemble | write a package with its components and overrides applied as one plain package ([Components](#components)) |
| compacted form | the package with its knowledge reduced to what validation reads ([Compaction](#compaction)) |
| component | a package another package is built on, kept in it as its archive ([Components](#components)) |
| constraint | one condition of a shape on one path, such as a maximum ([Model and examples](#model-and-examples)) |
| constraint identity | shape, path and constraint, such as `MachineShape/hasPressure/MaxInclusiveConstraintComponent` |
| context | the JSON-LD context that maps the model's short names to IRIs; local or published ([Contexts and offline work](#contexts-and-offline-work)) |
| coverage | the share of constraints that some example makes fire as it asserts ([Model and examples](#model-and-examples)) |
| data view | how NGSI-LD data is reduced before the shapes see it, e.g. the latest observation per dataset ([How NGSI-LD data meets SHACL](#how-ngsi-ld-data-meets-shacl)) |
| digest | `sha256:` and the checksum of `SHA256SUMS`: identifies a package's content |
| draft | a version not yet published |
| example | a test case: entities with an `expectations.yaml` ([Model and examples](#model-and-examples)) |
| expectations | what an example declares: valid or invalid, and the constraints that must fire |
| format | the version of the package rules a package follows: 1 plain, 2 with components |
| knowledge | the ontology part of a package ([What a package is](#what-a-package-is)) |
| layout | where model and examples go: grouped under `model/`, or flat at the root |
| model | the NGSI-LD entities of the plant; never fails a test run |
| override | a change to a component's constraint, declared in `kms.yaml` ([Components](#components)) |
| publish | test, pack and record a version; it is immutable afterwards |
| release record | `.kms/releases.yaml`: every published version with digest, date and test results |
| residue | what an example produces beyond its assertions, recorded so that changes show ([Model and examples](#model-and-examples)) |
| rule | a SHACL rule that derives values ([Rules](#rules)) |
| shapes | the SHACL part: constraints and rules |
| violation | a constraint an entity breaks |
