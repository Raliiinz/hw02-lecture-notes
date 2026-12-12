import json

from collections.abc import Callable
from urllib.parse import quote

import requests

from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
)


RECOGNIZE_URL = (
    "https://stt.api.cloud.yandex.net/stt/v3/recognizeFileAsync"
)

OPERATION_URL = (
    "https://operation.api.cloud.yandex.net/operations"
)

RESULT_URL = (
    "https://stt.api.cloud.yandex.net/stt/v3/getRecognition"
)


class SpeechKitClient:
    def __init__(
        self,
        folder_id: str,
        token_provider: Callable[[], str],
        session: requests.Session | None = None,
    ) -> None:
        if not folder_id:
            raise ValueError("Не задан идентификатор каталога")

        self.folder_id = folder_id
        self.token_provider = token_provider

        self.session = (
            session if session is not None
            else requests.Session()
        )

    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token_provider()}",
            "x-folder-id": self.folder_id,
        }

    @staticmethod
    def check_status(response: requests.Response) -> None:
        status = response.status_code

        if 200 <= status < 300:
            return

        if status in {408, 429} or 500 <= status < 600:
            raise TemporaryProcessingError(
                "Сервис распознавания речи временно недоступен."
            )

        if status in {401, 403}:
            raise PermanentProcessingError(
                "Недостаточно прав для обращения к SpeechKit."
            )

        if status == 404:
            raise PermanentProcessingError(
                "Операция распознавания речи не найдена."
            )

        raise PermanentProcessingError(
            f"Ошибка запроса к SpeechKit: HTTP {status}."
        )

    def request(
        self,
        method: str,
        url: str,
        **kwargs,
    ) -> requests.Response:
        try:
            response = self.session.request(
                method,
                url,
                headers=self.headers(),
                timeout=(5, 30),
                allow_redirects=False,
                **kwargs,
            )

            self.check_status(response)

            response.encoding = "utf-8"

            return response

        except requests.RequestException as error:
            raise TemporaryProcessingError(
                "Ошибка соединения с SpeechKit."
            ) from error

    @staticmethod
    def read_json(response: requests.Response) -> dict:
        try:
            data = response.json()
        except ValueError as error:
            raise TemporaryProcessingError(
                "SpeechKit вернул некорректный ответ."
            ) from error

        if not isinstance(data, dict):
            raise TemporaryProcessingError(
                "SpeechKit вернул некорректный ответ."
            )

        return data

    def start_recognition(self, audio_uri: str) -> str:
        payload = {
            "uri": audio_uri,
            "recognitionModel": {
                "model": "general",
                "audioFormat": {
                    "containerAudio": {
                        "containerAudioType": "OGG_OPUS",
                    },
                },
                "textNormalization": {
                    "textNormalization": (
                        "TEXT_NORMALIZATION_ENABLED"
                    ),
                    "literatureText": True,
                },
                "languageRestriction": {
                    "restrictionType": "WHITELIST",
                    "languageCode": ["auto"],
                },
            },
        }

        response = self.request(
            "POST",
            RECOGNIZE_URL,
            json=payload,
        )

        data = self.read_json(response)

        operation_id = data.get("id")

        if not isinstance(operation_id, str) or not operation_id:
            raise TemporaryProcessingError(
                "SpeechKit не вернул идентификатор операции."
            )

        return operation_id

    def is_done(self, operation_id: str) -> bool:
        encoded_id = quote(operation_id, safe="")

        response = self.request(
            "GET",
            f"{OPERATION_URL}/{encoded_id}",
        )

        data = self.read_json(response)

        if data.get("error"):
            raise PermanentProcessingError(
                "Не удалось выполнить распознавание аудиодорожки."
            )

        return data.get("done") is True

    def get_recognition(self, operation_id: str) -> str:
        response = self.request(
            "GET",
            RESULT_URL,
            params={"operation_id": operation_id},
        )

        return self.parse_transcript(response.text)

    @staticmethod
    def parse_transcript(raw_response: str) -> str:
        decoder = json.JSONDecoder()

        finals = {}
        refinements = {}

        position = 0

        try:
            while position < len(raw_response):
                while (
                    position < len(raw_response)
                    and raw_response[position].isspace()
                ):
                    position += 1

                if position == len(raw_response):
                    break

                message, position = decoder.raw_decode(
                    raw_response,
                    position,
                )

                if message.get("error"):
                    raise PermanentProcessingError(
                        "SpeechKit вернул ошибку распознавания."
                    )

                result = message.get("result", message)

                if result.get("final"):
                    index = int(
                        result.get("audioCursors", {})
                        .get("finalIndex", 0)
                    )

                    alternatives = result["final"].get(
                        "alternatives", []
                    )

                    if alternatives:
                        alternative = alternatives[0]

                        text = alternative.get("text", "").strip()

                        if text:
                            finals[index] = (
                                int(alternative.get("startTimeMs", 0)),
                                text,
                            )

                refinement = result.get("finalRefinement")

                if refinement:
                    index = int(
                        refinement.get("finalIndex", 0)
                    )

                    alternatives = refinement.get(
                        "normalizedText", {}
                    ).get("alternatives", [])

                    if alternatives:
                        alternative = alternatives[0]

                        text = alternative.get("text", "").strip()

                        if text:
                            refinements[index] = (
                                int(alternative.get("startTimeMs", 0)),
                                text,
                            )

        except (ValueError, TypeError, AttributeError) as error:
            raise TemporaryProcessingError(
                "Не удалось разобрать результат распознавания речи."
            ) from error

        finals.update(refinements)

        ordered = sorted(
            finals.items(),
            key=lambda item: (item[1][0], item[0]),
        )

        return " ".join(
            value[1] for _, value in ordered
        )