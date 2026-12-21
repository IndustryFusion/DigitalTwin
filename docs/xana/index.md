# XANA

XANA is the AI assistant of the platform. It diagnoses issues of machines with their data, alerts, the semantic
model and the documents (RAG) uploaded for the realm; it helps the operator in the conversation with the machine
builder through the dataspace; and it is the operator's interface to the platform's data, alerts, packages and users.

XANA has its own repository; its documentation is part of this manual:

- [What XANA is](../../xana/README.md) and its [architecture](../../xana/architecture.md)
- The operator interface: [Operator UI](../../xana/frontend/README.md)
- The agent and diagnosis: [Backend](../../xana/backend/README.md), [diagnostic agent](../../xana/backend/agent/README.md)
- Documents (RAG): [RAG tool](../../xana/RAG-TOOL.md), [its services](../../xana/rag-tool-microservice/README.md)
- Administration: [Deploying XANA on Kubernetes](../../xana/helm/README.md)

A walk through a diagnosis: [Diagnosis with XANA](../tutorials/xana-diagnosis.md).
