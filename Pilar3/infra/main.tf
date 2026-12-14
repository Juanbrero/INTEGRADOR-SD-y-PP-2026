terraform {
  required_version = ">= 1.9.0"

  backend "gcs" {
    prefix = "stickerchain/production"
  }

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
  zone    = var.zone
}

resource "google_project_service" "apis" {
  for_each = toset([
    "artifactregistry.googleapis.com",
    "compute.googleapis.com",
    "container.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "sts.googleapis.com",
  ])
  service            = each.key
  disable_on_destroy = false
}

resource "google_compute_network" "main" {
  name                    = "stickerchain"
  auto_create_subnetworks = false
  depends_on              = [google_project_service.apis]
}

resource "google_compute_subnetwork" "gke" {
  name                     = "stickerchain-gke"
  network                  = google_compute_network.main.id
  ip_cidr_range            = "10.60.0.0/20"
  private_ip_google_access = true

  secondary_ip_range {
    range_name    = "pods"
    ip_cidr_range = "10.64.0.0/18"
  }
  secondary_ip_range {
    range_name    = "services"
    ip_cidr_range = "10.65.0.0/22"
  }
}

resource "google_compute_router" "gke" {
  name    = "stickerchain"
  network = google_compute_network.main.id
}

resource "google_compute_router_nat" "gke" {
  name                               = "stickerchain"
  router                             = google_compute_router.gke.name
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"
}

resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = var.repository_name
  format        = "DOCKER"
  depends_on    = [google_project_service.apis]

  docker_config {
    immutable_tags = true
  }
}

resource "google_service_account" "identity" {
  for_each     = toset(["nodes", "build", "deploy"])
  account_id   = "stickerchain-${each.key}"
  display_name = "StickerChain ${each.key}"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "nodes" {
  project = var.project_id
  role    = "roles/container.defaultNodeServiceAccount"
  member  = google_service_account.identity["nodes"].member
}

resource "google_project_iam_member" "deploy" {
  project = var.project_id
  role    = "roles/container.clusterViewer"
  member  = google_service_account.identity["deploy"].member
}

resource "google_artifact_registry_repository_iam_member" "images" {
  for_each   = { nodes = "reader", build = "writer" }
  location   = google_artifact_registry_repository.images.location
  repository = google_artifact_registry_repository.images.repository_id
  role       = "roles/artifactregistry.${each.value}"
  member     = google_service_account.identity[each.key].member
}

resource "google_container_cluster" "primary" {
  name                     = var.cluster_name
  location                 = var.zone
  network                  = google_compute_network.main.id
  subnetwork               = google_compute_subnetwork.gke.id
  remove_default_node_pool = true
  initial_node_count       = 1
  deletion_protection      = true
  datapath_provider        = "ADVANCED_DATAPATH"

  node_config {
    service_account = google_service_account.identity["nodes"].email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
  }
  release_channel {
    channel = "REGULAR"
  }

  logging_config {
    enable_components = ["SYSTEM_COMPONENTS", "WORKLOADS"]
  }

  monitoring_config {
    enable_components = ["SYSTEM_COMPONENTS"]
  }
  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }
  control_plane_endpoints_config {
    dns_endpoint_config {
      allow_external_traffic = true
    }
    ip_endpoints_config {
      enabled = false
    }
  }
  private_cluster_config {
    enable_private_nodes = true
  }
  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  depends_on = [
    google_project_service.apis,
    google_compute_router_nat.gke,
    google_project_iam_member.nodes,
  ]
}

resource "google_container_node_pool" "pool" {
  for_each = {
    infrastructure = { min = 1, max = 2, machine = "e2-standard-2" }
    applications   = { min = 2, max = 4, machine = "e2-standard-2" }
  }
  name               = each.key
  location           = var.zone
  cluster            = google_container_cluster.primary.name
  initial_node_count = each.value.min

  autoscaling {
    min_node_count = each.value.min
    max_node_count = each.value.max
  }
  node_config {
    machine_type    = each.value.machine
    disk_type       = "pd-balanced"
    disk_size_gb    = 30
    service_account = google_service_account.identity["nodes"].email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
    labels          = { node_role = each.key }
    workload_metadata_config {
      mode = "GKE_METADATA"
    }
  }
}

resource "google_compute_global_address" "web" {
  name       = "stickerchain-web"
  depends_on = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "stickerchain-github"
  display_name              = "StickerChain GitHub Actions"
  depends_on                = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  attribute_mapping = {
    "google.subject"                  = "assertion.sub"
    "attribute.repository_id"         = "assertion.repository_id"
    "attribute.ref"                   = "assertion.ref"
    "attribute.production_repository" = "assertion.sub.endsWith(':environment:production') ? assertion.repository_id : 'none'"
  }
  attribute_condition = "attribute.repository_id == '${var.github_repository_id}' && attribute.ref == 'refs/heads/dev'"

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account_iam_member" "github" {
  for_each           = { build = "repository_id", deploy = "production_repository" }
  service_account_id = google_service_account.identity[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.${each.value}/${var.github_repository_id}"
}
