locals {
  stickerchain_metrics_filter = join(" AND ", [
    "resource.type=\"k8s_container\"",
    "resource.labels.cluster_name=\"${var.cluster_name}\"",
    "resource.labels.namespace_name=\"stickerchain\"",
  ])
  stickerchain_dashboard_charts = [
    { title = "CPU respecto de lo solicitado", metric = "container/cpu/request_utilization", aligner = "ALIGN_MEAN" },
    { title = "Memoria utilizada por contenedor", metric = "container/memory/used_bytes", aligner = "ALIGN_MEAN" },
    { title = "Reinicios por contenedor", metric = "container/restart_count", aligner = "ALIGN_DELTA" },
  ]
}

resource "google_monitoring_dashboard" "stickerchain" {
  dashboard_json = jsonencode({
    displayName = "StickerChain - Operación"
    gridLayout = {
      columns = 2
      widgets = [for chart in local.stickerchain_dashboard_charts : {
        title = chart.title
        xyChart = {
          dataSets = [{
            plotType = "LINE"
            timeSeriesQuery = {
              timeSeriesFilter = {
                filter = "${local.stickerchain_metrics_filter} AND metric.type=\"kubernetes.io/${chart.metric}\""
                aggregation = {
                  alignmentPeriod  = "60s"
                  perSeriesAligner = chart.aligner
                }
              }
            }
          }]
        }
      }]
    }
  })
  depends_on = [google_project_service.apis["monitoring.googleapis.com"]]
}

resource "google_monitoring_alert_policy" "worker_cpu" {
  display_name = "StickerChain - Minero CPU por encima de lo solicitado"
  combiner     = "OR"
  conditions {
    display_name = "CPU por encima del 100% durante cinco minutos"
    condition_threshold {
      filter          = "${local.stickerchain_metrics_filter} AND resource.labels.container_name=\"worker-cpu\" AND metric.type=\"kubernetes.io/container/cpu/request_utilization\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "300s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_MEAN"
      }
    }
  }
  depends_on = [google_project_service.apis["monitoring.googleapis.com"]]
}
