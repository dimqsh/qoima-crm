from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient, APIRequestFactory

from src.employees.models import Employee
from src.employees.serializers import EmployeeSerializer


class EmployeeSalaryVisibilityTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.viewer = get_user_model().objects.create_user(
            username="viewer",
            email="viewer@example.com",
            password="password",
        )
        self.viewer_employee = Employee.objects.create(
            user=self.viewer,
            role="Manager",
            salary="200000.00",
        )
        target_user = get_user_model().objects.create_user(
            username="target",
            email="target@example.com",
            password="password",
        )
        self.target_employee = Employee.objects.create(
            user=target_user,
            role="Sales",
            salary="100000.00",
        )

    def test_employee_management_permissions_can_see_salary(self):
        for permission in ("employees_can_create", "employees_can_update"):
            with self.subTest(permission=permission):
                setattr(self.viewer_employee, permission, True)
                self.viewer_employee.save(update_fields=(permission,))

                data = self._serialize_for(self.viewer)

                self.assertEqual(data["salary"], "100000.00")

                setattr(self.viewer_employee, permission, False)
                self.viewer_employee.save(update_fields=(permission,))

    def test_regular_employee_cannot_see_salary(self):
        data = self._serialize_for(self.viewer)

        self.assertEqual(data["salary"], "***")

    def _serialize_for(self, user):
        request = self.factory.get("/api/employees/")
        request.user = user
        return EmployeeSerializer(
            self.target_employee,
            context={"request": request},
        ).data


class EmployeeSetPasswordTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        self.api = APIClient()
        self.superuser = get_user_model().objects.create_superuser(
            username="root",
            email="root@example.com",
            password="root-password",
        )
        self.manager = get_user_model().objects.create_user(
            username="manager",
            email="manager@example.com",
            password="manager-password",
        )
        Employee.objects.create(
            user=self.manager,
            role="Manager",
            salary="100000.00",
            employees_can_create=True,
            employees_can_update=True,
            employees_can_delete=True,
        )
        self.target_user = get_user_model().objects.create_user(
            username="worker",
            email="worker@example.com",
            password="old-password",
        )
        self.target = Employee.objects.create(
            user=self.target_user,
            role="Worker",
            salary="100000.00",
        )

    def url(self):
        return f"/api/employees/{self.target.id}/set-password/"

    def test_superuser_changes_employee_password(self):
        self.api.force_authenticate(self.superuser)

        response = self.api.post(
            self.url(), {"password": "new-secret-123"}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        self.target_user.refresh_from_db()
        self.assertFalse(self.target_user.check_password("old-password"))
        self.assertTrue(self.target_user.check_password("new-secret-123"))

    def test_new_password_works_for_login(self):
        self.api.force_authenticate(self.superuser)
        self.api.post(self.url(), {"password": "new-secret-123"}, format="json")
        self.api.force_authenticate(None)

        response = self.api.post(
            "/api/users/login-via-email/",
            {"email": "worker@example.com", "password": "new-secret-123"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)

    def test_employee_with_all_flags_cannot_change_password(self):
        self.api.force_authenticate(self.manager)

        response = self.api.post(
            self.url(), {"password": "new-secret-123"}, format="json"
        )

        self.assertEqual(response.status_code, 403)
        self.target_user.refresh_from_db()
        self.assertTrue(self.target_user.check_password("old-password"))

    def test_anonymous_cannot_change_password(self):
        response = self.api.post(
            self.url(), {"password": "new-secret-123"}, format="json"
        )

        self.assertEqual(response.status_code, 401)

    def test_short_password_is_rejected(self):
        self.api.force_authenticate(self.superuser)

        response = self.api.post(self.url(), {"password": "short"}, format="json")

        self.assertEqual(response.status_code, 400)
        self.target_user.refresh_from_db()
        self.assertTrue(self.target_user.check_password("old-password"))


class EmployeeDeleteTests(TestCase):
    def setUp(self):
        self.admin = self._employee("admin", employees_can_delete=True)
        self.regular = self._employee("regular")
        self.target = self._employee("target")
        self.client = APIClient()

    def _employee(self, name, **flags):
        user = get_user_model().objects.create_user(
            username=name,
            email=f"{name}@example.com",
            password="password",
            role="employee",
            telegram_id=abs(hash(name)) % 10**9,
        )
        return Employee.objects.create(user=user, role="Dev", salary="1.00", **flags)

    def _ids(self, url):
        return [row["id"] for row in self.client.get(url).data]

    def _delete(self, employee, by):
        self.client.force_authenticate(by.user)
        return self.client.delete(f"/api/employees/{employee.id}/")

    def test_removed_employee_leaves_lists_but_history_stays(self):
        from src.attendance.models import AttendanceRecord

        record = AttendanceRecord.objects.create(
            user=self.target.user, date="2026-12-18", status="present"
        )

        response = self._delete(self.target, by=self.admin)

        self.assertEqual(response.status_code, 204)
        self.assertNotIn(self.target.id, self._ids("/api/employees/"))
        self.assertEqual(self._ids("/api/employees/?archived=true"), [self.target.id])
        users = self.client.get("/api/users/?role=employee").data
        users = users["results"] if isinstance(users, dict) else users
        self.assertNotIn(self.target.user_id, [u["id"] for u in users])
        self.assertTrue(AttendanceRecord.objects.filter(id=record.id).exists())

    def test_removed_employee_loses_access_everywhere(self):
        from src.telegram_bot.services.handler import TelegramBotService

        credentials = {"email": "target@example.com", "password": "password"}
        anonymous = APIClient()
        token = anonymous.post("/api/users/login-via-email/", credentials).data["access"]
        self._delete(self.target, by=self.admin)

        login = anonymous.post("/api/users/login-via-email/", credentials)
        anonymous.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        with_old_token = anonymous.get("/api/users/profile/")

        self.assertEqual(login.status_code, 400)
        self.assertEqual(with_old_token.status_code, 401)
        self.assertIsNone(
            TelegramBotService()._user({"id": self.target.user.telegram_id})
        )

    def test_removed_employee_can_be_restored(self):
        self._delete(self.target, by=self.admin)

        response = self.client.post(f"/api/employees/{self.target.id}/activate/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.target.id, self._ids("/api/employees/"))

    def test_only_those_with_the_permission_can_remove(self):
        self.assertEqual(self._delete(self.target, by=self.regular).status_code, 403)
        self.assertEqual(
            self.client.post(f"/api/employees/{self.target.id}/activate/").status_code, 403
        )
        self.target.user.refresh_from_db()
        self.assertTrue(self.target.user.is_active)

    def test_cannot_remove_yourself_or_a_superuser(self):
        self.assertEqual(self._delete(self.admin, by=self.admin).status_code, 400)
        self.target.user.is_superuser = True
        self.target.user.save(update_fields=["is_superuser"])
        self.assertEqual(self._delete(self.target, by=self.admin).status_code, 403)
