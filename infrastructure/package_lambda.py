"""Build and verify the pinned Lambda ZIP using only a local Linux wheelhouse."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

INFRA = Path(__file__).resolve().parent
ROOT = INFRA.parent
LOCK = INFRA / "requirements-lambda.lock"
DIRECT_LIMIT = 50 * 1024**2
EXTRACTED_LIMIT = 250 * 1024**2
RUNTIME = "python3.13"
HANDLER = "backend/lambda_handler.py"
PLATFORM_ARGS = [
    "--platform", "manylinux_2_28_x86_64",
    "--platform", "manylinux_2_17_x86_64",
    "--platform", "manylinux2014_x86_64",
    "--implementation", "cp", "--python-version", "3.13", "--abi", "cp313",
]
RUNTIME_FILES = {
    "boto3/__init__.py", "botocore/__init__.py", "fastapi/__init__.py",
    "mangum/__init__.py", "backend/main.py",
}


def run_pip(args: list[str]) -> None:
    subprocess.run(
        [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", *args],
        check=True,
    )


def locked_args() -> list[str]:
    return ["--require-hashes", "--only-binary=:all:", *PLATFORM_ARGS, "-r", str(LOCK)]


def add_file(archive: ZipFile, name: str, data: bytes) -> None:
    entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)


def write_package(staged: Path, output: Path) -> None:
    with ZipFile(output, "w") as archive:
        for path in sorted(staged.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(staged)
            if relative.parts[0] in {"bin", "Scripts"} or "__pycache__" in relative.parts:
                continue
            if path.suffix in {".pyc", ".pyo"}:
                continue
            add_file(archive, relative.as_posix(), path.read_bytes())
        for source in sorted((ROOT / "backend").rglob("*.py")):
            relative = source.relative_to(ROOT)
            add_file(archive, relative.as_posix(), source.read_bytes().replace(b"\r\n", b"\n"))


def inspect_package(path: Path, provisional: bool = False) -> dict:
    with ZipFile(path) as archive:
        files = archive.infolist()
        names = {entry.filename for entry in files}
        if len(files) != len(names):
            raise ValueError("duplicate entries in Lambda ZIP")
        if any(name.startswith("/") or ".." in name.split("/") or "\\" in name for name in names):
            raise ValueError("unsafe entry path in Lambda ZIP")
        required = RUNTIME_FILES if provisional else RUNTIME_FILES | {HANDLER}
        if missing := required - names:
            raise ValueError(f"missing runtime files: {sorted(missing)}")
        if any(name.endswith((".dll", ".pyd", ".exe", ".dylib")) for name in names):
            raise ValueError("non-Linux native dependency found")
        native = []
        for name in sorted(names):
            if not (name.endswith(".so") or ".so." in name):
                continue
            with archive.open(name) as binary:
                header = binary.read(20)
            if not (
                header[:6] == b"\x7fELF\x02\x01"
                and header[18:20] == b"\x3e\x00"
            ):
                raise ValueError(f"invalid Linux x86-64 ELF library: {name}")
            native.append(name)
        if not native or not any(name.startswith("ortools/") for name in native):
            raise ValueError("missing Linux OR-Tools native libraries")
        if corrupted := archive.testzip():
            raise ValueError(f"corrupt archive entry: {corrupted}")
        extracted = sum(entry.file_size for entry in files)
    compressed = path.stat().st_size
    if extracted > EXTRACTED_LIMIT:
        raise ValueError(f"extracted ZIP exceeds Lambda limit: {extracted} bytes")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {
        "runtime": RUNTIME,
        "architecture": "x86_64",
        "handler_present": HANDLER in names,
        "provisional": provisional,
        "sha256": digest,
        "compressed_bytes": compressed,
        "extracted_bytes": extracted,
        "entry_count": len(names),
        "linux_x86_64_shared_objects": len(native),
        "direct_upload_limit_bytes": DIRECT_LIMIT,
        "extracted_limit_bytes": EXTRACTED_LIMIT,
        "deployment_transport": "s3" if compressed > DIRECT_LIMIT else "direct_or_s3",
    }


def build(wheelhouse: Path, output: Path, provisional: bool) -> dict:
    if not wheelhouse.is_dir() or not output.parent.is_dir():
        raise ValueError("wheelhouse and output directory must exist")
    if output.exists():
        raise ValueError("choose a fresh ZIP output path")
    with tempfile.TemporaryDirectory(prefix="shaadisync-lambda-") as temporary:
        staging = Path(temporary) / "package"
        pending = Path(temporary) / "lambda.zip"
        run_pip([
            "install", "--no-index", "--find-links", str(wheelhouse), "--target", str(staging),
            "--ignore-installed", "--no-compile", "--no-deps", *locked_args(),
        ])
        write_package(staging, pending)
        evidence = inspect_package(pending, provisional)
        with pending.open("rb") as source, output.open("xb") as destination:
            while data := source.read(1024**2):
                destination.write(data)
    return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fetch-wheels", action="store_true", help="only download pinned PyPI wheels")
    parser.add_argument("--provisional", action="store_true", help="measure an incomplete backend checkout")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 13):
        parser.error("run the packaging tool with Python 3.13")
    if args.fetch_wheels:
        if args.output or args.provisional:
            parser.error("--fetch-wheels is a separate step")
        args.wheelhouse.mkdir(parents=True, exist_ok=True)
        run_pip([
            "download", "--no-deps", "--index-url", "https://pypi.org/simple",
            "--dest", str(args.wheelhouse.resolve()), *locked_args(),
        ])
        return
    if not args.output:
        parser.error("--output is required for the offline build")
    result = build(args.wheelhouse.resolve(), args.output.resolve(), args.provisional)
    evidence = json.dumps(result, indent=2) + "\n"
    args.output.with_suffix(".json").write_text(evidence, encoding="utf-8")
    print(evidence, end="")


if __name__ == "__main__":
    main()
