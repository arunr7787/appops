#!/usr/bin/env python3
"""Test the execution flow: PATH fix and command execution."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import actions

def test_kubectl_path():
    """Verify kubectl is found in PATH."""
    result = actions.execute_command("which kubectl")
    assert result["success"], f"kubectl not found: {result}"
    assert "/opt/homebrew/bin" in result["stdout"] or "/usr/local/bin" in result["stdout"], \
        f"kubectl not in expected path: {result['stdout']}"
    print(f"✓ kubectl found at {result['stdout']}")

def test_echo():
    """Verify basic command execution."""
    result = actions.execute_command("echo hello")
    assert result["success"], f"echo failed: {result}"
    assert result["stdout"] == "hello", f"unexpected output: {result['stdout']}"
    print(f"✓ echo command works")

def test_exit_code():
    """Verify exit code handling."""
    result = actions.execute_command("exit 42")
    assert not result["success"], "exit 42 should fail"
    assert result["returncode"] == 42, f"unexpected exit code: {result['returncode']}"
    print(f"✓ exit code handling works")

def test_stderr():
    """Verify stderr capture."""
    result = actions.execute_command("echo error >&2; exit 1")
    assert not result["success"], "command should fail"
    assert "error" in result["stderr"], f"stderr not captured: {result['stderr']}"
    print(f"✓ stderr capture works")

def test_timeout():
    """Verify timeout handling."""
    result = actions.execute_command("sleep 5", timeout=1)
    assert not result["success"], "timeout should fail"
    assert result["returncode"] == -1, f"unexpected return code: {result['returncode']}"
    assert "timed out" in result["stderr"], f"unexpected error: {result['stderr']}"
    print(f"✓ timeout handling works")

if __name__ == "__main__":
    test_kubectl_path()
    test_echo()
    test_exit_code()
    test_stderr()
    test_timeout()
    print("\n✅ All execution tests passed")