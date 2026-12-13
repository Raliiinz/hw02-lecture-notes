locals {
  function_archive = "${path.module}/../build/function.zip"

  functions = {
    web = {
      entrypoint = "main.web_handler"
      memory     = 512
      timeout    = "30"
    }

    worker = {
      entrypoint = "main.worker_handler"
      memory     = 2048
      timeout    = "300"
    }

    maintenance = {
      entrypoint = "main.maintenance_handler"
      memory     = 512
      timeout    = "60"
    }
  }

  function_environment = {
    FOLDER_ID     = var.folder_id
    BUCKET_NAME   = yandex_storage_bucket.notes.bucket
    YDB_ENDPOINT  = split("/?database=", yandex_ydb_database_serverless.notes.ydb_full_endpoint)[0]
    YDB_DATABASE  = yandex_ydb_database_serverless.notes.database_path
    YDB_TABLE     = local.tasks_table_name
    YMQ_QUEUE_URL = yandex_message_queue.jobs.id
    YMQ_DLQ_URL   = yandex_message_queue.dlq.id
  }
}

resource "yandex_function" "app" {
  for_each = local.functions

  folder_id   = var.folder_id
  name        = "${var.prefix}-lecture-notes-${each.key}"
  description = "Lecture notes generator: ${each.key}"
  user_hash = sha256(jsonencode({
    archive     = filesha256(local.function_archive)
    settings    = each.value
    environment = local.function_environment
    ffmpeg_path = each.key == "worker" ? "/function/code/imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v7.0.2" : ""
  }))
  runtime            = "python312"
  entrypoint         = each.value.entrypoint
  memory             = each.value.memory
  execution_timeout  = each.value.timeout
  service_account_id = yandex_iam_service_account.app.id
  concurrency        = 1

  environment = merge(
    local.function_environment,
    each.key == "worker" ? {
      IMAGEIO_FFMPEG_EXE = "/function/code/imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v7.0.2"
    } : {}
  )

  dynamic "secrets" {
    for_each = toset([
      "AWS_ACCESS_KEY_ID",
      "AWS_SECRET_ACCESS_KEY"
    ])

    content {
      id = yandex_lockbox_secret.credentials.id

      version_id = (
        yandex_iam_service_account_static_access_key.app.output_to_lockbox_version_id
      )

      key                  = secrets.value
      environment_variable = secrets.value
    }
  }

  content {
    zip_filename = local.function_archive
  }

  depends_on = [
    yandex_ydb_table.tasks,
    yandex_ydb_database_iam_member.app_database,
    yandex_storage_bucket_iam_binding.app_storage,
    yandex_lockbox_secret_iam_member.app_secrets,
    yandex_resourcemanager_folder_iam_member.speechkit,
    yandex_resourcemanager_folder_iam_member.language_models,
    yandex_resourcemanager_folder_iam_member.ymq
  ]
}

resource "yandex_function_scaling_policy" "worker" {
  function_id = yandex_function.app["worker"].id

  policy {
    tag                  = "$latest"
    zone_instances_limit = 2
    zone_requests_limit  = 2
  }
}