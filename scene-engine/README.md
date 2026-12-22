# Dobry Master — 3D scene engine

## Active first-person room preview

The editor opens `plan-walkthrough.html` in a same-origin iframe and sends the current ceiling contour, fixture points/paths, and ceiling height.

- Floor, ceiling, and perimeter walls are generated from the user's polygon and real dimensions.
- The room height is taken from the editor (bounded to a safe architectural range).
- Walk mode is a true first-person camera: WASD + mouse on desktop; virtual joystick + touch drag-look on phones and tablets.
- Collision prevents walking through the room boundary and perimeter walls.
- The user can look around, walk around the room, and return to the overview.
- Chandelier/spot placeholders and LED strip paths are positioned from the editor's fixture payload.
- The room is automatically staged with furniture when its dimensions permit: sofa, rug, coffee table, TV console, side tables, floor lamp, and plant.
- Furniture uses locally hosted GLB models from the original Room Studio Seoul asset collection. The models are included in this repository; the preview does not fetch furniture from the Room Studio website.
- Floor and wall materials use the existing Dobry Master PBR maps in `../assets/pbr/`, plus an environment map for reflections.
- Rendering is tuned for mobile and mid-range GPUs: reduced device pixel ratio and shadow-map budget on touch devices.

## Controls

**Desktop:** click the start overlay, then WASD to move, mouse to look, Shift to run, Escape to release the mouse. The on-screen joystick is used if pointer lock is unavailable.

**Phone/tablet:** tap the start overlay, use the left joystick to move, and drag the scene to look around. The exit-walk control returns to the 3D overview.

## Current boundaries

- The engine builds one room from the active ceiling contour. It does not yet infer apartment partitions or create real door/window openings unless those are explicitly supplied by the editor.
- Furniture is a best-effort automatic staging layout based on the room's bounding dimensions. It is not a reconstruction of the customer's actual furniture or a user-editable furniture plan.
- Ceiling fixture bodies remain lightweight geometry placeholders; LED paths and point positions are transferred from the editor.
- This is statically checked and committed, but it has not been exercised in a live Telegram WebView in this session. Verify on a phone before using it with customers.

## Assets and licensing

- Walkthrough engine: [hazhirrashidi/floorplan-3d](https://github.com/hazhirrashidi/floorplan-3d), MIT. See `WALKTHROUGH-LICENSE`.
- Furniture models: [achieve0410/room-studio](https://github.com/achieve0410/room-studio), Apache-2.0. See `room-assets/LICENSE.txt`, `room-assets/PROVENANCE.json`, and `room-assets/manifest.json`.
- PBR textures and environment maps: attribution is recorded in `../assets/pbr/ATTRIBUTION.txt`.
- Three.js 0.160.0 and official addons are loaded from jsDelivr through the page import map. A network connection is required for the engine modules.

## Standalone upstream demo

https://dobry921-ctrl.github.io/my-draw-app/scene-engine/walkthrough-demo.html

The standalone demo uses its sample apartment. The active Dobry Master preview is `plan-walkthrough.html`, which receives the customer's contour from the editor.
