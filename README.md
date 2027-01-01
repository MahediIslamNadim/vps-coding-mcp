# VPS & Local Coding MCP Server

Turn **Gemini** into a **full visual coding agent** on your **Windows PC** or **Ubuntu / Instabox VPS** in 3 minutes.

No Docker. No manual `.env` editing. Includes a built-in **Web Control Panel**, **one-click launchers** (`start.bat` & `start.sh`), background dev-server runner, and **live browser screenshot previews** so Gemini can see your UI, catch console/API errors, click buttons, and fix code automatically.

---

## 3-Minute Quick Start

### On Windows (Easiest — Double-Click!)

1. **Install Python 3.10+** (from [python.org](https://www.python.org/downloads/) — check *"Add Python to PATH"*).
2. **Download or clone this repo:**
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
   *(If `python3-venv` is missing on Ubuntu, run `sudo apt-get update && sudo apt-get install -y python3-venv` first.)*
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
- **See the latest screenshot preview** that Gemini captured from your app.

---

## What You Can Ask Gemini Once Connected

- *"List the files in my workspace and explain the project structure."*
- *"Start my web app on port 3000, take a desktop and mobile preview screenshot, and fix any layout issues."*
- *"Check `http://127.0.0.1:5173` for console errors or failed API requests and fix them."*
- *"Fill out the login form on `http://127.0.0.1:3000`, click Submit, and show me the preview."*

---

## Included MCP Tools (18 Total)

| Category | Tools |
| --- | --- |
| **Code & Files** | `list_directory`, `read_file`, `write_file`, `edit_file`, `delete_file`, `search_files`, `git_status`, `run_command`, `system_info` |
| **App Runner** | `start_app`, `list_apps`, `get_app_logs`, `stop_app`, `wait_for_port` |
| **Visual Preview & QA** | `preview_page` (live PNG screenshot), `inspect_page` (console/JS/4xx/5xx errors + DOM), `interact_and_preview` (click/fill/scroll + screenshot), `fetch_http` |

---

## Optional: Auto-Start on Linux Reboot (`systemd`)

```bash
sed "s|__USER__|$(whoami)|g; s|__APP_DIR__|$(pwd)|g" vps-coding-mcp.service.template | sudo tee /etc/systemd/system/vps-coding-mcp.service
sudo systemctl daemon-reload
sudo systemctl enable --now vps-coding-mcp
```

---

## Troubleshooting

- **Windows says script execution is blocked:** Double-click `start.bat` (it handles execution policy automatically).
- **Linux says `ensurepip` or `venv` missing:** Run `sudo apt-get update && sudo apt-get install -y python3-venv` and run `./start.sh` again.
- **Port `8765` is already in use:** Change `MCP_PORT=8766` in `.env` and restart.
- **Forgot your token?** Open `.env` (or run `grep MCP_SECRET_TOKEN .env` on Linux / `Select-String MCP_SECRET_TOKEN .env` on Windows).

---

## Security Notes

- **Never commit or share `.env`** — your `MCP_SECRET_TOKEN` is your private key.
- Point your **Workspace Folder** (in the Control Panel) to your projects folder rather than your entire drive.

## License

MIT License — see [LICENSE](LICENSE).
