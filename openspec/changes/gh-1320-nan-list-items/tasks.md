## 1. nodeset2owl

- [x] 1.1 Keep a non-finite list item as `null` in place in the JSON of a structure value; leave non-finite fields out as before. Verified by unit tests in `tests/test_libnodesetparser.py`: "A list with an unknown item" (`[1.0, null, 3.0, null, [null, 6.0]]`, the item after it keeps its index; fails on main) and the existing field scenarios.
