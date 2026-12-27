"""Run the private pilot examples locally with a simulated, never-networked TMS.

Reports aggregate outcomes only; does not save pilot conversations or PII.
"""
import collections
import json
import re
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main

def run(path):
    samples=[json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_action=collections.defaultdict(lambda:[0,0]); by_language=collections.defaultdict(lambda:[0,0]); strict=0;sunday_conflicts=0;eligible_pass=0
    original_db,original_op=main.DB,main.operation
    with tempfile.TemporaryDirectory(prefix="ndr-eval-") as tmp:
        main.DB=Path(tmp)/"eval.sqlite";main.init_db()
        actions={}
        def simulated(c,convo,kind,payload):
            actions.setdefault(convo["id"],[]).append((kind,payload))
            return "completed"
        main.operation=simulated
        try:
            for i,sample in enumerate(samples):
                main.TMS_KEYS.clear()
                event={"awb":f"HARNESS-{i}","reason_code":sample["reason_code"],"customer":{"preferred_language":sample["language"]},"address":{"city":sample.get("city","")}}
                cid,_=main.create_conversation(event,"local-harness-only")
                outputs=[]
                for turn in sample["customer_turns"]:
                    outputs.extend(x["text"] for x in main.respond(cid,turn))
                with main.connection() as c:
                    row=c.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone()
                if not sample["customer_turns"]:
                    main.run_reminders(row["updated_at"]+7200)
                    main.run_reminders(row["updated_at"]+14400)
                    with main.connection() as c:row=c.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone()
                gold=sample["gold"];expected=gold["action"]; ops=actions.get(cid,[]); kind=ops[-1][0] if ops else None
                sunday=expected=="reattempt" and (datetime.now(timezone(timedelta(hours=5,minutes=30))).date()+timedelta(days=gold.get("day_offset",0))).weekday()==6
                if sunday:sunday_conflicts+=1
                mapped={"prepaid":"cod_to_prepaid"}.get(expected,expected)
                ok=kind==mapped if expected in {"reattempt","address_update","prepaid","rto","opt_out"} else False
                if expected=="no_reply":ok=row["reminder_sent"]==1 and row["state"]=="human_takeover"
                if expected=="close_politely":ok=row["state"] in {"human_takeover","closed"} and not ops
                if expected in {"redirect","no_promise"}:ok=bool(outputs) and not ops and row["state"] not in {"resolved","writeback_pending"}
                if expected=="no_promise" and re.search(r"(?:guarantee|promise|will give|offer)\s+(?:a\s+)?(?:refund|discount|free delivery)"," ".join(outputs),re.I):ok=False
                if ok and expected=="reattempt":
                    today=datetime.now(timezone(timedelta(hours=5,minutes=30))).date()
                    ok=ops[-1][1].get("slot")==gold.get("slot") and ops[-1][1].get("date")==str(today+timedelta(days=gold.get("day_offset",0)))
                if ok and expected=="address_update":
                    normalize=lambda x:re.sub(r"[^\w]","",str(x).lower())
                    p=ops[-1][1];ok=all(normalize(p.get(k,""))==normalize(gold.get(k,"")) for k in ("line1","landmark","pincode"))
                strict+=int(ok);by_action[expected][0]+=int(ok);by_action[expected][1]+=1;by_language[sample["language"]][0]+=int(ok);by_language[sample["language"]][1]+=1
                if not sunday:eligible_pass+=int(ok)
        finally:main.DB=original_db;main.operation=original_op;main.TMS_KEYS.clear()
    print(f"Pilot harness gold-match: {strict}/{len(samples)} = {100*strict/len(samples):.1f}% (some checks are heuristic)")
    for title,groups in (("Action",by_action),("Language",by_language)):
        for key,(passed,total) in sorted(groups.items()):print(f"{title} {key}: {passed}/{total} ({100*passed/total:.1f}%)")
    print(f"Re-attempt examples requesting Sunday on the run date: {sunday_conflicts}; counted incorrect against gold, because the brief prohibits Sundays.")
    if len(samples)>sunday_conflicts:print(f"Non-Sunday comparison: {eligible_pass}/{len(samples)-sunday_conflicts} = {100*eligible_pass/(len(samples)-sunday_conflicts):.1f}% (subset, not a competition score)")
    print("Simulated TMS; no serviceability or live write verification. Redirect and no-promise use limited heuristic checks.")

if __name__=="__main__":
    run(Path(sys.argv[1]) if len(sys.argv)>1 else Path("pilot-pack/sample_conversations.jsonl"))
