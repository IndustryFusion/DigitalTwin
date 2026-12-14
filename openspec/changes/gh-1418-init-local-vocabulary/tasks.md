# Tasks

## 1. Tests first (semantic-model/SemForge-SDK)

- [ ] 1.1 Write `tests/unit/test_scaffold_vocabulary.py`, run with `SEMFORGE_NGSILD` removed from the environment:
  `semforge new demo` writes `vocabulary/ngsild.ttl` equal to `semantic-model/ontology/ngsild.ttl` and declares it
  in `kms.yaml`; `semforge check demo` has no error; `semforge test demo` reports no NGSI-LD term as undeclared;
  with network access blocked nothing is fetched. Plus the equality test of the shipped copy and the repository's
  file. Verify: the tests fail on main.

## 2. Implementation

- [ ] 2.1 Ship `semforge/package/vocabularies/ngsild.ttl` (package data), and make it the scaffold's default
  source when `SEMFORGE_NGSILD` is not set; the official URL stays pinned and shipped. Verify: 1.1 passes; the
  whole SDK suite passes; coverage of the changed code above 80 %.
- [ ] 2.2 Update the README and `semantic-model/kms/README.md` where they say what `semforge init` pins. Verify:
  no text still says a new package pins the official URL.

## 3. End to end

- [ ] 3.1 The getting-started guide's test (#1330), which runs `semforge new` and `semforge check` as a user
  does, passes with this change. Verify: run it locally on top of this change and state it in the Pull Request.
