import json
import urllib.parse

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
from samples import GAME, STREAM, VIDEO

from resources.lib.twitch import lists, pages, parser, playback, players, playlists, router


def run(url):
    base, _, query = url.partition('?')
    router.run([base, '1', '?' + query if query else ''])


def test_url_for_carries_dicts_as_json():
    url = router.url_for('page', desc={'page': 'channel', 'login': 'x'})
    plugin = router.Plugin([url.split('?')[0], '1', '?' + url.split('?')[1]])
    assert plugin.route == 'page'
    assert plugin.param_json('desc') == {'page': 'channel', 'login': 'x'}


def test_item_urls():
    assert router.item_url(parser.live(STREAM)).endswith('/play/?live=runner')
    assert router.item_url(parser.video(VIDEO)).endswith('/play/?video=2939600059')
    assert '/page/?desc=' in router.item_url(parser.category(GAME))


def test_root_lists_the_menu():
    run(router.url_for(''))
    routes = [url.split('?')[0].replace(router.BASE, '') for url, _, _ in xbmcplugin.ITEMS]
    assert routes == ['tv/', 'search_list/', 'page/', 'page/', 'page/', 'playlists/', 'accounts/', 'settings/']
    playlist_item = next(item for url, item, _ in xbmcplugin.ITEMS if url.endswith('/playlists/'))
    assert playlist_item.art['icon'] == router._media('playlists.png')
    assert playlist_item.art['icon'] != router._media('games.png')
    assert playlist_item.art['landscape'] == playlist_item.art['poster'] == playlist_item.art['icon']


def test_empty_playlists_explains_how_to_generate_them(english):
    english(30126, 30195)

    run(router.url_for('playlists'))

    assert xbmcgui.OKS == [
        ('Playlists', "Open a streamer's channel page, choose Generate playlists, then select a game. "
                      'Saved playlists will appear here.')
    ]
    assert xbmcgui.NOTIFICATIONS == []
    assert xbmcplugin.ENDED == [False]
    assert xbmc.BUILTINS == ['Container.Update(plugin://plugin.video.twitch/)']


def test_past_broadcast_has_no_playlist_context_menu():
    assert all('playlist' not in command.lower() for _, command in router._context_menu(parser.video(VIDEO)))


def test_saved_playlist_folders_and_matching_video_listing(monkeypatch, english):
    playlists.add_games('runner', 'Runner', [('Celeste', 'Celeste')])
    monkeypatch.setattr(lists, 'channel_avatars', lambda logins: {'runner': 'https://cdn/runner.png'})
    monkeypatch.setattr(lists, 'game_art', lambda names: {'Celeste': 'https://cdn/celeste-box.jpg'})
    run(router.url_for('playlists'))
    channel_url, channel_item, channel_folder = xbmcplugin.ITEMS[-1]
    assert channel_item.label == 'Runner' and channel_folder
    assert channel_item.art['icon'] == 'https://cdn/runner.png'
    assert channel_item.art['thumb'] == 'https://cdn/runner.png'
    assert channel_item.art['landscape'] == 'https://cdn/runner.png'

    run(channel_url)
    game_url, game_item, game_folder = xbmcplugin.ITEMS[-1]
    assert game_item.label == 'Celeste' and game_folder
    assert game_item.art['poster'] == 'https://cdn/celeste-box.jpg'

    video = parser.video(VIDEO)
    second = dict(video, id='2', title='Day 1')
    calls = []
    monkeypatch.setattr(lists, 'all_channel_game_videos',
                        lambda login, game: calls.append((login, game)) or [video, second])
    run(game_url)
    videos = xbmcplugin.ITEMS[-2:]
    assert [url for url, _, _ in videos] == [
        'plugin://plugin.video.twitch/play/?video=2939600059',
        'plugin://plugin.video.twitch/play/?video=2',
    ]
    assert [item.label for _, item, _ in videos] == ['Day 2', 'Day 1']
    assert all(not folder for _, _, folder in videos)
    assert calls == [('runner', 'Celeste')]
    assert playlists.saved()[0]['seen_video_ids'] == ['2939600059', '2']
    assert xbmcgui.OKS == []


def test_saved_playlist_lists_all_pages_without_a_next_page_entry(monkeypatch):
    video = parser.video(VIDEO)
    monkeypatch.setattr(lists, 'all_channel_game_videos', lambda login, game: [video])
    run(router.url_for('playlist_game', login='runner', game='Celeste'))

    video_url, video_item, video_folder = xbmcplugin.ITEMS[-1]
    assert video_url.endswith('/play/?video=2939600059') and video_item.label == 'Day 2' and not video_folder
    assert len(xbmcplugin.ITEMS) == 1


def test_opening_playlist_reports_new_episode_once(monkeypatch, english):
    english(30126, 30196, 30197, 30198)
    playlists.add_games('runner', 'Runner', [('Celeste', 'Celeste')],
                        {'Celeste': ['2939600059']})
    new_episode = parser.video(dict(VIDEO, id='new-episode', title='Day 3'))
    previous_episode = parser.video(VIDEO)
    monkeypatch.setattr(lists, 'all_channel_game_videos',
                        lambda login, game: [new_episode, previous_episode])
    url = router.url_for('playlist_game', login='runner', game='Celeste')

    run(url)
    run(url)

    assert xbmcgui.OKS == [('Playlists', 'New episode added to Celeste:\nDay 3')]
    assert playlists.saved()[0]['seen_video_ids'] == ['new-episode', '2939600059']


def test_opening_playlist_lists_multiple_new_episode_titles(monkeypatch, english):
    english(30126, 30197, 30198)
    playlists.add_games('runner', 'Runner', [('Celeste', 'Celeste')], {'Celeste': ['old']})
    latest = parser.video(dict(VIDEO, id='new-2', title='Day 4'))
    previous_new = parser.video(dict(VIDEO, id='new-1', title='Day 3'))
    monkeypatch.setattr(lists, 'all_channel_game_videos', lambda login, game: [latest, previous_new])

    run(router.url_for('playlist_game', login='runner', game='Celeste'))

    assert xbmcgui.OKS == [('Playlists', 'Added 2 new episodes to Celeste:\nDay 4\nDay 3')]


def test_generate_playlists_asks_for_one_game_and_skips_duplicates(monkeypatch, english):
    english(30129, 30134, 30135, 30136)
    monkeypatch.setattr(lists, 'channel_games',
                        lambda login: [('Celeste', 'Celeste', ['celeste-1']),
                                       ('Chess', 'Chess', ['chess-1'])])
    selections = []

    def select(self, heading, labels, **kwargs):
        selections.append((heading, labels))
        return 1

    monkeypatch.setattr(xbmcgui.Dialog, 'select', select)
    params = {'login': 'runner', 'channel': 'Runner'}
    run(router.url_for('playlist_generate', **params))
    run(router.url_for('playlist_generate', **params))
    assert [entry['game'] for entry in playlists.saved()] == ['Chess']
    assert playlists.saved()[0]['seen_video_ids'] == ['chess-1']
    assert selections == [('Choose a game', ['Celeste', 'Chess'])] * 2
    assert xbmcgui.OKS == [
        ('Generate playlists', 'Generated the Chess playlist for Runner.'),
        ('Generate playlists', 'The Chess playlist for Runner is already saved.'),
    ]


def test_remove_playlists_context_menu_on_username_deletes_that_users_games(monkeypatch, english):
    english(30137, 30138, 30139, 30190, 30191, 30192)
    playlists.add_games('runner', 'Runner', [('Celeste', 'Celeste'), ('Chess', 'Chess')])
    run(router.url_for('playlists'))
    streamer_url, streamer_item, streamer_folder = xbmcplugin.ITEMS[-1]
    assert streamer_item.label == 'Runner' and streamer_folder
    assert streamer_item.context_menu == [
        ('Remove playlists', 'RunPlugin(plugin://plugin.video.twitch/playlist_remove_channel/?login=runner)')
    ]

    confirmations = []
    monkeypatch.setattr(xbmcgui.Dialog, 'select', lambda self, heading, labels: 0)
    monkeypatch.setattr(xbmcgui.Dialog, 'yesno',
                        lambda self, heading, message: confirmations.append(message) or True)
    run(router.url_for('playlist_remove_channel', login='runner'))

    assert playlists.saved() == []
    assert confirmations == ['Remove all playlists for Runner?']
    assert 'Removed 2 playlists for Runner.' in [message for _, message, *_ in xbmcgui.NOTIFICATIONS]


def test_remove_one_playlist_from_username_context_menu(monkeypatch, english):
    english(30137, 30138, 30139, 30190, 30191, 30192, 30193)
    playlists.add_games('runner', 'Runner', [('Celeste', 'Celeste'), ('Chess', 'Chess')])
    choices = iter([1, 1])
    monkeypatch.setattr(xbmcgui.Dialog, 'select', lambda self, heading, labels: next(choices))
    confirmations = []
    monkeypatch.setattr(xbmcgui.Dialog, 'yesno',
                        lambda self, heading, message: confirmations.append(message) or True)

    run(router.url_for('playlist_remove_channel', login='runner'))

    assert [entry['game'] for entry in playlists.saved()] == ['Celeste']
    assert confirmations == ['Remove the Chess playlist for Runner?']
    assert 'Removed 1 playlists for Runner.' in [message for _, message, *_ in xbmcgui.NOTIFICATIONS]


def test_remove_selected_playlists_from_username_context_menu(monkeypatch, english):
    english(30137, 30138, 30139, 30190, 30191, 30192, 30194)
    playlists.add_games('runner', 'Runner', [('Celeste', 'Celeste'), ('Chess', 'Chess')])
    monkeypatch.setattr(xbmcgui.Dialog, 'select', lambda self, heading, labels: 2)
    monkeypatch.setattr(xbmcgui.Dialog, 'multiselect', lambda self, heading, labels: [1])
    confirmations = []
    monkeypatch.setattr(xbmcgui.Dialog, 'yesno',
                        lambda self, heading, message: confirmations.append(message) or True)

    run(router.url_for('playlist_remove_channel', login='runner'))

    assert [entry['game'] for entry in playlists.saved()] == ['Celeste']
    assert confirmations == ['Remove 1 selected playlists for Runner?']


def test_generate_playlists_can_be_cancelled(monkeypatch):
    monkeypatch.setattr(lists, 'channel_games', lambda login: [('Celeste', 'Celeste', ['celeste-1'])])
    monkeypatch.setattr(xbmcgui.Dialog, 'select', lambda self, heading, labels: -1)

    run(router.url_for('playlist_generate', login='runner', channel='Runner'))

    assert playlists.saved() == []


def page_with(shelves):
    return {'title': 'T', 'shelves': shelves, 'header': None, 'message': ''}


def shelf(items, title='S', cursor=None):
    return {'list': 'top_streams', 'params': {}, 'title': title, 'avatars': False, 'items': items, 'cursor': cursor}


def test_single_shelf_page_lists_its_items_and_next_page(monkeypatch):
    monkeypatch.setattr(pages, 'load', lambda desc: page_with([shelf([parser.live(STREAM)], cursor='c1')]))
    run(router.url_for('page', desc={'page': 'categories'}))
    urls = [url for url, _, _ in xbmcplugin.ITEMS]
    assert urls[0].endswith('/play/?live=runner')
    assert 'cursor=c1' in urls[1]
    assert xbmcplugin.ITEMS[0][1].getProperty('IsPlayable') == 'true'


def test_shelves_become_folders_and_a_lone_item_stays_in_place(monkeypatch, english):
    english(30134)
    live = parser.live(STREAM)
    videos = [parser.video(VIDEO), dict(parser.video(VIDEO), id='2')]
    monkeypatch.setattr(pages, 'load', lambda desc: page_with([shelf([live], 'Live now'), shelf(videos, 'Past')]))
    run(router.url_for('page', desc={'page': 'channel', 'login': 'runner'}))
    (live_url, _, live_folder), (shelf_url, shelf_li, shelf_folder), (generate_url, generate_li, generate_folder) = (
        xbmcplugin.ITEMS)
    assert live_url.endswith('live=runner') and not live_folder
    assert '/shelf/' in shelf_url and shelf_folder and shelf_li.label == 'Past'
    assert '/playlist_generate/' in generate_url and not generate_folder and generate_li.label == 'Generate playlists'
    assert generate_li.art['icon'] == router._media('playlists.png')
    assert generate_li.art['landscape'] == generate_li.art['icon']


def test_play_live_resolves_through_inputstream(monkeypatch):
    monkeypatch.setattr(playback, 'live_url', lambda login, audio_only=False: 'https://usher/%s.m3u8' % login)
    run(router.url_for('play', live='runner'))
    succeeded, li = xbmcplugin.RESOLVED[0]
    assert succeeded and li.path == 'https://usher/runner.m3u8'
    assert li.getProperty('inputstream') == 'inputstream.adaptive'
    assert li.mime == players.HLS_MIME


def test_ask_quality_setting(monkeypatch):
    xbmcaddon.SETTINGS['ask_quality'] = True
    monkeypatch.setattr(playback, 'video_url', lambda video_id, audio_only=False: 'https://usher/v.m3u8')
    run(router.url_for('play', video='1'))
    assert xbmcplugin.RESOLVED[0][1].getProperty('inputstream.adaptive.stream_selection_type') == 'ask-quality'


def test_failed_playback_tells_kodi_and_the_user(monkeypatch, english):
    english(30072)

    def offline(login, audio_only=False):
        raise playback.PlaybackError('offline')
    monkeypatch.setattr(playback, 'live_url', offline)
    run(router.url_for('play', live='runner'))
    assert xbmcplugin.RESOLVED[0][0] is False
    assert "This can't be played: offline" in xbmcgui.NOTIFICATIONS[0][1]


def test_follow_entry_only_while_signed_in(english):
    english(30094)
    live = parser.live(STREAM)
    labels = [label for label, _ in router._context_menu(live)]
    assert 'Follow or unfollow' not in labels


def test_follow_entry_when_signed_in(english, signed_in):
    english(30094)
    menu = dict(router._context_menu(parser.live(STREAM)))
    assert 'follow/?login=runner&name=Runner' in menu['Follow or unfollow']


def test_search_opens_the_results_at_an_address_with_the_query(monkeypatch):
    monkeypatch.setattr(xbmcgui.Dialog, 'input', lambda self, heading, *a, **kw: 'chess')
    run(router.url_for('search'))
    assert xbmcplugin.ENDED == [False]  # the keyboard's own folder is never listed, so Back can't reopen it
    command = xbmc.BUILTINS[-1]
    assert command.startswith('Container.Update(') and 'page/?desc=' in command
    query = urllib.parse.parse_qs(command[:-1].split('?', 1)[1])
    assert json.loads(query['desc'][0])['q'] == 'chess'
    assert pages.searches() == ['chess']


def test_cancelled_search_opens_nothing(monkeypatch):
    monkeypatch.setattr(xbmcgui.Dialog, 'input', lambda self, heading, *a, **kw: '')
    run(router.url_for('search'))
    assert xbmcplugin.ENDED == [False] and not xbmc.BUILTINS and pages.searches() == []
