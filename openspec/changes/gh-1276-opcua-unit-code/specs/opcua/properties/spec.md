## MODIFIED Requirements

### Requirement: Properties are followed by default
`owl2instances.py` without options SHALL follow OPC UA Properties. A Property of an object SHALL become an attribute of the object's entity: constrained in the shapes, filled in the instances and bound in the bindings like a variable of the object. A Property of a variable SHALL become a sub-attribute of the variable's attribute: constrained in the shapes under the variable's property and filled in the instances with the value the nodeset gives it. The `EngineeringUnits` Property of a variable is the exception: it SHALL become the attribute's `unitCode` as the unit codes specify, not a sub-attribute.

#### Scenario: The unit of an analog variable
- **WHEN** `owl2instances.py` is run without options on the pump example
- **THEN** the shape of `pumps:DriveMeasurementsType` requires on `pumps:hasMotorTemperature` a `unitCode` from (`"KEL"`), the instance's `pumps:hasMotorTemperature` carries `unitCode` `"KEL"`, and neither mentions `opcua:hasEngineeringUnits`

#### Scenario: A Property of a variable
- **WHEN** `owl2instances.py` is run without options on the pump example
- **THEN** the shape of `pumps:DriveMeasurementsType` constrains `pumps:hasKindOfQuantity` under `pumps:hasMotorTemperature`, and the instance's `pumps:hasMotorTemperature` carries a `pumps:hasKindOfQuantity` whose value is `temperature`, as the nodeset gives it

#### Scenario: A Property of an object
- **WHEN** `owl2instances.py` is run without options on the pump example
- **THEN** the pump's identification entity has the attribute `devices:hasManufacturer`, the shapes constrain it, and the bindings bind it

#### Scenario: A nodeset without Properties
- **WHEN** `owl2instances.py` is run without options on a nodeset that has no `HasProperty` reference
- **THEN** its shapes and instances are the same as with `--no-properties`

### Requirement: Shapes are the contract for sub-attributes
`entities.ttl` SHALL declare the attributes of entity types and SHALL NOT declare sub-attributes, also when Properties are followed. The documentation of the OPC UA tools SHALL say that the sub-attributes a variable may carry are declared only in the shapes, as nested property constraints of the variable's attribute, that a variable's unit is its attribute's `unitCode`, and SHALL describe the default, `--no-properties` and the no-op `-p`.

#### Scenario: A sub-attribute is not in the entities
- **WHEN** `owl2instances.py` is run without options on the pump example
- **THEN** `entities.ttl` does not mention `pumps:hasKindOfQuantity`, while `shacl.ttl` constrains it under `pumps:hasMotorTemperature`

#### Scenario: A reader looks up sub-attributes
- **WHEN** a reader looks up OPC UA Properties in the documentation of the OPC UA tools
- **THEN** it explains what a Property of an object and of a variable become, that a variable's `EngineeringUnits` become its attribute's `unitCode`, that the shapes are where sub-attributes are declared, with an example, and how to leave Properties out
