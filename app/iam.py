import requests

from app.errors import TemporaryProcessingError


METADATA_TOKEN_URL = (
    "http://169.254.169.254/computeMetadata/v1/"
    "instance/service-accounts/default/token"
)


def get_iam_token() -> str:
    try:
        response = requests.get(
            METADATA_TOKEN_URL,
            headers={"Metadata-Flavor": "Google"},
            timeout=(2, 5),
            allow_redirects=False,
        )

        response.raise_for_status()

        token = response.json().get("access_token")

        if not isinstance(token, str) or not token:
            raise ValueError("IAM-токен отсутствует")

        return token

    except (requests.RequestException, ValueError, AttributeError) as error:
        raise TemporaryProcessingError(
            "Не удалось получить IAM-токен сервисного аккаунта."
        ) from error