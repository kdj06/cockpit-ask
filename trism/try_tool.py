"""Try the TRiSM tool on your laptop before putting it into TRiSM.

Needs the security guard (query API) running, and its key in this terminal:
    $env:QUERY_API_KEY = "<the key the guard was started with>"
Run from the project folder:
    python trism\try_tool.py
"""
import importlib.util
import json
import os
from pathlib import Path

# Load the tool's code the same way TRiSM does: from the file, as a class called Tools.
spec = importlib.util.spec_from_file_location("tool", Path(__file__).with_name("cockpit_data_tool.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

tool = module.Tools()
# In TRiSM an admin fills these in as credentials; here they point at the guard on this laptop.
tool.valves.QUERY_API_URL = os.environ.get("QUERY_API_URL", "http://localhost:8800")
tool.valves.QUERY_API_KEY = os.environ.get("QUERY_API_KEY", "")

print("1. get_today")
print("  ", tool.get_today())

print("\n2. describe_data (what the AI reads before writing SQL, first lines)")
text = tool.describe_data()
print("\n".join("   " + line for line in text.splitlines()[:12]))
print(f"   ... {len(text):,} characters in total")

print("\n3. run_query: own-damage claims, Oct vs Nov 2026")
result = json.loads(tool.run_query(
    sql="SELECT to_char(date_trunc('month', reported_date), 'YYYY-MM') AS month, count(*) AS claims "
        "FROM claims WHERE claim_type = 'own_damage' "
        "AND reported_date >= '2026-10-01' AND reported_date < '2026-12-01' GROUP BY 1 ORDER BY 1",
    purpose="own-damage claims Oct vs Nov",
))
print("   columns:", result.get("columns"), " rows:", result.get("rows"), " error:", result.get("error"))

print("\n4. run_query with a SQL mistake (the AI reads this and fixes its SQL)")
print("  ", tool.run_query(sql="SELECT no_such_column FROM claims"))

print("\n5. run_query trying to delete (refused by the guard)")
print("  ", tool.run_query(sql="DELETE FROM claims"))
