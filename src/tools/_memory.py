from __future__ import annotations


def validate_memory_target(args: dict, key_param: str = "memory_key") -> str | None:
    """Check that `target` and its destination key argument agree.

    The key must be given when target is 'session_memory', and must not be given
    when target is 'return_value' (also the default when target is omitted).
    Otherwise a call that forgets `target` would ignore the key and return the
    full result inline. An empty-string key counts as not given.

    Returns an error string for the model, or None when the arguments are fine.
    Call this before doing any work, so a rejected call has no side effects.
    """
    target = args.get("target", "return_value")
    key = args.get(key_param)

    if target == "session_memory" and not key:
        return f"Error: '{key_param}' is required when target is 'session_memory'."
    if target == "return_value" and key:
        given = "is" if "target" in args else "was omitted, so it defaults to"
        return (
            f"Error: '{key_param}' was provided but target {given} 'return_value'. "
            f"To write to session memory, set target='session_memory'. "
            f"To get the result inline, omit '{key_param}'."
        )
    return None


def ensure_session_memory(session_data: dict) -> dict:
    """Return the session memory dict, creating it if absent."""
    memory = session_data.get("memory")
    if not isinstance(memory, dict):
        memory = {}
        session_data["memory"] = memory
    return memory
