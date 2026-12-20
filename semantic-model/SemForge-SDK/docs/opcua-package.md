# From an OPC UA nodeset to a package

This guide is the second path to a KMS package: generated from OPC UA, not
written by hand. An OPC UA server describes a machine with the types of its
companion specifications (OPC UA for Pumps, for Machinery, …), published as
nodesets, XML files. The tools in
[`semantic-model/opcua`](../../opcua/README.md) translate the companion
specifications and an instance nodeset, one concrete machine, into an
ontology, SHACL shapes and NGSI-LD entities, and assemble them into a package
that SemForge verifies, compacts and packs like any other.

The example is the pump of the OPC UA for Pumps specification. Every command
below is run by a test (`tests/unit/test_opcua_guide.py`, in the `Build`
workflow's job `opcua-kms-packages`), in this order, in `semantic-model/opcua`.
The [getting-started guide](getting-started.md) explains packages, examples and
components; this one assumes them.

## What you need

- SemForge, installed so that `semforge` is on your path:
  [installation.md](installation.md).
- The OPC UA tools' own Python environment. They pin other versions of rdflib
  and pyshacl than SemForge, so they get a virtual environment of their own:

  <!-- not run: the test runs in an environment set up this way -->
  ```console
  cd semantic-model/opcua
  python3 -m venv .venv && . .venv/bin/activate
  make setup
  ```

- Network access: the nodesets come from the OPC Foundation's repository on
  GitHub, the base ontology from `industryfusion.github.io`.

The Makefiles find SemForge in the SDK's development venv unless told
otherwise; with SemForge installed, every target that calls it gets
`SEMFORGE=semforge`.

## 1. The companion specifications as ontologies

Each companion specification becomes an OWL ontology, `<name>.owl.ttl`, which
imports the ones it builds on. The pump needs the core specification, Devices
(DI), Machinery and Pumps:

```bash
make -f translate_default_nodesets.make core.owl.ttl di.owl.ttl machinery.owl.ttl pumps.owl.ttl
```

`translate_default_nodesets.make` downloads each nodeset and runs
`nodeset2owl.py` on it. A file that exists is not built again;
`make -f translate_default_nodesets.make` alone builds every specification it
knows.

## 2. The machine

The instance nodeset describes one pump. `nodeset2owl.py` translates it into
the instance ontology, and `owl2instances.py` derives from it the SHACL shapes
of the pump's types, the NGSI-LD entities of the pump and its components, the
entity declarations and the JSON-LD context:

```bash
make -f translate_pumpExample.make all
```

This writes `instanceexample.owl.ttl`, `shacl.ttl`, `instances.jsonld`,
`entities.ttl` and `context.jsonld` here. Each example has its own Makefile,
`translate_<example>.make`; all of them write these same names, so run
`clean` between two examples (step 5).

## 3. The package

`owl2kms.py` assembles them into a package. The knowledge holds the instance
ontology, the entities and every ontology they import, so the package carries
its whole type system; the model is `instances.jsonld`. It also holds the
**rule sets** of the specifications it copies: rules their nodesets cannot
express, such as a value staying within its `EURange`. The package target writes
`../kms/opcua-pumps`:

```bash
make -f translate_pumpExample.make package SEMFORGE=semforge
semforge verify ../kms/opcua-pumps
semforge validate ../kms/opcua-pumps
```

`verify` checks the package against the format, `validate` the pump against
the shapes. The package has no examples: it is a draft, `semforge publish`
refuses it, and its tests are written in a package built on it (step 6).
`semantic-model/kms` ignores `opcua-*`: generated packages are never
committed.

## 4. The compacted form

The knowledge holds every description, node id and display name of four
specifications, far more than validation reads. Its compacted form keeps only
what the shapes, rules and queries can read, after validating with both and
finding no difference:

```bash
make -f translate_pumpExample.make compact SEMFORGE=semforge
semforge verify ../kms/opcua-pumps-compact
```

The compacted form is written beside the package, as
`../kms/opcua-pumps-compact`, and is the one to deploy. The
[README's "Compaction"](../README.md#compaction) says what it keeps.

## 5. Another machine of the same types

Your own machine is another instance nodeset of the same companion
specifications. The variables of the example's Makefile select it:
`INSTANCE_URL` (a file or a URL), `PACKAGE_NAME`, and where needed
`PACKAGE_VERSION`, `INSTANCE_TYPE` (the type of the machine's top node) and
`SERVER_URI`. This one is the pump of the test suite with a motor temperature
of 401.0 against an `EURange` of 0.0 to 400.0:

```bash
make -f translate_pumpExample.make clean
make -f translate_pumpExample.make package compact INSTANCE_URL=tests/owl2instances/test_pumps_eurange.xml PACKAGE_NAME=opcua-pumps-eurange SEMFORGE=semforge
semforge validate ../kms/opcua-pumps-eurange  # exits 1
make -f translate_pumpExample.make clean
```

The rule `EURange` of the core rule set fires: `validate` reports the
temperature and exits 1. For machines of other specifications, copy the
Makefile of the example closest to yours and change its variables: the
instance nodeset, the namespaces, the instance type, and
`INSTANCE_DEPENDENCIES`, the ontologies of step 1 it builds on.

## 6. Your rules on top

The generated package is a base. Your own constraints, rules and examples go
into a package built on it, with the generated one as a **component**: when the
nodeset changes, the base is generated again and replaced, and your package
stays as it is. Here the plant switches the rule `EURange` off for its pump, then
writes one plain package and compacts it:

```bash
mkdir -p dist
semforge pack ../kms/opcua-pumps-eurange -o dist/opcua-pumps-eurange-0.1.0.kms.zip
semforge new plant --namespace https://example.org/plant/
semforge component add dist/opcua-pumps-eurange-0.1.0.kms.zip --to plant
semforge override uarules:EURange --deactivate --in plant
semforge assemble plant -o dist/plant-0.1.0
semforge validate dist/plant-0.1.0
semforge compact dist/plant-0.1.0 -o deploy/plant-0.1.0 --pack
semforge verify deploy/plant-0.1.0.kms.zip
```

The same pump validates now: the override has switched the rule off.
`deploy/plant-0.1.0.kms.zip` is what the platform deploys, as in the
[getting-started guide](getting-started.md#8-reach-the-platform). Remove what
this guide wrote here:

```bash
rm -rf plant dist deploy
```

## Every Make target

All of them run in `semantic-model/opcua`.

`translate_<example>.make`, one per example (`pumpExample`, `laserExample`,
`simpleExample`; `make -f translate_pumpExample.make <target>`):

| Target | What it does |
|---|---|
| `all` | translates the instance nodeset: the instance ontology, `shacl.ttl`, `instances.jsonld`, `entities.ttl` and `context.jsonld`, building the ontologies it needs first |
| `package` | assembles them with `owl2kms.py` into `$(KMS_OUT)/$(PACKAGE_NAME)`, replacing what was there, with the rule sets of `RULESETS` |
| `compact` | writes the compacted form of that package to `$(KMS_OUT)/$(PACKAGE_NAME)-compact` with `semforge compact` |
| `clean` | removes the files `all` wrote |
| `package-name` | checks `PACKAGE_NAME`; `package` and `compact` run it first |

Their variables:

| Variable | Default | What it selects |
|---|---|---|
| `KMS_OUT` | `../kms` | the directory the packages are written to |
| `PACKAGE_NAME` | `opcua-pumps`, `opcua-laser`, `opcua-simple` | the package's name and directory |
| `PACKAGE_VERSION` | `0.1.0` | the version in `kms.yaml` |
| `RULESETS` | `all` | the rule sets the package holds: `all`, `none`, or a list such as `core` |
| `SEMFORGE` | `../SemForge-SDK/venv/bin/semforge` | the `semforge` that assembles and compacts; `semforge` for an installed one |
| `KMS_ALLOW_HOSTS` | `industryfusion.github.io` | the only hosts imports are downloaded from |
| `INSTANCE_URL` | the example's nodeset | the instance nodeset, a file or a URL |
| `INSTANCE_TYPE` | the example's machine type | the type whose instances become the model |
| `SERVER_URI` | `urn:example:opcua-server` | the server URI that identifies the instance nodes |

`translate_default_nodesets.make` (`make -f translate_default_nodesets.make <target>`):

| Target | What it does |
|---|---|
| (none) or `all` | translates every companion specification it knows |
| `<name>.owl.ttl` | translates one, after those it imports |
| `nodeset2owl-<name>` | the same, by the specification's name, e.g. `nodeset2owl-pumps` |
| `print-nodesets` | prints the nodesets' URLs as shell variables: `source <(make -f translate_default_nodesets.make -s print-nodesets)` |
| `clean` | removes what it wrote |

`Makefile` (`make <target>`):

| Target | What it does |
|---|---|
| `setup`, `setup-dev` | install the tools' dependencies, and the development tools, into the current Python |
| `kms-packages` | builds the package and its compacted form for all three examples, and `kms-eurange-package` |
| `kms-eurange-package` | builds `opcua-pumps-eurange` (step 5) and its compacted form |
| `kms-packages-check` | verifies every generated package and compacted form, validates the pump and the simple example, and checks the pump's units and rule sets |
| `rulesets-check` | checks the rule sets in `rulesets/` (form, catalogue, examples, coverage, version) and packs them to `../kms/rulesets` |
| `test` | the tools' own tests |
| `lint` | flake8 |

The tools themselves (`nodeset2owl.py`, `owl2instances.py`, `owl2kms.py`, …)
are described in [the opcua README](../../opcua/README.md), the
OPC UA mapping in [its docs](../../opcua/docs/README.md).
