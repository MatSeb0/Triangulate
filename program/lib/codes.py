"""Fixed lists that several modules share. This module imports no other, so every other can import it."""

from __future__ import annotations

# Non-secret environment variables whose value a script may read: the address of the local search service
# (net.local_port) and the command that starts it.
SETTINGS: tuple[str, ...] = ("TRIANGULATE_SEARXNG_URL", "TRIANGULATE_SEARXNG_START")

# Secret environment variables: presence may be tested anywhere, the value is read only by the network module.
SECRETS: tuple[str, ...] = ("OPENALEX_API_KEY", "TRIANGULATE_GITHUB_TOKEN")
