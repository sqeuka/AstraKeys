# AstraKeys UI design system

The desktop and Android interfaces share one palette and the same semantic color rules. Each platform renders them with its native toolkit (PyQt6/QSS and Jetpack Compose).

## Core palette

| Role | Hex | Use |
|---|---:|---|
| Night canvas | #0B1118 | Main app background |
| Canvas lift | #101923 | Header, navigation and quiet sections |
| Surface | #131E29 | Cards and primary panels |
| Raised surface | #1B2936 | Secondary controls and hover surfaces |
| Input | #0E1822 | Text inputs and editor surfaces |
| Primary text | #F0F4F6 | Titles and important content |
| Secondary text | #A2AFBA | Descriptions and metadata |
| Muted text | #71818F | Hints and low-priority labels |
| Champagne | #D9B66F | Primary action, selected state and key focus |
| Champagne hover | #E8CA8A | Hover/focus highlight |
| Champagne pressed | #B28C49 | Pressed state and gradient depth |
| Teal | #78B8AE | Connected/ready/positive states and secondary emphasis |
| Danger | #D87373 | Destructive actions and recording/error status |
| Border | #2A3A48 | Quiet separators and panel outlines |

## Rules

- Use the deep blue-charcoal canvas instead of absolute black. Surfaces differ by value, not by competing saturated hues.
- Champagne is a deliberate accent, not a background fill for every panel. Reserve it for the most important action, selected navigation, focused controls and playback emphasis.
- Teal communicates a distinct semantic state: connected, ready, enabled or successfully completed. Do not mix it randomly with champagne for decoration.
- Keep primary text close to neutral white and metadata blue-grey. Avoid low-contrast grey-on-grey text.
- Prefer one quiet border per panel. Avoid nested outlines, bright gradients, heavy shadows and repeated badges.
- Use consistent spacing (multiples of 4 px/dp), 10–14 px/dp control radii and 16–26 px/dp hero/card radii.
- Keep motion short and functional: roughly 160–200 ms with ease-out curves. Respect reduced-motion expectations where a platform exposes them.

## Platform mapping

- Desktop: astrakeys_ui/theme_engine.py is the palette source for the default gold theme. QSS states are semantic and toolkit-native.
- Android: MainActivity.kt maps the same tokens to Compose colors and native Compose Animation APIs.
- The gold theme is the default AstraKeys identity; other user-selectable palettes remain available.
