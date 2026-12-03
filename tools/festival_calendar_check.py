#!/usr/bin/env python3
"""AU 节日日历滚动巡检（2026-12-03 建）

用途：防止 au_festivals_data.js 覆盖窗口断档（断档=未来12个整月某月零事件）。
- 巡检模式（默认）：核对覆盖 + 关键词禁词冲突。全部正常 → 静默（stdout 空）。
- --apply：对缺失事件自动克隆「上年同事件」条目（SKU 沿用+待复核标记），写回数据文件。

cron 挂载：~/.hermes/scripts/au_festival_calendar_check.sh（每月1日 09:00，no_agent）
规则：cron 只提醒不决策，--apply 由人工/Agent 交互执行，不在 cron 内自动跑。
"""
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DATA_FILE = BASE / 'data' / 'au_festivals_data.js'
CONFIG_FILE = BASE / 'config.json'

MON, TUE, WED, THU, FRI, SAT, SUN = 0, 1, 2, 3, 4, 5, 6

# ── 重复规则表 ─────────────────────────────────────────────
# source_id 必须是数据文件中已存在的条目 id（作为克隆模板）。
# rule 类型：
#   ('fixed', m, d)                      固定月日（1月事件跨年，由候选年份枚举兜住）
#   ('nth_weekday', m, weekday, n)       第 n 个星期几；n=-1 为最后一个
#   ('black_friday',)                    11月第4个周四的次日
#   ('easter', offset_days)              复活节周日 ±N 天
#   ('table', {year: 'MM-DD'}, est)      查证表；est=True 表示日期为预估待官宣
RECURRENCES = [
    ('fathers-day-au-2026',        ('nth_weekday', 9, SUN, 1),  False),
    ('spring-start-footy-2026',    ('fixed', 9, 1),             False),
    ('school-holidays-spring-2026',('fixed', 9, 19),            False),
    ('grand-final-day-2026',       ('nth_weekday', 9, SAT, -1), False),
    ('labour-day-nsw-2026',        ('nth_weekday', 10, MON, 1), False),
    ('spring-racing-2026',         ('nth_weekday', 10, SAT, 4), False),
    ('summer-prep-2026',           ('fixed', 10, 28),           False),
    ('halloween-au-2026',          ('fixed', 10, 31),           False),
    ('melbourne-cup-2026',         ('nth_weekday', 11, TUE, 1), False),
    ('xmas-shopping-peak-2026',    ('fixed', 11, 15),           False),
    ('black-friday-2026',          ('black_friday',),           False),
    ('school-holidays-summer-2026',('fixed', 12, 14),           False),
    ('christmas-au-2026',          ('fixed', 12, 25),           False),
    ('boxing-day-2026',            ('fixed', 12, 26),           False),
    ('new-year-travel-2026',       ('fixed', 12, 28),           False),
    ('summer-beach-2027',          ('fixed', 1, 10),            False),
    ('australia-day-2027',         ('fixed', 1, 26),            False),
    ('back-to-school-jan-2027',    ('fixed', 1, 27),            False),
    ('lunar-new-year-2027',        ('table', {2027: '02-06', 2028: '01-26'}, False), False),
    ('valentines-day-2027',        ('fixed', 2, 14),            False),
    ('late-summer-outdoor-2027',   ('fixed', 2, 20),            False),
    ('autumn-reset-2027',          ('fixed', 3, 1),             False),
    ('moomba-labour-vic-2027',     ('nth_weekday', 3, MON, 2),  False),
    ('paypal-frenzy-mar-2027',     ('table', {2027: '03-02'}, True),  False),
    ('mardi-gras-2027',            ('table', {2027: '03-06'}, True),  False),
    ('st-patricks-day-2027',       ('fixed', 3, 17),            False),
    ('easter-show-2027',           ('easter', -9),              False),
    ('easter-2027',                ('easter', 0),               False),
    ('afterpay-day-mar-2027',      ('table', {2027: '03-19'}, True),  False),
    ('school-camp-autumn-2027',    ('fixed', 4, 20),            False),
    ('anzac-day-2027',             ('fixed', 4, 25),            False),
    ('mothers-day-au-2027',        ('nth_weekday', 5, SUN, 2),  False),
    ('click-frenzy-mayhem-2027',   ('table', {2027: '05-14'}, True),  False),
    ('autumn-fishing-2027',        ('fixed', 5, 15),            False),
    ('eofy-2027',                  ('fixed', 6, 30),            False),
    ('kings-birthday-2027',        ('nth_weekday', 6, MON, 2),  False),
    ('winter-prep-2027',           ('fixed', 6, 1),             False),
    ('winter-school-holidays-2027',('fixed', 6, 26),            False),
    ('prime-day-au-2027',          ('table', {2027: '07-08'}, True),  False),
    ('christmas-in-july-2027',     ('fixed', 7, 25),            False),
    ('back-to-school-t3-2027',     ('fixed', 7, 26),            False),
    ('late-winter-garden-2027',    ('fixed', 8, 15),            False),
    ('afterpay-day-aug-2027',      ('nth_weekday', 8, FRI, 3),  False),
    ('prime-big-deal-days-2027',   ('table', {2027: '09-29'}, True),  False),
    ('diwali-2027',                ('table', {2027: '10-29'}, False), False),
]


def easter_sunday(year):
    """Anonymous Gregorian algorithm（公历复活节周日）。"""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def nth_weekday(year, month, weekday, n):
    if n == -1:  # 最后一个
        if month == 12:
            d = date(year, 12, 31)
        else:
            d = date(year, month + 1, 1) - timedelta(days=1)
        while d.weekday() != weekday:
            d -= timedelta(days=1)
        return d
    d = date(year, month, 1)
    offset = (weekday - d.weekday()) % 7
    d += timedelta(days=offset + 7 * (n - 1))
    return d if d.month == month else None


def compute_occurrence(rule, year):
    """规则在指定年份的日期；1月固定事件在 year-1 年的规则年也可产生候选。
    返回 date 或 None。"""
    kind = rule[0]
    try:
        if kind == 'fixed':
            _, m, dd = rule
            return date(year, m, dd)
        if kind == 'nth_weekday':
            _, m, wd, n = rule
            return nth_weekday(year, m, wd, n)
        if kind == 'black_friday':
            thu = nth_weekday(year, 11, THU, 4)
            return thu + timedelta(days=1) if thu else None
        if kind == 'easter':
            return easter_sunday(year) + timedelta(days=rule[1])
        if kind == 'table':
            md = rule[1].get(year)
            return date(year, *map(int, md.split('-'))) if md else None
    except (ValueError, TypeError):
        return None
    return None


def load_festivals():
    src = DATA_FILE.read_text(encoding='utf-8')
    m = re.search(r'const FESTIVALS = (\[.*\]);', src, re.S)
    if not m:
        raise ValueError('au_festivals_data.js 解析失败：找不到 FESTIVALS 数组')
    return json.loads(m.group(1))


def check_keyword_conflicts(festivals):
    """全部事件产品关键词 vs config.json 禁词（词边界匹配）。"""
    forb = json.load(open(CONFIG_FILE, encoding='utf-8'))['forbidden_keywords']
    bad = []
    for f in festivals:
        for p in f.get('products', []):
            for kw in p.get('keywords', []):
                kl = kw.lower()
                for w in forb:
                    if re.search(r'\b' + re.escape(w.lower()) + r'\b', kl):
                        bad.append((f['id'], kw, w))
    return bad


def horizon_months(today):
    """未来 12 个整月：(year, month) 列表，从当月起。"""
    months = []
    y, m = today.year, today.month
    for _ in range(12):
        months.append((y, m))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return months


def month_end(y, m):
    return date(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1) - timedelta(days=1)


def load_conflict_baseline():
    """历史豁免冲突基线（kids/toy 等节日品类词走 riskNote 待复核机制，不是过滤链问题）。
    巡检只对「基线之外的新增冲突」告警，防止存量噪音刷屏。"""
    p = BASE / 'tools' / 'festival_conflicts_baseline.json'
    if p.exists():
        return set(json.load(open(p, encoding='utf-8'))), p
    return None, p


def main():
    apply_mode = '--apply' in sys.argv
    today = date.today()
    festivals = load_festivals()
    existing_dates = {f['date'] for f in festivals}
    by_id = {f['id']: f for f in festivals}

    # 候选年份：跨年兜底（1月事件、复活节等）
    years = [today.year - 1, today.year, today.year + 1, today.year + 2]
    hz = horizon_months(today)
    horizon_end = month_end(*hz[-1])  # 12个月窗口的精确月末

    missing = []  # (date, source_id, est)
    for source_id, rule, _est in RECURRENCES:
        if source_id not in by_id:
            print(f"⚠️ 规则源缺失：{source_id} 不在数据文件中，请人工核对")
            continue
        for y in years:
            occ = compute_occurrence(rule, y)
            if occ and today < occ <= horizon_end and occ.isoformat() not in existing_dates:
                missing.append((occ, source_id, rule))
    missing.sort()

    conflicts = check_keyword_conflicts(festivals)
    baseline, baseline_path = load_conflict_baseline()
    # 基线粒度 = (关键词, 禁词) 组合：豁免过一次的组合全局豁免，
    # 克隆年份事件（id 变了但关键词相同）不会重复告警
    conflict_keys = {f'{kw}|{w}' for _fid, kw, w in conflicts}
    if baseline is None:
        # 首次运行：当前冲突全部视为历史豁免，建立基线
        json.dump(sorted(conflict_keys), open(baseline_path, 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
        new_conflicts = []
    else:
        new_conflicts = [c for c in conflicts if f'{c[1]}|{c[2]}' not in baseline]

    if not missing and not new_conflicts:
        return  # 全部正常 → 静默（cron 空stdout不投递）

    print(f"📅 AU节日日历巡检 {today} · 数据{len(festivals)}事件")
    print('━━━━━━━━━━━━━━━━━━━━')
    if missing:
        covered_max = max(f['date'] for f in festivals)
        gap_months = [f'{y}-{m:02d}' for y, m in hz
                      if not any(f['date'][:7] == f'{y}-{m:02d}' for f in festivals)]
        print(f"⚠️ 未来12个月存在缺口（数据末梢 {covered_max}）")
        if gap_months:
            print(f"【整月空窗】{'、'.join(gap_months)}")
        print('【缺失事件】')
        for i, (occ, sid, rule) in enumerate(missing, 1):
            est = ' (预估待官宣)' if rule[0] == 'table' and len(rule) > 2 and rule[2] else ''
            print(f"{i}. {occ} [{by_id[sid]['importance']}] {by_id[sid]['name']}{est}")
        print('━━━━━━━━━━━━━━━━━━━━')
        print('补齐方式：python3 tools/festival_calendar_check.py --apply')
        print('（自动沿用上年模板克隆补齐，SKU 带待复核标记）或让 Agent 人工补齐')
    if new_conflicts:
        print('【🚫 新增关键词禁词冲突（扫描必空转，需修改关键词）】')
        for fid, kw, w in new_conflicts:
            print(f"- {fid} | \"{kw}\" 撞禁词 \"{w}\"")
    return


def apply_missing():
    today = date.today()
    festivals = load_festivals()
    existing_dates = {f['date'] for f in festivals}
    by_id = {f['id']: f for f in festivals}
    years = [today.year - 1, today.year, today.year + 1, today.year + 2]
    hz = horizon_months(today)
    horizon_end = month_end(*hz[-1])

    added = []
    for source_id, rule, _est in RECURRENCES:
        src = by_id.get(source_id)
        if not src:
            continue
        for y in years:
            occ = compute_occurrence(rule, y)
            if not (occ and today < occ <= horizon_end):
                continue
            ds = occ.isoformat()
            if ds in existing_dates:
                continue
            new_id = re.sub(r'-\d{4}$', f'-{y}', source_id)
            if any(f['id'] == new_id for f in festivals):
                continue
            entry = json.loads(json.dumps(src, ensure_ascii=False))  # 深拷贝
            entry['id'] = new_id
            entry['date'] = ds
            entry['month'] = occ.month
            note = '📅滚动沿用自模板，SKU待复核'
            if rule[0] == 'table' and len(rule) > 2 and rule[2]:
                note += '；日期为预估待官宣'
            entry['riskNote'] = note
            festivals.append(entry)
            existing_dates.add(ds)
            added.append((ds, new_id))
    added.sort()

    if not added:
        print('无缺失，未改动')
        return
    festivals.sort(key=lambda f: f['date'])
    src_text = DATA_FILE.read_text(encoding='utf-8')
    header = src_text[:src_text.index('const FESTIVALS')]
    body = json.dumps(festivals, ensure_ascii=False, indent=2)
    DATA_FILE.write_text(header + 'const FESTIVALS = ' + body + ';\n', encoding='utf-8')
    print(f"✅ 已补齐 {len(added)} 个事件（现共 {len(festivals)} 个）：")
    for ds, nid in added:
        print(f"  + {ds} {nid}")
    print('下一步：python3 generate_platform.py && git commit+push（CI 模式部署）')


if __name__ == '__main__':
    if '--apply' in sys.argv:
        apply_missing()
    else:
        main()
