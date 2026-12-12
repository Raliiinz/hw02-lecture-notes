data "yandex_lockbox_secret_version" "queue_credentials" {
  secret_id = yandex_lockbox_secret.credentials.id

  version_id = (
    yandex_iam_service_account_static_access_key.app.output_to_lockbox_version_id
  )
}

locals {
  queue_credentials = {
    for entry in data.yandex_lockbox_secret_version.queue_credentials.entries :
    entry.key => sensitive(entry.text_value)
  }
}

resource "yandex_message_queue" "dlq" {
  name = "${var.prefix}-jobs-dlq"

  access_key = local.queue_credentials["AWS_ACCESS_KEY_ID"]
  secret_key = local.queue_credentials["AWS_SECRET_ACCESS_KEY"]

  visibility_timeout_seconds = 60
  message_retention_seconds  = 86400
  receive_wait_time_seconds  = 0

  depends_on = [
    yandex_resourcemanager_folder_iam_member.ymq
  ]
}

resource "yandex_message_queue" "jobs" {
  name = "${var.prefix}-jobs"

  access_key = local.queue_credentials["AWS_ACCESS_KEY_ID"]
  secret_key = local.queue_credentials["AWS_SECRET_ACCESS_KEY"]

  visibility_timeout_seconds = 360
  message_retention_seconds  = 86400
  receive_wait_time_seconds  = 0

  redrive_policy = jsonencode({
    deadLetterTargetArn = yandex_message_queue.dlq.arn
    maxReceiveCount     = 3
  })

  depends_on = [
    yandex_resourcemanager_folder_iam_member.ymq
  ]
}