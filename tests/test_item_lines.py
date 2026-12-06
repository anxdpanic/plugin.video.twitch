"""What lists show of each item (issue #732): the category and the viewers in folders and on TV tiles, and
Kodi's clock in the TV interface."""
import os

import xbmcplugin
from samples import STREAM, VIDEO

from resources.lib.twitch import kodi, pages, parser, router
from resources.lib.twitch.tv import items


def test_a_folder_shows_the_channel_and_beside_it_category_and_viewers(monkeypatch, english):
    english(30040)
    page = {'title': 'T', 'header': None, 'message': '',
            'shelves': [{'list': 'top_streams', 'params': {}, 'title': 'S', 'avatars': False,
                         'items': [parser.live(STREAM)], 'cursor': None}]}
    monkeypatch.setattr(pages, 'load', lambda desc: page)
    url = router.url_for('page', desc={'page': 'categories'})
    router.run([url.split('?')[0], '1', '?' + url.split('?')[1]])
    li = xbmcplugin.ITEMS[0][1]
    assert li.label == 'Runner - ' + STREAM['title']
    # Kodi shows the line beside the label through the %P mask: Twitch's order, no date sorting
    assert li.getVideoInfoTag().getProductionCode() == 'Celeste • 42K viewers'
    assert xbmcplugin.SORTS == [(xbmcplugin.SORT_METHOD_UNSORTED, '%L', '%P')]


def test_a_tile_has_viewers_on_its_picture_and_the_category_under_its_title(english):
    english(30039, 30040, 30041)
    live = items.tile(parser.live(STREAM))
    assert live.getProperty('overlay') == '42K viewers'
    assert live.label2 == 'Runner • Celeste'
    assert live.getProperty('badge')  # LIVE stays at the bottom right
    video = items.tile(parser.video(VIDEO))
    assert video.getProperty('overlay') == '228K views'


def test_the_tv_interface_shows_kodis_clock():
    with open(os.path.join(kodi.ADDON_PATH, 'resources', 'tv', 'twitch-tv.xml'), encoding='utf-8') as handle:
        layout = handle.read()
    assert '$INFO[System.Time]' in layout and 'ListItem.Property(overlay)' in layout
