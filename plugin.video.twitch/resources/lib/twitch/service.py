# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""The add-on's background service, until Kodi closes: the local web server for rewritten playlists
(localserver), the watch that stops ended live streams (livewatch), the notifications of followed channels going live
(livenotify), and a Twitch folder listed again when the lists' language changes."""
import xbmc

from . import kodi, lists, livenotify, livewatch, localserver


class SettingsMonitor(xbmc.Monitor):
    """Lists an open Twitch folder again when the lists' language changes in the settings, so it shows the
    new language at once (the TV interface reloads its own screens)."""

    def __init__(self):
        xbmc.Monitor.__init__(self)
        self.language = lists.language()

    def onSettingsChanged(self):  # noqa: N802 (Kodi API)
        kodi.refresh()
        language = lists.language()
        if language == self.language:
            return
        self.language = language
        if xbmc.getInfoLabel('Container.FolderPath').startswith('plugin://%s/' % kodi.ADDON_ID):
            xbmc.executebuiltin('Container.Refresh')


def run():
    server = localserver.start()
    livenotify.start()
    try:
        livewatch.run(SettingsMonitor())
    finally:
        localserver.stop(server)
