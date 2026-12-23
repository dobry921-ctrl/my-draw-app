# Dobry Master — Architect3D interior renderer

The active customer 3D preview is `architect3d-viewer.html`. It embeds the standalone rendering library from [amitukind/architect3d](https://github.com/amitukind/architect3d), pinned to commit `52d9a6f7c8a13e6372efb4aadb181ffc6a066091`.

## What is connected

- The existing Dobry Master editor remains the source of truth for the room contour, height and ceiling fixtures.
- The contour is converted into Architect3D's validated `.blueprint3d` document format (centimetres).
- The renderer builds walls, floor, ceiling, PBR wall/floor surfaces and a furnished interior.
- Furniture models are loaded through Architect3D's asset resolver from the pinned upstream asset release.
- The preview includes first-person navigation: WASD + mouse on desktop; touch joystick + drag-look on phones and tablets.
- A boundary guard keeps the first-person camera inside the room. Spawn selection searches for a point with maximum wall clearance, including concave plans.
- First-person activation no longer depends on the upstream viewer's `levelViews` readiness guard. Desktop pointer-lock failure falls back to click-and-drag look; the exit control remains visible on desktop.
- The iframe resizes the renderer from its own viewport observer, rather than relying on a parent-window resize.
- Existing editor fixture points and LED-strip paths are projected into the ceiling scene.

## Launch

Open the drawing editor through the Telegram WebApp, close any previous WebApp instance, redraw/restore a closed room contour, then choose **Показать в 3D**. In the 3D preview press **Прогулка** to enter first-person mode.

## Architecture and dependencies

- Main 2D editor and ceiling business logic: existing Dobry Master code.
- 3D library: Architect3D source modules loaded from jsDelivr at the pinned commit.
- Three.js: 0.185.1.
- Bezier.js: 6.1.4.
- PBR assets and furniture: Architect3D's public asset tree, resolved through a pinned jsDelivr base URL.
- The 3D engine is isolated in a same-origin iframe so it cannot collide with the legacy Three.js r128 editor code.

## Known integration limits

- Door/window positions are not yet authored in the Dobry Master drawing payload, so this adapter does not invent openings.
- Furniture is currently a preview staging layout, not a customer-editable furniture plan.
- The new engine's native first-person controller is keyboard/mouse based; the adapter adds touch joystick and drag-look for Telegram mobile, plus desktop drag-look fallback if pointer lock is denied.
- The updated adapter is statically checked in this session, but not run inside a live Telegram WebView here. Confirm real-device behavior before offering it to customers.

## Attribution and licenses

See `architect3d-ATTRIBUTION.md`. The external source repository is MIT-licensed; asset sources have their own individual license notes.
