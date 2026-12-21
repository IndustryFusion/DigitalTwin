# Diagnosis with XANA

XANA diagnoses an issue of a machine with the machine's data, its alerts, the semantic model and the documents
uploaded for the realm:

1. In XANA, *Active incidents* → *New incident*: the machine and what is wrong.
2. The agent observes the machine, searches the documents (RAG), proposes hypotheses, checks them against the data
   and decides. Each step shows in the run.
3. Confirm the proposed resolution, or say what is still wrong for another round; below the confidence threshold,
   add what you observe.
4. If it doesn't help, *Contact machine builder* sends a support request through the dataspace; the incident agent
   helps with the conversation, and you send every message yourself.

XANA's own documentation is in its chapter: [XANA](../xana/index.md).
