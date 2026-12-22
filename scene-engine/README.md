# Dobry Master — 3D scene engine evaluation

## Walkable scene driven by the user's drawing

The active integration candidate is `plan-walkthrough.html`.

- Demo: https://dobry921-ctrl.github.io/my-draw-app/scene-engine/plan-walkthrough.html
- It accepts a `DOBRY_MASTER_PLAN` message from the same-origin editor.
- The room floor, ceiling, and perimeter walls are generated from the supplied polygon.
- The room height is taken from the editor.
- Spot/chandelier points and LED-strip paths are passed from the editor and rendered as simple ceiling fixtures.
- Walk mode uses WASD + mouse on desktop, and the touch joystick / drag-look controls on touch devices.
- Collision is checked against the polygon boundary and its wall segments.

The editor's client 3D preview now creates an iframe for this engine and sends the current contour and fixture data. The previous renderer remains in `draw3d.js` as a fallback/reference implementation, but the client preview currently calls the new engine.

## Important limitations of this integration stage

- It builds one room from the currently active ceiling contour. It does not yet reconstruct apartment partitions, door/window openings, or multiple rooms.
- Furniture placement is not yet transferred. The engine's sample apartment furniture is intentionally cleared so it cannot appear in incorrect positions.
- Ceiling fixture models are basic geometry placeholders, not the final product-quality models.
- This is a first integration pass. Verify the scene in the Telegram WebView before using it with customers.

## Open the standalone engine demo

https://dobry921-ctrl.github.io/my-draw-app/scene-engine/walkthrough-demo.html

In that demo switch to **3D Scene**, then choose **Walk**. On desktop use WASD + mouse; on touch devices use the joystick and drag to look around.

## Earlier prototype

- `index.html`: the earlier floorplan-3d plan-editor prototype. It is not the selected walkable renderer.

## Upstream and licensing

- Walkthrough engine: https://github.com/hazhirrashidi/floorplan-3d
- Live upstream demo: https://hazhirrashidi.github.io/floorplan-3d/
- MIT license: `WALKTHROUGH-LICENSE`.

The walkable engine imports Three.js 0.160.0 and official addons from jsDelivr. A network connection is required to load these modules.
