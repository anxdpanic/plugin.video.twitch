# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""Twitch's playlists with the audio as a track of its own, for InputStream Adaptive (issue #724).

Twitch serves past broadcasts, and many live streams, as fragmented MP4 with the audio and the video in the
same files (other live streams as MPEG-TS, the two also together). InputStream Adaptive 22 handles audio that
comes inside the video files badly: a past broadcast plays without sound and seeking ends it
("CLinearReader::SeekSample: No sample table"); a live stream doesn't start, or stops after seconds
("Cannot get video stream to link the included stream id").

The way round it is a master playlist that names the audio as a track of its own: every video rendition,
with only its video codec, points at Twitch's audio-only rendition as its audio. Adaptive then reads the
video from the video files and the audio from the audio-only ones, each with a reader of its own. Adaptive
21 plays it as well (and names the video stream, which it can't with the shared files), so every version
gets it. Adaptive only opens a playlist from an address, so the service serves the rewritten one locally
(see localserver). InputStream FFmpeg Direct reads the shared files as they are and gets Twitch's playlist."""
import hashlib
import os
import re

import xbmcgui

from . import kodi

MAX_AGE = 6 * 3600  # seconds a rewritten playlist is kept: far longer than any stream takes to start
PORT_PROPERTY = 'twitch.manifest_port'  # home-window property: the port the service serves playlists on
FOLDER = os.path.join(kodi.TEMP_DIR, 'manifests')
NAME = re.compile(r'^[0-9a-f]{16}\.m3u8$')  # the only names the local server serves
ATTRIBUTE = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')
AUDIO_GROUP = 'audio'
VIDEO_CODECS = ('avc1', 'hvc1', 'hev1', 'av01')


def port():
    """The port the service serves playlists on, or '' when it isn't running (yet)."""
    return xbmcgui.Window(10000).getProperty(PORT_PROPERTY)


def wanted():
    """Whether Adaptive should play a playlist with the audio split off: whenever the service is there to
    serve it (it isn't until Kodi restarts after the add-on is first installed)."""
    return bool(port())


# Reading a master playlist
def _attributes(line):
    """The attributes of an #EXT-X-STREAM-INF line, in order, values as written (quotes kept)."""
    return dict(ATTRIBUTE.findall(line.split(':', 1)[1]))


def _codecs(attributes):
    return attributes.get('CODECS', '').strip('"').split(',')


def _is_video(attributes):
    return any(codec.startswith(VIDEO_CODECS) for codec in _codecs(attributes))


def renditions(master):
    """[(attributes of its #EXT-X-STREAM-INF, address)] of every rendition, in the playlist's order."""
    found, attributes = [], None
    for line in master.splitlines():
        if line.startswith('#EXT-X-STREAM-INF:'):
            attributes = _attributes(line)
        elif attributes is not None and line and not line.startswith('#'):
            found.append((attributes, line.strip()))
            attributes = None
    return found


# Writing one with the audio split off
def _video_only(attributes):
    """A video rendition's attributes with only its video codec, and the audio taken from the audio group."""
    video = [codec for codec in _codecs(attributes) if codec.startswith(VIDEO_CODECS)]
    changed = dict(attributes, CODECS='"%s"' % ','.join(video), AUDIO='"%s"' % AUDIO_GROUP)
    return ','.join('%s=%s' % item for item in changed.items())


def split_audio(master, keep=None):
    """The master playlist with the audio as its own track, from the audio-only rendition; with `keep` (an
    address), only that video rendition. None when there is nothing to split: no audio-only rendition, or
    no video rendition (left) to point at it."""
    found = renditions(master)
    audio = next((url for attributes, url in found if not _is_video(attributes)), None)
    videos = [(attributes, url) for attributes, url in found if _is_video(attributes) and keep in (None, url)]
    if not audio or not videos:
        return None
    lines = ['#EXTM3U', '#EXT-X-INDEPENDENT-SEGMENTS',
             '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="%s",NAME="Audio",DEFAULT=YES,AUTOSELECT=YES,URI="%s"'
             % (AUDIO_GROUP, audio)]
    for attributes, url in videos:
        lines += ['#EXT-X-STREAM-INF:' + _video_only(attributes), url]
    return '\n'.join(lines) + '\n'


def publish(playlist):
    """Store a rewritten playlist where the local server serves it, clearing out old ones (each play of a
    live stream writes a new one); returns its address there."""
    os.makedirs(FOLDER, exist_ok=True)
    kodi.prune_dir(FOLDER, MAX_AGE)
    name = hashlib.sha1(playlist.encode('utf-8')).hexdigest()[:16] + '.m3u8'
    with open(os.path.join(FOLDER, name), 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(playlist)
    return 'http://127.0.0.1:%s/manifests/%s' % (port(), name)
