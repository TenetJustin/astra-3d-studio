"""Local fixture signatures are test-only. No account, network, or project keys needed."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

from PIL import Image
S=Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(S))
import workflow as w
from evidence import digest, image, movie, motion
from delivery import publish
from experience import find, record
from requirements import validate, load
from resource_plan import advise
from progress import write


def pic(path,value):
    im=Image.new('RGB',(24,18),(value,50,60))
    im.putpixel((3,2),(255,255,255))
    im.save(path)


class Workflow(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.out=Path(d.name)
        self.p=self.out/'project'
        self.b=load(S.parent/'assets/workflow/brief.json')
        self.b.update(size=[24,18],budget=dict(memoryGiB=8,reserveGiB=1,seconds=120,diskGiB=.0001))
        self.b['files']['dependencies']=['wood.map']
        self.b['files']['extras']=['make.py']
        self.b['approver']='client'
        self.s=w.start(self.p,self.b)
        self.pin=self.s['pin']
        self.trust=self.out/'trusted'
        self.archive=self.out/'output.zip'
        self.device=dict(platform=w.preflight.platform.system(),arch=w.preflight.platform.machine())
        patch=mock.patch.object(w.preflight,'check',return_value=self.device)
        patch.start()
        self.addCleanup(patch.stop)

    def go(self,stage,argv=()):
        return w.advance(self.p,self.s,stage,'inspected '+stage,argv)

    def assets(self):
        for k,n in enumerate(('ref.jpg','layout.png','neutral.png','alternate.png','final.png')):
            pic(self.p/n,10*k+10)
        for n in ('wood.map','work.blend','make.py'):
            (self.p/n).write_text('test '+n)
        w.save(self.p/'audit.json',dict(inputs={n:digest(self.p/n) for n in ('wood.map','work.blend')},
               tool='fixture',geometry={'faces':12},camera={'lens':45},materials={'used':2},
               errors=[],warnings=[]))
        for name in ('device','reference','layout','asset','material'):
            self.go(name)

    def pilot(self):
        self.assets()
        pic(self.p/'standin.png',87)
        self.go('lighting',[sys.executable,'-c','import shutil; shutil.copyfile("standin.png","pilot.png");shutil.copyfile("alternate.png","holdout.png")'])

    def ballot(self,stage,sign=False,fail=None):
        reviewer='client' if stage=='approval' else 'critic'
        dest=self.out/stage
        w.templates(self.p,self.s,stage,dest)
        path=self.p/'reviews'/(stage+'-'+reviewer+'.json')
        path.parent.mkdir(exist_ok=True)
        row=load(dest/path.name)
        row['limitations']='Synthetic test only'
        for k,v in row['decisions'].items():
            v.update(area='edge',observation='fixture',result=fail or 'pass',fix='adjust edge')
        w.save(path,row)
        if sign:
            subprocess.run(['ssh-keygen','-Y','sign','-n','astra-v4','-f',self.out/reviewer,path],
                           check=True,capture_output=True)
        return path

    def whole(self,signed=False):
        self.pilot()
        if signed:
            lines=[]
            for name in ('artist','client','critic'):
                subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',self.out/name],check=True)
                lines.append(name+' '+(self.out/(name+'.pub')).read_text())
            self.trust.write_text(''.join(lines))
        for stage in ('pilot','output','review','approval'):
            if stage!='output':
                self.ballot(stage,signed)
            self.assertTrue(self.go(stage))

    def deliver(self):
        publish(self.p,self.pin,self.trust,self.archive)

    def test_brief(self):
        for k,v in [('reviewers',['artist']),('reviewers',['client']),('size',[1,False]),
                    ('requirements',{}),('references',[]),('intent','auto')]:
            with self.subTest(field=k),self.assertRaises(ValueError):
                validate(dict(self.b,**{k:v}))

    def test_reference_source(self):
        b=copy.deepcopy(self.b)
        b['references'][0]['kind']='study'
        with self.assertRaises(ValueError):
            validate(b)
        validate(dict(b,intent='design'))

    def test_paths(self):
        for name in ('../secret','/file','file/../../escape','wood.map','.astra-v4.json','c:\\foo'):
            with self.assertRaises(ValueError):
                validate(dict(self.b,files={**self.b['files'],'source':name}))

    def test_symlink(self):
        pic(self.out/'private.png',2)
        (self.p/'ref.jpg').symlink_to(self.out/'private.png')
        with self.assertRaises(ValueError):
            self.go('reference')

    def test_cannot_jump(self):
        with self.assertRaises(ValueError):
            self.go('output',[sys.executable,'-c','open("bad","w").close()'])
        self.assertFalse((self.p/'bad').exists())

    def test_tampered_contract(self):
        self.s['contract']['brief']['size']=[42,42]
        w.save(self.p/w.STATE,self.s,True)
        with self.assertRaises(ValueError):
            w.read(self.p)

    def test_bad_layout(self):
        self.go('device')
        pic(self.p/'ref.jpg',1)
        self.go('reference')
        (self.p/'layout.png').write_text('success')
        with self.assertRaises(OSError):
            self.go('layout')
        self.assertEqual(w.summary(self.p,w.read(self.p))['stages']['layout']['status'],'FAILED')

    def test_reused(self):
        self.assets()
        shutil.copyfile(self.p/'layout.png',self.p/'neutral.png')
        with self.assertRaises(ValueError):
            self.go('material')

    def test_missing_approval(self):
        self.whole()
        (self.p/'reviews/approval-client.json').unlink()
        valid,_=w.inspect(self.p,self.s)
        self.assertIn('review',valid)
        self.assertNotIn('approval',valid)

    def test_unapproved_external_batch(self):
        self.pilot()
        self.ballot('pilot')
        self.go('pilot')
        self.trust.write_text('artist ssh-ed25519 key-a\ncritic ssh-ed25519 key-b\nclient ssh-ed25519 key-c\n')
        with self.assertRaises(ValueError):
            w.advance(self.p,self.s,'output','not signed',
                      [sys.executable,'-c','open("shouldnotrun","w").close()'],self.trust,self.pin)
        self.assertFalse((self.p/'shouldnotrun').exists())

    def test_change_texture(self):
        self.whole()
        (self.p/'wood.map').write_text('new')
        valid,rows=w.inspect(self.p,w.read(self.p))
        self.assertEqual(set(valid),{'device','reference','layout'})
        self.assertEqual(rows['approval']['status'],'BLOCKED')
        with self.assertRaises(ValueError):
            self.go('asset')

    def test_missing_reference(self):
        self.whole()
        (self.p/'ref.jpg').unlink()
        self.assertEqual(set(w.inspect(self.p,w.read(self.p))[0]),{'device'})

    def test_failed_measurement(self):
        self.assets()
        with self.assertRaises(ValueError):
            self.go('lighting',[sys.executable,'-c','raise SystemExit(6)'])
        self.assertEqual(self.s['history'][-1]['meter']['returncode'],6)
        self.assertNotIn('lighting',self.s['records'])

    def test_fake_meter(self):
        self.assets()
        pic(self.p/'pilot.png',90)
        with self.assertRaises(ValueError):
            self.go('lighting',[sys.executable,'-c','pass'])

    def test_unverified_or_return_blocks(self):
        self.pilot()
        self.ballot('pilot',fail='unverified')
        self.assertFalse(self.go('pilot'))
        self.assertIn('adjust edge',self.s['history'][-1]['reason'])
        with self.assertRaises(ValueError):
            self.go('output')

    def test_revisit(self):
        self.whole()
        w.reset(self.s,'review',reopen=True)
        with self.assertRaisesRegex(ValueError,'stale'):
            self.go('review')

    def test_stale_holdout(self):
        self.assets()
        pic(self.p/'holdout.png',90)
        with self.assertRaisesRegex(ValueError,'holdout'):
            self.go('lighting',[sys.executable,'-c','pass'])

    def test_feedback_retention(self):
        with self.assertRaises(ValueError):
            w.rework(self.p,self.s,'material')
        self.pilot()
        self.ballot('pilot',fail='return')
        self.assertFalse(self.go('pilot'))
        w.rework(self.p,self.s,'material')
        self.go('material')
        self.assertEqual(len(w.summary(self.p,self.s)['tasks']),3)
        self.assertNotIn('lighting',self.s['records'])
        self.assertIn('asset',self.s['records'])

    def test_review_identity(self):
        self.pilot()
        path=self.ballot('pilot')
        row=load(path)
        for k,v in [('reviewer','artist'),('binding','old'),('decisions',{})]:
            w.save(path,dict(row,**{k:v}),True)
            with self.assertRaises(ValueError):
                self.go('pilot')

    def test_change_output(self):
        self.whole()
        pic(self.p/'final.png',117)
        valid,_=w.inspect(self.p,self.s)
        self.assertIn('pilot',valid)
        self.assertNotIn('output',valid)
        self.go('output')
        with self.assertRaisesRegex(ValueError,'stale'):
            self.go('review')

    def test_html_and_library(self):
        self.whole()
        s=w.summary(self.p,self.s)
        self.assertEqual(s['status'],'PREVIEW')
        s['stages']['pilot']['reason']='<img onerror="x">'
        write(self.p,self.s,s,self.p/'view.html')
        self.assertNotIn('<img onerror',(self.p/'view.html').read_text())
        library=self.out/'lib'
        record(self.p,library,['glass'],'test')
        self.assertEqual(find(library,['glass'])[0]['status'],'unverified')
        self.assertFalse(find(library,['steel']))

    @unittest.skipUnless(shutil.which('ssh-keygen'),'needs openssh')
    def test_sign_and_reject_tampering(self):
        self.whole(True)
        with self.assertRaises(ValueError):
            publish(self.p,'abc',self.trust,self.archive)
        self.deliver()
        with zipfile.ZipFile(self.archive) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(json.loads(z.read('release.json'))['status'],'APPROVED')
            self.assertNotIn('work/ref.jpg',z.namelist())
            self.assertEqual(z.read('work/wood.map'),b'test wood.map')
        self.archive=self.out/'other.zip'
        sig=self.p/'reviews'/'approval-client.json.sig'
        original=sig.read_bytes()
        sig.write_text('corrupt')
        with self.assertRaises(ValueError):
            self.deliver()
        sig.write_bytes(original)
        (self.p/'work.blend').write_text('tampered')
        with self.assertRaises(ValueError):
            self.deliver()
        self.assertFalse(self.archive.exists())

    def test_reject_self_signature(self):
        self.whole()
        self.trust.write_text(''.join(f'{k} ssh-ed25519 same\n' for k in ('artist','client','critic')))
        with self.assertRaises(ValueError):
            self.deliver()

    def test_pressure(self):
        b=self.b['budget']
        meter=dict(wall_s=1,returncode=0,host={},peak_rss_bytes=100,disk_free=10**9)
        self.assertEqual(advise(b,self.device,meter)['action'],'WITHIN_ESTIMATE')
        for k,v in [('pressure',2),('swap_growth',2**30),('peak_rss_bytes',2**34),('disk_free',0)]:
            self.assertEqual(advise(b,self.device,dict(meter,**{k:v}))['action'],'REPLAN')
        self.assertEqual(advise(b,self.device,meter,500)['action'],'REPLAN')

    def test_trace(self):
        path=self.p/'trace.json'
        m=dict(fps=24,frames=4,maxJump=.5)
        data=dict(sourceSha256='same',fps=24,tracks={'heel':[[i,0,0,0] for i in range(4)]})
        w.save(path,data)
        self.assertEqual(motion(path,m,'same')['peaks']['heel'][0],0)
        for p in ([2,1,0,0],[1,0,0,0],[2,'NaN',1,0]):
            data['tracks']['heel'][2]=p
            w.save(path,data,True)
            with self.assertRaises(ValueError):
                motion(path,m,'same')

    @unittest.skipUnless(shutil.which('ffprobe') and shutil.which('ffmpeg'),'needs FFmpeg')
    def test_movie(self):
        v=self.p/'sample.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=64x48:r=12:d=1',
                        '-an','-c:v','mpeg4',v],check=True)
        cfg=dict(fps=12,frames=12,audio=False)
        self.assertEqual(movie(v,[64,48],cfg)['frames'],12)
        for args in (dict(frames=13),dict(audio=True),dict(fps=24)):
            with self.assertRaises(ValueError):
                movie(v,[64,48],dict(cfg,**args))
