class QueuePublishError(Exception):
    """Не удалось отправить сообщение в очередь задач."""


class ProcessingError(Exception):
    """Ошибка обработки задачи."""


class PermanentProcessingError(ProcessingError):
    """Ошибка, которую нельзя устранить повторной попыткой."""


class TemporaryProcessingError(ProcessingError):
    """Временная ошибка, при которой возможна повторная попытка."""