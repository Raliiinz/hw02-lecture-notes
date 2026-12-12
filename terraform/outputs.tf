output "folder_id" {
  description = "Идентификатор каталога"
  value       = var.folder_id
}

output "bucket_name" {
  description = "Имя приватного бакета"
  value       = yandex_storage_bucket.notes.bucket
}

output "service_account_id" {
  description = "Идентификатор сервисного аккаунта"
  value       = yandex_iam_service_account.app.id
}

output "lockbox_secret_id" {
  description = "Идентификатор секрета Lockbox"
  value       = yandex_lockbox_secret.credentials.id
}