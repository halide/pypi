#!/usr/bin/env python3
"""Build, stage, and verify the static monolithic V8 library for halide-v8.

This implements a depot-tools-free Linux x86-64 V8 build adapted from
jeroen/build-v8-static:
  1. Extract deps/v8 from a pinned Node.js LTS source tarball.
  2. Build gn from a pinned commit.
  3. Clone chromium/src/build.git at a pinned commit and write gclient_args.gni.
  4. Configure with Halide's required GN args and build v8_monolith via ninja.
  5. Stage libv8_monolith.a, public headers, and LICENSE* files.
  6. Verify zero GDB-JIT symbols, zero R_X86_64_TPOFF32 TLS relocations, and
     a C++17 shared-library (.so) link + WebAssembly execution smoke test.
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from pathlib import Path

import tomllib

BASE_GN_ARGS: tuple[tuple[str, str], ...] = (
    ("v8_monolithic", "true"),
    ("v8_static_library", "true"),
    # Avoid __jit_debug_descriptor / __jit_debug_register_code collisions with LLVM.
    ("v8_enable_gdbjit", "false"),
    # Match Halide's FindV8.cmake / WasmExecutor.cpp expectations (no extra -D flags).
    ("v8_enable_pointer_compression", "false"),
    ("v8_enable_sandbox", "false"),
    # Link against system GCC/libstdc++ rather than Chromium's bundled libc++/sysroot.
    ("use_custom_libcxx", "false"),
    ("use_sysroot", "false"),
    ("is_clang", "false"),
    ("is_debug", "false"),
    ("is_component_build", "false"),
    ("is_official_build", "false"),
    ("is_asan", "false"),
    ("use_gold", "false"),
    ("treat_warnings_as_errors", "false"),
    ("clang_use_chrome_plugins", "false"),
    ("v8_enable_i18n_support", "false"),
    ("v8_use_external_startup_data", "false"),
    ("symbol_level", "0"),
)

REQUIRED_STAGE_HEADERS: tuple[str, ...] = (
    "v8.h",
    "v8-version.h",
    "v8config.h",
    "libplatform/libplatform.h",
    "cppgc/common.h",
)

GDBJIT_SYMBOL_RE = re.compile(r"(__jit_debug|GDBJIT)")
LOCAL_EXEC_TLS_RELOC = "R_X86_64_TPOFF32"

SMOKE_LIB_SOURCE = r"""
#include "v8.h"
#include "libplatform/libplatform.h"
#include "cppgc/common.h"

#include <memory>

extern "C" int smoke_v8_eval() {
  v8::V8::InitializeICU();
  std::unique_ptr<v8::Platform> platform = v8::platform::NewDefaultPlatform();
  v8::V8::InitializePlatform(platform.get());
  v8::V8::Initialize();

  int result = -1;
  {
    v8::Isolate::CreateParams create_params;
    create_params.array_buffer_allocator =
        v8::ArrayBuffer::Allocator::NewDefaultAllocator();
    v8::Isolate* isolate = v8::Isolate::New(create_params);
    {
      v8::Isolate::Scope isolate_scope(isolate);
      v8::HandleScope handle_scope(isolate);
      v8::Local<v8::Context> context = v8::Context::New(isolate);
      v8::Context::Scope context_scope(context);

      // Minimal Wasm module: (func (export "add") (param i32 i32) (result i32)
      //   local.get 0 local.get 1 i32.add)
      const char* js =
          "const bytes = new Uint8Array(["
          "0x00,0x61,0x73,0x6d, 0x01,0x00,0x00,0x00,"
          "0x01,0x07,0x01,0x60,0x02,0x7f,0x7f,0x01,0x7f,"
          "0x03,0x02,0x01,0x00,"
          "0x07,0x07,0x01,0x03,0x61,0x64,0x64,0x00,0x00,"
          "0x0a,0x09,0x01,0x07,0x00,0x20,0x00,0x20,0x01,0x6a,0x0b"
          "]);"
          "const mod = new WebAssembly.Module(bytes);"
          "const inst = new WebAssembly.Instance(mod);"
          "inst.exports.add(20, 22);";
      v8::Local<v8::String> source =
          v8::String::NewFromUtf8(isolate, js).ToLocalChecked();
      v8::Local<v8::Script> script =
          v8::Script::Compile(context, source).ToLocalChecked();
      v8::Local<v8::Value> value = script->Run(context).ToLocalChecked();
      result = value->Int32Value(context).FromMaybe(-1);
    }
    isolate->Dispose();
    delete create_params.array_buffer_allocator;
  }

  v8::V8::Dispose();
  v8::V8::DisposePlatform();
  return result;
}
"""

SMOKE_MAIN_SOURCE = r"""
#include <dlfcn.h>
#include <iostream>

int main(int argc, char** argv) {
  if (argc != 2) {
    std::cerr << "Usage: smoke_main <path/to/libsmoke_v8.so>\n";
    return 2;
  }
  void* handle = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
  if (!handle) {
    std::cerr << "dlopen failed: " << dlerror() << "\n";
    return 1;
  }
  using EvalFn = int (*)();
  auto fn = reinterpret_cast<EvalFn>(dlsym(handle, "smoke_v8_eval"));
  if (!fn) {
    std::cerr << "dlsym failed: " << dlerror() << "\n";
    return 1;
  }
  int res = fn();
  if (res != 42) {
    std::cerr << "Expected 42 from V8 Wasm smoke test, got " << res << "\n";
    return 1;
  }
  return 0;
}
"""


@dataclass(frozen=True)
class V8BuildConfig:
    name: str
    version: str
    node_version: str
    node_tarball_url: str
    gn_repo: str
    gn_commit: str
    chromium_build_repo: str
    chromium_build_commit: str

    def expected_v8_version(self) -> str:
        """Return the base V8 version string, stripping any PEP 440 .postN suffix."""
        return re.sub(r"\.post\d+$", "", self.version)


def load_config(pyproject_path: Path) -> V8BuildConfig:
    """Load pinned package and upstream source configuration from pyproject.toml."""
    with pyproject_path.open("rb") as file:
        data = tomllib.load(file)

    project = data.get("project", {})
    tool_v8 = data.get("tool", {}).get("halide-v8", {})

    def require_str(mapping: dict[str, object], key: str, section: str) -> str:
        value = mapping.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"{pyproject_path}: [{section}].{key} must be a non-empty string"
            )
        return value

    return V8BuildConfig(
        name=require_str(project, "name", "project"),
        version=require_str(project, "version", "project"),
        node_version=require_str(tool_v8, "node_version", "tool.halide-v8"),
        node_tarball_url=require_str(tool_v8, "node_tarball_url", "tool.halide-v8"),
        gn_repo=require_str(tool_v8, "gn_repo", "tool.halide-v8"),
        gn_commit=require_str(tool_v8, "gn_commit", "tool.halide-v8"),
        chromium_build_repo=require_str(
            tool_v8, "chromium_build_repo", "tool.halide-v8"
        ),
        chromium_build_commit=require_str(
            tool_v8, "chromium_build_commit", "tool.halide-v8"
        ),
    )


def parse_v8_version(header_text: str) -> str:
    """Extract MAJOR.MINOR.BUILD.PATCH from V8's include/v8-version.h."""
    macros = (
        "V8_MAJOR_VERSION",
        "V8_MINOR_VERSION",
        "V8_BUILD_NUMBER",
        "V8_PATCH_LEVEL",
    )
    parts: list[str] = []
    for macro in macros:
        match = re.search(rf"^#define\s+{macro}\s+(\d+)\b", header_text, re.MULTILINE)
        if not match:
            raise ValueError(f"Could not parse {macro} from v8-version.h")
        parts.append(match.group(1))
    return ".".join(parts)


def supports_monolithic_for_shared_library(v8_dir: Path) -> bool:
    """Return True if this V8 tree declares v8_monolithic_for_shared_library.

    V8 12.4 (Node 22.18.0) predates v8_monolithic_for_shared_library and builds
    PIC/global-dynamic TLS on Linux via chromium/src/build's -fPIC flag. Newer V8
    trees (12.9+/13.x+) require v8_monolithic_for_shared_library=true to avoid
    local-exec R_X86_64_TPOFF32 relocations. Checking declaration avoids failing
    `gn gen --fail-on-unused-args` on V8 12.4 while enabling the flag on upgrades.
    """
    for rel_path in ("gni/v8.gni", "BUILD.gn"):
        candidate = v8_dir / rel_path
        if candidate.is_file() and re.search(
            r"\bv8_monolithic_for_shared_library\b",
            candidate.read_text(encoding="utf-8", errors="ignore"),
        ):
            return True
    return False


def gn_args_for_source(v8_dir: Path) -> list[tuple[str, str]]:
    """Return the ordered GN arguments for building Halide's V8 monolith."""
    args = list(BASE_GN_ARGS)
    if supports_monolithic_for_shared_library(v8_dir):
        args.insert(1, ("v8_monolithic_for_shared_library", "true"))
    return args


def format_gn_args(args: list[tuple[str, str]]) -> str:
    """Format GN arguments as an args.gn file."""
    return "".join(f"{key} = {value}\n" for key, value in args)


def find_forbidden_gdbjit_symbols(nm_output: str) -> list[str]:
    """Return any symbol lines containing __jit_debug or GDBJIT."""
    return [
        line.strip() for line in nm_output.splitlines() if GDBJIT_SYMBOL_RE.search(line)
    ]


def find_forbidden_tls_relocations(readelf_output: str) -> list[str]:
    """Return any relocation lines containing local-exec R_X86_64_TPOFF32."""
    return [
        line.strip()
        for line in readelf_output.splitlines()
        if LOCAL_EXEC_TLS_RELOC in line
    ]


def _run(
    command: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    capture_output: bool = False,
) -> subprocess.CompletedProcess[str]:
    print(f"[build_v8] $ {shlex.join(command)}", flush=True)
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        check=True,
        text=True,
        capture_output=capture_output,
    )


def _github_tarball_api_url(url: str) -> str | None:
    """Rewrite github.com/<owner>/<repo>/archive/refs/tags/<tag>.tar.gz to API URL."""
    match = re.fullmatch(
        r"https://github\.com/([^/]+/[^/]+)/archive/refs/tags/([^/]+)\.tar\.gz",
        url,
    )
    if match:
        return f"https://api.github.com/repos/{match.group(1)}/tarball/{match.group(2)}"
    return None


def _download_with_retries(url: str, dest: Path, attempts: int = 5) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_suffix(dest.suffix + ".part")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    api_url = _github_tarball_api_url(url) if token else None
    effective_url = api_url or url

    for attempt in range(1, attempts + 1):
        try:
            print(
                f"[build_v8] Downloading {effective_url} (attempt {attempt}/{attempts})...",
                flush=True,
            )
            headers = {"User-Agent": "halide-v8-builder"}
            if token and effective_url.startswith(
                ("https://api.github.com/", "https://github.com/")
            ):
                headers["Authorization"] = f"Bearer {token}"
                headers["Accept"] = "application/vnd.github+json"
            req = urllib.request.Request(effective_url, headers=headers)
            with (
                urllib.request.urlopen(req, timeout=600) as response,
                tmp_dest.open("wb") as out,
            ):
                shutil.copyfileobj(response, out)
            tmp_dest.replace(dest)
            return
        except (urllib.error.URLError, OSError) as exc:
            tmp_dest.unlink(missing_ok=True)
            if attempt == attempts:
                raise RuntimeError(
                    f"Failed to download {effective_url}: {exc}"
                ) from exc
            delay = min(15 * attempt, 60)
            if isinstance(exc, urllib.error.HTTPError) and exc.headers:
                retry_after = exc.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    delay = min(int(retry_after), 120)
            print(
                f"[build_v8] Download failed ({exc}), retrying in {delay}s...",
                flush=True,
            )
            time.sleep(delay)


def _tarball_top_dir(tarball: Path) -> str:
    with tarfile.open(tarball, mode="r:*") as tar:
        for member in tar:
            if (
                member.type in {tarfile.XGLTYPE, tarfile.XHDTYPE}
                or member.name == "pax_global_header"
            ):
                continue
            top = member.name.lstrip("./").split("/", 1)[0]
            if top:
                return top
    raise RuntimeError(f"Tarball {tarball} has no top-level directory entry")


def fetch_and_extract_v8(config: V8BuildConfig, work_dir: Path) -> Path:
    """Download the pinned Node.js source tarball and extract deps/v8."""
    v8_dir = work_dir / "v8"
    version_header = v8_dir / "include" / "v8-version.h"

    if not (v8_dir / "BUILD.gn").is_file() or not version_header.is_file():
        tarball = work_dir / f"node-v{config.node_version}.tar.gz"
        if not tarball.is_file():
            _download_with_retries(config.node_tarball_url, tarball)

        top_dir = _tarball_top_dir(tarball)
        if v8_dir.exists():
            shutil.rmtree(v8_dir)
        v8_dir.mkdir(parents=True, exist_ok=True)

        _run(
            [
                "tar",
                "-xf",
                str(tarball),
                "-C",
                str(v8_dir),
                "--strip-components=3",
                f"{top_dir}/deps/v8",
            ]
        )

    if not (v8_dir / "BUILD.gn").is_file() or not version_header.is_file():
        raise RuntimeError(
            f"Extracted V8 tree in {v8_dir} is missing BUILD.gn or v8-version.h"
        )

    actual_version = parse_v8_version(version_header.read_text(encoding="utf-8"))
    expected_version = config.expected_v8_version()
    if actual_version != expected_version:
        raise RuntimeError(
            f"V8 version mismatch: deps/v8/include/v8-version.h has {actual_version!r}, "
            f"expected {expected_version!r} from pyproject.toml"
        )
    print(f"[build_v8] Verified V8 source version: {actual_version}", flush=True)
    return v8_dir


def _git_head(repo_dir: Path) -> str | None:
    if not (repo_dir / ".git").exists():
        return None
    result = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        check=False,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def clone_pinned_commit(
    repo_url: str, commit: str, dest_dir: Path, *, full_history: bool
) -> None:
    """Clone a git repository and check out an exact pinned commit SHA."""
    if _git_head(dest_dir) == commit:
        print(f"[build_v8] Reusing {dest_dir} at {commit}", flush=True)
        return

    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.parent.mkdir(parents=True, exist_ok=True)

    cloned = False
    if not full_history:
        dest_dir.mkdir(parents=True, exist_ok=True)
        try:
            _run(["git", "init", str(dest_dir)])
            _run(
                ["git", "-C", str(dest_dir), "fetch", "--depth", "1", repo_url, commit]
            )
            _run(["git", "-C", str(dest_dir), "checkout", "--detach", "FETCH_HEAD"])
            cloned = True
        except subprocess.CalledProcessError:
            shutil.rmtree(dest_dir, ignore_errors=True)

    if not cloned:
        _run(["git", "clone", repo_url, str(dest_dir)])
        _run(["git", "-C", str(dest_dir), "checkout", "--detach", commit])

    head = _git_head(dest_dir)
    if head != commit:
        raise RuntimeError(f"Expected {dest_dir} at commit {commit}, got {head!r}")


def build_gn(config: V8BuildConfig, work_dir: Path, jobs: int) -> Path:
    """Build the gn binary from its pinned commit using GCC/Ninja."""
    gn_dir = work_dir / "gn"
    gn_bin = gn_dir / "out" / "gn"
    if gn_bin.is_file() and _git_head(gn_dir) == config.gn_commit:
        print(f"[build_v8] Reusing gn binary: {gn_bin}", flush=True)
        return gn_bin

    # gn's build/gen.py runs `git describe --match initial-commit`, which needs full history.
    clone_pinned_commit(config.gn_repo, config.gn_commit, gn_dir, full_history=True)

    env = os.environ.copy()
    env.setdefault("CC", "gcc")
    env.setdefault("CXX", "g++")
    env.setdefault("AR", "ar")

    _run(
        [
            sys.executable,
            "build/gen.py",
            "--allow-warnings",
            "--no-static-libstdc++",
        ],
        cwd=gn_dir,
        env=env,
    )
    _run(["ninja", "-C", "out", f"-j{jobs}", "gn"], cwd=gn_dir, env=env)

    if not gn_bin.is_file():
        raise RuntimeError(f"gn build did not produce {gn_bin}")
    return gn_bin


def prepare_chromium_build(config: V8BuildConfig, work_dir: Path, v8_dir: Path) -> Path:
    """Attach pinned chromium/src/build.git as <v8_dir>/build and write gclient_args.gni."""
    build_repo_dir = work_dir / "chromium-build"
    clone_pinned_commit(
        config.chromium_build_repo,
        config.chromium_build_commit,
        build_repo_dir,
        full_history=False,
    )

    v8_build_link = v8_dir / "build"
    if v8_build_link.is_symlink() or v8_build_link.is_file():
        v8_build_link.unlink()
    elif v8_build_link.is_dir():
        shutil.rmtree(v8_build_link)
    v8_build_link.symlink_to(build_repo_dir.resolve())

    gclient_args = v8_build_link / "config" / "gclient_args.gni"
    gclient_args.write_text("checkout_google_benchmark = false\n", encoding="utf-8")
    return v8_build_link


def _env_with_python_on_path(work_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    if shutil.which("python", path=env.get("PATH")) is None:
        shim_dir = work_dir / "python-shim"
        shim_dir.mkdir(parents=True, exist_ok=True)
        python_link = shim_dir / "python"
        if python_link.is_symlink() or python_link.exists():
            python_link.unlink()
        python_link.symlink_to(sys.executable)
        env["PATH"] = f"{shim_dir}{os.pathsep}{env.get('PATH', '')}"
    return env


def compile_v8_monolith(gn_bin: Path, v8_dir: Path, work_dir: Path, jobs: int) -> Path:
    """Run gn gen and ninja v8_monolith, returning the path to libv8_monolith.a."""
    out_dir = v8_dir / "out.gn" / "x64.release.static"
    out_dir.mkdir(parents=True, exist_ok=True)

    args = gn_args_for_source(v8_dir)
    args_text = format_gn_args(args)
    (out_dir / "args.gn").write_text(args_text, encoding="utf-8")
    print(f"[build_v8] Wrote {out_dir / 'args.gn'}:\n{args_text}", flush=True)

    env = _env_with_python_on_path(work_dir)
    _run(
        [str(gn_bin), "gen", str(out_dir), "-vv", "--fail-on-unused-args"],
        cwd=v8_dir,
        env=env,
    )
    _run(
        ["ninja", "-C", str(out_dir), f"-j{jobs}", "v8_monolith"],
        cwd=v8_dir,
        env=env,
    )

    archive_path = out_dir / "obj" / "libv8_monolith.a"
    if not archive_path.is_file() or archive_path.stat().st_size == 0:
        raise RuntimeError(f"Expected non-empty archive at {archive_path}")
    return archive_path


def stage_v8_outputs(v8_dir: Path, archive_path: Path, stage_dir: Path) -> None:
    """Stage libv8_monolith.a, public headers, and LICENSE* files into stage_dir."""
    if stage_dir.exists():
        shutil.rmtree(stage_dir)

    lib_dir = stage_dir / "lib"
    include_dir = stage_dir / "include"
    doc_dir = stage_dir / "share" / "doc" / "v8"
    lib_dir.mkdir(parents=True, exist_ok=True)
    include_dir.mkdir(parents=True, exist_ok=True)
    doc_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(archive_path, lib_dir / "libv8_monolith.a")

    src_include = v8_dir / "include"
    if not src_include.is_dir():
        raise RuntimeError(f"Missing V8 include directory: {src_include}")
    for header in sorted(src_include.rglob("*.h")):
        rel = header.relative_to(src_include)
        dest = include_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(header, dest)

    for required in REQUIRED_STAGE_HEADERS:
        if not (include_dir / required).is_file():
            raise RuntimeError(f"Missing required staged V8 header: include/{required}")

    license_files = sorted(p for p in v8_dir.glob("LICENSE*") if p.is_file())
    if not license_files:
        raise RuntimeError(f"No LICENSE* files found in {v8_dir}")
    for lic in license_files:
        shutil.copy2(lic, doc_dir / lic.name)
    if not (doc_dir / "LICENSE").is_file():
        raise RuntimeError(f"Expected LICENSE file in {doc_dir}")


def verify_archive_elf(archive_path: Path) -> None:
    """Verify libv8_monolith.a has no GDB-JIT symbols and no local-exec TLS relocations."""
    if not archive_path.is_file():
        raise RuntimeError(f"Missing archive: {archive_path}")

    nm_result = _run(["nm", "-A", str(archive_path)], capture_output=True)
    gdbjit_hits = find_forbidden_gdbjit_symbols(nm_result.stdout)
    if gdbjit_hits:
        sample = "\n  ".join(gdbjit_hits[:10])
        raise RuntimeError(
            f"Found {len(gdbjit_hits)} forbidden GDB-JIT symbol(s) in {archive_path}:\n  {sample}"
        )

    readelf_result = _run(["readelf", "-rW", str(archive_path)], capture_output=True)
    tls_hits = find_forbidden_tls_relocations(readelf_result.stdout)
    if tls_hits:
        sample = "\n  ".join(tls_hits[:10])
        raise RuntimeError(
            f"Found {len(tls_hits)} forbidden {LOCAL_EXEC_TLS_RELOC} relocation(s) in "
            f"{archive_path}:\n  {sample}"
        )

    print(
        f"[build_v8] ELF verification passed for {archive_path}: "
        f"0 GDB-JIT symbols, 0 {LOCAL_EXEC_TLS_RELOC} relocations.",
        flush=True,
    )


def verify_shared_library_smoke(prefix: Path, cxx: str | None = None) -> None:
    """Link libv8_monolith.a into a C++17 shared library (.so), dlopen it, and run Wasm."""
    compiler_cmd = shlex.split(cxx or os.environ.get("CXX") or "g++") or ["g++"]
    include_dir = prefix / "include"
    archive_path = prefix / "lib" / "libv8_monolith.a"

    with tempfile.TemporaryDirectory(prefix="halide-v8-smoke-") as tmp:
        tmp_path = Path(tmp)
        lib_src = tmp_path / "smoke_v8.cc"
        main_src = tmp_path / "smoke_main.cc"
        smoke_so = tmp_path / "libsmoke_v8.so"
        smoke_bin = tmp_path / "smoke_main"

        lib_src.write_text(SMOKE_LIB_SOURCE, encoding="utf-8")
        main_src.write_text(SMOKE_MAIN_SOURCE, encoding="utf-8")

        _run(
            [
                *compiler_cmd,
                "-std=c++17",
                "-fPIC",
                "-shared",
                f"-I{include_dir}",
                str(lib_src),
                str(archive_path),
                "-Wl,--no-undefined",
                "-lpthread",
                "-ldl",
                "-o",
                str(smoke_so),
            ]
        )
        _run(
            [
                *compiler_cmd,
                "-std=c++17",
                str(main_src),
                "-ldl",
                "-o",
                str(smoke_bin),
            ]
        )
        _run([str(smoke_bin), str(smoke_so)])

    print(
        f"[build_v8] Shared-library C++17 + Wasm smoke test passed for {prefix}.",
        flush=True,
    )


def verify_wheel_archive(wheel_path: Path, expected_version: str | None = None) -> None:
    """Validate that a built halide-v8 wheel contains all required artifacts and metadata."""
    with zipfile.ZipFile(wheel_path) as archive:
        names = set(archive.namelist())
        infos = {info.filename: info for info in archive.infolist()}

        metadata_files = [n for n in names if n.endswith(".dist-info/METADATA")]
        if len(metadata_files) != 1:
            raise RuntimeError(
                f"{wheel_path}: expected 1 METADATA file, found {len(metadata_files)}"
            )
        metadata = BytesParser(policy=policy.default).parsebytes(
            archive.read(metadata_files[0])
        )
        if metadata["Name"] != "halide-v8":
            raise RuntimeError(
                f"{wheel_path}: expected Name 'halide-v8', got {metadata['Name']!r}"
            )
        if expected_version and metadata["Version"] != expected_version:
            raise RuntimeError(
                f"{wheel_path}: expected Version {expected_version!r}, "
                f"got {metadata['Version']!r}"
            )

        entry_points_files = [
            n for n in names if n.endswith(".dist-info/entry_points.txt")
        ]
        if len(entry_points_files) != 1:
            raise RuntimeError(f"{wheel_path}: missing .dist-info/entry_points.txt")
        entry_points_text = archive.read(entry_points_files[0]).decode("utf-8")
        if "halide-v8" not in entry_points_text:
            raise RuntimeError(
                f"{wheel_path}: halide-v8 console script missing from entry_points.txt"
            )

        required_members = (
            "halide_v8/__init__.py",
            "halide_v8/__main__.py",
            "halide_v8/data/lib/libv8_monolith.a",
            "halide_v8/data/lib/cmake/V8/V8Config.cmake",
            "halide_v8/data/lib/cmake/V8/V8ConfigVersion.cmake",
            *(f"halide_v8/data/include/{header}" for header in REQUIRED_STAGE_HEADERS),
        )
        missing = [member for member in required_members if member not in names]
        if missing:
            raise RuntimeError(
                f"{wheel_path}: missing required wheel member(s): {', '.join(missing)}"
            )

        if infos["halide_v8/data/lib/libv8_monolith.a"].file_size == 0:
            raise RuntimeError(f"{wheel_path}: libv8_monolith.a is empty")

        license_members = sorted(
            n for n in names if n.startswith("halide_v8/data/share/doc/v8/LICENSE")
        )
        if "halide_v8/data/share/doc/v8/LICENSE" not in license_members:
            raise RuntimeError(
                f"{wheel_path}: missing bundled V8 LICENSE* files under "
                "halide_v8/data/share/doc/v8/"
            )

    print(
        f"[build_v8] Wheel verification passed for {wheel_path.name} "
        f"({len(license_members)} license file(s) bundled).",
        flush=True,
    )


def default_jobs() -> int:
    env_jobs = os.environ.get("HALIDE_V8_JOBS")
    if env_jobs:
        jobs = int(env_jobs)
        if jobs < 1:
            raise ValueError(f"HALIDE_V8_JOBS must be >= 1, got {jobs}")
        return jobs
    return max(os.cpu_count() or 2, 1)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Build, stage, and verify static monolithic V8 for halide-v8."
    )
    parser.add_argument(
        "--pyproject",
        type=Path,
        default=Path(__file__).with_name("pyproject.toml"),
        help="Path to packages/v8/pyproject.toml.",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        help="Working directory for downloaded sources and intermediate builds.",
    )
    parser.add_argument(
        "--stage-dir",
        type=Path,
        help="Destination directory for staged include/, lib/, and share/doc/v8/.",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=default_jobs(),
        help="Parallelism for ninja builds (defaults to HALIDE_V8_JOBS or CPU count).",
    )
    parser.add_argument(
        "--skip-verify",
        action="store_true",
        help="Skip ELF and shared-library smoke verification after staging.",
    )
    parser.add_argument(
        "--verify-prefix",
        type=Path,
        help="Verify an already-staged or installed V8 prefix instead of building.",
    )
    parser.add_argument(
        "--verify-wheel",
        type=Path,
        help="Verify the structure and bundled licenses of a built .whl file.",
    )

    args = parser.parse_args(argv)

    if args.verify_wheel is not None:
        config = load_config(args.pyproject) if args.pyproject.is_file() else None
        verify_wheel_archive(
            args.verify_wheel,
            expected_version=config.version if config else None,
        )
        return

    if args.verify_prefix is not None:
        verify_archive_elf(args.verify_prefix / "lib" / "libv8_monolith.a")
        verify_shared_library_smoke(args.verify_prefix)
        return

    if sys.platform != "linux" or platform.machine() not in {"x86_64", "AMD64"}:
        sys.exit(
            f"halide-v8 builds are currently supported only on Linux x86-64 "
            f"(got {sys.platform}/{platform.machine()})"
        )

    if args.work_dir is None or args.stage_dir is None:
        parser.error("--work-dir and --stage-dir are required when building V8")

    config = load_config(args.pyproject)
    work_dir = args.work_dir.resolve()
    stage_dir = args.stage_dir.resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    v8_dir = fetch_and_extract_v8(config, work_dir)
    gn_bin = build_gn(config, work_dir, jobs=args.jobs)
    prepare_chromium_build(config, work_dir, v8_dir)
    archive_path = compile_v8_monolith(gn_bin, v8_dir, work_dir, jobs=args.jobs)
    stage_v8_outputs(v8_dir, archive_path, stage_dir)

    if not args.skip_verify:
        verify_archive_elf(stage_dir / "lib" / "libv8_monolith.a")
        verify_shared_library_smoke(stage_dir)


if __name__ == "__main__":
    main()
