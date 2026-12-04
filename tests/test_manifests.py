"""Twitch's playlists rewritten for InputStream Adaptive (issue #724): the audio as a track of its own, and live
playlists relayed with their discontinuities numbered."""
import os
import urllib.request

import pytest
import xbmcgui
import xbmcplugin

from resources.lib.twitch import hls, http, localserver, manifests, playback, players, quality, router

MASTER = '''#EXTM3U
#EXT-X-TWITCH-INFO:ORIGIN="s3",B="false"
#EXT-X-MEDIA:TYPE=VIDEO,GROUP-ID="1080p60",NAME="1080p60",AUTOSELECT=YES,DEFAULT=YES
#EXT-X-STREAM-INF:BANDWIDTH=7711979,CODECS="avc1.4D402A,mp4a.40.2",RESOLUTION=1920x1080,VIDEO="1080p60",FRAME-RATE=60.000
https://cdn/1080p60/index.m3u8
#EXT-X-MEDIA:TYPE=VIDEO,GROUP-ID="720p60",NAME="720p60",AUTOSELECT=YES,DEFAULT=YES
#EXT-X-STREAM-INF:BANDWIDTH=3247363,CODECS="avc1.4D4020,mp4a.40.2",RESOLUTION=1280x720,VIDEO="720p60",FRAME-RATE=60.000
https://cdn/720p60/index.m3u8
#EXT-X-MEDIA:TYPE=VIDEO,GROUP-ID="audio_only",NAME="Audio Only",AUTOSELECT=NO,DEFAULT=NO
#EXT-X-STREAM-INF:BANDWIDTH=160000,CODECS="mp4a.40.2",VIDEO="audio_only"
https://cdn/audio_only/index.m3u8
'''


def test_audio_becomes_its_own_track():
    lines = manifests.split_audio(MASTER).splitlines()
    assert lines[2] == ('#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="Audio",DEFAULT=YES,AUTOSELECT=YES,'
                        'URI="https://cdn/audio_only/index.m3u8"')
    infs = [line for line in lines if line.startswith('#EXT-X-STREAM-INF:')]
    assert len(infs) == 2  # the audio-only rendition is no longer a choice of its own
    assert 'CODECS="avc1.4D402A"' in infs[0] and 'AUDIO="audio"' in infs[0] and 'RESOLUTION=1920x1080' in infs[0]
    assert lines[-1] == 'https://cdn/720p60/index.m3u8'


def test_keep_only_the_chosen_rendition():
    lines = manifests.split_audio(MASTER, keep='https://cdn/720p60/index.m3u8').splitlines()
    assert [line for line in lines if line.startswith('https://cdn/')] == ['https://cdn/720p60/index.m3u8']


def test_nothing_to_split_without_an_audio_only_rendition():
    without = '\n'.join(MASTER.splitlines()[:-3]) + '\n'
    assert manifests.split_audio(without) is None


@pytest.mark.parametrize('port, expected', [('5000', True), ('', False)])
def test_wanted_whenever_the_service_serves(port, expected):
    xbmcgui.Window(10000).setProperty(manifests.PORT_PROPERTY, port)
    assert manifests.wanted() is expected
    xbmcgui.Window(10000).clearProperty(manifests.PORT_PROPERTY)


def test_published_playlist_is_served_and_nothing_else():
    server = localserver.start()
    try:
        url = manifests.publish(manifests.split_audio(MASTER))
        with urllib.request.urlopen(url) as reply:
            assert reply.headers['Content-Type'] == 'application/vnd.apple.mpegurl'
            assert b'GROUP-ID="audio"' in reply.read()
        base = url.rsplit('/', 1)[0]
        for path in (base + '/../addon.xml', base + '/other.txt', base.rsplit('/', 1)[0] + '/x/' + url[-21:]):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(path)
    finally:
        localserver.stop(server)
    assert manifests.port() == ''


@pytest.fixture
def fake_twitch(monkeypatch):
    asked = []
    monkeypatch.setattr(playback, 'video_url', lambda video_id, audio_only=False: asked.append(audio_only) or
                        'https://usher/vod/%s.m3u8' % video_id)
    monkeypatch.setattr(http, 'request', lambda url, **kw: (200, MASTER.encode()))
    monkeypatch.setattr(players, 'stream_item',
                        lambda url, live, from_start=False, player=None: xbmcgui.ListItem(path=url))
    return asked


def play(query):
    router.run([router.url_for('play').split('?')[0], '1', '?' + query])
    return xbmcplugin.RESOLVED[-1][1].path


def test_past_broadcast_plays_the_split_playlist(monkeypatch, fake_twitch):
    monkeypatch.setattr(manifests, 'wanted', lambda: True)
    monkeypatch.setattr(manifests, 'publish', lambda playlist: 'http://127.0.0.1:5000/manifests/x.m3u8')
    assert play('video=123') == 'http://127.0.0.1:5000/manifests/x.m3u8'
    assert fake_twitch == [True]


def test_without_the_service_twitchs_playlist_plays(monkeypatch, fake_twitch):
    monkeypatch.setattr(manifests, 'wanted', lambda: False)
    assert play('video=123') == 'https://usher/vod/123.m3u8'
    assert fake_twitch == [False]


def test_choose_quality_keeps_the_chosen_rendition(monkeypatch, fake_twitch):
    monkeypatch.setattr(manifests, 'wanted', lambda: True)
    published = []
    monkeypatch.setattr(manifests, 'publish', lambda playlist: published.append(playlist) or 'http://local/x')
    monkeypatch.setattr(quality, '_pick', lambda options: options[1])  # 720p60
    play('video=123&quality=choose')
    assert 'https://cdn/1080p60/index.m3u8' not in published[0]
    assert 'https://cdn/720p60/index.m3u8' in published[0]


def test_publish_writes_under_the_served_folder():
    xbmcgui.Window(10000).setProperty(manifests.PORT_PROPERTY, '5000')
    url = manifests.publish('#EXTM3U\n')
    xbmcgui.Window(10000).clearProperty(manifests.PORT_PROPERTY)
    assert url.startswith('http://127.0.0.1:5000/manifests/')
    name = url.rsplit('/', 1)[1][:-len('.m3u8')]
    assert manifests.NAME.match(name) and os.path.isfile(manifests.path(name, '.m3u8'))


@pytest.fixture
def fake_live(monkeypatch):
    asked = []
    monkeypatch.setattr(playback, 'live_url',
                        lambda login, audio_only=False: asked.append(audio_only) or 'https://usher/%s.m3u8' % login)
    monkeypatch.setattr(http, 'request', lambda url, **kw: (200, MASTER.encode()))
    monkeypatch.setattr(players, 'stream_item',
                        lambda url, live, from_start=False, player=None: xbmcgui.ListItem(path=url))
    monkeypatch.setattr(manifests, 'wanted', lambda: True)
    monkeypatch.setattr(manifests, 'publish', lambda playlist: asked.append(playlist) or
                        'http://127.0.0.1:5000/manifests/live.m3u8')
    monkeypatch.setattr(manifests, 'relayed', lambda url: 'http://local/relay/' + url.split('/')[-2])
    return asked


def test_live_stream_with_adaptive_plays_the_split_playlist(monkeypatch, fake_live):
    monkeypatch.setattr(players, 'chosen', lambda live: players.ADAPTIVE)
    assert play('live=runner') == 'http://127.0.0.1:5000/manifests/live.m3u8'
    assert fake_live[0] is True
    # every rendition's playlist comes through the relay
    assert 'URI="http://local/relay/audio_only"' in fake_live[1]
    assert 'http://local/relay/720p60\n' in fake_live[1] and 'https://cdn/' not in fake_live[1]


def test_live_stream_with_ffmpeg_direct_plays_twitchs_playlist(monkeypatch, fake_live):
    monkeypatch.setattr(players, 'chosen', lambda live: players.FFMPEG_DIRECT)
    assert play('live=runner') == 'https://usher/runner.m3u8'
    assert fake_live == [False]


def test_live_watch_follows_the_local_playlist(monkeypatch, fake_live):
    import xbmc

    from resources.lib.twitch import livewatch
    monkeypatch.setattr(players, 'chosen', lambda live: players.ADAPTIVE)
    play('live=runner')
    monkeypatch.setattr(xbmc.Player, 'PLAYING', 'http://127.0.0.1:5000/manifests/live.m3u8')
    player = livewatch.LivePlayer()
    player.onAVStarted()
    assert player.watch is not None and player.watch.login == 'runner'


def test_past_broadcast_renditions_are_not_relayed(monkeypatch, fake_twitch):
    monkeypatch.setattr(manifests, 'wanted', lambda: True)
    published = []
    monkeypatch.setattr(manifests, 'publish', lambda playlist: published.append(playlist) or 'http://local/x')
    play('video=123')
    assert 'URI="https://cdn/audio_only/index.m3u8"' in published[0]


# Live playlists: Twitch's ad breaks, as InputStream Adaptive needs them numbered
def media_playlist(first, *items):
    """A live media playlist from `first` on: 'live'/'ad' for a segment, '|' for a discontinuity."""
    lines = ['#EXTM3U', '#EXT-X-VERSION:3', '#EXT-X-TARGETDURATION:6', '#EXT-X-MEDIA-SEQUENCE:%d' % first]
    number = first
    for item in items:
        if item == '|':
            lines.append('#EXT-X-DISCONTINUITY')
        else:
            lines += ['#EXTINF:2.000,%s' % item, 'https://cdn/segment/%d.ts' % number]
            number += 1
    return '\n'.join(lines) + '\n'


def numbered(numbering, playlist):
    lines = numbering.number(playlist).splitlines()
    assert lines[4].startswith('#EXT-X-DISCONTINUITY-SEQUENCE:')  # right after the media sequence
    return int(lines[4].split(':')[1])


def test_discontinuities_are_numbered_as_they_leave_the_window():
    numbering = hls.Discontinuities()
    assert numbered(numbering, media_playlist(10, 'ad', 'ad', 'ad')) == 0
    assert numbered(numbering, media_playlist(11, 'ad', 'ad', '|', 'live')) == 0
    assert numbered(numbering, media_playlist(13, '|', 'live', 'live')) == 0  # the mark is still there
    assert numbered(numbering, media_playlist(14, 'live', 'live', 'live')) == 1  # now it has gone
    assert numbered(numbering, media_playlist(15, 'live', '|', 'ad')) == 1  # the next break
    assert numbered(numbering, media_playlist(17, 'ad', '|', 'live')) == 2


def test_a_numbered_playlist_is_left_as_it_is():
    playlist = '#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:5\n#EXT-X-DISCONTINUITY-SEQUENCE:3\n#EXTINF:2,\nseg.ts\n'
    assert hls.Discontinuities().number(playlist) == playlist


def test_relay_numbers_twitchs_playlist_on_every_fetch(monkeypatch):
    windows = [media_playlist(1, 'ad', '|', 'live'), media_playlist(3, 'live', 'live')]
    monkeypatch.setattr(http, 'request', lambda url, **kw: (200, windows.pop(0).encode()))
    server = localserver.start()
    try:
        url = manifests.relayed('https://usher/chunked/index.m3u8')
        assert '/relay/' in url
        with urllib.request.urlopen(url) as reply:
            assert b'#EXT-X-DISCONTINUITY-SEQUENCE:0' in reply.read()
        with urllib.request.urlopen(url) as reply:
            assert b'#EXT-X-DISCONTINUITY-SEQUENCE:1' in reply.read()
    finally:
        localserver.stop(server)


def test_relay_passes_on_twitchs_refusal(monkeypatch):
    def refuse(url, **kw):
        raise http.HTTPError(403)
    monkeypatch.setattr(http, 'request', refuse)
    server = localserver.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(manifests.relayed('https://usher/gone.m3u8'))
        assert caught.value.code == 403
    finally:
        localserver.stop(server)
