"""
Functional tests for the command line interface, ``python -m xmodem``.
"""
import os
import subprocess
import sys

import pytest

import xmodem
from .accessories import recv_prog, send_prog

CLI = (sys.executable, '-m', 'xmodem', '--timeout', '5')
PAD = b'\x1a'

needs_rb = pytest.mark.skipif(recv_prog is None, reason='rb not found')
needs_sb = pytest.mark.skipif(send_prog is None, reason='sb not found')


def _popen(args, cwd, **kwargs):
    # tests run in a temporary directory, as rb may refuse absolute paths
    root = os.path.dirname(os.path.dirname(os.path.abspath(xmodem.__file__)))
    path = os.pathsep.join(filter(None, [root, os.environ.get('PYTHONPATH')]))
    return subprocess.Popen(args, cwd=str(cwd),
                            env=dict(os.environ, PYTHONPATH=path), **kwargs)


def _connect(sender, receiver, cwd):
    """ Run both programs connected to each other, return exit statuses. """
    to_receiver, from_sender = os.pipe()
    to_sender, from_receiver = os.pipe()
    procs = [_popen(sender, cwd, stdin=to_sender, stdout=from_sender),
             _popen(receiver, cwd, stdin=to_receiver, stdout=from_receiver)]
    for fd in (to_receiver, from_sender, to_sender, from_receiver):
        os.close(fd)
    try:
        return [proc.wait(timeout=60) for proc in procs]
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def _verify(tmp_path, data, block_size):
    received = (tmp_path / 'out.bin').read_bytes()
    assert received[:len(data)] == data
    padding = received[len(data):]
    assert len(padding) < block_size
    assert padding == PAD * len(padding)


@pytest.fixture
def data(tmp_path):
    # contains all byte values and more than 256 blocks, last one is partial
    content = bytes(range(256)) * 150 + b'end'
    (tmp_path / 'in.bin').write_bytes(content)
    return content


@needs_rb
@pytest.mark.parametrize('mode, block_size', [('xmodem', 128),
                                              ('xmodem1k', 1024)])
def test_cli_send_to_rb(tmp_path, data, mode, block_size):
    status = _connect(CLI + ('--mode', mode, 'send', 'in.bin'),
                      (recv_prog, '--xmodem', '--quiet', 'out.bin'), tmp_path)
    assert status == [0, 0]
    _verify(tmp_path, data, block_size)


@needs_sb
@pytest.mark.parametrize('args, block_size', [((), 128), (('--1k',), 1024)])
def test_cli_recv_from_sb(tmp_path, data, args, block_size):
    status = _connect((send_prog, '--xmodem', '--quiet') + args + ('in.bin',),
                      CLI + ('recv', 'out.bin'), tmp_path)
    assert status == [0, 0]
    _verify(tmp_path, data, block_size)


@pytest.mark.parametrize('mode, block_size', [('xmodem', 128),
                                              ('xmodem1k', 1024)])
def test_cli_send_to_cli_recv(tmp_path, data, mode, block_size):
    status = _connect(CLI + ('--mode', mode, 'send', 'in.bin'),
                      CLI + ('recv', 'out.bin'), tmp_path)
    assert status == [0, 0]
    _verify(tmp_path, data, block_size)


@pytest.mark.parametrize('args, replies, exit_status, message', [
    (('send', 'in.bin'), b'\x18\x18', 1, b'transfer failed'),
    (('send', 'in.bin'), b'', 1, b'connection closed'),
    (('recv', 'out.bin'), b'', 1, b'connection closed'),
    (('send', 'missing.bin'), b'', 1, b'missing.bin'),
    (('recv', 'missing/out.bin'), b'', 1, b'missing/out.bin'),
    ((), b'', 2, b'usage'),
])
def test_cli_failure(tmp_path, data, args, replies, exit_status, message):
    """ Verify failures give an error on stderr and a non-zero status. """
    proc = _popen(CLI + args, tmp_path, stdin=subprocess.PIPE,
                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    _, stderr = proc.communicate(replies, timeout=30)
    assert proc.returncode == exit_status
    assert message in stderr
    assert b'Traceback' not in stderr
