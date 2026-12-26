from samples import STREAM, USER, USER_STREAM, VIDEO, connection

from resources.lib.twitch import helix, lists


def test_arguments_are_literals():
    query = lists.get('game_streams').query({'name': 'Say "Hi"'}, first=5, after='abc==')
    assert 'game(name:"Say \\"Hi\\"")' in query
    assert 'streams(first:5,after:"abc==",options:{sort:VIEWER_COUNT})' in query


def test_channel_video_type_is_used():
    assert 'type:HIGHLIGHT' in lists.get('channel_videos').query({'login': 'x', 'type': 'HIGHLIGHT'})


def test_read_gives_items_and_next_cursor():
    items, cursor = lists.get('top_streams').read({'streams': connection([STREAM, STREAM], more=True)})
    assert [i['login'] for i in items] == ['runner', 'runner']
    assert cursor == 'c1'
    _, cursor = lists.get('top_streams').read({'streams': connection([STREAM])})
    assert cursor is None


def test_read_of_a_missing_list_is_empty():
    assert lists.get('game_streams').read({'game': None}) == ([], None)


def test_plain_node_lists_have_no_cursor():
    items, cursor = lists.get('followed_games').read(
        {'currentUser': {'followedGames': {'nodes': [{'name': 'Chess', 'displayName': 'Chess'}]}}})
    assert [i['id'] for i in items] == ['Chess'] and cursor is None


def test_channel_live_is_one_item_while_live():
    assert lists.get('channel_live').read({'user': dict(USER, stream=None)}) == ([], None)
    items, _ = lists.get('channel_live').read({'user': dict(USER, stream=USER_STREAM)})
    assert [i['kind'] for i in items] == ['live']


def test_followed_live_keeps_helix_order_and_drops_offline(monkeypatch):
    monkeypatch.setattr(helix, 'page', lambda path, field, first, after: (['b', 'a', 'gone'], 'next'))
    users = [dict(USER, login='a', stream=USER_STREAM), dict(USER, login='b', stream=USER_STREAM),
             dict(USER, login='gone', stream=None)]
    monkeypatch.setattr(lists.gql, 'query', lambda text, variables=None, anonymous=False: {'users': users + [None]})
    items, cursor = lists.get('followed_live').fetch({})
    assert [i['login'] for i in items] == ['b', 'a']
    assert cursor == 'next'


def test_follows_asks_helix_for_broadcasters(monkeypatch):
    asked = []
    monkeypatch.setattr(helix, 'page', lambda path, field, first, after: asked.append((path, field, after)) or
                        ([], None))
    assert lists.get('follows').fetch({}, after='x') == ([], None)
    assert asked == [('channels/followed', 'broadcaster_login', 'x')]


def test_channel_game_videos_filters_each_archive_page_and_keeps_cursor(monkeypatch):
    other = dict(VIDEO, game={'name': 'Chess', 'displayName': 'Chess'})
    reply = {'user': {'videos': connection([VIDEO, other], more=True)}}
    asked = []
    monkeypatch.setattr(lists.gql, 'query', lambda query: asked.append(query) or reply)

    items, cursor = lists.channel_game_videos('runner', 'Celeste', after='older')

    assert [item['id'] for item in items] == ['2939600059']
    assert cursor == 'c1'
    assert 'user(login:"runner")' in asked[0]
    assert 'videos(first:24,after:"older",type:ARCHIVE,sort:TIME)' in asked[0]


def test_all_channel_game_videos_collects_matches_across_empty_and_full_pages(monkeypatch):
    second = dict(VIDEO, id='2', title='Day 1')
    batches = iter([([], 'cursor-1'), ([VIDEO], 'cursor-2'), ([second], None)])
    cursors = []

    def page(login, game, after=None):
        cursors.append(after)
        return next(batches)

    monkeypatch.setattr(lists, 'channel_game_videos', page)

    assert [item['id'] for item in lists.all_channel_game_videos('runner', 'Celeste')] == [
        '2939600059', '2']
    assert cursors == [None, 'cursor-1', 'cursor-2']


def test_channel_games_collects_distinct_games_across_archive_pages(monkeypatch):
    replies = [
        {'user': {'videos': connection([
            {'id': 'celeste-1', 'game': {'name': 'Celeste', 'displayName': 'Celeste'}},
            {'id': 'celeste-2', 'game': {'name': 'Celeste', 'displayName': 'Celeste'}},
        ], more=True)}},
        {'user': {'videos': connection([
            {'id': 'chess-1', 'game': {'name': 'Chess', 'displayName': 'Chess'}},
            {'game': None},
        ])}},
    ]
    asked = []

    def query(text):
        asked.append(text)
        return replies.pop(0)

    monkeypatch.setattr(lists.gql, 'query', query)

    assert lists.channel_games('runner') == [
        ('Celeste', 'Celeste', ['celeste-1', 'celeste-2']),
        ('Chess', 'Chess', ['chess-1']),
    ]
    assert len(asked) == 2
    assert 'after:"c1"' in asked[1]
    assert 'node{id game{name displayName}}' in asked[0]


def test_game_art_is_batched_and_cached(monkeypatch):
    asked = []
    monkeypatch.setattr(lists.gql, 'batch', lambda queries: asked.append(queries) or
                        [{'game': {'boxArtURL': 'https://cdn/celeste-box.jpg'}}])

    assert lists.game_art(['Celeste', 'Celeste']) == {'Celeste': 'https://cdn/celeste-box.jpg'}
    assert lists.game_art(['Celeste']) == {'Celeste': 'https://cdn/celeste-box.jpg'}
    assert len(asked) == 1
    assert 'game(name:"Celeste"){boxArtURL(width:570,height:760)}' in asked[0][0][0]


def test_channel_avatars_are_batched_and_cached(monkeypatch):
    asked = []
    monkeypatch.setattr(lists.gql, 'batch', lambda queries: asked.append(queries) or
                        [{'user': {'profileImageURL': 'https://cdn/runner.png'}}])

    assert lists.channel_avatars(['runner', 'runner']) == {'runner': 'https://cdn/runner.png'}
    assert lists.channel_avatars(['runner']) == {'runner': 'https://cdn/runner.png'}
    assert len(asked) == 1
    assert 'user(login:"runner"){profileImageURL(width:600)}' in asked[0][0][0]
