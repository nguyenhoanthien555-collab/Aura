"""
Semantic State Encoder for Autonomous Computer Use.

Compresses verbose accessibility trees and OCR streams into dense, noise-free
SemanticUIState representations optimized for LLM context windows.

Phase 6A: Episodic State Memory & Embedding Pipeline.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from agent.memory.models import SemanticUIElement, SemanticUIState
from core.coordinates import CoordinateTransformer
from core.logger import logger


# Mapping common Android and Windows class names / UI types to unified semantic roles
CLASS_TO_ROLE: dict[str, str] = {
    # Android widgets (full and simple class names)
    "android.widget.edittext": "text_field",
    "edittext": "text_field",
    "android.widget.button": "button",
    "android.widget.imagebutton": "icon_button",
    "imagebutton": "icon_button",
    "android.widget.switch": "toggle",
    "switch": "toggle",
    "android.widget.switchcompat": "toggle",
    "switchcompat": "toggle",
    "androidx.appcompat.widget.switchcompat": "toggle",
    "android.widget.checkbox": "checkbox",
    "checkbox": "checkbox",
    "android.widget.radiobutton": "radio_button",
    "radiobutton": "radio_button",
    "android.widget.textview": "label",
    "textview": "label",
    "android.widget.imageview": "icon",
    "imageview": "icon",
    "android.widget.seekbar": "slider",
    "seekbar": "slider",
    "android.widget.progressbar": "progress_bar",
    "progressbar": "progress_bar",
    "android.widget.tabwidget": "tab",
    "tabwidget": "tab",
    "com.google.android.material.tabs.tablayout": "tab",
    "tablayout": "tab",
    "android.widget.spinner": "dropdown",
    "spinner": "dropdown",
    # Windows UI Automation / Control types
    "edit": "text_field",
    "button": "button",
    "check_box": "checkbox",
    "radio_button": "radio_button",
    "combo_box": "dropdown",
    "menu_item": "menu_item",
    "tab_item": "tab",
    "hyperlink": "link",
    "text": "label",
    "list_item": "list_item",
    "document": "document",
    "window": "window",
}

# Layout container classes that can be stripped if non-interactive and text-free
CONTAINER_CLASSES: set[str] = {
    "android.view.view",
    "android.view.viewgroup",
    "android.widget.framelayout",
    "android.widget.linearlayout",
    "android.widget.relativelayout",
    "androidx.constraintlayout.widget.constraintlayout",
    "androidx.recyclerview.widget.recyclerview",
    "android.widget.scrollview",
    "androidx.core.widget.nestedscrollview",
    "pane",
    "group",
    "custom",
}


class SemanticStateEncoder:
    """
    Transforms raw, verbose UI accessibility data (Android Compact Tree / Win32 UIA)
    into clean, normalized SemanticUIState objects.
    """

    def __init__(self, target: str = "mobile", default_bounds: tuple[int, int, int, int] = (0, 0, 1080, 1920)):
        self.target = target
        self.transformer = CoordinateTransformer(bounds=default_bounds)

    def encode(
        self,
        tree_data: Any,
        target: Optional[str] = None,
        active_app: Optional[str] = None,
        activity_or_window: Optional[str] = None,
        screen_bounds: Optional[tuple[int, int, int, int]] = None,
        ocr_text: Optional[list[dict[str, Any]]] = None,
    ) -> SemanticUIState:
        """
        Encode raw tree into a dense SemanticUIState.
        """
        current_target = target or self.target
        if screen_bounds:
            self.transformer.update_bounds(screen_bounds)

        # 1. Parse raw nodes depending on input format
        raw_nodes: list[dict[str, Any]] = []
        inferred_app = active_app or ""
        inferred_window = activity_or_window or ""

        if isinstance(tree_data, dict):
            raw_nodes, inferred_app, inferred_window = self._extract_nodes_from_dict(
                tree_data, inferred_app, inferred_window
            )
        elif isinstance(tree_data, list):
            raw_nodes = [n for n in tree_data if isinstance(n, dict)]
        elif isinstance(tree_data, str):
            raw_nodes = self._parse_tree_string(tree_data)

        # 2. Integrate OCR if tree has sparse text
        if ocr_text:
            raw_nodes.extend(self._convert_ocr_to_nodes(ocr_text))

        # 3. Clean and map to SemanticUIElement
        elements = self._process_nodes(raw_nodes)

        # 4. Collapse nested duplicates (e.g. TextView inside clickable container)
        elements = self._deduplicate_and_merge(elements)

        # 5. Synthesize summary and affordances
        summary, key_actions = self._synthesize_summary(elements, inferred_app, inferred_window)

        return SemanticUIState(
            target=current_target,
            app_identity=inferred_app,
            activity_or_window=inferred_window,
            summary=summary,
            elements=elements,
            key_actions=key_actions,
            metadata={"raw_node_count": len(raw_nodes), "semantic_element_count": len(elements)},
        )

    def _extract_nodes_from_dict(
        self,
        tree_dict: dict[str, Any],
        current_app: str,
        current_window: str,
    ) -> tuple[list[dict[str, Any]], str, str]:
        app = current_app or str(tree_dict.get("package_name") or tree_dict.get("app") or "")
        window = current_window or str(tree_dict.get("activity") or tree_dict.get("window_title") or "")

        nodes_container = (
            tree_dict.get("nodes")
            or tree_dict.get("accessibility_tree")
            or tree_dict.get("children")
            or tree_dict.get("elements")
        )

        nodes: list[dict[str, Any]] = []
        if isinstance(nodes_container, dict):
            for k, v in nodes_container.items():
                if isinstance(v, dict):
                    node = dict(v)
                    if "node_id" not in node and "id" not in node:
                        node["id"] = k
                    nodes.append(node)
        elif isinstance(nodes_container, list):
            for item in nodes_container:
                if isinstance(item, dict):
                    nodes.append(item)
                    # Recursively extract if nested
                    if "children" in item and isinstance(item["children"], list):
                        nodes.extend(self._flatten_children(item["children"]))
        elif "class_name" in tree_dict or "bounds" in tree_dict:
            # Single root node
            nodes.append(tree_dict)

        return nodes, app, window

    def _flatten_children(self, children: list[Any]) -> list[dict[str, Any]]:
        flat: list[dict[str, Any]] = []
        for child in children:
            if isinstance(child, dict):
                flat.append(child)
                if "children" in child and isinstance(child["children"], list):
                    flat.extend(self._flatten_children(child["children"]))
        return flat

    def _parse_tree_string(self, tree_str: str) -> list[dict[str, Any]]:
        """Parse structured text lines (e.g. from compact tree output)."""
        nodes: list[dict[str, Any]] = []
        lines = tree_str.strip().splitlines()

        # Pattern: • [node_id] ClassName [click,edit] "Text" desc="Desc" bounds=[l, t, r, b]
        pattern = re.compile(
            r"""(?:•\s*)?
            (?:\[(?P<id>[^\]]+)\]\s*)?
            (?P<class>[\w\.]+)?\s*
            (?:\[(?P<actions>[^\]]*)\])?\s*
            (?:"(?P<text>[^"]*)")?\s*
            (?:desc="(?P<desc>[^"]*)")?\s*
            (?:bounds=\[(?P<bounds>[^\]]+)\])?
            """,
            re.VERBOSE,
        )

        for idx, line in enumerate(lines):
            line = line.strip()
            if not line or line.startswith("Interactive UI Elements"):
                continue

            match = pattern.search(line)
            if not match:
                continue

            node_id = match.group("id") or f"line_{idx}"
            cls_name = match.group("class") or "View"
            actions_str = match.group("actions") or ""
            text = match.group("text") or ""
            desc = match.group("desc") or ""
            bounds_str = match.group("bounds")

            bounds = [0, 0, 0, 0]
            if bounds_str:
                try:
                    bounds = [int(p.strip()) for p in bounds_str.split(",")]
                except ValueError:
                    bounds = [0, 0, 0, 0]

            clickable = "click" in actions_str
            editable = "edit" in actions_str
            scrollable = "scroll" in actions_str

            nodes.append(
                {
                    "id": node_id,
                    "class_name": cls_name,
                    "clickable": clickable,
                    "editable": editable,
                    "scrollable": scrollable,
                    "text": text,
                    "content_description": desc,
                    "bounds": bounds,
                }
            )

        return nodes

    def _convert_ocr_to_nodes(self, ocr_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Convert OCR text items into pseudo-nodes."""
        nodes = []
        for i, item in enumerate(ocr_items):
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            bounds = item.get("bounds") or [0, 0, 0, 0]
            nodes.append(
                {
                    "id": f"ocr_{i}",
                    "class_name": "TextView",
                    "text": text,
                    "bounds": bounds,
                    "clickable": bool(item.get("clickable", False)),
                    "confidence": float(item.get("confidence", 0.9)),
                }
            )
        return nodes

    def _process_nodes(self, raw_nodes: list[dict[str, Any]]) -> list[SemanticUIElement]:
        """Filter, normalize coordinates, and classify roles."""
        elements: list[SemanticUIElement] = []

        # Determine if the tree coordinates are raw physical pixels or already normalized [0, 1000]
        is_raw_pixels = any(
            isinstance(n.get("bounds"), (list, tuple))
            and len(n["bounds"]) == 4
            and (int(n["bounds"][2]) > 1000 or int(n["bounds"][3]) > 1000)
            for n in raw_nodes
        )

        for idx, node in enumerate(raw_nodes):
            existing_role = str(node.get("role") or "").lower()
            raw_cls = str(node.get("class_name") or node.get("className") or "").lower()
            text = str(node.get("text") or "").strip()
            desc = str(node.get("content_description") or node.get("contentDescription") or "").strip()
            clickable = bool(node.get("clickable", False))
            editable = bool(node.get("editable", False))
            scrollable = bool(node.get("scrollable", False))
            checkable = bool(node.get("checkable", False))
            checked = node.get("checked") if node.get("checked") is not None else node.get("is_checked")
            focused = bool(node.get("focused", False) or node.get("is_focused", False))
            is_password = bool(node.get("is_password", False) or node.get("password", False))

            is_interactive = bool(
                clickable
                or editable
                or scrollable
                or checkable
                or node.get("is_interactive", False)
            )
            if is_interactive and not (clickable or editable or scrollable or checkable):
                if existing_role == "text_field":
                    editable = True
                elif existing_role in ("toggle", "checkbox", "switch"):
                    checkable = True
                else:
                    clickable = True

            # Preferred label: text if present, else content description
            label = text or desc
            is_container = any(c in raw_cls for c in CONTAINER_CLASSES)

            if is_container and not is_interactive and not label:
                continue

            # Skip invisible / zero-dimension items
            bounds = node.get("bounds") or [0, 0, 0, 0]
            if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
                continue

            l, t, r, b = [int(v) for v in bounds]
            # If coordinates are raw physical pixels, normalize to [0, 1000]
            if is_raw_pixels:
                norm_bounds = self.transformer.normalize_bounds((l, t, r, b))
            else:
                norm_bounds = (max(0, l), max(0, t), min(1000, r), min(1000, b))

            width = norm_bounds[2] - norm_bounds[0]
            height = norm_bounds[3] - norm_bounds[1]

            # Drop zero-dimension nodes
            if width <= 0 or height <= 0:
                continue

            # Drop completely off-screen nodes
            if norm_bounds[2] <= 0 or norm_bounds[3] <= 0 or norm_bounds[0] >= 1000 or norm_bounds[1] >= 1000:
                continue

            center = (
                norm_bounds[0] + width // 2,
                norm_bounds[1] + height // 2,
            )

            # Assign semantic role
            role = self._resolve_role(raw_cls, clickable, editable, checkable, scrollable, label, norm_bounds, existing_role)

            node_id = str(node.get("id") or node.get("node_id") or f"elem_{idx}")

            elements.append(
                SemanticUIElement(
                    id=node_id,
                    role=role,
                    text=label,
                    bounds=norm_bounds,
                    center=center,
                    is_interactive=is_interactive,
                    is_focused=focused,
                    is_checked=checked if checkable else None,
                    is_password=is_password,
                    confidence=float(node.get("confidence", 1.0)),
                )
            )

        return elements

    def _resolve_role(
        self,
        cls_name: str,
        clickable: bool,
        editable: bool,
        checkable: bool,
        scrollable: bool,
        label: str,
        bounds: tuple[int, int, int, int],
        existing_role: str = "",
    ) -> str:
        """Map characteristics to a clean semantic role."""
        if existing_role and existing_role not in ("element", "container", "view"):
            return existing_role

        if editable:
            return "text_field"

        # Check explicit class mapping
        for prefix, mapped_role in CLASS_TO_ROLE.items():
            if prefix in cls_name:
                if mapped_role == "label":
                    if clickable:
                        return "button"
                    if bounds[1] < 200 and len(label) < 50 and label:
                        return "heading"
                return mapped_role

        if checkable:
            return "checkbox"
        if clickable:
            return "button"
        if scrollable:
            return "scroll_container"

        # Infer header if text is in upper 20% of screen or has prominent bounds
        if bounds[1] < 200 and len(label) < 40 and label:
            return "heading"

        return "label" if label else "container"

    def _deduplicate_and_merge(self, elements: list[SemanticUIElement]) -> list[SemanticUIElement]:
        """
        Merge parent-child wrappers that represent the exact same interactive target.
        E.g. Clickable LinearLayout enclosing a single TextView.
        """
        if len(elements) <= 1:
            return elements

        merged: list[SemanticUIElement] = []
        skip_indices: set[int] = set()

        for i, parent in enumerate(elements):
            if i in skip_indices:
                continue

            # Look for enclosed child with identical/similar center
            absorb_child = None
            for j in range(i + 1, len(elements)):
                if j in skip_indices:
                    continue
                child = elements[j]

                # Check if child is strictly inside parent bounds
                is_inside = (
                    child.bounds[0] >= parent.bounds[0] - 5
                    and child.bounds[1] >= parent.bounds[1] - 5
                    and child.bounds[2] <= parent.bounds[2] + 5
                    and child.bounds[3] <= parent.bounds[3] + 5
                )

                if is_inside:
                    # If parent had no text but child does, adopt child text
                    if not parent.text and child.text:
                        parent.text = child.text
                        if parent.is_interactive:
                            if child.role in ("toggle", "text_field", "checkbox", "radio_button"):
                                parent.role = child.role
                            else:
                                parent.role = "button"
                        elif child.role != "label":
                            parent.role = child.role
                        skip_indices.add(j)
                        break
                    # If child text matches parent text, drop child
                    elif parent.text and child.text and parent.text == child.text:
                        skip_indices.add(j)
                        break

            merged.append(parent)

        # Filter out empty unlabelled non-interactive containers after merge
        final_elements = [
            e for e in merged
            if e.is_interactive or e.text or e.role in ("heading", "progress_bar", "document")
        ]

        return final_elements

    def _synthesize_summary(
        self,
        elements: list[SemanticUIElement],
        app: str,
        window: str,
    ) -> tuple[str, list[str]]:
        """Generate high-level screen summary and list of primary affordances."""
        interactive_elements = [e for e in elements if e.is_interactive]
        headings = [e.text for e in elements if e.role == "heading" and e.text]

        title = headings[0] if headings else window or app or "Active Screen"

        # Categorize interactive items
        buttons = [e.text for e in interactive_elements if e.role in ("button", "icon_button") and e.text]
        toggles = [e for e in interactive_elements if e.role == "toggle" and e.text]
        inputs = [e.text or "Input" for e in interactive_elements if e.role == "text_field"]

        parts = [f"{app or 'System'} screen: '{title}'"]
        if interactive_elements:
            parts.append(f"with {len(interactive_elements)} interactive elements")
        else:
            parts.append("with informational view")

        summary = " ".join(parts) + "."

        # Synthesize affordances
        affordances: list[str] = []
        if inputs:
            affordances.append(f"Type in {inputs[0]}")
        for tog in toggles[:2]:
            state = "OFF" if tog.is_checked is False else "ON"
            affordances.append(f"Toggle {tog.text} (currently {state})")
        for btn in buttons[:4]:
            affordances.append(f"Tap '{btn}'")

        return summary, affordances
