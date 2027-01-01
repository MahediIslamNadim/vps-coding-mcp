# VPS Coding MCP Server — Step-by-Step Full Guide

একটি নিরাপদ, হালকা **Streamable HTTP MCP (Model Context Protocol)** সার্ভার, যা তোমার **Ubuntu / Instabox VPS**-এ চালিয়ে সরাসরি **Gemini Custom Connectors**-এর সাথে কানেক্ট করা যায়। কানেক্ট হয়ে গেলে Gemini চ্যাট থেকেই তোমার VPS-এর ফাইল দেখা, কোড এডিট করা, সার্চ করা এবং শেল কমান্ড রান করা যাবে।

---

## পূর্বশর্ত (Prerequisites)

- Ubuntu / Linux VPS (যেমন: **Instabox**)
- `python3` (3.10+) ও `git` ইনস্টল করা থাকতে হবে
- একটি যোগ্য (18+) Google অ্যাকাউন্ট যেখানে [Gemini Connectors](https://gemini.google.com/customize/connectors)-এ **+ Custom** অপশন আছে

---

## ধাপ ১: VPS-এ প্রজেক্ট ক্লোন করা

তোমার Instabox VPS-এর টার্মিনাল ওপেন করো (যেমন **Computer** ট্যাব বা SSH দিয়ে)।

যেহেতু এই রিপোজিটরিটি **Private**, তাই ক্লোন করার জন্য GitHub Personal Access Token (PAT) ব্যবহার করো:

```bash
git clone https://MahediIslamNadim:<YOUR_GITHUB_PAT>@github.com/MahediIslamNadim/vps-coding-mcp.git
cd vps-coding-mcp
```

> **টিপস:** তোমার কাছে PAT না থাকলে GitHub-এ `Settings -> Developer settings -> Personal access tokens -> Fine-grained tokens` থেকে এই রিপোর জন্য read-only টোকেন বানিয়ে নাও। (অথবা এই রিপোতে কোনো সিক্রেট নেই—চাইলে রিপোটি Public করে সরাসরি `git clone https://github.com/MahediIslamNadim/vps-coding-mcp.git` চালাতে পারো।)

---

## ধাপ ২: অটোমেটিক সেটআপ চালানো (`setup.sh`)

যদি VPS-এ `python3-venv` না থাকে, আগে ইনস্টল করে নাও:

```bash
sudo apt-get update && sudo apt-get install -y python3-venv python3-pip
```

এরপর সেটআপ স্ক্রিপ্ট রান করো:

```bash
chmod +x setup.sh
./setup.sh
```

**`setup.sh` যা যা করবে:**
1. `.venv` নামে Python ভার্চুয়াল এনভায়রনমেন্ট তৈরি করবে।
2. `requirements.txt` থেকে `fastmcp`, `python-dotenv`, `starlette` ইনস্টল করবে।
3. `.env` ফাইল তৈরি করে একটি শক্তিশালী র‍্যান্ডম `MCP_SECRET_TOKEN` বসিয়ে দেবে।
4. স্ক্রিনে তোমার সম্পূর্ণ সিক্রেট MCP URL-এর ফরম্যাট দেখিয়ে দেবে।

### `.env` কনফিগারেশন (প্রয়োজনে পরিবর্তন)

চাইলে `.env` ফাইল এডিট করে `WORKSPACE_DIR` বা `MCP_PORT` বদলাতে পারো:

```bash
nano .env
```

```env
MCP_HOST=0.0.0.0
MCP_PORT=8765
MCP_SECRET_TOKEN=your-auto-generated-secret-token
WORKSPACE_DIR=/root
CMD_TIMEOUT_SECONDS=60
MAX_OUTPUT_CHARS=20000
```

- `WORKSPACE_DIR`: যে ফোল্ডারের ভেতরে Gemini কাজ করতে পারবে (যেমন `/root` বা `/home/user/projects`)। এর বাইরের কোনো ফাইলে অ্যাক্সেস ব্লক করা থাকবে।
- `MCP_SECRET_TOKEN`: তোমার সিক্রেট কী—কখনো কারও সাথে শেয়ার করবে না।

---

## ধাপ ৩: MCP সার্ভার চালু করা

তোমার প্রয়োজন অনুযায়ী যেকোনো **একটি** পদ্ধতি বেছে নাও:

### পদ্ধতি A: দ্রুত টেস্ট করার জন্য (Foreground)
```bash
.venv/bin/python server.py
```
সার্ভার চালু হলে টার্মিনালে `Starting vps-coding-mcp on http://0.0.0.0:8765/mcp/...` দেখাবে। বন্ধ করতে `Ctrl + C` চাপো।

### পদ্ধতি B: ব্যাকগ্রাউন্ডে সবসময় চালিয়ে রাখা (`nohup`) — Instabox-এর জন্য সবচেয়ে সহজ
```bash
nohup .venv/bin/python server.py > mcp.log 2>&1 &
```
লগ দেখতে:
```bash
tail -f mcp.log
```
সার্ভার বন্ধ করতে:
```bash
pkill -f "server.py"
```

### পদ্ধতি C: `systemd` সার্ভিস হিসেবে (VPS রিবুট হলেও অটো-স্টার্ট হবে)
```bash
sed "s|__USER__|$(whoami)|g; s|__APP_DIR__|$(pwd)|g" vps-coding-mcp.service.template | sudo tee /etc/systemd/system/vps-coding-mcp.service
sudo systemctl daemon-reload
sudo systemctl enable --now vps-coding-mcp
sudo systemctl status vps-coding-mcp
```

---

## ধাপ ৪: লোকাল হেলথ চেক টেস্ট

সার্ভার ঠিকমতো চলছে কি না তা VPS টার্মিনাল থেকেই যাচাই করো:

```bash
curl http://127.0.0.1:8765/health
```

সঠিক আউটপুট এমন আসবে:
```json
{"status":"ok","service":"vps-coding-mcp","workspace":"/root"}
```

---

## ধাপ ৫: Instabox-এ পোর্ট পাবলিশ করা (HTTPS URL পাওয়া)

1. Instabox ড্যাশবোর্ডে যাও → **Connect** ট্যাবে ক্লিক করো।
2. ডানদিকে **+ Publish port** বাটনে ক্লিক করো।
3. পোর্ট নম্বর হিসেবে **`8765`** (বা `.env`-এ যে `MCP_PORT` দিয়েছ) দিয়ে পাবলিশ করো।
4. Instabox সাথে সাথে একটি `https://` URL দেবে, যেমন:
   ```text
   https://8765-<your-instance-id>.instabox.tech
   ```
5. ব্রাউজারে `https://8765-<your-instance-id>.instabox.tech/health` ওপেন করে দেখো `{"status":"ok",...}` আসছে কি না। আসলে বুঝবে তোমার সার্ভার ইন্টারনেট থেকে সঠিকভাবে রিচেবল।

---

## ধাপ ৬: Gemini Custom Connectors-এ কানেক্ট করা

প্রথমে VPS টার্মিনাল থেকে তোমার সিক্রেট টোকেনটি দেখে নাও:

```bash
grep MCP_SECRET_TOKEN .env
```

এবার তোমার পূর্ণ **MCP Server URL** তৈরি হবে এভাবে:
```text
https://8765-<your-instance-id>.instabox.tech/mcp/<তোমার-MCP_SECRET_TOKEN>
```

এখন Gemini-তে কানেক্ট করো:
1. ব্রাউজারে **[Gemini Connectors](https://gemini.google.com/customize/connectors)** ওপেন করো।
2. **+ Custom** (Create custom app)-এ ক্লিক করো।
3. **MCP Server URL** ঘরে ওপরের পূর্ণ `https://.../mcp/<TOKEN>` লিংকটি পেস্ট করো।
4. **Next** ক্লিক করো → টুলগুলোর তালিকা রিভিউ করে **Connect** বাটনে ক্লিক করো।

---

## ধাপ ৭: প্রথম টেস্ট (Gemini চ্যাটে)

কানেক্ট হয়ে গেলে Gemini-তে নতুন চ্যাট খুলে যেকোনো একটা মেসেজ লিখে টেস্ট করো:
- *"আমার VPS-এর system info দেখাও"*
- *"আমার VPS workspace-এর ফাইল লিস্ট দেখাও"*
- *"omni-ai-hub ফোল্ডারের git status চেক করো"*

---

## অন্তর্ভুক্ত MCP টুলসমূহ

| টুল | কাজ |
| --- | --- |
| `list_directory` | প্রজেক্ট ফোল্ডারের ফাইল/ফোল্ডার ট্রি দেখা |
| `read_file` | লাইন নম্বরসহ ফাইল পড়া |
| `write_file` | নতুন ফাইল তৈরি বা ওভাররাইট করা |
| `edit_file` | নির্দিষ্ট অংশ সার্চ-অ্যান্ড-রিপ্লেস করে এডিট করা |
| `delete_file` | ওয়ার্কস্পেসের ভেতরের ফাইল ডিলিট করা |
| `search_files` | পুরো প্রজেক্টে টেক্সট বা regex সার্চ করা |
| `run_command` | শেল কমান্ড চালানো (টাইমআউট ও সেফটি ফিল্টারসহ) |
| `git_status` | Git ব্রাঞ্চ, স্ট্যাটাস ও শেষ ৫টি কমিট দেখা |
| `system_info` | OS, ডিস্ক স্পেস, Python/Node/Git স্ট্যাটাস দেখা |

---

## টোকেন পরিবর্তন (Rotate) ও আপডেট

নিরাপত্তার জন্য কখনো `MCP_SECRET_TOKEN` বদলাতে চাইলে:
1. নতুন টোকেন জেনারেট করো:
   ```bash
   .venv/bin/python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. `.env`-এ নতুন টোকেন বসিয়ে সার্ভার রিস্টার্ট করো।
3. [Gemini Connectors](https://gemini.google.com/customize/connectors)-এ পুরনো কানেক্টর ডিলিট করে নতুন URL দিয়ে আবার কানেক্ট করো।

---

## সাধারণ সমস্যা ও সমাধান (Troubleshooting)

- **`ensurepip is not available` বা `venv` এরর:**
  `sudo apt-get update && sudo apt-get install -y python3-venv` চালিয়ে আবার `./setup.sh` রান করো।
- **`Address already in use` (পোর্ট ৮৭৬৫ ব্যস্ত):**
  আগের প্রসেস বন্ধ করো (`pkill -f "server.py"`) অথবা `.env`-এ `MCP_PORT=8766` দিয়ে নতুন পোর্ট পাবলিশ করো।
- **Gemini কানেক্ট হচ্ছে না / 404 এরর:**
  - নিশ্চিত করো URL-এর শেষে `/mcp/<TOKEN>` সঠিকভাবে আছে এবং শেষে অতিরিক্ত স্পেস নেই।
  - ব্রাউজারে `/health` এন্ডপয়েন্ট খুলে দেখো সার্ভার চলছে কি না।
  - `cat mcp.log` দিয়ে সার্ভার লগ চেক করো।
- **নিরাপত্তা সতর্কতা:**
  - কখনো `.env` ফাইল GitHub-এ পুশ করবে না (`.gitignore`-এ এটি ইতিমধ্যেই ব্লক করা আছে)।
  - তোমার সিক্রেট MCP URL-টি পাসওয়ার্ডের মতো গোপন রাখবে।
