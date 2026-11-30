"""The [1]-style markers an answer uses to say which passages it relied on.

Passages are numbered in the prompt, the model cites those numbers, and the
numbers found in its answer decide which sources are shown as used.
"""

from __future__ import annotations

import re

INSTRUCTION = (
    "Each passage in the context starts with its number in square brackets, like [1]. Right after "
    "each statement, cite the number of every passage it comes from, like [1] or [2][3]. Cite only "
    "passages you actually used, never invent a number, and don't add a list of sources at the end."
)

# "[3]" or "[1, 2]". Not an index into something ("args[1]") nor a Markdown link
# ("[1](url)"). The frontend reads answers with the same rule (citation-markers.ts).
_MARKER = re.compile(r"(?<![A-Za-z0-9_])\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\](?!\()")
# Fenced blocks and inline code: brackets in there are code, not citations. An
# unclosed fence runs to the end.
_CODE = re.compile(r"(```.*?(?:```|\Z)|`[^`\n]*`)", re.DOTALL)


def cited_numbers(answer: str) -> set[int]:
    prose = " ".join(_CODE.split(answer)[::2])
    return {int(number) for match in _MARKER.finditer(prose) for number in match.group(1).split(",")}


def strip_markers(answer: str) -> str:
    """An earlier answer's numbers refer to that turn's passages, so they are
    removed before it is sent to a model again."""
    parts = _CODE.split(answer)
    for index in range(0, len(parts), 2):  # odd parts are code
        parts[index] = re.sub(rf"[ \t]*{_MARKER.pattern}", "", parts[index])
    return "".join(parts)
