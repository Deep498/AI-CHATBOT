from django.contrib import admin

# Register your models here.

from django.contrib import admin
from .models import Conversation, Message


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "user",
        "title",
        "created_at",
        "updated_at"
    )

    search_fields = (
        "title",
        "user__username"
    )

    list_filter = ("created_at",)


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "conversation",
        "role",
        "created_at"
    )

    search_fields = ("con   tent",)

    list_filter = (
        "role",
        "created_at"
    )
