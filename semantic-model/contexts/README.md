# Vendored JSON-LD contexts

No build or test of this repository fetches the NGSI-LD core context from `uri.etsi.org` (#1420). An outage of that server failed the shacl2flink, opcua, SemForge and datamodel jobs and the KMS deployer's build.

## What is served

The files and their sha256 are in `semantic-model/SemForge-SDK/semforge/package/contexts/` (also the SDK's package data), listed in its `manifest.json`:

| URL | File | Version |
|---|---|---|
| `https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld` | `ngsi-ld-core-context.jsonld` | the original core context, no `@version` (see below) |
| `https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v1.9.jsonld` | `ngsi-ld-core-context-v1.9.jsonld` | 1.9 (named by the context broker in the entities it returns) |
| `https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v1.8.jsonld` | `ngsi-ld-core-context-v1.8.jsonld` | 1.8 |
| `https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v1.6.jsonld` | `ngsi-ld-core-context-v1.6.jsonld` | 1.6 |
| `https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v1.3.jsonld` | `ngsi-ld-core-context-v1.3.jsonld` | 1.3 |

**The unversioned URL** is pinned to what it served on 2026-12-14: the original core context (81 terms, no `@version`; the same file Scorpio ships), not the latest version 1.8. That is what every build and test has read under this URL. If ETSI changes what the URL serves, the builds keep the pinned copy until the file is replaced, with its sha256 in the manifest. The manifest records the date each file was compared with what its URL serves (`checked_against_url`).

**Every file is its URL's bytes.** Where the ETSI forge (https://forge.etsi.org/rep/data/ngsi-ld-openapi) has the same version, it may differ: v1.6 as the URL serves it has `attributeCount` and `attributeDetails` as `ngsi-ld:` IRIs, while `coreContext/ngsi-ld-core-context-v1.6.jsonld` at tag `v1.6.1` has bare names. The URL's bytes are pinned, since they are what the tools have read.

## Who reads them

- **Python tools**: `vendored_contexts.py` in this directory wraps rdflib's context fetch (`rdflib.plugins.shared.jsonld.context.source_to_json`). shacl2flink installs it in `lib/__init__.py`, opcua in `lib/jsonld.py` and `lib/utils.py`, and `check_sparql_expression.py` and dataservice's `startDataservice.py` directly. The pyshacl command of the opcua tests runs through `tests/owl2instances/pyshacl_vendored.py`, which installs it in that process.
- **SemForge SDK**: `semforge/package/context.py` and `offline.py` read the same manifest, since the SDK ships as a package of its own.
- **datamodel-tools**: `lib/vendoredContexts.js`, a document loader for jsonld-context-parser and jsonld.js.

## Rules

- A URL in the manifest is answered with its file after the sha256 is checked. A file that doesn't match is refused (`VendoredContextMissing`).
- Any other `uri.etsi.org` URL fails with `VendoredContextMissing`, naming the URL, instead of reaching the network. Add it to the directory and the manifest.
- Other hosts (the IndustryFusion contexts on `industryfusion.github.io`, a KMS's base URI) are fetched as before.
- `VENDORED_CONTEXTS_STRICT=1` refuses every remote context. That lists what an air-gapped installation would still need.
- `VENDORED_CONTEXTS_DIR` points the loaders at another directory with a `manifest.json` (the tests use it).

CI runs the shacl2flink, flink-plan, dataservice, SemForge, datamodel, opcua and KMS deployer jobs with `uri.etsi.org` blocked in `/etc/hosts`.
