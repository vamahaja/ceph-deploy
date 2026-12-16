"""Data models of a provisioned cluster.

Only :class:`RolesContainer` is needed by the providers so far; the node and
cluster models arrive with the SSH support.
"""

from typing import Any, Iterable, Iterator, List, Union

from ceph_deploy.exceptions import ValidationError

POOL_ROLE = "pool"


class RolesContainer:
    """Ordered list of unique role names of a node.

    A node without any role carries the single placeholder role ``pool``
    (as in cephci); the placeholder is dropped as soon as real roles are added
    through :meth:`update_role`. Comparing the container with a string using
    ``==`` checks whether that role is present, like the ``in`` operator;
    comparing it with another container or an iterable of roles compares the
    sets of roles.
    """

    def __init__(self, roles: Union[str, Iterable[str], None] = None) -> None:
        """Create the container.

        Args:
            roles: A role name, an iterable of role names or None.

        Raises:
            ValidationError: If a role is not a non-empty string.
        """
        self._roles: List[str] = []
        if isinstance(roles, str):
            roles = [roles]
        self.extend(roles or [])
        if not self._roles:
            self._roles.append(POOL_ROLE)

    @staticmethod
    def _check(role: Any) -> str:
        """Return the stripped role or raise if it is not a usable name."""
        if not isinstance(role, str) or not role.strip():
            raise ValidationError("A node role must be a non-empty string")
        return role.strip()

    def append(self, role: str) -> None:
        """Add a role unless it is already present."""
        role = self._check(role)
        if role not in self._roles:
            self._roles.append(role)

    def extend(self, roles: Iterable[str]) -> None:
        """Add several roles, keeping the first-seen order."""
        for role in roles:
            self.append(role)

    def remove(self, role: str) -> None:
        """Remove a role; raises ValueError when it is not present."""
        self._roles.remove(role)

    def update_role(self, roles: Iterable[str]) -> None:
        """Add roles and drop the ``pool`` placeholder."""
        if POOL_ROLE in self._roles:
            self._roles.remove(POOL_ROLE)
        self.extend(roles)

    def clear(self) -> None:
        """Reset to the ``pool`` placeholder."""
        self._roles = [POOL_ROLE]

    def to_list(self, exclude_pool: bool = False) -> List[str]:
        """Return a copy of the roles, optionally without ``pool``."""
        if exclude_pool:
            return [role for role in self._roles if role != POOL_ROLE]
        return list(self._roles)

    def __contains__(self, role: object) -> bool:
        return role in self._roles

    def __iter__(self) -> Iterator[str]:
        return iter(self._roles)

    def __len__(self) -> int:
        return len(self._roles)

    def __getitem__(self, key):
        return self._roles[key]

    def __eq__(self, other: object) -> bool:
        if isinstance(other, str):
            return other in self._roles
        if isinstance(other, RolesContainer):
            return set(self._roles) == set(other._roles)
        if isinstance(other, (list, tuple, set, frozenset)):
            return set(self._roles) == set(other)
        return NotImplemented

    __hash__ = None  # type: ignore[assignment]

    def __repr__(self) -> str:
        return f"RolesContainer({self._roles!r})"
