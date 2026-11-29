"""Register NVIDIA wheel libraries with Linux's loader without Python-version paths."""

from pathlib import Path
import subprocess
import sysconfig


def library_directories(purelib: Path) -> list[Path]:
    return sorted(path.resolve() for path in (purelib / "nvidia").glob("*/lib") if path.is_dir())


def main() -> None:
    directories = library_directories(Path(sysconfig.get_path("purelib")))
    if not directories:
        raise RuntimeError("No NVIDIA wheel library directories were installed")
    Path("/etc/ld.so.conf.d/angevoice-nvidia.conf").write_text(
        "".join(f"{directory}\n" for directory in directories), encoding="utf-8"
    )
    subprocess.run(["ldconfig"], check=True)
    print(f"Registered {len(directories)} NVIDIA runtime library directories")


if __name__ == "__main__":
    main()
