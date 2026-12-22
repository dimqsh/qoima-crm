from core.permissions import EmployeePermissions, IsSuperAdmin
from core.views import BasePermissionMixin, BaseSerializerMixin
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from src.employees.models import Employee
from src.employees.serializers import (
    EmployeeCreateSerializer,
    EmployeeSerializer,
    EmployeeUpdateSerializer,
)
from src.users.serializers import SetPasswordSerializer


class EmployeeViewSet(
    BaseSerializerMixin,
    BasePermissionMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Employee.objects.all()
    serializer_class = EmployeeSerializer
    permission_classes = [EmployeePermissions]
    pagination_class = None
    serializers = {
        "create": EmployeeCreateSerializer,
        "update": EmployeeUpdateSerializer,
        "partial_update": EmployeeUpdateSerializer,
        "set_password": SetPasswordSerializer,
    }
    permissions = {
        # Only superadmins may set another person's password; employee
        # permission flags never grant this.
        "set_password": [IsSuperAdmin],
    }

    def get_queryset(self):
        queryset = Employee.objects.select_related("user")
        if self.action == "list":
            # Removed employees are listed only on request (?archived=true).
            archived = self.request.query_params.get("archived") == "true"
            queryset = queryset.filter(user__is_active=not archived)
        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        employee = serializer.save()
        response_serializer = EmployeeSerializer(
            employee,
            context=self.get_serializer_context(),
        )

        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    def destroy(self, request, *args, **kwargs):
        """Soft delete: the account can no longer log in and leaves the team
        lists, but attendance, tasks and projects linked to it stay intact
        (a real delete would cascade to them)."""
        user = self.get_object().user
        if user.pk == request.user.pk:
            raise ValidationError({"detail": "Нельзя удалить самого себя."})
        self._check_can_manage_account(user)
        user.is_active = False
        user.save(update_fields=["is_active"])
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], url_path="activate")
    def activate(self, request, pk=None):
        employee = self.get_object()
        self._check_can_manage_account(employee.user)
        employee.user.is_active = True
        employee.user.save(update_fields=["is_active"])
        return Response(
            EmployeeSerializer(employee, context=self.get_serializer_context()).data
        )

    def _check_can_manage_account(self, user):
        if (user.is_superuser or user.is_staff) and not self.request.user.is_superuser:
            raise PermissionDenied(
                "Администратора системы может удалить только суперпользователь."
            )

    @action(detail=True, methods=["post"], url_path="set-password")
    def set_password(self, request, pk=None):
        user = self.get_object().user
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data["password"])
        user.save(update_fields=["password"])
        return Response({"detail": "Пароль обновлён."}, status=status.HTTP_200_OK)
