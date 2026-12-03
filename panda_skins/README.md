# Panda skins

Different art styles for the red panda in the corner of the window. The
currently drawn style is always built in — these folders keep the older styles
so you can switch back any time.

| Folder  | Style                                                                 |
|---------|-----------------------------------------------------------------------|
| `chibi` | The current kawaii chibi art (big shiny eyes, blush, dark-tipped ears) |
| `classic` | The pre-chibi style from the first 7-pose redesign (2026-12-03)      |

Each folder has one PNG per situation, named after the pose, plus a
`preview.png` contact sheet.

## How to switch

1. Open this folder and go into the skin you want (for example `classic`).
2. Copy the seven `panda_*.png` files (not `preview.png`) into a new folder
   called `panda` right next to `jan_gui.py` (create it if it does not exist).
3. Start the window again — the PNGs replace the drawn art.

## How to switch back to the drawn panda

Delete (or rename) the `panda` folder and restart — the built-in drawing
returns.

## File names

Both naming styles work: `panda_idle.png` (the state name) or
`panda_listening.png` (the art name). The seven situations are:
connecting/resting, idle/listening, thinking, working, error/oops,
happy/success, reading.
