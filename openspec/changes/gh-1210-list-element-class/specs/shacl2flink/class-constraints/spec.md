## ADDED Requirements

### Requirement: A single value is an instance of the class
For an attribute whose value shape has `sh:class C`, the validation SHALL accept a value that is an IRI of an instance of `C` or of a subclass of `C`, as the knowledge declares them, and SHALL raise `ClassConstraintComponent(<path>)` on the entity for any other value.

#### Scenario: An instance of a subclass
- **WHEN** a property's value is an instance of `D`, and the knowledge declares `D rdfs:subClassOf C`
- **THEN** no class alert is raised

#### Scenario: An instance of an unrelated class
- **WHEN** a property's value is an instance of a class that is neither `C` nor a subclass of it
- **THEN** `ClassConstraintComponent` is raised for that attribute

### Requirement: Each element of a list is an instance of the class
For a list attribute whose element shape has `sh:class C`, the validation SHALL check each element of the list. An element passes when it is an IRI of an instance of `C` or of a subclass of `C`. When any element fails, the validation SHALL raise `ClassConstraintComponent(<path>)` on the entity, once per attribute instance. The streaming validation and the offline run SHALL report the same, as a SHACL engine does.

#### Scenario: A member of the wrong class
- **WHEN** one element of a list is an instance of a class that is neither `C` nor a subclass of it, and the other elements are instances of `C`
- **THEN** `ClassConstraintComponent` is raised for that attribute

#### Scenario: Members of a subclass
- **WHEN** every element of a list is an instance of `C` or of a subclass of `C`
- **THEN** no class alert is raised

#### Scenario: A literal element
- **WHEN** an element of the list is a literal, not an IRI
- **THEN** `ClassConstraintComponent` is raised for that attribute

#### Scenario: An empty list
- **WHEN** the list has no elements
- **THEN** no class alert is raised

#### Scenario: Within an sh:or
- **WHEN** the element shape with `sh:class` is one branch of an `sh:or`, and the list has a member of the wrong class while no other branch holds
- **THEN** the `sh:or` reports the violation, as it does for its other branches

#### Scenario: On Flink
- **WHEN** the same model is validated by the deployed streaming validation
- **THEN** it raises the same class alerts as the offline run
