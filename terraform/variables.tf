variable "project_id" {
  description = "GCP Project ID for the 2027 Zero-Trust Data Lakehouse"
  type        = string
}

variable "region" {
  description = "Primary low-carbon EU region (Hamina, Finland)"
  type        = string
  default     = "europe-north1"
}

variable "environment" {
  description = "Deployment environment (prod, staging)"
  type        = string
  default     = "prod"
}
