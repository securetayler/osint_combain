import os
import json
import asyncio
import logging
import sqlite3
from pathlib import Path
from datetime import datetime
from cryptography.fernet import Fernet
from aiohttp import ClientSession
from config import DB_ENCRYPTION_KEY

logger = logging.getLogger(__name__)

# === ШИФРОВАНИЕ БД ===
def get_cipher():
    key = DB_ENCRYPTION_KEY.encode().ljust(32, b'0')[:32]
    from base64 import urlsafe_b64encode
    return Fernet(urlsafe_b64encode(key))

CIPHER = get_cipher()

# === БАЗА ДОСЬЕ ===
DB_FILE = Path("dossier.db")
LINKS_DB = Path("links.db")  # Граф связей

def init_db():
    conn = sqlite3.connect(DB_FILE)
    conn.execute('''CREATE TABLE IF NOT EXISTS dossiers 
                    (target TEXT PRIMARY KEY, type TEXT, data TEXT, 
                     updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                     search_count INTEGER DEFAULT 1)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS links
                    (source TEXT, target TEXT, link_type TEXT,
                    UNIQUE(source, target, link_type))''')
    conn.commit()
    conn.close()

def save_dossier(target, target_type, data_dict):
    conn = sqlite3.connect(DB_FILE)
    # Инкрементальный апдейт: мержим со старыми данными
    old = get_dossier(target) or {}
    merged = {**old, **data_dict}
    merged['_last_updated'] = datetime.now().isoformat()
    
    encrypted = CIPHER.encrypt(json.dumps(merged, ensure_ascii=False).encode())
    conn.execute('''INSERT OR REPLACE INTO dossiers (target, type, data, search_count) 
                    VALUES (?, ?, ?, COALESCE((SELECT search_count FROM dossiers WHERE target=?), 0) + 1)''',
                 (target, target_type, encrypted, target))
    conn.commit()
    conn.close()
    return merged

def get_dossier(target):
    conn = sqlite3.connect(DB_FILE)
    row = conn.execute('SELECT data FROM dossiers WHERE target=?', (target,)).fetchone()
    conn.close()
    if row:
        try:
            decrypted = CIPHER.decrypt(row[0])
            return json.loads(decrypted)
        except:
            return None
    return None

def save_link(source, target, link_type):
    conn = sqlite3.connect(LINKS_DB)
    try:
        conn.execute('INSERT OR IGNORE INTO links VALUES (?, ?, ?)', (source, target, link_type))
        conn.commit()
    except: pass
    conn.close()

# === ИНСТРУМЕНТЫ (параллельные) ===

async def search_github(username):
    url = f"https://api.github.com/users/{username}"
    async with ClientSession() as session:
        async with session.get(url) as resp:
            if resp.status == 200:
                data = await resp.json()
                return {
                    "name": data.get("name"),
                    "bio": data.get("bio"),
                    "location": data.get("location"),
                    "email": data.get("email"),
                    "repos": data.get("public_repos", 0),
                    "created": data.get("created_at", "")[:10],
                    "avatar": data.get("avatar_url"),
                    "company": data.get("company"),
                    "blog": data.get("blog"),
                    "twitter": data.get("twitter_username")
                }
    return None

async def search_ip(ip_address):
    url = f"http://ip-api.com/json/{ip_address}"
    async with ClientSession() as session:
        async with session.get(url) as resp:
            if resp.status == 200:
                data = await resp.json()
                if data.get("status") == "success":
                    return {
                        "country": data.get("country"),
                        "city": data.get("city"),
                        "isp": data.get("isp"),
                        "org": data.get("org"),
                        "as": data.get("as"),
                        "lat": data.get("lat"),
                        "lon": data.get("lon"),
                        "timezone": data.get("timezone"),
                        "map_link": f"https://www.google.com/maps?q={data.get('lat')},{data.get('lon')}"
                    }
    return None

async def search_wayback(target):
    url = f"http://web.archive.org/cdx/search/cdx?url=*{target}*&output=json&limit=10&fl=original,timestamp"
    async with ClientSession() as session:
        async with session.get(url) as resp:
            if resp.status == 200:
                try:
                    data = await resp.json()
                    if len(data) > 1:
                        return [{"url": item[0], "date": item[1]} for item in data[1:]]
                except: pass
    return None

async def run_maigret(username):
    cmd = ["maigret", username, "--json", f"maigret_{username}.json", 
           "--timeout", "15", "--max-connections", "100",
           "--sites", "GitHub,Reddit,Twitter,Instagram,Facebook,YouTube,TikTok,Steam,Spotify,Twitch,Pinterest,LinkedIn"]
    try:
        process = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        await asyncio.wait_for(process.communicate(), timeout=180.0)
        
        result_file = Path(f"maigret_{username}.json")
        if result_file.exists():
            with open(result_file, "r") as f:
                data = json.load(f)
            if username in data:
                found = []
                for site, info in data[username].get("sites", {}).items():
                    if info.get("status", {}).get("status") == "Claimed":
                        found.append({"site": site, "url": info.get("url", "")})
                result_file.unlink()
                return found[:30]
    except asyncio.TimeoutError:
        logger.warning(f"Maigret timeout for {username}")
    except Exception as e:
        logger.error(f"Maigret error: {e}")
    return []

async def run_holehe(email):
    cmd = ["holehe", email, "--no-color"]
    try:
        process = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=90.0)
        output = stdout.decode('utf-8', errors='ignore')
        
        found = []
        for line in output.split('\n'):
            if "[+]" in line and "Email used on" in line:
                site = line.split("Email used on:")[-1].strip()
                found.append(site)
        return found
    except Exception as e:
        logger.error(f"Holehe error: {e}")
    return []

# === ГЛАВНЫЙ ДВИЖОК (параллельный) ===

async def full_osint_search(target, target_type, progress_callback=None):
    """Запускает все инструменты параллельно"""
    tasks = []
    
    if target_type == "username":
        tasks.append(("github", search_github(target)))
        tasks.append(("maigret", run_maigret(target)))
        tasks.append(("wayback", search_wayback(target)))
    elif target_type == "email":
        tasks.append(("holehe", run_holehe(target)))
        tasks.append(("wayback", search_wayback(target)))
    elif target_type == "phone_ip":
        if "." in target and target.replace(".","").isdigit():
            tasks.append(("geo", search_ip(target)))
        tasks.append(("wayback", search_wayback(target)))
    
    results = {}
    for name, coro in tasks:
        if progress_callback:
            await progress_callback(f"🔍 {name}...")
        try:
            result = await coro
            if result:
                results[name] = result
                # Сохраняем связи
                if name == "github" and result.get("email"):
                    save_link(target, result["email"], "github_email")
                if name == "maigret":
                    for site_info in result:
                        save_link(target, site_info["url"], "social")
        except Exception as e:
            logger.error(f"{name} failed: {e}")
    
    return results