
import mimetypes
import os
from uuid import uuid4
from pathlib import PurePosixPath

from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.core.exceptions import ImproperlyConfigured
from django.utils.functional import cached_property
from supabase import create_client


class SupabaseStorage(Storage):

    @cached_property
    def bucket(self):
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_SECRET_KEY")

        if not url or not key:
            raise ImproperlyConfigured(
                "Supabase credentials are missing."
            )

        return create_client(url, key).storage.from_(
            os.getenv("SUPABASE_BUCKET", "chatbot-attachments")
        )

    def get_available_name(self, name, max_length=None):
        path = PurePosixPath(name)

        unique = path.with_name(
            uuid4().hex + path.suffix
        ).as_posix()

        if max_length and len(unique) > max_length:
            raise ValueError("Attachment path is too long.")

        return unique

    def create_signed_upload_url(self, name):
        try:
            return self.bucket.create_signed_upload_url(name)

        except Exception as exc:
            raise OSError(
                "Supabase attachment upload URL could not be created."
            ) from exc

    def _save(self, name, content):
        try:
            content.seek(0)

            self.bucket.upload(
                name,
                content.read(),
                file_options={
                    "content-type": (
                        mimetypes.guess_type(name)[0]
                        or "application/octet-stream"
                    ),
                    "upsert": "false",
                },
            )

        except Exception as exc:
            raise OSError(
                "Supabase attachment upload failed."
            ) from exc

        return name

    def _open(self, name, mode="rb"):
        if mode != "rb":
            raise ValueError(
                "Only binary read mode is supported."
            )

        try:
            return ContentFile(
                self.bucket.download(name),
                name=name,
            )

        except Exception as exc:
            raise OSError(
                "Supabase attachment could not be read."
            ) from exc

    def size(self, name):
        try:
            info = self.bucket.info(name)
            return int(info["size"])

        except Exception as exc:
            raise OSError(
                "Supabase attachment metadata unavailable."
            ) from exc

    def exists(self, name):
        try:
            return self.bucket.exists(name)

        except Exception as exc:
            raise OSError(
                "Supabase attachment lookup failed."
            ) from exc

    def delete(self, name):
        if name:
            try:
                self.bucket.remove([name])

            except Exception as exc:
                raise OSError(
                    "Supabase attachment deletion failed."
                ) from exc
