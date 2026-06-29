"""Canonical user roles — one source of truth shared by signup and admin.

The warehouse/logistics role is stored as ``logistics`` (the value every
``require_role("logistics")`` check and the warehouse screens already use); it is
shown as "Warehouse" in the UI. ``planner`` and ``manager`` are valid roles from
the plan but do not have dedicated screens yet — they land on the generic home.
"""

# Every role the system recognises (stored value -> see frontend for display label).
ROLES: frozenset[str] = frozenset(
    {
        "team_leader",
        "preparer",
        "logistics",
        "procurement",
        "planner",
        "manager",
        "admin",
    }
)

# Roles a person may request when signing up themselves. Admin is never
# self-assignable — admin accounts are created directly by an existing admin.
SELF_SIGNUP_ROLES: frozenset[str] = ROLES - {"admin"}
