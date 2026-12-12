resource "yandex_ydb_database_serverless" "notes" {
  folder_id   = var.folder_id
  name        = "${var.prefix}-lecture-notes-db"
  description = "Database for lecture notes generator"

  deletion_protection = false
}

locals {
  tasks_table_name = "${var.prefix}-tasks"

  tasks_columns = {
    id              = "Utf8"
    title           = "Utf8"
    video_url       = "Utf8"
    created_at      = "Timestamp"
    updated_at      = "Timestamp"
    completed_at    = "Timestamp"
    status          = "Utf8"
    stage           = "Utf8"
    operation_ids   = "Utf8"
    pdf_key         = "Utf8"
    error_message   = "Utf8"
    attempt_count   = "Uint32"
    next_attempt_at = "Timestamp"
    lease_until     = "Timestamp"
    lease_token     = "Utf8"
    cleanup_pending = "Bool"
  }
}

resource "yandex_ydb_table" "tasks" {
  path              = local.tasks_table_name
  connection_string = yandex_ydb_database_serverless.notes.ydb_full_endpoint

  primary_key = ["id"]

  dynamic "column" {
    for_each = local.tasks_columns

    content {
      name     = column.key
      type     = column.value
      not_null = column.key == "id"
    }
  }
}