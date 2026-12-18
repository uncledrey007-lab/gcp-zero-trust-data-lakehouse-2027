# Architectural Decision Records (ADR)

**Author:** Dare Clement O. | MarTech, Cloud & Systems Architect  
**Portfolio:** [uncledrey.com](https://uncledrey.com)

---

## ADR-001: Inline Cloud DLP Pseudonymization vs. Post-Load Warehouse Masking
* **Status:** Accepted
* **Context:** Under GDPR Privacy by Design and upcoming 2027 AI training data rules, raw PII (emails, IP addresses, device IDs) cannot persist in analytical storage.
* **Decision:** Execute deterministic SHA-256 HMAC pseudonymization inline inside **Cloud Dataflow** using micro-batched (`GroupIntoBatches`) **Cloud DLP** API calls before writing to BigQuery or BigLake.
* **Trade-Off:** Introduces ~15–20ms of streaming processing latency, but guarantees zero raw PII ever lands on persistent disk and reduces Cloud DLP API call volume by >95%.

## ADR-002: BigLake + Apache Iceberg vs. 100% Native BigQuery Storage
* **Status:** Accepted
* **Context:** Enterprise AI/ML teams (Vertex AI / Spark) and BI analysts (Looker) need concurrent access to historical event data without duplicating multi-terabyte datasets.
* **Decision:** Store historical lakehouse tiers as open **Apache Iceberg** tables on **GCS Autoclass** federated via **BigLake**, while using **BigQuery Native Storage** for hot, partitioned operational staging.
* **Trade-Off:** Minor metadata lookup overhead on cold lakehouse scans, offset by up to 90% storage tiering savings and zero cross-engine ETL duplication.

## ADR-003: Pub/Sub Dead-Letter Queues (DLQ) for Poison-Pill Isolation
* **Status:** Accepted
* **Context:** Malformed third-party webhook payloads can cause infinite retry loops in Apache Beam workers, stalling real-time attribution pipelines.
* **Decision:** Configure Pub/Sub subscriptions with exponential backoff (`10s–300s`) and route payloads failing 5 delivery attempts to a dedicated 7-day retention DLQ topic.
* **Trade-Off:** Requires asynchronous replay monitoring on the DLQ, but protects end-to-end `<25ms` core stream processing SLOs.
