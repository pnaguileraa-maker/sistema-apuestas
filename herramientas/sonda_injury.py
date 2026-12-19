import re, requests, io, json
H={"User-Agent":"Mozilla/5.0"}
out={}
for url in ["https://official.nba.com/nba-injury-report-2026-27-season/","https://official.nba.com/nba-injury-report-2025-26-season/"]:
    try:
        r=requests.get(url,headers=H,timeout=20); out[url]=r.status_code
        links=sorted(set(re.findall(r'https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_[^"\']+\.pdf', r.text)))
        out[url+" n"]=len(links); out[url+" last"]=links[-12:]
    except Exception as e: out[url]=str(e)
print(json.dumps(out,indent=1))
from pypdf import PdfReader
for u in [l for k,v in out.items() if k.endswith(" last") for l in v if "2026-12-19" in l][-2:]:
    r=requests.get(u,headers=H,timeout=30); print(u,r.status_code)
    t="\n".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
    print(t[:2500]); print("NOT YET SUBMITTED:",t.count("NOT YET SUBMITTED"))
