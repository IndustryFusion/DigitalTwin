# Supported Features for the SHACL to Flink transformation

## Target Nodes

SHACL defines a mechanism to select the node which is validated. The following mechanisms are supported


<table>
<tr>
<th> Feature </th>
<th> Example </th>
<th> Implemented </th>
</tr>
<tr>
<td>

```turtle
sh:targetClass
```
</td>
<td>

```turtle
cutterTemperatureShape a sh:NodeShape ;
    sh:targetClass iffbase:Cutter ;
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:targetSubjectsOf
```
</td>
<td>

```turtle
uarules:EURange a sh:NodeShape ;
    sh:targetSubjectsOf opcua:hasEURange ;
```

</td>
<td style="font-size: 50px;color: green;">&#10003; for SPARQL constraints whose predicate is a sub-attribute: the attributes which carry it, at any depth (see <a href="#attributes-as-focus-nodes">Attributes as focus nodes</a>)</td>
</tr>
</table>

`sh:targetNode`, `sh:targetObjectsOf`, `sh:target` (a SPARQL target) and implicit class targets (a shape that is a
class itself) are not compiled. A SPARQL constraint or rule with such a target stops the build, see
[What is read](#what-is-read).


## Constraint Components

<table>

<tr>
<th> Feature </th>
<th> Example </th>
<th> Implemented </th>
</tr>

<tr>
<td>

```turtle
sh:class
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasState ;
        sh:property [
            sh:class ontology:MachineState ;
        ]
    ] .
```

On the elements of a list (a member shape under `ngsi-ld:hasValueList`, as the
OPC UA generator writes for every enumeration or array variable) `sh:class` is
**not checked yet**; the element `sh:datatype` is. The build compiles the rest of
such a shape and prints one warning per shape and attribute, in `make build` and
in the deployer's log: `WARNING: sh:class on the elements of a list attribute is
not checked, see #1453: shape …, attribute … (class …)`. The check itself is #1453.

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>

<tr>
<td>

```turtle
sh:datatype
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasTemperature ;
        sh:property [
            sh:datatype xsd:double ;
        ]
    ] .
```

How numbers are typed: see [Datatypes of numbers](#datatypes-of-numbers).

The check does not need `sh:nodeKind`. Without one it judges only the values
of `ngsi-ld:hasValue`: an IRI and a geometry violate every datatype, and a
Relationship, ListProperty or JsonProperty has no such value and satisfies the
shape. With `sh:nodeKind sh:Literal` those are reported by the node kind check.
A Property whose value is a JSON object is reported like an IRI by the SQLite
checks only: it does not reach Flink, so nothing is raised for its value there.

Without `sh:nodeKind`, the datatypes of an `sh:and`, and of an `sh:or` whose
branches all state one, are judged for each instance, and the alert names
`sh:datatype`. Not judged is a datatype inside `sh:not`, inside `sh:xone`, in an
`sh:or` with a branch that states none, states `sh:nodeKind` `sh:Literal` or
`sh:IRI`, has an `sh:path` or is deactivated, or under a connective of a node shape or of an
enclosing attribute; and not the datatype of a shape with `sh:deactivated true`,
nor `rdf:JSON`. On Flink a plain number or boolean satisfies a list with
`rdf:langString`: it arrives without a type, as a language-tagged string does.

With `sh:nodeKind sh:Literal` a value is judged as without it: a value declared
with one of the listed datatypes satisfies the list (`xsd:decimal` beside
`xsd:integer`), a language-tagged string satisfies `rdf:langString`, a declared
`xsd:boolean` may be written `1` or `0`, and a declared datatype is compared
whole, so `xsd:gYearMonth` does not satisfy `xsd:gYear`.
In this check a value declared with any datatype of a list satisfies the list, a
declared boolean may be written `1` or `0` and a declared double `INF`, `-INF` or
`NaN`, and a declared type has to be the
required one exactly; with `sh:nodeKind sh:Literal` only lists of `xsd:double`,
`xsd:integer`, `xsd:boolean` and `xsd:string` are judged by the declared type.

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:nodeKind
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasTemperature ;
        sh:property [
            sh:nodeKind sh:Literal ;
        ]
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:minCount
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasTemperature ;
        sh:minCount 1 ;
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:maxCount
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasTemperature ;
        sh:maxCount 1 ;
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:minExclusive
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasTemperature ;
        sh:property [
            sh:minExclusive 20.0 ;
        ]
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:minInclusive
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasTemperature ;
        sh:property [
            sh:minExclusive 20.0 ;
        ]
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:maxExclusive
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasTemperature ;
        sh:property [
            sh:maxExclusive 50.0 ;
        ]
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:maxInclusive
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasTemperature ;
        sh:property [
            sh:maxInclusive 50.0 ;
        ]
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:minLength
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasStringExample ;
        sh:property [
            sh:minLength 5 ;
        ]
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:maxLength
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasStringExample ;
        sh:property [
            sh:maxLength 5 ;
        ]
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:pattern
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasStringExample ;
        sh:property [
            sh:pattern "^1\\.\\d{4,5}" ;
        ]
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:in
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasStringExample ;
        sh:property [
            sh:in ("Hello" "World") ;
        ]
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:hasValue
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:path iffbase:hasStringExample ;
        sh:property [
            sh:hasValue "Hello World" ;
        ]
    ] .
```

A number is compared as a number: `80`, `80.0` and
`{"@value": 80, "@type": "xsd:double"}` all satisfy `sh:hasValue 80.0` and
`sh:hasValue 80`, and so does the string `"80.0"`, which is read by its text
as for `sh:datatype`. A conformant SHACL engine compares RDF terms instead,
where `80` and `80.0` are different values.

A string constant is compared with the text the platform sends. A string is
its text. A number is written as the platform (JavaScript) writes numbers: the
shortest digits that identify it, without a decimal point when it is whole,
and with an exponent from `1e+21` up and below `0.000001` (`1e-7`). So a plain
`1`, a plain `1.0` and `{"@value": 1, "@type": "xsd:double"}` all satisfy
`sh:hasValue "1"`, while `sh:hasValue "1.0"` is satisfied only by the string
`"1.0"`, and `sh:hasValue "1e+21"` by a plain `1e21` but not by the string
`"1e21"`. A boolean is written `true` or `false`. A constant of any other
datatype, such as `"2020"^^xsd:gYear` or `"1"^^xsd:token`, is compared the
same way, with its text as written: a plain `2020` satisfies
`"2020"^^xsd:gYear`. `"NaN"` and `"Infinity"` are only ever met by those
strings, since no number is sent that way.

One exception: a value declared with a numeric datatype is compared by its
value, also when it is written as a string. `{"@value": "1.0", "@type":
"xsd:double"}` satisfies `sh:hasValue "1"` and not `sh:hasValue "1.0"`,
because the validation before the platform cannot tell it from the number
`1.0`.

A number constant that is no finite number of its datatype (`"abc"^^xsd:integer`,
`"INF"^^xsd:double`) and a boolean constant that is none of `true`, `false`,
`1` and `0` fail the build.

A boolean constant is satisfied by the same boolean: a plain `true`, a value
declared `xsd:boolean` with `true` or `1`, or the string `"true"` all satisfy
`sh:hasValue true` (and `false`, `0` and `"false"` satisfy `sh:hasValue
false`). The strings `"True"`, `"TRUE"`, `"1"` and `"0"` and the numbers `1`
and `0` do not. A conformant SHACL engine compares RDF terms here too: to it
neither a string nor a number is ever the boolean, and `"1"` is not `1`.

The empty list `sh:hasValue ()` works too, and means the list must be empty.
It is one arm of every array-valued OPC UA variable, beside "a list of the
right datatype".

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:not
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:not
        [
            sh:property [
                sh:path iffbase:hasTemperature ;
                sh:property [
                    sh:maxInclusive 50.0 ;
                ]
            ]
        ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:or
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:or (
        [
            sh:property [
                sh:path iffbase:hasTemperature ;
                sh:property [
                    sh:maxInclusive 50.0 ;
                ]
            ]
        ]
        [
            sh:property [
                sh:path iffbase:hasTemperature2 ;
                sh:property [
                    sh:minInclusive 20.0 ;
                ]
            ]
        ]
    ) .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:and
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:and (
        [
            sh:property [
                sh:path iffbase:hasTemperature ;
                sh:property [
                    sh:maxInclusive 50.0 ;
                ]
            ]
        ]
        [
            sh:property [
                sh:path iffbase:hasTemperature2 ;
                sh:property [
                    sh:minInclusive 20.0 ;
                ]
            ]
        ]
    ) .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:xone
```

</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:xone (
        [
            sh:property [
                sh:path iffbase:hasTemperature ;
                sh:property [
                    sh:maxInclusive 50.0 ;
                ]
            ]
        ]
        [
            sh:property [
                sh:path iffbase:hasTemperature2 ;
                sh:property [
                    sh:minInclusive 20.0 ;
                ]
            ]
        ]
    ) .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:sparql
```
</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:targetClass iffbase:Cutter ;
    sh:sparql [
        a sh:SPARQLConstraint ;
        sh:select """
        """
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:message
```
</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:targetClass iffbase:Cutter ;
    sh:sparql [
        sh:message "Cutter {?this} executing without executing filter {?filter}" ;
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```turtle
sh:severity
```
</td>
<td>

```turtle
:demoShape a sh:NodeShape ;
    sh:property [
        sh:severity iffbase:severityCritical ] ;
        sh:path iffbase:hasAttribute ;
    ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
</table>

## Sparql based constraints

### Sparql Query

The following SPARQL features are supported

<table>
<tr>
<th> Feature </th>
<th> Example </th>
<th> Implemented </th>
</tr>
<tr>
<td>

```
Basic Graph Pattern (BGP)
```
</td>
<td>

```sparql
    ?this iffbase:hasFilter [ ngsi-ld:hasObject ?filter ] .
    ?this iffbase:hasState [ ngsi-ld:hasValue ?cstate ] .
    ?filter iffbase:hasState [ ngsi-ld:hasValue ?fstate ] .
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```

OPTIONAL {}
```
</td>
<td>

```sparql
OPTIONAL{ ?this iffbase:hasFilter [ ngsi-ld:hasObject ?filter ] }
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
BIND
```
</td>
<td>

```turtle
BIND("hello world") as ?value
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
BOUND
```
</td>
<td>

```turtle
BOUND(?value)
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
IF
```
</td>
<td>

```turtle
IF(condition, true, false)
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
FILTER
```
</td>
<td>

```turtle
FILTER (?cstate = ontology:executingState && ?fstate != ontology:executingState)
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
ConditionalOrExpression
```
</td>
<td>

```turtle
?cstate = ontology:executingState || ?fstate != ontology:executingState
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
ConditionalAndExpression
```
</td>
<td>

```turtle
?cstate = ontology:executingState && ?fstate != ontology:executingState
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
RelationalExpression
(=, !=, <,>, <=, >=, IN, NOT IN)
```
</td>
<td>

```turtle
?x > 5 
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
JOIN
```
</td>
<td>

```sparql
{BGP}
{BGP}
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
NOT EXISTS
```
</td>
<td>

```turtle
    FILTER NOT EXISTS{
        BGP
    }

```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
DISTINCT
```
</td>
<td>

```turtle
SELECT DISTINCT ?value
    WHERE {}
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>

<tr>
<td>

```
Now
```
</td>
<td>

```turtle
NOW()
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
CAST
(xsd:integer, xsd:float, xsd:double, xsd:decimal, xsd:dateTime, xsd:string)
```
</td>
<td>

```turtle
xsd:integer(?value)
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
Additive Expression
```
</td>
<td>

```turtle
?value1 + ?value2
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
UnaryNot
```
</td>
<td>

```turtle
!(?value)
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
Multiplicative Expression
(*, /)
```
</td>
<td>

```turtle
?value1 * ?value2
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
<tr>
<td>

```
CONCAT, STR
```
</td>
<td>

```turtle
CONCAT("Max: ", STR(?value))
```

</td>
<td style="font-size: 50px;color: green;">&#10003;</td>
</tr>
</table>

#### Arithmetic

`+`, `-`, `*` and `/` compute with numbers, in SQLite and in Flink alike (#1209). An attribute's value or a
knowledge value is read as a number by the platform's number pattern (a text such as `"7"` or `"1.5e3"`);
one that is no number makes the result unbound, as does a division by zero. A computed number is written by
its value, as the SPARQL ladder writes it: a whole number without a fraction (`?l + 1` with `?l` 7 gives `8`),
any other as its decimal digits, never with an exponent (`?l * 0.00001` gives `0.00007`). A cast to `xsd:double` or
`xsd:decimal` is a computed number too (`STR(xsd:double(?l))` gives `7`); `xsd:float` keeps its form (`7.0`). STR, a message's
`{?var}` and a value a rule constructs all get this text.

This differs from SPARQL only in the lexical form: SPARQL keeps the datatype of the operands, so `"7.0" + 1` is
the decimal `8.0` there and `8` here, and `?l / 2` with `?l` 7 is `3.5` in both.

A build reports every expression it cannot compile, with its shape, file, line,
pattern and query, and stops. `make check-queries KMS=<package>` reports the
same without a build.

### What is read

A SPARQL constraint is compiled when
- a node shape holds it: the shape has the type `sh:NodeShape`, and the constraint is not inside a property shape;
- that shape has a target of its own, `sh:targetClass` or `sh:targetSubjectsOf`. A shape that another one only applies
  with `sh:node`, `sh:and`, `sh:or`, `sh:xone` or `sh:not` has none;
- it has a `sh:select` and a `sh:message` of its own. A message on the shape doesn't count.

A rule is compiled when a node shape with `sh:targetClass` holds it and it has a `sh:construct`. A `sh:TripleRule`
has none.

Any other constraint or rule that SHACL evaluates stops the build, which names it with its shape and the reason. So
does a second target that isn't compiled, such as `sh:targetNode` beside `sh:targetClass`. `make check-queries` names
the same. To build such a package, change the form, or set `sh:deactivated true` on the constraint or rule.

### A constraint that another shape applies

A constraint is compiled for the targets of the shape that holds it. When another shape applies that shape, with
`sh:node` for example, SHACL evaluates the constraint for the nodes of the other shape too. The build names such a
constraint with both shapes and the way from one to the other, and stops, unless those nodes are checked anyway:
- their class is a `sh:targetClass` of the shape that holds the constraint, or a subclass of one by the shapes or the
  knowledge. For the values of a property that is the `sh:class` of the property shape; and
- no `sh:or`, `sh:xone`, `sh:not` or `sh:qualifiedValueShape` stands on the way from the other shape's target to it.
  With one, the constraint decides whether the other shape is violated, and the platform doesn't take it into account
  there.

Without such a connective, a further `sh:targetClass` on the shape that holds the constraint has the nodes checked. It
also has every other entity of that class checked, not only those the other shape passes.

### What isn't named

What SHACL doesn't evaluate isn't named: anything deactivated, a shape without a target that no other shape applies,
and a rule whose shape has no target of its own.

### Reading attributes

| written | reads |
|---|---|
| `?e ex:a [ ngsild:hasValue ?v ]` | the value of a Property |
| `?e ex:a [ ngsild:hasObject ?o ]` | the target of a Relationship |
| `?e ex:a [ ngsild:hasValue ?v ; ngsild:observedAt ?t ]` | the value and its time |
| `?e ex:a ?i . ?i ngsild:hasValue ?v` | the same as the first, the instance named |
| `?e ex:a/ngsild:hasValue ?v` | the same as the first, as a path |
| `?e ex:a [ ngsild:hasValue "x" ]`, `[ ngsild:hasObject <urn:x> ]` | the entities with that value or target |
| `?e ?a [ ngsild:hasValue ?v ]`, `?e ?a [ ngsild:hasObject ?o ]` | every Property or Relationship; `?a` is its name |
| `?e ex:a [ ngsild:hasValue ?v ; ex:s [ ngsild:hasValue ?l ] ]` | the value of the sub-attribute `ex:s` of that instance of `ex:a` |
| `?e ex:a ?i . ?i ex:s ?j . ?j ngsild:hasValue ?l` | the same, the instances named |
| `?e ex:a ?i . ?i ex:s/ngsild:hasValue ?l` | the same, as a path |
| `?e ?a ?i . ?i ngsild:hasValue ?v . ?i ex:s [ ngsild:hasValue ?l ]` | every attribute with a sub-attribute `ex:s`, its value and the sub-attribute's |
| `?e ex:a [ ngsild:hasJSON ?j ]` | the JSON of a JsonProperty, also of a sub-attribute; see below |

No shape has to declare the attribute. `?a` is an IRI like any other:
`FILTER(?a IN (ex:a, ex:b))`, or a pattern of the knowledge about it.

A variable target is an entity that exists: a deleted target is no solution. A
constant target is compared as an IRI, whether or not it exists.

Two patterns on one attribute of one entity are about one instance, so a second
value or target of it is refused. Read it in a `FILTER EXISTS` or `NOT EXISTS`,
where a pattern looks for an instance of its own.

A sub-attribute is read on the instance of its attribute: the sub-attribute's
row belongs to that instance (its `parentId`) and to the same entity. It may be
a Property or a Relationship, of a Property or a Relationship, and is read in
the same group as its attribute (in an `OPTIONAL` or `NOT EXISTS` of its own
together with it). Its predicate is a constant: `?i ?s [ … ]` is refused. A
sub-attribute of a sub-attribute is refused, and so is the value of a
sub-attribute read without the instance of the sub-attribute or a path
(`?i ex:s ?l`). The ladder method doesn't support sub-attributes and
`ngsild:hasJSON`: with `SPARQL_ENGINE=ladder` a shape that reads them runs on
classic, and the build names it.

### Attributes as focus nodes

A SPARQL constraint of a shape with `sh:targetSubjectsOf <s>` is about the
attributes which carry the sub-attribute `<s>`: an attribute of an entity as
well as a sub-attribute of one (a variable of a variable in OPC UA), of an
entity of any type. `$this` is such an attribute:

```sparql
SELECT $this ?text WHERE {
    ?owner ?attribute $this .
    $this ngsild:hasValue ?value .
    $this opcua:hasEURange [ ngsild:hasJSON ?j ] .
    ...
}
```

`?owner ?attribute $this` binds `?attribute` to the attribute's name and may
be left out; `?owner` is not read anywhere else (it is an entity or an
attribute), and `$this` is named once. Everything else reads `$this` as an
attribute: its value, its sub-attributes. Only an attribute which carries
`<s>` is a focus node, as in SHACL, whether or not the query reads `<s>`: an
attribute without it is no solution.

What the compiler cannot rewrite is refused, and the reason names it:

- `$this` anywhere but in the triple patterns of the top-level group: in an
  `OPTIONAL`, `MINUS`, `UNION`, sub-select, `EXISTS`, `NOT EXISTS`, `FILTER`,
  `BIND`, a projection expression, `GROUP BY` or `ORDER BY` (the reason names
  which), or as a predicate;
- the triple patterns of `$this` and `?owner ?attribute $this` split by a
  `BIND`, an `OPTIONAL` or a `{ }` group between them: the compiler reads an
  attribute in one block of patterns. Write them together; a `BIND` before
  them is fine;
- a sub-attribute of a sub-attribute of `$this` (`$this ex:range [ ex:deeper
  [ … ] ]`);
- a shape with `sh:targetSubjectsOf` that holds anything but node-level
  `sh:sparql` constraints and terms that validate nothing (`sh:message`,
  `sh:severity`, `sh:deactivated`, `sh:prefixes`, `sh:name`,
  `sh:description`, `sh:order`, `sh:group`, and terms of other vocabularies
  such as `rdfs:label` or `dcterms:source`): an `sh:property` (with or without
  a SPARQL constraint inside), `sh:class` and the like would be checked by no
  translation. Put them into a shape of their own;
- `?owner ?attribute $this` with a constant name (`?owner ex:temperature
  $this`) or holder, with `?owner` read elsewhere (also in a `;` or `,` list),
  or with `?attribute` read in another triple pattern; write the pattern as a
  triple of its own, ended by a dot;
- one sub-attribute of `$this` read in two patterns (read it in one blank
  node);
- a `<s>` that an entity may carry itself: pySHACL would take such an entity
  as a focus node, the compiled constraint does not. The build fails, naming
  the shape and `<s>`, where a property shape of a node shape with a target
  (`sh:targetClass`, `sh:targetNode`, or a shape that is a class) has
  `sh:path <s>`, or where the knowledge gives `<s>` an `rdfs:domain` (how it
  declares an attribute of an entity class). A property shape nested in a
  property shape is a sub-attribute's and is no reason: the OPC UA packages
  write `opcua:hasEURange` so, and declare it without a domain;
- a shape with `sh:targetSubjectsOf` and any other target (`sh:targetClass`,
  `sh:targetNode`, `sh:targetObjectsOf`, `sh:target`, a second
  `sh:targetSubjectsOf`): each target would write the alert of the same entity
  and shape.

`$this` and `?this` in a string, an IRI or a comment are left as they are,
and `$x` and `?x` are one variable. The tables hold attributes as rows of
their entity, so the alert is about the entity: one per entity that holds a
focus node (a live attribute, at any depth, with a live `<s>`), ok where no attribute of
it is a solution, its text the messages of all of them. An entity without such
an attribute has no focus node and gets no alert at all, as in SHACL; one that
loses its last such attribute leaves the set as an entity leaves a target
class, and its alert is cleared (a tombstone). pySHACL reports the attribute, a
blank node; `tests/pyshacl-compare` maps it to its entity. No type list is
joined, whatever the knowledge holds. The ladder method
refuses the target; build such a shape with `SPARQL_ENGINE=classic`.

### JSON values

`ngsild:hasJSON ?j` reads the JSON of a JsonProperty (NGSI-LD `"type":
"JsonProperty"`, `"json": {…}`). Its variable is only passed to
`ifn:jsonNumber` or tested with `BOUND`; any other use (a comparison, `STR`,
`CONCAT`, the result of a `SELECT`, a value a rule writes) is refused by name,
and so is a second read of it.

`ifn:jsonNumber(?j, "k1", "k2", …)` (`ifn:` is
`https://industry-fusion.com/functions/v0.9/`) is the number at that path of
keys, an `xsd:double`: a JSON number, or a string whose text is a number as
`Comparing values` defines it. Anything else is unbound: a missing key, an
object, an array, `true`, `null`, a text, JSON that cannot be read, or a number
beyond a double. The keys are constant strings without quotes or backslashes;
a variable key is refused. The function gives the same in SQLite, in Flink, and
in pySHACL with the function of `semforge.sparql.functions` registered (as
`tests/pyshacl-compare` does).

`STR` of the number, and of a cast `xsd:double(…)`, is its text in Java's form,
in every engine: `400.0` for `400`, `4e2` and `400.0`, `1.0E8`, `1.0E-4`, `0.5`,
`-2.0`, `1.23456789E7`; a number from `0.001` up to below `10000000` without an
exponent, others with one. Seventeen significant digits are kept,
`0.30000000000000004` is more than `0.3`. A cast `xsd:double(…)` of a value
that is no number is unbound, as in SPARQL.

```turtle
SELECT $this ?text WHERE {
    $this ?attribute ?a .
    ?a ngsild:hasValue ?value .
    ?a opcua:hasEURange [ ngsild:hasJSON ?j ] .
    BIND(xsd:double(?value) AS ?v)
    BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:Low") AS ?low)
    BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High") AS ?high)
    FILTER((BOUND(?low) && ?v < ?low) || (BOUND(?high) && ?v > ?high))
    BIND(CONCAT(STR(?attribute), " not in [",
                IF(BOUND(?low), STR(?low), "-INF"), ", ",
                IF(BOUND(?high), STR(?high), "INF"), "]") AS ?text)
}
```

### Comparing values

**Numbers are compared as numbers,** in `<`, `<=`, `>`, `>=`, and in `=`, `!=`,
`IN` and `NOT IN` with a numeric constant or a cast to a number; no cast is
needed. A text that is no number is neither equal nor unequal to a number,
neither less nor more; two such texts are compared as texts. A number is an
optional sign, digits with an optional decimal point, and an optional exponent.

This differs from a comparison of texts, in which `"9"` is more than `"10"`, and
from a SPARQL engine in one thing: a *string* whose text is a number is compared
as that number, because the platform sends both alike.

A constant in a pattern compares like `=` in a `FILTER`: `[ ngsild:hasValue 7 ]`
also finds a declared double `7.0`, and `"10"` also the number 10, because the
platform keeps no datatype for a plain value.

### Texts

`CONCAT` and `STR` give the text SPARQL gives, also nested in each other and in
`IF`, in a `BIND`, a `FILTER` and as the value a rule constructs. Every
character of a text is kept, quotes, `<`, `>` and braces too. `STR` of an IRI is
the IRI, of a literal its text, and of a time (`ngsild:observedAt`) its ISO form
with milliseconds, `2024-02-28T13:52:32.000Z`. An unbound argument makes the
result unbound, as does `STR` of a blank node of the knowledge, and an `IF`
whose condition has no value. A text is no number, also when it reads like one:
it is not equal to a number, and not less or more than one.

`STR` of a truth value is `true` or `false`, of `NOW()` the ISO form of a time.

`CONCAT` takes texts. A constant number, truth value or IRI, a number or truth
value an expression gives, an IRI value, an entity or a time as its argument,
also as a branch of an `IF`, is refused; write `STR(…)` around it. What the
knowledge holds or `BIND` computed is a text if it is a string, and no result
otherwise, as in SPARQL; the knowledge keeps no datatype for a literal other
than a number, so a truth value or a date of the knowledge counts as a string.
The value of a Property is taken as the text the platform holds, also when it
is a number, where a SPARQL engine gives no result for `CONCAT` of a number; an
IRI value gives no result. The result is always a simple literal: a language
tag is not kept.

Texts are ordered by their characters. A text and something that is no text (a
number, an IRI, an entity, a truth value) are not ordered: the comparison has
no value, so neither it nor its negation holds. `=` and `!=` compare a text with
a number as two different terms: never equal, always unequal. A Property's value
that reads like a number is taken as a number here, as the platform keeps no
datatype for it: it is neither ordered against a text nor equal to one.

A number is written as the platform holds it, e.g. `0` for a value declared
`xsd:double` and sent as `0`, where a SPARQL engine may write `0.0`.

### The text of an alert

A SPARQL constraint raises one alert per entity. When its `sh:message` names a
variable (`"{?attribute} too high"`), the alert's text lists the messages of
all the entity's solutions: each once, sorted as texts, joined with `; `, e.g.
`http://example.com/a too high; http://example.com/b too high`. A value that
changes without changing a message keeps the text. A constant message is the
text as it is, also for several solutions. Both methods, classic and ladder,
give the same text. The list needs SQLite 3.44 or later (`group_concat` with
`ORDER BY`) for the SQLite tests.

A node shape with `sh:deactivated true` contributes nothing of its `sh:sparql`
constraints and `sh:rule` rules, with either method: no alert of it, no
attribute it would construct.

A message builds its text with `BIND(CONCAT(…) AS ?text)` and
`sh:message "{?text}"`. A variable is shown as its text, without quotes: the
alert's text is `Max: 11`, an IRI is written without `<` and `>`.

### The knowledge

`ex:a/ex:b`, `^ex:a` and `rdfs:subClassOf*` are the supported paths.
`rdfs:subClassOf*` holds for a class itself, its zero-length step, whether or
not the knowledge names it as a class, also for an IRI an attribute holds; one
of its ends must be bound by another pattern or be a constant. `[ ]` as the
object of a pattern of the knowledge is any node. An entity is
never part of the knowledge; only its type, its attributes' names and IRI values
connect the two.

The target class of a SPARQL constraint or rule is the class and its subclasses
in the knowledge, as for a property shape: a target class the knowledge does not
declare is validated all the same, and a rule on it writes its attributes.

Three forms answer as SPARQL does, with both methods:
- another name for an entity, `BIND(?p AS ?q)`: `?q` is `?p`, in the patterns
  that read it, as a target and in comparisons;
- an attribute read again after an `OPTIONAL` that reads it, sharing nothing with
  the `OPTIONAL` but the entity: it is read anew, whatever the `OPTIONAL` found;
- an entity named by its IRI inside an `OPTIONAL` or a group
  (`OPTIONAL { $this ex:hasPart [ ngsild:hasObject <urn:p:2> ] . <urn:p:2> ex:weight [ ngsild:hasValue ?w ] }`).

### Not supported

These are refused by name: an attribute read without its instance (`?e ex:a ?v`,
`?e ?p ?o`), a sub-attribute of a sub-attribute, a variable predicate for a
sub-attribute, the value of a sub-attribute without its instance or a path, a
JSON payload used other than in `ifn:jsonNumber` and `BOUND`, a key of
`ifn:jsonNumber` that is not a constant string, `ngsild:unitCode`,
`ngsild:datasetId`, list values, `UNION`, `MINUS`, `VALUES`, sub-selects,
`ORDER BY`, `LIMIT`, other paths, functions other than the casts, `BOUND`, `IF`,
`CONCAT`, `STR`, `NOW`, `ifn:jsonNumber` and the UDFs (other functions on texts
such as `STRLEN`, `SUBSTR`, `REGEX`), variables that
nothing binds, patterns that are not connected with `$this`, and an `OPTIONAL`
whose patterns are connected with each other only through something outside of it,
with a `FILTER` around attributes read before it, and `[ ]` as the subject of
a pattern that nothing points at. These are refused as well, because their
answers would differ from SPARQL's:
- a `BIND` in an `OPTIONAL` or a group whose expression names a variable that the
  group does not bind before it. SPARQL evaluates a `BIND` over the patterns of
  its group alone, so the name it gives is unbound there, whether it names an
  entity or a value (`OPTIONAL { … BIND(?l AS ?k) }` with `?l` bound outside).
  Bind the variable in the group, or move the `BIND` out of it;
- one variable for an attribute's value and a literal of the knowledge (the
  knowledge writes numbers otherwise than the platform; meet on an IRI, or compare
  in a `FILTER`; inside a blank node of the knowledge a value is compared with the
  knowledge's text, which finds texts but not numbers);
- an attribute read again after an `OPTIONAL` that reads it, when the two reads
  share a variable other than the entity (where the `OPTIONAL` found nothing,
  SPARQL would join with any value);
- a constant inside a blank node of the knowledge (`?s ex:a [ ex:b "x" ]`; write
  `?s ex:a [ ex:b ?x ] . FILTER(?x = "x")`).

## NGSI-LD value paths

A value shape's `sh:path` selects how the attribute's value is read. Four are
supported, and they are exactly the ones `create_ngsild_models` builds
attribute rows from:

| path | attribute type |
|---|---|
| `ngsi-ld:hasValue` | Property |
| `ngsi-ld:hasValueList` | ListProperty |
| `ngsi-ld:hasJSON` | JsonProperty |
| `ngsi-ld:hasObject` | Relationship |

**Any other `ngsi-ld:has*` path fails the build** -- currently
`hasLanguageMap` (LanguageProperty), `hasVocab` (VocabProperty) and
`hasObjectList` (ListRelationship).

The rejection is deliberate rather than incidental. The data pipeline builds no
attribute row for those, so such an attribute is not merely unchecked -- it is
absent. A `sh:minCount 1` over it reports *"Found 0"* for an attribute that is
present in the model, and any bound on it can never fire. Failing the build is
the only behaviour that does not misinform.

Supporting them means deciding what their value *is* for comparison -- a
language map is not a scalar -- and adding them to both `attributes_query` and
`VALUE_PATH_ATTRIBUTE_TYPES`. Until then the answer is an error, not a guess.

## Datatypes of numbers

`sh:datatype xsd:double` and `sh:datatype xsd:integer` judge a number as
JSON-LD 1.1 types it (*Object to RDF Conversion*), which is also what a
conformant SHACL engine sees:

| value as written | is a | `xsd:double` | `xsd:integer` |
|---|---|---|---|
| `80.5`, `1.5e-7`, `1e21` | double | satisfied | violated |
| `80`, `80.0`, `0.0` | integer | violated | satisfied |
| `{"@value": 80, "@type": "xsd:double"}` | double | satisfied | violated |
| `{"@value": 80, "@type": "xsd:integer"}` | integer | violated | satisfied |
| `"80.0"`, `"2.5E-3"` (strings) | judged by text | satisfied | violated |
| `"80"`, `"0"` (strings) | judged by text | violated | satisfied |

- **A plain number is a double only with a non-zero fractional part** (or an
  absolute value of at least 10^21). A plain `80.0` is an integer, however it
  is written: the `.0` carries no meaning in JSON, and the platform's
  JavaScript components drop it anyway.
- **A whole-valued double has to be declared:** write
  `{"@value": 80, "@type": "xsd:double"}`. A declared `xsd:double` is
  satisfied by any number, whatever its notation. A declared type always
  decides, so a declared `xsd:integer` violates `xsd:double`.
- **Strings are judged by their text,** unlike in a conformant SHACL engine,
  where a string is an `xsd:string` and violates every numeric datatype. The
  live data path sends values as strings (`"80.0"`), and this is what keeps
  them valid. A text with a decimal point or an exponent is a double, a text
  of digits an integer.
- If a shape accepts both, say so: `sh:or ( [ sh:datatype xsd:double ] [
  sh:datatype xsd:integer ] )`.

The SQLite checks and the pyshacl comparison read a model's plain numbers the
same way before it becomes RDF (`lib/jsonld_numbers.py`). rdflib on its own
reads a plain `80.0` as a double. The reference table for both, and for the
SemForge SDK, is `tests/jsonld-number-vectors.json`.

## Inverse property paths

An inverse path with `sh:minCount`/`sh:maxCount` is supported. The focus node
is the *referenced* entity and the counted value nodes are the entities
referring to it -- a statement no forward path can express:

```turtle
:CartridgeShape a sh:NodeShape ;
    sh:targetClass iffBaseEntities:FilterCartridge ;
    # a cartridge is physically installed in at most ONE filter
    sh:property [ sh:path ( [ sh:inversePath ngsild:hasObject ]
                            [ sh:inversePath iffBaseEntities:hasCartridge ] ) ;
                  sh:maxCount 1 ] .
```

**Both hops are required, and a bare `[ sh:inversePath P ]` is rejected.**
NGSI-LD does not store a relationship as one triple: `filter hasCartridge
cartridge` is `filter hasCartridge _:b` plus `_:b hasObject cartridge`. So an
inverse of `hasCartridge` alone matches *nothing* -- a standard SHACL engine
reports no violation for it, whatever the data. Reading it as "who references
me" would make this compiler disagree with the reference engine about what a
shape means, so the build fails and names the spelling that works. It is the
same explicitness the forward relationship shapes already require, where the
value shape names `ngsild:hasObject` in so many words.

A violation is reported on the referenced entity as
`CountConstraintComponent(^P)` -- the `^` is SPARQL's inverse-path syntax and
keeps the event distinct from a forward count on the same predicate.

Semantics and scope:

- Referrers are counted **DISTINCT**, which is SHACL rather than hygiene: the
  value nodes of an inverse path are a *set* of referring entities, so a
  referrer carrying several attribute instances of the relationship counts
  once.
- Only *live* references count: the attribute row, the referring entity and
  the focus node each carry their own deletion flag, and all three are
  honoured.
- `sh:maxCount 0` is a *prohibition* -- "this decommissioned part must not be
  installed anywhere" -- and compiles like any other bound.
- Plain-IRI inverse paths on a top-level property shape only -- no nesting,
  no connectives, no value shape (the referring entities are not attribute
  values, so none of the value machinery applies).

Count bounds are the only supported parameters, and **the build rejects
anything else on an inverse shape** rather than accepting it unchecked:

| written on an inverse shape | outcome |
|---|---|
| `sh:minCount` / `sh:maxCount` | compiled |
| no bound at all | **build fails** -- constrains nothing |
| `sh:class`, `sh:nodeKind`, `sh:property`, … | **build fails** -- not evaluated here |
| a bare `[ sh:inversePath P ]` | **build fails** -- matches nothing in NGSI-LD |
| a path expression in the second hop | **build fails** -- only a plain predicate matches |

`sh:class` on an inverse shape is the notable one: it would read "every
referring entity must be a Filter", which is a meaningful and implementable
constraint -- the forward `sh:class` check's subclass-closure join transplants
onto the referrer's type -- but it is *not* evaluated today, so it is refused
rather than silently dropped. Likewise `sh:qualifiedValueShape` ("at least one
referrer of class C") is unsupported: qualified shapes are not compiled
anywhere yet.

`sh:message` replaces the generated explanation in the alert's `text`. The
generated one names the attribute and the parameter that failed, which says
what the compiler checked rather than what the model got wrong:

```turtle
sh:property [ sh:path test:hasVariable ;
              sh:message "ValueRank constraint for valuerank=Scalar and datatype=double" ;
              sh:property [ sh:path ngsi-ld:hasValue ; sh:datatype xsd:double ] ] .
```

It applies to the shape that carries it, and it is carried through `sh:node` —
the referenced shape's message describes the constraints being copied, so it
travels with them. This is where the OPC UA generator puts its messages.

A **circuit node inherits its members' message when they all agree**, which
matters more than it looks: for a shape like the OPC UA ValueRank the
connective is what fires, and the branches are only its inputs and are never
published on their own. Without that, the author's text would never reach an
alert. Members carrying *different* messages have no single explanation, so the
generated text stands.

The alert's `event` is unaffected — identity stays the stable
`<constraintComponent>(<path>)` regardless of wording, so changing a message
updates an alert rather than orphaning it and raising a new one.

> `sh:message` inside `sh:sparql` was already honoured; this is the same
> feature for property constraints, which ignored it.

## Attribute nesting depth

NGSI-LD attributes may carry sub-attributes. Constraints can target them, to
**two levels below the attribute**:

| shape | supported |
|---|---|
| `attribute` (e.g. `temperature`) | yes |
| `attribute -> sub-attribute` (e.g. `assembly -> torque`) | yes |
| `relationship -> sub-attribute` (e.g. `hasPart -> trust`) | yes |
| `attribute -> sub -> sub-sub` (e.g. `assembly -> torque -> bolt`) | yes |
| one level deeper still | **no** — fails the build |

A sub-attribute of a *relationship* works exactly like one of a property: the
parent is matched on `parentId`, so the parent's own type does not matter. This
is the usual NGSI-LD pattern of a relationship carrying metadata such as trust
or confidence.

**The limit is one number.** `MAX_SUBPROPERTY_DEPTH` in `lib/utils.py` sets it,
and both the `constraint_table` path columns (`propertyPath`,
`subpropertyPath`, `subpropertyPath2`, ...) and the chain of `attributes_view`
joins in the generated SQL are derived from it, so they cannot disagree. A
constraint declares its own depth by leaving the deeper path columns NULL:
`name = NULL` never matches, so its unused joins contribute nothing and the
values fall through to the deepest level that did match. That is what lets a
two-level and a three-level constraint sit on the same entity —
`tests/sql-tests/kms-constraints/test17` puts both there and checks each fires
only for its own violation.

It is a knob rather than a fact about SHACL, and it is deliberately not set
higher than a real model has needed: every level costs one more join of
`attributes_view`, and so one more join's worth of Flink state, for every
deployment. It was raised from 1 to 2 because the OPC UA generator emits
`hasC ==> hasE ==> hasValueList` chains.

> Until that change the chain was written out by hand for exactly two levels,
> which was the *only* reason a third was rejected — nothing about the
> semantics stopped there. Two of the OPC UA generator's outputs were
> uncompilable for want of one more join.

## Units (`ngsi-ld:unitCode`)

The unit of an attribute is its NGSI-LD `unitCode`, a UN/CEFACT common code
such as `"KEL"` (kelvin). A shape requires it with a nested property shape on
the attribute's property shape, the form the OPC UA tools and SemForge write:

```turtle
sh:property [ sh:path pumps:hasMotorTemperature ;
    sh:property [ sh:path ngsi-ld:hasValue ; sh:datatype xsd:double ] ,
                [ sh:path ngsi-ld:unitCode ; sh:in ( "KEL" ) ; sh:minCount 1 ] ] .
```

**The validation reads the `unitCode` sub-attribute.** For every attribute
with a `unitCode`, the Debezium bridge emits, beside the attribute row, a
sub-attribute row under it: named `https://uri.etsi.org/ngsi-ld/unitCode`, a
Property with the code as its value, node type `@value`, no value type and
datasetId `@none`. Its id is built like that of every other sub-attribute, so
a changed code updates it, and a removed `unitCode`, a deleted attribute or a
deleted entity tombstones it. It takes no observation time from the broker
(neither the attribute's `observedAt`, which is that of the last live merge,
nor `modifiedAt`); the bridge stamps it when it emits it, so the latest
emitted unit wins. The SQLite batch run (`create_ngsild_models.py`) inserts
the same row.

The unit rule is compiled as a constraint on that row, per attribute instance
(datasetId):

| data | alert |
|---|---|
| no `unitCode` row under a live attribute instance | `CountConstraintComponent(attr[i] ==> ngsi-ld:unitCode)` |
| a code outside `sh:in` | `InConstraintComponent(attr[i] ==> ngsi-ld:unitCode[0])` |

Both name `unitCode`, as a SHACL processor does for the JSON-LD; an attribute
without a unit rule is not checked for a unit. A missing attribute is its own
count violation, not a unit one. `tests/sql-tests/kms-constraints/test37` is
the end-to-end case, and `tests/pyshacl-compare` agrees with it.

**Live updates keep the unit.** A live value (MQTT bridge, Core Services, a
rule) carries the attribute's id and no `parentId`, so it replaces the
attribute row and never touches the `unitCode` sub-attribute row under it. The
broker keeps the attribute's `unitCode` through the Batch Merge of live values
as well, so a re-snapshot after an empty validation state brings the same row
back. `tests/pyshacl-compare` mirrors this: when it collapses the updates of
an attribute instance, the kept one inherits the last `unitCode` before it.

**The `unitCode` column is not used by validation.** The attributes table
still has a `unitCode` column, filled by the bridge on the attribute row from
the broker, for the readers that store it with the attribute's history (the
TimescaleDB writer). Live rows leave it empty, and rule outputs set it to
NULL, so it is no statement about the unit; no check reads it.

**Unit codes come only through the NGSI-LD model.** Devices and rules do not
create a `unitCode`: Core Services writes back top-level rows only
(`parentId IS NULL`), so a `unitCode` sub-attribute row that a rule produced
would never reach the broker, and the broker's `unitCode` stays as the model
gave it.

## Logical constraint components

`sh:and`, `sh:or`, `sh:not` and `sh:xone` are supported both **on a property
shape** (constraining the values of one path) and **on a node shape** (grouping
whole shapes, so each branch may constrain a different property):

```turtle
:CutterShape a sh:NodeShape ; sh:targetClass :Cutter ;
  sh:or ( [ sh:property [ sh:path :hasTemp   ; ... sh:maxInclusive 50 ] ]
          [ sh:property [ sh:path :hasCoolant ; ... sh:minCount 1     ] ] ) .
```

They are compiled into a boolean circuit (`constraint_table.operation` plus the
`constraint_combination_table` edge list) and evaluated one SQL statement per
circuit level, so nesting is not limited to one level.

**Connectives nest.** A connective may sit on a property shape, on a value
shape, or on both, and each one becomes its own circuit node with its own
operator:

```turtle
sh:property [ sh:path :hasRange ;
    sh:property [ sh:path ngsi-ld:hasValue ;
                  sh:xone ( [ sh:minInclusive 100 ] [ sh:maxInclusive 10 ] ) ] ] .
```

Levels are folded separately, so an inner connective never inherits the
operator of the one above it. That matters because only `sh:or` flattens:
`XONE(a, OR(b, c))` is not `XONE(a, b, c)`.

**A connective on a property shape is judged per attribute instance.** The
values of an attribute with several `datasetId`s are its instances, and each
one has to satisfy the connective on its own: two instances that each satisfy
another branch of an `sh:or` satisfy it, and one that satisfies no branch
violates it. A count of the attribute is about all of its instances, so it
counts for each of them. The alert is one per entity and connective, as for a
single instance. A connective on a node shape is judged for the entity.

`sh:not` and `sh:xone` are judged per instance too (#1176): an `sh:not` over
two instances of which one violates it raises its alert, and an `sh:xone`
alerts for an instance that meets no branch or more than one. They fire on
the absence of a violation, so they range over the attribute's live
instances: an entity that lacks the attribute has no value to judge and gets
no alert from them, as in SHACL. A count beside them still reports the
missing attribute.

> Value-level connectives other than `sh:or` used to produce no constraint at
> all — the extractor descended only into `sh:or`, so the branches were never
> read. Truth tables for all four at the value level are pinned by
> `tests/sql-tests/kms-constraints/test14`.

**Recursive shapes are rejected at build time.** A cycle has no finite circuit,
and Flink SQL has no fixpoint with which to evaluate one.

**`sh:node` references are resolved into the referring shape.** A named shape
may be written once and pointed at from many properties — the form the OPC UA
generator emits for its ValueRank constraints:

```turtle
sh:property [ sh:path test:hasVariable ; sh:maxCount 1 ;
              sh:node shacl:ValueRankShape_Any_double ] .

shacl:ValueRankShape_Any_double a sh:NodeShape ;
    sh:or ( [ sh:property [ sh:path ngsi-ld:hasValue ; sh:datatype xsd:double ] ]
            [ sh:property [ sh:path ngsi-ld:hasValueList ; ... ] ] ) .
```

The referenced shape's constraints are copied onto the referring node before
extraction, so writing them behind a reference and writing them inline compile
to the same thing. That equivalence is pinned by
`tests/sql-tests/kms-constraints/test16`, which runs test15's models against
the `sh:node` form of test15's shape and expects test15's results; the two
compile to byte-identical SQL.

Each reference gets its own copy, and the referenced shape is dropped once
resolved unless it carries targets of its own. Both matter: sharing the blank
nodes gives two properties one set of clause nodes, and a shape left behind
still answers graph-wide queries — which reparented a `hasValueList` count to
the top level, where it fired on every valid scalar.

Three cases are refused rather than merged, because each would silently weaken
the constraint: a reference cycle; a referenced shape carrying a connective
when the referring shape already has one (two `sh:or` lists on one node read as
a single wider `sh:or`, turning an AND of disjunctions into one disjunction);
and a parameter set to different values on both.

**A `sh:node` on the object of a relationship is evaluated on the referenced
entity.** This is the one `sh:node` that is not resolved into the referring
shape. On the `ngsi-ld:hasObject` value shape of a relationship it constrains the
entity the relationship refers to — the form the OPC UA generator emits for the
members an instance declaration adds to a child of a generic type:

```turtle
shacl:AlphaTypeShape a sh:NodeShape ;
    sh:targetClass test:AlphaType ;
    sh:property [ sh:path test:hasLink ; sh:nodeKind sh:BlankNode ;
        sh:property [ sh:path ngsi-ld:hasObject ; sh:class test:LinkType ;
                      sh:node shacl:AlphaType_LinkDeclarationShape ] ] .

# No target of its own: it applies where an AlphaType's hasLink refers to an entity.
shacl:AlphaType_LinkDeclarationShape a sh:NodeShape ;
    sh:property [ sh:path test:hasLevel ; sh:minCount 1 ; ... ] .
```

Copied into the referring shape, its constraints would become sub-attributes of
the relationship (`hasLink` → `hasObject` → `hasLevel`), which no attribute ever
matches: the check compiled and never fired. Instead:

* **The constraints mean what they mean on an entity's own attributes.** The
  node shape is compiled as an ordinary shape, through the same rows, circuit and
  checks, so every constraint supported there is supported here — including the
  `sh:or` of the ValueRank shapes. It targets the entities an owning entity's
  relationship refers to, per owning class (subclasses included) and
  relationship.
* **The alert belongs to the referring entity**, as pyshacl reports it: one
  alert per relationship instance, with the event
  `NodeConstraintComponent(<relationship>[<index>])`, however many of the node
  shape's constraints are violated. The index is the relationship's
  `datasetId`, `0` for the default instance, so each element of a placeholder
  relationship has an alert of its own.
* **The text leads to the cause.** It names the referring entity, the
  relationship instance, the referenced entity and every violated constraint of
  the node shape with its attribute, in a fixed order (the order of the
  constraints in the build), so the text changes only when the set of violations
  does:

  ```
  Model validation for relationship .../hasLink[0] failed for urn:owner:3. The referenced
  entity urn:link:3 does not conform to the node shape: Model validation for Property
  .../hasLevel failed for urn:link:3. Found 0 properties instead of [1, 1]! Model validation
  for Property .../hasMode failed for urn:link:3. Found 0 properties instead of [1, *]!
  ```
* **Either entity changing re-evaluates it.** A change of the referenced
  entity's attributes, of the relationship's object, or of either entity's
  existence raises or clears the alert. A referenced entity that is missing or
  deleted is evaluated as an entity without attributes, so its required members
  are reported missing (next to the relationship's own `sh:class` violation).
* **One relationship is followed.** A node shape that again applies `sh:node`
  to the object of a relationship of the referenced entity fails the build; the
  OPC UA generator reports additions deeper than one relationship once per
  type instead (`DEEP_DECLARATION_ADDITIONS`).

The state of the check is bounded by the live model like that of the other
relationship checks: every join and accumulator is pinned, and the entities the
check reads are one row per live relationship. That focus deliberately does not
join the node rows to keep only relationships with a node check: Flink pushes
the grouping below such a join and the state pin of the node rows is lost, so
the check stopped answering once the job was older than the state TTL (measured
on a live cluster, and covered by `tools/ttl_test.py --phase node`). A package without such a
`sh:node` compiles exactly as before — the extra statements are emitted only
when one exists. Pinned by `tests/sql-tests/sql-cases/relationship-node-checks`
and `tests/test_relationship_node_checks.py`.

**Constraint parameters may be written beside a connective.** They are
conjoined with it, not made part of it:

```turtle
sh:property [ sh:path :hasRange ;
              sh:minCount 1 ;          # must be present ...
              sh:xone ( ... ) ] .      # ... AND satisfy exactly one branch
```

The parameters compile to their own published constraint, so violating either
them or the connective raises an alert, and the connective keeps exactly the
arity the shape declared. This holds uniformly for `sh:or`, `sh:and`, `sh:xone`
and `sh:not`.

> Earlier versions ran the shapes through a normalisation pass
> (`shacl_normalization.py`) before extraction. It distributed the parameters
> into each `sh:or` branch — valid, since `(A ∨ B) ∧ C ≡ (A ∧ C) ∨ (B ∧ C)` —
> but for the other connectives that rewrite is invalid, and the parameters
> were instead dropped outright, or absorbed as an extra *member* of the
> connective, turning `XONE(a, b)` into `XONE(a, b, minCount)`. Both failed
> open. **Shapes are now read as written and that pass no longer exists**; see
> "Shapes are not rewritten" below. Pinned by
> `tests/test_connective_parameters.py` and by the `sh:minCount` beside
> `sh:xone` in `tests/e2e-kms/shacl.ttl`.

## Unsupported shapes fail the build

A shape the compiler cannot translate is a build error, not a warning. The
build stops and names every problem it found at once:

```
ERROR: the following shapes cannot be compiled and would be silently unvalidated:
  - sh:xone inside the value shape of <https://uri.etsi.org/ngsi-ld/hasValue> is not
    supported. Only sh:or is descended into at the value level, ...
```

Rejected today:

* a property path deeper than the sub-attribute limit (see the depth table
  above). This used to be a warning printed to stdout, which no build step read.
* a property shape that names an attribute and produces no constraint at all —
  usually a missing value shape, or parameters the compiler does not implement.
* underneath a relationship's object (`ngsi-ld:hasObject`), anything but
  `sh:class`, `sh:nodeKind` and a node shape as described in "A `sh:node` on the
  object of a relationship" above: a property shape directly underneath it, and
  a node shape there that applies `sh:node` to a further relationship's object,
  holds `sh:sparql`, `sh:not`, `sh:xone` or an inverse path, produced no
  constraint at all, or belongs to a relationship that is not a property of a
  node shape with `sh:targetClass` (no entity would own the alert). Each of these
  compiled before into a check that never fired.

A shape whose constraint is attributed to a **sub-attribute** is not rejected:
`iff:assembly` carrying only `iff:torque` compiles to a constraint on `torque`,
and that counts.

This exists because the failure mode it replaces is undetectable from outside.
An uncompiled constraint produces no alert, and no alert is exactly what a
satisfied constraint produces — so a KMS could report conformant for years over
a shape that was never once evaluated. Every silent failure found in this
compiler had that shape.

## Shapes are not rewritten

The compiler reads the SHACL you wrote. There is no normalisation step, no
intermediate `shacl_normalized.ttl`, and no generated shape in between.

That pass existed for a mechanical reason rather than a semantic one: the
extraction queries could only reach a constraint *through* a connective, so a
plain property shape had to be wrapped in a singleton `sh:or` before anything
would match it. The queries now treat the connective step as optional — the
clause is either a branch of a connective or, when there is none, the property
node itself — and the boolean circuit does all the combining.

This matters beyond tidiness. Every rewrite was an opportunity to change
meaning silently, and each of the connective bugs above was introduced by one.
It also means an alert now refers to a shape that appears in your file.

**Two rewrites remain: `sh:node` resolution, and the value shape of a unit
rule (below).** It differs from normalisation in
what it is allowed to do. Normalisation redistributed constraints across a
connective and had to reason about whether the result meant the same thing —
which for three of the four operators it did not. Resolving `sh:node` moves
nothing: it replaces a reference with what the reference points at, and refuses
every case where the copy would have to be merged with something already there.
The claim that it changes no meaning is checked rather than argued —
`test16` compiles to byte-identical SQL to the inline `test15`.

**A unit rule is given a value shape.** `[ sh:path ngsi-ld:unitCode ; sh:in
(...) ; sh:minCount 1 ]` under an attribute has no value shape of its own,
because `unitCode` is a literal member in NGSI-LD; in the data it is a
sub-attribute row (see *Units*). The compiler moves what the rule says about
the code (`sh:in`, `sh:hasValue`, `sh:datatype`, `sh:pattern`, ...) into a
value shape `[ sh:path ngsi-ld:hasValue ; ... ]` beneath it and keeps the
counts, severity and message where they are. That is what the rule means for
the row, and it moves nothing between shapes that a SHACL processor would
read differently; `test37` checks the verdicts against pySHACL on the
unchanged shapes. Like `sh:node` resolution, it rewrites only the graph the
compiler reads.

### Construct
TBD