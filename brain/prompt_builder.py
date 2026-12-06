"""
Prompt builder.
"""

from brain.message import Message, StructuredChatPrompt
from brain.ports import VisionContextLike

from brain.system import SystemPrompt
from brain.personality import Personality
from brain.context_loader import ContextLoader

from brain.agent_mode import is_agent_tick, is_intent_probe
from brain.persona import AGENT_VOICE

from brain.prompt_sections import (
    ACCESSIBILITY_TREE,
    ACTION_HISTORY,
    AGENT_RULES,
    CURRENT_APP,
    DEVICE_STATE,
    INTENT_RULES,
    LAST_ACTION_ERROR,
    PLAN,

    SYSTEM,
    PERSONALITY,
    PERSONA,
    CONTEXT,
    HOST_ENVIRONMENT,
    TIME,
    MEMORY,
    VISION,
    HISTORY,
    USER,
    IDENTITY,
    STYLE,
    TOOLS,
    CAPABILITIES,
    TOOL_RESULTS,
)


class PromptBuilder:

    def __init__(
        self,
        system: SystemPrompt | None = None,
        personality: Personality | None = None,
        context_loader: ContextLoader | None = None,
        *,
        structured_chat: bool = False,
    ):

        self.system = system or SystemPrompt()
        self.personality = personality or Personality()
        self.context_loader = context_loader or ContextLoader()
        self.structured_chat = structured_chat


    def _build_system(self):

        text = self.system.load()

        if not text:
            return []

        return [
            SYSTEM,
            text,
        ]


    def _build_personality(self):

        text = self.personality.load()

        if not text:
            return []

        return [
            PERSONALITY,
            text,
        ]


    def _build_persona(self, persona: str | None = None):
        """
        Who Aura is being on this turn, as a finished paragraph.

        Arrives rendered from the persona layer, exactly as `style` and
        `identity` do, so the builder never imports it and a caller with
        no persona pays nothing. The paragraph is the per-turn part of
        the contract: the pronoun register this conversation settled on,
        the mode this message calls for, and the dials - the parts of
        `prompts/personality.md` that change from turn to turn.

        Sits directly under PERSONALITY, because it is that description
        refined to this turn, and it is in the system slot so every
        provider - including a fallback reached mid-conversation - is
        handed the same person.
        """

        text = (persona or "").strip()

        if not text:
            return []

        return [
            PERSONA,
            text,
        ]

    def _build_contexts(self, contexts):

        loaded = self.context_loader.load(contexts)

        if not loaded:
            return []

        section = [CONTEXT]

        section.extend(loaded)

        return section


    def _build_host_environment(self, host_environment=None):
        """
        Physical machine environment facts.
        """
        if not host_environment:
            return []

        section = [HOST_ENVIRONMENT]
        for line in host_environment:
            text = str(line).strip()
            if text:
                section.append(text)

        if len(section) == 1:
            return []

        return section


    def _build_time(self, temporal=None):
        """
        When "now" is.

        `temporal` arrives as an already-rendered list of lines, exactly
        as `knowledge` does - the builder never sees a datetime, never
        formats one, and never calls a clock. That last point is what
        makes a prompt reproducible in a test: the time in it came from
        the caller's clock, so a pinned clock produces a pinned prompt.

        Above MEMORY because a recalled line dated "yesterday" cannot be
        read without knowing today's date, and a model that has to guess
        the date will confidently invent one.
        """

        if not temporal:
            return []

        section = [TIME]

        for line in temporal:

            text = str(line).strip()

            if text:
                section.append(text)

        if len(section) == 1:
            return []

        return section


    def _build_memory(self, knowledge=None):
        """
        Facts recalled about the user.

        `knowledge` arrives as already-rendered lines. The builder never
        sees rows, embeddings or scores - retrieval decides what is worth
        remembering, this only decides where it goes in the prompt.
        """

        if not knowledge:
            return []

        section = [MEMORY]

        for line in knowledge:

            text = str(line).strip()

            if text:
                section.append(f"- {text}")

        if len(section) == 1:
            return []

        return section


    def _build_current_app(self, context: dict | None = None):
        """
        Which app is in front of the owner right now.

        Fed by a phone that attaches its foreground-app identity to an
        ordinary chat message - package, label and, when the window-state
        event has named it, the activity. It answers "app gì vậy?" from
        accessibility metadata alone; no screenshot and no vision model
        are involved, which is exactly why it works with pixels off.

        `screen_note`, when the client sends one, is a sentence the
        *device* wrote about what its screen pipeline cannot do (for
        instance that screenshot upload is switched off). It is quoted
        verbatim rather than re-derived here: the reason lives on the
        phone, and inventing one server-side would be fabrication. An
        absent note costs nothing - the section simply stays honest by
        saying only what is known.

        Absent entirely when the context carries no app, so desktop turns
        and older clients produce a prompt identical to before.
        """

        app = (context or {}).get("app") or {}

        if not isinstance(app, dict):
            return []

        package = str(app.get("package") or "").strip()
        label = str(app.get("label") or "").strip()
        activity = str(app.get("activity") or "").strip()
        note = str((context or {}).get("screen_note") or "").strip()

        if not package and not label:
            return []

        lines = [CURRENT_APP]

        if label:
            lines.append(f"Application: {label}")
        if package:
            lines.append(f"Package: {package}")
        if activity:
            lines.append(f"Activity: {activity}")
        if note:
            lines.append(note)

        return lines

    def _build_vision(self, vision: VisionContextLike | None = None):
        """
        What Aura can currently see.

        Reads only `.source` and `.description`, so any object with that
        shape works and brain/ never imports vision/.
        """

        if vision is None:
            return []

        description = getattr(vision, "description", "")

        if not description:
            return []

        source = getattr(vision, "source", "unknown")

        return [
            VISION,
            f"[{source}] {description}",
        ]


    def _build_history(self, history: list[Message]):
        """
        Render history in reading order.

        `history` arrives oldest-first. Ordering is the caller's
        responsibility (see ConversationManager.history), so nothing
        is re-sorted here.
        """

        section = [HISTORY]

        if not history:
            section.append("(No previous conversation)")
            return section

        for msg in history:

            section.append(
                f"{msg.role}: {msg.content}"
            )

        return section


    def _build_user(self, user_message: Message):

        return [
            USER,
            user_message.content,
        ]


    def _build_identity(self, identity: str | None = None):
        """
        Who Aura is, restated after the transcript.

        Arrives finished from the consistency layer, exactly as `style`
        does, so the builder imports neither and a caller with no guard
        pays nothing. Empty for a short conversation, which is why this
        section is absent from most prompts rather than merely short.
        """

        text = (identity or "").strip()

        if not text:
            return []

        return [
            IDENTITY,
            text,
        ]


    def _build_style(self, style: str | None = None):
        """
        How this particular reply should be written.

        Arrives as a finished string from the style layer, so the builder
        never imports it and a caller with no styler pays nothing.
        """

        text = (style or "").strip()

        if not text:
            return []

        return [
            STYLE,
            text,
        ]


    def _build_tools(self, tools: str | None = None):
        """
        What Aura can actually do this turn, and how to ask for it.

        `tools` arrives as finished text from `ToolRunner.catalogue()`,
        which is `describe_tool` over the tools policy currently allows -
        the same description the registry and the CLI show. The builder
        never sees the registry, never learns what a tool is, and no tool
        is described twice.

        Absent when nothing is available, and that is the ordinary case:
        with no tools the prompt is byte-identical to the one Aura built
        before tool calling existed.
        """

        text = (tools or "").strip()

        if not text:
            return []

        return [
            TOOLS,
            "You can run these tools:\n"
            f"\n{text}\n"
            "\n"
            "To run one, reply with nothing but a JSON object:\n"
            '{"tool": "<name>", "arguments": {"<name>": "<value>"}}\n'
            "\n"
            "You will then be shown what it actually returned, and you "
            "write your reply to the user after that.\n"
            "\n"
            "Never tell the user you have done something unless you have "
            "been shown the result of doing it. If a tool fails, say so "
            "plainly - do not describe the outcome you intended.\n"
            "\n"
            "TOOL AWARENESS & CAPABILITIES:\n"
            "- Calculations & Logic Verification: When asked to calculate, execute code, verify algorithms, evaluate math, or parse structured data, actively call `python_sandbox` with the Python code rather than computing mentally or guessing.\n"
            "- Creating New Tools: When asked to build, synthesize, teach, or create a new tool or capability, actively call `create_custom_tool` with tool_name, description, and source_code. Once tested and promoted, the new tool becomes dynamically authorized for immediate use.\n"
            "- System Hardware: When asked about host hardware specs, use `system_information` or `rescan_system_hardware`.\n"
            "\n"
            "Most messages need no tool at all. Reply normally when none "
            "is needed.",
        ]


    def _build_capabilities(self, capabilities: str | None = None):
        """
        Authoritative runtime capability inventory.

        Provides the model with the live status of all system, desktop, vision,
        filesystem, and Android capabilities, their availability, permissions,
        and health states.
        """
        text = (capabilities or "").strip()

        if not text:
            return []

        return [
            CAPABILITIES,
            text,
        ]


    def _build_tool_results(self, tool_results: list[str] | None = None):
        """
        What running a tool actually produced.

        The only thing in this prompt entitled to make Aura say an action
        succeeded. Lines arrive already rendered from the conversation
        layer, which built them from a real ToolResult - a failure is
        written as plainly as a success, because a model shown nothing
        about a failed call will describe the call it meant to make.
        """

        if not tool_results:
            return []

        section = [TOOL_RESULTS]

        for line in tool_results:

            text = str(line).strip()

            if text:
                section.append(text)

        if len(section) == 1:
            return []

        return section


    def _build_agent_prompt(
        self,
        user_message: Message,
        context: dict,
        plan: list[str] | None = None,
        temporal: list[str] | None = None,
    ) -> str:
        """
        One step of the Android device agent.

        Deliberately not the conversational prompt with a section bolted
        on the end. The reply to this is a JSON object that an
        accessibility service parses and executes, so every section that
        exists to make Aura sound like herself - SYSTEM, PERSONALITY,
        MEMORY, VISION, the transcript, the identity anchor, the response
        style - is absent rather than overridden.

        Leaving them in is what produced a prompt asking for warm
        conversational prose and raw JSON in the same breath, and a model
        that reasonably answered with prose (AURA-P0-007). An instruction
        the model has to choose between is worse than one it never saw.

        The persona survives in exactly one place: the `message` field of
        the `complete` action, which is the only text here a person ever
        reads.

        `temporal` is the one section above that this prompt *does* take,
        and the exclusion rule above is what admits it: everything stripped
        here is stripped for existing to make Aura sound like herself, and
        the time is not that. It is a fact about the present, the same
        category as DEVICE STATE, which this prompt has always carried. It
        earns its place because the request arrives in the owner's own
        words - "hôm nay", "today", "tomorrow morning" are ordinary things
        to type - and a model asked to type a date with no date in its
        prompt does not decline, it invents one (section 16).

        `plan` is what stops this prompt asking the model to rederive the
        task on every step. Without it the model gets the screen, the
        request and a list of what has been done, and has to work out what
        remains - ten times over a ten-step task, with a fresh chance each
        time to reach a different answer. It is optional because a request
        the planner cannot parse must leave this prompt exactly as it was.
        """

        import json

        device = context.get("device") or {}
        app = context.get("app") or {}
        tree = context.get("accessibility_tree") or {}
        user_req = context.get("user_request") or user_message.content

        prompt: list[str] = []

        # 1. Device state
        device_state_lines = []
        if app.get("package"):
            device_state_lines.append(f"Package: {app['package']}")
        if app.get("activity"):
            device_state_lines.append(f"Activity: {app['activity']}")
        if device.get("width") and device.get("height"):
            device_state_lines.append(
                f"Dimensions: {device['width']}x{device['height']}"
            )

        if device_state_lines:
            prompt.extend([
                DEVICE_STATE,
                "\n".join(device_state_lines),
            ])

        # 2. Accessibility tree
        prompt.extend([
            ACCESSIBILITY_TREE,
            json.dumps(tree, indent=2),
        ])

        # 2.5 Why the last step did not work. The agent's only channel for
        # learning from a failed action, a repeated no-op, or a reply it
        # could not parse.
        if context.get("last_action_error"):
            prompt.extend([
                LAST_ACTION_ERROR,
                context["last_action_error"],
            ])

        # 2.6 Progress / Completed actions in the current agent loop
        completed_actions = context.get("completed_actions") or context.get("action_history") or []
        if completed_actions:
            action_lines = [f"- {act}" for act in completed_actions]
            prompt.extend([
                ACTION_HISTORY,
                "\n".join(action_lines),
            ])

        # 2.7 What remains, and which step we are on
        if plan:
            prompt.extend([
                PLAN,
                "\n".join(plan),
            ])

        # 2.8 When "now" is.
        #
        # Below the tree rather than beside DEVICE STATE, which is where it
        # belongs by category, because the request text lives in AGENT
        # RULES and a date is needed exactly when that sentence is read.
        # The tree is the largest thing in this prompt; a date placed above
        # it is a date read a long way from its use.
        #
        # `_build_time` is reused rather than re-rendered here, so the
        # section header and the omit-when-empty rule have one definition -
        # and so a deployment with no clock gets a byte-identical prompt,
        # which is the guarantee every optional section here makes.
        prompt.extend(self._build_time(temporal))

        # 3. Agent rules
        prompt.extend([
            AGENT_RULES,
            f'You are operating in Android Agentic Jarvis mode.\n'
            f'The user has requested: "{user_req}".\n\n'
            f'SEARCH & RESULT SELECTION RULES:\n'
            f'1. "search <query>", "search for <query>", and "tìm <query>" mean search for <query>. Never include "search", "search for", or "tìm" in the query text itself.\n'
            f'2. For "open <app> and search <query>": Open app -> Focus search field -> Enter ONLY <query> -> Submit search -> Wait for search results.\n'
            f'3. Entering text is NOT search completion. ALWAYS submit the search and wait for search results page.\n'
            f'4. If user ONLY asked to search, STOP when search results page is visible. NEVER click a result, video, song, channel, link, or suggestion unless explicitly requested.\n'
            f'5. If the user explicitly asks to "pick", "open", "select", or "play" a result ("chọn", "phát", "chơi"), continue after search results are visible.\n'
            f'6. "first result" / "bài hát đầu tiên" means the first actual organic result matching the requested content type.\n'
            f'7. "first song" means select a song/music result, NOT an advertisement, sponsored result, app promotion, playlist, channel, or unrelated result.\n'
            f'8. NEVER select an advertisement or sponsored result when user requests a non-ad result ("not an ad", "không phải quảng cáo"). If the first visible item has "Ad", "Sponsored", "Quảng cáo", or "Được tài trợ", skip it and pick the first matching organic result.\n'
            f'9. Do not click anything beyond what the user\'s request explicitly asks for.\n'
            f'10. Once the requested result has been opened/played/selected successfully, STOP and complete the task immediately.\n\n'
            f'Decide the next action based on the current device state and accessibility tree.\n'
            f'If the requested task is complete or you cannot proceed further, output a "complete" action:\n'
            f'{{\n'
            f'  "action": "complete",\n'
            f'  "message": "<a short completion message {AGENT_VOICE}>"\n'
            f'}}\n'
            f'Otherwise, output exactly one action from the supported set in JSON format:\n'
            f'{{\n'
            f'  "action": "click" | "long_click" | "input_text" | "clear_text" | "scroll" | "scroll_screen" | "back" | "home" | "open_notifications" | "open_quick_settings" | "open_app" | "focus" | "submit",\n'
            f'  "node_id": "<node_id>",\n'
            f'  "text": "<text to input>",\n'
            f'  "direction": "up" | "down" | "left" | "right",\n'
            f'  "package": "<app package to open>"\n'
            f'}}\n'
            f'Only output the raw JSON block without any conversational text.'
        ])




        prompt.extend(
            self._build_user(user_message)
        )

        return "\n\n".join(prompt)


    def _build_intent_prompt(self, user_message: Message) -> str:
        """
        One question: does this message want something done, or said?

        Asked of the model rather than answered by a keyword table on the
        phone, because the alternative fails on the first sentence it was
        not written for. "mở youtube", "put on some music", "can you get
        me into settings" and "what's the weather" have no shared surface
        feature to key on, and a list that grew to cover them would still
        be wrong in the next language somebody types.

        The reply is one word, read by `agent_mode.read_intent`, which
        treats anything ambiguous as conversation.
        """

        return "\n\n".join([
            INTENT_RULES,
            "You are the intent router for an assistant that can operate "
            "the user's Android phone.\n"
            "Classify the user's message below into exactly one label.\n"
            "\n"
            "action        The user is asking you to DO something on the "
            "phone: open or launch an app, tap something, type something, "
            "search inside an app, scroll, play something, or change a "
            "setting.\n"
            "conversation  Anything else: greetings, small talk, questions, "
            "requests for information or an opinion, or anything you can "
            "answer by replying.\n"
            "\n"
            "The message may be in any language. Judge what the user wants "
            "to happen, not which words they used.\n"
            "\n"
            "If you are not sure, answer conversation.\n"
            "\n"
            "Answer with exactly one word: action or conversation.",
            USER,
            user_message.content,
        ])


    def build(
        self,
        history: list[Message],
        user_message: Message,
        contexts=None,
        vision: VisionContextLike | None = None,
        knowledge: list[str] | None = None,
        identity: str | None = None,
        style: str | None = None,
        context: dict | None = None,
        tools: str | None = None,
        tool_results: list[str] | None = None,
        temporal: list[str] | None = None,
        persona: str | None = None,
        plan: list[str] | None = None,
        capabilities: str | None = None,
        host_environment: list[str] | None = None,
    ):
        """
        Render the full prompt.

        Section order is fixed:
            SYSTEM, PERSONALITY, PERSONA, TOOLS, CONTEXT, HOST_ENVIRONMENT, TIME, MEMORY,
            VISION, HISTORY, TOOL RESULTS, IDENTITY, STYLE, USER

        IDENTITY and STYLE sit between the history and the user's message
        on purpose: they are short restatements, put where recency makes
        a model most likely to still be following them.

        TIME sits immediately above MEMORY because recalled lines are
        dated relatively - "yesterday", "last week" - and those words
        mean nothing without today's date directly above them.

        TOOLS is up with the other standing instructions; TOOL RESULTS
        sits after the transcript, because it is what happened during this
        turn rather than a rule about how to answer. `split_prompt` sends
        them to different slots for the same reason.

        Every section except HISTORY and USER is omitted entirely when it
        has nothing to say, so an unused subsystem costs zero tokens - a
        prompt built without tools is byte-identical to one built before
        tool calling existed.

        A turn carrying a machine context - a device snapshot, or an
        intent probe - is not this prompt at all. It routes to a prompt
        built for a parser, with none of the sections above; see
        `brain/agent_mode.py`.

        `plan` is the one parameter that belongs to that other prompt
        rather than this one. It arrives already rendered, like every
        parameter here: the manager owns the cognitive state and works out
        which step is current, and this class places the result. A builder
        that read the state itself would be a second consumer of it, free
        to disagree with the first about where the task had got to.
        """

        if is_agent_tick(context):
            return self._build_agent_prompt(
                user_message, context, plan, temporal
            )

        if is_intent_probe(context):
            return self._build_intent_prompt(user_message)

        if contexts is None:
            contexts = []


        opening = [
            self._build_system(),
            self._build_personality(),
            self._build_persona(persona),
            self._build_tools(tools),
            self._build_capabilities(capabilities),
            self._build_contexts(contexts),
            self._build_host_environment(host_environment),
            self._build_time(temporal),
            self._build_memory(knowledge),
            self._build_vision(vision),
            self._build_current_app(context),
        ]
        transcript = self._build_history(history)
        results = self._build_tool_results(tool_results)
        closing = [self._build_identity(identity), self._build_style(style)]
        sections = [*opening, transcript, results, *closing, self._build_user(user_message)]
        text = "\n\n".join(line for section in sections for line in section)
        if not self.structured_chat:
            return text

        system_instruction = "\n\n".join(
            _model_section(section) for section in [*opening, *closing] if section
        )
        model_messages = [
            Message(msg.role, msg.content.strip())
            for msg in history if msg.role in {"user", "assistant"}
        ]
        if results:
            model_messages.append(Message("user", _model_section(results)))
        current = user_message.content.strip()
        if current or not model_messages:
            model_messages.append(Message("user", current))
        return StructuredChatPrompt(text, system_instruction, model_messages)


def _model_section(section: list[str]) -> str:
    header, *lines = section
    content = "\n\n".join(lines).strip()
    return f"{header}\n{content}" if content else header
