# Tasks

## 1. Interfaces as superclasses

- [x] 1.1 Follow every `HasInterface` of a node and list the interfaces of types and their subclasses; verified by unit tests in `semantic-model/opcua/tests` for a type with two interfaces and an interface hierarchy (`make test` in `semantic-model/opcua`).
- [x] 1.2 Write `rdfs:subClassOf` from a type to each of its interfaces into the knowledge and create one shape per interface instead of copying interface members into type shapes; verified by the owl2instances case `test_interfaces` (same instances and pySHACL result, one shape per interface) and query1 of `test_declaring_type_shapes`.

## 2. Declarations in the shape of the declaring type

- [x] 2.1 Scan only a type's own declarations into its shape and create the shapes of its nearest supertype and interfaces once, recorded nearest first; verified by unit tests and the owl2instances case `test_declaring_type_shapes` (missing `hasLocation` of the abstract supertype and missing `hasLabel` of the second interface are reported).
- [x] 2.2 Compare each redeclaration with the inherited one: drop identical ones, keep narrowing ones, run the override consistency check there, remove shapes without rules; verified by `test_declaring_type_shapes` (missing narrowed `hasSerial` and `hasPart` without `SubPartType` reported; no `hasCounter`/`hasNote` in the `DeviceType` shape) and `test_object_subtypes_inheritance_wrong` (generator report and pySHACL violation).
- [x] 2.3 Make the declaring type or interface the attribute's `rdfs:domain` and remove a redeclaring type as domain; verified by query2 of `test_declaring_type_shapes` and a unit test where a supertype and an interface of the same type both declare a member of the same name (both are domains, the type is not).
- [x] 2.6 Remove the shapes of supertypes and interfaces that declare no member with a rule, keeping the shapes of types that instances have; verified by the unit test for empty superclass shapes and a unit test for an interface without members (no shape, still `rdfs:subClassOf`).
- [x] 2.4 Search the type's shape, then its recorded superclass shapes, in the member lookups of the instance scan (modelling rule and path, placeholder, declaration shape, rules); verified by the unit tests on real shapes in `test_libshacl.py` and the full owl2instances suite (`cd semantic-model/opcua/tests/owl2instances && bash test.bash`).
- [x] 2.5 Update the expected SHACL of the existing owl2instances cases whose shapes change, keeping their instances and pySHACL results unchanged; verified by the full owl2instances suite.

- [x] 2.7 Widen a folder type's redeclaration of a reference with another class to the common supertype in both declarations, and keep a narrowed non-hierarchical reference of a non-folder type; verified by unit tests for a folder and a peer relationship and the owl2instances cases test_folder_redeclaration (folder) and test_reference_types_properties (non-folder).
- [x] 2.8 Match a member over the rows of the type's and its superclasses' shapes together, nearest declaration per path, so a superclass's fixed-name member wins over an own placeholder; resolve the superclass hierarchy when asked instead of copying it; skip an invalid placeholder pattern; verified by unit tests that fail without each change.
- [x] 2.9 Keep an interface outside BaseInterfaceType (with its supertypes below BaseObjectType) after the warning; verified by the updated interface walk tests and the owl2instances case test_interface_outside_hierarchy (a mandatory member of such an interface is reported missing).

## 3. Member lookup performance

- [x] 3.1 Replace the per-lookup SPARQL query by walking the properties of the shapes in question, returning rows of the query's form; verified by the unit tests (the two tests that mocked the query mock the walk) and an identical owl2instances output for the Pumps companion specification before and after, with its build time stated in the PR.

## 4. Enumerations

- [x] 4.1 Default an enumeration variable without value by value rank (scalar default member, or a list sized by array dimensions, else empty); verified by unit tests for the value ranks and lengths and the owl2instances case `test_enum_array_default` (mandatory array without value conforms; scalar keeps its default), which fails on the code before the change.
- [x] 4.2 Resolve enumeration values and defaults within the enumeration asked for and break ties of the default by member name; verified by unit tests with two enumerations sharing members, a tie test, and `test_enum_array_default` (`Mode` and `ModeValue` hold `OTHER`; query1 checks the value nodes).

- [x] 4.3 Bind an enumeration variable of value rank 0 as an array, like its instance; verified by a unit test of the binding per value rank.

## 5. Streaming validation and documentation

- [x] 5.1 Add the shacl2flink fixture `kms-constraints/test36` (a class with two superclasses over two levels, a narrowing redeclaration); verified by `make test-kms` and `make test-pyshacl-compare` in `semantic-model/shacl2flink` (0 missed, 0 extra) and `make test-opcua-shapes`.
- [x] 5.2 Document in `semantic-model/opcua/README.md` that each declaration lives in the shape of its declaring type, interfaces are superclasses, how redeclarations are handled, and the attribute's domain; verified by review of the README section.
- [x] 5.3 Measure the coverage of the changed opcua code (above 80 %) and run `make lint` in `semantic-model/opcua`; verified by the numbers in the PR body.
