"""The lists' language (issue #735): the browsing lists narrowed to one language, at once wherever they show."""
import pytest
import xbmc
import xbmcaddon

from resources.lib.twitch import lists, pages, service
from resources.lib.twitch.tv import model


@pytest.fixture
def language(monkeypatch):
    def choose(code):
        monkeypatch.setitem(xbmcaddon.SETTINGS, 'language', code)
    return choose


def query(key, **params):
    return lists.get(key).query(params)


@pytest.mark.parametrize('code', ['all', ''])
def test_every_language_by_default(language, code):
    language(code)
    assert lists.language() == ''
    assert query('top_streams') == 'query{streams(first:24)%s}' % lists._connection(lists.STREAM)
    for key in ('game_streams', 'game_clips', 'game_videos'):
        assert 'anguages:' not in query(key, name='Chess')


def test_browsing_lists_in_one_language(language):
    language('de')
    assert 'streams(first:24,options:{broadcasterLanguages:[DE]})' in query('top_streams')
    assert 'streams(first:24,options:{sort:VIEWER_COUNT,broadcasterLanguages:[DE]})' in query('game_streams',
                                                                                              name='Chess')
    assert 'clips(first:24,criteria:{period:LAST_WEEK,languages:[DE]})' in query('game_clips', name='Chess')
    # past broadcasts take the code as text, not Twitch's enum
    assert 'videos(first:24,sort:VIEWS,languages:["de"])' in query('game_videos', name='Chess')


def test_other_lists_keep_every_language(language):
    language('de')
    for key, params in (('search_streams', {'q': 'chess'}), ('channel_clips', {'login': 'chess'}),
                        ('channel_videos', {'login': 'chess', 'type': 'ARCHIVE'}), ('top_games', {})):
        assert 'anguages:' not in query(key, **params)


def test_the_page_cache_is_kept_per_language(language):
    language('de')
    german = pages._cache_key('page', {'page': 'home'})
    language('all')
    assert pages._cache_key('page', {'page': 'home'}) != german


def test_an_expired_screen_is_loaded_again_when_shown():
    screen = model.Screen({'page': 'home'}, None, None, clock=lambda: 100.0)
    screen.opened_at = 100.0
    assert not screen.stale(120)
    screen.expire()
    assert screen.stale(120)


@pytest.mark.parametrize('folder, refreshed', [('plugin://plugin.video.twitch/lists/?page=home', True),
                                               ('plugin://plugin.video.youtube/', False)])
def test_an_open_twitch_folder_is_listed_again(monkeypatch, language, folder, refreshed):
    language('all')
    monitor = service.SettingsMonitor()
    monkeypatch.setitem(xbmc.INFO_LABELS, 'Container.FolderPath', folder)
    xbmc.BUILTINS.clear()
    monitor.onSettingsChanged()  # some other setting
    assert xbmc.BUILTINS == []
    language('de')
    monitor.onSettingsChanged()
    assert (xbmc.BUILTINS == ['Container.Refresh']) is refreshed
