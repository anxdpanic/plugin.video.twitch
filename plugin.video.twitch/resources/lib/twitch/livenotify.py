# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""Notifications when channels the account follows go live (the add-on's background service).

Every INTERVAL seconds the service asks for the followed channels that are live and notifies of those that
weren't live at the check before. The first check (after Kodi starts, after signing in or switching
account, or after the setting is turned on) only notes who is live, unless 'live_notify_at_start' asks to
be told about them too: one notification each, or a few names per notification with
'live_notify_group_start'.

A failed check changes nothing: who was live stays as it was, and the next check compares against that.
Nothing that goes wrong in a check ends the thread (a single KeyError once stopped the notifications of
the earlier add-on until Kodi restarted)."""
import threading

import xbmc
import xbmcgui

from . import auth, kodi, lists

INTERVAL = 300  # seconds between checks
FIRST_DELAY = 20  # seconds after the service starts before the first check (network, sign-in)
SHOW_MS = 4500  # how long a notification shows
GAP = SHOW_MS / 1000.0 - 0.5  # wait between notifications, so sounds don't pile up
PER_GROUP = 3  # names per grouped notification
MAX_PAGES = 5  # followed live channels asked for at most (100 a page)


def _settings():
    """(notify, audible, at_start, grouped) as set now."""
    kodi.refresh()  # the service's Addon object would keep the settings it read first
    notify = kodi.setting_bool('live_notify')
    at_start = notify and kodi.setting_bool('live_notify_at_start')
    return (notify, notify and kodi.setting_bool('live_notify_audible'), at_start,
            at_start and kodi.setting_bool('live_notify_group_start'))


def followed_live():
    """{login: item} of the followed channels that are live now; raises when Twitch can't be asked."""
    found, cursor = {}, None
    for _ in range(MAX_PAGES):
        items, cursor = lists.get('followed_live').fetch({}, after=cursor)
        for item in items:
            if item.get('login'):
                found[item['login']] = item
        if not cursor:
            break
    return found


def _message(item):
    """'Started streaming <category>' (or 'Is live now' without one)."""
    game = item.get('game_title') or ''
    return kodi.formatted(30183, game) if game else kodi.string(30184)


def _groups(names):
    return [names[i:i + PER_GROUP] for i in range(0, len(names), PER_GROUP)]


class Notifier:
    """Who was live at the last check, and the notifications for those who have started since."""

    def __init__(self, monitor, show=None, fetch=followed_live):
        self.monitor = monitor
        self.show = show or self._show
        self.fetch = fetch
        self.account = None  # the account the known channels belong to
        self.known = None  # logins live at the last check; None before the first one

    @staticmethod
    def _show(heading, message, icon, sound):
        xbmcgui.Dialog().notification(heading, message, icon or kodi.ADDON.getAddonInfo('icon'), SHOW_MS, sound)

    def _wait(self):
        """Pause between two notifications; True when Kodi is closing."""
        return self.monitor.waitForAbort(GAP)

    def check(self):
        notify, audible, at_start, grouped = _settings()
        account = auth.active_account()[0]
        if not notify or not account:
            self.known = None  # start afresh when turned on or signed in again
            return
        if account != self.account:
            self.account, self.known = account, None
        live = self.fetch()
        first = self.known is None
        new = [item for login, item in live.items() if first or login not in self.known]
        self.known = set(live)
        if first and not at_start:
            return
        new.sort(key=lambda item: item.get('channel', '').lower())
        if first and grouped:
            for names in _groups([item['channel'] for item in new]):
                self.show(kodi.string(30021), ', '.join(names), None, audible)
                if self._wait():
                    return
            return
        for item in new:
            self.show(item['channel'], _message(item), item.get('avatar'), audible)
            if self._wait():
                return


def _run():
    monitor = xbmc.Monitor()
    notifier = Notifier(monitor)
    wait = FIRST_DELAY
    while not monitor.waitForAbort(wait):
        wait = INTERVAL
        try:
            notifier.check()
        except Exception as exc:  # noqa: BLE001 -- a failed check must not end the notifications
            kodi.log('live notifications: check failed: %r' % exc)


def start():
    """Start the checks in a thread of their own; it ends when Kodi closes."""
    thread = threading.Thread(target=_run, name='twitch-live-notify', daemon=True)
    thread.start()
    return thread
