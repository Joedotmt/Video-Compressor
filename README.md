# Video Compressor

A local desktop editor for cropping, trimming, scaling and compressing video. The desktop app uses Python, PySide6 (Qt Widgets and Qt Multimedia), FFprobe and native FFmpeg. The dark workspace follows [Archive Studio](https://github.com/Joedotmt/Archive-Studio).

## Run the desktop app

Install Python 3.10 or later and make sure `ffprobe` is on your PATH. From the repository directory on Linux or macOS, run these commands once.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Launch with `./run.sh` or `./run.sh "/path/to/a video.mp4"`. The app starts maximized. With the environment activated, `python -m video_compressor` works too.

On Windows, use PowerShell in the repository directory.

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m video_compressor
```

The app uses the FFmpeg binary supplied by `imageio-ffmpeg` on supported platforms. Set `FFMPEG` or `FFPROBE` to an executable path to override either tool. For all export options the FFmpeg build needs libx264, libx265, libaom-av1 and AAC. Qt handles preview playback separately.

## Editing and saving

1. Drop a local video anywhere in the window, click the dotted area or press **Ctrl+O**. The preview, timeline and compression sidebar appear together. Click the narrow arrow along the right edge of the preview to hide or show the sidebar.
2. Press **I** or **Q** to set In and **O** or **W** to set Out. A leading Out starts at zero and a final In continues to the end. Repeating the same kind of mark moves that boundary. An opposite mark separates ranges. **S** splits at the playhead. The selection follows the playhead during playback and seeking. Shortcuts including **Delete** work while dragging the playhead. Drag a segment to move it or type exact In and Out times. **Keep marked** exports the marked ranges and **Remove marked** exports their complement. Check **Skip cuts** to preview only the parts that will be exported.
3. **V** crops, **R** scales, **H** pans and **Z** fits the preview. Hold Shift to scale proportionally. Scale previews expressions like `1920/2` as you type. Viewing zoom is independent of the output dimensions. Times accept seconds or `HH:MM:SS.mmm`. Frame snapping uses the source's nominal frame rate, so frame stepping is approximate on variable-frame-rate footage.
4. Choose **Export…** or press **Ctrl+E** and select an MP4 destination. Encoding starts after the save dialog. It uses a temporary file in that folder and replaces the destination only on success. The source cannot be the destination. Target sizes are approximate.

Each audio track has its own waveform and checkbox on the timeline. Only the first track is checked when you open a video. The editor plays all checked tracks together, including when using **Create preview**. The exported MP4 keeps them as separate audio streams in source order, with the first checked track marked as the default. Uncheck every track for silent playback and export.

Drag across any waveform to scrub through a marked segment without moving it, and press **I** or **O** to set boundaries. Scroll over the track names to reach additional rows. The sidebar's **Include audio** checkbox switches the selected tracks off and back on together. **Bitrate per track** applies to each checked track, and **Estimated audio size** shows their combined size.

Use **Crop** to choose the area to keep and **Scale** to set the output width and height. The sidebar controls target size, frame rate and audio. Press Enter or click the background to commit an expression. Expand **Advanced options** to choose the codec, encoding preset, tune and playback speed.

**Target size** starts in **Auto** for each video. The app uses the source video stream's bitrate when available and scales it with the output pixel count and frame rate, with an 8 kbps minimum. Halving both dimensions gives roughly a quarter of the video bitrate. The estimate includes the selected audio tracks and room for MP4 headers and indexes. The header beside **Export…** shows the estimated total as you edit.

Enter a size in MB to keep a fixed target as you resize. The app uses decimal units (1 MB = 1,000,000 bytes and 1 KB = 1,000 bytes). Select **Auto** to follow your edits again. Exports use a single encoding pass, so a short clip can exceed its target and a mostly static scene or crop can come out considerably smaller.

**Space** toggles playback. **,** and **.** step by frame. Use **+**, **−** and **\\** to zoom or fit the timeline. **Create preview** generates a temporary, lower-resolution copy with frequent keyframes for easier seeking. Preview volume and mute do not affect exported audio. Exports always use the original file.

## Settings

Open the **☰** menu in the top-right corner for **Processing Details** and **Settings**. You can also open Settings with **F1** or **Ctrl+,**.

**Render device** defaults to CPU. The app tests each GPU in the background with the configured FFmpeg executable. Select a device to see which codecs worked, then click **Save** to remember it. Use **Rescan** after changing drivers or connecting a GPU. If a saved GPU is unavailable or cannot encode the selected codec, choose another device or codec before exporting.

GPU acceleration applies to the video encoder. Trimming, cropping, scaling and audio processing still use the CPU. Hardware encoders use their own defaults for preset and tune. Available choices depend on your FFmpeg build, drivers and hardware. The app checks VA-API on Linux, NVENC through `nvidia-smi`, AMF and Quick Sync on Windows, and VideoToolbox on macOS.

**Open shortcuts.txt** opens the file in your desktop’s default text editor, creating it on first use. On Linux the default path is `~/.config/Video Compressor/shortcuts.txt`. After saving in the external editor, click **Reload** to preview the changes or **Save** to validate and apply them immediately. To reset the file, choose **Restore default shortcuts** and click **Save**.

```text
# Use one key or key combination per shortcut. Separate alternatives with |.
mark_in = K
mark_out = Ctrl+L | O
split =
```

A blank value disables an action. Omitted actions retain their defaults. If the file contains an error at startup, the app uses default shortcuts and leaves the file intact.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests/desktop -v
```

The tests use Qt's offscreen platform, generated clips, native FFmpeg and FFprobe. They exercise the edit model, timeline and preview controls, save dialog, codecs, cancellation and output files.

## Desktop builds

Build on x64 Windows for a standalone `.exe` or x86-64 Linux for both an AppImage and a Flatpak. The outputs in `build/releases/` include Python, Qt, FFmpeg and FFprobe. They are separate from the Pages site.

Use a clean Python 3.13 environment and extract the matching `win64-gpl-shared` or `linux64-gpl-shared` archive from [FFmpeg-Builds](https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases). Pass the directory containing `bin`, `lib` and `LICENSE.txt` to the build script. These builds used FFmpeg n9.1 at `c04ebf51dc`.

On Linux, install `flatpak`, the Freedesktop 25.08 runtime and [appimagetool](https://github.com/AppImage/appimagetool). Use a Linux filesystem for the temporary build directory so symlinks work. Set `APPIMAGETOOL` and `APPIMAGE_RUNTIME` to use local copies of appimagetool and its x86-64 runtime.

```sh
python -m pip install PySide6-Addons==6.10.3 pyinstaller==6.22.3 Pillow==13.0.0
python packaging/build.py path/to/extracted-ffmpeg
```

Run a packaged executable with `--self-test` to open the editor offscreen, encode a tiny H.264 clip and check it with FFprobe.

The Flatpak ID is `mt.joe.VideoCompressor`. Install it with `flatpak install --user build/releases/mt.joe.VideoCompressor.flatpak`. The app has direct access to Videos and Downloads. Use the desktop file picker for videos and exports elsewhere. Flatpak stores the app's settings under `~/.var/app/mt.joe.VideoCompressor/config/`.

## GitHub Pages

Edit the three `href="#"` placeholders in [index.html](index.html) when the downloads are available. The homepage is a standalone HTML file. **Use legacy browser version** opens [legacy.html](legacy.html), which loads the original browser editor.

Run `npm ci` and `npm run dev` to preview both pages, `npm test` to run the browser tests and `npm run build` to generate `dist/`. Pushing to `main` publishes that directory through GitHub Actions.
