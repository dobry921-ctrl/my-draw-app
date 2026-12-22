# Borrowed 3D scene engine

This directory contains an unmodified copy of the MIT-licensed floorplan-3d project by wuyi.

- Upstream: https://github.com/wy51ai/floorplan-3d
- Live demo: https://wy51ai.github.io/floorplan-3d/
- Upstream revision: master at import time
- License: MIT; see LICENSE.

This is an isolated vendor copy. It is not yet connected to the Dobry Master drawing editor. The production renderer in ../draw3d.js remains unchanged. The next integration step is a geometry bridge that converts the editor's centimeter contour to room polygons/wall segments, then overlays Dobry Master ceiling fixtures and lighting. Do not present this page as the integrated customer preview until that bridge and Telegram WebView testing are complete.

The upstream project uses Three.js r160 and imports its controls/addons from jsDelivr. A network connection is therefore required for its 3D mode.
