"""
AI-агент LEGAL OSINT COMBAIН v5.0
Один файл заменяет 15 модулей.
Ищет по всему интернету через Tavily + Serper + Sherlock + TGStat.
"""
import os
import re
import json
import hashlib
import sqlite3
import asyncio
from datetime import datetime
from typing import Dict, List, Optional

import aiohttp

from config import (
    TAVILY_API_KEY, SERPER_API_KEY, 
    TGSTAT_API_KEY, GITHUB_TOKEN
)

# === КЭШ В SQLITE ===
CACHE_DB = "cache.db"

def init_cache():
    """Создаёт таблицу кэша"""
    conn = sqlite3.connect(CACHE_DB)
    conn.execute('''
        CREATE TABLE IF NOT EXISTS cache (
            hash TEXT PRIMARY KEY,
            query TEXT,
            result TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

def get_cached(query: str) -> Optional[dict]:
    """Получает результат из кэша (если есть и не старше 24 часов)"""
    query_hash = hashlib.md5(query.encode()).hexdigest()
    conn = sqlite3.connect(CACHE_DB)
    cursor = conn.execute(
        'SELECT result, created_at FROM cache WHERE hash = ?', 
        (query_hash,)
    )
    row = cursor.fetchone()
    conn.close()
    
    if row:
        result, created_at = row
        # Кэш живёт 24 часа
        created = datetime.fromisoformat(created_at)
        if (datetime.now() - created).total_seconds() < 86400:
            return json.loads(result)
    return None

def save_cache(query: str, result: dict):
    """Сохраняет результат в кэш"""
    query_hash = hashlib.md5(query.encode()).hexdigest()
    conn = sqlite3.connect(CACHE_DB)
    conn.execute(
        'INSERT OR REPLACE INTO cache (hash, query, result) VALUES (?, ?, ?)',
        (query_hash, query, json.dumps(result, ensure_ascii=False))
    )
    conn.commit()
    conn.close()

# === ОПРЕДЕЛЕНИЕ ТИПА ЦЕЛИ ===
def detect_target_type(target: str) -> str:
    """
    Определяет тип цели: username, email, phone, domain, ip
    """
    target = target.strip()
    
    # Email
    if re.match(r'^[^@]+@[^@]+\.[^@]+$', target):
        return "email"
    
    # Телефон
    clean = re.sub(r'[\s\-\(\)]', '', target)
    if clean.startswith('+') and clean[1:].isdigit() and len(clean) >= 10:
        return "phone"
    if clean.isdigit() and len(clean) >= 10:
        return "phone"
    
    # IP
    if re.match(r'^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$', target):
        return "ip"
    
    # Домен
    if '.' in target and not target.startswith('http') and len(target) > 3:
        return "domain"
    
    # По умолчанию — username
    return "username"

# === TAVILY (основной поиск) ===
async def tavily_search(query: str, max_results: int = 15) -> dict:
    """
    Поиск через Tavily AI
    Возвращает AI-резюме + список источников
    """
    if not TAVILY_API_KEY:
        return {"error": "Tavily API ключ не настроен"}
    
    url = "https://api.tavily.com/search"
    payload = {
        "api_key": TAVILY_API_KEY,
        "query": query,
        "search_depth": "advanced",
        "max_results": max_results,
        "include_answer": True,
        "include_raw_content": False,
    }
    
    async with aiohttp.ClientSession() as session:
        try:
            async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return {
                        "answer": data.get("answer", ""),
                        "results": [
                            {
                                "title": r.get("title", ""),
                                "url": r.get("url", ""),
                                "content": r.get("content", "")[:300],
                                "score": r.get("score", 0)
                            }
                            for r in data.get("results", [])
                        ]
                    }
                else:
                    return {"error": f"Tavily error: {resp.status}"}
        except Exception as e:
            return {"error": str(e)}

# === SERPER (бэкап) ===
async def serper_search(query: str, max_results: int = 10) -> dict:
    """
    Поиск через Serper.dev (Google API)
    Используется как fallback, если Tavily не сработал
    """
    if not SERPER_API_KEY:
        return {"error": "Serper API ключ не настроен"}
    
    url = "https://google.serper.dev/search"
    headers = {
        "X-API-KEY": SERPER_API_KEY,
        "Content-Type": "application/json"
    }
    payload = {
        "q": query,
        "num": max_results
    }
    
    async with aiohttp.ClientSession() as session:
        try:
            async with session.post(url, json=payload, headers=headers, timeout=15) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    results = []
                    for item in data.get("organic", [])[:max_results]:
                        results.append({
                            "title": item.get("title", ""),
                            "url": item.get("link", ""),
                            "content": item.get("snippet", "")[:300],
                            "score": 0.5
                        })
                    return {
                        "answer": "",
                        "results": results
                    }
                else:
                    return {"error": f"Serper error: {resp.status}"}
        except Exception as e:
            return {"error": str(e)}

# === GITHUB (специализированный) ===
async def github_search(username: str) -> dict:
    """
    Глубокий анализ GitHub профиля через API
    """
    if not GITHUB_TOKEN:
        return {}
    
    url = f"https://api.github.com/users/{username}"
    headers = {
        "Authorization": f"token {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json"
    }
    
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(url, headers=headers, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return {
                        "github_profile": {
                            "name": data.get("name", "Не указано"),
                            "bio": data.get("bio", "Не указано"),
                            "company": data.get("company", "Не указано"),
                            "location": data.get("location", "Не указано"),
                            "email": data.get("email", "Скрыт"),
                            "blog": data.get("blog", "Не указано"),
                            "repos": data.get("public_repos", 0),
                            "followers": data.get("followers", 0),
                            "created": data.get("created_at", "N/A")[:10],
                            "url": f"https://github.com/{username}"
                        }
                    }
        except:
            pass
    return {}

# === TGSTAT (специализированный) ===
async def tgstat_search(username: str) -> dict:
    """
    Поиск Telegram-каналов через TGStat Stat API
    """
    if not TGSTAT_API_KEY:
        return {}
    
    url = "https://api.tgstat.ru/channels/search"
    params = {
        "query": username,
        "token": TGSTAT_API_KEY,
        "limit": 5,
    }
    
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(url, params=params, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    channels = []
                    for ch in data.get("response", [])[:5]:
                        channels.append({
                            "title": ch.get("title", "N/A"),
                            "username": ch.get("username", ""),
                            "subscribers": ch.get("subscribers", 0),
                            "url": f"https://t.me/{ch.get('username', '')}"
                        })
                    return {"tgstat_channels": channels} if channels else {}
        except:
            pass
    return {}

# === ГЛАВНАЯ ФУНКЦИЯ ===
async def osint_search(target: str) -> dict:
    """
    Универсальный OSINT-поиск.
    Определяет тип цели и запускает нужные инструменты.
    Использует кэш для экономии API-лимитов.
    """
    target = target.strip()
    target_type = detect_target_type(target)
    
    # Проверяем кэш
    cache_key = f"{target_type}:{target}"
    cached = get_cached(cache_key)
    if cached:
        cached["from_cache"] = True
        return cached
    
    # Формируем запросы для AI
    queries = {
        "username": f"{target} profile social media github vk reddit twitter instagram",
        "email": f"{target} email breach leak username social media",
        "phone": f"{target} phone number owner social media",
        "domain": f"{target} domain owner infrastructure subdomains",
        "ip": f"{target} ip address geolocation owner",
    }
    
    query = queries.get(target_type, target)
    
    # Запускаем все поиски параллельно
    tavily_task = tavily_search(query, max_results=15)
    github_task = github_search(target) if target_type == "username" else asyncio.sleep(0)
    tgstat_task = tgstat_search(target) if target_type == "username" else asyncio.sleep(0)
    
    tavily_result, github_result, tgstat_result = await asyncio.gather(
        tavily_task, github_task, tgstat_task
    )
    
    # Если Tavily упал — пробуем Serper
    if "error" in tavily_result:
        tavily_result = await serper_search(query, max_results=10)
    
    # Собираем результат
    result = {
        "target": target,
        "target_type": target_type,
        "ai_summary": tavily_result.get("answer", ""),
        "sources": tavily_result.get("results", []),
        "github": github_result.get("github_profile", {}),
        "telegram_channels": tgstat_result.get("tgstat_channels", []),
        "searched_at": datetime.now().isoformat(),
    }
    
    # Сохраняем в кэш
    save_cache(cache_key, result)
    
    return result