# VPS Coding MCP Server

A lightweight, secure **Streamable HTTP MCP (Model Context Protocol)** server built with [FastMCP](https://gofastmcp.com/) that lets you connect any **Ubuntu / Linux VPS** (including **Instabox**, DigitalOcean, Hetzner, or cloud sandboxes) to **Gemini Custom Connectors** or any remote MCP client.

Once connected, your AI assistant can inspect directories, read and edit code, search files, check Git status, and run shell commands safely inside your chosen workspace.

---

## Key Features

- **Streamable HTTP Transport:** Built on FastMCP HTTP transport (`/mcp/<secret-token>`) for modern remote MCP clients.
- **No Docker Required:** Runs natively in a lightweight Python virtual environment (`.venv`) with optional `systemd` auto-start.
- **Secret Endpoint Protection:** Refuses to start without a strong random `MCP_SECRET_TOKEN` in `.env`, keeping public HTTPS ports protected.
- **Workspace Sandboxing:** All file operations are strictly confined to `WORKSPACE_DIR` with path-traversal protection.
- **Command Guardrails:** Enforces execution timeouts, output truncation, and blocks destructive system commands (`rm -rf /`, `mkfs`, `dd`, `shutdown`, `reboot`).
- **Health Check Endpoint:** `GET /health` reports server status without exposing your secret token.

---

## Prerequisites

- Ubuntu / Debian / Linux VPS (e.g., Instabox, Hetzner, DigitalOcean, AWS EC2)
- Python 3.10+ and `git`
- An HTTPS endpoint for your MCP port (automatic on **Instabox** via `+ Publish port`, or via **Cloudflare Tunnel** / **Nginx + Let's Encrypt** on standard VPS)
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
2. Install dependencies from `requirements.txt`
3. Generate a `.env` file (`chmod 600`) with a cryptographically secure random `MCP_SECRET_TOKEN`
4. Print your ready-to-use MCP endpoint URL format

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

> **Security Tip:** Set `WORKSPACE_DIR` to your dedicated projects folder (and run under a non-root user whenever possible) to limit blast radius.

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
{"status":"ok","service":"vps-coding-mcp","workspace":"/home/ubuntu/projects"}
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

### Step 8: Test in Chat

Start a new chat and try prompts like:
- *"Check my VPS system info."*
- *"List the files in my workspace directory."*
- *"Check git status in my project folder."*

---

## Available MCP Tools

| Tool | Description |
| --- | --- |
| `list_directory` | Browse directory trees inside `WORKSPACE_DIR` (skips `.git`, `node_modules`, `.venv`, `__pycache__`) |
| `read_file` | Read text files with 1-indexed line numbers and line ranges |
| `write_file` | Create or overwrite files (auto-creates parent directories) |
| `edit_file` | Exact search-and-replace editing inside existing files |
| `delete_file` | Delete a single file inside the workspace |
| `search_files` | Regex or substring search across files with glob filtering |
| `run_command` | Execute shell commands inside the workspace with timeout and safety guardrails |
| `git_status` | Return current branch, `git status -sb`, and the 5 most recent commits |
| `system_info` | Return hostname, OS, Python version, disk space, and Git/Node availability |

---

## Rotating Your Secret Token

To rotate `MCP_SECRET_TOKEN` at any time:

1. Generate a new token:
   ```bash
   .venv/bin/python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. Update `MCP_SECRET_TOKEN` in `.env` and restart the server.
3. Update or re-add the connector URL in [Gemini Connectors](https://gemini.google.com/customize/connectors).

---

## Troubleshooting

- **`python3-venv` / `ensurepip` error during `setup.sh`:**
  Run `sudo apt-get update && sudo apt-get install -y python3-venv` and re-run `./setup.sh`.
- **`Address already in use` on port `8765`:**
  Stop the running instance (`pkill -f "server.py"`) or change `MCP_PORT` in `.env`.
- **Connection fails or returns `404`:**
  - Verify your URL ends with `/mcp/<YOUR_MCP_SECRET_TOKEN>` with no trailing spaces.
  - Confirm `https://<your-https-host>/health` returns `{"status":"ok",...}`.
  - Inspect server output with `cat mcp.log` or `sudo journalctl -u vps-coding-mcp -n 50`.

---

## Security Best Practices

- **Never commit `.env`** (already excluded in `.gitignore`).
- Treat your full `/mcp/<TOKEN>` URL like a password—never paste it in public forums, screenshots, or repositories.
- Run the server as a dedicated non-root user whenever possible and restrict `WORKSPACE_DIR` to only the folders you want accessible.

---

## License

MIT License — see [LICENSE](LICENSE) for details.
