# unifi_mcp/media.py
# Images and uploads for the Protect tools: a camera snapshot comes back as MCP image content the AI can look at,
# and a device asset (a chime sound, a doorbell image) goes up as multipart form data.

import base64, binascii
from typing import Any, Dict, Tuple

from mcp.server.fastmcp import Image

from unifi_mcp.client import UniFiHTTPError

MAX_UPLOAD = 10 * 1024 * 1024  # the cloud connector's request limit


def image(result: Tuple[bytes, str]) -> Image:
    data, content_type = result
    if not content_type.startswith("image/"):
        raise UniFiHTTPError(f"Expected an image, got {content_type or 'no content type'}: {data[:300]!r}")
    return Image(data=data, format=content_type.split("/", 1)[1].split(";")[0].strip() or "jpeg")


def upload(file_base64: str, file_name: str, mime_type: str) -> Dict[str, Any]:
    try:
        data = base64.b64decode(file_base64, validate=True)
    except (binascii.Error, ValueError):
        raise UniFiHTTPError("file_base64 isn't valid base64.") from None
    if not data:
        raise UniFiHTTPError("file_base64 is empty.")
    if len(data) > MAX_UPLOAD:
        raise UniFiHTTPError(f"The file is {len(data):,} bytes; the cloud connector takes at most {MAX_UPLOAD:,}.")
    if "/" in file_name or "\\" in file_name or not file_name.strip():
        raise UniFiHTTPError("file_name must be a plain file name, like chime.mp3.")
    return {"name": file_name, "data": data, "mime": mime_type}
