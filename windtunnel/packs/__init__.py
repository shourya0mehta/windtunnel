"""Packs: blocks tied to one kind of market. Core blocks work on any market; a pack adds data that only makes
sense for some (weather forecasts for temperature markets). Importing a pack registers its blocks."""
from . import weather  # noqa: F401
