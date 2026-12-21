# Introduction

A factory has many machines, each with its own data. The IndustryFusion Process Data Twin collects that data into
one model of the factory, its *digital twin*, and checks it against rules while the machines run. When a rule is
broken, it raises an [alert](glossary.md#alert).

The twin is a graph: every machine, part and sensor is an [entity](glossary.md#entity), linked to the entities it
belongs to. A factory's rules and the meaning of its entities come as a [KMS package](glossary.md#kms-package). The
platform checks every change against the package's rules within about a second, and
[XANA](glossary.md#xana), the AI assistant on top, helps diagnose what an alert means.

This chapter explains the platform and its words:

- [The project](../../README.md): why the platform describes data semantically.
- [Key concepts](concepts.md): entities, attributes, packages, validation and alerts, one after the other.
- [Architecture at a glance](architecture.md): the parts and how data flows through them.
- [Glossary](glossary.md): every term with an example.

To try the platform, go on with [Getting started](../getting-started/index.md).
