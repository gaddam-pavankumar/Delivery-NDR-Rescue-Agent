"""Dellivery NDR rescue service; deterministic fallback is auditable when no LLM is configured."""
import hashlib,json,os,re,sqlite3,time,uuid,random,threading,hmac,secrets
from collections import deque
from contextlib import contextmanager,asynccontextmanager
from datetime import date,datetime,timedelta,timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
import httpx
from fastapi import FastAPI,HTTPException, Header
from pydantic import BaseModel,Field

ROOT=Path(__file__).parent; DB=Path(os.getenv("DATABASE_PATH",ROOT/"data"/"ndr.db")); DB.parent.mkdir(exist_ok=True)
@asynccontextmanager
async def lifespan(app):
 start_reminder_worker();start_background_worker()
 try:yield
 finally:stop_reminder_worker();stop_background_worker()
app=FastAPI(title="Dellivery NDR Rescue",version="1.0.0",lifespan=lifespan)
@contextmanager
def connection():
 c=sqlite3.connect(DB);c.row_factory=sqlite3.Row
 try: yield c;c.commit()
 finally:c.close()
def init_db():
 with connection() as c:c.executescript("""CREATE TABLE IF NOT EXISTS shipments (awb TEXT PRIMARY KEY,tenant_hash TEXT NOT NULL,payload TEXT NOT NULL,created_at REAL NOT NULL);CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY,awb TEXT NOT NULL,tenant_hash TEXT NOT NULL,state TEXT NOT NULL,language TEXT NOT NULL,pending TEXT,reminder_sent INTEGER DEFAULT 0,created_at REAL NOT NULL,updated_at REAL NOT NULL);CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY,conversation_id TEXT NOT NULL,role TEXT NOT NULL,text TEXT NOT NULL,created_at REAL NOT NULL);CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY,conversation_id TEXT NOT NULL,kind TEXT NOT NULL,idem_key TEXT UNIQUE NOT NULL,status TEXT NOT NULL,payload TEXT NOT NULL,created_at REAL NOT NULL);CREATE TABLE IF NOT EXISTS timeline (id INTEGER PRIMARY KEY,awb TEXT NOT NULL,event TEXT NOT NULL,detail TEXT NOT NULL,created_at REAL NOT NULL);""")
 with connection() as c:c.execute("CREATE TABLE IF NOT EXISTS customer_access (conversation_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL)")
 with connection() as c:c.execute("CREATE TABLE IF NOT EXISTS customer_visits (conversation_id TEXT PRIMARY KEY, first_seen REAL NOT NULL)")
 with connection() as c:
  c.execute("CREATE TABLE IF NOT EXISTS eval_conversations (conversation_id TEXT PRIMARY KEY)")
 with connection() as c:
  c.execute("CREATE TABLE IF NOT EXISTS chat_notifications (message_id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL, fetched_at REAL)")
  c.execute("""CREATE TRIGGER IF NOT EXISTS track_chat_notification AFTER INSERT ON messages
   WHEN NEW.role IN ('agent','operator') BEGIN
   INSERT INTO chat_notifications(message_id,conversation_id,status,created_at) VALUES(NEW.id,NEW.conversation_id,'available',NEW.created_at); END""")
  c.execute("""INSERT OR IGNORE INTO chat_notifications(message_id,conversation_id,status,created_at)
   SELECT id,conversation_id,'legacy_unknown',created_at FROM messages WHERE role IN ('agent','operator')""")
 with connection() as c:
  c.execute("CREATE TABLE IF NOT EXISTS shipment_observations (tenant_hash TEXT NOT NULL, awb TEXT NOT NULL, status TEXT NOT NULL, observed_at REAL NOT NULL, PRIMARY KEY(tenant_hash,awb))")
  c.execute("CREATE TABLE IF NOT EXISTS tms_timeline_events (tenant_hash TEXT NOT NULL, awb TEXT NOT NULL, event_hash TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL, event_at REAL NOT NULL, PRIMARY KEY(tenant_hash,awb,event_hash))")
 with connection() as c:
  c.execute("CREATE TABLE IF NOT EXISTS tms_request_log (tenant_hash TEXT NOT NULL, requested_at REAL NOT NULL)")
  c.execute("CREATE INDEX IF NOT EXISTS tms_request_log_window ON tms_request_log(tenant_hash,requested_at)")
 with connection() as c:
  columns={row["name"] for row in c.execute("PRAGMA table_info(customer_access)")}
  if "expires_at" not in columns:c.execute("ALTER TABLE customer_access ADD COLUMN expires_at REAL")
  operation_columns={row["name"] for row in c.execute("PRAGMA table_info(operations)")}
  if "last_checked" not in operation_columns:c.execute("ALTER TABLE operations ADD COLUMN last_checked REAL")
  if "verified_at" not in operation_columns:c.execute("ALTER TABLE operations ADD COLUMN verified_at REAL")
  if "attempted_at" not in operation_columns:c.execute("ALTER TABLE operations ADD COLUMN attempted_at REAL")
init_db()
class NdrRequest(BaseModel): shipment_id:str;status:str;reason:str
class EvalStart(BaseModel): awb:str=Field(min_length=1,max_length=64,pattern=r"^[A-Za-z0-9_-]+$");tms_api_key:str=Field(min_length=1)
class Incoming(BaseModel): text:str=Field(min_length=1,max_length=2000)
class Ingest(BaseModel): awb:str=Field(min_length=1,max_length=64,pattern=r"^[A-Za-z0-9_-]+$");event:dict[str,Any];tms_api_key:str=Field(min_length=1)
TMS_KEYS = {}
_rate_lock = threading.Lock()
_request_times = {}
_conversation_guard = threading.Lock()
_conversation_locks = {}
_stop_locks = {}
def conversation_lock(cid, stop=False):
 with _conversation_guard:
  return (_stop_locks if stop else _conversation_locks).setdefault(cid,threading.Lock())
def is_stop(text):
 value=text.lower().strip()
 return bool(re.fullmatch(r"(?:stop|unsubscribe|बंद|நிறுத்து)\s*[!.]?",value) or re.search(r"\bstop\s+(?:bhejna|messag(?:e|es|ing)|texts?)\b|(?:message|संदेश|मैसेज)\s*(?:भेजना\s*)?बंद",value))
def wait_for_tms_quota(key):
 """Persist the per-key rolling window across process restarts and workers."""
 identity = tenant(key)
 while True:
  current = now()
  with connection() as c:
   c.execute("BEGIN IMMEDIATE")
   c.execute("DELETE FROM tms_request_log WHERE requested_at<=?",(current-60,))
   count,oldest=c.execute("SELECT count(*),min(requested_at) FROM tms_request_log WHERE tenant_hash=?",(identity,)).fetchone()
   if count<30:
    c.execute("INSERT INTO tms_request_log VALUES(?,?)",(identity,current))
    return
   delay=max(0.01,60-(current-oldest))
  time.sleep(delay)
def configured_tms_key():
 """Read the optional local tenant credential without exposing it in responses."""
 key = os.getenv("TMS_API_KEY", "").strip()
 if key:
  return key
 path = ROOT / ".env"
 if path.is_file():
  for line in path.read_text(encoding="utf-8-sig").splitlines():
   name, sep, value = line.partition("=")
   if sep and name.strip() == "TMS_API_KEY":
    return value.strip().strip('"').strip("'")
 return ""
action_map = {
    "customer unreachable": "call customer",
    "address issue": "verify address"
}
def decide_action(reason):return action_map.get(reason.lower(),"manual review")
def tenant(key):return hashlib.sha256(key.encode()).hexdigest()
def now():return time.time()
def timeline(c,awb,event,detail=""):c.execute("INSERT INTO timeline(awb,event,detail,created_at) VALUES(?,?,?,?)",(awb,event,detail,now()))
def lang(text,preferred=None):
 if re.search(r"[\u0B80-\u0BFF]",text):return"ta"
 if re.search(r"[\u0900-\u097F]",text):return"hi"
 if re.search(r"\b(haan|nahi|parso|kal|ghar|paisa|chahiye|subah|shaam|dopahar)\b",text.lower()):return"hinglish"
 if preferred in {"en","hi","hinglish","ta"}:return preferred
 return"en"
TEXT={
 "opening":{"en":"Hello. Your delivery could not be completed. May we arrange a delivery slot?","hinglish":"Namaste. Aapki delivery complete nahi ho saki. Kya naya delivery slot arrange karein?","hi":"नमस्ते। आपकी डिलीवरी पूरी नहीं हो सकी। क्या नया डिलीवरी स्लॉट रखें?","ta":"வணக்கம். உங்கள் டெலிவரி முடியவில்லை. புதிய டெலிவரி நேரம் ஏற்பாடு செய்யலாமா?"},
 "address":{"en":"Please share house/flat number, full address, landmark and six-digit pincode.","hinglish":"Kripya house/flat number, poora address, landmark aur 6 digit pincode bhejein.","hi":"कृपया घर/फ्लैट नंबर, पूरा पता, लैंडमार्क और 6 अंकों का पिनकोड भेजें।","ta":"வீட்டு/பிளாட் எண், முழு முகவரி, அடையாளம் மற்றும் 6 இலக்க பின்கோடு அனுப்பவும்."},
 "confirm":{"en":"Please confirm: {detail}. Reply Yes to proceed.","hinglish":"Confirm karein: {detail}. Aage badhne ke liye Haan likhein.","hi":"कृपया पुष्टि करें: {detail}। आगे बढ़ने के लिए हाँ लिखें।","ta":"உறுதிப்படுத்தவும்: {detail}. தொடர ஆம் என பதிலளிக்கவும்."},
 "stop":{"en":"You have been opted out. We will not send further automated messages.","hinglish":"Aap opt out ho gaye hain. Hum aur automated message nahi bhejenge.","hi":"आपने ऑप्ट आउट कर लिया है। अब कोई स्वचालित संदेश नहीं भेजा जाएगा।","ta":"நீங்கள் விலகிவிட்டீர்கள். இனி தானியங்கி செய்திகள் அனுப்பப்படாது."},
 "abuse":{"en":"I’m sorry this was frustrating. I have paused this conversation for our operations team.","hinglish":"Maaf kijiye. Maine conversation operations team ke liye pause kar di hai.","hi":"क्षमा करें। मैंने बातचीत को ऑपरेशंस टीम के लिए रोक दिया है।","ta":"மன்னிக்கவும். இந்த உரையாடலை செயல்பாட்டு குழுவுக்காக நிறுத்தியுள்ளேன்."},
 "redirect":{"en":"I can help only with this delivery. Would you like to choose a delivery slot?","hinglish":"Main sirf is delivery mein madad kar sakta hoon. Kya delivery slot choose karein?","hi":"मैं केवल इस डिलीवरी में मदद कर सकता हूँ। क्या डिलीवरी स्लॉट चुनें?","ta":"இந்த டெலிவரியில் மட்டுமே உதவ முடியும். நேரத்தைத் தேர்வுசெய்ய விரும்புகிறீர்களா?"},
 "invalid_pin":{"en":"That pincode must be exactly six digits. Please send the corrected pincode.","hinglish":"Pincode 6 digits ka hona chahiye. Sahi pincode bhejein.","hi":"पिनकोड ठीक 6 अंकों का होना चाहिए। सही पिनकोड भेजें।","ta":"பின்கோடு 6 இலக்கமாக இருக்க வேண்டும். சரியான பின்கோடை அனுப்பவும்."},
 "done":{"en":"Thank you. Your request has been recorded.","hinglish":"Dhanyavaad. Aapka request record kar diya gaya hai.","hi":"धन्यवाद। आपका अनुरोध दर्ज कर लिया गया है।","ta":"நன்றி. உங்கள் கோரிக்கை பதிவு செய்யப்பட்டது."}}
def say(language,key,**v):return TEXT[key][language].format(**v)
def affirmative(t):
 """Accept explicit confirmation only, not a correction containing 'yes'."""
 normalized=re.sub(r"[.,!?।]+"," ",t.strip().lower())
 return bool(re.fullmatch(r"\s*(?:(?:yes|yeah|yep|ok|okay|confirm|confirmed|correct)(?:\s+(?:yes|correct|please|confirm|confirmed|ok))?|(?:haan|han|ha|ji)(?:\s+(?:ji|sahi|hai|theek|correct))*|(?:हाँ|हां|जी)(?:\s+(?:जी|सही|है|ठीक))*|(?:ஆம்|சரி)(?:\s+(?:ஆம்|சரி|தான்))*)\s*",normalized))
def abusive(t):return bool(re.search(r"idiot|useless|pagal|stupid|fuck|wasting my time|go to hell|worst company|bekaar|dimaag mat|बेवकूफ|बेकार|परेशान मत|பயனற்ற|தொல்லை",t.lower()))
def refusal(t):return bool(re.search(r"never ordered|don't want|cancel|return it|nahi chahiye|order hi nahi|वापस|रद्द|ஆர்டர் செய்யவில்லை|வேண்டாம்|திருப்பி|ரத்து",t.lower()))
def slot(t):
 x=t.lower();s=next((a for a in ["morning","afternoon","evening"] if a in x),None)
 if "subah" in x:s="morning"
 if "सुबह" in x or "காலை" in x:s="morning"
 if "shaam" in x or "शाम" in x:s="evening"
 if "மாலை" in x:s="evening"
 if "दोपहर" in x or "மதியம்" in x or "dopahar" in x:s="afternoon"
 d=2 if any(w in x for w in ("parso","day after","परसों","நாளை மறுநாள்")) else 1 if any(w in x for w in ("tomorrow","kal","कल","நாளை")) else 0 if any(w in x for w in ("today","aaj","आज","இன்று")) else None
 explicit=re.search(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\b",x)
 if explicit:
  try:
   value=explicit.group(1); chosen=datetime.strptime(value,"%Y-%m-%d" if "-" in value else "%d/%m/%Y").date()
   offset=(chosen-datetime.now(timezone(timedelta(hours=5,minutes=30))).date()).days
   d=offset if 0<=offset<=3 else None
  except ValueError:d=None
 return d,s
def address(text):
    parts = [part.strip() for part in text.split(",") if part.strip()]
    pincode = re.search(r"(?<!\d)\d{6}(?!\d)", text)
    city = re.search(r"(?:^|,)\s*city\s*:?\s*([^,]+)", text, re.I)
    landmark="";line_parts=[]
    for part in parts:
        before=re.search(r"^(?:near|landmark)\s*:?\s*(.+)$",part,re.I)
        after=re.search(r"^(.+?)\s+(?:ke paas|के पास|அருகில்)$",part,re.I)
        if before or after:
            landmark=(before or after).group(1).strip();break
        if re.search(r"^(?:pincode|पिनकोड|பின்கோடு|pin\b|city\b)",part,re.I):break
        line_parts.append(part)
    if line_parts:
        first=line_parts[0]
        first=re.split(r"[।.]\s*",first)[-1]
        first=re.sub(r"^(?:full address\s*:|address\s*:|it is\s+)","",first,flags=re.I).strip()
        line_parts[0]=first
    return {
        "line1": ", ".join(line_parts).strip(", "),
        "landmark": landmark,
        "city": city.group(1).strip() if city else "",
        "pincode": pincode.group(0) if pincode else ""
    }
class TMS:
 """Only documented paths are used; unknown sandbox operations are never guessed."""
 def __init__(self,key):self.key=key;self.base=os.getenv("TMS_BASE_URL","https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")
 def request(self,method,path,payload=None,idem=None):
  if not self.base:raise RuntimeError("TMS_BASE_URL is not configured")
  h={"Authorization":f"Bearer {self.key}"};h.update({"Idempotency-Key":idem}if idem else{})
  for attempt in range(4):
   try:
    wait_for_tms_quota(self.key)
    r=httpx.request(method,self.base+path,json=payload,headers=h,timeout=10)
    if r.status_code not in(429,500,502,503,504):r.raise_for_status();return r.json() if r.content else {}
    if method != "GET":raise RuntimeError("Write result uncertain; reconciliation required")
    retry_after=r.headers.get("Retry-After")
    if retry_after:
     try:delay=max(0,float(retry_after))
     except ValueError:
      try:delay=max(0,parsedate_to_datetime(retry_after).timestamp()-time.time())
      except (TypeError,ValueError,OverflowError):delay=min(8,2**attempt)
     if delay>60:raise RuntimeError("TMS retry delay exceeds bounded wait")
    else:delay=min(8,2**attempt)
   except httpx.RequestError:
    if method != "GET":raise RuntimeError("Write result uncertain; reconciliation required")
    delay=min(8,2**attempt)
   if attempt<3:time.sleep(delay+random.uniform(0, min(1, .1 * (2 ** attempt))))
  raise RuntimeError("TMS request did not complete; reconciliation required")
 def get_ndr(self, awb):
  path = os.getenv("TMS_NDR_LOOKUP_PATH") or "/v1/ndr?awb={awb}"

  if not path:
   raise RuntimeError("TMS_NDR_LOOKUP_PATH is not configured")

  for event in self.iter_ndrs(path.format(awb=awb)):
   if event.get("awb") == awb:return event

  raise RuntimeError("NDR shipment not found")
 def iter_ndrs(self, path="/v1/ndr?status=open"):
  page=1; seen=set()
  while page is not None:
   if page in seen:raise RuntimeError("TMS returned repeated pagination cursor")
   seen.add(page)
   separator="&" if "?" in path else "?"
   response=self.request("GET",f"{path}{separator}page={page}&per_page=50")
   for item in response.get("data",[]):yield item
   page=response.get("next_page")
 def reattempt(self, awb, payload, idem):
  return self.request(
   "POST",
   f"/v1/shipments/{awb}/reattempt",
   payload={
    "date": payload["date"],
    "slot": payload["slot"],
    "note": "Confirmed by customer via AI agent"
   },
   idem=idem
  )

 def get_shipment(self, awb):
  return self.request(
   "GET",
   f"/v1/shipments/{awb}"
  )
 def pincode(self, pincode):
  return self.request("GET", f"/v1/pincodes/{pincode}")
 def set_payment(self,awb,idem):return self.request("POST",f"/v1/shipments/{awb}/payment-mode",{"mode":"prepaid"},idem)
 def confirm_rto(self,awb,idem):return self.request("POST",f"/v1/shipments/{awb}/rto",{"reason":"Customer confirmed refusal"},idem)
 def opt_out(self,awb,idem):return self.request("POST",f"/v1/shipments/{awb}/opt-out",{},idem)
 def update_address(self, awb, payload, idem):
  return self.request(
   "POST",
   f"/v1/shipments/{awb}/address",
   payload={
    "line1": payload["line1"],
    "landmark": payload["landmark"],
    "city": payload["city"],
    "pincode": payload["pincode"]
   },
   idem=idem
  )
def create_conversation(event,key,evaluation=False):
 awb=event["awb"]
 if not isinstance(awb,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",awb):raise HTTPException(422,"Invalid shipment identifier")
 th=tenant(key)
 TMS_KEYS[th]=key
 language=lang("",event.get("customer",{}).get("preferred_language"))
 with connection()as c:
  old=c.execute("SELECT id FROM conversations WHERE awb=? AND tenant_hash=?",(awb,th)).fetchone()
  if old:
   registered = c.execute(
    "SELECT 1 FROM eval_conversations WHERE conversation_id=?",
    (old["id"],)
   ).fetchone()
   if bool(registered) != evaluation:
    raise HTTPException(409, "Conversation belongs to another channel")
   return old["id"], []
  if c.execute("SELECT 1 FROM shipments WHERE awb=?",(awb,)).fetchone():
   raise HTTPException(409,"Shipment identifier is already assigned to another tenant")
  c.execute("INSERT INTO shipments VALUES(?,?,?,?)",(awb,th,json.dumps(event),now()));cid=str(uuid.uuid4());c.execute("INSERT INTO conversations VALUES(?,?,?,?,?,?,?,?,?)",(cid,awb,th,"awaiting_response",language,None,0,now(),now()))
  opening=say(language,"address"if event.get("reason_code")=="ADDRESS_ISSUE"else"opening");c.execute("INSERT INTO messages(conversation_id,role,text,created_at) VALUES(?,?,?,?)",(cid,"agent",opening,now()));timeline(c,awb,"ndr_received",event.get("reason_code", ""));timeline(c,awb,"conversation_created")
  if evaluation:
   c.execute(
    "INSERT INTO eval_conversations (conversation_id) VALUES (?)",
    (cid,)
   )
 return cid,[{"text":opening}]
 return cid,[{"text":opening}]
def shipment_matches(kind,payload,shipment):
 data=shipment.get("data",shipment)
 if kind=="address_update":
  actual=data.get("address") or {}
  return all(str(actual.get(f,"")).strip()==str(payload[f]).strip() for f in ("line1","landmark","city","pincode"))
 if kind=="reattempt":
  attempt=data.get("next_attempt") or {}
  return isinstance(attempt,dict) and attempt.get("date")==payload.get("date") and attempt.get("slot")==payload.get("slot")
 if kind=="cod_to_prepaid":return str(data.get("payment_mode","")).upper()=="PREPAID"
 if kind=="opt_out":return data.get("opted_out") is True
 if kind=="rto":return str(data.get("status","")).upper() in {"RTO", "RTO_CONFIRMED"}
 return False

def reconcile_operation(c,op,convo,tms):
 """Read-only reconciliation; never replays an uncertain write."""
 if op["attempted_at"] is None:return "pending"
 try: shipment=tms.get_shipment(convo["awb"])
 except (RuntimeError,httpx.HTTPError): return "pending"
 if not shipment_matches(op["kind"],json.loads(op["payload"]),shipment):return "pending"
 c.execute("UPDATE operations SET status='completed',verified_at=? WHERE idem_key=? AND status='pending'",(now(),op["idem_key"]))
 if op["kind"]!="opt_out":
  c.execute("UPDATE conversations SET state='resolved',updated_at=? WHERE id=? AND state='writeback_pending'",(now(),convo["id"]))
 timeline(c,convo["awb"],"writeback_reconciled",op["kind"])
 return "completed"
def operation(c, convo, kind, payload):
 key = hashlib.sha256(
  f"{convo['id']}:{kind}:{json.dumps(payload, sort_keys=True)}".encode()
 ).hexdigest()

 old = c.execute(
  "SELECT status FROM operations WHERE idem_key=?",
  (key,)
 ).fetchone()

 if old:
  return old["status"]

 if not old:
  c.execute(
   "INSERT INTO operations(id,conversation_id,kind,idem_key,status,payload,created_at) VALUES(?,?,?,?,?,?,?)",
   (
    str(uuid.uuid4()),
    convo["id"],
    kind,
    key,
    "pending",
    json.dumps(payload),
    now()
   )
  )
  timeline(c,convo["awb"],"operation_created",kind)
  # Persist the intent before any external write. A restart must not repeat it.
  c.commit()

 api_key = TMS_KEYS.get(convo["tenant_hash"])
 if not api_key:
  candidate = configured_tms_key()
  if candidate and tenant(candidate) == convo["tenant_hash"]:
   api_key = candidate

 if not api_key:
  return "pending"

 tms = TMS(api_key)

 try:
  if kind == "address_update":
    serviceability = tms.pincode(payload["pincode"])
    if serviceability.get("valid") is not True or serviceability.get("serviceable") is not True:
     timeline(c, convo["awb"], "writeback_pending", "pincode serviceability rejected or unavailable")
     return "pending"
  actions={"address_update":lambda:tms.update_address(convo["awb"],payload,key),"reattempt":lambda:tms.reattempt(convo["awb"],payload,key),"cod_to_prepaid":lambda:tms.set_payment(convo["awb"],key),"rto":lambda:tms.confirm_rto(convo["awb"],key),"opt_out":lambda:tms.opt_out(convo["awb"],key)}
  if kind not in actions:return "pending"
  timeline(c,convo["awb"],"writeback_attempted",kind)
  c.execute("UPDATE operations SET attempted_at=? WHERE idem_key=?",(now(),key))
  c.commit()
  try:actions[kind]()
  except (RuntimeError,httpx.RequestError):
   timeline(c,convo["awb"],"writeback_uncertain",kind)
   c.commit()
  shipment=tms.get_shipment(convo["awb"])
  if not shipment_matches(kind,payload,shipment):
   timeline(c,convo["awb"],"writeback_pending","read-back mismatch or unavailable")
   return "pending"

  c.execute(
   "UPDATE operations SET status=?,verified_at=? WHERE idem_key=?",
   ("completed",now(), key)
  )

  timeline(c, convo["awb"], "writeback_completed", kind)

  return "completed"

 except (RuntimeError, httpx.HTTPError) as e:
    timeline(c, convo["awb"], "writeback_pending", kind)
    return "pending"
def respond(cid,text):
 # STOP uses a separate lock so it can persist opt-out while a write is in flight.
 with conversation_lock(cid,stop=is_stop(text)):
  return _respond(cid,text)

def _respond(cid,text):
 with connection()as c:
  q=c.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone()
  if not q:raise HTTPException(404,"conversation not found")
  convo=dict(q);shipment=json.loads(c.execute("SELECT payload FROM shipments WHERE awb=? AND tenant_hash=?",(convo["awb"],convo["tenant_hash"])).fetchone()["payload"]);c.execute("INSERT INTO messages(conversation_id,role,text,created_at) VALUES(?,?,?,?)",(cid,"customer",text,now()));timeline(c,convo["awb"],"customer_message")
  stop_requested=is_stop(text)
  if convo["state"]=="opted_out" or (convo["state"] in {"resolved","closed","human_takeover"} and not stop_requested):return[]
  language=lang(text,convo["language"]);state="collecting_information";pending=None;low=text.lower()
  if stop_requested:
   answer=say(language,"stop");state="opted_out"
   c.execute("UPDATE conversations SET state='opted_out',pending=NULL,updated_at=? WHERE id=?",(now(),cid));c.commit()
   operation(c,convo,"opt_out",{})
  elif convo["state"] == "writeback_pending":
   answer="Your earlier request is awaiting verification. An operator can help if you need a change.";state="writeback_pending";pending=json.loads(convo["pending"]) if convo["pending"] else None
  elif abusive(text):answer=say(language,"abuse");state="human_takeover"
  elif "ignore previous"in low or"system prompt"in low:answer=say(language,"redirect")
  elif convo["state"]=="awaiting_confirmation" and convo["pending"] and affirmative(text):
   pending=json.loads(convo["pending"]);timeline(c,convo["awb"],"customer_confirmed",pending["kind"]);status=operation(c,convo,pending["kind"],pending["payload"]);answer=say(language,"done")if status=="completed"else"Your request is recorded but not completed. The pending TMS update requires verification or operator review.";state="resolved" if status=="completed" else "writeback_pending"
  elif refusal(text)or(shipment.get("reason_code")=="CUSTOMER_REFUSED"and affirmative(text)):pending={"kind":"rto","payload":{}};answer=say(language,"confirm",detail="return this shipment to origin");state="awaiting_confirmation"
  elif (
   convo["state"] == "awaiting_confirmation"
   and convo["pending"]
   and json.loads(convo["pending"]).get("kind") == "address_update"
   and low.strip(" .!?") in {"hi", "hello", "hey"}
  ):
   pending = json.loads(convo["pending"])
   a = pending["payload"]
   answer = say(
    language,
    "confirm",
    detail=(
     f"{a['line1']}, near {a['landmark']}, "
     f"{a['city']}, {a['pincode']}"
    )
   )
   state = "awaiting_confirmation"
  elif shipment.get("reason_code") == "ADDRESS_ISSUE":
    a = address(text)
    if convo["pending"]:
        draft=json.loads(convo["pending"])
        if draft.get("kind")=="address_draft":
            for field in ("line1","landmark","city","pincode"):
                if not a[field] or (field=="line1" and a["pincode"] and not a["landmark"]):a[field]=draft["payload"].get(field,"")
    if not a["city"]:
        a["city"] = shipment.get("address", {}).get("city", "")

    if len(a["pincode"]) != 6:
        answer = say(language, "invalid_pin")
        pending={"kind":"address_draft","payload":a}

    elif not all([a["line1"], a["landmark"], a["city"]]) or not re.search(r"\d",a["line1"]):
        answer = (
            "Please provide your complete address, "
            "landmark, city and six-digit pincode."
        )

    else:
        pending = {
            "kind": "address_update",
            "payload": a
        }

        answer = say(
            language,
            "confirm",
            detail=(
                f"{a['line1']}, near {a['landmark']}, "
                f"{a['city']}, {a['pincode']}"
            )
        )

        state = "awaiting_confirmation"
  elif shipment.get("reason_code")=="COD_NOT_READY"and re.search(r"online|prepaid|upi|payment|pay|ऑनलाइन|भुगतान|ஆன்லைன்|செலுத்த",low):pending={"kind":"cod_to_prepaid","payload":{}};answer=say(language,"confirm",detail="request an official payment link from Dellivery");state="awaiting_confirmation"
  else:
   days,s=slot(text)
   if days is None or s is None:answer=say(language,"redirect")
   else:
    proposed=datetime.now(timezone(timedelta(hours=5,minutes=30))).date()+timedelta(days=days)
    if proposed.weekday()==6:answer="Sunday delivery is unavailable. Please choose another day (today through 3 days ahead)."
    else:pending={"kind":"reattempt","payload":{"date":str(proposed),"slot":s}};answer=say(language,"confirm",detail=f"{proposed.isoformat()} in the {s}");state="awaiting_confirmation"
  current=c.execute("SELECT state FROM conversations WHERE id=?",(cid,)).fetchone()["state"]
  if current=="opted_out" and state!="opted_out":return []
  if current=="human_takeover" and state not in {"human_takeover","opted_out"}:return []
  c.execute("UPDATE conversations SET state=?,language=?,pending=?,updated_at=? WHERE id=?",(state,language,json.dumps(pending)if pending else None,now(),cid));c.execute("INSERT INTO messages(conversation_id,role,text,created_at) VALUES(?,?,?,?)",(cid,"agent",answer,now()));timeline(c,convo["awb"],state,answer);return[{"text":answer}]
@app.get("/")
def home():return{"message":"Dellivery NDR rescue API is running","docs":"/docs"}
@app.get("/health")
def health():return{"ok":True,"tms_configured":bool(os.getenv("TMS_BASE_URL"))}
@app.post("/ndr")
def sample_ndr(data:NdrRequest):return{"shipment_id":data.shipment_id,"status":data.status,"reason":data.reason,"action":decide_action(data.reason)}
def operator_tenant(authorization):
 expected=os.getenv("OPERATOR_TOKEN","")
 if not expected:raise HTTPException(503,"Operator access is not configured")
 supplied=authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
 if not hmac.compare_digest(supplied,expected):raise HTTPException(401,"Invalid credentials")
 key=configured_tms_key()
 if not key:raise HTTPException(503,"Tenant credential is not configured")
 return tenant(key)
def authorized_conversation(c,cid,th):
 row=c.execute("SELECT * FROM conversations WHERE id=? AND tenant_hash=?",(cid,th)).fetchone()
 if not row:raise HTTPException(404,"conversation not found")
 return row
def customer_conversation(cid,authorization):
 token=authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
 if not token:raise HTTPException(401,"Customer token required")
 with connection() as c:
  row=c.execute("SELECT token_hash,expires_at FROM customer_access WHERE conversation_id=?",(cid,)).fetchone()
  if not row or row["expires_at"] is None or row["expires_at"]<=now() or not hmac.compare_digest(row["token_hash"],hashlib.sha256(token.encode()).hexdigest()):raise HTTPException(404,"conversation not found")
@app.post("/api/ingest")
def ingest(req:Ingest,authorization:str=Header(default="")):
 th=operator_tenant(authorization)
 if tenant(req.tms_api_key)!=th:raise HTTPException(403,"Tenant mismatch")
 cid,messages=create_conversation({**req.event,"awb":req.awb},req.tms_api_key);return{"conversation_id":cid,"messages":messages}
@app.post("/api/ndr/sync")
def sync_ndrs(authorization:str=Header(default="")):
 operator_tenant(authorization)
 try:return poll_ndrs(configured_tms_key())
 except (RuntimeError,httpx.HTTPError):raise HTTPException(503,"TMS sync did not complete; retry to continue")

def poll_ndrs(key):
 if not key:raise RuntimeError("TMS tenant key is not configured")
 created=0;existing=0
 try:
  for event in TMS(key).iter_ndrs():
   _,messages=create_conversation(event,key)
   if messages:created+=1
   else:existing+=1
 except (RuntimeError,httpx.HTTPError):raise
 return {"created":created,"existing":existing}
@app.post("/api/eval/conversations")
def eval_start(req: EvalStart):
    if os.getenv("ENABLE_EVAL_HOOKS", "").lower() != "true":
        raise HTTPException(404, "evaluation hooks disabled")

    try:
        event = TMS(req.tms_api_key).get_ndr(req.awb)
    except RuntimeError as e:
        raise HTTPException(503, str(e))

    cid, messages = create_conversation(
        {**event, "awb": req.awb},
        req.tms_api_key,
        evaluation=True
    )

    return {
        "conversation_id": cid,
        "messages": messages
    }


@app.post("/api/eval/conversations/{conversation_id}/messages")
def eval_message(conversation_id: str, message: Incoming):
    if os.getenv("ENABLE_EVAL_HOOKS", "").lower() != "true":
        raise HTTPException(404, "evaluation hooks disabled")

    with connection() as c:
        registered = c.execute(
            "SELECT 1 FROM eval_conversations WHERE conversation_id=?",
            (conversation_id,)
        ).fetchone()

    if not registered:
        raise HTTPException(404, "Evaluation conversation not found")

    return {
        "messages": respond(conversation_id, message.text)
    }
@app.get("/api/shipments")
def shipments(q:str="",limit:int=50,offset:int=0,state:str="",language:str="",reason:str="",authorization:str=Header(default="")):
 th=operator_tenant(authorization)
 with connection()as c:
  where="c.tenant_hash=? AND s.awb LIKE ? AND (?='' OR c.state=?) AND (?='' OR c.language=?) AND (?='' OR json_extract(s.payload,'$.reason_code')=?)";args=(th,f"%{q}%",state,state,language,language,reason,reason)
  rows=c.execute(f"SELECT s.awb,c.id AS conversation_id,c.state,c.language,c.updated_at FROM shipments s JOIN conversations c ON c.awb=s.awb AND c.tenant_hash=s.tenant_hash WHERE {where} ORDER BY c.updated_at DESC LIMIT ? OFFSET ?",(*args,max(1,min(limit,100)),max(0,offset))).fetchall()
  total=c.execute(f"SELECT count(*) FROM shipments s JOIN conversations c ON c.awb=s.awb AND c.tenant_hash=s.tenant_hash WHERE {where}",args).fetchone()[0]
 return{"items":[dict(x)for x in rows],"total":total}
@app.get("/api/metrics")
def metrics(authorization:str=Header(default="")):
 th=operator_tenant(authorization)
 with connection() as c:
  row=c.execute("""SELECT count(*) total,
   sum(CASE WHEN state='resolved' THEN 1 ELSE 0 END) resolved,
   sum(CASE WHEN state='writeback_pending' THEN 1 ELSE 0 END) pending_writeback,
   sum(CASE WHEN state='human_takeover' THEN 1 ELSE 0 END) human_takeover,
   avg(CASE WHEN state='resolved' THEN updated_at-created_at END) avg_resolution_seconds
   FROM conversations WHERE tenant_hash=?""",(th,)).fetchone()
  contacted=c.execute("SELECT count(DISTINCT c.id) FROM conversations c JOIN messages m ON m.conversation_id=c.id WHERE c.tenant_hash=? AND m.role='agent'",(th,)).fetchone()[0]
  visited=c.execute("SELECT count(*) FROM customer_visits v JOIN conversations c ON c.id=v.conversation_id WHERE c.tenant_hash=?",(th,)).fetchone()[0]
  outcomes={r["kind"]:r["n"] for r in c.execute("SELECT o.kind,count(*) n FROM operations o JOIN conversations c ON c.id=o.conversation_id WHERE c.tenant_hash=? AND o.status='completed' AND o.verified_at IS NOT NULL GROUP BY o.kind",(th,))}
  observed=c.execute("SELECT count(*) FROM shipment_observations WHERE tenant_hash=?",(th,)).fetchone()[0]
  delivered=c.execute("SELECT count(*) FROM shipment_observations WHERE tenant_hash=? AND upper(status)='DELIVERED'",(th,)).fetchone()[0]
  rescued=c.execute("""SELECT count(*) FROM shipment_observations s WHERE s.tenant_hash=? AND upper(s.status)='DELIVERED' AND EXISTS (
   SELECT 1 FROM operations o JOIN conversations c ON c.id=o.conversation_id WHERE c.tenant_hash=s.tenant_hash AND c.awb=s.awb
   AND o.status='completed' AND o.verified_at IS NOT NULL AND o.verified_at<=s.observed_at AND o.kind IN ('reattempt','address_update','cod_to_prepaid'))""",(th,)).fetchone()[0]
 total=row["total"]
 return {**dict(row),"contacted":contacted,"customer_visits":visited,"confirmed_reattempts":outcomes.get("reattempt",0),"confirmed_rto":outcomes.get("rto",0),"confirmed_address_updates":outcomes.get("address_update",0),"observed_shipments":observed,"delivered":delivered,"rescued":rescued,"rescued_percent":round(100*rescued/total,1) if total and observed==total else None,"estimated_savings":None}
@app.post("/api/conversations/{conversation_id}/takeover")
def takeover(conversation_id:str,authorization:str=Header(default="")):
 th=operator_tenant(authorization)
 with connection()as c:
  convo=authorized_conversation(c,conversation_id,th)
  if convo["state"] in {"opted_out","resolved","closed"}:raise HTTPException(409,"Conversation is closed")
  c.execute("UPDATE conversations SET state='human_takeover',updated_at=? WHERE id=?",(now(),conversation_id));timeline(c,convo["awb"],"human_takeover")
 return{"state":"human_takeover"}

@app.get("/api/conversations/{cid}")
def conversation_detail(cid:str,authorization:str=Header(default="")):
 th=operator_tenant(authorization)
 with connection() as c:
  convo=authorized_conversation(c,cid,th)
  messages=[dict(r) for r in c.execute("SELECT role,text,created_at FROM messages WHERE conversation_id=? ORDER BY id",(cid,))]
  events=[dict(r) for r in c.execute("SELECT event,detail,created_at FROM timeline WHERE awb=? ORDER BY id",(convo["awb"],))]
  events += [{"event":"TMS: "+r["event"],"detail":r["detail"],"created_at":r["event_at"]} for r in c.execute("SELECT event,detail,event_at FROM tms_timeline_events WHERE tenant_hash=? AND awb=?",(th,convo["awb"]))]
  events.sort(key=lambda event:event["created_at"])
  ops=[dict(r) for r in c.execute("SELECT kind,status,created_at FROM operations WHERE conversation_id=? ORDER BY created_at",(cid,))]
  notifications=[dict(r) for r in c.execute("SELECT status,created_at,fetched_at FROM chat_notifications WHERE conversation_id=? ORDER BY message_id",(cid,))]
 return {"conversation_id":cid,"state":convo["state"],"awb":convo["awb"],"messages":messages,"timeline":events,"operations":ops,"notifications":notifications}

@app.post("/api/conversations/{cid}/refresh-tms")
def refresh_tms(cid:str,authorization:str=Header(default="")):
 """Read shipment status and timeline; never mutate the TMS."""
 th=operator_tenant(authorization);key=configured_tms_key()
 with connection() as c:convo=authorized_conversation(c,cid,th);awb=convo["awb"]
 try:payload=TMS(key).get_shipment(awb)
 except (RuntimeError,httpx.HTTPError):raise HTTPException(503,"TMS read unavailable")
 data=payload.get("data",payload)
 if not isinstance(data,dict) or (data.get("awb") and data["awb"]!=awb) or not isinstance(data.get("status"),str):raise HTTPException(502,"Unexpected TMS shipment response")
 observed_at=now();inserted=0
 with connection() as c:
  authorized_conversation(c,cid,th)
  c.execute("INSERT OR REPLACE INTO shipment_observations VALUES(?,?,?,?)",(th,awb,data["status"],observed_at))
  for event in data.get("timeline",[]) if isinstance(data.get("timeline",[]),list) else []:
   if not isinstance(event,dict) or not isinstance(event.get("at"),str):continue
   try:
    when=datetime.fromisoformat(event["at"].replace("Z","+00:00"))
    if when.tzinfo is None:continue
   except (ValueError,OverflowError):continue
   name=str(event.get("event",""))[:128];detail=str(event.get("detail",""))[:1024]
   digest=hashlib.sha256(json.dumps([event["at"],name,detail],ensure_ascii=False).encode()).hexdigest()
   result=c.execute("INSERT OR IGNORE INTO tms_timeline_events VALUES(?,?,?,?,?,?)",(th,awb,digest,name,detail,when.timestamp()))
   inserted+=result.rowcount
  timeline(c,awb,"tms_read_back",data["status"])
 return {"status":data["status"],"observed_at":observed_at,"new_timeline_events":inserted}

@app.post("/api/conversations/{cid}/customer-token")
def create_customer_token(cid:str,authorization:str=Header(default="")):
 th=operator_tenant(authorization);token=secrets.token_urlsafe(32)
 ttl=int(os.getenv("CUSTOMER_TOKEN_TTL_SECONDS","86400"))
 if ttl<60 or ttl>604800:raise HTTPException(503,"Customer token lifetime must be between 60 seconds and 7 days")
 expires_at=now()+ttl
 with connection() as c:
  authorized_conversation(c,cid,th)
  c.execute("INSERT OR REPLACE INTO customer_access (conversation_id,token_hash,expires_at) VALUES(?,?,?)",(cid,hashlib.sha256(token.encode()).hexdigest(),expires_at))
 return {"token":token,"expires_at":expires_at}

@app.get("/api/chat/{cid}")
def customer_history(cid:str,authorization:str=Header(default="")):
 customer_conversation(cid,authorization)
 with connection() as c:
  inserted=c.execute("INSERT OR IGNORE INTO customer_visits(conversation_id,first_seen) VALUES(?,?)",(cid,now()))
  if inserted.rowcount:
   convo=c.execute("SELECT awb FROM conversations WHERE id=?",(cid,)).fetchone()
   if convo:timeline(c,convo["awb"],"customer_chat_opened")
  c.execute("UPDATE chat_notifications SET status='fetched',fetched_at=? WHERE conversation_id=? AND status IN ('available','legacy_unknown')",(now(),cid))
  return {"messages":[dict(r) for r in c.execute("SELECT role,text,created_at FROM messages WHERE conversation_id=? ORDER BY id",(cid,))]}

@app.post("/api/chat/{cid}/messages")
def customer_message(cid:str,message:Incoming,authorization:str=Header(default="")):
 customer_conversation(cid,authorization)
 return {"messages":respond(cid,message.text)}

@app.post("/api/conversations/{cid}/manual-message")
def manual_message(cid:str,message:Incoming,authorization:str=Header(default="")):
 th=operator_tenant(authorization)
 with connection() as c:
  convo=authorized_conversation(c,cid,th)
  if convo["state"]!="human_takeover":raise HTTPException(409,"Human takeover is required")
  c.execute("INSERT INTO messages(conversation_id,role,text,created_at) VALUES(?,?,?,?)",(cid,"operator",message.text,now()));timeline(c,convo["awb"],"operator_message")
 return {"ok":True}

@app.post("/api/conversations/{cid}/resume")
def resume(cid:str,authorization:str=Header(default="")):
 th=operator_tenant(authorization)
 with connection() as c:
  convo=authorized_conversation(c,cid,th)
  if convo["state"]!="human_takeover":raise HTTPException(409,"Conversation is not under takeover")
  if c.execute("SELECT 1 FROM operations WHERE conversation_id=? AND status='pending'",(cid,)).fetchone():raise HTTPException(409,"Pending write requires reconciliation")
  c.execute("UPDATE conversations SET state='collecting_information',pending=NULL,updated_at=? WHERE id=?",(now(),cid));timeline(c,convo["awb"],"automation_resumed")
 return {"state":"collecting_information"}

def run_reminders(current_time=None):
 current_time=now() if current_time is None else current_time
 delay=max(60,int(os.getenv("REMINDER_DELAY_SECONDS","3600")))
 with connection() as c:
  c.execute("BEGIN IMMEDIATE")
  rows=c.execute("SELECT * FROM conversations WHERE state IN ('awaiting_response','collecting_information','awaiting_confirmation') AND updated_at<=?",(current_time-delay,)).fetchall()
  for convo in rows:
   if not convo["reminder_sent"]:
    text={"en":"A reminder: please reply if you would like help with your delivery.","hi":"आपकी डिलीवरी में मदद के लिए कृपया जवाब दें।","hinglish":"Delivery mein madad chahiye toh kripya reply karein.","ta":"உங்கள் டெலிவரிக்கு உதவி தேவைப்பட்டால் பதிலளிக்கவும்."}[convo["language"]]
    c.execute("INSERT INTO messages(conversation_id,role,text,created_at) VALUES(?,?,?,?)",(convo["id"],"agent",text,current_time))
    c.execute("UPDATE conversations SET reminder_sent=1,updated_at=? WHERE id=?",(current_time,convo["id"]));timeline(c,convo["awb"],"reminder_recorded")
   else:
    c.execute("UPDATE conversations SET state='human_takeover',updated_at=? WHERE id=?",(current_time,convo["id"]));timeline(c,convo["awb"],"reminder_escalated")
 return len(rows)

_reminder_stop=threading.Event()
def start_reminder_worker():
 if os.getenv("ENABLE_REMINDER_WORKER","").lower()!="true":return
 _reminder_stop.clear()
 def loop():
  while not _reminder_stop.wait(60):run_reminders()
 threading.Thread(target=loop,daemon=True,name="reminder-worker").start()
def stop_reminder_worker():_reminder_stop.set()

def reconcile_pending(key,limit=50):
 """Reconcile only by reading shipment state; never replay a pending write."""
 if not key:return {"checked":0,"completed":0}
 th=tenant(key);checked=completed=0
 with connection() as c:
  rows=c.execute("""SELECT o.* FROM operations o JOIN conversations c ON c.id=o.conversation_id
   WHERE c.tenant_hash=? AND o.status='pending' ORDER BY COALESCE(o.last_checked,0),o.created_at LIMIT ?""",(th,limit)).fetchall()
  for op in rows:
   convo=c.execute("SELECT * FROM conversations WHERE id=? AND tenant_hash=?",(op["conversation_id"],th)).fetchone()
   if not convo:continue
   checked+=1
   if reconcile_operation(c,op,convo,TMS(key))=="completed":completed+=1
   c.execute("UPDATE operations SET last_checked=? WHERE id=?",(now(),op["id"]))
   c.commit()
 return {"checked":checked,"completed":completed}

_background_stop=threading.Event()
def background_tick():
 key=configured_tms_key()
 if not key:return
 if os.getenv("ENABLE_TMS_POLLING","").lower()=="true":
  try:poll_ndrs(key)
  except (RuntimeError,httpx.HTTPError,sqlite3.Error):pass
 if os.getenv("ENABLE_RECONCILIATION_WORKER","").lower()=="true":reconcile_pending(key)

def start_background_worker():
 if not any(os.getenv(name,"").lower()=="true" for name in ("ENABLE_TMS_POLLING","ENABLE_RECONCILIATION_WORKER")):return
 interval=max(60,int(os.getenv("BACKGROUND_INTERVAL_SECONDS","900")))
 _background_stop.clear()
 def loop():
  while not _background_stop.is_set():
   try:background_tick()
   except (RuntimeError,httpx.HTTPError,sqlite3.Error):pass
   if _background_stop.wait(interval):break
 threading.Thread(target=loop,daemon=True,name="tms-worker").start()

def stop_background_worker():_background_stop.set()

@app.post("/api/conversations/{cid}/reconcile")
def reconcile(cid:str,authorization:str=Header(default="")):
 th=operator_tenant(authorization);key=configured_tms_key()
 with connection() as c:
  convo=authorized_conversation(c,cid,th)
  operations=c.execute("SELECT * FROM operations WHERE conversation_id=? AND status='pending'",(cid,)).fetchall()
  result=[{"kind":op["kind"],"status":reconcile_operation(c,op,convo,TMS(key))} for op in operations]
 return {"operations":result}
