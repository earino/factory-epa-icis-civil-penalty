import csv
import io
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from source_io import fetch

SOURCE_URL = 'https://echo.epa.gov/files/echodownloads/case_downloads.zip'
ZIP_NAME = 'case_downloads.zip'
TARGET = 'high_penalty'
ID_COL = 'activity_id'
TIME_COL = 'initiation_date'
FEATURES = [
    'primary_statute', 'case_forum', 'epa_region', 'facility_state',
    'facility_naics2', 'relief_penalty', 'relief_injunctive', 'priority_flag',
    'voluntary_self_disclosure', 'n_facilities', 'n_defendants',
    'n_violation_types', 'filing_fy',
]
COLUMNS = [ID_COL, 'case_number', TIME_COL] + FEATURES + [TARGET]
THRESHOLD = 100000.0
START = date(2005, 1, 1)
END = date(2019, 12, 31)
CUTOFF = date(2025, 12, 31)

ACT = ['ACTIVITY_ID', 'ACTIVITYID', 'ACTIVITY_NUMBER', 'CASE_ACTIVITY_ID']
CASE = ['CASE_NUMBER', 'CASE_NUM', 'CASE_NO', 'CASE_ID', 'CASENUMBER']
TYPE = ['ACTIVITY_TYPE_DESC', 'ACTIVITY_TYPE', 'ACTIVITY_TYPE_NAME', 'CASE_TYPE_DESC', 'CASE_CATEGORY', 'CASE_TYPE']
LEAD = ['LEAD_AGENCY_CODE', 'LEAD_AGENCY', 'LEAD_CODE', 'CASE_LEAD', 'LEAD']
REGION = ['EPA_REGION', 'REGION_CODE', 'EPA_REGION_CODE', 'EPA_REGION_NUMBER', 'REGION']
VSD = ['VOLUNTARY_SELF_DISCLOSURE_FLAG', 'VOLUNTARY_SELF_DISCLOSURE', 'VSD_FLAG', 'SELF_DISCLOSURE_FLAG', 'VOLUNTARY_DISCLOSURE_FLAG']
SUB = ['SUB_ACTIVITY_TYPE_DESC', 'MILESTONE_DESC', 'SUB_ACTIVITY_TYPE', 'MILESTONE_TYPE_DESC', 'SUB_ACTIVITY_TYPE_CODE']
DATE = ['ACTUAL_DATE', 'MILESTONE_DATE', 'ACTIVITY_DATE', 'DATE']
REG = ['REGISTRY_ID', 'FACILITY_REGISTRY_ID', 'EPA_REGISTRY_ID']
STATE = ['STATE_CODE', 'FACILITY_STATE_CODE', 'FACILITY_STATE', 'STATE_ABBR', 'FACILITY_STATE_ABBR', 'STATE']
NAICS = ['PRIMARY_NAICS_CODE', 'FACILITY_PRIMARY_NAICS_CODE', 'NAICS_CODE', 'PRIMARY_NAICS', 'FACILITY_NAICS_CODE']
PRIMARY = ['PRIMARY_FACILITY_FLAG', 'PRIMARY_FACILITY_IND', 'PRIMARY_IND', 'PRIMARY_FLAG', 'FACILITY_PRIMARY_FLAG', 'PRIMARY_FACILITY']
NAMED = ['NAMED_IN_COMPLAINT_FLAG', 'NAMED_IN_COMPLAINT', 'IN_COMPLAINT_FLAG', 'NAMED_IN_COMPLAINT_IND']
VIO = ['VIOLATION_TYPE_DESC', 'VIOLATION_TYPE', 'VIOLATION_TYPE_CODE', 'VIOLATION_CODE', 'VIOLATION_DESC']
PEN = ['FED_PENALTY', 'FED_PENALTY_AMOUNT', 'FED_PENALTY_AMT', 'FEDERAL_PENALTY', 'TOTAL_FEDERAL_PENALTY', 'FEDERAL_PENALTY_AMOUNT']
RELIEF = ['RELIEF_DESC', 'RELIEF_SOUGHT_DESC', 'RELIEF_TYPE_DESC', 'RELIEF', 'RELIEF_TYPE']
PRIORITY = ['PRIORITY_DESC', 'PRIORITY_NAME', 'PRIORITY_TYPE_DESC', 'PRIORITY']
RANK = ['RANK_ORDER', 'RANK', 'SECTION_RANK', 'RANK_ORDER_NUMBER']
STATUTE = ['STATUTE_CODE', 'STATUTE', 'STATUTE_NAME', 'LAW_CODE', 'LAW_NAME', 'LAW_SECTION_CODE', 'LAW_SECTION', 'ACT_CODE', 'PRIMARY_STATUTE', 'CITATION']

EPA_LEAD_WORDS = {'E', 'EPA', 'F', 'FED', 'FEDERAL', 'US EPA', 'U.S. EPA', 'UNITED STATES', 'US', 'EPAHQ'}
STATE_LEAD_WORDS = {'S', 'ST', 'STATE', 'NPDES', 'TRIBAL', 'T', 'LOCAL', 'L', 'COMMONWEALTH', 'DELEGATED'}
BOOLEAN_WORDS = {'Y', 'YES', 'N', 'NO', '1', '0', 'TRUE', 'FALSE'}


def _s(v):
    if v is None:
        return ''
    return str(v).strip()


def _norm(v):
    s = _s(v).upper().replace(chr(8211), '-').replace(chr(8212), '-')
    s = ' '.join(s.split())
    s = s.replace(' / ', '/').replace('/ ', '/').replace(' /', '/')
    return s


def _key(h):
    s = _s(h).upper()
    out = []
    for ch in s:
        if ch.isalnum():
            out.append(ch)
        else:
            out.append('_')
    return ''.join(out).strip('_')


def _mapped(headers):
    m = {}
    for h in headers:
        k = _key(h)
        if k and k not in m:
            m[k] = _s(h)
    return m


def _first(m, aliases):
    for a in aliases:
        k = _key(a)
        if k in m:
            return m[k]
    return None


def _open_member(zf, member):
    return io.TextIOWrapper(zf.open(member), encoding='utf-8-sig', errors='replace', newline='')


def _header(zf, member):
    with _open_member(zf, member) as fh:
        return next(csv.reader(fh), [])


def _rows(zf, member):
    with _open_member(zf, member) as fh:
        for row in csv.DictReader(fh):
            yield row


def _require(member, headers, specs, checks):
    m = _mapped(headers)
    found = {}
    missing = []
    for logical, aliases in specs:
        a = _first(m, aliases)
        if a is None:
            missing.append(logical + ' (accepted aliases: ' + ', '.join(aliases) + ')')
        else:
            found[logical] = a
    if missing:
        msg = ('Required source field check failed for archive member ' + member +
               '. Missing fields: ' + '; '.join(missing) +
               '. Observed headers: ' + ', '.join(headers))
        checks.append({
            'check': 'Required source fields in ' + member,
            'observed': ('missing ' + '; '.join(missing) + '; headers ' + ', '.join(headers))[:4000],
            'expected': 'ICIS case download column names or accepted aliases',
            'passed': False,
        })
        raise AssertionError(msg[:4000])
    checks.append({
        'check': 'Required source fields in ' + member,
        'observed': ('mapped ' + '; '.join(k + ' -> ' + v for k, v in found.items()))[:4000],
        'expected': 'ICIS case download column names or accepted aliases',
        'passed': True,
    })
    return found


def _join_cols(member, headers, checks):
    m = _mapped(headers)
    aid = _first(m, ACT)
    cn = _first(m, CASE)
    if not aid and not cn:
        msg = ('Join key check failed for archive member ' + member +
               '. Missing activity id and case number aliases. Observed headers: ' + ', '.join(headers))
        checks.append({
            'check': 'Join key columns in ' + member,
            'observed': ('headers ' + ', '.join(headers))[:4000],
            'expected': 'An activity identifier or a case number join key',
            'passed': False,
        })
        raise AssertionError(msg[:4000])
    checks.append({
        'check': 'Join key columns in ' + member,
        'observed': ('activity ' + str(aid) + '; case ' + str(cn)),
        'expected': 'An activity identifier or a case number join key',
        'passed': True,
    })
    return aid, cn


def _resolve(row, aid, cn, case_keys, case_map):
    if aid:
        a = _s(row.get(aid))
        if a:
            k = 'A:' + a.upper()
            if k in case_keys:
                return k
    if cn:
        c = _s(row.get(cn)).upper()
        if c:
            return case_map.get(c)
    return None


def _date(v):
    s = _s(v)
    if not s:
        return None
    s = s.replace('T', ' ').split(' ')[0]
    for fmt in ('%Y-%m-%d', '%m/%d/%Y', '%m/%d/%y', '%Y/%m/%d', '%Y%m%d'):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _num(v):
    s = _s(v).replace(',', '').replace('$', '')
    if not s:
        return None
    neg = False
    if s.startswith('(') and s.endswith(')'):
        neg = True
        s = s[1:-1]
    try:
        x = float(s)
    except ValueError:
        return None
    return -x if neg else x


def _yes(v):
    return _norm(v) in {'Y', 'YES', '1', 'TRUE', 'T'}


def _statute(v):
    s = _norm(v)
    if not s:
        return None
    parts = s.split()
    for c in ('CAA', 'CWA', 'RCRA', 'SDWA', 'CERCLA', 'TSCA', 'FIFRA', 'EPCRA', 'MPRSA'):
        if c in parts:
            return c
    maps = (
        ('CLEAN AIR ACT', 'CAA'),
        ('CLEAN WATER ACT', 'CWA'),
        ('RESOURCE CONSERVATION AND RECOVERY ACT', 'RCRA'),
        ('SAFE DRINKING WATER ACT', 'SDWA'),
        ('COMPREHENSIVE ENVIRONMENTAL RESPONSE', 'CERCLA'),
        ('SUPERFUND', 'CERCLA'),
        ('TOXIC SUBSTANCES CONTROL ACT', 'TSCA'),
        ('FEDERAL INSECTICIDE', 'FIFRA'),
        ('EMERGENCY PLANNING AND COMMUNITY RIGHT', 'EPCRA'),
        ('MARINE PROTECTION', 'MPRSA'),
    )
    for needle, code in maps:
        if needle in s:
            return code
    return s[:80]


def _lead_class(v):
    s = _norm(v)
    if not s:
        return 'blank'
    compact = s.replace('.', '').replace(' ', '')
    if s in EPA_LEAD_WORDS:
        return 'epa'
    if 'EPA' in compact or 'ENVIRONMENTALPROTECTIONAGENCY' in compact:
        return 'epa'
    if s in STATE_LEAD_WORDS:
        return 'state'
    if s.startswith('STATE') or s.startswith('TRIBAL') or s.startswith('LOCAL') or s.startswith('COMMONWEALTH'):
        return 'state'
    if s in BOOLEAN_WORDS:
        return 'boolean'
    return 'other'


def _forum_of(v):
    d = _norm(v)
    if not d:
        return None
    if 'CRIMINAL' in d:
        return None
    if 'JUDICIAL' in d:
        return 'judicial'
    if 'ADMINISTRATIVE' in d or d.startswith('ADMIN'):
        if 'INFORMAL' in d:
            return None
        return 'administrative'
    return None


def _is_init(d, forum):
    if not d:
        return False
    for bad in ('ANSWER', 'MOTION', 'AMEND', 'DISMISS', 'CONSOLIDAT', 'WITHDRAW'):
        if bad in d:
            return False
    if 'COMPLAINT' not in d and 'PROPOSED ORDER' not in d:
        return False
    if forum == 'judicial':
        return ('COURT' in d) or ('FILED' in d) or ('JUDICIAL' in d)
    if forum == 'administrative':
        return ('PROPOSED ORDER' in d) or ('ADMINISTRATIVE' in d) or ('ISSUED' in d)
    return ('COURT' in d) or ('FILED' in d) or ('PROPOSED ORDER' in d) or ('ADMINISTRATIVE' in d)


def _concl_kind(d):
    if not d:
        return None
    if 'FINAL ORDER ENTERED' in d:
        return 'entered'
    if 'FINAL ORDER ISSUED' in d:
        return 'issued'
    if 'CONCLUDED' in d or 'CASE CLOSED' in d or d == 'CLOSED':
        return 'concluded'
    if 'FINAL ORDER LODGED' in d:
        return 'lodged'
    if 'FINAL ORDER' in d:
        return 'other_final_order'
    return None


def _is_concl(d, forum):
    kind = _concl_kind(d)
    if kind == 'concluded':
        return True
    if forum == 'judicial':
        return kind == 'entered'
    if forum == 'administrative':
        return kind == 'issued'
    return kind in ('entered', 'issued')


def _enforcement(zf, member, checks):
    headers = _header(zf, member)
    cols = _require(member, headers, [
        ('ACTIVITY_ID', ACT),
        ('CASE_NUMBER', CASE),
        ('ACTIVITY_TYPE_DESC', TYPE),
        ('LEAD', LEAD),
    ], checks)
    m = _mapped(headers)
    region_col = _first(m, REGION)
    vsd_col = _first(m, VSD)

    lead_vals = Counter()
    type_vals = Counter()
    n_rows = 0
    for row in _rows(zf, member):
        n_rows += 1
        lead_vals[_norm(row.get(cols['LEAD']))] += 1
        type_vals[_s(row.get(cols['ACTIVITY_TYPE_DESC'])) or 'BLANK'] += 1

    if n_rows == 0:
        raise AssertionError(('Enforcement member ' + member + ' has no data rows. Headers: ' + ', '.join(headers))[:4000])

    lead_cls = Counter()
    for v, c in lead_vals.items():
        lead_cls[_lead_class(v)] += c

    if lead_cls.get('epa', 0) > 0:
        lead_mode = 'agency'
    elif (lead_cls.get('boolean', 0) + lead_cls.get('blank', 0)) == n_rows:
        lead_mode = 'flag'
    else:
        lead_mode = 'unresolved'

    shown_leads = dict(((k or 'BLANK'), v) for k, v in lead_vals.most_common(12))
    checks.append({
        'check': 'Lead agency values classified for member ' + member,
        'observed': ('rows ' + str(n_rows) + '; classes ' + str(dict(lead_cls)) + '; raw values ' + str(shown_leads) + '; mode ' + lead_mode)[:4000],
        'expected': 'EPA lead agency records retained and other lead agencies excluded and counted, or a boolean lead flag as documented by the publisher',
        'passed': lead_mode in ('agency', 'flag'),
    })
    if lead_mode == 'unresolved':
        raise AssertionError(('Could not resolve lead agency semantics for member ' + member + '. Observed lead values: ' + str(shown_leads) + '. Headers: ' + ', '.join(headers))[:4000])

    cases = {}
    excluded_lead = Counter()
    excluded_type = Counter()
    duplicate_activity = 0
    n_admin = 0
    n_jud = 0
    for row in _rows(zf, member):
        cls = _lead_class(row.get(cols['LEAD']))
        if lead_mode == 'agency' and cls != 'epa':
            excluded_lead[cls] += 1
            continue
        forum = _forum_of(row.get(cols['ACTIVITY_TYPE_DESC']))
        if forum is None:
            excluded_type[_s(row.get(cols['ACTIVITY_TYPE_DESC'])) or 'BLANK'] += 1
            continue
        aid = _s(row.get(cols['ACTIVITY_ID']))
        cn = _s(row.get(cols['CASE_NUMBER']))
        if not aid:
            aid = cn
        if not aid:
            continue
        k = 'A:' + aid.upper()
        if k in cases:
            duplicate_activity += 1
            continue
        cases[k] = {
            'activity_id': aid,
            'case_number': cn,
            'forum': forum,
            'epa_region': _s(row.get(region_col)) if region_col else '',
            'vsd': _s(row.get(vsd_col)) if vsd_col else '',
        }
        if forum == 'judicial':
            n_jud += 1
        else:
            n_admin += 1

    checks.append({
        'check': 'Lead agency filter counts for member ' + member,
        'observed': ('mode ' + lead_mode + '; excluded by lead classification ' + str(dict(excluded_lead)) + '; region column ' + str(region_col) + '; self disclosure column ' + str(vsd_col)),
        'expected': 'Non-EPA lead records excluded and counted without aborting; optional region and self disclosure fields recorded',
        'passed': lead_mode in ('agency', 'flag'),
    })
    checks.append({
        'check': 'Formal activity types retained and others counted for member ' + member,
        'observed': ('administrative ' + str(n_admin) + '; judicial ' + str(n_jud) + '; excluded values ' + str(dict(excluded_type.most_common(15)))),
        'expected': 'Formal administrative and judicial values retained; informal, criminal and other activity types excluded and counted',
        'passed': (n_admin + n_jud) > 0,
    })
    checks.append({
        'check': 'Observed activity type vocabulary in member ' + member,
        'observed': str(dict(type_vals.most_common(15)))[:4000],
        'expected': 'Documented values Administrative - Formal and Judicial present among the observed activity type values',
        'passed': (n_admin + n_jud) > 0,
    })
    checks.append({
        'check': 'Eligible source cases have unique activity identifiers in member ' + member,
        'observed': str(duplicate_activity) + ' repeated activity identifiers resolved by keeping the first record; ' + str(len(cases)) + ' retained',
        'expected': 'Repeated activity identifiers are resolved deterministically instead of producing duplicate rows',
        'passed': len(cases) > 0,
    })
    if not cases:
        raise AssertionError(('No formal administrative or judicial case records retained from member ' + member + '. Excluded lead counts ' + str(dict(excluded_lead)) + '. Excluded activity type values ' + str(dict(excluded_type.most_common(20))))[:4000])
    return cases


def build(output: Path, cache: Path):
    output = Path(output)
    cache = Path(cache)
    (output / 'public').mkdir(parents=True, exist_ok=True)
    (output / 'private').mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    checks = []

    local = Path(fetch(SOURCE_URL, cache, ZIP_NAME))
    if not local.exists() or local.stat().st_size == 0:
        raise AssertionError('Downloaded source archive is missing or empty: ' + str(local))
    if not zipfile.is_zipfile(local):
        raise AssertionError('Downloaded source is not a ZIP archive: ' + str(local))
    size_mb = local.stat().st_size / (1024 * 1024)
    checks.append({
        'check': 'Source archive is a nonempty ZIP',
        'observed': str(round(size_mb, 2)) + ' MB',
        'expected': 'Publisher documents a 73 MB ZIP; the current snapshot may differ',
        'passed': size_mb > 1.0,
    })
    if size_mb <= 1.0:
        raise AssertionError('Downloaded source archive is implausibly small: ' + str(round(size_mb, 2)) + ' MB')

    with zipfile.ZipFile(local) as zf:
        members = {}
        for n in zf.namelist():
            if n.endswith('/'):
                continue
            members[Path(n).name.upper()] = n

        def find_member(stem):
            want = stem.upper() + '.CSV'
            if want in members:
                return members[want]
            for k in sorted(members):
                if k.startswith(stem.upper() + '.') or k.startswith(stem.upper() + '_'):
                    return members[k]
            return None

        required_stems = ['CASE_MILESTONES', 'CASE_LAW_SECTIONS', 'CASE_RELIEF_SOUGHT', 'CASE_PRIORITIES', 'CASE_FACILITIES', 'CASE_DEFENDANTS', 'CASE_VIOLATIONS', 'CASE_PENALTIES']
        resolved = {}
        missing_members = []
        for stem in required_stems:
            got = find_member(stem)
            if got is None:
                missing_members.append(stem + '.CSV')
            else:
                resolved[stem] = got
        if missing_members:
            checks.append({
                'check': 'Required archive members present',
                'observed': ('missing ' + ', '.join(missing_members) + '; observed ' + ', '.join(sorted(members)))[:4000],
                'expected': 'The ICIS case download members for milestones, law sections, relief, priorities, facilities, defendants, violations and penalties',
                'passed': False,
            })
            raise AssertionError(('Archive member check failed. Missing: ' + ', '.join(missing_members) + '. Observed members: ' + ', '.join(sorted(members)))[:4000])
        checks.append({
            'check': 'Required archive members present',
            'observed': ', '.join(resolved[s] for s in required_stems),
            'expected': 'The ICIS case download members for milestones, law sections, relief, priorities, facilities, defendants, violations and penalties',
            'passed': True,
        })

        enf_candidates = []
        exact = members.get('CASE_ENFORCEMENTS.CSV')
        if exact:
            enf_candidates.append(exact)
        for k in sorted(members):
            if k.startswith('CASE_ENFORCEMENT') and 'TYPE' not in k and members[k] not in enf_candidates:
                enf_candidates.append(members[k])
        if not enf_candidates:
            raise AssertionError(('No enforcement case member found. Observed members: ' + ', '.join(sorted(members)))[:4000])

        cases = {}
        errors = []
        used = None
        for cand in enf_candidates:
            try:
                got = _enforcement(zf, cand, checks)
            except AssertionError as exc:
                errors.append(str(exc))
                got = {}
            if got:
                cases = got
                used = cand
                break
        if not cases:
            raise AssertionError(('No enforcement member yielded formal case records. Candidates: ' + ', '.join(enf_candidates) + '. Errors: ' + ' | '.join(errors))[:4000])
        checks.append({
            'check': 'Enforcement records loaded',
            'observed': str(len(cases)) + ' formal case records from ' + used,
            'expected': 'Formal EPA-scope enforcement case records from the publisher archive member',
            'passed': True,
        })

        case_map = {}
        for k, c in cases.items():
            cn = _s(c['case_number']).upper()
            if cn and cn not in case_map:
                case_map[cn] = k
        case_keys = set(cases.keys())

        ms_member = resolved['CASE_MILESTONES']
        ms_headers = _header(zf, ms_member)
        ms_cols = _require(ms_member, ms_headers, [('SUB_ACTIVITY_TYPE_DESC', SUB), ('ACTUAL_DATE', DATE)], checks)
        ms_aid, ms_cn = _join_cols(ms_member, ms_headers, checks)
        init_primary = {}
        init_fallback = {}
        conc = {}
        conc_kind = {}
        ms_desc = Counter()
        concl_variants = Counter()
        lodged_seen = set()
        final_seen = set()
        for row in _rows(zf, ms_member):
            k = _resolve(row, ms_aid, ms_cn, case_keys, case_map)
            if not k or k not in cases:
                continue
            desc = _norm(row.get(ms_cols['SUB_ACTIVITY_TYPE_DESC']))
            ms_desc[desc] += 1
            kind = _concl_kind(desc)
            if kind:
                concl_variants[kind] += 1
                if kind == 'lodged':
                    lodged_seen.add(k)
                elif kind in ('entered', 'issued', 'concluded'):
                    final_seen.add(k)
            dt = _date(row.get(ms_cols['ACTUAL_DATE']))
            if dt is None:
                continue
            forum = cases[k]['forum']
            if _is_init(desc, forum):
                prev = init_primary.get(k)
                if prev is None or dt < prev:
                    init_primary[k] = dt
            elif _is_init(desc, 'any'):
                prev = init_fallback.get(k)
                if prev is None or dt < prev:
                    init_fallback[k] = dt
            if _is_concl(desc, forum):
                prev = conc.get(k)
                if prev is None or dt < prev:
                    conc[k] = dt
                    conc_kind[k] = _concl_kind(desc)

        init_dates = dict(init_fallback)
        init_dates.update(init_primary)
        fallback_keys = set(init_fallback) - set(init_primary)
        checks.append({
            'check': 'Case-initiating and conclusion milestones matched',
            'observed': ('initiating dates ' + str(len(init_dates)) + '; forum-specific ' + str(len(init_primary)) + '; fallback complaint milestones ' + str(len(fallback_keys)) + '; conclusion dates ' + str(len(conc)) + '; top descriptors ' + str(dict(ms_desc.most_common(8))))[:4000],
            'expected': 'Complaint filed with court for judicial cases, complaint or proposed order for administrative cases, and a final order or concluded milestone',
            'passed': len(init_dates) > 0 and len(conc) > 0,
        })
        checks.append({
            'check': 'Conclusion milestone finality vocabulary in member ' + ms_member,
            'observed': ('descriptor counts ' + str(dict(concl_variants)) + '; cases with accepted conclusion ' + str(len(conc)) + '; cases with only lodged final orders ' + str(len(lodged_seen - final_seen)))[:4000],
            'expected': 'Final Order Entered accepted for judicial cases, Final Order Issued accepted for administrative cases, and Concluded accepted; Final Order Lodged and other final order variants excluded',
            'passed': len(conc) > 0,
        })
        bad_conc = [k for k, kind in conc_kind.items() if kind not in ('entered', 'issued', 'concluded')]
        checks.append({
            'check': 'Accepted conclusion milestones use finality descriptors',
            'observed': (str(len(conc)) + ' accepted conclusions; rejected final order variants ' + str(dict((k, v) for k, v in concl_variants.items() if k not in ('entered', 'issued', 'concluded'))) + '; invalid accepted ' + str(len(bad_conc)))[:4000],
            'expected': 'Only entered, issued, and concluded descriptors produce conclusion dates; lodged and other final order variants do not',
            'passed': len(conc) > 0 and len(bad_conc) == 0,
        })
        if bad_conc:
            raise AssertionError(('Accepted conclusion milestones include non-final descriptors: ' + str(bad_conc[:20]))[:4000])
        if not init_dates or not conc:
            raise AssertionError(('Milestone matching failed for member ' + ms_member + '. Initiating dates ' + str(len(init_dates)) + '; conclusion dates ' + str(len(conc)) + '. Observed milestone descriptors: ' + str(dict(ms_desc.most_common(25))))[:4000])

        selected = {}
        drop = Counter()
        bad_order = []
        for k, c in cases.items():
            ini = init_dates.get(k)
            con = conc.get(k)
            if ini is None:
                drop['missing_initiation'] += 1
                continue
            if con is None:
                drop['missing_conclusion'] += 1
                continue
            if ini < START or ini > END:
                drop['outside_initiation_window'] += 1
                continue
            if con > CUTOFF:
                drop['conclusion_after_cutoff'] += 1
                continue
            if con < ini:
                drop['conclusion_before_initiation'] += 1
                bad_order.append(k)
                continue
            c2 = dict(c)
            c2['initiation_date'] = ini
            c2['conclusion_date'] = con
            selected[k] = c2
        checks.append({
            'check': 'Date eligibility counts recorded',
            'observed': (str(dict(drop)) + '; retained ' + str(len(selected)) + '; cases with only lodged final orders ' + str(len(lodged_seen - final_seen)))[:4000],
            'expected': 'Counts for missing, out-of-window, late, or invalid chronology cases without aborting on excluded cases',
            'passed': len(selected) > 0,
        })
        checks.append({
            'check': 'Included cases have conclusion on or after initiation',
            'observed': str(len(bad_order)) + ' invalid chronology cases excluded; ' + str(len(selected)) + ' retained',
            'expected': 'Cases with a conclusion date before the initiation date are excluded and counted',
            'passed': True,
        })
        if not selected:
            raise AssertionError(('No cases passed initiation, conclusion, and chronology filters. Counts: ' + str(dict(drop)) + '. Milestone descriptors: ' + str(dict(ms_desc.most_common(25))))[:4000])

        fac_member = resolved['CASE_FACILITIES']
        fac_headers = _header(zf, fac_member)
        fac_cols = _require(fac_member, fac_headers, [('REGISTRY_ID', REG), ('STATE_CODE', STATE), ('PRIMARY_NAICS_CODE', NAICS)], checks)
        fac_aid, fac_cn = _join_cols(fac_member, fac_headers, checks)
        fac_primary = _first(_mapped(fac_headers), PRIMARY)
        fac = defaultdict(lambda: {'regs': set(), 'primary': None})
        for row in _rows(zf, fac_member):
            k = _resolve(row, fac_aid, fac_cn, case_keys, case_map)
            if not k or k not in selected:
                continue
            reg = _s(row.get(fac_cols['REGISTRY_ID'])).upper()
            if not reg:
                continue
            state = _s(row.get(fac_cols['STATE_CODE'])).upper() or 'UNKNOWN'
            naics = _s(row.get(fac_cols['PRIMARY_NAICS_CODE'])).upper()
            naics2 = naics[:2] if len(naics) >= 2 else 'UNKNOWN'
            isp = _yes(row.get(fac_primary)) if fac_primary else False
            cand = (0 if isp else 1, reg, state, naics2)
            d = fac[k]
            d['regs'].add(reg)
            if d['primary'] is None or cand < d['primary']:
                d['primary'] = cand
        no_fac = []
        for k in list(selected.keys()):
            d = fac.get(k)
            if not d or not d['regs']:
                no_fac.append(k)
                del selected[k]
                continue
            c = selected[k]
            c['n_facilities'] = len(d['regs'])
            c['primary_registry'] = d['primary'][1]
            c['facility_state'] = d['primary'][2]
            c['facility_naics2'] = d['primary'][3]
        checks.append({
            'check': 'Facility linkage exclusions recorded',
            'observed': str(len(no_fac)) + ' selected cases without a facility link excluded; ' + str(len(selected)) + ' retained',
            'expected': 'Cases without a facility link are excluded and counted',
            'passed': len(selected) > 0,
        })
        checks.append({
            'check': 'Primary facility assignment rule applied',
            'observed': 'primary facility flag column ' + str(fac_primary) + '; fallback is the lowest registry identifier',
            'expected': 'One deterministic primary facility per case',
            'passed': len(selected) > 0,
        })
        if not selected:
            raise AssertionError('No selected cases have a facility link.')

        best = {}
        duplicate_facility_cases = 0
        for k, c in selected.items():
            reg = c['primary_registry']
            if reg not in best:
                best[reg] = k
            else:
                duplicate_facility_cases += 1
                old = best[reg]
                if (c['initiation_date'], c['activity_id']) < (selected[old]['initiation_date'], selected[old]['activity_id']):
                    best[reg] = k
        selected = dict((k, selected[k]) for k in best.values())
        regs = [selected[k]['primary_registry'] for k in selected]
        unique_regs = len(regs) == len(set(regs))
        checks.append({
            'check': 'One row per primary facility',
            'observed': str(duplicate_facility_cases) + ' repeated facility cases removed; unique primary facilities ' + str(len(set(regs))),
            'expected': 'Unique primary facility registry identifier across all splits',
            'passed': unique_regs and len(selected) > 0,
        })
        if not unique_regs or not selected:
            raise AssertionError('Primary facility uniqueness check failed.')
        selected_keys = set(selected.keys())

        def_member = resolved['CASE_DEFENDANTS']
        def_headers = _header(zf, def_member)
        def_cols = _require(def_member, def_headers, [('ACTIVITY_ID', ACT)], checks)
        def_named = _first(_mapped(def_headers), NAMED)
        def_aid, def_cn = _join_cols(def_member, def_headers, checks)
        def_counts = Counter()
        for row in _rows(zf, def_member):
            k = _resolve(row, def_aid, def_cn, selected_keys, case_map)
            if not k or k not in selected:
                continue
            if def_named is None or _yes(row.get(def_named)):
                def_counts[k] += 1
        checks.append({
            'check': 'Defendant counting column resolved',
            'observed': 'named in complaint column ' + str(def_named) + '; cases with defendants ' + str(len(def_counts)),
            'expected': 'Count defendants named in the complaint when the flag exists, otherwise count all defendant rows for the case',
            'passed': True,
        })

        vio_member = resolved['CASE_VIOLATIONS']
        vio_headers = _header(zf, vio_member)
        vio_cols = _require(vio_member, vio_headers, [('VIOLATION_TYPE_DESC', VIO)], checks)
        vio_aid, vio_cn = _join_cols(vio_member, vio_headers, checks)
        vio_sets = defaultdict(set)
        for row in _rows(zf, vio_member):
            k = _resolve(row, vio_aid, vio_cn, selected_keys, case_map)
            if not k or k not in selected:
                continue
            val = _norm(row.get(vio_cols['VIOLATION_TYPE_DESC']))
            if val:
                vio_sets[k].add(val)

        pen_member = resolved['CASE_PENALTIES']
        pen_headers = _header(zf, pen_member)
        pen_cols = _require(pen_member, pen_headers, [('FED_PENALTY', PEN)], checks)
        pen_aid, pen_cn = _join_cols(pen_member, pen_headers, checks)
        amount_cols = [h for h in pen_headers if 'FED' in _key(h) and 'PENAL' in _key(h)]
        if not amount_cols:
            amount_cols = [pen_cols['FED_PENALTY']]
        pen_max = {}
        pen_records = set()
        pen_blank = Counter()
        pen_values = []
        pen_negative = 0
        for row in _rows(zf, pen_member):
            k = _resolve(row, pen_aid, pen_cn, selected_keys, case_map)
            if not k or k not in selected:
                continue
            pen_records.add(k)
            vals = []
            for col in amount_cols:
                v = _num(row.get(col))
                if v is not None:
                    vals.append(v)
            if not vals:
                pen_blank[k] += 1
                continue
            val = max(vals)
            pen_values.append(val)
            if val < 0:
                pen_negative += 1
            prev = pen_max.get(k)
            if prev is None or val > prev:
                pen_max[k] = val
        ambiguous = set(k for k in pen_records if k not in pen_max)
        checks.append({
            'check': 'Federal penalty records parsed for case-level amounts',
            'observed': ('amount columns ' + ', '.join(amount_cols) + '; cases with penalty records ' + str(len(pen_records)) + '; cases with a usable federal amount ' + str(len(pen_max)) + '; blank amount cells ' + str(sum(pen_blank.values())) + '; negative values ' + str(pen_negative))[:4000],
            'expected': 'Every case with penalty records exposes a parseable federal penalty amount; cases without one are excluded rather than labeled negative',
            'passed': True,
        })
        checks.append({
            'check': 'Penalty records without a usable federal amount are excluded from labeling',
            'observed': str(len(ambiguous)) + ' cases with penalty rows but no parseable federal amount',
            'expected': 'Unknown penalty amounts never become negative labels',
            'passed': True,
        })
        if pen_values:
            unit_observed = str(len(pen_values)) + ' parsed federal penalty values; min ' + str(min(pen_values)) + '; max ' + str(max(pen_values)) + '; threshold 100000 USD'
        else:
            unit_observed = '0 parsed federal penalty values; threshold 100000 USD'
        checks.append({
            'check': 'Penalty unit and frame for the federal penalty threshold',
            'observed': unit_observed,
            'expected': 'Nominal USD case-level federal penalty amounts compared against a 100000 USD threshold',
            'passed': len(pen_values) > 0,
            'kind': 'unit',
        })

        rel_member = resolved['CASE_RELIEF_SOUGHT']
        rel_headers = _header(zf, rel_member)
        rel_cols = _require(rel_member, rel_headers, [('RELIEF_DESC', RELIEF)], checks)
        rel_aid, rel_cn = _join_cols(rel_member, rel_headers, checks)
        rel_pen = defaultdict(int)
        rel_inj = defaultdict(int)
        for row in _rows(zf, rel_member):
            k = _resolve(row, rel_aid, rel_cn, selected_keys, case_map)
            if not k or k not in selected:
                continue
            text = _norm(row.get(rel_cols['RELIEF_DESC']))
            if 'PENALT' in text:
                rel_pen[k] = 1
            if 'INJUNCT' in text:
                rel_inj[k] = 1

        pri_member = resolved['CASE_PRIORITIES']
        pri_headers = _header(zf, pri_member)
        pri_cols = _require(pri_member, pri_headers, [('PRIORITY_DESC', PRIORITY)], checks)
        pri_aid, pri_cn = _join_cols(pri_member, pri_headers, checks)
        pri = defaultdict(int)
        for row in _rows(zf, pri_member):
            k = _resolve(row, pri_aid, pri_cn, selected_keys, case_map)
            if not k or k not in selected:
                continue
            text = _norm(row.get(pri_cols['PRIORITY_DESC']))
            if text and text not in {'NONE', 'N/A', 'NA', 'NO', 'NOT APPLICABLE', 'NO PRIORITY'}:
                pri[k] = 1

        law_member = resolved['CASE_LAW_SECTIONS']
        law_headers = _header(zf, law_member)
        law_cols = _require(law_member, law_headers, [('STATUTE_CODE', STATUTE)], checks)
        law_rank = _first(_mapped(law_headers), RANK)
        law_aid, law_cn = _join_cols(law_member, law_headers, checks)
        law_sets = defaultdict(set)
        for row in _rows(zf, law_member):
            k = _resolve(row, law_aid, law_cn, selected_keys, case_map)
            if not k or k not in selected:
                continue
            if law_rank:
                rank = _num(row.get(law_rank))
                if rank is None or abs(rank - 1.0) > 1e-9:
                    continue
            code = _statute(row.get(law_cols['STATUTE_CODE']))
            if code:
                law_sets[k].add(code)
        checks.append({
            'check': 'Primary statute ranking column resolved',
            'observed': 'rank column ' + str(law_rank) + '; cases with a statute ' + str(len(law_sets)),
            'expected': 'Rank one statute used when a ranking column exists, otherwise the statute value recorded on the case',
            'passed': len(law_sets) > 0,
        })
        if not law_sets:
            raise AssertionError(('No statute values resolved from member ' + law_member + '. Headers: ' + ', '.join(law_headers))[:4000])

        vsd_unexpected = Counter()
        for k, c in selected.items():
            raw = _norm(c['vsd'])
            if raw in {'Y', 'YES', '1', 'TRUE', 'T'}:
                c['voluntary_self_disclosure'] = 1
            elif raw in {'', 'N', 'NO', '0', 'FALSE', 'F'}:
                c['voluntary_self_disclosure'] = 0
            else:
                vsd_unexpected[raw] += 1
                c['voluntary_self_disclosure'] = 0
        checks.append({
            'check': 'Voluntary self disclosure flag values recognized',
            'observed': str(dict(vsd_unexpected)) + '; treated as not self disclosed',
            'expected': 'Affirmative values recognized, negative and blank values treated as not self disclosed, and other values recorded',
            'passed': len(vsd_unexpected) == 0,
        })

        unknown_statutes = 0
        unknown_states = 0
        unknown_naics = 0
        unknown_regions = 0
        rows = []
        for k, c in selected.items():
            if k in ambiguous:
                continue
            codes = law_sets.get(k)
            if codes:
                c['primary_statute'] = sorted(codes)[0]
            else:
                c['primary_statute'] = 'UNKNOWN'
                unknown_statutes += 1
            c['case_forum'] = c['forum']
            if not c['epa_region']:
                c['epa_region'] = 'UNKNOWN'
                unknown_regions += 1
            if c['facility_state'] == 'UNKNOWN':
                unknown_states += 1
            if c['facility_naics2'] == 'UNKNOWN':
                unknown_naics += 1
            c['relief_penalty'] = rel_pen.get(k, 0)
            c['relief_injunctive'] = rel_inj.get(k, 0)
            c['priority_flag'] = pri.get(k, 0)
            c['n_defendants'] = def_counts.get(k, 0)
            c['n_violation_types'] = len(vio_sets.get(k, set()))
            c['filing_fy'] = c['initiation_date'].year + (1 if c['initiation_date'].month >= 10 else 0)
            pen = pen_max.get(k, 0.0)
            c['high_penalty'] = 1 if pen >= THRESHOLD else 0
            rec = {ID_COL: c['activity_id'], 'case_number': c['case_number'], TIME_COL: c['initiation_date'].isoformat()}
            for f in FEATURES:
                rec[f] = c[f]
            rec[TARGET] = int(c['high_penalty'])
            rows.append(rec)
        checks.append({
            'check': 'Missing categorical feature coverage recorded',
            'observed': str(unknown_statutes) + ' UNKNOWN primary statute; ' + str(unknown_regions) + ' UNKNOWN EPA region; ' + str(unknown_states) + ' UNKNOWN facility state; ' + str(unknown_naics) + ' UNKNOWN facility NAICS sector',
            'expected': 'Explicit UNKNOWN labels for missing categorical values rather than zero filling',
            'passed': len(rows) > 0,
        })
        if not rows:
            raise AssertionError('No rows remained after penalty labeling; ambiguous cases ' + str(len(ambiguous)))

        df = pd.DataFrame(rows, columns=COLUMNS)
        df = df.sort_values([TIME_COL, ID_COL], kind='mergesort').reset_index(drop=True)
        dt = df[TIME_COL]
        train = df[(dt >= '2005-01-01') & (dt < '2014-01-01')].copy()
        eval_df = df[(dt >= '2014-01-01') & (dt < '2017-01-01')].copy()
        holdout = df[(dt >= '2017-01-01') & (dt < '2020-01-01')].copy()
        for name, part in [('train', train), ('eval', eval_df), ('holdout', holdout)]:
            ok = (len(part) > 0 and list(part.columns) == COLUMNS and part[TARGET].isin([0, 1]).all()
                  and part[ID_COL].astype(str).str.len().gt(0).all())
            observed = (str(len(part)) + ' rows; target values ' + str(sorted(part[TARGET].unique().tolist()))) if len(part) else '0 rows'
            checks.append({
                'check': name + ' split validity',
                'observed': observed,
                'expected': 'Nonempty, identical columns, binary target, nonempty identifiers',
                'passed': bool(ok),
            })
            if not ok:
                raise AssertionError(name + ' split validity check failed. Rows: ' + str(len(part)))
        all_ids = pd.concat([train[ID_COL], eval_df[ID_COL], holdout[ID_COL]]).astype(str)
        duplicate_ids = int(all_ids.duplicated().sum())
        checks.append({
            'check': 'Stable identifiers are unique across splits',
            'observed': str(duplicate_ids) + ' repeated identifiers',
            'expected': 'Zero repeated activity identifiers across the three splits',
            'passed': duplicate_ids == 0,
        })
        if duplicate_ids:
            raise AssertionError('Repeated stable identifiers across splits: ' + str(duplicate_ids))
        times = list(df[TIME_COL].astype(str))
        sorted_ok = all(times[i] <= times[i + 1] for i in range(len(times) - 1))
        checks.append({
            'check': 'Deterministic row order',
            'observed': 'ascending initiation date with activity identifier tie break' if sorted_ok else 'order violated',
            'expected': 'Rows sorted by ascending initiation date then activity identifier',
            'passed': sorted_ok,
        })
        if not sorted_ok:
            raise AssertionError('Row order is not deterministic.')
        windows_ok = (train[TIME_COL].max() < '2014-01-01'
                      and eval_df[TIME_COL].min() >= '2014-01-01' and eval_df[TIME_COL].max() < '2017-01-01'
                      and holdout[TIME_COL].min() >= '2017-01-01' and holdout[TIME_COL].max() < '2020-01-01')
        checks.append({
            'check': 'Half open split windows',
            'observed': ('train ' + str(train[TIME_COL].min()) + ' to ' + str(train[TIME_COL].max()) + '; eval ' + str(eval_df[TIME_COL].min()) + ' to ' + str(eval_df[TIME_COL].max()) + '; holdout ' + str(holdout[TIME_COL].min()) + ' to ' + str(holdout[TIME_COL].max()))[:4000],
            'expected': 'Train before 2014-01-01, eval from 2014-01-01 to before 2017-01-01, holdout from 2017-01-01 to before 2020-01-01',
            'passed': windows_ok,
        })
        if not windows_ok:
            raise AssertionError('Split window check failed.')
        banned = {'FED_PENALTY', 'FED_PENALTY_AMOUNT', 'FEDERAL_PENALTY', 'CONCLUSION_DATE', 'TOTAL_FEDERAL_PENALTY'}
        leak = [c for c in FEATURES if c.upper() in banned]
        checks.append({
            'check': 'No post outcome source columns used as features',
            'observed': ', '.join(leak) if leak else 'none',
            'expected': 'No penalty or conclusion fields in the feature list',
            'passed': not leak,
        })
        if leak:
            raise AssertionError('Post outcome columns in features: ' + ', '.join(leak))
        header_ok = list(df.columns) == COLUMNS and df.columns[-1] == TARGET
        checks.append({
            'check': 'CSV header and target column are exact',
            'observed': 'last column ' + str(list(df.columns)[-1]) + '; columns ' + ', '.join(list(df.columns)),
            'expected': 'Declared identifier, time, feature and carry columns with the target last and named ' + TARGET,
            'passed': header_ok,
        })
        if not header_ok:
            raise AssertionError('Target header mismatch: ' + ', '.join(list(df.columns)))

        public = output / 'public'
        private = output / 'private'
        train.to_csv(public / 'train.csv', index=False)
        eval_df.to_csv(public / 'eval.csv', index=False)
        holdout.to_csv(private / 'holdout.csv', index=False)

    return checks
