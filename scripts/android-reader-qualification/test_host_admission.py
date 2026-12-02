import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import run


class HostAdmission(unittest.TestCase):
    def options(self,*args):
        fixed=['run.py','--artifacts','.','--apk','app','--fixture','fixture','--timeout','590']
        with patch.object(sys,'argv',fixed+list(args)),contextlib.redirect_stderr(io.StringIO()):
            return run.cli()

    def test_physical_selector_is_private_regular_and_not_emulator(self):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp);selector=directory/'selector';selector.write_text('TestDevice42\n');selector.chmod(0o600)
            self.assertEqual(self.options('--selector-file',str(selector)).serial,'TestDevice42')
            with self.assertRaises(SystemExit): self.options('--selector-file',str(selector),'--owned-emulator')
            selector.chmod(0o644)
            with self.assertRaises(run.Failure): self.options('--selector-file',str(selector))
            selector.chmod(0o600);selector.write_text('emulator-5592')
            with self.assertRaises(run.Failure): self.options('--selector-file',str(selector))
            alias=directory/'link';alias.symlink_to(selector)
            with self.assertRaises(OSError): self.options('--selector-file',str(alias))
            selector.write_text('TestDevice42');directory.chmod(0o755)
            with self.assertRaises(run.Failure): self.options('--selector-file',str(selector))

    def test_emulator_requires_explicit_owner_switch(self):
        with self.assertRaises(SystemExit): self.options('--serial','emulator-5592')
        self.assertTrue(self.options('--serial','emulator-5592','--owned-emulator').owned_emulator)

    def test_one_shot_before_transport_requires_retained_proof(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)
            for exclusive,verifier in ((True,None),(False,lambda _:1)):
                with self.assertRaises(run.Failure):run.consume_physical_gate(d,exclusive,verifier)
                self.assertFalse((d/'exclusive-physical-once').exists())
            run.consume_physical_gate(d,True,lambda _:1)
            with self.assertRaisesRegex(run.Failure,'already consumed'):run.consume_physical_gate(d,True,lambda _:1)

    def test_non_usb_is_refused_using_only_host_services(self):
        calls=[]
        def cmd(service):
            calls.append(service)
            return 0,{'get-serialno':'selected','get-devpath':'unknown'}[service]
        with self.assertRaisesRegex(run.Failure,'not authorized USB'):run.bind_route(cmd,'selected',True)
        self.assertEqual(calls,['get-serialno','get-devpath'])

    def test_expired_work_or_cleanup_deadline_cannot_invoke_adb(self):
        with patch.object(run.time,'monotonic',return_value=591),patch.object(run.subprocess,'run') as execute:
            for deadline in (520,589):
                with self.assertRaisesRegex(run.Failure,'owner deadline'):
                    run.adb_command('adb',['-t','1'],['shell','id -u'],deadline,15,False,None)
            execute.assert_not_called()

    def test_preflight_expiry_precedes_gate_and_socket(self):
        opt=SimpleNamespace(serial='Sample42',owned_emulator=False);gate=[]
        with patch.object(run.time,'monotonic',return_value=520),patch.object(run.socket,'create_connection') as connect:
            with self.assertRaisesRegex(run.Failure,'owner deadline'):
                run.open_transport(opt,520,lambda:gate.append(True))
            self.assertEqual(gate,[]);connect.assert_not_called()
        with patch.object(run.time,'monotonic',side_effect=[510,520]),patch.object(run.socket,'create_connection') as connect:
            with self.assertRaisesRegex(run.Failure,'owner deadline'):
                run.open_transport(opt,520,lambda:gate.append(True))
            self.assertEqual(gate,[True]);connect.assert_not_called()

    def test_cold_intent_sync_exhaustion_does_not_start_adb(self):
        clock=[500];journal=[]
        def intent():
            journal.append('intent');clock[0]=521
        with patch.object(run.time,'monotonic',side_effect=lambda:clock[0]),patch.object(run.subprocess,'Popen') as spawn:
            with self.assertRaisesRegex(run.Failure,'owner deadline'):
                run.spawn_ui(['adb'],520,intent)
            spawn.assert_not_called();self.assertEqual(journal,['intent'])

    def test_marker_is_obtained_only_from_signed_test_sandbox(self):
        class Test:
            pkg=run.TEST;path='/data/app/sample/base.apk'
            def guard(self):return 'verified_signed_test'
        operations=[];marker='ab34'*6
        def device(command,**kwargs):
            operations.append(command);return 0,marker
        self.assertEqual(run.fixture_marker(Test(),device),marker)
        self.assertEqual(operations,['verified_signed_test && exec run-as '+run.TEST+
            ' --user 0 env CLASSPATH=/data/app/sample/base.apk app_process /system/bin '+run.TEST+'.FixtureMarker'])
        for invalid in ('','a'*23,'a'*25,'a'*24+'\nmore'):
            with self.assertRaisesRegex(run.Failure,'private fixture marker not acquired'):
                run.fixture_marker(Test(),lambda *a,**kw:(0,invalid))

    def test_standard_cannot_claim_scrolled_evidence(self):
        for scrolled in (False,True):
            observed=[];w=run.Witnesses(observed.append,True,scrolled)
            for expected in w.expected:
                w.line(('INSTRUMENTATION_STATUS: witness=PASS '+expected).encode());w.line(b'INSTRUMENTATION_STATUS_CODE: 0')
            w.line(b'INSTRUMENTATION_RESULT: qualification=PASS');w.line(b'INSTRUMENTATION_CODE: -1');w.finish(0)
            self.assertEqual('PASS scrolled-Animal-taxobox' in observed,scrolled)
        with self.assertRaises(run.Failure):
            run.Witnesses(lambda _:None,True).witness('PASS '+run.SCROLLED[0])
        w=run.Witnesses(lambda _:None,True,True)
        with self.assertRaises(run.Failure):
            for only_standard in run.FLOW: w.witness('PASS '+only_standard)


if __name__=='__main__': unittest.main()
