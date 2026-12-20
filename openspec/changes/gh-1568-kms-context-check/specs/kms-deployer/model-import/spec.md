## ADDED Requirements

### Requirement: The broker loads the contexts before anything is written
Before it reads which entities exist, the model import, and its dry run, SHALL have the broker load each context URL the entities will carry, except the NGSI-LD core context, by a read that names it. The import SHALL be refused, with the outcome `rejected` at step `import` and the broker unchanged, when the broker answers `LdContextNotAvailable` or does not answer within a bounded time per URL.

#### Scenario: A published context that is not JSON-LD
- **GIVEN** a package whose published context answers 200 with an HTML page
- **WHEN** a dry run or an import of its model runs
- **THEN** the result is `rejected` at step `import`, and the broker has none of the model's entities

#### Scenario: A context only the deployer reaches
- **GIVEN** entities naming a context served by a Service inside the cluster, which the broker's egress policy does not reach
- **WHEN** an import of its model runs
- **THEN** it is refused before anything is written

#### Scenario: Contexts that load
- **GIVEN** entities naming the core context and a context the broker loads
- **WHEN** a dry run or an import runs
- **THEN** the broker is asked for that context once and not for the core context, and the import goes on as without the check

### Requirement: A refused context is explained
The refusal SHALL name the URL, say whether it is the package's published context or one the entities name, and give the reason: what the deployer finds when it loads the URL itself within the same bounded time (no answer, a status other than 200, not JSON, JSON without an `@context`, the time that ran out), or that the deployer can load it and the broker's network does not reach it, or that the broker did not answer in time. It SHALL say that nothing has been written.

#### Scenario: The published context's reason
- **GIVEN** a package whose published context answers 200 with an HTML page
- **WHEN** an import of its model is refused
- **THEN** the message names the URL, that it is the package's published context and that it is not JSON

#### Scenario: A context the entities name
- **GIVEN** a package that declares no published context, whose entities name a context that answers 404
- **WHEN** an import of its model is refused
- **THEN** the message names the URL, says the entities name it, and gives HTTP 404

#### Scenario: Out of the broker's reach
- **GIVEN** entities naming a context served by a Service inside the cluster
- **WHEN** an import of its model is refused
- **THEN** the message says that the deployer can load the context and the broker's network does not reach it

#### Scenario: A broker that does not answer in time
- **GIVEN** a broker that does not answer the read naming a context within the bounded time
- **WHEN** an import runs
- **THEN** it is refused and the message names the time
