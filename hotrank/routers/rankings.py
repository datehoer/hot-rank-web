import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from redis.exceptions import LockNotOwnedError

from hotrank.cache import redis_cache
from hotrank.services.rank_data import load_rank_data
from hotrank.services.today_news import generate_today_top_news


router = APIRouter()


@router.get("/holiday")
async def get_holiday():
    holidays = await redis_cache.get("holidays")
    return {"code": 200, "msg": "success", "data": json.loads(holidays)}


@router.get("/refresh")
async def refresh():
    ttl_time_second = await redis_cache.ttl("rank")
    message = {
        "code": 200,
        "msg": "星链回复是最新数据啦",
        "data": [],
    }
    if ttl_time_second:
        current_time = datetime.now()
        total_ttl = timedelta(hours=1)
        creation_time = current_time - (
            total_ttl - timedelta(seconds=ttl_time_second)
        )
        nearest_hour = current_time.replace(
            minute=0,
            second=0,
            microsecond=0,
        )
        if creation_time < nearest_hour:
            await redis_cache.delete("rank")
            await redis_cache.delete("todayTopNews")
            message["msg"] = "已通知星链重新链接中"
        else:
            rank_data = await redis_cache.get("rank")
            if rank_data:
                rank_json = json.loads(rank_data)
                time_status = [
                    task_time
                    for task_time in rank_json
                    if datetime.strptime(
                        task_time["insert_time"],
                        "%Y-%m-%d %H:%M:%S",
                    ) < nearest_hour
                ]

                if time_status:
                    await redis_cache.delete("rank")
                    await redis_cache.delete("todayTopNews")
                    message["msg"] = "已通知星链重新链接中"
    return message


async def cached_today_top_news():
    data = json.loads(await redis_cache.get("todayTopNews") or "[]")
    if data:
        return {"code": 200, "msg": "success", "data": data}


@router.get("/todayTopNews")
async def get_today_top_news(request: Request):
    cached = await cached_today_top_news()
    if cached:
        return cached

    lock = redis_cache.lock("today_top_news_task", timeout=1800, blocking=False)
    if not await lock.acquire():
        return {"code": 202, "msg": "今日要闻正在生成，请稍后重试", "data": []}
    try:
        cached = await cached_today_top_news()
        if cached:
            return cached
        return await generate_today_top_news(request.app.state.pg_pool)
    finally:
        try:
            await lock.release()
        except LockNotOwnedError:
            pass  # The lease expired and another request may now own it.


@router.get("/rank/{item_id}")
async def get_data(item_id: str, request: Request):
    return await load_rank_data(request.app.state.pg_pool, item_id)
