# VPS & Local Coding + 3D Motion Graphics MCP Server

Turn **Gemini** into a **full visual coding agent & 3D motion graphics studio** on your **Windows PC** or **Ubuntu / Instabox VPS** in 3 minutes.

No Docker. No Blender install. No manual `.env` editing. Includes a built-in **Web Control Panel**, **one-click launchers** (`start.bat` & `start.sh`), background dev-server runner, **live browser screenshot previews**, and **deterministic Three.js WebGL + FFmpeg 3D motion graphic MP4 video rendering** (with optional voiceover audio).

---

## 3-Minute Quick Start

### On Windows (Easiest — Double-Click!)

1. **Install Python 3.10+** (from [python.org](https://www.python.org/downloads/) — check *"Add Python to PATH"*).
2. *(For 3D MP4 videos)* Install **FFmpeg** once:
   ```powershell
   winget install Gyan.FFmpeg
   ```
3. **Clone this repo:**
   ```powershell
   git clone https://github.com/MahediIslamNadim/vps-coding-mcp.git
   cd vps-coding-mcp
   ```
4. **Double-click `start.bat`** — it installs everything automatically on first run and starts the server!
5. **Get an HTTPS URL** (open a second PowerShell window):
   ```powershell
   winget install Cloudflare.cloudflared
   cloudflared tunnel --url http://127.0.0.1:8765
   ```
6. **Open your Web Control Panel** at `https://<your-tunnel-url>/dashboard/<YOUR_TOKEN>` (printed in your terminal), click **Copy URL**, and paste it into **[Gemini Connectors](https://gemini.google.com/customize/connectors) → + Custom → Connect**.

---

### On Ubuntu / Instabox VPS (One Command!)

1. **Clone & launch:**
   ```bash
   git clone https://github.com/MahediIslamNadim/vps-coding-mcp.git
   cd vps-coding-mcp
   chmod +x start.sh
   ./start.sh
   ```
   *(If `python3-venv` is missing on Ubuntu, run `sudo apt-get update && sudo apt-get install -y python3-venv` first. `setup.sh` also installs `ffmpeg` automatically.)*
2. **Publish port `8765`** in Instabox (**Connect → + Publish port**) — or use `cloudflared tunnel --url http://127.0.0.1:8765` on a standard VPS.
3. **Open your Web Control Panel** at `https://<your-https-host>/dashboard/<YOUR_TOKEN>`, click **Copy URL**, and paste it into **[Gemini Connectors](https://gemini.google.com/customize/connectors) → + Custom → Connect**.

> **Keep running in background on Linux VPS:**
> ```bash
> nohup .venv/bin/python server.py > mcp.log 2>&1 &
> ```

---

## Built-In Web Control Panel

Open `https://<your-https-host>/dashboard/<YOUR_TOKEN>` in your browser to:
- **Copy your exact Gemini Connector URL** in one click (zero manual URL typing).
- **Change your Workspace Folder** without editing `.env` files.
- **Monitor & stop running apps** and view live server logs.
- **Watch & download your latest rendered 3D Motion Graphic MP4 video** right in the browser!
- **See the latest screenshot preview** that Gemini captured from your app or 3D scene.

---

## What You Can Ask Gemini Once Connected

### Coding & Visual QA
- *"Start my web app on port 3000, take a desktop and mobile preview screenshot, and fix any layout issues."*
- *"Check `http://127.0.0.1:5173` for console errors or failed API requests and fix them."*
- *"Fill out the login form on `http://127.0.0.1:3000`, click Submit, and show me the preview."*

### 3D Motion Graphics Video Creation
- *"Create a 5-second 1080x1920 vertical 3D motion graphic intro video with glowing 3D geometry and kinetic title text, preview frame at 2 seconds first, then render to `videos/intro.mp4`."*
- *"Build a custom Three.js 3D product showcase animation, inspect keyframes at 1s and 4s, and export a 1920x1080 30fps MP4 with my voiceover `audio/narration.wav`."*

---

## Included MCP Tools (21 Total)

| Category | Tools |
| --- | --- |
| **Code & Files** | `list_directory`, `read_file`, `write_file`, `edit_file`, `delete_file`, `search_files`, `git_status`, `run_command`, `system_info` |
| **App Runner** | `start_app`, `list_apps`, `get_app_logs`, `stop_app`, `wait_for_port` |
| **Visual Preview & QA** | `preview_page` (live PNG screenshot), `inspect_page` (console/JS/4xx/5xx errors + DOM), `interact_and_preview` (click/fill/scroll + screenshot), `fetch_http` |
| **3D Motion Graphics Studio** | `create_3d_scene_template` (Three.js starter scene), `preview_3d_frame` (inspect exact 3D timestamp as PNG), `render_3d_video` (deterministic frame-by-frame WebGL + FFmpeg H.264 MP4 export with optional audio) |

---

## Optional: Auto-Start on Linux Reboot (`systemd`)

```bash
sed "s|__USER__|$(whoami)|g; s|__APP_DIR__|$(pwd)|g" vps-coding-mcp.service.template | sudo tee /etc/systemd/system/vps-coding-mcp.service
sudo systemctl daemon-reload
sudo systemctl enable --now vps-coding-mcp
```

---

## Troubleshooting

- **3D video says `ffmpeg is not installed`:**
  - Ubuntu/Linux: `sudo apt-get update && sudo apt-get install -y ffmpeg`
  - Windows: `winget install Gyan.FFmpeg` (then reopen terminal)
- **Windows says script execution is blocked:** Double-click `start.bat` (it handles execution policy automatically).
- **Linux says `ensurepip` or `venv` missing:** Run `sudo apt-get update && sudo apt-get install -y python3-venv` and run `./start.sh` again.
- **Port `8765` is already in use:** Change `MCP_PORT=8766` in `.env` and restart.

---

## Security Notes

- **Never commit or share `.env`** — your `MCP_SECRET_TOKEN` is your private key.
- Point your **Workspace Folder** (in the Control Panel) to your projects folder rather than your entire drive.

## License

MIT License — see [LICENSE](LICENSE).
