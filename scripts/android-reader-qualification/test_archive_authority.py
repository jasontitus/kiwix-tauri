"""Host-only checks for signed fixture bytes, package authority, cancellation and route guards."""
import contextlib
import hashlib
import os
from pathlib import Path
import io
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
import zipfile

sys.dont_write_bytecode=True
from run import (Failure, Install, PKG, TEST, WindowInterrupted, Witnesses, await_observer,
                 observer_state, retained_snapshot, verify_embedded_fixture)

@contextlib.contextmanager
def interrupted():
    def stop(*_):raise Failure('cancelled')
    previous=signal.signal(signal.SIGHUP,stop)
    try:yield
    finally:signal.signal(signal.SIGHUP,previous)

class ShellCase(unittest.TestCase):
    def setUp(self):
        self.files=contextlib.ExitStack();self.addCleanup(self.files.close)
        self.base=Path(self.files.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.events=[]
    def record(self,event,**fields):self.events.append((event,fields))
    def names(self):return [e for e,_ in self.events]
    def shell(self,script,stdin=subprocess.DEVNULL,t=5,env=None):
        r=subprocess.run(['/bin/sh','-c',script],cwd=self.base,stdin=stdin,capture_output=True,timeout=t,env=env)
        if r.returncode:raise Failure('host shell guard refused')
        return r.stdout.decode().strip()

class SignedArchive(unittest.TestCase):
    data=b'\0real member bytes\xff\r\n'+bytes(range(256))
    def image(self,members,compression=zipfile.ZIP_STORED):
        stream=io.BytesIO()
        with warnings.catch_warnings(),zipfile.ZipFile(stream,'w',compression=compression) as apk:
            warnings.simplefilter('ignore',UserWarning)
            for name,data in members:apk.writestr(name,data)
        return stream
    def test_verified_bytes_must_be_the_unique_stored_provider_asset(self):
        asset='assets/fixture.zim';entry=(asset,self.data);sha=hashlib.sha256(self.data).hexdigest()
        verify_embedded_fixture(self.image([('classes.dex',b'dex'),entry]),sha)
        for members,method in (([entry],zipfile.ZIP_DEFLATED),([entry,entry],zipfile.ZIP_STORED),
                               ([(asset,b'X'*len(self.data))],zipfile.ZIP_STORED),
                               ([('unrelated/fixture.zim',self.data)],zipfile.ZIP_STORED)):
            with self.subTest(members=[name for name,_ in members],method=method),self.assertRaises(Failure):
                verify_embedded_fixture(self.image(members,method),sha)
        with self.assertRaises(Failure):verify_embedded_fixture(io.BytesIO(b'not an APK'),sha)

class RetainedBoundary(ShellCase):
    def setUp(self):
        super().setUp();self.binds=0;self.commands=[];self.marker=self.base/'pinned';self.marker.touch()
        self.route='test -f pinned'
    def bind(self):self.binds+=1
    def device(self,script,t=5):
        self.commands.append(script);return 0,self.shell(self.route+' && { '+script+'; }',t=t)
    def snapshot(self,check):return retained_snapshot(check,self.bind,self.device,self.route)
    def test_each_projection_and_final_state_are_guarded(self):
        value=self.snapshot(lambda shell:(shell('echo first'),shell('echo second; exit 0',t=2)))
        self.assertEqual(value,('first','second'));self.assertEqual(self.binds,5);self.assertEqual(self.commands[-1],':')
    def test_pre_route_failure_prevents_projection(self):
        self.marker.unlink()
        with self.assertRaises(Failure):self.snapshot(lambda shell:shell('touch observed'))
        self.assertFalse((self.base/'observed').exists())
    def test_projection_cannot_suppress_post_route_check(self):
        with self.assertRaises(Failure):self.snapshot(lambda shell:shell('echo state; rm pinned; exit 0'))
    def test_final_route_failure_rejects_previously_good_projection(self):
        def late_change(shell):
            value=shell('echo state');self.marker.unlink();return value
        with self.assertRaises(Failure):self.snapshot(late_change)

# A filesystem-backed PM protocol: exact arguments only, session bytes become
# installed bytes on commit. All ownership predicates execute unmodified.
PM=r'''pm() {
  case "$*" in
  "install-create --user 0 -R -t --pkg $pkg -S $size") test ! -e installed && test ! -e session && : >session && echo 'Success: created install session [83]';;
  "install-write -S $size 83 base.apk -") test -f session && cat >session && echo "Success: streamed $size bytes";;
  "install-commit 83") mv session installed && echo Success;;
  "install-abandon 83") test -f session && rm session && echo Success;;
  "path --user 0 $pkg") test -f installed && printf 'package:%s\n' "$path";;
  "list packages --user 0 --show-versioncode -U $pkg") test -f installed && printf 'package:%s.other versionCode:7 uid:15101\npackage:%s versionCode:%s uid:%s\n' "$pkg" "$pkg" "$version" "$uid";;
  "uninstall --user 0 --versionCode 7 $pkg") test "$version" = 7 && rm installed && echo Success;;
  *) return 2;;
  esac
}
sha256sum() { test "$1" = "$path" && shasum -a 256 installed; }
'''

class PackageAuthority(ShellCase):
    def setUp(self):
        super().setUp()
        self.source=self.base/'test.apk';self.source.write_bytes(b'original package\0')
        self.pkg=Install(TEST,self.source,hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.pkg.snapshot(self.files,self.base)
        self.env=dict(os.environ,pkg=TEST,size=str(self.pkg.size),uid='15100',version='7',path='/data/app/random/base.apk')
        self.installed=self.base/'installed';self.calls=[]
    def absent(self,pkg):
        self.assertEqual(pkg,TEST);return not self.installed.exists()
    def device(self,script,allow=False,**kwargs):
        self.calls.append(script)
        if 'stdin' in kwargs:self.assertEqual(self.names()[-1],'package-test-install-write-intent')
        return 0,self.shell(PM+script,env=self.env,**kwargs)
    def acquire(self,device=None):self.pkg.acquire(device or self.device,self.absent,self.record)
    def release(self):self.pkg.release(self.device,self.absent)
    def test_pinned_snapshot_and_version_qualified_uninstall(self):
        self.source.write_bytes(b'replaced after hash');self.acquire()
        self.assertEqual(self.installed.read_bytes(),b'original package\0')
        self.assertEqual(self.names(),['install-session-create-intent','install-session-acquired','package-test-install-write-intent','install-commit-intent','install-commit-acknowledged','installed-package-acquired'])
        self.assertEqual((self.pkg.path,self.pkg.uid,self.pkg.version),(self.env['path'],'15100','7'))
        self.release();self.assertTrue(self.absent(TEST));self.assertTrue(self.calls[-1].endswith(f'pm uninstall --user 0 --versionCode 7 {TEST}'))
    def test_preexisting_package_never_acquired(self):
        self.installed.touch()
        with self.assertRaises(Failure):self.acquire()
        with self.assertRaisesRegex(Failure,'not globally absent'):self.release()
        self.assertEqual(self.calls,[]);self.assertTrue(self.installed.exists())
    def test_unacknowledged_create_grants_no_abandon_and_no_target_test_flag(self):
        target=Install(PKG,self.source,self.pkg.sha);target.snapshot(self.files,self.base)
        def lost(script):
            self.assertEqual(script,f'pm install-create --user 0 -R --pkg {PKG} -S {target.size}')
            raise Failure('lost reply')
        with self.assertRaisesRegex(Failure,'lost reply'):target.acquire(lost,lambda _:True,self.record)
        with self.assertRaisesRegex(Failure,'creation unacknowledged'):target.release(self.device,lambda _:True)
        self.assertEqual(self.calls,[])
    def test_cancel_after_acknowledged_create_abandons_only_session(self):
        def cancel(script,**kwargs):
            out=self.device(script,**kwargs);os.kill(os.getpid(),signal.SIGHUP);return out
        with interrupted(),self.assertRaisesRegex(Failure,'cancelled'):self.acquire(cancel)
        self.assertEqual(self.names()[-1],'install-session-acquired');self.assertIsNone(self.pkg.path)
        self.release();self.assertEqual(self.calls[-1],'pm install-abandon 83');self.assertFalse((self.base/'session').exists())
    def test_cancel_after_acknowledged_commit_keeps_full_capability(self):
        def cancel(script,**kwargs):
            out=self.device(script,**kwargs)
            if script=='pm install-commit 83':os.kill(os.getpid(),signal.SIGHUP)
            return out
        with interrupted(),self.assertRaisesRegex(Failure,'cancelled'):self.acquire(cancel)
        self.assertEqual(self.names()[-1],'installed-package-acquired')
        self.release();self.assertFalse(self.installed.exists())
    def test_missing_commit_ack_never_adopts_matching_package(self):
        def lost(script,**kwargs):
            out=self.device(script,**kwargs)
            if script=='pm install-commit 83':raise Failure('lost reply')
            return out
        with self.assertRaisesRegex(Failure,'lost reply'):self.acquire(lost)
        calls=self.calls.copy()
        with self.assertRaisesRegex(Failure,'indeterminate'):self.release()
        self.assertEqual(self.calls,calls);self.assertTrue(self.installed.exists())
    def test_changed_path_uid_version_or_hash_refuses_removal(self):
        self.acquire()
        for key,new in (('path','/data/app/other/base.apk'),('version','8'),('uid','15101')):
            with self.subTest(key=key):
                orig=self.env[key];self.env[key]=new
                with self.assertRaises(Failure):self.release()
                self.assertTrue(self.installed.exists());self.env[key]=orig
        self.installed.write_bytes(b'replacement')
        with self.assertRaises(Failure):self.release()
        self.assertEqual(self.installed.read_bytes(),b'replacement')
    def test_interrupted_test_stream_records_real_signal_and_shared_offset(self):
        def partial(script,**kwargs):
            if 'stdin' not in kwargs:return self.device(script,**kwargs)
            self.assertEqual(self.names()[-1],'package-test-install-write-intent')
            # A distinct reader inherits the snapshot's seekable open description,
            # hands a proper prefix to the session and signals the actual test host.
            self.shell('dd bs=1 count=4 of=session 2>/dev/null && kill -TERM "$PPID"',stdin=kwargs['stdin'])
            self.fail('SIGTERM did not interrupt write')
        def stop(signum,_):raise WindowInterrupted(signum)
        old=signal.signal(signal.SIGTERM,stop)
        try:
            with self.assertRaises(WindowInterrupted):self.acquire(partial)
        finally:signal.signal(signal.SIGTERM,old)
        self.assertEqual(self.events[-1],('package-test-install-write-interrupted',dict(
            pkg=TEST,session='83',signal='SIGTERM',hostBytesRead=4,totalBytes=self.pkg.size)))
        self.assertEqual((self.base/'session').read_bytes(),self.source.read_bytes()[:4])
        self.release();self.assertTrue(self.absent(TEST));self.assertFalse((self.base/'session').exists())
        self.assertNotIn('install-commit-intent',self.names())

    def test_abandon_does_not_adopt_late_foreign_install(self):
        def conflict(script,**kwargs):
            if 'stdin' in kwargs:
                self.installed.write_bytes(b'foreign');raise Failure('interrupted')
            return self.device(script,**kwargs)
        with self.assertRaises(Failure):self.acquire(conflict)
        with self.assertRaisesRegex(Failure,'not globally absent'):self.release()
        self.assertFalse((self.base/'session').exists());self.assertEqual(self.installed.read_bytes(),b'foreign')
        self.assertEqual(self.calls[-1],'pm install-abandon 83')

class ObserverAuthority(ShellCase):
    def test_cold_arm_receipt_and_cleanup_state_precede_cancellable_launch(self):
        output=self.base/'armed'
        def record(line):
            with output.open('x') as f:
                f.write(line);os.kill(os.getpid(),signal.SIGHUP)
                f.flush();os.fsync(f.fileno())
        witness=Witnesses(record,False,launch_cold=lambda:self.fail('launch escaped cancellation'))
        self.assertFalse(witness.probe_armed)
        with interrupted(),self.assertRaisesRegex(Failure,'cancelled'):witness.line(b'STEP cold-armed')
        self.assertTrue(witness.probe_armed);self.assertEqual(output.read_text(),'STEP cold-armed')
    def test_launch_itself_is_cancellable(self):
        def launch():
            os.kill(os.getpid(),signal.SIGHUP);self.fail('launch incorrectly masked')
        witness=Witnesses(self.record,False,launch_cold=launch)
        with interrupted(),self.assertRaisesRegex(Failure,'cancelled'):witness.line(b'STEP cold-armed')
        self.assertTrue(witness.probe_armed);self.assertEqual(self.names(),['STEP cold-armed'])
    def test_absence_requires_no_diagnostic_and_explicit_no_match(self):
        script=observer_state('kq'+'b'*13)
        self.assertEqual(self.shell('pidof() { return 1; }; '+script),'absent')
        self.assertEqual(self.shell('pidof() { echo 123; }; '+script),'present')
        for body in ('return 127','echo denied >&2; return 1','echo "123 456"','return 0'):
            with self.subTest(body=body),self.assertRaises(Failure):self.shell('pidof() { '+body+'; }; '+script)
    def test_momentary_absence_cannot_clear_unacknowledged_launch(self):
        with self.assertRaises(Failure):await_observer(lambda:'absent',False,time.monotonic())
        with self.assertRaises(Failure):await_observer(lambda:'present',True,time.monotonic())
        await_observer(lambda:'absent',True,time.monotonic())
        states=iter(('present','absent'));await_observer(lambda:next(states),False,time.monotonic()+2)

if __name__=='__main__':unittest.main()
