variable "project_id" {
  description = "ID de un proyecto de Google Cloud con facturación habilitada."
  type        = string
}

variable "github_repository_id" {
  description = "ID numérico e inmutable del repositorio de GitHub con la rama dev."
  type        = string
  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "Indicá el ID numérico devuelto por gh api."
  }
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "zone" {
  type    = string
  default = "us-central1-a"
}

variable "cluster_name" {
  type    = string
  default = "stickerchain-cluster"
}

variable "repository_name" {
  type    = string
  default = "stickerchain"
}

variable "enable_external_gpu" {
  description = "Reserva una IPv4 regional para la conexión AMQPS del clúster de Ale."
  type        = bool
  default     = false
}
