from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory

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
