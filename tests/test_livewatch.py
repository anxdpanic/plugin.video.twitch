"""Stopping a live stream the broadcaster has ended (issue #725)."""
import pytest
import xbmc
import xbmcgui
import xbmcplugin

from resources.lib.twitch import gql, http, livewatch, playback, players, router

PLAYLIST = 'https://usher.ttvnw.net/api/channel/hls/runner.m3u8?sig=x'


def test_live_once_then_offline_needs_another_check_and_a_stall():
    watch = livewatch.Watch('runner', 'Runner')
    assert not watch.note(True, 100.0, paused=False)
    assert not watch.note(False, 120.0, paused=False)  # offline once, still moving
    assert not watch.note(False, 140.0, paused=False)  # offline twice, but still playing what is buffered
    assert watch.note(False, 140.5, paused=False)  # offline and stuck: stop


def test_paused_viewer_is_not_stopped():
    watch = livewatch.Watch('runner', 'Runner')
    for position in (100.0, 100.0, 100.0, 100.0):
        assert not watch.note(False, position, paused=True)


def test_back_live_resets_the_count():
    watch = livewatch.Watch('runner', 'Runner')
    watch.note(False, 10.0, paused=False)
    watch.note(True, 10.0, paused=False)  # a hiccup: live again
    assert not watch.note(False, 10.0, paused=False)


def test_unknown_answers_decide_nothing():
    watch = livewatch.Watch('runner', 'Runner')
    for _ in range(5):
        assert not watch.note(None, 10.0, paused=False)


def test_is_live(monkeypatch):
    monkeypatch.setattr(gql, 'query', lambda text, variables=None, anonymous=False: {'user': {'stream': {'id': '1'}}})
    assert livewatch.is_live('runner') is True
    monkeypatch.setattr(gql, 'query', lambda text, variables=None, anonymous=False: {'user': {'stream': None}})
    assert livewatch.is_live('runner') is False

    def unreachable(text, variables=None, anonymous=False):
        raise http.HTTPError(0, b'', 'gql')
    monkeypatch.setattr(gql, 'query', unreachable)
    assert livewatch.is_live('runner') is None


@pytest.fixture
def playing(monkeypatch):
    """Kodi's player playing the channel's live playlist; records stop()."""
    stopped = []
    monkeypatch.setattr(xbmc.Player, 'PLAYING', PLAYLIST)
    monkeypatch.setattr(xbmc.Player, 'stop', lambda self: stopped.append(True), raising=False)
    del xbmcgui.NOTIFICATIONS[:]
    return stopped


def test_announced_stream_is_watched_and_stopped_when_it_ends(monkeypatch, playing, english):
    english(30115)
    livewatch.announce('Runner', 'Runner')
    player = livewatch.LivePlayer()
    player.onAVStarted()
    assert player.watch.login == 'runner'
    assert xbmcgui.Window(10000).getProperty(livewatch.PROPERTY) == ''  # used once
    monkeypatch.setattr(livewatch, 'is_live', lambda login: False)
    monkeypatch.setattr(xbmc.Player, 'TIME', 50.0)
    player.check()  # first look: offline once, no position to compare yet
    player.check()  # offline twice, stuck at 50
    assert playing == [True]
    assert xbmcgui.NOTIFICATIONS[-1][1] == "Runner's stream has ended."
    assert player.watch is None


def test_other_playback_is_not_watched(playing):
    xbmc.Player.PLAYING = 'https://usher.ttvnw.net/vod/123.m3u8'
    livewatch.announce('runner', 'Runner')
    player = livewatch.LivePlayer()
    player.onAVStarted()
    assert player.watch is None


def test_stopping_playback_ends_the_watch(playing):
    livewatch.announce('runner', 'Runner')
    player = livewatch.LivePlayer()
    player.onAVStarted()
    player.onPlayBackStopped()
    assert player.watch is None


def test_playing_a_live_stream_announces_it(monkeypatch):
    monkeypatch.setattr(playback, 'live_url', lambda login, audio_only=False: 'https://usher/%s.m3u8' % login)
    monkeypatch.setattr(players, 'stream_item',
                        lambda url, live, from_start=False, player=None: xbmcgui.ListItem(path=url))
    router.run([router.url_for('play').split('?')[0], '1', '?live=runner'])
    assert xbmcplugin.RESOLVED[0][0] is True
    assert 'runner' in xbmcgui.Window(10000).getProperty(livewatch.PROPERTY)
    xbmcgui.Window(10000).clearProperty(livewatch.PROPERTY)
