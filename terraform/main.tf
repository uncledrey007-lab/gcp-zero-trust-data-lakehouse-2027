terraform {
  required_version = ">= 1.6.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

# ==============================================================================
# 1. ZERO-TRUST CLOUD STORAGE BUCKETS (RAW STAGING & APACHE ICEBERG LAKEHOUSE)
# ==============================================================================

resource "google_storage_bucket" "raw_staging" {
  name                        = "${var.project_id}-raw-staging-${var.environment}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      age = 30
    }
    action {
      type = "Delete"
    }
  }
}

resource "google_storage_bucket" "iceberg_lakehouse" {
  name                        = "${var.project_id}-iceberg-lakehouse-${var.environment}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  autoclass {
    enabled                = true
    terminal_storage_class = "NEARLINE"
  }

  versioning {
    enabled = true
  }
}

# ==============================================================================
# 2. ASYNCHRONOUS STREAMING BUFFER & POISON-PILL DEAD-LETTER QUEUE (PUB/SUB)
# ==============================================================================

resource "google_pubsub_topic" "events_ingest" {
  name                       = "streaming-events-ingest-${var.environment}"
  message_retention_duration = "86400s" # 24 hours

  message_storage_policy {
    allowed_persistence_regions = [var.region]
  }
}

resource "google_pubsub_topic" "events_dlq" {
  name                       = "streaming-events-dlq-${var.environment}"
  message_retention_duration = "604800s" # 7 days for forensic replay

  message_storage_policy {
    allowed_persistence_regions = [var.region]
  }
}

resource "google_pubsub_subscription" "dataflow_stream_sub" {
  name  = "dataflow-stream-processor-sub-${var.environment}"
  topic = google_pubsub_topic.events_ingest.id

  ack_deadline_seconds = 30

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.events_dlq.id
    max_delivery_attempts = 5
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "300s"
  }
}

# ==============================================================================
# 3. BIGLAKE EXTERNAL CONNECTION & BIGQUERY ZERO-TRUST DATASET
# ==============================================================================

resource "google_bigquery_connection" "biglake_gcs_conn" {
  connection_id = "biglake-iceberg-conn-${var.environment}"
  location      = var.region
  friendly_name = "BigLake Apache Iceberg GCS Connection"
  description   = "Zero-copy federated access to Apache Iceberg tables on GCS"

  cloud_resource {}
}

resource "google_storage_bucket_iam_member" "biglake_gcs_reader" {
  bucket = google_storage_bucket.iceberg_lakehouse.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_bigquery_connection.biglake_gcs_conn.cloud_resource[0].service_account_id}"
}

resource "google_bigquery_dataset" "zero_trust_lakehouse" {
  dataset_id                  = "zero_trust_lakehouse_${var.environment}"
  friendly_name               = "2027 Zero-Trust Governed Lakehouse"
  description                 = "PII-sanitized analytics and attribution warehouse pinned to europe-north1"
  location                    = var.region
  delete_contents_on_destroy  = false

  default_table_expiration_ms = null
}
