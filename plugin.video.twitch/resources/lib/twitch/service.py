# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""The add-on's background service: the local web server for rewritten playlists (localserver), and the
watch that stops ended live streams (livewatch), until Kodi closes."""
from . import livewatch, localserver


def run():
    server = localserver.start()
    try:
        livewatch.run()
    finally:
        localserver.stop(server)
