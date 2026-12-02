#!/usr/bin/env python3
"""Private, pinned Kiwix side-by-side acceptance. No implicit device selection."""
import argparse, fcntl, hashlib, json, os, re, secrets, select, shlex, signal, socket, struct, subprocess, sys, tempfile, time, zipfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
PKG='org.kiwix.workbench.qa012'; ACT=PKG+'/org.kiwix.workbench.MainActivity'
TEST=PKG+'.test'; RUNNER=TEST+'/'+TEST+'.ReaderInstrumentation'
APK='3e023154c4e54f04928b181896c2fe6150452d72b77eb80936d889f9a7f4d158'
ZIM='2eb7fd115bfb8644a08a9482f01f52b507428b1b8a30129fead92f7b6715440b'
TEST_APK='b0f69b5516a9cfd6aa21060192fa84e86eea0387486f0470837ec5cdacce0ca2'
PICKERS={'com.android.documentsui','com.google.android.documentsui'}
AVDS={'emulator-5572':('KiwixRelease012','35'),'emulator-5592':('KiwixRelease012Api36','36')}
FLOW=tuple('add-files-dispatched system-fixture-library owned-directory owned-zim imported-Wikipedia-100-dispatched open-Animal-link-dispatched article-Animal-body open-Eukaryota-link-dispatched article-Eukaryote-body open-archive-search-dispatched open-Bird-result-dispatched article-Bird-body'.split())
SCROLLED=('scrolled-Animal-taxobox','reveal-reader-controls-dispatched','reader-controls-expanded')
COLD=('article-Bird-body','cold-Bird-restored')
PICKER_STEPS=('system-picker-roots','system-fixture-library','owned-directory','owned-zim')
ARTICLE_STEPS={'article-'+article+suffix for article in ('Animal','Eukaryote','Bird') for suffix in ('','-frame','-named-document','-visible-heading','-taxobox','-prose')}
STEPS=ARTICLE_STEPS|set(PICKER_STEPS)|{s+'-settled' for s in PICKER_STEPS}|set('empty-library fixture-root imported-Wikipedia-100 open-Animal-link Animal-document-before-scroll open-Eukaryota-link open-archive-search query-field entered-Bird search-book-scope open-Bird-result'.split())
PASSES=set(FLOW+SCROLLED+PICKER_STEPS)|{'picker-landing-'+s for s in ('open-roots','drawer-navigation')}
FAILURES={'article witness absent','unexpected foreground article','expected UI did not appear','stage timeout','unexpected foreground package','target did not settle','no accessible picker transition','unsupported DocumentsUI navigation'}
# Fixed diagnostics only: never persist raw platform exception or accessibility text.
FAILURES.update('AX tree changed|QA window not active and focused|ambiguous live target|ambiguous article frame|article viewport absent|article viewport changed|contact expired before proof|local target absent|local target refresh failed|local target ineligible|local target predicate changed|named article document absent|native point clipped or transformed|native proof unavailable|native sibling obscures target|no native WebView|original target moved or replaced|outside native viewport|owned AX root missing|owned surface changed|pressed AX target changed|pressed target obscured or frame origin changed|target changed before down|top document does not own tap point|window overlaps target|wrong resumed Activity|offscreen Animal taxobox not established|no unobstructed article scroll lane|Animal did not scroll|search field refused input|reader controls not expanded|setup|launch|workflow'.split('|'))
FAILURES.update(f'link {stage} {reason}' for stage in ('acquire','rebind','activate') for reason in (
    'anchor refresh failed','anchor window changed','anchor package changed','anchor name changed','anchor hidden','anchor disabled',
    'anchor class changed','anchor click unavailable','taxobox row changed','anchor outside document',
    'document outside frame','frame outside WebView'))
FAILURES.update(f'link {stage} anchor bounds outside document' for stage in ('acquire','rebind'))
FAILURES.update(f'link {stage} point left {part}' for stage in ('down','pressed') for part in ('anchor','document','frame'))
FAILURES.add('link samples lack common interior')
FAILURES.update('link Animal caption unavailable|link Animal caption ambiguous|link Animal caption changed|link down point left caption|link pressed point left caption|link visual commit unavailable'.split('|'))
FAILURES.update('index first tile unavailable|index first tile ambiguous|index first tile identity changed|index first tile URL invalid|index first row not settled|index first row changed'.split('|'))
FAILURES.update('link acquire '+reason for reason in (
    'AX deadline before lookup','AX frame absent','document chain empty','document chain branched','document child unavailable',
    'document child owner changed','document child interactive','named document empty','named document not visible',
    'different named container','document depth exhausted','exact label absent','exact label nonclickable','multiple ineligible clickable matches'))
FAILURES.update('link rebind absent|link rebind anchor replaced|link rebind document replaced|link rebind frame replaced|link activate document refresh failed|link activate document window changed|link activate document package changed|link activate document name changed|link activate document hidden'.split('|'))
FAILURES.update('link activate frame refresh failed|link activate frame window changed|link activate frame package changed|link activate frame name changed|link activate frame unavailable|link activate document structure changed'.split('|'))
FAILURES.update('native link role and href absent|native link role absent|native link role invalid|native link href span invalid|native link href witnesses disagree|native link href absent|native link href malformed|native link authority invalid|native link route invalid|article link outside QA window|window overlaps article link|renderer article link obscured|renderer article surface too large'.split('|'))
FAILURES.update({'window ownership changed','picker session changed','window monitoring unavailable','cold target not observed','stale local dispatch proof','contact deadline expired'})
FAILURES.update('renderer shell changed|renderer viewport changed|renderer point outside viewport|renderer article frame absent|renderer article frame ambiguous|renderer article frame pending|renderer article frame inert|renderer article title changed|renderer frame identifier invalid|renderer fixture authority invalid|renderer article point obscured|renderer shell target changed|renderer frame identity invalid|native link authority changed|pinned renderer identity changed|search field outside QA window|window overlaps search field|search field rebound'.split('|'))
FAILURES.update('window metadata unavailable|window event conflict|window identity changed|QA local owner mismatch|QA task mismatch|window root identity mismatch|activity projection unavailable|activity projection incomplete|activity projection ambiguous|activity projection malformed|picker caller mismatch|picker activity fields missing'.split('|'))
FAILURES.update('picker listing baseline absent|fixture root listing not established|owned directory listing not established|picker listing changed|ambiguous owned title|owned row type mismatch|owned row rebound|owned row refused click|standard reader controls collapsed|picker target obscured'.split('|'))
FAILURES.update({'target window changed','target node replaced','target bounds changed','named article document changed','scroll origin did not settle'})
FAILURES.update({'search field changed','search keyboard unavailable','search keyboard still visible'})
FAILURES.update({'invalid native display density','empty projected target','pressed target projection changed'})
FAILURES.update({'picker window changed','picker row changed','picker bounds changed','picker action changed','picker target missing','picker proof expired'})
FAILURES.update('focused window role unresolved|index frame not ready|QA admitted AX window changed|QA admitted decor AX mismatch|QA launch WM window changed|QA return selection mismatch|QA return focus not established|QA return task changed|QA return ActivityRecord changed|QA return process changed|QA return WM window changed|QA return local Activity changed|QA return decor changed|QA return WebView changed|QA return focused AX changed|QA return AX not settled|QA return AX role unresolved|QA return Files still focused|QA return root not settled|QA return decor AX mismatch|renderer search field obscured|renderer search surface too large|renderer index route changed'.split('|'))
FAILURES.update('Add files no longer actionable|QA Activity class mismatch|QA Activity component mismatch|QA Activity destroyed|QA Activity finishing|QA Activity in multiwindow|QA Activity in picture in picture|QA Activity launch failed|QA Activity not focused|QA Activity package mismatch|QA Activity process absent|QA Activity window absent|QA Add DOM hit obscured|QA Add control unavailable'.split('|'))
FAILURES.update('QA WebView AX window mismatch|QA WebView attachment mismatch|QA WebView display mismatch|QA WebView shell mismatch|QA WebView size unavailable|QA decor AX window absent|QA decor AX window mismatch|QA decor absent|QA decor detached|QA decor display mismatch|QA decor not focused|QA focused Activity mismatch|QA focused window mismatch'.split('|'))
FAILURES.update('QA launch Activity changed|QA launch WebView changed|QA launch decor changed|QA launch focus absent|QA launch focus changed|QA launch focus split|QA launch points malformed|QA launch process mismatch|QA launch proof expired|QA launch returned no Activity|QA launch target moved|QA launch unexpected picker|QA launch viewport mismatch|QA launch window not settled|QA resumed Activity absent|QA shell not loaded|QA top Activity not established|QA top Activity not resumed|QA top Activity not visible|QA welcome DOM hit obscured|QA welcome heading unavailable'.split('|'))
FAILURES.update('WebView child obscures target|ambiguous native WebView|cold observer failed|duplicate owned window|foreign window has focus or active state|invalid qualification parameters|library did not settle|library window changed|missing library window|native UI interrupted|native UI operation failed|native proof interrupted|native route detached|no unique enabled onscreen Add files in empty library|owned window absent|owned window in picture in picture|owned window type changed|point outside QA window|scope exceeds node limit|scrolled rehearsal requires pinned emulator|target owner changed|unexpected app window|wrong instrumentation target|wrong native input caller'.split('|'))
FAILURES.update('QA chrome unavailable|Search books already visible|WebView moved|ambiguous toolbar navigation|cannot bound contact duration|cannot bound scroll duration|decor moved|decor refused down|decor refused move|decor refused up|document has no actionable row|expected clickable control|insufficient article scroll corridor|interactive scroll origin|live Animal document changed|missing scrolled frame|missing target predicate|no in-process input owner|node refused click|oversized AX scope|picker returned to app before selection|scroll contact expired|scroll lane became interactive|scroll restricted to qualification AVD|shell observer is cold-only|target no longer matches|unapproved local action|unapproved shell action|unexpected chrome structure|unexpected foreground before picker'.split('|'))
class Failure(Exception): pass
class WindowInterrupted(Failure):
    def __init__(self,signum):
        super().__init__('window interrupted');self.signum=signum
def need(ok,why):
    if not ok: raise Failure(why)

def adb_command(adb,selector,args,deadline,timeout,allow,stdin):
    remain=min(timeout,deadline-time.monotonic());need(remain>.1,'owner deadline')
    try:r=subprocess.run([adb,'-H','127.0.0.1','-P','5037',*selector,*args],stdin=stdin,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=remain)
    except subprocess.TimeoutExpired:raise Failure('ADB operation exceeded stage/deadline') from None
    need(allow or r.returncode==0,'ADB operation failed')
    return r.returncode,r.stdout.decode('utf-8','replace').strip()

class Install:
    """Only an acknowledged fresh commit with a captured path+hash confers ownership."""
    def __init__(self,pkg,apk,sha):
        self.pkg=pkg;self.apk=apk;self.sha=sha
        self.creating=False;self.session=None;self.committing=False;self.committed=False;self.path=None
        self.version=None;self.uid=None
    def snapshot(self,files,directory):
        # PM receives this pinned byte stream from a private, unlinked host file.
        self.image=files.enter_context(tempfile.TemporaryFile(dir=directory))
        need(digest(self.apk,self.image)==self.sha,'host artifact hash mismatch')
        self.size=self.image.tell()
    def metadata(self):
        # PM's argument is a substring filter; only admit our exact package row.
        return (f'rows=$(pm list packages --user 0 --show-versioncode -U {self.pkg}) && '
                f'printf "%s\\n" "$rows" | grep -F {shlex.quote("package:"+self.pkg+" ")}')
    def guard(self):
        need(self.committed and self.path and self.version and self.uid,'installed package capability unavailable')
        row=f'package:{self.pkg} versionCode:{self.version} uid:{self.uid}'
        return (f'test "$(pm path --user 0 {self.pkg})" = package:{self.path} && '
                f'row=$({self.metadata()}) && test "$row" = {shlex.quote(row)} && '
                f'hash=$(sha256sum {self.path}) && test "${{hash%% *}}" = {self.sha} && '
                f'test "$(pm path --user 0 {self.pkg})" = package:{self.path}')
    def acquire(self,device,absent,record):
        need(absent(self.pkg),'package appeared during preparation')
        size=str(self.size)
        with durable_ack():
            record('install-session-create-intent',pkg=self.pkg,sha256=self.sha);self.creating=True
            test_only=' -t' if self.pkg==TEST else ''
            _,out=device(f'pm install-create --user 0 -R{test_only} --pkg {self.pkg} -S {size}')
            m=re.fullmatch(r'Success: created install session \[([1-9][0-9]*)\]',out);need(m,'install session not acknowledged')
            self.session=m[1];record('install-session-acquired',pkg=self.pkg,session=self.session);self.creating=False
        self.image.seek(0)
        try:
            if self.pkg==TEST:record('package-test-install-write-intent',pkg=self.pkg,session=self.session,totalBytes=self.size)
            _,out=device(f'pm install-write -S {size} {self.session} base.apk -',stdin=self.image,t=60)
        except WindowInterrupted as ex:
            # The adb client and parent share this seekable file description. Report
            # bytes actually read locally, not bytes inferred to have reached Android.
            if self.pkg==TEST:
                with durable_ack():
                    record('package-test-install-write-interrupted',pkg=self.pkg,session=self.session,signal=signal.Signals(ex.signum).name,
                           hostBytesRead=os.lseek(self.image.fileno(),0,os.SEEK_CUR),totalBytes=self.size)
            raise
        need(out==f'Success: streamed {size} bytes','APK session write failed')
        with durable_ack():
            session=self.session
            record('install-commit-intent',pkg=self.pkg,session=session);self.committing=True
            rc,out=device(f'pm install-commit {session}',t=50,allow=True)
            if re.fullmatch(r'Failure \[[^\r\n]+\]',out):
                self.committing=False;raise Failure('fresh install rejected')
            need(rc==0 and out=='Success','install outcome unacknowledged')
            self.committed=True;self.session=None;self.committing=False
            record('install-commit-acknowledged',pkg=self.pkg,session=session)
            _,out=device(f'pm path --user 0 {self.pkg}')
            m=re.fullmatch(r'package:(/data/app/(?:[A-Za-z0-9~_=+.-]+/)+base\.apk)',out)
            need(m and not {'.','..'}.intersection(m[1].split('/')),'cannot identify unique installed APK')
            path=m[1]
            _,out=device(self.metadata())
            m=re.fullmatch(re.escape('package:'+self.pkg)+r' versionCode:([0-9]{1,19}) uid:(1[0-9]{4})',out)
            need(m and int(m[1])<=2**63-1,'installed version/owner not uniquely confirmed')
            self.path,self.version,self.uid=path,m[1],m[2]
            try:device(self.guard(),t=30)
            except BaseException:
                self.path=self.version=self.uid=None;raise
            record('installed-package-acquired',pkg=self.pkg,path=path,uid=self.uid,version=self.version,sha256=self.sha)
    def release(self,device,absent):
        need(not self.creating,'install session creation unacknowledged')
        need(not self.committing,'install commit outcome indeterminate')
        if self.session is not None:
            _,out=device(f'pm install-abandon {self.session}')
            need(out=='Success','abandon not confirmed');self.session=None
        if self.committed and not absent(self.pkg):
            # No hash-CAS uninstall exists. Exclusive maintenance excludes same-version
            # reinstall between this guard and PM's atomic version check.
            _,out=device(self.guard()+f' && pm uninstall --user 0 --versionCode {self.version} {self.pkg}',t=30)
            need(out=='Success','version-qualified removal not confirmed')
        # An initially absent name with no commit grants no mutation authority.
        need(absent(self.pkg),'package not globally absent at cleanup')

class Witnesses:
    """Decode only this runner's raw single-key Bundle frames (not logs or stream text)."""
    def __init__(self,record,instrument,scrolled=False,launch_cold=None):
        need(instrument==(launch_cold is None),'invalid UI launch protocol')
        self.record=record;self.instrument=instrument;self.launch_cold=launch_cold
        i=FLOW.index('open-Eukaryota-link-dispatched')
        self.expected=(FLOW[:i]+SCROLLED+FLOW[i:] if scrolled else FLOW) if instrument else COLD
        self.allowed=(PASSES if scrolled else PASSES.difference(SCROLLED)) if instrument else COLD
        self.next=0;self.pending=None;self.result=False;self.finished=False
    @property
    def probe_armed(self):
        return not self.instrument and self.launch_cold is None

    def witness(self,line):
        kind,space,name=line.partition(' ')
        need(space and kind in ('STEP','PASS','FAIL') and 0<len(name)<=160,'malformed witness')
        if kind=='FAIL':
            if name in FAILURES:self.record(line)
            raise Failure('UI witness failed')
        if kind=='STEP':
            if name in STEPS:self.record(line)
            return
        # No other PASS label can fulfill any part of the acceptance contract.
        need(name in self.allowed,'unrecognized UI success witness')
        if name in self.expected:
            need(self.next<len(self.expected) and name==self.expected[self.next],'missing, duplicate or out-of-order UI witness')
            self.next+=1
        self.record(line)

    def line(self,raw):
        if raw.endswith(b'\r'):raw=raw[:-1]
        try:line=raw.decode('ascii')
        except UnicodeDecodeError:raise Failure('malformed UI protocol') from None
        if not self.instrument:
            if self.launch_cold is not None:
                if line.startswith('FAIL '):self.witness(line)
                need(line=='STEP cold-armed','cold observer did not arm first')
                with durable_ack():
                    launch=self.launch_cold;self.launch_cold=None
                    self.record(line)
                launch()
            else:
                need(line!='STEP cold-armed','duplicate cold observer arm')
                self.witness(line)
            return
        if self.pending is not None:
            need(line=='INSTRUMENTATION_STATUS_CODE: 0','incomplete instrumentation status')
            self.witness(self.pending);self.pending=None
        elif self.result:
            need(not self.finished and line=='INSTRUMENTATION_CODE: -1','unexpected instrumentation trailer')
            self.finished=True
        elif line.startswith('INSTRUMENTATION_STATUS: witness='):
            self.pending=line[len('INSTRUMENTATION_STATUS: witness='):]
        else:
            need(line=='INSTRUMENTATION_RESULT: qualification=PASS' and self.next==len(self.expected),'unexpected or incomplete instrumentation result')
            self.result=True

    def finish(self,rc):
        need(rc==0 and self.next==len(self.expected) and (not self.instrument or self.finished),'UI phase not confirmed')

def stream_digest(stream,snapshot=None):
    h=hashlib.sha256()
    for block in iter(lambda:stream.read(1024*1024),b''):
        if snapshot is not None:need(snapshot.write(block)==len(block),'incomplete private APK snapshot')
        h.update(block)
    return h.hexdigest()
def digest(p,snapshot=None):
    with p.open('rb') as stream:return stream_digest(stream,snapshot)

def fixture_marker(test,device):
    # Only the signed test package's private marker is returned. Never journal
    # the value, file paths inside the sandbox, or the instrumentation command.
    need(test.pkg==TEST,'unexpected fixture marker package')
    script=(test.guard()+f' && exec run-as {TEST} --user 0 env CLASSPATH={test.path} '
            f'app_process /system/bin {TEST}.FixtureMarker')
    rc,value=device(script,t=30,allow=True)
    if rc:
        reasons={'marker-context','marker-directory','marker-lock','marker-read','marker-create','marker-publish','marker-initialization'}
        raise Failure('private fixture: '+(value if value in reasons else 'package helper refused'))
    need(re.fullmatch('[0-9a-f]{24}',value),'private fixture marker not acquired')
    return value

def verify_embedded_fixture(image,sha):
    # AssetManager.openFd needs a single uncompressed asset in the signed
    # APK snapshot actually handed to the package installer.
    try:
        with zipfile.ZipFile(image) as apk:
            assets=[m for m in apk.infolist() if m.filename=='assets/fixture.zim']
            need(len(assets)==1 and assets[0].compress_type==zipfile.ZIP_STORED,'signed fixture member not unique and stored')
            with apk.open(assets[0]) as asset:need(stream_digest(asset)==sha,'signed fixture hash mismatch')
    except (zipfile.BadZipFile,RuntimeError) as ex:raise Failure('unreadable signed fixture') from ex

def budget(deadline,limit):
    left=min(limit,deadline-time.monotonic());need(left>.1,'owner deadline')
    return left

def spawn_ui(argv,deadline,intent):
    if intent is not None:intent()
    need(budget(deadline,6)>=6,'no remaining UI budget')
    return subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)

def transport(serial,deadline):
    # Serial-specific ADB host service; never enumerate attached devices.
    msg=('host:tport:serial:'+serial).encode('ascii')
    with socket.create_connection(('127.0.0.1',5037),budget(deadline,3)) as sock:
        sock.settimeout(budget(deadline,3));sock.sendall(b'%04x'%len(msg)+msg)
        def receive(size):
            frame=bytearray()
            while len(frame)<size:
                sock.settimeout(budget(deadline,3));chunk=sock.recv(size-len(frame))
                need(chunk,'incomplete transport identity');frame.extend(chunk)
            return frame
        need(receive(4)==b'OKAY','serial unavailable')
        return str(struct.unpack('<Q',receive(8))[0])

def open_transport(o,deadline,authorize):
    budget(deadline,3)
    if not o.owned_emulator:authorize()
    return transport(o.serial,deadline)
def consume_physical_gate(directory,exclusive,retained_check):
    need(exclusive and callable(retained_check),'physical mode requires the reviewed retained verifier and exclusive window')
    try:(directory/'exclusive-physical-once').mkdir(mode=0o700)
    except FileExistsError:raise Failure('physical window already consumed') from None
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def bind_route(cmd,serial,physical):
    # Both commands are host services: refuse the wrong transport before any Android shell call.
    need(cmd('get-serialno')[1]==serial,'transport serial mismatch')
    if physical:need(cmd('get-devpath')[1].startswith('usb:'),'not authorized USB transport')

def cli():
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    target=p.add_mutually_exclusive_group(required=True)
    target.add_argument('--serial',choices=sorted(AVDS),help='owned emulator only')
    target.add_argument('--selector-file',type=Path,help='private file containing the owner-authorized physical USB serial')
    p.add_argument('--artifacts',type=Path,required=True,help='private 0700 directory for reviewed instrumentation, observer and receipts')
    p.add_argument('--apk',type=Path,required=True);p.add_argument('--fixture',type=Path,required=True)
    p.add_argument('--timeout',type=int,required=True,help='wall seconds inclusive of cleanup (180–590)')
    p.add_argument('--owned-emulator',action='store_true',help='exact serial, AVD and SDK pin; off-phone validation')
    p.add_argument('--rehearse-scrolled',action='store_true',help='exercise the scrolled reader controls on an explicitly owned emulator only')
    p.add_argument('--exclusive-physical-qa-window',action='store_true',help='physical only: owner guarantees exclusive package maintenance for both QA IDs on every user until cleanup, with no concurrent installers for them, other UI automation, overlays, recorders or foreground user interactions')
    o=p.parse_args()
    if bool(o.serial)!=o.owned_emulator:p.error('--serial requires --owned-emulator; --selector-file is physical only')
    if o.selector_file:
        f=o.selector_file;d=f.parent
        need(not d.is_symlink() and d.is_dir() and d.stat().st_uid==os.getuid() and d.stat().st_mode&0o777==0o700,'selector directory not private')
        with os.fdopen(os.open(f,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as handle:
            info=os.fstat(handle.fileno())
            need(info.st_mode&0o170777==0o100600 and info.st_uid==os.getuid(),'selector not a private file')
            raw=handle.read(66)
        need(re.fullmatch(rb'[A-Za-z0-9]{4,64}\n?',raw),'invalid owner selector')
        o.serial=raw.decode().rstrip('\n')
    return o
@contextmanager
def durable_ack():
    """Deliver cancellation after the bounded acquisition reply and its journal fsync."""
    previous=signal.pthread_sigmask(signal.SIG_BLOCK,(signal.SIGINT,signal.SIGTERM,signal.SIGHUP))
    try:yield
    finally:signal.pthread_sigmask(signal.SIG_SETMASK,previous)

def retained_snapshot(check,bind,device,route):
    # device supplies the boot/user/shell precondition on the pinned transport.
    # The projection cannot skip the postcondition with its own `exit`.
    def scoped(script,t=15):
        bind()
        _,value=device('(\n'+script+'\n) && '+route,t=t)
        bind()
        return value
    value=check(scoped)
    bind();device(':')
    need(value is not None,'retained state unavailable')
    return value

def observer_state(proc):
    need(re.fullmatch(r'kq[0-9a-f]{13}',proc),'invalid observer name')
    return (f'if ids=$(pidof {proc} 2>&1); then case "$ids" in ""|*[!0-9]*) exit 2;; *) echo present;; esac; '
            'else rc=$?; test "$rc" = 1 && test -z "$ids" && echo absent; fi')

def await_observer(state,started,until):
    # A launch with a lost reply can still be in flight. Absence is meaningful
    # only after its arm witness, or after actually observing that name alive.
    while True:
        status=state()
        need(status in ('present','absent'),'observer status unconfirmed')
        if status=='present':started=True
        elif started:return
        remaining=until-time.monotonic()
        need(remaining>0,'observer exit unconfirmed')
        time.sleep(min(remaining,.3))

def run(o,retained_check=None):
    with ExitStack() as files:return run_window(o,files,retained_check)
def run_window(o,files,retained_check):
    H=o.artifacts
    need(not H.is_symlink() and H.is_dir() and H.stat().st_uid==os.getuid() and H.stat().st_mode&0o777==0o700,'artifacts directory not private')
    retained_before=None
    start=time.monotonic();need(180<=o.timeout<=590,'invalid owner timeout');end=start+o.timeout;deadline=end-70
    need(not o.rehearse_scrolled or o.owned_emulator,'scrolled rehearsal requires an owned emulator')
    if o.owned_emulator:need(not o.exclusive_physical_qa_window,'exclusive physical window switch is physical only')
    else:need(o.exclusive_physical_qa_window and callable(retained_check),'physical mode requires the reviewed retained verifier and exclusive window')
    sdk=Path(os.getenv('ANDROID_HOME') or os.getenv('ANDROID_SDK_ROOT') or Path.home()/'Library/Android/sdk');adb=str(sdk/'platform-tools/adb')
    qa=Install(PKG,o.apk,APK);test=Install(TEST,H/'reader-instrumentation.apk',TEST_APK)
    need(re.fullmatch(r'[A-Za-z0-9]{4,64}',o.serial) if not o.owned_emulator else o.serial in AVDS,'serial must be explicit physical USB serial or named owned emulator')
    # Serializes this host workspace only, not Android package management.
    lock_fd=os.open(H,os.O_RDONLY);files.callback(os.close,lock_fd);fcntl.flock(lock_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    qa.snapshot(files,H);test.snapshot(files,H)
    need(digest(o.fixture)==ZIM,'host fixture hash mismatch')
    verify_embedded_fixture(test.image,ZIM)
    os.umask(0o077);nonce=secrets.token_hex(12);e=H/('run-'+nonce);e.mkdir();events=e/'evidence.jsonl'
    journal=files.enter_context(events.open('x'))
    for directory in (e,e.parent):
        fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    print('Evidence:',e,flush=True)
    def record(event,**data):
        journal.write(json.dumps({'seconds':round(time.monotonic()-start,3),'event':event,**data})+'\n')
        journal.flush();os.fsync(journal.fileno())
        print(event,flush=True)
    sel=['-s',o.serial];stage='identity';instrument_pending=False;probe_started=False;initially_absent=set()
    proc='kq'+nonce[:13];done=False;clean=True
    def cmd(*args,t=15,allow=False,stdin=subprocess.DEVNULL):
        return adb_command(adb,sel,args,deadline,t,allow,stdin)
    def sh(*args,t=15):return cmd('shell',shlex.join(args),t=t)[1]
    def shell(s,t=15):return cmd('shell',s,t=t)[1]
    def device(script,**kwargs):
        return cmd('shell','-T',route+' && { '+script+'; }',**kwargs)
    def pkg_absent(pkg):
        # This targeted package resolver is global, not scoped to the current Android user.
        rc,text=device(f'dumpsys package {pkg} | grep -Fqx "Unable to find package: {pkg}"',allow=True)
        need(rc in (0,1) and not text,'unknown package state');return rc==0
    def identity():
        need(sh('am','get-current-user')=='0','not owner user 0')
        if o.owned_emulator:
            expected_avd,expected_sdk=AVDS[o.serial]
            need(sh('getprop','ro.boot.qemu.avd_name')==expected_avd and sh('getprop','ro.build.version.sdk')==expected_sdk,'wrong AVD or SDK')
        else:need(sh('getprop','ro.serialno')==o.serial and sh('getprop','ro.product.manufacturer').lower()=='samsung' and sh('getprop','ro.product.model')=='SM-A356U' and sh('getprop','ro.build.version.sdk')=='36','physical identity mismatch')
    def verify_owned(p):device(p.guard(),t=30)
    def focused(pkg):
        need(re.fullmatch(r'[A-Za-z][a-zA-Z0-9_.]+',pkg),'invalid foreground guard')
        rc,_=cmd('shell',f'dumpsys window displays 2>/dev/null | grep -m1 mCurrentFocus= | grep -Fq " u0 {pkg}/"',allow=True)
        need(rc==0,'foreground changed; not taking control')
    def admitted_home(home):
        wake=shell("dumpsys power | grep -E '^ *mWakefulness=(Awake|Asleep|Dozing|Dreaming)$'")
        lock=shell("dumpsys window policy | grep -E '^ *showing=(true|false)$'")
        need(wake.strip()=='mWakefulness=Awake' and lock.strip()=='showing=false','screen not confirmed awake and unlocked; no lock action permitted')
        focused(home)
    def on_instrument_spawned():
        nonlocal instrument_pending
        instrument_pending=True
    def on_observer_spawned():
        nonlocal probe_started
        probe_started=True
        record('cold-observer-client-started',pkg=TEST)
    def observe(script,limit,witnesses,on_spawned,intent=None):
        need(limit>=6,'no remaining UI budget')
        due=min(deadline,time.monotonic()+limit);pending=b'';received=0
        process=None
        try:
            with durable_ack():
                process=spawn_ui([adb,'-H','127.0.0.1','-P','5037',*sel,'shell','-T',script],due,intent)
                on_spawned()
            while True:
                remaining=due-time.monotonic();need(remaining>0,'UI observation deadline')
                ready,_,_=select.select([process.stdout],[],[],remaining);need(ready,'UI observation deadline')
                block=os.read(process.stdout.fileno(),4096)
                if not block:break
                received+=len(block);need(received<=65536,'unexpected volume from scoped probe')
                *lines,pending=(pending+block).split(b'\n')
                if witnesses.launch_cold is not None and lines:
                    need(len(lines)==1 and not pending,'unexpected prelaunch observer output')
                for raw in lines:witnesses.line(raw)
            need(not pending,'truncated UI protocol')
            remaining=due-time.monotonic();need(remaining>0,'UI observation deadline')
            try:rc=process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:raise Failure('UI observation deadline') from None
        finally:
            if process is not None:
                if process.poll() is None:process.kill()
                process.wait();process.stdout.close()
        witnesses.finish(rc)
    def interrupted(signum,_):raise WindowInterrupted(signum)
    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(sig,interrupted)
    try:
        def authorize():
            consume_physical_gate(H,o.exclusive_physical_qa_window,retained_check)
            record('owner-declared-exclusive-physical-QA-window')
        # Pin the serial-selected ADB transport instance so reconnection cannot silently retarget it.
        tid=open_transport(o,deadline,authorize);sel=['-t',tid];bind_route(cmd,o.serial,not o.owned_emulator);identity()
        need(sh('id','-u')=='2000' and sh('am','get-started-user-state','0')=='RUNNING_UNLOCKED','not ordinary shell or unlocked owner')
        boot=sh('cat','/proc/sys/kernel/random/boot_id')
        need(re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',boot),'boot identity unavailable')
        route=(f'test "$(cat /proc/sys/kernel/random/boot_id)" = {boot} && test "$(id -u)" = 2000 && '
               'test "$(am get-current-user)" = 0 && test "$(am get-started-user-state 0)" = RUNNING_UNLOCKED')
        record('package-window-bound',owner=0,transportId=tid,bootSha256=hashlib.sha256(boot.encode()).hexdigest())
        def retained():
            return retained_snapshot(retained_check,lambda:bind_route(cmd,o.serial,not o.owned_emulator),device,route)
        if retained_check is not None:
            stage='retained-admission';retained_before=retained();record('retained-state-confirmed')
        stage='package-admission'
        for p in (qa,test):
            if pkg_absent(p.pkg):initially_absent.add(p.pkg)
        need(len(initially_absent)==2,'QA or instrumentation package preexists; untouched')
        record('identity-and-absence-confirmed',device='owned-emulator' if o.owned_emulator else 'Samsung SM-A356U/API36 owner 0',apkSha256=APK,testApkSha256=TEST_APK,fixtureSha256=ZIM)
        stage='admission';home=sh('cmd','package','resolve-activity','--brief','--user','0','-a','android.intent.action.MAIN','-c','android.intent.category.HOME').splitlines()[-1].split('/')[0];admitted_home(home)
        picker=sh('cmd','package','resolve-activity','--brief','--user','0','-a','android.intent.action.OPEN_DOCUMENT','-c','android.intent.category.OPENABLE','-t','*/*').splitlines()[-1].split('/')[0];need(picker in PICKERS,'no approved system picker');system=sh('pm','list','packages','-s','--user','0',picker);need('package:'+picker in system.splitlines(),'picker not a system app')
        free=sh('df','-k','/data').splitlines()[-1].split();need(len(free)>=5 and free[3].isdigit() and int(free[3])>=2*1024*1024,'less than 2 GiB available')
        stage='install';identity();need(pkg_absent(PKG) and pkg_absent(TEST),'package appeared during preparation')
        qa.acquire(device,pkg_absent,record);record('verified-fresh-QA-install')
        test.acquire(device,pkg_absent,record);record('verified-fresh-instrumentation-install')
        pair=sh('pm','list','instrumentation',PKG)
        need(pair in {f'instrumentation:{component} (target={PKG})' for component in (RUNNER,TEST+'/.ReaderInstrumentation')},'unexpected instrumentation pairing')
        marker=fixture_marker(test,device)
        stage='instrumented-ui';verify_owned(qa);verify_owned(test);admitted_home(home)
        script=(f'exec am instrument -w -r --user 0 -e picker {picker} -e fixtureMarker {marker} '
                f'-e rehearseScrolled {"true" if o.rehearse_scrolled else "false"} {RUNNER}')
        observe(route+' && '+script,min(300,int(deadline-time.monotonic()-25)),Witnesses(record,True,o.rehearse_scrolled),on_instrument_spawned)
        record('instrumentation-result-confirmed')
        stage='cold-arm';device(qa.guard()+f' && am force-stop --user 0 {PKG}',t=30);instrument_pending=False
        verify_owned(qa);admitted_home(home)
        def launch_cold():
            nonlocal stage
            stage='cold-launch';verify_owned(qa);admitted_home(home)
            out=device(f'am start -W --user 0 -n {ACT}',t=16)[1].splitlines()
            for key,value in (('Status:','ok'),('Activity:',ACT),('LaunchState:','COLD')):
                need([s for s in out if s.startswith(key)]==[key+' '+value],'not a unique confirmed cold launch')
            focused(PKG);record('verified-cold-launch');stage='cold-ui'
        limit=min(65,int(deadline-time.monotonic()-3));need(limit>=6,'no remaining cold UI budget')
        state=observer_state(proc)
        need(device(state)[1]=='absent','observer name already in use')
        script=(route+' && '+test.guard()+f' && observed=$({state}) && test "$observed" = absent && '
                f'export CLASSPATH={test.path} && exec timeout -k 2 {limit} app_process /system/bin --nice-name={proc} {TEST}.ScopedReader cold')
        cold=Witnesses(record,False,launch_cold=launch_cold)
        observe(script,limit+3,cold,on_observer_spawned,lambda:record('cold-observer-launch-intent',pkg=TEST));done=True
    except (Failure,OSError,ValueError,IndexError) as ex:record('stopped',stage=stage,reason=str(ex) if isinstance(ex,Failure) else type(ex).__name__)
    finally:
        deadline=end-1
        for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(sig,signal.SIG_IGN)
        def cleanup(label,action):
            nonlocal clean
            try:action();record('cleanup-'+label)
            except Exception as ex:clean=False;record('cleanup-unconfirmed-'+label,reason=str(ex) if isinstance(ex,Failure) else type(ex).__name__)
        if initially_absent or any(p.creating or p.session or p.committed for p in (qa,test)):
            try:identity();shell(route)
            except Exception:record('cleanup-identity-unconfirmed');record('window-closed',qualified=False,cleanupConfirmed=False);return 2
        if instrument_pending:
            def stop_instrument():
                if pkg_absent(PKG):return
                device(qa.guard()+f' && am force-stop --user 0 {PKG}',t=30)
            cleanup('instrumented-target-stop',stop_instrument)
        if probe_started:
            cleanup('probe',lambda:await_observer(lambda:device(state,t=3)[1],cold.probe_armed,min(time.monotonic()+70,deadline-40)))
        for p,label in ((test,'instrumentation'),(qa,'QA')):
            owned=p.creating or p.session is not None or p.committed
            if owned or p.pkg in initially_absent:
                cleanup(label+('-isolated-install' if owned else '-globally-absent'),lambda:p.release(device,pkg_absent))
        if retained_before is not None:
            cleanup('retained-state-unchanged',lambda:need(retained()==retained_before,'retained state changed'))
        record('window-closed',qualified=done and clean,cleanupConfirmed=clean)
    return 0 if done and clean else 2
if __name__=='__main__':
    try:sys.exit(run(cli()))
    except (OSError,Failure,ValueError) as ex:sys.exit(str(ex))
