import os
import re
from io import BytesIO
from ftplib import FTP, error_perm
from datetime import datetime
from pathlib import PurePosixPath
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Depends
from access import require_registered_user, validate_image_bytes, MAX_IMAGE_BYTES
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from supabase import create_client, Client

import uuid
import os

from pathlib import Path

from fastapi import UploadFile, File, HTTPException

# --------------------------------------------------
# 환경변수 로드
# --------------------------------------------------
load_dotenv()

FTP_HOST = os.getenv("FTP_HOST", "").strip()
FTP_PORT = int(os.getenv("FTP_PORT", "21"))
FTP_USER = os.getenv("FTP_USER", "").strip()
FTP_PASSWORD = os.getenv("FTP_PASSWORD", "").strip()
FTP_BASE_DIR = os.getenv("FTP_BASE_DIR", "").strip()
FTP_SAMPLE_DIR = os.getenv("FTP_SAMPLE_DIR", "Sample").strip()
BASE_URL = os.getenv("BASE_URL", "").strip().rstrip("/")
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "*").strip()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "").strip()

if not FTP_HOST or not FTP_USER or not FTP_PASSWORD or not BASE_URL:
    raise RuntimeError("필수 FTP 환경변수가 비어 있습니다.")

if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY or not SUPABASE_ANON_KEY:
    raise RuntimeError("필수 Supabase 환경변수가 비어 있습니다.")

if SUPABASE_ANON_KEY == SUPABASE_SERVICE_ROLE_KEY:
    raise RuntimeError("공개 API 키와 서비스 역할 키를 분리해야 합니다.")

require_upload_access = require_registered_user(SUPABASE_URL, SUPABASE_ANON_KEY)

supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

# --------------------------------------------------
# FastAPI 앱 생성
# --------------------------------------------------
app = FastAPI(
    title="Sample Image Upload API",
    description="Lovable 앱에서 업로드한 이미지를 FTP에 저장하고 Supabase에도 기록합니다.",
    version="2.1.0",
)

origins = ["*"] if ALLOWED_ORIGINS == "*" else [x.strip() for x in ALLOWED_ORIGINS.split(",") if x.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --------------------------------------------------
# 유틸 함수
# --------------------------------------------------
def sanitize_text(value: str, default: str = "NA") -> str:
    if value is None:
        return default

    value = str(value).strip()
    if not value:
        return default

    value = value.replace(" ", "_")
    value = re.sub(r"[^\w\-가-힣]", "", value, flags=re.UNICODE)
    return value if value else default


def get_extension(filename: Optional[str], content_type: Optional[str]) -> str:
    if filename and "." in filename:
        ext = filename.rsplit(".", 1)[-1].lower().strip()
        if ext in {"jpg", "jpeg", "png", "webp"}:
            return "jpg" if ext == "jpeg" else ext

    if content_type:
        content_type = content_type.lower().strip()
        mapping = {
            "image/jpeg": "jpg",
            "image/jpg": "jpg",
            "image/png": "png",
            "image/webp": "webp",
        }
        if content_type in mapping:
            return mapping[content_type]

    return "jpg"


def ensure_ftp_dir(ftp: FTP, path: str) -> None:
    original_dir = ftp.pwd()

    try:
        parts = [p for p in PurePosixPath(path).parts if p not in ("/", "")]
        ftp.cwd("/")

        current = ""
        for part in parts:
            current += f"/{part}"
            try:
                ftp.cwd(current)
            except error_perm:
                ftp.mkd(current)
                ftp.cwd(current)
    finally:
        ftp.cwd(original_dir)


def build_filename(china_code: str, color_code: str, ext: str) -> str:
    safe_china = sanitize_text(china_code, "NOCHINA")
    safe_color = sanitize_text(color_code, "NOCOLOR")
    now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{safe_china}_{safe_color}_{now_str}_{uuid.uuid4().hex}.{ext}"


def join_posix_path(*parts: str) -> str:
    cleaned = []
    for part in parts:
        if part is None:
            continue
        part = str(part).strip()
        if not part:
            continue
        cleaned.append(part.strip("/"))
    return "/" + "/".join(cleaned)


def upload_to_ftp(file_bytes: bytes, remote_path: str) -> None:
    ftp = FTP()
    ftp.connect(FTP_HOST, FTP_PORT, timeout=30)
    ftp.login(FTP_USER, FTP_PASSWORD)

    try:
        remote_dir = str(PurePosixPath(remote_path).parent)
        ensure_ftp_dir(ftp, remote_dir)

        bio = BytesIO(file_bytes)
        with bio:
            ftp.storbinary(f"STOR {remote_path}", bio)
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()


def insert_sample_entry(data: dict):
    return supabase.table("sample_entries").insert(data).execute()


def parse_checked_at(value: str) -> str:
    """
    checked_at 문자열을 ISO 형식으로 변환
    허용 예:
    - 빈값 -> 현재시간
    - 2026-04-02
    - 2026-04-02 15:58:25
    - 2026-04-02T15:58:25
    """
    if value is None:
        return datetime.now().isoformat()

    raw = str(value).strip()
    if not raw:
        return datetime.now().isoformat()

    # 1) ISO 형식 그대로 시도
    try:
        return datetime.fromisoformat(raw).isoformat()
    except ValueError:
        pass

    # 2) 자주 쓰는 형식들 시도
    patterns = [
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y%m%d",
        "%Y%m%d %H:%M",
        "%Y%m%d %H:%M:%S",
    ]

    for pattern in patterns:
        try:
            return datetime.strptime(raw, pattern).isoformat()
        except ValueError:
            continue

    raise HTTPException(
        status_code=400,
        detail="checked_at 형식이 올바르지 않습니다. 예: 2026-04-02 15:58:25 또는 비워두기"
    )


# --------------------------------------------------
# 라우트
# --------------------------------------------------
@app.get("/")
def root():
    return {"success": True, "message": "Sample Upload API is running."}


@app.get("/health")
def health():
    return {"success": True, "status": "ok"}


@app.post("/upload-image", dependencies=[Depends(require_upload_access)])
async def upload_image(
    file: UploadFile = File(...),
    china_code: str = Form(...),
    korea_code: str = Form(""),
    color_code: str = Form(...),
    color_name: str = Form(""),
    qty: int = Form(...),
    checked_at: str = Form(""),
    note: str = Form(""),
    status: str = Form("샘플입고"),
):
    if not file:
        raise HTTPException(status_code=400, detail="이미지 파일이 필요합니다.")

    if not china_code.strip():
        raise HTTPException(status_code=400, detail="china_code 값이 필요합니다.")

    if not color_code.strip():
        raise HTTPException(status_code=400, detail="color_code 값이 필요합니다.")

    if qty <= 0:
        raise HTTPException(status_code=400, detail="qty는 1 이상이어야 합니다.")

    allowed_status = {"샘플입고", "진행", "보류", "미진행", "등록대기"}
    if status not in allowed_status:
        raise HTTPException(status_code=400, detail="status 값이 올바르지 않습니다.")

    ext = get_extension(file.filename, file.content_type)
    if ext not in {"jpg", "png", "webp"}:
        raise HTTPException(status_code=400, detail="지원하지 않는 이미지 형식입니다. jpg, png, webp만 허용합니다.")

    try:
        file_bytes = await file.read(MAX_IMAGE_BYTES + 1)
    except Exception as e:
        raise HTTPException(status_code=500, detail="파일 읽기 실패") from None

    validate_image_bytes(file_bytes, ext)

    checked_at_value = parse_checked_at(checked_at)
    date_folder = datetime.now().strftime("%y%m%d")
    filename = build_filename(china_code, color_code, ext)

    remote_path = join_posix_path(FTP_BASE_DIR, FTP_SAMPLE_DIR, date_folder, filename)
    image_url = f"{BASE_URL}/{FTP_SAMPLE_DIR}/{date_folder}/{filename}"

    try:
        upload_to_ftp(file_bytes, remote_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail="FTP 업로드 실패") from None

    insert_data = {
        "china_code": china_code.strip(),
        "korea_code": korea_code.strip() if korea_code else None,
        "color_code": color_code.strip(),
        "color_name": color_name.strip() if color_name else None,
        "qty": qty,
        "checked_at": checked_at_value,
        "note": note.strip() if note else None,
        "status": status,
        "image_url": image_url,
        "image_filename": filename,
        "image_date_folder": date_folder,
        "updated_at": datetime.now().isoformat(),
    }

    try:
        db_result = insert_sample_entry(insert_data)
    except Exception as e:
        raise HTTPException(status_code=500, detail="Supabase 저장 실패") from None

    return JSONResponse({
        "success": True,
        "message": "이미지 업로드 및 DB 저장 완료",
        "image_url": image_url,
        "image_filename": filename,
        "image_date_folder": date_folder,
        "remote_path": remote_path,
        "db_result": db_result.data
    })

@app.post("/upload-only", dependencies=[Depends(require_upload_access)])
async def upload_only(
    file: UploadFile = File(...),
    china_code: str = Form("NOCHINA"),
    color_code: str = Form("NOCOLOR"),
):
    if not file:
        raise HTTPException(status_code=400, detail="이미지 파일이 필요합니다.")

    ext = get_extension(file.filename, file.content_type)

    if ext not in {"jpg", "png", "webp"}:
        raise HTTPException(
            status_code=400,
            detail="지원하지 않는 이미지 형식입니다. jpg, png, webp만 허용합니다.",
        )

    try:
        file_bytes = await file.read(MAX_IMAGE_BYTES + 1)
    except Exception as e:
        raise HTTPException(status_code=500, detail="파일 읽기 실패") from None

    validate_image_bytes(file_bytes, ext)

    date_folder = datetime.now().strftime("%y%m%d")
    filename = build_filename(china_code, color_code, ext)
    remote_path = join_posix_path(FTP_BASE_DIR, FTP_SAMPLE_DIR, date_folder, filename)
    image_url = f"{BASE_URL}/{FTP_SAMPLE_DIR}/{date_folder}/{filename}"

    try:
        upload_to_ftp(file_bytes, remote_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail="FTP 업로드 실패") from None

    return JSONResponse({
        "success": True,
        "message": "이미지 업로드 완료",
        "image_url": image_url,
        "url": image_url,
        "image_filename": filename,
        "image_date_folder": date_folder,
        "remote_path": remote_path,
    })