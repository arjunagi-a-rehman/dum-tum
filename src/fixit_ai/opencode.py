import json
import sys

def _all_policy_values(value, required) -> bool:
    if isinstance(value, dict):
        return bool(value) and all(_all_policy_values(item, required) for item in value.values())
    if isinstance(required, bool):
        return value is required
    return value == required


def _nested_policies_are_safe(value) -> bool:
    if isinstance(value, list):
        return all(_nested_policies_are_safe(item) for item in value)
    if not isinstance(value, dict):
        return True
    for key, item in value.items():
        if key == "permission" and not _all_policy_values(item, "deny"):
            return False
        if key == "tools" and not _all_policy_values(item, False):
            return False
        if not _nested_policies_are_safe(item):
            return False
    return True


def cmd_opencode_config_deny() -> int:
    try:
        config = json.load(sys.stdin)
    except (json.JSONDecodeError, TypeError):
        return 1
    if not isinstance(config, dict) or config.get("plugin") != []:
        return 1
    permissions = config.get("permission")
    tools = config.get("tools")
    if not isinstance(permissions, dict) or permissions.get("*") != "deny":
        return 1
    if not isinstance(tools, dict) or tools.get("*") is not False:
        return 1
    if not _all_policy_values(permissions, "deny") or not _all_policy_values(tools, False):
        return 1
    if any(scope in config and not isinstance(config[scope], dict) for scope in ("agent", "mode")):
        return 1
    if not _nested_policies_are_safe(config):
        return 1
    return 0
