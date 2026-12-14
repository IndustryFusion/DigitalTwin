## 1. shacl2flink

- [x] 1.1 Bind the constraint node in `sparql_get_all_sparql_nodes`, skip it when it says `sh:deactivated true`, and read its severity from it; skip a rule that says `sh:deactivated true` in `sparql_get_all_rule_nodes`. Verified by `tests/test_deactivated_sparql.py` (both queries, the severity) and by kms-constraints/test38 ("A deactivated constraint of an active shape"), compared with pySHACL and across both methods. Both fail on main.
- [x] 1.2 e2e: `E2EDeactivatedConstraintShape` and `E2EDeactivatedRuleOfShape` in tests/e2e-kms, checked by the existing bats cases "a deactivated constraint raises no alert" and "a deactivated rule constructs nothing" ("A deactivated rule of an active shape"). Verified by the K8s e2e shards.
- [x] 1.3 The compiled outputs of main's e2e-kms are byte-identical before and after, with both methods. Verified locally with `make build`.
