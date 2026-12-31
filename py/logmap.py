"""Monthly maps for the trip log.

Routes each leg over the North American Rail Network (USDOT/FRA, public domain), places the stops
(Amtrak stations from stations.csv, everything else looked up once on OpenStreetMap and saved), and
draws an SVG map coloured by kind of move: scheduled Amtrak, Specials, and Other.

Pure standard library: no numpy, matplotlib or networkx needed.

Files (in map_data/ next to the log):
    rail_network.pkl.gz   routing graph (built once from NARN; ships with Log Studio)
    basemap.pkl.gz        land, lakes, borders and main lines for the background
    places.json           coordinates of every place used: yours to correct
    routes.json           routed line and miles per leg; redone when the leg changes
"""
import gzip
import hashlib
import sys
import heapq
import json
import math
import os
import pickle
import re
import threading
import time
import urllib.parse
import urllib.request
import zlib
from array import array
from datetime import timedelta, timezone
from typing import Iterable, Dict, List, Optional, Tuple

import logkit as lk

NET_VERSION = 2
# Barn shuttles (log_config.json "barn_shuttle" overrides any of these): a car min_hours+ in `city` goes to `barn`
# (a saved place / steering name) after_minutes after it arrives and comes back to arrive before_minutes before it leaves
BARN_DEFAULTS = {'city': 'Washington, DC', 'barn': 'The Barn', 'min_hours': 24, 'after_minutes': 30, 'before_minutes': 60}
CATEGORIES = [   # key, label, colour (Okabe–Ito: distinct for colour-blind readers)
    ('amtrak', 'Scheduled Amtrak', '#0072B2'),
    ('special', 'Special', '#D55E00'),
    ('other', 'Other', '#009E73'),
]
CAT_LABEL = {k: n for k, n, _ in CATEGORIES}
CAT_COLOUR = {k: c for k, _, c in CATEGORIES}

# Log operator name -> reporting marks in NARN (owner or trackage rights). Add more in log_config.json
# under "map_operator_marks", e.g. {"Cumberland & Knox Railroad": ["MEC"]}.
OPERATOR_MARKS = {
    'Amtrak': ['AMTK'], 'Norfolk Southern': ['NS'], 'CSX': ['CSXT'], 'BNSF': ['BNSF'],
    'Union Pacific': ['UP'], 'Canadian National': ['CN'], 'CPKC': ['CPKC'], 'Reading & Northern': ['RBMN'],
    'Buffalo & Pittsburgh': ['BPRR'], 'Winchester & Western': ['WW'], 'Wisconsin & Southern': ['WSOR'],
    'LIRR': ['LI'], 'MARC': ['MARC', 'CSXT', 'AMTK'], 'NJ Transit': ['NJT'],
}


# Reporting marks in the rail network -> names (whose track it is). log_config.json "mark_names" adds or overrides.
MARK_NAMES = {
    'AMTK': 'Amtrak', 'NS': 'Norfolk Southern', 'CSXT': 'CSX', 'BNSF': 'BNSF', 'UP': 'Union Pacific',
    'CN': 'Canadian National', 'CPKC': 'CPKC', 'CPRS': 'Canadian Pacific', 'KCS': 'Kansas City Southern',
    'MBTA': 'MBTA', 'MNCW': 'Metro-North', 'MNCR': 'Metro-North', 'LI': 'Long Island Rail Road', 'NJT': 'NJ Transit',
    'SEPA': 'SEPTA', 'MARC': 'MARC', 'MTA': 'MTA', 'VRE': 'Virginia Railway Express', 'CDOT': 'Connecticut DOT',
    'NCDOT': 'North Carolina DOT', 'MDOT': 'Maryland DOT', 'MEC': 'Maine Central', 'PAS': 'Pan Am Southern',
    'PAR': 'Pan Am Railways', 'CMQ': 'Central Maine & Quebec', 'NYSW': 'New York, Susquehanna & Western',
    'CSAO': 'Conrail Shared Assets', 'RBMN': 'Reading & Northern', 'BPRR': 'Buffalo & Pittsburgh',
    'WNYP': 'Western New York & Pennsylvania', 'WSOR': 'Wisconsin & Southern', 'WW': 'Winchester & Western',
    'METX': 'Metra', 'NICD': 'South Shore Line', 'NIRC': 'Metra', 'IHB': 'Indiana Harbor Belt',
    'BRC': 'Belt Railway of Chicago', 'TRRA': 'Terminal Railroad Association', 'MNNR': 'Minnesota Commercial',
    'RFTA': 'Roaring Fork Transportation Authority', 'UTA': 'Utah Transit Authority', 'RTD': 'Denver RTD',
    'SCAX': 'Metrolink', 'SDNR': 'San Diego Northern', 'PNWR': 'Portland & Western', 'CC': 'Chicago Central',
    'IC': 'Illinois Central', 'GTW': 'Grand Trunk Western', 'WC': 'Wisconsin Central', 'DME': 'Dakota, Minnesota & Eastern',
    'SOO': 'Soo Line', 'PATH': 'PATH', 'PW': 'Providence & Worcester', 'SLE': 'Shore Line East', 'NECR': 'New England Central',
    'VTR': 'Vermont Railway', 'CLP': 'Clarendon & Pittsford', 'DLWR': 'Depew, Lancaster & Western', 'AVR': 'Allegheny Valley',
    'JVRR': 'Juniata Valley', 'SWP': 'Southwest Pennsylvania', 'WE': 'Wheeling & Lake Erie', 'RJCP': 'R.J. Corman',
    'BLU': 'Blue Ridge Southern', 'CUOH': 'Columbus & Ohio River',
    # Northeast regionals, shortlines, tourist roads, and public agencies
    'MEDOT': 'Maine DOT', 'DSRX': 'Downeast Scenic Railroad', 'XMDT': 'MassDOT', 'MNR': 'Maine Northern Railway',
    'SLR': 'St. Lawrence & Atlantic', 'NBSR': 'New Brunswick Southern', 'MC': 'Mass Coastal Railroad',
    'BCLR': 'Bay Colony Railroad', 'MCER': 'Massachusetts Central', 'PVRR': 'Pioneer Valley Railroad',
    'HRRC': 'Housatonic Railroad', 'VALE': 'Valley Railroad', 'GMRC': 'Green Mountain Railroad',
    'WACR': 'Washington County Railroad', 'NEGS': 'New England Southern', 'NHN': 'New Hampshire Northcoast',
    'NHCR': 'New Hampshire Central', 'CONW': 'Conway Scenic Railroad', 'MBRX': 'Milford-Bennington Railroad',
    'CNYK': 'Central New York Railroad', 'FGLK': 'Finger Lakes Railway', 'ONCT': 'Ontario Central Railroad',
    'MHWA': 'Mohawk, Adirondack & Northern', 'SNC': 'Saratoga & North Creek', 'ADIX': 'Adirondack Scenic Railroad',
    'OMID': 'Ontario Midland Railroad', 'ITHR': 'Ithaca Central Railroad', 'FRR': 'Falls Road Railroad',
    'BH': 'B&H Rail Corp', 'RSR': 'Rochester & Southern', 'BKRR': 'Batten Kill Railroad',
    'WCOR': 'Wellsboro & Corning', 'LAL': 'Livonia, Avon & Lakeville', 'BSOR': 'Buffalo Southern Railroad',
    'OHRY': 'Owego & Harford Railway', 'NYLE': 'New York & Lake Erie', 'NYOG': 'New York & Ogdensburg',
    'DURR': 'Delaware & Ulster Railroad', 'ARA': 'Arcade & Attica Railroad', 'LBR': 'Lowville & Beaver River',
    'DL': 'Delaware-Lackawanna', 'ESPN': 'East Penn Railroad', 'POHC': 'Pittsburgh & Ohio Central',
    'NSHR': 'North Shore Railroad', 'URR': 'Union Railroad', 'SVRR': 'Shamokin Valley Railroad',
    'EV': 'Everett Railroad', 'SBRR': 'Stourbridge Railroad', 'PSCC': 'Pennsylvania & Southern',
    'YRC': 'York Railway', 'NCRA': 'Northern Central Railway', 'OCTL': 'Oil Creek & Titusville',
    'PSWR': 'Pennsylvania Southwestern', 'GET': 'Gettysburg & Northern', 'BVRY': 'Brandywine Valley Railroad',
    'SH': 'Steelton & Highspire', 'MDDE': 'Maryland & Delaware', 'DCR': 'Delmarva Central Railroad',
    'MMID': 'Maryland Midland Railway', 'TPR': 'Tradepoint Rail', 'WMSR': 'Western Maryland Scenic',
    'SBVR': 'South Branch Valley Railroad', 'NBER': 'Nittany & Bald Eagle', 'LVRR': 'Lycoming Valley Railroad',
    'PCHR': 'Pittsburgh & Charleroi', 'CKRR': 'Cumberland & Knox Railroad', 'LRWY': 'Lehigh Railway',
    'LVRJ': 'Laurel Valley Railroad', 'UCIR': 'Union County Industrial', 'NCIR': 'New Castle Industrial',
    'SLRS': 'SMS Rail Lines', 'SB': 'South Buffalo Railway', 'NAUG': 'Naugatuck Railroad',
    'CSO': 'Connecticut Southern Railroad', 'CNZR': 'Central New England Railroad',
    'MNJ': 'Middletown & New Jersey', 'LS': 'Luzerne & Susquehanna', 'BML': 'Belfast & Moosehead Lake',
    'CSKR': 'C & S Railroad (Carbon & Schuylkill)', 'GU': 'Grafton & Upton Railroad',
    'NHRR': 'New Hope & Ivyland Railroad', 'CACV': 'Cooperstown & Charlotte Valley',
    'SVTX': 'Seaview Transportation', 'NYNJ': 'New York New Jersey Rail', 'SBK': 'South Brooklyn Railway',
    'ECTX': 'Exeter / Pittston Industrial Rail',
    'PVTX': 'Private industrial track', 'USG': 'U.S. Government', 'ST': 'Springfield Terminal',
    'VPRA': 'Virginia Passenger Rail Authority',
    # [audit 2026-11-29] marks the log's routes use that had no name; names from the FRA Railroad, Company and
    # Organization List (data.transportation.gov rx2s-7tqf), which is where NARN's owner and rights codes come from.
    # Owners of track on the log:
    'BB': 'Buckingham Branch', 'CFE': 'Chicago, Fort Wayne & Eastern', 'RJCN': 'R.J. Corman (Allentown Lines)',
    'NPB': 'Norfolk & Portsmouth Belt Line', 'BGCM': 'BG&CM Railroad',
    # Trackage-rights holders on the log's routes:
    'AB': 'Akron Barberton Cluster Railway', 'BCR': 'Bay Coast Railroad', 'BFT': 'Big Four Terminal Railroad',
    'BJRY': 'Burlington Junction Railway', 'CA': 'Chesapeake & Albemarle', 'CERA': 'Central Railroad of Indianapolis',
    'CHB': 'Cleveland Port Railway', 'CIND': 'Central Railroad of Indiana', 'CRL': 'Chicago Rail Link',
    'CSS': 'Chicago South Shore & South Bend', 'EBSR': 'East Brookfield & Spencer', 'EIRR': 'Eastern Idaho Railroad',
    'INRD': 'Indiana Rail Road', 'IORY': 'Indiana & Ohio Railway', 'IR': 'Illinois Railway',
    'ISRR': 'Indiana Southern', 'KBSR': 'Kankakee, Beaverville & Southern', 'KRL': 'Kasgro Rail',
    'LIRC': 'Louisville & Indiana', 'MAN': 'Manning Rail', 'MNRX': 'Northstar (Metro Transit)',
    'NKCR': 'Nebraska, Kansas & Colorado Railnet', 'OHCR': 'Ohio Central', 'OTVR': 'Otter Tail Valley',
    'PNRW': 'Piedmont & Northern', 'RJCL': 'R.J. Corman (Cleveland Line)', 'RRVW': 'Red River Valley & Western',
    'SCIH': 'South Chicago & Indiana Harbor', 'SRC': 'Strasburg Rail Road', 'TCWR': 'Twin Cities & Western',
    'TI': 'Turners Island', 'TPW': 'Toledo, Peoria & Western', 'TTIS': 'TransKentucky Transportation',
    'UCRY': 'Utah Central', 'UTAH': 'Utah Railway', 'VREX': 'Virginia Railway Express',
    'YARR': 'Youngstown & Austintown', 'YB': 'Youngstown Belt', 'YSVR': 'Yellowstone Valley Railroad',
}


# One colour per railroad on every map (by track owner or by operator) and in the Waypoint studio. Railroads not
# listed get the spare colours in order of miles on that map; the rest are grey.
RAIL_COLOURS = {
    'AMTK': '#0072B2',   # Amtrak Blue
    'BNSF': '#EE6800',   # BNSF Heritage Orange
    'UP':   '#E0A300',   # Union Pacific Armour Yellow
    'NS':   '#1E1E1E',   # Norfolk Southern Black
    'CSXT': '#E0B200',   # CSX Federal Yellow
    'CN':   '#D41C24',   # Canadian National Signal Red
    'CPKC': '#7D1B3A',   # CPKC Maroon / Crimson (CP Tuscan & KCS Southern Belle)
}
SPARE_COLOURS = ['#11A579', '#7F3C8D', '#E73F74', '#8C564B', '#80BA5A', '#0F8B8D', '#5D69B1', '#A0522D']
OWNER_COLOURS = SPARE_COLOURS                      # (kept for older callers)
OWNER_OTHER = '#8a8a8a'
# the Maps tab's "Track network" regions: (name, lat, lon, radius in miles)
NETWORK_REGIONS = [
    ('Greater Philadelphia', 39.99, -75.20, 30), ('New York & North Jersey', 40.76, -74.05, 30),
    ('Washington & Baltimore', 39.10, -76.80, 45), ('Boston', 42.36, -71.10, 30), ('Chicago', 41.84, -87.75, 35),
    ('Pittsburgh', 40.44, -79.99, 30), ('Harrisburg & Lancaster', 40.17, -76.55, 35), ('Richmond', 37.55, -77.45, 25),
    ('Hampton Roads', 36.87, -76.30, 25), ('Albany', 42.68, -73.80, 25), ('Northeast Corridor', 40.55, -74.30, 210),
]
NETWORK_OTHER = '#b9b2a3'
FLAG_NAMES = {   # fallen flags (c. 1950 owners) used in map_data/fallen_flags.csv
    'PRR': 'Pennsylvania Railroad', 'NYC': 'New York Central', 'B&O': 'Baltimore & Ohio', 'C&O': 'Chesapeake & Ohio',
    'N&W': 'Norfolk & Western', 'SOU': 'Southern Railway', 'ACL': 'Atlantic Coast Line',
    'RF&P': 'Richmond, Fredericksburg & Potomac', 'NH': 'New Haven', 'B&M': 'Boston & Maine', 'MEC': 'Maine Central',
    'RDG': 'Reading', 'LV': 'Lehigh Valley', 'ERIE': 'Erie', 'GN': 'Great Northern', 'NP': 'Northern Pacific',
    'CB&Q': 'Burlington (CB&Q)', 'MILW': 'Milwaukee Road', 'SOO': 'Soo Line', 'D&RGW': 'Denver & Rio Grande Western',
    'UP': 'Union Pacific', 'MONON': 'Monon', 'GTW': 'Grand Trunk Western', 'B&LE': 'Bessemer & Lake Erie',
    'WT': 'Washington Terminal (PRR & B&O)', 'NYCN': 'New York Connecting (PRR & New Haven)',
    'SP': 'Southern Pacific', 'ATSF': 'Santa Fe', 'C&NW': 'Chicago & North Western', 'IC': 'Illinois Central',
    'CNJ': 'Jersey Central', 'DL&W': 'Lackawanna', 'NKP': 'Nickel Plate', 'WM': 'Western Maryland', 'SAL': 'Seaboard',
    'L&N': 'Louisville & Nashville', 'RI': 'Rock Island', 'MP': 'Missouri Pacific', 'WAB': 'Wabash',
    'SLSF': 'Frisco (St. Louis–San Francisco)', 'CN': 'Canadian National',
    'C&S': 'Colorado & Southern', 'CGW': 'Chicago Great Western', 'M&STL': 'Minneapolis & St. Louis',
    'GM&O': 'Gulf, Mobile & Ohio', 'VGN': 'Virginian', 'P&WV': 'Pittsburgh & West Virginia', 'P&LE': 'Pittsburgh & Lake Erie',
    'MKT': 'Katy (Missouri–Kansas–Texas)', 'C&A': 'Chicago & Alton', 'KCS': 'Kansas City Southern',
    'C&EI': 'Chicago & Eastern Illinois', 'BRC': 'Belt Railway of Chicago',
    'D&H': 'Delaware & Hudson', 'MGA': 'Monongahela Railway', 'NYSW': 'New York, Susquehanna & Western',
    'PRSL': 'Pennsylvania-Reading Seashore Lines', 'NY&LB': 'New York & Long Branch', 'CRR': 'Clinchfield',
    'P&S': 'Pittsburg & Shawmut', 'CW': 'Chesapeake Western', 'L&NE': 'Lehigh & New England',
    'IT': 'Illinois Terminal', 'L&HR': 'Lehigh & Hudson River', 'CSS&SB': 'South Shore Line',
    'H&M': 'Hudson & Manhattan', 'DT&I': 'Detroit, Toledo & Ironton',
    'BAR': 'Bangor & Aroostook', 'CP': 'Canadian Pacific', 'CV': 'Central Vermont', 'RUT': 'Rutland Railroad',
    'URR': 'Union Railroad', 'PBR': 'Patapsco & Back Rivers', 'SB': 'South Buffalo Railway',
    'SH': 'Steelton & Highspire', 'GNWR': 'Genesee & Wyoming', 'A&A': 'Arcade & Attica',
    'L&BR': 'Lowville & Beaver River', 'PC&Y': 'Pittsburgh, Chartiers & Youghiogheny',
    'MT': 'Midland Terminal', 'USA': 'U.S. Army', 'B&ML': 'Belfast & Moosehead Lake',
    'B&C': 'Barre & Chelsea', 'SBK': 'South Brooklyn Railway', 'BUSH': 'Bush Terminal Railroad',
    'POST1950': 'Built after 1950 (no 1950 railroad)',
}
# Legends on leg maps allow any railroad (including terminal railroads) with > 1% of the miles shown AND > 50 miles.
# When that would leave 2 or fewer roads in the legend, falls back to the classic rule: no terminal/connecting
# railroads and >= 3% of the miles shown and >= 5 miles. (The Maps tab's railroad table below the map still lists
# every road.) log_config.json can override: 'legend_big_share' (0.01), 'legend_big_miles' (50),
# 'legend_big_min_items' (3), 'legend_min_share' (0.03), 'legend_min_miles' (5), and 'terminal_railroads'.
LEGEND_BIG_SHARE = 0.01
LEGEND_BIG_MILES = 50.0
LEGEND_BIG_MIN_ITEMS = 3
LEGEND_MIN_SHARE = 0.03
LEGEND_MIN_MILES = 5.0
TERMINAL_RAILROADS = {
    # c. 1950 terminal, union-station, connecting and belt companies (fallen flags)
    'WT', 'NYCN', 'BTC', 'CUS', 'CUT', 'CWI', 'DUT', 'IU', 'KCT', 'LAUPT', 'MTFR', 'NPT', 'OUR&D', 'SPUD', 'TTR',
    'WBCRR', 'PMJT', 'BRC', 'BUSH', 'SBK', 'URR', 'PBR', 'SB', 'SH',
    # today's terminal and switching railroads (track owners)
    'CSAO', 'NPB', 'TRRA', 'IHB', 'PTRA', 'TASD', 'NOPB', 'CRSH', 'CSXT/NS',
    'TI', 'BFT', 'CRL', 'SCIH', 'YB', 'CHB', 'AB',
}
# What a fallen flag is called in map legends and post headers: a short everyday name where one is unambiguous and
# no longer than the space allows; the initials where those are what the road was called (B&O, C&O, N&W…).
# Anything not listed shows its code. log_config.json "flag_legend_names" adds or overrides. Full names: FLAG_NAMES.
FLAG_LEGEND = {
    'CB&Q': 'Burlington', 'GN': 'Great Northern', 'NP': 'Northern Pacific', 'SOU': 'Southern', 'NH': 'New Haven',
    'D&RGW': 'Rio Grande', 'UP': 'Union Pacific', 'MILW': 'Milwaukee Road', 'SOO': 'Soo Line', 'RDG': 'Reading',
    'MONON': 'Monon', 'LV': 'Lehigh Valley', 'MEC': 'Maine Central', 'ERIE': 'Erie', 'DL&W': 'Lackawanna',
    'GTW': 'Grand Trunk Western', 'CNJ': 'Jersey Central', 'NKP': 'Nickel Plate', 'VGN': 'Virginian',
    'SAL': 'Seaboard', 'ATSF': 'Santa Fe', 'WM': 'Western Maryland', 'SP': 'Southern Pacific', 'IC': 'Illinois Central',
    'RI': 'Rock Island', 'MP': 'Missouri Pacific', 'WAB': 'Wabash', 'SLSF': 'Frisco', 'MKT': 'Katy',
    'KCS': 'Kansas City Southern', 'C&S': 'Colorado & Southern', 'CN': 'Canadian National', 'CP': 'Canadian Pacific',
    'CV': 'Central Vermont', 'RUT': 'Rutland', 'BAR': 'Bangor & Aroostook', 'CRR': 'Clinchfield',
    'MGA': 'Monongahela', 'NYSW': 'Susquehanna', 'PRSL': 'Seashore Lines', 'GNWR': 'Genesee & Wyoming',
    'A&A': 'Arcade & Attica', 'POST1950': 'post-1950 line',
    # the owner's picks (2026-11-29); B&M and D&H stay as initials
    'PRR': 'Pennsy', 'NYC': 'NY Central', 'ACL': 'Coast Line (ACL)', 'C&NW': 'North Western (CNW)',
}
# Today's railroads whose legend name differs from their full name (MARK_NAMES), which tables and tooltips keep.
# log_config.json "mark_legend_names" adds or overrides.
MARK_LEGEND = {'CFE': 'CF&E'}
FLAG_POST1950 = 'POST1950'       # fallen_flags.csv flag for track built after 1950: identified, but no railroad's
SPEED_BANDS = [(15, '≤15 mph'), (30, '16–30 mph'), (45, '31–45 mph'), (60, '46–60 mph'), (79, '61–79 mph'),
               (999, '80+ mph')]
SPEED_COLOURS = ['#0D0887', '#6A00A8', '#B12A90', '#E16462', '#FCA636', '#E8D21D']    # plasma: slow dark, fast bright
SPEED_UNKNOWN = '#C9C3B6'
FALLEN_FLAG_COLUMNS = ['line', 'owner', 'where', 'flag', 'certainty', 'note']
AMTRAK_SERVICE = ('A', 'B')        # NARN PASSNGR codes for Amtrak (and Amtrak & commuter) service: the rest is "rare'


def _merge_runs(items):
    """[(key, miles, …)] with neighbours of the same key joined (after small pieces between them were dropped)."""
    out = []
    for it in items:
        if out and out[-1][0] == it[0]:
            out[-1] = (it[0], out[-1][1] + it[1]) + tuple(it[2:])
        else:
            out.append(tuple(it))
    return out


CACHE_VERSION = 1
_CODE_FP: Dict[str, str] = {}


def _code_fingerprint() -> str:
    """md5 of logmap.py and logkit.py: a code change makes every saved cache stale."""
    if not _CODE_FP:
        h = hashlib.md5()
        for mod in (__file__, lk.__file__):
            try:
                with open(mod, 'rb') as f:
                    h.update(f.read())
            except OSError:
                pass
        _CODE_FP['fp'] = h.hexdigest()
    return _CODE_FP['fp']


def _files_fingerprint(paths: List[str]) -> List:
    out = []
    for p in paths:
        try:
            st = os.stat(p)
            out.append((os.path.basename(p), st.st_size, st.st_mtime_ns))
        except OSError:
            out.append((os.path.basename(p), None, None))
    return out


_FLAG_OPS = {'<': lambda a, b: a < b, '<=': lambda a, b: a <= b, '>': lambda a, b: a > b, '>=': lambda a, b: a >= b}


def parse_flag_where(where: str):
    """fallen_flags.csv "where" -> ([(axis, op, value)], seed (lon, lat) or None, [cut (lon, lat)]).
    Box conditions: lon>=-77.01&lat<38.9. A split rule adds from=lon,lat (a point on the stretch) and cut=lon,lat
    (one or more points where it ends)."""
    conds, seed, cuts = [], None, []
    for c in (where or '').split('&'):
        m = re.fullmatch(r'\s*(lon|lat)\s*(<=|>=|<|>)\s*(-?\d+(?:\.\d+)?)\s*', c)
        if m:
            conds.append((m.group(1), m.group(2), float(m.group(3))))
            continue
        m = re.fullmatch(r'\s*(from|cut)\s*=\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*', c)
        if m:
            pt = (float(m.group(2)), float(m.group(3)))
            if m.group(1) == 'from':
                seed = pt
            else:
                cuts.append(pt)
    return conds, seed, cuts


def _conds_ok(conds, mid) -> bool:
    return all(_FLAG_OPS[op](mid[0] if axis == 'lon' else mid[1], val) for axis, op, val in conds)


def _line_matches(name: str, line: str) -> bool:
    """A rule's line against a NARN line name: "(UNNAMED)" = no name; otherwise the name or its first whole words."""
    if line == '(UNNAMED)':
        return not name
    return bool(name) and (name == line or name.startswith(line + ' '))


def region_view(lat: float, lon: float, radius: float, hmap: float = 770.0, width: int = 1100) -> Dict:
    """A Maps-tab view (zoom) that shows `radius` miles around a point."""
    return {'lon': lon, 'lat': lat, 'mpp': max(0.02, 2.0 * radius / min(width, hmap)), 'hmap': hmap}


MAP_MODES = {'kind': 'Amtrak / Specials / Other', 'owner': 'Track owner', 'operator': 'Operator', 'month': 'Month',
             'flag': 'Fallen flag', 'sun': 'Day / night', 'parts': 'Day / night, detailed'}
SUN_MODES = {'sun': ('day', 'night'),                                   # a map mode -> its parts of the day, in order
             'parts': ('morning', 'midday', 'afternoon', 'evening', 'late', 'night')}
SUN_COLOUR = {'day': '#F28C1E', 'night': '#3A1D6E', '': '#9A948A',      # '' = the leg has no times
              'morning': '#D9BE00', 'midday': '#F0781E', 'afternoon': '#A5341E', 'evening': '#D9509A', 'late': '#6353E0'}
SUN_LABEL = {'day': 'Day', 'night': 'Night', '': 'no times', 'morning': 'Morning', 'midday': 'Midday',
             'afternoon': 'Afternoon', 'evening': 'Evening', 'late': 'Late evening'}
# "Day / night, detailed": the day (DAYLIGHT) cut again by the clock where the train is, in minutes after midnight
# (owner, 23 Dec 2026): morning to 1000, midday to 1300, afternoon to 1700, evening until the day ends. The night:
# late evening before 2200, then night until the day begins.
DAY_PARTS = ((600, 'morning'), (780, 'midday'), (1020, 'afternoon'), (1441, 'evening'))
LATE_UNTIL = 1320
# "Day / night": when the day starts and ends in each month, (hour, minute) by the sun at a place: its clock without
# daylight saving in the middle of a time zone, 4 minutes later per degree further west. Sunrise and sunset in
# mid-month at 40 degrees north (Philadelphia, Pittsburgh, Denver), to the nearest quarter hour.
DAYLIGHT = {1: ((7, 15), (17, 0)), 2: ((6, 45), (17, 30)), 3: ((6, 15), (18, 15)), 4: ((5, 30), (18, 45)),
            5: ((4, 45), (19, 15)), 6: ((4, 30), (19, 30)), 7: ((4, 45), (19, 30)), 8: ((5, 15), (19, 0)),
            9: ((5, 45), (18, 15)), 10: ((6, 15), (17, 15)), 11: ((6, 45), (16, 45)), 12: ((7, 15), (16, 30))}


def daylight(t, lon: float) -> float:
    """How far a moment (aware datetime) at a longitude is inside the day, in minutes: above 0 day, below 0 night."""
    s = t.astimezone(timezone.utc) + timedelta(minutes=4.0 * lon)          # the sun's own clock there
    up, down = DAYLIGHT[s.month]
    m = s.hour * 60 + s.minute + s.second / 60.0
    return min(m - (up[0] * 60 + up[1]), (down[0] * 60 + down[1]) - m)


def day_part(t, lon: float, tz) -> str:
    """The part of the day (SUN_MODES['parts']) at a moment, at a longitude and in its time zone (a tzinfo)."""
    w = t.astimezone(tz)
    m = w.hour * 60 + w.minute + w.second / 60.0
    if daylight(t, lon) > 0:
        return next(k for end, k in DAY_PARTS if m < end)
    return 'late' if 720 <= m < LATE_UNTIL else 'night'


def daylight_text(months) -> str:
    """The cutoffs in words, as the clock shows them (daylight saving from April to October, and most of March)."""
    def clock(hm, dst):
        h = hm[0] + dst
        return f'{(h - 1) % 12 + 1}:{hm[1]:02d} {"AM" if h < 12 else "PM"}'
    return ', '.join(f'{["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m - 1]} '
                     f'{clock(DAYLIGHT[m][0], int(3 <= m <= 10))} to {clock(DAYLIGHT[m][1], int(3 <= m <= 10))}'
                     for m in sorted(set(months)))


FLAG_FIXED = {                                  # classic liveries for the main fallen flags; the rest by miles:
    'PRR':   '#A82214',  # Pennsylvania — Tuscan Red
    'UP':    '#E0A300',  # Union Pacific — Armour Yellow
    'NYC':   '#5B646D',  # New York Central — Lightning Stripe / 20th Century Slate Gray
    'CB&Q':  '#DC202C',  # Burlington (CB&Q) — Chinese Red
    'B&O':   '#1B3F8B',  # Baltimore & Ohio — Royal Blue
    'GN':    '#1982C4',  # Great Northern — Big Sky Blue
    'C&O':   '#E0B200',  # Chesapeake & Ohio — Federal Yellow
    'NP':    '#237A4B',  # Northern Pacific — Loewy Pine Green
    'NH':    '#E64E22',  # New Haven — McGinnis Vermilion Orange-Red
    'SOO':   '#7D1E46',  # Soo Line — Maroon
    'SOU':   '#00A34A',  # Southern — Sylvan / Virginia Green
    'D&RGW': '#EE6300',  # Denver & Rio Grande Western — Rio Grande Orange
    'N&W':   '#1E1E1E',  # Norfolk & Western — Coal Black
    'MILW':  '#ED6C10',  # Milwaukee Road — Hiawatha Orange
    'RDG':   '#00945E',  # Reading — Reading Green
    'LV':    '#D91E2A',  # Lehigh Valley — Cornell Red
    'ACL':   '#6E2C91',  # Atlantic Coast Line — Royal Purple
    'ERIE':  '#D49B00',  # Erie — Erie Gold / Yellow
    'DL&W':  '#8A2B5E',  # Lackawanna — Phoebe Snow Maroon
    FLAG_POST1950: '#8FA3B8',  # built after 1950 — slate grey-blue (not a railroad's colour)
}
FLAG_PALETTE = ['#1F77B4', '#FF7F0E', '#2CA02C', '#9467BD', '#E6B800', '#17BECF', '#8C564B', '#E377C2',
                '#BCBD22', '#393B79', '#637939', '#D6616B', '#6B6ECF', '#B5CF6B', '#E7969C', '#7B4173',
                '#0F8B8D', '#C2185B', '#5D8AA8', '#A0522D', '#2E7D32', '#F4A261', '#6A1B9A', '#00897B',
                '#AD1457', '#1565C0', '#9E9D24', '#EF6C00', '#4E342E', '#26A69A', '#8E24AA', '#D81B60']
FLAG_UNKNOWN = '#C9C3B6'                        # lines not in fallen_flags.csv


def flag_colours(codes: List[str]) -> Dict[str, str]:
    """Fallen flag -> colour, the biggest first (fixed heritage colours in FLAG_FIXED)."""
    out, pal = {}, iter(FLAG_PALETTE)
    for k in codes:
        out[k] = FLAG_FIXED.get(k) or next(pal, '#555555')
    return out
MONTH_COLOURS = ['#4E79A7', '#F28E2B', '#59A14F', '#E15759', '#B07AA1', '#76B7B2', '#EDC948', '#9C755F', '#FF9DA7',
                 '#3F7F3F', '#7B4EA8', '#BAB0AC']        # one per month, in order (Tableau 10 and two more)


def rail_colours(keys: List[str]) -> Dict[str, str]:
    """Colours for railroads (reporting marks, joint 'A/B' keys or operator names), biggest first."""
    out, spare = {}, iter(SPARE_COLOURS)
    for k in keys:
        out[k] = RAIL_COLOURS.get(k) or next(spare, OWNER_OTHER)
    return out


def category(log: 'lk.Log', leg: 'lk.Leg') -> str:
    """'special' when the leg's type is set to Special, or the service name says so; 'amtrak' for a scheduled Amtrak
    train; else 'other'."""
    kind = getattr(leg, 'type_set', '')
    if kind == 'special' if kind else re.search(r'special', leg.service, re.I):
        return 'special'
    if kind != 'switch' and leg.train_numbers and log.operator_of(leg) == 'Amtrak':
        return 'amtrak'
    return 'other'


STEER_HELP = """One per line (or separated by ;). Never shown in the log.
  start: Conway Yard, PA  begin the line here instead of the origin (any kind of point below)
  end: 40.4406, -79.9959  end the line here instead of the destination
  Conneaut, OH          a place to pass (looked up once on OpenStreetMap); "via" in front is fine
  CVS                   an Amtrak station, by code or name
  Conway Yard, PA       a yard the rail network knows
  41.947, -80.554       an exact spot (right-click in Google Maps to copy)
  prefer CN             favour track CN owns or has trackage rights over (marks or names: CN, Norfolk Southern…)
  prefer MILW           favour what a fallen flag owned about 1950, code or name ('prefer flag UP' if today's railroad has the mark too)
  avoid NS              keep off a railroad's lines
  avoid Harrisburg, PA  keep away from a place (within 10 mi; or 'within 25')
  line: Pittsburgh Line  follow a named line or subdivision (Kanawha Sub, Bessemer…)"""


def parse_steer(text: str) -> List[Dict]:
    """The hidden map_via column -> a list of steering items, in the order written."""
    items = []
    for raw in re.split(r'[;\n]+', text or ''):
        s = raw.strip()
        if not s:
            continue
        m = re.match(r'(?i)^(prefer|avoid)\s+(.+)$', s)
        if m:
            rest, rad = m.group(2).strip(), None
            mr = re.match(r'(?i)^(.*?)\s+within\s+(\d+(?:\.\d+)?)\s*(?:mi|miles?)?\.?$', rest)
            if mr:
                rest, rad = mr.group(1).strip(), float(mr.group(2))
            items.append({'kind': m.group(1).lower(), 'text': rest, 'radius': rad, 'raw': s})
            continue
        m = re.match(r'(?i)^line\s*:?\s*(.+)$', s)
        if m:
            items.append({'kind': 'line', 'text': m.group(1).strip(), 'raw': s})
            continue
        m = re.match(r'(?i)^(start|from|end|to)\s*:\s*(.+)$', s)      # the colon is required
        if m:
            kind = 'start' if m.group(1).lower() in ('start', 'from') else 'end'
            items.append({'kind': kind, 'text': m.group(2).strip(), 'raw': s})
            continue
        m = re.match(r'(?i)^(?:via|through|thru|passing|past|by)\s+(.+)$', s)   # 'via NWK' = the point NWK
        items.append({'kind': 'point', 'text': (m.group(1) if m else s).strip(), 'raw': s})
    return items


_LINE_NOISE = {'sub', 'subdivision', 'subdiv', 'the', 'of'}


def _line_tokens(text: str) -> set:
    return {t for t in re.findall(r'[a-z0-9&]+', text.lower()) if t not in _LINE_NOISE}


class _Ones:
    """ew stand-in when no per-edge costs are given: every edge costs 1."""
    def __getitem__(self, i):
        return 1.0


_ONES = _Ones()


def _hav(x1, y1, x2, y2) -> float:
    """Great-circle miles between two lon/lat points."""
    p1, p2 = math.radians(y1), math.radians(y2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(x2 - x1) / 2) ** 2
    return 7917.5 * math.asin(min(1.0, math.sqrt(a)))


def _title(n: str) -> str:
    """'ACCA YARD (CSX)' -> 'Acca Yard (CSX)': NARN's capitals, made readable."""
    return re.sub(r'\(([^)]*)\)', lambda m: '(' + m.group(1).upper() + ')', n.title())


def _norm_future(name: str) -> str:
    return ' '.join(re.findall(r'[a-z0-9&]+', (name or '').lower()))


# ---------------------------------------------------------------- routing graph
class RailNet:
    def __init__(self, path: str, future_path: Optional[str] = None,
                 owner_overrides_path: Optional[str] = None):
        with gzip.open(path, 'rb') as f:
            d = pickle.load(f)
        self.q = d['q']
        self.attrs = list(d['attrs'])
        self.nxy, self.eu, self.ev, self.emi, self.eat = d['nxy'], d['eu'], d['ev'], d['emi'], d['eat']
        self.goff, self.gxy = d['goff'], d['gxy']
        big = d.get('big')
        self.base_edges = len(self.eu)
        self.split_parent: Dict[int, int] = {}
        self.future_info: Dict[int, Dict] = {}
        self.future_by_name: Dict[str, int] = {}
        self.yards = d.get('yards', {})
        if owner_overrides_path and os.path.exists(owner_overrides_path):
            self._apply_owner_overrides(owner_overrides_path)
        self.marks = set()
        for a in self.attrs:
            self.marks.update(a[2])
            if len(a) > 3:
                self.marks.update(a[3])
        n = len(self.nxy) // 2
        self.adj: List[List[int]] = [[] for _ in range(n)]
        for e in range(len(self.eu)):
            self.adj[self.eu[e]].append(e)
            self.adj[self.ev[e]].append(e)
        if future_path and os.path.exists(future_path):
            self._add_future_tracks(future_path, big)
        # snapping index: vertices of main and other (not yard) lines, in 0.2° cells; out-of-service
        # and future lines in a second index, used only when nothing in service is near
        self.cell = 0.2
        self.grid: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
        self.grid_x: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
        qc = self.q * self.cell
        for e in range(len(self.eu)):
            netc = self.attrs[self.eat[e]][0]
            if netc in ('X', 'F'):
                g = self.grid_x
            elif netc in ('M', 'O') and (big is None or big[e]):
                g = self.grid
            else:
                continue
            for k in range(self.goff[e], self.goff[e + 1]):
                key = (int(self.gxy[2 * k] // qc), int(self.gxy[2 * k + 1] // qc))
                g.setdefault(key, []).append((e, k))

    def _apply_owner_overrides(self, path: str):
        """Reassign missing/placeholder NARN owners (e.g. XXXX) from map_data/owner_overrides.csv."""
        cols = ['line', 'owner', 'where', 'new_owner', 'new_rights', 'note']
        rules: Dict[str, List] = {}
        for r in lk._read_csv(path, cols):
            if not r['line'] or not r['new_owner']:
                continue
            conds, _, _ = parse_flag_where(r['where'])
            key = '/'.join(sorted(x for x in r['owner'].split('/') if x))
            owners = tuple(sorted(x.strip() for x in re.split(r'[;/,]', r['new_owner']) if x.strip()))
            rights_raw = r['new_rights'] or r['new_owner']
            rights = tuple(sorted(set(x.strip() for x in re.split(r'[;/,]', rights_raw) if x.strip()) | set(owners)))
            rules.setdefault(key, []).append((r['line'].strip().upper(), conds, owners, rights))
        if not rules:
            return
        attr_map = {a: i for i, a in enumerate(self.attrs)}
        for e in range(len(self.eu)):
            a = self.attrs[self.eat[e]]
            okey = '/'.join(sorted(a[3] if len(a) > 3 and a[3] else a[2]))
            cand = rules.get(okey)
            if not cand:
                continue
            name = (a[4] if len(a) > 4 and a[4] else '').upper()
            mid = None
            for line, conds, owners, rights in cand:
                if not _line_matches(name, line):
                    continue
                if conds:
                    if mid is None:
                        g = self.geom(e)
                        mid = g[len(g) // 2]
                    if not _conds_ok(conds, mid):
                        continue
                new_a = (a[0], a[1], rights, owners) + a[4:]
                idx = attr_map.get(new_a)
                if idx is None:
                    idx = len(self.attrs)
                    self.attrs.append(new_a)
                    attr_map[new_a] = idx
                self.eat[e] = idx
                break

    def _add_future_tracks(self, future_path: str, big):
        """Inject future trackage from map_data/future_tracks.json as class-'F' edges (treated like out-of-service
        by default, and routable when induced via a waypoint or line: command). Endpoints attach to nearby in-service
        track, splitting an existing edge cleanly when needed while keeping original edge IDs intact."""
        try:
            with open(future_path, encoding='utf-8') as f:
                items = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(items, list):
            return
        q = self.q

        def poly_miles(pts):
            return sum(_hav(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]) for i in range(len(pts) - 1))

        def quant(pt):
            qx, qy = int(round(pt[0] * q)), int(round(pt[1] * q))
            return qx, qy, (qx / q, qy / q)

        def attach_end(lon: float, lat: float, within: float = 2.0):
            dy = within / 69.0
            dx = within / max(10.0, 69.0 * math.cos(math.radians(lat)))
            x0, y0 = int((lon - dx) * q), int((lat - dy) * q)
            x1, y1 = int((lon + dx) * q), int((lat + dy) * q)
            cands = []
            for e in range(len(self.eu)):
                if self.attrs[self.eat[e]][0] not in ('M', 'O'):
                    continue
                s, t = self.goff[e], self.goff[e + 1]
                xs = self.gxy[2 * s:2 * t:2]
                ys = self.gxy[2 * s + 1:2 * t:2]
                if max(xs) < x0 or min(xs) > x1 or max(ys) < y0 or min(ys) > y1:
                    continue
                cands.append(e)
            hit = self.snap_edges(lon, lat, cands) if cands else None
            if hit is None or hit[3] > within:
                qx, qy, qpt = quant((lon, lat))
                nid = len(self.nxy) // 2
                self.nxy.extend((qx, qy))
                self.adj.append([])
                return nid, qpt
            e, _, seg_idx, _, pt = hit
            nu, nv = self.eu[e], self.ev[e]
            pu, pv = self.node(nu), self.node(nv)
            if _hav(pt[0], pt[1], pu[0], pu[1]) <= 0.05:
                return nu, pu
            if _hav(pt[0], pt[1], pv[0], pv[1]) <= 0.05:
                return nv, pv
            qx, qy, qpt = quant(pt)
            n_mid = len(self.nxy) // 2
            self.nxy.extend((qx, qy))
            self.adj.append([])
            g = self.geom(e)
            g1 = list(g[:seg_idx + 1])
            if g1[-1] != qpt:
                g1.append(qpt)
            g2 = list(g[seg_idx + 1:])
            if g2[0] != qpt:
                g2.insert(0, qpt)
            s, t = self.goff[e], self.goff[e + 1]
            delta = len(g1) - (t - s)
            g1_arr = array('i')
            for p_ in g1:
                g1_arr.extend((int(round(p_[0] * q)), int(round(p_[1] * q))))
            self.gxy = self.gxy[:2 * s] + g1_arr + self.gxy[2 * t:]
            if delta:
                for j in range(e + 1, len(self.goff)):
                    self.goff[j] += delta
            old_ev = self.ev[e]
            old_mi = self.emi[e]
            m1, m2 = poly_miles(g1), poly_miles(g2)
            mtot = (m1 + m2) or 1.0
            self.ev[e] = n_mid
            self.emi[e] = old_mi * m1 / mtot
            e_tail = len(self.eu)
            self.eu.append(n_mid)
            self.ev.append(old_ev)
            self.emi.append(old_mi * m2 / mtot)
            self.eat.append(self.eat[e])
            for p_ in g2:
                self.gxy.extend((int(round(p_[0] * q)), int(round(p_[1] * q))))
            self.goff.append(len(self.gxy) // 2)
            if big is not None:
                big.append(big[e])
            self.adj[old_ev] = [e_tail if x == e else x for x in self.adj[old_ev]]
            self.adj[n_mid].extend((e, e_tail))
            self.split_parent[e_tail] = self.split_parent.get(e, e)
            return n_mid, qpt

        for item in items:
            raw = item.get('coords') or []
            if len(raw) < 2:
                continue
            pts = [(float(p[0]), float(p[1])) for p in raw]
            u_node, u_pt = attach_end(pts[0][0], pts[0][1])
            v_node, v_pt = attach_end(pts[-1][0], pts[-1][1])
            full = [u_pt] + pts[1:-1] + [v_pt]
            # densify any tangent > 0.5 mi so via points anywhere along the line snap cleanly
            dense = [full[0]]
            for b in full[1:]:
                a = dense[-1]
                d = _hav(a[0], a[1], b[0], b[1])
                if d > 0.5:
                    steps = int(math.ceil(d / 0.5))
                    for k in range(1, steps):
                        frac = k / steps
                        dense.append((a[0] + (b[0] - a[0]) * frac, a[1] + (b[1] - a[1]) * frac))
                dense.append(b)
            qpts = []
            for p_ in dense:
                _, _, qp = quant(p_)
                if not qpts or qpts[-1] != qp:
                    qpts.append(qp)
            if len(qpts) < 2:
                continue
            name = str(item.get('name') or '').strip()
            owners = tuple(sorted(str(x).strip() for x in (item.get('owner') or ()) if str(x).strip()))
            rights = tuple(sorted(set(str(x).strip() for x in (item.get('rights') or owners) if str(x).strip())
                                  | set(owners)))
            pas = str(item.get('passenger') or '').strip()
            attr_idx = len(self.attrs)
            self.attrs.append(('F', pas, rights, owners, name.upper()))
            self.marks.update(rights)
            self.marks.update(owners)
            e_fut = len(self.eu)
            self.eu.append(u_node)
            self.ev.append(v_node)
            self.emi.append(poly_miles(qpts))
            self.eat.append(attr_idx)
            for p_ in qpts:
                self.gxy.extend((int(round(p_[0] * q)), int(round(p_[1] * q))))
            self.goff.append(len(self.gxy) // 2)
            if big is not None:
                big.append(1)
            self.adj[u_node].append(e_fut)
            self.adj[v_node].append(e_fut)
            self.future_info[e_fut] = {
                'name': name,
                'flag': str(item.get('flag') or '').strip(),
                'speed': item.get('speed'),
                'note': str(item.get('note') or '').strip(),
            }
            if name:
                self.future_by_name[_norm_future(name)] = e_fut

    def node(self, i) -> Tuple[float, float]:
        return self.nxy[2 * i] / self.q, self.nxy[2 * i + 1] / self.q

    def geom(self, e) -> List[Tuple[float, float]]:
        q = self.q
        return [(self.gxy[2 * k] / q, self.gxy[2 * k + 1] / q) for k in range(self.goff[e], self.goff[e + 1])]

    def _nearest(self, grid, lon, lat, rings=12, amtrak=False):
        cx, cy = int(lon // self.cell), int(lat // self.cell)
        best = None
        for r in range(0, rings):
            for i in range(cx - r, cx + r + 1):
                for j in range(cy - r, cy + r + 1):
                    if max(abs(i - cx), abs(j - cy)) != r:
                        continue
                    for e, k in grid.get((i, j), ()):
                        x, y = self.gxy[2 * k] / self.q, self.gxy[2 * k + 1] / self.q
                        d = _hav(lon, lat, x, y)
                        if amtrak and self.attrs[self.eat[e]][1] not in ('A', 'B'):
                            d += 1.5          # an Amtrak stop belongs on an Amtrak line if one is near
                        if best is None or d < best[0]:
                            best = (d, e, k)
            if best is not None and best[0] < (r - 1) * self.cell * 50:
                break
        return best

    def snap(self, lon: float, lat: float, amtrak: bool = False):
        """Nearest point of the network: (edge, fraction along it, geometry index, distance in miles). Remembered per
        point (the same few hundred places are snapped again and again), and saved with the map cache."""
        memo = self.__dict__.setdefault('snap_memo', {})
        k = (lon, lat, bool(amtrak))
        if k in memo:
            return memo[k]
        memo[k] = out = self._snap(lon, lat, amtrak)
        return out

    def _snap(self, lon: float, lat: float, amtrak: bool = False):
        best = self._nearest(self.grid, lon, lat, amtrak=amtrak)
        if best is None or best[0] > 2:
            alt = self._nearest(self.grid_x, lon, lat, rings=3)
            if alt is not None and (best is None or alt[0] + 1 < best[0]):
                best = alt
        if best is None:
            return None
        _, e, k = best
        d = _hav(lon, lat, self.gxy[2 * k] / self.q, self.gxy[2 * k + 1] / self.q)
        g = self.geom(e)
        seg = [_hav(*g[i], *g[i + 1]) for i in range(len(g) - 1)]
        tot = sum(seg) or 1.0
        frac = sum(seg[:k - self.goff[e]]) / tot
        return e, frac, k - self.goff[e], d

    def islands(self, service: bool = False) -> array:
        """For each node, the number of the connected piece of track it is on: all track, or only what is in service. Most of the
        network is one piece; the rest are commuter lines nothing joins (Denver's), Alaska, plants."""
        memo = self.__dict__.setdefault('_islands', {})
        if service not in memo:
            shut = {i for i, a in enumerate(self.attrs) if service and a[0] in ('X', 'F')}
            at, n = array('i', [-1]) * len(self.adj), 0
            for s in range(len(self.adj)):
                if at[s] >= 0:
                    continue
                at[s], todo = n, [s]
                while todo:
                    x = todo.pop()
                    for e in self.adj[x]:
                        y = self.ev[e] if self.eu[e] == x else self.eu[e]
                        if at[y] < 0 and self.eat[e] not in shut:
                            at[y] = n
                            todo.append(y)
                n += 1
            memo[service] = at
        return memo[service]

    def around(self, snap, limit: float) -> set:
        """The nodes within `limit` track miles of a snap, over track in service."""
        e, f = snap[0], snap[1]
        dist, heap, done = {}, [(f * self.emi[e], self.eu[e]), ((1 - f) * self.emi[e], self.ev[e])], set()
        while heap:
            d, n = heapq.heappop(heap)
            if n in done or d > limit:
                continue
            done.add(n)
            for g in self.adj[n]:
                if self.attrs[self.eat[g]][0] in ('X', 'F'):
                    continue
                m, d2 = self.ev[g] if self.eu[g] == n else self.eu[g], d + self.emi[g]
                if m not in done and d2 <= limit and d2 < dist.get(m, 1e9):
                    dist[m] = d2
                    heapq.heappush(heap, (d2, m))
        return done

    def best_pair(self, A: List, a_cost: List[float], B: List, b_cost: List[float], w: List[float], emul=None, ew=None):
        """(which of the snaps A, which of B, the cost) of the cheapest way from any of A to any of B, each with a cost of its own.
        One search, whatever the number of tracks; path() then draws the way between the two."""
        emul = emul or {}
        hk = 0.95 * min(1.0, min(w))
        if ew is not None:
            hk *= min(ew)
        else:
            ew = _ONES
        each = lambda e: w[self.eat[e]] * emul.get(e, 1.0) * ew[e]
        tx, ty = self.node(self.eu[B[0][0]])
        ends: Dict[int, List[Tuple[float, int]]] = {}
        best, slack = None, 0.0
        for j, (b, c) in enumerate(zip(B, b_cost)):
            for n, f in ((self.eu[b[0]], b[1]), (self.ev[b[0]], 1 - b[1])):
                ends.setdefault(n, []).append((c + each(b[0]) * f * self.emi[b[0]], j))
                slack = max(slack, _hav(*self.node(n), tx, ty))
            for i, (a, d) in enumerate(zip(A, a_cost)):
                if a[0] == b[0] and d < float('inf'):              # both on one piece of track
                    x = d + c + each(a[0]) * abs(a[1] - b[1]) * self.emi[a[0]]
                    if best is None or x < best[2]:
                        best = (i, j, x)
        dist, src, heap, done = {}, {}, [], set()

        def push(n, cost, i):
            if cost < dist.get(n, float('inf')):
                dist[n], src[n] = cost, i
                heapq.heappush(heap, (cost + hk * max(0.0, _hav(*self.node(n), tx, ty) - slack), cost, n))
        for i, (a, d) in enumerate(zip(A, a_cost)):
            if d < float('inf'):
                m = each(a[0]) * self.emi[a[0]]
                push(self.eu[a[0]], d + a[1] * m, i)
                push(self.ev[a[0]], d + (1 - a[1]) * m, i)
        while heap:
            h, cost, n = heapq.heappop(heap)
            if best is not None and h >= best[2]:
                break
            if n in done:
                continue
            done.add(n)
            for c, j in ends.get(n, ()):
                if best is None or cost + c < best[2]:
                    best = (src[n], j, cost + c)
            for e in self.adj[n]:
                m = self.ev[e] if self.eu[e] == n else self.eu[e]
                if m not in done:
                    push(m, cost + each(e) * self.emi[e], src[n])
        return best

    def lines_matching(self, text: str) -> List[int]:
        """Attribute rows whose line/subdivision name contains every word of `text`."""
        want = _line_tokens(text)
        if not want:
            return []
        return [i for i, a in enumerate(self.attrs) if len(a) > 4 and a[4] and want <= _line_tokens(a[4])]

    def snap_line(self, lon: float, lat: float, text: str, within: float = 2.0):
        """Nearest point on a named line ('RF&P': every line/subdivision whose name has all these words), measured
        to the track itself, not just its drawn points. Like snap() plus a fifth item, the exact (lon, lat) on the
        track; its index is the segment's first point. None if no such line is within `within` miles."""
        cache = self.__dict__.setdefault('_line_edges', {})
        if text not in cache:
            rows = set(self.lines_matching(text))
            cache[text] = [e for e in range(len(self.eu)) if self.eat[e] in rows]
        kx = math.cos(math.radians(lat))
        pad_y, pad_x = within / 69.0, within / max(10.0, 69.0 * kx)
        best = None
        for e in cache[text]:
            g = self.geom(e)
            if (min(x for x, _ in g) - pad_x > lon or max(x for x, _ in g) + pad_x < lon
                    or min(y for _, y in g) - pad_y > lat or max(y for _, y in g) + pad_y < lat):
                continue
            for i in range(len(g) - 1):
                (ax, ay), (bx, by) = g[i], g[i + 1]
                ux, uy, vx, vy = (bx - ax) * kx, by - ay, (lon - ax) * kx, lat - ay
                ll = ux * ux + uy * uy
                t = 0.0 if ll == 0 else max(0.0, min(1.0, (ux * vx + uy * vy) / ll))
                px, py = ax + (bx - ax) * t, ay + (by - ay) * t
                d = _hav(lon, lat, px, py)
                if best is None or d < best[0]:
                    best = (d, e, i, t, (px, py))
        if best is None or best[0] > within:
            return None
        d, e, i, t, pt = best
        g = self.geom(e)
        seg = [_hav(*g[j], *g[j + 1]) for j in range(len(g) - 1)]
        tot = sum(seg) or 1.0
        return e, (sum(seg[:i]) + t * seg[i]) / tot, i, d, pt

    def snap_edges(self, lon: float, lat: float, edges) -> Optional[Tuple]:
        """Nearest point on any of these edges, measured to the track itself: like snap_line()'s answer."""
        kx = math.cos(math.radians(lat))
        best = None
        for e in edges:
            g = self.geom(e)
            for i in range(len(g) - 1):
                (ax, ay), (bx, by) = g[i], g[i + 1]
                ux, uy, vx, vy = (bx - ax) * kx, by - ay, (lon - ax) * kx, lat - ay
                ll = ux * ux + uy * uy
                t = 0.0 if ll == 0 else max(0.0, min(1.0, (ux * vx + uy * vy) / ll))
                px, py = ax + (bx - ax) * t, ay + (by - ay) * t
                d = _hav(lon, lat, px, py)
                if best is None or d < best[0]:
                    best = (d, e, i, t, (px, py))
        if best is None:
            return None
        d, e, i, t, pt = best
        g = self.geom(e)
        seg = [_hav(*g[j], *g[j + 1]) for j in range(len(g) - 1)]
        tot = sum(seg) or 1.0
        return e, (sum(seg[:i]) + t * seg[i]) / tot, i, d, pt

    def line_names(self, rows: List[int]) -> List[str]:
        return sorted({self.attrs[i][4].title() for i in rows})

    def edges_near(self, lon: float, lat: float, radius: float) -> set:
        """Edges with track within `radius` miles of a point."""
        out = set()
        dy = radius / 69.0
        dx = radius / max(10.0, 69.0 * math.cos(math.radians(lat)))
        for grid in (self.grid, self.grid_x):
            for i in range(int((lon - dx) // self.cell), int((lon + dx) // self.cell) + 1):
                for j in range(int((lat - dy) // self.cell), int((lat + dy) // self.cell) + 1):
                    for e, k in grid.get((i, j), ()):
                        if e not in out and _hav(lon, lat, self.gxy[2 * k] / self.q, self.gxy[2 * k + 1] / self.q) <= radius:
                            out.add(e)
        return out

    def weights(self, amtrak: bool, marks: Optional[set], prefer: Optional[set] = None,
                avoid: Optional[set] = None, lines: Optional[set] = None,
                allow_future: Optional[set] = None) -> List[float]:
        if prefer:
            marks = prefer
        out = []
        for a in self.attrs:
            net, pas, acc = a[0], a[1], a[2]
            owners = set(a[3]) if len(a) > 3 and a[3] else set(acc)
            f = 1.0
            if net in ('X', 'F') and not ((lines and len(out) in lines) or (allow_future and len(out) in allow_future)):
                f *= 6
            elif net in ('Y', 'I', 'S'):
                f *= 1.3 if amtrak and pas in ('A', 'B') else 4
            if amtrak and pas not in ('A', 'B'):
                f *= 2.5
            if marks and not (marks & set(acc)):
                f *= 1.6 if prefer else 1.2
            if avoid and owners & avoid:
                f *= 4
            if lines and len(out) in lines:
                f *= 0.4
            out.append(f)
        return out

    def path(self, a, b, w: List[float], emul: Optional[Dict[int, float]] = None, with_edges: bool = False,
             ew=None):
        """Cheapest path between two snaps. Returns (miles, [(lon, lat)…]) or None; with_edges=True adds a third item,
        [(edge, miles of it used, [(lon, lat)…] of that piece)…]. `emul`: extra cost multipliers for particular edges (places to avoid)."""
        emul = emul or {}
        hk = 0.95 * min(1.0, min(w) if w else 1.0)
        if ew is not None:                    # per-edge costs too (e.g. minutes a mile): keep the estimate admissible
            hk *= min(ew)
        else:
            ew = _ONES
        ea, fa, ka = a[0], a[1], a[2]
        eb, fb, kb = b[0], b[1], b[2]
        tx, ty = self.node(self.eu[eb])
        SRC, DST = -1, -2
        dist = {SRC: 0.0}
        miles = {SRC: 0.0}
        prev: Dict[int, Tuple[int, int]] = {}
        heap = []

        def push(n, cost, mi, p):
            if cost < dist.get(n, float('inf')):
                dist[n], miles[n], prev[n] = cost, mi, p
                x, y = (tx, ty) if n == DST else self.node(n)
                heapq.heappush(heap, (cost + hk * _hav(x, y, tx, ty), cost, n))

        mia, mib = self.emi[ea], self.emi[eb]
        wa, wb = (w[self.eat[ea]] * emul.get(ea, 1.0) * ew[ea], w[self.eat[eb]] * emul.get(eb, 1.0) * ew[eb])
        push(self.eu[ea], wa * fa * mia, fa * mia, (SRC, ea))
        push(self.ev[ea], wa * (1 - fa) * mia, (1 - fa) * mia, (SRC, ea))
        if ea == eb:
            push(DST, wa * abs(fa - fb) * mia, abs(fa - fb) * mia, (SRC, ea))
        targets = {self.eu[eb]: fb, self.ev[eb]: 1 - fb}
        done = set()
        while heap:
            _, cost, n = heapq.heappop(heap)
            if n in done:
                continue
            done.add(n)
            if n == DST:
                break
            if n in targets:
                f = targets[n]
                push(DST, cost + wb * f * mib, miles[n] + f * mib, (n, eb))
            for e in self.adj[n]:
                m = self.ev[e] if self.eu[e] == n else self.eu[e]
                if m in done:
                    continue
                push(m, cost + w[self.eat[e]] * emul.get(e, 1.0) * ew[e] * self.emi[e], miles[n] + self.emi[e], (n, e))
        if DST not in done:
            return None
        # rebuild the line
        steps = []
        n = DST
        while n != SRC:
            p, e = prev[n]
            steps.append((p, e, n))
            n = p
        steps.reverse()
        line: List[Tuple[float, float]] = []

        def part(e, frm_k, to_k):
            g = self.geom(e)
            seq = g[frm_k:to_k + 1] if frm_k <= to_k else list(reversed(g[to_k:frm_k + 1]))
            line.extend(seq if not line else seq[1:])
            pieces.append(seq)

        pieces: List[List[Tuple[float, float]]] = []
        pa = a[4] if len(a) > 4 else None       # a snap from snap_line: the exact point, and ka is its segment
        pb = b[4] if len(b) > 4 else None

        def tied(e, seq):
            out = []
            for pt in seq:
                if not out or out[-1] != pt:
                    out.append(pt)
            line.extend(out if not line else out[1:])
            pieces.append(out)

        used: List[Tuple[int, float]] = []
        for p, e, n in steps:
            g_len = self.goff[e + 1] - self.goff[e]
            last = g_len - 1
            g = self.geom(e) if (pa or pb) else None
            if p == SRC and n == DST:
                if g is not None:
                    sa_, sb_ = pa or g[ka], pb or g[kb]
                    if fa <= fb:
                        mid = g[ka + 1:(kb if pb else kb - 1) + 1]
                    else:
                        mid = list(reversed(g[(kb + 1 if pb else kb + 1):(ka if pa else ka - 1) + 1]))
                    tied(e, [sa_] + mid + [sb_])
                else:
                    part(e, ka, kb)
                used.append((e, abs(fa - fb) * self.emi[e]))
            elif p == SRC:
                if pa:
                    tied(e, [pa] + (list(reversed(g[:ka + 1])) if n == self.eu[e] else g[ka + 1:]))
                else:
                    part(e, ka, 0 if n == self.eu[e] else last)
                used.append((e, (fa if n == self.eu[e] else 1 - fa) * self.emi[e]))
            elif n == DST:
                if pb:
                    tied(e, (g[:kb + 1] if p == self.eu[e] else list(reversed(g[kb + 1:]))) + [pb])
                else:
                    part(e, 0 if p == self.eu[e] else last, kb)
                used.append((e, (fb if p == self.eu[e] else 1 - fb) * self.emi[e]))
            else:
                part(e, 0, last) if p == self.eu[e] else part(e, last, 0)
                used.append((e, self.emi[e]))
        if with_edges:
            return miles[DST], line, [(e, mi, pieces[k]) for k, (e, mi) in enumerate(used)]
        return miles[DST], line


# ---------------------------------------------------------------- maps for a log
HEADER_LAYOUTS = {'auto': 'Automatic', 'right': 'Map on the right', 'left': 'Map on the left',
                  'top': 'Map on top', 'bottom': 'Map below'}
HEADER_CONSIST_ASPECTS = {'banner': 'Banner (sleek)', '3to1': '3:1 header'}
HEADER_THEMES = {                       # post-header backgrounds; text, rings and legend casings to suit each
    'offwhite': {'bg': '#f6f3ec', 'ink': '#1f1f1f', 'soft': '#4f4a43', 'faint': '#7d776d', 'ring': '#ffffff',
                 'edge': '#d6cdbc', 'casing': 'none'},
    'black': {'bg': '#111111', 'ink': '#f4f2ed', 'soft': '#d6d1c8', 'faint': '#9c968c', 'ring': '#262626',
              'edge': '#3a3a3a', 'casing': '#e8e4dc'},
    'red': {'bg': '#b3261e', 'ink': '#ffffff', 'soft': '#fde7e4', 'faint': '#f6c2bc', 'ring': '#ffffff',
            'edge': '#7f1a14', 'casing': '#ffffff'},
    'green': {'bg': '#3eac3f', 'ink': '#0f2a10', 'soft': '#163d17', 'faint': '#21561f', 'ring': '#ffffff',
              'edge': '#2b7c2c', 'casing': '#ffffff'},
}
HEADER_THEME_NAMES = {'offwhite': 'Off-white', 'black': 'Black', 'red': 'Red', 'green': 'Green'}
HEADER_THEMES['light'], HEADER_THEMES['dark'] = HEADER_THEMES['offwhite'], HEADER_THEMES['black']   # older names
HEADER_GROUP_THEMES = ('offwhite', 'green')       # group headers come in these two
HEADER_INITIALS = ['#5B7DB1', '#B1745B', '#6E9B6A', '#8F6BAA', '#B19B4C', '#4F8F99']   # discs for people with no picture
HEADER_CREDIT = 'Track: NARN (USDOT/FRA) · Natural Earth · © OpenStreetMap contributors'


def way_arrows(runs: List[Dict], box: Tuple[float, float, float, float], gap: float, size: float = 1.25,
               clear: Iterable[Tuple[float, float, float, float]] = ()) -> List[Dict]:
    """Where the arrows showing which way legs run go (owner, 30 Dec 2026). runs: [{'xy': the leg's line on the map in px, in the order it is
    run, 'off': how far beside it the line is drawn, ...}], in the log's order; box: the part of the map that shows. Every leg gets one about
    every `gap` px, at a straight spot, and at least one if there is room. Track run the same way twice has one set of arrows; track run
    both ways has them beside the line, each on its own right. clear: boxes to keep out of (names, stops). Returns [{'x', 'y', 'a' (degrees), 'side', 'run'}]."""
    step, near = 4.0, 7.0
    lines = []
    for r in runs:                                           # the line as a point every 4 px, with the way it goes there
        xy, pts, need = r['xy'], [], 0.0
        for (ax, ay), (bx, by) in zip(xy, xy[1:]):
            L = math.hypot(bx - ax, by - ay)
            if L <= 0:
                continue
            if max(ax, bx) < box[0] - 40 or min(ax, bx) > box[2] + 40 or max(ay, by) < box[1] - 40 or min(ay, by) > box[3] + 40:
                need = 0.0                                   # off the map: only a break in the line
                if pts and pts[-1] is not None:
                    pts.append(None)
                continue
            while need <= L:
                pts.append((ax + (bx - ax) * need / L, ay + (by - ay) * need / L))
                need += step
            need -= L
        parts, cur = [], []
        for p in pts + [None]:
            if p is not None and box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]:
                cur.append(p)
                continue
            if len(cur) > 4:
                way = []
                for i in range(len(cur)):
                    a, b = cur[max(0, i - 3)], cur[min(len(cur) - 1, i + 3)]
                    vx, vy = b[0] - a[0], b[1] - a[1]
                    L = math.hypot(vx, vy)
                    way.append((vx / L, vy / L, L / (step * (min(len(cur) - 1, i + 3) - max(0, i - 3)))) if L > 0.01 else (1.0, 0.0, 0.0))
                parts.append((cur, way))
            cur = []
        lines.append(parts)
    grid: Dict[Tuple[int, int], List] = {}
    for n, parts in enumerate(lines):
        for pts, way in parts:
            for p, w in zip(pts, way):
                grid.setdefault((int(p[0] // near), int(p[1] // near)), []).append((p, w, n))

    def around(p):
        gx, gy = int(p[0] // near), int(p[1] // near)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for q in grid.get((gx + i, gy + j), ()):
                    if math.hypot(q[0][0] - p[0], q[0][1] - p[1]) <= near:
                        yield q
    out: List[Dict] = []
    for n, parts in enumerate(lines):
        for pts, way in parts:
            long_ = step * (len(pts) - 1)
            many = max(1, int(round(long_ / gap)))
            reach = int(0.45 * long_ / many / step)
            for j in range(many):
                mid = int((j + 0.5) * (len(pts) - 1) / many)
                lo, hi = int(j * (len(pts) - 1) / many), int((j + 1) * (len(pts) - 1) / many)
                mine = pts[lo:hi + 1]
                if any(o['way'][0] * way[mid][0] + o['way'][1] * way[mid][1] > -0.5 and any(
                        math.hypot(o['at'][0] - p[0], o['at'][1] - p[1]) <= near and o['way'][0] * w[0] + o['way'][1] * w[1] > 0.5
                        for p, w in zip(mine, way[lo:hi + 1])) for o in out):
                    continue                                 # an earlier leg's arrow already says so on this stretch
                best = None
                for i in range(max(1, mid - reach), min(len(pts) - 1, mid + reach + 1)):
                    p, w = pts[i], way[i]
                    turns = [w[0] * q[1][0] + w[1] * q[1][1] for q in around(p)]
                    both, off = any(t < -0.5 for t in turns), 0.0
                    if both:
                        off = 8.0 * size
                    ax, ay, m = p[0] - w[1] * off, p[1] + w[0] * off, 6.0 * size
                    cost = 6 * (1 - w[2]) + abs(i - mid) / (reach + 1) + (0.8 if both else 0) + (0.5 if any(abs(t) < 0.8 for t in turns) else 0) \
                        + (6 if any(b[0] - m < ax < b[2] + m and b[1] - m < ay < b[3] + m for b in clear) else 0) \
                        + 3 * sum(1 for o in out if math.hypot(o['at'][0] - p[0], o['at'][1] - p[1]) < 16 * size
                                  and not (both and o['way'][0] * w[0] + o['way'][1] * w[1] < -0.5))
                    if best is None or cost < best[0]:
                        best = (cost, p, w, both)
                if best is None or best[0] >= 5:
                    continue
                _, p, w, both = best
                off = 8.0 * size if both else runs[n].get('off') or 0.0
                out.append({'x': p[0] - w[1] * off, 'y': p[1] + w[0] * off, 'a': math.degrees(math.atan2(w[1], w[0])),
                            'side': both, 'run': n, 'at': p, 'way': w})
    return out


def header_dates(legs) -> str:
    """The date range of some legs, written the way a header shows it: "14–19 November 2026", "30 Oct – 2 Nov 2026"."""
    ds = sorted(lk.parse_date(l.date) for l in legs)
    if not ds:
        return ''
    a, b = ds[0], ds[-1]
    if a == b:
        return f'{a.day} {a.strftime("%B %Y")}'
    if (a.year, a.month) == (b.year, b.month):
        return f'{a.day}–{b.day} {a.strftime("%B %Y")}'
    if a.year == b.year:
        return f'{a.day} {a.strftime("%b")} – {b.day} {b.strftime("%b %Y")}'
    return f'{a.day} {a.strftime("%b %Y")} – {b.day} {b.strftime("%b %Y")}'


def _tw(text: str, fs: float, bold: bool = False) -> float:
    """Rough width of a line of Helvetica text."""
    return (0.57 if bold else 0.5) * fs * len(text)


class LogMap:
    def __init__(self, log: 'lk.Log', data_dir: Optional[str] = None):
        self.log = log
        self.dir = data_dir or log.path('map_data')
        self.net: Optional[RailNet] = None
        self.base = None
        self.lock = threading.RLock()
        self._last_geocode = 0.0
        self.failed: Dict[str, str] = {}      # place -> why it couldn't be placed (this session)
        self.places = self._read_json('places.json')
        self.routes = self._read_json('routes.json')
        self.version = 0                       # bumps whenever routes change
        self.publish_aliases()
        self._load_ownership_cache()

    # ---- saved caches (map_data/cache): derived results kept between runs, each keyed on what it was built from, so
    # a stale one is simply ignored and rebuilt. Deleting the folder is always safe; Refresh does it. The log itself
    # is never cached: it is read at every start.
    def _cache_path(self, name: str) -> str:
        return os.path.join(self.dir, 'cache', name + '.pkl.gz')

    def _cache_read(self, name: str, fp) -> Optional[object]:
        try:
            with gzip.open(self._cache_path(name), 'rb') as f:
                d = pickle.load(f)
            if d.get('v') == CACHE_VERSION and d.get('fp') == fp:
                return d.get('data')
        except Exception:               # missing, partial or from another version: rebuild
            pass
        return None

    def _cache_write(self, name: str, fp, data):
        try:
            path = self._cache_path(name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with gzip.open(path + '.tmp', 'wb', compresslevel=3) as f:
                pickle.dump({'v': CACHE_VERSION, 'fp': fp, 'data': data}, f, protocol=4)
            os.replace(path + '.tmp', path)
        except Exception as e:          # a cache that can't be written only costs time
            print('cache write failed:', name, e, file=sys.stderr)

    def clear_caches(self):
        folder = os.path.join(self.dir, 'cache')
        try:
            for f in os.listdir(folder):
                if f.endswith('.pkl.gz'):
                    os.remove(os.path.join(folder, f))
        except OSError:
            pass

    def _fp_net(self):
        return [_code_fingerprint(), _files_fingerprint([
            os.path.join(self.dir, 'rail_network.pkl.gz'),
            os.path.join(self.dir, 'future_tracks.json'),
            os.path.join(self.dir, 'owner_overrides.csv'),
        ])]

    def _fp_flags(self):
        return self._fp_net() + [_files_fingerprint([os.path.join(self.dir, n) for n in
                                                     ('fallen_flags.csv', 'joint_companies.csv')])]

    def _fp_ownership(self):
        return self._fp_flags() + [_files_fingerprint([os.path.join(self.dir, 'track_speeds.pkl.gz')])]

    def _load_ownership_cache(self):
        """Each leg's ownership breakdown and every remembered snap, from the last run (if nothing they depend on has
        changed; each leg is still checked against its own route signature before use)."""
        d = self._cache_read('ownership', self._fp_ownership())
        if d:
            self._own_cache = dict(d.get('own', {}))
            self._pending_snaps = dict(d.get('snaps', {}))
            self._own_saved = self._own_key()

    def _own_key(self):
        c = self.__dict__.get('_own_cache') or {}
        return hash(tuple(sorted((k, v[0]) for k, v in c.items())))

    def save_ownership_cache(self):
        """Write the ownership cache if it changed since it was read or last written (the map worker calls this)."""
        if not self.available() or self._own_key() == self.__dict__.get('_own_saved'):
            return
        with self.lock:
            own = dict(self.__dict__.get('_own_cache') or {})
            snaps = dict(getattr(self.net, 'snap_memo', {}) or {}) if self.net is not None else \
                dict(self.__dict__.get('_pending_snaps') or {})
        self._cache_write('ownership', self._fp_ownership(), {'own': own, 'snaps': snaps})
        self._own_saved = self._own_key()

    # ---- files
    def available(self) -> bool:
        return os.path.exists(os.path.join(self.dir, 'rail_network.pkl.gz'))

    def _read_json(self, name):
        try:
            with open(os.path.join(self.dir, name), encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _write_json(self, name, data):
        os.makedirs(self.dir, exist_ok=True)
        p = os.path.join(self.dir, name)
        with open(p + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=1, ensure_ascii=False, sort_keys=True)
        os.replace(p + '.tmp', p)

    def load_net(self):
        with self.lock:
            if self.net is None:
                fp = os.path.join(self.dir, 'future_tracks.json')
                op = os.path.join(self.dir, 'owner_overrides.csv')
                self.net = RailNet(os.path.join(self.dir, 'rail_network.pkl.gz'),
                                   fp if os.path.exists(fp) else None,
                                   op if os.path.exists(op) else None)
                self.net.snap_memo = dict(self.__dict__.pop('_pending_snaps', None) or {})
        return self.net

    def _future_point(self, text: str) -> Optional[Tuple[float, float, str]]:
        """A future track's name (e.g. 'Lackawanna Cut-Off') -> its midpoint (lon, lat, 'future trackage')."""
        if not text or not self.available():
            return None
        key = _norm_future(text)
        if not key:
            return None
        net = self.load_net()
        e = net.future_by_name.get(key)
        if e is None:
            return None
        g = net.geom(e)
        mid = g[len(g) // 2]
        return mid[0], mid[1], 'future trackage'

    def load_base(self):
        if self.base is None:
            with gzip.open(os.path.join(self.dir, 'basemap.pkl.gz'), 'rb') as f:
                self.base = pickle.load(f)
        return self.base

    # ---- places
    def place(self, name: str, lookup: bool = True) -> Optional[Tuple[float, float, str]]:
        """(lon, lat, source) for a place name. Your corrections in places.json win; then the Amtrak
        station; then a commuter station (commuter_stations.csv); then a NARN yard; then a saved OpenStreetMap
        lookup; then a new lookup (once a second, saved). A masked waypoint ("X as Y") is placed at X."""
        name = lk.unmask(name)
        p = self.places.get(name)
        if p and p.get('source') == 'manual':
            return p['lon'], p['lat'], 'manual'
        st = lk.match_station(name)
        if st and st.get('lat') and st.get('lon'):
            return float(st['lon']), float(st['lat']), f'Amtrak {st["code"]}'
        cs = self.commuter(name)
        if cs:
            return float(cs['lon']), float(cs['lat']), f'{AGENCY_NAMES.get(cs["agency"], cs["agency"])} {cs["name"]}'
        y = self.yard(name)
        if y:
            return y
        fp = self._future_point(name)
        if fp:
            return fp
        if p:
            return p['lon'], p['lat'], p.get('source', 'OpenStreetMap')
        if not lookup:
            return None
        if name in self.failed:            # tried this session already: "Look up again" clears it
            return None
        hit = self._geocode(name)
        if hit:
            with self.lock:
                self.places[name] = hit
                lk.PLACE_SPOTS[name] = (hit['lat'], hit['lon'])
                self._write_json('places.json', self.places)
            return hit['lon'], hit['lat'], hit['source']
        return None

    def yard_key(self, name: str) -> Optional[str]:
        """'Acca Yard, Richmond, VA' -> 'ACCA|VA', the NARN yard the name means; None if it names none."""
        m = re.match(r'\s*(.+?)\s+yard\b', name or '', re.I)
        parts = [p.strip() for p in (name or '').split(',') if p.strip()]
        if not m or not parts or not re.fullmatch(r'[A-Z]{2}', parts[-1]):
            return None
        if not self.available():
            return None
        yards = self.load_net().yards
        key = m.group(1).upper()
        return next((k for k in (f'{key}|{parts[-1]}', f'{key} YARD|{parts[-1]}') if k in yards), None)

    def yard(self, name: str) -> Optional[Tuple[float, float, str]]:
        """'Acca Yard, Richmond, VA' -> the middle of the tracks NARN names ACCA, in Virginia."""
        k = self.yard_key(name)
        if k is None:
            return None
        y = self.load_net().yards[k]
        return y[0], y[1], f'NARN yard {k.split("|")[0].title()}'

    def commuter_index(self) -> 'CommuterIndex':
        ci = self.__dict__.get('_commuter')
        if ci is None:
            rows = lk._read_csv(os.path.join(self.dir, 'commuter_stations.csv'), COMMUTER_COLUMNS)
            ci = CommuterIndex([r for r in rows if r.get('lat') and r.get('lon')])
            self._commuter = ci
        return ci

    def commuter(self, name: str) -> Optional[Dict]:
        """The SEPTA / NJ Transit / LIRR / Metro-North / VRE / MARC station a name means, if any."""
        return self.commuter_index().match(name)

    def counts_as(self, name: str) -> str:
        """The city a saved place counts as ("counts_as" in places.json), e.g. The Barn -> 'Washington, DC'."""
        p = self.places.get((name or '').strip())
        return (p or {}).get('counts_as', '')

    def publish_aliases(self):
        """Tell logkit which saved places count as a whole city, so trips and layovers treat them as that city, and
        where every saved place is, for the time zone of one written without a state."""
        lk.set_place_spots(self.places)
        lk.PLACE_ALIASES.clear()
        for n, p in self.places.items():
            if p.get('counts_as'):
                lk.PLACE_ALIASES[n] = p['counts_as']

    def tie_at(self, lon: float, lat: float) -> str:
        """The line a saved place is tied to ("track" in places.json), found by its coordinates; '' if none."""
        for p in self.places.values():
            if p.get('track') and abs(p.get('lon', 0) - lon) < 1e-6 and abs(p.get('lat', 0) - lat) < 1e-6:
                return p['track']
        return ''

    def snap_point(self, net: 'RailNet', lon: float, lat: float, amtrak: bool = False):
        """Where a point joins the network: on its tied line if it has one (and it's within 2 miles), else snap()."""
        tie = self.tie_at(lon, lat)
        if tie:
            s_ = net.snap_line(lon, lat, tie)
            if s_ is not None:
                return s_
        return net.snap(lon, lat, amtrak)

    # ---- the Waypoints tab: everything a leg or a steering line can name
    def _together(self, pts, snaps: List, mark: Optional[str] = None, tiers: Tuple = (False,), within: float = 3.0) -> List:
        """The snaps of the places a route runs through, moved where need be so that track joins them all. The nearest track to a place can
        be cut off from the rest: Denver Union Station's is the airport line, which nothing joins, so no route to Denver was found
        (29 Dec 2026). Then each place takes its nearest track within `within` miles on a piece of the network that all of them have.
        Snaps already joined stay as they are. tiers: True = joined by track in service, False = by any."""
        if len(snaps) < 2 or any(s_ is None for s_ in snaps):
            return snaps
        net = self.load_net()
        for service in tiers:
            at = net.islands(service)
            if len({at[net.eu[s_[0]]] for s_ in snaps}) == 1:
                return snaps
            choices = []
            for (x, y), s_ in zip(pts, snaps):
                pools: Dict[int, Tuple[List[int], List[int]]] = {}
                for e in self._edges_by(x, y, within):
                    a = net.attrs[net.eat[e]]
                    if a[0] not in ('X', 'F') and not (mark and mark not in a[2] and not (len(a) > 3 and mark in a[3])):
                        pools.setdefault(at[net.eu[e]], ([], []))[0 if a[0] in ('M', 'O') else 1].append(e)
                got = {at[net.eu[s_[0]]]: s_}
                for k, (lines, yards) in pools.items():
                    for pool in (lines, yards):                     # lines before yard track
                        hit = net.snap_edges(x, y, pool) if pool and k not in got else None
                        if hit is not None and hit[3] <= within:
                            got[k] = hit
                choices.append(got)
            common = set.intersection(*(set(c) for c in choices))
            if common:
                k = min(common, key=lambda k: (sum(c[k][3] for c in choices), k))
                return [c[k] for c in choices]
        return snaps

    BESIDE = 0.15                  # tracks this many miles further off than the nearest are at the same place
    LEG_GAIN = 15.0                # a leg leaves the track nearest its ends for one beside it only to save more miles than this: legs once settled stay put
    BESIDE_JOINED = 2.0            # and count as the same track when they join within this many miles

    def _edges_by(self, lon: float, lat: float, within: float) -> List[int]:
        """_edges_in for a box `within` miles round a point, remembered: every railroad's route asks for the same few."""
        memo, k = self.load_net().__dict__.setdefault('_by', {}), (lon, lat, within)
        if k not in memo:
            if len(memo) > 400:
                memo.clear()
            dy, dx = within / 69.0, within / max(10.0, 69.0 * math.cos(math.radians(lat)))
            memo[k] = self._edges_in([(lon - dx, lat - dy), (lon + dx, lat + dy)])
        return memo[k]

    def _beside(self, lon: float, lat: float, snap, mark: Optional[str] = None) -> List:
        """The snap, and those on other tracks beside it that it doesn't join nearby. Sacramento's nearest track is the light rail, 38 miles by
        rail from the main line on the next platform; Homewood's is Metra's electric line (29 Dec 2026)."""
        net, reach = self.load_net(), snap[3] + self.BESIDE
        memo, key = net.__dict__.setdefault('_beside', {}), (lon, lat, snap[0], mark)
        if key not in memo:
            out, near = [snap], []
            for e in self._edges_by(lon, lat, reach):
                a = net.attrs[net.eat[e]]
                if a[0] in ('M', 'O') and e != snap[0] and not (mark and mark not in a[2] and not (len(a) > 3 and mark in a[3])):
                    hit = net.snap_edges(lon, lat, [e])
                    if hit is not None and hit[3] <= reach:
                        near.append(hit)
            near.sort(key=lambda h: (h[3], h[0]))
            while near and len(out) < 4:
                seen = net.around(out[-1], self.BESIDE_JOINED)
                near = [h for h in near if h[0] != out[-1][0] and net.eu[h[0]] not in seen and net.ev[h[0]] not in seen]
                if near:
                    out.append(near[0])
            memo[key] = out
        return memo[key]

    def _paths(self, pts, snaps: List, w: List[float], emul=None, ew=None, mark: Optional[str] = None,
               gain: float = 0.0) -> Optional[List]:
        """RailNet.path from each place to the next, [(miles, line, edges)...], by whichever of the tracks beside each place costs least
        over the whole way; None if they aren't joined. gain: leave the nearest tracks only to save more than this many miles."""
        net = self.load_net()

        def run(chosen):
            out = []
            for s_, t in zip(chosen, chosen[1:]):
                res = net.path(s_, t, w, emul, with_edges=True, ew=ew)
                if res is None:
                    return None
                out.append(res)
            return out
        cands = [[s_] if self.tie_at(x, y) else self._beside(x, y, s_, mark) for (x, y), s_ in zip(pts, snaps)]
        if any(len(c) > 1 for c in cands):
            off = lambda c: [s_[3] - c[0][3] for s_ in c]
            cost, froms = off(cands[0]), []                       # cost so far to each track of the place we are at, and by which one before
            for k in range(1, len(cands)):
                here, extra = cands[k], off(cands[k])
                if k == len(cands) - 1:                           # the last place: any of its tracks will do, so one search
                    got = net.best_pair(cands[k - 1], cost, here, extra, w, emul, ew)
                    if got is None:
                        return None
                    pick = [got[1]]
                    froms.append({got[1]: got[0]})
                else:
                    got = [net.best_pair(cands[k - 1], cost, [t], [x], w, emul, ew) for t, x in zip(here, extra)]
                    if not any(got):
                        return None
                    froms.append({j: g[0] for j, g in enumerate(got) if g})
                    cost = [g[2] if g else float('inf') for g in got]
            for f in reversed(froms):
                pick.append(f[pick[-1]])
            better = run([c[i] for c, i in zip(cands, reversed(pick))])
            plain = run(snaps) if gain else None
            return plain if plain and better and sum(r[0] for r in plain) - sum(r[0] for r in better) <= gain else better
        return run(snaps)

    def catalog(self) -> Dict[str, List[Dict]]:
        """Every waypoint Log Studio knows: Amtrak stations (with the track owner and line at each, and the trains
        that stop there), NARN's named yards, the other places you've used (places.json), and every NARN line /
        subdivision name. {'points': [...], 'lines': [...]}. Worked out once, then kept until Refresh."""
        c = self.__dict__.get('_catalog')
        if c is not None:
            return c
        fp = self._fp_catalog()
        c = self._cache_read('catalog', fp)
        if c is not None:
            self._catalog = c
            return c
        import csv
        with self.lock:
            net = self.load_net() if self.available() else None
            trains: Dict[str, set] = {}
            for t, seqs in self._train_stops().items():
                for code in {x for q in seqs for x in q}:
                    trains.setdefault(code, set()).add(t)
            stations = [r for r in lk._STATIONS if r.get('lat') and r.get('lon')]

            def tz_near(lon, lat):
                best = min(stations, key=lambda r: (float(r['lat']) - lat) ** 2
                           + ((float(r['lon']) - lon) * 0.7) ** 2, default=None)
                return best.get('tz', '') if best else ''

            def num(t):
                return (0, int(t), t) if t.isdigit() else (1, 0, t)

            pts: List[Dict] = []
            for r in lk._STATIONS:
                lon = float(r['lon']) if r.get('lon') else None
                lat = float(r['lat']) if r.get('lat') else None
                rr, rights, line, dist = '', '', '', None
                if net is not None and lon is not None:
                    hit = net.snap(lon, lat, amtrak=True)
                    if hit is not None:
                        a = net.attrs[net.eat[hit[0]]]
                        owners = list(a[3] if len(a) > 3 and a[3] else a[2])
                        dist = round(hit[3], 2)
                        if dist <= 1.5:                    # a station with no track near (a bus stop) gets none
                            rr = '/'.join(sorted(owners))
                            rights = '/'.join(sorted(set(a[2]) - set(owners)))
                            line = _title(a[4]) if len(a) > 4 and a[4] else ''
                tl = sorted(trains.get(r['code'], ()), key=num)
                pts.append({'id': 'S:' + r['code'], 'kind': 'Amtrak station', 'name': r.get('station', '') or r['code'],
                            'code': r['code'], 'city': r.get('city', ''), 'state': r.get('state', ''),
                            'type': r['code'], 'rr': rr, 'rights': rights, 'line': line, 'track_mi': dist,
                            'trains': len(tl) or None, 'train_list': tl, 'tz': r.get('tz', ''),
                            'lat': lat, 'lon': lon, 'source': 'stations.csv', 'wiki': r.get('wiki_url', ''),
                            'also': [n.strip() for n in r.get('log_names', '').split('|') if n.strip()]})
            shared: Dict[str, List[str]] = {}
            for c in self.commuter_index().rows:
                lon, lat = float(c['lon']), float(c['lat'])
                if c['amtrak']:
                    shared.setdefault(c['amtrak'], []).append(AGENCY_NAMES.get(c['agency'], c['agency']))
                rr, rights, line, dist = '', '', '', None
                if net is not None:
                    hit = net.snap(lon, lat)
                    if hit is not None:
                        a = net.attrs[net.eat[hit[0]]]
                        owners = list(a[3] if len(a) > 3 and a[3] else a[2])
                        dist = round(hit[3], 2)
                        if dist <= 1.5:
                            rr = '/'.join(sorted(owners))
                            rights = '/'.join(sorted(set(a[2]) - set(owners)))
                            line = _title(a[4]) if len(a) > 4 and a[4] else ''
                agency = AGENCY_NAMES.get(c['agency'], c['agency'])
                pts.append({'id': 'C:' + c['id'], 'kind': f'{agency} station', 'name': c['name'], 'code': '',
                            'city': c['city'], 'state': c['state'], 'type': c['type_this'], 'rr': rr,
                            'rights': rights, 'line': line, 'track_mi': dist, 'trains': None, 'train_list': [],
                            'tz': lk.station_tz(f'{c["city"]}, {c["state"]}') if c['state'] else '',
                            'lat': lat, 'lon': lon, 'source': f'{agency} timetable feed', 'wiki': '',
                            'also': [n.strip() for n in c.get('log_names', '').split('|') if n.strip()],
                            'lines': c['lines'], 'amtrak': c['amtrak']})
            for r in pts:
                if r['kind'] == 'Amtrak station' and r['code'] in shared:
                    r['shared'] = sorted(set(shared[r['code']]))
            near: Dict[Tuple[str, str], Dict] = {}
            try:
                with open(os.path.join(self.dir, 'yard_names.csv'), encoding='utf-8') as f:
                    for y in csv.DictReader(f):
                        near[(y['yard'].upper(), y['state'])] = y
            except OSError:
                pass
            if net is not None:
                for k, v in net.yards.items():
                    name, st = k.split('|')
                    y = near.get((_title(name).upper(), st), {})
                    base = name[:-5] if name.endswith(' YARD') else name
                    typed = y.get('type_this') or f'{_title(base)} Yard, {st}'
                    pts.append({'id': 'Y:' + k, 'kind': 'NARN yard', 'name': _title(name), 'code': '',
                                'city': y.get('near', ''), 'state': st, 'type': typed, 'rr': v[3] or '',
                                'rights': '', 'line': '', 'track_mi': None, 'trains': None, 'train_list': [],
                                'tz': tz_near(v[0], v[1]), 'lat': round(v[1], 5), 'lon': round(v[0], 5),
                                'source': f'NARN ({v[2]} track pieces)', 'wiki': '', 'also': []})
            for name, p in sorted(self.places.items()):
                manual = p.get('source') == 'manual'
                if not manual and (lk.match_station(name) or self.commuter(name) or self.yard_key(name)):
                    continue                           # just another name for a station or yard listed above
                parts = [x.strip() for x in name.split(',') if x.strip()]
                st = parts[-1] if len(parts) > 1 and re.fullmatch(r'[A-Z]{2}', parts[-1]) else ''
                pts.append({'id': 'P:' + name, 'kind': 'Saved place', 'name': name, 'code': '',
                            'city': ', '.join(parts[1:-1]) if st and len(parts) > 2 else '', 'state': st,
                            'type': name, 'rr': '', 'rights': '', 'line': '', 'track_mi': None, 'trains': None,
                            'train_list': [], 'tz': lk.station_tz(name) if st else '',
                            'lat': p.get('lat'), 'lon': p.get('lon'),
                            'source': ('your correction' if manual else p.get('source', 'OpenStreetMap'))
                            + (f'; tied to the {p["track"]} track' if p.get('track') else '')
                            + (f'; counts as {p["counts_as"]}' if p.get('counts_as') else ''),
                            'wiki': '', 'also': []})
            lines: List[Dict] = []
            try:
                with open(os.path.join(self.dir, 'line_names.csv'), encoding='utf-8') as f:
                    for i, r in enumerate(csv.DictReader(f)):
                        lines.append({'id': f'L{i}', 'line': r['line'], 'rr': r['railroads'],
                                      'rights': r['also_used_by'], 'miles': int(float(r['track_miles'] or 0)),
                                      'state': r['states_approx'], 'near': r['runs_near'],
                                      'type': f'line: {r["line"]}'})
            except OSError:
                pass
            if net is not None:
                for e, info in net.future_info.items():
                    if not info.get('name'):
                        continue
                    a = net.attrs[net.eat[e]]
                    owners = list(a[3] if len(a) > 3 and a[3] else a[2])
                    rights = sorted(set(a[2]) - set(owners))
                    lines.append({'id': f'LF{e}', 'line': info['name'], 'rr': '/'.join(owners),
                                  'rights': '/'.join(rights), 'miles': int(round(net.emi[e])),
                                  'state': '', 'near': info.get('note', '') or 'future trackage',
                                  'type': f'line: {info["name"]}'})
            order = {'Amtrak station': 0, 'NARN yard': 2, 'Saved place': 3}
            pts.sort(key=lambda r: (order.get(r['kind'], 1), r['kind'], r['name'].lower()))
            c = {'points': pts, 'lines': lines}
            self._catalog = c
            self._cache_write('catalog', fp, c)
            return c

    def _fp_catalog(self):
        root = os.path.dirname(self.dir)
        return self._fp_net() + [_files_fingerprint(
            [os.path.join(root, n) for n in ('stations.csv', 'amtrak_schedule.csv', 'links.csv')] +
            [os.path.join(self.dir, n) for n in ('commuter_stations.csv', 'yard_names.csv', 'line_names.csv',
                                                 'places.json', 'train_stops.json')])]

    def waypoint_usage(self) -> Dict[str, Dict]:
        """How the log uses each waypoint: catalog id ('S:NWK', 'Y:ACCA|VA', 'P:Hoboken, NJ', or a line's id) ->
        {'legs': leg ids starting or ending there, 'steer': leg ids whose hidden steering names it,
        'last': the latest such leg's date, YYYY-MM-DD}."""
        out: Dict[str, Dict] = {}

        def note(key, which, leg):
            u = out.setdefault(key, {'legs': [], 'steer': [], 'last': ''})
            if leg.leg_id not in u[which]:
                u[which].append(leg.leg_id)
            try:
                day = lk.parse_date(leg.date).strftime('%Y-%m-%d')
            except Exception:
                day = ''
            u['last'] = max(u['last'], day)

        def key_of(text):
            t = (text or '').strip()
            if not t or re.fullmatch(r'-?\d+(?:\.\d+)?\s*[, ]\s*-?\d+(?:\.\d+)?', t):
                return None
            p = self.places.get(t)
            if p and p.get('source') == 'manual':
                return 'P:' + t
            if re.fullmatch(r'[A-Z]{3}|[a-z]{3}', t):
                return 'S:' + t.upper()
            st = lk.match_station(t)
            if st:
                return 'S:' + st['code']
            cs = self.commuter(t)
            if cs:
                return 'C:' + cs['id']
            yk = self.yard_key(t)
            return 'Y:' + yk if yk else 'P:' + t

        lines = self.catalog()['lines']
        line_tok = [(r['id'], _line_tokens(r['line'])) for r in lines]
        for leg in self.log.legs:
            for which in ('o', 'd'):
                place = leg.o if which == 'o' else leg.d
                p = self.places.get(place.name)
                st = None if (p and p.get('source') == 'manual') else self.log.station_for(leg, which)
                note('S:' + st['code'] if st else key_of(place.name) or 'P:' + place.name, 'legs', leg)
            for it in parse_steer(getattr(leg, 'map_via', '')):
                if it['kind'] in ('point', 'start', 'end'):
                    k = key_of(it['text'])
                    if k:
                        note(k, 'steer', leg)
                elif it['kind'] == 'line':
                    want = _line_tokens(it['text'])
                    for lid, tok in line_tok:
                        if want and want <= tok:
                            note(lid, 'steer', leg)
        return out

    def set_place(self, name: str, lon: float, lat: float):
        with self.lock:
            keep = {k: v for k, v in self.places.get(name, {}).items() if k in ('track', 'counts_as')}
            self.places[name] = {'lon': round(lon, 6), 'lat': round(lat, 6), 'source': 'manual', **keep}
            lk.PLACE_SPOTS[name] = (round(lat, 6), round(lon, 6))
            self._write_json('places.json', self.places)
            self.failed.pop(name, None)
            self.version += 1

    def forget_place(self, name: str):
        """Drop a saved lookup or correction so the place is looked up again."""
        with self.lock:
            self.places.pop(name, None)
            lk.PLACE_SPOTS.pop(name, None)
            self._write_json('places.json', self.places)
            self.failed.pop(name, None)
            self.version += 1

    def _geocode(self, name: str) -> Optional[Dict]:
        def ask(q):
            wait = 1.1 - (time.time() - self._last_geocode)
            if wait > 0:
                time.sleep(wait)
            self._last_geocode = time.time()
            url = 'https://nominatim.openstreetmap.org/search?' + urllib.parse.urlencode(
                {'q': q, 'format': 'json', 'limit': 1, 'countrycodes': 'us,ca,mx'})
            req = urllib.request.Request(url, headers={'User-Agent': 'LogStudio/1.0 (personal trip log maps)'})
            with urllib.request.urlopen(req, timeout=10) as r:
                res = json.loads(r.read().decode('utf-8'))
            return (float(res[0]['lon']), float(res[0]['lat'])) if res else None

        try:
            hit = ask(name)
            if hit:
                return {'lon': hit[0], 'lat': hit[1], 'source': 'OpenStreetMap'}
            parts = [p.strip() for p in name.split(',') if p.strip()]
            if len(parts) > 2:                         # 'Portlock Yard, Norfolk, VA' -> the town
                hit = ask(', '.join(parts[-2:]))
                if hit:
                    return {'lon': hit[0], 'lat': hit[1], 'source': 'OpenStreetMap (town)'}
            self.failed[name] = 'not found on OpenStreetMap'
        except Exception as e:  # offline, blocked, rate-limited
            self.failed[name] = f'lookup failed ({type(e).__name__})'
        return None

    def points_of(self, leg: 'lk.Leg') -> List[str]:
        return [leg.o.name] + [w.name for w in leg.waypoints] + [leg.d.name]

    def _train_stops(self) -> Dict[str, List[List[str]]]:
        """Train number -> its stopping patterns (station codes in order), from Amtrak's timetable feed."""
        if getattr(self, '_stops', None) is None:
            self._stops = self._read_json('train_stops.json')
        return self._stops

    def schedule_stops(self, leg: 'lk.Leg') -> List[Tuple[str, float, float]]:
        """For a scheduled Amtrak leg without waypoints of its own: the train's stops in between,
        so the map follows the train's real route (the Cardinal, not the Capitol Limited)."""
        if leg.waypoints:
            return []
        by_code = {r['code']: r for r in lk._STATIONS}
        out = []
        for c in self.stops_between(leg):
            r = by_code.get(c)
            if r and r.get('lat') and r.get('lon'):
                out.append((c, float(r['lon']), float(r['lat'])))
        return out

    def stops_between(self, leg: 'lk.Leg') -> List[str]:
        """Station codes the leg's Amtrak train calls at between its origin and destination (from the timetable)."""
        if not leg.train_numbers or self.log.operator_of(leg) != 'Amtrak':
            return []
        o, d = self.log.station_for(leg, 'o'), self.log.station_for(leg, 'd')
        if not o or not d:
            return []
        by_code = {r['code']: r for r in lk._STATIONS}
        best: List[str] = []
        found = False
        for t in leg.train_numbers:
            for seq in self._train_stops().get(t, []):
                if o['code'] in seq and d['code'] in seq:
                    i, j = seq.index(o['code']), seq.index(d['code'])
                    if i < j and (not found or j - i - 1 > len(best)):
                        best, found = seq[i + 1:j], True
            if found:
                break
        return best

    # ---- Waypoint studio helpers
    def _timetable(self) -> Dict[Tuple[str, str], Dict[str, List[Tuple[int, int]]]]:
        """(train, code) -> {'arr': [(day, minutes)…], 'dep': […]} from amtrak_schedule.csv, sorted."""
        if getattr(self, '_tt', None) is None:
            import csv
            tt: Dict[Tuple[str, str], Dict[str, List[Tuple[int, int]]]] = {}
            path = self.log.path('amtrak_schedule.csv')
            if os.path.exists(path):
                with open(path, newline='', encoding='utf-8') as f:
                    for r in csv.DictReader(f):
                        t = r['local_time']
                        tt.setdefault((r['train'], r['code']), {'arr': [], 'dep': []}).setdefault(r['event'], []) \
                            .append((int(r['day'] or 1), int(t[:2]) * 60 + int(t[2:])))
            for v in tt.values():
                for k in v:
                    v[k].sort()
            self._tt = tt
        return self._tt

    def schedule_profile(self, leg: 'lk.Leg') -> Optional[Dict]:
        """The leg's train in the timetable, origin to destination: {'train', 'late' (minutes the leg's train left
        the origin after the timetable; None if unknown), 'stops': [(code, name, arr, dep)]}, arr/dep in minutes
        after the timetabled departure from the origin. Where the timetable has more than one version, the one
        nearest the leg's own departure is used throughout."""
        codes = self.stops_between(leg)
        o, d = self.log.station_for(leg, 'o'), self.log.station_for(leg, 'd')
        if not codes or not o or not d:
            return None
        tt = self._timetable()
        train = next((t for t in leg.train_numbers if (t, o['code']) in tt), leg.train_numbers[0])
        actual_t = leg.o.hold or leg.o.time
        idx, late = 0, None
        deps = tt.get((train, o['code']), {}).get('dep', [])
        if deps and actual_t:
            actual = actual_t[0] * 60 + actual_t[1]

            def diff(m):
                return (actual - m + 720) % 1440 - 720
            idx = min(range(len(deps)), key=lambda k: abs(diff(deps[k][1])))
            late = diff(deps[idx][1])

        def pick(code, ev):
            v = tt.get((train, code), {})
            lst = v.get(ev) or v.get('dep' if ev == 'arr' else 'arr')
            if not lst:
                return None
            day, m = lst[min(idx, len(lst) - 1)]
            return day * 1440 + m

        by_code = {r['code']: r for r in lk._STATIONS}

        def name(c):
            r = by_code.get(c, {})
            return lk.station_label(r) if r.get('city') and r.get('state') else c

        start = pick(o['code'], 'dep')
        if start is None:
            return None
        base = lk.parse_date(leg.date)
        noon = lk.datetime(base.year, base.month, base.day, 12, 0)

        def utc_off(c):                         # minutes the station's clock is ahead of UTC on the leg's date
            tz = by_code.get(c, {}).get('tz') or lk.station_tz(name(c))
            return int(noon.replace(tzinfo=lk._tzinfo(tz)).utcoffset().total_seconds() // 60)
        o_off = utc_off(o['code'])
        # each stop: (code, name, arr, dep, zone) with arr/dep in the stop's own clock minutes after the timetabled
        # departure, and zone = minutes to add to turn them into time elapsed since that departure
        stops = [(o['code'], name(o['code']), 0, 0, 0)]
        last = 0
        for c in codes:
            a, dp = pick(c, 'arr'), pick(c, 'dep')
            if a is None:
                continue
            z = o_off - utc_off(c)
            a -= start
            dp = a if dp is None else dp - start
            while a + z < last:                # a timetable that doesn't count days: keep it moving forward
                a, dp = a + 1440, dp + 1440
            dp = max(dp, a)
            stops.append((c, name(c), a, dp, z))
            last = dp + z
        end = pick(d['code'], 'arr')
        z = o_off - utc_off(d['code'])
        end = last - z if end is None else end - start
        while end + z < last:
            end += 1440
        stops.append((d['code'], name(d['code']), end, end, z))
        return {'train': train, 'late': late, 'stops': stops, 'start': start}

    def timetable_entries(self, leg: 'lk.Leg', shift: bool = False) -> Dict:
        """The leg's Amtrak timetable stops between origin and destination, as Waypoint studio entries
        [(name, (h, m) arrive, (h, m) leave or None)]; shift=True moves every time by how late (or early) the
        train left the origin."""
        prof = self.schedule_profile(leg)
        if not prof or len(prof['stops']) < 3:
            return {'entries': [], 'lateness': None, 'train': '', 'note': 'no timetable stops for this leg'}
        late = prof['late']
        out = []
        for c, name, a, d, _ in prof['stops'][1:-1]:
            a, d = prof['start'] + a, prof['start'] + d
            if shift and late:
                a, d = a + late, d + late
            a, d = a % 1440, d % 1440
            out.append((name, divmod(a, 60), divmod(d, 60) if d != a else None))
        train = prof['train']
        note = f'No. {train} timetable' + ('' if late is None else
                                           f' · left {lk.fmt_duration(abs(late))} {"late" if late > 0 else "early"}'
                                           if late else ' · left on time')
        return {'entries': out, 'lateness': late, 'train': train, 'note': note}

    def suggest_times(self, leg: 'lk.Leg', rows: List[Dict], method: str = 'auto') -> Dict:
        """Suggested times for the Waypoint studio's untimed points (no arrive and no leave typed).
        rows: [{'name', 'arr', 'dep'}] (HHMM text) in route order. The leg's departure and arrival and every time
        you typed are fixed; the time between two fixed points is shared among the untimed points between them:
          'timetable' (Amtrak legs): by the train's scheduled running time, with its scheduled dwell at stops,
                      stretched or squeezed to fit the real times;
          'distance': by miles along the map route, at a steady speed.
        A dwell typed for an untimed point is used as its stop (instead of the timetable's, or none).
        'auto' uses the timetable when there is one. Returns {'method', 'times': {row index: ('HHMM', 'HHMM' or '')},
        'note', 'missing': [names that couldn't be placed]}."""
        out = {'method': None, 'times': {}, 'note': '', 'missing': []}
        if leg.dep is None or leg.arr is None:
            out['note'] = 'the leg needs both its times first'
            return out

        use = [i for i, r in enumerate(rows) if (r.get('name') or '').strip()]
        if not use:
            return out
        ent = [lk.studio_entry(rows[i]['name'], rows[i].get('arr', ''), rows[i].get('dep', ''), rows[i].get('dwell', ''))
               for i in use]
        typed_dwell = [None] + [e[3] for e in ent] + [None]          # by timeline row
        pts = self.log.infer_timing(leg, [e[:3] for e in ent])
        tl = self.log.timeline(leg, pts)['rows']             # origin, points (one per `use`), destination
        along = self.along_route(leg, [rows[i]['name'] for i in use])
        miles = None
        if along:
            miles = [0.0] + list(along['cum']) + [along['total']]
        prof = self.schedule_profile(leg) if method in ('auto', 'timetable') else None
        speed = (self.speed_profile(leg) if (method == 'speed' or (method in ('auto', 'timetable') and not prof))
                 and miles is not None else None)
        n = len(tl)
        coord: List[Optional[float]] = [None] * n
        dwell = [0.0] * n
        if prof:
            out['method'] = 'timetable'
            stops = prof['stops']

            def code_of(nm):
                nm = nm.strip()
                if re.fullmatch(r'-?\d+(\.\d+)?\s*[, ]\s*-?\d+(\.\d+)?', nm):
                    return None                          # a spot given as coordinates is never a station
                if re.fullmatch(r'[A-Z]{3}', nm):
                    return nm
                st = lk.match_station(nm)
                return st['code'] if st else None
            row_code = [None] + [code_of(tl[k]['name']) for k in range(1, n - 1)] + [None]
            listed = set(c for c in row_code if c)
            # scheduled time elapsed since departure (across time zones); the dwell at stops you've listed is
            # taken out (it's added back as their own dwell); stops you haven't listed keep theirs as time passing
            run, gone = [], 0.0
            for (c, _, a, d, z) in stops:
                run.append(a + z - gone)
                if c in listed:
                    gone += d - a
            code_run = {}
            for k, (c, _, a, d, _) in enumerate(stops):
                code_run.setdefault(c, (run[k], d - a))
            # where the timetable stops fall in miles, to place points that aren't stops
            knots = [(0.0, 0.0)]
            if along:
                sa = self.along_route(leg, [st[1] for st in stops[1:-1]])
                if sa:
                    for k, m_ in enumerate(sa['cum']):
                        if m_ is not None and m_ >= knots[-1][0]:
                            knots.append((m_, run[k + 1]))
                knots.append((along['total'], run[-1]))
            for k in range(n):
                if k == 0:
                    coord[k] = 0.0
                    continue
                if k == n - 1:
                    coord[k] = run[-1]
                    continue
                if row_code[k] in code_run:
                    coord[k], dwell[k] = code_run[row_code[k]]
                elif miles is not None and miles[k] is not None and len(knots) > 1:
                    m_ = miles[k]
                    for (m0, r0), (m1, r1) in zip(knots, knots[1:]):
                        if m0 <= m_ <= m1:
                            coord[k] = r0 + (r1 - r0) * ((m_ - m0) / (m1 - m0) if m1 > m0 else 0)
                            break
            out['note'] = (f'No. {prof["train"]} timetable: its running time between the times you know, '
                           f'stretched or squeezed to fit, with its scheduled stops')
        elif speed:
            out['method'] = 'speed'

            def at(m_):
                if m_ is None:
                    return None
                for (m0, t0_), (m1, t1_) in zip(speed, speed[1:]):
                    if m_ <= m1:
                        return t0_ + (t1_ - t0_) * ((m_ - m0) / (m1 - m0) if m1 > m0 else 0)
                return speed[-1][1]
            coord = [at(m_) for m_ in miles]
            coord[0], coord[-1] = 0.0, speed[-1][1]
            out['note'] = ('shared out by time at line speed along the map route (track speeds from the FRA crossing '
                           'inventory), between the times you know')
        elif miles is not None:
            out['method'] = 'distance'
            coord = list(miles)
            out['note'] = 'shared out by miles along the map route between the times you know (steady speed, no stops)'
        else:
            out['note'] = 'no map route for this leg yet, so nothing to measure by'
            return out
        for k in range(1, n - 1):                            # your dwell wins over the timetable's
            if typed_dwell[k] is not None and tl[k]['arr'] is None:
                dwell[k] = float(typed_dwell[k])
        timed = [k for k in range(n) if k in (0, n - 1) or tl[k]['arr'] is not None]
        anchors = [k for k in timed if coord[k] is not None]
        for k in range(1, n - 1):
            if tl[k]['arr'] is None and coord[k] is None:
                out['missing'].append(tl[k]['name'])
        for a_, b_ in zip(anchors, anchors[1:]):
            between = [k for k in range(a_ + 1, b_) if tl[k]['arr'] is None and coord[k] is not None]
            if not between:
                continue
            t0 = tl[a_]['dep'] if a_ > 0 else leg.dep
            t1 = tl[b_]['arr'] if b_ < n - 1 else leg.arr
            avail = (t1 - t0).total_seconds() / 60
            span = coord[b_] - coord[a_]
            if avail <= 0 or span <= 0:
                continue
            dw = [dwell[k] for k in between]
            if sum(dw) > 0.5 * avail:                        # never let stops eat more than half the time
                dw = [x * 0.5 * avail / sum(dw) for x in dw]
            moving = avail - sum(dw)
            spent, prev = 0.0, t0
            for k, w in zip(between, dw):
                frac = min(1.0, max(0.0, (coord[k] - coord[a_]) / span))
                arr = t0 + lk.timedelta(minutes=round(moving * frac + spent))
                arr = max(arr, prev)
                dep = arr + lk.timedelta(minutes=round(w))
                spent += w
                prev = dep
                tz = lk._tzinfo(lk.station_tz(tl[k]['name']))
                a_txt = arr.astimezone(tz).strftime('%H%M')
                d_txt = dep.astimezone(tz).strftime('%H%M')
                out['times'][use[k - 1]] = (a_txt, d_txt if d_txt != a_txt else '')
        return out

    def along_route(self, leg: 'lk.Leg', names: List[str]) -> Optional[Dict]:
        """Where each named point falls along the leg's map route: {'cum': [miles from the origin or None], 'total'}.
        Points are matched in order (a loop can't send one backwards); one more than 15 mi off the route is None."""
        r = self.route(leg, lookup=False)
        if not r or not r.get('routed') or len(r.get('line', [])) < 2:
            return None
        line = r['line']
        cum = [0.0]
        for i in range(1, len(line)):
            cum.append(cum[-1] + _hav(line[i - 1][0], line[i - 1][1], line[i][0], line[i][1]))
        out: List[Optional[float]] = []
        lo = 0
        for n in names:
            c = self.steer_point(n, lookup=False)
            if not c:
                out.append(None)
                continue
            best = None
            for i in range(lo, len(line)):
                d = _hav(c[0], c[1], line[i][0], line[i][1])
                if best is None or d < best[0]:
                    best = (d, i)
            if best is None or best[0] > 15:
                out.append(None)
                continue
            lo = best[1]
            out.append(cum[lo])
        return {'cum': out, 'total': cum[-1]}

    # ---- day and night along a leg (the "Day / night" map)
    def _pace(self, leg: 'lk.Leg', total: float) -> Tuple[str, List[Tuple[float, float, float]]]:
        """How the leg's running time falls along its route, before any known times: (how, [(miles, minutes when it gets
        there, minutes when it leaves)]). By its Amtrak timetable (with the stops), else line speeds, else steady."""
        prof = self.schedule_profile(leg)
        if prof and len(prof['stops']) > 2:
            st = prof['stops']
            at = self.along_route(leg, [x[1] for x in st[1:-1]])
            if at:
                out = [(0.0, 0.0, 0.0)]
                for (_, _, a, d, z), m in zip(st[1:-1], at['cum']):
                    if m is not None and out[-1][0] < m < total and a + z >= out[-1][2]:
                        out.append((m, float(a + z), float(max(a, d) + z)))
                end = float(st[-1][2] + st[-1][4])
                if len(out) > 1 and end > out[-1][2]:
                    return 'timetable', out + [(total, end, end)]
        sp = self.speed_profile(leg)
        if sp and sp[-1][0] > 0 and sp[-1][1] > 0:
            k = total / sp[-1][0]                      # its miles, on the drawn line's own scale
            return 'line speed', [(m * k, t, t) for m, t in sp]
        return 'steady speed', [(0.0, 0.0, 0.0), (total, total, total)]

    @staticmethod
    def train_span(leg: 'lk.Leg') -> Tuple:
        """When the train itself left and arrived: its own {times} where the leg has them (the car boarded or left at
        another time, standing still), else the leg's."""
        dep, arr = leg.dep, leg.arr
        if dep is None or arr is None or not (leg.o.hold or leg.d.hold):
            return dep, arr
        a, b = lk.leg_times(leg, use_hold_origin=True, use_hold_dest=True)
        while b is not None and a is not None and b <= a and b + timedelta(days=1) <= arr:
            b += timedelta(days=1)                      # "{0324}" written without its "+1"
        return (a, b) if a is not None and b is not None and dep <= a < b <= arr else (dep, arr)

    def clock_along(self, leg: 'lk.Leg') -> Optional[Dict]:
        """When the leg passed each part of its route: {'line', 'cum' (miles at each point), 'knots' [(miles, arrived,
        left)], 'how', 'known' (how many times between the ends are from the log)}. The train's departure, arrival and
        every time in the Waypoint studio or in Via are kept; between two of them the time is shared out by _pace."""
        r = self.route(leg, lookup=False)
        line = (r or {}).get('line') or []
        t_dep, t_arr = self.train_span(leg)
        if len(line) < 2 or t_dep is None or t_arr is None or t_arr <= t_dep:
            return None
        cum = [0.0]
        for a, b in zip(line, line[1:]):
            cum.append(cum[-1] + _hav(a[0], a[1], b[0], b[1]))
        total = cum[-1]
        fixed = [(0.0, t_dep, t_dep)]
        if r.get('routed') and total > 0:
            pts = [(p.name, self.log.timing_time(leg, p.name, p.arr),
                    self.log.timing_time(leg, p.name, p.dep or p.arr)) for p in leg.timing_points if p.arr]
            if not pts:
                pts = [(w.name, t, t) for w, t in ((w, self.log.timing_time(leg, w.name, w.time))
                                                   for w in leg.waypoints if w.time)]
            at = self.along_route(leg, [p[0] for p in pts]) if pts else None
            for (_, a, d), m in zip(pts, at['cum'] if at else []):
                if m is not None and fixed[-1][0] < m < total and fixed[-1][2] <= a <= d <= t_arr:
                    fixed.append((m, a, d))
        known = len(fixed) - 1
        fixed.append((total, t_arr, t_arr))
        how, pace = self._pace(leg, total) if r.get('routed') and total > 0 else \
            ('steady speed', [(0.0, 0.0, 0.0), (total, total, total)])

        def pace_at(m, leaving):
            for (m0, _, d0), (m1, a1, d1) in zip(pace, pace[1:]):
                if m < m1 or (m == m1 and not leaving):
                    return d0 + (a1 - d0) * ((m - m0) / (m1 - m0) if m1 > m0 else 1.0)
                if m == m1:
                    return d1
            return pace[-1][2]
        knots = [fixed[0]]
        for (m0, _, t0), (m1, t1, t1b) in zip(fixed, fixed[1:]):
            s0, s1 = pace_at(m0, True), pace_at(m1, False)
            if s1 > s0:
                for m, a, d in pace:
                    if m0 < m < m1:
                        knots.append((m, t0 + (t1 - t0) * min(1.0, max(0.0, (a - s0) / (s1 - s0))),
                                      t0 + (t1 - t0) * min(1.0, max(0.0, (d - s0) / (s1 - s0)))))
            knots.append((m1, t1, t1b))
        return {'line': line, 'cum': cum, 'knots': knots, 'how': how, 'known': known}

    def tz_at(self, lon: float, lat: float):
        """The time zone (a tzinfo) at a point: the nearest Amtrak station's, looked up once per tenth of a degree."""
        cache = self.__dict__.setdefault('_tz_cache', {})
        key = (round(lon, 1), round(lat, 1))
        if key not in cache:
            pts = self.__dict__.get('_tz_points')
            if pts is None:
                pts = self._tz_points = [(float(r['lon']), float(r['lat']), r['tz']) for r in lk._STATIONS
                                         if r.get('lat') and r.get('lon') and r.get('tz')]
            best = min(pts, key=lambda p: (p[1] - key[1]) ** 2 + ((p[0] - key[0]) * 0.76) ** 2, default=None)
            cache[key] = lk._tzinfo(best[2] if best else lk.DEFAULT_TZ)
        return cache[key]

    def sun_pieces(self, leg: 'lk.Leg', mode: str = 'sun') -> Dict:
        """The leg's route cut by day and night ('sun') or by the part of the day ('parts', SUN_MODES): {'pieces':
        [(part | '', [(lon, lat)...], miles)], 'share': {part: 0-1}, 'how', 'known'}. A piece ends where the train was
        when the month's day began or ended there (DAYLIGHT), or its clock there passed 1000, 1300, 1700 or 2200."""
        r = self.route(leg, lookup=False)
        line = (r or {}).get('line') or []
        sig = ((r or {}).get('sig'), leg.origin, leg.dest, leg.date, leg.timing, leg.via, leg.service, bool(self.speeds()))
        cache = self.__dict__.setdefault('_sun_cache', {})
        ck = (leg.leg_id, mode)
        if cache.get(ck, (None,))[0] == sig:
            return cache[ck][1]
        c = self.clock_along(leg)
        if c is None:
            out = {'pieces': [('', line, (r or {}).get('miles') or 0.0)] if line else [], 'share': {}, 'how': '', 'known': 0}
            cache[ck] = (sig, out)
            return out
        cum, knots = c['cum'], c['knots']
        pieces: List[Tuple[str, List, float]] = []
        k = 0
        if mode == 'parts':
            kind_at = lambda t, p: day_part(t, p[0], self.tz_at(p[0], p[1]))
        else:
            kind_at = lambda t, p: 'day' if daylight(t, p[0]) > 0 else 'night'

        def when(m, leaving):                    # knots are walked once, as the route is
            nonlocal k
            while k < len(knots) - 2 and (m > knots[k + 1][0] or (leaving and m == knots[k + 1][0])):
                k += 1
            (m0, _, t0), (m1, t1, _) = knots[k], knots[k + 1]
            return t0 + (t1 - t0) * (min(1.0, max(0.0, (m - m0) / (m1 - m0))) if m1 > m0 else 1.0)

        def add(kind, a, b, mi):
            if pieces and pieces[-1][0] == kind:
                pieces[-1] = (kind, pieces[-1][1] + [b], pieces[-1][2] + mi)
            else:
                pieces.append((kind, [a, b], mi))

        def cut(a, b, t0, t1, mi):               # one straight bit of the route, looked at every 10 minutes or closer
            at = lambda f: (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f) if 0.0 < f < 1.0 else (b if f else a)
            of = lambda f: kind_at(t0 + (t1 - t0) * f, at(f))
            n = max(1, int(-(-(t1 - t0).total_seconds() // 600)))
            start, kind = 0.0, of(0.0)
            for i in range(1, n + 1):
                lo, hi = (i - 1) / n, i / n
                while of(hi) != kind:            # the part changes in here: halve down to where
                    x, y = max(lo, start), hi
                    for _ in range(24):
                        z = (x + y) / 2
                        x, y = (z, y) if of(z) == kind else (x, z)
                    if y > start:
                        add(kind, at(start), at(y), mi * (y - start))
                    start, kind = y, of(y)
                    if y >= hi:
                        break
            if start < 1.0 or not mi:
                add(kind, at(start), b, mi * (1.0 - start))
        if cum[-1] <= 0:
            add(kind_at(knots[0][2] + (knots[-1][1] - knots[0][2]) / 2, line[0]), tuple(line[0]), tuple(line[-1]), 0.0)
        else:
            for i in range(len(line) - 1):
                t0 = when(cum[i], True)
                cut(tuple(line[i]), tuple(line[i + 1]), t0, max(t0, when(cum[i + 1], False)), cum[i + 1] - cum[i])
        tot = sum(p[2] for p in pieces)
        share = {k_: 0.0 for k_ in SUN_MODES[mode]}
        for kind, _, mi in pieces:
            share[kind] += mi / tot if tot else 1.0 / len(pieces)
        out = {'pieces': pieces, 'share': share, 'how': c['how'], 'known': c['known']}
        cache[ck] = (sig, out)
        return out

    def sun_help(self, legs=None, mode: str = 'sun') -> str:
        """What a "Day / night" map shows, with the cutoffs of the months the legs ran in."""
        months = sorted({lk.parse_date(l.date).month for l in (self.log.legs if legs is None else legs)})
        cut = ('from your Waypoint studio and Via times, then the Amtrak timetable, then line speeds. Day is '
               + daylight_text(months) + ', in the middle of a time zone; 4 minutes later for each degree further west.')
        if mode == 'parts':
            return ('Day: morning to 1000, midday to 1300, afternoon to 1700, then evening. Night: late evening before '
                    '2200, then night. By the clock where the train was. '
                    + ('In November to January the day ends around 1700 or sooner, so there is little or no evening. '
                       if set(months) & {11, 12, 1} else '')
                    + 'Track run in several parts of the day: the earliest is the line, the next one the wide band under '
                      'it. A leg is cut where the train was when the part changed, ' + cut)
        return ('Orange: run by day. Purple: run by night. A purple band with orange on it: track run both ways. '
                'A leg that spans both is cut where the train was at sunrise or sunset, ' + cut)

    # ---- routes
    def operator_table(self) -> Dict[str, List[str]]:
        table = dict(OPERATOR_MARKS)
        table.update(self.log.config.get('map_operator_marks', {}))
        return table

    def marks_for(self, leg) -> Optional[set]:
        m = self.operator_table().get(self.log.operator_of(leg))
        return set(m) if m else None

    def railroad(self, text: str) -> Optional[set]:
        """'CN', 'Norfolk Southern', 'NS & CSX' -> reporting marks; None if any part is unknown."""
        known = self.load_net().marks if self.available() else set()
        names = {k.lower(): v for k, v in self.operator_table().items()}
        out = set()
        for part in re.split(r'\s*(?:,|&|/|\band\b)\s*', text.strip()):
            if not part:
                continue
            if part.upper() in known:
                out.add(part.upper())
            elif part.lower() in names:
                out.update(names[part.lower()])
            elif part.upper() == 'CSX':
                out.add('CSXT')
            else:
                return None
        return out or None

    # ---- fallen flags as something to prefer (owner, 29 Dec 2026: "a fallen flag option in navigator (e.g. prefer MILW)")
    FLAG_OFF = 3.0                 # what track that wasn't the flag's costs, for 'prefer MILW' and the Navigator's flag routes

    def flag_codes(self, text: str) -> Optional[set]:
        """'MILW', 'Milwaukee Road', 'flag UP', 'GN and NP' -> fallen flag codes; None if any part is unknown."""
        self._load_joint()
        t = re.sub(r'(?i)^(?:fallen\s+)?flag(?:\s*:\s*|\s+)', '', (text or '').strip())
        known: Dict[str, str] = {}
        for c, n in FLAG_NAMES.items():
            if c != FLAG_POST1950:
                for k in (n, re.sub(r'\s*\(.*?\)', '', n), c):          # 'Burlington (CB&Q)', 'Burlington', 'CB&Q'
                    known[k.strip().lower()] = c
        one = lambda x: known.get(re.sub(r'(?i)^the\s+', '', x.strip()).lower())
        if one(t):
            return {one(t)}
        got = [one(x) for x in re.split(r'\s*(?:,|/|\s&\s|\band\b)\s*', t) if x.strip()]
        return set(got) if got and all(got) else None

    def prefer_of(self, text: str) -> Tuple[Optional[set], Optional[set]]:
        """What 'prefer X' means: (reporting marks, None) or (None, fallen flags). Today's railroads come first; 'flag X' is always the flag."""
        if re.match(r'(?i)^(?:fallen\s+)?flag(?:\s*:|\s)', text.strip()):
            return None, self.flag_codes(text)
        rr = self.railroad(text)
        return (rr, None) if rr else (None, self.flag_codes(text))

    @staticmethod
    def flag_title(code: str) -> str:
        """'Milwaukee Road (MILW)', 'Burlington (CB&Q)'."""
        n = FLAG_NAMES.get(code, code)
        return n if code in n else f'{n} ({code})'

    def flag_steer(self, code: str) -> str:
        """The steering line that prefers a flag: 'prefer MILW', or 'prefer flag UP' where today's railroad has the mark."""
        return f'prefer {code}' if not self.railroad(code) else f'prefer flag {code}'

    def flag_track(self, codes: Iterable[str]) -> Tuple[bytearray, List[float], int]:
        """(1 for each edge that was these flags', what each edge costs for the router, a fingerprint). A joint company's track
        (joint_companies.csv) is each owner's."""
        fl = self.edge_flags()
        memo = self.__dict__.setdefault('_flag_track', {})
        key = tuple(sorted(codes))
        if key not in memo or memo[key][0] is not fl:
            want = {i for i, c in enumerate(self._flag_codes) if c and (c in key or set(key) & set(self.joint_owners(c)))}
            on = bytearray(1 if f in want else 0 for f in fl)
            memo[key] = (fl, on, [1.0 if x else self.FLAG_OFF for x in on], zlib.crc32(bytes(on)))
        return memo[key][1:]

    def flag_options(self) -> List[Tuple[str, str]]:
        """The Navigator's list of flags: ('flag:MILW', 'Milwaukee Road (MILW) · 680 mi known'), those with track in the table."""
        fl = self.edge_flags()
        if fl is None:
            return []
        net, mi = self.load_net(), {}
        for e in range(len(fl)):
            if fl[e]:
                mi[fl[e]] = mi.get(fl[e], 0.0) + net.emi[e]
        rows = [(self._flag_codes[i], m) for i, m in mi.items() if self._flag_codes[i] != FLAG_POST1950 and m >= 1]
        return [(f'flag:{c}', f'{self.flag_title(c)} · {m:,.0f} mi known')
                for c, m in sorted(rows, key=lambda r: FLAG_NAMES.get(r[0], r[0]).lower())]

    def steer_point(self, text: str, lookup: bool):
        """A hidden waypoint -> (lon, lat, source); None when not found (yet)."""
        text = lk.unmask(text)
        m = re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*', text)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
            if lon > 0 > lat:
                lat, lon = lon, lat
            return lon, lat, 'coordinates'
        code = text.strip()
        if re.fullmatch(r'[A-Z]{3}|[a-z]{3}', code):                  # an Amtrak code: NWK or nwk
            for r in lk._STATIONS:
                if r['code'] == code.upper() and r.get('lat'):
                    return float(r['lon']), float(r['lat']), f'Amtrak {r["code"]}'
        fp = self._future_point(text)
        if fp:
            return fp
        return self.place(text, lookup=lookup)

    def plan(self, leg: 'lk.Leg', lookup: bool) -> Optional[Dict]:
        """Everything the router needs for a leg: the points in order (visible, hidden and the train's own stops),
        railroads to prefer or avoid, places to keep away from, lines to follow, and any problems.
        None while a place still has to be looked up."""
        errors: List[str] = []
        steer = parse_steer(getattr(leg, 'map_via', ''))
        ends: Dict[str, Tuple] = {}            # 'start' / 'end' -> (text, lon, lat, source)
        seen = set()
        for it in steer:
            k, t = it['kind'], it['text']
            if k not in ('start', 'end'):
                continue
            if k in seen:
                errors.append(f'"{it["raw"]}": only the first {k}: line is used; this one is ignored')
                continue
            seen.add(k)
            c = self.steer_point(t, lookup)
            if c is None:
                if t not in self.failed and not lookup:
                    return None
                errors.append(f'"{it["raw"]}": couldn’t find "{t}", so the line keeps the '
                              f'{"origin" if k == "start" else "destination"} (fix it under Places on this map)')
                continue
            ends[k] = (t, c[0], c[1], c[2])
        names = self.points_of(leg)
        pts = []
        for i, n in enumerate(names):
            which = 'start' if i == 0 else 'end' if i == len(names) - 1 else None
            if which in ends:
                t, x, y, src = ends[which]
                pts.append((f'{which}: {t}', x, y, f'{which} ({src})', True))
                continue
            c = self.place(n, lookup=lookup)
            if c is None:
                return None
            pts.append((n, c[0], c[1], c[2], False))
        prefer: set = set()
        flags: set = set()                 # fallen flags to prefer
        avoid_rr: set = set()
        avoid_pl = []
        lines: set = set()
        line_names: List[str] = []
        hidden = []
        for it in steer:
            k, t = it['kind'], it['text']
            if k in ('start', 'end'):
                continue
            if k == 'prefer':
                rr, ff = self.prefer_of(t)
                if rr:
                    prefer |= rr
                elif ff and self.available() and not any(self.flag_track(ff)[0]):
                    errors.append(f'"{it["raw"]}": no track is marked {" or ".join(sorted(ff))} in the fallen flags yet')
                elif ff:
                    flags |= ff
                else:
                    errors.append(f'"{it["raw"]}": I don’t know the railroad "{t}" (use its marks, e.g. NS, CSXT, CN, or a fallen flag, e.g. MILW)')
            elif k == 'avoid':
                rr = self.railroad(t) if it['radius'] is None else None
                if rr:
                    avoid_rr |= rr
                    continue
                c = self.steer_point(t, lookup)
                if c is None:
                    if t not in self.failed and not lookup:
                        return None
                    errors.append(f'"{it["raw"]}": couldn’t find "{t}" (fix it under Places on this map)')
                    continue
                avoid_pl.append((t, c[0], c[1], it['radius'] or 10.0))
            elif k == 'line':
                rows = self.load_net().lines_matching(t) if self.available() else []
                if rows:
                    lines.update(rows)
                    line_names.extend(self.load_net().line_names(rows)[:4])
                else:
                    errors.append(f'"{it["raw"]}": no line by that name in the rail network')
            else:
                c = self.steer_point(t, lookup)
                if c is None:
                    if t not in self.failed and not lookup:
                        return None
                    errors.append(f'"{it["raw"]}": couldn’t find that place (fix it under Places on this map)')
                    continue
                hidden.append((t, c[0], c[1], c[2], True))
        # hidden points go where they add the least distance, keeping the order you wrote them in
        lo = 1
        for h in hidden:
            best = None
            for i in range(lo, len(pts)):
                a_, b_ = pts[i - 1], pts[i]
                cost = _hav(a_[1], a_[2], h[1], h[2]) + _hav(h[1], h[2], b_[1], b_[2]) - _hav(a_[1], a_[2], b_[1], b_[2])
                if best is None or cost < best[0]:
                    best = (cost, i)
            pts.insert(best[1], h)
            lo = best[1] + 1
        if not hidden:                     # the train's own stops, unless you've steered it yourself
            sched = self.schedule_stops(leg)
            if sched:
                pts = [pts[0]] + [(c, x, y, 'schedule', False) for c, x, y in sched] + [pts[-1]]
        return {'points': pts, 'prefer': prefer, 'flags': flags, 'avoid_rr': avoid_rr, 'avoid_places': avoid_pl,
                'lines': lines, 'line_names': line_names, 'errors': errors, 'hidden': hidden,
                'ends': ends}

    def describe_steer(self, text: str) -> List[Tuple[bool, str]]:
        """For the leg editor: how each steering line will be read. (ok, explanation) pairs; never looks anything up."""
        out = []
        seen = set()
        for it in parse_steer(text):
            k, t = it['kind'], it['text']
            if k in ('start', 'end') and k in seen:
                out.append((False, f'"{it["raw"]}": only the first {k}: line is used'))
                continue
            seen.add(k)
            if k == 'prefer':
                rr, ff = self.prefer_of(t)
                if ff:
                    some = not self.available() or any(self.flag_track(ff)[0])
                    who = ' and '.join(self.flag_title(c) for c in sorted(ff))
                    out.append((some, f'prefer what was {who} about 1950' if some else f'{who}: no track is marked so in the fallen flags yet'))
                else:
                    was = self.flag_codes(t) if rr else None             # UP is both
                    out.append((bool(rr), f'prefer {", ".join(sorted(rr))}' + (f' as it is today (for the {FLAG_NAMES.get(min(was), t)} of 1950: prefer flag {min(was)})'
                                                                               if was else '') if rr else f'"{t}": unknown railroad'))
            elif k == 'avoid' and it['radius'] is None and self.railroad(t):
                out.append((True, f'keep off {", ".join(sorted(self.railroad(t)))} lines'))
            elif k in ('start', 'end'):
                c = self.steer_point(t, lookup=False)
                what = 'begin the line at' if k == 'start' else 'end the line at'
                if c:
                    out.append((True, f'{what} {t}: {c[2]}'))
                elif t in self.failed:
                    out.append((False, f'{t}: {self.failed[t]}'))
                else:
                    out.append((True, f'{what} {t}: will be looked up when saved'))
            elif k == 'line':
                names = self.load_net().line_names(self.load_net().lines_matching(t)) if self.available() else []
                out.append((bool(names), f'follow {", ".join(names[:3])}' + (f' (+{len(names) - 3} more)' if len(names) > 3 else '')
                            if names else f'"{t}": no line by that name'))
            else:
                c = self.steer_point(t, lookup=False)
                what = 'avoid' if k == 'avoid' else 'pass'
                rad = f' (within {it["radius"] or 10:g} mi)' if k == 'avoid' else ''
                if c:
                    out.append((True, f'{what} {t}{rad}: {c[2]}'))
                elif t in self.failed:
                    out.append((False, f'{t}: {self.failed[t]}'))
                else:
                    out.append((True, f'{what} {t}{rad}: will be looked up when saved'))
        return out

    def _signature(self, leg, p: Dict) -> str:
        parts = [NET_VERSION, [[n, round(x, 5), round(y, 5)] for n, x, y, _, _ in p['points']],
                 bool(leg.train_numbers), self.log.operator_of(leg), sorted(self.marks_for(leg) or []),
                 sorted(p['prefer']), sorted(p['avoid_rr']),
                 [[n, round(x, 4), round(y, 4), r] for n, x, y, r in p['avoid_places']], sorted(p['lines'])]
        ties = [self.tie_at(x, y) for _, x, y, _, _ in p['points']]
        if any(ties):
            parts.append(ties)
        if p.get('flags'):                 # and which track that was: the table grows
            parts.append(['flags', sorted(p['flags']), self.FLAG_OFF, self.flag_track(p['flags'])[2]])
        key = json.dumps(parts)
        return hashlib.md5(key.encode('utf-8')).hexdigest()[:12]

    def route(self, leg: 'lk.Leg', lookup: bool = True) -> Optional[Dict]:
        """The cached route for a leg, routing it again if the leg (or a place) changed."""
        p = self.plan(leg, lookup)
        if p is None:
            return None
        sig = self._signature(leg, p)
        r = self.routes.get(leg.leg_id)
        if r and r.get('sig') == sig:
            if r.get('steer_errors', []) != p['errors']:     # same route, but steering lines that failed changed
                r['steer_errors'] = p['errors']
            return r
        if not lookup:
            return None
        with self.lock:
            t = self._trace(leg, p)
            total, line, ok, far = t['total'], t['line'], t['ok'], t['far']
            r = {'sig': sig, 'miles': round(total, 1), 'line': line, 'routed': ok,
                 'far': far, 'when': time.strftime('%Y-%m-%d %H:%M'),
                 'steer_points': [[round(x, 5), round(y, 5), n] for n, x, y, _, _ in p['hidden']]
                                 + [[round(v[1], 5), round(v[2], 5), f'{k}: {v[0]}'] for k, v in p['ends'].items()],
                 'avoid_places': [[round(x, 5), round(y, 5), rad, n] for n, x, y, rad in p['avoid_places']],
                 'steer_errors': p['errors']}
            self.routes[leg.leg_id] = r
            self._write_json('routes.json', self.routes)
            self.version += 1
            return r

    def route_miles(self, leg: 'lk.Leg') -> Dict:
        """Miles over the rail network for a leg as it stands in an editor (its ends, Via and steering), without keeping
        the route: {'miles' (None when it can't be routed), 'why', 'errors' (steering lines that didn't work)}."""
        try:
            p = self.plan(leg, True)
            if p is None:
                return {'miles': None, 'why': 'one of the places is not on the map', 'errors': []}
            with self.lock:
                t = self._trace(leg, p)
        except Exception as e:
            return {'miles': None, 'why': str(e), 'errors': []}
        return {'miles': round(t['total'], 1) if t['ok'] and t['total'] else None,
                'why': '' if t['ok'] and t['total'] else 'no track route found between the ends', 'errors': p['errors']}

    def _trace(self, leg: 'lk.Leg', p: Dict, with_edges: bool = False) -> Dict:
        """Route a planned leg over the network: {'total', 'line', 'ok', 'far', 'edges' ([(edge, miles, piece)] if asked)}."""
        net = self.load_net()
        pts = p['points']
        coords = [(x, y) for _, x, y, _, _ in pts]
        names = [n for n, _, _, _, _ in pts]
        amtrak = bool(leg.train_numbers) and self.log.operator_of(leg) == 'Amtrak'
        emul: Dict[int, float] = {}
        for _, x, y, rad in p['avoid_places']:
            for e in net.edges_near(x, y, rad):
                emul[e] = 10.0
        free_end = {i for i, pt in enumerate(pts) if pt[0].startswith(('start: ', 'end: '))
                    and 'Amtrak' not in pt[3] and i in (0, len(pts) - 1)}
        snaps = self._together(coords, [self.snap_point(net, c[0], c[1], amtrak and i not in free_end) for i, c in enumerate(coords)])
        allow_future = {net.eat[s_[0]] for s_ in snaps if s_ is not None and net.attrs[net.eat[s_[0]]][0] == 'F'}
        w = net.weights(amtrak, self.marks_for(leg), prefer=p['prefer'] or None,
                        avoid=p['avoid_rr'] or None, lines=p['lines'] or None,
                        allow_future=allow_future or None)
        ew = self.flag_track(p['flags'])[1] if p.get('flags') else None
        line: List[List[float]] = []
        edges: List[Tuple[int, float]] = []
        total = 0.0
        ok = all(s_ is not None for s_ in snaps)
        far = [names[i] for i, s_ in enumerate(snaps) if s_ and s_[3] > 5]
        if ok:
            got = self._paths(coords, snaps, w, emul, ew, gain=self.LEG_GAIN)
            ok = got is not None
            for res in got or []:
                total += res[0]
                seg = [[round(x, 5), round(y, 5)] for x, y in res[1]]
                line.extend(seg if not line else seg[1:])
                if with_edges:
                    edges.extend(res[2])
        if not ok:            # draw it straight, dashed, rather than not at all
            line = [[round(c[0], 5), round(c[1], 5)] for c in coords]
            total = sum(_hav(*coords[i], *coords[i + 1]) for i in range(len(coords) - 1))
        return {'total': total, 'line': line, 'ok': ok, 'far': far, 'edges': edges}

    def _summarise(self, total: float, ok: bool, edges, net) -> Dict:
        """Track used ([(edge, miles, piece)…]) -> owners, coverage (who may run there), likely operators, pieces."""
        out = {'total': total, 'routed': ok, 'owners': [], 'out_of_service': 0.0, 'future': 0.0, 'yard': 0.0,
               'pieces': [], 'coverage': [], 'likely': [], 'rare': 0.0, 'rare_edges': {}, 'flags': {}, 'flag_edges': {},
               'flag_pieces': [], 'edge_mi': []}
        fl = self.edge_flags() if ok else None
        if ok:
            groups: Dict[str, Dict] = {}
            names = self.mark_names()
            cover: Dict[str, float] = {}
            for e, mi, piece in edges:
                a = net.attrs[net.eat[e]]
                if mi > 0 and a[1] not in AMTRAK_SERVICE:        # rare mileage: no Amtrak service on this track
                    out['rare'] += mi
                    out['rare_edges'][e] = max(out['rare_edges'].get(e, 0.0), mi)
                if mi > 0:
                    out['edge_mi'].append((e, mi))
                if mi > 0 and fl is not None:                      # fallen flags (c. 1950 owner), '' = not known
                    code = self._flag_codes[fl[e]]
                    out['flags'][code] = out['flags'].get(code, 0.0) + mi
                    if code:
                        out['flag_edges'][e] = max(out['flag_edges'].get(e, 0.0), mi)
                owners = tuple(sorted(a[3] if len(a) > 3 and a[3] else a[2])) or ('?',)
                key = '/'.join(owners)
                seq = [[round(x, 5), round(y, 5)] for x, y in piece]
                if out['pieces'] and out['pieces'][-1][0] == key:
                    out['pieces'][-1][1].extend(seq[1:])
                elif len(seq) > 1:
                    out['pieces'].append([key, seq])
                if fl is not None:                                  # the same, by fallen flag
                    fk = self._flag_codes[fl[e]]
                    fp = out['flag_pieces']
                    if fp and fp[-1][0] == fk:
                        fp[-1][1].extend(seq[1:])
                    elif len(seq) > 1:
                        fp.append([fk, list(seq)])
                if mi <= 0:
                    continue
                for m in set(a[2]) | set(owners):          # who may run here: owners and anyone with rights
                    cover[m] = cover.get(m, 0.0) + mi
                g = groups.setdefault(key, {'marks': list(owners), 'miles': 0.0, 'lines': {}, 'rights': set()})
                g['miles'] += mi
                ln = (a[4] or '').strip()
                g['lines'][ln] = g['lines'].get(ln, 0.0) + mi
                g['rights'].update(m for m in a[2] if m not in owners)
                if a[0] == 'X':
                    out['out_of_service'] += mi
                elif a[0] == 'F':
                    out['future'] += mi
                elif a[0] in ('Y', 'I', 'S'):
                    out['yard'] += mi
            tot = sum(g['miles'] for g in groups.values()) or 1.0
            for m, mi in sorted(cover.items(), key=lambda kv: -kv[1]):
                if m == '?':
                    continue
                row = {'mark': m, 'name': names.get(m, m), 'miles': mi, 'pct': 100.0 * mi / tot}
                out['coverage'].append(row)
                if mi > tot / 2:
                    out['likely'].append(row)
            ordered = sorted(groups.items(), key=lambda kv: -kv[1]['miles'])
            cmap = rail_colours([key for key, _ in ordered])
            for k, (key, g) in enumerate(ordered):
                lines = sorted(((re.sub(r'\(([^)]*)\)', lambda m: '(' + m.group(1).upper() + ')', k.title())
                                 if k else 'unnamed track', v) for k, v in g['lines'].items()), key=lambda kv: -kv[1])
                out['owners'].append({
                    'name': ' & '.join(names.get(m, m) for m in g['marks']), 'marks': key,
                    'miles': g['miles'], 'pct': 100.0 * g['miles'] / tot, 'lines': lines,
                    'rights': sorted(g['rights']),
                    'colour': cmap[key]})
        return out

    def ownership(self, leg: 'lk.Leg') -> Optional[Dict]:
        """Whose track the leg's map route runs on: {'total', 'routed', 'owners': [{'name', 'marks', 'miles', 'pct',
        'lines': [(line, miles)…], 'rights': [marks of others with rights there]}…], 'out_of_service', 'yard'}.
        Owners as the rail network records them (joint owners together). None until the leg can be placed."""
        p = self.plan(leg, lookup=False)
        if p is None or not self.available():
            return None
        sig = self._signature(leg, p)
        cache = self.__dict__.setdefault('_own_cache', {})
        if cache.get(leg.leg_id, (None,))[0] == sig:
            return cache[leg.leg_id][1]
        with self.lock:
            t = self._trace(leg, p, with_edges=True)
            net = self.load_net()
        out = self._summarise(t['total'], t['ok'], t['edges'], net)
        cache[leg.leg_id] = (sig, out)
        return out

    def reload_files(self):
        """Re-read places.json and routes.json and forget everything remembered (failed lookups, timetable,
        measured switches and track ownership), for "Refresh everything"."""
        with self.lock:
            self.places = self._read_json('places.json')
            self.routes = self._read_json('routes.json')
            self.publish_aliases()
            self.failed.clear()
            for attr in ('_tt', '_stops', '_switch_cache', '_switch_w', '_nav_w', '_own_cache', '_catalog', '_commuter',
                         '_speeds', '_mpm', '_flags', '_joint', '_ff_places', '_own_saved', '_pending_snaps',
                         '_edges_by_key', '_flag_pal', '_sun_cache'):
                self.__dict__.pop(attr, None)
            self.net = None
            self.clear_caches()
            self.version += 1

    def owner_board(self, month: Optional[str] = None) -> Dict:
        """Whose track the log's miles ran on (all time, a month or any map scope): each leg's ownership shares applied
        to its logged miles (map miles if none logged). Uses only legs already worked out (see warm_ownership):
        {'rows': [{'rank', 'owner', 'marks', 'miles', 'pct', 'legs'}], 'total', 'pending', 'unrouted'}."""
        acc: Dict[str, Dict] = {}
        total = 0.0
        pending = unrouted = 0
        cache = self.__dict__.setdefault('_own_cache', {})
        for l in self.legs_for(month):
            p = self.plan(l, lookup=False)
            hit = cache.get(l.leg_id)
            if p is None or not hit or hit[0] != self._signature(l, p):
                pending += 1
                continue
            o = hit[1]
            if not o['routed'] or not o['owners']:
                unrouted += 1
                continue
            try:
                miles = float(l.miles)
            except ValueError:
                miles = o['total']
            tot = sum(g['miles'] for g in o['owners']) or 1.0
            for g in o['owners']:
                a = acc.setdefault(g['marks'], {'owner': g['name'], 'marks': g['marks'], 'miles': 0.0, 'legs': 0})
                a['miles'] += miles * g['miles'] / tot
                if g['miles'] >= 0.5:
                    a['legs'] += 1
            total += miles
        rows = sorted(acc.values(), key=lambda r: -r['miles'])
        for k, r in enumerate(rows, 1):
            r['rank'] = k
            r['pct'] = 100.0 * r['miles'] / total if total else 0.0
        return {'rows': rows, 'total': total, 'pending': pending, 'unrouted': unrouted}

    FLAG_SRC = {0: '', 1: 'rule', 2: 'link between two lines', 3: 'yard, by the lines that feed it',
                4: 'future trackage'}

    def edge_flags(self):
        """Per-edge index into self._flag_codes ('' first). From map_data/fallen_flags.csv: each rule names a line
        (NARN's line name, or its first whole words; "(UNNAMED)" = track with no line name), its owner(s) as
        ownership() keys them, and optionally where ("lon<-73.6", "lat>=38.876", joined with &; tested at the
        middle of each piece). The longest matching line name wins. Then two inferences (self._flag_src says which
        tagged each edge): an unnamed link touching tagged lines at two or more points, all one flag, takes that
        flag; a yard (connected yard/industry track) takes the flag of the lines that feed it. Re-read on Refresh.
        The flag POST1950 (FLAG_POST1950) marks track built after 1950: it counts as identified, blocks both
        inferences (so a modern spur doesn't inherit a neighbour's flag) and is never a car's railroad."""
        fl = self.__dict__.get('_flags')
        if fl is not None or not self.available():
            return fl
        self._load_joint()
        fp = self._fp_flags()
        d = self._cache_read('flags', fp)         # saved from an earlier run with the same tables and network
        if d:
            self._flag_codes, self._flag_rule_rows = d['codes'], d['rows']
            self._flag_src, self._flag_rule = array('B', d['src']), array('H', d['rule'])
            self._flags = fl = array('H', d['fl'])
            return fl
        net = self.load_net()
        rules: Dict[str, List] = {}
        reach_rules: List = []                 # rules with from=…: one stretch, cut at points
        codes = ['']
        self._flag_rule_rows = []
        for ri, r in enumerate(lk._read_csv(os.path.join(self.dir, 'fallen_flags.csv'), FALLEN_FLAG_COLUMNS)):
            self._flag_rule_rows.append(r)
            if not r['line'] or not r['flag']:
                continue
            conds, seed, cuts = parse_flag_where(r['where'])
            if r['flag'] not in codes:
                codes.append(r['flag'])
            key = '/'.join(sorted(x for x in r['owner'].split('/') if x))
            item = (r['line'].strip().upper(), conds, codes.index(r['flag']), ri)
            if seed:
                reach_rules.append((key, item, seed, cuts))
            else:
                rules.setdefault(key, []).append(item)
        for v in rules.values():
            v.sort(key=lambda t: (-len(t[0]), -len(t[1])))        # longest name first, then the most specific
        E = len(net.eu)
        fl = array('H', [0]) * E
        src = array('B', [0]) * E
        rule_of = array('H', [0]) * E                           # 1 + the row in fallen_flags.csv that tagged it
        for e in range(E):
            a = net.attrs[net.eat[e]]
            cand = rules.get('/'.join(sorted(a[3] if len(a) > 3 and a[3] else a[2])))
            if not cand:
                continue
            name = (a[4] if len(a) > 4 and a[4] else '').upper()
            mid = None
            for line, conds, code, ri in cand:
                if not _line_matches(name, line):
                    continue
                if conds:
                    if mid is None:
                        g = net.geom(e)
                        mid = g[len(g) // 2]
                    if not _conds_ok(conds, mid):
                        continue
                fl[e] = code
                src[e] = 1
                rule_of[e] = ri + 1
                break
        rows = self._flag_rule_rows
        for key, (line, conds, code, ri), seed, cuts in reach_rules:   # in file order, so a later one wins
            for e in self._reach_edges(key, line, conds, seed, cuts, rule_of, rows):
                fl[e] = code
                src[e] = 1
                rule_of[e] = ri + 1
        for e, info in net.future_info.items():
            fc = info.get('flag')
            if fc:
                if fc not in codes:
                    codes.append(fc)
                fl[e] = codes.index(fc)
                src[e] = 4
                rule_of[e] = 0
        yard = lambda e: net.attrs[net.eat[e]][0] in ('Y', 'I', 'S')

        def components(member):
            seen = set()
            for e0 in range(E):
                if e0 in seen or not member(e0):
                    continue
                comp, stack = [], [e0]
                seen.add(e0)
                while stack:
                    e = stack.pop()
                    comp.append(e)
                    for n in (net.eu[e], net.ev[e]):
                        for f in net.adj[n]:
                            if f not in seen and member(f):
                                seen.add(f)
                                stack.append(f)
                yield comp
        # 1. unnamed links between lines of one flag
        unnamed = lambda e: (not fl[e] and not yard(e)
                             and not (len(net.attrs[net.eat[e]]) > 4 and net.attrs[net.eat[e]][4]))
        for comp in components(unnamed):
            cs = set(comp)
            touch: Dict[int, set] = {}
            for e in comp:
                for n in (net.eu[e], net.ev[e]):
                    for f in net.adj[n]:
                        if f not in cs and fl[f] and not yard(f):
                            touch.setdefault(fl[f], set()).add(n)
            if len(touch) == 1:
                code, nodes = next(iter(touch.items()))
                if len(nodes) >= 2:
                    for e in comp:
                        fl[e] = code
                        src[e] = 2
        # 2. yards, by the lines that feed them
        for comp in components(lambda e: not fl[e] and yard(e)):
            cs = set(comp)
            score: Dict[int, List[float]] = {}
            for e in comp:
                for n in (net.eu[e], net.ev[e]):
                    for f in net.adj[n]:
                        if f not in cs and fl[f] and not yard(f):
                            v = score.setdefault(fl[f], [0, 0.0])
                            v[0] += 1
                            v[1] += net.emi[f]
            post = codes.index(FLAG_POST1950) if FLAG_POST1950 in codes else -1
            if len(score) > 1:
                score.pop(post, None)         # a yard fed by 1950 lines takes theirs, not "built after 1950"
            if score:
                code = max(score, key=lambda k: (score[k][0], score[k][1]))
                for e in comp:
                    fl[e] = code
                    src[e] = 3
        self._flag_codes = codes
        self._flag_src = src
        self._flag_rule = rule_of
        self._flags = fl
        self._cache_write('flags', fp, {'codes': codes, 'rows': self._flag_rule_rows, 'src': src.tobytes(),
                                        'rule': rule_of.tobytes(), 'fl': fl.tobytes()})
        return fl

    def _by_key(self) -> Dict[str, List[int]]:
        """Edges by owner key (as ownership() keys them)."""
        by_key = self.__dict__.get('_edges_by_key')
        if by_key is None:
            net = self.load_net()
            by_key = {}
            for e in range(len(net.eu)):
                a = net.attrs[net.eat[e]]
                by_key.setdefault('/'.join(sorted(a[3] if len(a) > 3 and a[3] else a[2])), []).append(e)
            self._edges_by_key = by_key
        return by_key

    def flag_style(self, e: int) -> Tuple[str, str]:
        """(flag code, 'sure' | 'likely' | 'none') for drawing an edge: a rule marked sure is sure; likely or blank
        is likely, and so are the links and yards inferred from their neighbours; a guess, or no flag, is 'none'."""
        fl = self.edge_flags()
        if fl is None or not fl[e]:
            return '', 'none'
        code = self._flag_codes[fl[e]]
        if self._flag_src[e] == 4:
            return code, 'sure'
        if self._flag_src[e] != 1 or not self._flag_rule[e]:
            return code, 'likely'
        cert = (self._flag_rule_rows[self._flag_rule[e] - 1].get('certainty') or '').strip().lower()
        return code, {'sure': 'sure', 'guess': 'none'}.get(cert, 'likely')

    def flag_palette(self) -> Dict[str, str]:
        """Fallen flag -> colour for network maps, steady from one view to the next (the most track first)."""
        fl = self.edge_flags()
        pal = self.__dict__.get('_flag_pal')
        if pal is None or pal[0] is not fl:
            net = self.load_net()
            mi: Dict[int, float] = {}
            for e in range(len(fl)):
                if fl[e]:
                    mi[fl[e]] = mi.get(fl[e], 0.0) + net.emi[e]
            pal = (fl, flag_colours([self._flag_codes[c] for c in sorted(mi, key=lambda c: -mi[c])]))
            self._flag_pal = pal
        return pal[1]

    def _reach_edges(self, key: str, line: str, conds, seed, cuts, rule_of=None, rows=None) -> List[int]:
        """A split rule's track: edges of this owner and line (inside the box conditions) connected to the one nearest
        `seed` without passing through a cut point (the junction nearest each cut). Track that a rule with a longer
        line name tagged is left alone."""
        net = self.load_net()
        by_key = self._by_key()
        cand = set()
        for e in by_key.get(key, []):
            a = net.attrs[net.eat[e]]
            name = (a[4] if len(a) > 4 and a[4] else '').upper()
            if not _line_matches(name, line):
                continue
            if conds:
                g = net.geom(e)
                if not _conds_ok(conds, g[len(g) // 2]):
                    continue
            if rule_of is not None and rows is not None and rule_of[e]:
                other = (rows[rule_of[e] - 1].get('line') or '').strip().upper()
                if len(other) > len(line):
                    continue
            cand.add(e)
        if not cand:
            return []
        kx = math.cos(math.radians(seed[1]))

        def d2(x, y, p):
            return ((x - p[0]) * kx) ** 2 + (y - p[1]) ** 2
        start = min(cand, key=lambda e: min(d2(x, y, seed) for x, y in net.geom(e)))
        nodes = {n for e in cand for n in (net.eu[e], net.ev[e])}
        cut_nodes = set()
        for c in cuts:
            n = min(nodes, key=lambda n: d2(*net.node(n), c))
            if _hav(*net.node(n), *c) <= 3.0:
                cut_nodes.add(n)
        seen, stack = {start}, [start]
        while stack:
            e = stack.pop()
            for n in (net.eu[e], net.ev[e]):
                if n in cut_nodes:
                    continue
                for f in net.adj[n]:
                    if f in cand and f not in seen:
                        seen.add(f)
                        stack.append(f)
        return sorted(seen)

    # ---- Fallen Flags Studio: the unidentified track the log uses, in sections
    TARGET_COLUMNS = ['rank', 'key', 'line', 'owner', 'today', 'where', 'log_miles', 'track_miles', 'legs', 'from', 'to',
                      'neighbours', 'status', 'flag', 'certainty', 'note']

    def _edge_key(self, e: int) -> Tuple[str, str]:
        net = self.load_net()
        a = net.attrs[net.eat[e]]
        return ((a[4] if len(a) > 4 and a[4] else ''), '/'.join(sorted(a[3] if len(a) > 3 and a[3] else a[2])))

    def _log_use(self) -> Tuple[Dict[int, float], Dict[int, set]]:
        """Miles of each edge the log's legs ran (every pass), and which legs."""
        use: Dict[int, float] = {}
        legs_on: Dict[int, set] = {}
        cache = self.__dict__.setdefault('_own_cache', {})
        for l in self.log.legs:
            p = self.plan(l, lookup=False)
            if p is None:
                continue
            hit = cache.get(l.leg_id)
            if not hit or hit[0] != self._signature(l, p) or 'edge_mi' not in hit[1]:
                self.ownership(l)
                hit = cache.get(l.leg_id)
            if not hit or 'edge_mi' not in hit[1]:
                continue
            for e, mi in hit[1]['edge_mi']:
                use[e] = use.get(e, 0.0) + mi
                legs_on.setdefault(e, set()).add(l.leg_id)
        return use, legs_on

    def _place_labels(self):
        pts = self.__dict__.get('_ff_places')
        if pts is None:
            pts = []                            # every station, yard and saved place the catalog knows
            for r in self.catalog()['points']:
                if r.get('lat') is None or r.get('lon') is None:
                    continue
                if r['kind'] == 'NARN yard':
                    nm = r['name'].title()
                    label = (nm if 'yard' in nm.lower() else nm + ' yard') + (f', {r["state"]}' if r.get('state') else '')
                elif r['kind'] == 'Amtrak station':
                    label = f'{r.get("city") or r["name"]}, {r["state"]}'
                else:
                    label = r['name'] + (f', {r["state"]}' if r.get('state') and not r['name'].endswith(r['state'])
                                         else '')
                pts.append((float(r['lon']), float(r['lat']), label))
            self._ff_places = pts
        return pts

    def _near(self, x: float, y: float) -> str:
        b = min(self._place_labels(), key=lambda s_: _hav(x, y, s_[0], s_[1]), default=None)
        return f'near {b[2]} ({_hav(x, y, b[0], b[1]):.0f} mi)' if b else ''

    def _describe(self, comp: List[int], name: str, owner: str, use, legs_on, line_total=None,
                  key: Optional[str] = None) -> Dict:
        """A section dict for a set of edges (see flag_sections)."""
        net = self.load_net()
        fl = self.edge_flags()
        cs = set(comp)
        deg: Dict[int, int] = {}
        for e in comp:
            for n in (net.eu[e], net.ev[e]):
                deg[n] = deg.get(n, 0) + 1
        xs, ys = [], []
        for e in comp:
            for x, y in net.geom(e):
                xs.append(x)
                ys.append(y)
        ends_n = [n for n, d in deg.items() if d == 1] or list(deg)
        pts = [net.node(n) for n in ends_n]
        a_, b_ = pts[0], pts[0]
        best = -1.0
        for i in range(len(pts)):                  # the two ends farthest apart
            for j in range(i + 1, len(pts)):
                d = _hav(*pts[i], *pts[j])
                if d > best:
                    best, a_, b_ = d, pts[i], pts[j]
        nb = []
        for n in deg:
            for f in net.adj[n]:
                if f in cs or not fl[f]:
                    continue
                x, y = net.node(n)
                end = 0 if _hav(x, y, a_[0], a_[1]) <= _hav(x, y, b_[0], b_[1]) else 1
                item = (end, self._flag_codes[fl[f]], (net.attrs[net.eat[f]][4] or '').title())
                if item not in nb:
                    nb.append(item)
        names = self.mark_names()
        track = sum(net.emi[e] for e in comp)
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        return {'key': key or f'{name or "(UNNAMED)"}|{owner}|{cx:.2f},{cy:.2f}', 'line': name, 'owner': owner,
                'today': ' / '.join(names.get(m, m) for m in owner.split('/')), 'edges': sorted(comp),
                'log_miles': sum(use.get(e, 0.0) for e in comp), 'track_miles': track,
                'legs': sorted(set().union(*(legs_on.get(e, set()) for e in comp))) if comp else [],
                'box': (min(xs), min(ys), max(xs), max(ys)), 'ends': [(a_[0], a_[1], self._near(*a_)),
                                                                      (b_[0], b_[1], self._near(*b_))],
                'neighbours': nb,
                'elsewhere': max(0.0, (line_total or {}).get((name, owner), 0.0) - track) if name and line_total else 0.0}

    def flag_sections(self, limit: Optional[int] = None) -> List[Dict]:
        """Unidentified track the log's legs use, as sections: one line name and owner, one connected stretch. Most
        log miles first. Each: {'key', 'line' ('' = no name), 'owner', 'today' (railroad names), 'edges', 'log_miles',
        'track_miles', 'legs', 'box' (lon0, lat0, lon1, lat1), 'ends' [(lon, lat, 'near Town, ST (n mi)')],
        'neighbours' [(end index, flag code, line name)], 'elsewhere' (miles of the same line and owner outside it)}.
        Split parts (split_section) also carry 'bound' (the box their rule is kept inside), 'cuts' and 'parent'."""
        net = self.load_net()
        fl = self.edge_flags()
        use_all, legs_on = self._log_use()
        use = {e: mi for e, mi in use_all.items() if not fl[e]}
        key_of = self._edge_key
        groups: Dict[Tuple[str, str], List[int]] = {}
        for e in use:
            groups.setdefault(key_of(e), []).append(e)
        line_total: Dict[Tuple[str, str], float] = self.__dict__.get('_line_total') or {}
        if not line_total:
            for e in range(len(net.eu)):
                if net.attrs[net.eat[e]][4] if len(net.attrs[net.eat[e]]) > 4 else '':
                    k = key_of(e)
                    line_total[k] = line_total.get(k, 0.0) + net.emi[e]
            self._line_total = line_total
        out = []
        for (name, owner), es in groups.items():
            seen = set()
            for e0 in es:
                if e0 in seen:
                    continue
                comp, stack = [], [e0]
                seen.add(e0)
                while stack:
                    e = stack.pop()
                    comp.append(e)
                    for n in (net.eu[e], net.ev[e]):
                        for f in net.adj[n]:
                            # a named line runs on between junctions; unnamed track only as far as the log rode it
                            if f not in seen and not fl[f] and key_of(f) == (name, owner) and (name or f in use):
                                seen.add(f)
                                stack.append(f)
                if sum(use.get(e, 0.0) for e in comp) < 0.05:
                    continue
                out.append(self._describe(comp, name, owner, use_all, legs_on, line_total))
        out.sort(key=lambda r: -r['log_miles'])
        return out[:limit] if limit else out

    def split_section(self, sec: Dict, lon: float, lat: float) -> List[Dict]:
        """Cut a section at the junction nearest (lon, lat): its parts (two or more), biggest first, each ready to
        get its own flag. A part's rule keeps to the section's box and runs from a point on the part up to the
        cut(s), so it can't spill across. [] if the point is more than 3 mi off the section or at its very end."""
        net = self.load_net()
        comp = set(sec['edges'])
        nodes = {n for e in comp for n in (net.eu[e], net.ev[e])}
        if not nodes:
            return []
        def cut_at(n_cut):
            seen, parts = set(), []
            for e0 in sorted(comp):
                if e0 in seen:
                    continue
                part, stack = [], [e0]
                seen.add(e0)
                while stack:
                    e = stack.pop()
                    part.append(e)
                    for n in (net.eu[e], net.ev[e]):
                        if n == n_cut:
                            continue
                        for f in net.adj[n]:
                            if f in comp and f not in seen:
                                seen.add(f)
                                stack.append(f)
                parts.append(part)
            return parts
        # the section's two far ends: cut at the nearest junction that separates them (so a station on a spur
        # cuts the line it hangs off, not just the spur); failing that, the nearest that leaves two real pieces
        kx = math.cos(math.radians(lat))
        end_n = [min(nodes, key=lambda n: ((net.node(n)[0] - x) * kx) ** 2 + (net.node(n)[1] - y) ** 2)
                 for x, y, _ in sec['ends']]
        near = sorted((n for n in nodes if _hav(*net.node(n), lon, lat) <= 3.0),
                      key=lambda n: _hav(*net.node(n), lon, lat))
        n_cut, parts, fallback = None, [], None
        for n in near:
            if n in end_n:
                continue
            ps = cut_at(n)
            if len(ps) < 2:
                continue
            where_end = [next((i for i, p_ in enumerate(ps) if any(en in (net.eu[e], net.ev[e]) for e in p_)), -1)
                         for en in end_n]
            if where_end[0] != where_end[1]:
                n_cut, parts = n, ps
                break
            if fallback is None and sum(1 for p_ in ps if sum(net.emi[e] for e in p_) >= 1.0) >= 2:
                fallback = (n, ps)
        if n_cut is None and fallback:
            n_cut, parts = fallback
        if n_cut is None:
            return []
        cx, cy = net.node(n_cut)
        if len(parts) < 2:
            return []
        use, legs_on = self._log_use()
        x0, y0, x1, y1 = sec.get('bound') or sec['box']
        bound = sec.get('bound') or (x0 - 0.01, y0 - 0.01, x1 + 0.01, y1 + 0.01)
        cuts = list(sec.get('cuts') or []) + [(round(cx, 5), round(cy, 5))]
        out = []
        for i, part in enumerate(parts):
            far = max(part, key=lambda e: min(_hav(*net.geom(e)[len(net.geom(e)) // 2], *c) for c in cuts))
            g = net.geom(far)
            seed = (round(g[len(g) // 2][0], 5), round(g[len(g) // 2][1], 5))
            d = self._describe(part, sec['line'], sec['owner'], use, legs_on,
                               key=f'{sec.get("parent") or sec["key"]}#{seed[0]:.3f},{seed[1]:.3f}')
            d.update({'bound': bound, 'cuts': cuts, 'seed': seed, 'parent': sec.get('parent') or sec['key'],
                      'status': 'open', 'rule': sec.get('rule')})
            out.append(d)
        out = [d for d in out if d['track_miles'] >= 0.5 or d['log_miles'] >= 0.05] or out
        out.sort(key=lambda r: -r['track_miles'])
        return out

    def _section_rule(self, sec: Dict, whole_line: bool = False) -> Tuple[str, str, List, Optional[Tuple], List]:
        """(line, owner key, box conditions, seed, cuts) of the rule saving this section would write."""
        line = (sec['line'] or '(UNNAMED)').upper()
        owner = '/'.join(sorted(x for x in sec['owner'].split('/') if x))
        if sec.get('seed'):
            conds, _, _ = parse_flag_where(self.section_where(sec))
            return line, owner, conds, sec['seed'], list(sec.get('cuts') or [])
        if whole_line and sec['line']:
            return line, owner, [], None, []
        conds, _, _ = parse_flag_where(self.section_where(sec))
        return line, owner, conds, None, []

    def rule_edges(self, sec: Dict, whole_line: bool = False) -> List[int]:
        """The track a rule for this section would tag (whatever is tagged there now)."""
        net = self.load_net()
        self.edge_flags()
        line, owner, conds, seed, cuts = self._section_rule(sec, whole_line)
        if seed:
            return self._reach_edges(owner, line, conds, seed, cuts, self._flag_rule, self._flag_rule_rows)
        out = []
        for e in self._by_key().get(owner, []):
            a = net.attrs[net.eat[e]]
            if not _line_matches((a[4] if len(a) > 4 and a[4] else '').upper(), line):
                continue
            if conds:
                g = net.geom(e)
                if not _conds_ok(conds, g[len(g) // 2]):
                    continue
            out.append(e)
        return out

    def rule_reach(self, sec: Dict, whole_line: bool = False) -> float:
        """Miles of still-unidentified track a rule for this section would tag (split parts: all of their track,
        identified or not, since a split rule overrides plain ones)."""
        net = self.load_net()
        fl = self.edge_flags()
        es = self.rule_edges(sec, whole_line)
        return sum(net.emi[e] for e in es if sec.get('seed') or not fl[e])

    def section_where(self, sec: Dict, pad: float = 0.01) -> str:
        if sec.get('seed'):
            x0, y0, x1, y1 = sec['bound']
            return (f'lon>={x0:.3f}&lon<={x1:.3f}&lat>={y0:.3f}&lat<={y1:.3f}'
                    f'&from={sec["seed"][0]:.5f},{sec["seed"][1]:.5f}'
                    + ''.join(f'&cut={c[0]:.5f},{c[1]:.5f}' for c in sec['cuts']))
        x0, y0, x1, y1 = sec['box']
        return f'lon>={x0 - pad:.3f}&lon<={x1 + pad:.3f}&lat>={y0 - pad:.3f}&lat<={y1 + pad:.3f}'

    def _write_rules(self, rows: List[Dict]):
        """Rewrite fallen_flags.csv (keeping the previous version as fallen_flags.csv.bak)."""
        import csv
        import shutil
        path = os.path.join(self.dir, 'fallen_flags.csv')
        if os.path.exists(path):
            shutil.copy2(path, path + '.bak')
        with open(path + '.tmp', 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=FALLEN_FLAG_COLUMNS, extrasaction='ignore')
            w.writeheader()
            w.writerows(rows)
        os.replace(path + '.tmp', path)

    def add_flag_rule(self, sec: Dict, flag: str, whole_line: bool = False, certainty: str = 'sure', note: str = ''):
        """Write a fallen_flags.csv rule for a section (Fallen Flags Studio), then forget the flags so they're worked
        out again. whole_line: every stretch of this line name and owner; otherwise just this stretch (a box, or for a
        split part a from/cut rule)."""
        import csv
        path = os.path.join(self.dir, 'fallen_flags.csv')
        row = {'line': sec['line'] or '(UNNAMED)', 'owner': sec['owner'],
               'where': '' if (whole_line and sec['line'] and not sec.get('seed')) else self.section_where(sec),
               'flag': flag.strip(), 'certainty': certainty,
               'note': note or f'Fallen Flags Studio {time.strftime("%Y-%m-%d")}'
                               + (' (split part)' if sec.get('seed') else '')}
        if os.path.exists(path):
            import shutil
            shutil.copy2(path, path + '.bak')
        new = not os.path.exists(path)
        with open(path, 'a', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=FALLEN_FLAG_COLUMNS)
            if new:
                w.writeheader()
            w.writerow(row)
        if not sec.get('rule'):                  # a section of the targets list (or a part of one)
            self.set_target_status({**sec, 'key': sec.get('parent') or sec['key']}, 'done', flag=flag,
                                   certainty=certainty, note=note)
        self.forget_flags()
        return row

    def flag_rules(self) -> List[Dict]:
        """Every rule in fallen_flags.csv, in file order, with what it tags now: {'i' (row number, 0 first), 'line',
        'owner', 'where', 'flag', 'certainty', 'note', 'kind' ('whole line' / 'box' / 'split'), 'edges' (tagged by
        this rule), 'track_miles', 'log_miles'}. A rule another one overrides everywhere tags nothing."""
        net = self.load_net()
        self.edge_flags()
        rule_of = self._flag_rule
        edges: Dict[int, List[int]] = {}
        for e in range(len(rule_of)):
            if rule_of[e]:
                edges.setdefault(rule_of[e] - 1, []).append(e)
        use, _ = self._log_use()
        out = []
        for i, r in enumerate(self._flag_rule_rows):
            es = edges.get(i, [])
            conds, seed, cuts = parse_flag_where(r['where'])
            out.append({**{k: r.get(k, '') for k in FALLEN_FLAG_COLUMNS}, 'i': i,
                        'kind': 'split' if seed else 'box' if conds else 'whole line', 'edges': es,
                        'track_miles': sum(net.emi[e] for e in es), 'log_miles': sum(use.get(e, 0.0) for e in es)})
        return out

    def rule_section(self, rule: Dict) -> Optional[Dict]:
        """A tagged rule's track as a section (to look at, or to split and re-flag)."""
        if not rule.get('edges'):
            return None
        use, legs_on = self._log_use()
        line = '' if rule['line'].strip().upper() == '(UNNAMED)' else rule['line'].strip().upper()
        owner = '/'.join(sorted(x for x in rule['owner'].split('/') if x))
        d = self._describe(rule['edges'], line, owner, use, legs_on, key=f'rule:{rule["i"]}')
        d['rule'] = rule['i']
        conds, seed, cuts = parse_flag_where(rule['where'])
        if seed:                                 # splitting a split part again keeps its box and cuts
            xs = [v for a, o, v in conds if a == 'lon']
            ys = [v for a, o, v in conds if a == 'lat']
            if len(xs) == 2 and len(ys) == 2:
                d['bound'] = (min(xs), min(ys), max(xs), max(ys))
            d['cuts'] = cuts
        return d

    def edit_flag_rule(self, i: int, expect: Dict, delete: bool = False, **changes):
        """Change (flag / certainty / note) or delete row i of fallen_flags.csv; refuses if the row isn't what the
        studio showed (the file changed underneath)."""
        rows = lk._read_csv(os.path.join(self.dir, 'fallen_flags.csv'), FALLEN_FLAG_COLUMNS)
        if i >= len(rows) or any((rows[i].get(k) or '') != (expect.get(k) or '') for k in ('line', 'owner', 'where')):
            raise ValueError('fallen_flags.csv has changed since it was read; press Refresh and try again')
        if delete:
            rows.pop(i)
        else:
            for k in ('flag', 'certainty', 'note'):
                if k in changes and changes[k] is not None:
                    rows[i][k] = changes[k]
        self._write_rules(rows)
        self.forget_flags()

    def forget_flags(self):
        """After the tables change: tag the network again and redo every leg's breakdown."""
        with self.lock:
            for attr in ('_flags', '_joint', '_own_cache'):
                self.__dict__.pop(attr, None)
            self.warm_ownership()                   # a couple of seconds: the routes themselves are kept
            self.version += 1
        self.save_ownership_cache()

    def flag_codes_in_use(self) -> List[str]:
        """Every flag code fallen_flags.csv uses (for the studio's list)."""
        self.edge_flags()
        return [c for c in getattr(self, '_flag_codes', []) if c]

    def targets(self) -> Dict[str, Dict]:
        """map_data/fallen_flags_targets.csv by key (status: open / deferred / done)."""
        return {r['key']: r for r in lk._read_csv(os.path.join(self.dir, 'fallen_flags_targets.csv'),
                                                  self.TARGET_COLUMNS) if r.get('key')}

    def _target_row(self, sec: Dict, rank: int, old: Optional[Dict] = None) -> Dict:
        nb = '; '.join(f'{"from" if i == 0 else "to"} end: {c}' + (f' ({ln})' if ln else '') for i, c, ln in sec['neighbours'])
        r = {'rank': str(rank), 'key': sec['key'], 'line': sec['line'] or '(UNNAMED)', 'owner': sec['owner'],
             'today': sec['today'], 'where': self.section_where(sec), 'log_miles': f'{sec["log_miles"]:.1f}',
             'track_miles': f'{sec["track_miles"]:.1f}', 'legs': ' '.join(sec['legs']),
             'from': sec['ends'][0][2], 'to': sec['ends'][1][2], 'neighbours': nb,
             'status': 'open', 'flag': '', 'certainty': '', 'note': ''}
        if old:
            for k in ('status', 'flag', 'certainty', 'note'):
                if old.get(k):
                    r[k] = old[k]
        return r

    def write_targets(self, n: int = 80) -> int:
        """(Re)write map_data/fallen_flags_targets.csv: the top n open sections by log miles, keeping each one's status
        and notes; rows marked done or deferred earlier stay listed."""
        import csv
        old = self.targets()
        secs = self.flag_sections()
        rows, keys = [], set()
        for i, sec in enumerate(secs[:n]):
            rows.append(self._target_row(sec, i + 1, old.get(sec['key'])))
            keys.add(sec['key'])
        for k, r in old.items():
            if k not in keys and r.get('status') in ('done', 'deferred'):
                rows.append(r)
        path = os.path.join(self.dir, 'fallen_flags_targets.csv')
        with open(path + '.tmp', 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=self.TARGET_COLUMNS, extrasaction='ignore')
            w.writeheader()
            w.writerows(rows)
        os.replace(path + '.tmp', path)
        return len(rows)

    def set_target_status(self, sec: Dict, status: str, flag: str = '', certainty: str = '', note: str = ''):
        import csv
        path = os.path.join(self.dir, 'fallen_flags_targets.csv')
        rows = list(self.targets().values())
        hit = next((r for r in rows if r['key'] == sec['key']), None)
        if hit is None:
            hit = self._target_row(sec, len(rows) + 1)
            rows.append(hit)
        hit['status'] = status
        if flag:
            hit['flag'] = flag
        if certainty:
            hit['certainty'] = certainty
        if note:
            hit['note'] = note
        with open(path + '.tmp', 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=self.TARGET_COLUMNS, extrasaction='ignore')
            w.writeheader()
            w.writerows(rows)
        os.replace(path + '.tmp', path)

    def _load_joint(self):
        """map_data/joint_companies.csv: joint and terminal companies (code, name, owners "PRR;B&O", note). Their miles
        count in full for every owner (Washington Terminal miles are PRR miles and B&O miles)."""
        self._joint = {}
        for r in lk._read_csv(os.path.join(self.dir, 'joint_companies.csv'), ['code', 'name', 'owners', 'note']):
            if r['code']:
                self._joint[r['code']] = [x.strip() for x in r['owners'].split(';') if x.strip()]
                if r['name']:
                    FLAG_NAMES[r['code']] = r['name']
        return self._joint

    def joint_owners(self, code: str) -> List[str]:
        if self.__dict__.get('_joint') is None:
            self._load_joint()
        return self._joint.get(code, [])

    def flag_mileage(self, legs, fill: bool = False) -> Dict:
        """Miles on each fallen flag (c. 1950 owner) for a set of legs: {'rows': [{'code', 'name', 'miles' (every
        pass), 'unique' (each piece of track once), 'pct', 'joint' (joint companies included)}], 'identified', 'total',
        'pending', 'joint': [{'code', 'name', 'miles', 'owners'}]}. Map miles. A joint or terminal company's miles
        count in full for each of its owners (joint_companies.csv), so the rows can add up to more than the total."""
        cache = self.__dict__.setdefault('_own_cache', {})
        miles: Dict[str, float] = {}
        uniq: Dict[str, Dict[int, float]] = {}
        total = 0.0
        pending = 0
        fl = self.edge_flags()
        for l in legs:
            p = self.plan(l, lookup=False)
            hit = cache.get(l.leg_id)
            if p is not None and fill and (not hit or hit[0] != self._signature(l, p)):
                self.ownership(l)
                hit = cache.get(l.leg_id)
            if p is None or not hit or hit[0] != self._signature(l, p) or 'flags' not in hit[1]:
                pending += 1
                continue
            own = hit[1]
            if not own['routed']:
                continue
            for code, mi in own['flags'].items():
                miles[code] = miles.get(code, 0.0) + mi
                total += mi
            for e, mi in own['flag_edges'].items():
                code = self._flag_codes[fl[e]] if fl is not None else ''
                u = uniq.setdefault(code, {})
                if mi > u.get(e, 0.0):
                    u[e] = mi
        known = sum(v for k, v in miles.items() if k)
        joint = []
        for code in [k for k in miles if k and self.joint_owners(k)]:      # Washington Terminal miles are PRR miles
            owners = self.joint_owners(code)                                 # and B&O miles, in full
            joint.append({'code': code, 'name': FLAG_NAMES.get(code, code), 'miles': miles[code], 'owners': owners})
            for o in owners:
                miles[o] = miles.get(o, 0.0) + miles[code]
                u = uniq.setdefault(o, {})
                for e, mi in uniq.get(code, {}).items():
                    if mi > u.get(e, 0.0):
                        u[e] = mi
            del miles[code]
        rows = [{'code': k, 'name': FLAG_NAMES.get(k, k), 'miles': v, 'unique': sum(uniq.get(k, {}).values()),
                 'pct': 100.0 * v / total if total else 0.0,
                 'joint': [j['code'] for j in joint if k in j['owners']]} for k, v in miles.items() if k and v >= 0.5]
        rows.sort(key=lambda r: -r['miles'])
        return {'rows': rows, 'identified': known, 'total': total, 'pending': pending, 'joint': joint}

    def railroad_miles(self, legs, codes: List[str], fill: bool = True) -> Dict:
        """For a car's history: map miles of `legs` on each railroad in `codes`, counting a stretch for a railroad if it
        was that railroad's around 1950 (fallen_flags.csv) or that railroad owns it today (NARN). {'total', 'by':
        {code: miles}, 'pending'}."""
        cache = self.__dict__.setdefault('_own_cache', {})
        fl = self.edge_flags()
        net = self.load_net() if self.available() else None
        by = {c: 0.0 for c in codes}
        total = 0.0
        pending = 0
        for l in legs:
            p = self.plan(l, lookup=False)
            hit = cache.get(l.leg_id)
            if p is not None and fill and (not hit or hit[0] != self._signature(l, p)):
                self.ownership(l)
                hit = cache.get(l.leg_id)
            if p is None or not hit or hit[0] != self._signature(l, p) or 'edge_mi' not in hit[1]:
                pending += 1
                continue
            for e, mi in hit[1]['edge_mi']:
                total += mi
                a = net.attrs[net.eat[e]]
                owners = a[3] if len(a) > 3 and a[3] else a[2]
                flag = self._flag_codes[fl[e]] if fl is not None else ''
                jo = self.joint_owners(flag) if flag else []
                for c in codes:
                    if flag == c or c in jo or c in owners:
                        by[c] += mi
        return {'total': total, 'by': by, 'pending': pending}

    def heir_miles(self, legs, flags: List[str], skip_owners=(), fill: bool = True) -> Dict:
        """Map miles of `legs` on a later railroad made of several 1950 ones (the 1980s heir of a car's home road,
        e.g. Conrail = PRR + NYC + NH + ...): a stretch counts once if its 1950 flag is one of `flags`, or it was a joint
        company with an owner among them (Washington Terminal counts for the B&O). An approximation by grouping fallen
        flags. `skip_owners`: leave out track a railroad among these owns today (e.g. AMTK: the Northeast Corridor and
        Keystone line went to Amtrak, not Conrail, in 1976). {'total', 'miles', 'by': {flag: miles}, 'skipped',
        'pending'}."""
        cache = self.__dict__.setdefault('_own_cache', {})
        fl = self.edge_flags()
        net = self.load_net() if self.available() else None
        want = set(flags or [])
        skip = set(skip_owners or [])
        by: Dict[str, float] = {}
        total = got = skipped = 0.0
        pending = 0
        for l in legs:
            p = self.plan(l, lookup=False)
            hit = cache.get(l.leg_id)
            if p is not None and fill and (not hit or hit[0] != self._signature(l, p)):
                self.ownership(l)
                hit = cache.get(l.leg_id)
            if p is None or not hit or hit[0] != self._signature(l, p) or 'edge_mi' not in hit[1]:
                pending += 1
                continue
            for e, mi in hit[1]['edge_mi']:
                total += mi
                flag = self._flag_codes[fl[e]] if fl is not None else ''
                if not flag or not (flag in want or want & set(self.joint_owners(flag))):
                    continue
                if skip:
                    a = net.attrs[net.eat[e]]
                    owners = a[3] if len(a) > 3 and a[3] else a[2]
                    if skip & set(owners):
                        skipped += mi
                        continue
                got += mi
                by[flag] = by.get(flag, 0.0) + mi
        return {'total': total, 'miles': got, 'by': by, 'skipped': skipped, 'pending': pending}

    def owned_miles(self, legs, marks: List[str], fill: bool = True) -> Dict:
        """Map miles of `legs` on track one of `marks` OWNS today (NARN owner; trackage rights don't count, and a
        piece with no owner recorded falls back to its rights holders, as in railroad_miles). Each piece counts once.
        For a car's modern successor (e.g. CSX: marks CSXT). {'total', 'miles', 'by': {mark: miles}, 'pending'}."""
        cache = self.__dict__.setdefault('_own_cache', {})
        net = self.load_net() if self.available() else None
        want = set(marks or [])
        by: Dict[str, float] = {}
        total = got = 0.0
        pending = 0
        for l in legs:
            p = self.plan(l, lookup=False)
            hit = cache.get(l.leg_id)
            if p is not None and fill and (not hit or hit[0] != self._signature(l, p)):
                self.ownership(l)
                hit = cache.get(l.leg_id)
            if p is None or not hit or hit[0] != self._signature(l, p) or 'edge_mi' not in hit[1]:
                pending += 1
                continue
            for e, mi in hit[1]['edge_mi']:
                total += mi
                a = net.attrs[net.eat[e]]
                owners = a[3] if len(a) > 3 and a[3] else a[2]
                mine = [o for o in owners if o in want]
                if mine:
                    got += mi
                    by[mine[0]] = by.get(mine[0], 0.0) + mi
        return {'total': total, 'miles': got, 'by': by, 'pending': pending}

    def rare_mileage(self, legs, fill: bool = False) -> Dict:
        """Rare mileage for a set of legs (a trip, a person's career): map miles on track with no Amtrak service
        (NARN's passenger code isn't A or B). {'total' (counting every time), 'unique' (each piece of track once: the
        most of it any leg used), 'legs' (legs with some), 'pending' (not worked out yet), 'unrouted'}. Reads only
        what warm_ownership has worked out, like owner_board; fill=True works out any leg not done yet on the spot
        (about 12 ms a leg), so only legs that can't be placed on the map stay pending."""
        cache = self.__dict__.setdefault('_own_cache', {})
        total, uniq = 0.0, {}
        n = pending = unrouted = 0
        for l in legs:
            p = self.plan(l, lookup=False)
            hit = cache.get(l.leg_id)
            if p is not None and fill and (not hit or hit[0] != self._signature(l, p)):
                self.ownership(l)
                hit = cache.get(l.leg_id)
            if p is None or not hit or hit[0] != self._signature(l, p):
                pending += 1
                continue
            own = hit[1]
            if not own['routed']:
                unrouted += 1
                continue
            if own.get('rare', 0) > 0.05:
                n += 1
            total += own.get('rare', 0.0)
            for e, mi in own.get('rare_edges', {}).items():
                if mi > uniq.get(e, 0.0):
                    uniq[e] = mi
        return {'total': total, 'unique': sum(uniq.values()), 'legs': n, 'pending': pending, 'unrouted': unrouted}

    def warm_ownership(self) -> int:
        """Work out track ownership for every leg not yet done (MapWorker runs this in the background)."""
        n = 0
        cache = self.__dict__.setdefault('_own_cache', {})
        for l in list(self.log.legs):
            p = self.plan(l, lookup=False)
            if p is None:
                continue
            hit = cache.get(l.leg_id)
            if not hit or hit[0] != self._signature(l, p):
                self.ownership(l)
                n += 1
        return n

    def network_marks(self) -> List[Tuple[str, str]]:
        """Every reporting mark in the rail network, with its railroad's name where known: [(mark, label)]."""
        names = self.mark_names()
        marks = sorted(self.load_net().marks) if self.available() else []
        return [(m, f'{names[m]} ({m})' if m in names and names[m] != m else m) for m in marks]

    def mark_names(self) -> Dict[str, str]:
        """Reporting mark -> railroad name, for showing whose track it is. Add more in log_config.json "mark_names"."""
        names = dict(MARK_NAMES)
        for op, marks in self.operator_table().items():
            if len(marks) == 1:
                names.setdefault(marks[0], op)
        names.update(self.log.config.get('mark_names', {}))
        return names

    def ensure(self, legs, progress=None) -> int:
        """Route every leg that needs it. Returns how many were (re)routed."""
        n = 0
        for i, l in enumerate(legs):
            before = self.routes.get(l.leg_id, {}).get('sig')
            r = self.route(l)
            if r and r.get('sig') != before:
                n += 1
            if progress:
                progress(i + 1, len(legs))
        found = 0
        for l in list(self.log.legs):                  # Waypoint studio points, so they can be measured and drawn
            for tp in l.timing_points:
                if tp.name and self.steer_point(tp.name, lookup=False) is None and tp.name not in self.failed:
                    if self.steer_point(tp.name, lookup=True):
                        found += 1
        if found:
            self.version += 1
        live = {l.leg_id for l in self.log.legs}
        stale = [k for k in self.routes if k not in live]
        if stale:
            with self.lock:
                for k in stale:
                    self.routes.pop(k, None)
                self._write_json('routes.json', self.routes)
        return n

    def mileage_note(self, leg, r: Optional[Dict]) -> Tuple[str, str]:
        """(status, text): status is 'ok', 'check', 'straight' or 'unplaced'."""
        if r is None:
            missing = [n for n in self.points_of(leg) if self.place(n, lookup=False) is None]
            return 'unplaced', 'not placed yet: ' + ', '.join(missing) if missing else 'not routed yet'
        if not r.get('routed'):
            return 'straight', 'no track route found: drawn as a straight line'
        try:
            logged = float(leg.miles)
        except ValueError:
            return 'ok', ''
        diff = r['miles'] - logged
        if abs(diff) > max(8.0, 0.12 * logged):
            return 'check', f'map route {r["miles"]:,.0f} mi vs {logged:,.0f} logged'
        return 'ok', ''

    def issues(self) -> List[Dict]:
        """Warnings for the Problems page, from saved routes only (never routes anything itself)."""
        out = []
        for l in self.log.legs:
            r = self.route(l, lookup=False)
            st, text = self.mileage_note(l, r)
            if r and r.get('steer_errors'):
                for e in r['steer_errors']:
                    out.append({'level': 'warn', 'leg': l.leg_id, 'fix': None, 'field': 'map_via',
                                'message': f'Map steering: {e}'})
            if st == 'check':
                out.append({'level': 'info', 'leg': l.leg_id, 'fix': None, 'field': 'miles',
                            'message': f'Maps tab: the track route found is {r["miles"]:,.0f} mi, but the log '
                                       f'says {lk.fmt_miles(l.miles)} mi. A miles typo, or a route the map can’t '
                                       f'guess? Steer it with hidden map waypoints.'})
        return out

    # ---------------------------------------------------------------- drawing
    # ---- short switches: a car left at one spot in town and picked up at another
    def leg_end(self, leg: 'lk.Leg', which: str, lookup: bool = False) -> Optional[Tuple[str, float, float, str]]:
        """Where a leg really starts ('o') or ends ('d') on the map: its `start:` / `end:` steering point when it has
        one, else the logged place. (label, lon, lat, source); None when not placed yet."""
        key = 'start' if which == 'o' else 'end'
        for it in parse_steer(getattr(leg, 'map_via', '')):
            if it['kind'] == key:
                c = self.steer_point(it['text'], lookup=lookup)
                if c:
                    return it['text'], c[0], c[1], c[2]
                break
        name = leg.o.name if which == 'o' else leg.d.name
        c = self.place(name, lookup=lookup)
        return (name, c[0], c[1], c[2]) if c else None

    def whole_city(self, a_name: str, a_end, b_name: str, b_end) -> bool:
        """Is one end a saved place that counts as the other end's city (places.json "counts_as")? Then a move
        between them isn't a short switch worth asking about."""
        def cities(name, end):
            out = {lk.place_key(name)}
            for n in (name, end[0] if end else ''):
                c = self.counts_as(n)
                if c:
                    out.add(lk.place_key(c))
            return out, any(self.counts_as(n) for n in (name, end[0] if end else ''))
        ca, ta = cities(a_name, a_end)
        cb, tb = cities(b_name, b_end)
        return (ta or tb) and bool(ca & cb)

    def switch_route(self, a: Tuple[float, float], b: Tuple[float, float]) -> Dict:
        """The likely track route between two points (shortest over the rail network): {'miles', 'over_track',
        'line', 'pieces', 'owners', 'coverage', 'likely', 'lines'} (owners etc. as ownership() gives them)."""
        straight = _hav(a[0], a[1], b[0], b[1])
        key = (round(a[0], 5), round(a[1], 5), round(b[0], 5), round(b[1], 5))
        cache = self.__dict__.setdefault('_switch_cache', {})
        if key in cache:
            return cache[key]
        out = {'miles': straight * 1.3, 'over_track': False, 'line': [[a[0], a[1]], [b[0], b[1]]], 'pieces': [],
               'owners': [], 'coverage': [], 'likely': [], 'lines': []}
        if self.available():
            with self.lock:
                net = self.load_net()
                w = self.__dict__.get('_switch_w') or net.weights(False, None)
                self._switch_w = w
                sa, sb = self._together([a, b], [self.snap_point(net, a[0], a[1]), self.snap_point(net, b[0], b[1])])
                if sa and sb and sa[3] < 3 and sb[3] < 3:
                    res = net.path(sa, sb, w, with_edges=True)
                    if res and res[0] <= max(3 * straight, straight + 10):
                        summ = self._summarise(res[0], True, res[2], net)
                        lines: Dict[str, float] = {}
                        for g in summ['owners']:
                            for n, mi in g['lines']:
                                lines[n] = lines.get(n, 0.0) + mi
                        out.update(summ)
                        out.update(miles=res[0] + sa[3] + sb[3], over_track=True,
                                   line=[[round(x, 5), round(y, 5)] for x, y in res[1]],
                                   lines=sorted(lines.items(), key=lambda kv: -kv[1]))
        cache[key] = out
        return out

    def switch_svg(self, row: Dict, width: int = 460, height: int = 300) -> str:
        """A small map of a short switch's likely route: every track nearby, the route in its owners' colours,
        both ends named."""
        rt = row.get('route') or {}
        line = rt.get('line') or []
        if len(line) < 2:
            return ''
        lons = [p_[0] for p_ in line]
        lats = [p_[1] for p_ in line]
        cy = (min(lats) + max(lats)) / 2
        kx = math.cos(math.radians(cy))
        pad = 0.012
        x0, x1 = min(lons) - pad / kx, max(lons) + pad / kx
        y0, y1 = min(lats) - pad, max(lats) + pad
        top, side = 34, 14
        s_ = min((width - 2 * side) / ((x1 - x0) * kx), (height - top - side) / (y1 - y0))
        ox = side + ((width - 2 * side) - (x1 - x0) * kx * s_) / 2
        oy = top + ((height - top - side) - (y1 - y0) * s_) / 2

        def P(lon, lat):
            return ox + (lon - x0) * kx * s_, oy + (y1 - lat) * s_

        def path_d(seq, close=False, tol=0.6, min_len=0.0):
            pts = [P(lon, lat) for lon, lat in seq]
            out_, last = [], None
            for x, y in pts:
                if last is not None and abs(x - last[0]) < tol and abs(y - last[1]) < tol:
                    continue
                out_.append(f'{"M" if last is None else "L"}{x:.1f},{y:.1f}')
                last = (x, y)
            return ''.join(out_) if len(out_) > 1 else ''
        esc = lambda t: (str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
                         .replace('"', '&quot;'))
        o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
             f'height="{height}" font-family="Helvetica Neue, Helvetica, Arial, sans-serif">',
             f'<rect width="{width}" height="{height}" fill="#f4f1ea"/>']
        if self.available():
            main, minor = self._track_in_view([(x0, y0), (x1, y1)], path_d)
            o.append(f'<path d="{minor}" fill="none" stroke="#ddd6c8" stroke-width="0.7"/>')
            o.append(f'<path d="{main}" fill="none" stroke="#c4bba6" stroke-width="1.1"/>')
        owners = rt.get('owners') or []
        colour = {g['marks']: g['colour'] for g in owners}
        pieces = rt.get('pieces') or [['?', line]]
        for key, piece in pieces:
            d = path_d(piece, tol=0.3)
            o.append(f'<path d="{d}" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" '
                     f'stroke-linejoin="round"/>')
        for key, piece in pieces:
            d = path_d(piece, tol=0.3)
            o.append(f'<path d="{d}" fill="none" stroke="{colour.get(key, OWNER_OTHER)}" stroke-width="4" '
                     f'stroke-linecap="round" stroke-linejoin="round"><title>{esc(key)}</title></path>')
        for (lon, lat), label in ((line[0], row.get('from_spot', '')), (line[-1], row.get('to_spot', ''))):
            x, y = P(lon, lat)
            o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#222" stroke="#fff" stroke-width="1.5"/>')
            anchor = 'start' if x < width * 0.6 else 'end'
            dx = 8 if anchor == 'start' else -8
            o.append(f'<text x="{x + dx:.1f}" y="{y - 7:.1f}" font-size="11.5" text-anchor="{anchor}" fill="#222" '
                     f'stroke="#f4f1ea" stroke-width="3" paint-order="stroke">{esc(label.split(",")[0])}</text>')
        o.append(f'<rect width="{width}" height="{top - 6}" fill="#fff" opacity="0.9"/>')
        lx = side
        for g in owners[:4]:
            label = f'{g["name"]} {g["miles"]:.1f} mi'
            o.append(f'<line x1="{lx}" y1="15" x2="{lx + 18}" y2="15" stroke="{g["colour"]}" stroke-width="4" '
                     f'stroke-linecap="round"/><text x="{lx + 23}" y="19" font-size="11" fill="#333">{esc(label)}</text>')
            lx += 23 + 6 * len(label) + 14
        o.append('</svg>')
        return ''.join(o)

    def switch_distance(self, a: Tuple[float, float], b: Tuple[float, float]) -> Tuple[float, bool]:
        """(miles, over_track) between two points (see switch_route)."""
        r = self.switch_route(a, b)
        return r['miles'], r['over_track']

    def short_switches(self, lookup: bool = False) -> List[Dict]:
        """Every short switch, oldest first. Each: the legs either side, the cars, both places and how they were
        placed, track and straight miles, a time guess, the time available, the layover between the legs,
        suggested passengers and service, and status: 'open', 'no_leg' (you decided) or 'unplaced'."""
        cfg = self.log.config
        lo = float(cfg.get('short_switch_min_miles', 0.25))
        hi = float(cfg.get('short_switch_max_miles', 30))
        mph = float(cfg.get('short_switch_mph', 10)) or 10.0
        setup = float(cfg.get('short_switch_setup_minutes', 10))
        lays = {(x.from_leg, x.to_leg): x for x in self.log.layovers()}
        switching = [x for x in self.log.services() if re.search(r'\bswitch', x, re.I)]
        out = []
        for p in self.log.switch_pairs(same_names=True):
            a, b = p['a'], p['b']
            ea, eb = self.leg_end(a, 'd', lookup), self.leg_end(b, 'o', lookup)
            if self.whole_city(a.d.name, ea, b.o.name, eb):
                continue                         # e.g. Washington Union Station <-> The Barn: counted as one place
            same_name = lk._norm(a.d.name) == lk._norm(b.o.name)
            if same_name and not (ea and eb):
                continue                         # written alike and not placed: nothing to measure
            fa = ea[1:] if ea else None
            fb = eb[1:] if eb else None
            gap = int(round((b.dep - a.arr).total_seconds() / 60))
            lay = lays.get((a.leg_id, b.leg_id))
            aboard = list(lay.continuing) if lay else [x for x in self.log.people(a) if x in set(self.log.people(b))]
            credited = lay.credited if lay else []
            ops = []
            for l in (a, b):
                op = self.log.operator_of(l)
                if op not in ops:
                    ops.append(op)
            services = list(dict.fromkeys([f'{op} Switching' for op in ops] + switching))
            cars = p['cars']
            consist = '' if not (a.consist or b.consist) and cars == self.log.cars_of(b) else ''.join(cars)
            row = {'a': a, 'b': b, 'key': f'{a.leg_id}>{b.leg_id}', 'cars': cars, 'consist': consist,
                   'from': a.d.name, 'to': b.o.name, 'from_src': fa[2] if fa else '', 'to_src': fb[2] if fb else '',
                   'from_spot': ea[0] if ea else a.d.name, 'to_spot': eb[0] if eb else b.o.name,
                   'ops': ops, 'route': None, 'map_via': '',
                   'gap': gap, 'layover': lay, 'counted': bool(lay and lay.counts), 'aboard': aboard,
                   'credited': credited, 'services': services, 'service': services[0],
                   'mph': mph, 'setup': setup}
            dec = self.log.switch_decision(a, b)
            row['decision'] = dec
            if not fa or not fb:
                if not lk.same_place(a.d.name, b.o.name, cfg.get('same_place', [])):
                    continue                     # somewhere else entirely: a gap in the car's whereabouts
                missing = [n for n, c in ((a.d.name, fa), (b.o.name, fb)) if not c]
                row.update(status='unplaced', straight=None, miles=None, over_track=False, guess=None,
                           note='not placed on the map yet: ' + ', '.join(missing))
                out.append(row)
                continue
            straight = _hav(fa[0], fa[1], fb[0], fb[1])
            if straight < lo or straight > hi:
                continue                         # the same spot written two ways, or not a short move
            rt = self.switch_route(fa[:2], fb[:2])
            miles, over_track = rt['miles'], rt['over_track']
            guess = max(5, int(round((setup + miles / mph * 60) / 5.0)) * 5)      # to the nearest 5 mins
            # who would run it: each leg's railroad, scored by how much of the route it may use; then anyone with
            # rights over most of it. The best-placed comes first in the suggested services.
            row['candidates'], services = self.switch_operators(ops, rt, services)
            row.update(services=services, service=services[0], route=rt)
            # the new leg's hidden map ends, when a leg's map end differs from what it writes
            steer = []
            if ea and ea[0] != a.d.name:
                steer.append(f'start: {ea[0]}')
            if eb and eb[0] != b.o.name:
                steer.append(f'end: {eb[0]}')
            row['map_via'] = '; '.join(steer)
            row.update(status='no_leg' if dec and dec.get('decision') == 'no_leg' else 'open',
                       straight=straight, miles=miles, over_track=over_track, guess=guess, note='',
                       minutes=max(1, min(guess, gap)) if gap > 0 else guess,
                       suggest_miles=max(1, int(round(miles))),
                       suggest_passengers=lk.build_manifest(self.log.order_names(credited)) if credited else 'EMPTY')
            out.append(row)
        return out

    def switch_operators(self, ops: List[str], rt: Dict, services: List[str]) -> Tuple[List[Dict], List[str]]:
        """Who would run a switching move over route `rt`: the legs' railroads (`ops`) scored by how much of the route
        they may use, plus anyone with rights over most of it. -> (candidates, services with the best first)."""
        cover = {r_['mark']: r_['pct'] for r_ in rt['coverage']}
        table = self.operator_table()
        cand = []
        for op in ops:
            marks = table.get(op) or []
            cand.append((max([cover.get(m_, 0.0) for m_ in marks] or [0.0]), op))
        names = self.mark_names()
        known = {m_ for op in ops for m_ in (table.get(op) or [])}
        for r_ in rt['likely']:
            if r_['mark'] not in known:
                nm = next((op for op, ms in table.items() if ms and ms[0] == r_['mark']), names.get(r_['mark'], r_['mark']))
                cand.append((r_['pct'], nm))
        # the legs' own railroads first when they may run over most of the route; then others who may;
        # then the legs' railroads that may use less of it
        legs_ops = set(ops)
        cand.sort(key=lambda t: (0 if t[1] in legs_ops and t[0] > 50 else 1 if t[0] > 50 else 2, -t[0]))
        candidates = [{'operator': op, 'pct': pct, 'leg': op in legs_ops} for pct, op in cand]
        return candidates, list(dict.fromkeys([f'{op} Switching' for _, op in cand] + services))

    # ---------------------------------------------------------------- Barn shuttles (owner, 6 Dec 2026)
    def barn_settings(self) -> Dict:
        cfg = dict(BARN_DEFAULTS)
        cfg.update(self.log.config.get('barn_shuttle') or {})
        return cfg

    def barn_shuttles(self, lookup: bool = False) -> List[Dict]:
        """Whenever a car spends min_hours (24) or more in Washington between two legs, hidden legs that take it from
        where the arriving leg leaves it to The Barn (after_minutes after it arrives), and from The Barn to where the
        next leg picks it up (arriving before_minutes before that leg leaves). Cars arriving together go to The Barn
        together (one 'out' per arriving leg), cars leaving together come back together (one 'back' per leaving leg).
        No half where that leg already ends / starts at The Barn. Shuttles already added are left out of the cars'
        tracks when finding the stays, so a stay keeps its proposals (shown as added).
        Each row: key ('out:L097' / 'back:L098'), half, a / b (the legs either side), anchor (the leg it goes with),
        cars, consist, fields (the leg ready to add), miles, minutes, service(s), gap, status 'open' / 'added' /
        'no_leg', leg (the added leg, when added)."""
        st = self.barn_settings()
        city = lk.place_key(st['city'])
        barn_steer = st['barn']
        bp = self.steer_point(barn_steer, lookup=lookup)
        if not bp:
            return []
        mph = float(self.log.config.get('short_switch_mph', 10)) or 10.0
        setup = float(self.log.config.get('short_switch_setup_minutes', 10))
        min_gap = float(st['min_hours']) * 60
        added_ids = self.log.barn_shuttle_ids()
        switching = [x for x in self.log.services() if re.search(r'\bswitch', x, re.I)]

        def in_city(name: str, end) -> bool:
            if lk.place_key(self.log.city_of(name)) == city:
                return True
            return bool(end and self.counts_as(end[0]) and lk.place_key(self.counts_as(end[0])) == city)

        def at_barn(end) -> bool:
            if not end:
                return False
            if lk._norm(end[0]).startswith(lk._norm(barn_steer)):
                return True
            return _hav(end[1], end[2], bp[0], bp[1]) < 0.25

        outs: Dict[str, Dict] = {}
        backs: Dict[str, Dict] = {}
        for code, legs in self.log.car_tracks().items():
            legs = [l for l in legs if l.leg_id not in added_ids]
            for a, b in zip(legs, legs[1:]):
                if a.arr is None or b.dep is None:
                    continue
                gap = (b.dep - a.arr).total_seconds() / 60
                if gap < min_gap:
                    continue
                ea, eb = self.leg_end(a, 'd', lookup), self.leg_end(b, 'o', lookup)
                if not (in_city(a.d.name, ea) and in_city(b.o.name, eb)):
                    continue
                if not at_barn(ea):
                    outs.setdefault(a.leg_id, {'a': a, 'b': b, 'end': ea, 'cars': [], 'gap': gap})['cars'].append(code)
                if not at_barn(eb):
                    backs.setdefault(b.leg_id, {'a': a, 'b': b, 'end': eb, 'cars': [], 'gap': gap})['cars'].append(code)

        by_key = {r['key']: r for r in self.log.barn_rows}
        legs_by_id = {l.leg_id: l for l in self.log.legs}
        written = st['city']
        out_rows = []
        for half, groups in (('out', outs), ('back', backs)):
            for lid, g in groups.items():
                a, b, end = g['a'], g['b'], g['end']
                anchor = a if half == 'out' else b
                order = self.log.cars_of(anchor)
                cars = sorted(g['cars'], key=lambda c: order.index(c) if c in order else 99)
                spot = end[0] if end else (a.d.name if half == 'out' else b.o.name)
                pt = end[1:3] if end else None
                rt = self.switch_route(pt, bp[:2]) if (pt and half == 'out') else \
                    self.switch_route(bp[:2], pt) if pt else None
                miles = rt['miles'] if rt else 3.0
                minutes = max(5, int(round((setup + miles / mph * 60) / 5.0)) * 5)
                op = self.log.operator_of(anchor)
                if rt:
                    _cand, services = self.switch_operators([op], rt, [f'{op} Switching'] + switching)
                else:
                    services = list(dict.fromkeys([f'{op} Switching'] + switching))
                if half == 'out':
                    start = a.arr + timedelta(minutes=float(st['after_minutes']))
                    o_name, d_name = a.d.name, written
                    steer = ([f'start: {spot}'] if end and spot != a.d.name else []) + [f'end: {barn_steer}']
                else:
                    start = b.dep - timedelta(minutes=float(st['before_minutes']) + minutes)
                    o_name, d_name = written, b.o.name
                    steer = [f'start: {barn_steer}'] + ([f'end: {spot}'] if end and spot != b.o.name else [])
                fields = self.log.switch_leg_fields(a, b, start, minutes, max(1, int(round(miles))), 'EMPTY',
                                                    services[0], ''.join(cars), origin_name=o_name,
                                                    dest_name=d_name, map_via='; '.join(steer), hidden=True)
                key = f'{half}:{lid}'
                rec = by_key.get(key)
                status, leg = 'open', None
                if rec and rec['status'] == 'added' and rec['leg_id'] in legs_by_id:
                    status, leg = 'added', legs_by_id[rec['leg_id']]
                elif rec and rec['status'] == 'no_leg':
                    status = 'no_leg'
                out_rows.append({'key': key, 'half': half, 'a': a, 'b': b, 'anchor': anchor, 'cars': cars,
                                 'consist': ''.join(cars), 'spot': spot, 'fields': fields, 'miles': miles,
                                 'over_track': bool(rt and rt['over_track']), 'minutes': minutes,
                                 'services': services, 'service': services[0], 'gap': int(round(g['gap'])),
                                 'start': start, 'status': status, 'leg': leg, 'record': rec})
        out_rows.sort(key=lambda r: (r['start'].astimezone(timezone.utc), 0 if r['half'] == 'out' else 1))
        return out_rows

    def trip_for_scope(self, scope: str) -> Optional[Dict]:
        """'trip:L058' -> the trip that starts with L058 (or, if trips changed, the one holding L058)."""
        key = scope.split(':', 1)[1]
        trips = self.log.trips()
        for t in trips:
            if t['first'].leg_id == key or t['id'] == key:
                return t
        for t in trips:
            if any(l.leg_id == key for l in t['legs']):
                return t
        return None

    def trip_scopes(self) -> List[Tuple[str, str]]:
        """(scope, label) for every trip, newest first: for the Maps tab's picker."""
        out = []
        for t in reversed(self.log.trips()):
            out.append((f'trip:{t["first"].leg_id}', self.month_label(f'trip:{t["first"].leg_id}', t)))
        return out

    def flag_label(self, code: str) -> str:
        """A fallen flag's name for legends (FLAG_LEGEND, log_config.json "flag_legend_names"), else its code."""
        if not code:
            return 'not identified'
        return {**FLAG_LEGEND, **(self.log.config.get('flag_legend_names') or {})}.get(code, code)

    def mark_label(self, mark: str, name: str) -> str:
        """A track owner's name for legends: MARK_LEGEND (log_config.json "mark_legend_names"), else its name."""
        return {**MARK_LEGEND, **(self.log.config.get('mark_legend_names') or {})}.get(mark, name)

    def is_terminal(self, code: str, name: str = '') -> bool:
        """A terminal, union-station, connecting or belt railroad: left out of map legends."""
        extra = {str(x) for x in (self.log.config.get('terminal_railroads') or [])}
        return code in TERMINAL_RAILROADS or code in extra or (bool(name) and name in extra)

    def _legend_cut(self, rows: List[Dict]) -> List[Dict]:
        """rows: [{'key', 'name', 'colour', 'miles', 'label', ...}] biggest first. Sets each row's 'pct' (of the
        miles shown) and 'why' ('' when it goes in the legend; else the exclusion reason).
        Primary rule: any railroad (including terminal railroads) with > 1% of the miles shown AND > 50 mi goes in
        the legend. If that would leave 2 or fewer roads in the legend, falls back to the classic rule (no terminal
        railroads, >= 3% of the miles shown, >= 5 mi); if nothing would still be left, the biggest railroad that
        isn't a terminal stays in (or the biggest of all)."""
        cfg = self.log.config
        big_share = float(cfg.get('legend_big_share', LEGEND_BIG_SHARE))
        big_mi = float(cfg.get('legend_big_miles', LEGEND_BIG_MILES))
        big_min_items = int(cfg.get('legend_big_min_items', LEGEND_BIG_MIN_ITEMS))
        min_share = float(cfg.get('legend_min_share', LEGEND_MIN_SHARE))
        min_mi = float(cfg.get('legend_min_miles', LEGEND_MIN_MILES))
        total = sum(r['miles'] for r in rows) or 1.0
        for r in rows:
            r['pct'] = 100.0 * r['miles'] / total
            r['terminal'] = bool(r['key']) and self.is_terminal(r['key'], r.get('name', ''))

        big_keep = [r for r in rows if (r['miles'] / total > big_share and r['miles'] > big_mi)]
        if len(big_keep) >= big_min_items:
            self._last_cut_rule = 'big'
            for r in rows:
                low_mi = r['miles'] <= big_mi
                low_sh = r['miles'] / total <= big_share
                if not low_mi and not low_sh:
                    r['why'] = ''
                elif low_mi and low_sh:
                    r['why'] = f'≤ {100 * big_share:g}% & ≤ {big_mi:g} mi'
                elif low_mi:
                    r['why'] = f'≤ {big_mi:g} mi'
                else:
                    r['why'] = f'≤ {100 * big_share:g}%'
            return rows

        self._last_cut_rule = 'classic'
        for r in rows:
            r['why'] = ('terminal' if r['terminal'] else f'under {min_mi:g} mi' if r['miles'] < min_mi
                        else f'under {100 * min_share:g}%' if r['miles'] / total < min_share else '')
        if rows and not any(not r['why'] for r in rows):
            keep = next((r for r in rows if not r['terminal']), rows[0])
            keep['why'] = ''
        return rows

    def legs_for(self, month: Optional[str]) -> List['lk.Leg']:
        """month: None or 'all' for everything, 'YYYY-MM', 'trip:<first leg>', 'leg:<leg>' or 'person:<name>'
        (every leg they rode: a career map)."""
        if not month or month == 'all':
            return list(self.log.legs)
        if month.startswith('find:'):                 # a search of the finder's
            import finder
            want = set(finder.scope_legs(self.log, month))
            return [l for l in self.log.legs if l.leg_id in want]
        if month.startswith('person:'):
            who = month[7:]
            return [l for l in self.log.legs if who in self.log.people(l)]
        if month.startswith('trip:'):
            t = self.trip_for_scope(month)
            return list(t['legs']) if t else []
        if month.startswith('leg:'):
            return [l for l in self.log.legs if l.leg_id == month[4:]]
        if month.startswith('legs:'):                 # an explicit set: 'legs:L001,L002' (post headers)
            want = {x.strip() for x in month[5:].split(',') if x.strip()}
            return [l for l in self.log.legs if l.leg_id in want]
        out = []
        for l in self.log.legs:
            d = lk.parse_date(l.date)
            if f'{d.year}-{d.month:02d}' == month:
                out.append(l)
        return out

    def month_label(self, month: Optional[str], trip: Optional[Dict] = None, short: bool = False) -> str:
        """short: for a map's title (a trip's name or number and dates, not its whole route)."""
        if not month or month == 'all':
            return 'All months'
        if month.startswith('trip:'):
            t = trip or self.trip_for_scope(month)
            if not t:
                return 'Trip (no longer in the log)'
            d0, d1 = lk.parse_date(t['first'].date), lk.parse_date(t['last'].date)
            when = d0.strftime('%-d %b %Y') if d0 == d1 else f'{d0.strftime("%-d %b")} – {d1.strftime("%-d %b %Y")}'
            name = t.get('name') or ('' if short else ' → '.join(t['places'][:4]) + (' …' if len(t['places']) > 4 else ''))
            return f'Trip {t["id"]} · {name} · {when}' if name else f'Trip {t["id"]} · {when}'
        if month.startswith('leg:'):
            return month[4:]
        if month.startswith('legs:'):
            return 'Chosen legs'
        if month.startswith('find:'):
            import finder
            return finder.scope_words(self.log, month)
        if month.startswith('person:'):
            return f'{month[7:]} · every ride'
        y, m = month.split('-')
        return f'{["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"][int(m) - 1]} {y}'

    # Which places a map names (owner, 27 Dec 2026: "a rule for when maps should stop labeling waypoints and stop labeling non-hub leg-end points"). It goes by what
    # is in view, so zooming in brings the names back. First the waypoints go, once fewer than VIA_FIT of them would have room for theirs (their circles too: without
    # a name they say nothing). Then the ends of legs, on a map with more than ENDS_MANY of them where fewer than ENDS_FIT would have room: only the hubs keep
    # theirs, and the others' dots shrink. The hubs are named whatever else is there.
    VIA_FIT, ENDS_FIT, ENDS_MANY = 0.6, 0.85, 12

    def hubs(self) -> List[str]:
        """config "map_hubs", else the home cities and New York."""
        got = self.log.config.get('map_hubs')
        return list(got) if got else list(dict.fromkeys([*(self.log.config.get('home_cities') or ['Philadelphia, PA', 'Washington, DC']), 'New York, NY']))

    def _name_places(self, visits: Dict[str, int], where: Dict, vias: Dict, frame: Tuple, keep: Iterable[str] = (),
                     called: Optional[Dict[str, str]] = None) -> Tuple[List[str], List[str]]:
        """(dots, labels) of the places legs start and end (visits, where: name -> x, y) and the waypoints. keep: named like the hubs.
        called: waypoints that go by another name (their masks)."""
        called = called or {}
        from html import escape as esc
        x0, y0, x1, y1 = frame
        seen = lambda p: x0 <= p[0] <= x1 and y0 <= p[1] <= y1
        order = sorted(visits, key=lambda k: -visits[k])
        first = [k for k in order if k in set(self.hubs()) and seen(where[k])] or [k for k in order if seen(where[k])][:3]        # no hub in view: the busiest
        first += [k for k in order if k in set(keep) and k not in first and seen(where[k])]
        rad = lambda k: min(6.5, 2.6 + 0.8 * math.sqrt(visits[k]))
        dot = lambda x, y, r=4.0: (x - r, y - r, x + r, y + r)

        def spots(text: str, x: float, y: float, r: float, fs: float, wide: float, below: float = 3, more: bool = False):
            """Where its name could stand, the best first: (x, y, anchor, box)."""
            tw = wide * fs * len(text)
            out = [(x + r + 3, y + fs * 0.35, 'start'), (x - r - 3, y + fs * 0.35, 'end'), (x, y - r - 4, 'middle'), (x, y + r + fs + 1, 'middle')]
            if more:
                out[1:1] = [(x + r + 2, y - r + 1, 'start'), (x + r + 2, y + r + fs * 0.6, 'start')]
                out += [(x - r - 2, y - r + 1, 'end'), (x - r - 2, y + r + fs * 0.6, 'end')]
            for bx, by, anchor in out:
                left = bx if anchor == 'start' else bx - tw if anchor == 'end' else bx - tw / 2
                box = (left - 1, by - fs * (0.8 if more else 1), left + tw + 1, by + below)
                if box[0] >= x0 and box[2] <= x1 and box[1] >= y0 and box[3] <= y1:
                    yield bx, by, anchor, box
        clear = lambda b, boxes: all(b[2] < q[0] or b[0] > q[2] or b[3] < q[1] or b[1] > q[3] for q in boxes)
        write = lambda text, s_, fs, extra='': f'<text x="{s_[0]:.1f}" y="{s_[1]:.1f}" text-anchor="{s_[2]}" font-size="{fs}"{extra}>{esc(text)}</text>'

        def put(text: str, x: float, y: float, r: float, fs: float, boxes: List, wide: float, extra: str = '') -> str:
            for s_ in spots(text, x, y, r, fs, wide):
                if clear(s_[3], boxes):
                    boxes.append(s_[3])
                    return write(text, s_, fs, extra)
            return ''

        def hub_names(fs: float) -> Dict[str, Tuple]:
            """A spot for every one of `first`, found for all together: one after another, two would shut a third out between them."""
            choice = {k: list(spots(k.split(',')[0], *where[k], rad(k), fs, 0.58, 1, True)) for k in first}
            for around in ([dot(*where[k], rad(k) - 0.5) for k in first], []):       # clear of their dots, or else only of one another
                best, left = {}, [4000]

                def go(i: int, got_: Dict):
                    nonlocal best
                    left[0] -= 1
                    if len(got_) > len(best):
                        best = dict(got_)
                    if i == len(first) or left[0] < 0 or len(got_) + len(first) - i <= len(best):
                        return
                    for s_ in choice[first[i]]:
                        if clear(s_[3], around + [v[3] for v in got_.values()]):
                            go(i + 1, {**got_, first[i]: s_})
                    go(i + 1, got_)
                go(0, {})
                if len(best) == len(first):
                    break
            return best

        def lay(ends: bool, ways: bool) -> Tuple[List[str], int, List[str], int]:
            """The labels: (hubs and ends, how many of the ends got one, waypoints, how many of them)."""
            fs = 11.5 if ends else 12.5
            at = hub_names(fs)                                       # the hubs go first, and give way only to one another
            top_ = [write(k.split(',')[0], s_, fs, '' if ends else ' font-weight="600"') for k, s_ in at.items()]
            if not ends:
                return top_, 0, [], 0
            boxes = [dot(*where[k], rad(k)) for k in first] + [s_[3] for s_ in at.values()] + [dot(*where[k]) for k in order if k not in first]
            more = [put(k.split(',')[0], *where[k], rad(k), 11.5 if visits[k] >= 4 else 10.5, boxes, 0.56) for k in order if k not in first]
            way = [put(called.get(n, n).split(',')[0], x, y, 3.2, 10, boxes, 0.55, ' font-style="italic" fill="#555"') for n, (x, y) in vias.items()] if ways else []
            return [t for t in top_ + more if t], sum(map(bool, top_ + more)), [t for t in way if t], sum(map(bool, way))

        n_ends, n_vias = sum(seen(where[k]) for k in order), sum(seen(p) for p in vias.values())
        ends = ways = True
        got = lay(ends, ways)
        if n_ends > self.ENDS_MANY and got[1] < self.ENDS_FIT * n_ends:
            ends = ways = False
            got = lay(False, False)
        elif n_vias and got[3] < self.VIA_FIT * n_vias:
            ways = False
            got = lay(True, False)
        self.last_names = 'hubs' if not ends else 'ends' if vias and not ways else ''
        dots = []
        for k in (order if ends else [k for k in order if k not in first] + first[::-1]):
            x, y = where[k]
            r = rad(k) if ends or k in first else 2.4
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="#222" stroke="#fff" stroke-width="{1.3 if r > 2.4 else 0.9}"><title>{esc(k)} · {visits[k]} arrivals and '
                        f'departures</title></circle>')
        for n, (x, y) in (vias.items() if ways else ()):
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="#fff" stroke="#222" stroke-width="1.4"><title>via {esc(called.get(n, n))}</title></circle>')
        return dots, got[0] + got[2]

    def svg(self, month: Optional[str], highlight: Optional[str] = None, width: int = 1100,
            title: Optional[str] = None, view: Optional[Dict] = None, by_owner: bool = False,
            mode: str = 'kind', network: Optional[Dict] = None, extra: Optional[List[Dict]] = None,
            pins: Optional[List[Tuple[float, float, str]]] = None, subtitle: Optional[str] = None,
            portrait: Optional[str] = None, bare: bool = False, height: Optional[int] = None, arrows: bool = False) -> str:
        """The map as SVG. arrows=True: arrows along the legs, the way each was run (see way_arrows). bare=True: just the map, exactly width x height (no title, legend or credit line), for
        post headers; the legend it would have shown is left in self.last_legend [(colour, label)]. view (from zooming): {'lon', 'lat', 'mpp' (miles per pixel), 'hmap' (map height in px)}
        draws that area instead of fitting the legs; None fits the legs. by_owner: draw the picked-out leg in its
        track owners' colours, with them as the legend (the Waypoint studio). mode: 'kind' (scheduled Amtrak / Specials
        / Other), 'owner' (every route coloured by who owns the track) or 'operator' (each leg by who ran it); in every
        mode Amtrak is drawn last, so it's on top where routes overlap.
        network ({'mode': 'owner' | 'rights', 'mark': 'AMTK', 'legs': bool}): draw every line of the rail network in
        view underneath (see _network_layer); 'legs' False leaves the log's legs off, True draws them on top in black."""
        mode = mode if mode in MAP_MODES else 'kind'
        if network:
            mode = 'kind'
        legs = self.legs_for(month)
        drawn = []
        for l in legs:
            r = self.route(l, lookup=False)
            if r and r.get('line'):
                drawn.append((l, r, category(self.log, l)))
        if network and not network.get('legs'):
            drawn = []
        if extra is not None:          # the Navigator: its own lines instead of the log's legs
            drawn = []
        base = self.load_base()
        q = base['q']
        pts = [p for _, r, _ in drawn for p in r['line']]
        pts += [tuple(p) for x in (extra or []) for ln in (x.get('lines') or [x['line']]) for p in ln]
        pts += [(p[0], p[1]) for p in (pins or [])]
        if not pts:
            pts = [(-80.0, 37.0), (-70.0, 43.0)]
        lons = [p[0] for p in pts]
        lats = [p[1] for p in pts]
        x0, x1, y0, y1 = min(lons), max(lons), min(lats), max(lats)
        # at least ~150 miles across, so a single short leg still has a sense of place
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        span_y = max(y1 - y0, 2.2)
        span_x = max(x1 - x0, 2.2 / max(0.3, math.cos(math.radians(cy))))
        W = width
        top, bottom, side = 96, 34, 28                 # room for title/legend and the credit line
        if bare:
            top, bottom, side = 6, 6, 10
            view = None
        if view:                                        # zoomed: this centre and scale, the same height as before
            cx, cy = float(view['lon']), float(view['lat'])
            mpp = min(8.0, max(0.02, float(view['mpp'])))
            H_view = min(1.05 * W, max(0.5 * W, float(view.get('hmap') or 0.7 * W)))
            span_y = (H_view + top) * mpp / 69.0
            span_x = (W + 2 * side) * mpp / (69.0 * max(0.2, math.cos(math.radians(cy))))
        x0, x1, y0, y1 = cx - span_x / 2, cx + span_x / 2, cy - span_y / 2, cy + span_y / 2

        # Albers equal-area conic fitted to the map's latitudes
        lat1 = math.radians(y0 + (y1 - y0) / 6)
        lat2 = math.radians(y1 - (y1 - y0) / 6)
        if abs(lat2 - lat1) < 1e-3:
            lat2 = lat1 + 1e-3
        n_ = (math.sin(lat1) + math.sin(lat2)) / 2
        C = math.cos(lat1) ** 2 + 2 * n_ * math.sin(lat1)
        lon0 = math.radians(cx)
        rho0 = math.sqrt(max(0.0, C - 2 * n_ * math.sin(math.radians(cy)))) / n_

        def proj(lon, lat):
            th = n_ * (math.radians(lon) - lon0)
            rho = math.sqrt(max(0.0, C - 2 * n_ * math.sin(math.radians(lat)))) / n_
            return rho * math.sin(th), rho0 - rho * math.cos(th)

        if view:
            H_map = H_view
            s = 3958.8 / mpp                           # projected units are Earth radii
            H = int(H_map + top + bottom)
            ox, oy = W / 2.0, top + H_map / 2.0         # the centre projects to (0, 0)
        else:
            pp = [proj(x, y) for x, y in pts] + [proj(x0, cy), proj(x1, cy), proj(cx, y0), proj(cx, y1)]
            px0, px1 = min(p[0] for p in pp), max(p[0] for p in pp)
            py0, py1 = min(p[1] for p in pp), max(p[1] for p in pp)
            dx, dy = (px1 - px0) or 1e-6, (py1 - py0) or 1e-6
            H_map = max(0.5 * W, min(1.05 * W, (W - 2 * side) * dy / dx))
            if bare and height:
                H_map = max(40.0, float(height) - top - bottom)
            s = min((W - 2 * side) / dx, (H_map - 20) / dy)
            H = int(H_map + top + bottom)
            ox = side + ((W - 2 * side) - dx * s) / 2 - px0 * s
            oy = top + (H_map - dy * s) / 2 + py1 * s
        self.last_view = {'n': n_, 'C': C, 'lon0': lon0, 'rho0': rho0, 'ox': ox, 'oy': oy, 's': s,
                          'W': W, 'H': H, 'top': top, 'hmap': H_map, 'zoomed': bool(view)}

        def P(lon, lat):
            x, y = proj(lon, lat)
            return ox + x * s, oy - y * s

        # visible lon/lat box (generous), used to skip background shapes off the map
        inv = [(x0 - span_x, y0 - span_y), (x1 + span_x, y1 + span_y)]

        def visible(flat):
            xs = flat[0::2]
            ys = flat[1::2]
            return not (max(xs) / q < inv[0][0] or min(xs) / q > inv[1][0] or
                        max(ys) / q < inv[0][1] or min(ys) / q > inv[1][1])

        def path_d(seq, close=False, tol=0.8, min_len=0.0):
            xy = [P(lon, lat) for lon, lat in seq]
            if not xy:
                return ''
            xs = [p[0] for p in xy]
            ys = [p[1] for p in xy]
            if max(xs) < 0 or min(xs) > W or max(ys) < 0 or min(ys) > H:
                return ''
            if min_len and (max(xs) - min(xs)) + (max(ys) - min(ys)) < min_len:
                return ''
            out = []
            lx = ly = None
            for x, y in xy:
                off = x < -20 or x > W + 20 or y < -20 or y > H + 20
                t = 8.0 if off else tol            # off the edge only the outline's shape matters
                if lx is not None and abs(x - lx) < t and abs(y - ly) < t:
                    continue
                out.append(f'{"M" if lx is None else "L"}{x:.1f},{y:.1f}')
                lx, ly = x, y
            if len(out) == 1 and not close:
                return ''
            if close and out:
                out.append('Z')
            return ''.join(out)

        def flat_seq(flat):
            return [(flat[i] / q, flat[i + 1] / q) for i in range(0, len(flat), 2)]

        esc = lambda t: (str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
                         .replace('"', '&quot;'))
        proj_attr = esc(json.dumps({k: (round(v, 9) if isinstance(v, float) else v) for k, v in self.last_view.items()}))
        o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
             f'font-family="Helvetica Neue, Helvetica, Arial, sans-serif" data-proj="{proj_attr}">',
             f'<rect width="{W}" height="{H}" fill="#dbe6ec"/>']
        land = ''.join(path_d(flat_seq(f), close=True, tol=1.2) for f in base['land'] if visible(f))
        o.append(f'<path d="{land}" fill="#f4f1ea" stroke="#c4ccd0" stroke-width="0.6"/>')
        lakes = ''.join(path_d(flat_seq(f), close=True, tol=1.2) for f in base['lakes'] if visible(f))
        o.append(f'<path d="{lakes}" fill="#dbe6ec" stroke="#c4ccd0" stroke-width="0.5"/>')
        states = ''.join(path_d(flat_seq(f), tol=1.2) for f in base['states'] if visible(f))
        o.append(f'<path d="{states}" fill="none" stroke="#c9c1b0" stroke-width="0.7" stroke-dasharray="3 2"/>')
        borders = ''.join(path_d(flat_seq(f), tol=1.2) for f in base['borders'] if visible(f))
        o.append(f'<path d="{borders}" fill="none" stroke="#a89f8c" stroke-width="1.1"/>')
        mpp_now = 3958.8 / s
        net_legend: Optional[List[Tuple[str, str]]] = None
        net_miles = 0.0
        if network and self.available():                 # the Track network layer instead of the background track
            pad_x, pad_y = 0.05 * (x1 - x0), 0.05 * (y1 - y0)
            layer, net_legend, net_miles = self.last_network = self._network_layer(
                [(x0 - pad_x, y0 - pad_y), (x1 + pad_x, y1 + pad_y)], path_d, mpp_now,
                network.get('mode', 'owner'), network.get('mark') or 'AMTK')
            o.append(layer)
            o.append(self._station_marks(x0, x1, y0, y1, P, W, H, top, bottom, mpp_now, esc))
        elif mpp_now <= 0.2 and self.available():         # zoomed in: every track in view, from the rail network
            pad_x, pad_y = 0.1 * (x1 - x0), 0.1 * (y1 - y0)
            main, minor = self._track_in_view([(x0 - pad_x, y0 - pad_y), (x1 + pad_x, y1 + pad_y)], path_d)
            o.append(f'<path d="{minor}" fill="none" stroke="#ddd6c8" stroke-width="0.5"/>')
            o.append(f'<path d="{main}" fill="none" stroke="#cbc2ae" stroke-width="0.9"/>')
        else:
            rail = ''.join(path_d(flat_seq(f), tol=1.0, min_len=3.0) for f in base['rail'] if visible(f))
            o.append(f'<path d="{rail}" fill="none" stroke="#d3ccbd" stroke-width="0.6"/>')

        # legs: one casing, then each kind slightly offset so shared track shows both colours
        offset = {'amtrak': -2.2, 'other': 0.0, 'special': 2.2}
        order = {'amtrak': 0, 'other': 1, 'special': 2}
        used_cats = sorted({c for _, _, c in drawn}, key=order.get)
        if len(used_cats) == 1:
            offset = {k: 0.0 for k in offset}

        def screen(line):
            out = []
            for lon, lat in line:
                x, y = P(lon, lat)
                if not out or abs(x - out[-1][0]) >= 0.6 or abs(y - out[-1][1]) >= 0.6:
                    out.append((x, y))
            if len(out) == 1:
                out.append((out[0][0] + 0.01, out[0][1]))
            return out

        def shifted(xy, d):
            if not d:
                return xy
            out = []
            for i, (x, y) in enumerate(xy):
                a = xy[max(0, i - 1)]
                b = xy[min(len(xy) - 1, i + 1)]
                vx, vy = b[0] - a[0], b[1] - a[1]
                L = math.hypot(vx, vy) or 1.0
                out.append((x - vy / L * d, y + vx / L * d))
            return out

        def d_of(xy):
            return 'M' + 'L'.join(f'{x:.1f},{y:.1f}' for x, y in xy)

        hl = highlight if any(l.leg_id == highlight for l, _, _ in drawn) else None
        owner_legend = None
        legend_items: Optional[List[Tuple[str, str]]] = None     # (colour, label) for the owner / operator modes
        rr_rows: List[Dict] = []           # every railroad on the map, biggest first, and whether it's in the legend

        def logged(l, fallback):
            try:
                return float(l.miles)
            except ValueError:
                return fallback

        # strokes: (layer, colour, offset, [(lon, lat)…], dashed, leg, tip); higher layers are drawn on top
        drawn.sort(key=lambda t: {'special': 0, 'other': 1, 'amtrak': 2}[t[2]])   # (also sets the stop labels' order)
        strokes = []
        leg_colour: Dict[str, str] = {}
        leg_offset: Dict[str, float] = {}
        under: List[Tuple] = []            # (leg, line, colour): a wide band below the lines ('sun', 'parts')
        if mode == 'kind':
            stack = {'special': 0, 'other': 1, 'amtrak': 2}     # scheduled Amtrak on top
            for l, r, c in drawn:
                tip = (f'{self.log.no(l.leg_id)} · {l.date} · {l.service}\n{l.o.name} → {l.d.name}\n'
                       f'{CAT_LABEL[c]} · {lk.fmt_miles(l.miles)} mi logged · {r["miles"]:,.0f} mi on the map')
                strokes.append((stack[c], CAT_COLOUR[c], offset[c], r['line'], not r.get('routed'), l, tip))
                leg_colour[l.leg_id], leg_offset[l.leg_id] = CAT_COLOUR[c], offset[c]
        elif mode == 'operator':
            table = self.operator_table()
            ops: Dict[str, Dict] = {}
            for l, r, c in drawn:
                op = self.log.operator_of(l)
                a = ops.setdefault(op, {'legs': 0, 'miles': 0.0})
                a['legs'] += 1
                a['miles'] += logged(l, r['miles'])
            key_of = {op: (table.get(op) or [op])[0] for op in ops}
            order_ops = sorted(ops, key=lambda op: -ops[op]['miles'])
            cmap = rail_colours([key_of[op] for op in order_ops])
            both = 'Amtrak' in ops and len(ops) > 1
            for l, r, c in drawn:
                op = self.log.operator_of(l)
                amtk = op == 'Amtrak'
                off = (-2.2 if amtk else 2.2) if both else 0.0
                col = cmap[key_of[op]]
                tip = (f'{self.log.no(l.leg_id)} · {l.date} · {l.service}\n{l.o.name} → {l.d.name}\n'
                       f'run by {op} · {lk.fmt_miles(l.miles)} mi logged')
                strokes.append((1 if amtk else 0, col, off, r['line'], not r.get('routed'), l, tip))
                leg_colour[l.leg_id], leg_offset[l.leg_id] = col, off
            rr_rows = self._legend_cut([{
                'key': key_of[op], 'name': op, 'colour': cmap[key_of[op]], 'miles': ops[op]['miles'],
                'legs': ops[op]['legs'],
                'label': f'{op} · {ops[op]["legs"]} leg{"s" if ops[op]["legs"] != 1 else ""} · {ops[op]["miles"]:,.0f} mi'}
                for op in order_ops])
            legend_items = [(r['colour'], r['label']) for r in rr_rows if not r['why']]
        elif mode == 'month':
            months: Dict[str, Dict] = {}
            for l, r, c in drawn:
                d_ = lk.parse_date(l.date)
                a = months.setdefault(f'{d_.year}-{d_.month:02d}', {'legs': 0, 'miles': 0.0})
                a['legs'] += 1
                a['miles'] += logged(l, r['miles'])
            order_m = sorted(months)
            mcol = {m_: MONTH_COLOURS[i % len(MONTH_COLOURS)] for i, m_ in enumerate(order_m)}
            for l, r, c in drawn:
                d_ = lk.parse_date(l.date)
                m_ = f'{d_.year}-{d_.month:02d}'
                tip = (f'{self.log.no(l.leg_id)} · {l.date} · {l.service}\n{l.o.name} → {l.d.name}\n'
                       f'{self.month_label(m_)} · {lk.fmt_miles(l.miles)} mi logged')
                amtk = self.log.operator_of(l) == 'Amtrak'
                strokes.append((1 if amtk else 0, mcol[m_], 0.0, r['line'], not r.get('routed'), l, tip))
                leg_colour[l.leg_id], leg_offset[l.leg_id] = mcol[m_], 0.0
            legend_items = [(mcol[m_], f'{self.month_label(m_)[:3]} {m_[:4]} · {months[m_]["legs"]} leg'
                                       f'{"s" if months[m_]["legs"] != 1 else ""}') for m_ in order_m]
        elif mode == 'flag':                                      # by fallen flag (c. 1950 railroad)
            flagged: Dict[str, float] = {}
            flag_legs: Dict[str, int] = {}
            per_leg = []
            for l, r, c in drawn:
                own = self.ownership(l)
                per_leg.append(own)
                if own and own['routed']:
                    for code, mi in own.get('flags', {}).items():
                        flagged[code] = flagged.get(code, 0.0) + mi
                        if mi > 0.05:
                            flag_legs[code] = flag_legs.get(code, 0) + 1
            order_f = sorted((k for k in flagged if k and flagged[k] >= 0.5), key=lambda k: -flagged[k])
            flag_cmap = flag_colours(order_f)
            all_f = sum(flagged.values()) or 1.0
            for (l, r, c), own in zip(drawn, per_leg):
                leg_offset[l.leg_id] = 0.0
                if own and own['routed'] and own.get('flag_pieces'):
                    for code, piece in own['flag_pieces']:
                        nm = FLAG_NAMES.get(code, code) if code else 'railroad not identified'
                        tip = f'{nm}\n{self.log.no(l.leg_id)} · {l.date} · {l.service}\n{l.o.name} → {l.d.name}'
                        strokes.append((1 if code else 0, flag_cmap.get(code, FLAG_UNKNOWN), 0.0, piece, False, l, tip))
                else:
                    tip = f'{self.log.no(l.leg_id)} · {l.o.name} → {l.d.name}\nno track route found'
                    strokes.append((0, FLAG_UNKNOWN, 0.0, r['line'], True, l, tip))
            keys_f = list(order_f) + ([''] if flagged.get('', 0) >= 0.5 else [])
            rr_rows = self._legend_cut([{
                'key': k, 'name': FLAG_NAMES.get(k, k) if k else 'not identified', 'code': k,
                'colour': flag_cmap[k] if k else FLAG_UNKNOWN, 'miles': flagged[k], 'legs': flag_legs.get(k, 0),
                'owners': self.joint_owners(k) if k else [],
                'label': f'{self.flag_label(k)} · {100 * flagged[k] / all_f:.0f}%'} for k in keys_f])
            legend_items = [(r['colour'], r['label']) for r in rr_rows if not r['why']]
        elif mode in SUN_MODES:                                   # by day and night, along each leg
            parts = SUN_MODES[mode]
            rank = {k: len(parts) - i for i, k in enumerate(parts)}         # the earliest part of the day on top
            sun = {k: [0.0, 0] for k in parts + ('',)}
            cells: Dict[str, set] = {k: set() for k in parts}
            cell = lambda p: (round(p[0], 2), round(p[1], 2))
            lower = []
            for l, r, c in drawn:
                sp = self.sun_pieces(l, mode)
                mi = logged(l, r['miles'])
                if not sp['share']:
                    sun[''][0] += mi
                    sun[''][1] += 1
                for kind, part in sp['share'].items():
                    sun[kind][0] += mi * part
                    sun[kind][1] += 1 if part > 0.005 else 0
                split = sum(1 for v in sp['share'].values() if v > 0.005) > 1
                how = ((f'{sp["known"]} time{"s" if sp["known"] != 1 else ""} on the way, then ' if sp['known'] else '')
                       + f'the {sp["how"]}' if sp['how'] in ('timetable', 'line speed') else 'a steady speed')
                for kind, piece, pmi in sp['pieces']:
                    part = f': about {mi * sp["share"][kind]:,.0f} of {mi:,.0f} mi' if split else ''
                    tip = (f'{SUN_LABEL[kind].capitalize()}{part}\n'
                           f'{self.log.no(l.leg_id)} · {l.date} · {l.service}\n{l.o.name} → {l.d.name}'
                           + (f'\nplaced by {how}' if split else ''))
                    strokes.append((rank.get(kind, 0), SUN_COLOUR[kind], 0.0, piece, not r.get('routed'), l, tip))
                    if kind and r.get('routed'):
                        cells[kind].update(cell(p) for p in piece)
                        lower.append((l, kind, piece))
                leg_colour[l.leg_id] = SUN_COLOUR[max(parts, key=lambda k: sp['share'][k]) if sp['share'] else '']
                leg_offset[l.leg_id] = 0.0
            # track run in more than one part of the day (both by day and by night): the line is the earliest part,
            # on a wide band of the next one
            for l, kind, piece in lower:
                above = [cells[k] for k in parts if rank[k] > rank[kind]]
                run: List = []
                for p in (list(piece) + [None]) if above else []:
                    if p is not None and sum(cell(p) in c_ for c_ in above) == 1:
                        run.append(p)
                        continue
                    if len(run) > 3:
                        under.append((l, run, SUN_COLOUR[kind]))
                    run = []
            all_s = sum(v[0] for v in sun.values()) or 1.0
            def figure(k):                                        # six parts only fit with one figure each
                mi_, pc_ = f'{sun[k][0]:,.0f} mi', f'{100 * sun[k][0] / all_s:.0f}%'
                return f'{mi_} · {pc_}' if len(parts) == 2 else pc_ if sun[''][1] else mi_
            legend_items = [(SUN_COLOUR[k], f'{SUN_LABEL[k]} · {figure(k)}') for k in parts + ('',) if sun[k][1]]
        else:                                                     # by track owner
            owned: Dict[str, Dict] = {}
            per_leg = []
            for l, r, c in drawn:
                own = self.ownership(l)
                per_leg.append(own)
                if own and own['routed'] and own['owners']:
                    tot = sum(g['miles'] for g in own['owners']) or 1.0
                    for g in own['owners']:
                        a = owned.setdefault(g['marks'], {'name': g['name'], 'miles': 0.0, 'legs': 0})
                        a['miles'] += logged(l, own['total']) * g['miles'] / tot
                        a['legs'] += 1
            order_keys = sorted(owned, key=lambda k: -owned[k]['miles'])
            cmap = rail_colours(order_keys)
            all_mi = sum(a['miles'] for a in owned.values()) or 1.0
            for (l, r, c), own in zip(drawn, per_leg):
                leg_offset[l.leg_id] = 0.0
                if own and own['routed'] and own['pieces']:
                    for key, piece in own['pieces']:
                        tip = (f'{owned.get(key, {}).get("name", key)} track\n{self.log.no(l.leg_id)} · {l.date} · {l.service}\n'
                               f'{l.o.name} → {l.d.name}')
                        strokes.append((1 if key == 'AMTK' else 0, cmap.get(key, OWNER_OTHER), 0.0, piece, False, l, tip))
                else:
                    tip = f'{self.log.no(l.leg_id)} · {l.o.name} → {l.d.name}\nno track route found'
                    strokes.append((0, OWNER_OTHER, 0.0, r['line'], True, l, tip))
            rr_rows = self._legend_cut([{
                'key': k, 'name': owned[k]['name'], 'code': k, 'colour': cmap[k], 'miles': owned[k]['miles'],
                'legs': owned[k]['legs'], 'label': f'{self.mark_label(k, owned[k]["name"])} · {100 * owned[k]["miles"] / all_mi:.0f}%'}
                for k in order_keys])
            legend_items = [(r['colour'], r['label']) for r in rr_rows if not r['why']]
        if extra is not None:
            legend_items = [(x['colour'], x['label']) for x in extra if x.get('label')]
            rr_rows = []
        if network:
            rr_rows = []                                               # legs on top of the network: all in black
            strokes = [(0, '#1b1b1b', 0.0, t[3], t[4], t[5], t[6]) for t in strokes]
            leg_colour = {k: '#1b1b1b' for k in leg_colour}
            leg_offset = {k: 0.0 for k in leg_offset}
            legend_items = list(net_legend or [])
            if drawn:
                legend_items.insert(0, ('#1b1b1b', f'my legs · {len(drawn)}'))
        strokes.sort(key=lambda t: t[0])
        cas = []
        lines = []
        for layer, col, off, line_, dashed, l, tip in strokes:
            xy = shifted(screen(line_), off)
            dash = ' stroke-dasharray="6 4"' if dashed else ''
            fade = ' opacity="0.28"' if hl and l.leg_id != hl else ''
            d = d_of(xy)
            cas.append(f'<path d="{d}"{fade}/>')
            lines.append(f'<g{fade} data-leg="{l.leg_id}"><title>{esc(tip)}</title>'
                         f'<path d="{d}" stroke="{col}"{dash}/></g>')
        w_cas, w_line = ('2.6', '1.3') if network else ('5.2', '2.8')     # thin over the network, so it shows
        o.append(f'<g fill="none" stroke="#ffffff" stroke-width="{w_cas}" stroke-linecap="round" '
                 'stroke-linejoin="round">' + ''.join(cas) + '</g>')
        if under and not hl:
            for col in dict.fromkeys(u[2] for u in under):
                o.append(f'<g fill="none" stroke="{col}" stroke-width="6.6" stroke-linecap="butt" stroke-linejoin="round">'
                         + ''.join(f'<path d="{d_of(screen(ln))}"/>' for _, ln, c_ in under if c_ == col) + '</g>')
        o.append(f'<g fill="none" stroke-width="{w_line}" stroke-linecap="round" stroke-linejoin="round">'
                 + ''.join(lines) + '</g>')
        if hl:
            for l, r, c in drawn:
                if l.leg_id == hl:
                    d = d_of(shifted(screen(r['line']), leg_offset.get(l.leg_id, offset[c])))
                    o.append(f'<path d="{d}" fill="none" stroke="#1b1b1b" stroke-width="7.5" '
                             f'stroke-linecap="round" stroke-linejoin="round"/>')
                    own = self.ownership(l) if (by_owner or mode in ('owner', 'flag')) else None
                    if own and own['routed'] and mode == 'flag' and own.get('flag_pieces'):
                        for key, piece in own['flag_pieces']:
                            pd = d_of(shifted(screen(piece), 0.0))
                            o.append(f'<path d="{pd}" fill="none" stroke="{flag_cmap.get(key, FLAG_UNKNOWN)}" '
                                     f'stroke-width="4.4" stroke-linecap="butt" stroke-linejoin="round">'
                                     f'<title>{esc(FLAG_NAMES.get(key, key) if key else "not identified")}</title></path>')
                    elif mode in SUN_MODES:
                        for kind, piece, _ in self.sun_pieces(l, mode)['pieces']:
                            o.append(f'<path d="{d_of(screen(piece))}" fill="none" stroke="{SUN_COLOUR[kind]}" '
                                     f'stroke-width="4.4" stroke-linecap="butt" stroke-linejoin="round">'
                                     f'<title>{SUN_LABEL[kind]}</title></path>')
                    elif own and own['routed'] and own['pieces']:
                        colour = {g['marks']: g['colour'] for g in own['owners']}
                        for key, piece in own['pieces']:
                            pd = d_of(shifted(screen(piece), leg_offset.get(l.leg_id, 0.0)))
                            o.append(f'<path d="{pd}" fill="none" stroke="{colour.get(key, OWNER_OTHER)}" '
                                     f'stroke-width="4.4" stroke-linecap="butt" stroke-linejoin="round">'
                                     f'<title>{esc(key)}</title></path>')
                        if by_owner:
                            owner_legend = own['owners']
                    else:
                        o.append(f'<path d="{d}" fill="none" stroke="{leg_colour.get(l.leg_id, CAT_COLOUR[c])}" '
                                 f'stroke-width="4.4" stroke-linecap="round" stroke-linejoin="round"/>')
                    # what's steering it (only while it's picked out): hidden waypoints and places avoided
                    for x_, y_, rad, nm in r.get('avoid_places', []):
                        cx_, cy_ = P(x_, y_)
                        _, ry = P(x_, y_ + rad / 69.0)
                        pr = max(4.0, abs(cy_ - ry))
                        o.append(f'<circle cx="{cx_:.1f}" cy="{cy_:.1f}" r="{pr:.1f}" fill="#c62828" fill-opacity="0.07" '
                                 f'stroke="#c62828" stroke-width="1.2" stroke-dasharray="4 3"><title>avoiding '
                                 f'{esc(nm)} (within {rad:g} mi)</title></circle>')
                    for x_, y_, nm in r.get('steer_points', []):
                        px_, py_ = P(x_, y_)
                        tag = nm if re.match(r'\s*-?\d', nm) else nm.split(',')[0]
                        o.append(f'<path d="M{px_:.1f},{py_ - 5:.1f}L{px_ + 5:.1f},{py_:.1f}L{px_:.1f},{py_ + 5:.1f}'
                                 f'L{px_ - 5:.1f},{py_:.1f}Z" fill="#fff" stroke="#6a1b9a" stroke-width="1.6">'
                                 f'<title>map-only waypoint: {esc(nm)}</title></path>')
                        o.append(f'<text x="{px_ + 8:.1f}" y="{py_ + 4:.1f}" font-size="10" fill="#6a1b9a" '
                                 f'stroke="#f4f1ea" stroke-width="3" paint-order="stroke">'
                                 f'{esc(tag)}</text>')
                    # Waypoint studio timing points (map only): small ticks, labelled where there's room
                    tp_boxes: List[Tuple[float, float, float, float]] = []
                    for tp in l.timing_points:
                        c_ = self.steer_point(tp.name, lookup=False) if tp.name else None
                        if not c_:
                            continue
                        px_, py_ = P(c_[0], c_[1])
                        when = lk._timing_tok(tp.arr).split(' ')[0] if tp.arr else ''
                        if tp.dep and tp.dep != tp.arr:
                            when += '–' + lk._timing_tok(tp.dep).split(' ')[0]
                        o.append(f'<rect x="{px_ - 3:.1f}" y="{py_ - 3:.1f}" width="6" height="6" fill="#fff" '
                                 f'stroke="#1b1b1b" stroke-width="1.3"><title>timing point: {esc(tp.render())}'
                                 f'</title></rect>')
                        lab = f'{self.log.stop_label(l, tp.name).split(",")[0]} {when}'
                        bx = (px_ + 5, py_ - 15, px_ + 7 + 5.3 * len(lab), py_ - 2)
                        if any(not (bx[2] < b_[0] or bx[0] > b_[2] or bx[3] < b_[1] or bx[1] > b_[3]) for b_ in tp_boxes):
                            continue
                        tp_boxes.append(bx)
                        o.append(f'<text x="{px_ + 6:.1f}" y="{py_ - 5:.1f}" font-size="9.5" fill="#333" '
                                 f'stroke="#f4f1ea" stroke-width="3" paint-order="stroke">{esc(lab)}</text>')

        arrows_at = len(o)                                   # the arrows go here, once the names have their places

        # the Navigator's routes (first on top) and its two places
        for x in reversed(extra or []):
            d = ''.join(d_of(screen(ln)) for ln in (x.get('lines') or [x['line']]))     # 'lines': several pieces
            w_ = float(x.get('width', 3.2))
            dash = ' stroke-dasharray="7 5"' if x.get('dashed') else ''
            o.append(f'<g fill="none" stroke-linecap="round" stroke-linejoin="round"><title>{esc(x.get("tip", ""))}'
                     f'</title><path d="{d}" stroke="#fff" stroke-width="{w_ + 2.6:.1f}"/>'
                     f'<path d="{d}" stroke="{x["colour"]}" stroke-width="{w_:.1f}"{dash}/></g>')
        for lon_, lat_, label_ in pins or []:
            px_, py_ = P(lon_, lat_)
            o.append(f'<circle cx="{px_:.1f}" cy="{py_:.1f}" r="6" fill="#222" stroke="#fff" stroke-width="2">'
                     f'<title>{esc(label_)}</title></circle><text x="{px_ + 10:.1f}" y="{py_ + 4.5:.1f}" '
                     f'font-size="13" font-weight="700" fill="#222" stroke="#f4f1ea" stroke-width="3.5" '
                     f'paint-order="stroke">{esc(label_)}</text>')

        # stops: where legs start and end, sized by use
        visits: Dict[str, int] = {}
        where: Dict[str, Tuple[float, float]] = {}
        for l, r, c in ([] if network else drawn):          # (the network map labels the stations itself)
            for nm, pt in ((l.o.name, r['line'][0]), (l.d.name, r['line'][-1])):
                c_ = self.place(nm, lookup=False)
                key = self.log.city_of(nm) if hasattr(self.log, 'city_of') else nm
                visits[key] = visits.get(key, 0) + 1
                where.setdefault(key, P(*(c_[:2] if c_ else pt)))
        # waypoints you listed (Via …), but for the places a leg starts or ends at
        vias: Dict[str, Tuple[float, float]] = {}
        called: Dict[str, str] = {}                         # a masked waypoint goes by its mask here too
        for l, r, c in ([] if network else drawn):
            for wp in l.waypoints:
                c_ = self.place(wp.name, lookup=False)
                if c_ and wp.name not in vias and self.log.city_of(wp.name) not in where:
                    vias[wp.name] = P(c_[0], c_[1])
                if wp.shown:
                    called.setdefault(wp.name, wp.shown)
        keep = {self.log.city_of(x) for l, r, c in drawn if l.leg_id == highlight for x in (l.o.name, l.d.name)} if highlight else set()
        dots, labels = self._name_places(visits, where, vias, (4, top - 6, W - 4, H - bottom), keep, called)
        if arrows and drawn:                                 # which way each leg runs; with one picked out, only its own
            order_l = {l.leg_id: i for i, l in enumerate(legs)}
            show = sorted((t for t in drawn if not hl or t[0].leg_id == hl), key=lambda t: order_l.get(t[0].leg_id, 0))
            size = 0.9 if network else 1.45 if hl else 1.2
            clear = [(x - 3, y - 3, x + 3, y + 3) for x, y in list(where.values()) + list(vias.values())]
            for t in labels:
                m = re.match(r'<text x="([-\d.]+)" y="([-\d.]+)" text-anchor="(\w+)" font-size="([\d.]+)"([^>]*)>([^<]*)', t)
                if m:
                    x, y, fs = (float(m.group(k)) for k in (1, 2, 4))
                    wide = _tw(m.group(6), fs, 'font-weight' in m.group(5))
                    x -= {'end': wide, 'middle': wide / 2}.get(m.group(3), 0)
                    clear.append((x, y - 0.75 * fs, x + wide, y + 0.2 * fs))
            runs = [{'xy': screen(r['line']), 'off': leg_offset.get(l.leg_id, 0.0)} for l, r, _ in show]
            fill, edge = ('#fff', '#1b1b1b') if hl else ('#1b1b1b', '#fff')
            way = [f'<g class="way-arrows" fill="{fill}" stroke="{edge}" stroke-width="1.1" stroke-linejoin="round" paint-order="stroke">']
            for w in way_arrows(runs, (3, 3 if bare else top, W - 3, H - bottom), min(110.0, max(56.0, 0.1 * W)), size, clear):
                l = show[w['run']][0]
                shape = 'M7,0L-1,-4.6L-1,-1.3L-9,-1.3L-9,1.3L-1,1.3L-1,4.6Z' if w['side'] else 'M6.5,0L-5,-5L-2.4,0L-5,5Z'
                way.append(f'<path transform="translate({w["x"]:.1f},{w["y"]:.1f}) rotate({w["a"]:.0f}) scale({size:g})" d="{shape}">'
                           f'<title>{esc(self.log.no(l.leg_id))} · {esc(l.o.name)} → {esc(l.d.name)}</title></path>')
            o.insert(arrows_at, ''.join(way) + '</g>')
        o.append(''.join(dots))
        o.append('<g fill="#222" stroke="#f4f1ea" stroke-width="3" paint-order="stroke" '
                 'stroke-linejoin="round">' + ''.join(labels) + '</g>')

        rr_rule = getattr(self, '_last_cut_rule', 'classic')
        if owner_legend:                       # one picked-out leg by owner: the same cut, within that leg
            cut = self._legend_cut([{'key': g['marks'], 'name': g['name'], 'colour': g['colour'], 'miles': g['miles'],
                                     'g': g} for g in owner_legend])
            owner_legend = [r['g'] for r in cut if not r['why']]
        self.last_rr_table = {'mode': mode, 'rows': rr_rows, 'rule': rr_rule}
        if legend_items is not None and not owner_legend:     # what the legend shows, for post headers
            self.last_legend = list(legend_items)
        elif owner_legend:
            self.last_legend = [(g['colour'], f'{self.mark_label(g["marks"], g["name"])} · {g["pct"]:.0f}%')
                                for g in owner_legend]
        else:
            self.last_legend = [(col, name) for k, name, col in CATEGORIES if any(c == k for _, _, c in drawn)]
        if bare:
            o.append('</svg>')
            return ''.join(o)

        # title and legend
        tot = sum(float(l.miles or 0) for l in legs if lk._num(l.miles))
        head = title or f'Pace railcars · {self.month_label(month, short=True)}'
        o.append(f'<rect x="0" y="0" width="{W}" height="{top - 10}" fill="#ffffff" opacity="0.92"/>')
        room = 96 if portrait else 0                        # the portrait sits top right; text keeps clear of it
        if portrait:
            o.append(f'<defs><clipPath id="portrait-clip"><circle cx="{W - side - 38}" cy="{top / 2 - 4:.0f}" '
                     f'r="38"/></clipPath></defs><image href="{portrait}" x="{W - side - 76}" y="{top / 2 - 42:.0f}" '
                     f'width="76" height="76" preserveAspectRatio="xMidYMin slice" clip-path="url(#portrait-clip)"/>'
                     f'<circle cx="{W - side - 38}" cy="{top / 2 - 4:.0f}" r="38" fill="none" stroke="#fff" '
                     f'stroke-width="3"/>')
        fs_head = max(13.0, min(22.0, (W - 2 * side - room) / (0.6 * max(1, len(head)))))
        o.append(f'<text x="{side}" y="34" font-size="{fs_head:.1f}" font-weight="700" fill="#222">{esc(head)}</text>')
        if subtitle is not None:
            o.append(f'<text x="{side}" y="58" font-size="13" fill="#555">{esc(subtitle)}</text>')
        elif network:
            sub = f'{net_miles:,.0f} miles of line in view (NARN; yards not counted)'
            if mpp_now > 0.25:
                sub += ' · zoom in for yard track'
            o.append(f'<text x="{side}" y="58" font-size="13" fill="#555">{esc(sub)}</text>')
        else:
            o.append(f'<text x="{side}" y="58" font-size="13" fill="#555">{len(legs)} leg{"s" if len(legs) != 1 else ""} · {tot:,.0f} miles</text>')
        lx = side
        only_used = bool(month) and month.startswith(('trip:', 'leg:'))     # trip and leg maps: no "0 legs"
        legend = [(k, name, col) for k, name, col in CATEGORIES]
        if owner_legend or legend_items is not None:   # owners or operators are the legend instead
            legend = []
        if legend_items is not None and not owner_legend:
            for n_, (col, label) in enumerate(legend_items):
                w_ = 28 + 0.55 * 12 * len(label) + 18
                if lx + w_ > W - 70 - room and n_ < len(legend_items) - 1:
                    o.append(f'<text x="{lx}" y="80" font-size="12" fill="#777">+{len(legend_items) - n_} more</text>')
                    break
                o.append(f'<line x1="{lx}" y1="76" x2="{lx + 22}" y2="76" stroke="#fff" stroke-width="6" '
                         f'stroke-linecap="round"/><line x1="{lx}" y1="76" x2="{lx + 22}" y2="76" stroke="{col}" '
                         f'stroke-width="4" stroke-linecap="round"/><text x="{lx + 28}" y="80" font-size="12" '
                         f'fill="#333">{esc(label)}</text>')
                lx += w_
        for g in (owner_legend or [])[:5]:
            label = f'{self.mark_label(g["marks"], g["name"])} · {g["pct"]:.0f}%'
            if lx + 28 + 0.55 * 12 * len(label) > W - 10 - room:
                break
            o.append(f'<line x1="{lx}" y1="76" x2="{lx + 22}" y2="76" stroke="{g["colour"]}" stroke-width="4" '
                     f'stroke-linecap="round"/><text x="{lx + 28}" y="80" font-size="12" fill="#333">{esc(label)}</text>')
            lx += 28 + 0.55 * 12 * len(label) + 18
        for k, name, col in legend:
            ls = [l for l, _, c in drawn if c == k]
            if only_used and not ls:
                continue
            mi = sum(lk._num(l.miles) for l in ls)
            label = f'{name} · {len(ls)} leg{"s" if len(ls) != 1 else ""} · {mi:,.0f} mi'
            o.append(f'<line x1="{lx}" y1="76" x2="{lx + 26}" y2="76" stroke="#fff" stroke-width="6" '
                     f'stroke-linecap="round"/><line x1="{lx}" y1="76" x2="{lx + 26}" y2="76" stroke="{col}" '
                     f'stroke-width="3.4" stroke-linecap="round"/>')
            o.append(f'<text x="{lx + 33}" y="80" font-size="12.5" fill="#333">{esc(label)}</text>')
            lx += 33 + 0.56 * 12.5 * len(label) + 26
        if any(not r.get('routed') for _, r, _ in drawn):
            o.append(f'<text x="{lx}" y="80" font-size="11.5" fill="#777">dashed: no track route found</text>')
        o.append(f'<rect x="0" y="{H - bottom + 8}" width="{W}" height="{bottom - 8}" fill="#ffffff" opacity="0.85"/>')
        o.append(f'<text x="{side}" y="{H - 12}" font-size="9.5" fill="#7a7a7a">Track: North American Rail '
                 f'Network (USDOT/FRA, public domain) · Land and borders: Natural Earth · Places: Amtrak, '
                 f'© OpenStreetMap contributors</text>')
        o.append('</svg>')
        return ''.join(o)

    # ---- post headers: dates, a passenger's picture and a map, always 3:1
    def legs_aspect(self, legs) -> float:
        """Width / height of the area the svg() map would fit these legs into (same projection and minimum span)."""
        pts = []
        for l in legs:
            r = self.route(l, lookup=False)
            if r and r.get('line'):
                pts.extend(r['line'])
        if not pts:
            return 1.6
        lons = [p[0] for p in pts]
        lats = [p[1] for p in pts]
        cx, cy = (min(lons) + max(lons)) / 2, (min(lats) + max(lats)) / 2
        span_y = max(max(lats) - min(lats), 2.2)
        span_x = max(max(lons) - min(lons), 2.2 / max(0.3, math.cos(math.radians(cy))))
        x0, x1, y0, y1 = cx - span_x / 2, cx + span_x / 2, cy - span_y / 2, cy + span_y / 2
        lat1 = math.radians(y0 + (y1 - y0) / 6)
        lat2 = math.radians(y1 - (y1 - y0) / 6)
        if abs(lat2 - lat1) < 1e-3:
            lat2 = lat1 + 1e-3
        n_ = (math.sin(lat1) + math.sin(lat2)) / 2
        C = math.cos(lat1) ** 2 + 2 * n_ * math.sin(lat1)
        lon0 = math.radians(cx)
        rho0 = math.sqrt(max(0.0, C - 2 * n_ * math.sin(math.radians(cy)))) / n_

        def proj(lon, lat):
            th = n_ * (math.radians(lon) - lon0)
            rho = math.sqrt(max(0.0, C - 2 * n_ * math.sin(math.radians(lat)))) / n_
            return rho * math.sin(th), rho0 - rho * math.cos(th)
        pp = [proj(x, y) for x, y in pts] + [proj(x0, cy), proj(x1, cy), proj(cx, y0), proj(cx, y1)]
        dx = (max(p[0] for p in pp) - min(p[0] for p in pp)) or 1e-6
        dy = (max(p[1] for p in pp) - min(p[1] for p in pp)) or 1e-6
        return dx / dy

    def post_header_svg(self, leg_ids, mode: str = 'operator', person: Optional[str] = None,
                        portrait: Optional[str] = None, layout: str = 'auto', show_name: bool = True,
                        show_stats: bool = True, show_legend: bool = True, credit: bool = True,
                        theme: str = 'offwhite', width: int = 1500, group: Optional[List] = None,
                        consist: Optional[Dict] = None, arrows: bool = False) -> str:
        """A post header, exactly 3 times as wide as it is tall: the legs' date range (and the passenger's name, legs
        and miles, the map's legend), the passenger's picture (a data: URI, or None) and a map of the legs coloured by
        `mode` (MAP_MODES). layout 'auto' tries the map on either side, on top and below, with the picture beside the
        text or above it, and keeps the arrangement that draws the legs biggest while leaving the picture and text a
        good size; 'right' / 'left' / 'top' / 'bottom' force one. What it chose is in self.last_header.
        group: [(name, picture URI or None)] for a group header (up to 5, in that order): a row of round pictures
        (initials where there's no picture) with each name under its picture (show_name), instead of one passenger.
        consist: optional dict from locos.header_consist_spec(...) to embed the leg's coupled consist + locomotive
        along a clean bottom rail band. arrows: show which way the legs run (as svg's)."""
        W = int(width)
        H = W // 3
        pad = round(0.048 * H)
        T = HEADER_THEMES.get(theme) or HEADER_THEMES['offwhite']
        ids = [str(x) for x in (leg_ids or []) if str(x)]
        scope = 'legs:' + ','.join(ids)
        legs = self.legs_for(scope) if ids else []
        grp = [(str(n_), p_) for n_, p_ in (group or [])][:5]
        a = min(6.0, max(0.45, self.legs_aspect(legs))) if legs else 1.8
        esc = lambda t: (str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
                         .replace('"', '&quot;'))
        lines = []                                    # (text, size as a share of H, bold, colour)
        if legs:
            lines.append((header_dates(legs), 0.105, True, 'ink'))
        else:
            lines.append(('Pick some legs', 0.09, True, 'faint'))
        if show_name and person and not grp:
            lines.append((person, 0.068, False, 'soft'))
        if show_stats and legs:     # where the first ticked leg starts and the last one ends (↔ back home), miles
            o_, d_ = legs[0].o.name, legs[-1].d.name
            city = getattr(self.log, 'city_of', None)
            home = (city(o_) == city(d_)) if city else (o_.split(',')[0] == d_.split(',')[0])
            mi = sum(lk._num(l.miles) for l in legs if lk._num(l.miles))
            lines.append((f'{o_.split(",")[0]} {"↔" if home else "→"} {d_.split(",")[0]} · {mi:,.0f} mi',
                          0.05, False, 'faint'))
        leg_fs = 0.038                                # legend text, share of H
        legend_rows = 3 if (show_legend and legs) else 0
        has_pic = bool(portrait) and not grp

        def sizes(k: float, w: float):
            """Font size of each line at scale k in a box w wide: a long line under the dates shrinks on its own."""
            return [f * H * min(k, (w / _tw(t, f * H, b)) if t else k) for t, f, b, _ in lines]

        def need(k: float, with_legend: bool = True, w: float = 1e9):
            """Width and height of the stacked text block at scale k (the legend under it, or not)."""
            fss = sizes(k, w)
            ws = [_tw(t, fs, b) for (t, _, b, _), fs in zip(lines, fss)]
            leg_h = (min(legend_rows, 2) * leg_fs * H * k * 1.45) if with_legend else 0.0
            return max(ws), sum(fs * 1.28 for fs in fss) + leg_h

        def fit(w: float, h: float, with_legend: bool = True) -> float:
            """The scale that fits the dates across w and every line (and the legend) down h."""
            if w <= 0 or h <= 0:
                return 0.0
            t0, f0, b0, _ = lines[0]
            k = min(1.0, w / _tw(t0, f0 * H, b0))
            while k > 0.2 and need(k, with_legend, w)[1] > h:
                k *= 0.96
            return max(0.0, k)

        def used(sw: float, sh: float) -> float:   # area the legs themselves get when fitted into the slot
            return sw * sw / a if a >= sw / sh else sh * sh * a

        has_consist = bool(consist and ((consist.get('c_uri') or '') or (consist.get('c_parts') or [])
                                        or ((consist.get('l_svg') or consist.get('locos_list')) and not consist.get('omit'))))
        consist_band_h, consist_gap, consist_th = 0.0, 0.0, 0.0
        n_assets = int(consist.get('total_assets') or 0) if consist else 0
        has_extra = bool(consist and not consist.get('omit') and (
            consist.get('host_cars') or consist.get('host_svg') or len(consist.get('locos_list') or []) > 1
        ))
        w_frac = 0.95 if n_assets >= 7 else (0.92 if n_assets >= 5 else (0.84 if has_extra else 0.68))
        consist_max_w = w_frac * (W - 2 * pad)
        if has_consist:
            try:
                import locos as _locos
                consist_max_h = min(0.105 * H, 32.0)
                _, _ctw, _cth, _ = _locos.consist_svg_group(consist, pad, 0.0, consist_max_w, consist_max_h)
                if _cth > 0:
                    consist_th = _cth
                    consist_band_h = _cth + round(0.012 * H)
                    consist_gap = round(0.55 * pad)
                else:
                    has_consist = False
            except Exception:
                has_consist = False

        inner_h = H - 2 * pad - (consist_band_h + consist_gap if has_consist else 0.0)
        base_h = inner_h if has_consist else H
        cands = []
        for side in ('right', 'left'):
            min_info = 0.6 * base_h
            sh = inner_h
            sw = min(W - 3 * pad - min_info, max(0.62 * sh, a * sh))
            iw = W - 3 * pad - sw
            arr = []
            if has_pic:
                P = min(inner_h * 0.8, iw * 0.42)              # picture beside the text
                arr.append(('row', P, fit(iw - P - pad, inner_h)))
                P2 = min(iw * 0.8, inner_h * 0.6)                # picture above the text
                arr.append(('stack', P2, fit(iw, inner_h - P2 - 0.5 * pad)))
            else:
                arr.append(('text', 0.0, fit(iw, inner_h)))
            for how, P, k in arr:
                cands.append({'layout': side, 'how': how, 'sw': sw, 'sh': sh, 'iw': iw, 'P': P, 'k': k})
        for side in ('top', 'bottom'):
            sw = W - 2 * pad
            strip_min = 0.26 * base_h
            sh = min(inner_h - pad - strip_min, max(0.42 * base_h, sw / a))
            strip = inner_h - pad - sh
            P = strip if has_pic else 0.0
            lw = 0.26 * W if legend_rows else 0.0        # the legend goes at the far end of the strip
            tw = sw - (P + pad if P else 0) - (lw + pad if lw else 0)
            cands.append({'layout': side, 'how': 'strip', 'sw': sw, 'sh': sh, 'iw': strip, 'P': P,
                          'k': fit(tw, strip, with_legend=False), 'lw': lw})
        def name_lines(nm: str) -> List[str]:
            w_ = nm.split()
            return [nm] if len(w_) < 2 else [' '.join(w_[:-1]), w_[-1]]

        def group_fit(w: float, h: float):
            """(diameter, name size, height) of the biggest row of pictures, names under, that fits w x h."""
            n = len(grp)
            nl = max(len(name_lines(nm)) for nm, _ in grp) if show_name else 0
            longest = max(len(x) for nm, _ in grp for x in name_lines(nm)) if show_name else 0
            d = max(1.0, min(w / (n + 0.22 * (n - 1)), 0.4 * base_h))
            nfs, need_h = 0.0, d
            for _ in range(80):
                nfs = min(max(11.0, 0.17 * d), 0.042 * base_h)
                if longest:
                    nfs = min(nfs, 1.18 * d / (0.5 * longest))
                need_h = d + (0.12 * d + nl * nfs * 1.22 if nl else 0.0)
                if need_h <= h:
                    break
                d *= 0.95
            return d, nfs, need_h

        if grp:
            n_g = len(grp)
            cands = []
            for side in ('right', 'left'):
                min_info = min(1.25, 0.55 + 0.14 * n_g) * base_h
                sh = inner_h
                sw = min(W - 3 * pad - min_info, max(0.62 * sh, a * sh))
                iw = W - 3 * pad - sw
                for r in (0.34, 0.42, 0.5, 0.58):           # share of the height for the text, the rest for faces
                    th = r * inner_h
                    d, _, _ = group_fit(iw, inner_h - th - 0.5 * pad)
                    cands.append({'layout': side, 'how': 'group', 'sw': sw, 'sh': sh, 'iw': iw, 'P': d,
                                  'k': fit(iw, th), 'th': th})
            for side in ('top', 'bottom'):
                sw = W - 2 * pad
                sh = min(inner_h - pad - 0.34 * base_h, max(0.42 * base_h, sw / a))
                strip = inner_h - pad - sh
                lw = 0.22 * W if legend_rows else 0.0
                t0, f0, b0, _ = lines[0]
                tmin = _tw(t0, f0 * H * 0.8, b0)
                d, _, _ = group_fit(sw - tmin - pad - (lw + pad if lw else 0), strip)
                gw = n_g * d + 0.22 * d * (n_g - 1)
                tw = sw - gw - pad - (lw + pad if lw else 0)
                cands.append({'layout': side, 'how': 'gstrip', 'sw': sw, 'sh': sh, 'iw': strip, 'P': d,
                              'k': fit(tw, strip, with_legend=False), 'lw': lw, 'gw': gw})
        pic_w = 0.8 if grp else 0.35
        for c in cands:
            c['score'] = (used(c['sw'], c['sh']) / (W * H) + pic_w * (c['P'] / H) ** 2 + 0.25 * min(1.0, c['k'])
                          - (2.0 * (0.55 - c['k']) if c['k'] < 0.55 else 0.0)
                          + {'right': 0.004, 'top': 0.002}.get(c['layout'], 0.0))
        pool = [c for c in cands if layout in ('auto', c['layout'])] or cands
        best = max(pool, key=lambda c: c['score'])
        L, how, sw, sh, P, k = best['layout'], best['how'], best['sw'], best['sh'], best['P'], best['k']

        # where everything goes
        if L in ('right', 'left'):
            iw = best['iw']
            ix = pad if L == 'right' else 2 * pad + sw
            mx, my = (2 * pad + iw, pad) if L == 'right' else (pad, pad)
            info = (ix, pad, iw, inner_h)
        else:
            strip = best['iw']
            mx = pad
            my = pad if L == 'top' else 2 * pad + strip
            info = (pad, (2 * pad + sh) if L == 'top' else pad, sw, strip)
        sw_i, sh_i = int(round(sw)), int(round(sh))
        mapsvg = self.svg(scope if ids else 'legs:', width=sw_i, height=sh_i, mode=mode, bare=True, arrows=arrows)
        legend = [(col, lab.split(' · ')[0]) for col, lab in (getattr(self, 'last_legend', None) or [])]
        mapsvg = mapsvg.replace('<svg xmlns="http://www.w3.org/2000/svg" ',
                                f'<svg x="{mx:.1f}" y="{my:.1f}" ', 1)
        rr = 0.028 * H
        o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
             f'font-family="Helvetica Neue, Helvetica, Arial, sans-serif">',
             f'<rect width="{W}" height="{H}" fill="{T["bg"]}"/>',
             f'<defs><clipPath id="hdr-map"><rect x="{mx:.1f}" y="{my:.1f}" width="{sw_i}" height="{sh_i}" '
             f'rx="{rr:.1f}"/></clipPath></defs>',
             f'<g clip-path="url(#hdr-map)">{mapsvg}']
        if credit:
            cfs = max(9.0, 0.019 * H)
            cfs = max(6.0, min(cfs, (sw_i - 16) / (0.47 * len(HEADER_CREDIT))))     # a narrow map: smaller print
            cw = 0.47 * cfs * len(HEADER_CREDIT) + 12
            o.append(f'<rect x="{mx + sw_i - cw:.1f}" y="{my + sh_i - cfs * 1.7:.1f}" width="{cw:.1f}" '
                     f'height="{cfs * 1.7:.1f}" fill="#ffffff" opacity="0.75"/><text x="{mx + sw_i - 6:.1f}" '
                     f'y="{my + sh_i - cfs * 0.5:.1f}" font-size="{cfs:.1f}" text-anchor="end" fill="#6b6b6b">'
                     f'{esc(HEADER_CREDIT)}</text>')
        o.append(f'</g><rect x="{mx:.1f}" y="{my:.1f}" width="{sw_i}" height="{sh_i}" rx="{rr:.1f}" fill="none" '
                 f'stroke="{T["edge"]}" stroke-width="1.5"/>')

        def picture(cx_, cy_, d, uri=None, cid='hdr-pic', name=''):
            """A round picture with a ring; with no picture, the person's initials on a coloured disc."""
            r = d / 2
            ring = (f'<circle cx="{cx_:.1f}" cy="{cy_:.1f}" r="{r + 0.035 * d:.1f}" fill="{T["ring"]}" '
                    f'stroke="{T["edge"]}" stroke-width="1.5"/>')
            uri = uri if uri is not None else portrait
            if not uri:
                ws = [w_ for w_ in re.findall(r"[A-Za-z][\w'-]*", name)]
                ini = ((ws[0][0] + (ws[-1][0] if len(ws) > 1 else '')) if ws else '?').upper()
                col = HEADER_INITIALS[sum(map(ord, name)) % len(HEADER_INITIALS)]
                return (ring + f'<circle cx="{cx_:.1f}" cy="{cy_:.1f}" r="{r:.1f}" fill="{col}"/>'
                        f'<text x="{cx_:.1f}" y="{cy_ + 0.14 * d:.1f}" font-size="{0.38 * d:.1f}" font-weight="700" '
                        f'text-anchor="middle" fill="#ffffff">{esc(ini)}</text>')
            return (f'<defs><clipPath id="{cid}"><circle cx="{cx_:.1f}" cy="{cy_:.1f}" r="{r:.1f}"/></clipPath>'
                    f'</defs>' + ring + f'<image href="{uri}" x="{cx_ - r:.1f}" '
                    f'y="{cy_ - r:.1f}" width="{d:.1f}" height="{d:.1f}" preserveAspectRatio="xMidYMin slice" '
                    f'clip-path="url(#{cid})"/>')

        def group_svg(x, y, w, d, nfs, mid=True):
            """The row of pictures from (x, y), centred across w (or from x), each name under its picture."""
            gap = 0.22 * d
            gw = len(grp) * d + gap * (len(grp) - 1)
            x0 = x + (w - gw) / 2 if mid else x
            out = []
            for i, (nm, pic) in enumerate(grp):
                cx_ = x0 + d / 2 + i * (d + gap)
                out.append(picture(cx_, y + d / 2, d, uri=pic or '', cid=f'hdr-pic{i}', name=nm))
                if show_name:
                    for j, t in enumerate(name_lines(nm)):
                        out.append(f'<text x="{cx_:.1f}" y="{y + 1.12 * d + nfs * 0.95 + j * nfs * 1.22:.1f}" '
                                   f'font-size="{nfs:.1f}" text-anchor="middle" fill="{T["soft"]}">{esc(t)}</text>')
            return ''.join(out)

        def swatch(x, y, fs, c):
            """A short thick line in a legend colour (cased in pale on the dark background, so black shows)."""
            case = (f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + 1.5 * fs:.1f}" y2="{y:.1f}" stroke="{T["casing"]}" '
                    f'stroke-width="{0.32 * fs + 3:.1f}" stroke-linecap="round"/>') if T['casing'] != 'none' else ''
            return case + (f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + 1.5 * fs:.1f}" y2="{y:.1f}" stroke="{c}" '
                           f'stroke-width="{0.32 * fs:.1f}" stroke-linecap="round"/>')

        def legend_svg(x, y, wmax, fs, anchor_mid=False):
            """Legend chips from (x, y) (top left; or centred on x), wrapping into legend_rows rows."""
            if not legend_rows or not legend:
                return '', 0.0
            rows, cur, cw = [], [], 0.0
            items = [(c, t, 1.9 * fs + 1.1 * _tw(t, fs) + 1.2 * fs) for c, t in legend]
            shown = 0
            for c, t, w_ in items:
                if cw + w_ > wmax and cur:
                    rows.append((cur, cw))
                    cur, cw = [], 0.0
                    if len(rows) == legend_rows:
                        break
                cur.append((c, t, w_))
                cw += w_
                shown += 1
            if cur and len(rows) < legend_rows:
                rows.append((cur, cw))
            else:
                shown -= len(cur)
            out = []
            for ri, (row, rw) in enumerate(rows):
                yy = y + ri * fs * 1.45 + fs * 0.95
                xx = x - rw / 2 if anchor_mid else x
                if ri == len(rows) - 1 and shown < len(items):
                    row = row + [(None, f'+{len(items) - shown} more', 0)]
                for c, t, w_ in row:
                    if c:
                        out.append(swatch(xx, yy - fs * 0.33, fs, c))
                        out.append(f'<text x="{xx + 1.9 * fs:.1f}" y="{yy:.1f}" font-size="{fs:.1f}" '
                                   f'fill="{T["soft"]}">{esc(t)}</text>')
                        xx += w_
                    else:
                        out.append(f'<text x="{xx:.1f}" y="{yy:.1f}" font-size="{fs:.1f}" fill="{T["faint"]}">'
                                   f'{esc(t)}</text>')
            return ''.join(out), len(rows) * fs * 1.45

        def text_block(x, y, w, h, mid=False, with_legend=True):
            """The lines (and the legend) inside the box, centred vertically; centred across too if mid."""
            fss = sizes(k, w)
            lf = leg_fs * H * k
            _, hn = need(k, with_legend, w)
            yy = y + max(0.0, (h - hn) / 2)
            out = []
            if True:
                for (t, _, b, col), fs in zip(lines, fss):
                    xx = x + w / 2 if mid else x
                    bw = ('text-anchor="middle" ' if mid else '') + ('font-weight="700" ' if b else '')
                    out.append(f'<text x="{xx:.1f}" y="{yy + fs * 0.95:.1f}" font-size="{fs:.1f}" '
                               f'{bw}fill="{T[col]}">{esc(t)}</text>')
                    yy += fs * 1.28
            if with_legend:
                leg, _ = legend_svg(x + w / 2 if mid else x, yy + 0.15 * lf, w, lf, anchor_mid=mid)
                out.append(leg)
            return ''.join(out)

        def legend_column(x, y, w, h):
            """The legend as a list down the end of a strip (two columns if it doesn't fit in one)."""
            if not legend_rows or not legend:
                return ''
            fs = max(12.0, min(leg_fs * H, h / (1.45 * max(1, min(len(legend), 4)))))
            per_col = max(1, int(h // (fs * 1.45)))
            cols = 1 if len(legend) <= per_col else 2
            cw = w / cols
            items = legend[:per_col * cols]
            more = len(legend) - len(items)
            if more:
                items = items[:-1]
                more += 1
            rows_ = min(per_col, len(items) + (1 if more else 0))
            y0 = y + (h - rows_ * fs * 1.45) / 2
            out = []
            for i, (c, t) in enumerate(items):
                cx_, ry = x + (i // per_col) * cw, y0 + (i % per_col) * fs * 1.45 + fs * 0.95
                out.append(swatch(cx_, ry - fs * 0.33, fs, c) + f'<text x="{cx_ + 1.9 * fs:.1f}" y="{ry:.1f}" '
                           f'font-size="{fs:.1f}" fill="{T["soft"]}">{esc(t)}</text>')
            if more:
                i = len(items)
                cx_, ry = x + (i // per_col) * cw, y0 + (i % per_col) * fs * 1.45 + fs * 0.95
                out.append(f'<text x="{cx_:.1f}" y="{ry:.1f}" font-size="{fs:.1f}" fill="{T["faint"]}">'
                           f'+{more} more</text>')
            return ''.join(out)

        ix, iy, iw, ih = info
        if how == 'group':
            hn = need(k, True, iw)[1]
            d, nfs, gh = group_fit(iw, ih - best['th'] - 0.5 * pad)
            top_ = iy + max(0.0, (ih - hn - 0.5 * pad - gh) / 2)
            o.append(text_block(ix, top_, iw, hn, mid=True))
            o.append(group_svg(ix, top_ + hn + 0.5 * pad, iw, d, nfs))
        elif how == 'gstrip':
            lw = best.get('lw') or 0.0
            gw = best['gw']
            tw = iw - gw - pad - (lw + pad if lw else 0)
            o.append(text_block(ix, iy, tw, ih, with_legend=False))
            d, nfs, gh = group_fit(gw + 1.0, ih)
            o.append(group_svg(ix + tw + pad, iy + (ih - gh) / 2, gw, d, nfs, mid=False))
            if lw:
                o.append(legend_column(ix + iw - lw, iy, lw, ih))
        elif L in ('right', 'left'):
            if how == 'row':
                o.append(picture(ix + P / 2, iy + ih / 2, P))
                o.append(text_block(ix + P + pad, iy, iw - P - pad, ih))
            elif how == 'stack':
                _, hn = need(k, True, iw)
                top_ = iy + max(0.0, (ih - P - 0.5 * pad - hn) / 2)
                o.append(picture(ix + iw / 2, top_ + P / 2, P))
                o.append(text_block(ix, top_ + P + 0.5 * pad, iw, hn, mid=True))
            else:
                o.append(text_block(ix, iy, iw, ih))
        else:
            x_ = ix
            if P:
                o.append(picture(ix + P / 2, iy + ih / 2, P))
                x_ = ix + P + pad
            lw = best.get('lw') or 0.0
            o.append(text_block(x_, iy, ix + iw - x_ - (lw + pad if lw else 0), ih, with_legend=False))
            if lw:
                o.append(legend_column(ix + iw - lw, iy, lw, ih))
        if has_consist:
            import locos as _locos
            by = pad + inner_h + consist_gap
            cx0 = pad + (W - 2 * pad - consist_max_w) / 2.0
            c_svg, _, _, _ = _locos.consist_svg_group(
                consist, cx0, by, consist_max_w, consist_th,
                center=True, rail_color=T['edge'], rail_span=(pad, W - pad),
            )
            if c_svg:
                o.append(c_svg)
        o.append('</svg>')
        _loco_sum = ''
        if has_consist and not consist.get('omit'):
            _l1 = (consist.get('loco_short') or '').strip()
            _l2 = (consist.get('loco2_short') or '').strip()
            if consist.get('double_head') and _l1 and _l2:
                _loco_sum = f'2× {_l1}' if _l1 == _l2 else f'{_l1} + {_l2}'
            else:
                _loco_sum = _l1
        self.last_header = {'layout': L, 'how': how, 'aspect': a, 'legs': len(legs), 'scale': k,
                            'dates': header_dates(legs), 'people': len(grp) if grp else (1 if person else 0),
                            'consist': (consist.get('code') or '') if has_consist else '',
                            'loco': _loco_sum,
                            'leg_id': (consist.get('leg_id') or '') if has_consist else ''}
        return ''.join(o)

    def consist_header_svg(self, consist: Optional[Dict], theme: str = 'offwhite', width: int = 900,
                           aspect: str = 'banner', show_details: bool = True, show_caption: bool = True) -> str:
        """Standalone thread header SVG for one leg's full coupled consist + locomotive on a clean background
        (default off-white #f6f3ec). aspect='banner' makes a sleek compact banner; aspect='3to1' makes an exact
        3:1 header matching post_header_svg."""
        import locos as _locos
        W = int(width)
        T = HEADER_THEMES.get(theme) or HEADER_THEMES['offwhite']
        esc = lambda t: (str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
                         .replace('"', '&quot;'))
        pad_x = round(0.03 * W)
        avail_w = W - 2 * pad_x
        is_3to1 = (aspect == '3to1')
        if not consist:
            H = W // 3 if is_3to1 else max(110, round(0.16 * W))
            fs = max(14.0, round(0.026 * W))
            self.last_header = {'layout': aspect, 'how': 'consist', 'aspect': W / max(1, H), 'legs': 0,
                                'dates': '', 'people': 0, 'consist': '', 'loco': '', 'leg_id': ''}
            return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
                    f'font-family="Helvetica Neue, Helvetica, Arial, sans-serif">'
                    f'<rect width="{W}" height="{H}" fill="{T["bg"]}"/>'
                    f'<text x="{W / 2:.1f}" y="{H / 2 + fs * 0.35:.1f}" font-size="{fs:.1f}" font-weight="700" '
                    f'text-anchor="middle" fill="{T["faint"]}">Pick a leg to render its consist</text></svg>')

        leg_id = consist.get('leg_id') or ''
        leg_obj = None
        if leg_id and self.log is not None:
            try:
                leg_obj = self.log.leg(leg_id)
            except Exception:
                leg_obj = None
        date_str = header_dates([leg_obj]) if leg_obj is not None else (consist.get('date') or '')
        service = (consist.get('service') or '').strip()
        o_name = (consist.get('origin') or '').split(',')[0].strip()
        d_name = (consist.get('dest') or '').split(',')[0].strip()
        mi = lk._num(consist.get('miles'))
        city = getattr(self.log, 'city_of', None) if self.log is not None else None
        home = (city(consist.get('origin') or '') == city(consist.get('dest') or '')) if city and o_name and d_name else (o_name == d_name and bool(o_name))
        route_str = f'{o_name} {"↔" if home else "→"} {d_name}' if (o_name and d_name) else (o_name or d_name)
        if mi:
            route_str = f'{route_str} · {mi:,.0f} mi' if route_str else f'{mi:,.0f} mi'

        # Top editorial lines (optional)
        top_lines: List[Tuple[str, float, bool, str]] = []
        if show_details:
            title = f'{date_str}  ·  {service}' if (date_str and service) else (date_str or service or leg_id)
            if title:
                top_lines.append((title, round(0.029 * W if is_3to1 else 0.025 * W, 1), True, 'ink'))
            if route_str:
                top_lines.append((route_str, round(0.0185 * W if is_3to1 else 0.0165 * W, 1), False, 'soft'))

        # Bottom caption line (optional)
        loco_name = (consist.get('loco_name') or '').strip()
        loco_short = (consist.get('loco_short') or '').strip()
        loco2_short = (consist.get('loco2_short') or '').strip()
        is_dh = bool(consist.get('double_head') and not consist.get('omit') and loco2_short)
        if is_dh:
            power_cap = f'2× {loco_name}' if (consist.get('loco_id') == consist.get('loco2_id')) else f'{loco_short} + {loco2_short}'
            loco_info = f'2× {loco_short}' if (loco_short == loco2_short) else f'{loco_short} + {loco2_short}'
        else:
            power_cap = loco_name
            loco_info = '' if consist.get('omit') else loco_short

        cap_text = ''
        if show_caption:
            cars = consist.get('cars') or []
            cars_str = ' · '.join(cars) if cars else (consist.get('code') or '')
            if cars_str and power_cap and not consist.get('omit'):
                cap_text = f'{cars_str}   —   {power_cap}'
            elif cars_str:
                cap_text = cars_str
            elif power_cap:
                cap_text = power_cap

        def fit_fs(txt: str, fs0: float, bold: bool = False) -> float:
            w0 = _tw(txt, fs0, bold)
            return fs0 * min(1.0, (avail_w / w0) if w0 > 0 else 1.0)

        top_fitted = [(t, fit_fs(t, fs, b), b, col) for t, fs, b, col in top_lines]
        top_h = sum(fs * 1.32 for _, fs, _, _ in top_fitted) if top_fitted else 0.0
        cap_fs = fit_fs(cap_text, round(0.016 * W if is_3to1 else 0.0145 * W, 1), False) if cap_text else 0.0
        cap_h = (cap_fs * 1.35) if cap_text else 0.0

        n_assets = int(consist.get('total_assets') or 0)
        has_extra = bool(not consist.get('omit') and (
            consist.get('host_cars') or consist.get('host_svg') or len(consist.get('locos_list') or []) > 1
        ))
        w_frac = 0.96 if n_assets >= 7 else (0.94 if n_assets >= 5 else (0.86 if has_extra else 0.70))
        train_max_w = w_frac * avail_w
        train_x0 = pad_x + (avail_w - train_max_w) / 2.0
        max_train_h = min(round((0.065 if is_3to1 else 0.052) * W, 1), 38.0)
        _, _tw_d, th, _ = _locos.consist_svg_group(consist, train_x0, 0.0, train_max_w, max_train_h, center=True)
        if th <= 0:
            th = round(0.042 * W)

        gap_top = round(0.020 * W) if top_fitted else 0.0
        gap_bot = round(0.015 * W) if cap_text else 0.0
        content_h = top_h + gap_top + th + gap_bot + cap_h
        pad_y = round(0.024 * W)
        if is_3to1:
            H = W // 3
            if content_h + 2 * pad_y > H:
                th = max(20.0, H - 2 * pad_y - top_h - gap_top - gap_bot - cap_h)
                content_h = top_h + gap_top + th + gap_bot + cap_h
            y0 = max(pad_y * 0.6, (H - content_h) / 2.0)
        else:
            H = max(int(round(content_h + 2 * pad_y)), int(round(0.095 * W)))
            y0 = (H - content_h) / 2.0

        o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
             f'font-family="Helvetica Neue, Helvetica, Arial, sans-serif">',
             f'<rect width="{W}" height="{H}" fill="{T["bg"]}"/>']
        yy = y0
        for t, fs, b, col in top_fitted:
            bw = 'font-weight="700" ' if b else ''
            o.append(f'<text x="{W / 2:.1f}" y="{yy + fs * 0.92:.1f}" font-size="{fs:.1f}" {bw}'
                     f'text-anchor="middle" fill="{T[col]}">{esc(t)}</text>')
            yy += fs * 1.32
        yy += gap_top
        c_svg, c_tw, c_th, rail_y = _locos.consist_svg_group(
            consist, train_x0, yy, train_max_w, th,
            center=True, rail_color=T['edge'], rail_span=(pad_x, W - pad_x),
        )
        if c_svg:
            o.append(c_svg)
        else:
            nfs = max(12.0, round(0.017 * W))
            o.append(f'<text x="{W / 2:.1f}" y="{yy + th / 2 + nfs * 0.35:.1f}" font-size="{nfs:.1f}" '
                     f'text-anchor="middle" fill="{T["faint"]}">No consist or locomotive image available for '
                     f'{esc((self.log.no(leg_id) if leg_id else "") or "this leg")}</text>')
        yy += th + gap_bot
        if cap_text:
            o.append(f'<text x="{W / 2:.1f}" y="{yy + cap_fs * 0.92:.1f}" font-size="{cap_fs:.1f}" '
                     f'text-anchor="middle" fill="{T["faint"]}">{esc(cap_text)}</text>')
        o.append('</svg>')
        self.last_header = {'layout': aspect, 'how': 'consist', 'aspect': W / max(1, H), 'legs': 1,
                            'dates': date_str, 'people': 0, 'consist': consist.get('code') or '',
                            'loco': loco_info, 'leg_id': leg_id}
        return ''.join(o)

    # ---- line speeds (track_speeds.pkl.gz): used quietly for estimates; no warnings come from them
    def speeds(self):
        """(mph bytes, source bytes) per edge, or None when there's no speed table (or it's for another network)."""
        sp = self.__dict__.get('_speeds', False)
        if sp is False:
            sp = None
            path = os.path.join(self.dir, 'track_speeds.pkl.gz')
            if self.available() and os.path.exists(path):
                try:
                    with gzip.open(path, 'rb') as f:
                        d = pickle.load(f)
                    net = self.load_net()
                    if d.get('edges') == net.base_edges:
                        mph = bytearray(d['mph'])
                        src = bytearray(d['src'])
                        for e in range(net.base_edges, len(net.eu)):
                            if e in net.split_parent:
                                p = net.split_parent[e]
                                mph.append(mph[p])
                                src.append(src[p])
                            elif e in net.future_info and net.future_info[e].get('speed'):
                                mph.append(max(5, min(255, int(round(net.future_info[e]['speed'])))))
                                src.append(3)
                            else:
                                a = net.attrs[net.eat[e]]
                                mph.append(SPEED_DEFAULTS.get(a[0], 10))
                                src.append(0)
                        sp = (bytes(mph), bytes(src))
                except Exception:
                    sp = None
            self._speeds = sp
        return sp

    def minutes_per_mile(self):
        """Per-edge minutes a mile at line speed (for the "fastest" search), or None."""
        mpm = self.__dict__.get('_mpm')
        if mpm is None and self.speeds():
            mph = self.speeds()[0]
            mpm = array('f', (60.0 / max(5, v) for v in mph))
            self._mpm = mpm
        return mpm

    def line_minutes(self, edges) -> Optional[float]:
        """Minutes at line speed over [(edge, miles, piece)…] (no stops, no slowing), or None without speeds."""
        mpm = self.minutes_per_mile()
        if mpm is None:
            return None
        return sum(mi * mpm[e] for e, mi, _ in edges)

    def speed_profile(self, leg: 'lk.Leg') -> Optional[List[Tuple[float, float]]]:
        """[(miles along the leg's map route, minutes at line speed)] at each piece's end, for the Waypoint studio."""
        mpm = self.minutes_per_mile()
        p = self.plan(leg, lookup=False)
        if mpm is None or p is None:
            return None
        with self.lock:
            t = self._trace(leg, p, with_edges=True)
        if not t['ok'] or not t['edges']:
            return None
        knots = [(0.0, 0.0)]
        for e, mi, piece in t['edges']:
            geo = sum(_hav(*piece[i], *piece[i + 1]) for i in range(len(piece) - 1)) if piece else mi
            knots.append((knots[-1][0] + geo, knots[-1][1] + mi * mpm[e]))
        return knots

    # ---- the Navigator tab: routes between any two places, overall and within one railroad's rights
    NAV_OFF_RIGHTS = 40.0          # cost multiplier for track outside the carrier's rights (allowed, but only to bridge gaps)

    def nav_weights(self, mark: Optional[str] = None) -> List[float]:
        """Costs per track kind: lines 1, yard/industry track 2 (only where needed), out of service: not usable.
        With a mark, track it neither owns nor has rights on costs NAV_OFF_RIGHTS times as much."""
        cache = self.__dict__.setdefault('_nav_w', {})
        if mark not in cache:
            net = self.load_net()
            w = []
            for a in net.attrs:
                f = 1e6 if a[0] in ('X', 'F') else 2.0 if a[0] in ('Y', 'I', 'S') else 1.0
                if mark and mark not in a[2] and not (len(a) > 3 and mark in a[3]):
                    f *= self.NAV_OFF_RIGHTS
                w.append(f)
            cache[mark] = w
        return cache[mark]

    def _nav_snap(self, lon: float, lat: float, mark: Optional[str] = None, within: float = 3.0):
        """Where a place joins usable track (in service; the carrier's rights if a mark is given), within `within`
        miles; lines before yard track. None if there's none that close."""
        net = self.load_net()
        near = self._edges_by(lon, lat, within)
        ok = []
        for e in near:
            a = net.attrs[net.eat[e]]
            if a[0] in ('X', 'F') or (mark and mark not in a[2] and not (len(a) > 3 and mark in a[3])):
                continue
            ok.append(e)
        for pool in ([e for e in ok if net.attrs[net.eat[e]][0] in ('M', 'O')], ok):
            hit = net.snap_edges(lon, lat, pool) if pool else None
            if hit is not None and hit[3] <= within:
                return hit
        return None

    def nav_candidates(self, a: Tuple[float, float], b: Tuple[float, float], within: float = 3.0) -> List[str]:
        """Railroads that own or have rights on in-service track near both places."""
        net = self.load_net()

        def marks_near(lon, lat):
            out = set()
            for e in self._edges_by(lon, lat, within):
                at = net.attrs[net.eat[e]]
                if at[0] in ('M', 'O'):
                    out.update(at[2])
                    if len(at) > 3:
                        out.update(at[3])
            return out
        return sorted(marks_near(*a) & marks_near(*b))

    def nav_route(self, a: Tuple[float, float], b: Tuple[float, float], mark: Optional[str] = None,
                  fastest: bool = False, via: Optional[List[Tuple[float, float]]] = None) -> Dict:
        """The cheapest route from a to b (lon, lat): shortest over usable track, or, with a mark, staying on that
        railroad's owned and rights track wherever it can. {'ok', 'why', 'mark', 'miles', 'line', 'pct' (share on
        the mark's rights), 'off_miles', 'owners' (as ownership() gives them), 'handoffs' [(owner key, miles)],
        'lines' [(line name, owner key, miles)], 'ends_mi' (how far each place is from that track)}."""
        net = self.load_net()
        out = {'ok': False, 'why': '', 'mark': mark, 'miles': 0.0, 'line': [], 'pct': None, 'off_miles': 0.0,
               'owners': [], 'handoffs': [], 'lines': [], 'ends_mi': (None, None), 'pieces': [], 'minutes': None,
               'fastest': fastest}
        pts = [a] + list(via or []) + [b]
        snaps = self._together(pts, [self._nav_snap(p[0], p[1], mark) for p in pts], mark, (True, False))
        who = f'{mark} track' if mark else 'track in service'
        if any(s_ is None for s_ in snaps):
            k = next(i for i, s_ in enumerate(snaps) if s_ is None)
            out['why'] = f'no {who} within 3 miles of the ' + ('start' if k == 0 else 'end' if k == len(pts) - 1
                                                                else f'Via point {k}')
            return out
        sa, sb = snaps[0], snaps[-1]
        ew = self.minutes_per_mile() if fastest else None
        miles, line, edges = 0.0, [], []
        got = self._paths(pts, snaps, self.nav_weights(mark), ew=ew, mark=mark)
        if got is None:
            out['why'] = f'no connected {who} between them'
            return out
        for res in got:
            miles += res[0]
            line.extend(res[1] if not line else res[1][1:])
            edges.extend(res[2])
        return self._nav_pack(out, miles, line, edges, mark, (sa[3], sb[3]))

    def nav_flag_route(self, a: Tuple[float, float], b: Tuple[float, float], code: str,
                       via: Optional[List[Tuple[float, float]]] = None) -> Dict:
        """The route from a to b that keeps to what a fallen flag owned about 1950 where that makes sense (other track costs FLAG_OFF
        times as much), as nav_route gives them. 'mark' is 'flag:MILW'; also 'flag', 'steer' (the line for a leg), 'pct' and 'off_miles' (on
        and off its track) and 'unknown' (miles of track whose flag isn't in the table)."""
        net = self.load_net()
        out = {'ok': False, 'why': '', 'mark': f'flag:{code}', 'flag': code, 'steer': self.flag_steer(code), 'miles': 0.0, 'line': [], 'pct': None,
               'off_miles': 0.0, 'unknown': 0.0, 'owners': [], 'handoffs': [], 'lines': [], 'ends_mi': (None, None), 'pieces': [], 'minutes': None,
               'fastest': False}
        on, ew, _ = self.flag_track({code})
        if not any(on):
            out['why'] = f'no track is marked {code} in the fallen flags yet'
            return out
        pts = [a] + list(via or []) + [b]
        snaps = self._together(pts, [self._nav_snap(p[0], p[1]) for p in pts], None, (True, False))
        if any(s_ is None for s_ in snaps):
            out['why'] = 'no track in service within 3 miles of one of the places'
            return out
        miles, line, edges = 0.0, [], []
        got = self._paths(pts, snaps, self.nav_weights(), ew=ew)
        if got is None:
            out['why'] = 'no connected track in service between them'
            return out
        for res in got:
            miles += res[0]
            line.extend(res[1] if not line else res[1][1:])
            edges.extend(res[2])
        self._nav_pack(out, miles, line, edges, None, (None, None))
        got = sum(mi for e, mi, _ in edges if on[e])
        out.update(pct=100.0 * got / (miles or 1.0), off_miles=miles - got, unknown=max(0.0, miles - sum(m for _, m in out['flags'])))
        return out

    def _nav_pack(self, out: Dict, miles: float, line, edges, mark: Optional[str], ends_mi) -> Dict:
        """Fill a Navigator route result from a path's miles, line and [(edge, miles, piece)…]."""
        net = self.load_net()
        on = 0.0
        hand: List[List] = []
        lines: List[List] = []
        for e, mi, _ in edges:
            at = net.attrs[net.eat[e]]
            owners = '/'.join(sorted(at[3] if len(at) > 3 and at[3] else at[2])) or '?'
            if mark and (mark in at[2] or (len(at) > 3 and mark in at[3])):
                on += mi
            if hand and hand[-1][0] == owners:
                hand[-1][1] += mi
            else:
                hand.append([owners, mi])
            nm = _title(at[4]) if len(at) > 4 and at[4] else ''
            if lines and lines[-1][0] == nm and lines[-1][1] == owners:
                lines[-1][2] += mi
            else:
                lines.append([nm, owners, mi])
        summ = self._summarise(miles, True, edges, net)
        tot = miles or 1.0
        big = max(1.0, 0.01 * tot)
        out.update(ok=True, miles=miles, line=[[round(x, 5), round(y, 5)] for x, y in line],
                   pct=(100.0 * on / tot) if mark else None, off_miles=(miles - on) if mark else 0.0,
                   owners=summ['owners'], pieces=summ['pieces'], ends_mi=ends_mi,
                   minutes=self.line_minutes(edges), edges=[(e, mi) for e, mi, _ in edges],
                   flags=sorted(((k, v) for k, v in summ['flags'].items() if k), key=lambda kv: -kv[1]),
                   handoffs=_merge_runs([(k, m) for k, m in hand if m >= big] or [(k, m) for k, m in hand]),
                   lines=[(n, k, m) for n, m, k in _merge_runs([(n, m, k) for n, k, m in lines if m >= big and n])])
        return out

    def explore(self, o_text: str, d_text: str, extra_marks: Optional[List[str]] = None, lookup: bool = True,
                progress=None, via: Optional[List[str]] = None, steer: str = '', service: str = '',
                date: str = '') -> Dict:
        """Everything the Navigator shows for a pair of places: the shortest route, and for every railroad with
        track near both ends (plus any asked for; 'flag:MILW' asks for a fallen flag's), its own best route. {'o', 'd', 'errors', 'shortest',
        'carriers': [routes, most on-rights first]}."""
        res = {'o': None, 'd': None, 'errors': [], 'shortest': None, 'fastest': None, 'carriers': [],
               'via': [], 'steered': None}
        for k, t in (('o', o_text), ('d', d_text)):
            c = self.steer_point((t or '').strip(), lookup) if (t or '').strip() else None
            if c is None:
                res['errors'].append(f'couldn’t find "{t}"' if (t or '').strip() else 'type a place')
            res[k] = c
        for t in [v.strip() for v in (via or []) if (v or '').strip()]:
            c = self.steer_point(t, lookup)
            if c is None:
                res['errors'].append(f'couldn’t find the Via point "{t}"')
            else:
                res['via'].append((c[0], c[1], t))
        if res['errors'] or not self.available():
            return res
        a, b = res['o'][:2], res['d'][:2]
        vpts = [(x, y) for x, y, _ in res['via']]
        with self.lock:
            res['shortest'] = self.nav_route(a, b, via=vpts)
            if self.minutes_per_mile() is not None:
                res['fastest'] = self.nav_route(a, b, fastest=True, via=vpts)
            marks = self.nav_candidates(a, b)
            for m in extra_marks or []:
                if m and m not in marks:
                    marks.append(m)
            for i, m in enumerate(marks):
                if progress:
                    progress(i, len(marks), m)
                r = self.nav_flag_route(a, b, m[5:], vpts) if m.startswith('flag:') else self.nav_route(a, b, m, via=vpts)
                res['carriers'].append(r)
        if (steer or '').strip() or (service or '').strip():
            res['steered'] = self.nav_steered(o_text, d_text, [t for _, _, t in res['via']], steer, service, date,
                                              lookup=lookup)
        res['carriers'].sort(key=lambda r: (not r['ok'], -(r['pct'] or 0), r['miles']))
        return res

    def nav_leg(self, o_text: str, d_text: str, via: Optional[List[str]] = None, steer: str = '',
                service: str = '', date: str = '') -> 'lk.Leg':
        """A leg that exists only to be routed (the Navigator's steered route; the Timetable assist)."""
        if not date:
            date = lk.fmt_date(lk.datetime.now().date())
        return lk.Leg(leg_id='NAV', date=date, service=(service or '').strip(), origin=(o_text or '').strip(),
                      dest=(d_text or '').strip(), passengers='', miles='', duration='',
                      via='; '.join(v.strip() for v in (via or []) if (v or '').strip()),
                      map_via='; '.join(x.strip() for x in re.split(r'[;\n]+', steer or '') if x.strip()))

    def nav_steered(self, o_text: str, d_text: str, via: Optional[List[str]] = None, steer: str = '',
                    service: str = '', date: str = '', lookup: bool = True) -> Dict:
        """The route a leg with these ends, Via points, hidden steering and service would be drawn along (the leg
        router: prefer / avoid / line: / start: / end:, an Amtrak train's own stops), as a Navigator route."""
        out = {'ok': False, 'why': '', 'mark': None, 'miles': 0.0, 'line': [], 'pct': None, 'off_miles': 0.0,
               'owners': [], 'handoffs': [], 'lines': [], 'ends_mi': (None, None), 'pieces': [], 'minutes': None,
               'fastest': False, 'steer_errors': [], 'steer_points': []}
        leg = self.nav_leg(o_text, d_text, via, steer, service, date)
        p = self.plan(leg, lookup)
        if p is None:
            out['why'] = 'a place still has to be looked up'
            return out
        out['steer_errors'] = p['errors']
        out['steer_points'] = [(x, y, n) for n, x, y, _, _ in p['hidden']] + \
                              [(v[1], v[2], f'{k}: {v[0]}') for k, v in p['ends'].items()]
        with self.lock:
            t = self._trace(leg, p, with_edges=True)
        if not t['ok']:
            out['why'] = 'no connected track through those points'
            return out
        return self._nav_pack(out, t['total'], [tuple(x) for x in t['line']], t['edges'], None, (None, None))

    # ---- Timetable assist: real Amtrak trains, and freight routings with running times, between two places
    TRAIN_NAMES = {'1': 'Sunset Limited', '2': 'Sunset Limited', '3': 'Southwest Chief', '4': 'Southwest Chief',
                   '5': 'California Zephyr', '6': 'California Zephyr', '7': 'Empire Builder', '8': 'Empire Builder',
                   '27': 'Empire Builder', '28': 'Empire Builder', '11': 'Coast Starlight', '14': 'Coast Starlight',
                   '19': 'Crescent', '20': 'Crescent', '21': 'Texas Eagle', '22': 'Texas Eagle',
                   '421': 'Texas Eagle', '422': 'Texas Eagle', '40': 'Floridian', '41': 'Floridian',
                   '42': 'Pennsylvanian', '43': 'Pennsylvanian', '48': 'Lake Shore Limited',
                   '49': 'Lake Shore Limited', '448': 'Lake Shore Limited', '449': 'Lake Shore Limited',
                   '50': 'Cardinal', '51': 'Cardinal', '52': 'Auto Train', '53': 'Auto Train', '54': 'Vermonter',
                   '55': 'Vermonter', '56': 'Vermonter', '57': 'Vermonter', '58': 'City of New Orleans',
                   '59': 'City of New Orleans', '63': 'Maple Leaf', '64': 'Maple Leaf', '68': 'Adirondack',
                   '69': 'Adirondack', '79': 'Carolinian', '80': 'Carolinian', '89': 'Palmetto', '90': 'Palmetto',
                   '91': 'Silver Star', '92': 'Silver Star', '97': 'Silver Meteor', '98': 'Silver Meteor'}

    TRAIN_RANGES = [(65, 67, 'Northeast Regional'), (71, 78, 'Piedmont'), (82, 199, 'Northeast Regional'),
                    (230, 284, 'Empire Service'), (290, 291, 'Ethan Allen Express'), (300, 307, 'Lincoln Service'),
                    (311, 316, 'Missouri River Runner'), (329, 343, 'Hiawatha'), (350, 355, 'Wolverine'),
                    (364, 365, 'Blue Water'), (370, 371, 'Pere Marquette'), (500, 519, 'Cascades'),
                    (520, 551, 'Capitol Corridor'), (562, 595, 'Pacific Surfliner'), (600, 676, 'Keystone Service'),
                    (680, 699, 'Downeaster'), (720, 751, 'Capitol Corridor'), (757, 799, 'Pacific Surfliner'),
                    (821, 822, 'Heartland Flyer'), (1105, 1106, 'Winter Park Express'), (1333, 1340, 'Borealis'),
                    (2100, 2299, 'Acela')]

    def train_name(self, train: str) -> str:
        """'51' -> 'Cardinal': the name the log itself gives that number if any, else the long-distance name."""
        names = self.__dict__.get('_log_train_names')
        if names is None or names[0] != len(self.log.legs):
            got: Dict[str, str] = {}
            for l in self.log.legs:
                m = re.match(r'No\.\s*(\d+)\s+([^"“(/]+)', l.service.strip())
                if m and m.group(2).strip() and not re.search(r'\bNo\.', m.group(2)):
                    got[m.group(1)] = m.group(2).strip()
            names = (len(self.log.legs), got)
            self._log_train_names = names
        if train in names[1] or train in self.TRAIN_NAMES:
            return names[1].get(train) or self.TRAIN_NAMES[train]
        n = int(train) if train.isdigit() else -1
        for lo, hi, nm_ in self.TRAIN_RANGES:
            if lo <= n <= hi:
                return nm_
        if 1000 < n < 1300:                               # another timetable of the same train (1040 = No. 40)
            return self.train_name(str(n - 1000))
        return ''

    def _assist_station(self, text: str) -> Optional[Dict]:
        """The Amtrak station a place means: its name ('Philadelphia, PA', '30th Street Station'), its code, or the
        nearest Amtrak station within 8 miles of it."""
        t = (text or '').strip()
        if not t:
            return None
        if re.fullmatch(r'[A-Za-z]{3}', t):
            r = next((r for r in lk._STATIONS if r['code'] == t.upper()), None)
            if r:
                return r
        r = lk.match_station(t)
        if r:
            return r
        c = self.steer_point(t, lookup=False)
        if not c:
            return None
        best = None
        for r in lk._STATIONS:
            if r.get('lat') and r.get('lon'):
                d = _hav(c[0], c[1], float(r['lon']), float(r['lat']))
                if d <= 8 and (best is None or d < best[0]):
                    best = (d, r)
        return best[1] if best else None

    def _utc_off(self, code: str, date: str) -> int:
        """Minutes a station's clock is ahead of UTC at noon on a date (MM.DD.YY; today if blank)."""
        r = next((x for x in lk._STATIONS if x['code'] == code), {})
        name = f'{r.get("city", "")}, {r.get("state", "")}'
        tz = r.get('tz') or lk.station_tz(name)
        try:
            base = lk.parse_date(date) if date else lk.datetime.now().date()
        except Exception:
            base = lk.datetime.now().date()
        noon = lk.datetime(base.year, base.month, base.day, 12, 0)
        try:
            return int(noon.replace(tzinfo=lk._tzinfo(tz)).utcoffset().total_seconds() // 60)
        except Exception:
            return 0

    def _amtrak_miles(self, codes: Tuple[str, ...]) -> Optional[float]:
        """Map miles along Amtrak-preferred track through a train's stops (remembered for the session)."""
        cache = self.__dict__.setdefault('_tt_miles', {})
        if codes in cache:
            return cache[codes]
        if not self.available():
            return None
        by_code = {r['code']: r for r in lk._STATIONS}
        net = self.load_net()
        snaps = []
        for c in codes:
            r = by_code.get(c)
            if r and r.get('lat') and r.get('lon'):
                s_ = self.snap_point(net, float(r['lon']), float(r['lat']), True)
                if s_ is not None:
                    snaps.append(s_)
        miles = None
        if len(snaps) >= 2:
            w = net.weights(True, None)
            tot = 0.0
            with self.lock:
                for a_, b_ in zip(snaps, snaps[1:]):
                    res = net.path(a_, b_, w)
                    if res is None:
                        tot = None
                        break
                    tot += res[0]
            miles = round(tot, 1) if tot is not None else None
        cache[codes] = miles
        return miles

    def amtrak_options(self, o_text: str, d_text: str, via: Optional[List[str]] = None, date: str = '',
                       limit_miles: int = 14, _others: bool = True) -> Dict:
        """Every Amtrak train in the timetable that calls at the origin and later the destination (and at the Via
        points that are Amtrak stations, in order): {'o', 'd' (station rows), 'trains': [{'train', 'name', 'label',
        'service', 'dep', 'arr' (HHMM local), 'plus' (days later it arrives), 'minutes' (time-zone aware), 'miles',
        'mph', 'ends' (where the train runs from and to), 'stops': [(code, 'City, ST', arrive HHMM, leave HHMM or
        '')]}], 'note'}. Each timetable version of a train (seasonal, weekday/weekend) gets its own row."""
        out = {'o': None, 'd': None, 'trains': [], 'note': ''}
        o, d = self._assist_station(o_text), self._assist_station(d_text)
        out['o'], out['d'] = o, d
        if not o or not d:
            miss = [t for t, r in ((o_text, o), (d_text, d)) if not r]
            out['note'] = 'no Amtrak station at or within 8 miles of ' + ' or '.join(f'"{t}"' for t in miss)
            return out
        if o['code'] == d['code']:
            out['note'] = 'both ends are the same Amtrak station'
            return out
        vcodes = [r['code'] for r in (self._assist_station(v) for v in (via or []) if (v or '').strip()) if r]
        by_code = {r['code']: r for r in lk._STATIONS}

        def nm(c):
            r = by_code.get(c, {})
            return lk.station_label(r) if r.get('city') and r.get('state') else c
        tt = self._timetable()
        z = self._utc_off(o['code'], date) - self._utc_off(d['code'], date)
        seen = set()
        rows = []
        for train, seqs in self._train_stops().items():
            if train.isdigit() and int(train) >= 3000:       # Amtrak Thruway buses, not trains
                continue
            for seq in seqs:
                if o['code'] not in seq or d['code'] not in seq:
                    continue
                i, j = seq.index(o['code']), seq.index(d['code'])
                if i >= j:
                    continue
                mid = seq[i + 1:j]
                k, ok = 0, True
                for v in vcodes:                       # Via stations must be called at, in order
                    if v in mid[k:]:
                        k = mid.index(v, k) + 1
                    else:
                        ok = False
                        break
                if not ok:
                    continue
                deps = tt.get((train, o['code']), {}).get('dep') or tt.get((train, o['code']), {}).get('arr') or []
                arrs = tt.get((train, d['code']), {}).get('arr') or tt.get((train, d['code']), {}).get('dep') or []
                for vi, (dd, dm) in enumerate(deps):
                    if not arrs:
                        break
                    ad, am = arrs[min(vi, len(arrs) - 1)]
                    mins = (ad * 1440 + am) - (dd * 1440 + dm) + z
                    if mins <= 0:
                        continue
                    key = (train, dm, am, ad - dd)
                    if key in seen:
                        continue
                    seen.add(key)

                    def at(c, ev, vi=vi, train=train):
                        lst = tt.get((train, c), {}).get(ev) or []
                        if not lst:
                            return ''
                        m = lst[min(vi, len(lst) - 1)][1]
                        return f'{m // 60:02d}{m % 60:02d}'
                    stops = []
                    for c in mid:
                        a_, l_ = at(c, 'arr') or at(c, 'dep'), at(c, 'dep')
                        stops.append((c, nm(c), a_, l_ if l_ and l_ != a_ else ''))
                    name = self.train_name(train)
                    rows.append({'train': train, 'name': name, 'codes': tuple(seq[i:j + 1]),
                                 'dep': f'{dm // 60:02d}{dm % 60:02d}', 'arr': f'{am // 60:02d}{am % 60:02d}',
                                 'plus': max(0, ad - dd), 'minutes': mins, 'stops': stops,
                                 'ends': f'{nm(seq[0])} – {nm(seq[-1])}',
                                 'label': f'No. {train}' + (f' {name}' if name else ''),
                                 'service': f'No. {train}' + (f' {name}' if name else '')})
        rows.sort(key=lambda r: (r['dep'], r['minutes']))
        done = 0
        cache = self.__dict__.setdefault('_tt_miles', {})
        for r in rows:                                     # map miles, once per stopping pattern
            if r['codes'] in cache or done < limit_miles:
                if r['codes'] not in cache:
                    done += 1
                r['miles'] = self._amtrak_miles(r['codes'])
            else:
                r['miles'] = None
        for r in rows:
            if r['miles'] is None:                         # another train on the same pair: close enough
                r['miles'] = next((x['miles'] for x in rows if x.get('miles')), None)
            r['mph'] = round(r['miles'] / (r['minutes'] / 60.0), 1) if r['miles'] else None
        if _others:                                        # a city's name alone: its other stations' trains too, those that skip the main one
            def also(text, r):
                plain = lk._norm((text or '').split(',')[0]) == lk._norm(r['city'])
                return [r['code']] + [x['code'] for x in lk._STATIONS if plain and x['code'] != r['code'] and (x['city'], x['state']) == (r['city'], r['state'])]
            have = {r['train'] for r in rows}
            for a in also(o_text, o):
                for b in also(d_text, d):
                    if (a, b) != (o['code'], d['code']) and a != b:
                        more = [r for r in self.amtrak_options(a, b, via, date, 2, False)['trains'] if r['train'] not in have]
                        have |= {r['train'] for r in more}
                        for r in more:
                            r['label'] += ' (' + ', '.join(by_code[x]['station'] for x, y in ((a, o), (b, d)) if x != y['code']) + ')'
                        rows += more
            rows.sort(key=lambda r: (r['dep'], r['minutes']))
        out['trains'] = rows
        if not rows:
            out['note'] = (f'no Amtrak train in the timetable calls at {o["code"]} and then {d["code"]}'
                           + (' by way of the Via stations' if vcodes else ''))
        return out

    def freight_pace(self) -> Dict:
        """How the log's own non-Amtrak moves compare with running at line speed: {'factor' (logged time ÷ line-speed
        time, the median: below 1 means the log runs faster than the FRA line speeds), 'n' (legs it's from),
        'default' (True when there were too few to go by)}.
        Legs of 20+ miles with a duration, not switching moves. Worked out once a session."""
        got = self.__dict__.get('_pace')
        if got is not None:
            return got
        mpm = self.minutes_per_mile()
        ratios = []
        if mpm is not None:
            for l in self.log.legs:
                try:
                    if self.log.operator_of(l) == 'Amtrak' or 'switch' in l.service.lower() or l.minutes <= 0:
                        continue
                    if lk._num(l.miles) < 20:
                        continue
                    own = self.ownership(l)
                    if not own or not own.get('routed') or not own.get('edge_mi'):
                        continue
                    line_min = sum(mi * mpm[e] for e, mi in own['edge_mi'])
                    if line_min > 5:
                        ratios.append(l.minutes / line_min)
                except Exception:
                    continue
        ratios.sort()
        if len(ratios) >= 3:
            got = {'factor': max(0.5, min(4.0, ratios[len(ratios) // 2])), 'n': len(ratios), 'default': False}
        else:
            got = {'factor': 1.6, 'n': len(ratios), 'default': True}
        self._pace = got
        return got

    def handoff_points(self, edges) -> List[Tuple[str, float, float]]:
        """Where a route changes hands (owner): [(name for a timing point, lon, lat)], named after an Amtrak station
        within 3 miles if there is one, else 'lat, lon'."""
        net = self.load_net()
        out: List[Tuple[str, float, float]] = []
        prev = None
        for e, mi in edges:
            at = net.attrs[net.eat[e]]
            key = '/'.join(sorted(at[3] if len(at) > 3 and at[3] else at[2])) or '?'
            if prev is not None and key != prev and mi > 0.5:
                g = net.geom(e)
                if g:
                    lon, lat = g[0]
                    best = None
                    for r in lk._STATIONS:
                        if r.get('lat') and r.get('lon'):
                            d = _hav(lon, lat, float(r['lon']), float(r['lat']))
                            if d <= 3 and (best is None or d < best[0]):
                                best = (d, r)
                    name = f'{best[1]["city"]}, {best[1]["state"]}' if best else f'{lat:.4f}, {lon:.4f}'
                    if not out or out[-1][0] != name:
                        out.append((name, lon, lat))
            prev = key
        return out

    def timetable_assist(self, o_text: str, d_text: str, via: Optional[List[str]] = None, steer: str = '',
                         service: str = '', date: str = '', lookup: bool = True) -> Dict:
        """Everything the Timetable assist panel shows: {'amtrak': amtrak_options(), 'freight': {'routes': [{'key',
        'label', 'mark', 'miles', 'line_minutes', 'minutes' (at the log's own freight pace), 'pct', 'owners', 'steer'
        (the steering line that follows it), 'handoffs' [(name, lon, lat)]}], 'pace': freight_pace(), 'errors'}}."""
        out = {'amtrak': self.amtrak_options(o_text, d_text, via, date),
               'freight': {'routes': [], 'errors': [], 'pace': None}}
        if not self.available():
            out['freight']['errors'].append('the map data is missing')
            return out
        res = self.explore(o_text, d_text, None, lookup, via=via, steer=steer, service='', date=date)
        if res['errors']:
            out['freight']['errors'] = res['errors']
            return out
        pace = self.freight_pace()
        out['freight']['pace'] = pace
        names = self.mark_names()
        cands = []
        if res.get('steered') and res['steered']['ok']:
            cands.append(('steered', 'Your steered route', None, res['steered']))
        cands.append(('shortest', 'Shortest available', None, res['shortest']))
        for r in res['carriers']:
            if r['ok'] and (r['pct'] or 0) >= 95.0 and r['mark'] != 'AMTK':
                m = r['mark']
                cands.append(('mark:' + m, f'{names.get(m, m)} ({m})' if names.get(m, m) != m else m, m, r))
        seen = set()
        for key, label, mark, r in cands:
            if not r or not r['ok']:
                continue
            sig = (round(r['miles']), tuple(k for k, _ in r['handoffs']))
            if sig in seen and key != 'steered':          # the same track as a route already listed
                continue
            seen.add(sig)
            lm = r.get('minutes')
            out['freight']['routes'].append({
                'key': key, 'label': label, 'mark': mark, 'miles': round(r['miles'], 1), 'line_minutes': lm,
                'minutes': int(round(lm * pace['factor'])) if lm else None, 'pct': r['pct'],
                'owners': ' → '.join(f'{k} {m:,.0f}' for k, m in r['handoffs']),
                'steer': f'prefer {mark}' if mark else '',
                'handoffs': self.handoff_points(r.get('edges') or [])})
        return out

    def _station_marks(self, x0, x1, y0, y1, P, W, H, top, bottom, mpp, esc) -> str:
        """Amtrak stations in view as small labelled dots (labels only where there's room); commuter stations as
        tiny dots once zoomed in. For finding your way around the Track network map."""
        dots, labels, boxes = [], [], []
        if mpp <= 0.12:
            for c in self.commuter_index().rows:
                lon, lat = float(c['lon']), float(c['lat'])
                if x0 <= lon <= x1 and y0 <= lat <= y1 and not c.get('amtrak'):
                    x, y = P(lon, lat)
                    dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.2" fill="#fff" stroke="#555" '
                                f'stroke-width="0.9"><title>{esc(c["name"])} ({AGENCY_NAMES.get(c["agency"], c["agency"])})'
                                f'</title></circle>')
        pts = []
        for r in lk._STATIONS:
            if not (r.get('lat') and r.get('lon')):
                continue
            lon, lat = float(r['lon']), float(r['lat'])
            if x0 <= lon <= x1 and y0 <= lat <= y1:
                pts.append((r, P(lon, lat)))
        for r, (x, y) in pts:
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.4" fill="#fff" stroke="#222" stroke-width="1.4">'
                        f'<title>{esc(r["station"])} ({r["code"]}), Amtrak</title></circle>')
            boxes.append((x - 4, y - 4, x + 4, y + 4))
        fs = 10.5
        for r, (x, y) in pts:
            text = r['station'] if mpp <= 0.15 else r['city']
            tw = 0.56 * fs * len(text)
            for bx, by, anchor in ((x + 6, y + 3.5, 'start'), (x - 6, y + 3.5, 'end'), (x, y - 7, 'middle'),
                                   (x, y + 15, 'middle')):
                left = bx if anchor == 'start' else bx - tw if anchor == 'end' else bx - tw / 2
                b = (left - 1, by - fs, left + tw + 1, by + 3)
                if b[0] < 4 or b[2] > W - 4 or b[1] < top or b[3] > H - bottom:
                    continue
                if all(b[2] < o_[0] or b[0] > o_[2] or b[3] < o_[1] or b[1] > o_[3] for o_ in boxes):
                    boxes.append(b)
                    labels.append(f'<text x="{bx:.1f}" y="{by:.1f}" text-anchor="{anchor}" font-size="{fs}">'
                                  f'{esc(text)}</text>')
                    break
        return (''.join(dots) + '<g fill="#222" stroke="#f4f1ea" stroke-width="3" paint-order="stroke" '
                'stroke-linejoin="round">' + ''.join(labels) + '</g>')

    def _network_layer(self, box, path_d, mpp: float, mode: str, mark: str):
        """The "Track network" layer: every line in the box, by owner (mode 'owner') or masked to one railroad
        (mode 'rights': what `mark` owns, where it has rights in the host's colour, everything else faded), by line
        speed ('speed') or by fallen flag ('flag': solid where sure, dashed where likely, grey for a guess or none).
        Returns (svg, legend [(colour, label)], miles of line in view). Yard and industry track only when zoomed in
        (it isn't counted in the miles); out-of-service track is dashed."""
        net = self.load_net()
        names = self.mark_names()
        yards = mpp <= 0.25
        tol = 0.6 if mpp <= 0.2 else 0.9
        groups: Dict[Tuple[str, str], Dict] = {}
        for e in self._edges_in(box):
            a = net.attrs[net.eat[e]]
            netc = a[0]
            cls = 'oos' if netc in ('X', 'F') else 'main' if netc == 'M' else 'other' if netc == 'O' else 'yard'
            if (cls == 'yard' and not yards) or (cls == 'other' and mpp > 1.2) or (cls == 'oos' and mpp > 0.6):
                continue
            owners = tuple(sorted(a[3] if len(a) > 3 and a[3] else a[2])) or ('?',)
            if mode == 'speed':
                sp = self.speeds()
                band = -1
                if sp and sp[1][e]:
                    v = sp[0][e]
                    band = next(i for i, (top, _) in enumerate(SPEED_BANDS) if v <= top)
                key = ('speed', str(band))
            elif mode == 'flag':
                code, style = self.flag_style(e)
                key = ('flag', code if style != 'none' else '', style)
            elif mode == 'rights':
                if mark in owners:
                    key = ('own', mark)
                elif mark in a[2]:
                    key = ('rights', '/'.join(owners))
                else:
                    key = ('other', '')
            else:
                key = ('own', '/'.join(owners))
            d = path_d(net.geom(e), tol=tol)
            if not d:
                continue
            g = groups.setdefault(key, {'main': [], 'other': [], 'yard': [], 'oos': [], 'mi': 0.0})
            g[cls].append(d)
            if cls in ('main', 'other'):
                g['mi'] += net.emi[e]

        def nm(key):
            return ' / '.join(names.get(m, m) for m in key.split('/')) if key and key != '?' else 'owner not known'
        total = sum(g['mi'] for g in groups.values())
        if mode == 'speed':
            colour = {k: (SPEED_COLOURS[int(k[1])] if k[1] != '-1' else SPEED_UNKNOWN) for k in groups}
            order = sorted(groups, key=lambda k: int(k[1]))            # slow first, the fast lines on top
            legend = [(colour[('speed', str(i))], f'{lab} · {groups[("speed", str(i))]["mi"]:,.0f} mi')
                      for i, (_, lab) in enumerate(SPEED_BANDS) if ('speed', str(i)) in groups
                      and groups[('speed', str(i))]['mi'] >= 0.5]
            if ('speed', '-1') in groups and groups[('speed', '-1')]['mi'] >= 0.5:
                legend.append((SPEED_UNKNOWN, f'speed not known · {groups[("speed", "-1")]["mi"]:,.0f} mi'))
        elif mode == 'flag':
            cmap = self.flag_palette()
            colour = {k: (cmap.get(k[1], '#555555') if k[2] != 'none' else FLAG_UNKNOWN) for k in groups}
            order = sorted(groups, key=lambda k: (k[2] != 'none', groups[k]['mi']))     # grey underneath
            by_code: Dict[str, float] = {}
            for k, g in groups.items():
                if k[2] != 'none':
                    by_code[k[1]] = by_code.get(k[1], 0.0) + g['mi']
            legend = [(cmap.get(c, '#555555'), f'{FLAG_NAMES.get(c, c)} · {m:,.0f} mi')
                      for c, m in sorted(by_code.items(), key=lambda kv: -kv[1]) if m >= 0.5]
            unk = sum(g['mi'] for k, g in groups.items() if k[2] == 'none')
            if unk >= 0.5:
                legend.append((FLAG_UNKNOWN, f'guess or not known · {unk:,.0f} mi'))
        elif mode == 'rights':
            hosts = sorted((k[1] for k in groups if k[0] == 'rights'), key=lambda k: -groups[('rights', k)]['mi'])
            cmap = rail_colours([mark] + [h for h in hosts if h != mark])
            colour = {k: (NETWORK_OTHER if k[0] == 'other' else cmap.get(mark if k[0] == 'own' else k[1], OWNER_OTHER))
                      for k in groups}
            order = sorted(groups, key=lambda k: ({'other': 0, 'rights': 1, 'own': 2}[k[0]], groups[k]['mi']))
            legend = []
            if ('own', mark) in groups:
                legend.append((colour[('own', mark)], f'{nm(mark)} owns · {groups[("own", mark)]["mi"]:,.0f} mi'))
            for h in hosts:
                if groups[('rights', h)]['mi'] >= 0.5:
                    legend.append((colour[('rights', h)], f'rights on {nm(h)} · {groups[("rights", h)]["mi"]:,.0f} mi'))
            if ('other', '') in groups:
                legend.append((NETWORK_OTHER, f'other track · {groups[("other", "")]["mi"]:,.0f} mi'))
        else:
            keys = sorted((k[1] for k in groups), key=lambda k: -groups[('own', k)]['mi'])
            cmap = rail_colours(keys)
            colour = {k: cmap.get(k[1], OWNER_OTHER) for k in groups}
            order = sorted(groups, key=lambda k: (k[1] == 'AMTK', groups[k]['mi']))     # Amtrak on top
            legend = [(colour[('own', k)], f'{nm(k)} · {groups[("own", k)]["mi"]:,.0f} mi') for k in keys
                      if groups[('own', k)]['mi'] >= 0.5]
        out = []
        widths = {'main': 2.4, 'other': 1.6, 'yard': 0.8, 'oos': 1.1}
        faded = {'main': 1.1, 'other': 0.8, 'yard': 0.5, 'oos': 0.7}
        for k in order:
            g = groups[k]
            col = colour[k]
            if mode == 'speed':
                label = (SPEED_BANDS[int(k[1])][1] + ' (FRA crossing data)') if k[1] != '-1' else 'speed not known'
            elif mode == 'flag':
                label = (f'{FLAG_NAMES.get(k[1], k[1])} c. 1950 ({k[2]})' if k[2] != 'none'
                         else 'fallen flag a guess or not known')
            elif mode == 'rights' and k[0] == 'own':
                label = f'{nm(mark)} owns this track'
            elif mode == 'rights' and k[0] == 'rights':
                label = f'{nm(k[1])} track; {nm(mark)} has rights'
            elif mode == 'rights':
                label = f'other track (no {names.get(mark, mark)} rights)'
            else:
                label = f'{nm(k[1])} track'
            parts = []
            for cls in ('yard', 'oos', 'other', 'main'):
                if not g[cls]:
                    continue
                w = (faded if mode == 'rights' and k[0] == 'other' else widths)[cls]
                dash = ' stroke-dasharray="5 4"' if cls == 'oos' else ''
                if mode == 'flag' and k[2] == 'likely' and cls != 'oos':
                    dash = f' stroke-dasharray="{7 if cls == "main" else 5} {4 if cls == "main" else 3}"'
                parts.append(f'<path d="{"".join(g[cls])}" stroke-width="{w}"{dash}/>')
            out.append(f'<g stroke="{col}"><title>{label} · {g["mi"]:,.0f} mi of line in view</title>'
                       + ''.join(parts) + '</g>')
        svg = ('<g fill="none" stroke-linecap="round" stroke-linejoin="round" opacity="0.95">'
               + ''.join(out) + '</g>')
        return svg, legend, total

    def _edges_in(self, box) -> List[int]:
        """Rail-network edges whose bounding box meets the lon/lat box."""
        net = self.load_net()
        if getattr(net, 'ebox', None) is None:
            eb = array('i')
            for e in range(len(net.eu)):
                xs = net.gxy[2 * net.goff[e]:2 * net.goff[e + 1]:2]
                ys = net.gxy[2 * net.goff[e] + 1:2 * net.goff[e + 1]:2]
                eb.extend((min(xs), min(ys), max(xs), max(ys)))
            net.ebox = eb
        q = net.q
        bx0, by0, bx1, by1 = (int(box[0][0] * q), int(box[0][1] * q), int(box[1][0] * q), int(box[1][1] * q))
        eb = net.ebox
        return [e for e in range(len(net.eu))
                if not (eb[4 * e + 2] < bx0 or eb[4 * e] > bx1 or eb[4 * e + 3] < by0 or eb[4 * e + 1] > by1)]

    def _track_in_view(self, box, path_d) -> Tuple[str, str]:
        """Path data for every rail-network track in the lon/lat box: (main and other lines, yard/industry track)."""
        net = self.load_net()
        main, minor = [], []
        for e in self._edges_in(box):
            netc = net.attrs[net.eat[e]][0]
            (main if netc in ('M', 'O') else minor).append(path_d(net.geom(e), tol=0.6))
        return ''.join(main), ''.join(minor)

    def month_rows(self, month: Optional[str]) -> List[Dict]:
        """Table rows for the Maps tab."""
        rows = []
        for l in self.legs_for(month):
            r = self.route(l, lookup=False)
            st, text = self.mileage_note(l, r)
            if r and r.get('steer_errors'):
                st, text = 'steer', '; '.join(filter(None, [text, 'steering problem: ' + '; '.join(r['steer_errors'])]))
            c = category(self.log, l)
            rows.append({'leg': l.leg_id, 'no': self.log.no(l), 'date': l.date, 'service': l.service, 'kind': CAT_LABEL[c],
                         'colour': CAT_COLOUR[c], 'route': f'{l.o.name} → {l.d.name}',
                         'logged': lk.fmt_miles(l.miles),
                         'mapped': (f'{r["miles"]:,.0f}' if r else '') + (' ◆' if getattr(l, 'map_via', '').strip() else ''),
                         'status': st, 'note': text, 'steered': bool(getattr(l, 'map_via', '').strip())})
        return rows

    def place_rows(self, month: Optional[str]) -> List[Dict]:
        seen = []
        steer = set()
        for l in self.legs_for(month):
            for n in self.points_of(l):
                if n not in seen:
                    seen.append(n)
            for it in parse_steer(getattr(l, 'map_via', '')):
                t = it['text']
                if it['kind'] in ('point', 'start', 'end') or (it['kind'] == 'avoid' and (it['radius'] or not self.railroad(t))):
                    if re.fullmatch(r'\s*-?\d+(\.\d+)?\s*[, ]\s*-?\d+(\.\d+)?\s*|[A-Z]{3}', t):
                        continue
                    if t not in seen:
                        seen.append(t)
                        steer.add(t)
        timing = set()
        for l in self.legs_for(month):
            for tp in l.timing_points:
                t = tp.name
                if t and t not in seen and not re.fullmatch(r'\s*-?\d+(\.\d+)?\s*[, ]\s*-?\d+(\.\d+)?\s*|[A-Z]{3}', t):
                    seen.append(t)
                    timing.add(t)
        out = []
        for n in seen:
            c = self.place(n, lookup=False)
            out.append({'name': n, 'lon': c[0] if c else None, 'lat': c[1] if c else None,
                        'source': (c[2] if c else self.failed.get(n, 'not looked up yet'))
                        + (' · map-only waypoint' if n in steer else '') + (' · timing point' if n in timing else '')})
        return out


# ---------------------------------------------------------------- name lists for steering
def write_name_lists(data_dir: str) -> Tuple[int, int]:
    """Write line_names.csv and yard_names.csv into map_data: every line/subdivision name and every named
    yard in the rail network, for use with 'line:' and yard waypoints. Towns and states are approximate
    (nearest Amtrak station or named yard). Rerun after rebuilding rail_network.pkl.gz."""
    import csv
    net = RailNet(os.path.join(data_dir, 'rail_network.pkl.gz'))
    if not lk._STATIONS:              # run on its own: read stations.csv from the log folder
        lk._STATIONS.extend(lk._read_csv(os.path.join(data_dir, '..', 'stations.csv'), lk.STATION_COLUMNS))

    def nice(n):
        return re.sub(r'\(([^)]*)\)', lambda m: '(' + m.group(1).upper() + ')', n.title())

    towns = [(float(r['lon']), float(r['lat']), f'{r["city"]}, {r["state"]}', r['state'])
             for r in lk._STATIONS if r.get('lat') and r.get('lon')]
    refs = towns + [(v[0], v[1], None, k.split('|')[1]) for k, v in net.yards.items()]

    def index(pts):
        g: Dict[Tuple[int, int], list] = {}
        for p in pts:
            g.setdefault((int(p[0] // 1), int(p[1] // 1)), []).append(p)
        return g

    def nearest(g, lon, lat):
        cx, cy = int(lon // 1), int(lat // 1)
        best = None
        for r in range(0, 25):
            for i in range(cx - r, cx + r + 1):
                for j in range(cy - r, cy + r + 1):
                    if max(abs(i - cx), abs(j - cy)) != r:
                        continue
                    for p in g.get((i, j), ()):
                        d = _hav(lon, lat, p[0], p[1])
                        if best is None or d < best[0]:
                            best = (d, p)
            if best is not None and best[0] < (r - 1) * 50:
                break
        return best

    g_town, g_ref = index(towns), index(refs)
    groups: Dict[Tuple[str, str], Dict] = {}
    for e in range(len(net.eu)):
        a = net.attrs[net.eat[e]]
        if len(a) < 5 or not a[4]:
            continue
        owners = '/'.join(sorted(a[3] if len(a) > 3 and a[3] else a[2]))
        gr = groups.setdefault((a[4], owners), {'mi': 0.0, 'rights': set(), 'pts': [], 'states': {}})
        gr['mi'] += net.emi[e]
        gr['rights'].update(a[2])
        geo = net.geom(e)
        mid = geo[len(geo) // 2]
        gr['pts'].extend((geo[0], geo[-1]))
        hit = nearest(g_ref, *mid)
        if hit:
            st = hit[1][3]
            gr['states'][st] = gr['states'].get(st, 0.0) + net.emi[e]
    rows = []
    for (name, owners), gr in groups.items():
        pts = gr['pts']
        lat0 = sum(p[1] for p in pts) / len(pts)
        span_x = (max(p[0] for p in pts) - min(p[0] for p in pts)) * math.cos(math.radians(lat0))
        span_y = max(p[1] for p in pts) - min(p[1] for p in pts)
        key = (lambda p: p[0]) if span_x >= span_y else (lambda p: -p[1])
        ends = [min(pts, key=key), max(pts, key=key)]
        near = []
        for x, y in ends:
            t = nearest(g_town, x, y)
            near.append(f'{t[1][2]} ({t[0]:.0f} mi)' if t else '')
        if near[0].split(' (')[0] == near[1].split(' (')[0]:
            near = [near[0]]
        tot = sum(gr['states'].values()) or 1.0
        states = [s_ for s_, m in sorted(gr['states'].items(), key=lambda t: -t[1]) if m / tot >= 0.03]
        rows.append({'line': nice(name), 'railroads': owners,
                     'also_used_by': '/'.join(sorted(gr['rights'] - set(owners.split('/')))),
                     'track_miles': f'{gr["mi"]:.0f}', 'states_approx': ' '.join(states),
                     'runs_near': ' to '.join(near)})
    rows.sort(key=lambda r: (r['line'], -float(r['track_miles'])))
    with open(os.path.join(data_dir, 'line_names.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    yrows = []
    for k, v in net.yards.items():
        name, st = k.split('|')
        base = name[:-5] if name.endswith(' YARD') else name
        typed = f'{nice(base)} Yard, {st}'
        m = re.match(r'\s*(.+?)\s+yard\b', typed, re.I)        # what LogMap.yard() would find for it
        key = m.group(1).upper() if m else ''
        found = next((c for c in (f'{key}|{st}', f'{key} YARD|{st}') if c in net.yards), None)
        type_it = typed if found == k else f'{v[1]:.5f}, {v[0]:.5f}'
        t = nearest(g_town, v[0], v[1])
        yrows.append({'yard': nice(name), 'state': st, 'type_this': type_it, 'railroad': v[3],
                      'track_pieces': v[2], 'near': f'{t[1][2]} ({t[0]:.0f} mi)' if t else '',
                      'lat': f'{v[1]:.5f}', 'lon': f'{v[0]:.5f}'})
    yrows.sort(key=lambda r: (r['state'], r['yard']))
    with open(os.path.join(data_dir, 'yard_names.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(yrows[0]))
        w.writeheader()
        w.writerows(yrows)
    return len(rows), len(yrows)


def view_at(proj: Dict, x: float, y: float) -> Tuple[float, float]:
    """The lon/lat under pixel (x, y) of a map drawn with these projection settings (LogMap.last_view)."""
    n = proj['n']
    X = (x - proj['ox']) / proj['s']
    dy = proj['rho0'] - (proj['oy'] - y) / proj['s']
    rho, th = math.hypot(X, dy), math.atan2(X, dy)
    if n < 0:
        rho, th = -rho, math.atan2(-X, -dy)
    sl = (proj['C'] - (rho * n) ** 2) / (2 * n)
    return math.degrees(proj['lon0'] + th / n), math.degrees(math.asin(max(-1.0, min(1.0, sl))))


# ---------------------------------------------------------------- line speeds
# From the FRA Highway-Rail Crossing Inventory (Form 71, public domain): every open crossing's maximum timetable speed,
# placed on the nearest track of the railroad that reported it and carried along the line to the next crossing.
CROSSINGS_URL = 'https://data.transportation.gov/resource/m2f8-22s6.json'
FRA_MARKS = {'ATK': 'AMTK', 'CSX': 'CSXT', 'GTW': 'CN', 'IC': 'CN', 'WC': 'CN', 'DMIR': 'CN', 'BLE': 'CN',
             'CPRS': 'CPKC', 'SOO': 'CPKC', 'KCS': 'CPKC', 'DME': 'CPKC', 'CP': 'CPKC', 'NJTR': 'NJT', 'MNCW': 'MNCW',
             'CRSH': 'CSAO'}
SPEED_DEFAULTS = {'M': 40, 'O': 25, 'Y': 10, 'I': 10, 'S': 10, 'X': 10, 'F': 10}    # where no crossing says (never shown)
SPEED_DEFAULT_AMTRAK = 79                                                 # main lines with Amtrak service
SPEED_AMTRAK_OWNED = 90       # Amtrak's own main lines (NEC, Keystone…): few road crossings, and those are yard leads
SPEED_SLOW_REACH = 3.0        # a slow reading (under 40 mph) is a local slow zone: carried only this far
SPEED_SRC = {0: 'default', 1: 'crossing', 2: 'carried', 3: 'future'}


def download_crossings(path: str, log=print) -> int:
    """Open crossings (with a position) from the FRA inventory -> a compact CSV (gzipped when path ends in .gz).
    About 240,000 rows."""
    import csv
    sel = ('crossingid,railroadcode,railroadsubdivision,crossingposition,maximumtimetablespeed,latitude,longitude')
    off, n = 0, 0
    opener = gzip.open if path.endswith('.gz') else open
    with opener(path + '.tmp', 'wt', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['id', 'rr', 'subdiv', 'pos', 'maxtt', 'lat', 'lon'])
        while True:
            q = urllib.parse.urlencode({'$select': sel, '$where': "crossingclosed='No' AND latitude IS NOT NULL",
                                        '$order': 'crossingid', '$limit': 50000, '$offset': off})
            req = urllib.request.Request(CROSSINGS_URL + '?' + q, headers={'User-Agent': 'LogStudio/1.0'})
            with urllib.request.urlopen(req, timeout=300) as r:
                rows = json.load(r)
            for x in rows:
                w.writerow([x.get(k, '') for k in ('crossingid', 'railroadcode', 'railroadsubdivision',
                                                    'crossingposition', 'maximumtimetablespeed', 'latitude',
                                                    'longitude')])
            n += len(rows)
            off += 50000
            log(f'crossings: {n:,}')
            if len(rows) < 50000:
                break
    os.replace(path + '.tmp', path)
    return n


def build_track_speeds(data_dir: str, crossings_csv: str, log=print) -> Dict:
    """map_data/track_speeds.pkl.gz: a speed (mph) and where it came from for every edge of rail_network.pkl.gz."""
    import csv
    net = RailNet(os.path.join(data_dir, 'rail_network.pkl.gz'))
    E = len(net.eu)
    cell = 0.05
    grid: Dict[Tuple[int, int], List[int]] = {}
    for e in range(E):
        if net.attrs[net.eat[e]][0] in ('X', 'F'):
            continue
        g = net.geom(e)
        xs, ys = [p[0] for p in g], [p[1] for p in g]
        for i in range(int(min(xs) // cell), int(max(xs) // cell) + 1):
            for j in range(int(min(ys) // cell), int(max(ys) // cell) + 1):
                grid.setdefault((i, j), []).append(e)
    found: Dict[int, List[float]] = {}
    used = 0
    opener = gzip.open if crossings_csv.endswith('.gz') else open
    with opener(crossings_csv, 'rt', encoding='utf-8') as f:
        for k, r in enumerate(csv.DictReader(f)):
            try:
                mph = float(r['maxtt'] or 0)
                lat, lon = float(r['lat']), float(r['lon'])
            except ValueError:
                continue
            if not (5 <= mph <= 160) or not lat or not lon:
                continue
            mark = FRA_MARKS.get(r['rr'], r['rr'])
            cx, cy = int(lon // cell), int(lat // cell)
            cands = set()
            for i in (cx - 1, cx, cx + 1):
                for j in (cy - 1, cy, cy + 1):
                    cands.update(grid.get((i, j), ()))
            kx = math.cos(math.radians(lat))
            best = {'own': None, 'rights': None, 'any': None}    # a crossing belongs to its reporter's track
            for e in cands:
                a = net.attrs[net.eat[e]]
                owners = a[3] if len(a) > 3 and a[3] else a[2]
                kind = 'own' if mark in owners else 'rights' if mark in a[2] else 'any'
                g = net.geom(e)
                for i in range(len(g) - 1):
                    (ax, ay), (bx, by) = g[i], g[i + 1]
                    ux, uy, vx, vy = (bx - ax) * kx, by - ay, (lon - ax) * kx, lat - ay
                    ll = ux * ux + uy * uy
                    t = 0.0 if ll == 0 else max(0.0, min(1.0, (ux * vx + uy * vy) / ll))
                    d = _hav(lon, lat, ax + (bx - ax) * t, ay + (by - ay) * t)
                    if a[0] in ('Y', 'I', 'S'):
                        d += 0.03                    # crossings are mostly on lines, not yard tracks
                    if best[kind] is None or d < best[kind][0]:
                        best[kind] = (d, e)
            pick = None
            for kind, lim in (('own', 0.12), ('rights', 0.12)):
                if best[kind] is not None and best[kind][0] <= lim:
                    pick = best[kind]
                    break
            if pick is None and mark not in net.marks and best['any'] is not None and best['any'][0] <= 0.06:
                pick = best['any']                   # a railroad the network doesn't know: only if right on it
            if pick is not None:
                found.setdefault(pick[1], []).append(mph)
                used += 1
            if k % 50000 == 0:
                log(f'placed {used:,} of {k:,} crossings')
    mph_a = array('B', [0]) * E
    src_a = array('B', [0]) * E

    def amtk_main(e):
        a = net.attrs[net.eat[e]]
        return a[0] == 'M' and 'AMTK' in (a[3] if len(a) > 3 and a[3] else a[2])
    for e, v in found.items():
        if amtk_main(e):
            v = [x for x in v if x >= 60]            # its slow readings are yard and station crossings
            if not v:
                continue
        v.sort()
        mph_a[e] = int(round(v[len(v) // 2]))
        src_a[e] = 1
    for e in range(E):
        if not src_a[e] and amtk_main(e):
            mph_a[e] = SPEED_AMTRAK_OWNED
            src_a[e] = 1                             # fixed: nothing is carried onto it
    # carry along the same line (same attributes, then same line name and kind) to the nearest crossing's speed
    for same, reach in ((lambda e, f: net.eat[e] == net.eat[f], 30.0),
                        (lambda e, f: (net.attrs[net.eat[e]][4] and net.attrs[net.eat[e]][4] == net.attrs[net.eat[f]][4]
                                       and net.attrs[net.eat[e]][0] == net.attrs[net.eat[f]][0]), 15.0)):
        dist = {e: 0.0 for e in range(E) if src_a[e]}
        heap = [(0.0, e) for e in dist]
        heapq.heapify(heap)
        while heap:
            d, e = heapq.heappop(heap)
            if d > dist.get(e, 1e9):
                continue
            for n in (net.eu[e], net.ev[e]):
                for f in net.adj[n]:
                    if src_a[f] == 1 or not same(e, f):
                        continue
                    nd = d + net.emi[f]
                    lim = reach if mph_a[e] >= 40 else min(reach, SPEED_SLOW_REACH)
                    if nd <= lim and nd < dist.get(f, 1e9):
                        dist[f] = nd
                        mph_a[f] = mph_a[e]
                        src_a[f] = 2
                        heapq.heappush(heap, (nd, f))
    for e in range(E):
        if not mph_a[e]:
            a = net.attrs[net.eat[e]]
            mph_a[e] = SPEED_DEFAULT_AMTRAK if (a[0] == 'M' and a[1] in AMTRAK_SERVICE) else SPEED_DEFAULTS.get(a[0], 25)
    out = {'edges': E, 'mph': mph_a.tobytes(), 'src': src_a.tobytes(), 'crossings': used,
           'built': time.strftime('%Y-%m-%d'), 'source': 'FRA Highway-Rail Crossing Inventory (Form 71)'}
    with gzip.open(os.path.join(data_dir, 'track_speeds.pkl.gz'), 'wb', compresslevel=6) as f:
        pickle.dump(out, f)
    miles = [0.0, 0.0, 0.0]
    for e in range(E):
        if net.attrs[net.eat[e]][0] in ('M', 'O'):
            miles[src_a[e]] += net.emi[e]
    log(f'line miles: from a crossing {miles[1]:,.0f}, carried {miles[2]:,.0f}, default {miles[0]:,.0f}')
    return {'crossings': used, 'miles': miles}


# ---------------------------------------------------------------- commuter stations
# Official timetable (GTFS) feeds. SEPTA ships its rail feed inside a bigger zip. Light rail (route_type 0) is left out.
COMMUTER_FEEDS = [
    ('SEPTA', 'https://www3.septa.org/developer/gtfs_public.zip', 'google_rail.zip'),
    ('NJT', 'https://www.njtransit.com/rail_data.zip', None),
    ('LIRR', 'https://rrgtfsfeeds.s3.amazonaws.com/gtfslirr.zip', None),
    ('MNR', 'https://rrgtfsfeeds.s3.amazonaws.com/gtfsmnr.zip', None),
    ('VRE', 'https://gtfs.vre.org/containercdngtfsupload/google_transit.zip', None),
    ('MARC', 'https://feeds.mta.maryland.gov/gtfs/marc', None),
]
AGENCY_NAMES = {'SEPTA': 'SEPTA', 'NJT': 'NJ Transit', 'LIRR': 'LIRR', 'MNR': 'Metro-North', 'VRE': 'VRE',
                'MARC': 'MARC'}
COMMUTER_COLUMNS = ['id', 'agency', 'name', 'city', 'state', 'lat', 'lon', 'lines', 'amtrak', 'type_this', 'log_names']
_NAME_FIXES = {
    'NJT': {'30TH ST. PHL.': 'Philadelphia 30th Street', 'CONVENT': 'Convent Station', 'EDISON STATION': 'Edison',
            'EGG HARBOR': 'Egg Harbor City', 'GLEN ROCK BORO HALL': 'Glen Rock–Boro Hall',
            'GLEN ROCK MAIN LINE': 'Glen Rock–Main Line', 'HOHOKUS': 'Ho-Ho-Kus', 'JERSEY AVE.': 'Jersey Avenue',
            'MIDDLETOWN NJ': 'Middletown', 'MIDDLETOWN NY': 'Middletown', 'MSU': 'Montclair State University',
            'NEWARK AIRPORT RAILROAD STATION': 'Newark Liberty International Airport',
            'NEWARK BROAD ST': 'Newark Broad Street', 'PRINCETON JCT.': 'Princeton Junction',
            'RAMSEY': 'Ramsey Main Street', 'RAMSEY ROUTE 17 STATION': 'Ramsey Route 17',
            'SECAUCUS LOWER LEVEL': 'Secaucus Junction', 'SECAUCUS UPPER LEVEL': 'Secaucus Junction',
            'TRENTON TRANSIT CENTER': 'Trenton', 'WAYNE/ROUTE 23 TRANSIT CENTER [RR]': 'Wayne/Route 23',
            'PENNSAUKEN TRANSIT CENTER': 'Pennsauken', 'MOUNT ARLINGTON': 'Mount Arlington'},
    'MARC': {'BRUNSWICK MD': 'Brunswick', 'HARPERS FERRY W VA': 'Harpers Ferry', 'DUFFIELDS W VA': 'Duffields',
             'MARTINSBURG W VA': 'Martinsburg', 'BWI RAIL STATION': 'BWI Airport', 'ST DENIS': 'St. Denis',
             'MARTIN AIRPORT': 'Martin State Airport', 'POINT OF ROCKS': 'Point of Rocks', 'PENN STATION': 'Baltimore Penn Station',
             'CAMDEN STATION': 'Baltimore Camden Station', 'UNION STATION': 'Washington Union Station'},
    'VRE': {'L Enfant': "L'Enfant", 'Franconia / Springfield': 'Franconia–Springfield',
            'Union Station': 'Washington Union Station'},
    'SEPTA': {'Gray 30th St Station': 'Gray 30th Street Station', 'Newark DE': 'Newark'},
    'LIRR': {'Penn Station': 'New York Penn Station'},
}
_AMTRAK_LINKS = {('NJT', 'Newark Liberty International Airport'): 'EWR'}   # same station, points far apart
_LINE_FIXES = {'PENN - WASHINGTON': 'Penn Line', 'CAMDEN - WASHINGTON': 'Camden Line',
               'BRUNSWICK - WASHINGTON': 'Brunswick Line'}


def _commuter_name(agency: str, raw: str) -> str:
    raw = raw.strip()
    fix = _NAME_FIXES.get(agency, {})
    if agency == 'MARC':
        raw = re.sub(r'\s+MARC\b.*$', '', raw).strip()
    if raw in fix:
        return fix[raw]
    name = raw
    if agency in ('NJT', 'MARC') and raw.isupper():
        name = ' '.join(w if w in ('BWI', 'NJ', 'NY') else w.capitalize() for w in raw.split())
        name = re.sub(r'(?<=[-/])([a-z])', lambda m: m.group(1).upper(), name)
    if agency in ('SEPTA', 'MNR'):
        for a, b in ((r' St$', ' Street'), (r' St ', ' Street '), (r' Av$', ' Avenue'), (r' Ln$', ' Lane'),
                     (r' Rd$', ' Road')):
            name = re.sub(a, b, name)
    return name


def _gtfs_stations(agency: str, data: bytes, inner: Optional[str]) -> List[Dict]:
    """A feed's zip -> its rail stations: [{'name', 'lat', 'lon', 'lines': set}], same-named stops within a mile
    merged (MARC lists each direction; NJ Transit both Secaucus levels)."""
    import csv
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(data))
    if inner:
        z = zipfile.ZipFile(io.BytesIO(z.read(inner)))

    def rows(n):
        if n not in z.namelist():
            return []
        return list(csv.DictReader(io.TextIOWrapper(z.open(n), encoding='utf-8-sig')))
    routes = {r['route_id']: r for r in rows('routes.txt')}
    trips = {t['trip_id']: t['route_id'] for t in rows('trips.txt')}
    served: Dict[str, set] = {}
    for st in rows('stop_times.txt'):
        served.setdefault(st['stop_id'], set()).add(trips.get(st['trip_id']))
    stops = {s['stop_id']: s for s in rows('stops.txt')}
    out: List[Dict] = []
    for sid, rids in served.items():
        rail = [r for r in rids if r in routes and routes[r].get('route_type', '2') in ('2', '')]
        if not rail or sid not in stops:
            continue
        s = stops[sid]
        if s.get('parent_station') and s['parent_station'] in stops:
            s = stops[s['parent_station']]
        name = _commuter_name(agency, s['stop_name'])
        lat, lon = float(s['stop_lat']), float(s['stop_lon'])
        lines = set()
        for r in rail:
            ln = (routes[r].get('route_long_name') or routes[r].get('route_short_name') or '').strip()
            ln = _LINE_FIXES.get(ln, ln)
            if agency == 'MNR' and ln and not ln.endswith('Line'):
                ln += ' Line'
            if ln:
                lines.add(ln)
        for o in out:
            if o['name'] == name and _hav(o['lon'], o['lat'], lon, lat) < 1.0:
                o['pts'].append((lat, lon))
                o['lines'] |= lines
                break
        else:
            out.append({'name': name, 'lat': lat, 'lon': lon, 'lines': lines, 'pts': [(lat, lon)]})
    for o in out:
        o['lat'] = sum(p[0] for p in o['pts']) / len(o['pts'])
        o['lon'] = sum(p[1] for p in o['pts']) / len(o['pts'])
    return out


def _town_of(lat: float, lon: float) -> Tuple[str, str]:
    """(town, state) from OpenStreetMap's reverse lookup. The caller keeps to one request a second."""
    url = ('https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=14&addressdetails=1&'
           + urllib.parse.urlencode({'lat': f'{lat:.6f}', 'lon': f'{lon:.6f}'}))
    req = urllib.request.Request(url, headers={'User-Agent': 'LogStudio/1.0 (personal rail trip log)'})
    with urllib.request.urlopen(req, timeout=30) as r:
        a = json.load(r).get('address', {})
    town = a.get('village') or a.get('town') or a.get('city') or a.get('hamlet') or a.get('municipality') or ''
    st = (a.get('ISO3166-2-lvl4') or '').split('-')[-1]
    return _tidy_town(town), st


def _tidy_town(town: str) -> str:
    """'Village of Babylon' -> 'Babylon', 'Woodbridge Township' -> 'Woodbridge'."""
    town = re.sub(r'^(?:Village|Town|City|Borough|Township)(?:/(?:Village|Town|City|Borough))? of\s+', '',
                  town.strip())
    return re.sub(r'\s+Township$', '', town)


def build_commuter_stations(data_dir: str, feeds: Optional[Dict[str, bytes]] = None, log=print) -> int:
    """Rewrite map_data/commuter_stations.csv from the agencies' official feeds (downloaded unless given). Towns and
    states come from OpenStreetMap, looked up only for stations that are new or moved; your log_names are kept."""
    import csv
    path = os.path.join(data_dir, 'commuter_stations.csv')
    old: Dict[str, Dict] = {}
    if os.path.exists(path):
        old = {r['id']: r for r in lk._read_csv(path, COMMUTER_COLUMNS)}
    if not lk._STATIONS:
        lk._STATIONS.extend(lk._read_csv(os.path.join(data_dir, '..', 'stations.csv'), lk.STATION_COLUMNS))
    amtrak = [r for r in lk._STATIONS if r.get('lat') and r.get('lon')]
    rows: List[Dict] = []
    last = 0.0
    for agency, url, inner in COMMUTER_FEEDS:
        data = (feeds or {}).get(agency)
        if data is None:
            log(f'downloading {agency}…')
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (LogStudio/1.0)'})
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
        found = _gtfs_stations(agency, data, inner)
        log(f'{agency}: {len(found)} stations')
        for f in found:
            sid = f'{agency}:' + re.sub(r'[^a-z0-9]+', '-', f['name'].lower()).strip('-')
            prev = old.get(sid)
            if prev and prev.get('state') and _hav(float(prev['lon']), float(prev['lat']), f['lon'], f['lat']) < 0.2:
                town, st = prev['city'], prev['state']
            else:
                time.sleep(max(0.0, 1.1 - (time.time() - last)))
                last = time.time()
                try:
                    town, st = _town_of(f['lat'], f['lon'])
                except Exception as e:  # keep going; the town can be filled in later
                    log(f'  no town for {f["name"]}: {e}')
                    town, st = '', ''
            near = min(amtrak, key=lambda r: _hav(float(r['lon']), float(r['lat']), f['lon'], f['lat']), default=None)
            code = _AMTRAK_LINKS.get((agency, f['name']), '')
            if not code and near and _hav(float(near['lon']), float(near['lat']), f['lon'], f['lat']) <= 0.3:
                code = near['code']
            if any(r['id'] == sid for r in rows):          # two stations of one name in one feed (Middletown)
                sid += '-' + st.lower()
            rows.append({'id': sid, 'agency': agency, 'name': f['name'], 'city': town, 'state': st,
                         'lat': f'{f["lat"]:.6f}', 'lon': f'{f["lon"]:.6f}', 'lines': ' / '.join(sorted(f['lines'])),
                         'amtrak': code, 'type_this': '', 'log_names': (prev or {}).get('log_names', '')})
    for r in rows:
        r['city'] = _tidy_town(r['city'])
        if not r['state']:                   # no answer from OpenStreetMap: the nearest station's state
            near = min((x for x in rows if x['state']), default=None,
                       key=lambda x: _hav(float(x['lon']), float(x['lat']), float(r['lon']), float(r['lat'])))
            r['state'] = near['state'] if near else ''
        r['city'] = r['city'] or r['name']
    rows.sort(key=lambda r: (r['state'], r['name'], r['agency']))
    probe = CommuterIndex(rows)
    for r in rows:
        r['type_this'] = probe.what_to_type(r)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=COMMUTER_COLUMNS, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def _ctokens(s: str) -> List[str]:
    """Words of a station name for matching; a name made only of words matching skips ('Union') keeps them."""
    return lk._tokens(s) or re.findall(r'[a-z0-9]+', s.lower())


_AGENCY_WORDS = {'septa': 'SEPTA', 'njt': 'NJT', 'nj transit': 'NJT', 'njtransit': 'NJT', 'lirr': 'LIRR',
                 'mnr': 'MNR', 'metro-north': 'MNR', 'metro north': 'MNR', 'mnrr': 'MNR', 'vre': 'VRE', 'marc': 'MARC'}
_AGENCY_RE = '|'.join(sorted((re.escape(k) for k in _AGENCY_WORDS), key=len, reverse=True))


class CommuterIndex:
    """Finds commuter stations by what you'd write: 'Bryn Mawr, PA', 'Secaucus Junction', 'Broadway (LIRR)',
    'NJT Broadway, Fair Lawn, NJ', or a name you listed under log_names."""
    def __init__(self, rows: List[Dict]):
        self.rows = rows
        for r in rows:
            r['_tok'] = _ctokens(r['name'])
            r['_town'] = _ctokens(r['city'] or '')
        self.alias = {}
        for r in rows:
            for n in (r.get('log_names') or '').split('|'):
                if n.strip():
                    self.alias[n.strip()] = r
        self.cache: Dict[str, Optional[Dict]] = {}

    def match(self, name: str) -> Optional[Dict]:
        if name in self.cache:
            return self.cache[name]
        r = self._match(name)
        self.cache[name] = r
        return r

    def _match(self, name: str) -> Optional[Dict]:
        text = (name or '').strip()
        if not text:
            return None
        if text in self.alias:
            return self.alias[text]
        agency = None
        m = re.match(rf'(?i)^({_AGENCY_RE})\s*[:\-]?\s+(.+)$', text)
        if m:
            agency, text = _AGENCY_WORDS[m.group(1).lower()], m.group(2)
        m = re.search(rf'(?i)\s*\(({_AGENCY_RE})\)', text)
        if m:
            agency, text = _AGENCY_WORDS[m.group(1).lower()], (text[:m.start()] + text[m.end():]).strip()
        if agency is None and re.search(r'(?i)\byard\b', text):
            return None                      # a yard is NARN's, unless you name the railroad
        parts = [p.strip() for p in text.split(',') if p.strip()]
        state = None
        if len(parts) >= 2 and re.fullmatch(r'[A-Z]{2}|D\.C\.', parts[-1]):
            state = parts[-1].replace('D.C.', 'DC')
            parts = parts[:-1]
        if not parts:
            return None
        first = _ctokens(parts[0])
        town = _ctokens(parts[1]) if len(parts) > 1 else None
        if not first:
            return None
        cands = [r for r in self.rows if (agency is None or r['agency'] == agency)
                 and (state is None or r['state'] == state)]
        hit = [r for r in cands if r['_tok'] == first and (town is None or r['_town'] == town)]
        if not hit and town is None and state is not None:       # 'Secaucus, NJ': the one station in that town
            hit = [r for r in cands if r['_town'] == first]
            names = {tuple(r['_tok']) for r in hit}
            if len(names) > 1:
                same = [r for r in hit if r['_tok'] == first]
                hit = same
        if not hit:
            return None
        a = hit[0]
        if all(_hav(float(a['lon']), float(a['lat']), float(r['lon']), float(r['lat'])) < 0.3 for r in hit):
            return a                         # one station (maybe served by several railroads)
        return None                          # ambiguous: say which railroad or town

    def what_to_type(self, r: Dict) -> str:
        """The shortest way of writing it that finds exactly this station (and not a different Amtrak one)."""
        options = [f'{r["name"]}, {r["state"]}', f'{r["name"]}, {r["city"]}, {r["state"]}',
                   f'{r["name"]} ({r["agency"]}), {r["state"]}', f'{r["name"]} ({r["agency"]})']
        for t in options:
            if not r['state'] and ', ' in t[-4:]:
                continue
            got = self._match(t)
            if got is None or _hav(float(got['lon']), float(got['lat']), float(r['lon']), float(r['lat'])) >= 0.3:
                continue
            st = lk.match_station(t)
            if st and st['code'] != r.get('amtrak'):
                continue                     # that would find a different Amtrak station first
            return t
        return f'{float(r["lat"]):.5f}, {float(r["lon"]):.5f}'


if __name__ == '__main__':      # python3 logmap.py names  -> rewrite the two name lists
    import sys
    if sys.argv[1:] == ['names']:
        here = os.path.dirname(os.path.abspath(__file__))
        print('lines: %d, yards: %d' % write_name_lists(os.path.join(here, 'map_data')))
    elif sys.argv[1:2] == ['speeds']:       # python3 logmap.py speeds [crossings.csv(.gz)] -> rebuild track_speeds.pkl.gz
        here = os.path.dirname(os.path.abspath(__file__))
        src = sys.argv[2] if len(sys.argv) > 2 else os.path.join(here, 'map_data', 'crossings.csv.gz')
        if len(sys.argv) <= 2:
            download_crossings(src)
        print(build_track_speeds(os.path.join(here, 'map_data'), src))
    elif sys.argv[1:2] == ['targets']:      # python3 logmap.py targets [n] -> rewrite map_data/fallen_flags_targets.csv
        here = os.path.dirname(os.path.abspath(__file__))
        log_ = lk.Log(here)
        m_ = LogMap(log_)
        n_ = int(sys.argv[2]) if len(sys.argv) > 2 else 80
        print('targets listed: %d' % m_.write_targets(n_))
        r_ = m_.flag_mileage(log_.legs, fill=True)
        print('log miles identified: %.1f%% of %.0f' % (100 * r_['identified'] / max(1, r_['total']), r_['total']))
    elif sys.argv[1:] == ['commuter']:      # python3 logmap.py commuter -> rebuild map_data/commuter_stations.csv
        here = os.path.dirname(os.path.abspath(__file__))
        print('commuter stations: %d' % build_commuter_stations(os.path.join(here, 'map_data')))

