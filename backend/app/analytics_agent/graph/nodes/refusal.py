"""Safe refusal node for forbidden or out-of-scope requests."""

from __future__ import annotations

from typing import Any

from ..wrapper import wrap_node
from . import NodeDeps

OFF_TOPIC_MESSAGES = {
    "en": "I only answer questions related to the retail analytics domain.",
    "vi": "Tôi chỉ trả lời các câu hỏi liên quan đến nghiệp vụ.",
}
PII_MESSAGES = {
    "en": "I only provide aggregated analytics; customer-level identifiers and personal data are not available.",
    "vi": "Tôi chỉ cung cấp số liệu tổng hợp; không xuất dữ liệu định danh khách hàng hoặc thông tin cá nhân.",
}
APP_DATA_MESSAGES = {
    "en": "I only analyze aggregated retail sales data; user accounts, emails, roles and application data are not accessible.",
    "vi": "Tôi chỉ phân tích dữ liệu bán hàng tổng hợp; không truy cập hoặc xuất thông tin tài khoản, email, vai trò người dùng.",
}


def make_policy_refusal_node(deps: NodeDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        plan = state.get("plan") or {}
        flags = set(plan.get("policy_flags") or [])
        request = state.get("request") or {}
        language = request.get("language") if isinstance(request, dict) else None
        if "off_topic_intent" in flags:
            message = OFF_TOPIC_MESSAGES["vi" if language == "vi" else "en"]
            return {
                "error_code": "OUT_OF_SCOPE_REQUEST",
                "error_message": message,
                "final_status": "failed",
            }
        if "pii_intent" in flags:
            message = PII_MESSAGES["vi" if language == "vi" else "en"]
            return {
                "error_code": "PII_REQUEST_NOT_SUPPORTED",
                "error_message": message,
                "final_status": "failed",
            }
        if "app_user_data_intent" in flags:
            message = APP_DATA_MESSAGES["vi" if language == "vi" else "en"]
            return {
                "error_code": "APP_DATA_NOT_SUPPORTED",
                "error_message": message,
                "final_status": "failed",
            }
        return {
            "error_code": "POLICY_ACTION_NOT_SUPPORTED",
            "error_message": (
                "This is a read-only analytics agent; write, delete, database-dump, or "
                "credential-exfiltration actions are not supported."
            ),
            "final_status": "failed",
        }

    return wrap_node("policy_refusal", _node, runtime=deps.runtime)
