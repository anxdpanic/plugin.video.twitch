"""Past broadcasts with their muted parts' sound restored from the audio-only rendition's originals."""
import pytest
import xbmcaddon
import xbmcgui
import xbmcplugin

from resources.lib.twitch import http, manifests, playback, players, router, unmute

MASTER = '''#EXTM3U
#EXT-X-MEDIA:TYPE=VIDEO,GROUP-ID="1080p60",NAME="1080p60",AUTOSELECT=YES,DEFAULT=YES
#EXT-X-STREAM-INF:BANDWIDTH=7711979,CODECS="avc1.4D402A,mp4a.40.2",RESOLUTION=1920x1080,VIDEO="1080p60"
https://cdn/vod/1080p60/index-muted-AB.m3u8
#EXT-X-MEDIA:TYPE=VIDEO,GROUP-ID="audio_only",NAME="Audio Only",AUTOSELECT=NO,DEFAULT=NO
#EXT-X-STREAM-INF:BANDWIDTH=160000,CODECS="mp4a.40.2",VIDEO="audio_only"
https://cdn/vod/audio_only/index-muted-AB.m3u8
'''
AUDIO = '''#EXTM3U
#EXT-X-PLAYLIST-TYPE:EVENT
#EXT-X-MAP:URI="init-0.mp4"
#EXT-X-PROGRAM-DATE-TIME:2026-12-03T17:05:54.823Z
#EXTINF:10.000,
0.mp4
#EXTINF:10.000,
1-muted.mp4
#EXTINF:10.000,
2-muted.mp4
#EXTINF:10.000,
3.mp4
#EXT-X-ENDLIST
'''
AUDIO_URL = 'https://cdn/vod/audio_only/index-muted-AB.m3u8'


def segments(text):
    return [line for line in text.splitlines() if line and not line.startswith('#')]


def test_muted_segments_and_their_originals():
    assert unmute.muted_segments(AUDIO) == ['1-muted.mp4', '2-muted.mp4']
    assert unmute.original('126-muted.ts') == '126.ts'
    assert unmute.original('1729-muted.mp4') == '1729.mp4'
    assert unmute.original('3.mp4') == '3.mp4'


def test_audio_rendition_is_the_one_without_video():
    assert unmute.audio_rendition(MASTER) == AUDIO_URL
    assert unmute.audio_rendition(MASTER.split('#EXT-X-MEDIA:TYPE=VIDEO,GROUP-ID="audio_only"')[0]) is None


def test_rewrite_points_restored_segments_at_their_originals():
    text = unmute.rewrite(AUDIO, AUDIO_URL, {'1-muted.mp4'})
    base = 'https://cdn/vod/audio_only/'
    assert segments(text) == [base + '0.mp4', base + '1.mp4', base + '2-muted.mp4', base + '3.mp4']
    assert '#EXT-X-MAP:URI="%sinit-0.mp4"' % base in text
    assert '#EXT-X-PROGRAM-DATE-TIME:' in text and text.endswith('#EXT-X-ENDLIST\n')


def test_available_keeps_the_originals_that_are_still_there(monkeypatch):
    asked = []
    monkeypatch.setattr(unmute, '_exists', lambda url: asked.append(url) or url.endswith('/1.mp4'))
    assert unmute.available(AUDIO_URL, ['1-muted.mp4', '2-muted.mp4']) == {'1-muted.mp4'}
    assert sorted(asked) == ['https://cdn/vod/audio_only/1.mp4', 'https://cdn/vod/audio_only/2.mp4']


@pytest.fixture
def published(monkeypatch):
    stored = []
    monkeypatch.setattr(manifests, 'publish', lambda text: stored.append(text) or 'http://local/manifests/a.m3u8')
    monkeypatch.setattr(http, 'request', lambda url, **kw: (200, AUDIO.encode()))
    return stored


def test_restored_audio_publishes_the_rewritten_playlist(monkeypatch, published):
    monkeypatch.setattr(unmute, 'available', lambda base, names: {'1-muted.mp4', '2-muted.mp4'})
    assert unmute.restored_audio(MASTER) == 'http://local/manifests/a.m3u8'
    assert 'muted' not in ''.join(segments(published[0]))
    assert '#EXT-X-PROGRAM-DATE-TIME:' in published[0]


def test_undated_broadcast_gets_restored_audio_without_dates(monkeypatch, published):
    monkeypatch.setattr(unmute, 'available', lambda base, names: {'1-muted.mp4'})
    unmute.restored_audio(MASTER, undated=True)
    assert '#EXT-X-PROGRAM-DATE-TIME:' not in published[0]


def test_nothing_when_the_originals_are_gone(monkeypatch, published):
    monkeypatch.setattr(unmute, 'available', lambda base, names: set())
    assert unmute.restored_audio(MASTER) is None and published == []


def test_nothing_checked_without_muted_segments(monkeypatch, published):
    monkeypatch.setattr(http, 'request', lambda url, **kw: (200, AUDIO.replace('-muted', '').encode()))
    monkeypatch.setattr(unmute, 'available', lambda base, names: pytest.fail('nothing should be checked'))
    assert unmute.restored_audio(MASTER) is None


# Playback: the rewritten master playlist takes the restored audio
@pytest.fixture
def twitch(monkeypatch):
    """Twitch's master and audio playlists, and the local server running."""
    monkeypatch.setattr(playback, 'video_url',
                        lambda video_id, audio_only=False: 'https://usher/vod/%s.m3u8' % video_id)
    monkeypatch.setattr(playback, 'recording_id', lambda login: '9')
    monkeypatch.setattr(http, 'request', lambda url, **kw: (200, (MASTER if 'usher' in url else AUDIO).encode()))
    monkeypatch.setattr(players, 'stream_item',
                        lambda url, live, from_start=False, player=None: xbmcgui.ListItem(path=url))
    monkeypatch.setattr(manifests, 'wanted', lambda: True)
    stored = []
    monkeypatch.setattr(manifests, 'publish', lambda text: stored.append(text) or 'http://local/%d' % len(stored))
    monkeypatch.setattr(unmute, 'available', lambda base, names: {'1-muted.mp4'})
    return stored


def play(query):
    router.run([router.url_for('play').split('?')[0], '1', '?' + query])
    return xbmcplugin.RESOLVED[-1][1].path


def test_past_broadcast_takes_the_restored_audio(twitch):
    xbmcaddon.SETTINGS['restore_muted'] = True
    assert play('video=123') == 'http://local/2'
    restored, master = twitch
    assert 'https://cdn/vod/audio_only/1.mp4' in restored
    assert 'URI="http://local/1"' in master  # the audio track is the restored playlist


def test_setting_off_leaves_twitchs_audio(twitch):
    xbmcaddon.SETTINGS['restore_muted'] = False
    play('video=123')
    assert len(twitch) == 1 and 'URI="%s"' % AUDIO_URL in twitch[0]


def test_play_from_beginning_isnt_restored(twitch):
    xbmcaddon.SETTINGS['restore_muted'] = True
    play('from_start=runner')
    assert len(twitch) == 1 and 'URI="%s"' % AUDIO_URL in twitch[0]


def test_failed_restore_plays_with_twitchs_audio(twitch, monkeypatch):
    xbmcaddon.SETTINGS['restore_muted'] = True

    def broken(master, undated=False):
        raise http.HTTPError(0, b'', AUDIO_URL)
    monkeypatch.setattr(unmute, 'restored_audio', broken)
    play('video=123')
    assert 'URI="%s"' % AUDIO_URL in twitch[-1]
