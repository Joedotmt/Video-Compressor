"""Use one frozen application for both Linux formats."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def system_libraries(directory, names):
    # Keep PySide's symlinks to its own Qt and codec libraries. Use the
    # desktop/runtime's glib, graphics drivers, audio stack and libc dependencies.
    # XCB helpers such as libxcb-cursor are often missing on Wayland desktops.
    if Path(directory).name == "_internal":
        return [name for name in names if name.startswith("lib") and ".so" in name
                and not name.startswith(("libpython", "libxcb-", "libxkbcommon-x11."))
                and not (Path(directory) / name).is_symlink()]
    return []


def stage(prefix, frozen, app_id, icon):
    executable = prefix / "bin" / "video-compressor"
    desktop = prefix / "share" / "applications" / f"{app_id}.desktop"
    logo = prefix / "share" / "icons" / "hicolor" / "256x256" / "apps" / icon.name
    for path in (executable, desktop, logo):
        path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(frozen, prefix / "lib" / frozen.name, symlinks=True, ignore=system_libraries)
    executable.symlink_to(f"../lib/{frozen.name}/{frozen.name}")
    shutil.copyfile(Path(__file__).with_name("video-compressor.desktop"), desktop)
    shutil.copyfile(icon, logo)
    subprocess.run([executable, "--self-test"], check=True)
    return executable, desktop, logo


def package(frozen, work, output, app_id, icon):
    staging = Path(tempfile.mkdtemp(dir=work))
    appdir = staging / "AppDir"
    prefix = appdir / "usr"
    executable, desktop, logo = stage(prefix, frozen, app_id, icon)
    for name, target in (("AppRun", executable), (desktop.name, desktop), (logo.name, logo)):
        (appdir / name).symlink_to(target.relative_to(appdir))

    tool = [os.environ.get("APPIMAGETOOL", "appimagetool"), "--no-appstream"]
    if runtime := os.environ.get("APPIMAGE_RUNTIME"):
        tool += ["--runtime-file", runtime]
    subprocess.run([*tool, appdir, output / "Video-Compressor-x86_64.AppImage"],
                   env={**os.environ, "ARCH": "x86_64"}, check=True)

    build = staging / "flatpak"
    build.mkdir()
    prefix.rename(build / "files")
    # Qt Network links to Kerberos, which the Freedesktop runtime omits.
    for library in (frozen / "_internal").glob("lib*.so.*"):
        if library.name.startswith(("libgssapi_krb5.", "libkrb5.", "libk5crypto.", "libkrb5support.",
                                    "libkeyutils.", "libcrypto.so.4")):
            shutil.copy2(library, build / "files" / "lib" / frozen.name / "_internal")
    (build / "metadata").write_text(
        f"[Application]\nname={app_id}\n"
        "runtime=org.freedesktop.Platform/x86_64/25.08\n"
        "sdk=org.freedesktop.Sdk/x86_64/25.08\ncommand=video-compressor\n"
    )
    subprocess.run(["flatpak", "build-finish", "--share=ipc", "--socket=wayland",
                    "--socket=fallback-x11", "--socket=pulseaudio", "--device=dri",
                    "--filesystem=xdg-videos", "--filesystem=xdg-download", build], check=True)
    subprocess.run(["flatpak", "build", "--runtime", "--readonly", build,
                    "/app/bin/video-compressor", "--self-test"], check=True)
    repo = staging / "repo"
    subprocess.run(["flatpak", "build-export", repo, build, "stable"], check=True)
    subprocess.run(["flatpak", "build-bundle", "--runtime-repo=https://flathub.org/repo/flathub.flatpakrepo",
                    repo, output / f"{app_id}.flatpak", app_id, "stable"], check=True)
