resource "app_service" "orchard" {
  region          = var.region
  weatherfeed_key = var.weatherfeed_api_key
  weatherfeed_url = var.weatherfeed_url
}
