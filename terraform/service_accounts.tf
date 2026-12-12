resource "yandex_iam_service_account" "app" {
  folder_id   = var.folder_id
  name        = "${var.prefix}-lecture-notes-sa"
  description = "Service account for lecture notes generator"
}