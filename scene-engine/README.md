# Dobry Master — 3D scene engine evaluation

This folder contains two isolated engine references:

- `index.html`: the earlier floorplan-3d plan-editor prototype.
- `walkthrough-demo.html`: a second, more suitable 3D interior engine candidate, based on **Floor Plan 3D by Hazhir** (MIT License).

## Open the 3D walkthrough demo

https://dobry921-ctrl.github.io/my-draw-app/scene-engine/walkthrough-demo.html

In the demo, switch to **3D Scene**, then choose **Walk**. On desktop use WASD + mouse; on touch devices use the joystick and drag to look around.

## Integration status

The walkthrough demo is a separate evaluation copy. Its sample apartment is still the upstream example plan. It is **not yet connected** to the Dobry Master drawing coordinates, ceiling contour, fixtures, or Telegram WebApp workflow. The production editor files are deliberately unchanged.

## Upstream

- Project: https://github.com/hazhirrashidi/floorplan-3d
- Live demo: https://hazhirrashidi.github.io/floorplan-3d/
- License: MIT; see `WALKTHROUGH-LICENSE`.

The demo imports Three.js 0.160.0 and its official addons from jsDelivr. A network connection is required to load those modules.
