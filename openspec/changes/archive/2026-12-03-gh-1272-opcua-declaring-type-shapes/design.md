# Design

## Context

owl2instances scans the types used by the instances of a model and writes one node shape per type (`sh:targetClass`), the knowledge (`entities.ttl`: classes, `rdfs:subClassOf`, attribute domains) and the instances. OPC UA defines a fully inherited instance declaration hierarchy, and the generator followed it literally: the shape of a type held the declarations of all its supertypes and of its (first) interface. pySHACL and shacl2flink both evaluate `sh:targetClass` over `rdfs:subClassOf*` of the knowledge, so a shape on the declaring type already applies to the instances of every subtype. See proposal.md for the defects this causes.

The instance scan looks up, for every member of every entity, which declaration (modelling rule and path) it fulfils. With the declarations moved to their declaring types, that lookup has to search the type's shape and then the shapes of its superclasses.

## Goals / Non-Goals

**Goals:**
- One shape per declaring type or interface, applied through the class hierarchy.
- Keep the generated instances and the validation result of a correct model unchanged.
- Keep the build time of large packages at or below today's.

**Non-Goals:**
- Changing how instance declaration additions are validated (`opcua/instance-declaration-shapes`).
- Changing shacl2flink: it already handles `sh:targetClass` over the class hierarchy.

## Decisions

### Interfaces are superclasses
A type that implements an interface is written as `rdfs:subClassOf` the interface, and the interface gets its own shape, created once. Every `HasInterface` of a type is followed.
- *Alternative: keep copying interface members into each implementing type.* Rejected: duplicates constraints, and the copies were exactly where the second interface got lost.
- *Alternative: a `sh:node` reference from the type shape to the interface shape.* Rejected: it needs a second mechanism next to `sh:targetClass` and gives no class membership in the knowledge, which queries and SemForge views use.

### Declarations stay in the shape of their declaring type
`scan_type` writes only the type's own declarations; the shapes of its nearest supertype and its interfaces are created once and recorded per type, nearest first. A final pass compares each redeclaration with the declaration it overrides: identical ones are removed from the subtype's shape; narrowing ones stay, and both apply; the override consistency check (a redeclared class must be a subclass of the inherited one) moves into this pass and keeps reporting as before. Shapes of superclasses without any rule are removed.
- *Alternative: drop every redeclaration and rely on the supertype's shape.* Rejected: a narrowing redeclaration (optional → mandatory, class → subclass) is a real constraint of the subtype.
- *Alternative: keep only the narrowest declaration.* Rejected for an incompatible override: OPC UA does not allow it, and keeping both makes validation report it, in addition to the generator's report.

### The declaring type is the attribute's domain
The domain of an attribute is the type or interface that declares it; a redeclaration removes the redeclaring type as a domain. A view of a type shows its own attributes and, through the hierarchy, the inherited ones where they are declared. A redeclaration is compared with the nearest declaration of the same path in the type's superclasses, in the order the scan records them: the type's interfaces, then its supertype and what that inherits.
- *Alternative: a domain per type that declares or redeclares it (today's behaviour).* Rejected: a redeclaration does not introduce the attribute, and several domains read as an intersection in RDFS.
- *Alternative: exactly one domain per attribute, e.g. the nearest declaring superclass.* Rejected: when two superclasses that are not subclasses of one another (a supertype and an interface) both declare a member of that name, both declarations are real and both shapes apply; picking one domain would hide the other. Both stay domains, as both declare it.

### Member lookups walk the shapes
The lookup of a member's declaration searches the type's shape, then the recorded superclass shapes. It was one SPARQL query per lookup over the whole shapes graph; with several shapes per type that made the instance scan of a large package about seven times slower. The lookup now walks the properties of the shapes in question and applies the query's conditions unchanged (relationship members only, name match by semantic bridge or local name, placeholder by pattern, name matches first), returning rows of the query's form, so the chosen declaration is the same.
- *Alternative: cache the query results per (type, name).* Rejected: the keys are many (every member name of every entity) and the first lookup per key still pays the full query.
- *Alternative: one query per type that returns all its members.* Viable, but it duplicates the matching logic in SPARQL and Python; walking the shapes keeps one implementation.

### Enumeration defaults follow the value rank and the enumeration
An enumeration variable without value gets a default by value rank, as for the other data types: scalar default member for a rank < 0 or none, else a list sized by the array dimensions or empty. The knowledge queries that map a value to a member and pick the default require the value node's `base:hasValueClass` to be the enumeration asked for; the default breaks a tie of lowest values by the member name.
- *Alternative: leave arrays without value out of the instance.* Rejected: a mandatory array would then be reported missing.

## Risks / Trade-offs

- [Packages built before the change have other shapes and knowledge] → They are rebuilt from the model; validation results of correct models are unchanged, which the existing owl2instances cases and the pySHACL comparison check.
- [A consumer reads constraints from the shape of one type only and misses inherited ones] → The class hierarchy is in the knowledge already, and pySHACL and shacl2flink follow it (checked by the owl2instances cases and the kms-constraints fixture). The opcua README states where a declaration's constraint lives.
- [The shape walk diverges from the former query] → The rows keep the query's form and order; the unit tests on real shapes (placeholders, bridges, declaration shapes) are unchanged and must pass.
- [Two shapes apply to one attribute after a narrowing redeclaration, so a violation can be reported twice] → Accepted; each report names the rule that is broken.

## Migration Plan

No migration: rebuild KMS packages from their OPC UA models. Rollback is reverting the change and rebuilding.
