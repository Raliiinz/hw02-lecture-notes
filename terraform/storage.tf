resource "yandex_storage_bucket" "notes" {
  folder_id = var.folder_id
  bucket    = "${var.prefix}-lecture-notes"

  default_storage_class = "STANDARD"
  force_destroy         = true

  anonymous_access_flags {
    read        = false
    list        = false
    config_read = false
  }

  lifecycle_rule {
    id      = "${var.prefix}-temporary-files"
    enabled = true

    filter {
      prefix = "temp/"
    }

    expiration {
      days = 3
    }
  }
}