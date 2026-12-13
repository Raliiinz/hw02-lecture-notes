variable "cloud_id" {
  description = "Идентификатор облака Yandex Cloud"
  type        = string
}

variable "folder_id" {
  description = "Идентификатор каталога Yandex Cloud"
  type        = string
}

variable "prefix" {
  description = "Префикс имён создаваемых ресурсов"
  type        = string
  default     = "vvot02"

  validation {
    condition = can(regex(
      "^[a-z][a-z0-9-]{0,27}[a-z0-9]$",
      var.prefix
    ))

    error_message = "Префикс должен содержать от 2 до 29 строчных латинских букв, цифр или дефисов, начинаться с буквы и не заканчиваться дефисом."
  }
}