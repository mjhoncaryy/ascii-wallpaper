# ASCII Wallpapers

A collection of animated desktop wallpapers built from ASCII characters.

## Gallery

### Octopus

A colorful octopus moves through a reef with schools of fish, jellyfish, and rising bubbles. The scene loops every 20 seconds at 30 fps.

![Colorful ASCII octopus surrounded by fish, jellyfish, and coral](assets/octopus-preview.png)

| Aspect ratio | Resolution | MP4 file |
| --- | --- | --- |
| 16:9 | 1920 × 1080 | `octopus-wallpaper.mp4` |
| 16:10 | 1920 × 1200 | `octopus-wallpaper-16x10.mp4` |

## Set a wallpaper on Windows

Download the MP4 for your screen from the **Releases** tab once a release is published. In Sucrose Wallpaper Engine, drag the file into **Library**, then right-click the imported wallpaper and choose **Use**. [Sucrose quick start](https://github.com/Taiizor/Sucrose/wiki/Quick-Start)

## Render locally

Use Windows and Python 3.10 or later. The renderer uses Python's standard library and native Windows media APIs.

Run this command from the repository root to render the 16:9 Octopus MP4.

```powershell
python .\octopus.py --output .\octopus-wallpaper.mp4
```

The 16:10 wallpaper with the credit in the upper-right corner is a separate video export.

## Preview in VS Code

Render the animated PNG and start a local server from the repository root.

```powershell
python .\octopus.py
python -m http.server 8000 --bind 127.0.0.1
```

Press `Ctrl+Shift+P`, select **Browser: Open Integrated Browser**, and open `http://127.0.0.1:8000/octopus.png`. [VS Code Integrated Browser guide](https://code.visualstudio.com/docs/debugtest/integrated-browser)
