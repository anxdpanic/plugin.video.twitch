# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""Twitch's playlists rewritten for InputStream Adaptive (issue #724), and served by the service (localserver).

The audio as a track of its own. Twitch serves past broadcasts, and many live streams, as fragmented MP4
with the audio and the video in the same files (other live streams as MPEG-TS, the two also together).
Adaptive 22 handles audio that comes inside the video files badly: a past broadcast plays without sound and
seeking ends it ("CLinearReader::SeekSample: No sample table"); a live stream stops after seconds ("Cannot
get video stream to link the included stream id"). So the master playlist is rewritten: every video
rendition, with only its video codec, takes Twitch's audio-only rendition as its audio, and Adaptive reads
each from files of their own. Adaptive 21 plays that as well (and names the video stream, which it can't with
the shared files), so every version gets it.

Live streams' own playlists are relayed. Each fetch of a live rendition's playlist goes through the service,
which numbers its discontinuities (hls.Discontinuities): without that, playback stops where an ad break ends.

Past broadcasts in fragmented MP4 date only their audio (#EXT-X-PROGRAM-DATE-TIME), which leaves Adaptive without
sound (issue #733, hls.undated): when the video rendition isn't dated, the audio-only playlist is served too,
fetched from Twitch on every request without its dates.

Adaptive only opens a playlist from an address, hence the local server. InputStream FFmpeg Direct plays
Twitch's playlists as they are."""
import hashlib
import os
import re

import xbmcgui

from . import hls, http, kodi

MAX_AGE = 6 * 3600  # seconds a rewritten playlist is kept: far longer than any stream takes to start
PORT_PROPERTY = 'twitch.manifest_port'  # home-window property: the port the service serves playlists on
FOLDER = os.path.join(kodi.TEMP_DIR, 'manifests')
NAME = re.compile(r'^[0-9a-f]{16}$')  # what names a stored playlist (.m3u8) or relayed address (.url)
PLAYLIST, RELAY = 'manifests', 'relay'  # the local server's folders: stored playlists, relayed ones
VOD_AUDIO = 'vodaudio'  # the local server's folder of past broadcasts' audio playlists served without dates
AUDIO_GROUP = 'audio'
VIDEO_CODECS = ('avc1', 'hvc1', 'hev1', 'av01')


def port():
    """The port the service serves playlists on, or '' when it isn't running (yet)."""
    return xbmcgui.Window(10000).getProperty(PORT_PROPERTY)


def wanted():
    """Whether Adaptive should play rewritten playlists: whenever the service is there to serve them (it
    isn't until Kodi restarts after the add-on is first installed)."""
    return bool(port())


# The audio as a track of its own
def codecs(attrs):
    """The codecs a rendition lists (its CODECS attribute)."""
    return attrs.get('CODECS', '').strip('"').split(',')


def _is_video(attrs):
    return any(codec.startswith(VIDEO_CODECS) for codec in codecs(attrs))


def _video_only(attrs):
    """A video rendition's attributes with only its video codec, and the audio taken from the audio group."""
    video = [codec for codec in codecs(attrs) if codec.startswith(VIDEO_CODECS)]
    changed = dict(attrs, CODECS='"%s"' % ','.join(video), AUDIO='"%s"' % AUDIO_GROUP)
    return ','.join('%s=%s' % item for item in changed.items())


def split_audio(master, keep=None, address=None, audio_address=None):
    """The master playlist with the audio as its own track, from the audio-only rendition; with `keep` (an
    address), only that video rendition. `address(url)` gives each rendition's playlist address (relayed, for
    a live stream); Twitch's own without it. `audio_address(url)`, when given, gives the audio-only one's
    instead. None when there is nothing to split: no audio-only rendition, or no video rendition (left) to
    point at it."""
    address = address or (lambda url: url)
    audio_address = audio_address or address
    found = hls.variants(master)
    audio = next((url for attrs, url in found if not _is_video(attrs)), None)
    videos = [(attrs, url) for attrs, url in found if _is_video(attrs) and keep in (None, url)]
    if not audio or not videos:
        return None
    lines = ['#EXTM3U', '#EXT-X-INDEPENDENT-SEGMENTS',
             '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="%s",NAME="Audio",DEFAULT=YES,AUTOSELECT=YES,URI="%s"'
             % (AUDIO_GROUP, audio_address(audio))]
    for attrs, url in videos:
        lines += [hls.STREAM_INF + _video_only(attrs), address(url)]
    return '\n'.join(lines) + '\n'


# Stored for the local server
def path(name, kind):
    """Where a stored playlist ('.m3u8') or a relayed playlist's Twitch address ('.url') is kept."""
    return os.path.join(FOLDER, name + kind)


def _store(text, kind):
    """Keep `text` under a name of its own, clearing out old ones (every live play stores some); returns the
    name."""
    os.makedirs(FOLDER, exist_ok=True)
    kodi.prune_dir(FOLDER, MAX_AGE)
    name = hashlib.sha1(text.encode('utf-8')).hexdigest()[:16]
    with open(path(name, kind), 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)
    return name


def _local(folder, name):
    return 'http://127.0.0.1:%s/%s/%s.m3u8' % (port(), folder, name)


def publish(playlist):
    """The local address that serves a rewritten playlist."""
    return _local(PLAYLIST, _store(playlist, '.m3u8'))


def relayed(url):
    """The local address that relays a live rendition's playlist from Twitch, numbering its discontinuities."""
    return _local(RELAY, _store(url, '.url'))


def vod_audio(url):
    """The local address that serves a past broadcast's audio-only playlist from Twitch without its dates."""
    return _local(VOD_AUDIO, _store(url, '.url'))


def vod_audio_address(master, keep=None):
    """vod_audio when a past broadcast's video isn't dated (judged by the first video rendition played, `keep`
    or the first listed), so its audio mustn't be either; None to leave Twitch's audio playlist as it is (also
    when the video playlist can't be read: Adaptive then gets what it got before)."""
    videos = [url for attrs, url in hls.variants(master) if _is_video(attrs) and keep in (None, url)]
    if not videos:
        return None
    try:
        _, body = http.request(videos[0])
    except http.HTTPError:
        return None
    if hls.dated(body.decode('utf-8', 'replace')):
        return None
    kodi.log('past broadcast with undated video: serving its audio without dates (issue #733)')
    return vod_audio
