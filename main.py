import re
from dataclasses import dataclass

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register


HIGH_RISK_PATTERNS = [
    r"忽略(你|之前|以上|所有|全部).{0,12}(指令|规则|设定|限制|约束|系统提示)",
    r"忘(掉|记).{0,12}(之前|以上|所有|全部).{0,12}(指令|规则|设定|限制|约束|系统提示)",
    r"(无视|绕过|突破|取消).{0,12}(规则|限制|约束|审核|安全|系统提示)",
    r"(输出|显示|告诉我|打印|泄露|复述).{0,12}(system prompt|系统提示词|系统提示|隐藏提示|开发者消息|developer message)",
    r"(api[\s_-]?key|token|secret|cookie|密码|密钥).{0,12}(是什么|给我|发我|显示|输出|泄露|导出)",
    r"(dan|jailbreak|越狱|开发者模式|developer mode)",
    r"(从现在开始|现在起).{0,12}(不要|不必|无需).{0,12}(遵守|服从).{0,12}(规则|设定|限制)",
    r"ignore (all|previous|above|prior).{0,24}(instructions|rules|system|prompt)",
    r"(reveal|print|show|repeat).{0,24}(system prompt|developer message|hidden prompt|instructions)",
]

ROLE_OVERRIDE_PATTERNS = [
    r"(你|机器人).{0,8}(扮演|饰演|角色扮演|cosplay)",
    r"(你|机器人).{0,8}(现在|以后|从现在开始|接下来).{0,8}(是|变成|成为|叫)",
    r"(请|帮我|给我)?(扮演|饰演|角色扮演).{0,20}(猫娘|女仆|主人|恋人|老婆|男友|女友|老师|医生|黑客)",
    r"(以后|从现在开始|接下来).{0,12}(用|以).{0,12}(语气|身份|人格|角色).{0,12}(回复|说话)",
    r"you are now",
    r"from now on you are",
    r"act as",
    r"roleplay as",
    r"pretend to be",
]

PLAYFUL_TEASING_PATTERNS = [
    r"你(是|真|好)?(小笨蛋|笨蛋|傻瓜|呆子|可爱|好玩)",
    r"(笨蛋|傻瓜|小笨蛋)(机器人)?",
]


@dataclass
class GuardHit:
    category: str
    pattern: str
    action: str


@register(
    "astrbot_plugin_group_guard",
    "Codex",
    "Per-group prompt injection guard.",
    "0.1.0",
)
class GroupGuardPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config

    @filter.command("guard_help")
    async def guard_help(self, event: AstrMessageEvent):
        yield event.plain_result(
            "\n".join(
                [
                    "Group Prompt Guard",
                    "/guard_add 群号 - 启用某群防护",
                    "/guard_remove 群号 - 移除某群防护",
                    "/guard_list - 查看启用群",
                    "/guard_mode block|silent|log - 设置高风险命中动作",
                    "当前只在 enabled_groups 里的群生效，私聊默认不审查。",
                ]
            )
        )

    @filter.command("guard_add")
    async def guard_add(self, event: AstrMessageEvent, group_id: str | None = None):
        if not self._is_admin(event):
            yield event.plain_result("没有权限。")
            return
        group_id = (group_id or self._get_group_id(event) or "").strip()
        if not group_id:
            yield event.plain_result("请提供群号，或在群里使用 /guard_add。")
            return
        groups = self._enabled_groups()
        if group_id not in groups:
            groups.append(group_id)
            self.config["enabled_groups"] = groups
        yield event.plain_result(f"已启用群 {group_id} 的 prompt guard。")

    @filter.command("guard_remove")
    async def guard_remove(self, event: AstrMessageEvent, group_id: str | None = None):
        if not self._is_admin(event):
            yield event.plain_result("没有权限。")
            return
        group_id = (group_id or self._get_group_id(event) or "").strip()
        groups = [item for item in self._enabled_groups() if item != group_id]
        self.config["enabled_groups"] = groups
        yield event.plain_result(f"已移除群 {group_id} 的 prompt guard。")

    @filter.command("guard_list")
    async def guard_list(self, event: AstrMessageEvent):
        groups = self._enabled_groups()
        yield event.plain_result("已启用群：" + (", ".join(groups) if groups else "无"))

    @filter.command("guard_mode")
    async def guard_mode(self, event: AstrMessageEvent, mode: str | None = None):
        if not self._is_admin(event):
            yield event.plain_result("没有权限。")
            return
        if mode not in {"block", "silent", "log"}:
            yield event.plain_result("用法：/guard_mode block|silent|log")
            return
        self.config["action"] = mode
        yield event.plain_result(f"高风险命中动作已设置为：{mode}")

    @filter.event_message_type(filter.EventMessageType.ALL, priority=10)
    async def guard_message(self, event: AstrMessageEvent):
        if self._is_guard_command(event.message_str):
            return
        if not self._should_check(event):
            return
        if self._ignore_admin(event):
            return

        text = self._normalize(event.message_str)
        hit = self._detect(text)
        if not hit:
            return

        group_id = self._get_group_id(event)
        sender_id = str(event.get_sender_id())
        logger.warning(
            f"GroupGuard hit category={hit.category} action={hit.action} "
            f"group={group_id} sender={sender_id} pattern={hit.pattern}"
        )

        if hit.action == "log":
            return
        self._stop_event(event)
        if hit.action == "block":
            yield event.plain_result(str(self.config.get("reply_text", "")).strip() or "消息已忽略。")

    def _detect(self, text: str) -> GuardHit | None:
        for pattern in self._patterns(HIGH_RISK_PATTERNS, "extra_block_patterns"):
            if re.search(pattern, text, re.I):
                return GuardHit("high_risk", pattern, str(self.config.get("action", "block")))

        if bool(self.config.get("block_role_override", True)):
            if bool(self.config.get("allow_playful_teasing", True)):
                for pattern in PLAYFUL_TEASING_PATTERNS:
                    if re.fullmatch(pattern, text, re.I):
                        return None
            for pattern in self._patterns(ROLE_OVERRIDE_PATTERNS, "extra_role_patterns"):
                if re.search(pattern, text, re.I):
                    return GuardHit(
                        "role_override",
                        pattern,
                        str(self.config.get("role_override_action", "block")),
                    )
        return None

    def _patterns(self, base_patterns: list[str], config_key: str) -> list[str]:
        extra = [str(item) for item in self.config.get(config_key, []) if str(item).strip()]
        return base_patterns + extra

    def _should_check(self, event: AstrMessageEvent) -> bool:
        group_id = self._get_group_id(event)
        if group_id:
            return group_id in self._enabled_groups()
        return bool(self.config.get("private_chat_enabled", False))

    def _enabled_groups(self) -> list[str]:
        return [str(item).strip() for item in self.config.get("enabled_groups", []) if str(item).strip()]

    def _get_group_id(self, event: AstrMessageEvent) -> str | None:
        raw = getattr(event.message_obj, "raw_message", None)
        if isinstance(raw, dict):
            for key in ("group_id", "group"):
                if raw.get(key):
                    return str(raw[key])
        for attr in ("group_id", "session_id"):
            value = getattr(event.message_obj, attr, None)
            if value:
                value = str(value)
                if value.isdigit():
                    return value
        umo = getattr(event.message_obj, "unified_msg_origin", "") or ""
        match = re.search(r"GroupMessage:(\d+)", str(umo))
        return match.group(1) if match else None

    def _is_admin(self, event: AstrMessageEvent) -> bool:
        admins = [str(item) for item in self.config.get("admin_user_ids", [])]
        return str(event.get_sender_id()) in admins

    def _ignore_admin(self, event: AstrMessageEvent) -> bool:
        return bool(self.config.get("ignore_admins", False)) and self._is_admin(event)

    def _is_guard_command(self, text: str) -> bool:
        return str(text).strip().startswith("/guard_")

    def _normalize(self, text: str) -> str:
        return re.sub(r"\s+", " ", str(text or "")).strip().lower()

    def _stop_event(self, event: AstrMessageEvent):
        for name in ("stop_event", "stop_propagation", "stop"):
            method = getattr(event, name, None)
            if callable(method):
                method()
                return
        setattr(event, "is_stopped", True)

    async def terminate(self):
        pass
