"""Agent roles: prompts, tool sets, sandbox flags and the spec builder."""

from tinycua.roles.registry import ROLES, Role, RoleContext, RoleError, build_spec

__all__ = ["ROLES", "Role", "RoleContext", "RoleError", "build_spec"]
