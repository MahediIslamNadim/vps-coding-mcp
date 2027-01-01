# VPS Coding MCP Server (Full Coding Agent + Live Visual Preview)

A lightweight, secure **Streamable HTTP MCP (Model Context Protocol)** server built with [FastMCP](https://gofastmcp.com/) and [Playwright](https://playwright.dev/python/) that turns **Gemini Custom Connectors** (or any remote MCP client) into a **full visual coding agent** on your **Ubuntu / Linux VPS** (including Instabox, Hetzner, DigitalOcean, or cloud sandboxes).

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

- **Streamable HTTP Transport:** Built on FastMCP HTTP transport (`/mcp/<secret-token>`) for modern remote MCP clients.
- **No Docker Required:** Runs natively in a Python `.venv` with optional `systemd` auto-start.
- **Live Visual Preview:** Headless Chromium via Playwright returns MCP `Image` screenshots directly to the model.
- **Background App Manager:** Start, restart, tail logs, wait for ports, and stop dev servers (`vite`, `next`, `uvicorn`, `flask`, etc.).
- **Secret Endpoint Protection:** Refuses to start without a strong random `MCP_SECRET_TOKEN` in `.env`.
- **Workspace Sandboxing & Guardrails:** Confines file access to `WORKSPACE_DIR`, enforces command timeouts, and blocks destructive commands.

---

## Prerequisites

- Ubuntu / Debian / Linux VPS (e.g., Instabox, Hetzner, DigitalOcean, AWS EC2)
- Python 3.10+ and `git`
- An HTTPS endpoint for your MCP port (automatic on **Instabox** via `+ Publish port`, or via **Cloudflare Tunnel** / **Nginx + Let's Encrypt** on a standard VPS)
- An eligible Google account with **+ Custom** enabled on [Gemini Connectors](https://gemini.google.com/customize/connectors)

---

## Step-by-Step Installation & Setup

### Step 1: Clone the Repository

SSH into your VPS (or open your cloud sandbox terminal) and clone the repo:

```bash
git clone https://github.com/MahediIslamNadim/vps-coding-mcp.git
cd vps-coding-mcp
```

### Step 2: Run the Setup Script

Install `python3-venv` if your Ubuntu image does not include it:

```bash
sudo apt-get update && sudo apt-get install -y python3-venv python3-pip
```

Run `setup.sh`:

```bash
chmod +x setup.sh
./setup.sh
```

`setup.sh` will automatically:
1. Create a Python virtual environment (`.venv`)
2. Install Python dependencies (`fastmcp`, `playwright`, `httpx`, `python-dotenv`, `starlette`)
3. Install Playwright's headless Chromium browser and required system libraries
4. Generate a `.env` file (`chmod 600`) with a cryptographically secure random `MCP_SECRET_TOKEN`

### Step 3: Customize `.env` (Optional)

Edit `.env` to change your port, timeout, or allowed workspace directory:

```bash
nano .env
```

```env
MCP_HOST=0.0.0.0
MCP_PORT=8765
MCP_SECRET_TOKEN=your-auto-generated-secret-token
WORKSPACE_DIR=/home/ubuntu/projects
CMD_TIMEOUT_SECONDS=60
MAX_OUTPUT_CHARS=20000
```

> **Security Tip:** Set `WORKSPACE_DIR` to your dedicated projects folder (and run under a non-root user whenever possible).

### Step 4: Start the Server

Choose the run mode that fits your environment:

#### Option A: Foreground (Quick Test)
```bash
.venv/bin/python server.py
```

#### Option B: Background (`nohup`)
```bash
nohup .venv/bin/python server.py > mcp.log 2>&1 &
```
Check logs:
```bash
tail -f mcp.log
```
Stop the server:
```bash
pkill -f "server.py"
```

#### Option C: `systemd` Service (Auto-start on Reboot)
```bash
sed "s|__USER__|$(whoami)|g; s|__APP_DIR__|$(pwd)|g" vps-coding-mcp.service.template | sudo tee /etc/systemd/system/vps-coding-mcp.service
sudo systemctl daemon-reload
sudo systemctl enable --now vps-coding-mcp
sudo systemctl status vps-coding-mcp
```

### Step 5: Verify Locally

Test the health endpoint from your VPS terminal:

```bash
curl http://127.0.0.1:8765/health
```

Expected response:
```json
{"status":"ok","service":"vps-coding-mcp","workspace":"/home/ubuntu/projects","running_apps":0}
```

### Step 6: Expose Over HTTPS

Remote MCP clients require an `https://` URL. Choose one method:

- **Instabox / Cloud Sandboxes:** Open **Connect → + Publish port**, publish port `8765`, and copy the generated `https://8765-<instance-id>.instabox.tech` URL.
- **Standard Ubuntu VPS (Cloudflare Tunnel — quickest, no domain SSL config needed):**
  ```bash
  cloudflared tunnel --url http://127.0.0.1:8765
  ```
- **Standard Ubuntu VPS (Custom Domain + Nginx/Caddy):** Reverse proxy `https://mcp.yourdomain.com` to `http://127.0.0.1:8765` with TLS enabled.

Verify your public HTTPS endpoint in a browser:
```text
https://<your-https-host>/health
```

### Step 7: Connect to Gemini Custom Connectors

Retrieve your secret token from `.env`:

```bash
grep MCP_SECRET_TOKEN .env
```

Construct your full MCP Server URL:
```text
https://<your-https-host>/mcp/<YOUR_MCP_SECRET_TOKEN>
```

Then connect it in Gemini:
1. Open **[Gemini Connectors](https://gemini.google.com/customize/connectors)**.
2. Click **+ Custom** (*Create custom app*).
3. Paste your full `https://<your-https-host>/mcp/<YOUR_MCP_SECRET_TOKEN>` URL.
4. Click **Next**, review the available tools, and click **Connect**.

### Step 8: Test the Full Visual Coding Workflow in Chat

Try prompts like:
- *"Start my web app on port 3000, take a desktop and mobile preview screenshot, check for console errors, and fix any layout issues."*
- *"Run `npm run dev`, open `http://127.0.0.1:5173`, click the Login button, and show me the resulting preview."*
- *"Inspect `http://127.0.0.1:8000/dashboard` for failed API requests and fix the broken endpoint in the code."*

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
| `stop_app` | Cleanly terminate a running background app |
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
   .venv/bin/python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. Update `MCP_SECRET_TOKEN` in `.env` and restart the server.
3. Update or re-add the connector URL in [Gemini Connectors](https://gemini.google.com/customize/connectors).

---

## Troubleshooting

- **Playwright Chromium fails to launch (`missing shared libraries`):**
  Run `sudo .venv/bin/playwright install-deps chromium` and `.venv/bin/playwright install chromium`.
- **`python3-venv` / `ensurepip` error during `setup.sh`:**
  Run `sudo apt-get update && sudo apt-get install -y python3-venv` and re-run `./setup.sh`.
- **`Address already in use` on port `8765`:**
  Stop the running instance (`pkill -f "server.py"`) or change `MCP_PORT` in `.env`.
- **Connection fails or returns `404`:**
  - Verify your URL ends with `/mcp/<YOUR_MCP_SECRET_TOKEN>` with no trailing spaces.
  - Confirm `https://<your-https-host>/health` returns `{"status":"ok",...}`.
  - Check logs via `cat mcp.log` or `sudo journalctl -u vps-coding-mcp -n 50`.

---

## Security Best Practices

- **Never commit `.env`** (already excluded in `.gitignore`).
- Treat your full `/mcp/<TOKEN>` URL like a password—never share it publicly.
- Run as a dedicated non-root user whenever possible and scope `WORKSPACE_DIR` strictly to your project directory.

---

## License

MIT License — see [LICENSE](LICENSE) for details.
