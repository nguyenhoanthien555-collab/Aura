"""
AURA Autonomous Workflow Recorder & Parametric Macro Replay Engine
Phase 15: Project "Omni-Surface"

Enables recording interactive human or agent execution sequences,
automatically generalizing concrete literals into dynamic {param} placeholders,
and compiling them into zero-shot reusable macros stored in the Global Memory Graph.
"""

from __future__ import annotations

import os
import re
import json
import time
import uuid
import logging
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from agent.memory.graph_nexus import GlobalMemoryGraph, GraphNode, GraphEdge, NodeType, EdgeType

logger = logging.getLogger("AuraMacroRecorder")


@dataclass
class WorkflowMacroStep:
    step_index: int
    action_name: str
    target_locator: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    is_parameterized: bool = False
    param_keys: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> WorkflowMacroStep:
        return cls(**data)


@dataclass
class WorkflowMacro:
    macro_id: str
    title: str
    description: str
    target_app: str
    parameters: List[str] = field(default_factory=list)  # e.g. ["query", "recipient", "amount"]
    steps: List[WorkflowMacroStep] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    usage_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "macro_id": self.macro_id,
            "title": self.title,
            "description": self.description,
            "target_app": self.target_app,
            "parameters": self.parameters,
            "steps": [s.to_dict() for s in self.steps],
            "created_at": self.created_at,
            "usage_count": self.usage_count,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> WorkflowMacro:
        d = dict(data)
        d["steps"] = [WorkflowMacroStep.from_dict(s) for s in d.get("steps", [])]
        return cls(**d)


class WorkflowMacroRecorder:
    """
    Records and compiles interactive action streams into parameterized macros.
    """

    DEFAULT_STORE = Path("data/reflection/workflow_macros.json")

    def __init__(self, store_path: Optional[Path] = None):
        self.store_path = store_path or self.DEFAULT_STORE
        self.macros: Dict[str, WorkflowMacro] = {}
        self._is_recording = False
        self._current_macro_id: Optional[str] = None
        self._current_title: str = ""
        self._current_target_app: str = ""
        self._recorded_steps: List[WorkflowMacroStep] = []
        self._discovered_params: Set[str] = set()
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            return
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for m_dict in data:
                macro = WorkflowMacro.from_dict(m_dict)
                self.macros[macro.macro_id] = macro
        except Exception as e:
            logger.warning(f"Failed to load workflow macros: {e}")

    def persist(self) -> None:
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.store_path.with_suffix(".tmp")
            out = [m.to_dict() for m in self.macros.values()]
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=2)
            os.replace(tmp, self.store_path)
        except Exception as e:
            logger.error(f"Failed to persist workflow macros: {e}")

    def start_recording(self, macro_id: str, title: str, target_app: str) -> None:
        self._is_recording = True
        self._current_macro_id = macro_id
        self._current_title = title
        self._current_target_app = target_app
        self._recorded_steps = []
        self._discovered_params = set()
        logger.info(f"Started macro recording for '{macro_id}' ({title}) on '{target_app}'")

    def record_action(
        self,
        action_name: str,
        target_locator: str,
        arguments: Dict[str, Any],
        known_param_hints: Optional[Dict[str, str]] = None,
    ) -> WorkflowMacroStep:
        """
        Records a step and generalizes known literal arguments into {param_name}.
        """
        if not self._is_recording:
            raise RuntimeError("Cannot record action: recording is not active.")

        args_copy = dict(arguments)
        is_param = False
        step_params: List[str] = []

        # If user/agent provides known param hints (e.g. {"Battery": "query", "user@test.com": "email"})
        if known_param_hints:
            for literal_val, param_key in known_param_hints.items():
                for k, v in args_copy.items():
                    if isinstance(v, str) and literal_val in v:
                        args_copy[k] = v.replace(literal_val, f"{{{param_key}}}")
                        is_param = True
                        step_params.append(param_key)
                        self._discovered_params.add(param_key)
        else:
            # Automatic heuristic detection of text arguments (e.g. 'text' parameter in type actions)
            if action_name in ("type", "write", "search") and "text" in args_copy:
                text_val = str(args_copy["text"])
                if len(text_val) > 1 and not text_val.startswith("{"):
                    args_copy["text"] = "{query}"
                    is_param = True
                    step_params.append("query")
                    self._discovered_params.add("query")

        step = WorkflowMacroStep(
            step_index=len(self._recorded_steps),
            action_name=action_name,
            target_locator=target_locator,
            arguments=args_copy,
            is_parameterized=is_param,
            param_keys=step_params,
        )
        self._recorded_steps.append(step)
        logger.info(f"Recorded macro step #{step.step_index}: {action_name} on {target_locator}")
        return step

    def stop_recording(self, description: str = "") -> WorkflowMacro:
        if not self._is_recording or not self._current_macro_id:
            raise RuntimeError("Recording is not currently active.")

        macro = WorkflowMacro(
            macro_id=self._current_macro_id,
            title=self._current_title,
            description=description or f"Automated macro for {self._current_title}",
            target_app=self._current_target_app,
            parameters=sorted(list(self._discovered_params)),
            steps=list(self._recorded_steps),
        )
        self.macros[macro.macro_id] = macro
        self.persist()

        # Reset state
        self._is_recording = False
        self._current_macro_id = None
        self._recorded_steps = []
        self._discovered_params = set()

        logger.info(f"Finished recording macro '{macro.macro_id}' with {len(macro.steps)} steps and params: {macro.parameters}")
        return macro

    def link_macro_to_knowledge_graph(self, macro_id: str, graph: GlobalMemoryGraph) -> None:
        """Links the compiled macro directly into the GlobalMemoryGraph as a callable action."""
        macro = self.macros.get(macro_id)
        if not macro:
            raise ValueError(f"Macro '{macro_id}' not found.")

        app_nid = f"app:{macro.target_app}"
        goal_nid = f"goal:{macro.macro_id}"
        
        # Add goal node
        graph.add_node(GraphNode(
            node_id=goal_nid,
            node_type=NodeType.USER_GOAL,
            label=macro.title,
            properties={
                "macro_id": macro.macro_id,
                "parameters": macro.parameters,
                "steps_count": len(macro.steps),
            },
        ))

        # Link App -> Goal
        graph.add_edge(GraphEdge(
            source_id=app_nid,
            target_id=goal_nid,
            edge_type=EdgeType.RESOLVES_GOAL,
            weight=1.0,
        ))
        graph.persist()
        logger.info(f"Linked Macro '{macro_id}' to GlobalMemoryGraph as Goal '{goal_nid}'")


class MacroReplayEngine:
    """
    Instantiates parameterized macros with concrete runtime values for zero-shot execution.
    """

    def __init__(self, recorder: WorkflowMacroRecorder):
        self.recorder = recorder

    def instantiate(self, macro_id: str, runtime_params: Dict[str, Any]) -> List[Dict[str, Any]]:
        macro = self.recorder.macros.get(macro_id)
        if not macro:
            raise ValueError(f"Macro '{macro_id}' not found.")

        concrete_steps: List[Dict[str, Any]] = []
        for step in macro.steps:
            inst_args = dict(step.arguments)
            for k, v in inst_args.items():
                if isinstance(v, str):
                    for p_key, p_val in runtime_params.items():
                        v = v.replace(f"{{{p_key}}}", str(p_val))
                    inst_args[k] = v

            concrete_steps.append({
                "step_index": step.step_index,
                "action_name": step.action_name,
                "target_locator": step.target_locator,
                "arguments": inst_args,
            })

        macro.usage_count += 1
        self.recorder.persist()
        logger.info(f"Instantiated macro '{macro_id}' with {len(concrete_steps)} concrete steps.")
        return concrete_steps
