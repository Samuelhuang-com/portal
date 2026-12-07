# 唯讀：列出 全棟週期保養日誌(同仁執行) Sheet 21 指定記錄的欄位中文 key 與值
# 只做 GET，不寫入。API Key 從 portal\backend\.env 讀取，不會印出。
# 用法（在 PowerShell）：
#   python ragic_pm_fieldcheck.py 23
import json, os, re, sys, urllib.request, urllib.parse

ENV = os.environ.get("RAGIC_ENV", r"C:\OneDrive\_Ragic\portal\backend\.env")
BASE = "https://ap12.ragic.com/soutlet001/periodic-maintenance/21"

def read_key():
    for line in open(ENV, encoding="utf-8"):
        m = re.match(r"\s*RAGIC_API_KEY\s*=\s*(.+)", line)
        if m:
            return m.group(1).strip().strip('"').strip("'")
    raise SystemExit("找不到 RAGIC_API_KEY")

key = read_key()
rec_id = sys.argv[1] if len(sys.argv) > 1 else "23"
q = urllib.parse.urlencode({"api": "", "v": "3"})
req = urllib.request.Request(f"{BASE}/{rec_id}?{q}", headers={"Authorization": "Basic " + key})
with urllib.request.urlopen(req, timeout=30) as r:
    rec = json.loads(r.read().decode("utf-8"))
data = rec.get(str(rec_id), rec) if isinstance(rec, dict) else rec
print(f"== 記錄 {rec_id} 欄位 ==")
for k, v in data.items():
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)[:300]
    print(f"{k} : {v}")
