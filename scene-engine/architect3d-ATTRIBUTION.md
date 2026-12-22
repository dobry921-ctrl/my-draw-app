# Architect3D integration — attribution and asset notes

This integration uses the following upstream projects and assets:

- **Architect3D source code:** [amitukind/architect3d](https://github.com/amitukind/architect3d), MIT License. Pinned source commit: `52d9a6f7c8a13e6372efb4aadb181ffc6a066091`.
- **Three.js:** MIT License, loaded as version 0.185.1.
- **Bezier.js:** MIT License, loaded as version 6.1.4.
- **Poly Haven material library:** CC0 1.0. The oak floor and white plaster albedo/roughness maps are loaded from Architect3D's material assets.
- **Kenney Furniture Kit:** CC0 1.0. The small plant model is loaded from Architect3D's Kenney furniture assets.
- **Blueprint3D sample furniture:** MIT license as published by the upstream `furnishup/blueprint3d` repository. Architect3D records a caveat that some source filenames correspond to commercial furniture brands; this adapter therefore does not claim manufacturer endorsement or independent manufacturer licensing.

The models, textures and source modules are fetched from the pinned Architect3D commit via jsDelivr; they are not duplicated in this repository. License and provenance records remain with the upstream repository:
- [Architect3D LICENSE](https://github.com/amitukind/architect3d/blob/52d9a6f7c8a13e6372efb4aadb181ffc6a066091/LICENSE)
- [Architect3D model source registry](https://github.com/amitukind/architect3d/blob/52d9a6f7c8a13e6372efb4aadb181ffc6a066091/src/catalog/sources.json)
- [Architect3D material credits](https://github.com/amitukind/architect3d/blob/52d9a6f7c8a13e6372efb4aadb181ffc6a066091/public/materials/CREDITS.md)
