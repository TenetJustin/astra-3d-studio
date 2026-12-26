"""Measure a foreground command and pressure while running it. No GPU/RSS equivalence."""
import os
import re
import shutil
import subprocess
import sys
import threading

from benchmark import execute, host
from requirements import positive, need

GIB=1024**3


def sysctl(name):
    try:
        return subprocess.check_output(['/usr/sbin/sysctl','-n',name],text=True,
                                       stderr=subprocess.DEVNULL,timeout=2).strip()
    except (OSError,subprocess.SubprocessError):
        return ''


def sample():
    pressure=swap=None
    if sys.platform=='darwin':
        value=sysctl('kern.memorystatus_vm_pressure_level')
        if value.isdigit():
            pressure=int(value)
        match=re.search(r'used\s*=\s*([\d.]+)([KMGT])',sysctl('vm.swapusage'))
        if match:
            swap=int(float(match[1])*1024**('KMGT'.index(match[2])+1))
    return pressure,swap


def run(argv, where):
    points=[sample()]
    stop=threading.Event()
    def monitor():
        while not stop.wait(2):
            points.append(sample())
    thread=threading.Thread(target=monitor,daemon=True)
    thread.start()
    try:
        old=os.getcwd()
        try:
            os.chdir(where)
            meter=execute(argv)
        finally:
            os.chdir(old)
    finally:
        stop.set()
        thread.join()
    points.append(sample())
    peak=max((p for p,_ in points if p is not None),default=None)
    first=points[0][1]
    growth=None if first is None else max(x-first for _,x in points if x is not None)
    return dict(meter, host=host(),disk_free=shutil.disk_usage(where).free,
                pressure=peak,swap_growth=growth,samples=len(points),
                scope='Foreground child RSS only. System swap/pressure on macOS where available.')


def advise(budget, device, meter, frames=1, measured_frames=1):
    need(positive(meter['wall_s']) and meter['returncode']==0 and
         type(measured_frames) is int and 1<=measured_frames<=frames, 'Invalid pilot measurement')
    total=budget['memoryGiB']*GIB
    if str(device.get('hw.memsize','')).isdigit():
        total=min(total,int(device['hw.memsize']))
    limit=meter['host'].get('memory.max')
    if str(limit).isdigit():
        total=min(total,int(limit))
    cap=int(total-budget['reserveGiB']*GIB)
    cost=meter['wall_s']*frames/measured_frames
    failures=[]
    unknown=[]
    rss=meter.get('peak_rss_bytes')
    if not positive(rss):
        unknown.append('child RSS unavailable')
    elif rss>cap:
        failures.append('RSS exceeds working budget: instance repetitions, stream caches and retest')
    if meter['disk_free']<budget['diskGiB']*GIB:
        failures.append('Insufficient disk headroom')
    if cost>budget['seconds']:
        failures.append('Pilot exceeds time allowance: reuse static work or renegotiate scope')
    if meter.get('pressure') is not None and meter['pressure']>=2:
        failures.append('System pressure warning: stop the batch and reduce concurrent work')
    if (meter.get('swap_growth') or 0)>256*1024**2:
        failures.append('System swap grew over 256 MiB during pilot: retest in isolation')
    if device.get('platform')=='Darwin' and (meter.get('pressure') is None or meter.get('swap_growth') is None):
        unknown.append('Missing macOS counters: inspect Activity Monitor before batch')
    return dict(action='REPLAN' if failures else ('CHECK' if unknown else 'WITHIN_ESTIMATE'),
                availableBytes=cap, estimateSeconds=cost, failures=failures, warnings=unknown,
                backendCandidate='METAL' if device.get('metal_detected') else 'CPU',
                renderProcesses=1, note='Pilot extrapolation includes startup. No device utilization claim.')
