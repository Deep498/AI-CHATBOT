from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
import io
import tempfile
import zipfile
from unittest.mock import MagicMock, Mock, patch

from .forms import AdminUserEditForm, ProfileUpdateForm
from .models import AccountLifecycle, Conversation, Message
from .ai_service import AIServiceError, get_ai_response


User = get_user_model()

TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


class AdminAndProfileFormsTests(TestCase):

    def setUp(self):
        self.user1 = User.objects.create_user(
            username="alice",
            email="alice@example.com",
            password="Password123!",
            first_name="Alice",
            last_name="Smith",
        )
        self.user2 = User.objects.create_user(
            username="bob",
            email="bob@example.com",
            password="Password123!",
        )

    def test_valid_update_allows_same_email(self):
        form = AdminUserEditForm(
            data={
                "username": "alice",
                "first_name": "Alicia",
                "last_name": "Smith",
                "email": "ALICE@example.com",
                "is_active": True,
            },
            instance=self.user1,
        )
        self.assertTrue(form.is_valid(), form.errors)
        updated = form.save()
        self.assertEqual(updated.first_name, "Alicia")
        self.assertEqual(updated.email, "alice@example.com")

    def test_rejects_duplicate_email_from_other_user(self):
        form = AdminUserEditForm(
            data={
                "username": "alice",
                "first_name": "Alice",
                "last_name": "Smith",
                "email": "BOB@example.com",
                "is_active": True,
            },
            instance=self.user1,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

    def test_profile_update_form_checks_duplicate_email(self):
        form = ProfileUpdateForm(
            data={
                "username": "alice",
                "first_name": "Alice",
                "last_name": "Jones",
                "email": "bob@example.com",
            },
            instance=self.user1,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

    def test_profile_email_widget_matches_other_profile_inputs(self):
        form = ProfileUpdateForm(instance=self.user1)
        self.assertEqual(
            form.fields["first_name"].widget.attrs.get("class"),
            "admin-input",
        )
        self.assertEqual(
            form.fields["email"].widget.attrs.get("class"),
            "admin-input",
        )
        admin_form = AdminUserEditForm(instance=self.user1)
        self.assertEqual(
            admin_form.fields["email"].widget.attrs.get("class"),
            "admin-input",
        )


@override_settings(STORAGES=TEST_STORAGES)
class AdminAndAccountViewsTests(TestCase):

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="superadmin",
            email="admin@example.com",
            password="AdminPassword123!",
        )
        self.regular_user = User.objects.create_user(
            username="johndoe",
            email="john@example.com",
            password="UserPassword123!",
        )
        self.blocked_user = User.objects.create_user(
            username="blockeduser",
            email="blocked@example.com",
            password="UserPassword123!",
            is_active=False,
        )
        self.conversation = Conversation.objects.create(
            user=self.regular_user,
            title="Python Help",
        )
        self.user_message = Message.objects.create(
            conversation=self.conversation,
            role="user",
            content="How do decorators work?",
        )
        self.ai_message = Message.objects.create(
            conversation=self.conversation,
            role="assistant",
            content="Decorators wrap functions to extend behavior.",
        )

    def login_as(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["server_session_id"] = settings.SERVER_SESSION_ID
        session.save()

    def test_public_landing_page_and_authenticated_home_redirect(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Big questions.")
        self.assertContains(response, "Get started")
        self.assertContains(response, "data-theme-toggle")

        self.login_as(self.regular_user)
        response = self.client.get(reverse("home"))
        self.assertRedirects(response, reverse("dashboard"))
        dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(dashboard, 'id="user-sidebar-toggle"')
        self.assertContains(dashboard, 'id="user-sidebar"')

    def test_non_superuser_cannot_access_admin_views(self):
        self.login_as(self.regular_user)
        for name, kwargs in [
            ("admin_dashboard", {}),
            ("admin_users", {}),
            ("admin_edit_user", {"user_id": self.regular_user.id}),
            ("admin_delete_user", {"user_id": self.regular_user.id}),
            ("admin_conversations", {}),
            ("admin_conversation_detail", {"conversation_id": self.conversation.id}),
            ("admin_messages", {}),
        ]:
            response = self.client.get(reverse(name, kwargs=kwargs))
            self.assertEqual(response.status_code, 403, f"Expected 403 for {name}")

    def test_admin_can_view_users_and_admins_separately(self):
        self.login_as(self.admin)

        dash_res = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(dash_res.status_code, 200)
        self.assertContains(dash_res, 'id="admin-sidebar-toggle"')
        self.assertContains(dash_res, 'id="admin-sidebar"')
        self.assertIn(self.regular_user, dash_res.context["regular_users"])
        self.assertNotIn(self.admin, dash_res.context["regular_users"])
        self.assertIn(self.admin, dash_res.context["admin_accounts"])
        self.assertNotIn(self.regular_user, dash_res.context["admin_accounts"])

        users_only = self.client.get(reverse("admin_users"), {"role": "users"})
        self.assertEqual(users_only.status_code, 200)
        self.assertIn(self.regular_user, users_only.context["users"])
        self.assertNotIn(self.admin, users_only.context["users"])

        admins_only = self.client.get(reverse("admin_users"), {"role": "admins"})
        self.assertEqual(admins_only.status_code, 200)
        self.assertEqual(list(admins_only.context["users"]), [self.admin])

    def test_full_name_column_hidden_when_empty_and_shown_when_present(self):
        self.login_as(self.admin)

        res_without_names = self.client.get(reverse("admin_users"))
        self.assertEqual(res_without_names.status_code, 200)
        self.assertFalse(res_without_names.context["has_full_names"])
        self.assertNotContains(res_without_names, "<th>Full Name</th>")

        self.regular_user.first_name = "John"
        self.regular_user.last_name = "Doe"
        self.regular_user.save()

        res_with_names = self.client.get(reverse("admin_users"))
        self.assertEqual(res_with_names.status_code, 200)
        self.assertTrue(res_with_names.context["has_full_names"])
        self.assertContains(res_with_names, "<th>Full Name</th>")
        self.assertContains(res_with_names, "John Doe")

    def test_admin_filtering_and_sorting_options(self):
        self.login_as(self.admin)

        blocked_res = self.client.get(reverse("admin_users"), {"status": "blocked"})
        self.assertEqual(list(blocked_res.context["users"]), [self.blocked_user])

        active_users_res = self.client.get(
            reverse("admin_users"),
            {"role": "users", "status": "active"},
        )
        self.assertEqual(list(active_users_res.context["users"]), [self.regular_user])

        sorted_res = self.client.get(
            reverse("admin_users"),
            {"role": "users", "sort": "username"},
        )
        self.assertEqual(
            [u.username for u in sorted_res.context["users"]],
            ["blockeduser", "johndoe"],
        )

        today_res = self.client.get(
            reverse("admin_users"),
            {"role": "users", "joined": "today"},
        )
        self.assertEqual(len(today_res.context["users"]), 2)

    def test_admin_user_list_is_paginated_and_preserves_filters(self):
        self.login_as(self.admin)
        User.objects.bulk_create(
            [
                User(
                    username=f"pageuser{index}",
                    email=f"pageuser{index}@example.com",
                    password="",
                )
                for index in range(50)
            ]
        )

        first_page = self.client.get(
            reverse("admin_users"),
            {"role": "users", "status": "active"},
        )
        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(first_page.context["users"].paginator.per_page, 50)
        self.assertTrue(first_page.context["users"].has_next())
        self.assertEqual(
            first_page.context["pagination_query"],
            "role=users&status=active",
        )
        self.assertContains(first_page, "page=2")

        second_page = self.client.get(
            reverse("admin_users"),
            {"role": "users", "status": "active", "page": "2"},
        )
        self.assertEqual(second_page.status_code, 200)
        self.assertEqual(second_page.context["users"].number, 2)
        self.assertEqual(len(second_page.context["users"]), 1)

        dashboard_page = self.client.get(
            reverse("admin_dashboard"),
            {"card": "users", "status": "active", "page": "2"},
        )
        self.assertEqual(dashboard_page.status_code, 200)
        self.assertEqual(dashboard_page.context["regular_users"].number, 2)
        self.assertEqual(len(dashboard_page.context["regular_users"]), 1)
        self.assertEqual(dashboard_page.context["regular_users_count"], 51)

    def test_clicking_user_shows_conversation_history_in_dashboard_and_sidebar(self):
        self.login_as(self.admin)

        res = self.client.get(
            reverse("admin_dashboard"),
            {"user_id": self.regular_user.id},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context["selected_user"], self.regular_user)
        self.assertContains(res, "Conversation History: johndoe")
        self.assertContains(res, "johndoe's Chats")
        self.assertContains(res, "Python Help")

    def test_user_and_admin_can_update_own_profile(self):
        self.login_as(self.regular_user)
        user_dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(user_dashboard, 'class="user-section"')
        self.assertContains(user_dashboard, 'class="sidebar-account-action sidebar-profile-action"')
        self.assertNotContains(user_dashboard, 'class="topbar-actions"')
        self.assertContains(user_dashboard, 'class="chat-header-actions"')
        self.assertContains(user_dashboard, "Profile (johndoe)")
        self.assertNotContains(user_dashboard, "user-avatar")
        self.assertNotContains(user_dashboard, "SIGNED IN AS")
        self.assertContains(user_dashboard, "Log out")

        user_profile = self.client.get(reverse("profile"))
        self.assertContains(user_profile, "profile-form-card")
        self.assertContains(user_profile, "profile-input-wrap")

        res_user = self.client.post(
            reverse("profile"),
            {
                "username": "johndoe_new",
                "first_name": "John",
                "last_name": "Doe",
                "email": "john.new@example.com",
            },
        )
        self.assertRedirects(res_user, reverse("profile"))
        self.regular_user.refresh_from_db()
        self.assertEqual(self.regular_user.username, "johndoe_new")
        self.assertEqual(self.regular_user.first_name, "John")

        self.login_as(self.admin)
        admin_dashboard = self.client.get(reverse("admin_dashboard"))
        self.assertContains(admin_dashboard, 'class="admin-account"')
        self.assertContains(admin_dashboard, 'class="admin-account-action"')
        self.assertNotContains(admin_dashboard, 'class="topbar-actions"')
        self.assertContains(admin_dashboard, 'class="admin-topbar-actions"')
        self.assertContains(admin_dashboard, "Profile (superadmin)")
        self.assertNotContains(admin_dashboard, "admin-account-avatar")
        self.assertNotContains(admin_dashboard, "ADMINISTRATOR")
        self.assertContains(admin_dashboard, "Log out")

        admin_profile = self.client.get(reverse("profile"))
        self.assertContains(admin_profile, "profile-admin-page")
        self.assertContains(admin_profile, "profile-input-wrap")

        res_admin = self.client.post(
            reverse("profile"),
            {
                "username": "superadmin",
                "first_name": "Super",
                "last_name": "Admin",
                "email": "admin.new@example.com",
            },
        )
        self.assertRedirects(res_admin, reverse("profile"))
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.first_name, "Super")
        self.assertEqual(self.admin.email, "admin.new@example.com")

    def test_user_can_delete_own_account_and_sole_admin_is_protected(self):
        self.login_as(self.regular_user)
        del_res = self.client.post(reverse("delete_own_account"))
        self.assertRedirects(del_res, reverse("login"))
        self.assertFalse(User.objects.filter(id=self.regular_user.id).exists())

        self.login_as(self.admin)
        sole_admin_res = self.client.post(reverse("delete_own_account"))
        self.assertRedirects(sole_admin_res, reverse("profile"))
        self.assertTrue(User.objects.filter(id=self.admin.id).exists())

    def test_admin_can_edit_block_unblock_and_delete_user(self):
        self.login_as(self.admin)

        edit_res = self.client.post(
            reverse("admin_edit_user", kwargs={"user_id": self.regular_user.id}),
            {
                "username": "johndoe_updated",
                "first_name": "John",
                "last_name": "Doe",
                "email": "john.updated@example.com",
                "is_active": "on",
            },
        )
        self.assertRedirects(edit_res, reverse("admin_users"))
        self.regular_user.refresh_from_db()
        self.assertEqual(self.regular_user.username, "johndoe_updated")
        self.assertEqual(self.regular_user.email, "john.updated@example.com")

        block_res = self.client.post(
            reverse("admin_toggle_user_status", kwargs={"user_id": self.regular_user.id}),
            {"next": "admin_users"},
        )
        self.assertRedirects(block_res, reverse("admin_users"))
        self.regular_user.refresh_from_db()
        self.assertFalse(self.regular_user.is_active)

        blocked_login = Client()
        blocked_response = blocked_login.post(
            reverse("login"),
            {"username": "johndoe_updated", "password": "UserPassword123!"},
        )
        self.assertContains(
            blocked_response,
            "Your account has been blocked by the administrator.",
        )

        unblock_res = self.client.post(
            reverse("admin_toggle_user_status", kwargs={"user_id": self.regular_user.id}),
            {"next": "admin_users"},
        )
        self.assertRedirects(unblock_res, reverse("admin_users"))
        self.regular_user.refresh_from_db()
        self.assertTrue(self.regular_user.is_active)

        del_res = self.client.post(
            reverse("admin_delete_user", kwargs={"user_id": self.regular_user.id}),
        )
        self.assertRedirects(del_res, reverse("admin_users"))
        self.regular_user.refresh_from_db()
        self.assertFalse(self.regular_user.is_active)
        self.assertEqual(
            self.regular_user.lifecycle.status,
            AccountLifecycle.Status.DELETED,
        )
        deleted_login = Client()
        deleted_response = deleted_login.post(
            reverse("login"),
            {"username": "johndoe_updated", "password": "UserPassword123!"},
        )
        self.assertContains(
            deleted_response,
            "Your account has been removed by the administrator.",
        )

    def test_admin_can_view_conversations_and_messages(self):
        self.login_as(self.admin)

        conv_res = self.client.get(reverse("admin_conversations"))
        self.assertEqual(conv_res.status_code, 200)
        self.assertContains(conv_res, "Python Help")

        detail_res = self.client.get(
            reverse(
                "admin_conversation_detail",
                kwargs={"conversation_id": self.conversation.id},
            )
        )
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, "How do decorators work?")
        self.assertContains(detail_res, "Decorators wrap functions to extend behavior.")

        msg_res = self.client.get(reverse("admin_messages"), {"username": "johndoe", "sort": "created_at"})
        self.assertEqual(msg_res.status_code, 200)
        self.assertContains(msg_res, "Python Help")

    def test_user_can_pin_and_unpin_conversation(self):
        self.login_as(self.regular_user)
        pin_url = reverse("pin_conversation", kwargs={"conversation_id": self.conversation.id})

        res1 = self.client.post(pin_url)
        self.assertEqual(res1.status_code, 200)
        self.assertTrue(res1.json()["is_pinned"])
        self.conversation.refresh_from_db()
        self.assertTrue(self.conversation.is_pinned)

        res2 = self.client.post(pin_url)
        self.assertEqual(res2.status_code, 200)
        self.assertFalse(res2.json()["is_pinned"])
        self.conversation.refresh_from_db()
        self.assertFalse(self.conversation.is_pinned)

    def test_existing_session_is_ended_when_user_is_blocked(self):
        user_client = Client()
        user_client.force_login(self.regular_user)
        user_session = user_client.session
        user_session["server_session_id"] = settings.SERVER_SESSION_ID
        user_session.save()
        self.login_as(self.admin)

        self.client.post(
            reverse("admin_toggle_user_status", kwargs={"user_id": self.regular_user.id})
        )
        response = user_client.get(reverse("dashboard"), follow=True)

        self.assertContains(
            response,
            "Your account has been blocked by the administrator.",
        )
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_admin_username_link_filters_conversations(self):
        other_user = User.objects.create_user(
            username="another",
            email="another@example.com",
            password="UserPassword123!",
        )
        other_conversation = Conversation.objects.create(
            user=other_user,
            title="Another conversation",
        )
        self.login_as(self.admin)

        response = self.client.get(
            reverse("admin_conversations"),
            {"user_id": self.regular_user.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_user"], self.regular_user)
        self.assertContains(response, "Python Help")
        self.assertNotContains(response, "Another conversation")
        self.assertContains(
            response,
            f"?user_id={self.regular_user.id}",
            html=False,
        )


@override_settings(
    STORAGES=TEST_STORAGES,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST_PASSWORD="local-test-app-password",
)
class PasswordRecoveryAndAttachmentTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="recovery-user",
            email="recovery@example.com",
            password="OldPassword123!",
        )

    def request_reset_code(self):
        identify_response = self.client.post(
            reverse("forgot_password"),
            {"identifier": self.user.username},
        )
        self.assertEqual(identify_response.context["step"], "confirm_email")
        self.assertContains(identify_response, "r***y@e***.com")
        self.assertNotContains(identify_response, self.user.email)
        self.assertContains(identify_response, 'readonly aria-readonly="true"', html=False)
        return self.client.post(
            reverse("forgot_password"),
            {"action": "send", "email": "attacker@example.com"},
        )

    def test_password_reset_email_otp_allows_password_change(self):
        response = self.request_reset_code()
        self.assertRedirects(response, reverse("verify_password_reset"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].from_email, "mrkedp01@gmail.com")
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        code = mail.outbox[0].body.split("code is ", 1)[1][:6]

        verify_response = self.client.post(
            reverse("verify_password_reset"),
            {"code": code},
        )
        self.assertRedirects(verify_response, reverse("reset_password"))
        reset_response = self.client.post(
            reverse("reset_password"),
            {
                "new_password1": "A-brand-new-random-Password-927!",
                "new_password2": "A-brand-new-random-Password-927!",
            },
        )

        self.assertRedirects(reset_response, reverse("login"))
        self.assertTrue(
            self.client.login(
                username="recovery-user",
                password="A-brand-new-random-Password-927!",
            )
        )

    def test_password_recovery_requires_an_account_identifier(self):
        response = self.client.post(reverse("forgot_password"), {"identifier": ""})
        self.assertEqual(response.context["step"], "identify")
        self.assertEqual(len(mail.outbox), 0)

    def test_password_reset_limits_incorrect_otp_attempts(self):
        self.request_reset_code()
        actual_code = mail.outbox[0].body.split("code is ", 1)[1][:6]
        incorrect_code = "000000" if actual_code != "000000" else "000001"
        for _ in range(5):
            self.client.post(reverse("verify_password_reset"), {"code": incorrect_code})
        response = self.client.post(
            reverse("verify_password_reset"),
            {"code": "123456"},
        )
        self.assertContains(response, "This verification code has expired.")
        self.assertIsNone(self.client.session.get("password_reset_verified_at"))

    def test_attachment_history_is_private_and_contains_preview_url(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                image_bytes = b"\x89PNG\r\n\x1a\n" + b"image-data"
                upload = SimpleUploadedFile(
                    "sample.png",
                    image_bytes,
                    content_type="image/png",
                )
                message = Message.objects.create(
                    conversation=Conversation.objects.create(
                        user=self.user,
                        title="Attachment conversation",
                    ),
                    role="user",
                    content="Look at this",
                    attachment_name="sample.png",
                    attachment_type="image",
                    attachment=upload,
                )
                self.client.force_login(self.user)
                session = self.client.session
                session["server_session_id"] = settings.SERVER_SESSION_ID
                session.save()

                history = self.client.get(
                    reverse(
                        "load_conversation",
                        kwargs={"conversation_id": message.conversation_id},
                    )
                ).json()
                self.assertEqual(history["messages"][0]["attachment_name"], "sample.png")
                self.assertEqual(
                    history["messages"][0]["attachment_url"],
                    reverse("message_attachment", kwargs={"message_id": message.id}),
                )
                self.assertTrue(history["messages"][0]["attachment_available"])
                self.assertEqual(
                    history["messages"][0]["attachment_size"],
                    len(image_bytes),
                )

                attachment = self.client.get(
                    reverse("message_attachment", kwargs={"message_id": message.id})
                )
                self.assertEqual(attachment.status_code, 200)
                self.assertEqual(b"".join(attachment.streaming_content), image_bytes)

                outsider = User.objects.create_user(
                    username="outsider",
                    email="outsider@example.com",
                    password="AnotherPassword123!",
                )
                self.client.force_login(outsider)
                outsider_session = self.client.session
                outsider_session["server_session_id"] = settings.SERVER_SESSION_ID
                outsider_session.save()
                forbidden = self.client.get(
                    reverse("message_attachment", kwargs={"message_id": message.id})
                )
                self.assertEqual(forbidden.status_code, 403)

    def test_document_preview_is_authenticated_and_returns_text(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                message = Message.objects.create(
                    conversation=Conversation.objects.create(
                        user=self.user,
                        title="Document conversation",
                    ),
                    role="user",
                    content="Please review this file",
                    attachment_name="notes.txt",
                    attachment_type="document",
                    attachment=SimpleUploadedFile(
                        "notes.txt",
                        b"Preview content",
                        content_type="text/plain",
                    ),
                )
                self.client.force_login(self.user)
                session = self.client.session
                session["server_session_id"] = settings.SERVER_SESSION_ID
                session.save()
                self.assertEqual(
                    self.client.get(
                        reverse(
                            "message_attachment_preview",
                            kwargs={"message_id": message.id},
                        )
                    ).json()["text"],
                    "Preview content",
                )

                outsider = User.objects.create_user(
                    username="document-outsider",
                    email="document-outsider@example.com",
                    password="AnotherPassword123!",
                )
                self.client.force_login(outsider)
                outsider_session = self.client.session
                outsider_session["server_session_id"] = settings.SERVER_SESSION_ID
                outsider_session.save()
                forbidden = self.client.get(
                    reverse(
                        "message_attachment_preview",
                        kwargs={"message_id": message.id},
                    )
                )
                self.assertEqual(forbidden.status_code, 403)


@override_settings(STORAGES=TEST_STORAGES)
class AttachmentAIRequestTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="attachment-ai-user",
            email="attachment-ai@example.com",
            password="SecurePassword123!",
        )
        self.client.force_login(self.user)
        session = self.client.session
        session["server_session_id"] = settings.SERVER_SESSION_ID
        session.save()
        self.media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)

    def send_file(self, upload, message=""):
        with patch("chat.views.get_ai_response", return_value=iter(["AI response"])) as ai_call:
            response = self.client.post(
                reverse("send_message"),
                {"message": message, "attachment": upload},
            )
            body = b"".join(response.streaming_content).decode("utf-8")
        self.assertEqual(response.status_code, 200)
        return response, body, ai_call

    def test_image_only_uses_internal_prompt_without_saving_it_as_user_text(self):
        image_bytes = b"\x89PNG\r\n\x1a\nimage"
        response, body, ai_call = self.send_file(
            SimpleUploadedFile(
                "sample.png",
                image_bytes,
                content_type="image/jpeg",
            )
        )

        self.assertEqual(body, "AI response")
        self.assertTrue(
            ai_call.call_args.args[0].startswith("Analyze every attached file")
        )
        self.assertIn("sample.png", ai_call.call_args.args[0])
        self.assertTrue(
            ai_call.call_args.kwargs["image_data_url"].startswith("data:image/png;base64,")
        )
        user_message = Message.objects.get(
            id=response["X-User-Message-ID"],
        )
        self.assertEqual(user_message.content, "")
        history = self.client.get(
            reverse(
                "load_conversation",
                kwargs={"conversation_id": user_message.conversation_id},
            )
        ).json()
        self.assertEqual(history["messages"][0]["content"], "")

    def test_image_question_is_preserved_and_sent_with_image(self):
        _, body, ai_call = self.send_file(
            SimpleUploadedFile(
                "question.png",
                b"\x89PNG\r\n\x1a\nimage",
                content_type="image/png",
            ),
            message="What is shown here?",
        )

        self.assertEqual(body, "AI response")
        self.assertTrue(ai_call.call_args.args[0].startswith("What is shown here?"))
        self.assertIn("Analyze every attached file", ai_call.call_args.args[0])
        self.assertIsNotNone(ai_call.call_args.kwargs["image_data_url"])
        self.assertEqual(Message.objects.get(role="user").content, "What is shown here?")

    def test_pdf_only_sends_extracted_content_to_ai(self):
        page = Mock()
        page.extract_text.return_value = "Offer letter body"
        with patch("chat.views.PdfReader", return_value=Mock(pages=[page])):
            response, body, ai_call = self.send_file(
                SimpleUploadedFile(
                    "offer.pdf",
                    b"%PDF-1.4 test document",
                    content_type="application/pdf",
                )
            )

        self.assertEqual(body, "AI response")
        self.assertIn("Analyze every attached file", ai_call.call_args.args[0])
        self.assertIn("offer.pdf", ai_call.call_args.args[0])
        self.assertIn("Offer letter body", ai_call.call_args.args[0])
        self.assertEqual(
            Message.objects.get(id=response["X-User-Message-ID"]).content,
            "",
        )

    def test_text_document_only_sends_extracted_content_to_ai(self):
        response, body, ai_call = self.send_file(
            SimpleUploadedFile(
                "notes.txt",
                b"Document details",
                content_type="text/plain",
            )
        )

        self.assertEqual(body, "AI response")
        self.assertIn("Analyze every attached file", ai_call.call_args.args[0])
        self.assertIn("Document details", ai_call.call_args.args[0])
        self.assertEqual(
            Message.objects.get(id=response["X-User-Message-ID"]).content,
            "",
        )

    def test_docx_only_extracts_and_sends_document_text(self):
        document = io.BytesIO()
        with zipfile.ZipFile(document, "w") as archive:
            archive.writestr(
                "word/document.xml",
                (
                    b'<w:document xmlns:w="http://schemas.openxmlformats.org/'
                    b'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>'
                    b'Interview details</w:t></w:r></w:p></w:body></w:document>'
                ),
            )

        _, body, ai_call = self.send_file(
            SimpleUploadedFile(
                "interview.docx",
                document.getvalue(),
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        )

        self.assertEqual(body, "AI response")
        self.assertIn("Interview details", ai_call.call_args.args[0])

    def test_code_file_is_analyzed_and_remains_previewable(self):
        source = b"def answer():\n    return 42\n"
        response, body, ai_call = self.send_file(
            SimpleUploadedFile(
                "example.py",
                source,
                content_type="text/x-python",
            )
        )

        self.assertEqual(body, "AI response")
        self.assertIn("Analyze every attached file", ai_call.call_args.args[0])
        self.assertIn(source.decode(), ai_call.call_args.args[0])
        user_message = Message.objects.get(id=response["X-User-Message-ID"])
        self.assertEqual(user_message.attachment_name, "example.py")
        self.assertEqual(user_message.attachment_type, "document")
        history = self.client.get(
            reverse(
                "load_conversation",
                kwargs={"conversation_id": user_message.conversation_id},
            )
        ).json()
        attachment = history["messages"][0]["attachments"][0]
        self.assertEqual(attachment["attachment_name"], "example.py")
        self.assertTrue(attachment["attachment_preview_url"])
        preview = self.client.get(attachment["attachment_preview_url"])
        self.assertEqual(preview.status_code, 200)
        self.assertIn("return 42", preview.json()["text"])

    def test_attachment_only_empty_ai_response_is_not_shown_as_no_response(self):
        with patch("chat.views.get_ai_response", return_value=iter([])) as ai_call:
            response = self.client.post(
                reverse("send_message"),
                {
                    "message": "",
                    "attachment": SimpleUploadedFile(
                        "sample.png",
                        b"\x89PNG\r\n\x1a\nimage",
                        content_type="image/png",
                    ),
                },
            )
            body = b"".join(response.streaming_content).decode("utf-8")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ai_call.call_count, 2)
        self.assertIn("Analyze every attached file", ai_call.call_args.args[0])
        self.assertIn("couldn't generate an explanation", body)
        self.assertNotIn("No response received.", body)

    def test_attachment_analysis_retries_when_first_stream_is_empty(self):
        with patch(
            "chat.views.get_ai_response",
            side_effect=[iter([]), iter(["The image contains a red car."])],
        ) as ai_call:
            response = self.client.post(
                reverse("send_message"),
                {
                    "message": "",
                    "attachment": SimpleUploadedFile(
                        "sample.png",
                        b"\x89PNG\r\n\x1a\nimage",
                        content_type="image/png",
                    ),
                },
            )
            body = b"".join(response.streaming_content).decode("utf-8")

        self.assertEqual(body, "The image contains a red car.")
        self.assertEqual(ai_call.call_count, 2)
        self.assertIn("no visible answer", ai_call.call_args.args[0])
        user_message = Message.objects.get(role="user")
        self.assertEqual(user_message.content, "")
        self.assertEqual(
            Message.objects.filter(
                role="assistant",
                conversation=user_message.conversation,
            ).get().content,
            "The image contains a red car.",
        )

    def test_audio_only_sends_audio_bytes_and_internal_prompt(self):
        audio_bytes = b"RIFF1234WAVEabcd"
        _, body, ai_call = self.send_file(
            SimpleUploadedFile(
                "voice.wav",
                audio_bytes,
                content_type="audio/wav",
            )
        )

        self.assertEqual(body, "AI response")
        self.assertIn("Analyze every attached file", ai_call.call_args.args[0])
        self.assertIn("voice.wav", ai_call.call_args.args[0])
        self.assertEqual(ai_call.call_args.kwargs["audio_data"], audio_bytes)
        self.assertEqual(ai_call.call_args.kwargs["audio_format"], "wav")

    def test_ai_configuration_error_is_shown_instead_of_generic_failure(self):
        def fail_request():
            yield ""
            raise AIServiceError(
                "The configured AI model could not process this attachment.",
                "vision-model",
                400,
            )

        with patch("chat.views.get_ai_response", return_value=fail_request()):
            response = self.client.post(
                reverse("send_message"),
                {
                    "message": "",
                    "attachment": SimpleUploadedFile(
                        "sample.png",
                        b"\x89PNG\r\n\x1a\nimage",
                        content_type="image/png",
                    ),
                },
            )
            body = b"".join(response.streaming_content).decode("utf-8")

        self.assertIn("The configured AI model could not process this attachment.", body)
        self.assertNotIn("AI service unavailable. Please try again.", body)


class AIServiceRequestTests(TestCase):

    def setUp(self):
        self.client_mock = Mock()
        self.response_stream = MagicMock()
        self.response_stream.__iter__.return_value = iter([])
        self.client_mock.chat.completions.create.return_value = self.response_stream

    def test_image_uses_multimodal_model_and_openrouter_image_part(self):
        with patch.dict(
            "os.environ",
            {
                "OPENROUTER_API_KEY": "test-key",
                "OPENROUTER_MODEL": "text-only-model",
                "OPENROUTER_VISION_MODEL": "vision-model",
            },
        ), patch("chat.ai_service.OpenAI", return_value=self.client_mock):
            list(get_ai_response("Analyze this.", image_data_url="data:image/png;base64,AAAA"))

        request = self.client_mock.chat.completions.create.call_args.kwargs
        self.assertEqual(request["model"], "vision-model")
        self.assertEqual(
            request["messages"][-1]["content"],
            [
                {"type": "text", "text": "Analyze this."},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,AAAA"},
                },
            ],
        )

    def test_text_only_attachments_keep_string_content(self):
        with patch.dict(
            "os.environ",
            {
                "OPENROUTER_API_KEY": "test-key",
                "OPENROUTER_MODEL": "text-only-model",
            },
        ), patch("chat.ai_service.OpenAI", return_value=self.client_mock):
            list(get_ai_response(
                "Analyze this document.",
                attachment_present=True,
            ))

        request = self.client_mock.chat.completions.create.call_args.kwargs
        self.assertEqual(request["model"], "text-only-model")
        self.assertEqual(
            request["messages"][-1]["content"],
            "Analyze this document.",
        )

    def test_stream_extracts_text_from_list_content_parts(self):
        chunk = Mock()
        chunk.choices = [
            Mock(
                delta=Mock(
                    content=[
                        {"type": "text", "text": "A table"},
                        Mock(text=" was returned."),
                    ]
                )
            )
        ]
        self.response_stream.__iter__.return_value = iter([chunk])

        with patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-key"}), patch(
            "chat.ai_service.OpenAI",
            return_value=self.client_mock,
        ):
            result = list(get_ai_response("Summarize this."))

        self.assertEqual(result, ["A table", " was returned."])
        self.response_stream.close.assert_called_once()

    def test_audio_is_base64_encoded_and_uses_audio_model(self):
        with patch.dict(
            "os.environ",
            {
                "OPENROUTER_API_KEY": "test-key",
                "OPENROUTER_MODEL": "text-only-model",
                "OPENROUTER_AUDIO_MODEL": "audio-model",
            },
        ), patch("chat.ai_service.OpenAI", return_value=self.client_mock):
            list(get_ai_response(
                "Analyze this audio.",
                audio_data=b"\x00\x01",
                audio_format="wav",
            ))

        request = self.client_mock.chat.completions.create.call_args.kwargs
        self.assertEqual(request["model"], "audio-model")
        self.assertEqual(
            request["messages"][-1]["content"][-1],
            {
                "type": "input_audio",
                "input_audio": {"data": "AAE=", "format": "wav"},
            },
        )

    def test_multiple_audio_files_are_sent_to_the_audio_model(self):
        with patch.dict(
            "os.environ",
            {
                "OPENROUTER_API_KEY": "test-key",
                "OPENROUTER_MODEL": "text-only-model",
                "OPENROUTER_AUDIO_MODEL": "audio-model",
            },
        ), patch("chat.ai_service.OpenAI", return_value=self.client_mock):
            list(get_ai_response(
                "Analyze these recordings.",
                audio_data_list=[
                    {"data": b"\x00\x01", "format": "wav"},
                    {"data": b"\x02\x03", "format": "mp3"},
                ],
            ))

        request = self.client_mock.chat.completions.create.call_args.kwargs
        self.assertEqual(request["model"], "audio-model")
        self.assertEqual(
            request["messages"][-1]["content"][-2:],
            [
                {
                    "type": "input_audio",
                    "input_audio": {"data": "AAE=", "format": "wav"},
                },
                {
                    "type": "input_audio",
                    "input_audio": {"data": "AgM=", "format": "mp3"},
                },
            ],
        )


@override_settings(STORAGES=TEST_STORAGES)
class CsrfRecoveryTests(TestCase):

    def test_csrf_failure_uses_safe_refresh_page(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(reverse("login"), {})
        self.assertEqual(response.status_code, 403)
        self.assertContains(
            response,
            "This page needs a refresh",
            status_code=403,
        )

    def test_login_page_has_forgot_password_option_and_csrf_token(self):
        response = self.client.get(reverse("login"))
        self.assertContains(response, reverse("forgot_password"))
        self.assertContains(response, 'id="forgot-password-form"', html=False)
        self.assertContains(response, "csrfmiddlewaretoken")


@override_settings(STORAGES=TEST_STORAGES)
class MultiAttachmentTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="multi_user",
            email="multi@example.com",
            password="Password123!",
        )
        self.client.force_login(self.user)
        session = self.client.session
        session["server_session_id"] = settings.SERVER_SESSION_ID
        session.save()
        self.media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)

    def test_attachment_previews_render_inside_the_composer_above_input_controls(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        composer_index = html.index('<div class="chat-input">')
        preview_index = html.index('id="attachment-preview"')
        controls_index = html.index('class="chat-input-controls"')

        self.assertLess(composer_index, preview_index)
        self.assertLess(preview_index, controls_index)
        self.assertContains(response, 'id="file-input"', html=False)
        self.assertContains(response, "multiple", html=False)

    def test_send_multiple_attachments_in_single_message(self):
        img1 = SimpleUploadedFile(
            "photo1.png",
            b"\x89PNG\r\n\x1a\nimage1",
            content_type="image/png",
        )
        doc1 = SimpleUploadedFile(
            "notes.txt",
            b"Quarterly metrics look strong.",
            content_type="text/plain",
        )
        pdf1 = SimpleUploadedFile(
            "report.pdf",
            b"%PDF-1.4 test document",
            content_type="application/pdf",
        )
        audio1 = SimpleUploadedFile(
            "voice.wav",
            b"RIFF1234WAVEaudio",
            content_type="audio/wav",
        )
        pdf_page = Mock()
        pdf_page.extract_text.return_value = "PDF report content."

        with patch(
            "chat.views.PdfReader",
            return_value=Mock(pages=[pdf_page]),
        ), patch("chat.views.get_ai_response", return_value=iter(["All reviewed."])) as ai_call:
            response = self.client.post(
                reverse("send_message"),
                {
                    "message": "Review these files",
                    "attachments": [img1, doc1, pdf1, audio1],
                },
            )
            body = b"".join(response.streaming_content).decode("utf-8")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(body, "All reviewed.")
        self.assertEqual(len(ai_call.call_args.kwargs["image_data_urls"]), 1)
        self.assertIn("Analyze every attached file", ai_call.call_args.args[0])
        self.assertIn("Quarterly metrics look strong.", ai_call.call_args.args[0])
        self.assertIn("PDF report content.", ai_call.call_args.args[0])
        self.assertEqual(ai_call.call_args.kwargs["audio_data"], b"RIFF1234WAVEaudio")

        conv_id = int(response["X-Conversation-ID"])
        conv_res = self.client.get(reverse("load_conversation", args=[conv_id]))
        self.assertEqual(conv_res.status_code, 200)
        payload = conv_res.json()
        attachments = payload["messages"][0]["attachments"]
        self.assertEqual(
            [attachment["attachment_name"] for attachment in attachments],
            ["photo1.png", "notes.txt", "report.pdf", "voice.wav"],
        )
        self.assertTrue(all(attachment["attachment_available"] for attachment in attachments))
        self.assertEqual(
            attachments[0]["attachment_url"],
            reverse("message_attachment", args=[payload["messages"][0]["id"]]),
        )
        self.assertEqual(
            attachments[1]["attachment_url"],
            reverse(
                "message_attachment_item",
                args=[attachments[1]["id"]],
            ),
        )
        for attachment, expected_content in zip(
            attachments,
            [
                b"\x89PNG\r\n\x1a\nimage1",
                b"Quarterly metrics look strong.",
                b"%PDF-1.4 test document",
                b"RIFF1234WAVEaudio",
            ],
        ):
            opened = self.client.get(attachment["attachment_url"])
            self.assertEqual(opened.status_code, 200)
            self.assertEqual(b"".join(opened.streaming_content), expected_content)
        self.assertTrue(attachments[1]["attachment_preview_url"])

    def test_vercel_signed_upload_is_scoped_to_the_authenticated_user(self):
        with patch(
            "chat.views.default_storage.create_signed_upload_url",
            return_value={
                "signed_url": "https://storage.example/upload?token=temporary"
            },
            create=True,
        ) as create_signed_url:
            response = self.client.post(
                reverse("create_attachment_upload_urls"),
                '{"files":[{"name":"notes.txt","size":12}]}',
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        upload = response.json()["uploads"][0]
        self.assertRegex(
            upload["path"],
            rf"^chat_attachments/pending/{self.user.pk}/[0-9a-f]{{32}}\.txt$",
        )
        self.assertEqual(
            upload["signed_url"],
            "https://storage.example/upload?token=temporary",
        )
        create_signed_url.assert_called_once_with(upload["path"])

    def test_vercel_signed_upload_accepts_code_files(self):
        with patch(
            "chat.views.default_storage.create_signed_upload_url",
            return_value={"signed_url": "https://storage.example/upload?token=code"},
            create=True,
        ):
            response = self.client.post(
                reverse("create_attachment_upload_urls"),
                '{"files":[{"name":"main.py","size":20}]}',
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["uploads"][0]["path"].endswith(".py"))

    def test_signed_uploads_are_analyzed_without_sending_file_bytes_to_vercel(self):
        path = f"chat_attachments/pending/{self.user.pk}/{'a' * 32}.txt"
        with patch(
            "chat.views.default_storage.open",
            return_value=ContentFile(b"Signed upload document text"),
        ), patch(
            "chat.views.get_ai_response",
            return_value=iter(["Analyzed."]),
        ) as ai_call:
            response = self.client.post(
                reverse("send_message"),
                {
                    "message": "",
                    "attachments": [{"path": path, "name": "notes.txt"}],
                },
                content_type="application/json",
            )
            body = b"".join(response.streaming_content).decode("utf-8")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(body, "Analyzed.")
        self.assertIn("Signed upload document text", ai_call.call_args.args[0])
        user_message = Message.objects.get(id=response["X-User-Message-ID"])
        self.assertEqual(user_message.attachment.name, path)

    def test_multiple_audio_attachments_are_analyzed_together(self):
        first_audio = SimpleUploadedFile(
            "first.wav",
            b"RIFF1234WAVEfirst",
            content_type="audio/wav",
        )
        second_audio = SimpleUploadedFile(
            "second.wav",
            b"RIFF1234WAVEsecond",
            content_type="audio/wav",
        )

        with patch("chat.views.get_ai_response", return_value=iter(["Reviewed."])) as ai_call:
            response = self.client.post(
                reverse("send_message"),
                {"message": "", "attachments": [first_audio, second_audio]},
            )
            body = b"".join(response.streaming_content).decode("utf-8")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(body, "Reviewed.")
        self.assertEqual(
            [audio["data"] for audio in ai_call.call_args.kwargs["audio_data_list"]],
            [b"RIFF1234WAVEfirst", b"RIFF1234WAVEsecond"],
        )
        self.assertIn("Analyze every attached file", ai_call.call_args.args[0])
