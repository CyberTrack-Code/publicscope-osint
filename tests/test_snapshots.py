"""Verify the local FTS5 release corpus with an external OS socket observer."""

import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import psutil


def child(*arguments):
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"OPENAI_API_KEY", "OPENROUTER_API_KEY"}}
    return subprocess.Popen([sys.executable, "-u", "-m", *arguments], env=environment, text=True,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def socket_types(pid):
    try:
        root = psutil.Process(pid)
        processes = [root, *root.children(recursive=True)]
    except psutil.NoSuchProcess:
        return set(), set()
    kinds = set()
    for process in processes:
        try:
            kinds.update(entry.type for entry in process.net_connections(kind="inet"))
        except psutil.NoSuchProcess:
            pass
    return kinds, {process.pid for process in processes}


def loopback_canary():
    with (socket.socket() as server, socket.socket() as client,
          socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as datagram):
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        client.connect(server.getsockname())
        with server.accept()[0]:
            datagram.bind(("127.0.0.1", 0))
            sys.stdin.readline()


def release_child(process):
    # Close stdin to release an armed loopback canary. The benchmark needs no input.
    try:
        process.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            for owned in psutil.Process(process.pid).children(recursive=True):
                owned.kill()
        except psutil.NoSuchProcess:
            pass
        process.kill()
        process.communicate()


def test_os_observer_detects_tcp_and_udp_canaries():
    deadline = time.monotonic() + 10
    expected = {socket.SOCK_STREAM, socket.SOCK_DGRAM}
    with child("tests.test_snapshots", "--canary") as process:
        try:
            while process.poll() is None and time.monotonic() < deadline:
                observed, _ = socket_types(process.pid)
                if expected <= observed:
                    break
                time.sleep(0.05)
            else:
                raise AssertionError("The OS observer missed a loopback TCP or UDP canary.")
            print("V12-G4/G8 OS process-tree canary: loopback TCP connection and UDP endpoint both detected.")
        finally:
            release_child(process)
        assert process.returncode == 0


def verify_warehouse(runtime):
    deadline = time.monotonic() + 240
    observations = 0
    seen = set()
    with child("tests.v10_snapshot_benchmark", "--runtime", str(runtime), "--warm-samples", "500") as process:
        try:
            while process.poll() is None:
                assert time.monotonic() < deadline, "Warehouse benchmark exceeded its deadline"
                kinds, pids = socket_types(process.pid)
                observations += bool(pids)
                seen.update(pids)
                assert not kinds, "OS observer detected a TCP or UDP endpoint in the warehouse process tree"
                time.sleep(0.05)
            stdout, stderr = process.communicate()
            assert process.returncode == 0, stderr
            assert observations > 0 and "admitted rows=152803 | queries=120" in stdout and "socket events=0" in stdout
            print(stdout, end="")
            print(f"V12-G4/G8 OS observation: {observations} process-tree samples, {len(seen)} PIDs, "
                  "zero TCP/UDP endpoints. Python socket and subprocess audit blocked attempts throughout.")
        finally:
            if process.poll() is None:
                release_child(process)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--canary", action="store_true")
    parser.add_argument("--runtime", type=Path)
    args = parser.parse_args()
    if args.canary:
        loopback_canary()
    elif args.runtime:
        test_os_observer_detects_tcp_and_udp_canaries()
        verify_warehouse(args.runtime)
    else:
        parser.error("Supply the local release warehouse with --runtime.")
