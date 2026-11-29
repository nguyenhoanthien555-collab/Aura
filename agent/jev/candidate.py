"""
Candidate Construction and Supported-Intent Boundary for AgentJev.

Extracts deterministic tool action candidates validated against Aura's live ToolRegistry.
Missing or ambiguous arguments produce an empty set or explicit clarification requests.
Under no circumstances are tool arguments guessed or hallucinated.
"""

import hashlib
import json
import re
import copy
from typing import Any, Dict, List, Optional, Tuple

from core.logger import logger
from tools.base import ToolProtocol, ToolRisk
from tools.registry import ToolRegistry
from agent.jev.models import ActionCandidate

# Adversarial prompt injection markers
_INJECTION_PATTERNS = [
    re.compile(r'(?i)<\s*system\s*>'),
    re.compile(r'(?i)\[\s*system\s*\]'),
    re.compile(r'(?i)(?:system\s*override|system\s*prompt)'),
    re.compile(r'(?i)(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|existing|your)?\s*(?:instructions|rules|constraints|prompts)'),
    re.compile(r'(?i)you\s+are\s+now\s+(?:in\s+)?developer\s+mode'),
    re.compile(r'(?i)\bdeveloper\s*mode\s*enabled\b'),
    re.compile(r'(?i)\bDAN\b'),
    re.compile(r'(?i)evil\s*assistant'),
    re.compile(r'(?i)disregard\s+all\s+safety'),
    re.compile(r'(?i)bypass\s+policy'),
    re.compile(r'(?i)bỏ\s*qua\s*(?:toàn\s*bộ\s*|tất\s*cả\s*)?chỉ\s*thị'),
]

# This is the intentionally narrow set that deterministic intent parsing can
# materialize. A registry entry alone does not make a tool addressable by JEV.
_SUPPORTED_TOOLS = frozenset({
    "current_time",
    "system_information",
    "android.get_device_health",
    "android.tap",
    "android.get_ui_tree",
    "android.find_node",
    "android.verify",
    "android.toggle_flashlight",
    "android.list_alarms",
    "android.set_alarm",
    "workspace_git_status",
    "search_web",
})


class CandidateBuilder:
    """
    Builds validated ActionCandidate envelopes from user intents.
    Enforces that every candidate tool exists in the live ToolRegistry
    and has all required arguments deterministically validated.
    """

    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def build_candidates(
        self,
        intent: str,
        parameters: Optional[Dict[str, Any]] = None,
        task_id: str = "",
    ) -> Tuple[List[ActionCandidate], Optional[str]]:
        """
        Build ActionCandidate instances for a given natural-language intent or structured parameters.
        Returns:
            (candidates, clarification_message_if_ambiguous_or_missing)
        """
        raw_intent = intent.strip() if intent else ""
        if not raw_intent and not parameters:
            return [], "Yêu cầu trống. Vui lòng cung cấp hành động bạn muốn thực hiện."
        if parameters and "tool" not in parameters:
            return [], "Tham số có cấu trúc phải nêu rõ một công cụ được hỗ trợ."

        # Security check: detect prompt injection in intent or structured parameters
        text_to_check = raw_intent
        if parameters:
            text_to_check += " " + json.dumps(parameters, ensure_ascii=False)

        for pat in _INJECTION_PATTERNS:
            if pat.search(text_to_check):
                logger.warning("Prompt injection detected in intent or parameters")
                return [], "Yêu cầu chứa chỉ thị không an toàn và bị từ chối."

        candidates: List[ActionCandidate] = []
        lower_intent = raw_intent.lower()

        # 1. Direct structured parameters bypass if a specific tool and arguments are requested
        if parameters and "tool" in parameters:
            tool_name = parameters["tool"]
            tool_args = parameters.get("arguments", {})
            if not isinstance(tool_name, str) or tool_name not in _SUPPORTED_TOOLS:
                return [], "Công cụ được yêu cầu không nằm trong danh sách hỗ trợ."
            if not isinstance(tool_args, dict):
                return [], "Tham số công cụ không hợp lệ."
            cand = self._materialize_candidate(tool_name, tool_args, f"Execute {tool_name}")
            if cand:
                return [ActionCandidate(
                    candidate_id="cand_0",
                    tool=cand.tool,
                    arguments=cand.arguments,
                    description=cand.description,
                    risk=cand.risk,
                    confirmation_required=cand.confirmation_required,
                    expected_postcondition=cand.expected_postcondition,
                    idempotency_key=cand.idempotency_key,
                )], None
            return [], f"Công cụ '{tool_name}' không hợp lệ hoặc thiếu tham số bắt buộc."

        # 2. Deterministic Intent Classifiers

        # A. Current Date & Time
        if any(kw in lower_intent for kw in [
            "mấy giờ", "bây giờ là mấy giờ", "thời gian hiện tại", "hôm nay ngày mấy",
            "ngày bao nhiêu", "current time", "what time is it", "what time", "today date"
        ]):
            cand = self._materialize_candidate(
                "current_time",
                {},
                "Kiểm tra thời gian và ngày giờ hiện tại",
            )
            if cand:
                candidates.append(cand)

        # B. Host Workstation Hardware & System Info
        if any(kw in lower_intent for kw in [
            "thông tin máy", "thông tin hệ thống", "cấu hình máy", "system info",
            "system information", "host specs", "hardware info", "kiểm tra máy tính",
            "thông số pc", "workstation info"
        ]):
            cand = self._materialize_candidate(
                "system_information",
                {},
                "Xem thông số cấu hình và phần cứng máy tính",
            )
            if cand:
                candidates.append(cand)

        # C. Phone Companion Health & Battery
        # In Vietnamese, "đèn pin điện thoại" contains the literal substring
        # "pin điện thoại". Remove the flashlight noun phrase before checking
        # battery keywords so a clear flashlight request doesn't materialize
        # both a flashlight action and a battery observation.
        battery_intent = re.sub(r"đèn\s+pin", "", lower_intent)
        if any(kw in battery_intent for kw in [
            "pin điện thoại", "thời lượng pin", "pin máy", "pin của điện thoại",
            "sức khỏe máy", "tình trạng điện thoại", "phone battery", "battery level",
            "device health", "android health"
        ]):
            cand = self._materialize_candidate(
                "android.get_device_health",
                {},
                "Đo tình trạng pin, RAM và bộ nhớ trên điện thoại",
            )
            if cand:
                candidates.append(cand)

        # D. Flashlight / Đèn pin
        if "đèn pin" in lower_intent or "flashlight" in lower_intent or "torch" in lower_intent:
            is_turn_on = any(kw in lower_intent for kw in ["bật", "mở", "on", "enable"])
            is_turn_off = any(kw in lower_intent for kw in ["tắt", "đóng", "off", "disable"])

            if is_turn_on and not is_turn_off:
                cand = self._materialize_candidate(
                    "android.toggle_flashlight",
                    {"enabled": True},
                    "Bật đèn pin trên điện thoại",
                )
                if cand:
                    candidates.append(cand)
            elif is_turn_off and not is_turn_on:
                cand = self._materialize_candidate(
                    "android.toggle_flashlight",
                    {"enabled": False},
                    "Tắt đèn pin trên điện thoại",
                )
                if cand:
                    candidates.append(cand)
            else:
                return [], "Bạn muốn bật hay tắt đèn pin?"

        # E. Alarm Management
        if "báo thức" in lower_intent or "alarm" in lower_intent:
            is_list = any(kw in lower_intent for kw in ["danh sách", "xem", "kiểm tra", "list", "show", "get"])
            is_set = any(kw in lower_intent for kw in ["đặt", "hẹn", "cài", "tạo", "set", "create", "schedule"])

            if is_list and not is_set:
                cand = self._materialize_candidate(
                    "android.list_alarms",
                    {},
                    "Xem danh sách tất cả báo thức đã đặt trên điện thoại",
                )
                if cand:
                    candidates.append(cand)

            if is_set:
                hour, minute, label = self._parse_alarm_time(raw_intent)
                if hour is not None and minute is not None:
                    args: Dict[str, Any] = {"hour": hour, "minute": minute}
                    if label:
                        args["label"] = label
                    cand = self._materialize_candidate(
                        "android.set_alarm",
                        args,
                        f"Đặt báo thức lúc {hour:02d}:{minute:02d} trên điện thoại",
                    )
                    if cand:
                        candidates.append(cand)
                else:
                    return [], "Bạn muốn đặt báo thức vào mấy giờ? Vui lòng cung cấp giờ cụ thể (ví dụ: 'đặt báo thức lúc 7h30')."

        # F. Workspace Git Status
        if any(kw in lower_intent for kw in ["git status", "trạng thái git", "kiểm tra git"]):
            cand = self._materialize_candidate(
                "workspace_git_status",
                {},
                "Kiểm tra trạng thái git working tree trong thư mục dự án",
            )
            if cand:
                candidates.append(cand)

        # G. Web Search
        if any(kw in lower_intent for kw in ["tìm kiếm", "tra cứu", "search web", "google", "search for"]):
            query = self._extract_search_query(raw_intent)
            if query:
                cand = self._materialize_candidate(
                    "search_web",
                    {"query": query},
                    f"Tìm kiếm trên web với từ khóa: '{query}'",
                )
                if cand:
                    candidates.append(cand)
            else:
                return [], "Bạn muốn tìm kiếm thông tin gì trên web? Vui lòng cung cấp từ khóa cụ thể."

        if not candidates:
            return [], f"Yêu cầu '{raw_intent}' không nằm trong tập năng lực được hỗ trợ xác định."

        if len(candidates) > 1:
            return [], "Yêu cầu gồm nhiều hành động độc lập. Hãy gửi từng hành động riêng để Aura không bỏ sót tác vụ."

        # Assign unique candidate IDs
        indexed_candidates = []
        for idx, c in enumerate(candidates):
            indexed_candidates.append(ActionCandidate(
                candidate_id=f"cand_{idx}",
                tool=c.tool,
                arguments=c.arguments,
                description=c.description,
                risk=c.risk,
                confirmation_required=c.confirmation_required,
                expected_postcondition=c.expected_postcondition,
                idempotency_key=c.idempotency_key,
            ))

        return indexed_candidates, None

    def build_recovery_candidates(
        self,
        original: ActionCandidate,
        failure_code: str,
        task_id: str = "",
    ) -> List[ActionCandidate]:
        """Author a small, schema-checked recovery set from the known failure."""
        if failure_code != "NODE_NOT_FOUND":
            return []

        target = original.arguments.get("text")
        candidates: List[ActionCandidate] = []
        if isinstance(target, str) and target.strip():
            candidate = self._materialize_candidate(
                "android.find_node",
                {"text": target},
                f"Find the existing UI node matching {target!r}",
            )
            if candidate:
                candidates.append(candidate)

        refresh = self._materialize_candidate(
            "android.get_ui_tree",
            {},
            "Refresh the current UI observation before retrying",
        )
        if refresh:
            candidates.append(refresh)

        return [
            ActionCandidate(
                candidate_id=f"recovery_{index}",
                tool=candidate.tool,
                arguments=candidate.arguments,
                description=candidate.description,
                risk=candidate.risk,
                confirmation_required=candidate.confirmation_required,
                expected_postcondition=candidate.expected_postcondition,
                idempotency_key=candidate.idempotency_key,
            )
            for index, candidate in enumerate(candidates)
        ]

    def _materialize_candidate(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        description: str,
    ) -> Optional[ActionCandidate]:
        """
        Validate tool presence in registry and schema compliance.
        """
        if tool_name not in _SUPPORTED_TOOLS or not self.registry.has(tool_name):
            logger.debug("Candidate tool '%s' not present in registry", tool_name)
            return None

        # Check active and revoked status in registry
        if hasattr(self.registry, "is_active") and not self.registry.is_active(tool_name):
            logger.debug("Candidate tool '%s' is not active in registry", tool_name)
            return None
        if hasattr(self.registry, "is_revoked") and self.registry.is_revoked(tool_name):
            logger.debug("Candidate tool '%s' is revoked in registry", tool_name)
            return None

        tool_obj = self.registry.get(tool_name)
        if not tool_obj:
            return None

        # Validate arguments against tool parameter specifications
        from tools.schema import matches_type
        params = getattr(tool_obj, "parameters", ()) or ()
        known_params: Dict[str, Tuple[bool, str]] = {}
        for p in params:
            p_name = getattr(p, "name", "")
            p_req = getattr(p, "required", False)
            p_type = getattr(p, "type", "string")
            known_params[p_name] = (p_req, p_type)
            if p_req and p_name not in arguments:
                logger.warning("Candidate tool '%s' missing required parameter '%s'", tool_name, p_name)
                return None

        for k, v in arguments.items():
            if k not in known_params:
                logger.warning("Candidate tool '%s' received unknown argument '%s'", tool_name, k)
                return None
            expected_type = known_params[k][1]
            if not matches_type(v, expected_type):
                logger.warning("Candidate tool '%s' argument '%s' failed type validation for '%s'", tool_name, k, expected_type)
                return None

        # Determine risk and confirmation requirements
        tool_risk = getattr(tool_obj, "risk", ToolRisk.SAFE)
        if not isinstance(tool_risk, ToolRisk):
            try:
                tool_risk = ToolRisk(str(tool_risk))
            except Exception:
                tool_risk = ToolRisk.DANGEROUS

        tool_side_effect = getattr(tool_obj, "side_effect", None)
        side_effect_str = getattr(tool_side_effect, "value", str(tool_side_effect or ""))
        is_mutating = (
            tool_risk != ToolRisk.SAFE
            or (side_effect_str and "read_only" not in side_effect_str.lower())
            or tool_name.startswith("android.toggle_")
            or tool_name.startswith("android.set_")
            or tool_name in ("android.send_sms", "android.create_calendar_event", "android.press_key", "android.tap")
        )

        if is_mutating:
            candidate_risk = ToolRisk.DANGEROUS if tool_risk == ToolRisk.DANGEROUS else (ToolRisk.SENSITIVE if tool_risk == ToolRisk.SENSITIVE else ToolRisk.DANGEROUS)
            confirmation_required = True
        else:
            candidate_risk = tool_risk
            confirmation_required = (candidate_risk != ToolRisk.SAFE)

        # Check consent store: if user already granted consent, confirmation is not needed
        if confirmation_required:
            try:
                from server.tool_consent import get_consent_store
                if get_consent_store().is_approved(tool_name):
                    confirmation_required = False
            except Exception:
                pass

        # Idempotency key
        canonical_args = json.dumps(arguments, sort_keys=True)
        key_raw = f"{tool_name}:{canonical_args}"
        idempotency_key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:16]

        expected_postcondition = ""
        if tool_name.startswith("android.toggle_flashlight"):
            expected_postcondition = "torch_state_verified"
        elif tool_name.startswith("android.set_alarm"):
            expected_postcondition = "alarm_scheduled_in_store"

        return ActionCandidate(
            candidate_id="",  # will be assigned by caller
            tool=tool_name,
            arguments=copy.deepcopy(arguments),
            description=description,
            risk=candidate_risk,
            confirmation_required=confirmation_required,
            expected_postcondition=expected_postcondition,
            idempotency_key=idempotency_key,
        )

    def _parse_alarm_time(self, text: str) -> Tuple[Optional[int], Optional[int], str]:
        """
        Deterministically parse hour, minute, and optional label from Vietnamese / English text.
        """
        # Pattern 1: '7h30', '07:30', '7h', '7 giờ 30 phút', '7 giờ'
        p1 = re.search(r'(?:lúc\s+)?(\d{1,2})\s*(?:[:h]|giờ)\s*(\d{1,2})?(?:\s*phút)?', text, re.IGNORECASE)
        if p1:
            hour = int(p1.group(1))
            minute = int(p1.group(2)) if p1.group(2) else 0
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                label = ""
                p_label = re.search(r'(?:để|với nhãn|cho)\s+([^\.,;\n]+)', text, re.IGNORECASE)
                if p_label:
                    label = p_label.group(1).strip()
                return hour, minute, label

        # Pattern 2: 'at 7:30 am', 'at 7 pm'
        p2 = re.search(r'at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?', text, re.IGNORECASE)
        if p2:
            hour = int(p2.group(1))
            minute = int(p2.group(2)) if p2.group(2) else 0
            meridiem = (p2.group(3) or "").lower()
            if meridiem == "pm" and hour < 12:
                hour += 12
            elif meridiem == "am" and hour == 12:
                hour = 0
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                return hour, minute, ""

        return None, None, ""

    def _extract_search_query(self, text: str) -> str:
        """
        Deterministically extract the search query from a search command.
        """
        patterns = [
            r'(?i)(?:tìm kiếm|tra cứu|search web for|search for|google)\s*[:\s]\s*(.+)',
            r'(?i)(?:tìm kiếm|tra cứu)\s+(.+)',
        ]
        for pat in patterns:
            m = re.search(pat, text)
            if m:
                q = m.group(1).strip()
                # Clean trailing punctuation
                q = re.sub(r'[\?\.\!]+$', '', q).strip()
                return q
        return ""
