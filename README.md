# VPS Coding MCP Server

A lightweight, secure **Streamable HTTP MCP (Model Context Protocol)** server built with **FastMCP** so you can connect your Ubuntu / Instabox VPS to **Gemini Custom Connectors** and code, search, edit files, and run commands directly from chat.

## Features

- **Streamable HTTP Transport** (`fastmcp`) — works directly behind Instabox `+ Publish port` HTTPS URLs (no Nginx or Docker required).
- **Secret Endpoint Protection** — requires a strong random `MCP_SECRET_TOKEN` in the URL path (`/mcp/<token>`) so public ports cannot be accessed by strangers.
- **Workspace Sandboxing** — all file operations are restricted to `WORKSPACE_DIR` with path-traversal protection.
- **Coding Tools Included:**
  - `list_directory` — browse project structure (skips `.git`, `node_modules`, `.venv`, `__pycache__`)
  - `read_file` — read files with line numbers
  - `write_file` — create or overwrite files
  - `edit_file` — surgical search-and-replace editing
  - `delete_file` — remove a file inside workspace
  - `search_files` — regex/text search across the codebase
  - `run_command` — run shell commands with timeout and safety guardrails
  - `git_status` — inspect git branch, status, and recent commits
  - `system_info` — check OS, Python/Node availability, and disk usage
- **Health Check:** `GET /health` returns server status without leaking your secret token.

---

## Quick Start on Instabox / Ubuntu VPS

### 1. Clone and Run Setup

```bash
git clone https://github.com/MahediIslamNadim/vps-coding-mcp.git
cd vps-coding-mcp
chmod +x setup.sh
./setup.sh
```

`setup.sh` creates `.venv`, installs dependencies, and generates a `.env` file with a fresh random `MCP_SECRET_TOKEN`.

### 2. Start the MCP Server

Foreground (for quick testing):
```bash
.venv/bin/python server.py
```

Background (using `nohup` or `tmux`):
```bash
nohup .venv/bin/python server.py > mcp.log 2>&1 &
```

Or install as a `systemd` service (if systemd is enabled on your VPS):
```bash
sed "s|__USER__|$(whoami)|g; s|__APP_DIR__|$(pwd)|g" vps-coding-mcp.service.template | sudo tee /etc/systemd/system/vps-coding-mcp.service
sudo systemctl daemon-reload
sudo systemctl enable --now vps-coding-mcp
```

### 3. Publish Port in Instabox

1. Open your Instabox dashboard -> **Connect** tab -> **+ Publish port**.
2. Publish port **`8765`** (or whatever `MCP_PORT` you set in `.env`).
3. Instabox will generate an HTTPS URL like:
   `https://8765-<your-instance-id>.instabox.tech`

### 4. Connect to Gemini

1. Open **[Gemini Connectors](https://gemini.google.com/customize/connectors)**.
2. Click **+ Custom** (Create custom app).
3. Paste your full secret MCP URL:
   `https://8765-<your-instance-id>.instabox.tech/mcp/<YOUR_MCP_SECRET_TOKEN>`
4. Click **Next**, review the tools, and click **Connect**.

---

## Security Notes

- **Never share or commit `.env`** — your `MCP_SECRET_TOKEN` acts as the access key to your workspace.
- Keep `WORKSPACE_DIR` scoped to the directory where your projects live (e.g., `/root/projects` or `/home/ubuntu`).
- Rotate `MCP_SECRET_TOKEN` anytime by updating `.env` and restarting `server.py`.
