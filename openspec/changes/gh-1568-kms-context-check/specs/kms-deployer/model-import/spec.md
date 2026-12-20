## ADDED Requirements

### Requirement: The contexts are loaded before anything is written
Before it reads which entities exist, the model import SHALL load every context URL its entities will carry, each once, except the NGSI-LD core context, and SHALL refuse the import when one does not answer 200 with a JSON object holding `@context`. A dry run SHALL do the same. The refusal SHALL name the URL and the reason, say whether it is the package's published context or one the entities name, report the outcome `rejected` at step `import`, and leave the broker unchanged.

#### Scenario: A published context that is not JSON-LD
- **GIVEN** a package whose published context answers 200 with an HTML page
- **WHEN** a dry run or an import of its model runs
- **THEN** the result is `rejected` at step `import`, its message names the URL, the reason and that it is the package's published context, and the broker has none of the model's entities

#### Scenario: A context the entities name
- **GIVEN** a package that declares no published context, whose entities name a context that answers 404
- **WHEN** an import of its model runs
- **THEN** it is refused before anything is written, and the message names the URL and says the entities name it

#### Scenario: Contexts that load
- **GIVEN** entities naming the core context and a context that answers 200 with a JSON object holding `@context`
- **WHEN** a dry run or an import runs
- **THEN** that context is loaded once, the core context is not loaded, and the import goes on as without the check
