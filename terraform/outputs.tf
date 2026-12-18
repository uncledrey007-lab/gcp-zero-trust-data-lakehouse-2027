output "raw_staging_bucket_uri" {
  description = "GCS URI for batch raw staging drops in europe-north1"
  value       = "gs://${google_storage_bucket.raw_staging.name}"
}

output "iceberg_lakehouse_bucket_uri" {
  description = "GCS URI for the zero-copy Apache Iceberg open lakehouse"
  value       = "gs://${google_storage_bucket.iceberg_lakehouse.name}"
}

output "pubsub_ingest_topic_id" {
  description = "Primary streaming ingestion Pub/Sub topic ID"
  value       = google_pubsub_topic.events_ingest.id
}

output "pubsub_dlq_topic_id" {
  description = "Dead-letter queue topic ID for poison-pill payload isolation"
  value       = google_pubsub_topic.events_dlq.id
}

output "biglake_connection_service_account" {
  description = "Service account identity used by BigLake to federate GCS Iceberg tables"
  value       = google_bigquery_connection.biglake_gcs_conn.cloud_resource[0].service_account_id
}

output "bigquery_dataset_id" {
  description = "Governed BigQuery warehouse dataset ID in europe-north1"
  value       = google_bigquery_dataset.zero_trust_lakehouse.dataset_id
}
