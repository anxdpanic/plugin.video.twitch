# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""The lists the add-on shows (top streams, a category's clips, a channel's past broadcasts, ...): the query
for one batch of each, and how to read its items and the cursor for the next batch.

Every kind of list has fetch(params, after) -> (items, cursor or None). GraphQL lists (List) also give their
query text on its own, so a page can send the first batches of all its lists in one request.

Arguments go into the query text as JSON literals rather than variables, so no query has to name Twitch's
argument types.

The browsing lists (top live channels, a category's live channels, clips and videos) can be narrowed to one
language (the 'language' setting). Twitch filters by the channel's language, so a channel that is set to German
but streaming in English stays in a German list."""
import json
import time

from . import describe, gql, helix, kodi, parser

# Fields asked for each kind of node. Pictures come at full HD for fanart; the tiles use a smaller copy of
# the same address (see parser).
USER_STREAM = ('id title viewersCount createdAt language isMature freeformTags{name} '
               'previewImageURL(width:1920,height:1080) game{name displayName}')
STREAM = USER_STREAM + ' broadcaster{login displayName profileImageURL(width:600)}'
VIDEO = ('id title lengthSeconds viewCount publishedAt broadcastType previewThumbnailURL(width:1920,height:1080) '
         'game{name displayName} owner{login displayName profileImageURL(width:600)}')
CLIP = ('id slug title viewCount createdAt durationSeconds thumbnailURL(width:1920,height:1080) '
        'game{name displayName} broadcaster{login displayName profileImageURL(width:600)}')
USER = ('id login displayName description profileImageURL(width:600) offlineImageURL bannerImageURL '
        'followers{totalCount} stream{viewersCount game{displayName}}')
GAME = 'id name displayName viewersCount boxArtURL(width:570,height:760) tags(tagType:CONTENT){localizedName}'
SCHEDULE = ('login displayName profileImageURL(width:600) offlineImageURL channel{schedule{segments{id title startAt '
            'endAt isCancelled categories{name displayName boxArtURL(width:570,height:760)}}}}')

ALL_LANGUAGES = 'all'  # the setting's value for no filter
PAGE_SIZE = 24
SCHEDULE_SIZE = 12  # coming streams shown on a channel's page


def literal(value):
    """A value as a GraphQL literal: JSON's strings, numbers and lists are valid GraphQL."""
    return json.dumps(value)


def language():
    """The language the browsing lists are narrowed to: a code like 'de', or '' for every language."""
    code = kodi.setting_string('language').strip().lower()
    return '' if code == ALL_LANGUAGES else code


def _in_language(argument, quoted=False):
    """',<argument>:[DE]' for the language the lists are narrowed to ('["de"]' when `quoted`: past broadcasts
    take the code as text, the others as Twitch's enum); '' for every language."""
    code = language()
    if not code:
        return ''
    return ',%s:[%s]' % (argument, literal(code) if quoted else code.upper())


def _top_options():
    """',options:{broadcasterLanguages:[DE]}' for the top live channels in one language; '' for all."""
    narrowed = _in_language('broadcasterLanguages')
    return ',options:{%s}' % narrowed[1:] if narrowed else ''


def _args(first, after):
    """'first:24,after:"cursor"': the paging arguments of a connection."""
    return 'first:%d' % first + (',after:%s' % literal(after) if after else '')


def _connection(fields):
    """The selection of a paged connection: its nodes' fields, cursors and whether there is more."""
    return '{edges{cursor node{%s}} pageInfo{hasNextPage}}' % fields


def _dig(data, path):
    """What `path` (a tuple of keys) leads to in the reply's data; {} where something on the way is null."""
    node = data
    for key in path:
        node = (node or {}).get(key)
    return node or {}


def _page_of(connection, parse):
    """(items, cursor of the next batch or None) of a paged connection."""
    edges = [e for e in connection.get('edges') or [] if e and e.get('node')]
    items = [parse(e['node']) for e in edges]
    more = (connection.get('pageInfo') or {}).get('hasNextPage') and edges and edges[-1].get('cursor')
    return items, more or None


class List:
    """One kind of list, read with GraphQL. `build(params, args)` is the query text; `path` leads from the
    reply's data to the connection; `parse` turns a node into an item. `read` can be given instead, for a
    reply that isn't a connection (a channel's own stream, its schedule)."""

    batched = True  # its first batch can share a request with other lists' (see pages)

    def __init__(self, build, path=(), parse=None, signed_in=False, read=None):
        self.build = build
        self.path = path
        self.parse = parse
        self.signed_in = signed_in  # only shown while signed in
        if read:
            self.read = read

    def query(self, params, first=PAGE_SIZE, after=None):
        return self.build(params, _args(first, after))

    def fetch(self, params, after=None):
        return self.read(gql.query(self.query(params, after=after)))

    def read(self, data):
        """(items, cursor of the next batch or None) from the reply's data."""
        node = _dig(data, self.path)
        if 'edges' not in node:  # a plain list of nodes, without paging
            return [self.parse(n) for n in node.get('nodes') or [] if n], None
        return _page_of(node, self.parse)


class FollowedList:
    """A list of followed channels: logins from Helix, details from GraphQL, in Helix's order. `live_only`
    keeps the channels that are live (Helix's live list can name a stream that has just ended)."""

    batched = False  # Helix can't share a GraphQL request
    signed_in = True

    def __init__(self, path, fields, parse, live_only=False, first=PAGE_SIZE):
        self.path = path
        self.fields = fields
        self.parse = parse
        self.live_only = live_only
        self.first = first

    def _users(self, logins):
        """The GraphQL user nodes of these logins, in the same order; logins Twitch doesn't know are skipped."""
        if not logins:
            return []
        data = gql.query('query{users(logins:%s){%s}}' % (literal(logins), self.fields))
        users = {u['login']: u for u in data.get('users') or [] if u}
        return [users[login] for login in logins if login in users]

    def fetch(self, params, after=None):
        field = 'user_login' if self.live_only else 'broadcaster_login'
        logins, cursor = helix.page(self.path, field, self.first, after)
        users = self._users(logins)
        if self.live_only:
            users = [u for u in users if u.get('stream')]
        return [self.parse(u) for u in users], cursor


# Query builders
def _user(login, fields):
    return 'query{user(login:%s){%s}}' % (literal(login), fields)


def _game(name, fields):
    return 'query{game(name:%s){%s}}' % (literal(name), fields)


# Readers for replies that aren't a connection
def _read_channel_live(data):
    """A channel's own stream, as a one-item list while it is live."""
    user = data.get('user') or {}
    return ([parser.live_user(user)] if user.get('stream') else []), None


def _segments(data):
    return (((data.get('user') or {}).get('channel') or {}).get('schedule') or {}).get('segments') or []


def _coming(segments, now):
    """The segments not cancelled and not over yet (Twitch's schedule also holds the past week's), soonest
    first."""
    coming = [s for s in segments if not s.get('isCancelled')
              and describe.timestamp(s.get('endAt') or s.get('startAt')) > now]
    return sorted(coming, key=lambda s: s.get('startAt') or '')


def _read_schedule(data, now=None):
    """A channel's coming streams, up to SCHEDULE_SIZE of them."""
    user = data.get('user') or {}
    coming = _coming(_segments(data), now or time.time())
    return [parser.scheduled(s, user) for s in coming[:SCHEDULE_SIZE]], None


LISTS = {
    'top_streams': List(lambda p, a: 'query{streams(%s%s)%s}' % (a, _top_options(), _connection(STREAM)),
                        ('streams',), parser.live),
    'top_games': List(lambda p, a: 'query{games(%s)%s}' % (a, _connection(GAME)), ('games',), parser.category),
    'game_streams': List(lambda p, a: _game(p['name'], 'streams(%s,options:{sort:VIEWER_COUNT%s})%s'
                                         % (a, _in_language('broadcasterLanguages'), _connection(STREAM))),
                         ('game', 'streams'), parser.live),
    'game_clips': List(lambda p, a: _game(p['name'], 'clips(%s,criteria:{period:LAST_WEEK%s})%s'
                                       % (a, _in_language('languages'), _connection(CLIP))),
                       ('game', 'clips'), parser.clip),
    'game_videos': List(lambda p, a: _game(p['name'], 'videos(%s,sort:VIEWS%s)%s'
                                        % (a, _in_language('languages', quoted=True), _connection(VIDEO))),
                        ('game', 'videos'), parser.video),
    'channel_live': List(lambda p, a: _user(p['login'], 'login displayName profileImageURL(width:600) stream{%s}'
                                         % USER_STREAM), read=_read_channel_live),
    'channel_schedule': List(lambda p, a: _user(p['login'], SCHEDULE), read=_read_schedule),
    'channel_videos': List(lambda p, a: _user(p['login'], 'videos(%s,sort:TIME,type:%s)%s'
                                           % (a, p['type'], _connection(VIDEO))), ('user', 'videos'), parser.video),
    'channel_clips': List(lambda p, a: _user(p['login'], 'clips(%s,criteria:{period:ALL_TIME,sort:VIEWS_DESC})%s'
                                          % (a, _connection(CLIP))), ('user', 'clips'), parser.clip),
    'followed_live': FollowedList('streams/followed', 'login displayName profileImageURL(width:600) stream{%s}'
                                  % USER_STREAM, parser.live_user, live_only=True, first=100),
    'follows': FollowedList('channels/followed', USER, parser.channel),
    'followed_games': List(lambda p, a: 'query{currentUser{followedGames(first:100,type:ALL){nodes{%s}}}}' % GAME,
                           ('currentUser', 'followedGames'), parser.category, signed_in=True),
    'search_streams': List(lambda p, a: 'query{searchStreams(userQuery:%s,%s)%s}'
                           % (literal(p['q']), a, _connection(STREAM)), ('searchStreams',), parser.live),
    'search_channels': List(lambda p, a: 'query{searchUsers(userQuery:%s,%s)%s}'
                            % (literal(p['q']), a, _connection(USER)), ('searchUsers',), parser.channel),
    'search_games': List(lambda p, a: 'query{searchCategories(query:%s,%s)%s}'
                         % (literal(p['q']), a, _connection(GAME)), ('searchCategories',), parser.category),
}


def get(key):
    return LISTS[key]


def channel_game_videos(login, game, after=None):
    """A page of a channel's past broadcasts, keeping those in `game`; the cursor still pages through all
    broadcasts so older matches aren't missed."""
    query = _user(login, 'videos(%s,type:ARCHIVE,sort:TIME)%s'
                   % (_args(PAGE_SIZE, after), _connection(VIDEO)))
    data = gql.query(query)
    items, cursor = _page_of(_dig(data, ('user', 'videos')), parser.video)
    return [item for item in items if item['game'] == game], cursor


def all_channel_game_videos(login, game):
    """Every past broadcast from a channel in `game`, following archive pages until they end."""
    items = []
    after = None
    cursors = set()
    while True:
        batch, cursor = channel_game_videos(login, game, after)
        items.extend(batch)
        if not cursor or cursor in cursors:
            return items
        cursors.add(cursor)
        after = cursor


def channel_games(login):
    """The distinct games in a channel's past broadcasts, their names, and the IDs of existing episodes."""
    after = None
    cursors = set()
    games = {}
    fields = 'id game{name displayName}'
    while True:
        query = _user(login, 'videos(%s,type:ARCHIVE,sort:TIME){edges{cursor node{%s}} pageInfo{hasNextPage}}'
                      % (_args(PAGE_SIZE, after), fields))
        connection = _dig(gql.query(query), ('user', 'videos'))
        edges = [edge for edge in connection.get('edges') or [] if edge and edge.get('node')]
        for edge in edges:
            game = edge['node'].get('game') or {}
            name = game.get('name') or ''
            title = parser.clean(game.get('displayName') or name)
            if name and title:
                entry = games.setdefault(name, {'title': title, 'ids': [], 'seen': set()})
                video_id = edge['node'].get('id')
                if video_id and video_id not in entry['seen']:
                    entry['ids'].append(video_id)
                    entry['seen'].add(video_id)
        page_info = connection.get('pageInfo') or {}
        cursor = edges[-1].get('cursor') if edges else None
        if not page_info.get('hasNextPage') or not cursor or cursor in cursors:
            break
        cursors.add(cursor)
        after = cursor
    result = [(name, entry['title'], entry['ids']) for name, entry in games.items()]
    return sorted(result, key=lambda game: game[1].casefold())


def game_art(names):
    """The box-art URLs of games, fetched in one GraphQL batch and cached for a day."""
    result = {}
    missing = []
    for name in dict.fromkeys(names):
        cached = kodi.Cache.get('playlist-game-art:' + name, 24 * 60 * 60)
        if cached is None:
            missing.append(name)
        else:
            result[name] = cached
    if missing:
        queries = [('query{game(name:%s){boxArtURL(width:570,height:760)}}' % literal(name), None)
                   for name in missing]
        replies = gql.batch(queries)
        for name, reply in zip(missing, replies):
            art = ((reply.get('game') or {}).get('boxArtURL') or '')
            kodi.Cache.set('playlist-game-art:' + name, art)
            result[name] = art
    return result


def channel_avatars(logins):
    """The broadcasters' profile-image URLs, queried in one batch and cached for a day."""
    result = {}
    missing = []
    for login in dict.fromkeys(logins):
        key = 'playlist-channel-avatar:' + login.casefold()
        cached = kodi.Cache.get(key, 24 * 60 * 60)
        if cached is None:
            missing.append(login)
        else:
            result[login] = cached
    if missing:
        queries = [('query{user(login:%s){profileImageURL(width:600)}}' % literal(login), None)
                   for login in missing]
        replies = gql.batch(queries)
        for login, reply in zip(missing, replies):
            user = reply.get('user') or {}
            avatar = user.get('profileImageURL') or ''
            kodi.Cache.set('playlist-channel-avatar:' + login.casefold(), avatar)
            result[login] = avatar
    return result
