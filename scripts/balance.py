"""DeepSeek balance check (AI-Hub, T-0018).

Reads DEEPSEEK_API_KEY from the hub .env in process memory (the key is never
printed or stored) and queries the account balance endpoint.
Output is plain ASCII on purpose (cmd console encoding).
"""
import json
import pathlib
import sys
import urllib.request

env = pathlib.Path(__file__).resolve().parent.parent / ".env"
key = ""
for line in env.read_text(encoding="utf-8").splitlines():
    if line.strip().startswith("DEEPSEEK_API_KEY="):
        key = line.split("=", 1)[1].strip().strip('"').strip("'")
if not key:
    print("DEEPSEEK_API_KEY is empty in .env")
    sys.exit(1)

req = urllib.request.Request(
    "https://api.deepseek.com/user/balance",
    headers={"Authorization": "Bearer " + key},
)
try:
    d = json.load(urllib.request.urlopen(req, timeout=30))
except Exception as e:  # noqa: BLE001 - report and exit, nothing else to do
    print("Request failed:", e)
    sys.exit(2)

infos = d.get("balance_infos", [])
if not infos:
    print("No balance info returned:", json.dumps(d)[:200])
    sys.exit(3)
for i in infos:
    print(f"{i.get('currency', '?')}: total={i.get('total_balance', '?')}"
          f"  gifted={i.get('granted_balance', '0')}  topped_up={i.get('topped_up_balance', '?')}")
is_avail = d.get("is_available")
print("available:", is_avail)
