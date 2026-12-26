"""Generate an offline status snapshot without any global service or embedded private references."""
import html
import os
from pathlib import Path
from urllib.parse import quote

from evidence import local


def write(root,state,summary,out):
    esc=lambda s:html.escape(str(s),quote=True)
    brief=state['contract']['brief']
    names=dict(reference='参考与授权',device='设备检查',layout='比例与机位',asset='工程与几何',
               material='中性光材质',motion='运动与接触',lighting='试渲与预算',pilot='批渲前评审',
               output='输出解码',review='最终复验',approval='委托人确认')
    rows=[]
    for stage,row in summary['stages'].items():
        status=row['status']
        kind=('good' if status in ('CHECKED','LOCAL_REVIEW') else
              'bad' if status in ('FAILED','UNVERIFIED') else '')
        rows.append(f'<tr><td>{names[stage]}</td><td class="{kind}">{esc(status)}</td><td>{esc(row["reason"])}</td></tr>')
    figures=[]
    for name,title in [('layout','比例与机位'),('neutral','中性光'),('trial','原机位'),('holdout','保留样本'),('final','输出')]:
        try:
            file=local(root,brief['files'][name])
        except ValueError:
            continue
        if file.suffix.lower() in ('.png','.jpg','.webp','.jpeg','.mp4','.mov'):
            url=esc(quote(os.path.relpath(file,out.parent)))
            item=(f'<video controls preload="none" src="{url}"></video>' if file.suffix.lower() in ('.mp4','.mov')
                  else f'<a href="{url}"><img src="{url}" alt="{title}"></a>')
            figures.append(f'<figure>{item}<figcaption>{title}</figcaption></figure>')
    items=[]
    for e in reversed(state['history']):
        meter=e.get('meter') or e.get('record',{}).get('meter') or {}
        timing=''
        if meter:
            rss=meter.get('peak_rss_bytes')
            timing=f" · {meter['wall_s']:.2f} s"+(f" · RSS {rss/1048576:.1f} MiB" if rss else '')
        items.append(f'<li>{esc(e["time"])} · {names[e["stage"]]} · {esc(e["status"])}{timing}<br>{esc(e["reason"])}</li>')
    doc="""<!doctype html><html lang=zh-CN><meta charset=utf-8>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; media-src 'self' file:; style-src 'unsafe-inline'">
<title>Astra · 进度快照</title><style>
body{max-width:1024px;margin:auto;padding:32px 4%;background:#11191d;color:#edeee9;font:15px/1.65 system-ui;overflow-wrap:anywhere}
small,.good{color:#9be4c8}.bad{color:#ffa480}h1{margin:10px 0}td{padding:12px 6px;border-bottom:1px solid #314247}
table{width:100%;border-collapse:collapse}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:12px}
figure{margin:0}img,video{width:100%}li{margin:10px 0}code{color:#b8cacf}</style>
<small>ASTRA 4.0　/　制作快照　/　预览，未核实外部签署</small>"""
    doc+=f'<h1>{esc(brief["id"])} · {esc(brief["domain"])}</h1>'
    doc+='<p>待处理　'+('　'.join(names[k] for k in summary['next']) or '核验外部签署后单独发布')+'</p>'
    doc+='<section>'+''.join(figures)+'</section><table>'+''.join(rows)+'</table>'
    doc+='<h2>验收要求</h2><ul>'+''.join(f'<li>{esc(k)}　{esc(v)}</li>' for k,v in brief['requirements'].items())+'</ul>'
    if summary['tasks']:
        doc+='<h2>待复查</h2><ul>'
        for item in summary['tasks']:
            doc+='<li>'+esc(' · '.join(item[k] for k in ('reviewer','area','observation','fix')))+'</li>'
        doc+='</ul>'
    doc+='<h2>执行与返工记录</h2><ol>'+''.join(items)+'</ol><code>'+esc(summary['pin'])+'</code></html>'
    with out.open('x',encoding='utf-8') as f:
        f.write(doc)
