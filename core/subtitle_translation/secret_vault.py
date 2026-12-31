"""Zero-dependency OS keychain secret vault matching ``apps/desktop/src-tauri/src/keychain.rs``.

Supports Windows Credential Manager (via ``advapi32.dll`` ctypes), macOS Keychain
(``/usr/bin/security``), and Linux Secret Service (``secret-tool``). Restricts keys to
strict uppercase env-style identifiers (``^[A-Z][A-Z0-9_]{1,63}$``) under the
``SubFlowParakeet/`` namespace.
"""

from __future__ import annotations

import contextvars
import ctypes
import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

SERVICE_PREFIX = "SubFlowParakeet"
KEYCHAIN_REF_PREFIX = "keychain:"
SECRET_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}\Z", re.ASCII)
_DISABLE_ENV_VAR = "SUBFLOW_DISABLE_KEYCHAIN"
_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})
_SUBPROCESS_TIMEOUT_SECONDS = 10.0
_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2
_ERROR_NOT_FOUND = 1168
_WINDOWS_MAX_BLOB_BYTES = 2560


class VaultBackend(Protocol):
    """Protocol implemented by native and in-memory test vault backends."""

    def status(self) -> dict[str, Any]: ...

    def get_secret(self, key: str) -> str | None: ...

    def set_secret(self, key: str, value: str) -> None: ...

    def delete_secret(self, key: str) -> bool: ...


_BACKEND_OVERRIDE: contextvars.ContextVar[VaultBackend | None] = contextvars.ContextVar(
    "subflow_vault_backend_override",
    default=None,
)


def validate_secret_key(raw: str) -> str:
    """Validate and normalize an uppercase environment-style secret key."""
    if not isinstance(raw, str):
        raise ValueError("Secret key must be a string")
    key = raw.strip()
    if not SECRET_KEY_RE.fullmatch(key):
        raise ValueError(
            "Secret key must be 2-64 chars, start with A-Z, and contain only A-Z, 0-9, or '_'"
        )
    return key


def is_keychain_ref(value: str | None) -> bool:
    """Return True when ``value`` begins with the ``keychain:`` reference prefix."""
    return isinstance(value, str) and value.strip().startswith(KEYCHAIN_REF_PREFIX)


def parse_keychain_ref(value: str | None) -> str | None:
    """Extract and validate the key name from ``keychain:<KEY>``, or return None for plaintext."""
    if value is None or not is_keychain_ref(value):
        return None
    raw_key = value.strip()[len(KEYCHAIN_REF_PREFIX) :]
    return validate_secret_key(raw_key)


def format_keychain_ref(key: str) -> str:
    """Format a validated secret key as ``keychain:<KEY>``."""
    return f"{KEYCHAIN_REF_PREFIX}{validate_secret_key(key)}"


def _target_name_for(key: str) -> str:
    return f"{SERVICE_PREFIX}/{key}"


def _platform_name() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


def _is_keychain_disabled() -> bool:
    return os.environ.get(_DISABLE_ENV_VAR, "").strip().lower() in _TRUTHY_VALUES


def _disabled_status() -> dict[str, Any]:
    return {
        "available": False,
        "backend_label": f"Keychain disabled ({_DISABLE_ENV_VAR})",
        "platform": _platform_name(),
    }


class _FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", ctypes.c_uint32),
        ("dwHighDateTime", ctypes.c_uint32),
    ]


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", ctypes.c_uint32),
        ("Type", ctypes.c_uint32),
        ("TargetName", ctypes.c_wchar_p),
        ("Comment", ctypes.c_wchar_p),
        ("LastWritten", _FILETIME),
        ("CredentialBlobSize", ctypes.c_uint32),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", ctypes.c_uint32),
        ("AttributeCount", ctypes.c_uint32),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", ctypes.c_wchar_p),
        ("UserName", ctypes.c_wchar_p),
    ]


class _WindowsKeychainBackend:
    """Windows Credential Manager backend binary-compatible with Rust ``keychain.rs``."""

    def __init__(self) -> None:
        self._advapi32: Any | None = None

    def _load_advapi32(self) -> Any:
        if sys.platform != "win32":
            raise RuntimeError("Windows Credential Manager is only available on Windows")
        if self._advapi32 is None:
            lib = ctypes.WinDLL("advapi32", use_last_error=True)
            lib.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), ctypes.c_uint32]
            lib.CredWriteW.restype = ctypes.c_int32
            lib.CredReadW.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)),
            ]
            lib.CredReadW.restype = ctypes.c_int32
            lib.CredDeleteW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
            lib.CredDeleteW.restype = ctypes.c_int32
            lib.CredFree.argtypes = [ctypes.c_void_p]
            lib.CredFree.restype = None
            self._advapi32 = lib
        return self._advapi32

    def status(self) -> dict[str, Any]:
        try:
            self._load_advapi32()
            available = True
        except (OSError, RuntimeError):
            available = False
        return {
            "available": available,
            "backend_label": "Windows 凭据管理器 (DPAPI)",
            "platform": "windows",
        }

    def set_secret(self, key: str, value: str) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Windows Credential Manager is only available on Windows")
        raw = value.encode("utf-8")
        if len(raw) > _WINDOWS_MAX_BLOB_BYTES:
            raise ValueError(f"Secret '{key}' exceeds Windows Credential Manager limit ({_WINDOWS_MAX_BLOB_BYTES} bytes)")
        advapi32 = self._load_advapi32()
        blob_buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw) if raw else None
        blob_ptr = (
            ctypes.cast(blob_buf, ctypes.POINTER(ctypes.c_ubyte))
            if blob_buf is not None
            else ctypes.POINTER(ctypes.c_ubyte)()
        )
        cred = _CREDENTIALW(
            Flags=0,
            Type=_CRED_TYPE_GENERIC,
            TargetName=_target_name_for(key),
            Comment=None,
            LastWritten=_FILETIME(0, 0),
            CredentialBlobSize=len(raw),
            CredentialBlob=blob_ptr,
            Persist=_CRED_PERSIST_LOCAL_MACHINE,
            AttributeCount=0,
            Attributes=None,
            TargetAlias=None,
            UserName=key,
        )
        ok = advapi32.CredWriteW(ctypes.byref(cred), 0)
        if not ok:
            err = ctypes.get_last_error()
            raise RuntimeError(f"Failed to write Windows credential '{key}' (code {err})")

    def get_secret(self, key: str) -> str | None:
        if sys.platform != "win32":
            raise RuntimeError("Windows Credential Manager is only available on Windows")
        advapi32 = self._load_advapi32()
        cred_ptr = ctypes.POINTER(_CREDENTIALW)()
        ok = advapi32.CredReadW(_target_name_for(key), _CRED_TYPE_GENERIC, 0, ctypes.byref(cred_ptr))
        if not ok:
            err = ctypes.get_last_error()
            if err == _ERROR_NOT_FOUND:
                return None
            raise RuntimeError(f"Failed to read Windows credential '{key}' (code {err})")
        try:
            cred = cred_ptr.contents
            if not cred.CredentialBlob or cred.CredentialBlobSize == 0:
                return ""
            raw = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            return raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(f"Windows credential '{key}' is not valid UTF-8") from error
        finally:
            if cred_ptr:
                advapi32.CredFree(ctypes.cast(cred_ptr, ctypes.c_void_p))

    def delete_secret(self, key: str) -> bool:
        if sys.platform != "win32":
            raise RuntimeError("Windows Credential Manager is only available on Windows")
        advapi32 = self._load_advapi32()
        ok = advapi32.CredDeleteW(_target_name_for(key), _CRED_TYPE_GENERIC, 0)
        if not ok:
            err = ctypes.get_last_error()
            if err == _ERROR_NOT_FOUND:
                return False
            raise RuntimeError(f"Failed to delete Windows credential '{key}' (code {err})")
        return True


class _MacOSKeychainBackend:
    """macOS Keychain backend backed by ``/usr/bin/security``."""

    _SECURITY_BIN = "/usr/bin/security"

    def status(self) -> dict[str, Any]:
        return {
            "available": Path(self._SECURITY_BIN).is_file(),
            "backend_label": "macOS Keychain",
            "platform": "macos",
        }

    def set_secret(self, key: str, value: str) -> None:
        try:
            proc = subprocess.run(
                [self._SECURITY_BIN, "add-generic-password", "-U", "-s", SERVICE_PREFIX, "-a", key, "-w", value],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_SUBPROCESS_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(f"Failed to invoke macOS Keychain for '{key}' ({type(error).__name__})") from error
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to store macOS Keychain entry '{key}' (exit {proc.returncode})")

    def get_secret(self, key: str) -> str | None:
        try:
            proc = subprocess.run(
                [self._SECURITY_BIN, "find-generic-password", "-s", SERVICE_PREFIX, "-a", key, "-w"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_SUBPROCESS_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(f"Failed to read macOS Keychain entry '{key}' ({type(error).__name__})") from error
        if proc.returncode != 0:
            return None
        return proc.stdout.rstrip("\r\n")

    def delete_secret(self, key: str) -> bool:
        try:
            proc = subprocess.run(
                [self._SECURITY_BIN, "delete-generic-password", "-s", SERVICE_PREFIX, "-a", key],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_SUBPROCESS_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(f"Failed to delete macOS Keychain entry '{key}' ({type(error).__name__})") from error
        return proc.returncode == 0


class _LinuxSecretToolBackend:
    """Linux Secret Service backend backed by ``secret-tool``."""

    def status(self) -> dict[str, Any]:
        return {
            "available": shutil.which("secret-tool") is not None,
            "backend_label": "Linux Secret Service (secret-tool)",
            "platform": "linux",
        }

    def set_secret(self, key: str, value: str) -> None:
        try:
            proc = subprocess.run(
                [
                    "secret-tool",
                    "store",
                    "--label",
                    _target_name_for(key),
                    "service",
                    SERVICE_PREFIX,
                    "account",
                    key,
                ],
                input=value,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_SUBPROCESS_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(f"Failed to invoke secret-tool for '{key}' ({type(error).__name__})") from error
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to store secret-tool entry '{key}' (exit {proc.returncode})")

    def get_secret(self, key: str) -> str | None:
        try:
            proc = subprocess.run(
                ["secret-tool", "lookup", "service", SERVICE_PREFIX, "account", key],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_SUBPROCESS_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(f"Failed to read secret-tool entry '{key}' ({type(error).__name__})") from error
        if proc.returncode != 0:
            return None
        return proc.stdout.rstrip("\r\n")

    def delete_secret(self, key: str) -> bool:
        try:
            proc = subprocess.run(
                ["secret-tool", "clear", "service", SERVICE_PREFIX, "account", key],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_SUBPROCESS_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(f"Failed to delete secret-tool entry '{key}' ({type(error).__name__})") from error
        return proc.returncode == 0


class _UnsupportedBackend:
    def status(self) -> dict[str, Any]:
        return {
            "available": False,
            "backend_label": f"Unsupported platform ({sys.platform})",
            "platform": _platform_name(),
        }

    def set_secret(self, key: str, value: str) -> None:
        raise RuntimeError(f"OS keychain backend is unavailable on platform '{sys.platform}'")

    def get_secret(self, key: str) -> str | None:
        return None

    def delete_secret(self, key: str) -> bool:
        return False


def _create_native_backend() -> VaultBackend:
    if sys.platform == "win32":
        return _WindowsKeychainBackend()
    if sys.platform == "darwin":
        return _MacOSKeychainBackend()
    if sys.platform.startswith("linux"):
        return _LinuxSecretToolBackend()
    return _UnsupportedBackend()


_DEFAULT_BACKEND: VaultBackend | None = None


def _active_backend() -> VaultBackend:
    override = _BACKEND_OVERRIDE.get()
    if override is not None:
        return override
    global _DEFAULT_BACKEND
    if _DEFAULT_BACKEND is None:
        _DEFAULT_BACKEND = _create_native_backend()
    return _DEFAULT_BACKEND


@contextmanager
def override_vault_backend(backend: VaultBackend | None) -> Iterator[VaultBackend | None]:
    """Temporarily replace the active vault backend (for hermetic unit tests)."""
    token = _BACKEND_OVERRIDE.set(backend)
    try:
        yield backend
    finally:
        _BACKEND_OVERRIDE.reset(token)


def vault_status() -> dict[str, Any]:
    """Return OS keychain availability metadata without reading secrets."""
    if _is_keychain_disabled():
        return _disabled_status()
    return dict(_active_backend().status())


def get_secret(key: str) -> str | None:
    """Fetch ``key`` from the OS keychain, returning None if absent or disabled."""
    valid_key = validate_secret_key(key)
    if _is_keychain_disabled():
        return None
    return _active_backend().get_secret(valid_key)


def set_secret(key: str, value: str) -> None:
    """Store ``value`` under ``key`` in the OS keychain."""
    valid_key = validate_secret_key(key)
    if _is_keychain_disabled():
        raise RuntimeError(f"Keychain is disabled via {_DISABLE_ENV_VAR}")
    _active_backend().set_secret(valid_key, value)


def delete_secret(key: str) -> bool:
    """Delete ``key`` from the OS keychain, returning True if an entry was removed."""
    valid_key = validate_secret_key(key)
    if _is_keychain_disabled():
        return False
    return bool(_active_backend().delete_secret(valid_key))


def resolve_secret_value(raw_value: str) -> tuple[str, bool]:
    """Resolve a potential ``keychain:<KEY>`` reference into ``(value, was_keychain_ref)``.

    Never logs secret values or raw exception messages; returns ``("", True)`` when a
    keychain reference is malformed, disabled, unavailable, or missing.
    """
    if not is_keychain_ref(raw_value):
        return raw_value, False
    try:
        key = parse_keychain_ref(raw_value)
    except ValueError:
        logger.warning("Malformed keychain reference skipped")
        return "", True
    if key is None:
        return raw_value, False
    if _is_keychain_disabled():
        logger.warning("Keychain is disabled; cannot resolve keychain entry '%s'", key)
        return "", True
    try:
        secret = get_secret(key)
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
        logger.warning("Failed to read keychain entry '%s' (%s)", key, type(error).__name__)
        return "", True
    if secret is None:
        logger.warning("Keychain entry '%s' not found", key)
        return "", True
    return secret, True


def resolve_env_secrets(values: Mapping[str, str]) -> dict[str, str]:
    """Return a new dict with all ``keychain:<KEY>`` values resolved in memory."""
    resolved: dict[str, str] = {}
    for env_key, raw_value in values.items():
        if isinstance(raw_value, str) and is_keychain_ref(raw_value):
            secret, _ = resolve_secret_value(raw_value)
            resolved[env_key] = secret
        else:
            resolved[env_key] = raw_value
    return resolved


__all__ = [
    "KEYCHAIN_REF_PREFIX",
    "SECRET_KEY_RE",
    "SERVICE_PREFIX",
    "VaultBackend",
    "delete_secret",
    "format_keychain_ref",
    "get_secret",
    "is_keychain_ref",
    "override_vault_backend",
    "parse_keychain_ref",
    "resolve_env_secrets",
    "resolve_secret_value",
    "set_secret",
    "validate_secret_key",
    "vault_status",
]
