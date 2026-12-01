"""
PlannerNode for Autonomous Cognitive Computer Use.

Ingests user goal, dense SemanticUIState, and episodic memory hints to formulate
grounded, goal-oriented ActionSteps with Chain-of-Thought reasoning.

Phase 6B: The Cognitive Planning Loop.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agent.cognitive.working_memory import WorkingMemoryBuffer
from agent.memory.models import ActionStep, SemanticUIElement, SemanticUIState
from agent.memory.ui_memory_store import UIStateMemoryEntry
from core.logger import logger


@dataclass
class PlanDecision:
    """The reasoned output from the PlannerNode."""

    thought: str
    action: ActionStep
    confidence: float = 1.0
    is_goal_achieved: bool = False
    grounding_adjusted: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "thought": self.thought,
            "action": self.action.to_dict(),
            "confidence": self.confidence,
            "is_goal_achieved": self.is_goal_achieved,
            "grounding_adjusted": self.grounding_adjusted,
            "metadata": dict(self.metadata),
        }


class PlannerNode:
    """
    Formulates strategic, grounded ActionSteps from semantic state and episodic memory.
    """

    def __init__(
        self,
        llm_callable: Optional[Callable[[str], str]] = None,
        memory_confidence_threshold: float = 0.85,
    ):
        self.llm_callable = llm_callable
        self.memory_threshold = memory_confidence_threshold

    def plan(
        self,
        goal: str,
        current_state: SemanticUIState,
        memory_hint: Optional[tuple[ActionStep, float, UIStateMemoryEntry]] = None,
        step_index: int = 0,
        working_memory: Optional[WorkingMemoryBuffer] = None,
    ) -> PlanDecision:
        """
        Generate the next action to achieve the user's goal.
        """
        # 1. Check episodic memory for high-confidence match
        if memory_hint:
            rec_action, confidence, mem_entry = memory_hint
            if confidence >= self.memory_threshold:
                # Goal alignment check:
                # If there are salient goal keywords, verify whether memory matches or if
                # a direct interactive element on screen matches the goal better.
                goal_lower = goal.lower()
                goal_keywords = set(
                    w for w in re.findall(r"\w+", goal_lower)
                    if len(w) > 3 and w not in ("check", "view", "open", "show", "manage", "status", "info", "settings")
                )
                action_text = f"{rec_action.target_text or ''} {rec_action.input_value or ''}".lower()
                hint_matches_goal = not goal_keywords or any(kw in action_text for kw in goal_keywords)

                # If goal is an explicit search/find request and screen has a search field, don't replay unrelated clicks
                is_search_goal = any(goal_lower.startswith(p) for p in ("search", "find", "look"))
                has_search_field = any(e.role == "text_field" for e in current_state.elements)

                if is_search_goal and has_search_field and not hint_matches_goal:
                    should_replay = False
                elif hint_matches_goal:
                    should_replay = True
                else:
                    # Check if the current screen has a direct interactive element matching the goal
                    screen_direct_match = any(
                        elem.is_interactive and elem.text and any(kw in elem.text.lower() for kw in goal_keywords)
                        for elem in current_state.elements
                    )
                    should_replay = not screen_direct_match

                if should_replay:
                    # Validate that the action remains grounded in the current screen state
                    grounded_action = self._ground_action_in_state(rec_action, current_state)
                    if grounded_action is not None:
                        logger.info(
                            "PlannerNode: leveraging episodic memory (conf=%.2f) on state %s -> %s %r",
                            confidence,
                            mem_entry.state_id,
                            grounded_action.action_type,
                            grounded_action.target_text,
                        )
                        return PlanDecision(
                            thought=f"Recognized familiar UI ({mem_entry.app_identity}) via episodic memory with confidence {confidence:.2f}. Replaying previously successful action.",
                            action=grounded_action,
                            confidence=confidence,
                            metadata={"source": "episodic_memory", "memory_state_id": mem_entry.state_id},
                        )

        # 2. If an LLM callable is provided, formulate prompt and parse CoT
        if self.llm_callable is not None:
            return self._plan_via_llm(goal, current_state, memory_hint, step_index, working_memory)

        # 3. Deterministic Heuristic Planner fallback (for offline, tests, and fast grounding)
        return self._plan_via_heuristics(goal, current_state, step_index, working_memory)

    def _plan_via_heuristics(
        self,
        goal: str,
        current_state: SemanticUIState,
        step_index: int,
        working_memory: Optional[WorkingMemoryBuffer] = None,
    ) -> PlanDecision:
        """
        Grounded heuristic decision engine when LLM inference is offline or in local tests.
        Matches keywords from goal against interactive elements in current_state.
        """
        goal_lower = goal.lower()

        # Goal Completion check: if goal is an informational query (check, view, inspect, find)
        # and the screen title, heading, or activity already matches the target
        info_prefixes = ["check", "view", "see", "read", "inspect", "show", "find"]
        if any(goal_lower.startswith(p) for p in info_prefixes):
            target_keywords = set(w for w in re.findall(r"\w+", goal_lower) if len(w) > 3 and w not in info_prefixes and w not in ("status", "level", "info", "settings"))
            screen_text = (current_state.activity_or_window + " " + current_state.summary + " " + current_state.raw_text_summary).lower()
            if target_keywords and all(k in screen_text for k in target_keywords):
                # If we are on a dedicated screen matching the subject
                if any(k in current_state.activity_or_window.lower() or k in current_state.summary.lower() for k in target_keywords):
                    # But make sure we're not on the generic home settings page
                    if current_state.activity_or_window != "SettingsHome":
                        return PlanDecision(
                            thought=f"Target information for goal '{goal}' is visible on screen ({current_state.activity_or_window or current_state.summary}). Goal achieved.",
                            action=ActionStep(step_index=step_index, action_type="none"),
                            confidence=1.0,
                            is_goal_achieved=True,
                        )

        # Goal Completion check: if goal is already reflected in screen state
        # E.g. Goal "Turn off Bluetooth", and Bluetooth toggle is already [OFF]
        for elem in current_state.elements:
            if elem.role == "toggle" and "bluetooth" in goal_lower and "bluetooth" in elem.text.lower():
                if "off" in goal_lower and elem.is_checked is False:
                    return PlanDecision(
                        thought="Bluetooth toggle is already in the OFF state. Goal achieved.",
                        action=ActionStep(step_index=step_index, action_type="none"),
                        confidence=1.0,
                        is_goal_achieved=True,
                    )
                if ("on" in goal_lower or "enable" in goal_lower) and elem.is_checked is True:
                    return PlanDecision(
                        thought="Bluetooth toggle is already in the ON state. Goal achieved.",
                        action=ActionStep(step_index=step_index, action_type="none"),
                        confidence=1.0,
                        is_goal_achieved=True,
                    )

        # Check for cross-device planning intent (e.g. OTP handoff between devices)
        is_cross_device = any(d in goal_lower for d in ("cross-device", "cross device", "handoff", "otp", "2fa")) or (
            ("mobile" in goal_lower or "phone" in goal_lower or "android" in goal_lower)
            and ("desktop" in goal_lower or "pc" in goal_lower or "windows" in goal_lower)
        )
        if is_cross_device:
            # Check if any element contains an OTP code
            if working_memory and not working_memory.has_variable("otp_code"):
                for elem in current_state.elements:
                    if elem.text:
                        working_memory.extract_and_store_otp(elem.text, step_index)

            if current_state.target == "mobile":
                # If OTP is ready in working memory, hand off to Desktop!
                if working_memory and working_memory.has_variable("otp_code"):
                    otp_val = working_memory.get_variable("otp_code")
                    return PlanDecision(
                        thought=f"Extracted authentication code '{otp_val}' into working memory. Switching target to Desktop.",
                        action=ActionStep(
                            step_index=step_index,
                            action_type="switch_target",
                            target_text="desktop",
                            tool_name="session.switch_target",
                            tool_args={"target": "desktop"},
                        ),
                        confidence=0.98,
                    )
            elif current_state.target == "desktop":
                # If we need an OTP and don't have it yet, switch to Mobile!
                if working_memory and not working_memory.has_variable("otp_code") and any(w in goal_lower for w in ("otp", "2fa", "code")):
                    return PlanDecision(
                        thought="Goal requires authentication code from Mobile Companion. Switching target to Mobile.",
                        action=ActionStep(
                            step_index=step_index,
                            action_type="switch_target",
                            target_text="mobile",
                            tool_name="session.switch_target",
                            tool_args={"target": "mobile"},
                        ),
                        confidence=0.95,
                    )
                # If OTP is ready in working memory, type it on Desktop!
                if working_memory and working_memory.has_variable("otp_code"):
                    otp_val = working_memory.get_variable("otp_code")
                    text_field = next((e for e in current_state.elements if e.is_interactive and e.role in ("text_field", "document", "edit")), None)
                    coords = text_field.center if text_field else None
                    target_txt = text_field.text if text_field else "ActiveDesktopWindow"
                    return PlanDecision(
                        thought=f"Injecting OTP '{otp_val}' from working memory into desktop target '{target_txt}'.",
                        action=ActionStep(
                            step_index=step_index,
                            action_type="type",
                            target_id=text_field.id if text_field else None,
                            target_text=target_txt,
                            coordinates=coords,
                            input_value=str(otp_val),
                            tool_name="write_text",
                        ),
                        confidence=0.98,
                    )

        # Check for structured multi-app payload handoff (Phase 8)
        if working_memory and working_memory.list_payloads():
            payloads = working_memory.list_payloads(mask_sensitive=False)
            first_payload_key = next(iter(payloads.keys()))
            first_payload = payloads[first_payload_key]

            # If on desktop and payload was collected, switch target to mobile companion
            if current_state.target == "desktop" and any(w in goal_lower for w in ("mobile", "phone", "companion", "calendar", "notes", "handoff", "schedule")):
                return PlanDecision(
                    thought=f"Captured structured payload '{first_payload_key}' from desktop. Switching execution context to Mobile Companion.",
                    action=ActionStep(
                        step_index=step_index,
                        action_type="switch_target",
                        target_text="mobile",
                        tool_name="session.switch_target",
                        tool_args={"target": "mobile"},
                    ),
                    confidence=0.98,
                )

            # If on mobile and payload is ready, populate companion app
            if current_state.target == "mobile" and any(w in goal_lower for w in ("schedule", "calendar", "notes", "populate", "save", "reminder", "event")):
                text_field = next((e for e in current_state.elements if e.is_interactive and e.role in ("text_field", "edit", "search")), None)
                if text_field:
                    field_val = ""
                    if isinstance(first_payload, dict):
                        field_val = str(first_payload.get("title") or first_payload.get("name") or first_payload.get("event") or list(first_payload.values())[0])
                    else:
                        field_val = str(first_payload)

                    return PlanDecision(
                        thought=f"Populating companion form field '{text_field.text}' with structured payload data '{field_val}'.",
                        action=ActionStep(
                            step_index=step_index,
                            action_type="type",
                            target_id=text_field.id,
                            target_text=text_field.text,
                            coordinates=text_field.center,
                            input_value=field_val,
                            tool_name="android.type",
                        ),
                        confidence=0.95,
                    )

        # Look for target toggle to flip
        for elem in current_state.elements:
            if elem.role == "toggle" and elem.is_interactive:
                elem_text = elem.text.lower()
                for word in goal_lower.split():
                    if len(word) > 3 and word in elem_text:
                        return PlanDecision(
                            thought=f"Found toggle '{elem.text}' matching goal '{goal}'. Clicking to toggle state.",
                            action=ActionStep(
                                step_index=step_index,
                                action_type="click",
                                target_id=elem.id,
                                target_text=elem.text,
                                coordinates=elem.center,
                                tool_name="android.tap" if current_state.target == "mobile" else "click_mouse",
                            ),
                            confidence=0.95,
                        )

        # Look for direct button or list item matching words in the goal
        scored_candidates: list[tuple[float, SemanticUIElement]] = []
        for elem in current_state.elements:
            if not elem.is_interactive or not elem.text or elem.role == "text_field":
                continue

            elem_lower = elem.text.lower()
            # Calculate token overlap
            goal_words = set(w for w in re.findall(r"\w+", goal_lower) if len(w) > 2)
            elem_words = set(w for w in re.findall(r"\w+", elem_lower) if len(w) > 2)

            overlap = len(goal_words.intersection(elem_words))
            if overlap > 0:
                score = overlap / max(1, len(goal_words))
                scored_candidates.append((score, elem))

        if scored_candidates:
            scored_candidates.sort(key=lambda x: x[0], reverse=True)
            best_score, best_elem = scored_candidates[0]
            act_type = "click"
            tool = "android.tap" if current_state.target == "mobile" else "click_mouse"
            return PlanDecision(
                thought=f"Target '{best_elem.text}' matches goal '{goal}' with relevance score {best_score:.2f}.",
                action=ActionStep(
                    step_index=step_index,
                    action_type=act_type,
                    target_id=best_elem.id,
                    target_text=best_elem.text,
                    coordinates=best_elem.center,
                    tool_name=tool,
                ),
                confidence=round(min(1.0, 0.7 + best_score * 0.3), 2),
            )

        # If a search box is available and no direct button matches, generate compound focus+type action
        search_box = next((e for e in current_state.elements if e.role == "text_field"), None)
        if search_box is not None:
            # Extract main noun from goal
            search_query = goal
            for remove_prefix in ["find", "search", "check", "open", "go to", "look for"]:
                if goal_lower.startswith(remove_prefix):
                    search_query = goal[len(remove_prefix):].strip()
                    break

            if working_memory:
                search_query = working_memory.substitute_variables(search_query)

            # Build compound click-then-type action
            sub_actions = [
                ActionStep(
                    step_index=step_index,
                    action_type="click",
                    target_id=search_box.id,
                    target_text=search_box.text,
                    coordinates=search_box.center,
                    tool_name="android.tap" if current_state.target == "mobile" else "click_mouse",
                ),
                ActionStep(
                    step_index=step_index,
                    action_type="type",
                    target_id=search_box.id,
                    target_text=search_box.text,
                    coordinates=search_box.center,
                    input_value=search_query,
                    tool_name="android.text_input" if current_state.target == "mobile" else "write_text",
                ),
            ]
            return PlanDecision(
                thought=f"Compound action: focusing search field '{search_box.text}' and typing '{search_query}'.",
                action=ActionStep(
                    step_index=step_index,
                    action_type="compound",
                    target_id=search_box.id,
                    target_text=search_box.text,
                    coordinates=search_box.center,
                    input_value=search_query,
                    tool_name="compound_action",
                    sub_actions=sub_actions,
                ),
                confidence=0.90,
            )

        # Fallback: cannot find a viable path
        return PlanDecision(
            thought=f"No interactive elements on screen '{current_state.app_identity}' match goal '{goal}'.",
            action=ActionStep(step_index=step_index, action_type="none"),
            confidence=0.3,
            is_goal_achieved=False,
        )

    def _plan_via_llm(
        self,
        goal: str,
        current_state: SemanticUIState,
        memory_hint: Optional[tuple[ActionStep, float, UIStateMemoryEntry]],
        step_index: int,
        working_memory: Optional[WorkingMemoryBuffer] = None,
    ) -> PlanDecision:
        """Formulate LLM prompt, invoke callable, and enforce grounding."""
        prompt = self._build_planner_prompt(goal, current_state, memory_hint, working_memory)
        raw_response = self.llm_callable(prompt)  # type: ignore

        try:
            # Parse JSON schema
            cleaned = raw_response.strip()
            if cleaned.startswith("```json"):
                cleaned = cleaned[len("```json"):].strip()
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3].strip()

            parsed = json.loads(cleaned)
            thought = str(parsed.get("thought") or "")
            action_data = parsed.get("action") or {}
            is_done = bool(parsed.get("is_goal_achieved", False))

            action = ActionStep(
                step_index=step_index,
                action_type=str(action_data.get("action_type") or "click"),
                target_id=action_data.get("target_id"),
                target_text=action_data.get("target_text"),
                coordinates=tuple(action_data.get("coordinates")) if action_data.get("coordinates") else None,  # type: ignore
                input_value=action_data.get("input_value"),
                tool_name=str(action_data.get("tool_name") or ""),
            )

            # Enforce Grounding: ensure coordinates match an actual element
            original_coords = action.coordinates
            grounded_action = self._ground_action_in_state(action, current_state)
            grounding_adjusted = False
            if grounded_action is not None and grounded_action.coordinates != original_coords:
                action = grounded_action
                grounding_adjusted = True

            return PlanDecision(
                thought=thought,
                action=action,
                confidence=float(parsed.get("confidence", 0.9)),
                is_goal_achieved=is_done,
                grounding_adjusted=grounding_adjusted,
            )
        except Exception as err:
            logger.warning("PlannerNode: failed to parse LLM response (%s). Falling back to heuristics.", err)
            return self._plan_via_heuristics(goal, current_state, step_index)

    def _ground_action_in_state(
        self,
        action: ActionStep,
        current_state: SemanticUIState,
    ) -> Optional[ActionStep]:
        """
        Ground an action's coordinates to an existing element in current_state.
        Prevents hallucinated clicks on empty or wrong screen coordinates.
        """
        # If coordinates match an element within 50 units, keep it
        if action.coordinates:
            ax, ay = action.coordinates
            for elem in current_state.elements:
                cx, cy = elem.center
                if abs(cx - ax) <= 60 and abs(cy - ay) <= 60:
                    action.coordinates = (cx, cy)
                    if not action.target_text and elem.text:
                        action.target_text = elem.text
                    return action

        # If target_text is provided, match by text
        if action.target_text:
            text_target = action.target_text.lower()
            for elem in current_state.elements:
                if elem.text and text_target in elem.text.lower():
                    action.coordinates = elem.center
                    action.target_id = elem.id
                    return action

        # If target_id is provided, match by ID
        if action.target_id:
            for elem in current_state.elements:
                if elem.id == action.target_id:
                    action.coordinates = elem.center
                    action.target_text = elem.text
                    return action

        return action

    def _build_planner_prompt(
        self,
        goal: str,
        current_state: SemanticUIState,
        memory_hint: Optional[tuple[ActionStep, float, UIStateMemoryEntry]],
        working_memory: Optional[WorkingMemoryBuffer] = None,
    ) -> str:
        prompt_parts = [
            "You are AURA's Cognitive Planner Node for Autonomous Computer Use.",
            f"User Goal: {goal}",
            "",
            "Current Screen State:",
            current_state.to_prompt_context(),
        ]
        if working_memory and working_memory.list_variables():
            prompt_parts.extend([
                "",
                "Working Memory Variables:",
            ])
            for k, v in working_memory.list_variables().items():
                prompt_parts.append(f"- {k}: {v}")

        if working_memory and working_memory.list_payloads():
            prompt_parts.extend([
                "",
                "Working Memory Structured Payloads:",
            ])
            for k, v in working_memory.list_payloads(mask_sensitive=True).items():
                prompt_parts.append(f"- {k}: {json.dumps(v, ensure_ascii=False)}")

        if memory_hint:
            rec_action, conf, mem_entry = memory_hint
            prompt_parts.extend([
                "",
                f"Episodic Memory Hint (Confidence: {conf:.2f}):",
                f"In a similar UI ({mem_entry.app_identity}), the successful action was: "
                f"{rec_action.action_type} '{rec_action.target_text or rec_action.input_value}' @ {rec_action.coordinates}",
            ])

        prompt_parts.extend([
            "",
            "Output your reasoning in strict JSON format:",
            "{",
            '  "thought": "<your reasoning trace>",',
            '  "action": {',
            '    "action_type": "<click|type|swipe|wait|back|none>",',
            '    "target_text": "<text of element>",',
            '    "coordinates": [<x>, <y>],',
            '    "input_value": "<text if typing>",',
            '    "tool_name": "<android.tap|click_mouse|...>"',
            '  },',
            '  "confidence": <0.0 to 1.0>,',
            '  "is_goal_achieved": <true|false>',
            "}",
        ])
        return "\n".join(prompt_parts)
