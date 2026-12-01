# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-only subprocess diagnostics and simulator ownership boundaries."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest.mock import Mock, patch
import iphone_peer

SPEC = importlib.util.spec_from_file_location("iphone_window", Path(__file__).with_name("iphone-window.py"))
window_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(window_module)

# The phone window runs on a macOS host. Process groups, separate command
# sessions and POSIX container paths do not exist on Windows, so the tests
# that reach them are skipped there.
posix_host = unittest.skipUnless(os.name == "posix", "requires a POSIX host (process groups, POSIX paths)")


class ReaderGenerationTests(unittest.TestCase):
    def test_prepared_source_selects_the_timing_origin_not_commit_name(self):
        path = "src/components/Reader.tsx"
        for sha, mode in (
            ("2cd8255a43aca3c4852960b6016a3b8562a7d321105d9b92e6514411cbe97da8", "submit"),
            ("912643213e3678311fa2985d65aaa72b4cd074d22626b413538c22a3bcff76b5", "live"),
            ("83f4e5386514702bf89e3083cab3c5602631d9db62b4196ecbeb81a971da3dfb", "live"),
        ):
            for commit in ("first", "other"):
                with self.subTest(sha=sha, commit=commit):
                    self.assertEqual(window_module.reader_search_generation(
                        {"source_commit": commit, "source_files": [[path, sha]]}), mode)
        for entries in ([], [[path, "a" * 64]], [[path, sha], [path, sha]]):
            with self.assertRaisesRegex(RuntimeError, "Unreviewed prepared Reader"):
                window_module.reader_search_generation({"source_files": entries})

    def test_unreviewed_reader_fails_validate_only_before_artifact_or_device_access(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app, runner = root / "app.json", root / "runner.json"
            runner.write_text("{}")
            app.write_text(json.dumps({"schema": 1, "status": "ready", "source_commit": "release",
                                       "source_files": [["src/components/Reader.tsx", "0" * 64]]}))
            for mode in ("comparison", "acceptance"):
                with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, "Unreviewed prepared Reader"):
                    window_module.validate(argparse.Namespace(app_manifest=app, runner_manifest=runner, test_mode=mode))


class TimeoutDiagnosticsTests(unittest.TestCase):
    @posix_host
    def test_timeout_retains_both_partial_streams_and_reaps_child(self):
        child = (
            "import sys,time;"
            "print('RSD connected',flush=True);"
            "print('waiting for snapshot',file=sys.stderr,flush=True);"
            "time.sleep(30)"
        )
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "sampler.log"
            from testing_timing import TimingLog
            timing = TimingLog(Path(directory), "timeout-regression", "iphone-window-test")
            with patch.object(window_module, "TIMING", timing), patch.object(
                    window_module, "TIMING_CATEGORY", "device_automation"):
                try:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        window_module.command([sys.executable, "-c", child], timeout=2, output=log)
                finally:
                    timing.close()
            summary = timing.summary()
            self.assertGreater(summary["category_wall_seconds_inclusive"]["device_automation"], 0)
            self.assertEqual(summary["failed_operations"], 1)
            self.assertIsNone(summary["inference_seconds"])
            self.assertTrue((Path(directory) / "timing.jsonl").is_file())
            data = log.read_bytes()
            self.assertIn(b"RSD connected", data)
            self.assertIn(b"waiting for snapshot", data)
            diagnostic = json.loads(data.splitlines()[0])
            self.assertTrue(diagnostic["error"].startswith("TimeoutExpired:"))
            self.assertLess(diagnostic["returncode"], 0, "The timed-out subprocess must be terminated and reaped")

    def test_admitted_timing_bytes_cannot_be_replaced_before_import(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "testing_timing.py"
            source.write_text("VALUE = 'admitted'\n")
            admitted = window_module.digest(source)
            source.write_text("raise AssertionError('replacement must never execute')\n")
            with patch.object(window_module, "ROOT", root):
                with self.assertRaisesRegex(RuntimeError, "Frozen timing dependency changed"):
                    window_module.start_timing(root, expected_sha256=admitted)


class SimulatorOwnershipTests(unittest.TestCase):
    def test_booted_available_but_unowned_targets_are_refused(self):
        device = "00000000-0000-0000-0000-000000000001"
        with tempfile.TemporaryDirectory() as directory:
            for name in ("iPhone 17 Pro Max", "KiwixProfilingValidation", None, 7):
                with self.subTest(name=name):
                    row = {"udid": device, "state": "Booted", "isAvailable": True, "name": name}
                    listing = json.dumps({"devices": {"runtime": [row]}}).encode()
                    window = window_module.SimulatorWindow(Path(directory), device, 600)
                    # Only the external simctl listing is supplied; the actual
                    # identity admission logic must reject this otherwise valid target.
                    with patch.object(window, "sim", return_value=listing):
                        with self.assertRaisesRegex(RuntimeError, "non-owned simulator"):
                            window.ctl("identity", ["info", "details"])


class SimulatorMetadataTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "Requires Apple's OpenStep plist decoder")
    def test_openstep_inventory_reports_absent_app_without_parser_failure(self):
        inventory = b'{ "com.apple.example" = { CFBundleIdentifier = "com.apple.example"; CFBundleDisplayName = "System example"; }; }'
        with tempfile.TemporaryDirectory() as directory:
            window = window_module.SimulatorWindow(Path(directory), "test-simulator", 600)
            with patch.object(window, "sim", return_value=inventory):
                result = window.ctl("before-app", ["info", "apps", "--bundle-id", "com.example.not-installed"])
            self.assertEqual(result, {"apps": []})

    def test_simulator_baseline_reuse_requires_the_exact_complete_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = root / "Kiwix.app"
            bundle.mkdir()
            executable = bundle / "Kiwix"
            executable.write_bytes(b"built executable")
            resource = bundle / "Reader.js"
            resource.write_bytes(b"pinned reader")
            data = root / "Data" / "Application" / str(uuid.uuid4())
            data.mkdir(parents=True)
            installed = [{"bundleIdentifier": "example.upstream", "dataContainerPath": str(data),
                          "url": bundle.as_uri()}]
            artifact = {"bundle_id": "example.upstream",
                        "artifact_sha256": window_module.tree_hash(window_module.tree(bundle))}
            window = window_module.SimulatorWindow(root, "test-simulator", 600)
            self.assertFalse(window.installed_artifact_matches([], artifact))
            self.assertTrue(window.installed_artifact_matches(installed, artifact))
            resource.write_bytes(b"other reader!")
            self.assertFalse(window.installed_artifact_matches(installed, artifact))


class NativeSizeContractTests(unittest.TestCase):
    def test_native_archive_metadata_is_whole_kib_not_exact_payload_bytes(self):
        self.assertTrue(window_module.native_size_matches(333429760, 333429922))
        self.assertTrue(window_module.native_size_matches(1024, 1536))
        self.assertFalse(window_module.native_size_matches(2048, 1536))
        self.assertFalse(window_module.native_size_matches(333430784, 333429922))
        self.assertFalse(window_module.native_size_matches(333429922, 333429922))

    def test_upstream_admission_refuses_either_missing_archive_before_a_scoped_launch(self):
        pins = ((window_module.WIKI_ID, window_module.WIKI_SIZE), window_module.PUBLIC_HAWAII[:2])
        inventory = [{"id": uuid, "size": size // 1024 * 1024, "available": True}
                     for uuid, size in pins]
        map_id, map_size = window_module.PUBLIC_HAWAII[:2]
        self.assertEqual(window_module.admitted_native_fixtures(inventory, map_id, map_size),
                         {window_module.WIKI_ID, map_id})
        for index, (archive_id, _) in enumerate(pins):
            with self.subTest(missing_archive=archive_id):
                unavailable = list(inventory)
                unavailable[index] = dict(inventory[index], available=False)
                with self.assertRaisesRegex(RuntimeError, "Native fixture .* unavailable"):
                    window_module.admitted_native_fixtures(unavailable, map_id, map_size)

    def test_native_switch_uses_pinned_resume_selection_before_leaving_reader(self):
        wiki, hawaii = window_module.WIKI_ID, window_module.PUBLIC_HAWAII[0]
        blank = {"bookId": None, "created": 63113904000, "lastOpened": 1}
        animal = {"bookId": wiki, "lastOpened": 3}
        map_tab = {"bookId": hawaii, "lastOpened": 2}
        def guard(tabs, preferences=None):
            window_module.require_native_resume_scope(
                {"books": [{"id": wiki}, {"id": hawaii}], "tabs": tabs, "preferences": preferences or {}}, {wiki})
        guard([])
        guard([blank, map_tab, animal])
        for unsafe in ([blank], [blank, map_tab], [blank, blank, animal],
                       [blank, animal, dict(map_tab, lastOpened=3)],
                       [dict(blank, created=0), animal], [dict(map_tab, lastOpened=None), animal],
                       [dict(map_tab, bookId="missing"), animal]):
            with self.subTest(unsafe=unsafe), self.assertRaises(RuntimeError):
                guard(unsafe)
        with self.assertRaisesRegex(RuntimeError, "Saved upstream navigation"):
            guard([map_tab, animal], {"savedMenuNavigation": "x-coredata://some-store/Tab/p2"})
        for tabs in ([blank, animal], [animal], []):
            with self.subTest(tabs=tabs), self.assertRaisesRegex(RuntimeError, "non-reader destination"):
                guard(tabs, {"savedMenuNavigation": "menu://opened"})


class HawaiiFixtureTests(unittest.TestCase):
    def test_streetzim_camera_fragment_does_not_change_document_identity(self):
        self.assertTrue(window_module.map_at_main_page("index%2Ehtml#map=7/20.44716/-157.09092"))
        self.assertFalse(window_module.map_at_main_page("other.html#map=7/20.44716/-157.09092"))
        self.assertFalse(window_module.map_at_main_page("index.html%23other#map=7/20.44716/-157.09092"))

    def test_late_map_failure_skips_receipt_that_xctest_cannot_consume(self):
        with patch.object(window_module.time, "time", return_value=100), \
                patch.object(window_module.time, "monotonic", return_value=20):
            self.assertIsNone(window_module.hawaii_failure_ack_deadline(107))
            self.assertIsNone(window_module.hawaii_failure_ack_deadline(111))
            self.assertEqual(window_module.hawaii_failure_ack_deadline(112), 26)

    def test_retained_map_resolves_a_renamed_title_only_for_the_pinned_archive(self):
        pinned = {"id": "retained", "bookId": "hawaii", "title": "OpenStreetMap Offline"}
        lookalike = {"id": "other", "bookId": "different-map", "title": "Hawaii — Offline Map"}
        self.assertEqual(window_module.hawaii_tab_route({"tabs": [pinned, lookalike]}, "hawaii",
                                                        allow_archive_link=False),
                         {"id": "retained", "book_id": "hawaii", "title": pinned["title"]})
        with self.assertRaisesRegex(RuntimeError, "no longer selectable"):
            window_module.hawaii_tab_route({"tabs": [lookalike]}, "hawaii", allow_archive_link=False)

    def test_physical_reader_preparation_requires_exact_public_bytes_before_signing(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "hawaii.zim"
            archive_id = window_module.PUBLIC_HAWAII[0]
            content = b"ZIM\x04" + bytes(4) + uuid.UUID(archive_id).bytes + b"public test payload"
            pin = (archive_id, len(content), hashlib.sha256(content).hexdigest())
            with patch.object(window_module, "PUBLIC_HAWAII", pin), patch.object(
                    window_module, "mobile_tool"), patch.object(
                    window_module, "profile", side_effect=RuntimeError("no authorized signing input")):
                for mode in ("acceptance", "comparison"):
                    with self.subTest(mode=mode):
                        args = argparse.Namespace(platform="device", test_mode=mode, pmd=None,
                                                  signing_source=Path(directory), map_source=source)
                        source.write_bytes(content)
                        with self.assertRaisesRegex(RuntimeError, "no authorized signing input"):
                            window_module.prepare(args)
                        source.write_bytes(content[:-1] + b"x")
                        with self.assertRaisesRegex(RuntimeError, "byte-exact real Hawaii"):
                            window_module.prepare(args)

    def test_physical_window_validation_binds_the_public_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def manifest(name, commit, bundle):
                artifact = root / (name + ".app")
                artifact.mkdir()
                (artifact / "binary").write_bytes(name.encode())
                path = root / (name + ".json")
                path.write_text(json.dumps({
                    "schema": 1, "status": "ready", "platform": "device", "source_commit": commit,
                    "source_files": [["src/components/Reader.tsx", next(iter(window_module.READER_SEARCH_GENERATIONS))]],
                    "app_path": str(artifact), "artifact_sha256": window_module.tree_hash(window_module.tree(artifact)),
                    "bundle_id": bundle, "team": "test-team", "signer_sha1": "test-signer",
                }))
                return path

            app = manifest("reader", "test-commit", "test.reader")
            baseline = manifest("baseline", window_module.UPSTREAM_COMMIT, "test.reader.comparison.upstream")
            runner = root / "runner.json"
            runner.write_text(json.dumps({"team": "test-team"}))
            source = root / "hawaii.zim"
            wiki = root / "wiki.zim"
            archive_id = window_module.PUBLIC_HAWAII[0]
            content = b"ZIM\x04" + bytes(4) + uuid.UUID(archive_id).bytes + b"public test payload"
            pin = (archive_id, len(content), hashlib.sha256(content).hexdigest())
            app_ids = {"reader": "test.reader", "baseline": "test.reader.comparison.upstream"}
            original_content = b"ZIM\x04" + bytes(4) + uuid.UUID(window_module.MAP_ID).bytes + b"original payload"
            original_hash = hashlib.sha256(original_content).hexdigest()
            with patch.object(window_module, "PUBLIC_HAWAII", pin), patch.object(
                    window_module, "MAP_SIZE", len(original_content)), patch.object(
                    window_module, "MAP_SHA256", original_hash), patch.object(
                    window_module, "mobile_tool"), patch.object(window_module, "validate_runner"), patch.object(
                    window_module, "wiki_fixture", return_value=wiki), patch.object(
                    window_module, "signing_check", side_effect=lambda path, *_: {
                        "CFBundleIdentifier": app_ids[Path(path).stem],
                    }):
                for mode in ("acceptance", "comparison"):
                    with self.subTest(mode=mode):
                        args = argparse.Namespace(platform="device", test_mode=mode, device="test-device",
                                                  pmd=None, app_manifest=app, runner_manifest=runner,
                                                  baseline_manifest=baseline, wiki_source=wiki, map_source=source,
                                                  map_sha256=pin[2])
                        source.write_bytes(content)
                        _, _, _, workload, native, _ = window_module.validate(args)
                        self.assertEqual(workload, (source.resolve(), *pin))
                        self.assertEqual(native is not None, mode == "comparison")
                        source.write_bytes(content[:-1] + b"x")
                        with self.assertRaisesRegex(RuntimeError, "byte-exact real Hawaii"):
                            window_module.validate(args)
                        replacement = root / "original.zim"
                        replacement.write_bytes(original_content)
                        self.assertEqual(window_module.map_fixture(replacement)[3], original_hash)
                        replacement.replace(source)
                        with self.assertRaisesRegex(RuntimeError, "differs from the prepared reader workload"):
                            window_module.validate(args)
                        args.map_source = None
                        with self.assertRaisesRegex(RuntimeError, "Hawaii StreetZIM source is required"):
                            window_module.validate(args)

    def test_title_only_workloads_refuse_to_mix_the_two_editions(self):
        original = window_module.MAP_ID
        public = window_module.PUBLIC_HAWAII[0]
        for selected, other in ((original, public), (public, original)):
            with self.subTest(selected=selected):
                window_module.require_single_hawaii_edition([{"id": selected}], selected)
                with self.assertRaisesRegex(RuntimeError, "Other Hawaii edition already installed"):
                    window_module.require_single_hawaii_edition([{"id": other}], selected)
        with self.assertRaisesRegex(RuntimeError, "Other Hawaii edition already installed"):
            window_module.require_single_hawaii_edition([{"id": "different-edition", "title": "Hawaii"}], public)

    def test_wikipedia_search_title_must_identify_the_pinned_book_before_admission(self):
        pinned = {"id": window_module.WIKI_ID, "size": window_module.WIKI_SIZE,
                  "available": True, "title": "Wikipedia 100"}
        other = dict(pinned, id="different-archive")
        for inventory in ([other], [pinned, other], [dict(other, available=None), pinned]):
            with self.subTest(inventory=inventory), self.assertRaisesRegex(RuntimeError, "search result label"):
                window_module.wiki_search_book(inventory)
        self.assertIsNone(window_module.wiki_search_book([dict(other, available=False)]))
        self.assertEqual(window_module.wiki_search_book([dict(other, title="Another Wikipedia"), pinned]), pinned)
        for invalid in ([pinned, pinned], [dict(pinned, size=1)], [dict(pinned, available=False)],
                        [dict(pinned, title="Different title")]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(RuntimeError, "available pinned"):
                window_module.wiki_search_book(invalid)

    def test_smoke_ignores_an_edition_without_an_open_action(self):
        original = {"id": window_module.MAP_ID, "size": window_module.MAP_SIZE, "available": True}
        public_id, public_size = window_module.PUBLIC_HAWAII[:2]
        unavailable = {"id": public_id, "size": public_size, "available": False}
        window_module.require_hawaii_smoke_target([original, unavailable])
        with self.assertRaisesRegex(RuntimeError, "exactly one available supported Hawaii"):
            window_module.require_hawaii_smoke_target([original, dict(unavailable, available=True)])

    def test_archive_link_rejects_unavailable_pin_even_with_a_readable_other_edition(self):
        public_id, size = window_module.PUBLIC_HAWAII[:2]
        window = Mock()
        window.state.return_value = {"books": [
            {"id": window_module.MAP_ID, "available": True},
            {"id": public_id, "size": size, "managed": True, "available": False},
        ]}
        with self.assertRaisesRegex(RuntimeError, "archive is unavailable"):
            window_module.admitted_hawaii_state(window, "test.app", public_id, size, False, float("inf"))

    def test_archive_link_requires_the_pinned_backing_file_not_just_stored_availability(self):
        archive_id, size = window_module.PUBLIC_HAWAII[:2]
        bundle = "test.app"
        container = "/private/var/mobile/Containers/Data/Application/verified"
        relative = Path("Application Support") / bundle / "archives" / "owned" / "hawaii.zim"
        book = {"id": archive_id, "size": size, "managed": True, "available": True,
                "path": str(Path(container) / "Library" / relative)}

        def entry(path, directory=False):
            return {"relativePath": str(path), "metadata": {"size": size},
                    "resources": {"isDirectory": directory, "isSymbolicLink": False, "isReadable": True}}

        parents = [entry(path, directory=True) for path in relative.parents if path != Path(".")]
        target = entry(relative)
        symlink = {**parents[0], "resources": {**parents[0]["resources"], "isSymbolicLink": True}}
        with tempfile.TemporaryDirectory() as directory:
            window = window_module.Window(Path(directory), "host-only-fixture", 600)
            verify = window_module.verify_hawaii_backing_file
            for files, error in ((parents, "missing"), ([symlink, *parents[1:], target], "not a readable"),
                                 ([*parents, {**target, "metadata": {"size": size - 1}}], "not a readable"),
                                 ([*parents, target, target], "Ambiguous"), (None, "Unexpected")):
                with self.subTest(error=error), patch.object(window, "ctl", return_value={"files": files}):
                    with self.assertRaisesRegex(RuntimeError, error):
                        verify(window, bundle, container, book, float("inf"))
            with patch.object(window, "ctl", return_value={"files": [*parents, target]}):
                with self.assertRaisesRegex(RuntimeError, "not an owned managed file"):
                    verify(window, bundle, container, {**book, "path": book["path"].replace("/verified/", "/other/")},
                           float("inf"))
                verify(window, bundle, container, book, float("inf"))
            with patch.object(window, "ctl", side_effect=TimeoutError("CoreDevice inventory timed out")):
                with self.assertRaisesRegex(TimeoutError, "CoreDevice inventory timed out"):
                    verify(window, bundle, container, book, float("inf"))

    def test_simulator_archive_link_distinguishes_regular_owned_files_from_missing_or_linked_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            relative = Path("Application Support/test.app/archives/owned/hawaii.zim")
            target = root / "Library" / relative
            target.parent.mkdir(parents=True)
            backing = root / "unexpected.zim"
            backing.write_bytes(b"map")
            window = window_module.SimulatorWindow(root, "host-only-fixture", 600)
            with patch.object(window, "app_container", return_value=root):
                with self.assertRaisesRegex(RuntimeError, "missing"):
                    window.require_hawaii_file("test.app", relative, 3, float("inf"))
                target.symlink_to(backing)
                with self.assertRaisesRegex(RuntimeError, "Refusing symlink"):
                    window.require_hawaii_file("test.app", relative, 3, float("inf"))
                target.unlink()
                target.write_bytes(b"map")
                window.require_hawaii_file("test.app", relative, 3, float("inf"))
                with self.assertRaisesRegex(RuntimeError, "pinned size"):
                    window.require_hawaii_file("test.app", relative, 4, float("inf"))

    def test_archive_link_does_not_admit_a_valid_profile_that_arrived_after_deadline(self):
        public_id, size = window_module.PUBLIC_HAWAII[:2]
        window = Mock()
        window.remaining.return_value = 30
        window.state.return_value = {"books": [
            {"id": public_id, "size": size, "managed": True, "available": True},
        ]}
        with patch.object(window_module.time, "monotonic", side_effect=(10, 10, 13)):
            deadline = window_module.hawaii_handoff_deadline(window)
            with self.assertRaisesRegex(TimeoutError, "Hawaii handoff exceeded its deadline"):
                window_module.admitted_hawaii_state(window, "test.app", public_id, size, True, deadline)
        self.assertEqual(window.state.call_args.kwargs["deadline"], 13)

    def test_map_link_capacity_and_wiki_reuse_follow_restored_main_window(self):
        tabs = [{"id": str(i), "bookId": window_module.WIKI_ID if i == 0 else None, "title": str(i)}
                for i in range(199)]
        value = {"books": [], "tabs": [], "activeTab": "stale",
                 "windows": {"main": {"tabs": tabs, "activeSurface": "reader"}}}
        with tempfile.TemporaryDirectory() as directory:
            window = window_module.Window(Path(directory), "unused-host-fixture", 120)

            def copy(_, args, **kwargs):
                Path(args[args.index("--destination") + 1]).write_text(json.dumps(value))

            with patch.object(window, "ctl", side_effect=copy):
                state = window.state("before", "test.app")
                wiki_tab = window_module.fixture_tab(state, window_module.WIKI_ID)
                self.assertEqual(wiki_tab["id"], "0")
                self.assertEqual(state["activeTab"], "0")
                self.assertEqual(state["activeSurface"], "reader")
                window_module.require_reader_tab_capacity(state, int(wiki_tab is None) + 1)
                with self.assertRaisesRegex(RuntimeError, "needs 2 free tab slot"):
                    window_module.require_reader_tab_capacity(state, 2)
                tabs.append({"id": "last"})
                with self.assertRaisesRegex(RuntimeError, "needs 1 free tab slot"):
                    window_module.require_reader_tab_capacity(window.state("full", "test.app"), 1)
                # The old mirror is ignored even when the main window is empty.
                value.update(tabs=tabs, activeTab="last", windows={"main": {"tabs": []}})
                self.assertIsNone(window_module.fixture_tab(
                    window.state("empty", "test.app"), window_module.WIKI_ID))
                # Pre-window profiles still count their original saved tabs.
                del value["windows"]
                legacy = window.state("legacy", "test.app")
                self.assertEqual(legacy["activeTab"], "last")
                with self.assertRaisesRegex(RuntimeError, "needs 1 free tab slot"):
                    window_module.require_reader_tab_capacity(legacy, 1)

    def test_only_immediate_same_wikipedia_home_authorizes_back(self):
        wiki = window_module.WIKI_ID
        home = {"bookId": wiki, "path": "index"}
        tab = {"id": "selected", "bookId": wiki, "path": "Animal", "back": [home]}
        self.assertTrue(window_module.wiki_back_returns_home(tab, "index"))
        for candidate, path in (
                (None, "index"), (tab, ""), (tab, None),
                ({**tab, "bookId": "other"}, "index"),
                ({**tab, "back": [], "forward": [home]}, "index"),
                ({**tab, "back": [home, {"bookId": wiki, "path": "Bird"}]}, "index"),
                ({**tab, "back": [{"bookId": "other", "path": "index"}]}, "index"),
                ({**tab, "back": [{"bookId": wiki, "path": "index#article"}]}, "index"),
                ({**tab, "back": [None]}, "index")):
            with self.subTest(tab=candidate, path=path):
                self.assertFalse(window_module.wiki_back_returns_home(candidate, path))

    def test_coexisting_editions_reuse_the_pinned_tab_at_full_capacity(self):
        public = window_module.PUBLIC_HAWAII[0]
        original = window_module.MAP_ID
        wiki = {"id": "wiki", "bookId": window_module.WIKI_ID, "title": "Wikipedia"}
        pinned = {"id": "public", "bookId": public, "title": "OpenStreetMap Offline"}
        other = {"id": "original", "bookId": original, "title": "Hawaii — Offline Map"}
        state = {"books": [{"id": original}, {"id": public}],
                 "tabs": [wiki, pinned, other, *({"id": str(i)} for i in range(197))]}
        self.assertEqual(window_module.hawaii_tab_route(state, public, allow_archive_link=True),
                         {"id": "public", "book_id": public, "title": "OpenStreetMap Offline"})
        # Startup title hydration can make an initially unique title ambiguous.
        other["title"] = pinned["title"]
        with self.assertRaisesRegex(RuntimeError, "needs 1 free tab slot"):
            window_module.hawaii_tab_route(state, public, allow_archive_link=True)
        state["tabs"].pop()
        self.assertIsNone(window_module.hawaii_tab_route(state, public, allow_archive_link=True))
        with self.assertRaisesRegex(RuntimeError, "Fixture tab titles are ambiguous"):
            window_module.hawaii_tab_route(state, public, allow_archive_link=False)

    def test_slow_simulator_container_lookup_cannot_start_a_late_profile_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            root = home / "Library/Developer/CoreSimulator/Devices/test-simulator/data/Containers/TestApp"
            source = root / window_module.STATE.format(bundle="test.app")
            source.parent.mkdir(parents=True)
            source.write_text('{"books":[],"tabs":[]}')
            window = window_module.SimulatorWindow(home, "test-simulator", 600)
            with patch.object(Path, "home", return_value=home), \
                    patch.object(window, "remaining", return_value=100), \
                    patch.object(window_module.time, "monotonic", side_effect=(10, 10, 20)), \
                    patch.object(window, "sim", return_value=str(root).encode()) as lookup, \
                    patch.object(window_module, "command") as process:
                with self.assertRaisesRegex(TimeoutError, "Hawaii handoff exceeded its deadline"):
                    window.state("admission", "test.app", deadline=20)
            self.assertEqual(lookup.call_args.kwargs["timeout"], 10)
            process.assert_not_called()

    def test_staging_rejects_a_same_size_payload_change_since_preflight(self):
        with tempfile.TemporaryDirectory() as directory:
            staged = Path(directory) / "staged.zim"
            staged.write_bytes(b"pinned payload")
            expected = window_module.digest(staged)
            self.assertEqual(window_module.staged_fixture_hash(staged, 14, expected), expected)
            staged.write_bytes(b"altered bytes!")
            with self.assertRaisesRegex(RuntimeError, "bytes differ from its pin"):
                window_module.staged_fixture_hash(staged, 14, expected)

    def test_physical_copy_uses_verified_snapshot_after_source_is_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "hawaii.zim"
            original = b"pinned payload"
            replacement = b"altered bytes!"
            source.write_bytes(original)
            pin = hashlib.sha256(original).hexdigest()
            window = window_module.Window(root, "host-only", 120)
            uploaded = []

            def coredevice_copy(label, args, timeout):
                # A late writer to the original path must not change the bytes
                # CoreDevice would upload. Only the external transport is faked.
                changed = root / "changed.zim"
                changed.write_bytes(replacement)
                changed.replace(source)
                snapshot = Path(args[args.index("--source") + 1])
                uploaded.append(snapshot.read_bytes())

            with patch.object(window, "ctl", side_effect=coredevice_copy):
                window.stage_pinned_fixture("stage", "com.example.kiwix", source,
                                            "Documents/owned.zim", len(original), pin)
                with self.assertRaisesRegex(RuntimeError, "bytes differ from its pin"):
                    window.stage_pinned_fixture("stage", "com.example.kiwix", source,
                                                "Documents/owned.zim", len(original), pin)
            self.assertEqual(uploaded, [original])
            self.assertEqual(source.read_bytes(), replacement)
            self.assertEqual(list(root.glob("fixture-*")), [])


class PreservationTests(unittest.TestCase):
    def state(self, tab, settings=None):
        return {"books": [], "settings": settings or {}, "bookmarks": [], "tabs": [tab]}

    def test_missing_default_restricted_policy_is_schema_normalization(self):
        tab = {"id": "tab-1", "bookId": "book-1", "path": "A", "title": "A", "scroll": 0.0}
        before = self.state(tab)
        after = self.state({**tab, "restricted": False})
        window_module.preservation(before, after, "/old", "/new", "com.example.app")

    def test_restricted_policy_change_is_still_rejected(self):
        tab = {"id": "tab-1", "bookId": "book-1", "path": "A", "title": "A", "scroll": 0.0}
        for before_tab, after_tab in ((tab, {**tab, "restricted": True}),
                                      ({**tab, "restricted": True}, {**tab, "restricted": False})):
            with self.subTest(before=before_tab, after=after_tab):
                with self.assertRaisesRegex(RuntimeError, "Unrelated preexisting reader tab changed"):
                    window_module.preservation(self.state(before_tab), self.state(after_tab),
                                               "/old", "/new", "com.example.app")

    def test_unrelated_hawaii_only_allows_the_active_available_reader_title_to_resolve(self):
        tab = {"id": "old", "bookId": window_module.PUBLIC_HAWAII[0],
               "title": "Hawaii — Offline Map", "path": "index%2Ehtml#map=7/20.4/-157.0",
               "scroll": 0.0, "back": [], "forward": []}
        resolved = {**tab, "title": "OpenStreetMap Offline"}
        args = ("/old", "/new", "com.example.app")

        book = {"id": tab["bookId"], "size": window_module.PUBLIC_HAWAII[1], "available": True}

        def snapshot(value=tab, *, active="old", surface="reader", archive=book):
            return {**self.state(value), "activeTab": active, "activeSurface": surface, "books": [archive]}

        window_module.preservation(snapshot(), snapshot(resolved), *args, allow_hawaii_title_hydration=True)
        for old, new, allow in (
            (snapshot(), snapshot(resolved), False),
            (snapshot(active="another"), snapshot(resolved), True),
            (snapshot(surface="library"), snapshot(resolved), True),
            (snapshot(archive={**book, "size": 1}), snapshot(resolved, archive={**book, "size": 1}), True),
            (snapshot(archive={**book, "available": False}), snapshot(resolved), True),
            (snapshot(), snapshot(resolved, archive={**book, "available": False}), True),
            (snapshot(), snapshot({**resolved, "path": "index%2Ehtml#map=1/2/3"}), True),
            (snapshot({**tab, "path": "notes"}), snapshot({**resolved, "path": "notes"}), True),
            (snapshot(), snapshot({**resolved, "forward": [{"path": "other"}]}), True),
            (snapshot(), snapshot({**resolved, "title": "Unexpected title"}), True),
            (snapshot({**tab, "bookId": "other"}), snapshot({**resolved, "bookId": "other"}), True),
        ):
            with self.subTest(old=old, new=new, allow=allow), \
                    self.assertRaisesRegex(RuntimeError, "Unrelated preexisting reader tab changed"):
                window_module.preservation(old, new, *args, allow_hawaii_title_hydration=allow)

    def test_missing_default_empty_pin_list_is_schema_normalization(self):
        tab = {"id": "tab-1", "bookId": "book-1", "path": "A", "title": "A", "scroll": 0.0}
        window_module.preservation(self.state(tab), self.state(tab, {"pinnedBookIds": []}),
                                   "/old", "/new", "com.example.app")

    def test_pin_list_change_is_still_rejected(self):
        tab = {"id": "tab-1", "bookId": "book-1", "path": "A", "title": "A", "scroll": 0.0}
        with self.assertRaisesRegex(RuntimeError, "Settings or bookmarks changed"):
            window_module.preservation(self.state(tab), self.state(tab, {"pinnedBookIds": ["book-1"]}),
                                       "/old", "/new", "com.example.app")

    def test_simulator_profile_upgrade_accepts_only_added_serialized_defaults(self):
        tab = {"id": "tab-1", "bookId": "book-1", "path": "A", "title": "A", "scroll": 0.0}
        defaults = {"catalogFiltersCustomized": False, "readerWidth": "original", "agentConnector": False}
        before = self.state(tab)
        after = self.state(tab, defaults)
        args = ("/old", "/new", "com.example.app")
        window_module.preservation(before, after, *args, simulator_comparison=True)
        for old, new, simulator in (
            (before, after, False),
            (after, before, True),
            (before, self.state(tab, {**defaults, "catalogFiltersCustomized": True}), True),
            (before, self.state(tab, {**defaults, "readerWidth": "wide"}), True),
            (before, self.state(tab, {**defaults, "agentConnector": True}), True),
            (before, self.state(tab, {**defaults, "agentConnector": 0}), True),
        ):
            with self.subTest(settings=new["settings"], simulator=simulator):
                with self.assertRaisesRegex(RuntimeError, "Settings or bookmarks changed"):
                    window_module.preservation(old, new, *args, simulator_comparison=simulator)


class ComparisonAdmissionTests(unittest.TestCase):
    def test_observations_without_runner_acceptance_are_diagnostic_only(self):
        for simulator, status in ((True, "ui_state_observed"), (False, "complete_observed_coalition")):
            with self.subTest(simulator=simulator):
                observed = {f"{role}/{page}": {"status": status}
                            for role in ("baseline", "ours") for page in ("wiki-home", "animal-body")}
                accepted = set()
                nonce = "3" * 32

                def accept(phase, receipt=nonce):
                    window_module.accept_comparison_checkpoint(
                        f"KIWIX_CHECKPOINT_ACCEPTED {phase} {receipt}", nonce, observed, accepted)

                accept("baseline/wiki-home")
                accept("ours/wiki-home")
                accept("baseline/animal-body")
                for phase, receipt in (("ours/animal-body", "4" * 32), ("ours/map", nonce),
                                       ("baseline/wiki-home", nonce)):
                    with self.assertRaisesRegex(RuntimeError, "runner checkpoint acceptance"):
                        accept(phase, receipt)
                pages = ("wiki-home", "animal-body")
                result = window_module.comparison_results(pages, simulator, "BA", accepted, observed)
                self.assertEqual(result["wiki-home"]["status"], "pending_visual_admission")
                self.assertEqual(result["animal-body"]["status"], "unavailable")
                diagnostic = result["animal-body"]["ui_checkpoints" if simulator else "measurements"]
                self.assertEqual(diagnostic["ours"], observed["ours/animal-body"])
                accept("ours/animal-body")
                result = window_module.comparison_results(pages, simulator, "BA", accepted, observed)
                self.assertEqual(result["animal-body"]["status"], "pending_visual_admission")


class FilteredSamplerOwnershipTests(unittest.TestCase):
    def test_filtered_capture_rejects_foreign_or_malformed_coalition_records(self):
        valid = {"pid": 42, "coalitionID": 17}
        for rows in ([], [valid, {"pid": 43, "coalitionID": 18}],
                     [valid, {"pid": 43, "coalitionID": True}], [valid, None]):
            with self.subTest(rows=rows), tempfile.TemporaryDirectory() as directory:
                window = window_module.Window(Path(directory), "host-only-fixture", 600)

                def external_snapshot(argv, *args, **kwargs):
                    Path(argv[-1]).write_text(json.dumps(rows))

                # Only the external response is supplied. A foreign/malformed
                # member must fail admission, not be dropped to produce a total.
                with patch.object(window_module, "command", side_effect=external_snapshot):
                    with self.assertRaises(RuntimeError):
                        window.filtered_processes("sample", "unused-host-fixture", "coalitionID", 17)

    def test_root_probe_rejects_pid_reused_by_another_executable(self):
        executable = "/private/var/containers/Bundle/Application/owned/Kiwix.app/Kiwix"
        processes = {"runningProcesses": [{"executable": "file://" + executable, "processIdentifier": 42}]}
        row = {"pid": 42, "execName": "/usr/libexec/unrelated", "startAbsTime": 123,
               "coalitionID": 17, "physFootprint": 4096}
        with tempfile.TemporaryDirectory() as directory:
            window = window_module.Window(Path(directory), "host-only-fixture", 600)

            def external_snapshot(argv, *args, **kwargs):
                Path(argv[-1]).write_text(json.dumps([row]))

            with patch.object(window, "ctl", return_value=processes), \
                    patch.object(window_module, "command", side_effect=external_snapshot):
                with self.assertRaises(RuntimeError):
                    window.memory_root("root", "unused-host-fixture", executable)


class CoreDeviceLaunchParserTests(unittest.TestCase):
    def test_fractional_copy_deadline_uses_whole_device_seconds_with_strict_host_bound(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(window_module.time, "monotonic", return_value=100):
                window = window_module.Window(Path(directory), "host-only-fixture", 600)
                for remaining, expected in ((9.75, "10"), (0.25, "1")):
                    with self.subTest(remaining=remaining), patch.object(window_module, "command") as run:
                        run.side_effect = subprocess.TimeoutExpired("devicectl", remaining)
                        with self.assertRaises(subprocess.TimeoutExpired):
                            window.ctl("copy", ["copy", "from"], 10, deadline=100 + remaining)
                        argv, host_timeout, _ = run.call_args.args
                        self.assertEqual(argv[argv.index("--timeout") + 1], expected)
                        self.assertEqual(host_timeout, remaining)
                with patch.object(window_module, "command") as run:
                    with self.assertRaises(TimeoutError):
                        window.ctl("expired", ["copy", "from"], 10, deadline=100)
                    run.assert_not_called()

    def test_malformed_success_inventory_raises_the_handoff_diagnostic(self):
        success = {"info": {"outcome": "success"}}
        with tempfile.TemporaryDirectory() as directory:
            window = window_module.Window(Path(directory), "host-only-fixture", 600)
            for contents in (success, {**success, "result": None}, {**success, "result": []}):
                def inventory(argv, *args, **kwargs):
                    receipt = Path(argv[argv.index("--json-output") + 1])
                    receipt.write_text(json.dumps(contents))

                with self.subTest(contents=contents), patch.object(window_module, "command", side_effect=inventory):
                    with self.assertRaisesRegex(RuntimeError, "Unexpected CoreDevice result: ours-map-open-files"):
                        window.require_hawaii_file("test.app", Path("archive.zim"), 1, float("inf"))

    @unittest.skipUnless(sys.platform == "darwin", "Requires Apple's devicectl argument parser")
    def test_launch_options_are_not_consumed_as_application_arguments(self):
        class CapturedCommand(Exception):
            pass

        with tempfile.TemporaryDirectory() as directory:
            # Never supply a real device. Stop before the transport and then
            # invoke only the vendor's eager help/parser path.
            window = window_module.Window(Path(directory), "HOST-PARSER-" + Path(directory).name, 600)
            captured = []

            def capture(argv, *args, **kwargs):
                captured.extend(str(value) for value in argv)
                raise CapturedCommand()

            with patch.object(window_module, "command", side_effect=capture):
                with self.assertRaises(CapturedCommand):
                    window.ctl("open", ["process", "launch", "--payload-url",
                                       "file:///fixture/Wikipedia.zim", "com.example.kiwix"])
            device_value_end = captured.index("--device") + 2
            captured.insert(device_value_end, "--help")
            parsed = subprocess.run(captured, capture_output=True, text=True, timeout=5)
            # With the broken ordering, --device and --help both became app
            # arguments and the actual parser rejected its missing device.
            self.assertEqual(parsed.returncode, 0, parsed.stdout + parsed.stderr)


class FreshNearbyStateTests(unittest.TestCase):
    bundle = "com.example.kiwix"
    present = {"files": [{"relativePath": "Application Support/" + bundle + "/state.json"}]}

    def test_existing_state_copy_failure_does_not_launch_or_fall_back(self):
        with tempfile.TemporaryDirectory() as directory:
            window = window_module.Window(Path(directory), "unused-host-fixture", 120)
            with patch.object(window, "ctl", side_effect=[self.present, RuntimeError("copy denied")]):
                with self.assertRaisesRegex(RuntimeError, "copy denied"):
                    window.initialized_state(self.bundle)

    def test_inventory_failures_never_initialize(self):
        for failure in (RuntimeError("transport disconnected"), RuntimeError("authorization denied")):
            with self.subTest(failure=str(failure)):
                window = window_module.Window(Path("unused"), "unused-host-fixture", 120)
                with patch.object(window, "ctl", side_effect=failure):
                    with self.assertRaisesRegex(RuntimeError, str(failure)):
                        window.initialized_state(self.bundle)

    def test_malformed_inventory_is_not_empty_state(self):
        for result in ({}, {"files": None}, {"files": {}}, {"files": [{}]}, {"files": [None]}):
            with self.subTest(result=result):
                window = window_module.Window(Path("unused"), "unused-host-fixture", 120)
                with patch.object(window, "ctl", return_value=result):
                    with self.assertRaisesRegex(RuntimeError, "Unexpected application file inventory"):
                        window.initialized_state(self.bundle)

    def test_initialization_launch_failure_propagates(self):
        window = window_module.Window(Path("unused"), "unused-host-fixture", 120)
        with patch.object(window, "ctl", side_effect=[{"files": []}, RuntimeError("launch denied")]):
            with self.assertRaisesRegex(RuntimeError, "launch denied"):
                window.initialized_state(self.bundle)

    def test_initialization_inventory_failure_propagates_without_copy(self):
        window = window_module.Window(Path("unused"), "unused-host-fixture", 120)
        with patch.object(window, "ctl", side_effect=[
                {"files": []}, {}, RuntimeError("transport disconnected")]):
            with self.assertRaisesRegex(RuntimeError, "transport disconnected"):
                window.initialized_state(self.bundle)

    def test_initialization_without_persisted_state_is_bounded_failure(self):
        window = window_module.Window(Path("unused"), "unused-host-fixture", 120)
        with patch.object(window, "ctl", side_effect=[{"files": []}, {}, {"files": []}]), \
                patch.object(window, "remaining", return_value=30), \
                patch.object(window_module.time, "monotonic", side_effect=[0, 16]):
            with self.assertRaisesRegex(RuntimeError, "App did not persist its ordinary initial state"):
                window.initialized_state(self.bundle)


class MacPublicationAuthorityTests(unittest.TestCase):
    archive = "dd8a2bd2-c05b-ac6c-8074-6c30e14803fb"
    publisher = "11111111-1111-4111-8111-111111111111"
    job_id = "22222222-2222-4222-8222-222222222222"

    def setUp(self):
        self.source = {"archive_id": self.archive, "file_name": "fixture.zim", "size": 1234, "sha256": "a" * 64}
        self.publication = {"publisher_id": self.publisher, "session_id": "b" * 32, "library_generation": 3}
        self.job = {"id": self.job_id, "fileName": "fixture.zim", "status": "complete",
                    "url": f"kiwix-library://public/{'b' * 32}/{self.publisher}/{self.archive}",
                    "transport": "quic-library", "downloaded": 1234, "total": 1234,
                    "publication": {"size": 1234, "sha256": "a" * 64}}
        self.job["destination"] = "/owned/archives/fixture.zim"
        self.state = {"books": [{"id": self.archive, "installationId": self.publisher, "managed": True,
                                 "path": self.job["destination"]}], "consumedAcquisitions": [self.job_id]}

    def test_accepts_only_new_complete_exact_publisher_session_job(self):
        self.assertEqual(window_module.mac_received_job({self.job_id: self.job}, {}, self.source,
                                                       self.publication, self.state), self.job)
        with self.assertRaises(RuntimeError):
            window_module.mac_received_job({self.job_id: self.job}, {self.job_id: self.job},
                                           self.source, self.publication, self.state)

    def test_matching_bytes_do_not_authorize_wrong_publication_or_stale_job(self):
        mutations = [
            {"url": self.job["url"].replace("b" * 32, "c" * 32)},
            {"url": self.job["url"].replace(self.publisher, self.job_id)},
            {"publication": {"size": 1234, "sha256": "c" * 64}},
            {"status": "paused"}, {"transport": "http"}, {"downloaded": 1233},
            {"id": self.publisher}, {"fileName": "other.zim"},
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.assertRaises(RuntimeError):
                window_module.mac_received_job({self.job_id: dict(self.job, **mutation)}, {},
                                               self.source, self.publication, self.state)

    def test_duplicate_filename_is_not_disambiguated_by_matching_hash(self):
        duplicate = dict(self.job, id=self.publisher)
        with self.assertRaises(RuntimeError):
            window_module.mac_received_job({self.job_id: self.job, self.publisher: duplicate}, {},
                                           self.source, self.publication, self.state)

    def test_job_must_be_consumed_for_exact_managed_installation(self):
        states = [
            dict(self.state, consumedAcquisitions=[]),
            dict(self.state, books=[dict(self.state["books"][0], path="/different/fixture.zim")]),
            dict(self.state, books=[dict(self.state["books"][0], managed=False)]),
            dict(self.state, books=[dict(self.state["books"][0], sourceReference={"provider": "unrelated"})]),
            dict(self.state, books=[dict(self.state["books"][0], installationId="")]),
        ]
        for state in states:
            with self.subTest(state=state), self.assertRaises((RuntimeError, ValueError)):
                window_module.mac_received_job({self.job_id: self.job}, {}, self.source, self.publication, state)

    def test_pair_job_uses_independently_observed_opaque_offer_not_archive_uuid(self):
        publication = dict(self.publication, offer_id="opaque/installation offer")
        exact = dict(self.job, url=self.job["url"].rsplit("/", 1)[0] + "/opaque%2Finstallation%20offer")
        self.assertEqual(window_module.mac_received_job({self.job_id: exact}, {}, self.source,
                                                       publication, self.state), exact)
        with self.assertRaises(RuntimeError):
            window_module.mac_received_job({self.job_id: self.job}, {}, self.source, publication, self.state)

    def capture(self, root, peer=None, generation=b"3", changed_app=False, symlink=False):
        bundle = "com.example.kiwix"
        apps = [{"bundleIdentifier": bundle,
                 "dataContainerPath": "/private/var/mobile/Containers/Data/Application/" + self.job_id}]
        observed = [dict(apps[0], dataContainerPath=apps[0]["dataContainerPath"].replace(self.job_id, self.publisher))] if changed_app else apps
        values = {"peer-id": (peer or self.publisher.encode()), "library-generation": generation}
        files = [{"relativePath": f"Application Support/{bundle}/localswarm/{name}",
                  "metadata": {"size": len(value)}, "resources": {"isSymbolicLink": symlink}}
                 for name, value in values.items()]
        window = window_module.Window(root, "host-only", 120)

        def ctl(label, args, timeout=15):
            if args[:2] == ["info", "apps"]:
                return {"apps": observed}
            if args[:2] == ["info", "files"]:
                return {"files": files}
            name = args[args.index("--source") + 1].rsplit("/", 1)[-1]
            Path(args[args.index("--destination") + 1]).write_bytes(values[name])
            return {}

        with patch.object(window, "ctl", side_effect=ctl):
            return window_module.iphone_publication(window, "source", bundle, {"device_receipt": apps})

    @posix_host
    def test_source_capture_is_persisted_generation_not_invented_session(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.capture(Path(directory)), {"publisher_id": self.publisher, "library_generation": 3})

    @posix_host
    def test_replaced_container_noncanonical_generation_and_symlinks_fail(self):
        for options in ({"changed_app": True}, {"generation": b"03"}, {"generation": b"0"},
                        {"generation": b"9007199254740992"}, {"symlink": True},
                        {"peer": b"AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"}):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as directory:
                with self.assertRaises((RuntimeError, ValueError)):
                    self.capture(Path(directory), **options)


class MacFrozenReceiptTests(unittest.TestCase):
    def test_ready_receipt_rejects_rebound_request_or_preparation(self):
        with tempfile.TemporaryDirectory() as directory:
            peer = object.__new__(window_module.MacPeer)
            peer.output = Path(directory)
            peer.binding = {"schema": 2, "mobile_platform": "ios", "mobile_device": "00008110-000A11CE0000001E",
                            "mobile_artifact_sha256": "d" * 64, "request_sha256": "a" * 64,
                            "prepared_sha256": "b" * 64, "nonce": "c" * 32}
            for key in peer.binding:
                changed = dict(peer.binding, **{key: "wrong"})
                (peer.output / "ready.json").write_text(json.dumps(changed))
                with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "not bound"):
                    peer.receipt("ready.json")

    def test_changed_prepared_artifact_is_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts = {}
            for field in ("helper", "lockfile", "executable", "browser"):
                path = root / field
                path.write_text(field)
                artifacts[field] = {"path": str(path), "sha256": window_module.digest(path)}
            receipt = root / "prepare.json"
            runtime = {"puppeteer_core": "25.16.0", "node_major": 24, "platform": "darwin", "arch": "arm64",
                       "node": {"path": "/owned/node", "sha256": "a" * 64}}
            receipt.write_text(json.dumps(dict(schema=1, runtime=runtime, **artifacts)))
            mac = {"tool": artifacts["helper"]["path"], "tool_sha256": artifacts["helper"]["sha256"],
                   "prepared": str(receipt), "prepared_sha256": window_module.digest(receipt)}
            with patch.object(window_module, "mac_runtime", return_value=runtime):
                window_module.validate_mac_prepared(mac)
                (root / "executable").write_text("replaced executable")
                with self.assertRaisesRegex(RuntimeError, "artifact changed: executable"):
                    window_module.validate_mac_prepared(mac)
            changes = [
                {"node_major": 25}, {"puppeteer_core": "25.17.0"},
                {"node": {"path": "/owned/node", "sha256": "b" * 64}},
                {"node": {"path": "/replaced/node", "sha256": "a" * 64}},
            ]
            for change in changes:
                with self.subTest(change=change), patch.object(window_module, "mac_runtime", return_value=dict(runtime, **change)):
                    with self.assertRaisesRegex(RuntimeError, "runtime/platform/architecture changed"):
                        window_module.validate_mac_prepared(mac)

    def test_publisher_must_remain_alive_until_owned_stop(self):
        peer = object.__new__(window_module.MacPeer)
        peer.mode = "publish"
        peer.process = Mock()
        peer.process.poll.return_value = 0
        peer.log = Mock()
        with self.assertRaisesRegex(RuntimeError, "before its owned stop"):
            peer.stop(complete=True)
        peer.process.stdin.close.assert_called_once()
        peer.log.close.assert_called_once()


class AndroidRadioAdmissionIsolationTests(unittest.TestCase):
    def test_apple_publication_never_substitutes_for_android_radio_proof(self):
        with self.assertRaisesRegex(RuntimeError, "disconnected STA/no-AP"):
            window_module.AndroidReceiver.validate_publication({
                "publisher_ready": True,
                "publication": {"publisher_id": "11111111-1111-4111-8111-111111111111",
                                "session_id": "a" * 32, "library_generation": 1},
                "topology": "apple-lan",
            })

    def test_every_existing_android_radio_gate_remains_required(self):
        proof = dict(publisher_ready=True, sta_disabled=True, no_ap_at_instrumentation_ready=True,
                     product_owned_ap_at_publish=True,
                     route_radio={"current_ap_verified": True, "ap_frequency_mhz": 5180})
        window_module.AndroidReceiver.validate_publication(proof)
        for key in ("publisher_ready", "sta_disabled", "no_ap_at_instrumentation_ready",
                    "product_owned_ap_at_publish", "route_radio"):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                window_module.AndroidReceiver.validate_publication({name: value for name, value in proof.items() if name != key})


class ReceiverWorkRetirementTests(unittest.TestCase):
    def setUp(self):
        fixture = MacPublicationAuthorityTests()
        fixture.setUp()
        self.source, self.state = fixture.source, fixture.state
        self.job = dict(fixture.job, url=fixture.job["url"].rsplit("/", 1)[0] + "/opaque-offer")
        self.observation = {"publication": fixture.publication,
                            "offer": {"id": "opaque-offer", "downloadIdentity": self.job["url"]}}
        self.unrelated = {"id": "44444444-4444-4444-8444-444444444444", "fileName": "owners-download.zim",
                          "url": "https://example.test/owners-download.zim", "destination": "/owners/data.zim",
                          "transport": "http", "status": "downloading", "downloaded": 100}
        self.baseline = {self.unrelated["id"]: self.unrelated}
        self.nonce = "c" * 32
        self.retired = ("KIWIX_RECEIVER_RETIRED " + self.nonce + "\n").encode()
        self.cancelled = ("KIWIX_RECEIVER_CANCELLED " + self.nonce + "\n").encode()

    def proof(self, job, output=None, admitted=True, possible_admission=True, unrelated=None):
        jobs = {self.unrelated["id"]: dict(self.unrelated, downloaded=200) if unrelated is None else unrelated}
        if job is not None:
            jobs[job["id"]] = job
        return window_module.receiver_retirement_proof(self.baseline, self.job if admitted else None,
            jobs, self.source, self.observation, self.state, self.nonce,
            self.retired if output is None else output, possible_admission)

    def test_browse_cancellation_with_no_admission_preserves_unrelated_progress(self):
        self.assertIs(self.proof(None, admitted=False, possible_admission=False)["receiver_work_retired"], True)

    def test_admission_race_does_not_treat_missing_journal_as_retirement(self):
        with self.assertRaisesRegex(RuntimeError, "in flight"):
            self.proof(None, admitted=False)
        with self.assertRaisesRegex(RuntimeError, "in flight"):
            self.proof(self.job, admitted=False)

    def test_download_and_verification_need_actual_scoped_cancellation_drain(self):
        for state in ("downloading", "verifying", "paused", "failed"):
            with self.subTest(state=state), self.assertRaisesRegex(RuntimeError, "retirement"):
                self.proof(dict(self.job, status=state))
        with self.assertRaisesRegex(RuntimeError, "status alone"):
            self.proof(dict(self.job, status="cancelled"))
        result = self.proof(dict(self.job, status="cancelled"), self.cancelled + self.retired)
        self.assertIs(result["receiver_owned_job_retired"], True)

    def test_completed_job_requires_consumed_managed_installation_not_just_terminal_label(self):
        self.assertIs(self.proof(self.job)["receiver_work_retired"], True)
        self.state["consumedAcquisitions"] = []
        with self.assertRaises(RuntimeError):
            self.proof(self.job)

    def test_wrong_publisher_or_unrelated_job_change_is_never_cancel_authority(self):
        with self.assertRaisesRegex(RuntimeError, "observed-offer"):
            self.proof(dict(self.job, url=self.job["url"].replace("b" * 32, "d" * 32)))
        with self.assertRaisesRegex(RuntimeError, "Unrelated download authority"):
            self.proof(self.job, unrelated=dict(self.unrelated, destination="/replaced/data.zim"))
        with self.assertRaisesRegex(RuntimeError, "one exact UI receipt"):
            self.proof(self.job, output=self.retired.replace(self.nonce.encode(), b"d" * 32))


@posix_host
class ReceiverCleanupDeadlineTests(unittest.TestCase):
    def test_early_cancellation_reaps_distinct_command_session_before_remote_confirmation_and_parent_escalation(self):
        elapsed = [0.0]
        processes = []
        events = []
        original_popen = subprocess.Popen
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(window_module.time, "time", side_effect=lambda: 1000 + elapsed[0]), \
                patch.object(window_module.time, "monotonic", side_effect=lambda: elapsed[0]):
            root = Path(directory)
            window = window_module.Window(root, "host-only-no-device", 600)
            controller = object.__new__(iphone_peer.ReceiverControl)
            controller.cleanup_deadline = None
            controller.request = {"owner_deadline": 1600, "nonce": "c" * 32}
            controller.observation = {"offer": {"downloadIdentity": "kiwix-library://public/session/peer/offer"}}
            window.cleanup_deadline = controller.begin_cleanup()
            plan = root / "runner.xctestrun"
            plan.write_bytes(window_module.plistlib.dumps({"Tests": {"BlueprintName": "KiwixPhoneWindowUI"}}))

            def journal(*args, **kwargs):
                # Delayed original-runner shutdown and journal stages consumed
                # most of the work interval, without borrowing the reap reserve.
                elapsed[0] += iphone_peer.RECEIVER_CLEANUP_SECONDS - iphone_peer.RECEIVER_FINAL_RUNNER_SECONDS - .05
                return {}

            def launch(argv, **kwargs):
                self.assertEqual(argv[0], "xcodebuild")
                self.assertIs(kwargs["start_new_session"], True)
                process = original_popen([sys.executable, "-c", "import time; time.sleep(2)"], **kwargs)
                processes.append(process)
                return process

            def remote_stop():
                self.assertEqual(len(processes), 1)
                self.assertIsNotNone(processes[0].poll(), "The separate command session must be reaped first")
                self.assertLess(processes[0].returncode, 0)
                events.append("command-reaped")
                elapsed[0] += 24  # all three bounded remote runner RPCs
                self.assertGreater(window.remaining(cleanup=True), 0)
                events.append("remote-runner-confirmed")
                return dict(cleanup_complete=True, host_processes_stopped=True, remote_runner_stopped=True)

            try:
                with patch.object(window_module, "nearby_jobs", side_effect=journal), \
                        patch.object(window_module.subprocess, "Popen", side_effect=launch), \
                        patch.object(window, "stop", side_effect=remote_stop), \
                        patch.object(window, "ctl", side_effect=AssertionError("No hardware in boundary test")):
                    with self.assertRaises(subprocess.TimeoutExpired):
                        window_module.retire_iphone_receiver(window, {"bundle_id": "owned.app"},
                            {"xctestrun": str(plan)}, {"file_name": "fixture.zim", "peer": "Source", "title": "Fixture"},
                            controller, {}, {}, "/before", "/after", {"device_receipt": []})
                self.assertEqual(events, ["command-reaped", "remote-runner-confirmed"])
                self.assertLess(elapsed[0], iphone_peer.RECEIVER_PARENT_GRACE_SECONDS)
                self.assertIs(window.retirement_cleanup_receipt["remote_runner_stopped"], True)
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=3)


class SharedPhoneDeadlineTests(unittest.TestCase):
    def test_action_deadline_never_borrows_other_phone_cleanup_interval(self):
        with tempfile.TemporaryDirectory() as directory:
            window = window_module.Window(Path(directory), "host-only", 600)
            window.action_deadline = window_module.time.time() - 1
            with self.assertRaises(TimeoutError):
                window.remaining()
            self.assertGreater(window.remaining(cleanup=True), 500)


class MacObserverResultTests(unittest.TestCase):
    def test_observer_requires_stable_readonly_proof_but_no_receiver_installation(self):
        peer = object.__new__(window_module.MacPeer)
        peer.mode = "observe"
        peer.process = Mock(returncode=0)
        peer.process.poll.return_value = 0
        peer.publication = {"publisher_id": MacPublicationAuthorityTests.publisher,
                            "session_id": "b" * 32, "library_generation": 3}
        result = dict(status="complete", cleanup_complete=True, preserved_before_books_settings_tabs=True,
                      publication=peer.publication, stopped=True, observed_source_stable=True,
                      paired_complete=True, selected_peer={"id": "actual-source"},
                      inventory={"receiptId": "actual-browse"}, offer={"id": "actual-offer"})
        peer.receipt = Mock(return_value=result)
        self.assertIs(peer.result(), result)
        for field in ("observed_source_stable", "paired_complete", "stopped", "cleanup_complete"):
            peer.receipt.return_value = dict(result, **{field: False})
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                peer.result()
        peer.receipt.return_value = dict(result, receivedhash="a" * 64)
        with self.assertRaises(RuntimeError):
            peer.result()


if __name__ == "__main__":
    unittest.main()
