"""
src/opensak/legal.py — legal and credit texts (#1442).

These texts are legally required wording and must stay in English, exactly
as written. They are deliberately NOT translation keys in src/opensak/lang/:
a translator must never be able to change them.

The Geocaching credit line is the wording Geocaching HQ asked for when they
gave OpenSAK permission to use the official cache type and attribute icons
(December 2026). See src/opensak/assets/geocaching/NOTICE.txt.
"""

from __future__ import annotations

import html

GEOCACHING_ICONS_CREDIT = (
    "Geocaching.com cache icons & cache attributes "
    "© Groundspeak, Inc. DBA Geocaching. Used with permission."
)

GEOCACHING_DISCLAIMER = (
    "OpenSAK is not affiliated with or endorsed by Groundspeak, Inc. "
    "DBA Geocaching. Geocaching® is a registered trademark of "
    "Groundspeak, Inc."
)


def about_legal_html() -> str:
    """The legal section shown at the bottom of Help → About (rich text)."""
    return (
        "<hr><p><small>"
        f"{html.escape(GEOCACHING_ICONS_CREDIT)}<br>"
        f"{html.escape(GEOCACHING_DISCLAIMER)}"
        "</small></p>"
    )
