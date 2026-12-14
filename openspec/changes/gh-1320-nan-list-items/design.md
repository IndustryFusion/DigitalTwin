## Decisions

1. **`null` in place.** A non-finite list item becomes `null`, so position i of the JSON list is position i of the OPC UA array. Alternatives: drop the item (today; shifts the indices), or write the item as a string `"NaN"` (keeps the information, but a reader expecting numbers gets a string, and a real string "NaN" could no longer be told apart). `null` is standard JSON and reads as "no number here", which is what an unknown value is.
2. **Fields unchanged.** A non-finite structure field stays left out: an absent bound is an open side of a range, as specified and as the EURange rule reads it.

No conflict with other specs: the EURange rule of `opcua/rulesets` reads fields, not list items.
