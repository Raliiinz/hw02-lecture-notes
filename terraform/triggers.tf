resource "yandex_function_trigger" "worker" {
  folder_id   = var.folder_id
  name        = "${var.prefix}-lecture-notes-worker-trigger"
  description = "Processes messages from the lecture notes queue"

  function {
    id                 = yandex_function.app["worker"].id
    service_account_id = yandex_iam_service_account.app.id
  }

  message_queue {
    queue_id           = yandex_message_queue.jobs.arn
    service_account_id = yandex_iam_service_account.app.id
    batch_size         = 1
    batch_cutoff       = 0
  }

  depends_on = [
    yandex_resourcemanager_folder_iam_member.function_invoker,
    yandex_resourcemanager_folder_iam_member.ymq,
    yandex_function_scaling_policy.worker
  ]
}

resource "yandex_function_trigger" "maintenance" {
  folder_id   = var.folder_id
  name        = "${var.prefix}-lecture-notes-maintenance-trigger"
  description = "Recovers jobs and removes temporary files"

  function {
    id                 = yandex_function.app["maintenance"].id
    service_account_id = yandex_iam_service_account.app.id
  }

  timer {
    cron_expression = "* * * * ? *"
  }

  depends_on = [
    yandex_resourcemanager_folder_iam_member.function_invoker
  ]
}