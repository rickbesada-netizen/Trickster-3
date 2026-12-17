import time
from trickster import cloud_sync as c, profiles
rows=[{"profile_id":f"profile_{i:04}","config":{"group":"General"},"proxy":{"server":f"http://p{i}.test:8080","username":"u","password":"p"} if i%2 else None} for i in range(1090)]
cs=c.CloudSync(); cs._get=lambda k:"org"
cs._call=lambda path: rows[int(path.split("offset=")[1]):][:500]
t=time.perf_counter(); first=[]
def prog(stage,d,n):
    if stage=="passwords" and not first: first.append(round(time.perf_counter()-t,1))
print("SPEED", cs.sync_profiles(prog), "list ready after", first, "all done", round(time.perf_counter()-t,1))
t=time.perf_counter(); print("SPEED again", cs.sync_profiles(prog), round(time.perf_counter()-t,1))
from trickster.credentials import get_proxy_password
ps=profiles.list_profiles(); print("SPEED passwords stored", sum(get_proxy_password(p["id"])=="p" for p in ps), "waiting", sum("proxy_auth_status" in p for p in ps))
