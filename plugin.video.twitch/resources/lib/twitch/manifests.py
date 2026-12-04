# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""Past broadcasts for InputStream Adaptive 22 and later (issue #724).

Twitch stores past broadcasts as fragmented MP4 with the audio and the video in the same files. Adaptive 22
reads such files through a reader its video and audio share, and on these playlists that goes wrong: no
sound, and seeking ends playback ("CLinearReader::SeekSample: No sample table"). Adaptive 21 plays them fine.

The way round it is a master playlist that names the audio as a track of its own: every video rendition,
with only its video codec, points at Twitch's audio-only rendition as its audio. Adaptive then reads the
video from the video files and the audio from the audio-only ones, each with a reader of its own. Adaptive
only opens a playlist from an address, so the service serves the rewritten one locally (see localserver)."""
import hashlib
import os
import re

import xbmcaddon
import xbmcgui

from . import kodi

FIRST_AFFECTED = 22  # the first InputStream Adaptive major version that needs the audio split off
PORT_PROPERTY = 'twitch.manifest_port'  # home-window property: the port the service serves playlists on
FOLDER = os.path.join(kodi.TEMP_DIR, 'manifests')
NAME = re.compile(r'^[0-9a-f]{16}\.m3u8$')  # the only names the local server serves
ATTRIBUTE = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')
AUDIO_GROUP = 'audio'
VIDEO_CODECS = ('avc1', 'hvc1', 'hev1', 'av01')


def _adaptive_major():
    """The installed InputStream Adaptive's major version; 0 when it can't be told."""
    try:
        version = xbmcaddon.Addon('inputstream.adaptive').getAddonInfo('version')
        return int(version.split('.')[0])
    except (RuntimeError, ValueError, IndexError):
        return 0


def port():
    """The port the service serves playlists on, or '' when it isn't running (yet)."""
    return xbmcgui.Window(10000).getProperty(PORT_PROPERTY)


def wanted():
    """Whether a past broadcast should be played from a playlist with its audio split off: Adaptive 22 or
    later is installed, and the service is there to serve the playlist."""
    return _adaptive_major() >= FIRST_AFFECTED and bool(port())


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
    """Store a rewritten playlist where the local server serves it; returns its address there."""
    os.makedirs(FOLDER, exist_ok=True)
    name = hashlib.sha1(playlist.encode('utf-8')).hexdigest()[:16] + '.m3u8'
    with open(os.path.join(FOLDER, name), 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(playlist)
    return 'http://127.0.0.1:%s/manifests/%s' % (port(), name)
