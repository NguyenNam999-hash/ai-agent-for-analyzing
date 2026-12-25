"""Central role and permission definitions.

Both template roles currently receive the same permissions. Future features can
grant different permission sets here without touching route handlers.
"""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    MANAGER = "manager"


Permission = str

PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(
        {"dashboard:view", "account:read", "account:change_password", "analytics:read", "analytics:run"}
    ),
    Role.MANAGER: frozenset(
        {"dashboard:view", "account:read", "account:change_password", "analytics:read", "analytics:run"}
    ),
}

DEFAULT_SIGNUP_ROLE = Role.MANAGER


def permissions_for(role: Role | str) -> frozenset[Permission]:
    try:
        resolved = Role(role)
    except ValueError:
        return frozenset()
    return PERMISSIONS.get(resolved, frozenset())


def role_has_permission(role: Role | str, permission: Permission) -> bool:
    return permission in permissions_for(role)
