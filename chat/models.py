
from django.db import models
from django.conf import settings
from django.db.models.signals import post_delete
from django.dispatch import receiver


# Conversation Model
class Conversation(models.Model):

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="conversations"
    )

    title = models.CharField(
        max_length=255,
        default="New Chat"
    )

    is_pinned = models.BooleanField(
        default=False
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    class Meta:
        ordering = ["-is_pinned", "-updated_at"]
        indexes = [
            models.Index(fields=["user", "-updated_at"]),
        ]

    def __str__(self):
        return self.title


# Message Model
class Message(models.Model):

    ROLE_CHOICES = [
        ("user", "User"),
        ("assistant", "AI Assistant"),
    ]

    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="messages"
    )

    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES
    )

    content = models.TextField()

    attachment_name = models.CharField(
        max_length=255,
        blank=True,
        default=""
    )

    attachment_type = models.CharField(
        max_length=20,
        blank=True,
        default=""
    )

    attachment = models.FileField(
        upload_to="chat_attachments/%Y/%m/",
        blank=True,
    )

    is_voice = models.BooleanField(
        default=False
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.role}: {self.content[:50]}"


# Delete Message Attachment
@receiver(post_delete, sender=Message)
def remove_message_attachment(sender, instance, **kwargs):
    if instance.attachment:
        instance.attachment.delete(save=False)


# Multiple Attachments per Message
class MessageAttachment(models.Model):

    message = models.ForeignKey(
        Message,
        on_delete=models.CASCADE,
        related_name="attachments",
    )

    attachment_name = models.CharField(
        max_length=255,
    )

    attachment_type = models.CharField(
        max_length=20,
    )

    attachment = models.FileField(
        upload_to="chat_attachments/%Y/%m/",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.attachment_name


@receiver(post_delete, sender=MessageAttachment)
def remove_message_attachment_item(sender, instance, **kwargs):
    if instance.attachment:
        instance.attachment.delete(save=False)


# Account Lifecycle Model
class AccountLifecycle(models.Model):

    class Status(models.TextChoices):
        DELETED = "deleted", "Deleted"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="lifecycle",
    )

    status = models.CharField(
        max_length=16,
        choices=Status.choices
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )


# Password Reset OTP Model
class PasswordResetOTP(models.Model):

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="password_reset_otps",
    )

    code_hash = models.CharField(
        max_length=128
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    expires_at = models.DateTimeField()

    attempts = models.PositiveSmallIntegerField(
        default=0
    )

    consumed_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["expires_at"]),
        ]
