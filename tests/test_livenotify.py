"""Notifications when followed channels go live (livenotify)."""
import pytest
import xbmcaddon
import xbmcgui

from resources.lib.twitch import auth, lists, livenotify


class Monitor:
    """Says Kodi is closing after `checks` waits, so _run() checks that often and ends."""

    def __init__(self, checks=0):
        self.left = checks

    def waitForAbort(self, timeout=0):  # noqa: N802 (Kodi API)
        self.left -= 1
        return self.left < 0


@pytest.fixture
def twitch():
    """The followed channels that are live, as the test sets them: {login: category}; 'fail' makes the fetch raise."""
    state = {'live': {}, 'fail': False}

    def fetch():
        if state['fail']:
            raise RuntimeError('Twitch is unreachable')
        return {login: {'login': login, 'channel': login.title(), 'game_title': game, 'avatar': 'avatar-' + login}
                for login, game in state['live'].items()}
    state['fetch'] = fetch
    return state


@pytest.fixture
def notifier(twitch, signed_in, english):
    """A Notifier with notifications on (defaults otherwise) that records what it would show."""
    english(30021, 30183, 30184)
    xbmcaddon.SETTINGS.update(live_notify=True, live_notify_at_start=False)
    shown = []
    notifier = livenotify.Notifier(Monitor(99), show=lambda *note: shown.append(note), fetch=twitch['fetch'])
    notifier.shown = shown
    return notifier


def check(notifier):
    del notifier.shown[:]
    notifier.check()
    return [(heading, message, sound) for heading, message, icon, sound in notifier.shown]


def test_first_check_only_notes_who_is_live(notifier, twitch):
    twitch['live'] = {'anna': 'Chess', 'bob': ''}
    assert check(notifier) == []
    twitch['live']['carl'] = 'Minecraft'
    assert check(notifier) == [('Carl', 'Started streaming Minecraft', False)]
    assert check(notifier) == []


def test_without_a_category_it_says_live_now(notifier, twitch):
    check(notifier)
    twitch['live'] = {'dora': ''}
    assert check(notifier) == [('Dora', 'Is live now', False)]


def test_a_channel_that_ends_and_comes_back_is_notified_again(notifier, twitch):
    twitch['live'] = {'anna': 'Chess'}
    check(notifier)
    twitch['live'] = {}
    assert check(notifier) == []
    twitch['live'] = {'anna': 'Chess'}
    assert check(notifier) == [('Anna', 'Started streaming Chess', False)]


def test_a_failed_check_keeps_who_was_live(notifier, twitch):
    twitch['live'] = {'anna': 'Chess'}
    check(notifier)
    twitch['fail'] = True
    with pytest.raises(RuntimeError):
        check(notifier)
    twitch['fail'] = False
    twitch['live'] = {'anna': 'Chess', 'bob': ''}
    assert check(notifier) == [('Bob', 'Is live now', False)]


def test_at_start_notifies_each_one_with_sound(notifier, twitch):
    xbmcaddon.SETTINGS.update(live_notify_at_start=True, live_notify_audible=True)
    twitch['live'] = {'bob': '', 'anna': 'Chess'}
    assert check(notifier) == [('Anna', 'Started streaming Chess', True), ('Bob', 'Is live now', True)]


def test_at_start_grouped_puts_a_few_names_in_each(notifier, twitch):
    xbmcaddon.SETTINGS.update(live_notify_at_start=True, live_notify_group_start=True)
    twitch['live'] = {'anna': '', 'bob': '', 'carl': '', 'dora': ''}
    assert check(notifier) == [('Live now', 'Anna, Bob, Carl', False), ('Live now', 'Dora', False)]


def test_signed_out_or_turned_off_checks_nothing_and_starts_afresh(notifier, twitch):
    twitch['live'] = {'anna': 'Chess'}
    check(notifier)
    xbmcaddon.SETTINGS['live_notify'] = False
    twitch['live'] = {'anna': 'Chess', 'bob': ''}
    assert check(notifier) == []
    xbmcaddon.SETTINGS['live_notify'] = True
    assert check(notifier) == []  # the first check again: only notes who is live
    auth.set_active('nobody')
    twitch['fail'] = True  # not asked while signed out
    assert check(notifier) == []


def test_another_account_starts_afresh(notifier, twitch):
    twitch['live'] = {'anna': 'Chess'}
    check(notifier)
    auth.add_account({'access_token': 'tok2', 'refresh_token': 'ref2'}, 'Other', '43')
    twitch['live'] = {'anna': 'Chess', 'bob': ''}
    assert check(notifier) == []


def test_notification_shows_the_channel_and_its_avatar(twitch, signed_in, english):
    english(30183)
    xbmcaddon.SETTINGS.update(live_notify=True, live_notify_at_start=True)
    twitch['live'] = {'anna': 'Chess'}
    livenotify.Notifier(Monitor(99), fetch=twitch['fetch']).check()
    assert xbmcgui.NOTIFICATIONS == [('Anna', 'Started streaming Chess', 'avatar-anna')]


def test_followed_live_reads_every_page(monkeypatch):
    pages = {None: ([{'login': 'anna'}, {'login': ''}], 'c1'), 'c1': ([{'login': 'bob'}], None)}

    class Followed:
        def fetch(self, params, after=None):
            return pages[after]
    monkeypatch.setattr(lists, 'get', lambda key: Followed())
    assert sorted(livenotify.followed_live()) == ['anna', 'bob']


def test_an_error_in_a_check_does_not_end_the_checks(monkeypatch):
    calls = []

    def check(self):
        calls.append(True)
        raise KeyError('stream')
    monkeypatch.setattr(livenotify.Notifier, 'check', check)
    monkeypatch.setattr(livenotify.xbmc, 'Monitor', lambda: Monitor(3))
    livenotify._run()
    assert len(calls) == 3
