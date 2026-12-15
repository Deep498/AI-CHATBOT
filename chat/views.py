
import base64
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import wraps
import io
import json
import logging
import mimetypes
import os
import re
import secrets
import uuid
import zipfile
import xml.etree.ElementTree as ET

from django.views.decorators.cache import never_cache

from pypdf import PdfReader
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.contrib.auth.hashers import check_password, make_password
from django.http import FileResponse
from django.db.models import Count, F, Prefetch, Q
from django.shortcuts import get_object_or_404, render, redirect
from django.contrib.auth import login, logout
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.contrib import messages
from django.http import JsonResponse, StreamingHttpResponse
from django.urls import reverse

from .forms import (
    AdminUserEditForm,
    ProfileUpdateForm,
    RegisterForm,
    StatusAwareAuthenticationForm,
)
from .models import AccountLifecycle, Conversation, Message, MessageAttachment, PasswordResetOTP
from .ai_service import AIServiceError, get_ai_response


# Public Landing Page
@never_cache
def landing_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return render(request, "landing.html")


# User Registration
@never_cache
def register_view(request):

    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":

        form = RegisterForm(request.POST)

        if form.is_valid():

            form.save()

            messages.success(
                request,
                "Registration successful! Please login."
            )

            return redirect("login")

    else:
        form = RegisterForm()

    return render(
        request,
        "register.html",
        {"form": form}
    )


# User Login
@never_cache
def login_view(request):

    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":

        form = StatusAwareAuthenticationForm(
            request,
            data=request.POST
        )

        if form.is_valid():

            login(request, form.get_user())

            return redirect("dashboard")

    else:
        form = StatusAwareAuthenticationForm()

    return render(
        request,
        "login.html",
        {"form": form}
    )


def _mask_email(email):
    local, separator, domain = email.partition("@")
    if not separator:
        return "Hidden"
    domain_name, dot, suffix = domain.rpartition(".")
    masked_local = local[:1] + "***" + (local[-1:] if len(local) > 2 else "")
    masked_domain = domain_name[:1] + "***" if domain_name else "***"
    return f"{masked_local}@{masked_domain}{dot}{suffix}"


def _password_reset_user(request):
    user = get_user_model().objects.filter(
        id=request.session.get("password_reset_user_id"),
        is_active=True,
    ).first()
    if user and AccountLifecycle.objects.filter(
        user=user,
        status=AccountLifecycle.Status.DELETED,
    ).exists():
        return None
    return user


def _password_reset_context(request, step):
    user = _password_reset_user(request)
    return {
        "step": step,
        "masked_email": _mask_email(user.email) if user else "",
    }


@never_cache
def forgot_password(request):
    if request.method != "POST":
        return render(request, "forgot_password.html", {"step": "identify"})

    action = request.POST.get("action", "identify")
    if action != "send":
        identifier = request.POST.get("identifier", "").strip()
        if not identifier:
            messages.info(request, "Enter your username or email to find your account.")
            return render(request, "forgot_password.html", {"step": "identify"})

        User = get_user_model()
        user = User.objects.filter(username__iexact=identifier).first()
        if user is None:
            user = User.objects.filter(email__iexact=identifier).first()
        if not user or not user.is_active or AccountLifecycle.objects.filter(
            user=user,
            status=AccountLifecycle.Status.DELETED,
        ).exists():
            messages.error(request, "We couldn't verify that account. Check the username or email and try again.")
            return render(
                request,
                "forgot_password.html",
                {"step": "identify", "identifier": identifier},
            )

        for key in (
            "password_reset_user_id",
            "password_reset_otp_id",
            "password_reset_verified_at",
        ):
            request.session.pop(key, None)
        request.session["password_reset_user_id"] = user.pk
        request.session.set_expiry(15 * 60)
        return render(
            request,
            "forgot_password.html",
            {"step": "confirm_email", "masked_email": _mask_email(user.email)},
        )

    user = _password_reset_user(request)
    if not user:
        messages.error(request, "Identify your account before requesting a verification code.")
        return render(request, "forgot_password.html", {"step": "identify"})

    now = timezone.now()
    recent = PasswordResetOTP.objects.filter(
        user=user,
        created_at__gte=now - timedelta(seconds=60),
    ).exists()
    recent_count = PasswordResetOTP.objects.filter(
        user=user,
        created_at__gte=now - timedelta(minutes=15),
    ).count()
    if recent:
        messages.error(request, "Please wait a minute before requesting another verification code.")
        return render(request, "forgot_password.html", _password_reset_context(request, "confirm_email"))
    if recent_count >= 3:
        messages.error(request, "Too many verification codes were requested. Please try again later.")
        return render(request, "forgot_password.html", _password_reset_context(request, "confirm_email"))
    if not settings.EMAIL_HOST_PASSWORD:
        messages.error(request, "Password recovery email is not configured. Please contact the administrator.")
        return render(request, "forgot_password.html", _password_reset_context(request, "confirm_email"))

    code = f"{secrets.randbelow(1_000_000):06d}"
    PasswordResetOTP.objects.filter(
        user=user,
        consumed_at__isnull=True,
    ).update(consumed_at=now)
    otp = PasswordResetOTP.objects.create(
        user=user,
        code_hash=make_password(code),
        expires_at=now + timedelta(minutes=10),
    )
    try:
        send_mail(
            "Your AI Chatbot password reset code",
            (
                f"Your verification code is {code}. "
                "It expires in 10 minutes. If you did not request this, "
                "you can ignore this email."
            ),
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=False,
        )
    except Exception:
        logging.getLogger(__name__).exception("Password reset email delivery failed")
        otp.delete()
        messages.error(request, "We could not send the verification email. Please try again later.")
        return render(request, "forgot_password.html", _password_reset_context(request, "confirm_email"))

    request.session["password_reset_otp_id"] = otp.pk
    messages.success(request, "A verification code has been sent to your registered email address.")
    return redirect("verify_password_reset")


@never_cache
def verify_password_reset(request):
    user = _password_reset_user(request)
    otp_id = request.session.get("password_reset_otp_id")
    if not user:
        messages.error(request, "Identify your account before verifying a code.")
        return redirect("forgot_password")
    if request.method == "POST":
        otp = PasswordResetOTP.objects.filter(
            id=otp_id,
            user=user,
            consumed_at__isnull=True,
        ).first()
        now = timezone.now()
        code = request.POST.get("code", "").strip()
        if not otp or otp.expires_at <= now or otp.attempts >= 5:
            messages.error(request, "This verification code has expired. Request a new one.")
        else:
            otp.attempts += 1
            otp.save(update_fields=["attempts"])
            if len(code) == 6 and code.isdigit() and check_password(code, otp.code_hash):
                otp.consumed_at = now
                otp.save(update_fields=["consumed_at"])
                request.session["password_reset_verified_at"] = now.isoformat()
                messages.success(request, "Email verified. You can now set a new password.")
                return redirect("reset_password")
            messages.error(request, "The verification code is incorrect.")
    return render(request, "forgot_password.html", _password_reset_context(request, "otp"))


@never_cache
@require_POST
def resend_password_reset(request):
    user = _password_reset_user(request)
    now = timezone.now()
    if user:
        recent = PasswordResetOTP.objects.filter(
            user=user,
            created_at__gte=now - timedelta(seconds=60),
        ).exists()
        recent_count = PasswordResetOTP.objects.filter(
            user=user,
            created_at__gte=now - timedelta(minutes=15),
        ).count()
        if recent:
            messages.error(request, "Please wait a minute before requesting another code.")
        elif recent_count >= 3:
            messages.error(request, "Too many codes were requested. Please try again later.")
        elif settings.EMAIL_HOST_PASSWORD:
            code = f"{secrets.randbelow(1_000_000):06d}"
            PasswordResetOTP.objects.filter(
                user=user,
                consumed_at__isnull=True,
            ).update(consumed_at=now)
            otp = PasswordResetOTP.objects.create(
                user=user,
                code_hash=make_password(code),
                expires_at=now + timedelta(minutes=10),
            )
            try:
                send_mail(
                    "Your AI Chatbot password reset code",
                    f"Your verification code is {code}. It expires in 10 minutes.",
                    settings.DEFAULT_FROM_EMAIL,
                    [user.email],
                    fail_silently=False,
                )
                request.session["password_reset_otp_id"] = otp.pk
                request.session.pop("password_reset_verified_at", None)
                messages.success(request, "A new verification code has been sent.")
            except Exception:
                logging.getLogger(__name__).exception(
                    "Password reset email delivery failed"
                )
                otp.delete()
                messages.error(request, "We could not send a new code. Please try again later.")
        else:
            messages.error(
                request,
                "Password recovery email is not configured. Please contact the administrator.",
            )
    else:
        messages.success(
            request,
            "If an active account uses that email, a verification code has been sent.",
        )
    return redirect("verify_password_reset")


@never_cache
def reset_password(request):
    verified_at = request.session.get("password_reset_verified_at")
    try:
        verified_time = datetime.fromisoformat(verified_at) if verified_at else None
    except ValueError:
        verified_time = None
    user = _password_reset_user(request)
    is_verified = bool(
        user
        and verified_time
        and timezone.now() - verified_time <= timedelta(minutes=10)
        and not AccountLifecycle.objects.filter(
            user=user,
            status=AccountLifecycle.Status.DELETED,
        ).exists()
    )
    if not is_verified:
        messages.error(request, "Verify your email address before resetting your password.")
        return redirect("forgot_password")

    form = SetPasswordForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        PasswordResetOTP.objects.filter(user=user, consumed_at__isnull=True).update(
            consumed_at=timezone.now()
        )
        for key in (
            "password_reset_user_id",
            "password_reset_otp_id",
            "password_reset_verified_at",
        ):
            request.session.pop(key, None)
        messages.success(request, "Your password has been updated. Please sign in.")
        return redirect("login")
    return render(request, "forgot_password.html", {"step": "password", "form": form})


def csrf_failure(request, reason=""):
    return render(request, "csrf_failure.html", status=403)


@never_cache
@login_required(login_url="login")
def dashboard_view(request):

    if request.user.is_superuser:
        return redirect("admin_dashboard")

    query = request.GET.get("q", "").strip()
    conversations = Conversation.objects.filter(user=request.user)
    if query:
        conversations = conversations.filter(
            Q(title__icontains=query) | Q(messages__content__icontains=query)
        ).distinct()
    conversations = Paginator(conversations, 50).get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "dashboard.html",
        {
            "conversations": conversations,
            "history_query": query,
            "vercel_uploads": bool(os.getenv("VERCEL_URL")),
        }
    )


# Logout
@never_cache
@require_POST
@login_required(login_url="login")
def logout_view(request):

    logout(request)

    return redirect("login")


ALLOWED_IMAGE_TYPES = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
    "image/gif": b"GIF8",
    "image/webp": b"RIFF",
}
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
ALLOWED_DOCUMENT_EXTENSIONS = {"doc", "docx", "txt", "csv"}
ALLOWED_AUDIO_EXTENSIONS = {"mp3", "wav", "m4a", "ogg", "webm"}
ALLOWED_CODE_EXTENSIONS = {
    "py", "js", "jsx", "ts", "tsx", "java", "c", "h", "cpp", "hpp",
    "cs", "go", "rs", "php", "rb", "swift", "kt", "dart", "sql", "sh",
    "bash", "html", "css", "scss", "json", "jsonl", "yaml", "yml", "toml",
    "xml", "md", "markdown", "r", "ps1", "bat", "vue", "svelte", "ipynb",
    "ini", "cfg", "conf", "log",
}
ALLOWED_TEXT_EXTENSIONS = {"txt", "csv"} | ALLOWED_CODE_EXTENSIONS
ALLOWED_ATTACHMENT_EXTENSIONS = (
    {"png", "jpg", "jpeg", "gif", "webp", "pdf"}
    | ALLOWED_DOCUMENT_EXTENSIONS
    | ALLOWED_CODE_EXTENSIONS
    | ALLOWED_AUDIO_EXTENSIONS
)
MAX_DOCUMENT_TEXT_LENGTH = 15000
MAX_DOCUMENT_XML_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class ProcessedAttachment:
    text_content: str = ""
    image_data_url: str = ""
    audio_data: bytes = b""
    audio_format: str = ""
    name: str = ""
    attachment_type: str = ""


def _process_uploaded_file(uploaded_file):
    """Validate an attachment and extract prompt content where supported."""
    if not uploaded_file:
        return ProcessedAttachment()

    content_type = (uploaded_file.content_type or "").lower()
    filename = uploaded_file.name or "attachment"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if uploaded_file.size > MAX_ATTACHMENT_BYTES:
        raise ValueError("Attachments must be 20 MB or smaller.")

    if content_type == "application/pdf" or ext == "pdf":
        if uploaded_file.size > MAX_PDF_BYTES:
            raise ValueError("PDF file must be 10 MB or smaller.")
        raw = uploaded_file.read()
        if not raw.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF file.")
        try:
            reader = PdfReader(io.BytesIO(raw))
            pages_text = [
                (page.extract_text() or "").strip()
                for page in reader.pages[:30]
            ]
            extracted = "\n\n".join(p for p in pages_text if p).strip()
        except Exception as exc:
            raise ValueError("Could not read PDF content.") from exc
        uploaded_file.seek(0)
        return ProcessedAttachment(
            text_content=extracted[:MAX_DOCUMENT_TEXT_LENGTH],
            name=filename[:255],
            attachment_type="pdf",
        )

    if content_type in ALLOWED_IMAGE_TYPES or ext in {"png", "jpg", "jpeg", "gif", "webp"}:
        if uploaded_file.size > MAX_IMAGE_BYTES:
            raise ValueError("Image file must be 5 MB or smaller.")
        raw = uploaded_file.read()
        detected_mime = next(
            (
                mime
                for mime, signature in ALLOWED_IMAGE_TYPES.items()
                if raw.startswith(signature)
                and (mime != "image/webp" or raw[8:12] == b"WEBP")
            ),
            None,
        )
        if not detected_mime:
            raise ValueError("Invalid image file format.")
        b64 = base64.b64encode(raw).decode("ascii")
        uploaded_file.seek(0)
        return ProcessedAttachment(
            image_data_url=f"data:{detected_mime};base64,{b64}",
            name=filename[:255],
            attachment_type="image",
        )

    if ext in ALLOWED_AUDIO_EXTENSIONS:
        if uploaded_file.size > MAX_ATTACHMENT_BYTES:
            raise ValueError("Audio files must be 20 MB or smaller.")
        raw = uploaded_file.read(16)
        valid_audio = (
            (ext == "wav" and raw.startswith(b"RIFF") and raw[8:12] == b"WAVE")
            or (ext == "ogg" and raw.startswith(b"OggS"))
            or (ext == "webm" and raw.startswith(b"\x1aE\xdf\xa3"))
            or (ext == "mp3" and (raw.startswith(b"ID3") or raw[:1] == b"\xff"))
            or (ext == "m4a" and raw[4:8] == b"ftyp")
        )
        if not valid_audio:
            raise ValueError("Invalid audio file.")
        uploaded_file.seek(0)
        audio_data = uploaded_file.read()
        uploaded_file.seek(0)
        return ProcessedAttachment(
            audio_data=audio_data,
            audio_format=ext,
            name=filename[:255],
            attachment_type="audio",
        )

    if ext in ALLOWED_DOCUMENT_EXTENSIONS or ext in ALLOWED_CODE_EXTENSIONS:
        if ext == "doc":
            raise ValueError(
                "Legacy .doc files cannot be analyzed. Save the document as .docx or PDF and try again."
            )
        if ext in ALLOWED_TEXT_EXTENSIONS:
            raw = uploaded_file.read(1024 * 1024 + 1)
            truncated = len(raw) > 1024 * 1024
            text_content = raw[:1024 * 1024].decode("utf-8-sig", errors="replace")
            if truncated:
                text_content += "\n[Document preview truncated.]"
        else:
            try:
                uploaded_file.seek(0)
                with zipfile.ZipFile(uploaded_file) as archive:
                    document = archive.getinfo("word/document.xml")
                    if document.file_size > MAX_DOCUMENT_XML_BYTES:
                        raise ValueError("The DOCX document is too large to analyze.")
                    root = ET.fromstring(archive.read(document))
                text_tag = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
                text_content = "\n".join(
                    element.text
                    for element in root.iter(text_tag)
                    if element.text
                )
            except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
                raise ValueError("Could not read the DOCX document.") from exc
            finally:
                uploaded_file.seek(0)
        return ProcessedAttachment(
            text_content=text_content[:MAX_DOCUMENT_TEXT_LENGTH],
            name=filename[:255],
            attachment_type="document",
        )

    raise ValueError(
        "Supported attachments are images, PDF, DOCX, TXT, CSV, common code/text files, MP3, WAV, M4A, OGG, and WEBM."
    )


def _is_generated_attachment_prompt(message):
    expected_prompts = {
        "pdf": f"Please summarize and analyze the attached PDF ({message.attachment_name}).",
        "image": f"Please describe and analyze the attached image ({message.attachment_name}).",
        "audio": f"Please review the attached audio file ({message.attachment_name}).",
        "document": f"Please review the attached document file ({message.attachment_name}).",
    }
    return message.content == expected_prompts.get(message.attachment_type)


def _display_message_content(message):
    return "" if _is_generated_attachment_prompt(message) else message.content


def _attachment_analysis_prompt(attachments):
    descriptions = []
    for attachment in attachments:
        extension = attachment.name.rsplit(".", 1)[-1].lower()
        if attachment.attachment_type == "image":
            kind = "image"
        elif attachment.attachment_type == "audio":
            kind = "audio"
        elif attachment.attachment_type == "pdf":
            kind = "PDF"
        elif extension in ALLOWED_CODE_EXTENSIONS:
            kind = "code file"
        else:
            kind = "document"
        descriptions.append(f"- {attachment.name} ({kind})")

    return (
        "Analyze every attached file and provide a detailed explanation based on "
        "its actual contents. Do not ask the user to provide a question. Describe "
        "visible image details and readable text, summarize documents and PDFs, "
        "explain code purpose, structure, and important logic without claiming "
        "you executed it, and summarize audio speech or sounds when clear. "
        "For multiple files, cover each file and explain useful relationships "
        "between them. Clearly identify anything unreadable or uncertain, and "
        "do not invent details. Return a substantive analysis, not an empty response."
        "\n\nAttachments:\n"
        + "\n".join(descriptions)
    )


@never_cache
@require_POST
def create_attachment_upload_urls(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Please login first."}, status=401)

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid upload request."}, status=400)

    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, list) or not 1 <= len(files) <= 5:
        return JsonResponse(
            {"error": "Select between 1 and 5 files to upload."},
            status=400,
        )

    uploads = []
    for file_info in files:
        if not isinstance(file_info, dict):
            return JsonResponse({"error": "Invalid upload details."}, status=400)

        name = os.path.basename(
            str(file_info.get("name", "")).replace("\\", "/")
        )[:255]
        extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        try:
            size = int(file_info.get("size", -1))
        except (TypeError, ValueError):
            size = -1

        if extension not in ALLOWED_ATTACHMENT_EXTENSIONS or not name or size <= 0:
            return JsonResponse(
                {"error": f"{name or 'File'} is not a supported upload."},
                status=400,
            )
        if extension == "doc":
            return JsonResponse(
                {
                    "error": (
                        "Legacy .doc files cannot be analyzed. "
                        "Save the document as .docx or PDF and try again."
                    )
                },
                status=400,
            )
        if size > MAX_ATTACHMENT_BYTES:
            return JsonResponse(
                {"error": "Attachments must be 20 MB or smaller."},
                status=400,
            )
        if extension == "pdf" and size > MAX_PDF_BYTES:
            return JsonResponse(
                {"error": "PDF file must be 10 MB or smaller."},
                status=400,
            )
        if extension in {"png", "jpg", "jpeg", "gif", "webp"} and size > MAX_IMAGE_BYTES:
            return JsonResponse(
                {"error": "Image file must be 5 MB or smaller."},
                status=400,
            )

        path = (
            f"chat_attachments/pending/{request.user.pk}/"
            f"{uuid.uuid4().hex}.{extension}"
        )
        try:
            signed_upload = default_storage.create_signed_upload_url(path)
        except OSError:
            logging.getLogger(__name__).exception(
                "Could not create a signed attachment upload URL"
            )
            return JsonResponse(
                {"error": "File storage is temporarily unavailable. Please try again."},
                status=503,
            )

        uploads.append({
            "path": path,
            "signed_url": signed_upload["signed_url"],
            "name": name,
        })

    return JsonResponse({"uploads": uploads})


# Send Message
@never_cache
@require_POST
def send_message(request):

    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Please login first."},
            status=401
        )

    try:
        is_multipart = (request.content_type or "").startswith("multipart/form-data")
        direct_paths = []
        if is_multipart:
            message = request.POST.get("message", "")
            raw_conv_id = request.POST.get("conversation_id")
            conversation_id = int(raw_conv_id) if raw_conv_id and raw_conv_id.isdigit() else None
            is_voice = request.POST.get("is_voice", "").lower() == "true"
            uploaded_files = request.FILES.getlist("attachments")
            if not uploaded_files and "attachment" in request.FILES:
                uploaded_files = [request.FILES["attachment"]]
        else:
            data = json.loads(request.body)
            if not isinstance(data, dict):
                return JsonResponse({"error": "Invalid request."}, status=400)
            message = data.get("message", "")
            conversation_id = data.get("conversation_id")
            is_voice = bool(data.get("is_voice", False))
            direct_uploads = data.get("attachments", [])
            if not isinstance(direct_uploads, list) or len(direct_uploads) > 5:
                return JsonResponse(
                    {"error": "You can upload up to 5 files per message."},
                    status=400,
                )
            uploaded_files = []
            for item in direct_uploads:
                if not isinstance(item, dict):
                    return JsonResponse(
                        {"error": "Invalid attachment details."},
                        status=400,
                    )
                path = item.get("path", "")
                name = os.path.basename(
                    str(item.get("name", "")).replace("\\", "/")
                )[:255]
                extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                expected_path = (
                    rf"chat_attachments/pending/{request.user.pk}/"
                    rf"[0-9a-f]{{32}}\.{re.escape(extension)}"
                )
                if (
                    not name
                    or extension not in ALLOWED_ATTACHMENT_EXTENSIONS
                    or not isinstance(path, str)
                    or not re.fullmatch(expected_path, path)
                ):
                    return JsonResponse(
                        {"error": "Invalid attachment. Please upload it again."},
                        status=400,
                    )
                if (
                    Message.objects.filter(attachment=path).exists()
                    or MessageAttachment.objects.filter(attachment=path).exists()
                ):
                    return JsonResponse(
                        {"error": "This attachment has already been sent."},
                        status=400,
                    )
                try:
                    with default_storage.open(path, "rb") as stored_file:
                        raw = stored_file.read(MAX_ATTACHMENT_BYTES + 1)
                except OSError:
                    logging.getLogger(__name__).exception(
                        "Could not read a signed attachment upload"
                    )
                    return JsonResponse(
                        {"error": "An uploaded file could not be read. Please upload it again."},
                        status=400,
                    )
                if len(raw) > MAX_ATTACHMENT_BYTES:
                    return JsonResponse(
                        {"error": "Attachments must be 20 MB or smaller."},
                        status=400,
                    )
                direct_paths.append(path)
                uploaded_files.append(
                    SimpleUploadedFile(
                        name,
                        raw,
                        content_type=(
                            mimetypes.guess_type(name)[0]
                            or "application/octet-stream"
                        ),
                    )
                )

        if not isinstance(message, str):
            return JsonResponse({"error": "Invalid message."}, status=400)

        message = message.strip()

        if len(uploaded_files) > 5:
            return JsonResponse(
                {"error": "You can upload up to 5 files per message."},
                status=400,
            )

        processed_attachments = []
        try:
            for f in uploaded_files:
                processed_attachments.append(_process_uploaded_file(f))
        except ValueError as err:
            return JsonResponse({"error": str(err)}, status=400)

        primary_attachment = processed_attachments[0] if processed_attachments else ProcessedAttachment()

        if not message and not processed_attachments:
            return JsonResponse({"error": "Invalid message length."}, status=400)
        if len(message) > 8000:
            return JsonResponse({"error": "Invalid message length."}, status=400)

        for att in processed_attachments:
            if att.attachment_type in {"pdf", "document"} and not att.text_content:
                return JsonResponse(
                    {"error": f"No readable text was found in {att.name}. Try a text-based PDF or document."},
                    status=400,
                )

        # Existing Conversation
        if conversation_id is not None:

            if (
                type(conversation_id) is not int
                or conversation_id <= 0
                or conversation_id > 9223372036854775807
            ):
                return JsonResponse(
                    {"error": "Invalid conversation ID."},
                    status=400
                )

            conversation = Conversation.objects.filter(
                id=conversation_id,
                user=request.user
            ).first()

            if not conversation:
                return JsonResponse(
                    {"error": "Conversation not found."},
                    status=404
                )

        # Create New Conversation
        else:

            conversation = Conversation.objects.create(
                user=request.user,
                title=(message or primary_attachment.name or "Attachment review")[:60]
            )

        # Get Previous Messages
        previous_messages = list(
            Message.objects.filter(
                conversation=conversation
            ).order_by("-created_at", "-id")[:10]
        )

        history = []
        for item in reversed(previous_messages):
            content = _display_message_content(item)
            if content.strip():
                history.append({"role": item.role, "content": content})

        # Save User Message
        first_uploaded = uploaded_files[0] if uploaded_files else None
        user_message = Message.objects.create(
            conversation=conversation,
            role="user",
            content=message,
            attachment_name=primary_attachment.name,
            attachment_type=primary_attachment.attachment_type,
            attachment=(
                direct_paths[0]
                if direct_paths and primary_attachment.attachment_type
                else first_uploaded if primary_attachment.attachment_type else None
            ),
            is_voice=is_voice,
        )

        for idx, (f, att) in enumerate(zip(uploaded_files, processed_attachments)):
            if direct_paths and idx == 0:
                continue
            if att.attachment_type:
                f.seek(0)
                MessageAttachment.objects.create(
                    message=user_message,
                    attachment_name=att.name,
                    attachment_type=att.attachment_type,
                    attachment=f,
                )

        conversation.save(
            update_fields=["updated_at"]
        )

        ai_prompt = (
            _attachment_analysis_prompt(processed_attachments)
            if not message and processed_attachments
            else message
        )
        if message and processed_attachments:
            ai_prompt = (
                f"{message}\n\nAnalyze every attached file that is relevant to "
                "this request. Base your answer on the files' actual contents, "
                "and explain any important observations."
            )

        text_sections = []
        image_urls = []
        audio_payloads = []
        for att in processed_attachments:
            if att.text_content:
                extension = att.name.rsplit(".", 1)[-1].lower()
                if att.attachment_type == "pdf":
                    label = "PDF"
                elif extension in ALLOWED_CODE_EXTENSIONS:
                    label = "code file"
                else:
                    label = "document"
                text_sections.append(
                    f"--- Attached {label} ({att.name}) Content ---\n{att.text_content}"
                )
            if att.image_data_url:
                image_urls.append(att.image_data_url)
            if att.audio_data:
                audio_payloads.append({
                    "data": att.audio_data,
                    "format": att.audio_format,
                })

        if text_sections:
            ai_prompt = f"{ai_prompt}\n\n" + "\n\n".join(text_sections)
        if len(processed_attachments) > 1:
            ai_prompt += "\n\nAttached files: " + ", ".join(
                attachment.name for attachment in processed_attachments
            )

        ai_response_options = {
            "image_data_url": image_urls[0] if image_urls else None,
            "image_data_urls": image_urls or None,
            "audio_data": audio_payloads[0]["data"] if len(audio_payloads) == 1 else None,
            "audio_format": audio_payloads[0]["format"] if len(audio_payloads) == 1 else None,
            "audio_data_list": audio_payloads if len(audio_payloads) > 1 else None,
            "attachment_present": bool(processed_attachments),
        }

        # Stream AI Response
        def generate():

            full_response = ""

            try:

                for chunk in get_ai_response(ai_prompt, history, **ai_response_options):

                    full_response += chunk

                    yield chunk

                empty_response = not full_response.strip()
                if empty_response and processed_attachments:
                    full_response = ""
                    retry_prompt = (
                        f"{ai_prompt}\n\nYour previous attempt returned no visible "
                        "answer. Analyze the provided files again and return a "
                        "detailed, grounded explanation of their actual contents."
                    )
                    for chunk in get_ai_response(
                        retry_prompt,
                        history,
                        **ai_response_options,
                    ):
                        full_response += chunk
                        yield chunk
                    empty_response = not full_response.strip()

                if empty_response:
                    full_response = (
                        "I couldn't generate an explanation from the attached files "
                        "after retrying. Please try again."
                        if processed_attachments
                        else "The AI returned an empty response. Please try again."
                    )

                # Save AI Response
                Message.objects.create(
                    conversation=conversation,
                    role="assistant",
                    content=full_response,
                    is_voice=is_voice,
                )

                conversation.save(
                    update_fields=["updated_at"]
                )

                if empty_response:
                    yield full_response

            except AIServiceError as exc:
                logging.getLogger(__name__).exception(
                    "AI response failed (model=%s, status_code=%s)",
                    exc.model,
                    exc.status_code,
                )
                yield f"\n{exc.user_message}"
            except Exception:
                logging.getLogger(__name__).exception("Unexpected AI response failure")
                yield "\nThe AI service encountered an unexpected error. Please try again."

        response = StreamingHttpResponse(
            generate(),
            content_type="text/plain; charset=utf-8"
        )

        response["X-Conversation-ID"] = str(
            conversation.id
        )
        response["X-User-Message-ID"] = str(user_message.id)

        response["Cache-Control"] = "no-cache, no-transform"
        response["X-Accel-Buffering"] = "no"

        return response

    except (json.JSONDecodeError, UnicodeDecodeError):

        return JsonResponse(
            {"error": "Invalid JSON data."},
            status=400
        )


# Load Previous Conversation
@never_cache
@login_required(login_url="login")
def load_conversation(request, conversation_id):

    conversation = Conversation.objects.filter(
        id=conversation_id,
        user=request.user
    ).first()

    if not conversation:
        return JsonResponse(
            {"error": "Conversation not found."},
            status=404
        )

    chat_messages = []
    message_fields = (
        "id",
        "role",
        "content",
        "attachment_name",
        "attachment_type",
        "is_voice",
        "created_at",
        "attachment",
    )
    for message in conversation.messages.prefetch_related("attachments").only(*message_fields):
        attachment_available, attachment_size = _attachment_details(message)
        attachment_url = (
            reverse("message_attachment", args=[message.id])
            if attachment_available
            else ""
        )
        attachments_payload = []
        extra_attachments = list(message.attachments.all())
        if message.attachment_type:
            attachments_payload.append({
                "id": message.id,
                "attachment_name": message.attachment_name,
                "attachment_type": message.attachment_type,
                "attachment_available": attachment_available,
                "attachment_size": attachment_size,
                "attachment_url": attachment_url,
                "attachment_preview_url": (
                    reverse("message_attachment_preview", args=[message.id])
                    if attachment_available and message.attachment_type == "document"
                    else ""
                ),
            })
        if (
            extra_attachments
            and message.attachment_type
            and extra_attachments[0].attachment_name == message.attachment_name
            and extra_attachments[0].attachment_type == message.attachment_type
        ):
            extra_attachments.pop(0)
        if extra_attachments:
            for item in extra_attachments:
                item_avail, item_size = _attachment_details(item)
                item_url = (
                    reverse("message_attachment_item", args=[item.id])
                    if item_avail
                    else ""
                )
                attachments_payload.append({
                    "id": item.id,
                    "attachment_name": item.attachment_name,
                    "attachment_type": item.attachment_type,
                    "attachment_available": item_avail,
                    "attachment_size": item_size,
                    "attachment_url": item_url,
                    "attachment_preview_url": (
                        reverse("message_attachment_item_preview", args=[item.id])
                        if item_avail and item.attachment_type == "document"
                        else ""
                    ),
                })
        chat_messages.append({
            "id": message.id,
            "role": message.role,
            "content": _display_message_content(message),
            "attachment_name": message.attachment_name,
            "attachment_type": message.attachment_type,
            "attachment_available": attachment_available,
            "attachment_size": attachment_size,
            "attachment_url": attachment_url,
            "attachment_preview_url": (
                reverse("message_attachment_preview", args=[message.id])
                if attachment_available and message.attachment_type == "document"
                else ""
            ),
            "attachments": attachments_payload,
            "is_voice": message.is_voice,
            "created_at": message.created_at.isoformat(),
        })

    return JsonResponse({
        "id": conversation.id,
        "title": conversation.title,
        "is_pinned": conversation.is_pinned,
        "messages": chat_messages
    })


def _authorized_message(request, message_id):
    message = get_object_or_404(
        Message.objects.select_related("conversation", "conversation__user"),
        id=message_id,
    )
    if not (
        request.user.is_superuser
        or message.conversation.user_id == request.user.id
    ):
        raise PermissionDenied
    return message


def _attachment_details(message):
    if not message.attachment:
        return False, 0
    try:
        return True, message.attachment.size
    except OSError:
        logging.getLogger(__name__).warning(
            "Stored chat attachment is missing or unreadable",
            extra={"message_id": message.id},
            exc_info=True,
        )
        return False, 0


def _serve_attachment_file(record):
    attachment_available, _ = _attachment_details(record)
    if not attachment_available:
        return JsonResponse({"error": "Attachment not found."}, status=404)

    content_type = mimetypes.guess_type(record.attachment.name)[0]
    inline = record.attachment_type in {"image", "audio", "pdf", "document"}
    try:
        response = FileResponse(
            record.attachment.open("rb"),
            as_attachment=not inline,
            filename=record.attachment_name or "attachment",
            content_type=content_type or "application/octet-stream",
        )
    except OSError:
        logging.getLogger(__name__).warning(
            "Could not open stored chat attachment",
            extra={"record_id": record.id},
            exc_info=True,
        )
        return JsonResponse({"error": "Attachment not found."}, status=404)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    response["X-Frame-Options"] = "SAMEORIGIN"
    return response


@never_cache
@login_required(login_url="login")
@require_GET
def message_attachment(request, message_id):
    message = _authorized_message(request, message_id)
    return _serve_attachment_file(message)


@never_cache
@login_required(login_url="login")
@require_GET
def message_attachment_item(request, attachment_id):
    item = get_object_or_404(
        MessageAttachment.objects.select_related(
            "message", "message__conversation", "message__conversation__user"
        ),
        id=attachment_id,
    )
    if not (
        request.user.is_superuser
        or item.message.conversation.user_id == request.user.id
    ):
        raise PermissionDenied
    return _serve_attachment_file(item)


@never_cache
@login_required(login_url="login")
@require_GET
def message_attachment_item_preview(request, attachment_id):
    item = get_object_or_404(
        MessageAttachment.objects.select_related(
            "message", "message__conversation", "message__conversation__user"
        ),
        id=attachment_id,
    )
    if not (
        request.user.is_superuser
        or item.message.conversation.user_id == request.user.id
    ):
        raise PermissionDenied
    return _preview_attachment_record(item)


def _preview_attachment_record(record):
    attachment_available, _ = _attachment_details(record)
    if not attachment_available:
        return JsonResponse({"error": "Attachment not found."}, status=404)

    extension = record.attachment_name.rsplit(".", 1)[-1].lower()
    try:
        with record.attachment.open("rb") as attachment:
            if extension in {"txt", "csv"}:
                content = attachment.read(128 * 1024 + 1)
                truncated = len(content) > 128 * 1024
                preview = content[:128 * 1024].decode("utf-8-sig", errors="replace")
                if truncated:
                    preview += "\n\nPreview truncated."
            elif extension == "docx":
                with zipfile.ZipFile(attachment) as archive:
                    document = archive.getinfo("word/document.xml")
                    if document.file_size > 2 * 1024 * 1024:
                        return JsonResponse(
                            {"error": "This document is too large to preview."},
                            status=413,
                        )
                    root = ET.fromstring(archive.read(document))
                text_tag = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
                preview = "\n".join(
                    element.text
                    for element in root.iter(text_tag)
                    if element.text
                )[:128 * 1024]
            elif extension in ALLOWED_TEXT_EXTENSIONS:
                content = attachment.read(128 * 1024 + 1)
                truncated = len(content) > 128 * 1024
                preview = content[:128 * 1024].decode("utf-8-sig", errors="replace")
                if truncated:
                    preview += "\n\nPreview truncated."
            else:
                return JsonResponse(
                    {"error": "Preview is not available for this document type."},
                    status=415,
                )
    except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError):
        logging.getLogger(__name__).warning(
            "Could not generate document preview",
            extra={"record_id": record.id},
            exc_info=True,
        )
        return JsonResponse({"error": "Document preview could not be generated."}, status=422)

    response = JsonResponse({"text": preview})
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@login_required(login_url="login")
@require_GET
def message_attachment_preview(request, message_id):
    message = _authorized_message(request, message_id)
    return _preview_attachment_record(message)

# Rename Conversation
@never_cache
@require_POST
def rename_conversation(request, conversation_id):

    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Please login first."},
            status=401
        )

    conversation = Conversation.objects.filter(
        id=conversation_id,
        user=request.user
    ).first()

    if not conversation:
        return JsonResponse(
            {"error": "Conversation not found."},
            status=404
        )

    try:
        data = json.loads(request.body)

        if not isinstance(data, dict):
            return JsonResponse(
                {"error": "Invalid request."},
                status=400
            )

        title = data.get("title", "")

        if not isinstance(title, str):
            return JsonResponse(
                {"error": "Invalid title."},
                status=400
            )

        title = title.strip()

        if not title or len(title) > 255:
            return JsonResponse(
                {"error": "Invalid title length."},
                status=400
            )

        conversation.title = title

        conversation.save(
            update_fields=["title"]
        )

        return JsonResponse({
            "success": True,
            "title": conversation.title
        })

    except (json.JSONDecodeError, UnicodeDecodeError):

        return JsonResponse(
            {"error": "Invalid JSON data."},
            status=400
        )


# Delete Conversation
@never_cache
@require_POST
def delete_conversation(request, conversation_id):

    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Please login first."},
            status=401
        )

    conversation = Conversation.objects.filter(
        id=conversation_id,
        user=request.user
    ).first()

    if not conversation:
        return JsonResponse(
            {"error": "Conversation not found."},
            status=404
        )

    conversation.delete()

    return JsonResponse({
        "success": True
    })


# Pin / Unpin Conversation
@never_cache
@require_POST
def pin_conversation(request, conversation_id):

    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Please login first."},
            status=401
        )

    conversation = Conversation.objects.filter(
        id=conversation_id,
        user=request.user
    ).first()

    if not conversation:
        return JsonResponse(
            {"error": "Conversation not found."},
            status=404
        )

    conversation.is_pinned = not conversation.is_pinned
    conversation.save(update_fields=["is_pinned"])

    return JsonResponse({
        "success": True,
        "is_pinned": conversation.is_pinned,
    })

# Account Profile & Self-Deletion


@never_cache
@login_required(login_url="login")
def profile_view(request):
    """Allow users and admins to update their own profile details."""
    if request.method == "POST":
        form = ProfileUpdateForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Profile updated successfully.")
            return redirect("profile")
    else:
        form = ProfileUpdateForm(instance=request.user)

    template_name = (
        "admin_profile.html" if request.user.is_superuser else "profile.html"
    )
    return render(
        request,
        template_name,
        {"form": form},
    )


@never_cache
@login_required(login_url="login")
def delete_own_account(request):
    """Allow a user to permanently delete their own account."""
    User = get_user_model()
    template_name = (
        "admin_delete_account.html"
        if request.user.is_superuser
        else "delete_account.html"
    )

    if request.method == "POST":
        if (
            request.user.is_superuser
            and User.objects.filter(is_superuser=True).count() <= 1
        ):
            messages.error(
                request,
                "Cannot delete the only remaining admin account.",
            )
            return redirect("profile")

        user_to_delete = request.user
        logout(request)
        user_to_delete.delete()
        messages.success(request, "Your account has been permanently deleted.")
        return redirect("login")

    return render(request, template_name)


# Separate Admin Dashboard


USER_SORT_MAP = {
    "-date_joined": "-date_joined",
    "date_joined": "date_joined",
    "username": "username",
    "-username": "-username",
    "-last_login": F("last_login").desc(nulls_last=True),
    "last_login": F("last_login").asc(nulls_last=True),
    "-is_active": "-is_active",
    "is_active": "is_active",
    "-conversation_count": "-conversation_count",
}


def _has_full_names(users):
    return any(
        (u.first_name and u.first_name.strip())
        or (u.last_name and u.last_name.strip())
        for u in users
    )


def _paginate_admin_users(request, users, page_param="page"):
    page = Paginator(users, 50).get_page(request.GET.get(page_param))
    pagination_params = request.GET.copy()
    pagination_params.pop(page_param, None)
    has_full_names = users.filter(
        Q(first_name__gt="") | Q(last_name__gt="")
    ).exists()
    return page, has_full_names, pagination_params.urlencode()


def _parse_date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _filter_and_sort_users(request, force_role=None, materialize=True):
    """Apply search, role, status, registration date, and sort filters."""
    User = get_user_model()
    query = request.GET.get("q", "").strip()
    role = force_role or request.GET.get("role", "all").strip()
    status = request.GET.get("status", "all").strip()
    joined = request.GET.get("joined", "all").strip()
    joined_from = request.GET.get("joined_from", "").strip()
    joined_to = request.GET.get("joined_to", "").strip()
    sort = request.GET.get("sort", "-date_joined").strip()

    if role not in {"all", "users", "admins"}:
        role = "all"
    if status not in {"all", "active", "blocked", "staff", "never_logged_in"}:
        status = "all"
    if joined not in {"all", "today", "7d", "30d"}:
        joined = "all"
    if sort not in USER_SORT_MAP:
        sort = "-date_joined"

    qs = User.objects.select_related("lifecycle").annotate(
        conversation_count=Count("conversations", distinct=True)
    )

    if query:
        qs = qs.filter(Q(username__icontains=query) | Q(email__icontains=query))

    if role == "users":
        qs = qs.filter(is_superuser=False)
    elif role == "admins":
        qs = qs.filter(is_superuser=True)

    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "blocked":
        qs = qs.filter(is_active=False)
    elif status == "staff":
        qs = qs.filter(is_staff=True)
    elif status == "never_logged_in":
        qs = qs.filter(last_login__isnull=True)

    today = timezone.localdate()
    if joined == "today":
        qs = qs.filter(date_joined__date=today)
    elif joined == "7d":
        qs = qs.filter(date_joined__date__gte=today - timedelta(days=7))
    elif joined == "30d":
        qs = qs.filter(date_joined__date__gte=today - timedelta(days=30))

    start_date = _parse_date(joined_from)
    end_date = _parse_date(joined_to)
    if start_date:
        qs = qs.filter(date_joined__date__gte=start_date)
    if end_date:
        qs = qs.filter(date_joined__date__lte=end_date)

    order_expr = USER_SORT_MAP[sort]
    if sort != "-date_joined":
        qs = qs.order_by(order_expr, "-date_joined")
    else:
        qs = qs.order_by(order_expr)

    users_list = list(qs) if materialize else qs

    return users_list, {
        "query": query,
        "role": role,
        "status": status,
        "joined": joined,
        "joined_from": joined_from,
        "joined_to": joined_to,
        "sort": sort,
        "has_full_names": _has_full_names(users_list) if materialize else False,
    }


def superuser_required(view_func):
    """Restrict a view to authenticated superusers."""
    @never_cache
    @login_required(login_url="login")
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return view_func(request, *args, **kwargs)
    return _wrapped


@superuser_required
def admin_dashboard(request):

    User = get_user_model()
    card = request.GET.get("card", "").strip()
    if card not in {
        "total_accounts",
        "users",
        "admins",
        "active",
        "blocked",
        "chats",
        "messages",
    }:
        card = ""

    show_regular_users = card in {"", "users"}
    show_admin_accounts = card in {"", "admins"}
    show_all_users = card in {"total_accounts", "active", "blocked"}

    if show_regular_users:
        regular_queryset, filter_ctx = _filter_and_sort_users(
            request, force_role="users", materialize=False
        )
        regular_page_param = "users_page" if not card else "page"
        regular_users, regular_has_full_names, regular_pagination_query = (
            _paginate_admin_users(
                request, regular_queryset, regular_page_param
            )
        )
        regular_users_count = regular_users.paginator.count
    else:
        regular_users = []
        regular_has_full_names = False
        regular_pagination_query = ""
        regular_users_count = 0
        _, filter_ctx = _filter_and_sort_users(
            request, force_role="users", materialize=False
        )

    if show_admin_accounts:
        admin_queryset, _ = _filter_and_sort_users(
            request, force_role="admins", materialize=False
        )
        admin_page_param = "admins_page" if not card else "page"
        admin_accounts, admin_has_full_names, admin_pagination_query = (
            _paginate_admin_users(
                request, admin_queryset, admin_page_param
            )
        )
        admin_accounts_count = admin_accounts.paginator.count
    else:
        admin_accounts = []
        admin_has_full_names = False
        admin_pagination_query = ""
        admin_accounts_count = 0

    if show_all_users:
        all_users_queryset, _ = _filter_and_sort_users(
            request, materialize=False
        )
        if card == "active":
            all_users_queryset = all_users_queryset.filter(is_active=True)
        elif card == "blocked":
            all_users_queryset = all_users_queryset.filter(is_active=False)
        all_filtered_users, all_filtered_has_full_names, all_users_pagination_query = (
            _paginate_admin_users(request, all_users_queryset)
        )
        all_filtered_users_count = all_filtered_users.paginator.count
    else:
        all_filtered_users = []
        all_filtered_has_full_names = False
        all_users_pagination_query = ""
        all_filtered_users_count = 0

    card_conversations = []
    if card == "chats":
        card_conversations = Paginator(
            Conversation.objects.select_related("user")
            .annotate(message_count=Count("messages"))
            .order_by("-updated_at"),
            50,
        ).get_page(request.GET.get("page"))

    card_messages = []
    if card == "messages":
        card_messages = list(
            Message.objects.select_related("conversation", "conversation__user")
            .order_by("-created_at", "-id")[:200]
        )

    selected_user = None
    selected_user_conversations = []
    user_id_param = request.GET.get("user_id", "").strip()
    if user_id_param.isdigit():
        selected_user = get_object_or_404(User, id=int(user_id_param))
        selected_user_conversations = Paginator(
            Conversation.objects.filter(user=selected_user)
            .annotate(message_count=Count("messages"))
            .prefetch_related(
                Prefetch(
                    "messages",
                    queryset=Message.objects.only(
                        "id", "conversation_id", "role", "content", "created_at"
                    ).order_by("created_at", "id")[:1],
                    to_attr="preview_messages",
                )
            )
            .order_by("-updated_at"),
            50,
        ).get_page(request.GET.get("conversation_page"))

    user_counts = User.objects.aggregate(
        total=Count("id"),
        regular=Count("id", filter=Q(is_superuser=False)),
        admins=Count("id", filter=Q(is_superuser=True)),
        active=Count("id", filter=Q(is_active=True)),
        inactive=Count("id", filter=Q(is_active=False)),
    )
    context = {
        "total_users": user_counts["total"],
        "total_regular_users": user_counts["regular"],
        "active_users": user_counts["active"],
        "inactive_users": user_counts["inactive"],
        "total_admins": user_counts["admins"],
        "total_chats": Conversation.objects.count(),
        "total_messages": Message.objects.count(),
        "regular_users": regular_users,
        "regular_users_count": regular_users_count,
        "regular_has_full_names": regular_has_full_names,
        "regular_pagination_query": regular_pagination_query,
        "regular_page_param": regular_page_param if show_regular_users else "page",
        "admin_accounts": admin_accounts,
        "admin_accounts_count": admin_accounts_count,
        "admin_has_full_names": admin_has_full_names,
        "admin_pagination_query": admin_pagination_query,
        "admin_page_param": admin_page_param if show_admin_accounts else "page",
        "all_filtered_users": all_filtered_users,
        "all_filtered_users_count": all_filtered_users_count,
        "all_filtered_has_full_names": all_filtered_has_full_names,
        "all_users_pagination_query": all_users_pagination_query,
        "card": card,
        "card_conversations": card_conversations,
        "card_messages": card_messages,
        "selected_user": selected_user,
        "selected_user_conversations": selected_user_conversations,
        **filter_ctx,
    }

    return render(
        request,
        "admin_dashboard.html",
        context
    )


@superuser_required
def admin_users(request):
    """List, search, filter, and sort registered users and admins."""
    users_queryset, filter_ctx = _filter_and_sort_users(
        request, materialize=False
    )
    users_page, has_full_names, pagination_query = _paginate_admin_users(
        request, users_queryset
    )

    return render(
        request,
        "admin_users.html",
        {
            "users": users_page,
            "pagination_query": pagination_query,
            **filter_ctx,
            "has_full_names": has_full_names,
        },
    )


@superuser_required
def admin_edit_user(request, user_id):
    """Edit an existing user's details and active status."""
    User = get_user_model()
    target_user = get_object_or_404(User, id=user_id)
    is_deleted = AccountLifecycle.objects.filter(
        user=target_user,
        status=AccountLifecycle.Status.DELETED,
    ).exists()

    if request.method == "POST":
        form = AdminUserEditForm(request.POST, instance=target_user)
        if form.is_valid():
            if is_deleted and form.cleaned_data.get("is_active"):
                form.add_error("is_active", "A deleted account cannot be reactivated.")
            elif target_user == request.user and not form.cleaned_data.get("is_active"):
                form.add_error(
                    "is_active",
                    "You cannot deactivate your own admin account."
                )
            else:
                form.save()
                messages.success(
                    request,
                    f"User '{target_user.username}' updated successfully."
                )
                return redirect("admin_users")
    else:
        form = AdminUserEditForm(instance=target_user)

    return render(
        request,
        "admin_edit_user.html",
        {
            "form": form,
            "target_user": target_user,
            "is_deleted": is_deleted,
        },
    )


@superuser_required
def admin_delete_user(request, user_id):
    """Confirm and delete a user account."""
    User = get_user_model()
    target_user = get_object_or_404(User, id=user_id)

    if target_user == request.user:
        messages.error(request, "You cannot delete your own account.")
        return redirect("admin_users")

    if request.method == "POST":
        username = target_user.username
        target_user.is_active = False
        target_user.save(update_fields=["is_active"])
        AccountLifecycle.objects.update_or_create(
            user=target_user,
            defaults={"status": AccountLifecycle.Status.DELETED},
        )
        messages.success(request, f"User '{username}' deleted successfully.")
        return redirect("admin_users")

    return render(
        request,
        "admin_delete_user.html",
        {"target_user": target_user},
    )


@require_POST
@superuser_required
def admin_toggle_user_status(request, user_id):
    """Block or unblock a user by toggling is_active."""
    User = get_user_model()
    target_user = get_object_or_404(User, id=user_id)

    if target_user == request.user:
        messages.error(request, "You cannot block your own account.")
        return redirect("admin_users")

    if AccountLifecycle.objects.filter(
        user=target_user,
        status=AccountLifecycle.Status.DELETED,
    ).exists():
        messages.error(request, "Deleted accounts cannot be unblocked.")
        return redirect("admin_users")

    target_user.is_active = not target_user.is_active
    target_user.save(update_fields=["is_active"])

    status_label = "unblocked" if target_user.is_active else "blocked"
    messages.success(
        request,
        f"User '{target_user.username}' has been {status_label}."
    )
    next_url = request.POST.get("next") or "admin_users"
    if next_url not in {"admin_users", "admin_dashboard"}:
        next_url = "admin_users"
    return redirect(next_url)


@superuser_required
def admin_conversations(request):
    """View and search all user conversations in the custom Admin Panel."""
    query = request.GET.get("q", "").strip()
    user_id = request.GET.get("user_id", "").strip()
    selected_user = None

    conversations = (
        Conversation.objects.select_related("user")
        .annotate(message_count=Count("messages", distinct=True))
        .order_by("-updated_at")
    )

    if user_id.isdigit():
        selected_user = get_object_or_404(get_user_model(), id=int(user_id))
        conversations = conversations.filter(user=selected_user)
    if query:
        conversations = conversations.filter(
            Q(title__icontains=query)
            | Q(user__username__icontains=query)
            | Q(user__email__icontains=query)
        )
    page = Paginator(conversations, 50).get_page(request.GET.get("page"))

    return render(
        request,
        "admin_conversations.html",
        {
            "conversations": page,
            "query": query,
            "selected_user": selected_user,
        },
    )


@superuser_required
def admin_conversation_detail(request, conversation_id):
    """View all messages inside a specific conversation."""
    conversation = get_object_or_404(
        Conversation.objects.select_related("user"),
        id=conversation_id,
    )
    chat_messages = list(conversation.messages.only(
        "id",
        "role",
        "content",
        "attachment",
        "attachment_name",
        "attachment_type",
        "created_at",
    ))
    for message in chat_messages:
        message.display_content = _display_message_content(message)
        message.attachment_available, message.attachment_size = _attachment_details(message)
        extension = message.attachment_name.rsplit(".", 1)[-1].lower()
        message.attachment_preview_url = (
            reverse("message_attachment_preview", args=[message.id])
            if message.attachment_available
            and (extension in ALLOWED_TEXT_EXTENSIONS or extension == "docx")
            else ""
        )
    selected_user = conversation.user
    selected_user_conversations = list(
        Conversation.objects.filter(user=selected_user)
        .annotate(message_count=Count("messages"))
        .order_by("-updated_at")
    )

    return render(
        request,
        "admin_conversation_detail.html",
        {
            "conversation": conversation,
            "chat_messages": chat_messages,
            "selected_user": selected_user,
            "selected_user_conversations": selected_user_conversations,
        },
    )


@superuser_required
def admin_messages(request):
    """Conversations management page: filter/sort by date, time, newest/oldest, and username."""
    User = get_user_model()
    query = request.GET.get("q", "").strip()
    username_filter = request.GET.get("username", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    time_from = request.GET.get("time_from", "").strip()
    time_to = request.GET.get("time_to", "").strip()
    sort = request.GET.get("sort", "-updated_at").strip()

    sort_map = {
        "-updated_at": "-updated_at",
        "updated_at": "updated_at",
        "-created_at": "-created_at",
        "created_at": "created_at",
        "username": "user__username",
        "-username": "-user__username",
    }
    if sort not in sort_map:
        sort = "-updated_at"

    conversations = (
        Conversation.objects.select_related("user")
        .annotate(message_count=Count("messages", distinct=True))
    )

    if query:
        conversations = conversations.filter(
            Q(title__icontains=query)
            | Q(user__username__icontains=query)
            | Q(messages__content__icontains=query)
        ).distinct()

    if username_filter:
        conversations = conversations.filter(user__username=username_filter)

    parsed_date_from = _parse_date(date_from)
    parsed_date_to = _parse_date(date_to)
    if parsed_date_from:
        conversations = conversations.filter(updated_at__date__gte=parsed_date_from)
    if parsed_date_to:
        conversations = conversations.filter(updated_at__date__lte=parsed_date_to)

    if time_from:
        try:
            t_from = time.fromisoformat(time_from)
            conversations = conversations.filter(updated_at__time__gte=t_from)
        except ValueError:
            time_from = ""

    if time_to:
        try:
            t_to = time.fromisoformat(time_to)
            conversations = conversations.filter(updated_at__time__lte=t_to)
        except ValueError:
            time_to = ""

    conversations = conversations.order_by(sort_map[sort])
    pagination_query = request.GET.copy()
    pagination_query.pop("page", None)
    conversations = Paginator(conversations, 50).get_page(
        request.GET.get("page")
    )
    all_usernames = list(
        User.objects.filter(conversations__isnull=False)
        .order_by("username")
        .values_list("username", flat=True)
        .distinct()
    )

    return render(
        request,
        "admin_messages.html",
        {
            "conversations": conversations,
            "query": query,
            "username_filter": username_filter,
            "date_from": date_from,
            "date_to": date_to,
            "time_from": time_from,
            "time_to": time_to,
            "sort": sort,
            "all_usernames": all_usernames,
            "pagination_query": pagination_query.urlencode(),
        },
    )

