# Scene engine

## Active preview

The active customer preview is the original Dobry Master renderer in `draw3d.js`, function `renderClient3DRealistic()`.

The Architect3D experiment is no longer used by the customer preview. It remains in this folder for reference only and is not loaded by `draw.html`.

## Original renderer with PBR floor

The original renderer retains the Dobry Master room contour, ceiling geometry, fixture placement, camera interaction, lighting controls, furniture, and quote-photo workflow. The floor improvement is retained through the PBR texture set in `assets/pbr/`:

- `floor-albedo.jpg`
- `floor-arm.jpg`
- `floor-normal.jpg`
- `environment-day.jpg`
- `environment-night.jpg`

Wall PBR maps are also retained. The renderer loads these maps from the local project path, not from an external CDN.

## Archived Architect3D experiment

`architect3d-viewer.html` and `architect3d-ATTRIBUTION.md` document the isolated Architect3D experiment. It is not the active customer scene. Its source was pinned to an upstream MIT-licensed commit and its assets were loaded from jsDelivr.
