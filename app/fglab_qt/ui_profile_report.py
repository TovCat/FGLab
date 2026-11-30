"""Bounded profiling output; reusable by child and parent after a crash."""
from bisect import bisect_right
from collections import defaultdict
import csv
import html
import json
import math
from pathlib import Path
from statistics import mean, median, pstdev

def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')

def comparison_key(env):
    fields = ('os', 'os_build', 'machine', 'cpu', 'logical_cores', 'ram_bytes',
              'python', 'pyside', 'qt', 'qt_platform', 'display', 'theme', 'dataset',
              'preset', 'plan', 'warmup', 'gpu', 'renderer_observed', 'viewport', 'scene_keys', 'screenshots', 'measurement_schema')
    return {key: env.get(key) for key in fields}

def compare(baseline, current):
    if not baseline or not current:
        return {'status':'not_available', 'reason':'Нет парного профиля.'}
    a, b = comparison_key(baseline), comparison_key(current)
    differences = [key for key in a if a[key] != b[key]]
    if differences or not b['dataset'] or not b['renderer_observed'] or not b['viewport']:
        return {'status':'invalid_comparison', 'differences':differences, 'reason':'Отличаются условия или отсутствует идентификатор набора/рендерера/размера.'}
    return {'status':'compatible', 'differences':[]}

def stats(values):
    values = sorted(values)
    n = len(values)
    def percentile(p):
        return values[max(0, math.ceil(p*n)-1)]
    return {'n':n, 'p50':median(values), 'p90':percentile(.9) if n>=10 else None,
            'p95':percentile(.95) if n>=20 else None, 'p99':percentile(.99) if n>=100 else None,
            'max':values[-1], 'mean':mean(values), 'stddev':pstdev(values)}

def read_samples(path):
    rows, rejected = [], 0
    if path.is_file():
        with path.open('rb') as stream:
            for line in stream:
                if len(rows)+rejected >= 30000:
                    break
                try:
                    row = json.loads(line)
                    if not isinstance(row,dict) or not all(k in row for k in ('measurement_kind','name','scene','source','timestamp_ns','pid')):
                        raise ValueError('invalid record')
                    if 'value' in row and (not isinstance(row['value'], (int,float)) or not math.isfinite(row['value'])):
                        raise ValueError('invalid value')
                    rows.append(row)
                except (ValueError,UnicodeError,TypeError):
                    rejected += 1
    return rows,rejected

def write_report(folder, manifest):
    folder = Path(folder)
    profile = folder/'performance'
    profile.mkdir(exist_ok=True)
    samples,rejected = read_samples(profile/'samples.jsonl')
    environment_file = profile/'environment.json'
    try:
        environment = json.loads(environment_file.read_text(encoding='utf-8'))
    except (OSError,ValueError):
        environment = {'schema':1, 'physical_present':'not_measured'}
    environment['scene_keys']=manifest['performance'].get('scene_keys')
    environment['measurement_schema']=3
    environment['screenshots']=manifest['performance'].get('screenshots',True)
    environment['renderer_observed'] = sorted({(key,str(value)) for row in manifest['captures'] for key,value in row.get('renderers',{}).items()})
    environment['viewport'] = next((row.get('pixels') for row in manifest['captures'] if row.get('status') in ('captured','observed')), None)
    environment['gpu'] = list({json.dumps(row['details'], sort_keys=True):row['details'] for row in samples if row['measurement_kind']=='gl_environment'}.values())
    dump(environment_file,environment)
    groups = defaultdict(list)
    errors = []
    resources = []
    starts = defaultdict(list)
    for row in samples:
        if row['measurement_kind']=='scenario' and row['name']=='begin':
            starts[row['scene']].append(row['timestamp_ns'])
    for row in samples:
        if row.get('status') in ('skipped','error'):
            errors.append({key:row.get(key) for key in ('scene','route','name','status','reason')})
        if 'value' in row:
            visit=bisect_right(starts.get(row['scene'],()),row['timestamp_ns'])
            temperature='first' if visit==1 else 'repeat' if visit>1 else ''
            group = tuple(row.get(key,'') for key in ('scene','route','name','measurement_kind','source','phase','unit'))+(temperature,)
            groups[group].append(row['value'])
        if row['measurement_kind']=='os_process_resources':
            resources.append(row)
    for row in manifest['captures']:
        if row.get('status') in ('skipped','error'):
            errors.append({'scene':row['key'], 'status':row['status'], 'reason':row.get('reason',''),**({'memory_budget':row['memory_budget']} if 'memory_budget' in row else {})})
    if rejected:
        errors.append({'name':'samples', 'status':'error','reason':f'Повреждённых строк: {rejected}.'})
    if manifest['performance'].get('writer_error'):
        errors.append({'name':'writer','status':'error','reason':manifest['performance']['writer_error']})
    if not groups:
        errors.append({'name':'samples', 'status':'error','reason':'Нет числовых измерений.'})
    status = 'error' if not groups else manifest['status']
    if status == 'complete' and any(e['status']=='error' for e in errors):
        status = 'complete_with_errors'
    aggregations = [{'scene':k[0], 'route':k[1], 'name':k[2], 'measurement_kind':k[3],
                     'source':k[4], 'phase':k[5], 'unit':k[6], 'visit':k[7], **stats(v)} for k,v in groups.items()]
    durations = [r for r in aggregations if r['unit']=='ms']
    # First Show is a milestone since process entry, not the work required
    # to open a dialog hundreds of seconds later in the scripted tour.
    ranked = [r for r in durations if r['phase']!='first_show' or r['name']=='MainWindow']
    longest = max((r['max'] for r in durations if r['name']=='timer_drift'), default=None)
    summary = {'schema':1, 'status':status, 'samples':len(samples), 'rejected':rejected,
               'dropped':manifest['performance'].get('dropped'), 'errors':sum(e['status']=='error' for e in errors),
               'skips':sum(e['status']=='skipped' for e in errors), 'longest_event_loop_delay_ms':longest,
               'peak_sampled_rss_bytes':max((r['rss_bytes'] for r in resources), default=None),
               'scientific_validation':False, 'physical_present':'not_measured', 'aggregations':aggregations,
               'comparison':compare(None, environment)}
    dump(profile/'summary.json',summary)
    dump(profile/'errors.json',errors)
    def csv_rows(name, columns, records):
        with (profile/name).open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=columns, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(records)
    csv_rows('scenarios.csv',('scene','route','name','measurement_kind','source','phase','unit','visit','n','p50','p90','p95','p99','max','mean','stddev','status','reason'),
             [dict(r,status='measured') for r in aggregations]+errors)
    csv_rows('resources.csv',('timestamp_ns','scene','pid','source','rss_bytes','tree_rss_bytes','private_bytes','system_available_bytes','windows_commit_available_bytes','cpu_process_pct','cpu_system_pct','threads'),resources)
    csv_rows('child_processes.csv',('timestamp_ns','scene','route','pid','name','rss_bytes','private_bytes','cpu_pct','cpu_time_s','threads'),
             [dict(child,timestamp_ns=r['timestamp_ns'],scene=r['scene'],route=r['route']) for r in resources for child in r.get('children',[])])
    esc = lambda text: html.escape(str(text), quote=True)
    image = {row['key']:row['file'] for row in manifest['captures'] if row['status']=='captured'}
    def scene_cell(scene):
        return f'<a href="../{esc(image[scene])}">{esc(scene)}</a>' if scene in image else esc(scene)
    def fmt(value):
        return '—' if value is None else f'{value:.3f}'
    body = ['<!doctype html><html lang="ru"><meta charset="utf-8"><title>FGLab · Производительность</title>',
            '<style>body{font:15px system-ui;background:#151c27;color:#eef2f8;margin:2rem}a{color:#a5cbff}td,th{padding:5px 12px;text-align:left}tr:nth-child(even){background:#202b3b}svg{background:#202b3b;max-width:100%}</style>',
            f'<h1>Производительность · {esc(environment.get("preset",""))}</h1><p>Статус: {esc(status)} · измерений: {len(samples)} · пропусков: {summary["skips"]} · ошибок: {summary["errors"]}</p>',
            '<p>Таймеры, события Qt Paint, CPU-работа OpenGL и QtAgg измеряются отдельно. Физическая презентация кадра не измерялась.</p>',
            f'<p>Среда: {esc(environment.get("os"))} · {esc(environment.get("qt_platform"))} · {esc(environment.get("dataset",{}).get("kind"))} · максимальная задержка таймера {fmt(longest)} мс.</p>',
            '<p><a href="../index.html">Снимки</a> · <a href="samples.jsonl">Сырые данные</a> · <a href="scenarios.csv">Распределения CSV</a> · <a href="resources.csv">Ресурсы CSV</a> · <a href="child_processes.csv">Дочерние процессы CSV</a> · <a href="environment.json">Окружение</a> · <a href="errors.json">Ошибки и пропуски</a></p>']
    if resources:
        values = [r['rss_bytes']/1048576 for r in resources]
        low, high = min(values), max(values)
        points = ' '.join(f'{12+596*i/max(1,len(values)-1):.1f},{86-72*(v-low)/max(1,high-low):.1f}' for i,v in enumerate(values))
        body.append(f'<h2>Память процесса · RSS {low:.1f}–{high:.1f} МиБ</h2><svg width="620" height="100" viewBox="0 0 620 100"><polyline fill="none" stroke="#7ad7cd" stroke-width="2" points="{points}"/></svg>')
    body.append('<h2>Наиболее долгие операции</h2><table><tr><th>Сцена</th><th>Операция / фаза</th><th>n</th><th>p50, мс</th><th>p95, мс</th><th>max, мс</th></tr>')
    for row in sorted(ranked,key=lambda r:r['max'],reverse=True)[:35]:
        body.append(f'<tr><td>{scene_cell(row["scene"])}</td><td>{esc(row["name"])} · {esc(row["phase"])}</td><td>{row["n"]}</td><td>{fmt(row["p50"])}</td><td>{fmt(row["p95"])}</td><td>{fmt(row["max"])}</td></tr>')
    body.append('</table><h2>Хронология медленных событий</h2><ol>')
    slow = sorted((r for r in samples if r.get('unit')=='ms' and (r.get('phase')!='first_show' or r['name']=='MainWindow')),key=lambda r:r['value'],reverse=True)[:20]
    for row in sorted(slow, key=lambda r:r['timestamp_ns']):
        body.append(f'<li>+{row["timestamp_ns"]/1e9:.3f} с · {scene_cell(row["scene"])} · {esc(row["name"])} · {row["value"]:.2f} мс</li>')
    body.append(f'</ol><p>Сравнение: {esc(summary["comparison"]["reason"])}</p></html>')
    (profile/'report.html').write_text(''.join(body),encoding='utf-8')
    return summary


def compare_sessions(baseline_dir, current_dir, output):
    def read(directory,name):
        path=Path(directory)
        if (path/'performance').is_dir():
            path=path/'performance'
        return json.loads((path/name).read_text(encoding='utf-8'))
    baseline=read(baseline_dir,'environment.json')
    current=read(current_dir,'environment.json')
    result=compare(baseline,current)
    before=read(baseline_dir,'summary.json')
    after=read(current_dir,'summary.json')
    if before['status']!='complete' or after['status']!='complete':
        result.update(status='invalid_comparison',reason='Один из профилей неполный или содержит ошибки.')
    rows=[]
    if result['status']=='compatible':
        fields=('scene','route','name','measurement_kind','source','phase','unit','visit')
        index={tuple(r.get(k,'') for k in fields):r for r in before['aggregations']}
        for right in after['aggregations']:
            key=tuple(right.get(k,'') for k in fields)
            left=index.get(key)
            if left is not None:
                rows.append(dict(zip(fields,key))|{'n_before':left['n'],'n_after':right['n'],
                            'p50_before':left['p50'],'p50_after':right['p50'],
                            'p95_before':left['p95'],'p95_after':right['p95']})
        result['reason']='Один профиль на версию не определяет статистически надёжное ускорение.'
    result.update(schema=1,baseline=baseline['fglab_version'],current=current['fglab_version'],pairs=rows)
    output=Path(output)
    dump(output,result)
    escape=lambda value:html.escape(str(value),quote=True)
    def formatted(value):
        return '—' if value is None else f'{value:.3f}'
    table=['<table><thead><tr><th>Сцена</th><th>Метрика</th><th>Вход</th><th>Ед.</th><th>n до / после</th><th>p50 до / после</th><th>p95 до / после</th></tr></thead><tbody>']
    for r in rows:
        cells=(r['scene'],r['name']+' · '+r['phase'],r['visit'],r['unit'],
               f"{r['n_before']} / {r['n_after']}",
               formatted(r['p50_before'])+' / '+formatted(r['p50_after']),
               formatted(r['p95_before'])+' / '+formatted(r['p95_after']))
        table.append('<tr>'+''.join('<td>'+escape(v)+'</td>' for v in cells)+'</tr>')
    table.append('</tbody></table>')
    page='<!doctype html><html lang="ru"><meta charset="utf-8"><title>FGLab · Сравнение</title><style>body{font:14px system-ui;margin:2rem}td,th{padding:.3em 1em;text-align:left}tr:nth-child(even){background:#eef4f6}</style>'
    page+=f'<h1>FGLab {escape(result["baseline"])} → {escape(result["current"])}</h1><p>{escape(result["status"])} · {escape(result["reason"])}</p>'
    if result.get('differences'):
        page+='<p>Различаются: '+escape(', '.join(result['differences']))+'</p>'
    if rows:
        page+=''.join(table)
    output.with_suffix('.html').write_text(page+'</html>',encoding='utf-8')
    return result

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Сравнить два отчёта FGLab с одинаковыми условиями')
    parser.add_argument('baseline')
    parser.add_argument('current')
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    result=compare_sessions(args.baseline,args.current,args.output)
    print(result['status'],len(result['pairs']))
