#!/usr/bin/env python3
"""Preflight for the bundled site.json format. Never alters the input."""
import argparse
import collections
import json
import math
import sys
from pathlib import Path


def require(test, message):
    if not test:
        raise ValueError(message)


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def label(x):
    return isinstance(x, str) and bool(x.strip())


def unique_pairs(rows):
    obj = {}
    for k, v in rows:
        require(k not in obj, f"重复 JSON 字段 {k}")
        obj[k] = v
    return obj


def ring(seq, where):
    require(isinstance(seq, list) and len(seq) >= 3, f"{where} 至少需要 3 个顶点")
    for p in seq:
        require(isinstance(p, list) and len(p)==2 and all(map(number,p)),f"{where} 需要有限数值 [x,z]")
    require(len(set(map(tuple,seq)))==len(seq), f"{where} 存在重复顶点，环由程序闭合")
    x,z = seq[0]
    area2 = sum((a-x)*(d-z)-(b-z)*(c-x) for (a,b),(c,d) in zip(seq,seq[1:]+seq[:1]))
    require(math.isfinite(area2) and abs(area2)>0, f"{where} 零面积或坐标溢出")


def poly(obj, where, geometry):
    require(isinstance(obj,dict) and isinstance(obj.get('holes'),list), f"{where} 需要 outer 和 holes")
    ring(obj.get('outer'),where+'.outer')
    for j, hole in enumerate(obj['holes']):
        ring(hole,f"{where}.holes[{j}]")
    if geometry:
        from shapely.geometry import Polygon
        from shapely.validation import explain_validity
        shape = Polygon(obj['outer'],obj['holes'])
        require(shape.is_valid,f"{where} 拓扑无效 {explain_validity(shape)}")
        return shape


def audit(site,geometry=False):
    require(isinstance(site,dict) and label(site.get('title')),"需要非空 title")
    require(site.get('unit') in ('m','model'),"unit 用 m 或 model")
    for key in ('boundary','water','roads','buildings','trees','sources'):
        require(isinstance(site.get(key),list),f"{key} 应为数组")
    require(site['boundary'],"缺少场地边界")
    layers = {k:[poly(o,f"{k}[{i}]",geometry) for i,o in enumerate(site[k])]
              for k in ('boundary','water','roads')}
    if geometry:
        from shapely.geometry import Point
        from shapely.ops import unary_union
        region,water,roads = (unary_union(layers[k]) for k in ('boundary','water','roads'))
    warnings,ids,sources,used=[],set(),set(),set()
    counts=collections.Counter()
    for row in site['sources']:
        require(isinstance(row,dict) and label(row.get('id')) and label(row.get('ref')),"来源需 id 与 ref")
        require(row['id'] not in sources, f"来源 id 重复 {row['id']}")
        sources.add(row['id'])
    bases=[]
    for i,b in enumerate(site['buildings']):
        require(isinstance(b,dict) and label(b.get('id')),f"buildings[{i}] 缺少字符串 id")
        uid=b['id']
        require(uid not in ids,f"建筑 id 重复 {uid}")
        ids.add(uid)
        require(label(b.get('name')) and label(b.get('note')),f"{uid} 需要名称与依据说明")
        require(number(b.get('height')) and b['height']>0,f"{uid} height 需为有限正数")
        require(b.get('level') in ('实拍','同组','文字','待核'),f"{uid} 证据等级无效")
        counts[b['level']]+=1
        links=b.get('sourceIds')
        require(isinstance(links,list) and all(label(s) and s in sources for s in links),f"{uid} 来源编号没有对应记录")
        require(links or b['level']=='待核',f"{uid} 有证据等级却无来源")
        used.update(links)
        top=base=poly(b,uid,geometry)
        if 'base' in b or 'clearance' in b:
            require(isinstance(b.get('base'),list) and b['base'] and number(b.get('clearance'))
                    and 0 < b['clearance'] < b['height'],f"{uid} 架空需非空 base 并满足 0 < clearance < height")
            feet=[poly(p,f"{uid}.base[{j}]",geometry) for j,p in enumerate(b['base'])]
            if geometry:
                base=unary_union(feet)
                require(top.covers(base),f"{uid} 接地面超出上层轮廓，请拆分体块")
        if geometry:
            if not region.covers(top):
                warnings.append(f"{uid} 超出场地边界")
            for other,foot in [('道路',roads),('水域',water)]:
                if base.intersection(foot).area>0:
                    warnings.append(f"{uid} 接地面与{other}重叠")
            for other,foot in bases:
                if base.intersects(foot) and base.intersection(foot).area>0:
                    warnings.append(f"{uid} 接地面与 {other} 重叠")
            bases.append((uid,base))
    for i,t in enumerate(site['trees']):
        require(isinstance(t,dict) and all(number(t.get(k)) for k in ('x','z','height')) and t['height']>0,
                f"trees[{i}] 需有限 x、z 与正 height")
        if geometry:
            p=Point(t['x'],t['z'])
            if not region.covers(p) or any(o.covers(p) for o in [roads,water]) or any(o.covers(p) for _,o in bases):
                warnings.append(f"trees[{i}] 树干中心越界或落在接地面、道路、水域内")
    if geometry and roads.intersection(water).area>0:
        warnings.append("道路跨水，复核桥面、坡道以及水面与通行高度")
    if sources-used:
        warnings.append("未被建筑引用的来源 "+', '.join(sorted(sources-used)))
    if not geometry:
        warnings.append("未运行拓扑及重叠检查，安装 Shapely 2 后可加 --geometry")
    return dict(title=site['title'],unit=site['unit'],footprints=len(ids),evidence=dict(counts),
                trees=len(site['trees']),topology=geometry,review=warnings)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('path',type=Path)
    ap.add_argument('--geometry',action='store_true',help='用 Shapely 检查平面拓扑与重叠')
    args=ap.parse_args()
    try:
        data=json.loads(args.path.read_text('utf-8-sig'),object_pairs_hook=unique_pairs)
        print(json.dumps(audit(data,args.geometry),ensure_ascii=False,indent=2))
    except ImportError as e:
        sys.exit(f"几何模式需要 Shapely 2，未执行 · {e}")
    except (OSError,ValueError,OverflowError) as e:
        sys.exit(f"校验失败 · {e}")
