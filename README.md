# dream-blob-ai
Pocket terminal AI agent written in 100% pure Python (zero dependencies). Searches &amp; verifies web info, writes code, and executes commands strictly with your permission.

It is better for questions

# (◕‿◕) DREAM BLOB AI v2

```text
   .---.
  /     \      DREAM BLOB AI v2 (Pure Python, 0 dependencies)
 | (◕‿◕) |     "Bloop! I learn, code, and surf the web — only with your permission!"
  \_____/


✨ Key Features

• Zero External Dependencies: Runs out of the box on any machine with Python 3. No pip install, API keys, or heavy frameworks required.
• Human-in-the-Loop Security (confirm_actions): Every action (web access, file read/write, terminal commands) is explained in plain language and requires your explicit [y/N] confirmation.
• Web Content Verification (WebVerifier):
	• Blocks redirects to localhost and private/local IP ranges.
	• Filters out prompt injections, spam, and embedded shell commands.
	• Scores source reliability from 0 to 100 based on HTTPS, trusted domains, query relevance, and cross-source agreement.
• File Sandboxing (dream_workspace): By default, file creation and reading are restricted to an isolated workspace directory.
• Safe Text Memory: Learned knowledge is stored as plain text in dream_blob_memory.json and is never executed as code.
