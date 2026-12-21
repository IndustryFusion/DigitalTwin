# Glossary

| Term | Meaning | Example |
|---|---|---|
| <span id="alert"></span>Alert | The validation's verdict about one entity and one rule: open while the rule is broken. | "Filter of `urn:iff:cutter:1` not running" |
| <span id="alerta"></span>Alerta | The alert manager the platform posts alerts to. | the *Alerts* screen of XANA reads from it |
| <span id="attribute"></span>Attribute | A fact about an entity: a property (a value) or a relationship (a link). | the cutter's `temperature`, 37 °C |
| <span id="context"></span>Context | A JSON-LD document that maps short names to IRIs; the context broker loads the contexts entities name. | `temperature` → `https://industry-fusion.org/base/v0.1/temperature` |
| <span id="context-broker"></span>Context broker | The server that holds the twin: every entity and attribute. The platform runs Scorpio. | `GET /ngsi-ld/v1/entities/urn:iff:cutter:1` |
| <span id="core-services"></span>Core Services | The job that forwards the validation's verdicts as alerts, after a short wait. | waits 500 ms for a verdict to settle |
| <span id="datasetid"></span>`datasetId` | Tells apart several instances of one attribute of an entity. | two temperature sensors on one machine |
| <span id="dataspace"></span>Dataspace | The network in which factories and machine builders exchange messages and data, by the dataspace protocol. | a support request to the machine builder |
| <span id="entity"></span>Entity | A thing of the factory with an IRI, a type and attributes. | a plasma cutter `urn:iff:cutter:1` |
| <span id="escalation"></span>Escalation | In the dataspace protocol: one side asks for direct contact; only it may then end the contact or close the conversation. | "our service engineer will call you" |
| <span id="flink"></span>Flink | The streaming engine that runs the validation and Core Services. | |
| <span id="fuseki"></span>Fuseki | The SPARQL server that holds the knowledge for queries and tools. | |
| <span id="iri"></span>IRI | A global identifier of an entity, a type or an attribute. | `urn:iff:cutter:1` |
| <span id="knowledge"></span>Knowledge | The types of a package and how they relate. | "a cutter has a filter" |
| <span id="kms-deployer"></span>KMS deployer | The Kubernetes Job that deploys a package's validation or imports its main model. | `make flink-deploy` starts it |
| <span id="kms-package"></span>KMS package | The model of one factory, deployed as one unit: main model, knowledge, shapes and test cases. | `semantic-model/kms/example` |
| <span id="machine-builder"></span>Machine builder | The company that built a machine and can be asked for support. | |
| <span id="main-model"></span>Main model | The entities of a package. | the cutter and its filter |
| <span id="ngsi-ld"></span>NGSI-LD | The standard API and data model of the context broker. | |
| <span id="observedat"></span>`observedAt` | The time an attribute's value was observed. | `2026-12-20T10:00:00Z` |
| <span id="opc-ua"></span>OPC UA | The industrial protocol many machines expose their data with; the platform reads it and maps its models. | a pump's OPC UA server |
| <span id="published-context"></span>Published context | The context a package names in `kms.yaml`; the import sends every entity with it. | `context.published: https://…/context.jsonld` |
| <span id="rag"></span>RAG | Retrieval-augmented generation: XANA searches the uploaded documents and gives the model the passages it found. | the pump manual's page on cavitation |
| <span id="realm"></span>Realm | The users, roles and clients of one installation. | the realm `iff` |
| <span id="semforge"></span>SemForge | The editor (VS Code) and command line that build and check packages. | `semforge check` |
| <span id="shape"></span>Shape | A rule of a package, written in SHACL. | "a running cutter's filter is running" |
| <span id="shacl"></span>SHACL | The W3C language of the shapes. | |
| <span id="sparql"></span>SPARQL | The query language of the knowledge; some rules are written in it. | |
| <span id="support-request"></span>Support request | XANA's first message to a machine builder: the data and a request, which opens a normal conversation. | |
| <span id="test-case"></span>Test case | Entities that show a rule holding or broken; SemForge runs them. | a cutter that runs with its filter stopped |
| <span id="validation"></span>Validation | The package's shapes, running on the platform against every change. | |
| <span id="watchdog"></span>Watchdog | A job that checks the platform itself and raises alerts about it. | an alert when Core Services stops |
| <span id="xana"></span>XANA | The AI assistant of the platform: diagnosis, documents (RAG), the machine builder conversation. | |
