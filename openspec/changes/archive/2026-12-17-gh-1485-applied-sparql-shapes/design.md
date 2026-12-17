# Design

## Context

`lib/sparql_nodes.py` collects the shapes that take effect, with the shape each is reached from, and takes away what the two queries of the compiler read. A constraint of a shape with `sh:targetClass` is read, so it is never a finding, whatever else applies its shape.

Conflicts: none. The requirement "No SPARQL constraint or rule is left out silently" holds for constraints that take effect; the gap is that the check counts a constraint as compiled when it is compiled for some of its nodes.

## Decisions

### D1. Name it, don't compile it

Alternatives:
- Compile the constraint for the class of `P` as well. Rejected here: it gives the right alert only for `sh:node` and `sh:and`. For `sh:or`, `sh:xone` and `sh:not` the result of the query would have to enter the connective of `P`. For values of a property the class of the nodes is often not known. The author gets the same effect for the simple cases with a second `sh:targetClass` on `Q`.

### D2. Which nodes a shape passes, and on which way

The check follows every way from a shape with a target to `Q`, through shapes in between. For each way it keeps two things:

- **The class of the nodes**, or "not known". It starts with the `sh:targetClass` of the first shape; any other target makes it "not known". A shape applied to the same nodes keeps it. A property shape replaces it by its `sh:class`, as it goes on with the values; without one it is "not known". A value that isn't of that class already violates the `sh:class`.
- **Whether a connective decides.** It does as soon as one step of the way is `sh:or`, `sh:xone`, `sh:not` or `sh:qualifiedValueShape`, also further up: `P` with `sh:not R`, and `R` with `sh:node Q`.

A shape, a class and that answer are followed once, so shapes that apply each other in a circle come to an end.

### D3. When the nodes are covered

A way is covered when no connective decides on it and the class is a target class of `Q` or a subclass of one. The constraint is then checked for these nodes as targets of `Q`, and its alert names `Q`. `Q` is named as soon as one way isn't covered.

Where a connective decides, the constraint is part of the result of the shape further up, and an alert of `Q` says nothing about that. Checked with pySHACL for `P` with `sh:not R` and `R` with `sh:node Q`, all for the same class: an entity that satisfies the constraint is reported for `P`.

The subclasses are those of the shapes and the knowledge together. This is what the compiled query covers: both methods read the two files into one graph and write the target class and its subclasses into the SQL as a list. So a subclass that only one of the files declares is checked on the platform, and it isn't named. `make check-queries` and SemForge give the check the knowledge too, so that all three answer alike.

Alternatives:
- Read the shapes only. Rejected: a subclass that only the knowledge holds would stop the build for a constraint that is checked.

### D4. One finding per constraint

A constraint that several shapes apply is named once, with each of them.

## Risks / Trade-offs

- **A false alarm stops a deploy.** It can arise when the class of a property's values is only known from elsewhere than its `sh:class`. No package of the repository has the form at all, and a test over all of them keeps it so.
- **The second target also checks entities that `P` doesn't pass**, when `P` applies `Q` only to some entities of the class, as the values of one property. The documentation says so.
