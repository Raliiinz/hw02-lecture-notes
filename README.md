# Генератор конспектов лекций

Домашнее задание № 2 по дисциплине «Введение в облачные технологии».

**Автор:** Гарифуллина Ралина, группа 11-301.

Веб-приложение асинхронно формирует PDF-конспекты по публичным ссылкам на MP4-видео с Яндекс Диска.

[Архитектура](ARCHITECTURE.md) · [Техническое задание](https://docs.itiscl.ru/vvot/2026-2027/hw/hw02/index.html)

## Используемые сервисы Yandex Cloud

API Gateway, Cloud Functions, Message Queue, Managed Service for YDB, Object Storage, SpeechKit, AI Studio (YandexGPT), Lockbox, Identity and Access Management (IAM), Resource Manager.

## Развёртывание

Необходимы Git, Python 3.12, Terraform (>= 1.5, < 2.0) и Yandex Cloud CLI. Настройте CLI (`yc init`), выбрав своё облако и каталог с правами на создание ресурсов и назначение IAM-ролей.

```bash
git clone https://github.com/Raliiinz/hw02-lecture-notes.git
cd hw02-lecture-notes
python3.12 -m scripts.build_package
```

Задайте параметры своего облака и каталога. Замените `vvot00` на свой префикс без завершающего дефиса. Имя бакета `<prefix>-lecture-notes` должно быть глобально уникальным.

```bash
export TF_VAR_cloud_id="$(yc config get cloud-id)"
export TF_VAR_folder_id="$(yc config get folder-id)"
export TF_VAR_prefix="vvot00"
export YC_TOKEN="$(yc iam create-token)"

terraform -chdir=terraform init
terraform -chdir=terraform plan -parallelism=1 -out=tfplan
terraform -chdir=terraform apply -parallelism=1 tfplan
terraform -chdir=terraform output -raw website_url

# Открыть приложение в браузере (macOS)
open "$(terraform -chdir=terraform output -raw website_url)"
```

Все облачные ресурсы создаются Terraform, зависимости Python устанавливаются в Cloud Functions. Docker для развёртывания не требуется. При недоступности реестра провайдеров настройте [зеркало Yandex Cloud](https://yandex.cloud/ru/docs/tutorials/infrastructure-management/terraform-quickstart).

Откройте полученный HTTPS-адрес, создайте задачу с названием лекции и публичной ссылкой на MP4. Обновляйте список задач до завершения обработки и скачайте PDF.

## Удаление ресурсов

Из корня проекта в том же терминале (или повторно задав те же `TF_VAR_*`):

```bash
export YC_TOKEN="$(yc iam create-token)"
terraform -chdir=terraform destroy -parallelism=1
```

При удалении инфраструктуры удаляются также PDF и история задач. Не публикуйте токены, Terraform state и сохранённые планы.
