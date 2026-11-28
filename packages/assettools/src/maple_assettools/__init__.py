"""Game-data asset pipeline (ADR-0005).

Modules:
    sprites   index of exported WZ sprites (path <-> WZ node path, size, alpha)
    sources   find the WZ sprite a legacy screenshot template was cropped from
    catalog   assets/catalog.toml: asset id -> WZ node + review status
    manifest  extract catalogued sprites + assets/manifest.json
    cli       ``maple-assets`` command (find-sources, catalog, extract)
"""

__version__ = "0.1.0"
