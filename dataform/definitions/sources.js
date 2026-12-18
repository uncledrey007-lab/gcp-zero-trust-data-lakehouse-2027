declare({
  database: "your-gcp-project-id",
  schema: "zero_trust_lakehouse_prod",
  name: "stg_sanitized_events",
  description: "PII-redacted streaming and batch events processed via Cloud Dataflow + Cloud DLP (SHA-256 HMAC)."
});
