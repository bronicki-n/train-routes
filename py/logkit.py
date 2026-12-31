"""
logkit — the engine behind train_log.ipynb (Pace railcar trip log).

Files it uses (all in the same folder as the notebook):
  train_log.csv            one row per leg — the source of truth
  links.csv                text -> URL dictionary used to add [URL] tags
  layover_overrides.csv    your manual count / un-count choices for layovers
  short_switches.csv       short switches you decided need no leg of their own
  log_config.json          header, spoiler grouping, leaderboard wording, time zones
  history/                 automatic snapshot of train_log.csv before every save

Conventions inside the origin / dest text:
  (HHMM)      the car's time; "+1" / "+2" = days after the leg's date
  {HHMM}      the train's time when it differs (origin: after the car time,
              dest: before the car time). Durations run car time to car time.
  Anything after the last time is kept as a suffix ("via ...", "with stops at ...").
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date as Date, datetime, timedelta, timezone
from typing import Callable, Dict, Iterable, List, Optional, Tuple

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None

COLUMNS = ['leg_id', 'date', 'service', 'origin', 'dest', 'passengers', 'miles',
           'duration', 'consist', 'footnotes', 'asm_date', 'block', 'via', 'map_via', 'timing', 'hidden', 'l_old',
           'leg_type']
# leg_id is a leg's key: unique, given once, never changed, not shown anywhere (owner, 25 Dec 2026). The number shown (L048) is worked
# out: Log.no. Keys made until then look like the numbers of their day (L047_20250522, B.., S..) but are only keys now; new ones are
# K and six digits. l_old keeps a leg's number from before 7 Dec 2026 (L118): typing it still finds the leg (Log.leg).
LEG_ID_PAT = r'[KLBS]\d+(?:_\d{8})?'
LEG_ID_RE = re.compile(LEG_ID_PAT)
# via: waypoints passed on the way, separated by ';', each 'Place (HHMM)' with an optional +1/+2,
#      e.g.  Sandpoint, ID (1600); West Glacier, MT (1900); St. Paul, MN (1300 +1)
#      'Place as Another name (HHMM)' = a mask: the first is where it really is (map, time zone, matching), the second what is shown
# map_via: hidden steering for the Maps tab only (never in the post): places, 'prefer CN', 'avoid NS',
#      'avoid Harrisburg, PA within 15', 'line: Pittsburgh Line' — separated by ';' (see logmap.STEER_HELP)
# timing: hidden timing points from the Waypoint studio (never in the post): 'Place (HHMM)' passed, or
#      'Place (HHMM-HHMM)' arrived and left, each time with an optional +1/+2, separated by ';', e.g.
#      Sandpoint, ID (1558-1605); West Glacier, MT (1855); St. Paul, MN (1250 +1-1305 +1)
# hidden: '1' = a hidden leg — in Log Studio, the leaderboard and every statistic, but left out of the post's lines
HIDDEN_COLUMNS = ('map_via', 'timing', 'hidden', 'l_old', 'leg_type')   # never shown in the post; editing them keeps accepted warnings
OVERRIDE_COLUMNS = ['from_leg', 'to_leg', 'counts', 'passengers', 'note']
LINK_COLUMNS = ['text', 'url', 'where']
TRIP_NAME_COLUMNS = ['name', 'legs']
ACCEPT_COLUMNS = ['leg', 'message', 'signature', 'accepted_on']          # trip_names.csv: a name and the legs it was given to
SWITCH_COLUMNS = ['from_leg', 'to_leg', 'from_place', 'to_place', 'decision', 'note', 'decided_on']
STATION_COLUMNS = ['code', 'station', 'city', 'state', 'wiki_url', 'tz', 'lat', 'lon', 'log_names']
THREAD_COLUMNS = ['thread_id', 'kind', 'leg_id', 'layover', 'date', 'time', 'location', 'title', 'url', 'participants', 'status', 'notes']
THREAD_STATUSES = ('complete', 'ongoing', 'planned')
ROOM_COLUMNS = ['leg_id', 'car', 'room', 'occupants', 'note']   # rooms.csv: who slept where on an overnight leg
ROOM_SKIP_COLUMNS = ['leg_id', 'reason']   # room_skips.csv: overnight legs where nobody sleeps (no rooms needed)
# run_through.csv (owner, 7 Dec 2026): the owner's word on a leg's power, read by locos.py. run_through 'yes'/'no'
# ('' = the automatic guess); from_leg: the leg the power came from ('' = the likeliest); owner: whose power the leg's
# own locomotive is ('' = by operator; a road code in locos.POWER_OWNERS); a run-through leg takes its head's.
POWER_COLUMNS = ['leg_id', 'run_through', 'from_leg', 'owner', 'note']
_REMOTE_NOTES_RE = re.compile(r'\b(phone(?:\s+call)?|call|video\s+call|facetime|zoom|remote|texting|sms|telecon)\b', re.I)
_REMOTE_LOC_RE = re.compile(r'\b(phone(?:\s+call)?|video\s+call|facetime|zoom|remote)\b', re.I)


def is_remote_thread(t) -> bool:
    """True when a thread is marked as a phone call or remote conversation (notes or location)."""
    notes = (getattr(t, 'notes', '') or '').strip()
    loc = (getattr(t, 'location', '') or '').strip()
    return bool((notes and _REMOTE_NOTES_RE.search(notes)) or (loc and _REMOTE_LOC_RE.search(loc)))


# virtual people with one of these words in their name are never offered to be made real (plus config
# "not_real_name_words"; prefixes great-/grand-/step-/half- and "-in-law" are handled too)
NOT_REAL_NAME_WORDS = {
    'generic', 'press', 'photographer', 'correspondent', 'bodyguard', 'bodyguards', 'guard', 'staffer', 'staff', 'journalist', 'journo', 'reporter', 'aide',
    'nephew', 'niece', 'cousin', 'sister', 'brother', 'sibling', 'twin', 'aunt', 'auntie', 'aunty', 'uncle',
    'mother', 'father', 'mom', 'mum', 'dad', 'parent', 'son', 'daughter', 'child', 'kid', 'baby', 'grandma', 'grandpa',
    'granny', 'grandchild', 'wife', 'husband', 'spouse', 'fiance', 'fiancee', 'relative', 'godson', 'goddaughter',
    'godfather', 'godmother', 'godchild', 'boyfriend', 'girlfriend', 'partner',
    # titles (owner, 25 Dec 2026)
    'director', 'lead', 'spox', 'spokesperson', 'spokesman', 'spokeswoman', 'coordinator', 'liaison', 'advisor', 'adviser', 'manager', 'deputy',
    'assistant', 'secretary', 'counsel', 'legal', 'officer', 'agent', 'strategist', 'consultant', 'organizer', 'scheduler', 'speechwriter', 'pollster',
    'fundraiser', 'treasurer', 'intern', 'volunteer', 'producer', 'cameraman', 'videographer', 'interpreter', 'translator', 'attendant',
    'conductor', 'physician', 'nurse', 'comms', 'advance', 'chief', 'team', 'crew', 'guest', 'donor', 'surrogate', 'moderator',
}
BARN_COLUMNS = ['key', 'status', 'leg_id', 'from_leg', 'to_leg', 'half', 'cars', 'decided_on']   # barn_shuttles.csv
VIRTUAL_COLUMNS = ['leg_id', 'name', 'note', 'part']   # virtual_people.csv: people aboard a leg who are in no post or stat; part: 'from X', 'to Y' (Part)
CARS_GFX_WEB_COLUMNS = ['consist', 'url', 'file']   # cars_gfx_web.csv: consist code (C, FC, LFC...), its web image
#   URL for forum posts, and (for the owner) the local web-ready file to upload. A car name works as a one-car code.
CARS_GFX_DIR = 'Cars GFX'                 # local car pictures, named after the car ('Mill Creek.png')
CONSISTS_GFX_DIR = os.path.join('Cars GFX', '_Consists')   # consist pictures named by code, cars listed right to left
CAR_IMAGE_EXTS = ('.png', '.jpg', '.jpeg', '.gif', '.webp')

US_STATES = {
    'AL', 'AK', 'AZ', 'AR', 'CA', 'CO', 'CT', 'DE', 'DC', 'FL', 'GA', 'HI', 'ID', 'IL', 'IN', 'IA',
    'KS', 'KY', 'LA', 'ME', 'MD', 'MA', 'MI', 'MN', 'MS', 'MO', 'MT', 'NE', 'NV', 'NH', 'NJ', 'NM',
    'NY', 'NC', 'ND', 'OH', 'OK', 'OR', 'PA', 'RI', 'SC', 'SD', 'TN', 'TX', 'UT', 'VT', 'VA', 'WA',
    'WV', 'WI', 'WY', 'ON', 'QC', 'BC', 'AB', 'MB', 'SK', 'NS', 'NB',
}
KNOWN_COUNTRIES = {
    'Russia', 'Ukraine', 'Croatia', 'Germany', 'West Germany', 'Lithuania', 'Spain',
    'France', 'UK', 'United Kingdom', 'Italy', 'Canada', 'Mexico',
}
BOROUGHS = {'brooklyn', 'manhattan', 'staten island', 'queens', 'bronx', 'the bronx'}
KNOWN_AREAS = {
    'Brooklyn', 'Manhattan', 'Staten Island', 'Queens', 'Bronx', 'The Bronx',
    'Ivy City Yard', 'Sunnyside Yard', 'Oak Point Yard', 'Poconos', 'The Poconos',
    'Canary Islands', 'Siberia', 'Long Island', 'West Point',
}
_VENUE_HINTS = (
    'home', 'house', 'townhouse', 'townhome', 'cabin', 'hill', 'station', 'terminal',
    'shops', 'airport', 'barn', 'hotel', 'hospital', 'office', 'club', 'levels',
    'subdivision', 'racetrack', 'steakhouse', 'boat', 'ship', 'yacht', 'cred', 'rec',
    'headquarters', 'hq',
)
NON_STATIONARY_VENUES = {
    'pace home', 'pace house', 'pace townhouse', 'pace townhome', 'pace cabin',
    'dining car', 'lounge', 'hotel', 'hospital', 'office', 'boat', 'yacht',
    'ship', 'club', 'steakhouse', 'racetrack',
}
STATIONARY_VENUES: Dict[str, Tuple[str, str, str]] = {
    'cred': ('Brooklyn', '', 'NY'),
    'arro headquarters': ('Manhattan', '', 'NY'),
    'capitol hill': ('', 'Washington', 'DC'),
    'the barn': ('', 'Washington', 'DC'),
    'penn station': ('Manhattan', '', 'NY'),
    'union station': ('', 'Washington', 'DC'),
    'beech grove shops': ('', 'Indianapolis', 'IN'),
    'logan international airport': ('', 'Boston', 'MA'),
    'jfk airport': ('Queens', '', 'NY'),
    '30th street station': ('', 'Philadelphia', 'PA'),
}


NYC_NAMES = {'new york', 'new york city', 'nyc'}


def normalize_location(text: str) -> str:
    """NYC boroughs are always written without 'New York' (owner, 2 Dec): 'X, Manhattan, New York, NY' ->
    'X, Manhattan, NY'; a borough without a state gets ', NY'. Everything else is left as typed."""
    parts = [p.strip() for p in (text or '').split(',') if p.strip()]
    if not any(p.lower() in BOROUGHS for p in parts):
        return (text or '').strip()
    out = [p for p in parts if p.lower() not in NYC_NAMES]
    if out and out[-1].lower() in BOROUGHS:
        out.append('NY')
    return ', '.join(out)


def location_city(text: str) -> Tuple[str, str, str]:
    """(city, state, borough) behind a location, for the back end: a borough always means New York, NY even though
    the written location leaves 'New York' out. ('', '', '') when there is no city to tell."""
    parts = [p.strip() for p in (text or '').split(',') if p.strip()]
    for p in parts:
        if p.lower() in BOROUGHS:
            return 'New York', 'NY', p
    if len(parts) >= 2 and (parts[-1].upper() in US_STATES or parts[-1] in KNOWN_COUNTRIES):
        return parts[-2], parts[-1], ''
    return '', '', ''


def compose_location(venue: str = '', area: str = '', city: str = '', state: str = '') -> str:
    """Join non-empty structured location parts in order: train car/building, area, city, state.
    With a NYC borough the city ('New York') is never written (it is implied; see location_city)."""
    v, a, c, s = ((p or '').strip() for p in (venue, area, city, state))
    if a.lower() in BOROUGHS and (c.lower() in NYC_NAMES or (v and c and s)):
        c = ''
    out: List[str] = []
    for p in (v, a, c, s):
        if p and p not in out:
            out.append(p)
    return ', '.join(out)


def compose_leg_location(cars: List[str], track: str = '', seg_from: str = '', seg_to: str = '') -> str:
    """Location of a thread during a leg: the car(s), then optionally where on the line:
    'Mill Creek, CSX Huntington Subdivision' (car, track) or
    'Mill Creek, between Huntington, WV and Ashland, KY' (car, segment)."""
    cars = [c.strip() for c in cars if c and c.strip()]
    c = '' if not cars else cars[0] if len(cars) < 2 else ', '.join(cars[:-1]) + ' & ' + cars[-1]
    a, b, t = (seg_from or '').strip(), (seg_to or '').strip(), (track or '').strip()
    place = f'between {a} and {b}' if a and b else t
    return ', '.join(x for x in (c, place) if x)


def parse_leg_location(text: str, car_names: List[str]) -> Dict:
    """compose_leg_location backwards: {'cars', 'mode' ('' | 'track' | 'segment'), 'track', 'seg_from', 'seg_to'}.
    Leading car names (separated by , & ; or 'and') are the cars; the rest is a track or 'between A and B'."""
    rest = (text or '').strip()
    names = sorted((n for n in car_names if n), key=len, reverse=True)
    cars: List[str] = []
    pat = re.compile(r'^\s*(' + '|'.join(re.escape(n) for n in names) + r')(?=\s*(?:[,;&]|\band\b|$))\s*'
                     r'(?:[,;&]|\band\b)?\s*', re.I) if names else None
    while pat is not None:
        m = pat.match(rest)
        if not m:
            break
        hit = next(n for n in names if n.lower() == m.group(1).lower())
        if hit not in cars:
            cars.append(hit)
        rest = rest[m.end():]
    rest = rest.strip().strip(',;').strip()
    out = {'cars': cars, 'mode': '', 'track': '', 'seg_from': '', 'seg_to': ''}
    m = re.match(r'between\s+(.+?,\s*[A-Z]{2})\s+and\s+(.+)$', rest, re.I) or \
        re.match(r'between\s+(.+)\s+and\s+(.+)$', rest, re.I)
    if m:
        out.update(mode='segment', seg_from=m.group(1).strip(), seg_to=m.group(2).strip())
    elif rest:
        out.update(mode='track', track=rest)
    return out


def parse_location_parts(text: str, cars: Optional[List[str]] = None) -> Dict[str, str]:
    """Best-effort split of a comma-separated location into {'venue', 'area', 'city', 'state'}."""
    raw = [p.strip() for p in (text or '').split(',') if p.strip()]
    res = {'venue': '', 'area': '', 'city': '', 'state': ''}
    if not raw:
        return res
    car_set = {c.lower() for c in (cars or ())}
    area_set = {a.lower() for a in KNOWN_AREAS}

    def _is_state_or_country(s: str) -> bool:
        return s.upper() in US_STATES or s in KNOWN_COUNTRIES

    def _is_area(s: str) -> bool:
        sl = s.lower()
        return sl in area_set or 'yard' in sl

    def _is_venue(s: str) -> bool:
        sl = s.lower()
        return sl in car_set or any(h in sl for h in _VENUE_HINTS)

    if len(raw) == 1:
        if _is_venue(raw[0]):
            res['venue'] = raw[0]
        elif _is_area(raw[0]):
            res['area'] = raw[0]
        elif _is_state_or_country(raw[0]):
            res['state'] = raw[0]
        else:
            res['city'] = raw[0]
    elif len(raw) == 2:
        a, b = raw
        if _is_state_or_country(b):
            if _is_area(a):
                res['area'], res['state'] = a, b
            elif _is_venue(a):
                res['venue'], res['state'] = a, b
            else:
                res['city'], res['state'] = a, b
        else:
            if _is_area(a) and not _is_venue(a):
                res['area'], res['city'] = a, b
            else:
                res['venue'], res['city'] = a, b
    elif len(raw) == 3:
        a, b, c = raw
        if _is_state_or_country(c):
            if _is_area(b):
                res['venue'], res['area'], res['state'] = a, b, c
            elif _is_area(a) and not _is_venue(a):
                res['area'], res['city'], res['state'] = a, b, c
            else:
                res['venue'], res['city'], res['state'] = a, b, c
        else:
            res['venue'], res['area'], res['city'] = a, b, c
    else:
        res['venue'], res['area'], res['city'], res['state'] = raw[0], raw[1], raw[2], ', '.join(raw[3:])
    if res['area'].lower() in BOROUGHS and not res['city']:
        res['city'] = 'New York'           # kept in the back end; compose_location leaves it out
    return res

AUTO_LAYOVER_MIN = 1          # minutes
AUTO_LAYOVER_MAX = 6 * 60     # minutes
CANDIDATE_MAX = 48 * 60       # gaps longer than this are never offered as layovers

# ---------------------------------------------------------------- time zones
_STATE_TZ = {}
for _st in 'ND SD NE KS OK TX MN IA MO AR LA WI IL MS AL TN'.split():
    _STATE_TZ[_st] = 'America/Chicago'
for _st in 'CO NM UT WY MT ID'.split():
    _STATE_TZ[_st] = 'America/Denver'
_STATE_TZ['AZ'] = 'America/Phoenix'
for _st in 'CA OR WA NV'.split():
    _STATE_TZ[_st] = 'America/Los_Angeles'
DEFAULT_TZ = 'America/New_York'
_FIXED = {'America/New_York': -5, 'America/Chicago': -6, 'America/Denver': -7,
          'America/Phoenix': -7, 'America/Los_Angeles': -8}


def _tzinfo(name: str):
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return timezone(timedelta(hours=_FIXED.get(name, -5)))


# ---------------------------------------------------------------- small helpers
def parse_duration(text: str) -> Optional[int]:
    """'2 hrs 15 mins' -> 135. Returns None when nothing parseable is present."""
    if not isinstance(text, str) or not text.strip():
        return None
    h = re.search(r'(\d+)\s*(?:hrs?|hours?)\b', text)
    m = re.search(r'(\d+)\s*(?:mins?|minutes?)\b', text)
    if not h and not m:
        return None
    return (int(h.group(1)) if h else 0) * 60 + (int(m.group(1)) if m else 0)


def fmt_duration(minutes: float) -> str:
    total = int(round(minutes))
    h, m = divmod(total, 60)
    parts = []
    if h:
        parts.append(f'{h} hr' if h == 1 else f'{h} hrs')
    if m or not h:
        parts.append(f'{m} min' if m == 1 else f'{m} mins')
    return ' '.join(parts)


def parse_date(text: str) -> Date:
    s = str(text).strip()
    for fmt in ('%m.%d.%y', '%m.%d.%Y', '%Y-%m-%d', '%m/%d/%Y', '%m/%d/%y'):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f'Unreadable date {text!r}')


def leg_date_tag(date_text: str) -> str:
    """'07.07.25' -> '20250707' (the date part of a leg number); '' when it isn't a date."""
    try:
        return parse_date(date_text).strftime('%Y%m%d')
    except Exception:
        return ''


# What sort of train a leg is (owner, 22 Dec 2026): set by hand in the leg editor (train_log's leg_type), else worked
# out from the service name. Locomotives, costs, map colours and new leg numbers go by it.
LEG_TYPES = {'sked': 'Scheduled', 'special': 'Special', 'switch': 'Switch'}


def set_leg_type(value) -> str:
    """The type set by hand, '' for automatic (or anything that isn't a type)."""
    v = str(value or '').strip().lower()
    return v if v in LEG_TYPES else ''


def auto_leg_type(service: str) -> str:
    """The type a service name gives: 'switch' (switching), 'special' (Special, "Pace Express"), else 'sked'."""
    s = str(service or '').lower()
    if re.search(r'\bswitch(?:ing)?\b', s):
        return 'switch'
    return 'special' if re.search(r'\bspecial\b', s) or 'pace express' in s else 'sked'


def leg_kind_of(fields: Dict[str, str], home_cities, city_of) -> str:
    """'B' Barn shuttle, 'S' short switch, 'L' revenue leg, from a leg's fields (see Log.leg_kind)."""
    kind = set_leg_type(fields.get('leg_type'))
    if not (kind == 'switch' if kind else 'switching' in str(fields.get('service', '') or '').lower()):
        return 'L'
    o, d = Place.parse(str(fields.get('origin', '') or '')).name, Place.parse(str(fields.get('dest', '') or '')).name
    homes = {h.lower() for h in home_cities}
    co, cd = city_of(o), city_of(d)
    return 'B' if co == cd and co.lower().replace('d.c.', 'dc') in homes else 'S'


def new_leg_id(kind: str, date_text: str, used, seed: str = '') -> str:
    """A key for a new leg: 'K' and six digits, never changed and never given again (owner, 25 Dec 2026). It says nothing about
    the leg; what is shown is Log.no. seed: the same seed gives the same key (a device's leg, reviewed more than once);
    without one it is random, so the Mac and GitHub never give one key to two legs. kind and date_text no longer matter."""
    used = set(used)
    for i in range(10000):
        n = int(hashlib.sha256(f'{seed}#{i}'.encode('utf-8')).hexdigest(), 16) if seed else secrets.randbelow(900000)
        key = f'K{100000 + n % 900000}'
        if key not in used:
            return key
    raise RuntimeError('No free leg key')


def mirrored_consists(pairs) -> Dict[str, str]:
    """[(code, how much)] -> {code: the way round it is shown}: a consist and its mirror image are one (owner, 25 Dec 2026: ABC and
    CBA are the same, ACB is different), shown the way round that ran more."""
    n: Dict[str, float] = {}
    for code, x in pairs:
        n[code] = n.get(code, 0) + (x or 0)
    return {c: min((c, c[::-1]), key=lambda k: (-n.get(k, 0), k)) for c in n}


def fmt_date(d: Date) -> str:
    return d.strftime('%m.%d.%y')


def fmt_hhmm(t) -> str:
    return f'{t[0]:02d}{t[1]:02d}' if t else ''


def fmt_miles(x) -> str:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return str(x)
    return str(int(f)) if f.is_integer() else f'{f:g}'


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- places
_TOKEN = re.compile(r'([({])\s*(\d{2})(\d{2})\s*(?:\+\s*(\d+))?\s*([)}])')
_MASK = re.compile(r'^(?P<name>.*?\S)\s+as\s+(?P<shown>\S.*)$')


def unmask(text: str) -> str:
    """"O'Hare Transfer, IL as O'Hare Airport" -> "O'Hare Transfer, IL", the real place of a masked waypoint."""
    m = _MASK.match((text or '').strip())
    return m.group('name').rstrip(',') if m else (text or '')


@dataclass
class Place:
    name: str
    time: Optional[Tuple[int, int, int]] = None   # (hour, minute, day offset) – the car's time
    hold: Optional[Tuple[int, int, int]] = None   # {…} train time
    suffix: str = ''                              # text after the times
    shown: str = ''                               # a waypoint's mask: what the post calls it, '' = its own name

    @property
    def label(self) -> str:
        """What the post, the tracker and the maps call it."""
        return self.shown or self.name

    @staticmethod
    def waypoint(text: str) -> 'Place':
        """A Via waypoint, which may wear a mask: "Mannheim, IL as O'Hare Airport (1756)" (or the times before the "as")."""
        p = Place.parse(text)
        m = _MASK.match(p.name)
        if m:
            p.name, p.shown = m.group('name').rstrip(','), m.group('shown').strip()
        elif re.match(r'\s*as\s+\S', p.suffix):
            p.shown, p.suffix = p.suffix.strip()[2:].strip(), ''
        return p

    @staticmethod
    def parse(text: str) -> 'Place':
        text = str(text or '').strip()
        tokens = list(_TOKEN.finditer(text))
        if not tokens:
            # tolerate a bare time like "Washington, DC 0941"
            bare = re.search(r'\s(\d{2})(\d{2})(?:\s*\+\s*(\d+))?\s*$', text)
            if bare:
                return Place(text[:bare.start()].strip().rstrip(','),
                             (int(bare.group(1)), int(bare.group(2)), int(bare.group(3) or 0)))
            return Place(text)
        name = text[:tokens[0].start()].strip().rstrip(',').strip()
        time = hold = None
        for t in tokens:
            val = (int(t.group(2)), int(t.group(3)), int(t.group(4) or 0))
            if t.group(1) == '(' and time is None:
                time = val
            elif t.group(1) == '{' and hold is None:
                hold = val
        suffix = text[tokens[-1].end():].rstrip()
        return Place(name, time, hold, suffix)

    @staticmethod
    def _tok(val, brace: str) -> str:
        h, m, off = val
        o, c = ('(', ')') if brace == '(' else ('{', '}')
        return f'{o}{h:02d}{m:02d}{" +" + str(off) if off else ""}{c}'

    def render(self, role: str) -> str:
        """role='origin' -> 'Name (car) {train}'; role='dest' -> 'Name {train} (car)'. As the log keeps it, mask and all; for the post: public()."""
        out = self.name + (f' as {self.shown}' if self.shown else '')
        car = self._tok(self.time, '(') if self.time else ''
        train = self._tok(self.hold, '{') if self.hold else ''
        seq = [car, train] if role == 'origin' else [train, car]
        for s in seq:
            if s:
                out += ' ' + s
        if self.suffix:
            out += self.suffix if self.suffix[0] in ',;' else ' ' + self.suffix.lstrip()
        return out

    def public(self) -> 'Place':
        """The same as readers see it: under its mask, if it has one."""
        return Place(self.label, self.time, self.hold, self.suffix)

    @property
    def tz(self) -> str:
        return station_tz(self.name)


_TZ_OVERRIDES: Dict[str, str] = {}
_STATIONS: List[Dict[str, str]] = []          # rows of stations.csv
_STATION_CACHE: Dict[str, Optional[Dict[str, str]]] = {}
DEFAULT_STATION = {('philadelphia', 'PA'): 'PHL', ('new york', 'NY'): 'NYP', ('boston', 'MA'): 'BOS',
                   ('richmond', 'VA'): 'RVR', ('washington', 'DC'): 'WAS', ('chicago', 'IL'): 'CHI',
                   ('milwaukee', 'WI'): 'MKE', ('albany', 'NY'): 'ALB', ('newark', 'NJ'): 'NWK', ('oakland', 'CA'): 'OKJ',
                   ('san diego', 'CA'): 'SAN', ('burbank', 'CA'): 'BBK', ('new haven', 'CT'): 'NHV'}
# A city's name never means its airport or fairground station while it has another (owner, 29 Dec 2026: "Newark" was EWR, not Penn)
_ASIDE = re.compile(r'\bairport\b|\bfair\b', re.I)


_ABBREV = [(r'\bst\b', 'saint'), (r'\bft\b', 'fort'), (r'\bmt\b', 'mount'), (r'\bn\b', 'north'),
           (r'\bs\b', 'south'), (r'\be\b', 'east'), (r'\bw\b', 'west')]
_NOISE = r'\b(amtrak|station|stations|union|depot|transportation|transit|intermodal|center|centre|terminal|the)\b'
NAMED_STATIONS = {'penn station': 'NYP', 'new york penn': 'NYP', 'moynihan': 'NYP',
                  '30th street': 'PHL', 'south station': 'BOS', 'staples mill': 'RVR',
                  'newark': 'NWK', 'newark airport': 'EWR', 'newark liberty': 'EWR', 'newark liberty airport': 'EWR',
                  'bwi airport': 'BWI', 'bwi marshall': 'BWI', 'bwi marshall airport': 'BWI'}


def _norm(s: str) -> str:
    s = s.lower().replace('–', ' ').replace('-', ' ').replace('.', '').replace("'", '')
    for pat, rep in _ABBREV:
        s = re.sub(pat, rep, s)
    s = re.sub(_NOISE, ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def _tokens(s: str) -> List[str]:
    return [t[:-1] if len(t) > 3 and t.endswith('s') else t for t in _norm(s).split()]


def match_station(name: str) -> Optional[Dict[str, str]]:
    """'Philadelphia, PA' -> the 30th Street row of stations.csv. None when the place has no Amtrak station,
    or names something more specific than the station (e.g. 'Portlock Yard, Norfolk, VA')."""
    if not name or not _STATIONS:
        return None
    if name in _STATION_CACHE:
        return _STATION_CACHE[name]
    by_code = {r['code']: r for r in _STATIONS}
    found = None
    for r in _STATIONS:                                     # 1. names you listed yourself in stations.csv
        if name in [n.strip() for n in r.get('log_names', '').split('|') if n.strip()]:
            found = r
            break
    parts = [p.strip() for p in name.split(',') if p.strip()]
    state = None
    if parts and re.fullmatch(r'[A-Z]{2}|D\.C\.', parts[-1]):
        state = parts[-1].replace('D.C.', 'DC')
    if found is None:
        first = _tokens(parts[0]) if parts else []
        for key, code in NAMED_STATIONS.items():            # 2. well-known station names
            if first == _tokens(key) and code in by_code and (state is None or by_code[code]['state'] == state):
                found = by_code[code]
                break
    if found is None and state and len(parts) >= 2:          # 3. 'City, ST' or 'Place, City, ST'
        city = parts[-2]
        sub = parts[0] if len(parts) > 2 else ''
        c = _norm(city)
        in_state = [r for r in _STATIONS if r['state'] == state]
        cands = [r for r in in_state
                 if c and (_norm(r['station']) == c or _norm(r['city']) == c or _norm(r['station']).startswith(c + ' '))]
        if sub and _tokens(sub):                              # 'Union Station, …' says nothing extra
            want = set(_tokens(sub))
            cands = [r for r in (cands or in_state) if want and want <= set(_tokens(r['station']))]
            # a yard, shop or ballpark in that city is not the station
        found = _main_station(cands, c, state)
    if found is None and state is None and len(parts) == 1:   # 4. a bare name: 'Cincinnati Union Terminal'
        want = set(_tokens(parts[0]))
        hits = [r for r in _STATIONS if want and (want <= set(_tokens(r['station'])) or
                (r['wiki_url'] and want <= set(_tokens(r['wiki_url'].rsplit('/', 1)[-1].replace('_', ' ')))))]
        found = hits[0] if len(hits) == 1 else None
        if found is None and _norm(parts[0]):                 # 5. a bare city that is in one state only: 'Milwaukee'
            c = _norm(parts[0])
            here = [r for r in _STATIONS if _norm(r['city']) == c]
            if len({r['state'] for r in here}) == 1:
                found = _main_station(here, c, here[0]['state'])
    _STATION_CACHE[name] = found
    return found


def _main_station(cands: List[Dict[str, str]], city: str, state: str) -> Optional[Dict[str, str]]:
    """The one of a city's stations that its name alone means: DEFAULT_STATION's, else the one called just that, else the first
    that isn't the airport's."""
    if len(cands) > 1:
        pref = DEFAULT_STATION.get((city, state))
        cands = ([r for r in cands if r['code'] == pref] or [r for r in cands if _norm(r['station']) == city]
                 or [r for r in cands if not _ASIDE.search(r['station'])] or cands)
    return cands[0] if cands else None


def station_label(r) -> str:
    """How to write a station (its row, or its code) so that it is found again: 'Newark, NJ' for Penn, 'Newark Liberty International Airport, NJ'
    for the airport. Use this, never f'{city}, {state}', which for all but a city's main station is another station."""
    if not isinstance(r, dict):
        r = next((x for x in _STATIONS if x['code'] == r), None) or {'code': str(r)}
    key = '\0' + (r.get('code') or '')
    if key not in _STATION_CACHE:
        city, name, st = (str(r.get(k) or '').strip() for k in ('city', 'station', 'state'))
        ways = [f'{city}, {st}', f'{name}, {st}', f'{name}, {city}, {st}'] if st else []
        _STATION_CACHE[key] = next((w for w in ways if not w.startswith(',') and (match_station(w) or {}).get('code') == r.get('code')), r.get('code') or '')
    return _STATION_CACHE[key]


def station_tz(name: str) -> str:
    raw = (name or '').strip()
    m = re.fullmatch(r'(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)', raw)
    if m and _STATIONS:              # a spot given as "lat, lon": the time zone of the nearest Amtrak station
        lat, lon = float(m.group(1)), float(m.group(2))
        if lon > 0 > lat:
            lat, lon = lon, lat
        best = min((r for r in _STATIONS if r.get('lat') and r.get('tz')),
                   key=lambda r: (float(r['lat']) - lat) ** 2 + ((float(r['lon']) - lon) * 0.7) ** 2, default=None)
        if best:
            return best['tz']
    if re.fullmatch(r'[A-Z]{3}', raw):  # an Amtrak station code
        for r in _STATIONS:
            if r['code'] == raw and r.get('tz'):
                return r['tz']
    st = match_station(name)
    if st and st.get('tz'):
        return st['tz']
    for key, tz in _TZ_OVERRIDES.items():
        if key.lower() in name.lower():
            return tz
    m = re.findall(r',\s*([A-Z]{2})\b', name)
    if m:
        return _STATE_TZ.get(m[-1], DEFAULT_TZ)
    spot = PLACE_SPOTS.get(raw)         # no state written ("O'Hare Transfer"): where the map has it saved
    if spot:
        return station_tz(f'{spot[0]}, {spot[1]}')
    return DEFAULT_TZ


PLACE_SPOTS: Dict[str, Tuple[float, float]] = {}   # saved place -> (lat, lon), from map_data/places.json


def set_place_spots(places):
    """Where the map's saved places are (places.json), for station_tz."""
    global PLACE_SPOTS
    PLACE_SPOTS = {str(n).strip(): (p['lat'], p['lon']) for n, p in (places or {}).items()
                   if isinstance(p, dict) and p.get('lat') is not None and p.get('lon') is not None}


PLACE_ALIASES: Dict[str, str] = {}   # saved place -> the city it counts as (logmap fills it from places.json)


def place_key(name: str) -> str:
    """'Portlock Yard, Norfolk, VA' -> 'norfolk, va' (city-level key)."""
    if name in PLACE_ALIASES:
        name = PLACE_ALIASES[name]
    parts = [p.strip() for p in name.split(',')]
    if len(parts) >= 2 and re.fullmatch(r'[A-Z]{2}|D\.C\.', parts[-1]):
        return f'{parts[-2]}, {parts[-1]}'.lower().replace('d.c.', 'dc')
    return name.lower()


def same_place(a: str, b: str, aliases: Optional[List[List[str]]] = None) -> bool:
    """Is the end of one leg the same place as the start of the next? ('Portlock Yard, Norfolk, VA' ~ 'Norfolk, VA')"""
    if not a or not b:
        return True
    if place_key(a) == place_key(b):
        return True
    sa, sb = match_station(a), match_station(b)
    if sa and sb and sa['code'] == sb['code']:
        return True
    fa, fb = a.split(',')[0].strip().lower(), b.split(',')[0].strip().lower()
    if fa and fb and (fa in b.lower() or fb in a.lower()):
        return True
    for group in aliases or []:
        g = [x.lower() for x in group]
        if any(x in a.lower() for x in g) and any(x in b.lower() for x in g):
            return True
    return False


# ---------------------------------------------------------------- passengers
SURNAME_PARTICLES = {'de', 'del', 'van', 'von', 'la', 'le', 'da', 'di', 'du', 'der'}


def _surname_split(full: str) -> Tuple[str, str]:
    w = full.split()
    if len(w) >= 3 and w[-2].lower() in SURNAME_PARTICLES:
        return ' '.join(w[:-2]), ' '.join(w[-2:])
    return ' '.join(w[:-1]), w[-1]


_PART_RE = re.compile(r'\s*\(\s*(?:from\s+(?P<on>[^()]+?))?\s*(?:\bto\s+(?P<off>[^()]+?))?\s*\)\s*$', re.I)


def split_part(group: str) -> Tuple[str, str, str]:
    """'Pat Sikes (from Kingston, NY)' -> ('Pat Sikes', 'Kingston, NY', ''); '(to Washington, DC)' and '(from X to Y)' too. '' = the leg's own end."""
    m = _PART_RE.search(group or '')
    if not m or not (m.group('on') or m.group('off')):
        return group, '', ''
    return group[:m.start()].strip(), (m.group('on') or '').strip(), (m.group('off') or '').strip()


def part_text(on: str, off: str) -> str:
    """('Kingston, NY', '') -> 'from Kingston, NY'; '' for the whole leg."""
    return ' '.join(x for x in (f'from {on}' if on else '', f'to {off}' if off else '') if x)


def parse_parts(manifest: str, aliases: Optional[Dict[str, str]] = None) -> Dict[str, Tuple[str, str]]:
    """{name: (gets on at, gets off at)} for those in a manifest who don't ride the whole leg (owner, 26 Dec 2026)."""
    out = {}
    for group in str(manifest or '').split(';'):
        g = re.sub(r'\s+et\s+al\.?$', '', group.strip()).strip()
        who, on, off = split_part(g)
        if on or off:
            out.update({p: (on, off) for p in parse_passengers(who, aliases)})
    return out


def parse_passengers(manifest: str, aliases: Optional[Dict[str, str]] = None) -> List[str]:
    """'Judith, George & Gus Pace; Ava Kuczynski' -> ['Judith Pace', 'George Pace', 'Gus Pace', 'Ava Kuczynski']"""
    if not isinstance(manifest, str):
        return []
    s = manifest.strip()
    if not s or s.upper() == 'EMPTY':
        return []
    out: List[str] = []
    for group in [g.strip() for g in s.split(';') if g.strip()]:
        group = re.sub(r'\s+et\s+al\.?$', '', group).strip()
        group = split_part(group)[0]
        group = re.sub(r'\s+and\s+', ' & ', group)
        tokens = [t.strip() for t in re.split(r'[,&]', group) if t.strip()]
        if not tokens:
            continue
        last = tokens[-1].split()
        if len(last) == 1:
            out.extend(tokens)
            continue
        _, surname = _surname_split(tokens[-1])
        for i, tok in enumerate(tokens):
            # a nickname in quotes doesn't make a full name: 'Jeremy "Bearimy"' still needs the surname
            real_words = [w for w in tok.split() if not re.fullmatch(r'["“”\'].*["“”\']', w)]
            out.append(tok if (i == len(tokens) - 1 or len(real_words) > 1) else f'{tok} {surname}')
    out = [re.sub(r'\s+', ' ', p).strip() for p in out]
    if aliases:
        out = [aliases.get(p, p) for p in out]
    return out


# Freight train symbols, written bare after the railroad ("BNSF V-BIRDEN") or after "No." ("CSX No. M642"):
# letters-hyphen-code (V-BIRDEN, Q-CHIHOU1-05, M-KCKLIN), letters+digits (M642, Q123-05, I73, K99), digits+letters
# (22A, 11J). A plain number (No. 47) is a train number, not a symbol; an all-letter word is never taken as one.
TRAIN_SYMBOL = (r'(?:[A-Z]{1,3}-[A-Z0-9]{3,}(?:-\d{1,2})?'
                r'|[A-Z]{1,3}\d{1,4}[A-Z]?(?:-\d{1,2})?'
                r'|\d{1,3}[A-Z]{1,2}(?:-\d{1,2})?)')
_SYMBOL_RE = re.compile(r'(?<![\w-])' + TRAIN_SYMBOL + r'(?![\w-])')


def train_symbols(service: str) -> List[str]:
    """Train symbols in a service: 'BNSF V-BIRDEN' -> ['V-BIRDEN']; 'CSX No. M416 & No. M331' -> ['M416', 'M331'];
    'No. 67 Northeast Regional' -> [] (a number); quoted names are skipped."""
    s = re.sub(r'"[^"]*"|“[^”]*”', ' ', service or '')
    return [m.group(0) for m in _SYMBOL_RE.finditer(s)]


_NICK_RE = re.compile(r'\s*["“”][^"“”]*["“”]')


def strip_nickname(name: str) -> str:
    """'Jeremy "Bearimy" Pace' -> 'Jeremy Pace' (a nickname in quotes is part of the name in the log, but not legal)."""
    return re.sub(r'\s+', ' ', _NICK_RE.sub('', name or '')).strip()


def nickname_of(name: str) -> str:
    m = re.search(r'["“”]([^"“”]*)["“”]', name or '')
    return m.group(1).strip() if m else ''


def parse_birth(text: str) -> Optional[Dict[str, Optional[int]]]:
    """A birth (or death) date as written in the family tree: '1963', 'c. 1963', '1963-07-04', '07/04/1963',
    '07.04.63' (two-digit years: 30 and up = 1900s). {'year', 'month', 'day'} (month/day None for a bare year);
    None when it can't be read."""
    t = str(text or '').strip()
    if not t:
        return None
    m = re.fullmatch(r'(?:c\.?|ca\.?|about|~)?\s*(\d{4})', t, re.I)
    if m:
        return {'year': int(m.group(1)), 'month': None, 'day': None}
    m = re.fullmatch(r'(\d{4})-(\d{1,2})-(\d{1,2})', t)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.fullmatch(r'(\d{1,2})[/.](\d{1,2})[/.](\d{2}|\d{4})', t)
        if not m:
            return None
        mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 1900 if y >= 30 else 2000
    try:
        Date(y, mo, d)
    except ValueError:
        return None
    return {'year': y, 'month': mo, 'day': d}


def age_on(born: Optional[Dict[str, Optional[int]]], on: Date) -> Optional[int]:
    """Age on a day. A full birth date gives the exact age; a bare year gives the age reached that year."""
    if not born:
        return None
    a = on.year - born['year']
    if born.get('month') and born.get('day') and (on.month, on.day) < (born['month'], born['day']):
        a -= 1
    return a if a >= 0 else None


def build_manifest(names: List[str], parts: Optional[Dict[str, Tuple[str, str]]] = None) -> str:
    """['Judith Pace','George Pace','Aidan Sullivan'] -> 'Judith & George Pace; Aidan Sullivan'. This is how a
    manifest is STORED (train_log.csv, threads.csv): plain names, no suffixes. For showing one, use
    Log.show_manifest / Log.ordered_manifest (George Pace IV when he's listed on his own). parts: {name: (on, off)} for
    who rides a part of the leg; they stand by themselves, with it in brackets: 'Pat Sikes (from Kingston, NY)'."""
    if not names:
        return 'EMPTY'
    groups: Dict[Tuple[str, str], List[str]] = {}
    for n in names:
        given, surname = _surname_split(n)
        groups.setdefault((surname, part_text(*(parts or {}).get(n, ('', '')))), []).append(given)
    out = []
    for (surname, part), givens in groups.items():
        who = f'{givens[0]} {surname}'.strip() if len(givens) == 1 else f'{", ".join(g for g in givens[:-1] if g)} & {givens[-1]} {surname}'.strip()
        out.append(who + (f' ({part})' if part else ''))
    return '; '.join(out)


# ---------------------------------------------------------------- legs
@dataclass
class Leg:
    leg_id: str
    date: str
    service: str
    origin: str
    dest: str
    passengers: str
    miles: str
    duration: str
    consist: str = ''
    footnotes: str = ''
    asm_date: str = ''
    block: str = ''            # '' = automatic, 'break' = force blank line before, 'join' = force no blank line
    via: str = ''              # waypoints: 'Place (HHMM); Place (HHMM +1)'
    map_via: str = ''          # hidden map steering (Maps tab only)
    timing: str = ''           # hidden timing points (Waypoint studio only)
    hidden: str = ''           # '1' = left out of the post's lines (still counted everywhere)
    l_old: str = ''            # the leg's number before the renumbering of 7 Dec 2026 (L118)
    leg_type: str = ''         # '' = from the service name, else set by hand: 'sked', 'special', 'switch'

    # derived (filled by Log._derive)
    dep: Optional[datetime] = field(default=None, repr=False)
    arr: Optional[datetime] = field(default=None, repr=False)
    problems: List[str] = field(default_factory=list, repr=False)

    @property
    def o(self) -> Place:
        return Place.parse(self.origin)

    @property
    def d(self) -> Place:
        return Place.parse(self.dest)

    @property
    def people(self) -> List[str]:
        return parse_passengers(self.passengers)

    @property
    def minutes(self) -> int:
        return parse_duration(self.duration) or 0

    @property
    def train_symbols(self) -> List[str]:
        """Freight train symbols on the leg ('BNSF V-BIRDEN' -> ['V-BIRDEN']); Amtrak train numbers are train_numbers."""
        return [] if self.service.strip().startswith('No.') else train_symbols(self.service)

    @property
    def train_numbers(self) -> List[str]:
        if not self.service.strip().startswith('No.'):
            return []
        return re.findall(r'No\.\s*(\d+)\b', self.service)

    @property
    def waypoints(self) -> List[Place]:
        return [Place.waypoint(w) for w in (self.via or '').split(';') if w.strip()]

    @property
    def is_hidden(self) -> bool:
        return str(self.hidden or '').strip().lower() in ('1', 'y', 'yes', 'true', 'hidden')

    @property
    def type_set(self) -> str:
        """The type set by hand ('sked', 'special', 'switch'), '' when it is automatic."""
        return set_leg_type(self.leg_type)

    @property
    def type(self) -> str:
        return self.type_set or auto_leg_type(self.service)

    @property
    def timing_points(self) -> List['TimingPoint']:
        return parse_timing(self.timing)[0]

    @property
    def mph(self) -> Optional[float]:
        """Average speed of the leg (miles over its stated duration)."""
        m = self.minutes
        if not m:
            return None
        try:
            return float(self.miles) / (m / 60)
        except ValueError:
            return None

    def row(self) -> Dict[str, str]:
        return {c: str(getattr(self, c) if getattr(self, c) is not None else '') for c in COLUMNS}

    def label(self) -> str:
        return f'{self.leg_id} · {self.date} · {self.service} · {self.o.name} → {self.d.name}'


# ---------------------------------------------------------------- timing points (Waypoint studio)
_TIMING_ITEM = re.compile(r'^(?P<name>.*?)\s*\(\s*(?P<a>\d{4})(?:\s*\+\s*(?P<ad>\d+))?'
                          r'(?:\s*[-–]\s*(?P<d>\d{4})(?:\s*\+\s*(?P<dd>\d+))?)?\s*\)\s*(?:\{\s*(?P<mi>[\d.]+)?\s*(?P<jn>joined)?\s*\})?\s*$')


@dataclass
class TimingPoint:
    """A point inside a leg: passed at `arr`, or arrived at `arr` and left at `dep`. Times are (hour, minute,
    days after the leg's date), local to the point. Never shown in the post. miles: from the leg's start, on its logged miles.
    joined: two legs were made one here (merging.py), and the stop counts as moving time. Written 'Place (1752-1756) {99 joined}'."""
    name: str
    arr: Optional[Tuple[int, int, int]] = None
    dep: Optional[Tuple[int, int, int]] = None
    miles: Optional[float] = None
    joined: bool = False

    @property
    def tz(self) -> str:
        return station_tz(self.name)

    def render(self) -> str:
        if self.arr is None:
            return self.name
        txt = _timing_tok(self.arr)
        if self.dep is not None and self.dep != self.arr:
            txt += '-' + _timing_tok(self.dep)
        more = ' '.join(x for x in (f'{self.miles:g}' if self.miles is not None else '', 'joined' if self.joined else '') if x)
        return f'{self.name} ({txt})' + (f' {{{more}}}' if more else '')


def _timing_tok(t: Tuple[int, int, int]) -> str:
    return f'{t[0]:02d}{t[1]:02d}' + (f' +{t[2]}' if t[2] else '')


def parse_timing(text: str) -> Tuple[List[TimingPoint], List[str]]:
    """The hidden timing column -> (points in order, problems reading it)."""
    pts: List[TimingPoint] = []
    errors: List[str] = []
    for raw in (text or '').split(';'):
        item = raw.strip()
        if not item:
            continue
        m = _TIMING_ITEM.match(item)
        if not m:
            errors.append(f'"{item}": write it as Place (HHMM), or Place (HHMM-HHMM) for a stop')
            pts.append(TimingPoint(item.split('(')[0].strip()))
            continue
        a = m.group('a')
        arr = (int(a[:2]), int(a[2:]), int(m.group('ad') or 0))
        dep = None
        if m.group('d'):
            d = m.group('d')
            day = int(m.group('dd')) if m.group('dd') else arr[2] + (1 if (int(d[:2]), int(d[2:])) < arr[:2] else 0)
            dep = (int(d[:2]), int(d[2:]), day)
        bad = [t for t in (arr, dep) if t is not None and (t[0] > 23 or t[1] > 59)]
        if bad:
            errors.append(f'"{item}": {_timing_tok(bad[0])} is not a time')
        pts.append(TimingPoint(m.group('name').strip().rstrip(','), arr, dep, float(m.group('mi')) if (m.group('mi') or '').strip('.') else None, bool(m.group('jn'))))
    return pts, errors


def _hm(text: str) -> Optional[Tuple[int, int]]:
    t = (text or '').replace(':', '').strip()
    if len(t) in (3, 4) and t.isdigit() and int(t[:-2]) < 24 and int(t[-2:]) < 60:
        return int(t[:-2]), int(t[-2:])
    return None


def parse_dwell(text: str) -> Optional[int]:
    """'8', '8 mins', '1:05', '1 hr 5 mins' -> minutes; None if empty or unreadable."""
    t = (text or '').strip().lower()
    if not t:
        return None
    if re.fullmatch(r'\d+', t):
        return int(t)
    m = re.fullmatch(r'(\d+):(\d{2})', t)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    return parse_duration(t)


def studio_entry(name: str, arr: str, dep: str, dwell: str = '') -> Tuple[str, Optional[Tuple[int, int]],
                                                                         Optional[Tuple[int, int]], Optional[int]]:
    """A Waypoint studio row -> (name, arrive (h, m), leave (h, m), dwell minutes). A dwell fills in the missing
    one of arrive / leave; with both times typed, the times win."""
    a, d, w = _hm(arr), _hm(dep), parse_dwell(dwell)
    if w is not None and w > 0:
        if a is not None and d is None:
            t = a[0] * 60 + a[1] + w
            d = ((t // 60) % 24, t % 60)
        elif d is not None and a is None:
            t = d[0] * 60 + d[1] - w
            a = ((t // 60) % 24, t % 60)
    return name, a, d, w


def render_timing(points: List[TimingPoint]) -> str:
    return '; '.join(p.render() for p in points if p.name)


def leg_times(leg: Leg, use_hold_origin=False, use_hold_dest=False) -> Tuple[datetime, datetime]:
    base = parse_date(leg.date)
    o, d = leg.o, leg.d
    ot = (o.hold if use_hold_origin and o.hold else o.time)
    dt_ = (d.hold if use_hold_dest and d.hold else d.time)
    if ot is None:
        raise ValueError(f'no departure time in "{leg.origin}"')
    dep = datetime(base.year, base.month, base.day, ot[0], ot[1], tzinfo=_tzinfo(o.tz)) + timedelta(days=ot[2])
    if dt_ is None:
        mins = leg.minutes
        return dep, dep + timedelta(minutes=mins)
    arr = datetime(base.year, base.month, base.day, dt_[0], dt_[1], tzinfo=_tzinfo(d.tz)) + timedelta(days=dt_[2])
    if dt_[2] == 0 and arr < dep:
        arr += timedelta(days=1)
    return dep, arr


def elapsed_minutes(leg: Leg, **kw) -> int:
    dep, arr = leg_times(leg, **kw)
    return int(round((arr - dep).total_seconds() / 60))


# ---------------------------------------------------------------- times from a speed (owner, 30 Dec 2026: "I wire a dep and a speed and
# the leg editor, sandbox, or navigator wires me the pursuant duration. Models red ball and slow order ops")
# Average mph from start to finish, not a top speed. In the log the hot freights and specials mostly run 60 to 71, the slowest 24 to 31.
SPEED_PRESETS = {'Red ball': 65, 'Slow order': 25}          # config "speed_presets" replaces them
SPEED_DAYS = 5                                              # the latest day (+5) a leg form can say it arrives


def parse_speed(text: str, presets: Optional[Dict[str, float]] = None) -> Optional[float]:
    """'45', '45 mph', 'red ball' -> average mph; None when it says none."""
    t = ' '.join(str(text or '').lower().split())
    for name, mph in (SPEED_PRESETS if presets is None else presets).items():
        if t == ' '.join(name.lower().split()):
            return _num(mph) or None
    m = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(?:mph)?', t)
    v = float(m.group(1)) if m else 0.0
    return v if 1 <= v <= 250 else None


def run_at_speed(date: str, dep: Tuple[int, int, int], miles, mph: float, tz_from: str, tz_to: str) -> Dict:
    """A train that leaves at dep (hour, minute, day) and averages mph over the miles: {'minutes', 'arr': (hour, minute, day)}, the arrival by
    the clock where it arrives. A clock change on the way is allowed for."""
    base = parse_date(date)
    minutes = int(round(_num(str(miles).replace(',', '')) / mph * 60))
    out = datetime(base.year, base.month, base.day, dep[0], dep[1], tzinfo=_tzinfo(tz_from)) + timedelta(days=dep[2])
    at = (out.astimezone(timezone.utc) + timedelta(minutes=minutes)).astimezone(_tzinfo(tz_to))
    return {'minutes': minutes, 'arr': (at.hour, at.minute, (at.date() - base).days)}


# ---------------------------------------------------------------- layovers
@dataclass
class Layover:
    from_leg: str
    to_leg: str
    location: str
    arr: datetime
    dep: datetime
    continuing: List[str]
    override: Optional[int] = None          # None = automatic
    override_passengers: Optional[List[str]] = None
    note: str = ''

    @property
    def minutes(self) -> int:
        return int(round((self.dep - self.arr).total_seconds() / 60))

    @property
    def auto(self) -> bool:
        return AUTO_LAYOVER_MIN <= self.minutes <= AUTO_LAYOVER_MAX

    @property
    def counts(self) -> bool:
        return self.auto if self.override is None else bool(self.override)

    @property
    def credited(self) -> List[str]:
        if not self.counts:
            return []
        if self.override_passengers:
            return [p for p in self.override_passengers if p in self.continuing]
        return list(self.continuing)

    def describe(self) -> str:
        return (f'{self.arr.strftime("%m.%d %H%M")} → {self.dep.strftime("%m.%d %H%M")} at {self.location} '
                f'({fmt_duration(self.minutes)}) · {len(self.continuing)} aboard')


@dataclass
class Part:
    """What somebody rides of a leg they get on or off on the way (Log.part). on, off: the places, '' for the leg's own ends. dep, arr:
    when; m0, m1: miles from the leg's start. problem: the place isn't one of the leg's stops, and it is counted from end to end."""
    on: str
    off: str
    dep: Optional[datetime]
    arr: Optional[datetime]
    m0: float
    m1: float
    problem: str = ''

    @property
    def miles(self) -> float:
        return max(0.0, self.m1 - self.m0)

    @property
    def text(self) -> str:
        return part_text(self.on, self.off)


# ---------------------------------------------------------------- threads
@dataclass
class Thread:
    thread_id: str
    kind: str = 'leg'          # 'leg' (during a leg) or 'between' (between legs)
    leg_id: str = ''           # leg_id when kind == 'leg'
    layover: str = ''          # optional 'from_leg->to_leg' counted layover when kind == 'between'
    date: str = ''             # MM.DD.YY (accepts MM.DD.YYYY on input)
    time: str = ''             # optional HHMM for chronological ordering
    location: str = ''         # optional place (useful for 'between' threads)
    title: str = ''
    url: str = ''
    participants: str = ''     # passenger-style manifest (parsed with parse_passengers)
    status: str = ''           # '', 'complete', 'ongoing', 'planned'
    notes: str = ''

    def row(self) -> Dict[str, str]:
        return {c: str(getattr(self, c, '') or '').strip() for c in THREAD_COLUMNS}


# ---------------------------------------------------------------- rooms (overnight room assignments)
# Each car's rooms, in order along the car: [kind, rooms, capacity, pets]. Rooms are a list ('A-D', '6-13', 'A, C').
# Capacity is people. pets (room_pets in config: Gus, a dog) says what a pet does there: 'extra' = rides along on
# top of the capacity, 'counts' = takes a place like a person, 'no' = not allowed. log_config.json "car_rooms" can
# replace a car's list, keyed by car code or name, in the same shape.
# The 1980s-era heir of each car's home railroad, as a group of 1950 railroads (fallen flags, map_data/fallen_flags.csv
# codes). An approximation: every piece of track that was one of these around 1950 counts as the heir's. Config
# "railroad_heirs" replaces this table (same shape); a car's heir is car_railroads[car]["heir"], else the heir whose
# flags include the car's home railroad. "skip_owned_today_by": leave out track these railroads own today (e.g. AMTK).
DEFAULT_RAILROAD_HEIRS = {
    'SOO': {'name': 'Soo Line', 'note': 'bought the Milwaukee Road in 1985',
            'flags': ['SOO', 'MILW', 'WC', 'DSS&A']},
    'CHESSIE': {'name': 'Chessie System', 'note': 'B&O, C&O and Western Maryland, 1973-1987',
                'flags': ['B&O', 'C&O', 'WM', 'PM', 'B&OCT']},
    'BN': {'name': 'Burlington Northern', 'note': 'GN, NP, CB&Q and SP&S from 1970, the Frisco from 1980',
           'flags': ['GN', 'NP', 'CB&Q', 'SP&S', 'SLSF', 'C&S', 'FW&D']},
    'CR': {'name': 'Conrail', 'note': 'Penn Central (PRR, NYC, New Haven) and the other bankrupt northeastern roads, 1976',
           'flags': ['PRR', 'NYC', 'NH', 'ERIE', 'DL&W', 'EL', 'RDG', 'CNJ', 'LV', 'L&HR', 'PRSL', 'L&NE']},
}

# The modern Class 1 successor of each car's home railroad: miles on track it OWNS today (NARN owner marks), wherever
# that track came from. Config "modern_successors" replaces this table (same shape); a car's successor is
# car_railroads[car]["modern"], else the first one whose "from" list has the car's home railroad. (Amtrak isn't a
# Class 1, but it is the New Haven's successor here: it owns the New Haven - Boston main line. Owner, 4 Dec 2026.)
DEFAULT_MODERN_SUCCESSORS = {
    'AMTK': {'name': 'Amtrak', 'marks': ['AMTK'], 'from': ['NH']},
    'BNSF': {'name': 'BNSF', 'marks': ['BNSF'],
             'from': ['GN', 'NP', 'CB&Q', 'SP&S', 'SLSF', 'ATSF', 'C&S', 'FW&D']},
    'CSX': {'name': 'CSX', 'marks': ['CSXT'],
            'from': ['B&O', 'C&O', 'WM', 'PM', 'ACL', 'SAL', 'L&N', 'RF&P', 'CRR']},
    'CPKC': {'name': 'CPKC', 'marks': ['CPKC', 'CPRS', 'SOO', 'KCS', 'DME', 'ICE'],
             'from': ['MILW', 'SOO', 'CP', 'KCS']},
}

# Extra "miles on track X owns today" lines shown for EVERY car (Cars tab card, Fleet dossier): [label, [NARN owner
# marks]]. Config "car_owned_lines" replaces the list. Owner, 4 Dec 2026: Amtrak-owned miles for all cars.
DEFAULT_CAR_OWNED_LINES = [['Amtrak-owned', ['AMTK']]]

DEFAULT_CAR_ROOMS = {
    'C': [['Drawing room', 'A', 2, 'extra'], ['Double bedroom', 'B-E', 2, 'extra'], ['Drawing room', 'F', 2, 'extra'],
          ['Double roomette', '1-3', 2, 'counts']],                       # from 04.18.25: see DEFAULT_CAR_LAYOUTS
    'F': [['Double bedroom', 'A-E', 2, 'extra'], ['Drawing room', 'F', 2, 'extra']],
    'L': [['Duplex roomette', '1-8', 1, 'no'],
          ['Conference room (emergency quad)', 'C', 4, 'counts', 'emergency']],    # only by hand: never suggested
    'R': [['Double roomette', '1-5', 2, 'counts'], ['Single roomette', '6-13', 1, 'extra'],
          ['Bedroom', 'A-D', 2, 'extra']],
}
# A car whose rooms changed (owner, 23 Dec 2026): its layouts by the date each one starts (MM.DD.YY, '' = from the
# beginning), each with its own rooms (as above) and floor plan (a floorplans.json key). A leg uses the layout of its
# date. 'letters': a layout whose letters mean other rooms than the later layouts'; its rooms count apart, as "old A",
# in usual rooms and statistics, and aren't copied to legs with other letters. log_config.json "car_layouts" can replace
# a car's list (same shape); a car without layouts has one, its "car_rooms".
DEFAULT_CAR_LAYOUTS = {
    'C': [{'from': '', 'name': 'as bought', 'plan': 'C-old', 'letters': 'old',
           'rooms': [['Double bedroom', 'A-D', 2, 'extra']]},              # its drawing room had no beds
          {'from': '04.18.25', 'name': 'with two drawing rooms', 'plan': 'C', 'rooms': DEFAULT_CAR_ROOMS['C']},
          {'from': '07.03.25', 'name': 'with the gym', 'plan': 'C-jul',    # O = the office, slept in like a duplex roomette
           'rooms': [['Drawing room', 'A', 2, 'extra'], ['Double bedroom', 'B-E', 2, 'extra'],
                     ['Double roomette', '1-2', 2, 'counts'], ['Office (duplex roomette)', 'O', 1, 'no']]}],
}
ROOM_PET_RULES = ('extra', 'counts', 'no')

# How the beds lie (owner, 24 Dec 2026): bedrooms with beds lengthwise (along the car) or widthwise (across it), and
# duplex roomettes that are uppers or lowers. {car, or 'C old' for a layout with letters of its own: {berth: rooms}}.
# Drawing rooms, the other roomettes, the office and the conference room have none. log_config.json "room_berths" can
# replace a car's entry (same shape). The owner's list is of today's letters; 'C old' was read off its floor plan.
DEFAULT_ROOM_BERTHS = {
    'C': {'lengthwise': 'B, E', 'widthwise': 'C, D'},
    'C old': {'lengthwise': 'B, C', 'widthwise': 'A, D'},
    'F': {'lengthwise': 'A, D', 'widthwise': 'B, C, E'},
    'R': {'lengthwise': 'B, D', 'widthwise': 'A, C'},
    'L': {'upper': '3, 4, 7, 8', 'lower': '1, 2, 5, 6'},
}
BERTH_KINDS = {'lengthwise': 'bed', 'widthwise': 'bed', 'upper': 'duplex', 'lower': 'duplex'}


def expand_rooms(spec: str) -> List[str]:
    """'B-G' -> ['B', 'C', ..., 'G']; '6-13' -> ['6', ..., '13']; 'A, C, 3' -> ['A', 'C', '3']."""
    out: List[str] = []
    for part in str(spec or '').split(','):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r'(\d+)\s*[-\u2013]\s*(\d+)', part)
        if m:
            out.extend(str(i) for i in range(int(m.group(1)), int(m.group(2)) + 1))
            continue
        m = re.fullmatch(r'([A-Za-z])\s*[-\u2013]\s*([A-Za-z])', part)
        if m:
            out.extend(chr(c) for c in range(ord(m.group(1).upper()), ord(m.group(2).upper()) + 1))
            continue
        out.append(part)
    return out


@dataclass
class RoomAssignment:
    leg_id: str
    car: str                   # car code (C, F, L, R)
    room: str                  # room name within the car ('A', '7')
    occupants: str = ''        # full names separated by '; '
    note: str = ''

    @property
    def people(self) -> List[str]:
        return [p.strip() for p in (self.occupants or '').split(';') if p.strip()]

    @property
    def off_limits(self) -> Optional[str]:
        """Why nobody may have this room on this leg ('' = off-limits, no reason given); None when it's an ordinary room."""
        m = OFF_LIMITS_RE.match(self.note or '')
        return m.group(1).strip() if m else None

    def row(self) -> Dict[str, str]:
        return {c: str(getattr(self, c, '') or '').strip() for c in ROOM_COLUMNS}


# Off-limits rooms (owner, 24 Dec 2026): a room used for food, freight... on a leg. Kept in rooms.csv's note, so it
# travels with everything that already carries rooms: 'Off-limits' or 'Off-limits: food storage'.
OFF_LIMITS_RE = re.compile(r'^\s*off[- ]limits\b[\s:]*(.*)$', re.I | re.S)


def off_limits_note(reason: str = '') -> str:
    reason = re.sub(r'\s+', ' ', str(reason or '')).strip()
    return f'Off-limits: {reason}' if reason else 'Off-limits'


# Awake designations (owner, 26 Dec 2026): a virtual person aboard an overnight leg who stays awake and needs no room.
# Kept in virtual_people.csv's note column as 'awake' (case-insensitive ';'-separated token), so it travels with sync,
# merges, splits and virtual renames without changing any CSV schema.
def share_text(x: float) -> str:
    """0.996 -> '99%', 0.004 -> '<1%': 100% only when it is all of it."""
    return '100%' if x >= 0.9995 else '<1%' if 0 < x < 0.01 else f'{min(99, round(100 * x))}%'


def is_awake_note(note: str) -> bool:
    return any(t.strip().lower() == 'awake' for t in str(note or '').split(';') if t.strip())


def set_awake_note(note: str, on: bool) -> str:
    bits = [t.strip() for t in str(note or '').split(';') if t.strip() and t.strip().lower() != 'awake']
    if on:
        bits.insert(0, 'awake')
    return '; '.join(bits)


# ---------------------------------------------------------------- the log
DEFAULT_CONFIG = {
    'header': '[align=center][color=#daa520][b][SIZE=19]TRIP LOG of Pace-owned railcars[/SIZE][/b][/color][/align]',
    'tracker_header': '[align=center][color=#daa520][b][SIZE=19]{month}[/SIZE][/b][/color][/align]',
    'host_participants': ['Judith Pace', 'George Pace', 'Gus Pace'],
    'tracker_host_color': '#daa520',
    'tracker_guest_color': '#5b9bd5',
    'tracker_location_color': '#5b9bd5',   # places in the tracker (routes, thread locations); blue since 2 Dec
    'tracker_route_color': '#5b9bd5',     # leg routes in the tracker (blue; green is only car names and consist tags)
    'tracker_train_name_color': '#daa520',   # train names in tracker leg lines (Empire Builder, "Pace Special")
    'tracker_format': 'dohtml',           # tracker posts as HTML in [dohtml] (no JCink picture cap), or 'bbcode'
    'tracker_title_color': '#4169e1',     # thread titles in the tracker (royal blue)
    'tracker_car_color': '#66bb6a',        # car names in thread locations and consist tags: the only green
    'tracker_service_color': '#5b9bd5',
    'tracker_date_color': '#daa520',
    'tracker_periods': [
        {'key': '1963-2023', 'label': '1963–2023', 'start': '1963-01-01', 'end': '2023-12-31'},
        {'key': '2024', 'label': '2024', 'start': '2024-01-01', 'end': '2024-12-31'},
        {'key': '2025-Q1', 'label': 'January–March 2025', 'start': '2025-01-01', 'end': '2025-03-31'},
    ],
    'spoiler_groups': [{'label': 'March and April 2025', 'months': ['2025-03', '2025-04']}],
    'leaderboard_intro': "This data results in a leaderboard, as some people have been on the Paces' railcars more than others.",
    'link_mode': 'first',
    'italic_holds': False,
    'sort_passengers': True,
    'via_word': 'Via',                # word that starts the waypoint list in the post
    'post_limit_bytes': 65000,        # JCink's per-post limit (set this to your board's); split above it
    'tracker_combine_hours': 8,       # the slimmest tracker: legs further apart than this never share a line
    'post_warn_fraction': 0.85,       # warn when the post passes this share of the limit
    'quick_cities': ['Philadelphia, PA', 'Washington, DC', 'New York, NY'],   # quick fills: runs among these          # post: same surname together, then by leaderboard place
    'cars': {'C': 'Mill Creek', 'F': 'Marshalls Falls', 'L': 'Chambers Lake', 'R': 'Clarion River'},
    # tracker posts: one car picture per thread, the first of these the thread involves (names or codes)
    'car_image_priority': ['Mill Creek', 'Marshalls Falls', 'Chambers Lake', 'Clarion River'],
    'car_img_bbcode': '[img]{url}[/img]',  # how a car picture goes in a tracker line ({url}, {car})
    'consist_images_in_trip_log': True,   # Trip Log leg lines get the consist picture too (tracker legs always do)
    'reorder_headroom': 5,            # reordered consists get a picture only with this many pictures to spare
    'max_images_per_post': 20,        # JCink's image cap per post (owner confirmed 20; 0 = don't check)
    'car_img_height_px': 24,          # about 2x forum text height; the size of the copies in Cars GFX/_Consists/web
    'default_consist': 'C',           # legs with no consist recorded were Mill Creek alone
    'room_pets': ['Gus Pace'],        # rooms: these ride along without taking a place (Gus is a dog)
    'room_night_start': '2000',       # rooms: a leg whose car time overlaps this window gets room assignments
    'room_night_end': '0800',
    'home_cities': ['Philadelphia, PA', 'Washington, DC'],   # a trip runs from one of these back to one of these
    'long_layover_minutes': 60,       # counted layovers at least this long are listed as 'long'
    'min_place_visits': 2,            # a place shows on leaderboards only with this many arrivals, or this many departures
    'operator_aliases': {},           # e.g. {"Cumberland & Knox Railroad": "Cumberland & Knox"}
    'amtrak_station_links': 'every',  # Amtrak legs link both stations: 'every' time, 'first' time only, or 'off'            # True writes {train times} as [i]{0337 +1}[/i]             # 'first' = link each name the first time it appears in the whole log; 'every' = every time
    'name_aliases': {'Ava Kuczysnki': 'Ava Kuczynski'},
    'same_place': [['Penn Station', 'New York, NY']],   # names that mean the same place
    'station_tz': {'Bulls Gap': 'America/New_York', 'Knoxville': 'America/New_York',
                   'Chattanooga': 'America/New_York', 'Fulton, KY': 'America/Chicago',
                   'El Paso': 'America/Denver'},
}


# The slimmer tracker (owner, 22 Dec 2026), for a post over the limit: each step does the ones before it too.
TRACKER_DIET = [
    'everything',
    'no repeat links to a station or other place already linked above',
    'no links to places the tracker posts of earlier months link',
    'no links to places at all',
    'legs in a row with the same consist, people and operator, at most 8 hours apart, on one line',
]


class _DietLinks(set):
    """What a tracker post has linked so far, with how slim it is to be and the places earlier posts link (Log._link)."""
    def __init__(self, diet: int = 0, earlier=()):
        super().__init__()
        self.diet, self.earlier = diet, earlier


class Log:
    def __init__(self, folder: str = '.'):
        self.folder = os.path.abspath(folder)
        self._listeners: List[Callable[[], None]] = []
        self.extra_checks: List = []      # objects with .issues() and .version (e.g. the map's mileage check)
        self.reload()

    # -------- paths
    def path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    # -------- io
    def reload(self):
        cfg = dict(DEFAULT_CONFIG)
        if os.path.exists(self.path('log_config.json')):
            with open(self.path('log_config.json'), encoding='utf-8') as f:
                cfg.update(json.load(f))
        self.config = cfg
        _TZ_OVERRIDES.clear()
        _TZ_OVERRIDES.update(cfg.get('station_tz', {}))
        try:                              # before any leg's times are worked out
            with open(self.path('map_data/places.json'), encoding='utf-8') as f:
                set_place_spots(json.load(f))
        except (OSError, ValueError, AttributeError):
            set_place_spots({})
        self.aliases = dict(cfg.get('name_aliases', {}))
        for _n, _info in (cfg.get('people') or {}).items():      # "George Pace IV" typed in = George Pace
            _suf = str((_info or {}).get('suffix') or '').strip()
            if _suf:
                self.aliases.setdefault(f'{_n} {_suf}', _n)
            if (_info or {}).get('legal'):
                self.aliases.setdefault(str(_info['legal']).strip(), _n)

        self.legs: List[Leg] = []
        if os.path.exists(self.path('train_log.csv')):
            with open(self.path('train_log.csv'), newline='', encoding='utf-8') as f:
                for r in csv.DictReader(f):
                    self.legs.append(Leg(**{c: (r.get(c) or '').strip() for c in COLUMNS}))
        self._stamp = self._disk_stamp()
        self.links = _read_csv(self.path('links.csv'), LINK_COLUMNS)
        _STATIONS.clear()
        _STATIONS.extend(_read_csv(self.path('stations.csv'), STATION_COLUMNS))
        _STATION_CACHE.clear()
        self.schedule: Dict[Tuple[str, str], List[Tuple[int, int]]] = {}
        self.calls = set()                       # (train, station code): where each train stops
        sched_path = self.path('amtrak_schedule.csv')
        if os.path.exists(sched_path):
            with open(sched_path, newline='', encoding='utf-8') as f:
                for r in csv.DictReader(f):
                    self.calls.add((r['train'], r['code']))
                    if r['event'] == 'dep':
                        t = r['local_time']
                        self.schedule.setdefault((r['train'], r['code']), []).append(
                            (int(t[:2]) * 60 + int(t[2:]), int(r['day'])))
        self.overrides = _read_csv(self.path('layover_overrides.csv'), OVERRIDE_COLUMNS)
        self.trip_names = _read_csv(self.path('trip_names.csv'), TRIP_NAME_COLUMNS)
        self.accepted = _read_csv(self.path('accepted_warnings.csv'), ACCEPT_COLUMNS)
        self.switch_decisions = _read_csv(self.path('short_switches.csv'), SWITCH_COLUMNS)
        self.barn_rows = [r for r in _read_csv(self.path('barn_shuttles.csv'), BARN_COLUMNS) if r['key']]
        self.threads: List[Thread] = [
            Thread(**{c: (r.get(c) or '').strip() for c in THREAD_COLUMNS})
            for r in _read_csv(self.path('threads.csv'), THREAD_COLUMNS)
        ]
        self.car_gfx_web = self._read_car_gfx_web()
        self.rooms: List[RoomAssignment] = [
            RoomAssignment(**{c: (r.get(c) or '').strip() for c in ROOM_COLUMNS})
            for r in _read_csv(self.path('rooms.csv'), ROOM_COLUMNS)
        ]
        self.virtual = [r for r in _read_csv(self.path('virtual_people.csv'), VIRTUAL_COLUMNS)
                        if r['leg_id'] and r['name']]
        self.room_skips = [r for r in _read_csv(self.path('room_skips.csv'), ROOM_SKIP_COLUMNS) if r['leg_id']]
        self.power_rows = [r for r in _read_csv(self.path('run_through.csv'), POWER_COLUMNS) if r['leg_id']]
        self._derive()

    def save_config(self, notify: bool = True):
        """Write custom/changed settings from self.config to log_config.json atomically."""
        path = self.path('log_config.json')
        disk = {}
        if os.path.exists(path):
            try:
                with open(path, encoding='utf-8') as f:
                    disk = json.load(f)
            except (OSError, ValueError):
                disk = {}
        out = {}
        for k, v in self.config.items():
            if k in disk or k not in DEFAULT_CONFIG or v != DEFAULT_CONFIG.get(k):
                out[k] = v
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(out, f, indent=2, ensure_ascii=False)
            f.write('\n')
        os.replace(tmp, path)
        self._stamp = self._disk_stamp()
        self._version = getattr(self, '_version', 0) + 1
        if notify:
            self._notify()

    def _disk_stamp(self):
        out = []
        for n in ('train_log.csv', 'layover_overrides.csv', 'links.csv', 'log_config.json', 'stations.csv',
                  'trip_names.csv', 'accepted_warnings.csv', 'short_switches.csv', 'threads.csv',
                  'cars_gfx_web.csv', 'rooms.csv', 'virtual_people.csv', 'barn_shuttles.csv', 'room_skips.csv',
                  'run_through.csv'):
            try:
                out.append(os.path.getmtime(self.path(n)))
            except OSError:
                out.append(None)
        return tuple(out)

    def changed_on_disk(self) -> bool:
        """True when another program (the notebook, Log Studio, a text editor) saved one of the files."""
        return self._disk_stamp() != self._stamp

    def refresh_if_changed(self) -> bool:
        if self.changed_on_disk():
            self.reload()
            self._notify()
            return True
        return False

    def on_change(self, fn: Callable[[], None]):
        self._listeners.append(fn)

    def _notify(self):
        for fn in list(self._listeners):
            try:
                fn()
            except Exception as e:  # never let a panel break saving
                print('refresh error:', e, file=sys.stderr)

    def save(self, message: str = '', keep: bool = True):
        """Write the log. keep: put the log as it was in history first ("Undo last save" goes back to it)."""
        os.makedirs(self.path('history'), exist_ok=True)
        if keep and os.path.exists(self.path('train_log.csv')):
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            shutil.copy2(self.path('train_log.csv'), self.path(f'history/train_log-{stamp}.csv'))
            self.prune_history()
        self._derive()                       # work out times first so new legs sort into place
        _write_csv(self.path('train_log.csv'), COLUMNS, [l.row() for l in self.legs])
        self._stamp = self._disk_stamp()
        self._derive()
        self._notify()

    HISTORY_RECENT_DAYS = 2        # today and yesterday: every copy kept
    HISTORY_EARLIER_DAYS = 5       # then the 5 most recent earlier days that had any saves, every copy kept

    def prune_history(self, today: Optional['Date'] = None) -> List[str]:
        """Delete history copies the keep rule no longer covers (run on save, never at start-up). Keeps every copy from
        today and yesterday, and every copy from the 5 most recent earlier days that have any; returns what it removed."""
        from datetime import date as _date, timedelta as _td
        hist = self.path('history')
        if not os.path.isdir(hist):
            return []
        today = today or _date.today()
        by_day: Dict[str, List[str]] = {}
        for f in os.listdir(hist):
            m = re.fullmatch(r'train_log-(\d{8})-\d{6}-\d+\.csv', f)
            if m:
                by_day.setdefault(m.group(1), []).append(f)
        recent = {(today - _td(days=i)).strftime('%Y%m%d') for i in range(self.HISTORY_RECENT_DAYS)}
        cutoff = min(recent)
        earlier = sorted((d for d in by_day if d < cutoff), reverse=True)[:self.HISTORY_EARLIER_DAYS]
        keep = recent | set(earlier) | {d for d in by_day if d > max(recent)}     # a clock set back: keep
        gone = []
        for d, files in by_day.items():
            if d in keep:
                continue
            for f in files:
                try:
                    os.remove(os.path.join(hist, f))
                    gone.append(f)
                except OSError:
                    pass
        return sorted(gone)

    def save_overrides(self):
        _write_csv(self.path('layover_overrides.csv'), OVERRIDE_COLUMNS, self.overrides)
        self._stamp = self._disk_stamp()
        self._notify()

    UNDO_ONLY_LOG = ('rooms.csv', 'virtual_people.csv', 'room_skips.csv', 'threads.csv', 'trip_names.csv', 'leg_functions.csv', 'fares.csv',
                     'fare_payers.csv', 'family_tree.json', 'log_config.json')           # saves that "Undo last save" does not take back

    def _snapshots(self) -> List[str]:
        """The copies "Undo last save" goes back to, oldest first. Not the "train_log-sync-…" ones, made before a sync: by name they sort after
        every save, and undoing used to jump back days to them (25 Dec 2026). Nor any from before legs were last made one or taken apart (merging.py wrote
        their time in "undo_from.txt"): they are of the log alone, and rooms, threads and settings have moved on to the new legs."""
        hist, since = self.path('history'), ''
        try:
            with open(os.path.join(hist, 'undo_from.txt'), encoding='utf-8') as fh:
                since = fh.read().strip()
        except OSError:
            pass
        return sorted(f for f in os.listdir(hist) if re.fullmatch(r'train_log-\d{8}-\d{6}-\d+\.csv', f) and f[10:-4] > since) if os.path.isdir(hist) else []

    def undo_info(self) -> Optional[Dict[str, object]]:
        """What undo() would take back: {'kind': 'rename' | 'log', 'text', 'when': of the save it takes back, 'legs': [leg numbers it changes],
        'later': files of other kinds saved since}; None when there is nothing."""
        r = getattr(self, '_renamed', None)
        if r and r['stamp'] == self._disk_stamp():
            if r.get('text'):                              # legs made one or taken apart (merging.py)
                return {'kind': 'rename', 'text': r['text'], 'when': r['when'], 'legs': [], 'later': []}
            return {'kind': 'rename', 'text': f'Take back the rename of "{r["old"]}" to "{r["new"]}"', 'when': r['when'], 'legs': [], 'later': []}
        snaps = self._snapshots()
        if not snaps:
            return None
        now = {l.leg_id: l.row() for l in self.legs}
        was = {r['leg_id']: r for r in _read_csv(self.path('history/' + snaps[-1]), COLUMNS)}
        cell = lambda row, c: str(row.get(c) or '')
        ids = [i for i in {**now, **was} if i not in now or i not in was or any(cell(now[i], c) != cell(was[i], c) for c in COLUMNS)]
        at = os.path.getmtime(self.path('train_log.csv'))
        later = [f for f in self.UNDO_ONLY_LOG if os.path.exists(self.path(f)) and os.path.getmtime(self.path(f)) > at + 1]
        return {'kind': 'log', 'text': 'Take back the last save of the log', 'when': datetime.strptime(snaps[-1][10:25], '%Y%m%d-%H%M%S'),
                'legs': [self.no(i) for i in ids], 'later': later}

    def undo(self) -> str:
        r = getattr(self, '_renamed', None)
        if r and r['stamp'] == self._disk_stamp():                     # the last thing done was a rename: that is what is taken back
            for name, data in r['files'].items():
                if data is None:
                    if os.path.exists(self.path(name)):
                        os.remove(self.path(name))
                    continue
                with open(self.path(name), 'wb') as f:
                    f.write(data)
            self._renamed = None
            self.reload()
            if r.get('apart'):                             # or the rule would make them one again
                self.config['legs_apart'] = list(dict.fromkeys([*(self.config.get('legs_apart') or []), *r['apart']]))
                self.save_config(notify=False)
            self._notify()
            if r.get('back'):
                return r['back']
            return f'"{r["new"]}" is "{r["old"]}" again wherever it was renamed.'
        info, snaps = self.undo_info(), self._snapshots()
        if not snaps:
            return 'Nothing to undo.'
        last = self.path('history/' + snaps[-1])
        shutil.copyfile(self.path('train_log.csv'), self.path(f'history/undone-{datetime.now():%Y%m%d-%H%M%S-%f}.csv'))       # so that nothing is ever lost
        for f in sorted(x for x in os.listdir(self.path('history')) if x.startswith('undone-'))[:-30]:
            os.remove(self.path('history/' + f))
        shutil.copyfile(last, self.path('train_log.csv'))
        os.remove(last)
        self.reload()
        self._notify()
        legs = info['legs']
        return f'Took back the save of {info["when"].strftime("%b %-d, %-I:%M %p")}' + (f': {", ".join(legs[:8])}{f" and {len(legs) - 8} more" if len(legs) > 8 else ""}.' if legs else '.')

    # -------- derived data
    # -------- accepting warnings
    def _leg_signature(self, leg_id: str) -> str:
        import hashlib
        if re.fullmatch(r'T\d+', leg_id or ''):          # a thread's warning comes back if the thread changes
            try:
                trow = self.thread(leg_id).row()
            except KeyError:
                return ''
            return hashlib.md5('|'.join(trow[c] for c in THREAD_COLUMNS).encode('utf-8')).hexdigest()[:12]
        try:
            row = self.leg(leg_id).row()
        except KeyError:
            return ''
        # map_via and timing are left out: hidden extras shouldn't bring back warnings you accepted
        return hashlib.md5('|'.join(row[c] for c in COLUMNS if c not in HIDDEN_COLUMNS).encode('utf-8')).hexdigest()[:12]

    def is_accepted(self, issue: Dict) -> bool:
        sig = self._leg_signature(issue['leg'])
        return any(a['leg'] == issue['leg'] and a['message'] == issue['message'] and a['signature'] == sig
                   for a in self.accepted)

    def issues(self) -> Tuple[List[Dict], List[Dict]]:
        """(active, accepted). An accepted warning comes back if its leg is edited or its wording changes."""
        active, accepted = [], []
        for i in self.check():
            (accepted if self.is_accepted(i) else active).append(i)
        return active, accepted

    def accept_issue(self, issue: Dict):
        self.refresh_if_changed()
        self.accepted = [a for a in self.accepted if not (a['leg'] == issue['leg'] and a['message'] == issue['message'])]
        self.accepted.append({'leg': issue['leg'], 'message': issue['message'],
                              'signature': self._leg_signature(issue['leg']),
                              'accepted_on': datetime.now().strftime('%Y-%m-%d %H:%M')})
        self._save_accepted()

    def unaccept_issue(self, issue: Dict):
        self.refresh_if_changed()
        self.accepted = [a for a in self.accepted if not (a['leg'] == issue['leg'] and a['message'] == issue['message'])]
        self._save_accepted()

    def _save_accepted(self):
        _write_csv(self.path('accepted_warnings.csv'), ACCEPT_COLUMNS, self.accepted)
        self._stamp = self._disk_stamp()
        self._check_key = None
        self._notify()

    def check_cached(self) -> Dict[str, List[Dict]]:
        """Active (not accepted) problems grouped by leg, recomputed only when something changed."""
        key = (self._version, tuple((o['from_leg'], o['to_leg'], o['counts']) for o in self.overrides),
               tuple((a['leg'], a['message'], a['signature']) for a in self.accepted),
               tuple(getattr(x, 'version', 0) for x in self.extra_checks))
        if getattr(self, '_check_key', None) != key:
            out: Dict[str, List[Dict]] = {}
            for i in self.issues()[0]:
                out.setdefault(i['leg'], []).append(i)
            self._check_cache, self._check_key = out, key
        return self._check_cache

    def _derive(self):
        self._version = getattr(self, '_version', 0) + 1
        for l in self.legs:
            l.problems = []
            try:
                l.dep, l.arr = leg_times(l)
            except Exception as e:
                l.dep = l.arr = None
                l.problems.append(str(e))
        self._sort()

    def _sort(self):
        def key(l: Leg):
            if l.dep is not None:
                return (l.dep.astimezone(timezone.utc).replace(tzinfo=None), l.leg_id)
            try:
                d = parse_date(l.date)
                return (datetime(d.year, d.month, d.day), l.leg_id)
            except Exception:
                return (datetime.max, l.leg_id)
        self.legs.sort(key=key)

    def leg(self, leg_id: str) -> Leg:
        for l in self.legs:
            if l.leg_id == leg_id:
                return l
        if leg_id:
            nos = self.numbers()
            for l in self.legs:                 # as it is shown: L048
                if nos[l.leg_id].lower() == leg_id.lower():
                    return l
            for l in self.legs:                 # its number from before the renumbering of 7 Dec 2026 (l_old)
                if l.l_old == leg_id:
                    return l
        raise KeyError(f'No leg {leg_id}')

    def leg_kind(self, leg) -> str:
        """'B' a Barn shuttle (a switching move that starts and ends in the same home city), 'S' a short switch (any
        other switching move), 'L' a revenue leg. leg: a Leg or a dict of its fields."""
        f = leg if isinstance(leg, dict) else {c: getattr(leg, c, '') for c in COLUMNS}
        return leg_kind_of(f, self.config.get('home_cities', []), self.city_of)

    def numbers(self) -> Dict[str, str]:
        """{leg_id: the number shown}: L001, L002... in departure order; Barn shuttles (B01) and short switches (S01) have
        series of their own and take no L-number (owner, 25 Dec 2026). Worked out, never saved: a leg put in later moves the
        ones after it. Files, records and code go by leg_id, which never changes."""
        return self._memo('numbers', (), self._numbers_raw)

    def _numbers_raw(self) -> Dict[str, str]:
        out, n = {}, {'L': 0, 'B': 0, 'S': 0}
        for l in self.legs:
            k = self.leg_kind(l)
            n[k] += 1
            out[l.leg_id] = f'{k}{n[k]:0{3 if k == "L" else 2}d}'
        return out

    def no(self, leg) -> str:
        """The number shown for a leg (a Leg or its leg_id). One no longer in the log is 'a deleted leg'; what isn't a leg_id at all
        (a thread's number, a device's own name for a leg) comes back as it is."""
        lid = str(getattr(leg, 'leg_id', leg) or '')
        got = self.numbers().get(lid)
        if got is None and re.fullmatch(r'[LBS]\d+_\d{8}|K\d{6}', lid):
            return 'a deleted leg'
        return got or lid

    def was(self, leg) -> str:
        """The number a leg had until 25 Dec 2026, when it isn't the same now (old keys began with it), else ''."""
        lid = getattr(leg, 'leg_id', leg) or ''
        old = lid.split('_')[0] if re.fullmatch(r'[LBS]\d+_\d{8}', lid) else ''
        return old if old != self.no(lid) else ''

    def say(self, text: str) -> str:
        """Text written with leg keys (warnings, records), with the numbers shown instead. Warnings keep the keys inside, so
        the accepted ones stay accepted when the numbers move."""
        return re.sub(r'(?<![\w-])' + LEG_ID_PAT + r'(?!\w)', lambda m: self.no(m.group(0)), text or '')

    def next_id(self, fields=None, kind: str = '') -> str:
        """The key for a new leg, unlike any in the log or still named in barn_shuttles.csv."""
        return new_leg_id(kind, '',
                          [l.leg_id for l in self.legs] + [r.get('leg_id', '') for r in getattr(self, 'barn_rows', [])])

    @property
    def roster(self) -> List[str]:
        seen: Dict[str, None] = {}
        for l in self.legs:
            for p in parse_passengers(l.passengers, self.aliases):
                seen.setdefault(p, None)
        return list(seen)

    def people(self, leg: Leg) -> List[str]:
        memo = self._memo_dict()
        k = ('people', leg.passengers)
        hit = memo.get(k)
        if hit is None:
            hit = memo[k] = parse_passengers(leg.passengers, self.aliases)
        return list(hit)

    # -------- people who ride a part of a leg (owner, 26 Dec 2026)
    def stop_miles(self, leg: Leg, q: TimingPoint) -> float:
        """Miles from the leg's start to a stop on the way: noted with it, else by the clock."""
        if q.miles is not None:
            return min(q.miles, _num(leg.miles)) if _num(leg.miles) else q.miles
        t = self.timing_time(leg, q.name, q.arr)
        if not (t and leg.dep and leg.arr and leg.arr > leg.dep):
            return 0.0
        return round(_num(leg.miles) * min(1.0, max(0.0, (t - leg.dep) / (leg.arr - leg.dep))), 1)

    def leg_stop(self, leg: Leg, place: str) -> Optional[TimingPoint]:
        """The timing point of a leg at a place."""
        pts = leg.timing_points
        return next((q for q in pts if self._same_point(q.name, place)), None) or next((q for q in pts if q.name.split(',')[0].strip().lower() == place.split(',')[0].strip().lower()), None)

    def make_part(self, leg: Leg, on: str, off: str) -> Part:
        miles, lost = _num(leg.miles), []
        end = lambda x, y: self._same_point(x, y)
        on, off = '' if on and end(on, leg.o.name) else on, '' if off and end(off, leg.d.name) else off
        a, b = (self.leg_stop(leg, x) if x else None for x in (on, off))
        for x, q in ((on, a), (off, b)):
            if x and (q is None or q.arr is None):
                lost.append(x)
        p = Part(on, off, leg.dep, leg.arr, 0.0, miles, f'{" and ".join(lost)} {"is" if len(lost) == 1 else "are"} not among the leg\'s stops with a time' if lost else '')
        if a is not None and a.arr:
            p.dep, p.m0 = self.timing_time(leg, a.name, a.dep or a.arr), self.stop_miles(leg, a)
        if b is not None and b.arr:
            p.arr, p.m1 = self.timing_time(leg, b.name, b.arr), self.stop_miles(leg, b)
        if p.dep and p.arr and p.arr < p.dep:
            p.problem = p.problem or f'{off or leg.d.name} comes before {on or leg.o.name}'
            p.dep, p.arr, p.m0, p.m1 = leg.dep, leg.arr, 0.0, miles
        return p

    def parts(self, leg: Leg) -> Dict[str, Part]:
        """{name: Part} for everybody aboard, passenger or virtual, who doesn't ride the whole leg."""
        def work():
            got = {r['name']: split_part(f'x ({r.get("part")})')[1:] for r in self.virtual if r['leg_id'] == leg.leg_id and (r.get('part') or '').strip()}
            got.update({p: ('', '') for p in self.people(leg)})
            got.update(parse_parts(leg.passengers, self.aliases))
            out = {n: self.make_part(leg, *x) for n, x in got.items() if any(x)}
            return {n: p for n, p in out.items() if p.on or p.off}
        if '(' not in (leg.passengers or '') and not any(r.get('part') for r in self.virtual if r['leg_id'] == leg.leg_id):
            return {}
        return self._memo('parts', (leg.leg_id, leg.passengers, leg.timing, leg.miles, leg.origin, leg.dest, leg.date), work)

    def part(self, leg: Leg, name: str) -> Optional[Part]:
        """The part of a leg somebody rides; None for the whole of it."""
        return self.parts(leg).get(name)

    def ride(self, leg: Leg, name: str):
        """What somebody rides of a leg, to ask .dep and .arr of: his Part, or the leg."""
        return self.parts(leg).get(name) or leg

    def part_word(self, leg: Leg, name: str) -> str:
        """'to Washington', for a label where there is little room; '' for the whole leg."""
        p = self.parts(leg).get(name)
        return part_text(*(self.stop_label(leg, x).split(',')[0] for x in (p.on, p.off))) if p else ''

    def stop_label(self, leg: Optional[Leg], place: str) -> str:
        """What the post calls a stop of a leg: the mask its Via waypoint wears, else the place itself."""
        if leg is None or not place or ' as ' not in (leg.via or ''):
            return place
        return next((w.shown for w in leg.waypoints if w.shown and self._same_point(w.name, place)), place)

    def ridden(self, leg: Leg, name: str) -> Tuple[float, int]:
        """(miles, minutes) somebody rode of a leg."""
        p = self.parts(leg).get(name)
        if p is None:
            return _num(leg.miles), leg.minutes
        if not (p.dep and p.arr and leg.dep and leg.arr):
            return p.miles, leg.minutes
        mins = (p.arr - p.dep).total_seconds() / 60
        if leg.minutes and leg.minutes < (leg.arr - leg.dep).total_seconds() / 60 - .5:        # the leg's time is its moving time: so is his
            for q in leg.timing_points:
                a, b = self.timing_time(leg, q.name, q.arr), self.timing_time(leg, q.name, q.dep or q.arr)
                if a and b and not q.joined and a >= p.dep and b <= p.arr:
                    mins -= (b - a).total_seconds() / 60
        return p.miles, min(int(round(mins)), leg.minutes) if leg.minutes else int(round(mins))

    def pax_miles(self, leg: Leg) -> float:
        """Miles times the people who rode them: everybody aboard, virtual or not, for the part they rode. Porters are working, so they aren't in it."""
        return sum(self.ridden(leg, p)[0] for p in self.aboard(leg) if not re.match(r'porter\b', p, re.I))

    def together(self, leg: Leg, a: str, b: str) -> Optional[float]:
        """Miles two people of a leg rode it together; None when one got off before the other got on."""
        ps = self.parts(leg)
        if a not in ps and b not in ps:
            return _num(leg.miles)
        x, y = ((p.m0, p.m1) if p else (0.0, _num(leg.miles)) for p in (ps.get(a), ps.get(b)))
        lo, hi = max(x[0], y[0]), min(x[1], y[1])
        return hi - lo if hi > lo else None

    def set_part(self, leg_id: str, name: str, on: str = '', off: str = '', save: bool = True) -> None:
        """Where somebody aboard gets on and off; '' for the leg's own end. A passenger's is in the manifest, a virtual person's in virtual_people.csv."""
        if save:
            self.refresh_if_changed()
        leg = self.leg(leg_id)
        on, off = '' if on and self._same_point(on, leg.o.name) else on.strip(), '' if off and self._same_point(off, leg.d.name) else off.strip()
        for x in (on, off):
            q = self.leg_stop(leg, x) if x else None
            if x and (q is None or q.arr is None):
                raise ValueError(f'{x} isn\'t a stop of this leg with a time.')
        p = self.make_part(leg, on, off)
        if p.problem or (p.dep and p.arr and p.arr <= p.dep):
            raise ValueError(f'{off or leg.d.name} doesn\'t come after {on or leg.o.name}.')
        if name in self.people(leg):
            parts = {**parse_parts(leg.passengers, self.aliases), name: (on, off)}
            leg.passengers = build_manifest(self.people(leg), parts) + (' et al' if re.search(r'\bet\s+al\.?\s*$', leg.passengers or '') else '')
            if save:
                self.save(f'edit {leg_id}')
            return
        if name not in self.virtual_people(leg_id):
            raise ValueError(f'{name} isn\'t on this leg.')
        for r in self.virtual:
            if r['leg_id'] == leg_id and r['name'] == name:
                r['part'] = part_text(on, off)
        if save:
            self.save_virtual()

    def add_stop(self, leg_id: str, name: str, arr: str, dep: str = '', miles: Optional[float] = None, save: bool = True) -> None:
        """A stop on the way ('HHMM' each), among the leg's timing points in order, or new times for one it has."""
        if save:
            self.refresh_if_changed()
        leg = self.leg(leg_id)
        a, d = _hm(arr), _hm(dep)
        if a is None or not (name or '').strip():
            raise ValueError('A stop needs a place and the time it arrives, as 1752.')
        new = self.infer_timing(leg, [(name.strip(), a, d)])[0]
        at = lambda q: self.timing_time(leg, q.name, q.arr) or leg.arr
        t = at(new)
        if leg.dep and leg.arr and not leg.dep <= t <= leg.arr:
            raise ValueError(f'{name} at {arr} isn\'t between the leg\'s departure and arrival.')
        if miles is not None:
            new.miles = round(float(miles), 1)
        pts = [q for q in leg.timing_points if not self._same_point(q.name, new.name)]
        n = next((i for i, q in enumerate(pts) if q.arr and at(q) > t), len(pts))
        leg.timing = render_timing(pts[:n] + [new] + pts[n:])
        if save:
            self.save(f'edit {leg_id}')

    def _memo_dict(self) -> Dict:
        """Results worked out from the log, kept until it changes: any save, reload or edit bumps _version or
        _stamp, and the map's checks bump their version."""
        key = (getattr(self, '_version', 0), getattr(self, '_stamp', None),
               tuple(getattr(x, 'version', 0) for x in self.extra_checks), id(self.overrides), len(self.overrides))
        if self.__dict__.get('_memo_key') != key:
            self._memo_store, self._memo_key = {}, key
        return self._memo_store

    def _memo(self, name: str, args: Tuple, fn):
        memo = self._memo_dict()
        k = (name, args)
        if k not in memo:
            memo[k] = fn()
        return memo[k]

    def stations(self) -> List[str]:
        names: Dict[str, None] = {}
        for l in reversed(self.legs):
            for p in (l.o, l.d):
                if p.name:
                    names.setdefault(p.name, None)
        return list(names)

    def waypoint_suggestions(self) -> List[str]:
        """Every Amtrak station as 'City, ST' (a city's others by their own names), plus any waypoints you've typed before."""
        seen: Dict[str, None] = {}
        for l in reversed(self.legs):
            for w in l.waypoints:
                seen.setdefault(w.name, None)
        for r in self.busiest_stations():
            if r.get('city') and r.get('state'):
                seen.setdefault(station_label(r), None)
        return list(seen)

    def busiest_stations(self) -> List[Dict[str, str]]:
        """stations.csv with the ones most trains call at first: 'newark' typed offers Penn before Delaware's."""
        n: Dict[str, int] = {}
        for _t, c in self.calls:
            n[c] = n.get(c, 0) + 1
        return sorted(_STATIONS, key=lambda r: (-n.get(r['code'], 0), station_label(r) != f'{r["city"]}, {r["state"]}'))

    def speed_presets(self) -> Dict[str, float]:
        """{'Red ball': 65, ...}: the speeds with a name, for the leg editor and the Navigator."""
        got = self.config.get('speed_presets')
        got = {str(k): _num(v) for k, v in got.items() if 1 <= _num(v) <= 250} if isinstance(got, dict) else {}
        return got or dict(SPEED_PRESETS)

    def mask_suggestions(self) -> List[str]:
        """The names waypoints have been shown as before, latest first."""
        return list(dict.fromkeys(w.shown for l in reversed(self.legs) for w in l.waypoints if w.shown))

    def services(self) -> List[str]:
        s: Dict[str, None] = {}
        for l in reversed(self.legs):
            s.setdefault(l.service, None)
        return list(s)

    # -------- edits
    def add_leg(self, **fields) -> Leg:
        self.refresh_if_changed()   # never overwrite edits made elsewhere
        if not fields.get('leg_id'):
            fields['leg_id'] = self.next_id(fields)
        leg = Leg(**{c: str(fields.get(c, '') or '') for c in COLUMNS})
        self.legs.append(leg)
        self.save(f'add {leg.leg_id}')
        return leg

    def edit_leg(self, leg_id: str, **changes) -> Leg:
        self.refresh_if_changed()   # never overwrite edits made elsewhere
        leg = self.leg(leg_id)
        for k, v in changes.items():
            if k not in COLUMNS or k == 'leg_id':
                raise KeyError(f'Unknown field {k}')
            setattr(leg, k, str(v))
        self.save(f'edit {leg_id}')
        return leg

    def autosave_leg(self, leg_id: str, changes: Dict[str, str], first: bool = False) -> Leg:
        """Save what has changed on a leg while it is being edited (owner, 24 Dec 2026). Only the first save of a sitting
        (first, or after any other save) puts a copy in history, so "Undo last save" takes back the whole sitting."""
        self.refresh_if_changed()
        leg = self.leg(leg_id)
        for k, v in changes.items():
            if k not in COLUMNS or k == 'leg_id':
                raise KeyError(f'Unknown field {k}')
            setattr(leg, k, str(v))
        again = not first and getattr(self, '_autosaved', None) == (leg_id, self._stamp)
        self.save(f'edit {leg_id}', keep=not again)
        self._autosaved = (leg_id, self._stamp)
        return leg

    def delete_leg(self, leg_id: str, prune_rooms: bool = False):
        self.refresh_if_changed()   # never overwrite edits made elsewhere
        self.legs.remove(self.leg(leg_id))
        if any(r.get('leg_id') == leg_id and r.get('status') == 'added' for r in self.barn_rows):
            # a deleted Barn shuttle: forget its row, so the Barn check asks about that gap again
            self.barn_rows = [r for r in self.barn_rows if not (r.get('leg_id') == leg_id and r.get('status') == 'added')]
            _write_csv(self.path('barn_shuttles.csv'), BARN_COLUMNS, self.barn_rows)
        if any(r['leg_id'] == leg_id for r in getattr(self, 'power_rows', [])):     # its power decision goes with it
            self.power_rows = [r for r in self.power_rows if r['leg_id'] != leg_id]
            _write_csv(self.path('run_through.csv'), POWER_COLUMNS, self.power_rows)
        if prune_rooms:
            if any(r.leg_id == leg_id for r in self.rooms):
                self.rooms = [r for r in self.rooms if r.leg_id != leg_id]
                self.save_rooms(notify=False)
            if any(r.get('leg_id') == leg_id for r in getattr(self, 'room_skips', [])):
                self.room_skips = [r for r in self.room_skips if r.get('leg_id') != leg_id]
                self.save_room_skips(notify=False)
            if any(r.get('leg_id') == leg_id for r in self.virtual):
                self.virtual = [r for r in self.virtual if r.get('leg_id') != leg_id]
                self.save_virtual(notify=False)
        self.save(f'delete {leg_id}')

    # -------- layovers
    def layovers(self, include_virtual: bool = False) -> List[Layover]:
        iv = bool(include_virtual)
        return self._memo('layovers', (iv,), lambda: self._layovers_raw(iv))

    def _layovers_raw(self, include_virtual: bool = False) -> List[Layover]:
        """Layovers, worked out per passenger, so parallel strings of legs (different cars running at the same time,
        coming apart and back together) each get theirs. For every passenger, a leg and their next leg are a
        candidate when the gap is 1 minute to 48 hours and they could have stayed aboard the whole time: a car of
        the first leg didn't move before the second left, or a car of the second leg was already there and didn't
        move. The second leg must leave from the same town, unless one car runs straight from the first leg to the
        second (a short switch with no leg logged). Passengers with the same pair of legs share one Layover.
        include_virtual=True also tracks virtual_people.csv riders (studio-only leaderboard; never published)."""
        ov = {(o['from_leg'], o['to_leg']): o for o in self.overrides}
        legs = [l for l in self.legs if l.dep is not None]
        deps: Dict[str, List[datetime]] = {}            # car -> its legs' departures
        prev_of: Dict[Tuple[str, str], Leg] = {}       # (car, leg) -> that car's previous leg
        nxt: Dict[Tuple[str, str], str] = {}           # (car, leg) -> that car's next leg
        for code, cl in self.car_tracks().items():
            cl = [l for l in cl if l.dep is not None]
            deps[code] = [l.dep for l in cl]
            for a, b in zip(cl, cl[1:]):
                prev_of[(code, b.leg_id)] = a
                nxt[(code, a.leg_id)] = b.leg_id

        def still(code: str, t0: datetime, t1: datetime) -> bool:
            return not any(t0 < d < t1 for d in deps.get(code, ()))

        def aboard(a: Leg, b: Leg) -> bool:
            if any(still(k, a.arr, b.dep) for k in self.cars_of(a)):
                return True
            for k in self.cars_of(b):
                pk = prev_of.get((k, b.leg_id))
                if pk is not None and pk.arr is not None and pk.arr <= a.arr:
                    return True
            return False

        def same_town(a: Leg, b: Leg) -> bool:
            if self.city_of(a.d.name) == self.city_of(b.o.name):
                return True
            return any(nxt.get((k, a.leg_id)) == b.leg_id for k in self.cars_of(a))

        def riders_of(leg: Leg) -> List[str]:
            return self.aboard(leg) if include_virtual else self.people(leg)

        pairs: Dict[Tuple[str, str], List] = {}
        last: Dict[str, Leg] = {}
        for b in legs:
            for p in riders_of(b):
                a = last.get(p)
                last[p] = b
                if a is None or a.arr is None:
                    continue
                x, y = self.part(a, p), self.part(b, p)
                if (x and x.off) or (y and y.on):          # off before the end, or on after the start: not aboard in between
                    continue
                key = (a.leg_id, b.leg_id)
                gap = (b.dep - a.arr).total_seconds() / 60
                if not (AUTO_LAYOVER_MIN <= gap <= CANDIDATE_MAX) and key not in ov:
                    continue
                if key not in ov and not (same_town(a, b) and aboard(a, b)):
                    continue
                pairs.setdefault(key, [a, b, set()])[2].add(p)
        out = []
        for key, (a, b, who) in sorted(pairs.items(), key=lambda kv: (kv[1][1].dep, kv[1][0].arr or kv[1][1].dep)):
            shared = [p for p in riders_of(a) if p in who]
            lay = Layover(a.leg_id, b.leg_id, a.d.name, a.arr, b.dep, shared)
            if key in ov:
                o = ov[key]
                if str(o.get('counts', '')).strip() in ('0', '1'):
                    lay.override = int(o['counts'])
                pax = [p.strip() for p in str(o.get('passengers', '')).split(';') if p.strip()]
                lay.override_passengers = [self.aliases.get(p, p) for p in pax] or None
                lay.note = o.get('note', '')
            out.append(lay)
        return out

    def layover_into(self, leg_id: str) -> List[Layover]:
        """The layovers that end with this leg (several when strings of legs come together on it)."""
        return [x for x in self.layovers() if x.to_leg == leg_id]

    def set_layover(self, from_leg: str, to_leg: str, counts: Optional[bool] = None,
                    passengers: Optional[List[str]] = None, note: str = ''):
        """counts=True/False to force, None to go back to automatic.
        passengers: credit only these people (others stayed off the car)."""
        self.refresh_if_changed()
        self.overrides = [o for o in self.overrides if (o['from_leg'], o['to_leg']) != (from_leg, to_leg)]
        if counts is not None or passengers:
            self.overrides.append({'from_leg': from_leg, 'to_leg': to_leg,
                                   'counts': '' if counts is None else str(int(bool(counts))),
                                   'passengers': '; '.join(passengers or []), 'note': note})
        self.save_overrides()

    # -------- leaderboard
    def leaderboard(self, include_virtual: bool = False) -> List[Dict]:
        iv = bool(include_virtual)
        return self._memo('leaderboard', (iv,), lambda: self._leaderboard_raw(iv))

    def _leaderboard_raw(self, include_virtual: bool = False) -> List[Dict]:
        stats: Dict[str, Dict] = {}
        for l in self.legs:
            real = self.people(l)
            real_set = set(real)
            riders = self.aboard(l) if include_virtual else real
            for p in riders:
                s = stats.setdefault(p, {'name': p, 'legs': 0, 'miles': 0.0, 'transit': 0, 'layover': 0,
                                         'real_legs': 0, 'virtual_legs': 0})
                s['legs'] += 1
                if p in real_set:
                    s['real_legs'] += 1
                else:
                    s['virtual_legs'] += 1
                mi, mins = self.ridden(l, p)
                s['miles'] += mi
                s['transit'] += mins
        for lay in self.layovers(include_virtual=include_virtual):
            for p in lay.credited:
                if p in stats:
                    stats[p]['layover'] += lay.minutes
        rows = sorted(stats.values(), key=lambda s: (-s['miles'], -(s['transit'] + s['layover']), s['name']))
        trips_by_person: Dict[str, int] = {}
        for t in self.trips():
            if include_virtual:
                tp = set()
                for l in t['legs']:
                    tp.update(self.aboard(l))
            else:
                tp = t['people']
            for p in tp:
                trips_by_person[p] = trips_by_person.get(p, 0) + 1
        for i, r in enumerate(rows, 1):
            r['rank'] = i
            r['total'] = r['transit'] + r['layover']
            r['mph'] = r['miles'] / (r['transit'] / 60) if r['transit'] else None
            r['trips'] = trips_by_person.get(r['name'], 0)
            r['virtual_only'] = bool(r['real_legs'] == 0 and r['virtual_legs'] > 0)
            r['has_virtual'] = bool(r['virtual_legs'] > 0)
        return rows

    # -------- passenger order
    def ranks(self) -> Dict[str, int]:
        key = (self._version, tuple((o['from_leg'], o['to_leg'], o['counts'], o['passengers']) for o in self.overrides))
        if getattr(self, '_rank_key', None) != key:
            self._rank_cache = {r['name']: r['rank'] for r in self.leaderboard()}
            self._rank_key = key
        return self._rank_cache

    def order_names(self, names: List[str]) -> List[str]:
        """Same surname together; inside a surname by leaderboard place; surnames by their best-placed member."""
        rank = self.ranks()
        big = 10 ** 6
        groups: Dict[str, List[Tuple[int, int, str]]] = {}
        for i, n in enumerate(names):
            groups.setdefault(_surname_split(n)[1], []).append((rank.get(n, big), i, n))
        ordered = sorted(groups.values(), key=lambda g: min((r, i) for r, i, _ in g))
        return [n for g in ordered for _, _, n in sorted(g)]

    # -------- names: how a person is shown (stored names never change; see config "people")
    def person_info(self, name: str) -> Dict[str, object]:
        """Config "people" entry for a person: {"suffix": "IV", "legal": "full legal name"}; {} when none."""
        return dict((self.config.get('people') or {}).get(self.aliases.get(name, name)) or {})

    def single_name(self, name: str) -> str:
        """A person listed on their own (a leaderboard line, alone in a manifest): with their post-nominal suffix,
        nickname kept. 'George Pace' -> 'George Pace IV'; 'Jeremy "Bearimy" Pace' stays as it is."""
        suf = str(self.person_info(name).get('suffix') or '').strip()
        return f'{name} {suf}' if suf else name

    def legal_name(self, name: str) -> str:
        """For legal paperwork (the Amtrak PV form): config "legal", else the name without its nickname, with the
        suffix. 'Jeremy "Bearimy" Pace' -> 'Jeremy Pace'; 'George Pace' -> 'George Pace IV'."""
        info = self.person_info(name)
        if info.get('legal'):
            return str(info['legal']).strip()
        suf = str(info.get('suffix') or '').strip()
        base = strip_nickname(name)
        return f'{base} {suf}' if suf else base

    def _stop_clock(self, leg: Optional[Leg], place: str, which: str) -> str:
        """'2030' or '1956 +1' for a stop on `leg` (which='on': departure time, which='off': arrival time); '' if unknown."""
        if leg is None or not place:
            return ''
        q = self.leg_stop(leg, place)
        if q is None or q.arr is None:
            return ''
        t = (q.dep or q.arr) if which == 'on' else q.arr
        if not t:
            return ''
        return f'{t[0]:02d}{t[1]:02d}' + (f' +{t[2]}' if t[2] else '')

    def _part_label(self, on: str, off: str, leg: Optional[Leg] = None) -> str:
        """('Atlanta, GA', '') -> 'from Atlanta 2030'; ('', 'Atlanta, GA') -> 'to Atlanta 2030' (times from `leg`)."""
        short = lambda s: s.split(',')[0].strip()
        bits = []
        if on:
            t = self._stop_clock(leg, on, 'on')
            bits.append(f'from {short(self.stop_label(leg, on))}' + (f' {t}' if t else ''))
        if off:
            t = self._stop_clock(leg, off, 'off')
            bits.append(f'to {short(self.stop_label(leg, off))}' + (f' {t}' if t else ''))
        return ' '.join(bits)

    def show_manifest(self, names: List[str], legal: bool = False, pets: bool = True,
                      parts: Optional[Dict[str, Tuple[str, str]]] = None, leg: Optional[Leg] = None) -> str:
        """Names (in the order given) shown as a manifest, grouped by surname. Someone alone in their surname is shown
        with single_name (George Pace IV), family members by first name only ('Judith & George Pace': no suffix).
        legal=True: nicknames dropped and legal names used (the PV form); pets=False: pets left out.
        parts: as build_manifest's; when anyone rides only part of the leg, people are grouped by where they get on/off
        and joined with ' | ', with the place and its get-on/get-off time (from `leg`) in brackets."""
        names = [n for n in names if pets or not self.is_pet(n)]
        if not names:
            return 'EMPTY'
        family: Dict[str, int] = {}
        for n in names:
            surname = _surname_split(strip_nickname(n) if legal else n)[1]
            family[surname] = family.get(surname, 0) + 1

        def fmt_group(members_all: List[str]) -> str:
            groups: Dict[str, List[str]] = {}
            for n in members_all:
                surname = _surname_split(strip_nickname(n) if legal else n)[1]
                groups.setdefault(surname, []).append(n)
            out = []
            for surname, members in groups.items():
                if len(members) == 1:
                    n = members[0]
                    who = self.legal_name(n) if legal else self.single_name(n) if family[surname] == 1 else n
                else:
                    givens = [_surname_split(strip_nickname(n) if legal else n)[0] for n in members]
                    who = f'{", ".join(g for g in givens[:-1] if g)} & {givens[-1]} {surname}'.strip()
                out.append(who)
            return '; '.join(out)

        p_map = parts or {}
        if not any(any(p_map.get(n, ('', ''))) for n in names):
            return fmt_group(names)

        def canon(place: str, edge: str) -> str:
            if not place:
                return ''
            if leg is not None:
                if self._same_point(place, edge):
                    return ''
                q = self.leg_stop(leg, place)
                if q is not None:
                    return q.name
            return place.strip()

        buckets: Dict[Tuple[str, str], List[str]] = {}
        for n in names:
            on, off = p_map.get(n, ('', ''))
            buckets.setdefault((canon(on, leg.o.name if leg else ''), canon(off, leg.d.name if leg else '')), []).append(n)

        def sort_key(kv):
            (on, off), _ms = kv
            if not on and not off:
                return (-1.0, -1, 0.0)
            if leg is not None:
                p = self.make_part(leg, on, off)
                return (p.m1 if not on else p.m0, 0 if not on else 1, p.m1)
            return (0.0 if not on else 1.0, 0 if not on else 1, 0.0)

        sections = []
        for (on, off), members in sorted(buckets.items(), key=sort_key):
            who = fmt_group(members)
            tag = self._part_label(on, off, leg)
            sections.append(f'{who} ({tag})' if tag else who)
        return ' | '.join(sections)

    # -------- ages (birth and death dates live in the family tree, family_tree.json)
    def family_people(self) -> Dict[str, Dict]:
        """family_tree.json "people" ({name: {born, died, ...}}), re-read when the file changes."""
        path = self.path('family_tree.json')
        try:
            mt = os.path.getmtime(path)
        except OSError:
            return {}
        if self.__dict__.get('_family_mtime') != mt:
            try:
                with open(path, encoding='utf-8') as f:
                    d = json.load(f)
                self._family_people = d.get('people') or {}
                self._family_links = d.get('links') or []
                self._family_settings = d.get('settings') or {}
            except (OSError, ValueError):
                self._family_people, self._family_links, self._family_settings = {}, [], {}
            self._family_mtime = mt
        return self._family_people

    def family_links(self) -> List[Dict]:
        """family_tree.json "links" list, re-read when the file changes."""
        self.family_people()
        return list(self.__dict__.get('_family_links') or [])

    def family_relations(self, name: str) -> List[Tuple[str, str]]:
        """Direct relations for `name` from family_tree.json: [(label, other_name)]."""
        who = self.aliases.get(name, name)
        links = self.family_links()
        out: List[Tuple[str, str]] = []
        seen = set()

        def push(lbl: str, other: str):
            if not other or other == who or (lbl, other) in seen:
                return
            seen.add((lbl, other))
            out.append((lbl, other))

        my_parents = set()
        for lk_ in links:
            k = lk_.get('kind')
            a, b = lk_.get('a', ''), lk_.get('b', '')
            if k == 'partner':
                st = (lk_.get('status') or 'partner').strip()
                if a == who:
                    push(st, b)
                elif b == who:
                    push(st, a)
            elif k == 'parent':
                t = (lk_.get('type') or 'birth').strip()
                suf = f' ({t})' if t and t != 'birth' else ''
                if b == who:
                    my_parents.add(a)
                    push('parent' + suf, a)
                elif a == who:
                    push('child' + suf, b)
            elif k == 'sibling':
                if a == who:
                    push('sibling', b)
                elif b == who:
                    push('sibling', a)
            elif k == 'pet':
                if a == who:
                    push('pet', b)
                elif b == who:
                    push('owner', a)
        # shared-parent siblings
        if my_parents:
            for lk_ in links:
                if lk_.get('kind') == 'parent' and lk_.get('a') in my_parents and lk_.get('b') != who:
                    push('sibling', lk_.get('b', ''))
        return out

    # -------- links.csv management
    def save_links(self):
        """Write links.csv atomically, update disk stamp and notify listeners."""
        _write_csv(self.path('links.csv'), LINK_COLUMNS, self.links)
        self._stamp = self._disk_stamp()
        self._version = getattr(self, '_version', 0) + 1
        self._notify()

    def add_link(self, text: str, url: str, where: str = 'service') -> Dict[str, str]:
        """Add or update a link entry in links.csv."""
        self.refresh_if_changed()
        text = (text or '').strip()
        url = (url or '').strip()
        where = (where or 'service').strip().lower()
        if where not in ('service', 'place', 'any'):
            where = 'service'
        if not text:
            raise ValueError('Link text is required.')
        if not url:
            raise ValueError('URL is required.')
        row = {'text': text, 'url': url, 'where': where}
        for i, r in enumerate(self.links):
            if r['text'].lower() == text.lower():
                self.links[i] = row
                break
        else:
            self.links.append(row)
        self.save_links()
        return row

    def edit_link(self, old_text: str, text: str, url: str, where: str = 'service') -> Dict[str, str]:
        """Update an existing link entry (matched by old_text) in links.csv."""
        self.refresh_if_changed()
        old_low = (old_text or '').strip().lower()
        text = (text or '').strip()
        url = (url or '').strip()
        where = (where or 'service').strip().lower()
        if where not in ('service', 'place', 'any'):
            where = 'service'
        if not text or not url:
            raise ValueError('Link text and URL are required.')
        row = {'text': text, 'url': url, 'where': where}
        replaced = False
        out = []
        for r in self.links:
            low = r['text'].lower()
            if low == old_low and not replaced:
                out.append(row)
                replaced = True
            elif low != text.lower():
                out.append(r)
        if not replaced:
            out.append(row)
        self.links = out
        self.save_links()
        return row

    def delete_link(self, text: str) -> bool:
        """Delete a link entry from links.csv by text."""
        self.refresh_if_changed()
        low = (text or '').strip().lower()
        before = len(self.links)
        self.links = [r for r in self.links if r['text'].lower() != low]
        if len(self.links) != before:
            self.save_links()
            return True
        return False

    # -------- cross-dataset character analytics (People tab: chronology, entourage, co-occurrence)
    def all_cast(self) -> List[str]:
        """Every real character known across legs, threads, and family_tree.json: leaderboard order first,
        then thread-only characters by thread count, then remaining family-tree people alphabetically."""
        board = [r['name'] for r in self.leaderboard()]
        seen = set(board)
        tcounts: Dict[str, int] = {}
        for t in self.threads:
            for p in self.thread_people(t):
                if p not in seen:
                    tcounts[p] = tcounts.get(p, 0) + 1
        extra_t = sorted(tcounts, key=lambda n: (-tcounts[n], n))
        seen.update(extra_t)
        fam = sorted(n for n in self.family_people() if n not in seen)
        return board + extra_t + fam

    THREAD_MILES = 500          # what a thread in common counts for in the closeness index until the owner says otherwise (config "thread_miles")

    @property
    def thread_miles(self) -> int:
        got = self.config.get('thread_miles')
        return got if isinstance(got, (int, float)) and not isinstance(got, bool) and got >= 0 else self.THREAD_MILES

    def set_thread_miles(self, miles) -> str:
        try:
            n = int(round(float(str(miles).replace(',', '').strip())))
        except (TypeError, ValueError, OverflowError):
            raise ValueError('Miles as a number, please: 500, say.')
        if not 0 <= n <= 100000:
            raise ValueError('Between 0 and 100,000 miles, please.')
        if n != self.thread_miles:
            self.config['thread_miles'] = n
            self.save_config(notify=False)              # no _notify: nothing but the closeness list goes by it
        return f'A thread in common counts as {n:,} miles.' if n else 'Threads in common don\'t count.'

    @property
    def ENTOURAGE(self) -> str:
        n = self.thread_miles
        return ((f'Ranked by miles together, plus {n:,} for each thread in common; each is marked down when it is a small part of the other '
                 'person\'s own miles or threads.' if n else 'Ranked by miles together, marked down when they are a small part of the other person\'s own miles.')
                + ' The top one is 100; the percentage is how much of their own miles it is.')

    def person_entourage(self, name: str) -> Dict:
        """Cross-dataset social & family picture for `name`: rides together (legs, miles), shared rooms
        (nights, most common room), shared threads, and direct family_tree.json links."""
        who = self.aliases.get(name, name)
        ride_legs: Dict[str, int] = {}
        ride_miles: Dict[str, float] = {}
        for l in self.legs:
            ppl = self.people(l)
            if who not in ppl:
                continue
            for other in set(ppl):
                mi = self.together(l, who, other) if other != who else None
                if mi is not None:
                    ride_legs[other] = ride_legs.get(other, 0) + 1
                    ride_miles[other] = ride_miles.get(other, 0.0) + mi
        th_counts: Dict[str, int] = {}          # shared threads, and everybody's own
        th_own: Dict[str, int] = {}
        for t in self.threads:
            ppl = set(self.thread_people(t))
            for other in ppl:
                th_own[other] = th_own.get(other, 0) + 1
                if other != who and who in ppl:
                    th_counts[other] = th_counts.get(other, 0) + 1
        co_threads = sorted(th_counts.items(), key=lambda x: (-x[1], x[0]))
        # ranked by the miles together, marked down by the square root of how much of the other's own riding they are (owner, 27 Dec 2026)
        own = {r['name']: r['miles'] for r in self.leaderboard()}
        share = {o: min(1.0, mi / own[o]) if own.get(o) else 0.0 for o, mi in ride_miles.items()}
        # threads in common count as `thread_miles` each, marked down the same way (owner, the same day)
        score = {o: ride_miles.get(o, 0.0) * share.get(o, 0.0) ** 0.5
                 + self.thread_miles * th_counts.get(o, 0) * (th_counts.get(o, 0) / th_own.get(o, 1)) ** 0.5 for o in {**ride_legs, **th_counts}}
        most = max(score.values(), default=0.0)
        order = sorted(score, key=lambda o: (-score[o], -ride_miles.get(o, 0), -ride_legs.get(o, 0), o))
        ranked = [{'rank': i, 'name': o, 'legs': ride_legs.get(o, 0), 'miles': round(ride_miles.get(o, 0)), 'share': share.get(o, 0.0),
                   'threads': th_counts.get(o, 0), 'index': round(100 * score[o] / most) if most else 0} for i, o in enumerate(order, 1)]
        companions = [(r['name'], r['legs'], r['miles']) for r in ranked if r['legs']]

        # shared rooms (same leg, same car, same room in rooms.csv; skip orphaned deleted legs)
        valid_ids = {l.leg_id for l in self.legs}
        rm_counts: Dict[str, int] = {}
        rm_spots: Dict[str, Dict[Tuple[str, str], int]] = {}
        for r in self.rooms:
            if r.leg_id not in valid_ids:
                continue
            ppl = [self.aliases.get(p, p) for p in r.people]
            if who not in ppl:
                continue
            for other in set(ppl):
                if other != who:
                    rm_counts[other] = rm_counts.get(other, 0) + 1
                    sp = rm_spots.setdefault(other, {})
                    sp[(r.car, r.room)] = sp.get((r.car, r.room), 0) + 1
        roommates = []
        for other, n in sorted(rm_counts.items(), key=lambda x: (-x[1], x[0])):
            top_c, top_r = max(rm_spots[other].items(), key=lambda kv: kv[1])[0]
            roommates.append((other, n, f'{self.car_name(top_c)} {top_r}'))

        info = self.family_people().get(who) or {}
        return {
            'name': who,
            'born': (info.get('born') or '').strip(),
            'died': (info.get('died') or '').strip(),
            'age_now': self.age(who),
            'companions': companions,
            'ranked': ranked,
            'roommates': roommates,
            'co_threads': co_threads,
            'family': self.family_relations(who),
        }

    def person_timeline(self, name: str) -> List[Dict]:
        """Chronological feed of every leg, counted layover, and thread for `name`, with room slept in and
        exact age on each date (from family_tree.json). Returned oldest-first."""
        who = self.aliases.get(name, name)
        # rooms by leg_id for `who`
        room_by_leg: Dict[str, Tuple[str, str, List[str]]] = {}
        for r in self.rooms:
            ppl = [self.aliases.get(p, p) for p in r.people]
            if who in ppl:
                mates = [p for p in ppl if p != who]
                room_by_leg[r.leg_id] = (r.car, r.room, mates)

        events: List[Dict] = []

        def _date_key(d: Optional[Date], mins: int = 0, order: int = 0):
            return (d or Date(1900, 1, 1), mins, order)

        # legs
        for l in self.legs:
            ppl = self.people(l)
            if who not in ppl:
                continue
            try:
                d = parse_date(l.date)
            except Exception:
                d = None
            mins = (l.o.time[0] * 60 + l.o.time[1]) if l.o.time else 0
            q = self.part(l, who)
            rm = room_by_leg.get(l.leg_id)
            rm_text = f'{self.car_name(rm[0])} {rm[1]}' if rm else ''
            rm_mates = rm[2] if rm else []
            events.append({
                'kind': 'leg', 'id': l.leg_id, 'date': l.date, 'date_obj': d,
                'sort': _date_key(d, mins, 1),
                'age': self.age(who, on=d) if d else None,
                'title': '{} → {}'.format(*((q.on or l.o.name, q.off or l.d.name) if q else (l.o.name, l.d.name))),
                'subtitle': l.service,
                'detail': f'{fmt_miles(self.ridden(l, who)[0]) if q else fmt_miles(l.miles)} mi · {fmt_duration(self.ridden(l, who)[1]) if q else l.duration} · {self.consist_code(l)}',
                'room': rm_text, 'roommates': rm_mates,
                'others': [p for p in ppl if p != who and self.together(l, who, p) is not None],
                'hidden': l.is_hidden,
            })

        # counted layovers
        for lay in self.layovers():
            if not lay.counts or who not in lay.credited:
                continue
            d = lay.arr.date() if lay.arr else None
            mins = (lay.arr.hour * 60 + lay.arr.minute) if lay.arr else 0
            events.append({
                'kind': 'layover', 'id': f'{lay.from_leg}->{lay.to_leg}',
                'leg_id': lay.from_leg, 'date': fmt_date(d) if d else '', 'date_obj': d,
                'sort': _date_key(d, mins, 2),
                'age': self.age(who, on=d) if d else None,
                'title': f'Layover at {self.place_label(lay.location)}',
                'subtitle': f'{fmt_duration(lay.minutes)} ({self.no(lay.from_leg)} → {self.no(lay.to_leg)})',
                'detail': '', 'room': '', 'roommates': [],
                'others': [p for p in lay.credited if p != who],
            })

        # threads
        for t in self.threads:
            ppl = self.thread_people(t)
            if who not in ppl:
                continue
            d = self.thread_anchor_date(t)
            mins = self.thread_minutes(t)
            if mins is None:
                mins = 1440
            dstr = t.date or (fmt_date(d) if d else '')
            sub_bits = []
            if t.kind == 'leg' and t.leg_id:
                sub_bits.append(f'during {self.no(t.leg_id)}')
            elif t.layover:
                sub_bits.append(self.say(f'layover {t.layover.replace("->", "→")}'))
            if t.location:
                sub_bits.append(t.location)
            if t.status and t.status != 'complete':
                sub_bits.append(t.status)
            if is_remote_thread(t):
                sub_bits.append('phone/remote')
            events.append({
                'kind': 'thread', 'id': t.thread_id, 'date': dstr, 'date_obj': d,
                'sort': _date_key(d, mins, 3),
                'age': self.age(who, on=d) if d else None,
                'title': t.title or t.thread_id,
                'subtitle': ' · '.join(sub_bits),
                'detail': t.url, 'status': t.status, 'room': '', 'roommates': [],
                'others': [p for p in ppl if p != who],
            })

        events.sort(key=lambda e: e['sort'])
        return events

    def co_occurrence(self, mode: str = 'legs', limit: int = 14) -> Dict:
        """Pairwise co-occurrence matrix across top regulars.
        mode: 'legs' (shared legs), 'rooms' (shared room nights in rooms.csv), 'threads' (shared threads).
        Returns {'names': [...], 'matrix': {a: {b: n}}, 'pairs': [(a, b, n)], 'max': int}."""
        groups: List[List[str]] = []
        totals: Dict[str, int] = {}
        if mode == 'rooms':
            valid_ids = {l.leg_id for l in self.legs}
            for r in self.rooms:
                if r.leg_id not in valid_ids:
                    continue
                ppl = list(dict.fromkeys(self.aliases.get(p, p) for p in r.people))
                if len(ppl) >= 2:
                    groups.append(ppl)
                for p in ppl:
                    totals[p] = totals.get(p, 0) + 1
        elif mode == 'threads':
            for t in self.threads:
                ppl = list(dict.fromkeys(self.thread_people(t)))
                if len(ppl) >= 2:
                    groups.append(ppl)
                for p in ppl:
                    totals[p] = totals.get(p, 0) + 1
        else:
            for l in self.legs:
                ppl = list(dict.fromkeys(self.people(l)))
                if len(ppl) >= 2:
                    groups.append(ppl)
                for p in ppl:
                    totals[p] = totals.get(p, 0) + 1

        pair_counts: Dict[Tuple[str, str], int] = {}
        for grp in groups:
            for i in range(len(grp)):
                for j in range(i + 1, len(grp)):
                    a, b = (grp[i], grp[j]) if grp[i] < grp[j] else (grp[j], grp[i])
                    pair_counts[(a, b)] = pair_counts.get((a, b), 0) + 1

        # order people by activity in this mode, breaking ties by leaderboard rank
        rank = {r['name']: i for i, r in enumerate(self.leaderboard())}
        active = {p for pair in pair_counts for p in pair}
        names = sorted(active, key=lambda n: (-totals.get(n, 0), rank.get(n, 9999), n))[:limit]
        nset = set(names)
        matrix: Dict[str, Dict[str, int]] = {a: {} for a in names}
        mx = 0
        for (a, b), c in pair_counts.items():
            if a in nset and b in nset:
                matrix[a][b] = matrix[b][a] = c
                if c > mx:
                    mx = c
        pairs = sorted(((a, b, c) for (a, b), c in pair_counts.items()), key=lambda x: (-x[2], x[0], x[1]))
        return {'names': names, 'matrix': matrix, 'pairs': pairs, 'max': mx, 'totals': totals}

    def story_today(self) -> Date:
        """The day ages are worked out for: the family tree's "Ages as of" setting, else the latest leg's date."""
        self.family_people()
        s = str((self.__dict__.get('_family_settings') or {}).get('age_as_of') or '').strip()
        b = parse_birth(s) if s else None
        if b and b.get('month'):
            return Date(b['year'], b['month'], b['day'])
        days = []
        for l in self.legs:
            try:
                days.append(parse_date(l.date))
            except Exception:
                pass
        return max(days) if days else Date.today()

    def birth(self, name: str) -> Optional[Dict[str, Optional[int]]]:
        return parse_birth((self.family_people().get(self.aliases.get(name, name)) or {}).get('born', ''))

    def age(self, name: str, on: Optional[Date] = None) -> Optional[int]:
        """Age on a day (default story_today): exact with a full birth date, the age reached that year with a bare
        year (Judith, born 1963: 62 in 2025). None when the birth isn't known, or they had died by then."""
        on = on or self.story_today()
        info = self.family_people().get(self.aliases.get(name, name)) or {}
        died = parse_birth(info.get('died', ''))
        if died and (died['year'], died.get('month') or 12, died.get('day') or 31) < (on.year, on.month, on.day):
            return None
        return age_on(self.birth(name), on)

    def ordered_manifest(self, manifest: str, legal: bool = False, pets: bool = True,
                         leg: Optional[Leg] = None) -> str:
        """'Ava Kuczynski; Judith & George Pace' -> 'Judith & George Pace; Ava Kuczynski' (keeps 'et al'), for SHOWING:
        'George Pace; Aidan Sullivan' -> 'George Pace IV; Aidan Sullivan' (show_manifest)."""
        raw = (manifest or '').strip()
        if not raw or raw.upper() == 'EMPTY':
            return 'EMPTY'
        names = parse_passengers(raw, self.aliases)
        if not names:
            return raw
        et_al = ' et al' if re.search(r'\bet\s+al\.?\s*$', raw) else ''
        out = self.show_manifest(self.order_names(names), legal=legal, pets=pets,
                                 parts=parse_parts(raw, self.aliases), leg=leg)
        if et_al:
            if ' | ' in out and not out.split(' | ', 1)[0].endswith(')'):
                head, tail = out.split(' | ', 1)
                return f'{head}{et_al} | {tail}'
            return out + et_al
        return out

    def _leg_manifest(self, leg: Leg) -> str:
        """Rendered manifest for a leg (honouring sort_passengers while still grouping partial-leg riders)."""
        if self.config.get('sort_passengers', True):
            return self.ordered_manifest(leg.passengers, leg=leg)
        raw = (leg.passengers or '').strip()
        if not raw or raw.upper() == 'EMPTY':
            return 'EMPTY'
        parts = parse_parts(raw, self.aliases)
        if not parts:
            return raw
        names = parse_passengers(raw, self.aliases)
        if not names:
            return raw
        et_al = ' et al' if re.search(r'\bet\s+al\.?\s*$', raw) else ''
        out = self.show_manifest(names, parts=parts, leg=leg)
        if et_al:
            if ' | ' in out and not out.split(' | ', 1)[0].endswith(')'):
                head, tail = out.split(' | ', 1)
                return f'{head}{et_al} | {tail}'
            return out + et_al
        return out

    # -------- cars
    def car_name(self, code: str) -> str:
        return self.config.get('cars', {}).get(code, code)

    def cars_of(self, leg: Leg) -> List[str]:
        """The cars on a leg, in running order. Legs with no consist recorded use default_consist."""
        c = (leg.consist or self.config.get('default_consist', '')).strip().upper()
        return [ch for ch in c if ch.isalpha()]

    def car_code(self, name_or_code: str) -> Optional[str]:
        """'Mill Creek' or 'C' (any case) -> 'C'; None when it isn't one of the cars."""
        s = (name_or_code or '').strip()
        cars = self.config.get('cars', {})
        for code, name in cars.items():
            if s.upper() == code.upper() or s.lower() == str(name).lower():
                return code
        return None

    # -------- car and consist pictures
    def _read_car_gfx_web(self) -> Dict[str, str]:
        """cars_gfx_web.csv -> {consist code: web image URL}. Columns consist (or car), url; a car name counts as
        its one-letter code. Blank URLs are skipped. Read as utf-8-sig so a file saved by Excel or Numbers works."""
        path = self.path('cars_gfx_web.csv')
        out: Dict[str, str] = {}
        if not os.path.exists(path):
            return out
        with open(path, newline='', encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                r = {(k or '').strip().lower(): (v or '').strip() for k, v in r.items()}
                key = r.get('consist') or r.get('car') or ''
                code = self.car_code(key) or re.sub(r'[^A-Za-z]', '', key).upper()
                if code and r.get('url'):
                    out[code] = r['url']
        return out

    def consist_code(self, leg: Leg) -> str:
        """The leg's consist as one code ('FC', 'LFC'...), default_consist when none is recorded."""
        return ''.join(self.cars_of(leg))

    def consist_image_file(self, code: str) -> Optional[str]:
        """Full-size cropped consist picture (Cars GFX/_Consists/cropped/<code>.png), else the uncropped one."""
        for sub in ('cropped', ''):
            for ext in CAR_IMAGE_EXTS:
                p = self.path(os.path.join(CONSISTS_GFX_DIR, sub, code + ext))
                if os.path.isfile(p):
                    return p
        return None

    def car_image_file(self, code: str) -> Optional[str]:
        """The car's local picture: its one-car consist picture (Cars GFX/_Consists, the newer art) when there is
        one, else Cars GFX/<car name>.png (or .jpg/.jpeg/.gif/.webp); None when neither exists."""
        hit = self.consist_image_file(code)
        if hit:
            return hit
        folder = self.path(CARS_GFX_DIR)
        name = self.car_name(code)
        for ext in CAR_IMAGE_EXTS:
            p = os.path.join(folder, name + ext)
            if os.path.isfile(p):
                return p
        return None

    def car_image_url(self, code: str) -> str:
        """Web image URL of a car or consist code from cars_gfx_web.csv ('' when not set)."""
        return getattr(self, 'car_gfx_web', {}).get(code, '')

    def _img_bb(self, url: str, name: str) -> str:
        tmpl = self.config.get('car_img_bbcode') or DEFAULT_CONFIG['car_img_bbcode']
        return tmpl.replace('{url}', url).replace('{car}', name)

    def leg_consist_img(self, leg: Leg) -> str:
        """BBCode consist picture for a tracker leg line ('' when that consist has no web URL)."""
        code = self.consist_code(leg)
        url = self.car_image_url(code) if code else ''
        return self._img_bb(url, ' + '.join(self.car_name(c) for c in code)) if url else ''

    def thread_cars(self, t: Thread) -> List[str]:
        """Cars a thread is set on, for its picture: car names in its location, in the order named; for a thread
        during a leg with no car named, the leg's cars in running order."""
        out: List[str] = []
        for piece, is_car in self.location_segments(t.location):     # in the order the location names them
            code = self.car_code(piece) if is_car else None
            if code and code not in out:
                out.append(code)
        if t.kind == 'leg':                                           # during a leg: the leg's consist order
            leg = next((l for l in self.legs if l.leg_id == t.leg_id), None)
            leg_cars = self.cars_of(leg) if leg is not None else []
            if not out or (len(out) > 1 and set(out) == set(leg_cars)):
                out = leg_cars
        return out

    def thread_car(self, t: Thread) -> Optional[str]:
        """The one car whose picture goes with the thread: the first of car_image_priority it involves."""
        cars = self.thread_cars(t)
        if not cars:
            return None
        order = [self.car_code(x) for x in self.config.get('car_image_priority', [])]
        order = [c for c in order if c] + list(self.config.get('cars', {}))
        return min(cars, key=lambda c: order.index(c) if c in order else len(order))

    def thread_img_code(self, t: Thread) -> Optional[str]:
        """The car/consist code whose picture goes with a thread (None when none has a web URL).
        Several cars: the consist picture for them in the order named, else in reverse order, else any order
        with a picture; failing that, the one car first in car_image_priority."""
        cars = self.thread_cars(t)
        if len(cars) > 1:
            import itertools
            tries = [''.join(cars), ''.join(reversed(cars))] + [''.join(p) for p in itertools.permutations(cars)]
            for code in tries:
                if self.car_image_url(code):
                    return code
        code = self.thread_car(t)
        return code if code and self.car_image_url(code) else None

    def thread_car_img(self, t: Thread) -> str:
        """The BBCode car picture for the end of a tracker thread line ('' when there is none)."""
        code = self.thread_img_code(t)
        if not code:
            return ''
        return self._img_bb(self.car_image_url(code), ' + '.join(self.car_name(c) for c in code))

    def car_tracks(self) -> Dict[str, List[Leg]]:
        return self._memo('car_tracks', (), self._car_tracks_raw)

    def _car_tracks_raw(self) -> Dict[str, List[Leg]]:
        out: Dict[str, List[Leg]] = {code: [] for code in self.config.get('cars', {})}
        for l in self.legs:
            for code in self.cars_of(l):
                out.setdefault(code, []).append(l)
        return out

    def car_jumps(self):
        """(car, leg it was left by, leg it next leaves on) wherever those places don't match."""
        out = []
        aliases = self.config.get('same_place', [])
        for code, legs in self.car_tracks().items():
            for a, b in zip(legs, legs[1:]):
                if not same_place(a.d.name, b.o.name, aliases):
                    out.append((code, a, b))
        return out

    # -------- short switches
    def switch_pairs(self, same_names: bool = False) -> List[Dict]:
        """Where a car is left at one place and next leaves from a differently written one, e.g. left at
        'Portlock Yard, Norfolk, VA' and picked up at 'Norfolk, VA'. {'a': leg, 'b': leg, 'cars': codes in b's
        running order}. same_names=True gives every consecutive pair, written alike or not: the map may still put
        them apart (an `end:` / `start:` steering point). Measuring them is logmap.LogMap.short_switches."""
        pairs: Dict[Tuple[str, str], Dict] = {}
        for code, legs in self.car_tracks().items():
            for a, b in zip(legs, legs[1:]):
                if a.arr is None or b.dep is None or (not same_names and _norm(a.d.name) == _norm(b.o.name)):
                    continue
                pairs.setdefault((a.leg_id, b.leg_id), {'a': a, 'b': b, 'cars': []})['cars'].append(code)
        out = list(pairs.values())
        for p in out:
            order = self.cars_of(p['b'])
            p['cars'].sort(key=lambda c: order.index(c) if c in order else 99)
        out.sort(key=lambda p: (p['a'].arr.astimezone(timezone.utc), p['a'].leg_id))
        return out

    # -------- Barn shuttles (owner, 6 Dec 2026): a car 24 hrs+ in Washington is taken to The Barn and back by hidden
    # legs. logmap.LogMap.barn_shuttles proposes them; barn_shuttles.csv remembers which were added (key, leg_id)
    # and which you said aren't needed (status no_leg). Keys: 'out:<arriving leg>' and 'back:<leaving leg>'.
    def barn_row(self, key: str) -> Optional[Dict[str, str]]:
        return next((r for r in self.barn_rows if r['key'] == key), None)

    def barn_shuttle_ids(self) -> set:
        """Leg ids of Barn shuttles added from the Short switches tab (and still in the log)."""
        have = {l.leg_id for l in self.legs}
        return {r['leg_id'] for r in self.barn_rows if r['status'] == 'added' and r['leg_id'] in have}

    def barn_links(self) -> Dict[str, str]:
        """Each added shuttle and the leg it belongs with: out -> the arriving leg, back -> the leaving leg. Trips
        use it, so a shuttle rides with that leg's trip instead of making a trip of its own."""
        legs = {l.leg_id: l for l in self.legs}
        out = {}
        for r in self.barn_rows:
            if r['status'] == 'added' and r['leg_id'] in legs:
                nb = r['from_leg'] if r['half'] == 'out' else r['to_leg']
                if nb in legs and self.is_barn_shuttle(legs[r['leg_id']]):
                    out[r['leg_id']] = nb
        return out

    def is_barn_shuttle(self, leg: Leg) -> bool:
        """A leg that can be a Barn shuttle: it starts and ends at the same home city. A row of barn_shuttles.csv whose
        leg was deleted and whose number was given to a new leg later (L142 on 7 Dec 2026: a Pittsburgh to Washington
        Special took the number of a deleted shuttle) must not tie that leg's trip to another (owner, 7 Dec 2026)."""
        return self.is_home(leg.o.name) and self.is_home(leg.d.name) and self.city_of(leg.o.name) == self.city_of(leg.d.name)

    def set_barn(self, key: str, status: Optional[str], **fields):
        """status 'added' (with leg_id...) or 'no_leg'; None forgets the key."""
        self.refresh_if_changed()
        self.barn_rows = [r for r in self.barn_rows if r['key'] != key]
        if status:
            row = {c: '' for c in BARN_COLUMNS}
            row.update({k: str(v) for k, v in fields.items() if k in BARN_COLUMNS})
            row.update(key=key, status=status, decided_on=datetime.now().strftime('%Y-%m-%d %H:%M'))
            self.barn_rows.append(row)
        _write_csv(self.path('barn_shuttles.csv'), BARN_COLUMNS, self.barn_rows)
        self._stamp = self._disk_stamp()
        self._version = getattr(self, '_version', 0) + 1
        self._notify()

    def add_barn_shuttles(self, items: List[Dict]) -> List[Leg]:
        """Add Barn shuttle legs in one save. items: [{'key', 'fields', 'from_leg', 'to_leg', 'half', 'cars'}]."""
        self.refresh_if_changed()
        made = []
        for it in items:
            f = dict(it['fields'])
            f['leg_id'] = self.next_id(f, kind='B')
            leg = Leg(**{c: str(f.get(c, '') or '') for c in COLUMNS})
            self.legs.append(leg)
            made.append(leg)
            self.barn_rows = [r for r in self.barn_rows if r['key'] != it['key']]
            self.barn_rows.append({'key': it['key'], 'status': 'added', 'leg_id': leg.leg_id,
                                   'from_leg': it.get('from_leg', ''), 'to_leg': it.get('to_leg', ''),
                                   'half': it.get('half', ''), 'cars': it.get('cars', ''),
                                   'decided_on': datetime.now().strftime('%Y-%m-%d %H:%M')})
        if made:
            _write_csv(self.path('barn_shuttles.csv'), BARN_COLUMNS, self.barn_rows)
            self._version = getattr(self, '_version', 0) + 1
            self.save(f'add barn shuttles {", ".join(l.leg_id for l in made)}')
        return made

    def switch_decision(self, a: Leg, b: Leg) -> Optional[Dict[str, str]]:
        """Your saved decision for this pair, if the two places are still written as they were."""
        for d in self.switch_decisions:
            if (d['from_leg'], d['to_leg'], d['from_place'], d['to_place']) == (a.leg_id, b.leg_id, a.d.name, b.o.name):
                return d
        return None

    def set_switch_decision(self, a_id: str, b_id: str, decision: Optional[str], note: str = ''):
        """decision='no_leg' to say no move needs logging between these legs; None to undecide."""
        self.refresh_if_changed()
        a, b = self.leg(a_id), self.leg(b_id)
        self.switch_decisions = [d for d in self.switch_decisions if (d['from_leg'], d['to_leg']) != (a_id, b_id)]
        if decision:
            self.switch_decisions.append({'from_leg': a_id, 'to_leg': b_id, 'from_place': a.d.name,
                                          'to_place': b.o.name, 'decision': decision, 'note': note,
                                          'decided_on': datetime.now().strftime('%Y-%m-%d %H:%M')})
        _write_csv(self.path('short_switches.csv'), SWITCH_COLUMNS, self.switch_decisions)
        self._stamp = self._disk_stamp()
        self._notify()

    def switch_leg_fields(self, a: Leg, b: Leg, start: datetime, minutes: int, miles, passengers: str,
                          service: str, consist: str = '', origin_name: str = '', dest_name: str = '',
                          map_via: str = '', hidden: bool = True) -> Dict[str, str]:
        """The new leg's fields for a move from where `a` left the car to where `b` picks it up.
        `start` is an aware datetime; the times are written in each end's local time. origin_name / dest_name
        rename the ends as written (default: as the two legs write them); map_via = hidden map steering."""
        o_name = (origin_name or '').strip() or a.d.name
        d_name = (dest_name or '').strip() or b.o.name
        s = start.astimezone(_tzinfo(station_tz(o_name)))
        e = (start + timedelta(minutes=minutes)).astimezone(_tzinfo(station_tz(d_name)))
        return dict(date=fmt_date(s.date()), service=service,
                    origin=Place(o_name, (s.hour, s.minute, 0)).render('origin'),
                    dest=Place(d_name, (e.hour, e.minute, (e.date() - s.date()).days)).render('dest'),
                    passengers=(passengers or '').strip() or 'EMPTY', miles=fmt_miles(miles),
                    duration=fmt_duration(minutes), consist=consist, map_via=map_via,
                    hidden='1' if hidden else '')

    # -------- timing points (Waypoint studio)
    def timing_time(self, leg: Leg, name: str, t: Optional[Tuple[int, int, int]]) -> Optional[datetime]:
        if t is None:
            return None
        base = parse_date(leg.date)
        return datetime(base.year, base.month, base.day, t[0], t[1],
                        tzinfo=_tzinfo(station_tz(name))) + timedelta(days=t[2])

    def infer_timing(self, leg: Leg, entries: List[Tuple[str, Optional[Tuple[int, int]], Optional[Tuple[int, int]]]]
                     ) -> List[TimingPoint]:
        """[(name, (h, m) arrived or passed, (h, m) left or None)] -> timing points, each time taken as the first
        such clock time (in the point's own time zone) at or after the one before it, starting from departure."""
        base = parse_date(leg.date)
        prev = leg.dep
        out: List[TimingPoint] = []

        def first_after(name, hm, after):
            tz = _tzinfo(station_tz(name))
            for day in range(0, 8):
                t = datetime(base.year, base.month, base.day, hm[0], hm[1], tzinfo=tz) + timedelta(days=day)
                if after is None or t >= after:
                    return day, t
            return 0, datetime(base.year, base.month, base.day, hm[0], hm[1], tzinfo=tz)

        for name, a, d in entries:
            name = (name or '').strip()
            if not name:
                continue
            if a is None and d is None:
                out.append(TimingPoint(name))
                continue
            if a is None:
                a, d = d, None
            ad, at = first_after(name, a, prev)
            arr = (a[0], a[1], ad)
            dep = None
            prev = at
            if d is not None and tuple(d) != tuple(a):
                dd, dt_ = first_after(name, d, at)
                dep = (d[0], d[1], dd)
                prev = dt_
            out.append(TimingPoint(name, arr, dep))
        for q in out:                                      # what the clock times don't say stays with its place
            was = next((p for p in leg.timing_points if self._same_point(p.name, q.name)), None)
            if was is not None:
                q.miles, q.joined = was.miles, was.joined
        return out

    def _same_point(self, a: str, b: str) -> bool:
        if _norm(a) == _norm(b):
            return True
        sa, sb = match_station(a), match_station(b)
        return bool(sa and sb and sa['code'] == sb['code'])

    def timeline(self, leg: Leg, points: Optional[List[TimingPoint]] = None) -> Dict:
        """The leg from departure to arrival through its timing points: per row the times, dwell, runtime from
        the previous departure and whether it's also a Via waypoint in the post; plus totals and problems."""
        pts = leg.timing_points if points is None else points
        rows = [{'kind': 'origin', 'name': leg.o.name, 'arr': None, 'dep': leg.dep, 'point': None}]
        for p in pts:
            arr = self.timing_time(leg, p.name, p.arr)
            dep = self.timing_time(leg, p.name, p.dep) if p.dep is not None else arr
            rows.append({'kind': 'point', 'name': p.name, 'arr': arr, 'dep': dep, 'point': p})
        rows.append({'kind': 'dest', 'name': leg.d.name, 'arr': leg.arr, 'dep': None, 'point': None})
        problems: List[str] = []
        prev, prev_name = None, ''
        moving = dwell = 0.0
        for r in rows:
            r['dwell'] = (int(round((r['dep'] - r['arr']).total_seconds() / 60))
                          if r['kind'] == 'point' and r['arr'] and r['dep'] else None)
            r['in_post'] = r['kind'] == 'point' and any(self._same_point(w.name, r['name']) for w in leg.waypoints)
            at = r['arr'] if r['kind'] != 'origin' else None
            r['run'] = int(round((at - prev).total_seconds() / 60)) if at is not None and prev is not None else None
            if r['kind'] == 'point' and r['arr'] is None:
                problems.append(f'{r["name"]} has no time')
            if r['run'] is not None:
                if r['run'] < 0:
                    problems.append(f'{r["name"]} comes {fmt_duration(-r["run"])} before {prev_name}: check its time')
                else:
                    moving += r['run']
            if r['dwell'] is not None:
                if r['dwell'] < 0:
                    problems.append(f'{r["name"]}: leaves before it arrives')
                elif r['point'].joined:                    # legs made one: the stop is moving time (owner, 26 Dec 2026)
                    moving += r['dwell']
                else:
                    dwell += r['dwell']
            nxt = r['dep'] if r['kind'] != 'dest' else None
            if nxt is not None:
                prev, prev_name = nxt, ('departure' if r['kind'] == 'origin' else r['name'])
        span = int(round((leg.arr - leg.dep).total_seconds() / 60)) if leg.arr and leg.dep else None
        return {'rows': rows, 'moving': int(moving), 'dwell': int(dwell), 'span': span, 'problems': problems}

    def car_status(self) -> List[Dict]:
        rows = []
        for code, legs in self.car_tracks().items():
            last = legs[-1] if legs else None
            rows.append({
                'code': code, 'name': self.car_name(code), 'legs': len(legs),
                'miles': sum(_num(l.miles) for l in legs),
                'minutes': sum(l.minutes for l in legs),
                'mph': (sum(_num(l.miles) for l in legs) / (sum(l.minutes for l in legs) / 60))
                       if sum(l.minutes for l in legs) else None,
                'where': last.d.name if last else '—',
                'since': (fmt_date(last.arr.date()) if last and last.arr else (last.date if last else '')),
                'last_leg': last.leg_id if last else '',
                'first_leg': legs[0].leg_id if legs else '',
                'first_date': legs[0].date if legs else '',
            })
        return rows

    # -------- people
    def person_profile(self, name: str) -> Dict:
        legs = [l for l in self.legs if name in self.people(l)]
        board = {r['name']: r for r in self.leaderboard()}
        mates: Dict[str, int] = {}
        car_miles: Dict[str, float] = {}
        places: Dict[str, int] = {}
        for l in legs:
            for p in self.people(l):
                if p != name and self.together(l, name, p) is not None:
                    mates[p] = mates.get(p, 0) + 1
            for code in self.cars_of(l):
                car_miles[code] = car_miles.get(code, 0) + self.ridden(l, name)[0]
            q = self.part(l, name)
            for pl in ((q and q.on) or l.o.name, (q and q.off) or l.d.name):
                places[self.place_label(pl)] = places.get(self.place_label(pl), 0) + 1
        last = legs[-1] if legs else None
        end = self.part(last, name) if last else None
        return {
            'name': name, 'board': board.get(name, {}), 'legs': legs,
            'first': legs[0] if legs else None, 'last': last,
            'last_seen': ((end and end.off) or last.d.name, fmt_date((end or last).arr.date()) if last.arr else last.date) if last else None,
            'companions': sorted(mates.items(), key=lambda kv: -kv[1]),
            'car_miles': sorted(car_miles.items(), key=lambda kv: -kv[1]),
            'places': sorted(((k, v) for k, v in places.items() if k in self.notable_places()), key=lambda kv: -kv[1]),
        }

    # -------- leaderboards
    def place_label(self, name: str) -> str:
        """One label per place: an Amtrak station's own name, otherwise the place as written."""
        st = match_station(name)
        if st:
            return f'{st["station"]} ({st["code"]}), {st["state"]}'
        return name

    def city_of(self, name: str) -> str:
        name = PLACE_ALIASES.get(name, name)
        parts = [p.strip() for p in name.split(',') if p.strip()]
        if len(parts) >= 2 and re.fullmatch(r'[A-Z]{2}|D\.C\.', parts[-1]):
            return f'{parts[-2]}, {parts[-1].replace("D.C.", "DC")}'
        st = match_station(name)
        if st:
            return f'{st["city"]}, {st["state"]}'
        return name

    def _visit_counts(self, label_fn) -> Dict[str, Tuple[int, int]]:
        arr: Dict[str, int] = {}
        dep: Dict[str, int] = {}
        for l in self.legs:
            k = label_fn(l.o.name)
            dep[k] = dep.get(k, 0) + 1
            k = label_fn(l.d.name)
            arr[k] = arr.get(k, 0) + 1
        return {k: (arr.get(k, 0), dep.get(k, 0)) for k in set(arr) | set(dep)}

    def notable_places(self) -> set:
        """Place labels with at least min_place_visits arrivals, or at least that many departures, in the whole log."""
        n = self.config.get('min_place_visits', 2)
        return {k for k, (a, d) in self._visit_counts(self.place_label).items() if a >= n or d >= n}

    def notable_cities(self) -> set:
        n = self.config.get('min_place_visits', 2)
        return {k.lower() for k, (a, d) in self._visit_counts(self.city_of).items() if a >= n or d >= n}

    def station_board(self) -> List[Dict]:
        rows: Dict[str, Dict] = {}
        for l in self.legs:
            for kind, pl in (('departures', l.o.name), ('arrivals', l.d.name)):
                key = self.place_label(pl)
                r = rows.setdefault(key, {'place': key, 'arrivals': 0, 'departures': 0,
                                          'amtrak': bool(match_station(pl))})
                r[kind] += 1
        for lay in self.long_layovers():
            key = self.place_label(lay.location)
            r = rows.setdefault(key, {'place': key, 'arrivals': 0, 'departures': 0, 'amtrak': bool(match_station(lay.location))})
            r['long_n'] = r.get('long_n', 0) + 1
            r['long_min'] = r.get('long_min', 0) + lay.minutes
        for place, mins in self.parked_minutes().items():
            rows.setdefault(place, {'place': place, 'arrivals': 0, 'departures': 0, 'amtrak': False})['parked_min'] = mins
        notable = self.notable_places()
        out = sorted((r for r in rows.values() if r['place'] in notable),
                     key=lambda r: (-(r['arrivals'] + r['departures']), -r['arrivals'], r['place']))
        for i, r in enumerate(out, 1):
            r['rank'], r['total'] = i, r['arrivals'] + r['departures']
            r.setdefault('long_n', 0)
            r.setdefault('long_min', 0)
            r.setdefault('parked_min', 0)
        return out

    @staticmethod
    def route_name(service: str) -> str:
        if 'night owl' in service.lower():
            return 'Northeast Regional "Night Owl"'
        s = re.sub(r'No\.\s*\d+\s*', '', service)
        s = re.sub(r'\(.*?\)', '', s)
        s = re.sub(r'["“][^"”]*["”]|\'[^\']*\'', '', s)
        return ' & '.join(p.strip() for p in s.split('&') if p.strip()) or service

    def route_board(self) -> List[Dict]:
        rows: Dict[str, Dict] = {}
        for l in self.legs:
            if not l.train_numbers:
                continue
            r = rows.setdefault(self.route_name(l.service), {'route': self.route_name(l.service), 'legs': 0,
                                                              'miles': 0.0, 'trains': set()})
            r['legs'] += 1
            r['miles'] += _num(l.miles)
            r['trains'].update(l.train_numbers)
        out = sorted(rows.values(), key=lambda r: (-r['miles'], -r['legs'], r['route']))
        for i, r in enumerate(out, 1):
            r['rank'] = i
            r['trains'] = ', '.join(sorted(r['trains'], key=int))
        return out

    def pair_board(self) -> List[Dict]:
        rows: Dict[Tuple[str, str], Dict] = {}
        notable = self.notable_cities()
        for l in self.legs:
            a, b = self.city_of(l.o.name), self.city_of(l.d.name)
            if a.lower() == b.lower():
                continue                         # moves inside one city aren't a pair
            if a.lower() not in notable or b.lower() not in notable:
                continue                         # both ends must be places the cars use repeatedly
            key = tuple(sorted([a, b], key=str.lower))
            r = rows.setdefault(key, {'pair': f'{key[0]} ↔ {key[1]}', 'legs': 0, 'miles': 0.0})
            r['legs'] += 1
            r['miles'] += _num(l.miles)
        out = sorted(rows.values(), key=lambda r: (-r['legs'], -r['miles'], r['pair']))
        for i, r in enumerate(out, 1):
            r['rank'] = i
        return out

    # -------- operators
    def operator_of(self, leg: Leg) -> str:
        """'No. 67 Northeast Regional' and 'Amtrak Switching' -> Amtrak; 'Norfolk Southern No. I73' -> Norfolk Southern;
        'BNSF V-BIRDEN' -> BNSF (a bare train symbol, TRAIN_SYMBOL, ends the railroad's name).
        Joint moves ('Norfolk Southern/NJ Transit') count for the first railroad named."""
        s = leg.service.strip()
        if s.startswith('No.') or s.lower().startswith('amtrak'):
            name = 'Amtrak'
        else:
            name = re.split(r'\s+(?:No\.|Special\b|Switching\b|Turn\b)|\s+["“]|\s+Z\s|\s+(?=' + TRAIN_SYMBOL
                            + r'(?![\w-]))', s.split('/')[0])[0].strip() or s
        return self.config.get('operator_aliases', {}).get(name, name)

    def operator_board(self) -> List[Dict]:
        rows: Dict[str, Dict] = {}
        for l in self.legs:
            op = self.operator_of(l)
            r = rows.setdefault(op, {'operator': op, 'legs': 0, 'miles': 0.0, 'minutes': 0})
            r['legs'] += 1
            r['miles'] += _num(l.miles)
            r['minutes'] += l.minutes
        out = sorted(rows.values(), key=lambda r: (-r['miles'], -r['legs'], r['operator']))
        for i, r in enumerate(out, 1):
            r['rank'] = i
            r['mph'] = r['miles'] / (r['minutes'] / 60) if r['minutes'] else None
        return out

    # -------- time at stations
    def long_layovers(self, notable_only: bool = False) -> List[Layover]:
        """Counted layovers of at least long_layover_minutes, longest first."""
        limit = self.config.get('long_layover_minutes', 60)
        out = [l for l in self.layovers() if l.counts and l.minutes >= limit]
        if notable_only:
            notable = self.notable_places()
            out = [l for l in out if self.place_label(l.location) in notable]
        return sorted(out, key=lambda l: -l.minutes)

    def parked_minutes(self) -> Dict[str, float]:
        """Per place: wall-clock time a car sat there between its own legs, outside counted layovers
        (several cars parked together count once)."""
        counted = {(l.from_leg, l.to_leg) for l in self.layovers() if l.counts}
        spans: Dict[str, List[Tuple[datetime, datetime]]] = {}
        aliases = self.config.get('same_place', [])
        for code, legs in self.car_tracks().items():
            for a, b in zip(legs, legs[1:]):
                if a.arr is None or b.dep is None or b.dep <= a.arr or (a.leg_id, b.leg_id) in counted:
                    continue
                if not same_place(a.d.name, b.o.name, aliases):
                    continue
                spans.setdefault(self.place_label(a.d.name), []).append((a.arr, b.dep))
        out = {}
        for place, iv in spans.items():
            iv.sort()
            total, (cs, ce) = 0.0, iv[0]
            for s_, e_ in iv[1:]:
                if s_ <= ce:
                    ce = max(ce, e_)
                else:
                    total += (ce - cs).total_seconds() / 60
                    cs, ce = s_, e_
            total += (ce - cs).total_seconds() / 60
            out[place] = total
        return out

    # -------- trips
    def is_home(self, name: str) -> bool:
        homes = {h.lower() for h in self.config.get('home_cities', [])}
        return self.city_of(name).lower().replace('d.c.', 'dc') in homes

    def trips(self) -> List[Dict]:
        """A trip: the legs (and the layovers between them) from leaving Philadelphia or Washington until the
        cars get back to either. Each car's legs chain together until it reaches home; cars sharing legs
        share the trip."""
        key = (self._version, tuple((n['name'], n['legs']) for n in self.trip_names), tuple(sorted((self.config.get('trip_joins') or {}).items())),
               self.config.get('trip_join_hours'))
        if getattr(self, '_trip_key', None) == key:
            return self._trip_cache
        parent = {l.leg_id: l.leg_id for l in self.legs}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for code, legs in self.car_tracks().items():
            for a, b in zip(legs, legs[1:]):
                if not self.is_home(a.d.name):
                    parent[find(b.leg_id)] = find(a.leg_id)
        for lid, nb in self.barn_links().items():        # a Barn shuttle rides with its arriving / leaving leg
            if lid in parent and nb in parent:
                parent[find(lid)] = find(nb)
        groups: Dict[str, List[Leg]] = {}
        for l in self.legs:
            groups.setdefault(find(l.leg_id), []).append(l)
        groups, main_of, carried, before = self._carried_on(*self._no_switch_trips(*self._untangled(groups)))
        changes = self.mid_trip_changes()
        trips = []
        for legs in sorted(groups.values(), key=lambda g: (g[0].dep or datetime.max.replace(tzinfo=timezone.utc))):
            first, last = legs[0], legs[-1]
            cars: List[str] = []
            for l in legs:
                for c in self.cars_of(l):
                    if c not in cars:
                        cars.append(c)
            people: List[str] = []
            for l in legs:
                for p in self.people(l):
                    if p not in people:
                        people.append(p)
            places = [self.city_of(first.o.name)]
            for l in legs:
                c = self.city_of(l.d.name)
                if c != places[-1]:
                    places.append(c)
            moving = sum(l.minutes for l in legs)
            miles = sum(_num(l.miles) for l in legs)
            span = ((last.arr - first.dep).total_seconds() / 60) if first.dep and last.arr else moving
            ids = {l.leg_id for l in legs}
            trips.append({
                'legs': legs, 'first': first, 'last': last, 'cars': cars, 'people': people, 'places': places,
                'miles': miles, 'moving': moving, 'minutes': span,
                'mph': miles / (moving / 60) if moving else None,
                'from_home': self.is_home(first.o.name), 'to_home': self.is_home(last.d.name),
                'changes': [c for c in changes if c['to_leg'] in ids or c['from_leg'] in ids],
                'carried': carried.get(first.leg_id, []), 'before': before.get(first.leg_id, ''),
            })
        number = {l.leg_id: i for i, t in enumerate(trips) for l in t['legs']}
        for t in trips:                                    # 'of': the trip its cars came from or went on in (index), None for most
            t['of'] = number.get(main_of.get(t['first'].leg_id))
        # names stick to the trip that still holds most of the legs they were given to
        claims = []
        for n in self.trip_names:
            ids = {x for x in n['legs'].split(';') if x}
            for ti, t in enumerate(trips):
                overlap = len(ids & {l.leg_id for l in t['legs']})
                if overlap:                      # a trip with another joined to it keeps its own name, however long the other
                    claims.append((overlap + (1000 if t['carried'] and t['first'].leg_id in ids else 0), ti, n['name']))
        taken_trips, taken_names = set(), set()
        for overlap, ti, name in sorted(claims, reverse=True):
            if ti in taken_trips or name in taken_names:
                continue
            trips[ti]['name'] = name
            taken_trips.add(ti)
            taken_names.add(name)
        moves = {l.leg_id for l in self.legs if self.leg_kind(l) != 'L'}        # the name of a trip that was only a switching move
        self._orphan_trip_names = [n['name'] for n in self.trip_names if n['name'] not in taken_names
                                   and not {x for x in n['legs'].split(';') if x} <= moves
                                   and not any({x for x in n['legs'].split(';') if x} <= {l.leg_id for l in t['legs']} for t in trips if t['carried'])]
        for i, t in enumerate(trips, 1):
            t['id'] = f'T{i:02d}'
            t.setdefault('name', '')
            t['status'] = ('complete' if t['from_home'] and t['to_home'] else
                           'under way' if t['from_home'] else 'started away from home')
            if t['of'] is not None and t['status'] != 'complete':        # its cars went on in the trip it was split from, or came from it
                t['status'] = f'{"joined" if t["from_home"] else "left"} T{t["of"] + 1:02d}'
        self._trip_cache, self._trip_key = trips, key
        return trips

    def _carried_on(self, groups: Dict[str, List[Leg]], main_of: Dict[str, str]):
        """A run straight from one home city to the other, setting off soon after a trip got back, is the end of that trip and not one
        of its own (owner, 25 Dec 2026, on the ride to Philadelphia 49 minutes after Cincinnati to Washington). It has to have
        one of the same cars and people, and to leave within config "trip_join_hours" (4). By hand: config "trip_joins",
        {first leg: 'yes' | 'no'}, for any trip that starts where the one before it ended.
        Returns the groups, main_of, {first leg of a trip: [first leg of each part joined to it]} and {first leg of a trip:
        first leg of the trip it could carry on from}."""
        hand, hours = self.config.get('trip_joins') or {}, float(self.config.get('trip_join_hours', 4))
        order = {l.leg_id: i for i, l in enumerate(self.legs)}
        out: List[List[Leg]] = []
        carried: Dict[str, List[str]] = {}
        before: Dict[str, str] = {}
        self._trip_auto: Dict[str, bool] = {}
        for g in sorted(groups.values(), key=lambda g: order[g[0].leg_id]):
            real = [l for l in g if self.leg_kind(l) == 'L'] or g
            f, prev = real[0], None
            for r in out:
                z = max((l for l in r if self.leg_kind(l) == 'L' and l.arr), key=lambda l: l.arr, default=None)
                if z is not None and f.dep and z.arr <= f.dep and set(self.cars_of(z)) & set(self.cars_of(f)) and self.city_of(z.d.name) == self.city_of(f.o.name) \
                        and (prev is None or z.arr > prev[0].arr):
                    prev = (z, r)
            auto = bool(prev) and g[0].leg_id not in main_of and self.city_of(f.o.name) != self.city_of(real[-1].d.name) \
                and all(self.is_home(x) for l in real for x in (l.o.name, l.d.name)) \
                and (f.dep - prev[0].arr).total_seconds() <= hours * 3600 and bool(set(self.people(prev[0])) & set(self.people(f)))
            self._trip_auto[f.leg_id] = auto
            if prev and (hand.get(f.leg_id) == 'yes' if hand.get(f.leg_id) else auto):
                carried.setdefault(prev[1][0].leg_id, []).append(f.leg_id)
                main_of.pop(g[0].leg_id, None)
                prev[1].extend(g)
                prev[1].sort(key=lambda l: order[l.leg_id])
                continue
            if prev and (f.dep - prev[0].arr).total_seconds() <= 86400:        # worth offering
                before[g[0].leg_id] = prev[1][0].leg_id
            out.append(g)
        return {g[0].leg_id: g for g in out}, main_of, carried, before

    def set_trip_join(self, leg_id: str, join: bool):
        """Whether the trip starting with this leg (its first that isn't a switch) is the rest of the trip before it."""
        self.refresh_if_changed()
        self.trips()
        d = dict(self.config.get('trip_joins') or {})
        if bool(join) == self._trip_auto.get(leg_id, False):
            d.pop(leg_id, None)
        else:
            d[leg_id] = 'yes' if join else 'no'
        self.config['trip_joins'] = d
        self.save_config()

    def trip_joins(self, t: Dict) -> Dict:
        """For the trip pages: {'parts': [{'leg', 'text'}] joined to this trip, 'before': {'leg', 'label'} it could be joined to, or None}."""
        name = lambda i: f'{self.no(i)} {self.leg(i).o.name} → {self.leg(i).d.name}'
        first = next((l for l in t['legs'] if self.leg_kind(l) == 'L'), t['first']).leg_id
        b = self.trip_of(t['before']) if t.get('before') else None
        return {'parts': [{'leg': i, 'text': name(i)} for i in t.get('carried', [])], 'before': {'leg': first, 'label': self.trip_label(b)} if b else None}

    def _no_switch_trips(self, groups: Dict[str, List[Leg]], main_of: Dict[str, str]) -> Tuple[Dict[str, List[Leg]], Dict[str, str]]:
        """Short switches and Barn shuttles never make a trip of their own (owner, 25 Dec 2026). A group of nothing else joins the
        trip nearest in time that has one of its cars, the one they leave on next if two are as near; with none within a day,
        those legs are in no trip."""
        real = [g for g in groups.values() if any(self.leg_kind(l) == 'L' for l in g)]
        gone = [g for g in groups.values() if not any(self.leg_kind(l) == 'L' for l in g)]
        if not gone:
            return groups, main_of
        first = {id(g): g[0].leg_id for g in real}
        joined: List[Tuple[List[Leg], List[Leg]]] = []
        for g in gone:
            cars, best = {c for l in g for c in self.cars_of(l)}, None
            if g[0].dep is None or g[-1].arr is None:
                continue
            for r in real:
                for l in r:
                    if l.dep is None or l.arr is None or not cars & set(self.cars_of(l)):
                        continue
                    before = l.dep < g[0].dep
                    gap = max(0.0, ((g[0].dep - l.arr) if before else (l.dep - g[-1].arr)).total_seconds())
                    if gap <= 86400 and (best is None or (gap, before) < best[:2]):
                        best = (gap, before, r)
            if best:
                joined.append((best[2], g))
        order = {l.leg_id: i for i, l in enumerate(self.legs)}
        for r, g in joined:
            r += g
            r.sort(key=lambda l: order[l.leg_id])
        return {r[0].leg_id: r for r in real}, {r[0].leg_id: main_of[first[id(r)]] for r in real if first[id(r)] in main_of}

    def _untangled(self, groups: Dict[str, List[Leg]]) -> Tuple[Dict[str, List[Leg]], Dict[str, str]]:
        """Trips whose cars were swapped on the way, taken apart (owner, 24 Dec 2026: RC and LF met in New York, LRF went on, C went
        home). Where a group's legs branch (cars of one leg go on in two, or of two in one), the trip is the one of the person
        with the most miles in it: their legs, and the cars' moves between them without passengers. The other legs make trips of
        their own, taken apart the same way. Returns the groups and, for the first leg of each split off, a leg of the main one."""
        links, main_of, out = self.barn_links(), {}, {}
        ever: Dict[str, float] = {}
        for l in self.legs:
            for p in self.people(l):
                ever[p] = ever.get(p, 0.0) + self.ridden(l, p)[0]
        nxt: Dict[str, set] = {}
        prv: Dict[str, set] = {}
        for legs in self.car_tracks().values():
            legs = [l for l in legs if l.leg_id not in links]
            for a, b in zip(legs, legs[1:]):
                if not self.is_home(a.d.name):
                    nxt.setdefault(a.leg_id, set()).add(b.leg_id)
                    prv.setdefault(b.leg_id, set()).add(a.leg_id)

        def pull(legs: List[Leg]) -> List[List[Leg]]:
            ids = {l.leg_id for l in legs}
            go = {i: nxt.get(i, set()) & ids for i in ids}
            come = {i: prv.get(i, set()) & ids for i in ids}
            if all(len(go[i]) <= 1 and len(come[i]) <= 1 for i in ids):
                return [legs]
            miles: Dict[str, float] = {}
            for l in legs:
                for p in self.people(l):
                    miles[p] = miles.get(p, 0.0) + self.ridden(l, p)[0]
            if not miles:
                return [legs]
            lead = min(miles, key=lambda p: (-miles[p], -ever.get(p, 0.0), p))          # (ranks() would go round in circles)
            main = [l for l in legs if lead in self.people(l)]
            by = {l.leg_id: l for l in legs}

            def clear(l):                                   # doesn't run while the main one does
                return all(l.dep is None or l.arr is None or m.dep is None or m.arr is None or l.arr <= m.dep or m.arr <= l.dep for m in main)
            grew = True
            while grew:                                     # moves without the lead: between two of theirs, or the same cars on or before
                grew = False
                have = {l.leg_id for l in main}
                for l in legs:
                    if l.leg_id in have or not clear(l):
                        continue
                    a, b = come[l.leg_id], go[l.leg_id]
                    same = lambda i: set(self.cars_of(by[i])) == set(self.cars_of(l))
                    if (a and b and a <= have and b <= have) or (not b and len(a) == 1 and a <= have and same(next(iter(a)))) \
                            or (not a and len(b) == 1 and b <= have and same(next(iter(b)))):
                        main.append(l)
                        grew = True
                        break
            have = {l.leg_id for l in main}
            rest = [l for l in legs if l.leg_id not in have]
            parts, seen = [[l for l in legs if l.leg_id in have]], set()
            for l in rest:
                if l.leg_id in seen:
                    continue
                bunch, todo = set(), [l.leg_id]
                while todo:
                    i = todo.pop()
                    if i not in bunch:
                        bunch.add(i)
                        todo += [j for j in go[i] | come[i] if j not in have and j not in bunch]
                seen |= bunch
                part = [x for x in rest if x.leg_id in bunch]
                for p in pull(part):
                    main_of[p[0].leg_id] = parts[0][0].leg_id
                    parts.append(p)
            return parts
        order = {l.leg_id: i for i, l in enumerate(self.legs)}
        for key, legs in groups.items():
            shuttles = [l for l in legs if l.leg_id in links]
            parts = pull([l for l in legs if l.leg_id not in links]) if len(legs) > 2 else [legs]
            if len(parts) == 1:
                out[key] = legs
                continue
            for l in shuttles:                              # a Barn shuttle stays with its leg
                home = next((p for p in parts if any(x.leg_id == links[l.leg_id] for x in p)), parts[0])
                first = home[0].leg_id
                home.append(l)
                home.sort(key=lambda x: order[x.leg_id])
                if first in main_of:
                    main_of[home[0].leg_id] = main_of[first]
            for p in parts:
                out[p[0].leg_id] = p
        return out, main_of

    def mid_trip_changes(self) -> List[Dict]:
        """Cars cut from or added to the consist somewhere other than a home station."""
        out, seen = [], set()
        for code, legs in self.car_tracks().items():
            for a, b in zip(legs, legs[1:]):
                if (a.leg_id, b.leg_id) in seen or self.is_home(a.d.name):
                    continue
                seen.add((a.leg_id, b.leg_id))
                ca, cb = self.cars_of(a), self.cars_of(b)
                for c in ca:
                    if c not in cb:
                        out.append({'kind': 'cut', 'car': c, 'place': a.d.name, 'from_leg': a.leg_id, 'to_leg': b.leg_id})
                for c in cb:
                    if c not in ca:
                        out.append({'kind': 'added', 'car': c, 'place': a.d.name, 'from_leg': a.leg_id, 'to_leg': b.leg_id})
        return out

    def set_trip_name(self, trip_id: str, name: str):
        """Name a trip (empty name removes it). Saved in trip_names.csv with the trip's legs."""
        self.refresh_if_changed()
        trip = next((t for t in self.trips() if t['id'] == trip_id), None)
        if trip is None:
            raise KeyError(trip_id)
        name = (name or '').strip()
        old = trip.get('name', '')
        self.trip_names = [n for n in self.trip_names if n['name'] not in (old, name)]
        if name:
            self.trip_names.append({'name': name, 'legs': ';'.join(l.leg_id for l in trip['legs'])})
        _write_csv(self.path('trip_names.csv'), TRIP_NAME_COLUMNS, self.trip_names)
        self._stamp = self._disk_stamp()
        self._notify()

    def trip_label(self, t: Dict) -> str:
        return f'{t["id"]} · {t["name"]}' if t.get('name') else t['id']

    def trip_of(self, leg_id: str) -> Optional[Dict]:
        for t in self.trips():
            if any(l.leg_id == leg_id for l in t['legs']):
                return t
        return None

    # -------- quick fills
    def quick_fills(self, from_name: str = '') -> List[Dict]:
        """Regular trains among the quick_cities (Philadelphia, Washington, New York), from your own history:
        one entry per train number and direction, filled from its most recent run."""
        cities = {c.lower() for c in self.config.get('quick_cities', [])}
        groups: Dict[Tuple, Dict] = {}
        for l in self.legs:
            if not l.train_numbers:
                continue
            a, b = self.city_of(l.o.name), self.city_of(l.d.name)
            if a.lower() not in cities or b.lower() not in cities or a.lower() == b.lower():
                continue
            key = (tuple(l.train_numbers), a.lower(), b.lower())
            g = groups.setdefault(key, {'count': 0})
            g['count'] += 1
            g['leg'] = l                                   # legs are in date order, so this ends as the latest
            g['from_city'], g['to_city'] = a, b
        out = []
        for key, g in groups.items():
            l = g['leg']
            if from_name and self.city_of(from_name).lower() != key[1]:
                continue
            so, sd = match_station(l.o.name), match_station(l.d.name)
            out.append({
                'label': f'{self.route_name(l.service)} {"/".join(key[0])} · '
                         f'{so["code"] if so else g["from_city"]}→{sd["code"] if sd else g["to_city"]} · '
                         f'{fmt_hhmm(l.o.time)}',
                'count': g['count'], 'service': l.service, 'origin': l.o, 'dest': l.d, 'miles': l.miles,
                'last_date': l.date})
        out.sort(key=lambda q: (-q['count'], q['label']))
        return out

    # -------- records
    def records(self) -> List[Dict]:
        """Each record: title, then the top three as (value text, detail, leg_id or trip id)."""
        recs: List[Dict] = []

        def add(title, rows, note=''):
            rows = [r for r in rows if r]
            if rows:
                recs.append({'title': title, 'rows': rows[:3], 'note': note})

        def legrow(l, value):
            return {'value': value, 'detail': f'{l.date} · {l.o.name} → {l.d.name} · {l.service}', 'leg': l.leg_id}
        legs = [l for l in self.legs if l.dep is not None]
        add('Longest leg (distance)', [legrow(l, f'{_num(l.miles):,.0f} mi') for l in
                                       sorted(legs, key=lambda l: -_num(l.miles))])
        add('Longest leg (time)', [legrow(l, fmt_duration(l.minutes)) for l in sorted(legs, key=lambda l: -l.minutes)])
        fast = [l for l in legs if l.mph and _num(l.miles) >= 20]
        add('Fastest leg', [legrow(l, f'{l.mph:.1f} mph') for l in sorted(fast, key=lambda l: -l.mph)],
            'legs of 20 miles or more')
        add('Slowest leg', [legrow(l, f'{l.mph:.1f} mph') for l in sorted(fast, key=lambda l: l.mph)],
            'legs of 20 miles or more')
        add('Most people aboard', [legrow(l, f'{len(self.people(l))} people') for l in
                                   sorted(legs, key=lambda l: -len(self.people(l)))])

        def night_key(l):                 # 00:00–04:59 counts as late night, after 23:59
            h, m = l.o.time[0], l.o.time[1]
            return (h + 24 if h < 5 else h) * 60 + m
        timed = [l for l in legs if l.o.time]
        add('Latest departure', [legrow(l, fmt_hhmm(l.o.time)) for l in sorted(timed, key=lambda l: -night_key(l))],
            'times from midnight to 0459 count as the latest of the night')
        add('Earliest departure', [legrow(l, fmt_hhmm(l.o.time)) for l in sorted(timed, key=night_key)],
            'from 0500 on')

        trips = self.trips()
        def triprow(t, value):
            return {'value': value, 'detail': f'{t["first"].date} – {t["last"].date} · ' + ' → '.join(t['places'][:6])
                    + (' …' if len(t['places']) > 6 else ''), 'trip': t['id'], 'name': t.get('name', '')}
        add('Longest trip (distance)', [triprow(t, f'{t["miles"]:,.0f} mi') for t in sorted(trips, key=lambda t: -t['miles'])])
        add('Longest trip (time)', [triprow(t, fmt_duration(t['minutes'])) for t in sorted(trips, key=lambda t: -t['minutes'])])
        multi = [t for t in trips if len(t['legs']) >= 2 and t['mph']]
        add('Fastest trip', [triprow(t, f'{t["mph"]:.1f} mph') for t in sorted(multi, key=lambda t: -t['mph'])],
            'trips of two legs or more, by moving speed')
        add('Most legs in a trip', [triprow(t, f'{len(t["legs"])} legs') for t in sorted(trips, key=lambda t: -len(t['legs']))])

        days: Dict[str, Dict] = {}
        for l in self.legs:
            d = days.setdefault(l.date, {'miles': 0.0, 'legs': 0, 'first': l})
            d['miles'] += _num(l.miles)
            d['legs'] += 1
        def dayrow(date, value):
            return {'value': value, 'detail': date, 'leg': days[date]['first'].leg_id}
        add('Most miles in a day', [dayrow(d, f'{v["miles"]:,.0f} mi') for d, v in
                                    sorted(days.items(), key=lambda kv: -kv[1]['miles'])], 'by leg date')
        add('Most legs in a day', [dayrow(d, f'{v["legs"]} legs') for d, v in
                                   sorted(days.items(), key=lambda kv: -kv[1]['legs'])], 'by leg date')

        lays = [l for l in self.layovers() if l.counts]
        add('Longest counted layover', [{'value': fmt_duration(l.minutes),
                                         'detail': f'{l.arr.strftime("%m.%d.%y")} · {l.location} · {self.no(l.from_leg)} → {self.no(l.to_leg)}',
                                         'leg': l.to_leg} for l in sorted(lays, key=lambda l: -l.minutes)])
        stays = []
        for code, cl in self.car_tracks().items():
            for a, b in zip(cl, cl[1:]):
                if a.arr and b.dep and b.dep > a.arr:
                    stays.append((b.dep - a.arr, code, a, b))
        stays.sort(key=lambda x: -x[0].total_seconds())
        add('Longest a car sat in one place', [{'value': fmt_duration(s[0].total_seconds() / 60),
                                                'detail': f'{self.car_name(s[1])} at {s[2].d.name} · {s[2].date} → {s[3].date}',
                                                'leg': s[3].leg_id} for s in stays])

        dates = sorted({parse_date(l.date) for l in self.legs})
        streaks, run = [], [dates[0]] if dates else []
        for d in dates[1:]:
            if (d - run[-1]).days == 1:
                run.append(d)
            else:
                streaks.append(run)
                run = [d]
        if run:
            streaks.append(run)
        streaks.sort(key=lambda r: -len(r))
        add('Most days in a row with a move', [{'value': f'{len(r)} days', 'detail': f'{fmt_date(r[0])} – {fmt_date(r[-1])}',
                                                'leg': next(l.leg_id for l in self.legs if parse_date(l.date) == r[0])}
                                               for r in streaks])
        months: Dict[str, float] = {}
        for l in self.legs:
            d = parse_date(l.date)
            months[d.strftime('%B %Y')] = months.get(d.strftime('%B %Y'), 0) + _num(l.miles)
        add('Busiest month', [{'value': f'{v:,.0f} mi', 'detail': m} for m, v in sorted(months.items(), key=lambda kv: -kv[1])])
        return recs

    # -------- consists by month
    def months(self) -> List[str]:
        out: List[str] = []
        for l in self.legs:
            d = parse_date(l.date)
            m = f'{d.year}-{d.month:02d}'
            if m not in out:
                out.append(m)
        return out

    def consist_board(self, month: Optional[str] = None, ordered: bool = False) -> List[Dict]:
        """Consists ranked by hours running with them (leg durations) in a month ('2025-06'), or all months.
        ordered=False: ABC and CBA are the same consist, ACB is another (owner, 25 Dec 2026; mirrored_consists)."""
        rows: Dict[str, Dict] = {}
        way = {} if ordered else mirrored_consists((''.join(self.cars_of(l)), l.minutes) for l in self.legs
                                                   if not month or l.date[6:8] + l.date[:2] == month[2:4] + month[5:7])
        for l in self.legs:
            d = parse_date(l.date)
            if month and f'{d.year}-{d.month:02d}' != month:
                continue
            cars = self.cars_of(l)
            key = way.get(''.join(cars), ''.join(cars))
            r = rows.setdefault(key, {'consist': key, 'names': ' + '.join(self.car_name(c) for c in key) if not ordered
                                      else ' › '.join(self.car_name(c) for c in key),
                                      'cars': len(cars), 'minutes': 0, 'legs': 0, 'miles': 0.0, 'assumed': 0})
            r['minutes'] += l.minutes
            r['legs'] += 1
            r['miles'] += _num(l.miles)
            r['assumed'] += 0 if l.consist else 1
        total = sum(r['minutes'] for r in rows.values()) or 1
        out = sorted(rows.values(), key=lambda r: (-r['minutes'], -r['miles'], r['consist']))
        for i, r in enumerate(out, 1):
            r['rank'] = i
            r['share'] = r['minutes'] / total
        return out

    # -------- automatic choices for new legs
    def previous_leg(self, before: Leg) -> Optional[Leg]:
        legs = [l for l in self.legs if l.dep is not None and l is not before]
        prior = [l for l in legs if before.dep is None or l.dep <= before.dep]
        return prior[-1] if prior else None

    def station_for(self, leg: Leg, which: str) -> Optional[Dict[str, str]]:
        """Amtrak station for a leg's origin ('o') or dest ('d'). A plain 'Boston, MA' takes the
        specific station the car was at just before (or goes to just after), if there is one."""
        place = leg.o if which == 'o' else leg.d
        st = match_station(place.name)
        if st is None:
            return None
        try:
            i = self.legs.index(leg)
        except ValueError:
            i = None
        if i is not None and place.name.count(',') == 1:
            nb = self.legs[i - 1].d.name if which == 'o' and i > 0 else (
                self.legs[i + 1].o.name if which == 'd' and i + 1 < len(self.legs) else '')
            if nb and nb.count(',') >= 2 and place_key(nb) == place_key(place.name):
                return match_station(nb)   # the car was at a specific spot (Back Bay, or a yard: no station)
        nums = leg.train_numbers
        if nums and place.name.count(',') == 1 and not any((t, st['code']) in self.calls for t in nums):
            # 'Burbank, CA' for a train that calls at the airport's station only
            return next((r for r in _STATIONS if (r['city'], r['state']) == (st['city'], st['state']) and station_label(st) == place.name
                         and any((t, r['code']) in self.calls for t in nums)), st)
        return st

    def schedule_asm_date(self, leg: Leg) -> Optional[str]:
        """The train's start date from Amtrak's timetable: the run whose scheduled departure from this
        station is nearest to when the car actually left (late is likelier than early)."""
        nums = leg.train_numbers
        st = self.station_for(leg, 'o')
        if not nums or not st or leg.o.time is None:
            return None
        opts = self.schedule.get((nums[0], st['code']))
        if not opts:
            return None
        t = leg.o.hold or leg.o.time
        base = parse_date(leg.date)
        actual = datetime(base.year, base.month, base.day) + timedelta(days=t[2], hours=t[0], minutes=t[1])
        best = None
        for sched_min, day in opts:
            for extra in (0, 1):            # a late train can slip past midnight
                start = actual.date() - timedelta(days=day + extra)
                sched = datetime(start.year, start.month, start.day) + timedelta(days=day, minutes=sched_min)
                delay = (actual - sched).total_seconds() / 60
                if delay < -360:            # timetables shift between years; allow a few hours 'early'
                    continue
                score = delay if delay >= 0 else -2 * delay
                if best is None or score < best[0]:
                    best = (score, start)
        return fmt_date(best[1]) if best else None

    def guess_asm_date(self, leg: Leg) -> str:
        nums = leg.train_numbers
        if not nums:
            return ''
        from_sched = self.schedule_asm_date(leg)
        if from_sched:
            return from_sched
        prev = self.previous_leg(leg)
        if prev and prev.train_numbers == nums and prev.asm_date and place_key(prev.d.name) == place_key(leg.o.name):
            return prev.asm_date
        offsets = []
        for l in self.legs:
            if l is leg or l.train_numbers != nums or not l.asm_date:
                continue
            if place_key(l.o.name) == place_key(leg.o.name):
                offsets.append((parse_date(l.asm_date) - parse_date(l.date)).days)
        off = max(set(offsets), key=offsets.count) if offsets else 0
        return fmt_date(parse_date(leg.date) + timedelta(days=off))

    def suggest_miles(self, origin_name: str, dest_name: str) -> Optional[str]:
        for l in reversed(self.legs):
            if l.o.name == origin_name and l.d.name == dest_name:
                return fmt_miles(l.miles)
        return None

    # -------- checks
    def check(self) -> List[Dict]:
        issues: List[Dict] = []

        def add(level, leg_id, msg, fix=None, fld=None):
            issues.append({'level': level, 'leg': leg_id, 'message': msg, 'fix': fix, 'field': fld})

        roster_count: Dict[str, int] = {}
        for l in self.legs:
            for p in self.people(l):
                roster_count[p] = roster_count.get(p, 0) + 1
        common = [p for p, n in roster_count.items() if n > 1]

        legs = self.legs
        barn_ids = self.barn_shuttle_ids()
        for i, l in enumerate(legs):
            for p in l.problems:
                add('error', l.leg_id, p)
            try:
                parse_date(l.date)
            except Exception:
                add('error', l.leg_id, f'date "{l.date}" is not MM.DD.YY')
            o, d = l.o, l.d
            if o.time is None or (d.time is None and not l.duration):
                add('error', l.leg_id, 'missing a (HHMM) time')
            if not re.search(r'\(\d{4}', l.origin + l.dest) and (o.time or d.time):
                add('warn', l.leg_id, 'a time is missing its brackets', 'write times as (HHMM)')
            # duration vs clock (time-zone aware)
            if l.dep is not None and d.time is not None:
                stated = parse_duration(l.duration)
                actual = elapsed_minutes(l)
                alts = {actual}
                for kw in ({'use_hold_origin': True}, {'use_hold_dest': True},
                           {'use_hold_origin': True, 'use_hold_dest': True}):
                    try:
                        alts.add(elapsed_minutes(l, **kw))
                    except Exception:
                        pass
                if stated is None:
                    add('warn', l.leg_id, 'no duration', fmt_duration(actual), 'duration')
                elif stated not in alts:
                    tzd = ''
                    if o.tz != d.tz:
                        tzd = f' ({o.tz.split("/")[1].replace("_", " ")} → {d.tz.split("/")[1].replace("_", " ")} time)'
                    moving = None                  # the Waypoint studio's moving time, when its timeline is complete
                    if l.timing.strip() and l.timing_points:
                        tlm = self.timeline(l)
                        if not tlm['problems']:
                            moving = tlm['moving']
                    if moving is not None and stated == moving:
                        add('info', l.leg_id, f'duration is the moving time from the Waypoint studio '
                            f'({fmt_duration(stated)}); the clock times give {fmt_duration(actual)}{tzd}',
                            fmt_duration(actual), 'duration')
                    else:
                        add('warn', l.leg_id, f'duration says {fmt_duration(stated)} but the clock times give '
                            f'{fmt_duration(actual)}{tzd}', fmt_duration(actual), 'duration')
                if d.time[2] == 0 and l.arr and l.dep and l.arr.date() > l.dep.date() and o.time and o.time[2] == 0:
                    add('warn', l.leg_id, 'arrives the next day but the arrival time has no +1')
            # waypoints: in order, and between departure and arrival
            last_t, last_name = l.dep, 'departure'
            for w in l.waypoints:
                t = self.waypoint_time(l, w)
                if t is None:
                    continue
                if last_t is not None and t < last_t:
                    add('warn', l.leg_id, f'waypoint {w.name} ({w.render("origin").split("(")[-1].rstrip(")")}) is '
                        f'before the {last_name}: check its time or +1')
                if l.arr is not None and t > l.arr:
                    add('warn', l.leg_id, f'waypoint {w.name} is after the arrival: check its time or +1')
                last_t, last_name = t, f'waypoint {w.name}'
            # hidden timing points (Waypoint studio)
            if l.timing.strip():
                pts, errs = parse_timing(l.timing)
                for e in errs:
                    add('warn', l.leg_id, f'Waypoint studio: {e}', None, 'timing')
                if l.dep is not None and l.arr is not None:
                    for e in self.timeline(l, pts)['problems']:
                        add('warn', l.leg_id, f'Waypoint studio: {e}', None, 'timing')
            # passengers
            ppl = self.people(l)
            for n, q in self.parts(l).items():
                if q.problem:
                    add('warn', l.leg_id, f'{n} rides {q.text}, but {q.problem}')
            if len(ppl) != len(set(ppl)):
                dup = sorted({p for p in ppl if ppl.count(p) > 1})
                add('warn', l.leg_id, f'listed twice: {", ".join(dup)}')
            for p in ppl:
                if roster_count.get(p, 0) == 1:
                    near = difflib.get_close_matches(p, [c for c in common if c != p], n=1, cutoff=0.85)
                    if near:
                        add('warn', l.leg_id, f'"{p}" appears only here — typo for "{near[0]}"?', near[0])
            if not l.passengers.strip():
                add('warn', l.leg_id, 'no passengers (write EMPTY for an empty move)', 'EMPTY', 'passengers')
            try:
                if float(l.miles) <= 0:
                    add('warn', l.leg_id, 'miles is zero')
            except ValueError:
                add('error', l.leg_id, f'miles "{l.miles}" is not a number')
            if l.train_numbers and _STATIONS:
                for which, pl in (('o', l.o), ('d', l.d)):
                    if self.station_for(l, which) is None:
                        add('info', l.leg_id, f'"{pl.name}" isn\'t matched to an Amtrak station — add it to '
                            f'log_names in stations.csv to link it')
                sched = self.schedule_asm_date(l)
                if sched and l.asm_date and sched != l.asm_date:
                    add('warn', l.leg_id, f'ASM date {l.asm_date} but Amtrak\'s timetable says this train started '
                        f'its run on {sched}', sched, 'asm_date')
            if l.train_numbers and not l.asm_date:
                add('info', l.leg_id, 'no ASM date — the leg date will be used for the transitdocs link',
                    self.guess_asm_date(l), 'asm_date')
        # per-car and per-person time overlaps (parallel consists running at the same time are fine)
        for code, track in self.car_tracks().items():
            timed = [x for x in track if x.dep is not None and x.arr is not None]
            for a, b in zip(timed, timed[1:]):
                gap = (b.dep - a.arr).total_seconds() / 60
                if gap < 0:
                    add('error', b.leg_id, f'{self.car_name(code)} ({code}) departs {fmt_duration(-gap)} before its '
                        f'previous leg ({a.leg_id}) arrives')
        by_person: Dict[str, List[Leg]] = {}
        for l in legs:
            if l.dep is None or l.arr is None:
                continue
            for p in self.people(l):
                by_person.setdefault(p, []).append(l)
        for p, pls in by_person.items():
            pls.sort(key=lambda x: self.ride(x, p).dep)
            for idx, a in enumerate(pls):
                for b in pls[idx + 1:]:
                    if self.ride(b, p).dep >= self.ride(a, p).arr:
                        break
                    add('error', b.leg_id, f'{p} is on {a.leg_id} ({a.o.name} → {a.d.name}) and {b.leg_id} '
                        f'({b.o.name} → {b.d.name}) at the same time')

        self.trips()
        for name in getattr(self, '_orphan_trip_names', []):
            add('info', '—', f'the trip named "{name}" no longer matches any legs (its legs were deleted)')
        # cars should only be cut or added at a home station
        for c in self.mid_trip_changes():
            verb = 'cut from the consist' if c['kind'] == 'cut' else 'added to the consist'
            add('warn', c['to_leg'], f'{self.car_name(c["car"])} ({c["car"]}) was {verb} at {c["place"]} '
                f'({c["from_leg"]} → {c["to_leg"]}), in the middle of a trip')
        # each car must leave from where it was last left
        for code, prev, l in self.car_jumps():
            add('warn', l.leg_id, f'{self.car_name(code)} ({code}) leaves {l.o.name}, but it was left at '
                f'{prev.d.name} ({prev.leg_id}, {prev.date}). A missing move, a wrong consist, or a wrong date?')
        for o in self.overrides:
            ids = {l.leg_id for l in self.legs}
            if o['from_leg'] not in ids or o['to_leg'] not in ids:
                add('info', o['from_leg'], f'layover override {o["from_leg"]}→{o["to_leg"]} no longer matches any legs')
        leg_ids = {l.leg_id for l in self.legs}
        counted_pairs = {(lay.from_leg, lay.to_leg) for lay in self.layovers() if lay.counts}
        for t in self.threads:
            name = f'"{t.title or t.thread_id}"'
            pair = self.parse_layover_key(t.layover)
            if t.kind == 'leg' and t.leg_id and t.leg_id not in leg_ids:
                add('warn', t.thread_id, f'Thread {name} points to missing leg {t.leg_id}')
            elif t.kind == 'between':
                if pair and pair not in counted_pairs:
                    add('warn', t.thread_id, f'Thread {name} is set during the layover {pair[0]}→{pair[1]}, '
                                             f'which no longer counts')
                if not t.date and not pair:
                    add('warn', t.thread_id, f'Between-leg thread {name} has no date')
                elif t.date:
                    try:
                        parse_date(t.date)
                    except Exception:
                        add('warn', t.thread_id, f'Between-leg thread {name} has unreadable date "{t.date}"')
        # Amtrak train names with no saved link
        texts = [k['text'].strip('"') for k in self.links if k['text']]
        reported = set()
        for l in self.legs:
            if not l.train_numbers:
                continue
            for name in re.split(r'\s*&\s*', re.sub(r'No\.\s*\d+\s*', '', l.service)):
                name = re.sub(r'\s*["“\'(].*$', '', name).strip()
                if name and name not in reported and not any(t and t in name for t in texts):
                    reported.add(name)
                    issues.append({'level': 'info', 'leg': l.leg_id,
                                   'message': f'no link saved for "{name}" — add it to links.csv to link it',
                                   'fix': None, 'field': None, 'link_text': name})
        for extra in self.extra_checks:
            try:
                issues.extend(extra.issues())
            except Exception as e:  # a broken add-on never hides the log's own checks
                print('extra check failed:', e, file=sys.stderr)
        return issues

    def check_one(self, leg: Leg) -> List[Dict]:
        """Run the checks as if `leg` were saved (used by the form's live preview)."""
        saved = list(self.legs)
        try:
            self.legs = [l for l in saved if l.leg_id != leg.leg_id] + [leg]
            self._derive()
            return [i for i in self.check() if i['leg'] == leg.leg_id and 'no link saved' not in i['message']
                    and not self.is_accepted(i)]
        finally:
            self.legs = saved
            self._derive()

    # -------- rendering
    def render_single(self, leg: Leg) -> str:
        """Render one leg with the links it would get at its place in the log."""
        try:
            leg.dep, leg.arr = leg_times(leg)
        except Exception:
            leg.dep = leg.arr = None
        others = [l for l in self.legs if l.leg_id != leg.leg_id and not l.is_hidden]
        linked: set = set()
        for l in others:
            if leg.dep is not None and l.dep is not None and l.dep > leg.dep:
                break
            self.render_leg(l, linked)
        return self.render_leg(leg, linked)

    def trip_index(self) -> Dict[str, int]:
        """leg_id -> the number of its trip (index in trips())."""
        key = ('trip_index', self._version)
        if getattr(self, '_trip_index_key', None) != key:
            self._trip_index = {l.leg_id: i for i, t in enumerate(self.trips()) for l in t['legs']}
            self._trip_index_key = key
        return self._trip_index

    def consist_img_due(self, prev: Optional[Leg], leg: Leg, changes_only: bool = False,
                        reorders: bool = True) -> bool:
        """JCink caps images per post, so a leg line shows its consist picture only at the start of a trip, when
        the consist changes from the previous leg shown, or on the first leg shown in a post.
        changes_only (rule A, used when a post is over max_images_per_post): not at trip starts."""
        if prev is None:
            return True
        if not changes_only:
            ti = self.trip_index()
            if ti.get(prev.leg_id) != ti.get(leg.leg_id) or ti.get(leg.leg_id) is None:
                return True
        a, b = self.consist_code(prev), self.consist_code(leg)
        if not reorders and sorted(a) == sorted(b):
            return False            # same cars in another order (e.g. CFL -> LFC): not a change worth a picture
        return a != b

    def image_cap(self) -> int:
        return int(self.config.get('max_images_per_post', 0) or 0)

    def tracker_is_html(self) -> bool:
        return str(self.config.get('tracker_format', 'dohtml')).lower() == 'dohtml'

    def tracker_image_cap(self) -> int:
        """The picture cap for tracker posts: none in [dohtml] (JCink accepted 23 there), else max_images_per_post."""
        return 0 if self.tracker_is_html() else self.image_cap()

    def tracker_wrap(self, bb: str) -> str:
        """A finished tracker post in the post format: [dohtml] HTML, or the BBCode as is."""
        return bbcode_to_dohtml(bb) if self.tracker_is_html() else bb

    @staticmethod
    def count_images(bb: str) -> int:
        return len(re.findall(r'\[img\]|<img\b', bb, re.I))

    def pick_image_rules(self, render, cap: Optional[int] = None) -> Tuple[str, str]:
        """render(rule_a, rule_b, reorders) -> BBCode. Every picture, reordered consists (CFL -> LFC) included, only
        when that leaves reorder_headroom spare under max_images_per_post. Otherwise reorders get no picture, and:
        every other picture if that fits; else rule A (leg pictures only on consist changes) or rule B (no thread
        picture matching the one just shown), whichever fits and comes closer to the cap; else both.
        Returns (bbcode, rules used: '', 'R', 'R+A', 'R+B' or 'R+A+B')."""
        cap = self.image_cap() if cap is None else cap
        full = render(False, False, True)
        if not cap or self.count_images(full) <= cap - int(self.config.get('reorder_headroom', 5) or 0):
            return full, ''
        base = render(False, False, False)
        if self.count_images(base) <= cap:
            return base, 'R'
        a, b = render(True, False, False), render(False, True, False)
        fits = [(self.count_images(x), name, x) for x, name in ((a, 'A'), (b, 'B')) if self.count_images(x) <= cap]
        if fits:
            n, name, x = max(fits, key=lambda f: (f[0], f[1] == 'A'))
            return x, 'R+' + name
        return render(True, True, False), 'R+A+B'

    def render_leg(self, leg: Leg, linked: Optional[set] = None, consist_img: bool = True) -> str:
        linked = set() if linked is None else linked
        service = self._link(leg.service, 'service', linked, leg)
        origin = self._link(leg.origin, 'place', linked, leg, 'o')
        dest = self._link(leg.dest, 'place', linked, leg, 'd')
        if self.config.get('italic_holds'):
            origin, dest = (re.sub(r'(\{[^}]*\})', r'[i]\1[/i]', x) for x in (origin, dest))
        via = self.render_via(leg, linked)
        if via:
            dest += ' ' + via
        tail = ''
        if leg.consist:
            tail += f' [{leg.consist}]'
        for fn in [f.strip() for f in re.split(r'[;,\s]+', leg.footnotes) if f.strip()]:
            tail += f'[{fn}]' if tail else f' [{fn}]'
        pax = self._leg_manifest(leg)
        if consist_img and self.config.get('consist_images_in_trip_log', True):
            img = self.leg_consist_img(leg)
            if img:
                tail += ' ' + img
        return (f'[*]{leg.date} | {service} | {origin} to {dest} | {pax} | '
                f'{fmt_miles(leg.miles)} mi | {leg.duration}{tail}')

    def render_via(self, leg: Leg, linked: Optional[set] = None) -> str:
        """'Via Sandpoint, ID (1600), West Glacier, MT (1900) and St. Paul, MN (1300 +1)'"""
        linked = set() if linked is None else linked
        parts = [self._link(w.public().render('origin'), 'place', linked, leg, 'via') for w in leg.waypoints if w.name]
        if not parts:
            return ''
        body = parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1]
        return f'{self.config.get("via_word", "Via")} {body}'

    def waypoint_time(self, leg: Leg, w: Place) -> Optional[datetime]:
        if w.time is None:
            return None
        base = parse_date(leg.date)
        return datetime(base.year, base.month, base.day, w.time[0], w.time[1],
                        tzinfo=_tzinfo(w.tz)) + timedelta(days=w.time[2])

    def _link(self, text: str, where: str, linked: set, leg: Leg, which: str = '') -> str:
        spans = []  # (start, end, url)
        # a slimmer tracker (TRACKER_DIET): places lose their links, those linked elsewhere first
        diet = getattr(linked, 'diet', 0) if where == 'place' else 0
        earlier = getattr(linked, 'earlier', ()) if diet >= 2 else ()
        if where == 'place' and self.config.get('amtrak_station_links', 'every') != 'off':
            # any place with an Amtrak station is linked, on every leg (Amtrak or not)
            st = self.station_for(leg, which) if which in ('o', 'd') else match_station(Place.parse(text).name)
            if st and st.get('wiki_url'):
                first = text.split(',')[0]
                t = _TOKEN.search(first)
                first = first[:t.start()].rstrip() if t else first
                own = [e['url'] for e in self.links if e['text'] in (first, Place.parse(text).name)
                       and (e.get('where') or 'any') in ('any', 'place')]
                url = own[0] if own else st['wiki_url']       # a link you set in links.csv wins
                key = 'station:' + st['code']
                if diet >= 3 or (diet and (key in linked or key in earlier)):
                    return text
                if self.config.get('amtrak_station_links', 'every') == 'every' or key not in linked:
                    linked.add(key)
                    return f'[URL={url}]{first}[/URL]' + text[len(first):]
                return text
            if st is None and match_station(Place.parse(text).name):
                return text        # e.g. 'Norfolk, VA' when the car was really at Portlock Yard: no station link
        if where == 'service' and leg.train_numbers:
            asm = parse_date(leg.asm_date or leg.date)
            for m in re.finditer(r'No\.\s*(\d+)\b', text):
                url = f'https://asm.transitdocs.com/train/{asm.year}/{asm.month:02d}/{asm.day:02d}/A/{m.group(1)}'
                spans.append((m.start(), m.end(), url))
        place_name_end = len(text)
        if where == 'place':
            t = _TOKEN.search(text)
            place_name_end = t.start() if t else len(text)
            if text[:place_name_end].count(',') >= 2:      # 'Sewells Point Yard, Norfolk, VA': only the yard itself
                place_name_end = text.index(',')
        every = self.config.get('link_mode') == 'every'
        for entry in sorted(self.links, key=lambda e: -len(e['text'])):
            key, url = entry['text'], entry['url']
            if not key or (entry.get('where') or 'any') not in ('any', where):
                continue
            if (not every or diet) and key in linked:
                continue
            if diet >= 3 or key in earlier:
                continue
            m = re.search(r'(?<!\w)' + re.escape(key) + r'(?!\w)', text[:place_name_end])
            if not m:
                continue
            if any(not (m.end() <= s or m.start() >= e) for s, e, _ in spans):
                continue
            spans.append((m.start(), m.end(), url))
            linked.add(key)
        out, pos = '', 0
        for s, e, url in sorted(spans):
            out += text[pos:s] + f'[URL={url}]{text[s:e]}[/URL]'
            pos = e
        return out + text[pos:]

    def places_linked_before(self, period_key: str) -> set:
        """The stations, yards and other places the tracker posts of the periods before this one link."""
        def work():
            first = [k for k in period_key.split('+') if k][:1]
            found: set = set()
            for k, _label in self.available_tracker_periods():
                if [k] == first:
                    break
                for l in self.tracker_timeline(k)['legs']:
                    self._link(l.origin, 'place', found, l, 'o')
                    self._link(l.dest, 'place', found, l, 'd')
                    self.render_via(l, found)
            return found
        return self._memo('places_linked_before', (period_key,), work)

    def blocks_break(self) -> Dict[str, bool]:
        """leg_id -> True when a blank line goes before it.
        Automatic rule: legs stay in one block when the car carries straight on
        (0–1 minute gap) or a *counted* layover joins them; otherwise a new block starts.
        The 'block' column ('break' / 'join') overrides this for a single leg."""
        counted = {(l.from_leg, l.to_leg) for l in self.layovers() if l.counts}
        out = {}
        for i, l in enumerate(self.legs):
            if i == 0:
                auto = True
            else:
                prev = self.legs[i - 1]
                continuous = False
                if prev.arr is not None and l.dep is not None:
                    continuous = 0 <= (l.dep - prev.arr).total_seconds() / 60 <= 1
                auto = not (continuous or (prev.leg_id, l.leg_id) in counted)
            out[l.leg_id] = {'break': True, 'join': False}.get(l.block, auto)
        return out

    def spoiler_label(self, leg: Leg) -> str:
        d = parse_date(leg.date)
        ym = f'{d.year}-{d.month:02d}'
        for g in self.config.get('spoiler_groups', []):
            if ym in g.get('months', []):
                return g['label']
        return d.strftime('%B %Y')

    @staticmethod
    def post_bytes(text: str) -> int:
        return len(text.encode('utf-8'))

    def post_status(self) -> Dict:
        return self._memo('post_status', (), self._post_status_raw)

    def _post_status_raw(self) -> Dict:
        post = self.render_post()
        size = self.post_bytes(post)
        limit = int(self.config.get('post_limit_bytes', 65000))
        frac = size / limit if limit else 0
        level = 'over' if frac > 1 else ('near' if frac >= self.config.get('post_warn_fraction', 0.85) else 'ok')
        return {'bytes': size, 'limit': limit, 'fraction': frac, 'level': level, **self._image_status(post, level)}

    def _image_status(self, bb: str, level: str, cap: Optional[int] = None) -> Dict:
        """Pictures in a post against max_images_per_post (JCink refuses a post over it)."""
        n = self.count_images(bb)
        cap = self.image_cap() if cap is None else cap
        return {'images': n, 'max_images': cap, 'images_over': bool(cap and n > cap),
                'level': 'over' if cap and n > cap else level}

    def split_post(self) -> List[str]:
        """The post cut into parts that each fit the limit: whole spoilers where possible, the header in part 1
        and the leaderboard in the last part. A spoiler too big on its own is split between trip blocks."""
        limit = int(self.config.get('post_limit_bytes', 65000)) - 200        # a little room for edits
        header = self.config['header']
        board = self.render_leaderboard()
        pieces: List[str] = []
        for label, lines in self._spoilers():
            whole = f'[spoiler={label}][LIST]\n' + '\n'.join(lines) + '\n[/LIST][/spoiler]'
            if self.post_bytes(whole) <= limit:
                pieces.append(whole)
                continue
            blocks, cur = [], []                       # split this month at blank-line blocks
            for ln in lines:
                if ln == '\n' and cur:
                    blocks.append(cur)
                    cur = []
                elif ln != '\n':
                    cur.append(ln)
            if cur:
                blocks.append(cur)
            chunk: List[List[str]] = []
            n = 1
            def flush():
                nonlocal chunk, n
                if chunk:
                    body = '\n\n\n'.join('\n'.join(b) for b in chunk)
                    pieces.append(f'[spoiler={label} ({n})][LIST]\n{body}\n[/LIST][/spoiler]')
                    n += 1
                    chunk = []
            for b in blocks:
                trial = chunk + [b]
                body = '\n\n\n'.join('\n'.join(x) for x in trial)
                if chunk and self.post_bytes(f'[spoiler={label} (9)][LIST]\n{body}\n[/LIST][/spoiler]') > limit:
                    flush()
                chunk.append(b)
            flush()
        parts: List[str] = []
        cur = header
        for p in pieces:
            if self.post_bytes(cur + '\n\n' + p) > limit and cur:
                parts.append(cur)
                cur = p
            else:
                cur = (cur + '\n\n' + p) if cur else p
        if self.post_bytes(cur + '\n' + board) > limit:
            parts.append(cur)
            cur = board
        else:
            cur = cur + '\n' + board
        parts.append(cur)
        return [p.strip() + '\n' for p in parts]

    def _would_join(self, a: Leg, b: Leg) -> bool:
        """Would b stay in a's block if they were next to each other? (The automatic rule of blocks_break, used
        when hidden legs sit between them, so hiding a leg leaves the post as if it weren't there.)"""
        if a.arr is None or b.dep is None:
            return False
        gap = (b.dep - a.arr).total_seconds() / 60
        if 0 <= gap <= 1:
            return True
        if not set(self.people(a)) & set(self.people(b)):
            return False
        ov = next((o for o in self.overrides if (o['from_leg'], o['to_leg']) == (a.leg_id, b.leg_id)), None)
        if ov and str(ov.get('counts', '')).strip() in ('0', '1'):
            return ov['counts'].strip() == '1'
        return AUTO_LAYOVER_MIN <= gap <= AUTO_LAYOVER_MAX

    def _spoilers(self) -> List[Tuple[str, List[str]]]:
        return self._memo('_spoilers', (), self._spoilers_raw)

    def _spoilers_raw(self) -> List[Tuple[str, List[str]]]:
        """The post's leg lines by spoiler. Hidden legs are left out: no line, no link taken, and the blank line
        before the next leg is decided as if they weren't there. Over max_images_per_post with every consist
        picture, leg pictures are kept only where the consist changes (rule A; the Trip Log has no thread pictures)."""
        def n(sp):
            return sum(self.count_images(x) for _, lines in sp for x in lines)
        cap = self.image_cap()
        full = self._spoilers_variant(False, True)
        if not cap or n(full) <= cap - int(self.config.get('reorder_headroom', 5) or 0):
            return full
        base = self._spoilers_variant(False, False)
        return base if n(base) <= cap else self._spoilers_variant(True, False)

    def _spoilers_variant(self, changes_only: bool, reorders: bool = True) -> List[Tuple[str, List[str]]]:
        breaks = self.blocks_break()
        linked: set = set()
        spoilers: List[Tuple[str, List[str]]] = []
        prev = None
        img_prev: Optional[Leg] = None
        skipped = False
        for l in self.legs:
            if l.is_hidden:
                skipped = True
                continue
            brk = breaks[l.leg_id]
            if skipped and prev is not None:
                brk = {'break': True, 'join': False}.get(l.block, not self._would_join(prev, l))
            prev, skipped = l, False
            label = self.spoiler_label(l)
            line = self.render_leg(l, linked, self.consist_img_due(img_prev, l, changes_only, reorders))
            img_prev = l
            if not spoilers or spoilers[-1][0] != label:
                spoilers.append((label, [line]))
            else:
                if brk:
                    spoilers[-1][1].append('\n')
                spoilers[-1][1].append(line)
        return spoilers

    def render_post(self, include_header=True, include_leaderboard=True, only_spoiler: Optional[str] = None) -> str:
        return self._memo('render_post', (include_header, include_leaderboard, only_spoiler),
                          lambda: self._render_post_raw(include_header, include_leaderboard, only_spoiler))

    def _render_post_raw(self, include_header=True, include_leaderboard=True, only_spoiler: Optional[str] = None) -> str:
        spoilers = self._spoilers()
        parts = []
        if include_header and not only_spoiler:
            parts.append(self.config['header'])
        for label, lines in spoilers:
            if only_spoiler and label != only_spoiler:
                continue
            body = '\n'.join(lines)
            parts.append(f'[spoiler={label}][LIST]\n{body}\n[/LIST][/spoiler]')
        text = '\n\n'.join(parts)
        if include_leaderboard and not only_spoiler:
            text += '\n' + self.render_leaderboard()
        return text.strip() + '\n'

    def spoiler_labels(self) -> List[str]:
        out: List[str] = []
        for l in self.legs:
            if l.is_hidden:
                continue
            lab = self.spoiler_label(l)
            if lab not in out:
                out.append(lab)
        return out

    def render_leaderboard(self) -> str:
        lines = [self.config.get('leaderboard_intro', ''), '']
        for r in self.leaderboard():
            lines.append(f'{r["rank"]}. {self.single_name(r["name"])} ({r["miles"]:,.0f} miles) | '
                         f'{fmt_duration(r["total"])}')
        return '\n'.join(lines).strip()

    # -------- threads & monthly thread tracker
    def host_names(self) -> List[str]:
        raw = self.config.get('host_participants') or ['Judith Pace', 'George Pace', 'Gus Pace']
        return [self.aliases.get(n, n) for n in raw]

    def thread_people(self, t: Thread) -> List[str]:
        seen: List[str] = []
        for p in parse_passengers(t.participants, self.aliases):
            if p not in seen:
                seen.append(p)
        return seen

    def split_hosts_guests(self, names: List[str]) -> Tuple[List[str], List[str]]:
        """Split participant names into (hosts, guests). Hosts keep config order (Judith, George, Gus);
        guests follow leaderboard/surname order when sort_passengers is enabled."""
        host_order = self.host_names()
        host_set = set(host_order)
        hosts = [h for h in host_order if h in names]
        guests_raw = [n for n in names if n not in host_set]
        guests = self.order_names(guests_raw) if self.config.get('sort_passengers', True) else guests_raw
        return hosts, guests

    def next_thread_id(self) -> str:
        nums = [int(t.thread_id[1:]) for t in self.threads if re.fullmatch(r'T\d+', t.thread_id)]
        return f'T{(max(nums) if nums else 0) + 1:03d}'

    def thread(self, thread_id: str) -> Thread:
        for t in self.threads:
            if t.thread_id == thread_id:
                return t
        raise KeyError(f'No thread {thread_id}')

    def save_threads(self):
        _write_csv(self.path('threads.csv'), THREAD_COLUMNS, [t.row() for t in self.threads])
        self._stamp = self._disk_stamp()
        self._version = getattr(self, '_version', 0) + 1
        self._notify()

    def set_thread_remote(self, thread_id: str, on: bool = True) -> Thread:
        """Mark or unmark a thread as a phone call / remote conversation via its notes field."""
        self.refresh_if_changed()
        t = self.thread(thread_id)
        notes = (t.notes or '').strip()
        if on:
            if not is_remote_thread(t):
                t.notes = f'{notes}; Phone call' if notes else 'Phone call'
                self.save_threads()
        else:
            cleaned = re.sub(r'(?:^|;\s*)\bphone\s*call\b\s*(?:;\s*)?', '; ', notes, flags=re.I).strip(' ;')
            if cleaned != notes:
                t.notes = cleaned
                self.save_threads()
        return t

    @staticmethod
    def parse_layover_key(val: str) -> Optional[Tuple[str, str]]:
        """'L002->L003' (or 'L002→L003') -> ('L002', 'L003'); None when blank or unreadable."""
        s = (val or '').strip()
        if not s:
            return None
        m = re.fullmatch(r'([A-Za-z]\d+(?:_\d{8})?)\s*(?:->|→)\s*([A-Za-z]\d+(?:_\d{8})?)', s)
        return (m.group(1), m.group(2)) if m else None

    @staticmethod
    def _norm_thread_date(val: str) -> str:
        s = (val or '').strip()
        if not s:
            return ''
        try:
            d = parse_date(s)
            return d.strftime('%m.%d.%Y') if d.year < 2000 else fmt_date(d)
        except Exception:
            return s

    def add_thread(self, **fields) -> Thread:
        self.refresh_if_changed()
        data = {c: str(fields.get(c) or '').strip() for c in THREAD_COLUMNS}
        if not data['thread_id']:
            data['thread_id'] = self.next_thread_id()
        if data['kind'] not in ('leg', 'between'):
            data['kind'] = 'leg' if data['leg_id'] else 'between'
        if data['kind'] == 'leg':
            data['layover'] = ''
        else:
            data['leg_id'] = ''
        data['date'] = self._norm_thread_date(data['date'])
        data['location'] = normalize_location(data['location'])
        t = Thread(**data)
        self.threads.append(t)
        self.save_threads()
        return t

    def edit_thread(self, thread_id: str, **fields) -> Thread:
        self.refresh_if_changed()
        t = self.thread(thread_id)
        for k, v in fields.items():
            if k in THREAD_COLUMNS and k != 'thread_id':
                setattr(t, k, str(v or '').strip())
        if t.kind not in ('leg', 'between'):
            t.kind = 'leg' if t.leg_id else 'between'
        if t.kind == 'between':
            t.leg_id = ''
        else:
            t.layover = ''
        t.date = self._norm_thread_date(t.date)
        t.location = normalize_location(t.location)
        self.save_threads()
        return t

    def delete_thread(self, thread_id: str):
        self.refresh_if_changed()
        self.threads = [t for t in self.threads if t.thread_id != thread_id]
        self.save_threads()

    def thread_date(self, t: Thread) -> Optional[Date]:
        if t.date:
            try:
                return parse_date(t.date)
            except Exception:
                pass
        if t.kind == 'leg' and t.leg_id:
            try:
                return parse_date(self.leg(t.leg_id).date)
            except Exception:
                pass
        lk_pair = self.parse_layover_key(t.layover)
        if lk_pair:
            try:
                fl = self.leg(lk_pair[0])
                return fl.arr.date() if fl.arr is not None else parse_date(fl.date)
            except Exception:
                pass
        return None

    def thread_anchor_date(self, t: Thread) -> Optional[Date]:
        """The date that files a thread under a period: its leg's date (during a leg), the layover's first leg's
        date (during a counted layover), else its own date."""
        if t.kind == 'leg' and t.leg_id:
            try:
                return parse_date(self.leg(t.leg_id).date)
            except Exception:
                pass
        pair = self.parse_layover_key(t.layover)
        if pair:
            try:
                return parse_date(self.leg(pair[0]).date)
            except Exception:
                pass
        return self.thread_date(t)

    @staticmethod
    def thread_minutes(t: Thread, default: int = 24 * 60) -> int:
        """Clock time as minutes after midnight, for ordering; an untimed thread sorts at `default` (end of day)."""
        hm = _hm(t.time)
        return hm[0] * 60 + hm[1] if hm else default

    def location_suggestions(self) -> Dict[str, object]:
        """Autocomplete options for the 4-part thread location selector (venue, area, city, state) plus
        auto-fill maps: 'city_state' (city or borough -> state), 'area_loc' (area/yard -> (city, state)) and
        'venue_loc' (stationary venue -> (area, city, state)). Kept until the log changes."""
        return self._memo('location_suggestions', (), self._location_suggestions_raw)

    def _location_suggestions_raw(self) -> Dict[str, object]:
        cars = list((self.config.get('cars') or {}).values())
        venues = set(cars) | {'Pace home', 'Pace townhouse', 'Capitol Hill', 'The Barn', 'Penn Station', 'Union Station', 'CRED'}
        areas = set(KNOWN_AREAS)
        cities: set = set()
        states = set(US_STATES) | set(KNOWN_COUNTRIES)
        city_state: Dict[str, str] = {}

        for l in self.legs:
            for pl in (l.o, l.d):
                parts = parse_location_parts(pl.name, cars)
                if parts['venue']:
                    venues.add(parts['venue'])
                if parts['area']:
                    areas.add(parts['area'])
                if parts['city']:
                    cities.add(parts['city'])
                    if parts['state']:
                        city_state.setdefault(parts['city'], parts['state'])
                if parts['state']:
                    states.add(parts['state'])
        for t in self.threads:
            if not t.location:
                continue
            parts = parse_location_parts(t.location, cars)
            if parts['venue']:
                venues.add(parts['venue'])
            if parts['area']:
                areas.add(parts['area'])
            if parts['city']:
                cities.add(parts['city'])
                if parts['state']:
                    city_state.setdefault(parts['city'], parts['state'])
            if parts['state']:
                states.add(parts['state'])
        for st in _STATIONS:
            c = (st.get('city') or '').strip()
            s = (st.get('state') or '').strip()
            if c:
                cities.add(c)
                if s:
                    city_state.setdefault(c, s)
        # Common NYC boroughs -> NY
        for b in ('Brooklyn', 'Manhattan', 'Staten Island', 'Queens', 'Bronx', 'The Bronx'):
            city_state.setdefault(b, 'NY')
        city_state.setdefault('Ivy City Yard', 'DC')

        # Stationary venue -> (area, city, state) autofill map
        # Never autofills railcars or multi-location venues like "Pace home"
        car_lower = {c.lower() for c in cars}
        blocked = car_lower | NON_STATIONARY_VENUES
        seen_venue_places: Dict[str, set] = {}
        for t in self.threads:
            if not t.location:
                continue
            parts = parse_location_parts(t.location, cars)
            v = parts['venue'].strip()
            if not v or v.lower() in blocked:
                continue
            a, c, s = parts['area'], parts['city'], parts['state']
            if a and c and s and a.lower() in BOROUGHS:
                c = ''
            if a or c or s:
                seen_venue_places.setdefault(v.lower(), set()).add((a, c, s))
        venue_loc: Dict[str, Tuple[str, str, str]] = dict(STATIONARY_VENUES)
        for v_low, places in seen_venue_places.items():
            if len(places) == 1:
                venue_loc[v_low] = next(iter(places))
        for v_name, loc_val in (self.config.get('stationary_venues') or {}).items():
            if isinstance(loc_val, (list, tuple)) and len(loc_val) == 3:
                venue_loc[v_name.strip().lower()] = (str(loc_val[0]), str(loc_val[1]), str(loc_val[2]))
        for v_low in blocked:
            venue_loc.pop(v_low, None)

        # Area / yard / borough -> (city, state): boroughs fill the state only; an area always written with the
        # same city and state (from legs and threads) fills both
        area_loc: Dict[str, Tuple[str, str]] = {b: ('', 'NY') for b in BOROUGHS}
        area_loc['ivy city yard'] = ('Washington', 'DC')
        seen_area_places: Dict[str, set] = {}
        for text in [pl.name for l in self.legs for pl in (l.o, l.d)] + [t.location for t in self.threads]:
            parts = parse_location_parts(text, cars)
            a_low = parts['area'].strip().lower()
            if a_low and a_low not in BOROUGHS and parts['state']:
                seen_area_places.setdefault(a_low, set()).add((parts['city'], parts['state']))
        for a_low, places in seen_area_places.items():
            if len(places) == 1:
                area_loc[a_low] = next(iter(places))

        return {
            'venue': sorted(venues),
            'area': sorted(areas),
            'city': sorted(cities),
            'state': sorted(states),
            'city_state': city_state,
            'venue_loc': venue_loc,
            'area_loc': area_loc,
        }

    def tracker_period_for_date(self, d: Date) -> Tuple[str, str]:
        """Map a date to its tracker block (key, label): configured multi-month/year blocks
        (e.g. 1963-2023, 2024, Jan-Mar 2025) or individual 'YYYY-MM' months thereafter."""
        periods = self.config.get('tracker_periods') or DEFAULT_CONFIG['tracker_periods']
        for p in periods:
            try:
                s = parse_date(p['start'])
                e = parse_date(p['end'])
            except Exception:
                continue
            if s <= d <= e:
                return (p['key'], p['label'])
        return (f'{d.year}-{d.month:02d}', d.strftime('%B %Y'))

    def period_span(self, period_key: str) -> Optional[Tuple[Date, Date]]:
        """(first day, last day) of a tracker period: a configured block or a 'YYYY-MM' month."""
        if re.fullmatch(r'\d{4}-\d{2}', period_key):
            y, m = int(period_key[:4]), int(period_key[5:7])
            nxt = Date(y + (m == 12), m % 12 + 1, 1)
            return Date(y, m, 1), nxt - timedelta(days=1)
        for p in self.config.get('tracker_periods') or DEFAULT_CONFIG['tracker_periods']:
            if p.get('key') == period_key:
                try:
                    return parse_date(p['start']), parse_date(p['end'])
                except Exception:
                    return None
        return None

    @staticmethod
    def span_label(start: Date, end: Date, short: bool = False) -> str:
        """A date range as a period name. Whole years: '2024', '1963–2024' (short: "'24", "'63–'24").
        Within one year: 'March 2025', 'January–March 2025' (short: "Jan–Mar '25").
        Across years: '2024–Mar 2025', 'Dec 2024–Feb 2025' (a whole-year end stays a year)."""
        whole_start = (start.month, start.day) == (1, 1)
        nxt = end + timedelta(days=1)
        whole_end = (end.month, end.day) == (12, 31)
        month_end = nxt.day == 1
        if whole_start and whole_end:
            if short:
                return f"'{start.year % 100:02d}" + ('' if start.year == end.year else f"\u2013'{end.year % 100:02d}")
            return str(start.year) if start.year == end.year else f'{start.year}\u2013{end.year}'
        if start.year == end.year and start.day == 1 and month_end:
            if short:
                a, b = start.strftime('%b'), end.strftime('%b')
                return (a if a == b else f'{a}\u2013{b}') + f" '{end.year % 100:02d}"
            a, b = start.strftime('%B'), end.strftime('%B')
            return (f'{a} {end.year}' if a == b else f'{a}\u2013{b} {end.year}')
        left = str(start.year) if whole_start else start.strftime('%b %Y')
        right = str(end.year) if whole_end else end.strftime('%b %Y')
        if short:
            left = f"'{start.year % 100:02d}" if whole_start else start.strftime("%b '%y")
            right = f"'{end.year % 100:02d}" if whole_end else end.strftime("%b '%y")
        return f'{left}\u2013{right}'

    def period_tab_label(self, period_key: str) -> str:
        """Tab name for a period inside a combined post, always in longhand: '1963–2023', '2024', 'January–March 2025',
        'June 2025' (the period's own label)."""
        return self.tracker_period_label(period_key)

    def combined_period_label(self, keys: List[str]) -> str:
        """Label for several periods put together (BBCode posts tab). When they follow on from one another with no
        gap, the whole span: '1963–2024', '2024–Mar 2025', 'April–June 2025' (two months: 'April and May 2025').
        Otherwise the labels joined."""
        spans = [self.period_span(k) for k in keys]
        if len(keys) > 1 and all(spans):
            order = sorted(spans)
            if all(b[0] == a[1] + timedelta(days=1) for a, b in zip(order, order[1:])):
                start, end = order[0][0], order[-1][1]
                months = [k for k in keys if re.fullmatch(r'\d{4}-\d{2}', k)]
                if len(keys) == 2 and len(months) == 2 and start.year == end.year:
                    return f'{start.strftime("%B")} and {end.strftime("%B")} {end.year}'
                return self.span_label(start, end)
        months = [k for k in keys if re.fullmatch(r'\d{4}-\d{2}', k)]
        if len(months) == len(keys) and len({k[:4] for k in keys}) == 1:
            nums = sorted(int(k[5:7]) for k in keys)
            names = [Date(2000, n, 1).strftime('%B') for n in nums]
            if len(nums) == 2:
                return f'{names[0]} and {names[1]} {keys[0][:4]}'
            if nums == list(range(nums[0], nums[-1] + 1)):
                return f'{names[0]}\u2013{names[-1]} {keys[0][:4]}'
        labels = [self.tracker_period_label(k) for k in keys]
        return labels[0] if len(labels) == 1 else ', '.join(labels[:-1]) + ' and ' + labels[-1]

    def tracker_period_label(self, period_key: str) -> str:
        if '+' in period_key:
            return self.combined_period_label([k for k in period_key.split('+') if k])
        periods = self.config.get('tracker_periods') or DEFAULT_CONFIG['tracker_periods']
        for p in periods:
            if p['key'] == period_key:
                return p['label']
        if re.fullmatch(r'\d{4}-\d{2}', period_key):
            y, m = int(period_key[:4]), int(period_key[5:7])
            return Date(y, m, 1).strftime('%B %Y')
        return period_key

    def date_in_period(self, d: Date, period_key: str) -> bool:
        if '+' in period_key:          # several periods put together (BBCode posts tab)
            return any(self.date_in_period(d, k) for k in period_key.split('+') if k)
        if re.fullmatch(r'\d{4}-\d{2}', period_key):
            return f'{d.year}-{d.month:02d}' == period_key
        return self.tracker_period_for_date(d)[0] == period_key

    def thread_period(self, t: Thread) -> Optional[str]:
        d = self.thread_anchor_date(t)
        return self.tracker_period_for_date(d)[0] if d else None

    def available_tracker_periods(self) -> List[Tuple[str, str]]:
        """Chronologically sorted list of (key, label) covering all legs and threads."""
        first_date: Dict[str, Tuple[Date, str]] = {}
        for l in self.legs:
            try:
                d = parse_date(l.date)
            except Exception:
                continue
            k, lbl = self.tracker_period_for_date(d)
            if k not in first_date or d < first_date[k][0]:
                first_date[k] = (d, lbl)
        for t in self.threads:
            d = self.thread_date(t)
            if d is None:
                continue
            k, lbl = self.tracker_period_for_date(d)
            if k not in first_date or d < first_date[k][0]:
                first_date[k] = (d, lbl)
        return [(k, lbl) for k, (_, lbl) in sorted(first_date.items(), key=lambda kv: kv[1][0])]

    def counted_layovers_for_period(self, period_key: str) -> List[Layover]:
        """Counted layovers whose from_leg is in `period_key` (period key or 'YYYY-MM')."""
        out: List[Layover] = []
        for lay in self.layovers():
            if not lay.counts:
                continue
            try:
                d = parse_date(self.leg(lay.from_leg).date)
            except Exception:
                continue
            if self.date_in_period(d, period_key):
                out.append(lay)
        return out

    def threads_for_period(self, period_key: str) -> List[Thread]:
        """Threads filed under `period_key` (a tracker period key or a plain 'YYYY-MM')."""
        out = []
        for t in self.threads:
            d = self.thread_anchor_date(t)
            if d is not None and self.date_in_period(d, period_key):
                out.append(t)
        return out

    def default_thread_date(self, period_key: str) -> str:
        """A starting date (MM.DD.YY) for a new thread in a period: its first day."""
        for p in self.config.get('tracker_periods') or DEFAULT_CONFIG['tracker_periods']:
            if p.get('key') == period_key:
                try:
                    return self._norm_thread_date(p['start'])
                except Exception:
                    return ''
        if re.fullmatch(r'\d{4}-\d{2}', period_key or ''):
            return self._norm_thread_date(f'{period_key}-01')
        return ''

    def threads_for_leg(self, leg_id: str) -> List[Thread]:
        out = [t for t in self.threads if t.kind == 'leg' and t.leg_id == leg_id]
        def _k(pair):
            idx, t = pair
            d = self.thread_date(t) or Date.max
            return (d, self.thread_minutes(t), idx)
        return [t for _, t in sorted(enumerate(out), key=_k)]

    def _format_thread_title(self, t: Thread) -> str:
        title = t.title.strip() or '(Untitled thread)'
        col = self.config.get('tracker_title_color') or DEFAULT_CONFIG['tracker_title_color']
        # colour inside the link, or the forum's link colour wins
        if t.url.strip():
            return f'[b][URL={t.url.strip()}][color={col}]{title}[/color][/URL][/b]'
        return f'[b][color={col}]{title}[/color][/b]'

    def _format_thread_participants(self, t: Thread) -> str:
        raw = (t.participants or '').strip()
        if not raw:
            return ''
        names = self.thread_people(t)
        if not names:
            return raw
        et_al = ' et al' if re.search(r'\bet\s+al\.?\s*$', raw) else ''
        if t.kind == 'leg':
            host_col = self.config.get('tracker_host_color') or '#daa520'
            guest_col = self.config.get('tracker_guest_color') or '#5b9bd5'
            hosts, guests = self.split_hosts_guests(names)
            parts = []
            if hosts:
                parts.append(f'[color={host_col}]{self.show_manifest(hosts)}[/color]')
            if guests:
                parts.append(f'[color={guest_col}]{self.show_manifest(guests)}{et_al}[/color]')
            elif et_al:
                parts.append(f'[color={guest_col}]{et_al.strip()}[/color]')
            return '; '.join(parts)
        return self.ordered_manifest(raw) if self.config.get('sort_passengers', True) else raw

    def render_thread_line(self, t: Thread, leg: Optional[Leg] = None, with_img: bool = True) -> str:
        """Render one thread as JCink BBCode.
        Threads tied to a leg render as [*] items (inside a [LIST] under their leg);
        between-leg/layover threads render as standalone lines."""
        title_bb = self._format_thread_title(t)
        pax_bb = self._format_thread_participants(t)
        date_col = self.config.get('tracker_date_color') or '#daa520'
        loc_bb = self.tracker_location_bb(t.location)
        status_bb = ''
        st = (t.status or '').strip().lower()
        if st and st not in ('complete', 'ongoing'):
            status_bb = f'[i][{st.title()}][/i]'
        notes_bb = f'[i]{t.notes.strip()}[/i]' if t.notes.strip() else ''
        img_bb = self.thread_car_img(t) if with_img else ''
        img_bb = ' ' + img_bb if img_bb else ''        # at the end of the line

        if t.kind == 'leg':
            parts: List[str] = []
            date_str = self._norm_thread_date(t.date) or (leg.date if leg is not None else '')
            if date_str:
                when = f'{date_str} ({t.time.strip()})' if t.time.strip() else date_str
                parts.append(f'[color={date_col}][b]{when}[/b][/color]')
            elif t.time.strip():
                parts.append(f'[color={date_col}][b]({t.time.strip()})[/b][/color]')
            parts.append(title_bb)
            if loc_bb:
                parts.append(loc_bb)
            if pax_bb:
                parts.append(pax_bb)
            tail = ' '.join(x for x in (status_bb, notes_bb) if x)
            if tail:
                parts.append(tail)
            return '[*]' + ' | '.join(parts) + img_bb

        # between-leg / layover thread
        d_obj = self.thread_date(t)
        if d_obj:
            date_str = d_obj.strftime('%m.%d.%Y') if d_obj.year < 2000 else fmt_date(d_obj)
        else:
            date_str = t.date.strip() or '??.??.??'
        if t.time.strip():
            date_str = f'{date_str} ({t.time.strip()})'
        parts = [f'[color={date_col}][b]{date_str}[/b][/color]', title_bb]
        if loc_bb:
            parts.append(loc_bb)
        if pax_bb:
            parts.append(pax_bb)
        tail = ' '.join(x for x in (status_bb, notes_bb) if x)
        if tail:
            parts.append(tail)
        return ' | '.join(parts) + img_bb

    def location_segments(self, text: str) -> List[Tuple[str, bool]]:
        """Split a location into [(piece, is_car_name)] so car names can be coloured apart from places."""
        text = (text or '').strip()
        names = sorted((str(n) for n in self.config.get('cars', {}).values() if n), key=len, reverse=True)
        if not text or not names:
            return [(text, False)] if text else []
        # a car only as a whole piece of the location: from the start or after , ; & up to , ; & or the end
        # ('Marshalls Falls Park' is a place, not the car)
        pat = re.compile(r'(^|[,;&]\s*)(' + '|'.join(re.escape(n) for n in names) + r')(?=\s*(?:[,;&]|$))', re.I)
        out: List[Tuple[str, bool]] = []
        pos = 0
        for m in pat.finditer(text):
            st, en = m.start(2), m.end(2)
            if st > pos:
                out.append((text[pos:st], False))
            out.append((m.group(2), True))
            pos = en
        if pos < len(text):
            out.append((text[pos:], False))
        return out

    def tracker_location_bb(self, text: str) -> str:
        """A thread location for the tracker: car names green (tracker_car_color), the rest blue
        (tracker_location_color)."""
        loc_col = self.config.get('tracker_location_color') or DEFAULT_CONFIG['tracker_location_color']
        car_col = self.config.get('tracker_car_color') or DEFAULT_CONFIG['tracker_car_color']
        return ''.join(f'[color={car_col if car else loc_col}]{piece}[/color]'
                       for piece, car in self.location_segments(text))

    @staticmethod
    def train_names(service: str) -> List[str]:
        """Train names in a service: quoted names ("Pace Special", 'Night Owl') and the words after a train number
        (No. 8 Empire Builder; No. 63 Maple Leaf & No. 69 Adirondack). Numbers and operators are not names."""
        out = [m.group(0) for m in re.finditer(r'"[^"]+"|“[^”]+”|\'[^\']+\'', service or '')]
        for m in re.finditer(r'\bNo\.\s*[A-Za-z]?\d+[A-Za-z]?\s+([^"“\'&]+?)(?=\s*(?:&|["“\']|$))', service or ''):
            out.append(m.group(1))
        return out

    @staticmethod
    def _mark_text(bb: str, text: str, start: str, end: str) -> str:
        """Wrap the first occurrence of `text` outside BBCode tags in start/end markers."""
        parts = re.split(r'(\[[^\]]*\])', bb)
        for i, part in enumerate(parts):
            if part.startswith('[') or text not in part:
                continue
            parts[i] = part.replace(text, start + text + end, 1)
            return ''.join(parts)
        return bb

    @staticmethod
    def _colour_links(bb: str, col: str) -> str:
        """Put [color] inside every [URL]...[/URL] so the board's link colour can't override ours."""
        return re.sub(r'\[URL=([^\]]*)\](.*?)\[/URL\]',
                      lambda m: f'[URL={m.group(1)}][color={col}]{m.group(2)}[/color][/URL]', bb, flags=re.I | re.S)

    def render_tracker_leg(self, leg: Leg, linked: Optional[set] = None, consist_img: bool = True) -> str:
        """Render a leg line for the Thread Tracker: blue service and route, gold personnel, green consist tag."""
        linked = set() if linked is None else linked
        svc_col = self.config.get('tracker_service_color') or '#5b9bd5'
        loc_col = self.config.get('tracker_location_color') or DEFAULT_CONFIG['tracker_location_color']
        car_col = self.config.get('tracker_car_color') or DEFAULT_CONFIG['tracker_car_color']
        pax_col = self.config.get('tracker_host_color') or '#daa520'

        service = self._link(leg.service, 'service', linked, leg)
        origin = self._link(leg.origin, 'place', linked, leg, 'o')
        dest = self._link(leg.dest, 'place', linked, leg, 'd')
        if self.config.get('italic_holds'):
            origin, dest = (re.sub(r'(\{[^}]*\})', r'[i]\1[/i]', x) for x in (origin, dest))
        via = self.render_via(leg, linked)
        if via:
            dest += ' ' + via
        tail = ''
        if leg.consist:
            tail += f' [color={car_col}][{leg.consist}][/color]'
        # no footnotes in the tracker (owner, 2 Dec)
        pax = self._leg_manifest(leg)
        if pax.upper() == 'EMPTY':
            pax_bb = '[color=#888888]EMPTY[/color]'
        else:
            pax_bb = f'[color={pax_col}]{pax}[/color]'
        img = self.leg_consist_img(leg) if consist_img else ''
        if img:
            tail += ' ' + img
        return self._tracker_line(leg.date, service, self.train_names(leg.service), f'{origin} to {dest}', pax_bb,
                                  f'{fmt_miles(leg.miles)} mi | {leg.duration}{tail}')

    def _tracker_line(self, date: str, service: str, names: List[str], route: str, pax_bb: str, tail: str) -> str:
        """A tracker leg line from its parts, in the tracker's colours."""
        svc_col = self.config.get('tracker_service_color') or '#5b9bd5'
        pax_col = self.config.get('tracker_host_color') or '#daa520'
        for nm in names:
            service = self._mark_text(service, nm, '\x01', '\x02')
        service = self._colour_links(service, svc_col)
        name_col = self.config.get('tracker_train_name_color') or DEFAULT_CONFIG['tracker_train_name_color']
        service = service.replace('\x01', f'[color={name_col}]').replace('\x02', '[/color]')
        loc_col = self.config.get('tracker_route_color') or DEFAULT_CONFIG['tracker_route_color']
        route = self._colour_links(route, loc_col)
        pax_bb = self._colour_links(pax_bb, pax_col)
        return f'{date} | [color={svc_col}]{service}[/color] | [color={loc_col}]{route}[/color] | {pax_bb} | {tail}'

    def tracker_can_combine(self, a: Leg, b: Leg) -> bool:
        """May leg b share a's line in the slimmest tracker? The same consist, people aboard and operator, and b starts
        where a ended, at most tracker_combine_hours (8) later (owner, 22 Dec 2026)."""
        if a.arr is None or b.dep is None:
            return False
        gap = (b.dep - a.arr).total_seconds() / 3600
        if not 0 <= gap <= float(self.config.get('tracker_combine_hours', 8) or 0):
            return False
        return (self.consist_code(a) == self.consist_code(b) and set(self.people(a)) == set(self.people(b)) and not parse_parts(a.passengers) and not parse_parts(b.passengers)
                and self.operator_of(a) == self.operator_of(b)
                and (self.city_of(a.d.name) == self.city_of(b.o.name)
                     or same_place(a.d.name, b.o.name, self.config.get('same_place', []))))

    def render_tracker_legs(self, legs: List[Leg], linked: Optional[set] = None, consist_img: bool = True) -> str:
        """Several legs in a row as one tracker line: every train, each stop with its arrival and departure, the miles
        and times added up. +1, +2... count from the first leg's date."""
        first, last = legs[0], legs[-1]
        if len(legs) == 1:
            return self.render_tracker_leg(first, linked, consist_img)
        linked = set() if linked is None else linked
        car_col = self.config.get('tracker_car_color') or DEFAULT_CONFIG['tracker_car_color']
        pax_col = self.config.get('tracker_host_color') or '#daa520'
        day0 = parse_date(first.date)

        def times(p: Place, leg: Leg) -> Tuple[str, str]:        # (car's, train's), days counted from the first leg
            shift = (parse_date(leg.date) - day0).days
            car, train = ((t[0], t[1], t[2] + shift) if t else None for t in (p.time, p.hold))
            tok = lambda t: f'{t[0]:02d}{t[1]:02d}' + (f' +{t[2]}' if t[2] else '')
            return tok(car) if car else '', f'{{{tok(train)}}}' if train else ''

        def stop(name: str, arr: Tuple[str, str], dep: Tuple[str, str], suffix: str = '') -> str:
            clock = '\u2013'.join(dict.fromkeys(x for x in (arr[0], dep[0]) if x))
            bits = [name, arr[1], f'({clock})' if clock else '', dep[1]]
            return ' '.join(x for x in bits if x) + (f' {suffix.strip()}' if suffix.strip() else '')

        none = ('', '')
        route = [stop(first.o.name, none, times(first.o, first), first.o.suffix)]
        for i, l in enumerate(legs):
            nxt = legs[i + 1] if i + 1 < len(legs) else None
            if nxt is None:
                txt = stop(l.d.name, times(l.d, l), none, l.d.suffix)
            elif l.d.name == nxt.o.name:
                txt = stop(l.d.name, times(l.d, l), times(nxt.o, nxt), l.d.suffix)
            else:                                                # two spots in one city: a yard and the station, say
                txt = (stop(l.d.name, times(l.d, l), none, l.d.suffix) + ' / '
                       + stop(nxt.o.name, none, times(nxt.o, nxt), nxt.o.suffix))
            via = [stop(w.label, none, times(w, l)) for w in l.waypoints if w.name]
            if via:
                txt += f' {self.config.get("via_word", "Via")} ' + (via[0] if len(via) == 1 else
                                                                     ', '.join(via[:-1]) + ' and ' + via[-1])
            route.append(txt)
        route_txt = ' to '.join(route)
        if self.config.get('italic_holds'):
            route_txt = re.sub(r'(\{[^}]*\})', r'[i]\1[/i]', route_txt)
        services, names, had = [], [], []
        op = self.operator_of(first) + ' '
        for l in legs:
            if l.service in had:
                continue
            had.append(l.service)
            txt = self._link(l.service, 'service', linked, l)
            services.append(txt[len(op):] if services and txt.startswith(op) else txt)
            names += [n for n in self.train_names(l.service) if n not in names]
        pax = self._leg_manifest(first)
        pax_bb = '[color=#888888]EMPTY[/color]' if pax.upper() == 'EMPTY' else f'[color={pax_col}]{pax}[/color]'
        tail = f' [color={car_col}][{first.consist}][/color]' if first.consist else ''
        img = self.leg_consist_img(first) if consist_img else ''
        tail += f' {img}' if img else ''
        when = first.date if last.date == first.date else f'{first.date}\u2013{last.date}'
        miles = round(sum(_num(l.miles) for l in legs), 1)
        trains = services[0] if len(services) == 1 else ', '.join(services[:-1]) + ' & ' + services[-1]
        return self._tracker_line(when, trains, names, route_txt, pax_bb,
                                  f'{fmt_miles(miles)} mi | {fmt_duration(sum(l.minutes for l in legs))} '
                                  f'({len(legs)} legs){tail}')

    def tracker_timeline(self, period_key: str, only_legs_with_threads: bool = False) -> Dict:
        """What goes in a period's Thread Tracker, in order. The one rule shared by render_thread_tracker() and
        Log Studio's Threads tab. Returns:
          legs        legs in the period (hidden ones only when a thread hangs on them)
          by_leg      leg_id -> threads during that leg, in date/time order
          by_layover  from_leg -> [(to_leg, thread)] threads during a counted layover, shown right after from_leg
          between     standalone threads (a layover thread whose first leg isn't shown falls back to this)
          orphans     'during a leg' threads whose leg no longer exists
          events      [(sort key, 'leg' | 'between' | 'orphan', Leg or Thread)] in date/time order
          n_threads, total_miles  for the summary line"""
        def _ordered(items, thread_of):
            def _k(pair):
                idx, item = pair
                thr = thread_of(item)
                return (self.thread_date(thr) or Date.max, self.thread_minutes(thr), idx)
            return [x for _, x in sorted(enumerate(items), key=_k)]

        leg_ids_all = {l.leg_id for l in self.legs}
        by_leg: Dict[str, List[Thread]] = {}
        by_layover: Dict[str, List[Tuple[str, Thread]]] = {}
        layover_legs: set = set()
        between: List[Thread] = []
        orphans: List[Thread] = []
        for t in self.threads_for_period(period_key):
            if t.kind == 'leg':
                if t.leg_id in leg_ids_all:
                    by_leg.setdefault(t.leg_id, []).append(t)
                else:
                    orphans.append(t)
                continue
            pair = self.parse_layover_key(t.layover)
            if pair and pair[0] in leg_ids_all:
                by_layover.setdefault(pair[0], []).append((pair[1], t))
                layover_legs.add(pair[0])
                if pair[1] in leg_ids_all:
                    layover_legs.add(pair[1])
            else:
                between.append(t)
        for lid in by_leg:
            by_leg[lid] = _ordered(by_leg[lid], lambda x: x)
        for fid in by_layover:
            by_layover[fid] = _ordered(by_layover[fid], lambda x: x[1])

        legs: List[Leg] = []
        for l in self.legs:
            try:
                d = parse_date(l.date)
            except Exception:
                continue
            if not self.date_in_period(d, period_key):
                continue
            attached = l.leg_id in by_leg or l.leg_id in layover_legs
            if (l.is_hidden or only_legs_with_threads) and not attached:
                continue
            legs.append(l)
        shown = {l.leg_id for l in legs}
        for fid in list(by_layover):
            if fid not in shown:
                between.extend(thr for _to, thr in by_layover.pop(fid))

        events: List[Tuple[Tuple, str, object]] = []
        for idx, l in enumerate(legs):
            mins = l.o.time[0] * 60 + l.o.time[1] if l.o.time is not None else 0
            events.append(((parse_date(l.date), mins, 0, idx), 'leg', l))
        for idx, t in enumerate(between):
            events.append(((self.thread_date(t) or Date(2000, 1, 1), self.thread_minutes(t), 1, idx), 'between', t))
        for idx, t in enumerate(orphans):
            events.append(((self.thread_date(t) or Date(2099, 12, 31), self.thread_minutes(t), 2, idx), 'orphan', t))
        events.sort(key=lambda e: e[0])

        n_threads = (sum(len(by_leg.get(l.leg_id, [])) for l in legs) + len(orphans) + len(between)
                     + sum(len(v) for v in by_layover.values()))
        return {'legs': legs, 'by_leg': by_leg, 'by_layover': by_layover, 'between': between, 'orphans': orphans,
                'events': events, 'n_threads': n_threads, 'total_miles': sum(_num(l.miles) for l in legs)}

    def tracker_status(self, period_key: str, **kw) -> Dict:
        """Size of a period's tracker post against the limit, like post_status() for the Trip Log post."""
        post = self.render_thread_tracker(period_key, **kw)
        size = self.post_bytes(post)
        limit = int(self.config.get('post_limit_bytes', 65000))
        frac = size / limit if limit else 0
        level = 'over' if frac > 1 else ('near' if frac >= self.config.get('post_warn_fraction', 0.85) else 'ok')
        return {'bytes': size, 'limit': limit, 'fraction': frac, 'level': level,
                **self._image_status(post, level, self.tracker_image_cap())}

    def render_thread_tracker(self, period_key: str, wrap_spoiler: bool = False, include_header: bool = True,
                              include_summary: bool = True, only_legs_with_threads: bool = False, diet: int = 0) -> str:
        """The Thread Tracker post for `period_key` (e.g. '1963-2023', '2024', '2025-Q1', '2025-04', or keys joined
        with '+'), in the post format (tracker_format: [dohtml] HTML by default). diet: 0 the full post, 1-4 slimmer
        (TRACKER_DIET). Kept until the log changes."""
        args = (period_key, wrap_spoiler, include_header, include_summary, only_legs_with_threads, diet)
        return self._memo('render_thread_tracker', args,
                          lambda: self.tracker_wrap(self.render_thread_tracker_bb(*args)))

    def render_thread_tracker_bb(self, period_key: str, wrap_spoiler: bool = False, include_header: bool = True,
                                 include_summary: bool = True, only_legs_with_threads: bool = False,
                                 diet: int = 0) -> str:
        """The tracker post as BBCode (before any [dohtml] conversion), e.g. to combine several periods."""
        args = (period_key, wrap_spoiler, include_header, include_summary, only_legs_with_threads, diet)
        return self._memo('render_thread_tracker_bb', args, lambda: self._render_thread_tracker_raw(*args))

    def _render_thread_tracker_raw(self, period_key: str, wrap_spoiler: bool = False, include_header: bool = True,
                                   include_summary: bool = True, only_legs_with_threads: bool = False,
                                   diet: int = 0) -> str:
        args = (period_key, wrap_spoiler, include_header, include_summary, only_legs_with_threads, diet)
        if self.tracker_is_html():          # no picture cap: the greediest rules, a consist picture on every leg
            self._memo_dict()[('tracker_image_rules', args)] = ''
            return self._render_thread_tracker_variant(*args, every_leg=True)
        bb, rules = self.pick_image_rules(
            lambda a, b, r: self._render_thread_tracker_variant(*args, rule_a=a, rule_b=b, reorders=r),
            self.tracker_image_cap())
        self._memo_dict()[('tracker_image_rules', args)] = rules
        return bb

    def tracker_image_rules(self, period_key: str, **kw) -> str:
        """Which picture-thinning rules the period's tracker post needed ('' / 'A' / 'B' / 'A+B')."""
        args = (period_key, kw.get('wrap_spoiler', False), kw.get('include_header', True),
                kw.get('include_summary', True), kw.get('only_legs_with_threads', False), kw.get('diet', 0))
        self.render_thread_tracker(*args)
        return self._memo_dict().get(('tracker_image_rules', args), '')

    def _render_thread_tracker_variant(self, period_key: str, wrap_spoiler: bool = False, include_header: bool = True,
                                       include_summary: bool = True, only_legs_with_threads: bool = False,
                                       diet: int = 0, rule_a: bool = False, rule_b: bool = False, reorders: bool = True,
                                       every_leg: bool = False) -> str:
        period_label = self.tracker_period_label(period_key)
        tl = self.tracker_timeline(period_key, only_legs_with_threads)
        by_leg, by_layover = tl['by_leg'], tl['by_layover']

        breaks = self.blocks_break()
        linked = _DietLinks(diet, self.places_linked_before(period_key) if diet >= 2 else ())
        together: Dict[str, List[Leg]] = {}          # the slimmest tracker: first leg_id -> the legs on its line
        if diet >= 4:
            run: List[Leg] = []
            for _, kind, obj in tl['events']:
                if kind != 'leg':
                    run = []                         # a thread in between keeps the legs around it apart
                elif run and not by_layover.get(run[-1].leg_id) and self.tracker_can_combine(run[-1], obj):
                    run.append(obj)
                else:
                    run = together.setdefault(obj.leg_id, [obj])
        body_lines: List[str] = []
        prev_kind: Optional[str] = None
        prev_leg: Optional[Leg] = None
        prev_date: Optional[Date] = None
        layover_to_targets: set = set()
        img_prev: Optional[Leg] = None
        shown: List[Optional[str]] = [None]          # code of the last picture shown (for rule B)

        def thread_line(t: Thread, leg: Optional[Leg] = None) -> str:
            code = self.thread_img_code(t)
            with_img = not (rule_b and code is not None and code == shown[0])
            if with_img and code is not None:
                shown[0] = code
            return self.render_thread_line(t, leg=leg, with_img=with_img)

        for _, kind, obj in tl['events']:
            if kind == 'leg':
                l: Leg = obj  # type: ignore[assignment]
                if together and l.leg_id not in together:
                    continue                         # on the line of the leg before it
                line_legs = together.get(l.leg_id, [l])
                if prev_kind is not None:
                    if prev_kind == 'layover' and l.leg_id in layover_to_targets:
                        pass  # no extra blank lines between a layover thread and its following leg
                    elif prev_kind not in ('leg', 'layover'):
                        body_lines.append('\n')
                    else:
                        brk = breaks.get(l.leg_id, True)
                        # if legs were skipped (hidden or filtered), fall back to _would_join
                        if prev_leg is not None:
                            p_idx = self.legs.index(prev_leg)
                            c_idx = self.legs.index(l)
                            if c_idx != p_idx + 1:
                                brk = {'break': True, 'join': False}.get(l.block, not self._would_join(prev_leg, l))
                        if brk:
                            body_lines.append('\n')
                due = every_leg or self.consist_img_due(img_prev, l, changes_only=rule_a, reorders=reorders)
                body_lines.append(self.render_tracker_legs(line_legs, linked, due))
                if due and self.leg_consist_img(l):
                    shown[0] = self.consist_code(l)
                l_threads = [(t, x) for x in line_legs for t in by_leg.get(x.leg_id, [])]
                img_prev = l = line_legs[-1]
                if l_threads:
                    body_lines.append('[LIST]')
                    for t, x in l_threads:
                        body_lines.append(thread_line(t, leg=x))
                    body_lines.append('[/LIST]')
                lay_threads = by_layover.get(l.leg_id, [])
                if lay_threads:
                    layover_to_targets = {to_id for to_id, _ in lay_threads}
                    for _to_id, lt in lay_threads:
                        line = thread_line(lt)
                        if line.startswith('[*]'):
                            line = line[3:]
                        body_lines.append(line)
                    prev_kind = 'layover'
                else:
                    layover_to_targets = set()
                    prev_kind = 'leg'
                prev_leg = l
                prev_date = parse_date(l.date)
            else:
                t: Thread = obj  # type: ignore[assignment]
                cur_date = self.thread_date(t)
                if prev_kind is not None:
                    if prev_kind in ('leg', 'layover') or (cur_date is not None and prev_date is not None and cur_date != prev_date):
                        body_lines.append('\n')
                line = thread_line(t)
                if line.startswith('[*]'):
                    line = line[3:]
                body_lines.append(line)
                layover_to_targets = set()
                prev_kind = kind
                prev_leg = None
                prev_date = cur_date

        n_threads = tl['n_threads']
        total_miles = tl['total_miles']

        out_parts: List[str] = []
        if include_header:
            hdr_tmpl = self.config.get('tracker_header') or DEFAULT_CONFIG['tracker_header']
            out_parts.append(hdr_tmpl.replace('{month}', period_label).replace('{period}', period_label))
        if include_summary:
            thr_word = 'thread' if n_threads == 1 else 'threads'
            mi_str = f'{total_miles:,.0f}' if abs(total_miles - round(total_miles)) < 1e-6 else f'{total_miles:,.1f}'
            summary = f'{n_threads} {thr_word} · {mi_str} mi' if total_miles > 0 else f'{n_threads} {thr_word}'
            out_parts.append(f'[align=center][i]{summary}[/i][/align]')

        if body_lines:
            list_block = '\n'.join(body_lines)
        else:
            list_block = '[i]No rail segments or threads recorded for this period.[/i]'

        if wrap_spoiler:
            list_block = f'[spoiler={period_label}]\n{list_block}\n[/spoiler]'

        if out_parts:
            return '\n'.join(out_parts) + '\n\n' + list_block + '\n'
        return list_block + '\n'

    # -------- rooms (overnight room assignments, rooms.csv)
    def railroad_heirs(self) -> Dict[str, Dict[str, object]]:
        """{heir code: {'name', 'note', 'flags', 'skip_owned_today_by'}}: config "railroad_heirs", else DEFAULT_RAILROAD_HEIRS."""
        return self.config.get('railroad_heirs') or DEFAULT_RAILROAD_HEIRS

    def car_heir(self, code: str) -> Optional[Dict[str, object]]:
        """The 1980s-era heir of a car's home railroad (with 'code' added): car_railroads[car]["heir"], else the first
        heir whose flags include the car's home railroad; None when there is none."""
        rails = (self.config.get('car_railroads') or {}).get(code) or {}
        heirs = self.railroad_heirs()
        key = rails.get('heir')
        if not key and rails.get('home'):
            key = next((k for k, h in heirs.items() if rails['home'] in (h.get('flags') or [])), None)
        h = heirs.get(key) if key else None
        if not h:
            return None
        return dict(h, code=key)

    def modern_successors(self) -> Dict[str, Dict[str, object]]:
        """{code: {'name', 'marks', 'from'}}: config "modern_successors", else DEFAULT_MODERN_SUCCESSORS."""
        return self.config.get('modern_successors') or DEFAULT_MODERN_SUCCESSORS

    def car_owned_lines(self) -> List[Tuple[str, List[str]]]:
        """[(label, marks)] for the owned-track lines every car shows: config "car_owned_lines", else DEFAULT_CAR_OWNED_LINES."""
        rows = self.config.get('car_owned_lines') or DEFAULT_CAR_OWNED_LINES
        return [(str(r[0]), [str(m) for m in r[1]]) for r in rows if len(r) >= 2 and r[1]]

    def car_modern(self, code: str) -> Optional[Dict[str, object]]:
        """The modern Class 1 successor of a car's home railroad (with 'code' added): car_railroads[car]["modern"],
        else the first successor whose "from" list has the car's home railroad; None when there is none."""
        rails = (self.config.get('car_railroads') or {}).get(code) or {}
        table = self.modern_successors()
        key = rails.get('modern')
        if not key and rails.get('home'):
            key = next((k for k, h in table.items() if rails['home'] in (h.get('from') or [])), None)
        h = table.get(key) if key else None
        if not h:
            return None
        return dict(h, code=key)

    def car_layouts(self, code: str) -> List[Dict[str, object]]:
        """A car's layouts, oldest first: [{'from': 'MM.DD.YY' or '', 'name', 'plan', 'rooms', 'letters'}]. Config
        "car_layouts", else "car_rooms" (one layout), else DEFAULT_CAR_LAYOUTS, else DEFAULT_CAR_ROOMS."""
        def mine(key):
            for k, v in (self.config.get(key) or {}).items():
                if v and (self.car_code(k) == code or k == code):
                    return v
            return None
        one = lambda rooms: [{'from': '', 'name': '', 'plan': code, 'rooms': rooms}]
        rooms = mine('car_rooms')
        out = mine('car_layouts') or (one(rooms) if rooms is not None else None) or DEFAULT_CAR_LAYOUTS.get(code) \
            or one(DEFAULT_CAR_ROOMS.get(code, []))
        return sorted(out, key=lambda y: parse_date(y['from']) if y.get('from') else Date.min)

    def car_layout(self, code: str, leg: Optional[Leg] = None) -> Dict[str, object]:
        """The layout a car had on a leg, by the leg's date; without a leg, its newest."""
        ys = self.car_layouts(code)
        if leg is None or len(ys) == 1:
            return ys[-1]
        try:
            day = parse_date(leg.date)
        except Exception:
            return ys[-1]
        return next((y for y in reversed(ys) if not y.get('from') or parse_date(y['from']) <= day), ys[0])

    def layout_text(self, code: str, leg: Leg) -> str:
        """Which layout a car had on a leg, in words ('' for a car that always had the same rooms)."""
        ys = self.car_layouts(code)
        if len(ys) < 2:
            return ''
        y = self.car_layout(code, leg)
        i = ys.index(y)
        when = f'from {y["from"]}' if y.get('from') else f'before {ys[i + 1]["from"]}'
        return f'{y["name"]}, {when}' if y.get('name') else when

    def room_stat(self, car: str, room: str, leg: Optional[Leg]) -> str:
        """A room's name in usual rooms and statistics: 'old A' on a layout whose letters mean other rooms."""
        y = self.car_layout(car, leg)
        return f'{y["letters"]} {room}' if y.get('letters') else room

    def same_letters(self, code: str, a: Leg, b: Leg) -> bool:
        return (self.car_layout(code, a).get('letters') or '') == (self.car_layout(code, b).get('letters') or '')

    def car_rooms(self, code: str, leg: Optional[Leg] = None) -> List[Dict[str, object]]:
        """A car's rooms in order: [{'room': 'A', 'kind': 'Drawing room', 'capacity': 2}, ...], as they were on a leg
        (without one, as they are now). 'berth': lengthwise / widthwise, upper / lower, or '' (DEFAULT_ROOM_BERTHS)."""
        layout = self.car_layout(code, leg)
        spec, berths = layout['rooms'], self.car_berths(code, str(layout.get('letters') or ''))
        out: List[Dict[str, object]] = []
        for item in spec:
            try:
                kind, rooms, cap = item[0], item[1], int(item[2])
            except Exception:
                continue
            pets = str(item[3]).strip().lower() if len(item) > 3 else 'extra'
            if pets not in ROOM_PET_RULES:
                pets = 'extra'
            for r in expand_rooms(rooms):
                out.append({'room': r, 'kind': str(kind), 'capacity': cap, 'pets': pets, 'berth': berths.get(r, ''),
                            'emergency': len(item) > 4 and str(item[4]).strip().lower() == 'emergency'})
        return out

    def car_berths(self, code: str, letters: str = '') -> Dict[str, str]:
        """{room: 'lengthwise' | 'widthwise' | 'upper' | 'lower'} for a car (in a layout with letters of its own)."""
        key = f'{code} {letters}' if letters else code
        mine = self.config.get('room_berths') or {}
        return {r: berth for berth, rooms in (mine.get(key) or DEFAULT_ROOM_BERTHS.get(key) or {}).items()
                for r in expand_rooms(rooms)}

    def berth_of(self, car: str, stat_room: str) -> str:
        """The berth of a room as statistics name it (room_stat): 'E', or 'old B'."""
        letters, _sp, room = str(stat_room).rpartition(' ')
        return self.car_berths(car, letters).get(room, '')

    def room_kind(self, info: Dict[str, object]) -> str:
        """'Double bedroom, lengthwise', 'Duplex roomette, upper', 'Drawing room'."""
        return str(info['kind']) + (f', {info["berth"]}' if info.get('berth') else '')

    def berth_habits(self, skip_leg: str = '') -> Dict[str, Dict[str, int]]:
        """{person: {berth: legs}}, most legs first: how often each has had a lengthwise or widthwise bedroom, or an
        upper or lower duplex roomette, over every leg's rooms (skip_leg left out)."""
        out: Dict[str, Dict[str, int]] = {}
        for p, h in self.room_habits(skip_leg).items():
            n: Dict[str, int] = {}
            for (car, room), (legs, _last) in h.items():
                b = self.berth_of(car, room)
                if b:
                    n[b] = n.get(b, 0) + legs
            if n:
                out[p] = dict(sorted(n.items(), key=lambda kv: (-kv[1], kv[0])))
        return out

    @staticmethod
    def berth_text(counts: Dict[str, int]) -> str:
        """{'lengthwise': 5, 'widthwise': 2, 'upper': 1} -> 'lengthwise 5, widthwise 2 · upper 1'."""
        parts = [', '.join(f'{b} {n}' for b, n in counts.items() if BERTH_KINDS.get(b) == kind) for kind in ('bed', 'duplex')]
        return ' · '.join(x for x in parts if x)

    @staticmethod
    def berth_word(counts: Dict[str, int]) -> str:
        """The one they have had in more than half of those legs: 'lengthwise', 'upper duplex'... ('' when none)."""
        top = max(counts, key=lambda b: counts[b]) if counts else ''
        if not top or counts[top] * 2 <= sum(counts.values()):
            return ''
        return f'{top} duplex' if BERTH_KINDS.get(top) == 'duplex' else top

    def room_info(self, code: str, room: str, leg: Optional[Leg] = None) -> Optional[Dict[str, object]]:
        for r in self.car_rooms(code, leg):
            if r['room'] == room:
                return r
        return None

    def is_pet(self, name: str) -> bool:
        """Pets (room_pets, default Gus Pace) never take a place in a room. 'Gus' alone counts as Gus Pace."""
        n = self.aliases.get(name, name).strip().lower()
        for p in self.config.get('room_pets') or []:
            p = self.aliases.get(p, p).strip().lower()
            if n == p or (' ' not in n and p.split(' ')[0] == n):
                return True
        return False

    def room_headcount(self, names: List[str]) -> int:
        return sum(1 for n in names if not self.is_pet(n))

    def room_problem(self, info: Dict[str, object], names: List[str]) -> str:
        """Why these people don't fit in this room ('' when they do), by its capacity and pet rule."""
        pets = [n for n in names if self.is_pet(n)]
        heads = len(names) - len(pets)
        cap = int(info['capacity'])
        kind = str(info['kind']).lower()
        a_kind = ('an ' if kind[:1] in 'aeiou' else 'a ') + kind
        rule = info.get('pets', 'extra')
        if pets and rule == 'no':
            return f'{" and ".join(p.split(" ")[0] for p in pets)} isn\'t allowed in {a_kind}.'
        if rule == 'counts' and heads + len(pets) > cap:
            return f'{a_kind} holds {cap} including {pets[0].split(" ")[0]}, but {heads + len(pets)} are in it.'                 if pets else f'{a_kind} holds {cap}, but {heads} people are in it.'
        if heads > cap:
            return f'{a_kind} holds {cap}, but {heads} people are in it.'
        return ''

    def room_is_full(self, info: Dict[str, object], names: List[str]) -> bool:
        heads = self.room_headcount(names)
        if info.get('pets') == 'counts':
            heads = len(names)
        return bool(names) and heads >= int(info['capacity'])

    def is_overnight(self, leg: Leg) -> bool:
        """True when the car time on the leg overlaps room_night_start..room_night_end (8 PM to 8 AM), in the
        departure town's time zone. Touching the window (arriving at 2000 exactly) doesn't count."""
        if leg.dep is None or leg.arr is None or leg.arr <= leg.dep:
            return False
        def hm(key: str, default: str) -> Tuple[int, int]:
            s = re.sub(r'\D', '', str(self.config.get(key) or default)).zfill(4)
            return int(s[:2]) % 24, int(s[2:4]) % 60
        sh, sm = hm('room_night_start', '2000')
        eh, em = hm('room_night_end', '0800')
        tz = leg.dep.tzinfo
        a, b = leg.dep, leg.arr.astimezone(tz)
        day = a.date() - timedelta(days=1)
        while day <= b.date():
            start = datetime(day.year, day.month, day.day, sh, sm, tzinfo=tz)
            end_day = day + timedelta(days=1) if (eh, em) <= (sh, sm) else day
            end = datetime(end_day.year, end_day.month, end_day.day, eh, em, tzinfo=tz)
            if a < end and b > start:
                return True
            day += timedelta(days=1)
        return False

    def overnight_legs(self, period_key: Optional[str] = None) -> List[Leg]:
        """Overnight legs in log order, optionally only those in one tracker period."""
        out = []
        for l in self.legs:
            if not self.is_overnight(l):
                continue
            if period_key:
                try:
                    if not self.date_in_period(parse_date(l.date), period_key):
                        continue
                except Exception:
                    continue
            out.append(l)
        return out

    def non_overnight_room_legs(self, period_key: Optional[str] = None) -> List[Leg]:
        """Non-overnight legs that still have rooms assigned in rooms.csv, in log order."""
        has_rooms = {r.leg_id for r in self.rooms if r.people or r.note}
        out = []
        for l in self.legs:
            if l.leg_id not in has_rooms or self.is_overnight(l):
                continue
            if period_key:
                try:
                    if not self.date_in_period(parse_date(l.date), period_key):
                        continue
                except Exception:
                    continue
            out.append(l)
        return out

    def room_legs(self, period_key: Optional[str] = None) -> List[Leg]:
        """Legs shown in the Rooms tab: overnight legs plus any non-overnight leg that still has rooms assigned."""
        has_rooms = {r.leg_id for r in self.rooms if r.people or r.note}
        out = []
        for l in self.legs:
            if not self.is_overnight(l) and l.leg_id not in has_rooms:
                continue
            if period_key:
                try:
                    if not self.date_in_period(parse_date(l.date), period_key):
                        continue
                except Exception:
                    continue
            out.append(l)
        return out

    def room_periods(self) -> List[Tuple[str, str]]:
        """Tracker periods (key, label) that have at least one overnight leg or a non-overnight leg with rooms."""
        has_rooms = {r.leg_id for r in self.rooms if r.people or r.note}
        seen: Dict[str, str] = {}
        for l in self.legs:
            if not self.is_overnight(l) and l.leg_id not in has_rooms:
                continue
            try:
                k, lbl = self.tracker_period_for_date(parse_date(l.date))
            except Exception:
                continue
            seen.setdefault(k, lbl)
        return list(seen.items())

    def rooms_for_leg(self, leg_id: str) -> Dict[Tuple[str, str], RoomAssignment]:
        return {(r.car, r.room): r for r in self.rooms if r.leg_id == leg_id and r.people}

    def save_rooms(self, notify: bool = True):
        if getattr(self, '_woke', False):
            self._woke = False
            self.save_virtual(notify=False)
        self.rooms = [r for r in self.rooms if r.people or r.note]
        _write_csv(self.path('rooms.csv'), ROOM_COLUMNS, [r.row() for r in self.rooms])
        self._stamp = self._disk_stamp()
        self._version = getattr(self, '_version', 0) + 1
        if notify:
            self._notify()

    def set_room(self, leg_id: str, car: str, room: str, names: List[str], save: bool = True):
        """Put exactly these people in a room on a leg (an empty list empties it)."""
        if save:
            self.refresh_if_changed()
        clean: List[str] = []
        for n in names:
            n = re.sub(r'\s+', ' ', str(n or '').replace(';', ' ')).strip()
            n = self.aliases.get(n, n)
            if n and n not in clean:
                clean.append(n)
        occ = '; '.join(clean)
        for r in self.rooms:
            if r.leg_id == leg_id and r.car == car and r.room == room:
                r.occupants = occ
                break
        else:
            if occ:
                self.rooms.append(RoomAssignment(leg_id=leg_id, car=car, room=room, occupants=occ))
        woke = False
        if clean:
            clean_set = set(clean)
            for v in self.virtual:
                if v['leg_id'] == leg_id and v['name'] in clean_set and is_awake_note(v.get('note', '')):
                    v['note'] = set_awake_note(v.get('note', ''), False)
                    woke = True
        if occ and self.is_room_skipped(leg_id):
            self.room_skips = [r for r in self.room_skips if r['leg_id'] != leg_id]
            if save:
                _write_csv(self.path('room_skips.csv'), ROOM_SKIP_COLUMNS, self.room_skips)
        self._woke = getattr(self, '_woke', False) or woke        # with a room he isn't awake any more: save_rooms writes that too
        if save:
            self.save_rooms()

    def clear_rooms(self, leg_id: str):
        """Everyone out of every room on a leg. Rooms marked off-limits stay so."""
        self.refresh_if_changed()
        for r in self.rooms:
            if r.leg_id == leg_id and r.off_limits is not None:
                r.occupants = ''
        self.rooms = [r for r in self.rooms if r.leg_id != leg_id or r.off_limits is not None]
        self.save_rooms()

    # -------- off-limits rooms (owner, 24 Dec 2026): used for food, freight... on some legs, so nobody sleeps there
    def off_limits(self, leg_id: str) -> Dict[Tuple[str, str], str]:
        """{(car, room): reason ('' when none was given)} for a leg's off-limits rooms."""
        return {(r.car, r.room): r.off_limits for r in self.rooms if r.leg_id == leg_id and r.off_limits is not None}

    def off_limits_plan(self, leg_ids: Iterable[str], rooms: Iterable[Tuple[str, str]],
                        from_leg: str = '') -> Dict[str, object]:
        """What marking these rooms on these legs comes to: {'spots': [(leg_id, car, room)] the legs have, 'out':
        {leg_id: [people in them now]}}. A leg without the car, or where its rooms went by other letters than on
        from_leg (the leg the rooms were picked on), is passed over."""
        spots, out = [], {}
        rooms = list(dict.fromkeys(tuple(k) for k in rooms))
        for lid in dict.fromkeys(leg_ids):
            leg = self.leg(lid)
            now = self.rooms_for_leg(leg.leg_id)
            for car, room in rooms:
                if car not in self.cars_of(leg) or self.room_info(car, room, leg) is None \
                        or (from_leg and not self.same_letters(car, self.leg(from_leg), leg)):
                    continue
                spots.append((leg.leg_id, car, room))
                if (car, room) in now:
                    out.setdefault(leg.leg_id, []).extend(now[(car, room)].people)
        return {'spots': spots, 'out': out}

    def set_off_limits(self, leg_ids: Iterable[str], rooms: Iterable[Tuple[str, str]], on: bool = True, reason: str = '',
                       from_leg: str = '', save: bool = True) -> Dict[str, object]:
        """Mark rooms off-limits on these legs, with a reason (or open them again: on=False). Whoever was in one stays
        aboard, without a room. Returns {'legs', 'rooms': how many marked or opened, 'out': {leg_id: [people]}, 'undo':
        for undo_off_limits}."""
        if save:
            self.refresh_if_changed()
        by = {(r.leg_id, r.car, r.room): r for r in self.rooms}
        done, out, undo = [], {}, []
        if on:
            plan = self.off_limits_plan(leg_ids, rooms, from_leg)
            out = plan['out']
            for k in plan['spots']:
                r = by.get(k)
                if r is None:
                    r = RoomAssignment(*k)
                    self.rooms.append(r)
                was = (r.occupants, r.note)
                r.occupants, r.note = '', off_limits_note(reason)
                undo.append((k, was, (r.occupants, r.note)))
                done.append(k)
        else:
            for lid in dict.fromkeys(leg_ids):
                for car, room in rooms:
                    r = by.get((lid, car, room))
                    if r is not None and r.off_limits is not None:
                        undo.append(((lid, car, room), (r.occupants, r.note), (r.occupants, '')))
                        r.note = ''
                        done.append((lid, car, room))
        if save and done:
            self.save_rooms()
        return {'legs': list(dict.fromkeys(k[0] for k in done)), 'rooms': len(done), 'out': out, 'undo': undo}

    def undo_off_limits(self, undo: List, save: bool = True) -> List[str]:
        """Take back a set_off_limits. A room changed since is left as it is; so is anyone given another room since:
        those people are returned."""
        if save:
            self.refresh_if_changed()
        stayed: List[str] = []
        for key, was, now in undo:
            r = next((r for r in self.rooms if (r.leg_id, r.car, r.room) == tuple(key)), None)
            if (r.occupants, r.note) != tuple(now) if r is not None else tuple(now) != ('', ''):
                continue
            if r is None:
                r = RoomAssignment(*key)
                self.rooms.append(r)
            roomed = {p for x in self.rooms if x.leg_id == key[0] and x is not r for p in x.people}
            people = RoomAssignment(*key, occupants=was[0]).people
            stayed += [p for p in people if p in roomed and p not in stayed]
            r.occupants, r.note = '; '.join(p for p in people if p not in roomed), was[1]
        self.rooms = [r for r in self.rooms if r.people or r.note]
        if save:
            self.save_rooms()
        return stayed

    def adjoining_room_legs(self, leg_id: str, cars: Optional[Iterable[str]] = None) -> List[Leg]:
        """The overnight legs in a row around this one that carry at least one of these cars (default: any of its own):
        out to the first overnight leg, each way, that carries none."""
        leg = self.leg(leg_id)
        cars = set(cars) if cars else set(self.cars_of(leg))
        legs = [l for l in self.legs if l.leg_id == leg.leg_id or self.is_overnight(l)]
        i = next(n for n, l in enumerate(legs) if l.leg_id == leg.leg_id)
        has = lambda l: bool(cars & set(self.cars_of(l)))
        a = b = i
        while a > 0 and has(legs[a - 1]):
            a -= 1
        while b + 1 < len(legs) and has(legs[b + 1]):
            b += 1
        return legs[a:b + 1]

    # -------- "No rooms needed" (room_skips.csv): overnight legs where nobody sleeps (switching, short hops, etc.)
    def is_room_skipped(self, leg_id: str) -> bool:
        return any(r['leg_id'] == leg_id for r in getattr(self, 'room_skips', []))

    def room_skip_reason(self, leg_id: str) -> str:
        for r in getattr(self, 'room_skips', []):
            if r['leg_id'] == leg_id:
                return (r.get('reason') or '').strip()
        return ''

    # -------- power (run_through.csv; the rules are locos.py's)
    def power_row(self, leg_id: str) -> Dict[str, str]:
        """The owner's word on a leg's power: run_through ('yes', 'no' or '' = automatic), from_leg, owner, note."""
        r = next((x for x in getattr(self, 'power_rows', []) if x['leg_id'] == leg_id), None)
        return dict(r) if r else {c: (leg_id if c == 'leg_id' else '') for c in POWER_COLUMNS}

    def set_power(self, leg_id: str, **fields):
        """Change some of run_through / from_leg / owner / note for a leg (None leaves one as it is); a row with
        nothing left in it is dropped."""
        self.refresh_if_changed()
        row = self.power_row(leg_id)
        for k, v in fields.items():
            if k in POWER_COLUMNS and k != 'leg_id' and v is not None:
                row[k] = str(v).strip()
        rows = [r for r in getattr(self, 'power_rows', []) if r['leg_id'] != leg_id]
        if any(row[c] for c in POWER_COLUMNS if c != 'leg_id'):
            rows.append(row)
        self.power_rows = rows
        _write_csv(self.path('run_through.csv'), POWER_COLUMNS, rows)
        self._stamp = self._disk_stamp()
        self._version = getattr(self, '_version', 0) + 1
        self._notify()

    def save_room_skips(self, notify: bool = True):
        seen = set()
        rows = []
        for r in self.room_skips:
            lid = (r.get('leg_id') or '').strip()
            if lid and lid not in seen:
                seen.add(lid)
                rows.append({'leg_id': lid, 'reason': (r.get('reason') or '').strip()})
        self.room_skips = rows
        _write_csv(self.path('room_skips.csv'), ROOM_SKIP_COLUMNS, rows)
        self._stamp = self._disk_stamp()
        self._version = getattr(self, '_version', 0) + 1
        if notify:
            self._notify()

    def set_room_skip(self, leg_id: str, skip: bool = True, reason: str = '', save: bool = True):
        """Mark or unmark an overnight leg as needing no rooms (stored in room_skips.csv)."""
        if save:
            self.refresh_if_changed()
        self.room_skips = [r for r in self.room_skips if r['leg_id'] != leg_id]
        if skip:
            self.room_skips.append({'leg_id': leg_id, 'reason': (reason or '').strip()})
        if save:
            self.save_room_skips()

    def suggest_room_skips(self, period_key: Optional[str] = None) -> List[Tuple[Leg, str]]:
        """Unroomed, unskipped overnight legs that look like non-sleeping moves (switching moves or short
        morning/evening hops that don't cross the deep-night 0000-0500 core)."""
        out: List[Tuple[Leg, str]] = []
        for l in self.overnight_legs(period_key):
            if self.is_room_skipped(l.leg_id) or self.rooms_for_leg(l.leg_id):
                continue
            if not self.aboard(l):
                continue
            svc = (l.service or '').lower()
            if (l.type_set == 'switch' if l.type_set else 'switching' in svc) or l.is_hidden:
                out.append((l, 'Switching move'))
                continue
            if l.dep is not None and l.arr is not None:
                tz = l.dep.tzinfo
                a, b = l.dep, l.arr.astimezone(tz)
                span_min = (b - a).total_seconds() / 60
                # check if the leg overlaps 00:00..05:00 local
                deep_night = False
                day = a.date()
                while day <= b.date():
                    s0 = datetime(day.year, day.month, day.day, 0, 0, tzinfo=tz)
                    e0 = datetime(day.year, day.month, day.day, 5, 0, tzinfo=tz)
                    if a < e0 and b > s0:
                        deep_night = True
                        break
                    day += timedelta(days=1)
                if not deep_night and span_min <= 240:
                    out.append((l, 'Short evening/morning hop'))
        return out

    def previous_room_leg(self, leg: Leg) -> Optional[Leg]:
        """The latest earlier overnight leg that shares a car with this one (with the same letters) and has rooms
        assigned."""
        cars = set(self.cars_of(leg))
        assigned = {r.leg_id for r in self.rooms if r.people}
        prev = None
        for l in self.legs:
            if l is leg or l.leg_id == leg.leg_id:
                break
            if l.leg_id in assigned and self.is_overnight(l) \
                    and any(self.same_letters(c, l, leg) for c in cars & set(self.cars_of(l))):
                prev = l
        return prev

    def same_cars(self, a: Leg, b: Leg) -> bool:
        """Two legs run exactly the same cars, in any order (FC and CF have the same rooms)."""
        return sorted(self.cars_of(a)) == sorted(self.cars_of(b))

    def room_source_legs(self, leg: Leg) -> List[Leg]:
        """Every other leg with rooms assigned whose consist has the same cars as this one (any order), anywhere in
        the log, nearest to this leg first (earlier before later on a tie). For the Rooms tab's "Copy rooms from"."""
        assigned = {r.leg_id for r in self.rooms if r.people}
        ids = [l.leg_id for l in self.legs]
        here = ids.index(leg.leg_id) if leg.leg_id in ids else len(ids)
        out = [(abs(i - here), 0 if i < here else 1, l) for i, l in enumerate(self.legs)
               if l.leg_id != leg.leg_id and l.leg_id in assigned and self.same_cars(l, leg)
               and all(self.same_letters(c, l, leg) for c in set(self.cars_of(leg)))]
        return [l for _d, _side, l in sorted(out, key=lambda t: (t[0], t[1]))]

    def room_copy_left_out(self, from_leg: str, to_leg: str) -> List[str]:
        """People in a room on from_leg that copy_rooms would leave out: anyone, real or virtual, who isn't on to_leg, or
        whose car or room to_leg doesn't have (or has off-limits)."""
        target = self.leg(to_leg)
        aboard = set(self.aboard(target))
        shut = self.off_limits(to_leg)
        out: List[str] = []
        for (car, room), r in sorted(self.rooms_for_leg(from_leg).items()):
            for p in r.people:
                if (not self.room_carries(car, room, from_leg, target) or p not in aboard or (car, room) in shut) \
                        and p not in out:
                    out.append(p)
        return out

    def room_carries(self, car: str, room: str, from_leg: str, target: Leg) -> bool:
        """Whether a room on one leg is there on another: the car is in its consist, with that room, by those letters."""
        if car not in self.cars_of(target):
            return False
        try:
            if not self.same_letters(car, self.leg(from_leg), target):
                return False
        except KeyError:
            pass
        return len(self.car_layouts(car)) < 2 or self.room_info(car, room, target) is not None

    def copy_rooms(self, from_leg: str, to_leg: str) -> int:
        """Copy one leg's rooms onto another, replacing what it had. Only cars in the target's consist, rooms they
        had by then, and people on the target leg are copied. Off-limits rooms come along, and those already marked on
        the target stay so, with nobody in them. Virtual people too are copied only when they are on the target leg (owner,
        24 Dec 2026; before that they came along). Returns how many rooms were filled."""
        self.refresh_if_changed()
        target = self.leg(to_leg)
        aboard = set(self.aboard(target))
        shut = {**{k: why for k, why in self.off_limits(from_leg).items() if self.room_carries(*k, from_leg, target)},
                **self.off_limits(to_leg)}
        self.rooms = [r for r in self.rooms if r.leg_id != to_leg] \
            + [RoomAssignment(to_leg, c, rm, '', off_limits_note(why)) for (c, rm), why in sorted(shut.items())]
        n = 0
        placed = set()
        virt_before = [(v['leg_id'], v['name'], v.get('note', '')) for v in self.virtual if v['leg_id'] == to_leg]
        for (car, room), r in sorted(self.rooms_for_leg(from_leg).items()):
            if not self.room_carries(car, room, from_leg, target) or (car, room) in shut:
                continue
            names = [p for p in r.people if p in aboard]
            if names:
                self.set_room(to_leg, car, room, names, save=False)
                placed.update(names)
                n += 1
        src_awake = set(self.awake_people(from_leg))
        if src_awake:
            for v in self.virtual:
                if v['leg_id'] == to_leg and v['name'] in src_awake and v['name'] not in placed and not is_awake_note(v.get('note', '')):
                    v['note'] = set_awake_note(v.get('note', ''), True)
        if n and self.is_room_skipped(to_leg):
            self.room_skips = [r for r in self.room_skips if r['leg_id'] != to_leg]
            _write_csv(self.path('room_skips.csv'), ROOM_SKIP_COLUMNS, self.room_skips)
        virt_after = [(v['leg_id'], v['name'], v.get('note', '')) for v in self.virtual if v['leg_id'] == to_leg]
        if virt_after != virt_before:
            self.save_virtual(notify=False)
        self.save_rooms()
        return n

    def room_check(self, leg: Leg) -> Dict[str, object]:
        """Room problems on one leg: {'issues': [{'level', 'car', 'room', 'message'}], 'unassigned': [names],
        'awake': [names], 'assigned': {name: (car, room)}, 'skipped': bool, 'skip_reason': str}. Levels: 'error'
        (over capacity, someone in two rooms, a room or car that isn't on the leg) and 'warn' (someone not on the
        leg's manifest, a leg that isn't overnight)."""
        rooms = self.rooms_for_leg(leg.leg_id)
        cars = self.cars_of(leg)
        aboard = self.aboard(leg)
        awake = self.awake_people(leg.leg_id)
        awake_set = set(awake)
        skipped = self.is_room_skipped(leg.leg_id)
        skip_reason = self.room_skip_reason(leg.leg_id)
        issues: List[Dict[str, str]] = []
        where: Dict[str, List[Tuple[str, str]]] = {}
        has_room_rows = bool(rooms) or any(r.leg_id == leg.leg_id and (r.people or r.note) for r in self.rooms)
        if has_room_rows and not self.is_overnight(leg):
            issues.append({'level': 'warn', 'car': '', 'room': '', 'action': 'prune_rooms',
                           'message': 'This leg is not overnight, but it has rooms assigned.'})
        for (car, room), r in sorted(rooms.items()):
            label = f'{self.car_name(car)} {room}'
            info = self.room_info(car, room, leg)
            if car not in cars:
                issues.append({'level': 'error', 'car': car, 'room': room, 'stray': 'room',
                               'message': f'{label}: {self.car_name(car)} is not in this leg\'s consist.'})
            elif info is None:
                issues.append({'level': 'error', 'car': car, 'room': room, 'stray': 'room',
                               'message': f'{label}: {self.car_name(car)} has no room {room}'
                                          + (f' on this leg ({self.layout_text(car, leg)}).'
                                             if self.layout_text(car, leg) else '.')})
            if r.off_limits is not None:
                issues.append({'level': 'error', 'car': car, 'room': room,
                               'message': f'{label} is off-limits' + (f' ({r.off_limits})' if r.off_limits else '')
                                          + f', but {", ".join(r.people)} {"is" if len(r.people) == 1 else "are"} in it.'})
            if info is not None:
                why = self.room_problem(info, r.people)
                if why:
                    issues.append({'level': 'error', 'car': car, 'room': room, 'message': f'{label}: {why}'})
            for p in r.people:
                where.setdefault(p, []).append((car, room))
                if p not in aboard:
                    issues.append({'level': 'warn', 'car': car, 'room': room, 'stray': 'person',
                                   'message': f'{label}: {p} is not on this leg.'})
        for p, spots in where.items():
            if len(spots) > 1:
                names = ', '.join(f'{self.car_name(c)} {rm}' for c, rm in spots)
                issues.append({'level': 'error', 'car': spots[0][0], 'room': spots[0][1],
                               'message': f'{p} is in more than one room: {names}.'})
        night = self.is_overnight(leg)                     # who rides only by day of an overnight leg, or is marked awake, needs no room
        unassigned = [] if (skipped and not rooms) else [
            p for p in aboard if p not in where and p not in awake_set
            and not (night and p in self.parts(leg) and not self.is_overnight(self.part(leg, p)))]
        return {'issues': issues, 'unassigned': unassigned, 'awake': awake,
                'assigned': {p: spots[0] for p, spots in where.items()},
                'skipped': skipped, 'skip_reason': skip_reason}


    # -------- virtual people (virtual_people.csv): aboard a leg for the Rooms tab, in no post and no statistic
    def virtual_people(self, leg_id: str) -> List[str]:
        """Virtual people on a leg, in the order added. Anyone since added to the leg's passengers is real, not virtual."""
        try:
            real = set(self.people(self.leg(leg_id)))
        except KeyError:
            real = set()
        out: List[str] = []
        for r in self.virtual:
            if r['leg_id'] == leg_id and r['name'] not in real and r['name'] not in out:
                out.append(r['name'])
        return out

    def awake_people(self, leg_id: str) -> List[str]:
        """Virtual people explicitly designated awake on a leg (no sleeping room needed; kept in virtual_people.csv note)."""
        try:
            real = set(self.people(self.leg(leg_id)))
        except KeyError:
            real = set()
        out: List[str] = []
        for r in self.virtual:
            if r['leg_id'] == leg_id and r['name'] not in real and r['name'] not in out and is_awake_note(r.get('note', '')):
                out.append(r['name'])
        return out

    def is_awake(self, leg_id: str, name: str) -> bool:
        return name in self.awake_people(leg_id)

    def set_awake(self, leg_ids: Iterable[str], names: Iterable[str], on: bool = True,
                  save: bool = True) -> Dict[str, object]:
        """Mark or unmark virtual people as awake on these legs (stored in virtual_people.csv's note). Marking awake
        adds them to the leg as virtual if needed and takes them out of any room on it; clearing leaves them aboard.
        Returns {'legs', 'rooms', 'undo'} (undo works with undo_aboard)."""
        if save:
            self.refresh_if_changed()
        ids, who = set(leg_ids), self.person_names(names)
        undo: Dict[str, object] = {'legs': {}, 'virtual_added': [], 'virtual': [], 'rooms': [], 'notes': [], 'names': who, 'add': on}
        touched: List[str] = []
        by_key = {(v['leg_id'], v['name']): v for v in self.virtual}
        for l in self.legs:
            lid = l.leg_id
            if lid not in ids:
                continue
            real = set(self.people(l))
            changed_leg = False
            for n in who:
                if n in real:
                    continue
                v = by_key.get((lid, n))
                if on:
                    if v is None:
                        v = {'leg_id': lid, 'name': n, 'note': 'awake', 'part': ''}
                        self.virtual.append(v)
                        by_key[(lid, n)] = v
                        undo['virtual_added'].append((lid, n))
                        changed_leg = True
                    elif not is_awake_note(v.get('note', '')):
                        undo['notes'].append((lid, n, v.get('note', '')))
                        v['note'] = set_awake_note(v.get('note', ''), True)
                        changed_leg = True
                    for r in self.rooms:
                        if r.leg_id == lid and n in r.people:
                            undo['rooms'].append({**r.row(), 'people': [n], 'note': ''})
                            r.occupants = '; '.join(p for p in r.people if p != n)
                            changed_leg = True
                else:
                    if v is not None and is_awake_note(v.get('note', '')):
                        undo['notes'].append((lid, n, v.get('note', '')))
                        v['note'] = set_awake_note(v.get('note', ''), False)
                        changed_leg = True
            if changed_leg:
                touched.append(lid)
        if undo['rooms']:
            self.rooms = [r for r in self.rooms if r.people or r.note]
        if save and touched:
            self._save_aboard(False, bool(undo['virtual_added'] or undo['notes']), bool(undo['rooms']))
        return {'legs': touched, 'rooms': sum(len(r['people']) for r in undo['rooms']), 'undo': undo}

    def aboard(self, leg: Leg) -> List[str]:
        """Everyone on a leg for room purposes: its passengers, then its virtual people."""
        real = self.people(leg)
        return real + [p for p in self.virtual_people(leg.leg_id) if p not in real]

    @staticmethod
    def name_key(name: str):
        """For sorting names as they're written, with numbers in order: Bodyguard #2 before Bodyguard #10."""
        return [(0, int(t), '') if t.isdigit() else (1, 0, t) for t in re.split(r'([0-9]+)', (name or '').casefold()) if t]

    def rooming_order(self, leg: Leg) -> List[str]:
        """Everyone to choose from for a room on a leg (owner, 24 Dec 2026): first those without one, by name, then the
        rest by room, in the train's order; anyone in a room that isn't on the leg comes last."""
        spots = {k: i for i, k in enumerate(self._leg_room_keys(leg))}
        at: Dict[str, int] = {}
        for k, r in self.rooms_for_leg(leg.leg_id).items():
            for p in r.people:
                at[p] = min(at.get(p, len(spots)), spots.get(k, len(spots)))
        names = list(dict.fromkeys(self.aboard(leg) + list(at)))
        return sorted(names, key=lambda p: (at.get(p, -1), self.name_key(p)))

    def looks_real(self, name: str) -> bool:
        """A virtual person whose name looks like a real one: no digit, and no word from NOT_REAL_NAME_WORDS (Generic,
        jobs and titles like Bodyguard, Journo, Director, Lead or Spox, family words like Nephew or Sister-in-Law) or config "not_real_name_words"."""
        n = (name or '').strip()
        if not n or re.search(r'\d', n):
            return False
        low = n.lower()
        if re.search(r'\bin[- ]laws?\b', low):
            return False
        extra = {str(w).strip().lower() for w in (self.config.get('not_real_name_words') or []) if str(w).strip()}
        for w in re.findall(r"[a-z]+", low):
            if w in extra or w in NOT_REAL_NAME_WORDS:
                return False
            for pre in ('great', 'grand', 'step', 'half'):     # stepsister, grandnephew, greatgrandson, halfbrother
                while w.startswith(pre) and len(w) > len(pre) + 2:
                    w = w[len(pre):]
                    if w in NOT_REAL_NAME_WORDS or w in extra:
                        return False
        return True

    def real_looking_virtual(self, leg_id: str) -> List[str]:
        return [p for p in self.virtual_people(leg_id) if self.looks_real(p)]

    def save_virtual(self, notify: bool = True):
        seen = set()
        rows = []
        for r in self.virtual:
            k = (r['leg_id'], r['name'])
            if r['leg_id'] and r['name'] and k not in seen:
                seen.add(k)
                rows.append(r)
        self.virtual = rows
        _write_csv(self.path('virtual_people.csv'), VIRTUAL_COLUMNS, rows)
        self._stamp = self._disk_stamp()
        self._version = getattr(self, '_version', 0) + 1
        if notify:
            self._notify()

    def add_virtual(self, leg_id: str, name: str, save: bool = True) -> str:
        """Add a virtual person to a leg (no-op when they are already aboard). Returns the cleaned name."""
        if save:
            self.refresh_if_changed()
        n = re.sub(r'\s+', ' ', str(name or '').replace(';', ' ')).strip()
        n = self.aliases.get(n, n)
        if not n:
            return ''
        try:
            on_leg = n in self.aboard(self.leg(leg_id))
        except KeyError:
            on_leg = False
        if not on_leg:
            self.virtual.append({'leg_id': leg_id, 'name': n, 'note': '', 'part': ''})
            if save:
                self.save_virtual()
        return n

    def remove_virtual(self, leg_id: str, name: str):
        """Take a virtual person off a leg, and out of any room on it."""
        self.refresh_if_changed()
        self.virtual = [r for r in self.virtual if not (r['leg_id'] == leg_id and r['name'] == name)]
        for r in self.rooms:
            if r.leg_id == leg_id and name in r.people:
                r.occupants = '; '.join(p for p in r.people if p != name)
        self.save_virtual()
        self.save_rooms()

    def prune_virtual(self):
        """Drop virtual rows for people who are now passengers on that leg (made real). Saves only if any went."""
        before = len(self.virtual)
        real = {l.leg_id: set(self.people(l)) for l in self.legs}
        self.virtual = [r for r in self.virtual if r['name'] not in real.get(r['leg_id'], set())]
        if len(self.virtual) != before:
            self.save_virtual()

    def _family_refs_for(self, name: str) -> int:
        """How many references to `name` exist in family_tree.json (people entry, links, views)."""
        path = self.path('family_tree.json')
        if not os.path.exists(path):
            return 0
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
        except Exception:
            return 0
        n = 0
        if name in (data.get('people') or {}):
            n += 1
        for lk_ in (data.get('links') or []):
            if lk_.get('a') == name or lk_.get('b') == name:
                n += 1
        for v in (data.get('views') or []):
            if name in (v.get('members') or []) or name in (v.get('hidden') or []) or name in (v.get('pos') or {}):
                n += 1
        return n

    def all_virtual_people(self) -> List[Dict]:
        """Summary of every distinct virtual person across virtual_people.csv, rooms.csv, and family_tree.json,
        sorted by virtual leg count descending then name."""
        leg_by_id = {l.leg_id: l for l in self.legs}
        real_by_leg = {l.leg_id: set(self.people(l)) for l in self.legs}
        real_anywhere = set()
        for s_ in real_by_leg.values():
            real_anywhere.update(s_)
        by_name: Dict[str, Dict] = {}
        for r in self.virtual:
            lid, nm = r['leg_id'], r['name']
            if not lid or not nm or nm in real_by_leg.get(lid, set()):
                continue
            ent = by_name.setdefault(nm, {'name': nm, 'legs': [], 'room_legs': [], 'miles': 0.0})
            if lid not in ent['legs']:
                ent['legs'].append(lid)
                leg = leg_by_id.get(lid)
                if leg is not None:
                    ent['miles'] += self.ridden(leg, nm)[0]
        for ra in self.rooms:
            for nm in ra.people:
                if nm in by_name and nm not in real_by_leg.get(ra.leg_id, set()):
                    if ra.leg_id not in by_name[nm]['room_legs']:
                        by_name[nm]['room_legs'].append(ra.leg_id)
        out = []
        for nm, ent in by_name.items():
            ent['legs'].sort()
            ent['room_legs'].sort()
            ent['n_legs'] = len(ent['legs'])
            ent['n_rooms'] = len(ent['room_legs'])
            ent['is_real_elsewhere'] = nm in real_anywhere
            ent['looks_real'] = self.looks_real(nm)
            ent['family_refs'] = 0 if ent['is_real_elsewhere'] else self._family_refs_for(nm)
            out.append(ent)
        out.sort(key=lambda x: (-x['n_legs'], -x['miles'], x['name']))
        return out

    def _clean_name(self, new: str) -> str:
        new = re.sub(r'\s+', ' ', str(new or '').replace(';', ' ')).strip()
        return self.aliases.get(new, new)

    def rename_check(self, old: str, new: str) -> Dict:
        """What rename_person would touch: {'old', 'new', 'legs', 'virtual', 'threads', 'rooms': counts, 'exists': new is somebody already,
        'both': legs with both aboard, who would be one person, 'why': it can't be done}."""
        new = self._clean_name(new)
        aboard = {l.leg_id: set(self.aboard(l)) for l in self.legs}
        th = [set(self.thread_people(t)) for t in self.threads]
        why = ('Type the new name.' if not new else 'That is the name now.' if new == old else
               '' if parse_passengers(build_manifest([new]), self.aliases) == [new] else f'"{new}" can\'t be written in a passenger list.')
        return {'old': old, 'new': new, 'why': why, 'legs': sum(old in self.people(l) for l in self.legs),
                'virtual': sum(old in self.virtual_people(l.leg_id) for l in self.legs), 'threads': sum(old in x for x in th),
                'rooms': sum(old in [self.aliases.get(p, p) for p in r.people] for r in self.rooms),
                'exists': any(new in x for x in [*aboard.values(), *th]), 'both': [i for i, x in aboard.items() if old in x and new in x]}

    def rename_person(self, old: str, new: str) -> Dict:
        """Somebody's name changed everywhere at once, real or virtual (owner, 27 Dec 2026): passenger lists, threads' participants, virtual people,
        rooms, packages, room plans, who pays, the family tree. Real stays real and virtual virtual. When `new` is somebody already the two become one.
        What is written in prose (thread titles and notes, posts) isn't touched. undo() takes it back. Returns rename_check's figures."""
        self.refresh_if_changed()
        got = self.rename_check(old, new)
        if got['why']:
            raise ValueError(got['why'])
        new = got['new']
        before = {}
        for name in ('train_log.csv', 'threads.csv', 'virtual_people.csv', 'rooms.csv', 'family_tree.json', 'fare_payers.csv', 'log_config.json'):
            try:
                with open(self.path(name), 'rb') as f:
                    before[name] = f.read()
            except OSError:
                before[name] = None

        def swapped(text: str) -> str:
            was = parse_passengers(text, self.aliases)
            if old not in was:
                return text
            want = list(dict.fromkeys(new if p == old else p for p in was))
            plain = re.sub(r'(?<!\w)' + re.escape(old) + r'(?![\w])', lambda _m: new, text)
            if parse_passengers(plain, self.aliases) == want:         # written out: only the name changes
                return plain
            parts = {new if p == old else p: v for p, v in parse_parts(text, self.aliases).items()}
            return build_manifest(want, parts) + (' et al' if re.search(r'\bet\s+al\.?\s*$', text) else '')

        n = 0
        for l in self.legs:
            text = swapped(l.passengers or '')
            n += text != (l.passengers or '')
            l.passengers = text if text != (l.passengers or '') else l.passengers
        if n:
            self.save()
        n = 0
        for t in self.threads:
            text = swapped(t.participants or '')
            n += text != (t.participants or '')
            t.participants = text if text != (t.participants or '') else t.participants
        if n:
            self.save_threads()
        self.rename_virtual(old, new)                                # the rest of what goes by name
        cfg, was = self.config, json.dumps(self.config, sort_keys=True)
        for plan in cfg.get('room_plans') or []:
            for k, who in (plan.get('rooms') or {}).items():
                plan['rooms'][k] = list(dict.fromkeys(new if p == old else p for p in who))
        people = cfg.get('people') or {}
        if old in people:
            people.setdefault(new, people[old])
            people.pop(old)
        if json.dumps(cfg, sort_keys=True) != was:
            self.save_config(notify=False)
        self.reload()
        self._notify()
        self._renamed = {'old': old, 'new': new, 'files': before, 'stamp': self._disk_stamp(), 'when': datetime.now()}
        return got

    def rename_virtual(self, old: str, new: str, include_family: bool = True) -> Dict:
        """Bulk-rename a virtual person everywhere: virtual_people.csv, rooms.csv (on legs where they were virtual /
        not a real passenger), and family_tree.json (when include_family=True and `old` is not a real passenger
        elsewhere). Deduplicates rows and room occupants cleanly if `new` already exists (merging them), and prunes
        virtual rows on legs where `new` is already a real passenger."""
        old = str(old or '').strip()
        new = re.sub(r'\s+', ' ', str(new or '').replace(';', ' ')).strip()
        new = self.aliases.get(new, new)
        if not old or not new or new == old:
            raise ValueError('Give a different, non-empty new name.')
        self.refresh_if_changed()
        before = {}                                            # for undo()
        for name in ('virtual_people.csv', 'rooms.csv', 'family_tree.json', 'fare_payers.csv', 'log_config.json'):
            try:
                with open(self.path(name), 'rb') as f:
                    before[name] = f.read()
            except OSError:
                before[name] = None

        real_by_leg = {l.leg_id: set(self.people(l)) for l in self.legs}
        real_anywhere = set()
        for s_ in real_by_leg.values():
            real_anywhere.update(s_)
        v_legs = {r['leg_id'] for r in self.virtual if r['name'] == old}

        virtual_rows = 0
        pruned_real = 0
        kept_virtual = []
        for r in self.virtual:
            if r['name'] == old:
                if new in real_by_leg.get(r['leg_id'], set()):
                    pruned_real += 1
                    continue
                r = dict(r)
                r['name'] = new
                virtual_rows += 1
            kept_virtual.append(r)
        self.virtual = kept_virtual

        rooms_rows = 0
        for ra in self.rooms:
            if old in ra.people and (ra.leg_id in v_legs or old not in real_by_leg.get(ra.leg_id, set())):
                seen_p = []
                for p in ra.people:
                    p2 = new if p == old else p
                    if p2 not in seen_p:
                        seen_p.append(p2)
                ra.occupants = '; '.join(seen_p)
                rooms_rows += 1

        family_refs = 0
        if include_family and old not in real_anywhere:
            fpath = self.path('family_tree.json')
            if os.path.exists(fpath):
                try:
                    with open(fpath, encoding='utf-8') as f:
                        fdata = json.load(f)
                except Exception:
                    fdata = None
                if isinstance(fdata, dict):
                    people = fdata.get('people')
                    if isinstance(people, dict) and old in people:
                        old_info = people.pop(old)
                        if new in people and isinstance(people[new], dict) and isinstance(old_info, dict):
                            for k, v in old_info.items():
                                if v and not people[new].get(k):
                                    people[new][k] = v
                        else:
                            people[new] = old_info
                        family_refs += 1
                    links = fdata.get('links')
                    if isinstance(links, list):
                        new_links = []
                        seen_links = set()
                        for lk_ in links:
                            a, b = lk_.get('a'), lk_.get('b')
                            if a == old or b == old:
                                lk_ = dict(lk_)
                                if a == old:
                                    lk_['a'] = new
                                if b == old:
                                    lk_['b'] = new
                                family_refs += 1
                            a2, b2 = lk_.get('a'), lk_.get('b')
                            if a2 == b2:
                                continue
                            kind = lk_.get('kind')
                            key = (kind, tuple(sorted((a2, b2)))) if kind == 'partner' else (kind, a2, b2)
                            if key not in seen_links:
                                seen_links.add(key)
                                new_links.append(lk_)
                        fdata['links'] = new_links
                    views = fdata.get('views')
                    if isinstance(views, list):
                        for v in views:
                            changed_v = False
                            for field in ('members', 'hidden'):
                                lst = v.get(field)
                                if isinstance(lst, list) and old in lst:
                                    ded = []
                                    for x in lst:
                                        x2 = new if x == old else x
                                        if x2 not in ded:
                                            ded.append(x2)
                                    v[field] = ded
                                    changed_v = True
                            pos = v.get('pos')
                            if isinstance(pos, dict) and old in pos:
                                old_pos = pos.pop(old)
                                pos.setdefault(new, old_pos)
                                changed_v = True
                            if changed_v:
                                family_refs += 1
                    dismissed = fdata.get('dismissed')
                    if isinstance(dismissed, list):
                        for i, d_ in enumerate(dismissed):
                            if isinstance(d_, str) and old in d_:
                                dismissed[i] = d_.replace(old, new)
                                family_refs += 1
                    if family_refs > 0:
                        with open(fpath, 'w', encoding='utf-8') as f:
                            json.dump(fdata, f, indent=2, ensure_ascii=False)

        if virtual_rows or pruned_real:
            self.save_virtual(notify=False)
        if rooms_rows:
            self.save_rooms(notify=False)
        try:
            import recovery
            recovery.renamed(self, old, new)            # who pays, kept by name
        except ImportError:
            pass
        try:
            import packages
            packages.renamed(self, old, new)
        except ImportError:
            pass
        try:
            import orgchart
            orgchart.renamed(self, old, new)
        except ImportError:
            pass
        if virtual_rows or pruned_real or rooms_rows or family_refs:
            self._stamp = self._disk_stamp()
            self._version = getattr(self, '_version', 0) + 1
            self._notify()
            self._renamed = {'old': old, 'new': new, 'files': before, 'stamp': self._disk_stamp(), 'when': datetime.now()}
        return {
            'old': old, 'new': new,
            'virtual_rows': virtual_rows, 'rooms_rows': rooms_rows,
            'family_refs': family_refs, 'pruned_real': pruned_real,
            'looks_real': self.looks_real(new),
        }

    # -------- usual rooms (owner, 7 Dec 2026): where each person most often slept, among the rooms a leg has
    def room_habits(self, skip_leg: str = '') -> Dict[str, Dict[Tuple[str, str], List[int]]]:
        """{person: {(car, room): [times, position of the latest of those legs in log order]}} over every leg's rooms
        (skip_leg left out, so a leg's own rooms don't count towards its suggestions). Rooms are named by room_stat."""
        pos = {l.leg_id: i for i, l in enumerate(self.legs)}
        out: Dict[str, Dict[Tuple[str, str], List[int]]] = {}
        for r in self.rooms:
            if r.leg_id == skip_leg or r.leg_id not in pos:
                continue
            for p in r.people:
                p = self.aliases.get(p, p)
                h = out.setdefault(p, {}).setdefault((r.car, self.room_stat(r.car, r.room, self.legs[pos[r.leg_id]])), [0, -1])
                h[0] += 1
                h[1] = max(h[1], pos[r.leg_id])
        return out

    def night_minutes(self, a: datetime, b: datetime) -> int:
        """Minutes of a..b inside the overnight window (config common_room_night, default 2100 to 0700), in a's time
        zone (as is_overnight). An 8 PM to 2 PM leg counts 2100 to 0700: 600 minutes."""
        if a is None or b is None or b <= a:
            return 0
        def hm(v, default):
            t = re.sub(r'\D', '', str(v or default)).zfill(4)
            return int(t[:2]) % 24, int(t[2:4]) % 60
        night = self.config.get('common_room_night') or ['2100', '0700']
        (sh, sm), (eh, em) = hm(night[0], '2100'), hm(night[1], '0700')
        tz = a.tzinfo
        b = b.astimezone(tz)
        total = 0.0
        day = a.date() - timedelta(days=1)
        while day <= b.date():
            start = datetime(day.year, day.month, day.day, sh, sm, tzinfo=tz)
            end_day = day + timedelta(days=1) if (eh, em) <= (sh, sm) else day
            end = datetime(end_day.year, end_day.month, end_day.day, eh, em, tzinfo=tz)
            lo, hi = max(a, start), min(b, end)
            if hi > lo:
                total += (hi - lo).total_seconds() / 60
            day += timedelta(days=1)
        return int(round(total))

    def overnight_rooms(self) -> Dict[str, Dict[str, object]]:
        return self._memo('overnight_rooms', (), self._overnight_rooms_raw)

    def _overnight_rooms_raw(self) -> Dict[str, Dict[str, object]]:
        """Everyone's overnight minutes aboard (night_minutes of each leg they ride and each counted layover they are
        credited with) and how many of them were spent in each room: {person: {'total', 'roomed', 'rooms': {(car,
        room): minutes}}}. A layover's room is the one they had on the leg that brought them in (else the next one)."""
        out: Dict[str, Dict[str, object]] = {}
        where: Dict[str, Dict[str, Tuple[str, str]]] = {}
        by_id = {l.leg_id: l for l in self.legs}
        for r in self.rooms:
            for p in r.people:
                where.setdefault(r.leg_id, {})[self.aliases.get(p, p)] = (r.car, self.room_stat(r.car, r.room,
                                                                                               by_id.get(r.leg_id)))
        def add(p, mins, room):
            d = out.setdefault(p, {'total': 0, 'roomed': 0, 'rooms': {}})
            d['total'] += mins
            if room:
                d['roomed'] += mins
                d['rooms'][room] = d['rooms'].get(room, 0) + mins
        for l in self.legs:
            if self.night_minutes(l.dep, l.arr):
                for p in self.people(l):
                    q = self.ride(l, p)
                    mins = self.night_minutes(q.dep, q.arr)
                    if mins:
                        add(p, mins, where.get(l.leg_id, {}).get(p))
        for lay in self.layovers():
            mins = self.night_minutes(lay.arr, lay.dep)
            if mins:
                for p in lay.credited:
                    add(p, mins, where.get(lay.from_leg, {}).get(p) or where.get(lay.to_leg, {}).get(p))
        return out

    def common_rooms(self, name: str) -> List[Tuple[str, str, float]]:
        """The rooms a person spent more than common_room_share (default 20%) of their overnight hours aboard in,
        most first: [(car, room, share)]; when none passes it but they had a room overnight, just their top room. Overnight hours = night_minutes over every leg and counted layover they
        were aboard for (config common_room_basis "roomed": only those with a room on record)."""
        d = self.overnight_rooms().get(self.aliases.get(name, name))
        if not d:
            return []
        base = d['roomed'] if self.config.get('common_room_basis') == 'roomed' else d['total']
        share = float(self.config.get('common_room_share', 0.2))
        if not base:
            return []
        rows = sorted(((c, r, m / base) for (c, r), m in d['rooms'].items()), key=lambda t: (-t[2], t[0], t[1]))
        # none past the share but they did have a room overnight: their top room (owner, 7 Dec 2026)
        return [t for t in rows if t[2] > share] or rows[:1]

    def room_top(self, k: int = 3) -> List[Dict[str, object]]:
        """Everyone who has had a room, real or virtual, with their k most common rooms of all time (fewer when they
        have had fewer rooms), most legs first, the latest first on a tie: [{'name', 'virtual': never a passenger,
        'nights': legs with any room, 'rooms': [(car, room, legs)]}], most legs first."""
        habits = self.room_habits()
        real = set(self.roster)
        out = []
        for p, h in habits.items():
            ranked = sorted(h.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))[:k]
            out.append({'name': p, 'virtual': p not in real, 'nights': sum(v[0] for v in h.values()),
                        'rooms': [(c, r, v[0]) for (c, r), v in ranked]})
        out.sort(key=lambda d: (-int(d['nights']), d['virtual'], d['name']))
        return out

    def _leg_room_keys(self, leg: Leg) -> List[Tuple[str, str]]:
        keys: List[Tuple[str, str]] = []
        for c in self.cars_of(leg):
            for r in self.car_rooms(c, leg):
                if (c, r['room']) not in keys:
                    keys.append((c, r['room']))
        return keys

    def room_usuals(self, leg: Leg, habits=None) -> Dict[str, Dict[str, object]]:
        """For everyone aboard who has slept in any of this leg's cars before: the room of this leg they were most
        often in (on other legs), latest first on a tie. {name: {'car', 'room', 'n', 'of', 'ranked': [(car, room, n)]}}:
        n = times in that room, of = times in any room of these cars."""
        habits = self.room_habits(leg.leg_id) if habits is None else habits
        spare = {(c, r['room']) for c in self.cars_of(leg) for r in self.car_rooms(c, leg) if r['emergency']}   # nobody's usual
        spare |= set(self.off_limits(leg.leg_id))                          # nor one off-limits on this leg
        keys = {(c, self.room_stat(c, r, leg)): (c, r) for c, r in self._leg_room_keys(leg) if (c, r) not in spare}
        out: Dict[str, Dict[str, object]] = {}
        for p in self.aboard(leg):
            h = {keys[k]: v for k, v in (habits.get(self.aliases.get(p, p)) or {}).items() if k in keys}
            if not h:
                continue
            ranked = sorted(h.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))
            (car, room), (n, _last) = ranked[0]
            out[p] = {'car': car, 'room': room, 'n': n, 'of': sum(v[0] for v in h.values()),
                      'ranked': [(c, r, v[0]) for (c, r), v in ranked]}
        return out

    TOGETHER = ('married', 'engaged', 'dating', 'partner')      # family tree statuses of a couple who share a room
    APART = ('separated', 'divorced', 'widowed')                # and of one who no longer do, whatever they shared before

    def miles_aboard(self) -> Dict[str, float]:
        """How far everyone, real or virtual, has travelled over every leg they are aboard."""
        def raw():
            out: Dict[str, float] = {}
            for l in self.legs:
                try:
                    m = float(str(l.miles or 0).replace(',', ''))
                except ValueError:
                    m = 0.0
                for p in self.aboard(l):
                    out[p] = out.get(p, 0.0) + m
            return out
        return self._memo('miles_aboard', (len(self.virtual),), raw)

    def room_sharing(self, skip_leg: str = '') -> Tuple[Dict[frozenset, int], Dict[frozenset, int]]:
        """({pair: legs in one room}, {pair: legs on which both had a room}), over every leg's rooms but skip_leg's."""
        by_leg: Dict[str, Dict[str, Tuple[str, str]]] = {}
        for r in self.rooms:
            if r.leg_id != skip_leg:
                for p in r.people:
                    by_leg.setdefault(r.leg_id, {})[self.aliases.get(p, p)] = (r.car, r.room)
        shared: Dict[frozenset, int] = {}
        both: Dict[frozenset, int] = {}
        for at in by_leg.values():
            names = sorted(at)
            for i, a in enumerate(names):
                for b in names[i + 1:]:
                    k = frozenset((a, b))
                    both[k] = both.get(k, 0) + 1
                    if at[a] == at[b]:
                        shared[k] = shared.get(k, 0) + 1
        return shared, both

    def room_pairs(self, leg: Leg) -> Dict[str, object]:
        """Who on a leg belongs together in a room (owner, 24 Dec 2026): {'pairs': [(anchor, other)], the anchor the one who
        has travelled further, 'pets': {pet: [their people aboard: owners, who they shared with, owners' family]}, 'known': pairs who may share, 'apart': who may not}.
        First the family tree's couples (married, engaged, dating, partner); then people who shared a room on more than
        half of the legs where both had one, twice at least, or once for close family (parent and child, siblings), unless
        each has a most usual room of their own in this leg's cars (Bodyguards #3 and #4: one roomette each on Chambers
        Lake, together elsewhere).
        Couples marked separated, divorced or widowed are never paired, whatever they shared before."""
        who = {self.aliases.get(p, p): p for p in self.aboard(leg)}
        shared, both = self.room_sharing(leg.leg_id)
        couples, apart, kin = set(), set(), set()
        owners: Dict[str, List[str]] = {}
        parents: Dict[str, List[str]] = {}
        for x in self.family_links():
            a, b = (self.aliases.get(n, n) for n in (x.get('a', ''), x.get('b', '')))
            k, kind = frozenset((a, b)), x.get('kind')
            if kind == 'partner':
                (apart if (x.get('status') or 'married') in self.APART else couples).add(k)
            elif kind == 'pet':
                owners.setdefault(b, []).append(a)
            elif kind == 'sibling':
                kin.add(k)
            elif kind == 'parent':
                kin.add(k)
                parents.setdefault(a, []).append(b)
        for kids in parents.values():
            kin |= {frozenset((a, b)) for a in kids for b in kids if a != b}
        couples -= apart
        cand = []
        top = lambda q: self.most_usual_room(leg, who[q], habits)
        habits = self.room_habits(leg.leg_id)
        own_rooms = lambda k: None not in [top(q) for q in k] and len({top(q) for q in k}) > 1
        for k in couples | set(shared):
            n = shared.get(k, 0)
            if len(k) != 2 or not k <= set(who) or k in apart or any(self.is_pet(x) for x in k):
                continue
            if k in couples or (n * 2 > both.get(k, 0) and n >= (1 if k in kin else 2) and not own_rooms(k)):
                cand.append((k not in couples, -n / max(1, both.get(k, 0)), -n, sorted(k)))
        miles, taken, pairs = self.miles_aboard(), set(), []
        for _c, _share, _n, (a, b) in sorted(cand):
            if a in taken or b in taken:
                continue
            taken |= {a, b}
            if (-miles.get(who[b], 0), b) < (-miles.get(who[a], 0), a):
                a, b = b, a
            pairs.append((who[a], who[b]))
        pets = {}
        for q, p in who.items():
            if self.is_pet(p):
                mine = [o for o in owners.get(q, []) if o in who]
                mates = sorted((x for k in shared if q in k for x in k if x != q and x in who and x not in mine),
                               key=lambda x: -shared[frozenset((q, x))])
                family = sorted(x for x in who if not self.is_pet(x) and x not in mine + mates
                                and any(frozenset((x, o)) in kin | couples for o in owners.get(q, [])))
                pets[p] = [who[x] for x in mine + mates + family]
        return {'pairs': pairs, 'pets': pets, 'known': (set(shared) | couples) - apart, 'apart': apart}

    def most_usual_room(self, leg: Leg, name: str, habits=None) -> Optional[Tuple[str, str]]:
        """Someone's most usual room of this leg's (an off-limits one included, an emergency one not), or None."""
        habits = self.room_habits(leg.leg_id) if habits is None else habits
        here = {(c, self.room_stat(c, r['room'], leg)): (c, r['room']) for c in self.cars_of(leg)
                for r in self.car_rooms(c, leg) if not r['emergency']}
        h = [(-v[0], -v[1], here[k]) for k, v in habits.get(self.aliases.get(name, name), {}).items() if k in here]
        return min(h)[2] if h else None

    # The rooms from best to worst (owner, 25 Dec 2026), for one person and for two (with Gus or without).
    ROOM_TIERS = {1: ('drawing', 'bedroom', 'single', 'double', 'duplex'),
                  2: ('drawing', 'widthwise', 'lengthwise', 'double')}
    SHARED_TIERS = ('drawing', 'lengthwise', 'widthwise', 'double')          # below all of one's own; two may also split up
    TIER_NAMES = {'drawing': 'drawing room', 'bedroom': 'double bedroom', 'widthwise': 'widthwise bedroom', 'lengthwise': 'lengthwise bedroom',
                  'single': 'single roomette', 'double': 'double roomette', 'duplex': 'duplex roomette'}

    @staticmethod
    def room_tier(info: Optional[Dict[str, object]], heads: int = 1) -> str:
        """Which of ROOM_TIERS[heads] a room (car_rooms) is; '' for one that is never suggested (the office, the conference room)."""
        kind = str((info or {}).get('kind', '')).lower()
        if not info or info.get('emergency') or 'office' in kind:
            return ''
        if 'bedroom' in kind:
            return (info.get('berth') or 'widthwise') if heads > 1 else 'bedroom'
        t = next((t for t in ('drawing', 'duplex', 'single', 'double') if t in kind), '')
        return t if heads == 1 or t not in ('duplex', 'single') else ''

    def stat_room_info(self, car: str, stat_room: str) -> Optional[Dict[str, object]]:
        """What a room was, by its name in the statistics ('F', 'old A'), on the newest of the car's layouts that had it."""
        letters, _sp, room = str(stat_room).rpartition(' ')
        for y in reversed(self.car_layouts(car)):
            if (y.get('letters') or '') == letters:
                for kind, rooms, *more in y['rooms']:
                    if room in expand_rooms(rooms):
                        return {'room': room, 'kind': str(kind), 'berth': self.car_berths(car, letters).get(room, ''),
                                'emergency': len(more) > 2 and str(more[2]).strip().lower() == 'emergency'}
        return None

    @staticmethod
    def crew(name: str) -> str:
        """'Bodyguard' for Bodyguard #4 and Bodyguard 5, 'Press' for Press #2; '' for anyone with a name of their own."""
        m = re.match(r"^([^\W\d]+)\s*#?\s*\d+$", name.strip())
        return m.group(1).lower() if m else ''

    def room_suggestions(self, leg: Leg) -> Dict[str, Dict[str, object]]:
        """A room for each person aboard without one (owner, 25 Dec 2026). Pairs (room_pairs) count as two, everyone else as one:
          1. their usual room (most_usual_room: the pair's further-travelled one's first), strongest habits first;
          2. another room of the same tier (ROOM_TIERS), one they have had before or with the beds they usually have if there is one;
          3. the next tier up that has one free, then the next down;
          4. a pair with none splits up; one person with none shares (SHARED_TIERS), with somebody they have shared with or of the
             same crew (another bodyguard), never with a couple. Before a pair splits up, or anyone goes without, one person who was given
             a room they could use moves down or shares instead (`make_way`).
        Pairs choose before single people in 2 and 3. Someone who never had a room goes last: into the tier their crew usually has, else the
        best room left. If one of a pair has a room already, the other joins them. Pets go with their owners, whose room has to
        take the pet too if any does.
        {name: {'car', 'room', 'n', 'of': their nights in it / in these cars, 'usual': is it their most usual room,
        'instead': (car, room) of the usual one they don't get, 'with': who they share with, 'lead': whose habit chose it,
        'step': 'usual' | 'same' | 'up' | 'down' | 'shared' | 'new' | 'join', 'why': that in words}}."""
        chk = self.room_check(leg)
        out: Dict[str, Dict[str, object]] = {}
        if not chk['unassigned']:
            return out
        usual, sets = self.room_usuals(leg), self.room_pairs(leg)
        beds, habits = self.berth_habits(leg.leg_id), self.room_habits(leg.leg_id)
        shut = set(self.off_limits(leg.leg_id))
        occ = {k: list(r.people) for k, r in self.rooms_for_leg(leg.leg_id).items()}
        info = {(c, r['room']): r for c in self.cars_of(leg) for r in self.car_rooms(c, leg)}
        place = {k: i for i, k in enumerate(info)}
        real = lambda p: self.aliases.get(p, p)
        short = lambda p: p if re.match(r'(Mr|Mrs|Ms|Dr)\.', p) or "'" in p or not self.looks_real(p) else p.split(' ')[0]
        label = lambda k: f'{self.car_name(k[0])} {k[1]}'
        open_ = [p for p in chk['unassigned'] if not self.is_pet(p)]
        best = {p: self.most_usual_room(leg, p, habits) for p in self.aboard(leg)}
        nights = lambda p, k: next((x[2] for x in (usual.get(p) or {}).get('ranked', []) if (x[0], x[1]) == k), 0)
        pet_of = {}
        for pet in chk['unassigned']:
            if self.is_pet(pet) and sets['pets'].get(pet):
                pet_of.setdefault(sets['pets'][pet][0], []).append(pet)

        def free(k, u, pets=True):
            with_ = u + [x for p in u for x in pet_of.get(p, []) if pets]
            return k in info and k not in shut and not any(not self.is_pet(x) for x in occ.get(k, [])) \
                and not self.room_problem(info[k], occ.get(k, []) + with_)

        def tier(u):
            """The tier of the room they most often have: in these cars, else in any."""
            for p in u:
                if best[p] and self.room_tier(info.get(best[p]), len(u)):
                    return self.room_tier(info[best[p]], len(u))
            for p in u:
                for (c, r), _v in sorted(habits.get(real(p), {}).items(), key=lambda kv: (-kv[1][0], -kv[1][1])):
                    t = self.room_tier(self.stat_room_info(c, r), len(u))
                    if t:
                        return t
            return 'double' if len(u) > 1 and any(habits.get(real(p)) for p in u) else ''       # two who only had rooms for one

        def pick(u, t, pets=True):
            """The free room of a tier that suits them most."""
            lead, like = u[0], next(iter(beds.get(real(u[0]), {})), '')
            if BERTH_KINDS.get(like) != ('duplex' if t == 'duplex' else 'bed'):
                like = next((x for x in beds.get(real(lead), {}) if BERTH_KINDS.get(x) == ('duplex' if t == 'duplex' else 'bed')), '')
            ks = [k for k, i in info.items() if self.room_tier(i, len(u)) == t and free(k, u, pets)]
            return min(ks, key=lambda k: (bool(like) and len(u) == 1 and info[k]['berth'] != like, -nights(lead, k), -sum(nights(p, k) for p in u),
                                          bool(best[lead]) and k[0] != best[lead][0], place[k]), default=None)

        def put(k, u, step, why):
            mates = [x for x in occ.get(k, []) if x not in u]
            occ.setdefault(k, []).extend(u)
            for p in u:
                others = [x for x in mates + u if x != p]
                out[p] = {'car': k[0], 'room': k[1], 'n': nights(p, k), 'of': (usual.get(p) or {}).get('of', 0), 'usual': best[p] == k,
                          'instead': None if best[p] in (None, k) else best[p], 'with': others, 'lead': p == u[0], 'step': step, 'why': why}
            return True

        def usual_room(u):
            for p in u:
                k = best[p]
                if k and self.room_tier(info.get(k), len(u)) and free(k, u):
                    whose = 'Their' if len(u) == 1 else short(p) + "'s"
                    return put(k, u, 'usual', f'{whose} usual room here: {nights(p, k)} of {usual[p]["of"]} nights in these cars.')
            return False

        def why_not(u):
            k = next((best[p] for p in u if best[p]), None)
            return f'{label(k)}, the usual room, is not free.' if k else 'The rooms they usually have are not on this train.'

        def same(u):
            t = tier(u)
            k = t and pick(u, t)
            return bool(k) and put(k, u, 'same', f'{why_not(u)} This is another {self.TIER_NAMES[t]}.')

        def other(u):
            ts, t = self.ROOM_TIERS[len(u)], tier(u)
            if not t:
                return False
            i = ts.index(t)
            for pets in (True, False) if any(p in pet_of for p in u) else (True,):
                if not pets:                              # the pet has to sleep elsewhere, so any tier again
                    k = pick(u, t, False)
                    if k:
                        return put(k, u, 'same', f'{why_not(u)} This is another {self.TIER_NAMES[t]}.')
                for step, more in (('up', ts[:i][::-1]), ('down', ts[i + 1:])):
                    for x in more:
                        k = pick(u, x, pets)
                        if k:
                            return put(k, u, step, f'No {self.TIER_NAMES[t]} is free. This {self.TIER_NAMES[x]} is a step {step}.')
            return False

        def share(u):
            p = u[0]
            for t in self.SHARED_TIERS:
                for k, i in info.items():
                    on = [x for x in occ.get(k, []) if not self.is_pet(x)]
                    if len(on) != 1 or k in shut or self.room_tier(i, 2) != t or self.room_problem(i, occ[k] + u):
                        continue
                    pair = frozenset((real(p), real(on[0])))
                    if pair in sets['known'] or (self.crew(p) and self.crew(p) == self.crew(on[0]) and pair not in sets['apart']):
                        return put(k, u, 'shared', f'No room of their own is free. Shares with {short(on[0])}.')
            return False

        def make_way(u):
            """A room for them that one person got here and can do without: that one, the weakest habit first, takes the next they can have."""
            holders = [(nights(p, (x['car'], x['room'])), p) for p, x in out.items() if not self.is_pet(p) and x['step'] != 'join']
            for _n, q in sorted(holders):
                was, k = out[q], (out[q]['car'], out[q]['room'])
                if [x for x in occ[k] if not self.is_pet(x)] != [q] or not self.room_tier(info.get(k), len(u)) or q in pet_of or q in u:
                    continue
                occ[k].remove(q)
                if free(k, u):
                    del out[q]
                    put(k, u, 'same' if self.room_tier(info[k], len(u)) == tier(u) else 'down', f'{why_not(u)} {short(q)} makes way here.')
                    if same([q]) or other([q]) or share([q]):
                        out[q]['why'] = f'{label(k)} goes to {" and ".join(short(x) for x in u)}, who had nowhere else. ' + out[q]['why']
                        return True
                    for p in u:
                        occ[k].remove(p)
                        del out[p]
                    out[q] = was
                occ[k].append(q)
            return False

        def newcomer(u):
            """Never had a room: where their crew usually sleeps, else the best one left."""
            mine, ts = self.crew(u[0]), self.ROOM_TIERS[len(u)]
            n: Dict[str, int] = {}
            for q, h in habits.items():
                if mine and self.crew(q) == mine:
                    for (c, r), v in h.items():
                        t = self.room_tier(self.stat_room_info(c, r), len(u))
                        n[t] = n.get(t, 0) + v[0]
            n.pop('', None)
            i = ts.index(max(n, key=lambda t: n[t])) if n else 0
            for t in ts[i:] + ts[:i][::-1]:
                k = pick(u, t)
                if k:
                    return put(k, u, 'new', f'No room on record yet. This is a {self.TIER_NAMES[t]}'
                               + (f', as {mine}s usually have.' if n and t == ts[i] else ', the best one left.' if not n else '.'))
            return False

        at = {p: k for k, names in occ.items() for p in names}
        units, paired = [], set()
        for a, b in sets['pairs']:
            if a in open_ and b in open_:
                units.append([a, b])
                paired |= {a, b}
            elif a in open_ or b in open_:                        # one has a room already: the other goes there
                p, k = (a, at.get(b)) if a in open_ else (b, at.get(a))
                if k in info and k not in shut and not self.room_problem(info[k], occ[k] + [p]):
                    put(k, [p], 'join', f'With {" and ".join(short(x) for x in occ[k])}, already in it.')
                    paired.add(p)
        units += [[p] for p in open_ if p not in paired]
        strength = lambda u: next((-int(usual[p]['n']) for p in u if p in usual), 0)
        units.sort(key=lambda u: (strength(u), u))
        units = [u for u in units if not usual_room(u)]
        units.sort(key=lambda u: (-len(u), strength(u), u))       # pairs first: fewer rooms take them
        new = [u for u in units if not tier(u)]
        units = [u for u in units if tier(u) and not same(u)]
        alone = [u for u in units if len(u) == 1]
        for u in [u for u in units if len(u) > 1]:
            if not (other(u) or make_way(u)):                      # no room for both: they split up
                alone += [[p] for p in u]
        alone = [u for u in alone if not (usual_room(u) or same(u) or other(u))]
        new = [u for u in new if not newcomer(u)]
        new = [[p] for u in new for p in u if len(u) == 1 or not newcomer([p])]
        for u in alone + new:
            share(u) or make_way(u)
        for p in chk['unassigned']:                               # pets last, with their owners
            if self.is_pet(p):
                room_of = {x: k for k, names in occ.items() for x in names}
                k = next((room_of[x] for x in sets['pets'].get(p, []) if x in room_of and room_of[x] in info and room_of[x] not in shut
                          and not self.room_problem(info[room_of[x]], occ[room_of[x]] + [p])), None)
                if k:
                    others = list(occ[k])
                    put(k, [p], 'join', f'With {" and ".join(short(x) for x in others)}.')
                    out[p]['lead'] = False
        return out

    STEP_NOTES = {'same': 'same kind', 'up': 'upgrade', 'down': 'downgrade', 'shared': 'shared', 'new': 'first time'}

    @staticmethod
    def suggestion_groups(sugg: Dict[str, Dict[str, object]]) -> List[Dict[str, object]]:
        """room_suggestions a room at a time, since a pair is offered as one: [{'names', 'car', 'room', 'usual', 'note'
        (STEP_NOTES, '' for the usual room), 'why': of the one whose habit chose the room}]."""
        out: Dict[Tuple[str, str], Dict[str, object]] = {}
        for p, s in sugg.items():
            g = out.setdefault((s['car'], s['room']), {'names': [], 'car': s['car'], 'room': s['room'], 'usual': s['usual'],
                                                       'berth': '', 'note': Log.STEP_NOTES.get(s['step'], ''),
                                                       'why': s['why'], 'led': False})
            g['names'].append(p)
            if s['lead'] and not g['led']:
                g.update(usual=s['usual'], why=s['why'], note=Log.STEP_NOTES.get(s['step'], ''), led=True)
        return list(out.values())

    def apply_room_suggestions(self, leg_id: str, names: Optional[List[str]] = None, save: bool = True) -> int:
        """Put people (all with a suggestion, or these) in their suggested rooms. Returns how many were placed."""
        if save:
            self.refresh_if_changed()
        sug = self.room_suggestions(self.leg(leg_id))
        n = 0
        for p, s_ in sug.items():
            if names is not None and p not in names:
                continue
            cur = self.rooms_for_leg(leg_id).get((s_['car'], s_['room']))
            self.set_room(leg_id, s_['car'], s_['room'], (list(cur.people) if cur else []) + [p], save=False)
            n += 1
        if save and n:
            self.save_rooms()
        return n

    # -------- the cars on several legs at once (owner, 24 Dec 2026)
    def consist_input(self, text: str) -> str:
        """'frc', '[FRC]', 'F R C' -> 'FRC'. ValueError names what isn't one of the cars, or is there twice."""
        code = re.sub(r'[\s\[\],+/-]', '', str(text or '')).upper()
        cars = self.config.get('cars', {})
        odd = [c for c in dict.fromkeys(code) if c not in cars]
        if odd:
            raise ValueError(f'No car {", ".join(odd)}. The cars: ' + ', '.join(f'{c} {n}' for c, n in cars.items()) + '.')
        twice = [c for c in dict.fromkeys(code) if code.count(c) > 1]
        if twice:
            raise ValueError(f'{", ".join(self.car_name(c) for c in twice)} is in there twice.')
        if not code:
            raise ValueError('Which cars? For example FRC.')
        return code

    def same_cars_run(self, leg_id: str) -> List[str]:
        """The legs in a row around this one (log order) that run exactly its cars, in any order, itself included."""
        i = next(n for n, l in enumerate(self.legs) if l.leg_id == self.leg(leg_id).leg_id)
        a = b = i
        while a > 0 and self.same_cars(self.legs[a - 1], self.legs[i]):
            a -= 1
        while b + 1 < len(self.legs) and self.same_cars(self.legs[b + 1], self.legs[i]):
            b += 1
        return [l.leg_id for l in self.legs[a:b + 1]]

    def consist_leftovers(self, leg_ids: Iterable[str], consist: str) -> List[Tuple[str, str, str]]:
        """The rooms in use (or marked off-limits) that these legs would no longer have with this consist:
        [(leg_id, car, room)]. Rooms that are stray already are counted too: they're in cars the leg won't have."""
        ids, cars = set(leg_ids), set(self.consist_input(consist))
        return [(r.leg_id, r.car, r.room) for r in self.rooms
                if r.leg_id in ids and (r.people or r.note) and r.car not in cars]

    def set_consists(self, leg_ids: Iterable[str], consist: str, clear_rooms: bool = False,
                     save: bool = True) -> Dict[str, object]:
        """Give all these legs the same consist. clear_rooms: rooms in cars a leg then no longer has go too (whoever was
        in them stays aboard, without a room). Returns {'legs': ids changed, 'rooms': how many went, 'undo'}."""
        if save:
            self.refresh_if_changed()
        code = self.consist_input(consist)
        ids = {self.leg(x).leg_id for x in leg_ids}
        gone = set(self.consist_leftovers(ids, code)) if clear_rooms else set()
        undo = {'to': code, 'consist': {}, 'rooms': [r.row() for r in self.rooms if (r.leg_id, r.car, r.room) in gone]}
        for l in self.legs:
            if l.leg_id in ids and (l.consist or '').strip().upper() != code:
                undo['consist'][l.leg_id] = l.consist
                l.consist = code
        self.rooms = [r for r in self.rooms if (r.leg_id, r.car, r.room) not in gone]
        if save:
            if gone:
                self.save_rooms(notify=False)
            if undo['consist']:
                self.save()
            elif gone:
                self._notify()
        return {'legs': list(undo['consist']), 'rooms': len(gone), 'undo': undo}

    def undo_consists(self, undo: Dict[str, object], save: bool = True) -> Dict[str, object]:
        """Take back a set_consists. A leg whose cars were changed again since keeps them, and people given another room
        since stay there. Returns {'legs': put back, 'kept': legs left as they are}."""
        if save:
            self.refresh_if_changed()
        back, kept = [], []
        for l in self.legs:
            if l.leg_id in undo['consist']:
                if (l.consist or '').strip().upper() == undo['to']:
                    l.consist = undo['consist'][l.leg_id]
                    back.append(l.leg_id)
                else:
                    kept.append(l.leg_id)
        rows = [r for r in undo['rooms'] if r['leg_id'] not in kept]
        if rows:
            self.undo_clean({'rooms': [{**r, 'people': RoomAssignment(**r).people} for r in rows], 'virtual': []}, save=False)
        if save:
            if rows:
                self.save_rooms(notify=False)
            if back:
                self.save()
            elif rows:
                self._notify()
        return {'legs': back, 'kept': kept}

    # -------- people on several legs at once (owner, 24 Dec 2026: "bulk-add or bulk-remove a person")
    def person_names(self, names: Iterable[str]) -> List[str]:
        """Names as the log writes them (aliases, spaces), each once."""
        out: List[str] = []
        for n in names:
            n = re.sub(r'\s+', ' ', str(n or '').replace(';', ' ')).strip()
            n = self.aliases.get(n, n)
            if n and n.upper() != 'EMPTY' and n not in out:
                out.append(n)
        return out

    def aboard_plan(self, leg_ids: Iterable[str], names: Iterable[str], add: bool, virtual: bool = False) -> List[Dict]:
        """What putting these people on these legs (add), or taking them off, comes to, in log order: [{'leg_id',
        'passengers': the manifest it would have, 'names': those it changes, 'virtual': rows of virtual_people to add or
        drop, 'rooms': rows somebody leaves, 'clash': [(name, leg_id)] already on another leg at the same time,
        'empty': nobody left}]. Legs it wouldn't change are left out. Added as passengers unless `virtual` (Rooms only);
        a virtual person added as a passenger is made real. Taken off: as either, and out of any room."""
        ids, who = set(leg_ids), self.person_names(names)
        at = {n: [l for l in self.legs if l.dep and l.arr and n in self.aboard(l)] for n in who} if add else {}
        out: List[Dict] = []
        for l in self.legs:
            if l.leg_id not in ids:
                continue
            real, virt = self.people(l), self.virtual_people(l.leg_id)
            row = {'leg_id': l.leg_id, 'passengers': l.passengers, 'virtual': [], 'rooms': [], 'clash': [], 'empty': False}
            if add:
                row['names'] = [n for n in who if n not in real and not (virtual and n in virt)]
                new = real if virtual else self.order_names(real + row['names'])
                row['virtual'] = row['names'] if virtual else [n for n in row['names'] if n in virt]
                row['clash'] = [(n, x.leg_id) for n in row['names'] if n not in virt for x in at[n]
                                if l.dep and l.arr and x.leg_id != l.leg_id and x.dep < l.arr and l.dep < x.arr]
            else:
                row['rooms'] = [r for r in self.rooms if r.leg_id == l.leg_id and any(p in who for p in r.people)]
                row['virtual'] = [n for n in who if n in virt]
                row['names'] = [n for n in who if n in real or n in virt or any(n in r.people for r in row['rooms'])]
                new = [p for p in real if p not in who]
                row['empty'] = bool(real) and not new
            if not row['names']:
                continue
            if new != real:                                       # "et al" (others not named) stays on the end
                also = ' et al' if new and re.search(r'\bet\s+al\.?\s*$', l.passengers or '') else ''
                parts = parse_parts(l.passengers, self.aliases)
                if add and not virtual:                               # made real: still from and to where they rode
                    parts.update({v['name']: split_part(f'x ({v.get("part")})')[1:] for v in self.virtual
                                  if v['leg_id'] == l.leg_id and v['name'] in row['names'] and (v.get('part') or '').strip()})
                row['passengers'] = build_manifest(new, parts) + also
            out.append(row)
        return out

    def set_aboard(self, leg_ids: Iterable[str], names: Iterable[str], add: bool, virtual: bool = False,
                   save: bool = True) -> Dict[str, object]:
        """Put people on these legs, or take them off (aboard_plan). Returns {'legs': ids changed, 'rooms': how many
        places in rooms were given up, 'undo': for undo_aboard}."""
        if save:
            self.refresh_if_changed()
        who = self.person_names(names)
        plan = self.aboard_plan(leg_ids, who, add, virtual)
        undo: Dict[str, object] = {'legs': {}, 'virtual_added': [], 'virtual': [], 'rooms': [], 'names': who, 'add': add}
        for row in plan:
            lid, leg = row['leg_id'], self.leg(row['leg_id'])
            if row['passengers'] != leg.passengers:
                undo['legs'][lid] = (leg.passengers, row['passengers'])
                leg.passengers = row['passengers']
            if add and virtual:
                self.virtual += [{'leg_id': lid, 'name': n, 'note': '', 'part': ''} for n in row['virtual']]
                undo['virtual_added'] += [(lid, n) for n in row['virtual']]
            elif row['virtual']:
                gone = [v for v in self.virtual if v['leg_id'] == lid and v['name'] in row['virtual']]
                undo['virtual'] += [dict(v) for v in gone]
                self.virtual = [v for v in self.virtual if v not in gone]
            for r in row['rooms']:
                undo['rooms'].append({**r.row(), 'people': [p for p in r.people if p in who], 'note': ''})
                r.occupants = '; '.join(p for p in r.people if p not in who)
        self.rooms = [r for r in self.rooms if r.people or r.note]
        if save:
            self._save_aboard(bool(undo['legs']), bool(undo['virtual'] or undo['virtual_added']), bool(undo['rooms']))
        return {'legs': [r['leg_id'] for r in plan], 'rooms': sum(len(r['people']) for r in undo['rooms']), 'undo': undo}

    def make_real(self, who: Dict[str, Optional[Iterable[str]]], save: bool = True) -> Dict[str, object]:
        """Virtual people made passengers, only ever at the owner's word (27 Dec 2026): {name: leg ids, or None for every leg they are virtual on}.
        Their rooms and where they get on and off stay; an "awake" mark goes with the virtual row. Returns {'names', 'legs', 'undo'}, for undo_aboard."""
        if save:
            self.refresh_if_changed()
        undo: Dict[str, object] = {'legs': {}, 'virtual_added': [], 'virtual': [], 'rooms': [], 'names': [], 'add': True}
        touched = set()
        for name, legs in who.items():
            on = [l.leg_id for l in self.legs if name in self.virtual_people(l.leg_id) and (legs is None or l.leg_id in set(legs))]
            if not on:
                continue
            if parse_passengers(build_manifest([name]), self.aliases) != [name]:
                raise ValueError(f'"{name}" can\'t be written in a passenger list. Rename them first.')
            got = self.set_aboard(on, [name], True, save=False)
            undo['names'].append(name)
            undo['virtual'] += got['undo']['virtual']
            for lid, (was, now) in got['undo']['legs'].items():
                undo['legs'][lid] = (undo['legs'][lid][0] if lid in undo['legs'] else was, now)
            touched.update(got['legs'])
        if save and touched:
            self._save_aboard(bool(undo['legs']), bool(undo['virtual']), False)
        return {'names': undo['names'], 'legs': [l.leg_id for l in self.legs if l.leg_id in touched], 'undo': undo}

    def virtual_missing(self, a: str, b: str) -> List[str]:
        """The virtual people of leg a who aren't on leg b in any way, by name. "Junior spox" is "Junior Spox", and "Bodyguard 5" is "Bodyguard #5"."""
        same = lambda p: re.sub(r'[\s#]+', ' ', p).strip().casefold()
        try:
            there = {same(p) for p in self.aboard(self.leg(b))}
        except KeyError:
            return []
        return sorted((p for p in self.virtual_people(a) if same(p) not in there), key=self.name_key)

    def virtual_source(self, leg_id: str) -> str:
        """The leg to bring virtual people from: the nearest before this one in its trip that has somebody virtual this one lacks, else the
        nearest after it; else the nearest of them that has anybody virtual; '' when none has."""
        ids = [l.leg_id for l in (self.trip_of(leg_id) or {}).get('legs', [])]
        if leg_id not in ids:
            return ''
        n = ids.index(leg_id)
        near = [i for i in ids[:n][::-1] + ids[n + 1:] if self.virtual_people(i)]
        return next((i for i in near if self.virtual_missing(i, leg_id)), near[0] if near else '')

    def _save_aboard(self, legs: bool, virtual: bool, rooms: bool):
        if rooms:
            self.save_rooms(notify=False)
        if virtual:
            self.save_virtual(notify=False)
        if legs:
            self.save()
        elif rooms or virtual:
            self._notify()

    def undo_aboard(self, undo: Dict[str, object], save: bool = True) -> Dict[str, object]:
        """Take back a set_aboard. A leg whose manifest was changed again since is left as it is, rooms too.
        Returns {'legs': put back, 'kept': left alone}."""
        if save:
            self.refresh_if_changed()
        by, back, kept = {l.leg_id: l for l in self.legs}, [], []
        for lid, (was, now) in undo['legs'].items():
            if lid in by and by[lid].passengers == now:
                by[lid].passengers = was
                back.append(lid)
            else:
                kept.append(lid)
        parts = [x for x in undo.get('parts') or [] if x[0] in by and x[0] not in kept]
        for lid, name, part in parts:
            for v in self.virtual:
                if (v['leg_id'], v['name']) == (lid, name):
                    v['part'] = part
        notes = [x for x in undo.get('notes') or [] if x[0] in by and x[0] not in kept]
        for lid, name, note in notes:
            for v in self.virtual:
                if (v['leg_id'], v['name']) == (lid, name):
                    v['note'] = note
        drop = {tuple(x) for x in undo['virtual_added']}
        self.virtual = [v for v in self.virtual if (v['leg_id'], v['name']) not in drop]
        vs, rows = ([x for x in undo[k] if x['leg_id'] in by and x['leg_id'] not in kept] for k in ('virtual', 'rooms'))
        if vs or rows:
            self.undo_clean({'virtual': vs, 'rooms': rows}, save=False)
        if save:
            self._save_aboard(bool(back), bool(vs or drop or parts or notes), bool(rows))
        touched = {x['leg_id'] for x in vs + rows} | {x[0] for x in parts} | {x[0] for x in notes} | {lid for lid, _n in drop}
        return {'legs': [l.leg_id for l in self.legs if l.leg_id in touched or l.leg_id in back], 'kept': kept}

    # -------- clean-up (owner, 24 Dec 2026): rooms and people that aren't on a leg, taken off all at once
    def room_strays(self, leg_ids: Optional[Iterable[str]] = None) -> List[Dict[str, object]]:
        """What doesn't belong in the rooms of each leg (all overnight legs, or these), in log order: [{'leg_id', 'leg',
        'rooms': [{'car', 'room', 'people', 'note', 'why': 'car' (not in the consist) | 'room' (the car has no such
        room then)}], 'people': [{'name', 'car', 'room'}] (in a room, but not aboard)}]. Legs without any are left out;
        deleted and non-overnight legs are prunable_rooms' business."""
        want = set(leg_ids) if leg_ids is not None else None
        by_leg: Dict[str, List[RoomAssignment]] = {}
        for r in self.rooms:
            if (r.people or r.note) and (want is None or r.leg_id in want):
                by_leg.setdefault(r.leg_id, []).append(r)
        out: List[Dict[str, object]] = []
        for l in self.legs:
            rows = by_leg.get(l.leg_id)
            if not rows or not self.is_overnight(l):
                continue
            cars, aboard = set(self.cars_of(l)), set(self.aboard(l))
            rooms, people = [], []
            for r in sorted(rows, key=lambda x: (x.car, x.room)):
                why = 'car' if r.car not in cars else 'room' if self.room_info(r.car, r.room, l) is None else ''
                if why:
                    rooms.append({'car': r.car, 'room': r.room, 'people': list(r.people), 'note': r.note, 'why': why})
                people += [{'name': p, 'car': r.car, 'room': r.room} for p in r.people if p not in aboard]
            if rooms or people:
                out.append({'leg_id': l.leg_id, 'leg': l, 'rooms': rooms, 'people': people})
        return out

    def clean_rooms(self, leg_ids: Optional[Iterable[str]] = None, rooms=None, people=None, drop_virtual: bool = False,
                    save: bool = True) -> Dict[str, object]:
        """Take strays (room_strays) off these legs, or every leg: rooms = True for all stray rooms, or a set of car codes
        and (car, room) pairs; people = True for everyone not aboard, or a set of names. Nothing else is touched.
        drop_virtual: virtual people who slept in a removed room and have no other on that leg leave the leg too.
        Returns {'legs', 'rooms', 'people', 'virtual': counts, 'undo': for undo_clean}."""
        if save:
            self.refresh_if_changed()
        hit = lambda pick, *keys: pick is True or (bool(pick) and any(k in pick for k in keys))
        gone_rooms, gone_people = set(), {}
        for s in self.room_strays(leg_ids):
            for r in s['rooms']:
                if hit(rooms, r['car'], (r['car'], r['room'])):
                    gone_rooms.add((s['leg_id'], r['car'], r['room']))
            for p in s['people']:
                if hit(people, p['name']):
                    gone_people.setdefault((s['leg_id'], p['car'], p['room']), set()).add(p['name'])
        undo: Dict[str, List] = {'rooms': [], 'virtual': []}
        kept: List[RoomAssignment] = []
        n_people = 0
        for r in self.rooms:
            k = (r.leg_id, r.car, r.room)
            if k in gone_rooms:
                undo['rooms'].append({**r.row(), 'people': list(r.people)})
                continue
            out = [p for p in r.people if p in gone_people.get(k, ())]
            if out:
                undo['rooms'].append({**r.row(), 'people': out, 'note': ''})
                n_people += len(out)
                r = RoomAssignment(r.leg_id, r.car, r.room, '; '.join(p for p in r.people if p not in out), r.note)
                if not r.people and not r.note:
                    continue
            kept.append(r)
        self.rooms = kept
        if drop_virtual and gone_rooms:
            roomed = {(r.leg_id, p) for r in kept for p in r.people}
            left = {(u['leg_id'], p) for u in undo['rooms'] if (u['leg_id'], u['car'], u['room']) in gone_rooms
                    for p in u['people']} - roomed
            undo['virtual'] = [dict(v) for v in self.virtual if (v['leg_id'], v['name']) in left]
            self.virtual = [v for v in self.virtual if (v['leg_id'], v['name']) not in left]
        if save and undo['rooms']:
            if undo['virtual']:
                self.save_virtual(notify=False)
            self.save_rooms()
        return {'legs': sorted({u['leg_id'] for u in undo['rooms']}), 'rooms': len(gone_rooms), 'people': n_people,
                'virtual': len(undo['virtual']), 'undo': undo}

    def undo_clean(self, undo: Dict[str, List], save: bool = True) -> List[str]:
        """Put back what a clean_rooms took off. People given another room on that leg since stay where they are: returned."""
        if save:
            self.refresh_if_changed()
        have = {(v['leg_id'], v['name']) for v in self.virtual}
        self.virtual = self.virtual + [dict(v) for v in undo['virtual'] if (v['leg_id'], v['name']) not in have]
        stayed: List[str] = []
        for u in undo['rooms']:
            roomed = {p for r in self.rooms if r.leg_id == u['leg_id'] for p in r.people}
            back = [p for p in u['people'] if p not in roomed]
            stayed += [p for p in u['people'] if p in roomed and p not in stayed]
            i = next((i for i, r in enumerate(self.rooms) if (r.leg_id, r.car, r.room) == (u['leg_id'], u['car'], u['room'])), None)
            old = self.rooms[i] if i is not None else RoomAssignment(u['leg_id'], u['car'], u['room'])
            new = RoomAssignment(old.leg_id, old.car, old.room, '; '.join(old.people + back), old.note or u['note'])
            if i is not None:
                self.rooms[i] = new
            elif new.people or new.note:
                self.rooms.append(new)
        if save:
            if undo['virtual']:
                self.save_virtual(notify=False)
            self.save_rooms()
        return stayed

    def room_orphans(self) -> List[RoomAssignment]:
        """Room rows whose leg no longer exists."""
        ids = {l.leg_id for l in self.legs}
        return [r for r in self.rooms if r.leg_id not in ids and (r.people or r.note)]

    def prunable_rooms(self) -> List[Dict[str, object]]:
        """Room assignments (and room skips / deleted-leg virtual rows) that belong to a deleted leg or a leg that is
        no longer overnight, grouped per leg. Deleted legs come first (sorted by id), then non-overnight legs in log
        order. Each item: {'leg_id', 'reason': 'deleted'|'non_overnight', 'leg': Leg|None, 'rooms': [RoomAssignment],
        'skipped': bool, 'skip_reason': str, 'virtual': [names]}."""
        by_id = {l.leg_id: l for l in self.legs}
        rooms_by: Dict[str, List[RoomAssignment]] = {}
        for r in self.rooms:
            if r.people or r.note:
                rooms_by.setdefault(r.leg_id, []).append(r)
        skips_by: Dict[str, str] = {}
        for r in getattr(self, 'room_skips', []):
            lid = (r.get('leg_id') or '').strip()
            if lid and lid not in skips_by:
                skips_by[lid] = (r.get('reason') or '').strip()
        virt_by: Dict[str, List[str]] = {}
        for r in self.virtual:
            lid = (r.get('leg_id') or '').strip()
            name = (r.get('name') or '').strip()
            if lid and name and lid not in by_id:
                lst = virt_by.setdefault(lid, [])
                if name not in lst:
                    lst.append(name)

        deleted_ids = sorted(lid for lid in (set(rooms_by) | set(skips_by) | set(virt_by)) if lid not in by_id)
        out: List[Dict[str, object]] = []
        for lid in deleted_ids:
            rms = sorted(rooms_by.get(lid, []), key=lambda x: (x.car, x.room))
            out.append({'leg_id': lid, 'reason': 'deleted', 'leg': None, 'rooms': rms,
                        'skipped': lid in skips_by, 'skip_reason': skips_by.get(lid, ''),
                        'virtual': virt_by.get(lid, [])})
        for l in self.legs:
            if self.is_overnight(l):
                continue
            lid = l.leg_id
            if lid in rooms_by or lid in skips_by:
                rms = sorted(rooms_by.get(lid, []), key=lambda x: (x.car, x.room))
                out.append({'leg_id': lid, 'reason': 'non_overnight', 'leg': l, 'rooms': rms,
                            'skipped': lid in skips_by, 'skip_reason': skips_by.get(lid, ''),
                            'virtual': []})
        return out

    def prune_rooms(self, leg_ids: Optional[Iterable[str]] = None, include_deleted: bool = True,
                    include_non_overnight: bool = True) -> Dict[str, object]:
        """Remove orphaned room assignments (and stale room_skips, plus virtual_people for deleted legs).
        When leg_ids is given, only those legs (among currently prunable ones) are pruned. Saves only files that
        changed and notifies once. Returns {'legs': [...], 'rooms': int, 'skips': int, 'virtual': int}."""
        self.refresh_if_changed()
        want = set(leg_ids) if leg_ids is not None else None
        targets = []
        for item in self.prunable_rooms():
            if item['reason'] == 'deleted' and not include_deleted:
                continue
            if item['reason'] == 'non_overnight' and not include_non_overnight:
                continue
            if want is not None and item['leg_id'] not in want:
                continue
            targets.append(item)
        if not targets:
            return {'legs': [], 'rooms': 0, 'skips': 0, 'virtual': 0}

        all_ids = {t['leg_id'] for t in targets}
        del_ids = {t['leg_id'] for t in targets if t['reason'] == 'deleted'}

        old_rooms = len(self.rooms)
        self.rooms = [r for r in self.rooms if r.leg_id not in all_ids]
        n_rooms = old_rooms - len(self.rooms)

        old_skips = len(getattr(self, 'room_skips', []))
        self.room_skips = [r for r in getattr(self, 'room_skips', []) if r.get('leg_id') not in all_ids]
        n_skips = old_skips - len(self.room_skips)

        old_virt = len(self.virtual)
        if del_ids:
            self.virtual = [r for r in self.virtual if r.get('leg_id') not in del_ids]
        n_virt = old_virt - len(self.virtual)

        changed = False
        if n_rooms:
            self.save_rooms(notify=False)
            changed = True
        if n_skips:
            self.save_room_skips(notify=False)
            changed = True
        if n_virt:
            self.save_virtual(notify=False)
            changed = True
        if changed:
            self._notify()
        return {'legs': [t['leg_id'] for t in targets], 'rooms': n_rooms, 'skips': n_skips, 'virtual': n_virt}


# ---------------------------------------------------------------- csv helpers
def _read_csv(path: str, columns: List[str]) -> List[Dict[str, str]]:
    # utf-8-sig: a file saved by Excel or Numbers starts with a byte-order mark, which would otherwise stick to the
    # first column's name and blank that column (12 Dec 2026: cars_gfx_web.csv's consist codes on GitHub)
    if not os.path.exists(path):
        return []
    with open(path, newline='', encoding='utf-8-sig') as f:
        return [{c: (r.get(c) or '').strip() for c in columns} for r in csv.DictReader(f)]


def _write_csv(path: str, columns: List[str], rows: List[Dict[str, str]]):
    tmp = path + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


# ---------------------------------------------------------------- clipboard + preview
def copy_to_clipboard(text: str) -> bool:
    for cmd in (['pbcopy'], ['clip'], ['xclip', '-selection', 'clipboard'], ['wl-copy']):
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, env={**os.environ, 'LANG': 'en_US.UTF-8'})
            p.communicate(text.encode('utf-8'))
            if p.returncode == 0:
                return True
        except (FileNotFoundError, OSError):
            continue
    return False


def bbcode_to_dohtml(bb: str) -> str:
    """BBCode -> a JCink [dohtml] post: the same look as HTML (pictures as <img>, which JCink's per-post picture cap
    doesn't count; spoilers as <details>). Font is left to the board."""
    body = re.sub(r'^<div style="[^"]*">', '<div style="line-height:1.5">', bbcode_to_html(bb))
    return '[dohtml]\n' + body + '\n[/dohtml]\n'


def bbcode_to_html(bb: str) -> str:
    """Rough JCink look-alike preview. [dohtml] blocks are shown as their HTML."""
    raw: List[str] = []

    def _keep(m):
        raw.append(m.group(1))
        return f'\x00{len(raw) - 1}\x00'
    bb = re.sub(r'\[dohtml\]\s*(.*?)\s*\[/dohtml\]', _keep, bb, flags=re.I | re.S)
    s = html.escape(bb)
    rules = [
        (r'\[spoiler=(.*?)\]', r'<details style="border:1px solid #888;margin:6px 0;padding:4px 8px"><summary><b>\1</b></summary>'),
        (r'\[/spoiler\]', '</details>'),
        (r'\[list\]', '<ul style="list-style-type:disc;padding-left:24px;margin:4px 0">'), (r'\[/list\]', '</ul>'),
        (r'\[\*\]', '<li>'),
        (r'\[img\](.*?)\[/img\]', r'<img src="\1" style="vertical-align:middle">'),
        (r'\[url=(.*?)\](.*?)\[/url\]', r'<a href="\1" target="_blank">\2</a>'),
        (r'\[b\](.*?)\[/b\]', r'<b>\1</b>'), (r'\[i\](.*?)\[/i\]', r'<i>\1</i>'),
        (r'\[color=(.*?)\]', r'<span style="color:\1">'), (r'\[/color\]', '</span>'),
        (r'\[size=(\d+)\]', r'<span style="font-size:\1px">'), (r'\[/size\]', '</span>'),
        (r'\[align=(.*?)\]', r'<div style="text-align:\1">'), (r'\[/align\]', '</div>'),
    ]
    for pat, rep in rules:
        s = re.sub(pat, rep, s, flags=re.I | re.S)
    s = re.sub(r'\n(?=\s*(?:<li>|<ul\b|</ul>))', '', s)
    s = re.sub(r'(<ul[^>]*>|</ul>)\n', r'\1', s)
    s = s.replace('\n', '<br>')
    s = re.sub('\x00(\\d+)\x00', lambda m: raw[int(m.group(1))], s)
    return f'<div style="font-family:Verdana,sans-serif;font-size:12px;line-height:1.5">{s}</div>'
