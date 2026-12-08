"""Isolated release tests. No OA, network calls or real skill directories."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

INSTALLER = Path(__file__).resolve().parents[1] / 'site/robam-oa-agent/robam-oa-install.py'
spec = importlib.util.spec_from_file_location('robam_oa_install', INSTALLER)
release = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(release)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='robam-oa-installer-test-')
        self.root = Path(self.temp.name)
        self.target = self.root / 'not-created' / 'skills' / 'robam-oa'
        self.manifest = self.fixture('1.0.0')

    def tearDown(self):
        self.temp.cleanup()

    def fixture(self, version, additions=None, bad_hash=False, omit=()):
        directory = self.root / ('release-' + version)
        directory.mkdir(exist_ok=True)
        data = io.BytesIO()
        files = {
            'SKILL.md': '---\nname: robam-oa\ndescription: 办理老板 OA\n---\n预算、报销、会议、培训',
            'skill.json': json.dumps({'id': 'robam-oa', 'version': version, 'entry': 'SKILL.md'}),
            'dependencies.json': json.dumps({'system': [], 'optional': {'python': ['pdfplumber']}}),
            'agents/openai.yaml': 'interface:\n  display_name: 老板OA流程专家\n',
            'references/expense-form.md': 'Expense form ' + version,
            'references/reimbursement-form.md': 'Reimbursement form ' + version,
            'references/meeting-form.md': 'Meeting form ' + version,
            'references/training-form.md': 'Training form ' + version,
            'scripts/extract_invoice_data.py': '# synthetic offline extraction fixture\n',
            'scripts/robam_oa_release.py': '# synthetic release fixture\n',
            'capabilities.json': json.dumps({'version': version, 'capabilities': [{'id': 'expense'}]}),
            'VERSION_CONTEXT.md': '# ROBAM OA\nVersion ' + version,
        }
        with zipfile.ZipFile(data, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                if name not in omit:
                    archive.writestr('robam-oa/' + name, content)
            for name, content in additions or []:
                archive.writestr(name, content)
        blob = data.getvalue()
        (directory / 'package.zip').write_bytes(blob)
        document = {
            'id': 'robam-oa', 'version': version, 'min_python': '3.10', 'released_at': '2026-12-08',
            'package': {'url': 'package.zip', 'sha256': '0' * 64 if bad_hash else hashlib.sha256(blob).hexdigest(), 'bytes': len(blob)},
            'capabilities': [{'id': 'expense', 'name': '费用申请', 'since': version}], 'changes': ['OA workflows']
        }
        path = directory / 'manifest.json'
        path.write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
        return path

    def snapshot(self, directory):
        return {str(p.relative_to(directory)): p.read_bytes() for p in directory.rglob('*') if p.is_file()}

    def test_doctor_is_read_only_for_codex_and_workbuddy(self):
        for agent in ('codex', 'workbuddy'):
            before = self.snapshot(self.root)
            result = release.doctor(self.manifest, agent, self.target)
            self.assertEqual(result['status'], 'ready')
            self.assertEqual(result['browser']['status'], 'agent-check-required')
            self.assertEqual(result['optional_dependencies'][0]['name'], 'pdfplumber')
            self.assertFalse(self.target.parent.exists())
            self.assertEqual(before, self.snapshot(self.root))

    def test_first_install_and_bootstrap_noop_for_both_hosts(self):
        for agent in ('codex', 'workbuddy'):
            target = self.root / agent / 'skills' / 'robam-oa'
            result = release.bootstrap(self.manifest, agent, target)
            self.assertEqual(result['status'], 'installed')
            self.assertTrue((target / 'SKILL.md').is_file())
            self.assertEqual(release.installed_version(target), '1.0.0')
            before = self.snapshot(target)
            result = release.bootstrap(self.manifest, agent, target)
            self.assertEqual(result['status'], 'noop')
            self.assertEqual(before, self.snapshot(target))
            self.assertEqual(release.local_capabilities(target)['capabilities'][0]['id'], 'expense')
            self.assertIn('1.0.0', (target / 'VERSION_CONTEXT.md').read_text())

    def test_cli_doctor_capabilities_context(self):
        result = subprocess.run([sys.executable, str(INSTALLER), 'bootstrap', '--agent', 'workbuddy', '--manifest', str(self.manifest), '--install-dir', str(self.target)], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout)['status'], 'installed')
        for command in ('capabilities', 'context'):
            result = subprocess.run([sys.executable, str(INSTALLER), command, '--skill-dir', str(self.target)], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout)['version'], '1.0.0')

    def test_update_is_explicit_keeps_configuration_and_backup(self):
        release.bootstrap(self.manifest, 'codex', self.target)
        (self.target / 'config.json').write_text('{"department":"用户设置"}', encoding='utf-8')
        (self.target / 'user').mkdir()
        (self.target / 'user/preferences.json').write_text('{"preferredRoom":"304"}')
        next_manifest = self.fixture('1.1.0')
        original = self.snapshot(self.target)
        result = release.bootstrap(next_manifest, 'codex', self.target)
        self.assertEqual(result['status'], 'update-available')
        self.assertEqual(original, self.snapshot(self.target))
        result = release.install_release(next_manifest, self.target)
        self.assertEqual(result['status'], 'updated')
        self.assertEqual(release.installed_version(self.target), '1.1.0')
        self.assertEqual((self.target / 'config.json').read_text(), '{"department":"用户设置"}')
        self.assertTrue((self.target / 'user/preferences.json').is_file())
        self.assertEqual(self.snapshot(Path(result['backup'])), original)
        history = (self.target / '.robam-oa/versions.jsonl').read_text().splitlines()
        self.assertEqual(len(history), 2)
        self.assertEqual(json.loads(history[-1])['previous'], '1.0.0')

    def test_hash_failure_does_not_create_target_parent(self):
        invalid = self.fixture('1.1.0', bad_hash=True)
        with self.assertRaisesRegex(release.ReleaseError, 'SHA256'):
            release.install_release(invalid, self.target)
        self.assertFalse(self.target.parent.exists())
        self.assertFalse((self.root / 'escape').exists())

    def test_malicious_archive_has_no_target_writes(self):
        for unsafe in ('robam-oa/../../escape', 'robam-oa/../escape', '/escape', 'robam-oa/CON.txt', 'robam-oa/x\\escape', 'robam-oa/a:b', 'robam-oa/config.json'):
            with self.subTest(unsafe=unsafe):
                invalid = self.fixture('1.1.0', [(unsafe, 'unsafe')])
                with self.assertRaises(release.ReleaseError):
                    release.install_release(invalid, self.target)
                self.assertFalse(self.target.parent.exists())
                self.assertFalse((self.root / 'escape').exists())

    def test_failed_update_preserves_old_installation(self):
        release.bootstrap(self.manifest, 'workbuddy', self.target)
        original = self.snapshot(self.target)
        invalid = self.fixture('1.1.0', [('robam-oa/../../escape', 'unsafe')])
        with self.assertRaises(release.ReleaseError):
            release.install_release(invalid, self.target)
        self.assertEqual(original, self.snapshot(self.target))
        self.assertEqual(list(self.target.parent.glob('.robam-oa*')), [])

    def test_same_origin_and_https_enforced(self):
        for url in ('https://other.example/package.zip', 'http://aiwork.myroki.com/package.zip', '//other.example/package.zip'):
            with self.assertRaises(release.ReleaseError):
                release.resolve_package('https://aiwork.myroki.com/skill/robam-oa-agent/manifest.json', url)
        with self.assertRaises(release.ReleaseError):
            release.fetch_bytes('http://aiwork.myroki.com/package.zip')

    def test_auto_host_requires_unique_evidence(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(release.ReleaseError):
                release.resolve_agent('auto')
            self.assertEqual(release.doctor(self.manifest, 'auto', self.target)['status'], 'needs-agent-context')
        with patch.dict(os.environ, {'CODEX_THREAD_ID':'isolated-test'}, clear=True):
            self.assertEqual(release.resolve_agent('auto'), 'codex')
        with patch.dict(os.environ, {'WORKBUDDY_THREAD_ID':'isolated-test'}, clear=True):
            self.assertEqual(release.resolve_agent('auto'), 'workbuddy')
        with patch.dict(os.environ, {'CODEX_THREAD_ID':'isolated-test', 'WORKBUDDY_THREAD_ID':'isolated-test'}, clear=True):
            with self.assertRaises(release.ReleaseError):
                release.resolve_agent('auto')

    def test_unknown_workbuddy_path_is_not_guessed(self):
        isolated_home = self.root / 'isolated-home'
        isolated_home.mkdir()
        with patch.object(release.Path, 'home', return_value=isolated_home), patch.dict(os.environ, {}, clear=True):
            result = release.doctor(self.manifest, 'workbuddy')
            self.assertEqual(result['status'], 'needs-install-path')
            self.assertFalse((isolated_home / '.workbuddy').exists())
            (isolated_home / '.workbuddy/skills').mkdir(parents=True)
            self.assertEqual(release.default_install_dir('workbuddy'), isolated_home / '.workbuddy/skills/robam-oa')
            self.assertEqual(release.default_install_dir('codex'), isolated_home / '.codex/skills/robam-oa')

    def test_refuses_unrelated_directory_and_incomplete_install(self):
        self.target.mkdir(parents=True)
        (self.target / 'unrelated.txt').write_text('untouched')
        original = self.snapshot(self.target)
        result = release.bootstrap(self.manifest, 'codex', self.target)
        self.assertEqual(result['status'], 'needs-install-path')
        self.assertEqual(original, self.snapshot(self.target))
        (self.target / 'skill.json').write_text('{"id":"robam-oa","version":"1.0.0"}')
        result = release.doctor(self.manifest, 'codex', self.target)
        self.assertEqual(result['status'], 'incomplete-install')
        self.assertIn('SKILL.md', result['message'])

    def test_required_business_files_refused_before_target_write(self):
        required = ('SKILL.md', 'skill.json', 'dependencies.json', 'agents/openai.yaml',
                    'references/expense-form.md', 'references/reimbursement-form.md',
                    'references/meeting-form.md', 'references/training-form.md',
                    'scripts/extract_invoice_data.py', 'scripts/robam_oa_release.py',
                    'capabilities.json', 'VERSION_CONTEXT.md')
        for missing in required:
            with self.subTest(missing=missing):
                invalid = self.fixture('1.1.0', omit=(missing,))
                with self.assertRaisesRegex(release.IncompleteInstallError, missing.replace('.', r'\.')):
                    release.install_release(invalid, self.target)
                self.assertFalse(self.target.parent.exists())

    def test_incomplete_update_package_keeps_existing_install(self):
        release.bootstrap(self.manifest, 'codex', self.target)
        original = self.snapshot(self.target)
        for missing in ('references/reimbursement-form.md', 'scripts/extract_invoice_data.py', 'scripts/robam_oa_release.py'):
            with self.subTest(missing=missing):
                invalid = self.fixture('1.1.0', omit=(missing,))
                with self.assertRaises(release.IncompleteInstallError):
                    release.install_release(invalid, self.target)
                self.assertEqual(original, self.snapshot(self.target))
                self.assertEqual(list(self.target.parent.glob('.robam-oa*')), [])

    def test_doctor_incomplete_install_never_returns_noop(self):
        release.bootstrap(self.manifest, 'workbuddy', self.target)
        for missing in ('references/training-form.md', 'scripts/robam_oa_release.py', 'skill.json'):
            with self.subTest(missing=missing):
                path = self.target / missing
                saved = path.read_bytes()
                path.unlink()
                original = self.snapshot(self.target)
                diagnosis = release.doctor(self.manifest, 'workbuddy', self.target)
                self.assertEqual(diagnosis['status'], 'incomplete-install')
                self.assertIn(missing, diagnosis['missing_files'])
                self.assertFalse(diagnosis['ready_to_install'])
                result = release.bootstrap(self.manifest, 'workbuddy', self.target)
                self.assertEqual(result['status'], 'incomplete-install')
                self.assertEqual(original, self.snapshot(self.target))
                path.write_bytes(saved)

    def test_required_path_must_be_regular_file(self):
        invalid = self.fixture('1.1.0', additions=[('robam-oa/references/meeting-form.md/', '')], omit=('references/meeting-form.md',))
        with self.assertRaises(release.IncompleteInstallError):
            release.install_release(invalid, self.target)
        self.assertFalse(self.target.parent.exists())
        release.bootstrap(self.manifest, 'codex', self.target)
        path = self.target / 'references/training-form.md'
        path.unlink()
        path.symlink_to(self.target / 'references/meeting-form.md')
        self.assertEqual(release.doctor(self.manifest, 'codex', self.target)['status'], 'incomplete-install')

    def test_downgrade_refused(self):
        newer = self.fixture('2.0.0')
        release.bootstrap(newer, 'workbuddy', self.target)
        original = self.snapshot(self.target)
        self.assertEqual(release.bootstrap(self.manifest, 'workbuddy', self.target)['status'], 'noop')
        with self.assertRaisesRegex(release.ReleaseError, '降级'):
            release.install_release(self.manifest, self.target)
        self.assertEqual(original, self.snapshot(self.target))


if __name__ == '__main__':
    unittest.main(verbosity=2)
