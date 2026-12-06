# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""What the TV interface shows, as rows: no Kodi calls here, so it can be tested on its own."""
import time

GRID_COLUMNS = 4  # tiles per row when a page is a single list (categories, a "see all")
LOOKAHEAD = 2  # rows kept loaded below the focused one


class Row:
    """A row of tiles: a page's shelf, or a cut of a single list (`grid`)."""

    def __init__(self, title, items, shelf=None, cursor=None, grid=False, avatars=False):
        self.title = title
        self.items = items
        self.shelf = shelf  # the page's shelf this row shows, to load more of it
        self.cursor = cursor  # continues this row with more items (shelf rows only)
        self.grid = grid
        self.avatars = avatars  # a row of channels, shown as round pictures
        self.pos = 0  # the tile that had focus, restored when the row comes back
        self.listitems = None  # built by the window the first time the row is shown


class Screen:
    """One page as rows. A page of shelves (Home, a channel, a category) gives a row per shelf, each going
    on to the right as the focus nears its end; a page that is a single list is cut into rows of GRID_COLUMNS
    tiles and loads more of the list as the focus nears the last row."""

    def __init__(self, desc, load, more, clock=time.time):
        """`desc` is the page's description; `load` and `more` are pages.load and pages.more."""
        self.desc = desc
        self._load = load
        self._more = more
        self._clock = clock
        self.opened_at = 0.0
        self.title = ''
        self.rows = []
        self.header = None
        self.message = ''
        self.grid = None  # {'shelf', 'items', 'cursor'} when the page is a single list
        self.top = 0

    def open(self):
        """Load the page and make its rows; returns the screen."""
        page = self._load(self.desc)
        self.opened_at = self._clock()
        self.title = page['title']
        self.header = page['header']
        self.message = page['message']
        self.rows = []
        shelves = page['shelves']
        if len(shelves) == 1:
            self.grid = {'shelf': shelves[0], 'items': [], 'cursor': None}
            self._add_grid_items(shelves[0]['items'], shelves[0]['cursor'])
        else:
            self.rows = [Row(s['title'], list(s['items']), s, s['cursor'], avatars=s['avatars']) for s in shelves]
        return self

    def stale(self, max_age):
        """Whether what Twitch said for the screen is older than `max_age` seconds (viewer counts, who is
        live and the previews have moved on since)."""
        return self._clock() - self.opened_at > max_age

    def expire(self):
        """Count the screen as stale from now on, so it is loaded again when next shown (a setting that
        changes what it lists has changed)."""
        self.opened_at = float('-inf')

    def _matching_row(self, old_row, old_index):
        """The row of this screen that shows what `old_row` of an earlier copy showed: the shelf of the same
        title, or for a single list (rows cut without titles) the row at the same place."""
        if not self.grid:
            return next((i for i, row in enumerate(self.rows) if row.title == old_row.title), None)
        return old_index if old_index < len(self.rows) else None

    @staticmethod
    def _carry_tile(old_row, row):
        """Focus the tile of the item the old row had focused, or the same place when it is gone."""
        focused = old_row.items[old_row.pos]['id'] if 0 <= old_row.pos < len(old_row.items) else None
        ids = [item['id'] for item in row.items]
        row.pos = ids.index(focused) if focused in ids else min(old_row.pos, max(len(row.items) - 1, 0))

    def take_focus_from(self, old, old_top):
        """After loading a screen again: carry over the focused tile of each row from the copy it replaces,
        and return the row to focus (the old focused row's match, or the same place)."""
        top = None
        for index, old_row in enumerate(old.rows):
            match = self._matching_row(old_row, index)
            if match is None:
                continue
            self._carry_tile(old_row, self.rows[match])
            if index == old_top:
                top = match
        if top is None:
            top = old_top
        return min(top, max(len(self.rows) - 1, 0))

    def can_grow(self):
        """Whether the screen can get more rows (only a single list can: shelves grow to the right)."""
        return bool(self.grid and self.grid['cursor'])

    def ensure(self, index):
        """Load more of a single list until there are LOOKAHEAD rows below `index`, or nothing more."""
        while index + LOOKAHEAD >= len(self.rows) and self.can_grow():
            grid = self.grid
            before = len(grid['items'])
            items, cursor = self._more(grid['shelf'], grid['cursor'])
            self._add_grid_items(items, cursor)
            if len(grid['items']) == before:
                grid['cursor'] = None  # a batch with nothing new: stop rather than ask again and again

    def _merge_grid_items(self, items):
        """Add a batch to the single list, leaving out items it already has (batches can overlap)."""
        grid = self.grid
        seen = {i['id'] for i in grid['items']}
        for item in items:
            if item['id'] not in seen:
                grid['items'].append(item)
                seen.add(item['id'])

    def _cut_grid_rows(self):
        """Cut the single list into rows of GRID_COLUMNS. Rows already full keep their state (focused tile,
        built tiles); the last, part-filled one is cut again. Only the first row has the list's title."""
        grid = self.grid
        full = [r for r in self.rows if len(r.items) == GRID_COLUMNS]
        del self.rows[len(full):]
        title = grid['shelf']['title'] if self.desc.get('page') != 'list' else ''
        for offset in range(len(full) * GRID_COLUMNS, len(grid['items']), GRID_COLUMNS):
            chunk = grid['items'][offset:offset + GRID_COLUMNS]
            self.rows.append(Row(title if offset == 0 else '', chunk, grid=True, avatars=grid['shelf']['avatars']))

    def _add_grid_items(self, items, cursor):
        """A batch of the single list: merged in, then shown as rows; `cursor` continues the list."""
        self._merge_grid_items(items)
        self.grid['cursor'] = cursor
        self._cut_grid_rows()

    def more_items(self, row):
        """The next items of a shelf's row (it scrolls on to the right); [] when it has no more."""
        if row.grid or not row.cursor:
            return []
        items, cursor = self._more(row.shelf, row.cursor)
        row.cursor = cursor if cursor != row.cursor else None
        seen = {i['id'] for i in row.items}
        fresh = [i for i in items if i['id'] not in seen]
        row.items.extend(fresh)
        return fresh


class LocalScreen(Screen):
    """A screen made here rather than fetched from Twitch (the search screen). build() returns its rows,
    and is asked again whenever the screen comes back into view, so it shows what changed meanwhile."""

    def __init__(self, title, build):
        """`build()` returns the screen's rows."""
        super().__init__({'page': None}, None, None)
        self.title = title
        self._build = build

    def open(self):
        self.rows = self._build()
        return self

    refresh = open

    def stale(self, max_age):
        """Never: it is built afresh each time it comes back (refresh)."""
        return False

    def can_grow(self):
        return False
