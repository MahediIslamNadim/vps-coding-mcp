# VPS & Local Coding + 3D Motion Graphics + Pro Video Editing MCP Server

Turn **Gemini** into a **full visual coding agent, 3D motion graphics studio, CapCut-style pro video editor, and self-installing dev assistant** on your **Windows PC** or **Ubuntu / Instabox VPS** in 3 minutes.

No Docker. No Blender install. No manual `.env` editing. Includes a built-in **Web Control Panel**, **one-click launchers** (`start.bat` & `start.sh`), **auto tool/package installation (`apt`, `pip`, `npm`, `winget`, `playwright`)**, background dev-server runner, **live browser screenshot previews**, **Three.js 3D motion-graphic MP4 rendering**, and a **9-tool CapCut-style Pro Video Editing Suite** powered by FFmpeg.

---

## 3-Minute Quick Start

### On Windows (Easiest — Double-Click!)

1. **Install Python 3.10+** (from [python.org](https://www.python.org/downloads/) — check *"Add Python to PATH"*).
2. **Clone this repo:**
   ```powershell
   git clone https://github.com/MahediIslamNadim/vps-coding-mcp.git
   cd vps-coding-mcp
   ```
3. **Double-click `start.bat`** — it installs everything automatically on first run and starts the server!
4. **Get an HTTPS URL** (open a second PowerShell window):
   ```powershell
   winget install Cloudflare.cloudflared
   cloudflared tunnel --url http://127.0.0.1:8765
   ```
5. **Open your Web Control Panel** at `https://<your-tunnel-url>/dashboard/<YOUR_TOKEN>` (printed in your terminal), click **Copy URL**, and paste it into **[Gemini Connectors](https://gemini.google.com/customize/connectors) → + Custom → Connect**.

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
- **Change your Workspace Folder** and toggle **Allow AI to Install Tools (`ALLOW_TOOL_INSTALL`)** with one click.
- **Monitor & stop running apps** and view live server logs.
- **Watch & download your latest rendered 3D or edited MP4 video** right in the browser!
- **See the latest screenshot preview** that Gemini captured from your app, 3D scene, or video timeline.

---

## Included MCP Tools (32 Total)

| Category | Tools |
| --- | --- |
| **Code & Files (9)** | `list_directory`, `read_file`, `write_file`, `edit_file`, `delete_file`, `search_files`, `git_status`, `run_command`, `system_info` |
| **Tool & Package Installer (2)** | `check_installed_tools`, `install_tool` (`apt`, `pip`, `npm`, `winget`, `playwright` — controlled by `ALLOW_TOOL_INSTALL`) |
| **App Runner (5)** | `start_app`, `list_apps`, `get_app_logs`, `stop_app`, `wait_for_port` |
| **Visual Preview & QA (4)** | `preview_page` (live PNG screenshot), `inspect_page` (console/JS/4xx/5xx errors + DOM), `interact_and_preview` (click/fill/scroll + screenshot), `fetch_http` |
| **3D Motion Graphics (3)** | `create_3d_scene_template`, `preview_3d_frame`, `render_3d_video` (Three.js WebGL + FFmpeg H.264 MP4) |
| **Pro Video Editing (9)** | `probe_video`, `preview_video_frame`, `trim_and_speed_video`, `concat_with_transitions`, `color_grade_and_effects`, `add_subtitles_and_text`, `mix_audio_tracks`, `resize_for_platform`, `overlay_pip_or_watermark` |

---

## Optional: Auto-Start on Linux Reboot (`systemd`)

```bash
sed "s|__USER__|$(whoami)|g; s|__APP_DIR__|$(pwd)|g" vps-coding-mcp.service.template | sudo tee /etc/systemd/system/vps-coding-mcp.service
sudo systemctl daemon-reload
sudo systemctl enable --now vps-coding-mcp
```

---

## Security Notes

- **Never commit or share `.env`** — your `MCP_SECRET_TOKEN` is your private key.
- You can turn **Allow AI to Install Tools** ON or OFF anytime from the Web Control Panel (`/dashboard/<TOKEN>`).
- Point your **Workspace Folder** to your projects folder rather than your entire drive.

## License

MIT License — see [LICENSE](LICENSE).
