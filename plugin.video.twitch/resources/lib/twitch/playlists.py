# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 plugin.video.twitch
"""Saved broadcaster and game pairs for the Playlists menu."""
from . import kodi

STATE = 'playlists.json'


def saved():
    """The saved playlists, in the order they were added."""
    entries = kodi.load_json(STATE, [])
    if not isinstance(entries, list):
        return []
    fields = ('login', 'channel', 'game', 'game_title')
    return [entry for entry in entries if isinstance(entry, dict)
            and all(isinstance(entry.get(field), str) and entry[field] for field in fields)]


def add_games(login, channel, games, seen_video_ids=None):
    """Save a channel's game playlists, skipping ones already saved; return the number added."""
    entries = saved()
    existing = {(entry['login'].casefold(), entry['game']) for entry in entries}
    added = 0
    for game, game_title in games:
        key = (login.casefold(), game)
        if not game or not game_title or key in existing:
            continue
        entry = {'login': login, 'channel': channel, 'game': game, 'game_title': game_title}
        if seen_video_ids is not None:
            entry['seen_video_ids'] = list(dict.fromkeys(seen_video_ids.get(game, [])))
        entries.append(entry)
        existing.add(key)
        added += 1
    if added:
        kodi.save_json(STATE, entries)
    return added


def record_seen_videos(login, game, video_ids):
    """Remember current archive IDs; return new IDs, or None to initialize an older saved playlist."""
    current = list(dict.fromkeys(video_id for video_id in video_ids if isinstance(video_id, str) and video_id))
    entries = saved()
    for entry in entries:
        if entry['login'].casefold() != login.casefold() or entry['game'] != game:
            continue
        previous = entry.get('seen_video_ids')
        if not isinstance(previous, list) or not all(isinstance(video_id, str) for video_id in previous):
            entry['seen_video_ids'] = current
            kodi.save_json(STATE, entries)
            return None
        previous_ids = set(previous)
        new = [video_id for video_id in current if video_id not in previous_ids]
        if previous != current:
            entry['seen_video_ids'] = current
            kodi.save_json(STATE, entries)
        return new
    return None


def remove_games(keys):
    """Remove saved game playlists identified by (broadcaster login, game name); return the number removed."""
    selected = {(login.casefold(), game) for login, game in keys}
    entries = saved()
    remaining = [entry for entry in entries if (entry['login'].casefold(), entry['game']) not in selected]
    removed = len(entries) - len(remaining)
    if removed:
        kodi.save_json(STATE, remaining)
    return removed


def for_channel(login):
    """The saved game playlists for a broadcaster."""
    return [entry for entry in saved() if entry['login'].casefold() == login.casefold()]


def channels():
    """Broadcasters with saved playlists, in the order they were first added."""
    result = []
    seen = set()
    for entry in saved():
        key = entry['login'].casefold()
        if key not in seen:
            result.append(entry)
            seen.add(key)
    return result
