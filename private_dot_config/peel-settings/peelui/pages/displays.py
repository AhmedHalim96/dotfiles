"""Displays tab: resolution, refresh, arrangement, scale and rotation."""

from __future__ import annotations

import json
import shutil

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from ..common import run
from ..display_arrangement import MonitorArrangement
from ..display_geometry import normalize_positions
from ..widgets import NumberRow

TRANSFORMS = [
    (0, "Normal"),
    (1, "90° counter-clockwise"),
    (2, "180°"),
    (3, "270° counter-clockwise"),
    (4, "Flipped vertically"),
    (5, "Flipped 90°"),
    (6, "Flipped 180°"),
    (7, "Flipped 270°"),
]
TRANSFORM_BY_NAME = {
    "normal": 0,
    "90": 1,
    "180": 2,
    "270": 3,
    "flipped": 4,
    "flipped-90": 5,
    "flipped-180": 6,
    "flipped-270": 7,
}


def _round_refresh(value) -> float:
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return 60.0


def _format_hz(value: float) -> str:
    rounded = _round_refresh(value)
    if abs(rounded - round(rounded)) < 0.05:
        return str(int(round(rounded)))
    if abs(rounded * 100 - round(rounded * 100)) < 0.05:
        return f"{rounded:.2f}".rstrip("0").rstrip(".")
    return f"{rounded:.3f}".rstrip("0").rstrip(".")


def _format_mode(mode: dict) -> str:
    return (
        f"{int(mode['width'])} × {int(mode['height'])} @ "
        f"{_format_hz(mode['refresh'])} Hz"
    )


def detect_outputs() -> tuple[list[dict], str]:
    """Return live wlr-randr outputs in a UI-friendly shape."""
    wlr = shutil.which("wlr-randr")
    if not wlr:
        return [], "wlr-randr was not found on PATH"
    try:
        result = run([wlr, "--json"], timeout=8)
    except Exception as exc:  # noqa: BLE001 - shown as a UI hint
        return [], str(exc)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        return [], detail[-1] if detail else "wlr-randr failed"
    try:
        raw = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        return [], f"Could not parse wlr-randr output: {exc}"
    if not isinstance(raw, list):
        return [], "wlr-randr returned an unexpected response"

    outputs: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        modes: list[dict] = []
        seen: set[tuple[int, int, float]] = set()
        raw_modes = item.get("modes")
        if isinstance(raw_modes, list):
            for mode in raw_modes:
                if not isinstance(mode, dict):
                    continue
                try:
                    width = int(mode.get("width"))
                    height = int(mode.get("height"))
                    refresh = _round_refresh(mode.get("refresh"))
                except (TypeError, ValueError):
                    continue
                if width <= 0 or height <= 0 or refresh <= 0:
                    continue
                key = (width, height, refresh)
                if key in seen:
                    continue
                seen.add(key)
                modes.append(
                    {
                        "width": width,
                        "height": height,
                        "refresh": refresh,
                        "preferred": bool(mode.get("preferred", False)),
                        "current": bool(mode.get("current", False)),
                    }
                )
        modes.sort(
            key=lambda mode: (
                -(mode["width"] * mode["height"]),
                -mode["width"],
                -mode["height"],
                -mode["refresh"],
            )
        )
        position = item.get("position")
        if not isinstance(position, dict):
            position = {}
        try:
            x = int(position.get("x", 0))
            y = int(position.get("y", 0))
        except (TypeError, ValueError):
            x, y = 0, 0
        try:
            scale = float(item.get("scale", 1.0))
        except (TypeError, ValueError):
            scale = 1.0
        transform = str(item.get("transform") or "normal").lower()
        outputs.append(
            {
                "name": name,
                "description": str(item.get("description") or ""),
                "make": str(item.get("make") or ""),
                "model": str(item.get("model") or ""),
                "serial": str(item.get("serial") or ""),
                "enabled": bool(item.get("enabled", True)),
                "modes": modes,
                "x": x,
                "y": y,
                "scale": scale,
                "rr": TRANSFORM_BY_NAME.get(transform, 0),
                "vrr": bool(item.get("adaptive_sync", False)),
            }
        )
    outputs.sort(key=lambda output: (output["x"], output["y"], output["name"]))
    return outputs, ""


def _fallback_mode() -> dict:
    return {"width": 1920, "height": 1080, "refresh": 60.0}


def _snap_mode(modes: list[dict], cfg: dict) -> tuple[int, int, float]:
    width = int(cfg.get("width") or 1920)
    height = int(cfg.get("height") or 1080)
    refresh = _round_refresh(cfg.get("refresh") or 60)
    same_size = [
        mode
        for mode in modes
        if int(mode["width"]) == width and int(mode["height"]) == height
    ]
    if not same_size:
        return width, height, refresh
    nearest = min(same_size, key=lambda mode: abs(mode["refresh"] - refresh))
    return int(nearest["width"]), int(nearest["height"]), nearest["refresh"]


def _mode_index(modes: list[dict], cfg: dict) -> int:
    width, height, refresh = _snap_mode(modes, cfg)
    for index, mode in enumerate(modes):
        if (
            int(mode["width"]) == width
            and int(mode["height"]) == height
            and abs(mode["refresh"] - refresh) < 0.001
        ):
            return index
    return 0 if modes else Gtk.INVALID_LIST_POSITION


class DisplaysPageMixin:
    def build_displays_page(self):
        self._display_widgets: list[dict] = []
        self._display_group_rows: list[Gtk.Widget] = []
        self._unconnected_displays: list[dict] = []
        self._displays_guard = False
        self._displays_cleared = False
        self._displays_dragging = False
        self._selected_display: str | None = None
        self._unconnected_note: Gtk.Widget | None = None
        self._no_displays_row: Gtk.Widget | None = None

        intro = Adw.PreferencesGroup(
            title="Displays",
            description=(
                "Manage Mango display outputs: resolution, refresh rate, scale, "
                "arrangement, rotation and VRR. Apply saves monitor_rule entries "
                "and reloads Mango."
            ),
        )
        rescan_row = Adw.ActionRow(
            title="Detect displays",
            subtitle="Reload connected outputs and modes from wlr-randr",
        )
        rescan_button = Gtk.Button(label="Rescan")
        rescan_button.set_valign(Gtk.Align.CENTER)
        rescan_button.connect("clicked", self._on_rescan_displays)
        rescan_row.add_suffix(rescan_button)
        intro.add(rescan_row)

        clear_row = Adw.ActionRow(
            title="Clear generated rules",
            subtitle=(
                "Remove overrides from settings so the hand-written "
                "~/.config/mango/conf.d/monitors.conf rules apply again"
            ),
        )
        clear_button = Gtk.Button(label="Clear")
        clear_button.add_css_class("destructive-action")
        clear_button.set_valign(Gtk.Align.CENTER)
        clear_button.connect("clicked", self._on_clear_displays)
        clear_row.add_suffix(clear_button)
        intro.add(clear_row)

        arrangement_group = Adw.PreferencesGroup(
            title="Arrangement",
            description=(
                "Drag displays to arrange them. Edges and centres snap; "
                "coordinates are normalised to stay non-negative for XWayland."
            ),
        )
        self.arrangement = MonitorArrangement(
            displays_provider=self._arrangement_displays,
            on_select=self._on_arrangement_select,
            on_move=self._on_arrangement_move,
            on_drag_end=self._on_arrangement_drag_end,
        )
        arrangement_frame = Gtk.Box()
        arrangement_frame.add_css_class("peel-display-arrangement-frame")
        arrangement_frame.set_margin_top(6)
        arrangement_frame.set_margin_bottom(8)
        arrangement_frame.set_margin_start(10)
        arrangement_frame.set_margin_end(10)
        arrangement_frame.append(self.arrangement)
        arrangement_row = Adw.PreferencesRow()
        arrangement_row.set_activatable(False)
        arrangement_row.set_selectable(False)
        arrangement_row.set_child(arrangement_frame)
        arrangement_group.add(arrangement_row)

        self.displays_list_group = Adw.PreferencesGroup(
            title="Display settings",
            description=(
                "Select a monitor on the arrangement above to edit its settings. "
                "Rules are generated to ~/.config/mango/conf.d/peel-displays.conf "
                "and sourced before conf.d/monitors.conf."
            ),
        )
        self.display_selector_row = Adw.ActionRow(
            title="Display",
            subtitle="Choose a monitor to configure",
        )
        self._display_selector_model = Gtk.StringList.new([])
        self._display_selector_names: tuple[str, ...] = ()
        self.display_selector = Gtk.DropDown(model=self._display_selector_model)
        self.display_selector.set_valign(Gtk.Align.CENTER)
        self.display_selector_row.add_suffix(self.display_selector)
        self.display_selector.connect(
            "notify::selected", self._on_display_selector_changed
        )
        self.displays_list_group.add(self.display_selector_row)
        self._rebuild_display_rows(self.settings.get("displays") or [])
        return self.make_page(
            [intro, arrangement_group, self.displays_list_group]
        )

    # ---- Live detection -----------------------------------------------

    def _on_rescan_displays(self, _button):
        current = self._collect_display_entries()
        self._rebuild_display_rows(current)
        self.toast("Display outputs refreshed")

    def _on_clear_displays(self, _button):
        has_saved = any(
            isinstance(item, dict) and item.get("name")
            for item in (self.settings.get("displays") or [])
        )
        has_edits = any(
            state.get("persisted") or state.get("touched")
            for state in getattr(self, "_display_widgets", [])
        ) or bool(self._unconnected_displays)
        if not has_saved and not has_edits and not self._displays_cleared:
            self.toast("No generated display overrides to clear")
            return
        self._displays_cleared = True
        self._rebuild_display_rows([])
        self.mark_dirty("displays")
        self.toast("Display overrides cleared")

    def _saved_entry_for_live(self, output: dict) -> dict:
        modes = output.get("modes") or []
        current = next((mode for mode in modes if mode.get("current")), None)
        if current is None:
            current = next(
                (mode for mode in modes if mode.get("preferred")),
                modes[0] if modes else _fallback_mode(),
            )
        return {
            "name": output["name"],
            "enabled": bool(output.get("enabled", True)),
            "width": int(current["width"]),
            "height": int(current["height"]),
            "refresh": _round_refresh(current["refresh"]),
            "x": int(output.get("x", 0)),
            "y": int(output.get("y", 0)),
            "scale": round(float(output.get("scale", 1.0)), 2),
            "rr": int(output.get("rr", 0)),
            "vrr": bool(output.get("vrr", False)),
            "primary": False,
        }

    @staticmethod
    def _output_from_saved(cfg: dict) -> dict:
        mode = {
            "width": int(cfg.get("width") or 1920),
            "height": int(cfg.get("height") or 1080),
            "refresh": _round_refresh(cfg.get("refresh") or 60),
            "preferred": False,
            "current": True,
        }
        return {
            "name": str(cfg.get("name") or ""),
            "description": "Saved rule — output not detected",
            "make": "",
            "model": "",
            "serial": "",
            "enabled": bool(cfg.get("enabled", True)),
            "modes": [mode],
            "x": int(cfg.get("x", 0)),
            "y": int(cfg.get("y", 0)),
            "scale": float(cfg.get("scale", 1.0)),
            "rr": int(cfg.get("rr", 0)),
            "vrr": bool(cfg.get("vrr", False)),
        }

    # ---- Arrangement canvas -------------------------------------------

    def _arrangement_displays(self) -> list[dict]:
        return [
            self._display_cfg_from_state(state)
            for state in getattr(self, "_display_widgets", [])
        ]

    def _on_arrangement_select(self, name: str):
        if name and name != getattr(self, "_selected_display", None):
            self._set_selected_display(name)

    def _on_display_selector_changed(self, *_args):
        if self._displays_guard:
            return
        index = self.display_selector.get_selected()
        states = getattr(self, "_display_widgets", [])
        if 0 <= index < len(states):
            self._set_selected_display(states[index]["name"])

    def _sync_display_selector(self):
        names = [state["name"] for state in getattr(self, "_display_widgets", [])]
        selected = getattr(self, "_selected_display", None)
        if names and selected not in names:
            selected = names[0]
        if not names:
            selected = None
        self._selected_display = selected
        guard = self._displays_guard
        self._displays_guard = True
        try:
            names_tuple = tuple(names)
            if names_tuple != self._display_selector_names:
                self._display_selector_model = Gtk.StringList.new(list(names_tuple))
                self._display_selector_names = names_tuple
                self.display_selector.set_model(self._display_selector_model)
            if names:
                self.display_selector.set_selected(names.index(selected))
            else:
                self.display_selector.set_selected(Gtk.INVALID_LIST_POSITION)
            self.display_selector_row.set_visible(bool(names))
            self.display_selector_row.set_sensitive(bool(names))
        finally:
            self._displays_guard = guard

    def _set_selected_display(self, name: str | None):
        states = getattr(self, "_display_widgets", [])
        names = [state["name"] for state in states]
        selected = name if name in names else (names[0] if names else None)
        if selected == getattr(self, "_selected_display", None):
            arrangement = getattr(self, "arrangement", None)
            if arrangement is not None and arrangement.selected != selected:
                arrangement.set_selected(selected)
                arrangement.queue_draw()
            return
        self._selected_display = selected
        self._sync_display_selector()
        self._show_selected_display()

    def _show_selected_display(self):
        self._clear_display_group()
        selected = getattr(self, "_selected_display", None)
        states = getattr(self, "_display_widgets", [])
        state = next((item for item in states if item["name"] == selected), None)
        if state is not None:
            for row in state.get("rows", []):
                self._add_display_row(row)
            self._refresh_display_summary(state)
        elif getattr(self, "_no_displays_row", None) is not None:
            self._add_display_row(self._no_displays_row)
        unconnected = getattr(self, "_unconnected_note", None)
        if unconnected is not None:
            self._add_display_row(unconnected)
        arrangement = getattr(self, "arrangement", None)
        if arrangement is not None:
            arrangement.set_selected(state["name"] if state is not None else None)
            arrangement.queue_draw()

    def _on_arrangement_move(self, name: str, x: int, y: int):
        states = getattr(self, "_display_widgets", [])
        target = next((state for state in states if state["name"] == name), None)
        if target is None:
            return
        if getattr(self, "_selected_display", None) != name:
            self._set_selected_display(name)
        self._displays_guard = True
        try:
            if not self._displays_dragging:
                self._displays_dragging = True
                # Let a drag pass through negative coordinates; the release
                # normalises the whole layout back to non-negative positions.
                for state in states:
                    state["x_row"].spin.set_range(-99999, 99999)
                    state["y_row"].spin.set_range(-99999, 99999)
            for state in states:
                state["touched"] = True
            target["x_row"].set_value(float(x))
            target["y_row"].set_value(float(y))
        finally:
            self._displays_guard = False
        self._displays_cleared = False
        self.mark_dirty("displays")
        self._refresh_display_summary(target)
        if getattr(self, "arrangement", None) is not None:
            self.arrangement.set_selected(name)

    def _on_arrangement_drag_end(self):
        states = getattr(self, "_display_widgets", [])
        if not states:
            return
        positions = normalize_positions(
            [self._display_cfg_from_state(state) for state in states]
        )
        self._displays_dragging = False
        changed = False
        self._displays_guard = True
        try:
            for state in states:
                state["x_row"].spin.set_range(0, 99999)
                state["y_row"].spin.set_range(0, 99999)
                position = positions.get(state["name"])
                if position is None:
                    continue
                current = (
                    int(round(state["x_row"].get_value())),
                    int(round(state["y_row"].get_value())),
                )
                if current != position:
                    state["x_row"].set_value(float(position[0]))
                    state["y_row"].set_value(float(position[1]))
                    changed = True
                state["touched"] = True
        finally:
            self._displays_guard = False
        self._displays_cleared = False
        self.mark_dirty("displays")
        if changed:
            for state in states:
                self._refresh_display_summary(state)
        if getattr(self, "arrangement", None) is not None:
            self.arrangement.queue_draw()

    # ---- Row construction ---------------------------------------------

    def _clear_display_group(self):
        for row in self._display_group_rows:
            try:
                self.displays_list_group.remove(row)
            except Exception:  # noqa: BLE001 - already removed
                pass
        self._display_group_rows = []

    def _clear_display_rows(self):
        self._clear_display_group()
        self._display_widgets = []
        self._unconnected_note = None
        self._no_displays_row = None

    def _add_display_row(self, row: Gtk.Widget):
        self.displays_list_group.add(row)
        self._display_group_rows.append(row)

    def _rebuild_display_rows(self, saved_displays: list[dict]):
        previous = getattr(self, "_selected_display", None)
        self._selected_display = None
        self._displays_guard = True
        try:
            self._clear_display_rows()
            self._unconnected_displays = []
            saved = [dict(item) for item in (saved_displays or []) if isinstance(item, dict)]
            saved_by_name = {
                str(item.get("name")): item for item in saved if item.get("name")
            }
            live, error = detect_outputs()
            if not live and error and saved:
                live = [self._output_from_saved(item) for item in saved]
                error = ""
            elif live:
                live_names = {output["name"] for output in live}
                self._unconnected_displays = [
                    dict(item)
                    for item in saved
                    if item.get("name") and item["name"] not in live_names
                ]

            if not live:
                row = Adw.ActionRow(
                    title="No displays detected",
                    subtitle=error or "wlr-randr returned no outputs",
                )
                row.set_activatable(False)
                row.set_selectable(False)
                self._no_displays_row = row
            else:
                for output in live:
                    saved_cfg = saved_by_name.get(output["name"])
                    persisted = saved_cfg is not None
                    cfg = (
                        dict(saved_cfg)
                        if persisted
                        else self._saved_entry_for_live(output)
                    )
                    modes = [dict(mode) for mode in output.get("modes") or []]
                    width, height, refresh = _snap_mode(modes, cfg)
                    cfg["width"], cfg["height"], cfg["refresh"] = (
                        width,
                        height,
                        refresh,
                    )
                    if not modes:
                        modes = [_fallback_mode()]
                    if not any(
                        int(mode["width"]) == int(cfg["width"])
                        and int(mode["height"]) == int(cfg["height"])
                        and abs(mode["refresh"] - cfg["refresh"]) < 0.001
                        for mode in modes
                    ):
                        modes.append(
                            {
                                "width": int(cfg["width"]),
                                "height": int(cfg["height"]),
                                "refresh": _round_refresh(cfg["refresh"]),
                            }
                        )
                        modes.sort(
                            key=lambda mode: (
                                -(mode["width"] * mode["height"]),
                                -mode["width"],
                                -mode["height"],
                                -mode["refresh"],
                            )
                        )
                    self._add_display_controls(output, cfg, modes, persisted)

                if self._unconnected_displays:
                    names = ", ".join(
                        str(item.get("name"))
                        for item in self._unconnected_displays
                        if item.get("name")
                    )
                    note = Adw.ActionRow(
                        title="Saved rules for disconnected outputs",
                        subtitle=f"{names} — kept until cleared",
                    )
                    note.set_activatable(False)
                    note.set_selectable(False)
                    self._unconnected_note = note

                names = [state["name"] for state in self._display_widgets]
                if previous in names:
                    self._selected_display = previous
                elif names:
                    self._selected_display = names[0]

            self._sync_display_selector()
            self._show_selected_display()
        finally:
            self._displays_guard = False

    def _add_display_controls(
        self,
        output: dict,
        cfg: dict,
        modes: list[dict],
        persisted: bool,
    ):
        name = output["name"]
        state: dict = {
            "name": name,
            "modes": modes,
            "persisted": persisted,
            "touched": False,
            "rows": [],
        }
        rows: list[Gtk.Widget] = state["rows"]
        description = output.get("description") or ""
        if description:
            detail = Adw.ActionRow(title="Output", subtitle=description)
            detail.set_activatable(False)
            detail.set_selectable(False)
            rows.append(detail)

        enabled_switch = Adw.SwitchRow(
            title="Enabled",
            subtitle="Turn this display output on or off",
        )
        enabled_switch.set_active(bool(cfg.get("enabled", True)))
        rows.append(enabled_switch)
        state["enabled_switch"] = enabled_switch

        mode_row = Adw.ActionRow(
            title="Mode",
            subtitle="Resolution and refresh rate",
        )
        if modes:
            mode_dropdown = Gtk.DropDown.new_from_strings(
                [_format_mode(mode) for mode in modes]
            )
            mode_dropdown.set_selected(_mode_index(modes, cfg))
            state["mode_row"] = mode_row
        else:
            mode_dropdown = Gtk.DropDown.new_from_strings(["No modes reported"])
            mode_dropdown.set_sensitive(False)
        mode_dropdown.set_valign(Gtk.Align.CENTER)
        mode_row.add_suffix(mode_dropdown)
        state["mode_dropdown"] = mode_dropdown
        rows.append(mode_row)

        x_row = NumberRow(
            "Horizontal position",
            "X offset from the left edge; keep non-negative for XWayland",
            int(cfg.get("x", 0)),
            0,
            99999,
            1,
            0,
            lambda *_: None,
            "px",
        )
        y_row = NumberRow(
            "Vertical position",
            "Y offset from the top edge",
            int(cfg.get("y", 0)),
            0,
            99999,
            1,
            0,
            lambda *_: None,
            "px",
        )
        scale_row = NumberRow(
            "Scale",
            "UI scale factor (1.25 = 125%)",
            float(cfg.get("scale", 1.0)),
            0.5,
            4.0,
            0.05,
            2,
            lambda *_: None,
            "×",
        )
        rotation_row = Adw.ActionRow(
            title="Rotation and flip",
            subtitle="Output transform",
        )
        rotation_dropdown = Gtk.DropDown.new_from_strings(
            [label for _value, label in TRANSFORMS]
        )
        rotation_values = [value for value, _label in TRANSFORMS]
        rr = int(cfg.get("rr", 0))
        rotation_dropdown.set_selected(
            rotation_values.index(rr) if rr in rotation_values else 0
        )
        rotation_dropdown.set_valign(Gtk.Align.CENTER)
        rotation_row.add_suffix(rotation_dropdown)
        state["rotation_row"] = rotation_row
        state["rotation_dropdown"] = rotation_dropdown

        vrr_switch = Adw.SwitchRow(
            title="Variable refresh rate",
            subtitle="Enable adaptive sync (VRR) when the display supports it",
        )
        vrr_switch.set_active(bool(cfg.get("vrr", False)))
        primary_switch = Adw.SwitchRow(
            title="Primary for XWayland",
            subtitle="Use this output as the RandR primary; only one can be primary",
        )
        primary_switch.set_active(bool(cfg.get("primary", False)))

        state["x_row"] = x_row
        state["y_row"] = y_row
        state["scale_row"] = scale_row
        state["vrr_switch"] = vrr_switch
        state["primary_switch"] = primary_switch

        rows.extend(
            (x_row, y_row, scale_row, rotation_row, vrr_switch, primary_switch)
        )

        # Connect only after all initial values are in place.
        enabled_switch.connect(
            "notify::active",
            lambda row, _param, st=state: self._on_display_enabled_toggled(
                st, row
            ),
        )
        mode_dropdown.connect(
            "notify::selected",
            lambda *_args, st=state: self._on_display_control_changed(st),
        )
        x_row.spin.connect(
            "value-changed",
            lambda *_args, st=state: self._on_display_control_changed(st),
        )
        y_row.spin.connect(
            "value-changed",
            lambda *_args, st=state: self._on_display_control_changed(st),
        )
        scale_row.spin.connect(
            "value-changed",
            lambda *_args, st=state: self._on_display_control_changed(st),
        )
        rotation_dropdown.connect(
            "notify::selected",
            lambda *_args, st=state: self._on_display_control_changed(st),
        )
        vrr_switch.connect(
            "notify::active",
            lambda *_args, st=state: self._on_display_control_changed(st),
        )
        primary_switch.connect(
            "notify::active",
            lambda row, _param, st=state: self._on_primary_toggled(st, row),
        )

        self._sync_display_sensitivity(state)
        self._refresh_display_summary(state)
        self._display_widgets.append(state)

    # ---- Interaction ---------------------------------------------------

    def _sync_display_sensitivity(self, state: dict):
        enabled = state["enabled_switch"].get_active()
        for key in (
            "mode_row",
            "rotation_row",
            "x_row",
            "y_row",
            "scale_row",
            "vrr_switch",
            "primary_switch",
        ):
            widget = state.get(key)
            if widget is not None:
                widget.set_sensitive(enabled)

    def _on_display_enabled_toggled(self, state: dict, _switch):
        self._sync_display_sensitivity(state)
        self._on_display_control_changed(state)

    def _on_primary_toggled(self, state: dict, switch):
        if self._displays_guard:
            return
        if switch.get_active():
            self._displays_guard = True
            try:
                for other in self._display_widgets:
                    if other is not state:
                        other["primary_switch"].set_active(False)
                for item in self._unconnected_displays:
                    item["primary"] = False
            finally:
                self._displays_guard = False
        self._on_display_control_changed(state)

    def _on_display_control_changed(self, state: dict):
        if self._displays_guard:
            return
        state["touched"] = True
        self._displays_cleared = False
        self.mark_dirty("displays")
        self._refresh_display_summary(state)

    def _display_cfg_from_state(self, state: dict) -> dict:
        modes = state["modes"]
        selected = state["mode_dropdown"].get_selected()
        mode = (
            modes[selected]
            if 0 <= selected < len(modes)
            else (modes[0] if modes else _fallback_mode())
        )
        rotation = state["rotation_dropdown"].get_selected()
        rr = (
            TRANSFORMS[rotation][0]
            if 0 <= rotation < len(TRANSFORMS)
            else 0
        )
        return {
            "name": state["name"],
            "enabled": bool(state["enabled_switch"].get_active()),
            "width": int(mode["width"]),
            "height": int(mode["height"]),
            "refresh": _round_refresh(mode["refresh"]),
            "x": int(round(state["x_row"].get_value())),
            "y": int(round(state["y_row"].get_value())),
            "scale": round(state["scale_row"].get_value(), 2),
            "rr": rr,
            "vrr": bool(state["vrr_switch"].get_active()),
            "primary": bool(state["primary_switch"].get_active()),
        }

    def _refresh_display_summary(self, state: dict):
        cfg = self._display_cfg_from_state(state)
        refresh = _format_hz(cfg["refresh"])
        scale = f"{cfg['scale']:g}"
        summary = (
            f"{cfg['width']} × {cfg['height']} @ {refresh} Hz · "
            f"{scale}× · {cfg['x']}, {cfg['y']}"
        )
        if not cfg["enabled"]:
            summary = "Disabled · " + summary
        if cfg["rr"]:
            label = TRANSFORMS[cfg["rr"]][1]
            summary += f" · {label}"
        if cfg["vrr"]:
            summary += " · VRR"
        if cfg["primary"]:
            summary += " · primary"
        if (
            state["name"] == getattr(self, "_selected_display", None)
            and getattr(self, "display_selector_row", None) is not None
        ):
            self.display_selector_row.set_subtitle(summary)
        arrangement = getattr(self, "arrangement", None)
        if arrangement is not None:
            arrangement.queue_draw()

    # ---- Populate / collect -------------------------------------------

    def populate_displays(self, settings: dict):
        self._displays_guard = True
        try:
            self._displays_cleared = False
            self._displays_dragging = False
            self._rebuild_display_rows(settings.get("displays") or [])
        finally:
            self._displays_guard = False

    def _collect_display_entries(self) -> list[dict]:
        if getattr(self, "_displays_cleared", False):
            return []
        entries = [
            self._display_cfg_from_state(state)
            for state in getattr(self, "_display_widgets", [])
            if state.get("persisted") or state.get("touched")
        ]
        seen = {entry["name"] for entry in entries}
        for item in getattr(self, "_unconnected_displays", []):
            name = str(item.get("name") or "")
            if name and name not in seen:
                entries.append(dict(item))
                seen.add(name)
        return entries

    def collect_displays(self, data: dict):
        if not getattr(self, "dirty", {}).get("displays"):
            return
        data["displays"] = self._collect_display_entries()
