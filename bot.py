#!/usr/bin/env python3
import json, os, re, subprocess, sys, threading, time, urllib.request, urllib.parse, uuid
sys.path.insert(0,"/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import url_with_surrogate_path_segment, read_json_response
CHANNEL="@seljukplayofficial"
YTDLP="yt-dlp"
pending={}
cancelled=set()
import json as _j
USERS_FILE="/tmp/users.json"
def track(uid):
    try: u=set(_j.load(open(USERS_FILE)))
    except Exception: u=set()
    u.add(uid); _j.dump(list(u),open(USERS_FILE,"w")); return len(u)
def api(method, data=None, files=None):
    tok=os.environ.get("TELEGRAM_BOT_TOKEN")
    url=f"https://api.telegram.org/bot{tok}/{method}" if tok else url_with_surrogate_path_segment(f"https://api.telegram.org/{{}}/{method}","custom.telegram",allowed_hosts=["api.telegram.org"])
    if files:
        boundary="----"+uuid.uuid4().hex; body=b""
        for k,v in (data or {}).items():
            body+=f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k,(fn,path) in files.items():
            body+=f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{fn}\"\r\nContent-Type: video/mp4\r\n\r\n".encode()+open(path,'rb').read()+b"\r\n"
        body+=f"--{boundary}--\r\n".encode()
        req=urllib.request.Request(url,data=body,headers={"Content-Type":f"multipart/form-data; boundary={boundary}"})
    else:
        req=urllib.request.Request(url,data=json.dumps(data or {}).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=120) as r:
        return read_json_response(r)
def send(chat,text,markup=None):
    d={"chat_id":chat,"text":text}
    if markup: d["reply_markup"]=markup
    return api("sendMessage",d)
def joined(uid):
    try:
        r=api("getChatMember",{"chat_id":CHANNEL,"user_id":uid})
        return r.get("result",{}).get("status") in ("member","administrator","creator")
    except Exception as e:
        print("member check",e,flush=True); return False
def gate(chat,uid):
    if joined(uid): return True
    send(chat,"📢 Please join our channel first, then tap Verify.",{"inline_keyboard":[[{"text":"📢 Join Channel","url":"https://t.me/seljukplayofficial"}],[{"text":"✅ Verify","callback_data":"verify"}]]})
    return False
def probe(url):
    out=subprocess.run([YTDLP,"--no-playlist","-J",url],capture_output=True,text=True,timeout=120)
    if out.returncode: raise RuntimeError(out.stderr[-300:])
    return json.loads(out.stdout)
def handle_link(chat,uid,url):
    send(chat,"⏳ Checking your link...")
    try: info=probe(url)
    except Exception: send(chat,"❌ This link could not be downloaded. Please send another link."); return
    avail={f.get("height") for f in info.get("formats",[]) if f.get("height")}
    heights=[h for h in (1080,720,540,480,360,240,144) if any(a>=h for a in avail)] or [360]
    key=uuid.uuid4().hex[:8]; pending[key]=(url,info)
    if any(x in url for x in ("tiktok.com","instagram.com")) or (info.get("duration") or 0)<=300:
        threading.Thread(target=download,args=(chat,key,720),daemon=True).start(); return
    kb=[[{"text":f"🎞 {h}p","callback_data":f"dl:{key}:{h}"} for h in heights[i:i+3]] for i in range(0,len(heights),3)]
    send(chat,f"🎬 {info.get('title','Video')}\n\n✨ Choose quality:",{"inline_keyboard":kb})
def download(chat,key,height):
    url,info=pending.pop(key,(None,None))
    if not url: send(chat,"This link is old. Please send it again."); return
    label="video"
    msg=send(chat,f"⬇️ Downloading {label}... 0%",{"inline_keyboard":[[{"text":"❌ Cancel","style":"danger","callback_data":f"cancel:{key}"}]]}).get("result",{})
    mid=msg.get("message_id")
    d=f"/tmp/downloads/{key}"; os.makedirs(d,exist_ok=True)
    fmt=f"bv*[vcodec^=avc1][height<={height}]+ba[acodec^=mp4a]/bv*[height<={height}]+ba/b[height<={height}]/b"
    proc=subprocess.Popen([YTDLP,"--no-playlist","--concurrent-fragments","32","--http-chunk-size","10M","--newline","--progress-template","download:%(progress._percent_str)s","-f",fmt,"--merge-output-format","mp4","-o",f"{d}/video.%(ext)s",url],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    last=0
    for line in proc.stdout:
        if key in cancelled: proc.kill(); send(chat,"❌ Cancelled."); return
        m=re.search(r"([0-9]+(?:\.[0-9]+)?)%",line)
        if m and mid and time.time()-last>3:
            last=time.time(); pct=m.group(1)
            bar="▓"*int(float(pct)//4)+"░"*(25-int(float(pct)//4))
            try: api("editMessageText",{"chat_id":chat,"message_id":mid,"text":f"⬇️ Downloading {label}\n{bar} {pct}%","reply_markup":{"inline_keyboard":[[{"text":"❌ Cancel","style":"danger","callback_data":f"cancel:{key}"}]]}})
            except Exception: pass
    proc.wait(timeout=1800)
    files=[os.path.join(d,f) for f in os.listdir(d) if f=="video.mp4"]
    if not files: send(chat,"❌ Download failed. Please try a lower quality."); return
    path=max(files,key=os.path.getsize)
    parts=[path]
    if os.path.getsize(path)>49*1024*1024:
        send(chat,"⚠️ This video is bigger than 50MB. Right now you can download files up to 50MB only. Please choose a lower quality."); return
    tags=info.get("tags") or []
    tagline=" ".join("#"+re.sub(r"\W+","_",t) for t in tags[:10])
    cap=(info.get("title","")+"\n"+tagline+"\n\nUploaded by SeljukPlay")[:1024]
    if mid:
        try: api("editMessageText",{"chat_id":chat,"message_id":mid,"text":"⬆️ Uploading... ██████████░░░░░░░░░░ 50%"})
        except Exception: pass
    thumb=None
    try:
        subprocess.run([YTDLP,"--no-playlist","--write-thumbnail","--convert-thumbnails","jpg","--skip-download","-o",f"{d}/thumb.%(ext)s",url],capture_output=True,timeout=60)
        tf=[os.path.join(d,f) for f in os.listdir(d) if f.startswith("thumb.")]
        if tf and os.path.getsize(tf[0])<200000: thumb=tf[0]
    except Exception: pass
    for i,pp in enumerate(parts,1):
        c=cap if len(parts)==1 else (cap+f"\nPart {i}/{len(parts)}")[:1024]
        if i>1: send(chat,f"⬆️ Uploading part {i}/{len(parts)}...")
        fl={"video":(f"part{i}.mp4",pp)}
        if thumb: fl["thumbnail"]=("thumb.jpg",thumb)
        try: api("sendVideo",{"chat_id":str(chat),"caption":c,"supports_streaming":"true"},files=fl)
        except Exception as e: print(e,flush=True); send(chat,"❌ Upload failed. Please try again."); break
    else:
        try: api("editMessageText",{"chat_id":chat,"message_id":mid,"text":"✅ Upload done!"})
        except Exception: pass
def main():
    print(api("getMe"),flush=True)
    for meth,data in [("setMyName",{"name":"Seljuk Video Downloader"}),("setMyShortDescription",{"short_description":"🎬 Download videos from YouTube, Facebook, Instagram, TikTok and more — fast and easy. SeljukPlay"}),("setMyDescription",{"description":"🎬 Seljuk Video Downloader\n\nSend a link from YouTube, Facebook, Instagram or any site, choose quality and download the video.\n\nPlease join our channel @seljukplayofficial first.\n\nUploaded by SeljukPlay"}),("setMyCommands",{"commands":[{"command":"start","description":"Start the bot"},{"command":"help","description":"How to use"},{"command":"owner","description":"Bot owner"},{"command":"about","description":"About this bot"},{"command":"channel","description":"Our channel"}]})]:
        try: print(meth,api(meth,data).get("ok"),flush=True)
        except Exception as e: print(meth,e,flush=True)
    offset=0
    while True:
        try:
            r=api("getUpdates",{"offset":offset,"timeout":30})
            for u in r.get("result",[]):
                offset=u["update_id"]+1
                if "callback_query" in u:
                    cq=u["callback_query"]; chat=cq["message"]["chat"]["id"]; uid=cq["from"]["id"]; data=cq.get("data","")
                    api("answerCallbackQuery",{"callback_query_id":cq["id"]})
                    if data=="verify":
                        if joined(uid): send(chat,f"✅ Verified! Now send a video link.")
                        else: gate(chat,uid)
                    elif data.startswith("cancel:"):
                        cancelled.add(data.split(":")[1]); send(chat,"❌ Cancelling...")
                    elif data.startswith("dl:"):
                        _,key,h=data.split(":")
                        if gate(chat,uid): threading.Thread(target=download,args=(chat,key,int(h)),daemon=True).start()
                elif "message" in u:
                    m=u["message"]; chat=m["chat"]["id"]; uid=m["from"]["id"]; text=m.get("text","")
                    if not gate(chat,uid): continue
                    urls=re.findall(r"https?://\S+",text)
                    if text.startswith("/help"):
                        send(chat,"📖 How to use:\n\n1️⃣ Join our channel @seljukplayofficial\n2️⃣ Tap Verify\n3️⃣ Send a video link\n4️⃣ Videos under 5 minutes download directly\n5️⃣ Longer videos: choose quality\n\n🎬 YouTube, Facebook, Instagram, TikTok and more.")
                    elif text.startswith("/owner"):
                        send(chat,"👤 Bot Owner\n\nM.Usman\n📱 Contact on Telegram:\nhttps://t.me/seljukplaybot\n\n📱 Contact on WhatsApp:\nhttps://wa.me/923702519846?text=Assalamualaikum%2C%20I%20got%20your%20number%20from%20SeljukPlay%20bot.%20I%20need%20help.\n\n📞 For call:\n+92 370 2519846\n\n📝 Note: If you face any issue with the bot, feel free to message us. We will help you.")
                    elif text.startswith("/channel"):
                        send(chat,"📢 Our Channel\n\n@seljukplayofficial\nhttps://t.me/seljukplayofficial\n\nAll updates about our video downloader bot. New features, fixes and announcements will be posted here. Motivational and fun videos for time pass also.")
                    elif text.startswith("/about"):
                        send(chat,"🎬 Seljuk Video Downloader\n\nDownload videos from YouTube, Facebook, Instagram, TikTok and more.\n\nUploaded by SeljukPlay")
                    elif urls: threading.Thread(target=handle_link,args=(chat,uid,urls[0]),daemon=True).start()
                    else:
                        t=text.lower()
                        if any(w in t for w in ("salam","hello","hi","hey")): send(chat,"👋 Hello! Welcome to SeljukPlay.\nSend a video link and I will download it for you.")
                        elif any(w in t for w in ("help","problem","issue","not working","error")): send(chat,"📖 How to use:\n\n1️⃣ Join @seljukplayofficial\n2️⃣ Tap Verify\n3️⃣ Send a video link\n\nStill facing an issue? Message the owner: /owner")
                        elif any(w in t for w in ("owner","contact","number","whatsapp")): send(chat,"👤 Bot Owner\n\nM.Usman\n📱 Contact on Telegram:\nhttps://t.me/seljukplaybot\n\n📱 Contact on WhatsApp:\nhttps://wa.me/923702519846?text=Assalamualaikum%2C%20I%20got%20your%20number%20from%20SeljukPlay%20bot.%20I%20need%20help.\n\n📞 For call:\n+92 370 2519846")
                        elif any(w in t for w in ("channel","seljuk")): send(chat,"📢 Our channel: @seljukplayofficial\nJoin us for Turkish dramas with Urdu subtitles.")
                        elif any(w in t for w in ("thank","shukria","great","nice")): send(chat,"😊 You are welcome! Enjoy SeljukPlay.")
                        else: send(chat,"🎬 Send a video link and I will download it for you.\nYouTube, Facebook, Instagram, TikTok and more.")
        except Exception as e:
            print("loop",e,flush=True); time.sleep(5)
if __name__=="__main__": main()
