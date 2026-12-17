# Video Compressor

A local desktop editor for cropping, trimming, scaling and compressing video. The desktop app uses Python, PySide6 (Qt Widgets and Qt Multimedia), FFprobe and native FFmpeg. The dark workspace follows [Archive Studio](https://github.com/Joedotmt/Archive-Studio).

## Run the desktop app

Install Python 3.10 or later and make sure `ffprobe` is on your PATH. From the repository directory on Linux or macOS, run these commands once.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Launch with `./run.sh` or `./run.sh "/path/to/a video.mp4"`. With the environment activated, `python -m video_compressor` works too.

On Windows, use PowerShell in the repository directory.

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m video_compressor
```

The app uses the FFmpeg binary supplied by `imageio-ffmpeg` on supported platforms. Set `FFMPEG` or `FFPROBE` to an executable path to override either tool. For all export options the FFmpeg build needs libx264, libx265, libaom-av1 and AAC. Qt handles preview playback separately.

## Editing and saving

1. Drop a local file on the window or press **Ctrl+O**. Switch between **Compression** and **Trim & Crop** without losing edits.
2. Press **I** and **O** to mark ranges. A leading Out starts at zero and a final In continues to the end. Repeating the same kind of mark moves that boundary. An opposite mark separates ranges. **B** splits at the playhead. Click a segment to select it, drag it to move it, or type exact In and Out times. **Keep** exports the marked ranges and **Remove** exports their complement.
3. **V** crops, **S** scales, **H** pans and **Z** fits the preview. Hold Shift to scale proportionally. Viewing zoom is independent of the output dimensions. Times accept seconds or `HH:MM:SS.mmm`. Numeric settings accept arithmetic. Frame snapping uses the source's nominal frame rate, so frame stepping is approximate on variable-frame-rate footage.
4. Choose **Export…** or press **Ctrl+E** and select an MP4 destination. Encoding starts after the save dialog. It uses a temporary file in that folder and replaces the destination only on success. The source cannot be the destination. Target sizes are approximate.

**Space** toggles playback. **,** and **.** step by frame. Use **+**, **−** and **\\** to zoom or fit the timeline. Press **F1** for more shortcuts. **Create preview** generates a temporary, lower-resolution copy with frequent keyframes for easier seeking. Preview volume and mute do not affect exported audio. Exports always use the original file.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests/desktop -v
```

The tests use Qt's offscreen platform, generated clips, native FFmpeg and FFprobe. They exercise the edit model, timeline and preview controls, save dialog, codecs, cancellation and output files.

## Browser version

The existing Vite app and GitHub Pages build remain independent. Run `npm ci`, then `npm run dev` for the browser version or `npm test` for its tests.
