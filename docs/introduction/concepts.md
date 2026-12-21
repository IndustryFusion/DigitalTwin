# Key concepts

The concepts build on each other; each is explained before the next one uses it.

**Entity.** A thing of the factory: a machine, a part, a sensor. It has an ID, which is an
[IRI](glossary.md#iri), and a type, for example a plasma cutter with the ID `urn:iff:cutter:1` and the type
`Cutter`.

**Attribute.** A fact about an entity. A *property* holds a value, such as the cutter's temperature of 37 °C. A
*relationship* links to another entity, such as the cutter's filter. Several instances of one attribute are told
apart by a [`datasetId`](glossary.md#datasetid).

**Context broker.** The server that holds every entity and attribute: the twin itself. Machines and tools read and
write entities through its API, [NGSI-LD](glossary.md#ngsi-ld).

**KMS package.** The model of one factory, deployed as one unit. It holds four parts:

- the *main model*: the factory's entities, such as the cutter and its filter;
- the *knowledge*: the types and how they relate, for example that a cutter needs a filter;
- the *shapes*: the rules, written in [SHACL](glossary.md#shacl), for example "a running cutter's filter is running";
- *test cases*: entities that show a rule holding or broken.

[SemForge](glossary.md#semforge) builds and checks packages; see [KMS packages](../../semantic-model/kms/README.md).

**Context.** The package's [JSON-LD context](glossary.md#context) maps short names, such as `temperature`, to IRIs.
The package names it as its *published context*, and the context broker loads it for every entity that names it.

**Validation.** The package's shapes, running on the platform against every change of an attribute.

**Alert.** The validation's verdict about one entity and one rule: open while the rule is broken, closed when it
holds again. Alerts appear in [Alerta](glossary.md#alerta) and on the Kafka topic `iff.alerts`.

**Realm.** The users, roles and clients of one installation, kept in Keycloak. XANA keeps its documents per realm.

**Machine builder.** The company that built a machine. A factory reaches it through the
[dataspace](glossary.md#dataspace), with a [support request](glossary.md#support-request).
