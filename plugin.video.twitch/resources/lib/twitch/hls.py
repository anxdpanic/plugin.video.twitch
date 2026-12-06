# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""Reading HLS playlists (RFC 8216), and the one fix Twitch's live playlists need for InputStream Adaptive.

A master playlist lists the renditions (#EXT-X-STREAM-INF, then the rendition's address) and named groups
(#EXT-X-MEDIA). A media playlist lists a rendition's segments; a live one is a window that moves on as the
stream does."""
import re
from urllib.parse import urljoin

ATTRIBUTE = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')
STREAM_INF = '#EXT-X-STREAM-INF:'
MEDIA = '#EXT-X-MEDIA:'
MEDIA_SEQUENCE = '#EXT-X-MEDIA-SEQUENCE:'
DISCONTINUITY = '#EXT-X-DISCONTINUITY'
DISCONTINUITY_SEQUENCE = '#EXT-X-DISCONTINUITY-SEQUENCE:'
PROGRAM_DATE_TIME = '#EXT-X-PROGRAM-DATE-TIME:'
EXTINF = '#EXTINF:'
AUDIO_LEAD = 0.2  # seconds undated() takes off the first audio segment's stated length, so seeks line up
MAP_URI = re.compile(r'^(#EXT-X-MAP:.*URI=")([^"]*)(".*)$')


def attributes(line):
    """The attributes of an #EXT-X-... line, in order, values as written (quotes kept)."""
    return dict(ATTRIBUTE.findall(line.split(':', 1)[1]))


def unquoted(attrs):
    """Attribute values with their quotes taken off."""
    return {key: value.strip('"') for key, value in attrs.items()}


def variants(master):
    """[(attributes of its #EXT-X-STREAM-INF, address)] of every rendition, in the playlist's order."""
    found, attrs = [], None
    for line in master.splitlines():
        if line.startswith(STREAM_INF):
            attrs = attributes(line)
        elif attrs is not None and line and not line.startswith('#'):
            found.append((attrs, line.strip()))
            attrs = None
    return found


def media(master):
    """The attributes of every #EXT-X-MEDIA line (a named group of renditions)."""
    return [attributes(line) for line in master.splitlines() if line.startswith(MEDIA)]


class Discontinuities:
    """Numbers the discontinuities of one live media playlist as it is fetched again and again.

    Twitch marks where an ad break starts and ends with #EXT-X-DISCONTINUITY (the timestamps start afresh),
    but never says how many such marks have left the window (#EXT-X-DISCONTINUITY-SEQUENCE). InputStream
    Adaptive plays each stretch between marks as a period of its own and, without that number, files a
    fetched playlist's segments under the wrong one once the mark before them has left the window: playback
    then waits for segments that never come, right after an ad ("End of segments"). Remembering where each
    mark was gives the number."""

    def __init__(self):
        self.marks = set()  # the media sequence numbers of segments a mark came right before

    def number(self, playlist):
        """The playlist with its #EXT-X-DISCONTINUITY-SEQUENCE: the marks seen in earlier fetches that are
        before its first segment. One that has the number already is left as it is."""
        if DISCONTINUITY_SEQUENCE in playlist:
            return playlist
        lines = playlist.splitlines()
        first = sequence = next((int(line.split(':', 1)[1]) for line in lines if line.startswith(MEDIA_SEQUENCE)), 0)
        marked, here = False, set()
        for line in lines:
            if line.strip() == DISCONTINUITY:
                marked = True
            elif line and not line.startswith('#'):
                if marked:
                    here.add(sequence)
                marked, sequence = False, sequence + 1
        self.marks |= here
        gone = sum(1 for mark in self.marks - here if mark <= first)
        at = next((i + 1 for i, line in enumerate(lines) if line.startswith(MEDIA_SEQUENCE)), 1)
        lines.insert(at, DISCONTINUITY_SEQUENCE + str(gone))
        return '\n'.join(lines) + '\n'


def dated(playlist):
    """Whether a media playlist ties its segments to the clock (#EXT-X-PROGRAM-DATE-TIME)."""
    return PROGRAM_DATE_TIME in playlist


def undated(playlist, base):
    """A media playlist without its #EXT-X-PROGRAM-DATE-TIME lines, its segment and #EXT-X-MAP addresses made
    absolute against `base` (it is served from elsewhere).

    Twitch's fragmented MP4 past broadcasts date only the audio-only rendition's segments, not the video's.
    InputStream Adaptive plays a past broadcast's playlists like a live stream's (#EXT-X-PLAYLIST-TYPE:EVENT)
    and then never lines the audio up with the video: no sound at all ("CVideoPlayerAudio::Process - stream
    stalled", issue #733). Without the dates on either side it plays both.

    The first segment is also said to be AUDIO_LEAD shorter. The audio segments start a few milliseconds after
    the video's, and Adaptive places them about 0.1 s later still; seeking, it then takes the audio segment
    before the one the video starts in, and picture (and sound) come only once some 10 s of audio are through.
    With every audio segment placed a little earlier, both start at the same place. Only where segments are
    looked up for a seek changes; the timestamps in the files, which keep the two in sync, are left alone."""
    lines, first = [], True
    for line in playlist.splitlines():
        if line.startswith(PROGRAM_DATE_TIME):
            continue
        if first and line.startswith(EXTINF):
            first = False
            duration, _, title = line[len(EXTINF):].partition(',')
            try:
                seconds = float(duration)
            except ValueError:
                seconds = 0
            if seconds > 2 * AUDIO_LEAD:
                line = '%s%.3f,%s' % (EXTINF, seconds - AUDIO_LEAD, title)
        if line and not line.startswith('#'):
            line = urljoin(base, line.strip())
        else:
            match = MAP_URI.match(line)
            if match:
                line = match.group(1) + urljoin(base, match.group(2)) + match.group(3)
        lines.append(line)
    return '\n'.join(lines) + '\n'
