# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""The service's local web server, on 127.0.0.1 and a free port, for InputStream Adaptive (which opens a
playlist only from an address). It serves what manifests stores, and nothing else:

  /manifests/<name>.m3u8  a rewritten master playlist, as stored
  /relay/<name>.m3u8      a live rendition's playlist, fetched from Twitch on every request and given back
                          with its discontinuities numbered (hls.Discontinuities)
  /vodaudio/<name>.m3u8   a past broadcast's audio-only playlist, fetched from Twitch on every request and given
                          back without its dates (hls.undated)"""
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import xbmcgui

from . import hls, http, kodi, manifests

MIME = 'application/vnd.apple.mpegurl'


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        ThreadingHTTPServer.__init__(self, ('127.0.0.1', 0), _Handler)
        self.discontinuities = {}  # relayed playlist's name: its hls.Discontinuities
        self.lock = threading.Lock()

    def numbering(self, name):
        """The hls.Discontinuities of a relayed playlist, the same on every fetch."""
        with self.lock:
            return self.discontinuities.setdefault(name, hls.Discontinuities())


def _read(name, kind):
    """A stored file's text, or None when there is no such file (or the name is no name of ours)."""
    if not manifests.NAME.match(name) or not os.path.isfile(manifests.path(name, kind)):
        return None
    with open(manifests.path(name, kind), encoding='utf-8') as handle:
        return handle.read()


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (http.server API)
        folder, _, file_name = self.path.split('?')[0].lstrip('/').partition('/')
        name, dot, ext = file_name.partition('.')
        if dot + ext != '.m3u8':
            self.send_error(404)
        elif folder == manifests.PLAYLIST:
            self._playlist(_read(name, '.m3u8'))
        elif folder == manifests.RELAY:
            self._relay(name, _read(name, '.url'))
        elif folder == manifests.VOD_AUDIO:
            self._vod_audio(_read(name, '.url'))
        else:
            self.send_error(404)

    def _playlist(self, text):
        if text is None:
            self.send_error(404)
            return
        body = text.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', MIME)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _relay(self, name, url):
        if url is None:
            self.send_error(404)
            return
        try:
            _, body = http.request(url.strip())
        except http.HTTPError as exc:
            self.send_error(exc.status or 502)  # Adaptive tries again
            return
        self._playlist(self.server.numbering(name).number(body.decode('utf-8', 'replace')))

    def _vod_audio(self, url):
        if url is None:
            self.send_error(404)
            return
        try:
            _, body = http.request(url.strip())
        except http.HTTPError as exc:
            self.send_error(exc.status or 502)  # Adaptive tries again
            return
        self._playlist(hls.undated(body.decode('utf-8', 'replace'), url.strip()))

    def log_request(self, code='-', size='-'):
        """Not every request: a live stream asks for its playlists every couple of seconds."""

    def log_message(self, fmt, *args):
        kodi.log('local server: ' + fmt % args)


def start():
    """Start serving on a free port and tell the plugin which (manifests.port); returns the server."""
    kodi.prune_dir(manifests.FOLDER, manifests.MAX_AGE)
    server = _Server()
    threading.Thread(target=server.serve_forever, name='twitch-localserver', daemon=True).start()
    xbmcgui.Window(10000).setProperty(manifests.PORT_PROPERTY, str(server.server_address[1]))
    kodi.log('serving playlists on port %d' % server.server_address[1])
    return server


def stop(server):
    """Stop serving, and tell the plugin the server is gone."""
    xbmcgui.Window(10000).clearProperty(manifests.PORT_PROPERTY)
    server.shutdown()
    server.server_close()
