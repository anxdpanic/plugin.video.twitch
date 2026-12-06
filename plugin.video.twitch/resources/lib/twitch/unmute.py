# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""Muted parts of past broadcasts, with their sound back.

Twitch mutes parts of a past broadcast that hold copyrighted music: in each rendition's playlist those
segments become '<n>-muted.ts' or '<n>-muted.mp4', a copy with silent audio. For a while after the broadcast
ends, many of the originals ('<n>.ts', '<n>.mp4') are still on Twitch's CDN, in each rendition's folder,
the audio-only rendition's included; they go a few at a time (on tests, about a third were left after a day
or two, none after a week).

InputStream Adaptive takes a past broadcast's sound from the audio-only rendition (manifests), so that is the
playlist restored: a copy in which every muted segment whose original is still there points at it, served by
the local server like the other rewritten playlists. The originals have the same initialisation segment and
the same timing as the muted copies, so the video and the rest of the audio are left as they are."""
import re
import threading
import urllib.parse

from . import hls, http, kodi, manifests

MUTED = re.compile(r'-muted(\.(ts|mp4))$')
WORKERS = 32  # originals checked side by side
CHECK_TIMEOUT = 10


def audio_rendition(master):
    """The address of the audio-only rendition in a master playlist, or None."""
    return next((url for attrs, url in hls.variants(master)
                 if not any(codec.startswith(manifests.VIDEO_CODECS) for codec in manifests.codecs(attrs))), None)


def muted_segments(playlist):
    """The muted segments of a media playlist, as written in it, in order."""
    return [line.strip() for line in playlist.splitlines()
            if line and not line.startswith('#') and MUTED.search(line.strip())]


def original(segment):
    """'126-muted.ts' -> '126.ts', '1729-muted.mp4' -> '1729.mp4'."""
    return MUTED.sub(r'\1', segment)


def _exists(url):
    """Whether Twitch's CDN still serves this file (a removed original answers 403)."""
    try:
        http.request(url, method='HEAD', timeout=CHECK_TIMEOUT)
        return True
    except http.HTTPError:
        return False


def available(base, segments):
    """The muted segments whose originals are still next to them at `base`, checked WORKERS at a time."""
    todo = list(segments)
    found = set()
    lock = threading.Lock()

    def worker():
        while True:
            with lock:
                if not todo:
                    return
                segment = todo.pop()
            if _exists(urllib.parse.urljoin(base, original(segment))):
                with lock:
                    found.add(segment)

    threads = [threading.Thread(target=worker, name='twitch-unmute') for _ in range(min(WORKERS, len(todo)))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return found


def rewrite(playlist, base, restored):
    """The playlist with the restored segments pointing at their originals, and every segment and
    initialisation segment (#EXT-X-MAP) as a full address, since it is served from elsewhere."""
    lines = []
    for line in playlist.splitlines():
        if line and not line.startswith('#'):
            segment = line.strip()
            line = urllib.parse.urljoin(base, original(segment) if segment in restored else segment)
        else:
            match = hls.MAP_URI.match(line)
            if match:
                line = match.group(1) + urllib.parse.urljoin(base, match.group(2)) + match.group(3)
        lines.append(line)
    return '\n'.join(lines) + '\n'


def restored_audio(master, undated=False):
    """The local address of the past broadcast's audio-only playlist with the muted segments' sound restored
    where Twitch still has the originals; None when there is nothing to restore. `undated`: the broadcast's
    video isn't dated, so the audio mustn't be either (manifests.vod_audio_address, issue #733)."""
    url = audio_rendition(master)
    if not url:
        return None
    _, body = http.request(url)
    playlist = body.decode('utf-8', 'replace')
    muted = muted_segments(playlist)
    if not muted:
        return None
    restored = available(url, muted)
    kodi.log('%d of %d muted segments still have their originals' % (len(restored), len(muted)))
    if not restored:
        return None
    text = rewrite(playlist, url, restored)
    return manifests.publish(hls.undated(text, url) if undated else text)
