# AstraKeys UI design system

AstraKeys exposes exactly three built-in palettes. Desktop uses PyQt6/QSS; Android uses Jetpack Compose and native Compose animations.

## 1. Original — pure black + gold

| Token | Hex |
|---|---:|
| Background | #000000 |
| Raised canvas | #080808 |
| Surface | #101010 |
| Raised surface | #181611 |
| Input | #090909 |
| Main text | #F5F1E8 |
| Muted text | #B8AE95 |
| Gold accent | #D4AF37 |
| Gold hover | #F0CC5C |
| Gold pressed | #A9841E |

Classic AstraKeys identity: pure black canvas and gold for primary actions, selected states and important emphasis.

## 2. Graphite — graphite + warm wood / camel

| Token | Hex |
|---|---:|
| Background | #17191C |
| Raised canvas | #1E2125 |
| Surface | #25292D |
| Raised surface | #2D3236 |
| Input | #1D2226 |
| Main text | #F3EEE7 |
| Muted text | #B8ADA1 |
| Camel accent | #C49A6C |
| Camel hover | #D6B08A |
| Camel pressed | #A77D53 |

A calm, warm dark palette. Avoid cold purple/blue accents; warm camel is the only brand accent.

## 3. Light — milk / warm beige + soft mint

| Token | Hex |
|---|---:|
| Background | #F5F2EA |
| Raised canvas | #EEEAE0 |
| Surface | #FFFDF7 |
| Raised surface | #F2F1E9 |
| Input | #FFFEFA |
| Main text | #29383A |
| Muted text | #657678 |
| Mint accent | #4F8D7E |
| Mint hover | #68A595 |
| Mint pressed | #3B7468 |

Warm ivory surfaces with a muted mint accent, dark readable text and quiet borders.

## Shared rules

- The theme menu must expose only Original, Graphite and Light.
- Gold, camel and mint belong to their own palette; do not combine all three in one screen.
- Use semantic success/danger colors only for status and feedback, not decoration.
- Keep primary text strong, metadata legible and borders quiet.
- Avoid excessive gradients, nested borders and noisy badges.
- Prefer consistent 4 px spacing increments, 10–14 px control radii and 16–26 px major card radii.
- Keep transitions short (about 160–200 ms) and functional.


## Desktop layout refinement

The desktop player uses a quiet, task-first hierarchy:
- Primary navigation is a segmented row. The selected section gets the palette's soft accent, not a bright filled button.
- Playlist title and item count share one line; search and the track list stay grouped below.
- The current track is visible beside the player heading. A thin progress line communicates playback position without adding another card or badge.
- Transport actions sit on one subdued surface. Play remains the sole strong primary action; freeze, record, next, pause and recordings stay secondary.
- Use monochrome text symbols for compact actions rather than platform-dependent colored emoji glyphs.
- Keep the existing three palettes and use their semantic tokens for every new surface and interaction state.

## Compatibility

Legacy saved theme names are mapped automatically:
- gold / mono -> Original
- sand -> Light
- blue / purple / green / pink / red / cyan / orange / custom -> Graphite
