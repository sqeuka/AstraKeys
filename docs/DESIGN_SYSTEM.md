# AstraKeys desktop design system

The current Windows desktop interface exposes exactly three built-in palettes. Their purpose is to provide distinct contrast and warmth while keeping controls, status colors, overlays and dialogs consistent.

## Official palettes

| Palette | Key | Visual direction | Main background | Main accent |
|---|---|---|---|---|
| Оригинал / Original | `gold` | Clean black with classic gold | `#0a0a0a` | `#d4af37` |
| Графит / Graphite | `graphite` | Dark graphite with warm camel | `#17191b` | `#c49a6c` |
| Светлая / Light | `light` | Warm milk/beige with muted mint | `#f4f1e9` | `#8eaa9b` |

### Original
- Surfaces: black, charcoal and near-black.
- Primary accent: classic gold.
- Text: warm off-white with muted neutral secondary text.

### Graphite
- Surfaces: graphite and slate.
- Primary accent: warm camel.
- Text: warm ivory; borders remain low-contrast graphite.

### Light
- Surfaces: warm milk and beige.
- Primary accent: muted mint.
- Text: deep green-grey with soft sage borders.

## Palette invariants

- `BUILTIN_THEME_KEYS` is exactly `("gold", "graphite", "light")`.
- Theme selection in the desktop title bar lists those three palettes directly; there is no cycle-only or custom-palette menu item.
- The active selection is visibly checked in the palette menu.
- All three palettes share the same semantic token contract, including panel/input surfaces, primary/secondary text, accent hover/press states, borders, danger/success states, selection and scrollbars.
- The overlay reads the active application palette, so its colors follow the selected desktop theme.

## Saved-settings migration

Older releases may store theme keys that are no longer available. On load they are mapped as follows:

| Saved key | New palette |
|---|---|
| `gold`, `mono` | Original |
| `sand` | Light |
| `blue`, `purple`, `green`, `pink`, `red`, `cyan`, `orange`, `custom` | Graphite |
| Unknown or malformed key | Graphite |

The migration is applied in memory during settings restoration. The current theme key is persisted on the next normal settings save. Unknown custom color payloads are not reactivated as a fourth user-facing palette.

## Implementation and tests

- Palette tokens and migration are defined in `astrakeys_ui/theme_engine.py`.
- The title-bar palette menu is built in `astrakeys_ui/main_window_builder.py`.
- RU/EN palette names live in `astrakeys_ui/translations.py`.
- `tests/test_theme_engine.py` verifies the three-key invariant, complete token contract, stylesheet generation and saved-key migration.
- `tests/test_main_window_builder_exercise.py` verifies that the menu exposes exactly the three official choices.
