"""The deploy's build stamp: what a VM that is not a git checkout reports about itself."""

import json

from src.common import version


def test_a_checkout_that_was_not_deployed_has_no_stamp(tmp_path):
    assert version.get_build_stamp(tmp_path) is None


def test_the_stamp_written_by_the_deploy_tool_is_read_back(tmp_path):
    stamp = {'version': '1.37.0', 'commit': 'd0fca8f5', 'branch': 'port/capture', 'dirty': False,
             'deployed_at': '2026-12-14T03:00:00Z', 'lock_sha256': 'ab' * 32,
             'files': ['src/modules/capture.py'], 'folders': ['wheelhouse']}
    # PowerShell 5.1's Out-File -Encoding utf8 starts the file with a byte-order mark
    (tmp_path / version.BUILD_STAMP).write_bytes(b'\xef\xbb\xbf' + json.dumps(stamp).encode('utf-8'))
    assert version.get_build_stamp(tmp_path) == stamp


def test_a_damaged_or_foreign_stamp_is_no_stamp(tmp_path):
    (tmp_path / version.BUILD_STAMP).write_text('{"version": ', encoding='utf-8')
    assert version.get_build_stamp(tmp_path) is None
    (tmp_path / version.BUILD_STAMP).write_text('["not", "a", "stamp"]', encoding='utf-8')
    assert version.get_build_stamp(tmp_path) is None
