resource "yandex_api_gateway" "notes" {
  folder_id   = var.folder_id
  name        = "${var.prefix}-lecture-notes-gateway"
  description = "HTTPS API for lecture notes generator"

  spec = <<-YAML
    openapi: 3.0.0

    info:
      title: Lecture Notes Generator
      version: 1.0.0

    paths:
      /:
        get:
          operationId: home
          responses:
            '200':
              description: Home page

          x-yc-apigateway-integration:
            type: cloud_functions
            function_id: ${yandex_function.app["web"].id}
            service_account_id: ${yandex_iam_service_account.app.id}
            payload_format_version: '1.0'

      /jobs:
        get:
          operationId: listJobs
          responses:
            '200':
              description: List of jobs

          x-yc-apigateway-integration:
            type: cloud_functions
            function_id: ${yandex_function.app["web"].id}
            service_account_id: ${yandex_iam_service_account.app.id}
            payload_format_version: '1.0'

        post:
          operationId: createJob
          responses:
            '303':
              description: Redirect to job list
            '400':
              description: Invalid form

          x-yc-apigateway-integration:
            type: cloud_functions
            function_id: ${yandex_function.app["web"].id}
            service_account_id: ${yandex_iam_service_account.app.id}
            payload_format_version: '1.0'

      /jobs/{job_id}/download:
        get:
          operationId: downloadPdf

          parameters:
            - name: job_id
              in: path
              required: true
              schema:
                type: string

          responses:
            '302':
              description: Redirect to signed download URL
            '404':
              description: PDF unavailable
            '503':
              description: Temporary service error

          x-yc-apigateway-integration:
            type: cloud_functions
            function_id: ${yandex_function.app["web"].id}
            service_account_id: ${yandex_iam_service_account.app.id}
            payload_format_version: '1.0'
  YAML

  depends_on = [
    yandex_resourcemanager_folder_iam_member.function_invoker
  ]
}