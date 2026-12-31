"""Pure helpers for dock client filtering, menus and client actions.

Kept stdlib-only so the logic can be unit-tested without GTK or a running
compositor. The dock mixes these with its GTK/layer-shell code. The
implementation is split across focused modules and re-exported here.
"""

from __future__ import annotations

from .dock_clients_core import (
    client_window_id,
    CLIENT_ACTION_FUNCTIONS,
    _int_tags,
    _client_id,
    _monitor_geometry,
    pair_monitor_names,
    parse_all_tags,
    refresh_remembered_tags,
    remember_minimized_guesses,
    client_display_tags,
    client_on_active_tag,
    current_tag_clients,
    dock_window_snapshot,
)

from .dock_clients_context import (
    client_context_data,
    CHROMIUM_BROWSER_NAMES,
    FIREFOX_BROWSER_NAMES,
    TERMINAL_NAMES,
    APP_TASK_LABELS,
    _identity_tokens,
    browser_family,
    is_terminal_app,
    _canonical_task,
    _desktop_task_specs,
    app_context_tasks,
    app_task_argv,
    CLIENT_STATE_MENU,
    CLIENT_ACTION_MENU,
    client_context_menu_sections,
)

from .dock_clients_layout import (
    update_dock_pins,
    client_action_function,
    _normalize_pinned_entries,
    has_dock_content,
    merge_preview_clients,
    client_group_key,
    compose_dock_items,
    dock_item_identity,
    dock_row_positions,
    window_count_badge_text,
    PREVIEW_CARD_WIDTH,
    PREVIEW_CARD_HEIGHT,
    PREVIEW_CARD_GAP,
    PREVIEW_CARD_PAD,
    PREVIEW_CARD_MARGIN,
    PREVIEW_MAX_COLUMNS,
    PREVIEW_THUMB_PAD,
    PREVIEW_THUMB_GAP,
    PREVIEW_FOOTER_HEIGHT,
    PREVIEW_THUMB_MAX_WIDTH,
    PREVIEW_THUMB_MAX_HEIGHT,
    PREVIEW_CONTROL_RADIUS,
    PREVIEW_CONTROL_INSET,
    PREVIEW_CONTROL_GAP,
    PREVIEW_CONTROLS,
    preview_control_layout,
    preview_card_size,
    preview_grid_layout,
)
