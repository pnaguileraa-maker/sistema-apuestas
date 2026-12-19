import re, requests, io, json
from datetime import datetime
import pdfplumber
H={"User-Agent":"Mozilla/5.0"}
r=requests.get("https://official.nba.com/nba-injury-report-2026-27-season/",headers=H,timeout=20)
links=set(re.findall(r'https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_(\d{4}-\d{2}-\d{2})_(\d{2})_(\d{2})(AM|PM)\.pdf', r.text))
def key(t): d,h,m,ap=t; return datetime.strptime(f"{d} {h}:{m} {ap}","%Y-%m-%d %I:%M %p")
orden=sorted(links,key=key)
print("ultimos:",[f"{d} {h}:{m}{ap}" for d,h,m,ap in orden[-6:]])
print("de hoy:",[f"{h}:{m}{ap}" for d,h,m,ap in orden if d=="2026-12-18"][:60])
d,h,m,ap=orden[-1]; url=f"https://ak-static.cms.nba.com/referee/injury/Injury-Report_{d}_{h}_{m}{ap}.pdf"
pdf=pdfplumber.open(io.BytesIO(requests.get(url,headers=H,timeout=30).content))
t="\n".join(p.extract_text() or "" for p in pdf.pages)
print(url); print(t[:3500]); print("NOT YET SUBMITTED:",t.count("NOT YET SUBMITTED"))
tab=pdf.pages[0].extract_table(); print("TABLA:",tab[:8] if tab else None)
