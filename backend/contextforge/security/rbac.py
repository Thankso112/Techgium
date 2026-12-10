"""RBAC roles, permissions, token auth registry, and multi-agent branch isolation."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from enum import StrEnum

from fastapi import Depends, Header, HTTPException, status


class Role(StrEnum):
    """ContextForge RBAC roles."""

    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"
    AGENT = "agent"


class Permission(StrEnum):
    """Fine-grained endpoint permissions."""

    SESSION_CREATE = "session:create"
    SESSION_READ = "session:read"
    BRANCH_CREATE = "branch:create"
    BRANCH_SWITCH = "branch:switch"
    COMMIT_WRITE = "commit:write"
    NODE_INSPECT = "node:inspect"
    NODE_EDIT = "node:edit"
    NODE_TRIM_EXPAND = "node:trim_expand"
    MERGE_EXECUTE = "merge:execute"
    ROLLBACK_EXECUTE = "rollback:execute"
    CONTEXT_RECONSTRUCT = "context:reconstruct"
    AUDIT_READ = "audit:read"
    STATE_EXPORT = "state:export"
    STATE_IMPORT = "state:import"
    PRIVACY_SCAN = "privacy:scan"
    PRIVACY_PURGE = "privacy:purge"
    PRIVACY_VERIFY = "privacy:verify"
    QUARANTINE_CONFIRM = "quarantine:confirm"
    AGENT_REGISTER = "agent:register"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.EDITOR: frozenset(
        {
            Permission.SESSION_CREATE,
            Permission.SESSION_READ,
            Permission.BRANCH_CREATE,
            Permission.BRANCH_SWITCH,
            Permission.COMMIT_WRITE,
            Permission.NODE_INSPECT,
            Permission.NODE_EDIT,
            Permission.NODE_TRIM_EXPAND,
            Permission.MERGE_EXECUTE,
            Permission.ROLLBACK_EXECUTE,
            Permission.CONTEXT_RECONSTRUCT,
            Permission.AUDIT_READ,
            Permission.STATE_EXPORT,
            Permission.PRIVACY_SCAN,
            Permission.PRIVACY_PURGE,
            Permission.PRIVACY_VERIFY,
            Permission.QUARANTINE_CONFIRM,
        }
    ),
    Role.VIEWER: frozenset(
        {
            Permission.SESSION_READ,
            Permission.NODE_INSPECT,
            Permission.CONTEXT_RECONSTRUCT,
            Permission.AUDIT_READ,
            Permission.STATE_EXPORT,
            Permission.PRIVACY_VERIFY,
        }
    ),
    Role.AGENT: frozenset(
        {
            Permission.SESSION_READ,
            Permission.COMMIT_WRITE,
            Permission.NODE_INSPECT,
            Permission.CONTEXT_RECONSTRUCT,
        }
    ),
}


@dataclass(frozen=True)
class AuthContext:
    """Authenticated principal attached to every request."""

    actor_id: str
    role: Role
    agent_branch: str | None = None

    def has_permission(self, perm: Permission) -> bool:
        return perm in ROLE_PERMISSIONS[self.role]


class AuthManager:
    """In-memory token -> AuthContext registry supporting RBAC and multi-agent branch binding."""

    def __init__(self) -> None:
        self._tokens: dict[str, AuthContext] = {}
        # Agent ID -> dedicated branch name in multi-agent mode
        self._agent_branches: dict[str, str] = {}

    def issue_token(
        self,
        actor_id: str,
        role: Role,
        *,
        token: str | None = None,
        agent_branch: str | None = None,
    ) -> str:
        tok = token or f"cf_{secrets.token_urlsafe(24)}"
        ctx = AuthContext(actor_id=actor_id, role=role, agent_branch=agent_branch)
        self._tokens[tok] = ctx
        if role == Role.AGENT and agent_branch:
            self._agent_branches[actor_id] = agent_branch
        return tok

    def authenticate(self, token: str | None) -> AuthContext:
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing authentication token",
            )
        ctx = self._tokens.get(token)
        if ctx is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token",
            )
        return ctx

    def get_agent_branch(self, agent_id: str) -> str | None:
        return self._agent_branches.get(agent_id)


def extract_token(
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
) -> str | None:
    """Extract bearer token or X-API-Key header."""
    if x_api_key:
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def enforce_branch_scope(auth: AuthContext, requested_branch: str | None) -> str | None:
    """In multi-agent mode, agents are strictly confined to their dedicated branch for writes."""
    if auth.role == Role.AGENT and auth.agent_branch:
        if requested_branch is not None and requested_branch != auth.agent_branch:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Agent '{auth.actor_id}' is confined to branch '{auth.agent_branch}' "
                    f"and cannot write to '{requested_branch}'"
                ),
            )
        return auth.agent_branch
    return requested_branch


def require_permission(perm: Permission):
    """FastAPI dependency factory enforcing RBAC permission on every endpoint."""

    def _checker(
        token: str | None = Depends(extract_token),
        auth_manager: AuthManager = Depends(get_auth_manager_placeholder),
    ) -> AuthContext:
        ctx = auth_manager.authenticate(token)
        if not ctx.has_permission(perm):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{ctx.role.value}' lacks permission '{perm.value}'",
            )
        return ctx

    return _checker


def get_auth_manager_placeholder() -> AuthManager:
    """Overridden via app.dependency_overrides in create_app."""
    raise RuntimeError("AuthManager dependency not wired")
