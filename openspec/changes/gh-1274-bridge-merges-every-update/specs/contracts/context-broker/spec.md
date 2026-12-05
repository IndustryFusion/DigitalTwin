## MODIFIED Requirements

### Requirement: Merge keeps what it doesn't name
A merge entity (CIM 009 clause 5.6.17) and a batch merge (clause 5.6.20) SHALL follow the merge patch behaviour of clause 5.5.12: replace the values the fragment names, keep every attribute, instance and sub-attribute it doesn't name, and delete a member whose value is NGSI-LD Null, `urn:ngsi-ld:null`. A batch merge SHALL apply to every entity it names. Relied on by: updates bridge, which sends every update as a batch merge of only the changed value and relies on `unitCode`, other sub-attributes and other attributes being kept, whatever values the entity holds.

#### Scenario: Sub-attributes kept
- **WHEN** a value of an attribute with a `unitCode` and a sub-attribute is merged without them
- **THEN** a read returns the new value with the same `unitCode` and sub-attribute

#### Scenario: Sub-attributes kept beside an IRI value
- **WHEN** an entity holds an attribute with a `unitCode` and a sub-attribute and another attribute whose value is an IRI `{"@id": …}`, and a batch merge names a new value of each without the `unitCode` and the sub-attribute
- **THEN** a read returns both new values, the IRI as `{"@id": …}`, and the first attribute still has its `unitCode` and sub-attribute

#### Scenario: New attribute
- **WHEN** a batch merge names an attribute the entity doesn't have
- **THEN** the attribute is added and the other attributes are unchanged

#### Scenario: Relationship deleted
- **WHEN** a Relationship is merged with the object `urn:ngsi-ld:null`
- **THEN** a read no longer returns it

### Requirement: Merge of typed and language-tagged values
A merge entity and a batch merge SHALL accept a typed value, a language-tagged string and an IRI value `{"@id": …}` as a Property's value, into an existing attribute and as a new one, and store them as sent. Relied on by: updates bridge, which merges every update, whatever values it holds. Accepted deviation (#967) of the baseline: both refuse such values with `22023`; the fork's patch (IndustryFusion/ScorpioBroker#8) removes it and SHALL be carried on the update. No platform component works around it.

#### Scenario: Typed and tagged values through a merge
- **WHEN** a declared double, a language-tagged string and an IRI value are merged into an existing entity by a batch merge and by a merge entity
- **THEN** all three are stored with their `@type`, `@language` and `@id`, and on an image without the fork's patch the batch merge reports `22023` for the entity and the merge entity answers `500`

### Requirement: IRI values use the standard's form
A platform component SHALL write a Property whose value is an IRI, such as an enum value, in the form NGSI-LD gives it, a VocabProperty (CIM 009 clause 4.5.20); `{"@id": …}` is not an NGSI-LD Value (clause 3.1). Platform deviation: Core Services, the updates bridge, the dataservice and the model tools write IRI values as `{"@id": …}` in a Property, which the broker stores through a create, an upsert, an append to `/attrs` and, with the fork's patch for #967, a merge. Converges mid-term, in a change of the components on the OPC UA path (`contracts/opcua-live-data`).

#### Scenario: IRI value written
- **WHEN** a platform component writes an enum value
- **THEN** it writes a VocabProperty, and while the platform deviation stands it writes a Property with `{"@id": …}`, the updates bridge through a batch merge like any other update
