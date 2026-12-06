# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""Ending playback of a live stream that has ended (the add-on's background service).

When a broadcaster ends a stream, Twitch's playlist stops growing. InputStream FFmpeg Direct (and at times
Adaptive) then waits for more of it for good, showing "Buffering..." instead of going back to the menu. The
plugin names the channel it starts playing (announce); the service checks every CHECK seconds whether that
channel is still live, and stops playback once Twitch says it is offline on OFFLINE_CHECKS checks in a row
and the position hasn't moved since the last check while not paused. A viewer behind live (FFmpeg Direct's
timeshift) keeps watching what is buffered until it runs out."""
import json

import xbmc
import xbmcgui

from . import auth, gql, http, kodi, lists

PROPERTY = 'twitch.live'  # home-window property: the channel the plugin just started playing
CHECK = 20  # seconds between checks while a live stream plays
OFFLINE_CHECKS = 2  # checks in a row that must find the channel offline
STALLED = 2.0  # seconds: moving less than this between checks counts as not playing
LOOKUP_ERRORS = (gql.GQLError, http.HTTPError, auth.AuthError)


def announce(login, name, path=''):
    """From the plugin, as it resolves a live stream: the service watches this channel once it plays. `path`
    is the address Kodi is handed (a local rewritten playlist, see manifests, or Twitch's own)."""
    xbmcgui.Window(10000).setProperty(PROPERTY, json.dumps({'login': login.lower(), 'name': name or login,
                                                            'path': path}))


def _announced():
    """The channel the plugin last started playing ({'login', 'name', 'path'}), or None; taken, so it is used
    once."""
    window = xbmcgui.Window(10000)
    raw = window.getProperty(PROPERTY)
    window.clearProperty(PROPERTY)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def is_live(login):
    """True or False as Twitch says; None when it couldn't be asked (then nothing is decided)."""
    try:
        data = gql.query('query{user(login:%s){stream{id}}}' % lists.literal(login))
    except LOOKUP_ERRORS as exc:
        kodi.log('live check for %s failed: %s' % (login, exc))
        return None
    return bool((data.get('user') or {}).get('stream'))


class Watch:
    """What is known about the live stream being watched, check after check."""

    def __init__(self, login, name, path=''):
        self.login = login
        self.name = name
        self.path = path  # the address Kodi plays it from
        self.offline = 0  # checks in a row that found the channel offline
        self.position = None  # where playback was at the last check

    def note(self, live, position, paused):
        """Take one check's findings; True when playback should be stopped: the channel is offline (on enough
        checks in a row) and playback is stuck."""
        if live is True:
            self.offline = 0
        elif live is False:
            self.offline += 1
        stuck = (not paused and self.position is not None and position - self.position < STALLED)
        self.position = position
        return self.offline >= OFFLINE_CHECKS and stuck


class LivePlayer(xbmc.Player):
    """Follows Kodi's player: starts a Watch when a live stream the plugin announced starts playing."""

    def __init__(self):
        super().__init__()
        self.watch = None

    def onAVStarted(self):  # noqa: N802 (Kodi API)
        channel = _announced()
        watch = Watch(channel['login'], channel['name'], channel.get('path', '')) if channel else None
        self.watch = watch if watch and self._playing(watch) else None
        if self.watch:
            kodi.log('watching %s for the end of its stream' % self.watch.login)

    def onPlayBackStopped(self):  # noqa: N802
        self.watch = None

    onPlayBackEnded = onPlayBackError = onPlayBackStopped  # noqa: N815

    def _playing(self, watch):
        """Whether what plays is the watched stream: the address the plugin handed Kodi, or the channel's own
        live playlist (usher's .../hls/<login>.m3u8)."""
        try:
            playing = self.getPlayingFile()
        except RuntimeError:
            return False
        return bool(watch.path) and playing == watch.path or '/hls/%s.m3u8' % watch.login in playing

    def _position(self):
        try:
            return self.getTime()
        except RuntimeError:
            return 0.0

    def check(self):
        """One check of the watched stream; stops playback, saying why, when it has ended."""
        watch = self.watch
        if not watch or not self._playing(watch):
            return
        paused = xbmc.getCondVisibility('Player.Paused')
        if watch.note(is_live(watch.login), self._position(), paused):
            kodi.log('%s is offline and playback stalled: stopping' % watch.login)
            self.watch = None
            self.stop()
            xbmcgui.Dialog().notification(kodi.ADDON.getAddonInfo('name'), kodi.formatted(30115, watch.name),
                                          xbmcgui.NOTIFICATION_INFO, 5000)


def run(monitor=None):
    """The service: check the watched stream every CHECK seconds until Kodi closes (`monitor`, a
    xbmc.Monitor, says when)."""
    player = LivePlayer()
    monitor = monitor or xbmc.Monitor()
    while not monitor.waitForAbort(CHECK):
        player.check()
