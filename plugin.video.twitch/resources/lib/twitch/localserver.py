# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""The service's local web server: it serves the playlists manifests writes (InputStream Adaptive opens a
playlist only from an address), on 127.0.0.1 and a free port, and nothing else."""
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import xbmcgui

from . import kodi, manifests

MAX_AGE = 6 * 3600  # seconds a rewritten playlist is kept: far longer than a broadcast takes to start


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (http.server API)
        """GET /manifests/<name>.m3u8: a playlist manifests wrote; 404 for anything else."""
        folder, _, name = self.path.split('?')[0].lstrip('/').partition('/')
        path = os.path.join(manifests.FOLDER, name)
        if folder != 'manifests' or not manifests.NAME.match(name) or not os.path.isfile(path):
            self.send_error(404)
            return
        with open(path, 'rb') as handle:
            body = handle.read()
        self.send_response(200)
        self.send_header('Content-Type', 'application/vnd.apple.mpegurl')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        kodi.log('local server: ' + fmt % args)


def start():
    """Start serving on a free port and tell the plugin which (manifests.port); returns the server."""
    kodi.prune_dir(manifests.FOLDER, MAX_AGE)
    server = HTTPServer(('127.0.0.1', 0), _Handler)
    threading.Thread(target=server.serve_forever, name='twitch-localserver', daemon=True).start()
    xbmcgui.Window(10000).setProperty(manifests.PORT_PROPERTY, str(server.server_address[1]))
    kodi.log('serving playlists on port %d' % server.server_address[1])
    return server


def stop(server):
    """Stop serving, and tell the plugin the server is gone."""
    xbmcgui.Window(10000).clearProperty(manifests.PORT_PROPERTY)
    server.shutdown()
    server.server_close()
