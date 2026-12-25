"""YouTube Data API v3, desktop OAuth, Windows user vault and resumable transfers."""
import base64,ctypes,hashlib,http.client,http.server,json,os,re,secrets,socket,ssl,time,uuid
from pathlib import Path
from urllib.parse import urlsplit,urlencode,parse_qs
from datetime import datetime,timezone
from studio_media import Cancelled

SCOPES="https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"
API="https://www.googleapis.com"
AUTH="https://oauth2.googleapis.com"
SESSION_HOSTS=("www.googleapis.com","youtube.googleapis.com","upload.youtube.com","upload.googleapis.com")
CHUNK=4*1024*1024

class ServiceError(RuntimeError):pass
class Retry(ServiceError):
    def __init__(self,message,delay=0):
        super().__init__(message)
        self.delay=delay

class Blob(ctypes.Structure):
    _fields_=[("size",ctypes.c_uint32),("data",ctypes.c_void_p)]

def windows_protect(raw,encrypt):
    if os.name!="nt":raise ServiceError("YouTube storage requires a Windows account.")
    data=ctypes.create_string_buffer(raw)
    src=Blob(len(raw),ctypes.cast(data,ctypes.c_void_p))
    dst=Blob()
    fn=ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dst)):
        raise ServiceError("Cannot open the Windows user vault. Use the original Windows account.")
    try:return ctypes.string_at(dst.data,dst.size)
    finally:ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.data))

def write(path,value):
    data=windows_protect(json.dumps(value,allow_nan=False).encode(),True)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(uuid.uuid4().hex+".tmp")
    try:
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
    finally:tmp.unlink(missing_ok=True)

def read(path,default=None):
    if not path.exists():return default
    return json.loads(windows_protect(path.read_bytes(),False))

def client_config(path):
    if path.stat().st_size>32768:raise ValueError("Choose a Google Desktop app client JSON file.")
    try:
        cfg=json.loads(path.read_text(encoding="utf-8-sig"))["installed"]
        key,secret=cfg["client_id"],cfg["client_secret"]
        if not re.fullmatch(r"[\w.-]{4,225}\.apps\.googleusercontent\.com",key) or not isinstance(secret,str) or not 1<=len(secret)<=500:raise ValueError
        return dict(client_id=key,client_secret=secret)
    except (KeyError,TypeError,ValueError,RecursionError):
        raise ValueError("Choose the OAuth client JSON for a Desktop app, not an API key.") from None

def secure_url(url,session=False):
    parts=urlsplit(url)
    hosts=SESSION_HOSTS if session else (*SESSION_HOSTS,"oauth2.googleapis.com","youtubeanalytics.googleapis.com")
    if parts.scheme!="https" or parts.hostname not in hosts or parts.port not in (None,443) or parts.username is not None or parts.fragment:
        raise ServiceError("Unexpected API destination. No credentials sent.")
    if session and not parts.path.startswith("/upload/"):raise ServiceError("Invalid upload destination.")
    return parts

def call(method,url,body=None,headers=None):
    parts=secure_url(url)
    conn=http.client.HTTPSConnection(parts.hostname,443,timeout=40,context=ssl.create_default_context())
    try:
        conn.request(method,parts.path+("?"+parts.query if parts.query else ""),body,headers or {})
        reply=conn.getresponse()
        data=reply.read(1024*1024)
        try:payload=json.loads(data)
        except (ValueError,UnicodeError):payload={}
        return reply.status,{k.lower():v for k,v in reply.getheaders()},payload
    except (OSError,http.client.HTTPException) as exc:
        raise Retry("Connection interrupted. Retry when online.") from None
    finally:conn.close()

def check(code,headers,body):
    if code in (429,500,502,503,504):
        wait=headers.get("retry-after","")
        raise Retry(f"YouTube is busy (HTTP {code}).",int(wait) if wait.isdigit() else 0)
    if 200<=code<300:return
    try:reason=body["error"]["errors"][0]["reason"]
    except (IndexError,TypeError,KeyError):reason=""
    if not isinstance(reason,str) or not re.fullmatch(r"[A-Za-z0-9_]{1,70}",reason):reason="request declined"
    if code==403 and reason in ("rateLimitExceeded","userRateLimitExceeded"):raise Retry("Too many requests. Waiting before retry.",60)
    if reason in ("quotaExceeded","dailyLimitExceeded"):raise ServiceError("YouTube API quota reached. Resume after the project quota resets.")
    if reason=="uploadLimitExceeded":raise ServiceError("The channel reached its upload limit. Resume later in YouTube Studio or RoundSnip.")
    if reason in ("invalidPublishAt","invalidVideoMetadata"):raise ServiceError("Check the publishing time and video details before retrying.")
    if code==401:raise ServiceError("Google authorization expired. Reconnect this channel.")
    raise ServiceError(f"YouTube returned {code} · {reason}. Check account permissions and quota.")

def exchange(fields):
    code,headers,response=call("POST",AUTH+"/token",urlencode(fields).encode(),{"Content-Type":"application/x-www-form-urlencoded"})
    if code in (400,401):raise ServiceError("Unable to authorize. Check the Desktop client or reconnect the channel.")
    check(code,headers,response)
    if not response.get("access_token"):raise ServiceError("Google did not return an access token.")
    return response

def identity(token):
    url=API+"/youtube/v3/channels?part=snippet&mine=true&fields=items(id,snippet(title))"
    code,headers,body=call("GET",url,None,{"Authorization":"Bearer "+token})
    check(code,headers,body)
    rows=body.get("items",[])
    if len(rows)!=1:raise ServiceError("Choose a Google account with one selected YouTube channel.")
    return rows[0]["id"],rows[0]["snippet"]["title"]

def connect(cfg,emit,stop):
    cfg=dict(cfg)
    scopes=SCOPES
    if cfg.pop("read9",False):scopes+=" https://www.googleapis.com/auth/yt-analytics.readonly"
    if cfg.pop("write9",False):scopes+=" https://www.googleapis.com/auth/youtube.force-ssl"
    state=secrets.token_urlsafe(32)
    verifier=secrets.token_urlsafe(64)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    result={}
    class Callback(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def setup(self):
            self.request.settimeout(3)
            super().setup()
        def do_GET(self):
            parts=urlsplit(self.path)
            params=parse_qs(parts.query)
            if parts.path!="/" or not secrets.compare_digest(params.get("state",[""])[0].encode(),state.encode()):
                self.send_error(400)
                return
            result["code"]=params.get("code",[""])[0]
            text=b"Return to RoundSnip to check the connection. You may close this window."
            self.send_response(200)
            self.send_header("Content-Type","text/plain; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(text)))
            self.end_headers()
            self.wfile.write(text)
    with http.server.HTTPServer(("127.0.0.1",0),Callback) as listener:
        listener.timeout=.4
        uri="http://127.0.0.1:"+str(listener.server_port)+"/"
        url="https://accounts.google.com/o/oauth2/v2/auth?"+urlencode(dict(
            client_id=cfg["client_id"],response_type="code",redirect_uri=uri,scope=scopes,
            state=state,code_challenge=challenge,code_challenge_method="S256",access_type="offline",
            prompt="select_account consent"))
        emit("authorize",url)
        until=time.monotonic()+240
        while not result and time.monotonic()<until:
            if stop.is_set():raise Cancelled()
            listener.handle_request()
    if not result.get("code"):raise ServiceError("Sign-in cancelled or timed out.")
    token=exchange(dict(**cfg,grant_type="authorization_code",code=result["code"],redirect_uri=uri,code_verifier=verifier))
    if not token.get("refresh_token"):raise ServiceError("Google did not grant offline access. Try reconnecting.")
    channel,title=identity(token["access_token"])
    return dict(**cfg,channel=channel,title=title,scopes=token.get("scope",scopes),refresh_token=token["refresh_token"],verified=time.time())

def refresh(account):
    response=exchange({k:account[k] for k in ("client_id","client_secret","refresh_token")}|dict(grant_type="refresh_token"))
    token=response["access_token"]
    channel,_=identity(token)
    if channel!=account["channel"]:raise ServiceError("Connected YouTube channel changed. Reconnect the correct channel.")
    return token

def revoke(account):
    code,headers,data=call("POST",AUTH+"/revoke",urlencode({"token":account["refresh_token"]}).encode(),{"Content-Type":"application/x-www-form-urlencoded"})
    if code!=400:check(code,headers,data)

def metadata(job,now=None):
    title=job["title"]
    description=job["description"]
    if not title.strip() or len(title)>100 or any(c in title for c in "<>"):raise ValueError("Enter a title of 1–100 characters without angle brackets.")
    if len(description.encode("utf-8"))>5000 or any(c in description for c in "<>"):raise ValueError("Description must fit 5,000 UTF-8 bytes without angle brackets.")
    privacy=job["privacy"]
    if privacy not in ("public","unlisted","private"):raise ValueError("Choose visibility first.")
    status=dict(privacyStatus=privacy)
    if job.get("audience") in ("Yes","No"):status["selfDeclaredMadeForKids"]=job["audience"]=="Yes"
    if job.get("synthetic"):status["containsSyntheticMedia"]=True
    if job.get("publish"):
        if job["publish"]<=(time.time() if now is None else now)+60:raise ValueError("Publishing time has passed or is too close. Choose a later time.")
        if privacy!="public":raise ValueError("Scheduled publication needs Public visibility.")
        status.update(privacyStatus="private",publishAt=datetime.fromtimestamp(job["publish"],timezone.utc).isoformat().replace("+00:00","Z"))
    snippet=dict(title=title,description=description,categoryId="20")
    tags=job.get("tags",[])
    if tags:
        if not isinstance(tags,list) or any(not isinstance(tag,str) or not tag.strip() or any(x in tag for x in "<>,") for tag in tags):
            raise ValueError("Enter comma-separated tags without angle brackets.")
        if sum(len(tag)+(2 if " " in tag else 0) for tag in tags)+len(tags)-1>500:
            raise ValueError("Shorten tags to 500 characters including separators and quotes around phrases.")
        snippet["tags"]=tags
    return dict(snippet=snippet,status=status)

def progress_offset(headers):
    raw=headers.get("range")
    if not raw:return 0
    match=re.fullmatch(r"bytes=0-(\d+)",raw,re.I)
    if not match:raise ServiceError("Unexpected upload offset. Check YouTube Studio.")
    return int(match[1])+1

def transfer(path,job,token,state,save,emit,stop,transport=call):
    size=path.stat().st_size
    if not size:raise ValueError("The selected file is empty.")
    auth={"Authorization":"Bearer "+token}
    session=state.get("session")
    query=bool(session)
    if not session:
        content=json.dumps(metadata(job)).encode()
        notify="true" if job.get("notify12") and job.get("privacy")=="public" else "false"
        code,headers,reply=transport("POST",API+"/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status&notifySubscribers="+notify,content,
            {**auth,"Content-Type":"application/json; charset=utf-8","X-Upload-Content-Length":str(size),"X-Upload-Content-Type":"video/mp4"})
        check(code,headers,reply)
        session=headers.get("location","")
        secure_url(session,True)
        state.update(session=session,started=time.time())
        save(state)
    secure_url(session,True)
    position=0
    limit=job.get("mb12","Unlimited")
    bps=int(float(limit)*1000000) if limit in ("0.5","1","2","4","8","16") else 0
    chunk=min(CHUNK,max(1,int(bps/262144))*262144) if bps else CHUNK
    began=time.monotonic()
    sent=0
    last=0.
    initial=path.stat()
    with path.open("rb") as f:
        while True:
            current=path.stat()
            if (current.st_size,current.st_mtime_ns)!=(size,initial.st_mtime_ns):
                raise ServiceError("The local file changed. Upload stopped. Review the file before trying again.")
            if stop.is_set():raise Cancelled()
            if query:
                data=b""
                part=f"bytes */{size}"
            else:
                f.seek(position)
                if bps:
                    pause=sent/bps-(time.monotonic()-began)
                    if pause>0 and stop.wait(pause):raise Cancelled()
                data=f.read(min(size-position,chunk))
                if not data:raise ServiceError("File changed or server has not confirmed completion. Check YouTube Studio.")
                part=f"bytes {position}-{position+len(data)-1}/{size}"
            code,headers,reply=transport("PUT",session,data,{**auth,"Content-Range":part,"Content-Type":"video/mp4"})
            if code==308:
                offset=progress_offset(headers)
                if offset>size or (not query and (offset<=position or offset>position+len(data))):
                    raise Retry("The server did not advance. Will check the upload offset.")
                if offset==size:raise Retry("Waiting for YouTube to confirm completion.")
                position=offset
                if query:emit("status",f"Resuming from {position/1e6:.1f} MB already received")
                query=False
                sent+=len(data)
                now=time.monotonic()
                if sent and now-last>=.4:
                    speed=sent/max(.01,now-began)
                    eta=round((size-position)/max(1,speed))
                    emit("status",f"{position/1e6:.1f} / {size/1e6:.1f} MB   ·   {speed/1e6:.2f} MB/s   ·   {eta//60}:{eta%60:02d} remaining")
                    last=now
                emit("progress",int(position*100/size))
                if headers.get("retry-after","").isdigit() and stop.wait(min(120,int(headers["retry-after"]))):raise Cancelled()
                continue
            if code in (404,410):raise ServiceError("Upload session expired. Check YouTube Studio before starting another upload.")
            check(code,headers,reply)
            video=reply.get("id","")
            if not re.fullmatch(r"[A-Za-z0-9_-]{6,32}",video):raise ServiceError("Confirmation missing. Check YouTube Studio before retrying.")
            state.update(video=video,completed=time.time())
            state.pop("session",None)
            save(state)
            emit("progress",100)
            return video

def set_cover(path,video,token):
    if path.stat().st_size>50*1024**2:raise ValueError("The thumbnail exceeds 50 MiB.")
    mime="image/png" if path.suffix.lower()==".png" else "image/jpeg"
    url=API+"/upload/youtube/v3/thumbnails/set?uploadType=media&videoId="+video
    check(*call("POST",url,path.read_bytes(),{"Authorization":"Bearer "+token,"Content-Type":mime}))
