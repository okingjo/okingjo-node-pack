"""okingjo-node-pack — a small collection of ComfyUI custom nodes.

Adding a node:
    create ``nodes/<name>/node.py`` exposing ``NODE_CLASS_MAPPINGS`` and
    ``NODE_DISPLAY_NAME_MAPPINGS`` (optional ``nodes/<name>/__init__.py``).
    This file discovers every package under ``nodes/`` automatically.

Shared front-end extensions live in ``web/`` and are served at
``/extensions/okingjo-node-pack/``.
"""

from __future__ import annotations

import importlib
import pkgutil
import traceback

WEB_DIRECTORY = "./web"

NODE_CLASS_MAPPINGS: dict = {}
NODE_DISPLAY_NAME_MAPPINGS: dict = {}

from . import nodes as _nodes  # noqa: E402  (package must exist before discovery)

for _info in pkgutil.iter_modules(_nodes.__path__):
    if _info.name.startswith("_"):
        continue
    _module_name = f"{__name__}.nodes.{_info.name}.node"
    try:
        _module = importlib.import_module(_module_name)
    except Exception:  # keep the pack alive if a single node fails to import
        print(f"[okingjo-node-pack] failed to load '{_info.name}'")
        traceback.print_exc()
        continue
    NODE_CLASS_MAPPINGS.update(getattr(_module, "NODE_CLASS_MAPPINGS", {}))
    NODE_DISPLAY_NAME_MAPPINGS.update(getattr(_module, "NODE_DISPLAY_NAME_MAPPINGS", {}))

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]