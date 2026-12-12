resource "yandex_lockbox_secret" "credentials" {
  folder_id           = var.folder_id
  name                = "${var.prefix}-lecture-notes-credentials"
  description         = "Static credentials for application"
  deletion_protection = false
}

resource "yandex_iam_service_account_static_access_key" "app" {
  service_account_id = yandex_iam_service_account.app.id
  description        = "${var.prefix}-lecture-notes-key"

  output_to_lockbox {
    secret_id            = yandex_lockbox_secret.credentials.id
    entry_for_access_key = "AWS_ACCESS_KEY_ID"
    entry_for_secret_key = "AWS_SECRET_ACCESS_KEY"
  }
}