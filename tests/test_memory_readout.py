"""The memory readout: what the machine has left and which programs hold the rest (status server /memory).

The guests ran short of memory (2026-12-09) and the host only sees a VM's total.
"""

import json
import threading
import urllib.request
from http.server import HTTPServer

import pytest
from src.common import sysinfo
from src.modules import status_server


def test_memory_status_reads_this_machine():
    status = sysinfo.memory_status()
    assert set(status) == {'total_mb', 'free_mb', 'used_percent', 'commit_mb', 'commit_limit_mb'}
    assert 0 < status['free_mb'] <= status['total_mb']
    assert 0 < status['commit_mb'] <= status['commit_limit_mb']
    assert sysinfo.free_memory_mb() == pytest.approx(status['free_mb'], abs=512)


def test_top_processes_reads_this_machine():
    top = sysinfo.top_processes(5)
    assert 1 <= len(top) <= 5
    assert all(set(entry) == {'name', 'processes', 'working_set_mb', 'private_mb'} for entry in top)
    private = [entry['private_mb'] for entry in top]
    assert private == sorted(private, reverse=True)


def test_processes_of_one_program_are_added_up_and_ranked_by_private_memory(monkeypatch):
    mb = sysinfo.MB
    monkeypatch.setattr(sysinfo, '_processes', lambda: [
        ('MapleStory.exe', 3000 * mb, 4000 * mb), ('chrome.exe', 100 * mb, 300 * mb),
        ('chrome.exe', 200 * mb, 500 * mb), ('python.exe', 400 * mb, 600 * mb)])
    assert sysinfo.top_processes(2) == [
        {'name': 'MapleStory.exe', 'processes': 1, 'working_set_mb': 3000, 'private_mb': 4000},
        {'name': 'chrome.exe', 'processes': 2, 'working_set_mb': 300, 'private_mb': 800}]


def test_a_machine_that_cannot_be_read_gives_nothing_not_an_error(monkeypatch):
    def refused():
        raise OSError('access denied')
    monkeypatch.setattr(sysinfo, '_processes', refused)
    monkeypatch.setattr(sysinfo, '_status', refused)
    assert sysinfo.top_processes() == [] and sysinfo.memory_status() is None
    assert sysinfo.free_memory_mb() is None


def test_the_status_server_serves_the_readout(monkeypatch):
    monkeypatch.setattr(sysinfo, 'memory_status', lambda: {'total_mb': 8192, 'free_mb': 900})
    asked = []
    monkeypatch.setattr(sysinfo, 'top_processes', lambda count=15: asked.append(count) or [{'name': 'a.exe'}])
    server = HTTPServer(('127.0.0.1', 0), status_server._StatusRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f'http://127.0.0.1:{server.server_address[1]}'
        with urllib.request.urlopen(base + '/memory', timeout=5) as response:
            first = json.loads(response.read())
        with urllib.request.urlopen(base + '/memory?top=999', timeout=5) as response:
            json.loads(response.read())
    finally:
        server.shutdown()
        server.server_close()
    assert first == {'memory': {'total_mb': 8192, 'free_mb': 900}, 'processes': [{'name': 'a.exe'}]}
    assert asked == [15, status_server.MAX_MEMORY_TOP]          # never more than the cap
