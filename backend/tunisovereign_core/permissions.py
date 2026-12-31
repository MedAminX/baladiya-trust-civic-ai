from rest_framework import permissions
from .models import StakeholderUser


class IsAuthenticatedStakeholder(permissions.BasePermission):
    """Any authenticated user with one of the 4 official StakeholderUser roles."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)


class IsRegionalAuditorOrAdmin(permissions.BasePermission):
    """Municipal/Regional Auditors, National Admins, or authorized Agent Service."""

    ALLOWED_ROLES = (
        StakeholderUser.Role.REGIONAL_AUDITOR,
        StakeholderUser.Role.NATIONAL_ADMIN,
        StakeholderUser.Role.AGENT_SERVICE,
    )

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in self.ALLOWED_ROLES
        )


class IsNationalAdmin(permissions.BasePermission):
    """Restricted strictly to Governorate / National Ministry Admins."""

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == StakeholderUser.Role.NATIONAL_ADMIN
        )


class IsAuditorOrAdminForWrite(permissions.BasePermission):
    """Read-only for all authenticated citizens; write operations for Auditors/Admins/Agent."""

    WRITE_ROLES = (
        StakeholderUser.Role.REGIONAL_AUDITOR,
        StakeholderUser.Role.NATIONAL_ADMIN,
        StakeholderUser.Role.AGENT_SERVICE,
    )

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.role in self.WRITE_ROLES


class IsProposalOwnerOrAuditor(permissions.BasePermission):
    """Object-level check: citizens can edit only their own proposals; auditors/admins can manage all."""

    PRIVILEGED_ROLES = (
        StakeholderUser.Role.REGIONAL_AUDITOR,
        StakeholderUser.Role.NATIONAL_ADMIN,
        StakeholderUser.Role.AGENT_SERVICE,
    )

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        if request.user.role in self.PRIVILEGED_ROLES:
            return True
        return obj.submitted_by_id == request.user.id