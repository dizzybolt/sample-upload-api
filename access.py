"""Server-only authorization and bounded image validation for OMA uploads."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi import Depends

bearer = HTTPBearer(auto_error=False)
MAX_IMAGE_BYTES = 8 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


urlopen = build_opener(NoRedirect()).open


def check_registered_access(supabase_url: str, publishable_key: str, token: str) -> None:
    # PostgREST verifies the user JWT before executing the narrowly scoped RPC.
    # Never use the server's service key for this user authorization check.
    target = urlsplit(supabase_url)
    if target.scheme != "https" or not target.hostname or target.username or target.password or target.query or target.fragment:
        raise HTTPException(503, "인증 서비스 설정을 확인하세요.")
    req = Request(
        supabase_url.rstrip("/") + "/rest/v1/rpc/claim_registered_user",
        data=b"{}",
        headers={
            "apikey": publishable_key,
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=10) as response:
            state = json.loads(response.read(1024))
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise HTTPException(401, "로그인이 필요합니다.") from None
        raise HTTPException(503, "인증 서비스를 사용할 수 없습니다.") from None
    except (URLError, TimeoutError, ValueError, OSError):
        raise HTTPException(503, "인증 서비스를 사용할 수 없습니다.") from None
    if state != "ready":
        raise HTTPException(403, "등록된 활성 사용자만 업로드할 수 있습니다.")


def require_registered_user(supabase_url: str, publishable_key: str):
    def require(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if not credentials or not credentials.credentials:
            raise HTTPException(401, "로그인이 필요합니다.")
        check_registered_access(supabase_url, publishable_key, credentials.credentials)
    return require


def validate_image_bytes(data: bytes, extension: str) -> None:
    if not data:
        raise HTTPException(400, "업로드된 파일이 비어 있습니다.")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "이미지 용량은 8MB 이하로 제한됩니다.")
    valid = (
        (extension == "jpg" and data.startswith(b"\xff\xd8\xff"))
        or (extension == "png" and data.startswith(b"\x89PNG\r\n\x1a\n"))
        or (extension == "webp" and len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP")
    )
    if not valid:
        raise HTTPException(400, "이미지 형식과 파일 내용이 일치하지 않습니다.")
