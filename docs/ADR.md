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

---

## ADR-004: End-to-End GDPR Deletion & Iceberg Snapshot Lifecycle Governance

**Status:** Accepted  
**Date:** 2026-12-22  
**Author:** Dare Clement, O.  
**Cloud Region:** `europe-north1` (Hamina, Finland)  
**Compliance Scope:** EU GDPR Articles 4(5), 5(1)(e), and 17 (Right to Erasure)  

### 1. Context & Problem Statement
While inline Cloud DLP + SHA-256 HMAC pseudonymization ensures raw PII never touches persistent disk at ingestion, deterministic HMAC hashes remain personal data under EU GDPR Article 4(5) as long as the secret pepper exists.

In an open Apache Iceberg lakehouse on Google Cloud Storage (GCS), executing a logical row-level deletion (`DELETE` or `MERGE INTO` writing position delete files) only advances the current table metadata pointer. Without deterministic lifecycle governance across storage and messaging layers, pseudonymized customer records persist beyond the 30-day GDPR Article 17 erasure SLA across four physical surfaces:
1. **Historical Iceberg Snapshots:** Unexpired snapshots continue referencing pre-deletion Parquet data files for time-travel queries.
2. **Uncompacted Position Delete Files:** Logical deletes remain isolated in delete files rather than rewriting base Parquet files without the erased rows.
3. **Orphaned Parquet Files:** Data files dereferenced by snapshot expiration remain physically stored in GCS buckets until garbage collected.
4. **Transient Queue & Bucket Retention:** Pub/Sub Dead-Letter Queues (DLQs) holding malformed edge payloads and GCS bucket soft-delete windows can quietly retain deleted records past compliance boundaries.

### 2. Decision
We enforce a **4-Layer End-to-End Deletion & Snapshot Lifecycle Policy** combining declarative Iceberg maintenance (control plane) with Terraform-enforced storage and queue TTLs (infrastructure plane):

#### A. Iceberg Format & Table Properties (`format-version = 2`)
All BigLake-managed Iceberg tables enforce `format-version = 2` with merge-on-read delete properties so row-level GDPR erasure requests execute atomically without full-table rewrites:
* `write.delete.mode = merge-on-read`
* `write.update.mode = merge-on-read`
* `history.expire.max-snapshot-age-ms = 604800000` (7 days default retention window)
* `history.expire.min-snapshots-to-keep = 5`

#### B. Coordinated Adaptive Maintenance Sequence
Table hygiene runs on an automated, signal-driven **Adaptive Maintenance** sequence in strict dependency order:
1. **Expire Snapshots (`expire_snapshots`):** Purges snapshots older than the 7-day compliance window (leaving a 23-day buffer inside the 30-day GDPR erasure SLA).
2. **Rewrite Delete Files & Compaction (`rewrite_data_files` / `rewrite_position_delete_files`):** Resolves accumulated position deletes by rewriting compacted Parquet files containing only live, non-erased records.
3. **Remove Orphan Files (`remove_orphan_files`):** Deletes dereferenced Parquet and manifest files older than 48 hours from GCS after compaction completes.
4. **Rewrite Manifests (`rewrite_manifests`):** Consolidates fragmented manifest trees and updates Puffin column statistics for fast query pruning.

#### C. Selective Compliance Checkpoints (`Create Tags`)
* Scheduled end-of-month/audit snapshots are pinned via Iceberg branch/tag policies (`audit-{yyyy}-{MM}`) only on aggregated, non-PII financial marts.
* Raw user-event tables prohibit long-lived tags, ensuring `expire_snapshots` permanently dereferences erased user records on schedule.

#### D. Terraform-Enforced GCS & Pub/Sub Retention Boundaries
* **GCS Soft-Delete Policy:** Set `soft_delete_policy { retention_duration_seconds = 604800 }` (7 days) on all Iceberg data buckets so physically purged Parquet files are permanently erased within 14 days total.
* **Pub/Sub DLQ Retention:** Set `message_retention_duration = "259200s"` (72 hours) on edge Dead-Letter topics, paired with an automated Cloud Run triage function that redacts payloads before long-term error logging.
* **Key-Shredding Fallback (Crypto-Erasure):** Per-tenant/cohort HMAC peppers stored in Cloud KMS / Secret Manager support scheduled rotation and cryptographic destruction for bulk tenant offboarding.

### 3. Architecture Trade-Offs

| Decision Dimension | Chosen Approach | Trade-Off Accepted | Mitigation |
| :--- | :--- | :--- | :--- |
| **Snapshot Retention Window** | 7-day snapshot expiry + 7-day GCS soft-delete (14 days max physical persistence) | Restricts Iceberg time-travel debugging to a 7-day lookback window | Non-PII aggregated reporting tables use separate 90-day retention policies; `audit-*` tags preserve month-end financial states. |
| **Compaction Frequency** | Signal-driven Adaptive Maintenance triggered by delete-file ratio thresholds | Consumes incremental background compute for file rewrites | Rust/DataFusion-native compaction avoids JVM/Spark cluster overhead and reduces downstream query scan costs by up to 45%. |
| **Orphan File Safety Window** | 48-hour safety threshold before `remove_orphan_files` deletes unreferenced objects | Delays physical GCS byte reclamation by 48 hours post-expiry | Prevents race conditions with in-flight streaming writers while staying 16 days ahead of the 30-day GDPR deadline. |

### 4. Verification & Auditability
* **Automated Assertions:** Dataform `.sqlx` post-operations validate that zero erased `user_hmac_id` keys remain in active partitions following batch erasure runs.
* **Control-Plane Audit Trail:** Every `Expire Snapshots`, `Compact Data Files`, and `Remove Orphan Files` execution emits an immutable `Policy Enforced` event log exported to Cloud Logging for GDPR Article 30 compliance audits.
