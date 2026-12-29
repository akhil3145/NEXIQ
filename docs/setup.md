# Setup on Windows

All commands are for PowerShell, in the project folder.

## 1. Install

```powershell
git clone https://github.com/akhil3145/NEXIQ.git
cd NEXIQ
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest
```

The commands call the virtual environment's Python directly, so nothing has to be activated.

## 2. Add your Gemini key

Only the agent and the evaluation need this.

1. Open [aistudio.google.com/api-keys](https://aistudio.google.com/api-keys), sign in and choose **Create API key**.
2. Copy the template and open it:

```powershell
Copy-Item .env.example .env
notepad .env
```

3. Replace `your-gemini-api-key-here` with your key, save, and close Notepad.
4. Check that Git ignores the file. This must print `.env`:

```powershell
git check-ignore .env
```

| Setting | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | none | Required by the agent |
| `GEMINI_MODEL` | `gemini-helium` | Any Gemini model that supports function calling |
| `AGENT_MAX_ROUNDS` | `6` | From 1 to 20 |
| `MCP_NOTES_DIR` | `notes/` | Another folder of Markdown notes |

Free-tier limits depend on your project. See yours at [aistudio.google.com/rate-limit](https://aistudio.google.com/rate-limit).

## 3. Run

```powershell
.\.venv\Scripts\python.exe agent.py
```

Add `--verbose` to see the server's log and technical error details.

## Claude Desktop

### Automatic

```powershell
.\.venv\Scripts\python.exe scripts\setup_claude_desktop.py
.\.venv\Scripts\python.exe scripts\setup_claude_desktop.py --apply
```

The first command only shows what would change. The second saves a backup next to the config file, then adds one entry named `nexiq`. Other servers and settings stay as they are. `--remove` takes the entry out again.

### Manual

1. In Claude Desktop, open **Settings > Developer > Edit Config**.
2. Save a copy of the file first.
3. Add the `nexiq` entry inside `mcpServers`. Use your own full paths, with double backslashes:

```json
{
  "mcpServers": {
    "nexiq": {
      "command": "D:\\path\\to\\NEXIQ\\.venv\\Scripts\\python.exe",
      "args": ["D:\\path\\to\\NEXIQ\\server.py"]
    }
  }
}
```

### Where the config file is

| Install | Location |
|---|---|
| Official documentation | `%APPDATA%\Claude\claude_desktop_config.json` |
| Microsoft Store build tested here (20.3155.2.0) | `%LOCALAPPDATA%\Claude-Data\claude_<id>\claude_desktop_config.json` |

A file named `.user-data-left.*` marks a folder that the app no longer uses. The script handles both cases.

### Restart and check

1. Quit Claude Desktop completely: right-click its icon in the system tray and choose **Quit**. Closing the window is not enough.
2. Open it again and start a new chat.
3. Click **+** below the message box and open **Connectors**. `nexiq` should be listed. The menu names can differ between versions.
4. Ask these two questions and allow the tool when asked:
   - *Use nexiq to search my notes for the RAG chunk size.* Expected: 400 tokens, overlap 60.
   - *Use nexiq to read the README of rasbt/LLMs-from-scratch and say what it is about.* Expected: the code for the book "Build a Large Language Model (From Scratch)".

### Problems

| Symptom | What to do |
|---|---|
| `nexiq` is not listed | Quit from the tray, not with the X. Run the script again: it should say "Nothing to change" |
| The server fails to start | Run the `command` and `args` from the config in PowerShell. It should wait silently. Ctrl+C stops it |
| You need the log | Look for `mcp.log` and `mcp-server-nexiq.log` in `%LOCALAPPDATA%\Claude\logs` or `%APPDATA%\Claude\logs`. The official pages differ on the folder |
| You moved the project folder | Run `--remove`, then `--apply` |
| You want the old config back | Quit Claude Desktop, then replace the file with the `.backup-...` file next to it |

## Other problems

| Message | What to do |
|---|---|
| `GEMINI_API_KEY is not set` | Create `.env` as in step 2 |
| `Gemini rejected the API key` | Check for missing characters. A new key can need a minute. Google rejects old keys without restrictions, so create a new one |
| `Gemini did not answer within 180 seconds` | The free tier can be slow at busy times, or your rate limit is used up. Check [your limits](https://aistudio.google.com/rate-limit) and try again |
| `rate limit or quota is used up` | Wait a minute, or until the daily limit resets at midnight Pacific time |
| `GitHub's rate limit ... is used up` | Wait for the time shown. The limit is 60 requests per hour for your internet address |
