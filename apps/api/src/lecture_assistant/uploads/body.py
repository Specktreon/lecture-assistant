"""Reading a raw request body with a size limit."""

from fastapi import Request

from lecture_assistant.core.errors import AppError


class TooLargeError(AppError):
    status = 413
    code = "too-large"
    title = "The file is too large"


async def read_limited(request: Request, limit: int) -> bytes:
    """The whole body, refusing anything over `limit` bytes before reading it all."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise TooLargeError()
    body = bytearray()
    async for block in request.stream():
        body.extend(block)
        if len(body) > limit:
            raise TooLargeError()
    return bytes(body)
