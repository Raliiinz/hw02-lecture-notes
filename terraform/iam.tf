resource "yandex_resourcemanager_folder_iam_member" "speechkit" {
  folder_id = var.folder_id
  role      = "ai.speechkit-stt.user"
  member    = "serviceAccount:${yandex_iam_service_account.app.id}"
}

resource "yandex_storage_bucket_iam_binding" "app_storage" {
  bucket = yandex_storage_bucket.notes.bucket
  role   = "storage.editor"

  members = [
    "serviceAccount:${yandex_iam_service_account.app.id}"
  ]
}

resource "yandex_lockbox_secret_iam_member" "app_secrets" {
  secret_id = yandex_lockbox_secret.credentials.id
  role      = "lockbox.payloadViewer"
  member    = "serviceAccount:${yandex_iam_service_account.app.id}"
}

resource "yandex_resourcemanager_folder_iam_member" "language_models" {
  folder_id = var.folder_id
  role      = "ai.languageModels.user"
  member    = "serviceAccount:${yandex_iam_service_account.app.id}"
}

resource "yandex_ydb_database_iam_member" "app_database" {
  database_id = yandex_ydb_database_serverless.notes.id
  role        = "ydb.editor"
  member      = "serviceAccount:${yandex_iam_service_account.app.id}"
}
resource "yandex_resourcemanager_folder_iam_member" "ymq" {
  folder_id = var.folder_id
  role      = "ymq.admin"
  member    = "serviceAccount:${yandex_iam_service_account.app.id}"
}

resource "yandex_resourcemanager_folder_iam_member" "function_invoker" {
  folder_id = var.folder_id
  role      = "functions.functionInvoker"
  member    = "serviceAccount:${yandex_iam_service_account.app.id}"
}