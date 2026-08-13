"""Shared constants for the IDA Navigation Agent backend."""
import pathlib

#: Root of the backend/ directory (parent of src/)
ROOT_DIR = pathlib.Path(__file__).parent.parent

#: skills/ folder — single merged skill, loaded natively by deepagents skills=
SKILLS_DIR = ROOT_DIR / "skills"

#: appsettings.json — IDA v2 unified model configuration
APPSETTINGS_PATH = ROOT_DIR / "appsettings.json"

#: Azure Monitor silently truncates span attributes above this size (chars).
#: Values larger than this are split into diagnostic.* attributes by safe_attr.
APPINSIGHTS_ATTR_MAX = 8192
