# Генератор конспектов лекций

Домашнее задание № 2 по дисциплине «Введение в облачные технологии».

**Автор:** Гарифуллина Ралина, группа 11-301.

Веб-приложение асинхронно формирует PDF-конспекты по публичным ссылкам на MP4-видео с Яндекс Диска.

[Архитектура](ARCHITECTURE.md) · [Техническое задание](https://docs.itiscl.ru/vvot/2026-2027/hw/hw02/index.html)

## Используемые сервисы Yandex Cloud

API Gateway, Cloud Functions, Message Queue, Managed Service for YDB, Object Storage, SpeechKit, AI Studio (YandexGPT), Lockbox, Identity and Access Management (IAM), Resource Manager.

## Развёртывание

Необходимы Git, Python 3.12, Terraform (>= 1.5, < 2.0) и настроенный Yandex Cloud CLI (`yc init`). Профиль CLI должен указывать на нужные облако и каталог; необходимы права на создание ресурсов и назначение IAM-ролей.

```bash
git clone https://github.com/Raliiinz/hw02-lecture-notes.git
cd hw02-lecture-notes
python3.12 -m scripts.build_package

export TF_VAR_cloud_id="$(yc config get cloud-id)"
export TF_VAR_folder_id="$(yc config get folder-id)"
export TF_VAR_prefix="vvot02"
export YC_TOKEN="$(yc iam create-token)"

terraform -chdir=terraform init
terraform -chdir=terraform plan -parallelism=1 -out=tfplan
terraform -chdir=terraform apply -parallelism=1 tfplan
terraform -chdir=terraform output -raw website_url
```

Для другого каталога укажите свой префикс, например `vvot00`. Имя создаваемого бакета должно быть свободно. Все облачные ресурсы и ключи создаются Terraform, зависимости Python устанавливаются в Cloud Functions. Docker используется только для локального тестирования. При недоступности реестра провайдеров используйте [зеркало Yandex Cloud](https://yandex.cloud/ru/docs/tutorials/infrastructure-management/terraform-quickstart).

Откройте полученный HTTPS-адрес, введите название лекции и ссылку на видео. Обновляйте список задач до появления ссылки на скачивание PDF.

## Удаление ресурсов

В том же каталоге проекта и с теми же параметрами развёртывания выполните:

```bash
export YC_TOKEN="$(yc iam create-token)"
terraform -chdir=terraform destroy -parallelism=1
```

Команда удаляет также PDF и историю задач. Не публикуйте токены, Terraform state и сохранённые планы.
