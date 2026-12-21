#!/usr/bin/env python3
"""Fit a planar similarity transform, with check points kept out of the fit."""
import argparse
import csv
import json
import math
import statistics
import sys


def read(path, controls, sign):
    required = ["id", "u", "v"] + (["x", "z", "role"] if controls else [])
    seen = set()
    with open(path, encoding="utf-8-sig", newline="") as f:
        data = csv.DictReader(f)
        if not set(required).issubset(data.fieldnames or []):
            raise ValueError(f"{path} 缺少列，需 {','.join(required)}")
        for line, row in enumerate(data, 2):
            if any(not (row[k] or "").strip() for k in required):
                raise ValueError(f"{path} 第 {line} 行字段为空")
            name = row["id"].strip()
            if name in seen:
                raise ValueError(f"重复 id {name}")
            seen.add(name)
            role = row["role"].strip() if controls else "point"
            if controls and role not in ("fit", "check"):
                raise ValueError("role 只接受 fit 或 check")
            nums = [float(row[k]) for k in required if k in ("u", "v", "x", "z")]
            if not all(map(math.isfinite, nums)):
                raise ValueError(f"{name} 坐标非有限数")
            yield name, complex(nums[0], sign * nums[1]), complex(*nums[2:]), role


def fit(rows):
    if len(rows) < 2:
        raise ValueError("至少需要两个不同的拟合点")
    uc = sum(r[1] for r in rows) / len(rows)
    xc = sum(r[2] for r in rows) / len(rows)
    norm = sum(abs(r[1] - uc)**2 for r in rows)
    if norm <= 0:
        raise ValueError("拟合点重合")
    a = sum((p - uc).conjugate() * (q - xc) for _, p, q, _ in rows) / norm
    if abs(a) == 0:
        raise ValueError("尺度退化，检查目标点及图面轴向")
    return a, xc - a * uc


def stats(res):
    if not res:
        return None
    values = list(res.values())
    return {"n":len(res), "rmse":math.sqrt(sum(x*x for x in values)/len(values)),
            "median":statistics.median(values), "max":max(values), "by_id":res}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("controls", help="UTF-8 CSV, id,u,v,x,z,role")
    ap.add_argument("--v-up", action="store_true", help="源图 v 朝上时先翻转 v")
    ap.add_argument("--points", help="额外待变换点，UTF-8 CSV, id,u,v")
    ap.add_argument("--max-error", type=float, help="独立检查点最大允许误差，目标坐标单位")
    args = ap.parse_args()
    sign = -1 if args.v_up else 1
    rows = list(read(args.controls, True, sign))
    train = [r for r in rows if r[3] == 'fit']
    test = [r for r in rows if r[3] == 'check']
    for k in (1,2):
        if len({r[k] for r in rows}) < len(rows):
            raise ValueError("控制点或目标点重复，不能用重复点独立验收")
    if args.max_error is not None:
        if not test or not math.isfinite(args.max_error) or args.max_error < 0:
            raise ValueError("--max-error 需要独立 check 点和有限非负限值")
    a, b = fit(train)
    err = lambda group: stats({i:abs(p*a + b - q) for i,p,q,_ in group})
    # Matrix accepts the original (u,v), including the optional sign change.
    result = {"matrix":[[a.real,-sign*a.imag,b.real],[a.imag,sign*a.real,b.imag]],
              "source_v":"up" if args.v_up else "down", "scale":abs(a),
              "rotation_deg_after_axis_fix":math.degrees(math.atan2(a.imag, a.real)),
              "fit":err(train),"check":err(test),"leave_one_out":None,"warnings":[]}
    warnings = result["warnings"]
    if not test:
        warnings.append("无独立检查点，未验证外部精度")
    if len(train) < 3:
        warnings.append("仅两点拟合，无法检验镜像或局部变形")
    else:
        p0 = train[0][1]
        v = max((p-p0 for _,p,_,_ in train),key=abs)
        if max(abs(((r[1]-p0)/v).imag) for r in train)<.03:
            warnings.append("拟合点近似共线，增加横向分布的锚点")
        loo = {}
        for j,(i,p,q,_) in enumerate(train):
            aj,bj = fit(train[:j]+train[j+1:])
            loo[i] = abs(aj*p+bj-q)
        result["leave_one_out"] = stats(loo)
    if args.points:
        result["mapped"] = {i:[w.real,w.imag] for i,p,_,_ in read(args.points,False,sign)
                            for w in [a*p+b]}
    failed = args.max_error is not None and result["check"]["max"] > args.max_error and not math.isclose(result["check"]["max"], args.max_error, rel_tol=1e-12, abs_tol=1e-12)
    if args.max_error is not None:
        result.update(max_allowed=args.max_error,within_limit=not failed)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 1 if failed else 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (OSError,ValueError,OverflowError,csv.Error) as exc:
        sys.exit(f"配准失败 · {exc}")
