# Group Prompt Guard

Per-group prompt injection guard for AstrBot.

## What It Does

- Only protects configured groups by default.
- Private chats are not checked unless enabled.
- Blocks high-risk prompt injection attempts.
- Optionally blocks role override attempts such as "you are now..." or "play as...".
- Allows playful teasing such as "you are silly" by default.

## Commands

```text
/guard_help
/guard_add 902395283
/guard_remove 902395283
/guard_list
/guard_mode block
/guard_mode silent
/guard_mode log
```

## Config

- `enabled_groups`: group IDs to protect.
- `private_chat_enabled`: check private chats.
- `action`: `block`, `silent`, or `log`.
- `block_role_override`: block role/persona hijacking.
- `role_override_action`: action for role override hits.
- `ignore_admins`: let configured admins bypass.
