# VPS & Local Coding MCP Server (Linux, macOS & Windows)

A lightweight, secure **Streamable HTTP MCP (Model Context Protocol)** server built with [FastMCP](https://gofastmcp.com/) and [Playwright](https://playwright.dev/python/) that turns **Gemini Custom Connectors** (or any remote MCP client) into a **full visual coding agent** on your **Ubuntu / Linux VPS**, **macOS**, or **Windows PC**.

Your AI assistant can write code, start dev servers, **see real rendered browser screenshots of the running app**, inspect console/network errors, click and fill UI forms, and iterate on the code until everything looks and works right.

---

## Full Coding Agent Loop

1. **Read & Edit Code:** Browse files (`list_directory`, `search_files`, `read_file`) and make targeted edits (`edit_file`, `write_file`).
2. **Run the App:** Launch any dev server in the background (`start_app`, `wait_for_port`) and inspect live server output (`get_app_logs`).
3. **See the Live Preview:** Render the running web app in headless Chromium (`preview_page`)—returns a real PNG screenshot directly to Gemini (supports desktop, mobile, full-page, or specific CSS selectors).
4. **Debug & Interact:** Inspect browser console errors, uncaught exceptions, failed 4xx/5xx requests, and DOM elements (`inspect_page`), or click buttons and fill forms to verify flows visually (`interact_and_preview`).
5. **Iterate & Verify:** Fix issues in code and re-capture the preview until the UI and APIs pass cleanly.

---

## Key Features

- **Cross-Platform (Linux, macOS & Windows):** Native process-tree management (`killpg` on Unix, `taskkill /F /T` on Windows) and dedicated setup scripts (`setup.sh` and `setup.ps1`).
- **Streamable HTTP Transport:** Built on FastMCP HTTP transport (`/mcp/<secret-token>`) for modern remote MCP clients.
- **No Docker Required:** Runs natively in a Python `.venv` with optional `systemd` auto-start on Linux.
- **Live Visual Preview:** Headless Chromium via Playwright returns MCP `Image` screenshots directly to the model.
- **Background App Manager:** Start, restart, tail logs, wait for ports, and stop dev servers (`vite`, `next`, `uvicorn`, `flask`, etc.).
- **Secret Endpoint Protection & Sandboxing:** Refuses to start without a strong random `MCP_SECRET_TOKEN` in `.env`, confines file access to `WORKSPACE_DIR`, enforces command timeouts, and blocks destructive commands.

---

## Prerequisites

- **Linux/VPS** (Ubuntu, Debian, Instabox, Hetzner, DigitalOcean) **or Windows 10/11** (PowerShell 5.1+)
- Python 3.10+ and `git`
- An HTTPS URL pointing to your MCP port:
  - **Instabox:** Built-in via **Connect → + Publish port**
  - **Windows PC / Standard VPS:** Free instant HTTPS via **Cloudflare Tunnel** (`cloudflared`) or Nginx/Caddy + SSL
- An eligible Google account with **+ Custom** enabled on [Gemini Connectors](https://gemini.google.com/customize/connectors)

---

## Option 1: Setup on Ubuntu / Linux VPS (Instabox, Hetzner, etc.)

### 1. Clone & Run `setup.sh`

```bash
git clone https://github.com/MahediIslamNadim/vps-coding-mcp.git
cd vps-coding-mcp
sudo apt-get update && sudo apt-get install -y python3-venv python3-pip
chmod +x setup.sh
./setup.sh
```

`setup.sh` creates `.venv`, installs Python packages + Playwright Chromium, and generates `.env` with a fresh random `MCP_SECRET_TOKEN`.

### 2. Start the Server

- **Foreground (quick test):**
  ```bash
  .venv/bin/python server.py
  ```
- **Background (`nohup`):**
  ```bash
  nohup .venv/bin/python server.py > mcp.log 2>&1 &
  tail -f mcp.log
  ```
- **`systemd` Service (auto-start on reboot):**
  ```bash
  sed "s|__USER__|$(whoami)|g; s|__APP_DIR__|$(pwd)|g" vps-coding-mcp.service.template | sudo tee /etc/systemd/system/vps-coding-mcp.service
  sudo systemctl daemon-reload
  sudo systemctl enable --now vps-coding-mcp
  ```

### 3. Expose Over HTTPS

- **Instabox:** Go to **Connect → + Publish port**, publish port `8765`, and copy `https://8765-<instance-id>.instabox.tech`.
- **Standard Linux VPS (Cloudflare Tunnel):**
  ```bash
  cloudflared tunnel --url http://127.0.0.1:8765
  ```

---

## Option 2: Setup on Windows (PowerShell)

### 1. Clone & Run `setup.ps1`

Open **PowerShell** and run:

```powershell
git clone https://github.com/MahediIslamNadim/vps-coding-mcp.git
cd vps-coding-mcp
powershell -ExecutionPolicy Bypass -File setup.ps1
```

`setup.ps1` creates `.venv`, installs dependencies + Playwright Chromium, and generates `.env` with a fresh `MCP_SECRET_TOKEN` and `WORKSPACE_DIR` set to your user folder (you can edit `.env` to point to a specific projects folder like `C:\Users\YourName\Projects`).

### 2. Start the Server

```powershell
.\.venv\Scripts\python.exe server.py
```

Verify locally in another PowerShell window:

```powershell
Invoke-RestMethod http://127.0.0.1:8765/health
```

### 3. Expose Over HTTPS (Cloudflare Tunnel)

Install `cloudflared` (one-time):

```powershell
winget install Cloudflare.cloudflared
```

Start an HTTPS tunnel in a second PowerShell window:

```powershell
cloudflared tunnel --url http://127.0.0.1:8765
```

Copy the generated `https://<random>.trycloudflare.com` URL.

---

## Connect to Gemini Custom Connectors (All Platforms)

1. Check your secret token in `.env`:
   - Linux/macOS: `grep MCP_SECRET_TOKEN .env`
   - Windows PowerShell: `Select-String MCP_SECRET_TOKEN .env`
2. Verify your HTTPS health endpoint in a browser:
   ```text
   https://<your-https-host>/health
   ```
3. Build your full MCP Server URL:
   ```text
   https://<your-https-host>/mcp/<YOUR_MCP_SECRET_TOKEN>
   ```
4. Open **[Gemini Connectors](https://gemini.google.com/customize/connectors)** → click **+ Custom** (*Create custom app*) → paste the full URL → click **Next** → **Connect**.

### Test Prompts in Chat

- *"Check my system info and list the files in my workspace."*
- *"Start my web app on port 3000, take a desktop and mobile preview screenshot, check for console errors, and fix any layout issues."*
- *"Run `npm run dev`, open `http://127.0.0.1:5173`, click the Submit button, and verify the preview."*

---

## Available MCP Tools (18 Total)

### File & Codebase Tools
| Tool | Description |
| --- | --- |
| `list_directory` | Browse directory trees inside `WORKSPACE_DIR` |
| `read_file` | Read text files with 1-indexed line numbers |
| `write_file` | Create or overwrite files (auto-creates parent directories) |
| `edit_file` | Exact search-and-replace editing inside existing files |
| `delete_file` | Delete a single file inside the workspace |
| `search_files` | Regex or substring search across files with glob filtering |
| `run_command` | Execute shell commands with timeout and safety guardrails |
| `git_status` | Return current branch, `git status -sb`, and recent commits |
| `system_info` | Return OS, Python/Node/Git/Playwright status, and disk space |

### Background App / Dev Server Manager
| Tool | Description |
| --- | --- |
| `start_app` | Launch or restart a dev server / app in the background |
| `list_apps` | List all managed apps with PID, running status, and port |
| `get_app_logs` | Read the latest stdout/stderr logs of a managed app |
| `stop_app` | Cleanly terminate a running background app (full process tree on Linux & Windows) |
| `wait_for_port` | Wait until a local port accepts connections |

### Live Visual Preview & Browser Inspection (Playwright)
| Tool | Description |
| --- | --- |
| `preview_page` | Render any URL in headless Chromium and return a live PNG screenshot (desktop, mobile, full-page, or selector) |
| `inspect_page` | Capture HTTP status, console errors/warnings, uncaught JS errors, failed 4xx/5xx requests, and interactive DOM elements |
| `interact_and_preview` | Execute UI actions (`click`, `fill`, `press`, `scroll`, `wait_for_selector`) and return the updated PNG screenshot |
| `fetch_http` | Send HTTP requests (GET/POST/PUT/DELETE) to test local backend APIs |

---

## Rotating Your Secret Token

1. Generate a new token:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. Update `MCP_SECRET_TOKEN` in `.env` and restart `server.py`.
3. Update or re-add the connector URL in [Gemini Connectors](https://gemini.google.com/customize/connectors).

---

## Troubleshooting

- **Windows PowerShell script execution blocked:** Always run with `powershell -ExecutionPolicy Bypass -File setup.ps1`.
- **Playwright Chromium fails to launch on Linux (`missing shared libraries`):** Run `sudo .venv/bin/playwright install-deps chromium` and `.venv/bin/playwright install chromium`.
- **`Address already in use` on port `8765`:** Stop the previous instance or change `MCP_PORT` in `.env`.
- **Connection fails or returns `404`:** Confirm `https://<your-https-host>/health` returns `{"status":"ok",...}` and that your connector URL ends with `/mcp/<YOUR_MCP_SECRET_TOKEN>` without trailing spaces.

---

## Security Best Practices

- **Never commit `.env`** (already excluded in `.gitignore`).
- Treat your full `/mcp/<TOKEN>` URL like a password—never share it publicly.
- Scope `WORKSPACE_DIR` strictly to your projects folder rather than the whole disk.

---

## License

MIT License — see [LICENSE](LICENSE) for details.
