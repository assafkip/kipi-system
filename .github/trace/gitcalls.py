import json,sys,os,collections
root=os.getcwd(); argv={}; seen=collections.Counter()
for l in open(sys.argv[1],errors="replace"):
    try: e=json.loads(l)
    except ValueError: continue
    if e.get("event")=="start": argv[e["sid"]]=e["argv"]
    if e.get("event")=="def_repo" and e.get("worktree","").startswith(root): seen[" ".join(argv.get(e["sid"],["?"]))[:200]]+=1
for k,v in seen.most_common(): print("GITCALL",v,k)
print("GITCALL total commands",len(argv))
