# kms-deployer/model-import Specification

## Purpose
Defines the model target of the KMS deployer: its one action, `import`, which writes the package's main model into the context broker as an idempotent upsert, what of the package it writes, and what its dry run reports. The import keeps no deployment state and deletes nothing.

## Requirements

### Requirement: Only the package's main model
The model import SHALL write the entities of the package's own model-instance role and no other content: not the models of its components, nor its knowledge, shapes or examples. It SHALL write to the context broker only, not to Fuseki, Flink or Kafka.

#### Scenario: A package with a component
- **WHEN** a package whose component has a model of its own is imported
- **THEN** the broker holds the entities of the package's own model-instance role and none that only the component's model holds

#### Scenario: Nothing else changes
- **WHEN** a model is imported
- **THEN** the Fuseki graphs, the validation statementset and its fingerprint are as before

#### Scenario: No main model
- **WHEN** a package without entities in its own model-instance role is imported
- **THEN** the Job exits with code 5, its result has outcome `precondition` and says that the package has no main model, and the broker received no request

### Requirement: The most recent instance of an attribute
For each entity, attribute and dataset (no `datasetId` being the default instance), sub-attributes included, the model import SHALL write only the most recent instance by the platform's rule that validation reads: the greatest `observedAt`, an instance without one counting as now. Documents with the same entity id SHALL be merged first. A package in which two instances are tied for the most recent SHALL be rejected, naming the entity and attribute, and nothing SHALL be changed.

#### Scenario: Three values over time
- **WHEN** an entity's attribute has three instances without `datasetId`, observed at 10:00, 12:00 and 11:00
- **THEN** the broker holds the attribute once, with the value observed at 12:00

#### Scenario: Two datasets
- **WHEN** an attribute has two instances with `datasetId` `urn:a` and two with `urn:b`, each with two timestamps
- **THEN** the broker holds one instance per dataset, each the latest of its dataset

#### Scenario: Without a timestamp
- **WHEN** an attribute has one instance without `observedAt` and one with it
- **THEN** the broker holds the one without `observedAt`

#### Scenario: A tie
- **WHEN** an attribute has two instances of the same dataset with the same `observedAt`
- **THEN** the Job exits with code 3, its result names the entity and the attribute, and nothing has changed

### Requirement: Entities name the package's published context
The model import SHALL send each entity with the package's published context as its `@context`, as the package's broker export does, so that the broker expands it as the package defines. A package that declares no published context SHALL send its entities with the contexts they name.

#### Scenario: A package context
- **WHEN** a model is imported whose package declares a published context
- **THEN** every entity the broker received names that context, and a read with it returns the attributes by the package's short names

### Requirement: An idempotent upsert
The model import SHALL create the model's entities that do not exist and update those that exist, overwriting the attributes the model names and keeping all others. It SHALL delete no entity and no attribute, and SHALL keep no record of what it wrote: importing the same package again SHALL leave the broker as one import left it.

#### Scenario: Attributes devices write
- **GIVEN** an entity written by a device, with an attribute the model does not name
- **WHEN** a model that names the same entity id is imported
- **THEN** the entity holds the model's attributes and keeps the device's attribute

#### Scenario: Imported twice
- **WHEN** the same package is imported twice
- **THEN** the second import reports nothing to create, every entity as an update, and the broker's entities are as after the first import

#### Scenario: A smaller package
- **GIVEN** an imported model of entities A, B and C
- **WHEN** a package with only A is imported
- **THEN** A holds the new package's values, and B and C still exist unchanged

#### Scenario: No deployment state
- **WHEN** a model has been imported
- **THEN** no ConfigMap or other object of the platform records the import; the Job's result and log are its only report

### Requirement: A dry run reports the changes
With a dry run, the model import SHALL change nothing and report the number of the model's entities, of those it would create and of those it would update, and log the id of each with its class.

#### Scenario: Before an import
- **GIVEN** the broker holds entity A, and not E
- **WHEN** a dry run imports a model of A and E
- **THEN** the result reports 2 entities, 1 to create and 1 to update, the log names E as create and A as update, and the broker is unchanged

### Requirement: The broker is reached with the deployer's own client
The model import SHALL authenticate to the broker with a client of its own, whose credentials only the deployer can read, and whose token carries `Factory-Admin`.

#### Scenario: Requests of the deployer
- **WHEN** a model is imported
- **THEN** every request the broker received from the deployer carries a token issued to the client `kms-deployer`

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
