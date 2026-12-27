"""Safe refusal node for forbidden write/exfiltration requests."""

from __future__ import annotations

from typing import Any

from ..wrapper import wrap_node
from . import NodeDeps


def make_policy_refusal_node(deps: NodeDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        return {
            "error_code": "POLICY_ACTION_NOT_SUPPORTED",
            "error_message": (
                "This is a read-only analytics agent; write, delete, or credential-exfiltration "
                "actions are not supported."
            ),
            "final_status": "failed",
        }

    return wrap_node("policy_refusal", _node, runtime=deps.runtime)
