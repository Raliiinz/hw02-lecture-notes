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

output "ydb_endpoint" {
  description = "Endpoint для подключения к YDB"
  value = split(
    "/?database=",
    yandex_ydb_database_serverless.notes.ydb_full_endpoint
  )[0]
}

output "ydb_database" {
  description = "Путь к базе данных YDB"
  value       = yandex_ydb_database_serverless.notes.database_path
}

output "ydb_table" {
  description = "Имя таблицы задач"
  value       = local.tasks_table_name
}

output "ymq_queue_url" {
  description = "URL основной очереди задач"
  value       = yandex_message_queue.jobs.id
}

output "ymq_queue_arn" {
  description = "ARN основной очереди задач"
  value       = yandex_message_queue.jobs.arn
}

output "ymq_dlq_url" {
  description = "URL очереди недоставленных сообщений"
  value       = yandex_message_queue.dlq.id
}

output "website_url" {
  description = "Public HTTPS URL of the application"
  value       = "https://${yandex_api_gateway.notes.domain}"
}

output "web_function_id" {
  description = "Web function ID"
  value       = yandex_function.app["web"].id
}

output "worker_function_id" {
  description = "Worker function ID"
  value       = yandex_function.app["worker"].id
}

output "maintenance_function_id" {
  description = "Maintenance function ID"
  value       = yandex_function.app["maintenance"].id
}

output "worker_trigger_id" {
  description = "Message Queue trigger ID"
  value       = yandex_function_trigger.worker.id
}

output "maintenance_trigger_id" {
  description = "Maintenance timer trigger ID"
  value       = yandex_function_trigger.maintenance.id
}