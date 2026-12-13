
import os, json, sqlite3, secrets
from contextlib import contextmanager
from datetime import datetime, timezone
from flask import Flask, Response, jsonify, render_template_string, request, session, stream_with_context
from openai import OpenAI, APIError, APIConnectionError, RateLimitError, AuthenticationError

DB = os.getenv("DATABASE_PATH", "chats.sqlite3")
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "llama-3.3-70b-versatile")
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "true").lower() == "true")

@contextmanager
def db():
    c = sqlite3.connect(DB, timeout=20)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

def now(): return datetime.now(timezone.utc).isoformat()
def owner():
    if "uid" not in session: session["uid"] = secrets.token_urlsafe(24)
    return session["uid"]
def client():
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key: raise RuntimeError("GROQ_API_KEY تنظیم نشده است.")
    return OpenAI(api_key=key, base_url="https://api.groq.com/openai/v1", timeout=90, max_retries=1)

with db() as c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL, model TEXT NOT NULL, updated TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE, role TEXT NOT NULL, content TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS msg_chat ON messages(chat,id);
    """)

PAGE = r"""
<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#111827"><title>Groq Chat</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#111827;color:#e5e7eb;font:14px Tahoma,Arial,sans-serif}.app{height:100dvh;display:flex;overflow:hidden}.side{width:260px;background:#0b1220;padding:16px;display:flex;flex-direction:column;border-left:1px solid #293548}.brand{font-weight:bold;margin:5px 0 22px}.new,.suggest button{background:#1c2a40;color:#eee;border:1px solid #394960;border-radius:10px;padding:11px;cursor:pointer}.new{text-align:right}.list{overflow:auto;flex:1;margin-top:15px}.item{display:flex;gap:5px;padding:9px;border-radius:8px;align-items:center}.item.active,.item:hover{background:#26364b}.name{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;cursor:pointer}.item button,.menu{background:none;border:0;color:#aab6c8;cursor:pointer}.main{flex:1;min-width:0;display:flex;flex-direction:column;background:radial-gradient(ellipse at top,#1e2b42,#111827 60%)}header{height:62px;display:flex;align-items:center;gap:12px;padding:0 18px;border-bottom:1px solid #293548}.heading{font-weight:bold;flex:1}select{max-width:260px;background:#1c2a40;color:white;border:1px solid #40506a;border-radius:8px;padding:8px;direction:ltr}.area{flex:1;overflow:auto;padding:22px 14px}.welcome{text-align:center;margin:10vh auto 0;max-width:650px}.star{font-size:32px;color:#a78bfa}.welcome h1{font-size:26px}.welcome p{color:#9aa8bb}.suggest{display:flex;justify-content:center;gap:8px;flex-wrap:wrap;margin-top:24px}.suggest button{font-size:12px}.messages{max-width:820px;margin:auto}.msg{display:flex;gap:12px;margin:18px 0;line-height:1.9;white-space:pre-wrap;overflow-wrap:anywhere}.avatar{width:30px;height:30px;flex:0 0 30px;border-radius:10px;background:#293a54;display:grid;place-items:center;color:#c4b5fd}.body{flex:1;padding-top:2px}.composer-wrap{padding:10px 14px 14px}.composer{max-width:820px;margin:auto;display:flex;gap:8px;align-items:end;background:#1c2a40;border:1px solid #40506a;border-radius:15px;padding:9px}.composer:focus-within{border-color:#9b8afc}textarea{flex:1;resize:none;max-height:150px;min-height:28px;background:none;border:0;outline:0;color:white;font:inherit;line-height:1.8}textarea::placeholder{color:#94a3b8}.send{width:38px;height:38px;border:0;border-radius:10px;background:#7564e8;color:white;font-size:20px;cursor:pointer}.send:disabled{opacity:.5}.note{text-align:center;color:#728096;font-size:10px;margin-top:8px}.mobile{display:none}.cursor:after{content:"";display:inline-block;width:5px;height:14px;background:#a78bfa;margin-right:5px;animation:blink .8s infinite}@keyframes blink{50%{opacity:0}}@media(max-width:700px){.side{position:fixed;z-index:3;inset:0 0 0 auto;transform:translateX(105%);transition:.2s;width:min(82vw,290px)}.side.open{transform:translateX(0)}.mobile{display:block}header{height:56px;padding:0 10px}select{max-width:145px;font-size:10px}.welcome{margin-top:8vh}.welcome h1{font-size:21px}.area{padding:16px 10px}.msg{font-size:13px}.composer-wrap{padding:8px}.suggest button{font-size:11px}}
</style></head><body><div class="app"><aside class="side" id="side"><div class="brand">✦ گفت‌وگوی هوشمند</div><button class="new" onclick="newChat()">＋ گفت‌وگوی جدید</button><div style="color:#8997aa;font-size:12px;margin:20px 4px 5px">تاریخچه گفتگوها</div><div class="list" id="list"></div><small style="color:#8291a5">● متصل به Groq</small></aside><main class="main"><header><button class="menu mobile" onclick="side.classList.toggle('open')">☰</button><div class="heading">دستیار هوشمند</div><select id="model"><option>llama-3.3-70b-versatile</option></select></header><section class="area" id="area"><div class="welcome" id="welcome"><div class="star">✦</div><h1>سلام! چطور می‌تونم کمکت کنم؟</h1><p>پیامت رو بنویس تا با مدل‌های Groq پاسخ بدم.</p><div class="suggest"><button onclick="send('یک برنامه یادگیری پایتون طراحی کن')">یادگیری پایتون</button><button onclick="send('این ایده را به پروژه تبدیل کن')">توسعه ایده</button><button onclick="send('هوش مصنوعی را ساده توضیح بده')">یادگیری موضوع</button></div></div><div class="messages" id="messages"></div></section><footer class="composer-wrap"><form class="composer" id="form"><textarea id="input" rows="1" maxlength="12000" placeholder="پیامت رو اینجا بنویس…"></textarea><button class="send" id="sendBtn">➤</button></form><div class="note">پاسخ‌ها ممکن است اشتباه باشند؛ اطلاعات مهم را بررسی کن.</div></footer></main></div>
<script>
const $=x=>document.getElementById(x);let active=null,busy=false;
async function api(url,opt={}){let r=await fetch(url,{headers:{'Content-Type':'application/json'},...opt}),d=await r.json();if(!r.ok)throw Error(d.error||'خطای سرور');return d}
function bubble(role,text=''){let row=document.createElement('div');row.className='msg';let a=document.createElement('div');a.className='avatar';a.textContent=role==='user'?'ش':'✦';let b=document.createElement('div');b.className='body';b.textContent=text;row.append(a,b);$('messages').append(row);return {row,b}}
function bottom(){$('area').scrollTop=$('area').scrollHeight}
async function chats(){let data=await api('/api/chats');$('list').replaceChildren();data.forEach(c=>{let row=document.createElement('div');row.className='item'+(c.id===active?' active':'');let n=document.createElement('div');n.className='name';n.textContent=c.title;n.onclick=()=>openChat(c.id);let ren=document.createElement('button');ren.textContent='✎';ren.title='تغییر نام';ren.onclick=async()=>{let t=prompt('عنوان جدید',c.title);if(t&&t.trim()){await api('/api/chats/'+c.id,{method:'PATCH',body:JSON.stringify({title:t.trim()})});chats()}};let del=document.createElement('button');del.textContent='×';del.title='حذف';del.onclick=async()=>{if(confirm('حذف شود؟')){await api('/api/chats/'+c.id,{method:'DELETE'});if(active===c.id){active=null;$('messages').replaceChildren();$('welcome').hidden=false}await chats()}};row.append(n,ren,del);$('list').append(row)})}
async function models(){try{let d=await api('/api/models');$('model').replaceChildren();d.models.forEach(m=>{let o=document.createElement('option');o.value=m.id;o.textContent=m.id;$('model').append(o)})}catch(e){}}
async function newChat(){let c=await api('/api/chats',{method:'POST',body:JSON.stringify({model:$('model').value})});active=c.id;$('messages').replaceChildren();$('welcome').hidden=false;await chats();$('side').classList.remove('open');$('input').focus()}
async function openChat(id){let d=await api('/api/chats/'+id+'/messages');active=id;$('messages').replaceChildren();d.messages.forEach(m=>bubble(m.role,m.content));$('welcome').hidden=!!d.messages.length;if(d.chat.model)$('model').value=d.chat.model;await chats();bottom();$('side').classList.remove('open')}
async function send(text){text=text.trim();if(!text||busy)return;busy=true;$('sendBtn').disabled=true;$('input').value='';$('input').style.height='auto';try{if(!active)await newChat();$('welcome').hidden=true;bubble('user',text);let out=bubble('assistant');out.b.classList.add('cursor');bottom();let r=await fetch('/api/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({chat_id:active,message:text,model:$('model').value})});if(!r.ok){let d=await r.json();throw Error(d.error||'خطا در ارسال')}let reader=r.body.getReader(),decoder=new TextDecoder(),buf='';while(true){let {value,done}=await reader.read();if(done)break;buf+=decoder.decode(value,{stream:true});let parts=buf.split(/\r?\n\r?\n/);buf=parts.pop();for(let p of parts){let line=p.split(/\r?\n/).find(x=>x.startsWith('data:'));if(!line)continue;let d=JSON.parse(line.slice(6));if(d.type==='delta'){out.b.textContent+=d.content;out.b.classList.remove('cursor');bottom()}if(d.type==='error')throw Error(d.message)}}if(buf.trim()){let line=buf.split(/\r?\n/).find(x=>x.startsWith('data:'));if(line){let d=JSON.parse(line.slice(5).trim());if(d.type==='delta')out.b.textContent+=d.content;if(d.type==='error')throw Error(d.message)}}out.b.classList.remove('cursor');await chats()}catch(e){toast(e.message)}finally{busy=false;$('sendBtn').disabled=false;$('input').focus();bottom()}}
function toast(t){alert(t)}
$('form').onsubmit=e=>{e.preventDefault();send($('input').value)};
$('input').oninput=e=>{e.target.style.height='auto';e.target.style.height=Math.min(e.target.scrollHeight,150)+'px'};
$('input').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();$('form').requestSubmit()}};
(async()=>{await models();await chats()})().catch(e=>toast(e.message));
</script></body></html>
"""

@app.get("/")
def home():
    owner()
    return render_template_string(PAGE)

@app.get("/health")
def health(): return jsonify(status="ok")

@app.get("/api/chats")
def list_chats():
    with db() as c:
        rows=c.execute("SELECT id,title,model,updated FROM chats WHERE owner=? ORDER BY updated DESC",(owner(),)).fetchall()
    return jsonify([dict(x) for x in rows])

@app.post("/api/chats")
def create_chat():
    data=request.get_json(silent=True) or {}
    cid=secrets.token_urlsafe(18); model=str(data.get("model") or DEFAULT_MODEL)
    with db() as c: c.execute("INSERT INTO chats VALUES(?,?,?,?,?)",(cid,owner(),"گفت‌وگوی جدید",model,now()))
    return jsonify(id=cid,title="گفت‌وگوی جدید",model=model),201

def find_chat(c,cid): return c.execute("SELECT * FROM chats WHERE id=? AND owner=?",(cid,owner())).fetchone()

@app.get("/api/chats/<cid>/messages")
def get_messages(cid):
    with db() as c:
        chat=find_chat(c,cid)
        if not chat:return jsonify(error="گفت‌وگو پیدا نشد."),404
        rows=c.execute("SELECT role,content FROM messages WHERE chat=? ORDER BY id",(cid,)).fetchall()
    return jsonify(chat=dict(chat),messages=[dict(x) for x in rows])

@app.patch("/api/chats/<cid>")
def rename(cid):
    title=str((request.get_json(silent=True) or {}).get("title") or "").strip()[:80]
    if not title:return jsonify(error="عنوان خالی است."),400
    with db() as c:
        if not find_chat(c,cid):return jsonify(error="گفت‌وگو پیدا نشد."),404
        c.execute("UPDATE chats SET title=?,updated=? WHERE id=?",(title,now(),cid))
    return jsonify(ok=True)

@app.delete("/api/chats/<cid>")
def delete(cid):
    with db() as c:
        if not find_chat(c,cid):return jsonify(error="گفت‌وگو پیدا نشد."),404
        c.execute("DELETE FROM chats WHERE id=?",(cid,))
    return jsonify(ok=True)

@app.get("/api/models")
def models():
    try:
        items=client().models.list().data
        return jsonify(models=[{"id":x.id} for x in sorted(items,key=lambda x:x.id)])
    except Exception:
        return jsonify(models=[{"id":DEFAULT_MODEL}],warning="فهرست مدل‌ها در دسترس نیست.")

@app.post("/api/stream")
def stream():
    data=request.get_json(silent=True) or {}
    cid=str(data.get("chat_id") or ""); msg=str(data.get("message") or "").strip()
    model=str(data.get("model") or DEFAULT_MODEL).strip()
    if not cid or not msg:return jsonify(error="متن پیام و گفت‌وگو الزامی است."),400
    if len(msg)>12000:return jsonify(error="حداکثر طول پیام ۱۲۰۰۰ نویسه است."),413
    with db() as c:
        if not find_chat(c,cid):return jsonify(error="گفت‌وگو پیدا نشد."),404
        c.execute("UPDATE chats SET model=?,updated=? WHERE id=?",(model,now(),cid))
        c.execute("INSERT INTO messages(chat,role,content) VALUES(?,?,?)",(cid,"user",msg))
        rows=c.execute("SELECT role,content FROM messages WHERE chat=? ORDER BY id DESC LIMIT 24",(cid,)).fetchall()
        history=[dict(role=x["role"],content=x["content"]) for x in reversed(rows)]
        count=c.execute("SELECT COUNT(*) FROM messages WHERE chat=?",(cid,)).fetchone()[0]
        if count==1:c.execute("UPDATE chats SET title=? WHERE id=?",(msg[:42],cid))
    def generate():
        answer=[]
        try:
            for chunk in client().chat.completions.create(model=model,messages=history,stream=True,temperature=.7):
                if chunk.choices and chunk.choices[0].delta.content:
                    piece=chunk.choices[0].delta.content;answer.append(piece)
                    yield "data: "+json.dumps({"type":"delta","content":piece},ensure_ascii=False)+"\n\n"
            if answer:
                with db() as c:
                    c.execute("INSERT INTO messages(chat,role,content) VALUES(?,?,?)",(cid,"assistant","".join(answer)))
                    c.execute("UPDATE chats SET updated=? WHERE id=?",(now(),cid))
            yield 'data: {"type":"done"}\n\n'
        except AuthenticationError: error="کلید Groq معتبر نیست؛ GROQ_API_KEY را بررسی کن."
        except RateLimitError: error="محدودیت یا سهمیه Groq فعال شده است."
        except APIConnectionError: error="اتصال سرور به Groq برقرار نشد."
        except APIError as e: error="خطای Groq API: "+str(e)[:250]
        except Exception as e:
            app.logger.exception("stream error");error="خطای سرور: "+str(e)[:180]
        else:return
        yield "data: "+json.dumps({"type":"error","message":error},ensure_ascii=False)+"\n\n"
    return Response(stream_with_context(generate()),mimetype="text/event-stream",
                    headers={"Cache-Control":"no-cache, no-transform","X-Accel-Buffering":"no"})

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.getenv("PORT",5000)))
