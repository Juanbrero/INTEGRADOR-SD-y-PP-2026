output "github_variables" {
  value = {
    GCP_PROJECT_ID                 = var.project_id
    GCP_WORKLOAD_IDENTITY_PROVIDER = google_iam_workload_identity_pool_provider.github.name
    GCP_BUILD_SERVICE_ACCOUNT      = google_service_account.identity["build"].email
    GCP_DEPLOY_SERVICE_ACCOUNT     = google_service_account.identity["deploy"].email
    GKE_CLUSTER_NAME               = google_container_cluster.primary.name
    GKE_LOCATION                   = google_container_cluster.primary.location
    GKE_WEB_IP_NAME                = google_compute_global_address.web.name
    GKE_AMQPS_IP                   = try(google_compute_address.rabbit[0].address, "")
    ARTIFACT_REGISTRY              = "${var.region}-docker.pkg.dev/${var.project_id}/${var.repository_name}"
    ARTIFACT_REGISTRY_HOST         = "${var.region}-docker.pkg.dev"
  }
}

output "web_ip" {
  value = google_compute_global_address.web.address
}

output "gpu_pull_service_account" {
  value = google_service_account.identity["gpu-pull"].email
}
