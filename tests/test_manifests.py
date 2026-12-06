"""Twitch's playlists rewritten for InputStream Adaptive (issue #724): the audio as a track of its own, live
playlists relayed with their discontinuities numbered, and the audio of past broadcasts whose video isn't dated
served without its dates (issue #733)."""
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


# A past broadcast's media playlists as Twitch serves them: MPEG-TS ones date every segment, in every rendition;
# fragmented MP4 ones date only the audio-only rendition's (issue #733)
DATED = '''#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:EVENT
#EXT-X-MEDIA-SEQUENCE:0
#EXT-X-PROGRAM-DATE-TIME:2026-12-04T10:48:48.707Z
#EXTINF:10.000,
0.ts
#EXT-X-PROGRAM-DATE-TIME:2026-12-04T10:48:58.707Z
#EXTINF:10.000,
1.ts
'''
UNDATED = '''#EXTM3U
#EXT-X-VERSION:6
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:EVENT
#EXT-X-MEDIA-SEQUENCE:0
#EXT-X-MAP:URI="init-0.mp4"
#EXTINF:10.000,
0.mp4
#EXTINF:10.000,
1.mp4
'''
AUDIO_DATED = '''#EXTM3U
#EXT-X-VERSION:6
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:EVENT
#EXT-X-MEDIA-SEQUENCE:0
#EXT-X-MAP:URI="init-0.mp4"
#EXT-X-PROGRAM-DATE-TIME:2026-12-03T17:05:54.823Z
#EXTINF:10.000,
0.mp4
#EXT-X-PROGRAM-DATE-TIME:2026-12-03T17:06:04.823Z
#EXTINF:10.000,
1.mp4
'''


def twitch(video):
    """http.request standing in for Twitch: the master playlist from usher, `video` for a rendition's."""
    return lambda url, **kw: (200, (MASTER if url.startswith('https://usher/') else video).encode())


@pytest.fixture
def fake_twitch(monkeypatch):
    asked = []
    monkeypatch.setattr(playback, 'video_url', lambda video_id, audio_only=False: asked.append(audio_only) or
                        'https://usher/vod/%s.m3u8' % video_id)
    monkeypatch.setattr(http, 'request', twitch(DATED))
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


# Past broadcasts whose video isn't dated (issue #733): the audio is served without its dates
def test_undated_past_broadcast_gets_its_audio_served_without_dates(monkeypatch, fake_twitch):
    monkeypatch.setattr(http, 'request', twitch(UNDATED))
    monkeypatch.setattr(manifests, 'wanted', lambda: True)
    published = []
    monkeypatch.setattr(manifests, 'publish', lambda playlist: published.append(playlist) or 'http://local/x')
    play('video=123')
    audio = hls.unquoted(hls.attributes(published[0].splitlines()[2]))['URI']
    assert '/%s/' % manifests.VOD_AUDIO in audio
    assert 'https://cdn/1080p60/index.m3u8' in published[0]  # the video still comes from Twitch


def test_chosen_rendition_decides_whether_the_audio_is_served(monkeypatch):
    checked = []
    monkeypatch.setattr(http, 'request', lambda url, **kw: checked.append(url) or (200, UNDATED.encode()))
    assert manifests.vod_audio_address(MASTER, keep='https://cdn/720p60/index.m3u8') is manifests.vod_audio
    assert checked == ['https://cdn/720p60/index.m3u8']


def test_unreadable_video_playlist_leaves_the_audio_as_it_is(monkeypatch):
    def refuse(url, **kw):
        raise http.HTTPError(403)
    monkeypatch.setattr(http, 'request', refuse)
    assert manifests.vod_audio_address(MASTER) is None


def test_undated_drops_the_dates_and_makes_the_addresses_absolute():
    lines = hls.undated(AUDIO_DATED, 'https://cdn/audio_only/index-dvr.m3u8').splitlines()
    assert not [line for line in lines if line.startswith('#EXT-X-PROGRAM-DATE-TIME')]
    assert '#EXT-X-MAP:URI="https://cdn/audio_only/init-0.mp4"' in lines
    assert [line for line in lines if not line.startswith('#')] == ['https://cdn/audio_only/0.mp4',
                                                                     'https://cdn/audio_only/1.mp4']


def test_undated_states_the_first_segment_a_little_shorter():
    # so a seek finds the audio segment the video continues in, not the one before it
    durations = [line for line in hls.undated(AUDIO_DATED, 'https://cdn/a/index.m3u8').splitlines()
                 if line.startswith('#EXTINF:')]
    assert durations == ['#EXTINF:%.3f,' % (10 - hls.AUDIO_LEAD), '#EXTINF:10.000,']


def test_undated_leaves_a_short_first_segment_as_it_is():
    playlist = '#EXTM3U\n#EXTINF:0.300,\na.mp4\n#EXTINF:10.000,\nb.mp4\n'
    assert '#EXTINF:0.300,' in hls.undated(playlist, 'https://cdn/a/index.m3u8')


def test_vod_audio_is_served_without_dates_on_every_fetch(monkeypatch):
    fetched = []
    monkeypatch.setattr(http, 'request', lambda url, **kw: fetched.append(url) or (200, AUDIO_DATED.encode()))
    server = localserver.start()
    try:
        url = manifests.vod_audio('https://cdn/audio_only/index-dvr.m3u8')
        assert '/%s/' % manifests.VOD_AUDIO in url
        for _ in range(2):  # a recording still in progress grows: Twitch is asked every time
            with urllib.request.urlopen(url) as reply:
                body = reply.read().decode()
            assert 'PROGRAM-DATE-TIME' not in body and 'https://cdn/audio_only/0.mp4' in body
        assert fetched == ['https://cdn/audio_only/index-dvr.m3u8'] * 2
    finally:
        localserver.stop(server)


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
