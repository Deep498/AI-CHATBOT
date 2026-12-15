
from django.urls import path
from . import views

urlpatterns = [

    path("", views.landing_view, name="home"),

    path("chat/", views.dashboard_view, name="dashboard"),

    path("register/", views.register_view, name="register"),

    path("login/", views.login_view, name="login"),

    path("forgot-password/", views.forgot_password, name="forgot_password"),
    path("forgot-password/verify/", views.verify_password_reset, name="verify_password_reset"),
    path("forgot-password/resend/", views.resend_password_reset, name="resend_password_reset"),
    path("forgot-password/new-password/", views.reset_password, name="reset_password"),

    path("logout/", views.logout_view, name="logout"),

    path("profile/", views.profile_view, name="profile"),

    path("account/delete/", views.delete_own_account, name="delete_own_account"),

    path("api/chat/", views.send_message, name="send_message"),
    path(
        "api/attachment-upload-urls/",
        views.create_attachment_upload_urls,
        name="create_attachment_upload_urls",
    ),

    path(
        "api/conversation/<int:conversation_id>/",
        views.load_conversation,
        name="load_conversation"
    ),
    path(
        "api/attachment/<int:message_id>/",
        views.message_attachment,
        name="message_attachment",
    ),
    path(
        "api/attachment/<int:message_id>/preview/",
        views.message_attachment_preview,
        name="message_attachment_preview",
    ),

    path(
        "api/attachment-item/<int:attachment_id>/",
        views.message_attachment_item,
        name="message_attachment_item",
    ),

    path(
        "api/attachment-item/<int:attachment_id>/preview/",
        views.message_attachment_item_preview,
        name="message_attachment_item_preview",
    ),

    path(
        "api/conversation/<int:conversation_id>/rename/",
        views.rename_conversation,
        name="rename_conversation"
    ),

    path(
        "api/conversation/<int:conversation_id>/delete/",
        views.delete_conversation,
        name="delete_conversation"
    ),

    path(
        "api/conversation/<int:conversation_id>/pin/",
        views.pin_conversation,
        name="pin_conversation"
    ),
    path(
        "admin-dashboard/",
        views.admin_dashboard,
        name="admin_dashboard"
    ),

    path(
        "admin-dashboard/users/",
        views.admin_users,
        name="admin_users"
    ),

    path(
        "admin-dashboard/users/<int:user_id>/edit/",
        views.admin_edit_user,
        name="admin_edit_user"
    ),

    path(
        "admin-dashboard/users/<int:user_id>/delete/",
        views.admin_delete_user,
        name="admin_delete_user"
    ),

    path(
        "admin-dashboard/users/<int:user_id>/toggle-status/",
        views.admin_toggle_user_status,
        name="admin_toggle_user_status"
    ),

    path(
        "admin-dashboard/conversations/",
        views.admin_conversations,
        name="admin_conversations"
    ),

    path(
        "admin-dashboard/conversations/<int:conversation_id>/",
        views.admin_conversation_detail,
        name="admin_conversation_detail"
    ),

    path(
        "admin-dashboard/messages/",
        views.admin_messages,
        name="admin_messages"
    ),

]
